# CloudSense AI

An intelligent multi-cloud management platform that provides unified billing analytics, resource monitoring, utilisation tracking, and an AI-powered chat assistant — all through a modern web interface.

## Features

### AI Chat Assistant
- Natural-language interface to query cloud resources, billing, and optimisation recommendations.
- **Unified agent**: a single Cerebras-powered agentic loop sees tools from every running MCP server (AWS :8000, GCP :8001, Azure :8002) at once and picks the right tool based on the user's question — no manual provider toggle needed.
- Per-user credentials for every configured provider are decrypted from the database and injected into each tool call, so the LLM never sees raw secrets.

### Multi-Cloud Configuration
- Store encrypted credentials for **AWS**, **GCP**, and **Azure**.
- AWS uses **STS AssumeRole** — users provide a Role ARN and receive a pre-generated External ID. Temporary credentials are Fernet-encrypted at rest and auto-refreshed on expiry.
- GCP uses a **service-account JSON** key pasted into the config form — validated both structurally and with a live Compute Engine `list-regions` call before storing, then Fernet-encrypted.
- Azure uses a **Service Principal** (`tenantId`, `clientId`, `clientSecret`, optional `subscriptionId`) — validated against Azure AD with a live token exchange, and when `subscriptionId` is left empty CloudSense auto-discovers every subscription the SP can read. Secrets are Fernet-encrypted at rest.
- Expandable **Permissions Viewer** in the config form shows the exact IAM policy (AWS), predefined roles (GCP), or built-in RBAC roles (Azure) each provider needs.

### Real-Time Dashboard
- **Per-provider dashboards** — an expandable **Dashboards** group in the sidebar shows one sub-link per successfully-configured provider (e.g. **AWS**, **GCP**, **Azure**). Providers without verified credentials are hidden. Each dashboard is styled with the provider's brand colour.
- **Billing trend** — line chart showing cost over configurable time ranges (7d / 30d / 90d).
- **Cost by instance/machine type** — donut chart per provider (AWS instance types / GCP machine types / Azure VM sizes).
- **Utilisation trend** — grouped bar chart for CPU, memory, and network averages.
- **Resource overview** — table of running/stopped counts, utilisation %, and cost per resource type.
- **Metric cards** — total resources, monthly cost, active alerts, average utilisation.
- Filter by **time range**, **service**, and **region** — the currently-selected provider bounds all queries server-side.
- GCP costs are **estimated** from running-inventory × on-demand hourly SKU rates.
- Azure costs are **actual** — pulled from the Cost Management API at `Daily` granularity and grouped by VM (one `cloud_costs` row per VM per day).
- One-click **Refresh** triggers a non-blocking background collection for the active provider; the UI polls `/dashboard/status` and auto-reloads when the sync finishes.

### User Management & Auth
- JWT-based authentication with automatic token expiry and client-side auto-logout.
- Self-registration (signup) and admin-only user creation.
- Role-based access: **Admin** and **Viewer**.
- IDOR protection on profile updates; role escalation prevented.

### Security
- Encryption key and secret key validated at startup (required in production).
- CORS locked to explicit origins, methods, and headers in production.
- Pydantic validation with size limits on all request schemas.

---

## Architecture

```
┌──────────────────┐        ┌────────────────────────────────────────────┐       ┌────────────────┐
│   React Client   │◄──────►│              FastAPI Backend                │◄─────►│ PostgreSQL 16  │
│   (Vite + SPA)   │  HTTP  │                                             │       │ (Docker local) │
└──────────────────┘        │  ┌───────────────────────────────────────┐ │       └────────────────┘
                             │  │   Unified MCP Agent (Cerebras)        │ │
                             │  │   Sees all tools at once, picks one   │ │
                             │  └──┬─────────────┬─────────────┬────────┘ │
                             │     │             │             │          │
                             └─────┼─────────────┼─────────────┼──────────┘
                                   │             │             │
                       ┌───────────▼──┐  ┌───────▼──────┐  ┌───▼───────────┐
                       │  AWS MCP     │  │  GCP MCP     │  │  Azure MCP    │
                       │  Server:8000 │  │  Server:8001 │  │  Server:8002  │
                       │  (boto3)     │  │ (google-SDK) │  │  (azure-SDK)  │
                       └──────────────┘  └──────────────┘  └───────────────┘
```

**Chat flow (unified agent):**
1. User types a natural-language query in the chat UI (no provider selection required).
2. The FastAPI backend fetches the user's DB-stored credentials for every configured provider (AWS, GCP, Azure).
3. It starts a single agentic loop (`MCPDispatcher` + `llm_tool_registry.run_unified_agent`) that connects to every running MCP server and registers all tools.
4. The LLM picks tools across providers as needed — e.g. `list_aws_ec2_instances`, `list_gcp_compute_instances`, `list_azure_vms` — and the dispatcher injects the matching per-user credentials at call time.
5. The loop returns a markdown response assembled from the tool outputs.

**Credential flow (AWS):**
1. User provides a **Role ARN** in the frontend config form (External ID is auto-generated and shown read-only).
2. The FastAPI backend calls **STS AssumeRole** using CloudSense's own AWS credentials.
3. Temporary credentials are **Fernet-encrypted and stored** in `cloud_configurations.credentials_encrypted`.
4. On dashboard refresh, credentials are decrypted; if within 5 min of expiry, they are re-assumed before any SDK call.
5. On chat queries, the backend fetches the user's credentials from the DB and **passes them as tool arguments** to the MCP server.

**Credential flow (GCP):**
1. User pastes a **service-account JSON** key into the GCP config form.
2. The backend validates the JSON structure and makes a live `compute.regions.list` call to verify it works.
3. The full JSON dict is Fernet-encrypted and stored in `cloud_configurations.credentials_encrypted`.

**Credential flow (Azure):**
1. User enters **tenant ID**, **client ID**, **client secret**, and an optional **subscription ID** in the Azure config form.
2. The backend builds a `ClientSecretCredential`, requests an ARM token via `azure-identity`, and lists subscriptions via `azure-mgmt-subscription` to verify the Service Principal works.
3. If the user left `subscriptionId` empty, the discovered subscription IDs are stored alongside the SP secrets so the collector and MCP tools fan out across all of them.
4. The credentials dict (`tenantId`, `clientId`, `clientSecret`, `subscriptionId`, `subscriptionIds`) is Fernet-encrypted and stored in `cloud_configurations.credentials_encrypted`.

### Project Structure

```
cloudsense/
├── .env                         # Single source of truth for all env vars
├── .env.example                 # Template for .env
├── .gitignore
├── README.md                    # This file
├── client/                      # React frontend (Vite)
│   └── src/
│       ├── components/          # ConfigForm (with IAM PolicyViewer), charts, etc.
│       ├── constants/           # Route paths, provider config, filter options
│       ├── context/             # AuthContext, AppContext, ThemeContext
│       ├── pages/               # Login, Signup, Chat, Configuration, Dashboard, Profile
│       ├── services/            # API service modules (auth, chat, config, dashboard)
│       └── utils/               # Validators, storage, token helpers
├── server/                      # Python FastAPI backend
│   ├── alembic/                 # Database migrations
│   ├── app/
│   │   ├── api/routes/          # auth, signup, users, config, chat, dashboard
│   │   ├── constants/           # aws_permissions.py, azure_permissions.py
│   │   ├── db/                  # SQLAlchemy engine, session, encryption helpers
│   │   ├── models/              # User, CloudConfiguration, cloud_* + per-provider detail models (aws/gcp/azure)
│   │   ├── providers/           # CloudProvider interface + aws/ + gcp/ + azure/
│   │   ├── schemas/             # Pydantic request/response models
│   │   ├── services/
│   │   │   ├── chat_service.py  # Fetches all-provider credentials → unified MCP agent
│   │   │   ├── auth_service.py
│   │   │   ├── config_service.py
│   │   │   ├── collector_service.py
│   │   │   └── dashboard_service.py
│   │   └── config.py            # Settings (loads ../../.env)
│   └── requirements.txt
└── MCP/
    ├── MCP-server/
    │   ├── aws/
    │   │   ├── aws_main.py      # AWS MCP server entry point (port 8000)
    │   │   └── tools.py         # CloudWatch, EC2, Cost Explorer tools
    │   ├── gcp/
    │   │   ├── gcp_main.py      # GCP MCP server entry point (port 8001)
    │   │   └── tools.py         # Compute Engine, Cloud Billing, Monitoring tools
    │   ├── azure_provider/      # Azure MCP server (directory renamed from azure/ to avoid
    │   │   ├── azure_main.py    # shadowing the azure-* SDK namespace package — port 8002)
    │   │   ├── tools.py         # Retail pricing, VM inventory, Cost Management, forecast
    │   │   ├── azure_common.py  # ClientSecretCredential resolver + subscription helpers
    │   │   └── models.py        # Pydantic response models
    │   └── core/                # Shared utils (auth, logging, models)
    └── MCP-client/
        ├── llm_tool_registry.py # Shared: Cerebras client, tool format, unified agent loop
        ├── mcp_dispatcher.py    # Multi-provider dispatcher used by run_unified_agent
        ├── aws/
        │   └── client.py        # AWS executor → port 8000
        ├── gcp/
        │   └── client.py        # GCP executor → port 8001
        └── azure_client/        # Renamed from azure/ for the same SDK-namespace reason
            └── client.py        # Azure executor → port 8002
```

---

## Prerequisites

| Tool | Version | Notes |
|------|---------|-------|
| Node.js | >= 18 | For the React frontend |
| Python | >= 3.11 | For the backend and MCP servers |
| Docker | Any recent | For running local PostgreSQL |

---

## Installation & Local Setup

> **All commands are run from the `cloudsense/` project root unless otherwise noted.**

### 1. Clone the repository

```bash
git clone <repository-url>
cd cloudsense
```

### 2. Start PostgreSQL (Docker)

```bash
docker run -d \
  --name cloudsense-postgres \
  -e POSTGRES_USER=cloudsense \
  -e POSTGRES_PASSWORD=cloudsense123 \
  -e POSTGRES_DB=cloudsense \
  -p 5432:5432 \
  -v cloudsense_pgdata:/var/lib/postgresql/data \
  postgres:16-alpine
```

Verify:
```bash
docker exec cloudsense-postgres pg_isready -U cloudsense
```

**Day-to-day commands:**

| Action | Command |
|--------|---------|
| Stop | `docker stop cloudsense-postgres` |
| Start again | `docker start cloudsense-postgres` |
| Reset (wipe data) | `docker rm -f cloudsense-postgres && docker volume rm cloudsense_pgdata` then re-run `docker run` |

### 3. Configure environment variables

```bash
cp .env.example .env
```

Open `.env` and fill in the required values:

| Variable | Required | Description |
|----------|----------|-------------|
| `DATABASE_URL` | **Yes** | PostgreSQL async connection string. Default: `postgresql+asyncpg://cloudsense:cloudsense123@localhost:5432/cloudsense` |
| `ENCRYPTION_KEY` | **Yes** | Fernet key. Generate: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` |
| `CEREBRAS_API_KEY` | **Yes** | Powers both the LLM router and the chat agent. Get one at https://cloud.cerebras.ai/ |
| `AWS_ACCESS_KEY_ID` | **Yes** | CloudSense's own AWS IAM key (used for STS AssumeRole) |
| `AWS_SECRET_ACCESS_KEY` | **Yes** | Corresponding secret key |
| `AWS_REGION` | No | Default region (`ap-south-1`) |
| `SECRET_KEY` | Prod | JWT signing key — must change in production |
| `APP_ENV` | No | `development` (default) or `production` |

> **GCP user credentials** are never in `.env` — each user pastes their own service-account JSON in the Configuration page.

### 4. Backend setup

```bash
cd server
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate

pip install -r requirements.txt

# Apply database migrations
alembic upgrade head

# Start the backend on port 8010
uvicorn app.main:app --reload --port 8010
```

In development mode, the server seeds one admin user automatically:
- **Email:** `admin@cloudsense.ai`
- **Password:** `password123`

### 5. MCP server setup

The project uses **three separate MCP servers** — AWS (port 8000), GCP (port 8001), and Azure (port 8002). Open three terminal tabs and run each from the `MCP/MCP-server/` directory:

**Terminal A — AWS MCP server (port 8000):**
```bash
cd MCP/MCP-server
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# PYTHONPATH=. is required so the server can resolve its own subpackages
PYTHONPATH=. python aws/aws_main.py
```

**Terminal B — GCP MCP server (port 8001):**
```bash
cd MCP/MCP-server
source .venv/bin/activate        # reuse the same venv

PYTHONPATH=. python gcp/gcp_main.py
```

**Terminal C — Azure MCP server (port 8002):**
```bash
cd MCP/MCP-server
source .venv/bin/activate        # reuse the same venv

PYTHONPATH=. python azure_provider/azure_main.py
```

> **Windows note:** Replace `PYTHONPATH=.` with `set PYTHONPATH=.` (cmd) or `$env:PYTHONPATH="."` (PowerShell) before the python command.

> **Why `azure_provider/` and `azure_client/` instead of `azure/`?**
> The Azure Python SDK ships as a PEP-420 namespace package called `azure` (providing `azure.identity`, `azure.mgmt.compute`, etc.). If the MCP folder were also called `azure/` and had an `__init__.py`, Python's import machinery would treat it as a regular package and **shadow the SDK** — every `from azure.* import ...` call inside the backend would fail with `ModuleNotFoundError: No module named 'azure.core'`. The directories are therefore named `azure_provider` (server) and `azure_client` (client). **Do not rename them back to `azure/`.**

### 6. Frontend setup

```bash
cd client
npm install
npm run dev
```

The client starts at **http://localhost:3000**.

---

## Running All Servers (Quick Reference)

Open **5 terminal tabs** from the project root:

| Tab | Directory | Command |
|-----|-----------|---------|
| 1 — Backend | `server/` | `source .venv/bin/activate && uvicorn app.main:app --reload --port 8010` |
| 2 — AWS MCP | `MCP/MCP-server/` | `source .venv/bin/activate && PYTHONPATH=. python aws/aws_main.py` |
| 3 — GCP MCP | `MCP/MCP-server/` | `source .venv/bin/activate && PYTHONPATH=. python gcp/gcp_main.py` |
| 4 — Azure MCP | `MCP/MCP-server/` | `source .venv/bin/activate && PYTHONPATH=. python azure_provider/azure_main.py` |
| 5 — Frontend | `client/` | `npm run dev` |

---

## Service Ports

| Service | Port | URL |
|---------|------|-----|
| Frontend (Vite dev server) | `3000` | http://localhost:3000 |
| Backend (FastAPI) | `8010` | http://localhost:8010 |
| AWS MCP server (FastMCP) | `8000` | http://localhost:8000/mcp |
| GCP MCP server (FastMCP) | `8001` | http://localhost:8001/mcp |
| Azure MCP server (FastMCP) | `8002` | http://localhost:8002/mcp |
| PostgreSQL | `5432` | `postgresql://cloudsense@localhost:5432/cloudsense` |

The frontend proxies all `/api` requests to `http://localhost:8010` (configured in `client/vite.config.js`).

---

## Using the App in a Browser

1. Navigate to **http://localhost:3000**
2. Sign in with `admin@cloudsense.ai` / `password123`
3. Go to **Configuration** → add your AWS Role ARN, GCP service-account JSON, and/or Azure Service Principal
4. Go to **Chat** — type any natural-language question about your cloud:
   - `"List my running EC2 instances"` → picks the AWS `list_aws_ec2_instances` tool
   - `"Show my GCP billing breakdown this month"` → picks the GCP billing tool
   - `"How much did I spend on Azure VMs last week?"` → picks the Azure `get_azure_billing` tool
   - The unified agent has visibility into tools from every running MCP server and picks per tool call; no provider selection needed
5. Go to **Dashboard** → select AWS, GCP, or Azure to view billing trends, resource utilisation, and metrics

---

## Required Cloud Permissions

### AWS — IAM Policy

The role assumed by CloudSense needs these read-only actions:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "CloudSenseReadOnly",
      "Effect": "Allow",
      "Action": [
        "ec2:DescribeRegions",
        "ec2:DescribeInstances",
        "cloudwatch:GetMetricData",
        "cloudwatch:DescribeAlarms",
        "ce:GetCostAndUsage",
        "ce:GetCostForecast",
        "ce:GetDimensionValues",
        "ce:GetCostCategories",
        "ce:GetAnomalies"
      ],
      "Resource": "*"
    }
  ]
}
```

### GCP — Service Account Roles

| Role | Purpose |
|------|---------|
| `roles/compute.viewer` | List VM instances |
| `roles/monitoring.viewer` | Read Cloud Monitoring time-series |
| `roles/monitoring.alertPolicyViewer` | List alert policies |
| `roles/billing.viewer` | Read billing data |

### Azure — Service Principal Roles

Grant the app registration these **built-in roles at subscription scope** (one per subscription you want CloudSense to read). No additional Microsoft Graph permissions are required — CloudSense only talks to ARM and the Cost Management API.

| Role | Purpose |
|------|---------|
| `Reader` | List subscriptions, locations, VMs, metric alert rules |
| `Monitoring Reader` | Read Azure Monitor platform + guest metrics (CPU, Network In/Out, memory where available) |
| `Cost Management Reader` | Query the Cost Management API for per-VM daily actual costs |

Auto-discovery of subscriptions (leaving the Subscription ID field empty in the UI) requires the SP to have `Reader` on every subscription you want included.

All three policies are also viewable in-app — click **"View required permissions"** or **"View required Azure roles"** on the respective provider card in the Configuration page.

---

## API Reference

All endpoints are prefixed with `/api`.

### Authentication

| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| POST | `/api/signin` | No | Sign in — returns `{ token, id, name, email, role }` |
| POST | `/api/signup` | No | Create a new account |
| POST | `/api/auth/login` | No | Alias for signin |
| PUT | `/api/auth/password` | Yes | Change password |

### Chat

| Method | Endpoint | Auth | Body | Description |
|--------|----------|------|------|-------------|
| POST | `/api/chat` | Yes | `{ "message": "..." }` | Send a query — provider is auto-detected by the LLM router |

**Request body:**
```json
{ "message": "list my EC2 instances in ap-south-1" }
```

**Response:**
```json
{
  "id": "ai-1776712067793",
  "role": "assistant",
  "content": "## EC2 Instances\n...",
  "timestamp": "2026-04-21T00:07:47Z"
}
```

### Cloud Configuration

| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| GET | `/api/configurations` | Yes | List all configured providers (credentials redacted) |
| POST | `/api/configure/{provider}` | Yes | Save provider credentials |
| GET | `/api/configure/{provider}` | Yes | Get provider config (credentials redacted) |
| PUT | `/api/configure/{provider}` | Yes | Update provider credentials |

### Dashboard

| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| GET | `/api/dashboard?provider=aws\|gcp\|azure&timeRange=30d` | Yes | Get aggregated dashboard data |
| POST | `/api/dashboard/refresh?provider=aws\|gcp\|azure` | Yes | Trigger background collection (returns 202) |
| GET | `/api/dashboard/status?provider=aws\|gcp\|azure` | Yes | Poll refresh status (`idle` / `in_progress` / `completed` / `failed`) |

---

## Tech Stack

### Frontend
- **React 19** with Vite
- **React Router v7** (SPA routing, protected/public routes)
- **Recharts** (charts and data visualisation)
- **Axios** (HTTP client with JWT interceptors)
- **Lucide React** (icons)

### Backend
- **FastAPI** (async Python web framework)
- **SQLAlchemy 2.0** (async ORM with asyncpg)
- **Alembic** (database migrations)
- **PostgreSQL 16**
- **boto3** (AWS SDK — EC2, CloudWatch, Cost Explorer, STS)
- **google-cloud-compute / google-cloud-monitoring / google-cloud-billing / google-auth** (GCP SDKs)
- **azure-identity / azure-mgmt-compute / azure-mgmt-subscription / azure-mgmt-monitor / azure-mgmt-costmanagement** (Azure SDKs)
- **cryptography** (Fernet encryption for credentials at rest)

### AI / MCP Agent
- **Cerebras Cloud** (LLaMA 3.1-8B) — powers the unified agentic chat loop (tool calling).
- **FastMCP** — three HTTP MCP servers (AWS on :8000, GCP on :8001, Azure on :8002) and matching clients.
- **Unified agent** (`llm_tool_registry.run_unified_agent`) — one dispatcher, all tools visible at once, per-user credentials injected per tool call.

---

## Extending to a New Cloud Provider

1. **MCP Server** — create `MCP/MCP-server/<provider_dir>/<provider>_main.py` (choose a new port) and implement the tools.  
   ⚠️ If the provider's Python SDK uses a top-level namespace package (e.g. `azure`, `google`, `aws-cdk`), **do not** name the directory after that namespace — it will shadow the SDK. Use a distinct name such as `azure_provider/`, `gcp_server/`, etc.
2. **MCP Client** — implement `MCP/MCP-client/<provider_client>/client.py` exposing `provider`, `connect`, `disconnect`, `list_tools`, and `call_tool`. Same naming caveat as above.
3. **Dispatcher** — add the new client to `MCPDispatcher` in `MCP/MCP-client/mcp_dispatcher.py` and to the provider list in `llm_tool_registry.run_unified_agent`.
4. **Credentials** — add `_fetch_<provider>_credentials()` to `server/app/services/chat_service.py` and include its result in `_fetch_all_credentials()`.
5. **Collector + models** — add a `CloudProvider` subclass under `server/app/providers/<provider>/`, a detail-table model, and an Alembic migration.

---

## Production Considerations

- Set `APP_ENV=production` — disables auto user seeding.
- Set a strong, unique `SECRET_KEY` (the app refuses to start with the default).
- Set a stable `ENCRYPTION_KEY` — if lost, encrypted credentials cannot be recovered.
- Run `alembic upgrade head` for schema migrations.
- Use a process manager (gunicorn + uvicorn workers) for the backend.
- Run MCP servers as systemd services or Docker containers with `PYTHONPATH` set.

---

## License

Private — All rights reserved.



## Database related-
# List all tables
docker exec -it cloudsense-postgres psql -U cloudsense -d cloudsense -c "\dt"

# See data from a specific table (e.g. token_usage)
docker exec -it cloudsense-postgres psql -U cloudsense -d cloudsense -c "SELECT * FROM token_usage LIMIT 10;"



# s3 file command
python s3_compliance_fetcher.py --buckets my-bucket-1 my-bucket-2
