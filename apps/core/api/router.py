"""
apps/core/api/router.py — Base router that injects uniform error responses
into the OpenAPI documentation.

Every operation that declares at least one success schema automatically gets
`4XX` and `5XX` documented as `ErrorResponse` — matching the runtime behavior
of the global exception handlers (see `apps/core/api/api.py`).

Usage:

    from apps.core.api.router import BizcamAPIBaseRouter

    router = BizcamAPIBaseRouter()

    @router.get("/items", response={200: ItemOut})
    def list_items(request):
        ...

The endpoint above will be documented in Swagger with:
- 200 : ItemOut
- 4XX : ErrorResponse
- 5XX : ErrorResponse
"""

from __future__ import annotations

from typing import Any

from ninja import Router
from ninja.constants import NOT_SET
from ninja.responses import codes_4xx, codes_5xx

from apps.core.api.schemas import ErrorResponse


class BizcamAPIBaseRouter(Router):
    """Router that enforces BizCam's uniform error documentation.

    - If `response` is a single schema class → converted to `{200: schema}`
      plus `4XX`/`5XX` = `ErrorResponse`.
    - If `response` is a dict → `4XX`/`5XX` are injected unless already
      present (allowing endpoint-specific overrides).
    - If `response` is `None` or unset → left untouched (endpoint opted out
      of schema validation).
    """

    def add_api_operation(
        self,
        path: str,
        methods: list[str],
        view_func,
        *,
        response: Any = NOT_SET,
        **kwargs: Any,
    ) -> None:
        if response is NOT_SET or response is None:
            pass  # no schema declared — respect the choice

        elif isinstance(response, dict):
            response.setdefault(codes_4xx, ErrorResponse)
            response.setdefault(codes_5xx, ErrorResponse)

        elif isinstance(response, type):
            response = {
                200: response,
                codes_4xx: ErrorResponse,
                codes_5xx: ErrorResponse,
            }

        # Tuples, lists, and other forms are passed through unchanged so
        # Ninja's own normalization applies.

        super().add_api_operation(path, methods, view_func, response=response, **kwargs)