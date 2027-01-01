"""Aggregate /v1 router (health/readiness stay at the root, API_SPEC.md §3.4)."""

from fastapi import APIRouter

from app.api.v1 import chat, models, usage

api_v1_router = APIRouter(prefix="/v1")
api_v1_router.include_router(chat.router)
api_v1_router.include_router(models.router)
api_v1_router.include_router(usage.router)
