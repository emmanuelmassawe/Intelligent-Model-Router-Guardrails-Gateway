"""In-process Prometheus-style metrics registry (Phase 6, HLD §9).

Deliberately dependency-free: counters and count/sum observations with
fixed-vocabulary labels only. Labels are never derived from user input,
prompts, or tenant-supplied strings, so rendered telemetry cannot leak
content (redaction-tested in ``tests/security``). ``GET /metrics``
renders this registry in Prometheus text format; Grafana dashboards and
alert rules live beside this module as code (``grafana-dashboard.json``,
``alerts.yaml``).
"""

from collections.abc import Mapping

LabelSet = tuple[tuple[str, str], ...]


def _label_key(labels: Mapping[str, str] | None) -> LabelSet:
    if not labels:
        return ()
    return tuple(sorted(labels.items()))


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _format_labels(key: LabelSet) -> str:
    if not key:
        return ""
    parts = ",".join(f'{name}="{_escape(value)}"' for name, value in key)
    return "{" + parts + "}"


# (help text, type) per metric family — fixed vocabularies only.
_FAMILIES: dict[str, tuple[str, str]] = {
    "gateway_requests_total": ("Total HTTP chat completions by outcome.", "counter"),
    "gateway_request_duration_seconds": ("Chat completion duration.", "summary"),
    "routing_decisions_total": (
        "Routing decisions by strategy/category/outcome.",
        "counter",
    ),
    "guardrail_decisions_total": ("Guardrail decisions by rail/outcome.", "counter"),
    "provider_attempts_total": ("Provider attempts by outcome.", "counter"),
    "provider_retries_total": ("Provider retries (same-candidate repeats).", "counter"),
    "provider_latency_seconds": ("Provider attempt latency.", "summary"),
    "circuit_state": ("Circuit state: 0=closed, 1=open, 2=half-open.", "gauge"),
    "usage_tokens_total": ("Metered tokens by kind.", "counter"),
    "usage_estimated_cost_usd_total": ("Estimated usage cost in USD.", "counter"),
    "rate_limit_rejections_total": ("Rate-limit rejections.", "counter"),
    "rate_limit_degraded_total": ("Rate-limit fail-open degradations.", "counter"),
}


class MetricsRegistry:
    """Counters + count/sum summaries with Prometheus text rendering."""

    def __init__(self) -> None:
        self._counters: dict[tuple[str, LabelSet], float] = {}
        self._observations: dict[tuple[str, LabelSet], list[float]] = {}

    def inc(
        self, name: str, labels: Mapping[str, str] | None = None, amount: float = 1.0
    ) -> None:
        """Increment a counter (default 1)."""
        key = (name, _label_key(labels))
        self._counters[key] = self._counters.get(key, 0.0) + amount

    def observe(
        self, name: str, labels: Mapping[str, str] | None, value: float
    ) -> None:
        """Record one observation into a count/sum summary."""
        key = (name, _label_key(labels))
        bucket = self._observations.setdefault(key, [0.0, 0.0])
        bucket[0] += 1
        bucket[1] += value

    def render(self, circuit_states: Mapping[str, str] | None = None) -> str:
        """Render Prometheus text format (deterministic ordering)."""
        lines: list[str] = []
        emitted: set[str] = set()

        def header(name: str) -> None:
            if name in emitted:
                return
            emitted.add(name)
            help_text, metric_type = _FAMILIES.get(name, ("", "counter"))
            if help_text:
                lines.append(f"# HELP {name} {help_text}")
            lines.append(f"# TYPE {name} {metric_type}")

        for (name, labels), value in sorted(self._counters.items()):
            header(name)
            lines.append(f"{name}{_format_labels(labels)} {value:g}")
        for (name, labels), (count, total) in sorted(self._observations.items()):
            header(name)
            lines.append(f"{name}_count{_format_labels(labels)} {int(count)}")
            lines.append(f"{name}_sum{_format_labels(labels)} {total:.6f}")
        if circuit_states:
            state_values = {"closed": 0, "open": 1, "half_open": 2}
            for provider, state in sorted(circuit_states.items()):
                header("circuit_state")
                value = state_values.get(state, 0)
                lines.append(f'circuit_state{{provider="{_escape(provider)}"}} {value}')
        return "\n".join(lines) + ("\n" if lines else "")
