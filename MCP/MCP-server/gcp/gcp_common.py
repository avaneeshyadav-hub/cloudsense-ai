"""GCP client utilities for GCP MCP Server.

Credentials & project_id resolution is per-call so each user gets their own
GCP service account (passed through from the FastAPI chat service). The env
vars are kept purely as a fallback for standalone/local testing of the MCP
server without a backend.

Credential payload shape (matches what the backend stores and sends):
    {"serviceAccountJson": <dict or JSON string>}
"""

import json
from os import getenv
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent.parent.parent / ".env")


def _extract_sa_info(credentials: dict[str, Any] | None) -> dict[str, Any] | None:
    """Return the service-account dict from our stored credentials payload.

    Accepts either the raw SA dict or our wrapper {"serviceAccountJson": ...}.
    Handles a JSON-string inner value. Returns None if no usable payload.
    """
    if not credentials:
        return None

    sa = credentials.get("serviceAccountJson")
    if sa is None:
        return None

    if isinstance(sa, str):
        try:
            sa = json.loads(sa)
        except json.JSONDecodeError:
            return None

    if isinstance(sa, dict) and sa.get("type") == "service_account":
        return sa
    return None


def get_gcp_credentials(
    credentials: dict[str, Any] | None = None,
    scopes: list[str] | None = None,
):
    """
    Load GCP credentials.

    Priority:
      1. Per-call `credentials` dict (from the FastAPI backend / DB).
      2. GCP_SERVICE_ACCOUNT_JSON env var (standalone fallback).
      3. Application Default Credentials (gcloud auth / Workload Identity).
    """
    from google.oauth2 import service_account

    sa = _extract_sa_info(credentials)
    if sa is not None:
        if scopes:
            return service_account.Credentials.from_service_account_info(sa, scopes=scopes)
        return service_account.Credentials.from_service_account_info(sa)

    sa_json_env = getenv("GCP_SERVICE_ACCOUNT_JSON")
    if sa_json_env:
        info = json.loads(sa_json_env)
        if scopes:
            return service_account.Credentials.from_service_account_info(info, scopes=scopes)
        return service_account.Credentials.from_service_account_info(info)

    import google.auth

    creds, _ = google.auth.default(scopes=scopes)
    return creds


def get_project_id(credentials: dict[str, Any] | None = None) -> str:
    """Return the GCP project ID from the per-call credentials or env fallback."""
    sa = _extract_sa_info(credentials)
    if sa is not None and sa.get("project_id"):
        return sa["project_id"]

    sa_json_env = getenv("GCP_SERVICE_ACCOUNT_JSON")
    if sa_json_env:
        return json.loads(sa_json_env)["project_id"]

    project_id = getenv("GCP_PROJECT_ID")
    if not project_id:
        raise ValueError(
            "No GCP credentials available. Configure GCP in the CloudSense UI, "
            "or set GCP_SERVICE_ACCOUNT_JSON / GCP_PROJECT_ID in the environment."
        )
    return project_id


def get_billing_account_id() -> str:
    """Return the GCP billing account ID from environment (fallback only)."""
    billing_id = getenv("GCP_BILLING_ACCOUNT_ID")
    if not billing_id:
        raise ValueError("GCP_BILLING_ACCOUNT_ID must be set in the environment")
    return billing_id
