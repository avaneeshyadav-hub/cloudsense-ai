# CloudSense AI — Backend Server

FastAPI backend that exposes REST endpoints for the CloudSense frontend, manages multi-cloud credentials (AWS STS + GCP service accounts + Azure Service Principals), orchestrates data collection from AWS via boto3, from GCP via the `google-cloud-*` SDKs, and from Azure via the `azure-mgmt-*` SDKs through a single pluggable `CloudProvider` abstraction, and delegates chat queries to the unified MCP agent.

> **Environment variables** are documented in the root [README.md](../README.md) and the project-root `.env.example`. The backend loads `../../.env` automatically.

## Setup

```bash
cd server
python3 -m venv .venv
source .venv/bin/activate          # macOS / Linux
pip install -r requirements.txt
```

## Running

```bash
uvicorn app.main:app --reload --port 8010
```

The API will be available at `http://localhost:8010`.

In development mode (`APP_ENV=development`) the server seeds one admin user: `admin@cloudsense.ai` / `password123`.

## API Documentation

| Tool | URL |
|------|-----|
| **Swagger UI** | http://localhost:8010/docs |
| **ReDoc** | http://localhost:8010/redoc |

## Database Migrations (Alembic)

```bash
cd server

# Generate a new migration after model changes
alembic revision --autogenerate -m "describe your change"

# Apply migrations
alembic upgrade head
```

In development, `Base.metadata.create_all` runs automatically. In production, use `alembic upgrade head` instead.

## Database Schema (key tables)

Generic, provider-agnostic tables carry the common columns every cloud surfaces (id, provider, region, state, timestamps). Provider-specific columns live in sibling `*_detail` tables keyed 1:1 to the generic row — this keeps queries cheap (the dashboard usually only needs the generic columns) and makes adding a new provider a matter of adding one new detail table plus a `CloudProvider` subclass.

| Table | Purpose |
|-------|---------|
| `users` | User accounts, roles, password hashes |
| `cloud_configurations` | Per-user, per-provider configs. AWS: `role_arn`, `external_id` + encrypted STS creds with `expiration`. GCP: encrypted service-account JSON (no expiration — `google-auth` handles it). Azure: encrypted `tenantId`/`clientId`/`clientSecret`/`subscriptionId`/`subscriptionIds` blob. Partial unique index on `(user_id, provider) WHERE is_active`. |
| `refresh_logs` | Lifecycle row per collection run: `in_progress` / `completed` / `failed`, counts, error message. Partial unique index on `(user_id, provider) WHERE status='in_progress'` prevents duplicate concurrent refreshes of the same provider while still allowing parallel AWS + GCP + Azure runs. |
| `cloud_resources` | Generic resource rows (provider, resource_type, resource_id, name, region, state). |
| `compute_resources` | 1:1 detail table for compute rows — works for EC2, GCE, and Azure VMs (instance_type/machine_type/VM size, AZ/zone/location, tags/labels, network, etc.). |
| `cloud_costs` | Generic per-day cost rows (provider, service_name, region, amount, currency, period_date). |
| `aws_cost_details` / `gcp_cost_details` / `azure_cost_details` | Provider-specific cost extras — AWS instance_type; GCP machine_type + zone + `is_estimated` flag; Azure VM size + meter category/subcategory + subscription + resource group. |
| `cloud_metrics` | EAV time-series metrics (provider, resource_id, metric_name, metric_value, metric_unit, timestamp). Append-only with unique constraint for idempotent upserts. |
| `aws_metric_details` / `gcp_metric_details` / `azure_metric_details` | Provider-specific metric context (AWS namespace/dimensions/stat; GCP metric type/aligner/resource labels; Azure metric namespace/resource URI/dimensions/period/aggregation). |
| `cloud_alerts` | Generic alert rows (provider, alert_id, name, state, severity, region, is_resolved). |
| `aws_alert_details` / `gcp_alert_details` / `azure_alert_details` | Provider-specific alert extras — AWS metric/threshold/dimensions; GCP combiner/conditions/documentation; Azure rule_id/enabled/metric namespace+name/operator/threshold/severity/scopes/description. |

## Project Structure

```
server/
├── alembic/                   # Migration scripts
├── app/
│   ├── main.py                # FastAPI app, lifespan, router registration
│   ├── config.py              # Pydantic Settings (loads ../../.env)
│   ├── api/
│   │   ├── middleware.py      # CORS configuration
│   │   ├── dependencies.py   # JWT auth dependency
│   │   └── routes/
│   │       ├── auth.py        # /signin, /auth/login, /auth/password
│   │       ├── signup.py      # /signup, /signup/{user_id}
│   │       ├── users.py       # /users
│   │       ├── chat.py        # /chat (delegates to MCP agent)
│   │       ├── config.py      # /configure/{provider}
│   │       └── dashboard.py   # /dashboard, /dashboard/refresh
│   ├── constants/
│   │   ├── aws_permissions.py    # All required IAM actions
│   │   └── azure_permissions.py  # Required Azure built-in RBAC roles
│   ├── db/
│   │   ├── engine.py          # Async engine
│   │   ├── session.py         # Session factory + get_db dependency
│   │   └── encryption.py      # Fernet encrypt/decrypt helpers
│   ├── models/                # SQLAlchemy models (generic cloud_* + aws/gcp/azure detail tables)
│   ├── providers/             # CloudProvider strategy pattern
│   │   ├── base.py            # Abstract interface (discover_regions / collect_resources / collect_costs / collect_metrics / collect_alerts)
│   │   ├── registry.py        # Provider registry (get_provider / register_provider)
│   │   ├── aws/ec2_provider.py
│   │   ├── gcp/gce_provider.py
│   │   └── azure/azure_provider.py  # Live azure-mgmt-* SDK calls across all discovered subscriptions
│   ├── schemas/               # Pydantic request/response models
│   ├── services/
│   │   ├── auth_service.py
│   │   ├── config_service.py      # STS AssumeRole (AWS) + service-account validation (GCP) + live Service Principal + subscription auto-discovery (Azure)
│   │   ├── collector_service.py   # Orchestration, background refresh, upsert helpers
│   │   ├── dashboard_service.py   # Provider-scoped aggregation queries
│   │   └── chat_service.py        # Fetches per-user creds for every provider and hands them to the unified MCP agent
│   └── utils/                 # JWT, password hashing
└── requirements.txt
```

## Credential Flow

### AWS

1. **Save config** — User submits a Role ARN via the frontend. `config_service` calls `STS AssumeRole` with CloudSense's own AWS credentials, validating both the ARN and the generated External ID.
2. **Store** — Temporary credentials (AccessKeyId, SecretAccessKey, SessionToken, Expiration) are Fernet-encrypted and stored in `cloud_configurations.credentials_encrypted`.
3. **Dashboard refresh** — `collector_service.ensure_fresh_credentials()` decrypts the blob and, if within 5 min of expiry, re-assumes the role and re-encrypts in place. Decrypted credentials are handed to `AWSProvider` for boto3.
4. **Chat** — `chat_service.send_message()` fetches decrypted credentials and passes them as tool arguments to the MCP agent; the MCP server never sees CloudSense's own IAM user.

### GCP

1. **Save config** — User pastes a service-account JSON blob. `config_service._parse_gcp_service_account()` validates the required fields (`type=service_account`, `project_id`, `private_key`, `client_email`) and then makes a live `compute.regions.list` call using `google-auth` + `google-cloud-compute` to prove the key actually works on the target project.
2. **Store** — The parsed dict is JSON-serialised and Fernet-encrypted into `cloud_configurations.credentials_encrypted`. No expiration is stored — the `google-auth` library refreshes its own short-lived OAuth tokens in-process per SDK client.
3. **Dashboard refresh** — `GCPProvider` decrypts the blob once at the start of a collection cycle and reuses the same `service_account.Credentials` object across Compute + Monitoring + AlertPolicy clients.

### Azure

1. **Save config** — User submits Tenant ID, Client ID, Client Secret, and an optional Subscription ID via the frontend. `config_service._validate_azure_credentials_live()` builds a `ClientSecretCredential`, requests an ARM token via `azure-identity`, and enumerates accessible subscriptions via `azure-mgmt-subscription` to prove the SP actually works. If `subscriptionId` is supplied, its presence in the result is verified; if not, every discovered subscription ID is stashed in the credentials dict under `subscriptionIds` for fan-out.
2. **Store** — The credentials dict (`tenantId`, `clientId`, `clientSecret`, `subscriptionId`, `subscriptionIds`) is JSON-serialised and Fernet-encrypted into `cloud_configurations.credentials_encrypted`. No expiration is stored — `azure-identity` refreshes its own OAuth tokens in-process per SDK client.
3. **Dashboard refresh** — `AzureProvider` decrypts the blob and uses `azure-mgmt-compute` (VM inventory per subscription), `azure-mgmt-monitor` (platform metrics + guest memory best-effort + metric alerts), and `azure-mgmt-costmanagement` (actual daily cost per VM) to populate the generic `cloud_*` tables plus the `azure_*_detail` sibling tables.
4. **Chat** — `chat_service._fetch_azure_credentials()` decrypts and returns the stored SP credentials, which are forwarded to the Azure MCP server on port 8002 for live SDK calls.

## Azure MCP Integration

The Azure MCP server runs on **port 8002** and exposes four tools:

| Tool | Auth | Description |
|------|------|-------------|
| `get_azure_pricing` | None (public API) | Live retail pricing from `prices.azure.com` |
| `list_azure_vms` | Required | Live VM inventory across every accessible subscription (`azure-mgmt-compute`) |
| `get_azure_billing` | Required | Actual-cost breakdown by service/day via the Cost Management API |
| `get_azure_cost_forecast` | Required | Cost Management forecast endpoint with a linear-extrapolation fallback |

> **Note:** The earlier `get_azure_billing_anomalies` tool was removed — Azure has no native anomaly endpoint, and synthesising numbers misled the LLM. Real anomaly detection happens on the billing data already surfaced by `get_azure_billing`.

Start the standalone Azure MCP server:

```bash
cd MCP/MCP-server
.venv/bin/python3 azure_provider/azure_main.py   # listens on port 8002
```

> The directory is called `azure_provider/` (not `azure/`) to avoid shadowing the Azure SDK's top-level `azure` namespace package. Renaming it back would cause `ModuleNotFoundError: No module named 'azure.core'` at import time.

The `/chat` endpoint automatically includes Azure tools when the user has an active Azure configuration in the database. Azure credentials passed to `run_unified_agent()`:

```json
{
  "tenantId": "...",
  "clientId": "...",
  "clientSecret": "...",
  "subscriptionId": "optional",
  "subscriptionIds": ["sub-1", "sub-2"]
}
```
