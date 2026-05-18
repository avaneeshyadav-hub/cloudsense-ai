from app.providers.gcp.gce_provider import GCPProvider
from app.providers.registry import register_provider

register_provider("gcp", GCPProvider)

__all__ = ["GCPProvider"]
