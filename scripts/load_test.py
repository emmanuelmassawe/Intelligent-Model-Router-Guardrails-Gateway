"""Load harness for the gateway chat path (Phase 7, EVALUATION §6).

Tool decision (Phase 7): a small asyncio/httpx harness instead of
locust/k6 — zero new dependencies, deterministic percentiles, and it
runs against the stub provider with no network or real keys. Revisit
locust/k6 when a staging environment with PostgreSQL/Redis exists.

Usage:
    GWG_LOAD_API_KEY=<key> uv run python scripts/load_test.py \
        --base-url http://127.0.0.1:8797 \
        --levels 1,10,25,50 --requests-per-level 150 --warmup 15

Seeded tenant must have a raised ``request_rate_limit`` (the 120/min
dev default would (correctly) 429 the load). Results print as JSON;
summaries are transcribed into EVALUATION.md by a human (raw result
files are not committed, EVALUATION §6).
"""

import argparse
import asyncio
import json
import os
import statistics
import time
from dataclasses import dataclass, field

import httpx

PROMPT = "Summarize the outage escalation policy in one sentence."
LEVELS_DEFAULT = "1,10,25,50"


@dataclass
class LevelResult:
    concurrency: int
    requests: int
    errors: int
    elapsed_seconds: float
    latencies_ms: list[float] = field(default_factory=list)

    @property
    def requests_per_second(self) -> float:
        if self.elapsed_seconds <= 0:
            return 0.0
        return self.requests / self.elapsed_seconds

    def summary(self) -> dict[str, object]:
        return {
            "concurrency": self.concurrency,
            "requests": self.requests,
            "errors": self.errors,
            "elapsed_s": round(self.elapsed_seconds, 3),
            "req_per_s": round(self.requests_per_second, 2),
            "p50_ms": round(percentile(self.latencies_ms, 50), 2),
            "p95_ms": round(percentile(self.latencies_ms, 95), 2),
            "p99_ms": round(percentile(self.latencies_ms, 99), 2),
            "max_ms": round(max(self.latencies_ms, default=0.0), 2),
            "mean_ms": round(statistics.fmean(self.latencies_ms), 2)
            if self.latencies_ms
            else 0.0,
        }


def percentile(values: list[float], pct: float) -> float:
    """Nearest-rank percentile of a latency sample (0.0 when empty)."""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, round((pct / 100.0) * len(ordered)))
    return ordered[min(rank, len(ordered)) - 1]


def parse_levels(spec: str) -> list[int]:
    """Parse '1,10,25' into validated concurrency levels."""
    levels = [int(part.strip()) for part in spec.split(",") if part.strip()]
    if not levels or any(level < 1 for level in levels):
        raise ValueError(f"invalid concurrency levels: {spec!r}")
    return levels


async def _one_request(
    client: httpx.AsyncClient, base_url: str, api_key: str, timeout: float
) -> tuple[float, bool]:
    payload = {"messages": [{"role": "user", "content": PROMPT}]}
    started = time.perf_counter()
    try:
        response = await client.post(
            f"{base_url}/v1/chat/completions",
            json=payload,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout,
        )
        ok = response.status_code == 200
    except httpx.HTTPError:
        ok = False
    return (time.perf_counter() - started) * 1000.0, ok


async def run_level(
    *,
    base_url: str,
    api_key: str,
    concurrency: int,
    requests: int,
    timeout: float,
) -> LevelResult:
    """Run one concurrency level and collect per-request latencies."""
    semaphore = asyncio.Semaphore(concurrency)
    latencies: list[float] = []
    errors = 0

    async with httpx.AsyncClient(
        limits=httpx.Limits(max_connections=max(concurrency, 1))
    ) as client:

        async def worker() -> None:
            nonlocal errors
            async with semaphore:
                latency, ok = await _one_request(client, base_url, api_key, timeout)
                latencies.append(latency)
                if not ok:
                    errors += 1

        started = time.perf_counter()
        await asyncio.gather(*(worker() for _ in range(requests)))
        elapsed = time.perf_counter() - started

    return LevelResult(
        concurrency=concurrency,
        requests=requests,
        errors=errors,
        elapsed_seconds=elapsed,
        latencies_ms=latencies,
    )


async def stub_baseline_ms(samples: int = 200) -> float:
    """Mean in-process stub-provider latency (provider inference ≈ stub)."""
    from app.providers.base import ProviderMessage, ProviderRequest
    from app.providers.stub import StubProviderAdapter

    adapter = StubProviderAdapter()
    request = ProviderRequest(
        model="stub-1",
        messages=(ProviderMessage(role="user", content=PROMPT),),
    )
    started = time.perf_counter()
    for _ in range(samples):
        await adapter.generate(request)
    return (time.perf_counter() - started) * 1000.0 / samples


async def amain(args: argparse.Namespace) -> dict[str, object]:
    api_key = os.environ.get(args.api_key_env, "")
    if not api_key:
        raise SystemExit(f"{args.api_key_env} environment variable is required")
    levels = parse_levels(args.levels)

    if args.warmup > 0:
        await run_level(
            base_url=args.base_url,
            api_key=api_key,
            concurrency=min(10, args.warmup),
            requests=args.warmup,
            timeout=args.timeout,
        )

    results: list[LevelResult] = []
    for level in levels:
        results.append(
            await run_level(
                base_url=args.base_url,
                api_key=api_key,
                concurrency=level,
                requests=args.requests_per_level,
                timeout=args.timeout,
            )
        )

    stub_ms = await stub_baseline_ms()
    summaries = [result.summary() for result in results]
    for summary in summaries:
        # Gateway-added estimate: e2e minus measured stub time. Both raw
        # e2e percentiles above and this adjustment are reported; the
        # subtraction is never done silently (EVALUATION §6).
        summary["gateway_added_p95_ms"] = round(
            float(summary["p95_ms"]) - stub_ms,
            2,  # type: ignore[arg-type]
        )
    return {
        "base_url": args.base_url,
        "prompt": PROMPT,
        "warmup_requests": args.warmup,
        "stub_mean_ms": round(stub_ms, 4),
        "levels": summaries,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8797")
    parser.add_argument("--api-key-env", default="GWG_LOAD_API_KEY")
    parser.add_argument("--levels", default=LEVELS_DEFAULT)
    parser.add_argument("--requests-per-level", type=int, default=150)
    parser.add_argument("--warmup", type=int, default=15)
    parser.add_argument("--timeout", type=float, default=30.0)
    args = parser.parse_args()
    print(json.dumps(asyncio.run(amain(args)), indent=2))


if __name__ == "__main__":
    main()
