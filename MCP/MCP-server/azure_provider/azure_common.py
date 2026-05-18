"""Azure credential helpers for Azure MCP tools.

Credentials are injected by the MCPDispatcher as a dict with keys:
    tenantId, clientId, clientSecret, subscriptionId (optional)
    subscriptionIds (optional list, populated by the backend when no single
    subscription ID was supplied at config time).

The tools in this module require a live Azure Service Principal. There is no
mock fallback — if credentials are missing or invalid, the tool returns a JSON
error and stops. Environment-variable auth (AZURE_TENANT_ID etc.) remains as a
secondary path for developer workflows where the MCP server is run outside of
the CloudSense backend.
"""

from __future__ import annotations

import os
from typing import Any


class AzureCredentialsMissingError(RuntimeError):
    """Raised when no Azure Service Principal credentials are available."""


def get_subscription_ids(credentials: dict[str, Any] | None = None) -> list[str]:
    """Return every subscription ID the SP should operate against.

    Preference order:
      1. `subscriptionIds` from the injected credentials (auto-discovered).
      2. `subscriptionId`  from the injected credentials.
      3. `AZURE_SUBSCRIPTION_ID` env variable (developer fallback).
      4. []  — caller must handle and emit an informative error.
    """
    if credentials:
        ids = credentials.get("subscriptionIds")
        if isinstance(ids, list) and ids:
            return [str(s) for s in ids]
        single = credentials.get("subscriptionId")
        if single:
            return [str(single)]
    env_sub = os.getenv("AZURE_SUBSCRIPTION_ID")
    return [env_sub] if env_sub else []


def get_subscription_id(credentials: dict[str, Any] | None = None) -> str:
    """Back-compat helper for tools that need a single scope.

    When multiple subscriptions are known, the first one is returned. Callers
    that iterate across all subs should use `get_subscription_ids()`.
    """
    ids = get_subscription_ids(credentials)
    if not ids:
        raise AzureCredentialsMissingError(
            "No Azure subscription ID available. Configure an Azure Service "
            "Principal with at least one subscription in CloudSense."
        )
    return ids[0]


def get_azure_credentials(credentials: dict[str, Any] | None = None):
    """Return an `azure-identity` credential for the caller's SP.

    Raises AzureCredentialsMissingError if no valid credentials source is
    available. The tools catch this and return a structured error — there is
    no silent mock fallback anymore.
    """
    if credentials and credentials.get("tenantId"):
        from azure.identity import ClientSecretCredential

        return ClientSecretCredential(
            tenant_id=credentials["tenantId"],
            client_id=credentials["clientId"],
            client_secret=credentials["clientSecret"],
        )

    if os.getenv("AZURE_TENANT_ID"):
        from azure.identity import DefaultAzureCredential

        return DefaultAzureCredential()

    raise AzureCredentialsMissingError(
        "No Azure credentials available. The MCP dispatcher did not inject a "
        "Service Principal and no AZURE_TENANT_ID env variable is set."
    )
