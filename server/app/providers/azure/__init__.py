from app.providers.azure.azure_provider import AzureProvider
from app.providers.registry import register_provider

register_provider("azure", AzureProvider)

__all__ = ["AzureProvider"]
