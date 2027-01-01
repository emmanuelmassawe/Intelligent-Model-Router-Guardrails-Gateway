"""Request-scoped context variables (LLD.md §1.1/§1.2).

Set by the request-id middleware, the auth dependency, and read by logging
and the public error model. Values never cross requests because every
request runs in its own context copy.
"""

from contextvars import ContextVar
from uuid import UUID

request_id_var: ContextVar[str | None] = ContextVar("gwg_request_id", default=None)
tenant_id_var: ContextVar[UUID | None] = ContextVar("gwg_tenant_id", default=None)


def get_request_id() -> str | None:
    """Return the current request ID, if a request is in flight."""
    return request_id_var.get()


def get_tenant_id() -> UUID | None:
    """Return the authenticated tenant for this request, if any."""
    return tenant_id_var.get()
