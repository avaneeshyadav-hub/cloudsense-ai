from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.providers.base import CloudProvider

_PROVIDERS: dict[str, type[CloudProvider]] = {}


def register_provider(name: str, provider_class: type[CloudProvider]) -> None:
    _PROVIDERS[name] = provider_class


def get_provider(name: str) -> CloudProvider:
    cls = _PROVIDERS.get(name)
    if cls is None:
        raise ValueError(f"Unknown cloud provider: {name!r}. Registered: {list(_PROVIDERS)}")
    return cls()
