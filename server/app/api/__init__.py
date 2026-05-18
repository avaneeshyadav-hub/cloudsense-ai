"""
API layer — HTTP-specific concerns only.

This package owns route definitions, request/response handling, middleware,
and FastAPI dependency injection. It delegates all business logic to the
llm/ package and never imports cloud-provider SDKs directly.
"""
