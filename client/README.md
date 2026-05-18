# CloudSense AI

An intelligent cloud management platform that provides AI-powered insights, resource monitoring, and cost optimization across multiple cloud providers.

## Overview

CloudSense AI is a modern single-page application built to simplify multi-cloud infrastructure management. It combines a conversational AI assistant with real-time dashboards and unified configuration management, enabling teams to monitor resources, track billing, and optimize cloud spend from a single pane of glass.

## Features

### AI Chat Assistant
- Natural language interface for querying cloud resources, billing, and optimization recommendations
- Context-aware responses covering EC2, S3, RDS, Lambda, and more
- Persistent conversation history within a session

### Multi-Cloud Configuration
- Unified credential management for **AWS**, **GCP**, and **Azure**
- AWS uses a Role ARN + auto-generated External ID; GCP uses a pasted service-account JSON (textarea input with structure + live-API validation on save); Azure uses a Service Principal (`tenantId` / `clientId` / `clientSecret`) with an optional Subscription ID (leave blank to auto-discover every subscription the SP can read)
- Expandable **Permissions Viewer** inside each provider card shows the exact IAM policy (AWS), predefined roles (GCP), or built-in RBAC roles (Azure) the account needs
- Visual status indicators — each provider card shows configured / verified state

### Real-Time Dashboard
- **Per-provider dashboards** — the sidebar shows an expandable **Dashboards** group with one sub-link per verified provider (`AWS`, `GCP`, `Azure`). Unconfigured providers are hidden entirely; if no provider is configured, the whole group disappears.
- Each dashboard is keyed by provider so switching between tabs fully remounts the page — filters, data, and polling state reset cleanly.
- **Billing Trend** — Line chart in the active provider's brand colour
- **Cost by Instance/Machine Type / VM Size** — Donut chart (AWS instance types / GCP machine types / Azure VM sizes)
- **Resource Utilization** — Bar chart showing CPU, memory, and network trends
- **Resource Overview** — Table with running/stopped counts, utilization bars, and per-type costs
- Filterable by time range, service, and region (options are provider-aware)
- One-click **Refresh** kicks off a non-blocking backend sync and polls `/dashboard/status` until it finishes

### User Management
- Secure authentication (login / signup)
- Role-based user profiles (Admin, Viewer)
- Password management with validation
- Session persistence via local storage

### Dark / Light Mode
- System-preference-aware theme detection on first visit
- Manual toggle in the sidebar
- Consistent theming across all pages via CSS custom properties
- Smooth transitions between themes

## Use Cases

| Scenario | How CloudSense AI Helps |
|----------|------------------------|
| **Cost Monitoring** | Track billing trends and identify top-spending services at a glance |
| **Resource Auditing** | Query the AI to find underutilized or idle resources across regions |
| **Multi-Cloud Ops** | Manage AWS, GCP, and Azure credentials in one place |
| **Incident Triage** | Ask the AI about resource status and utilization to quickly assess impact |
| **Team Onboarding** | New team members get instant answers about infrastructure without needing CLI access |

## Technical Stack

| Layer | Technology |
|-------|-----------|
| **Framework** | React 19 |
| **Build Tool** | Vite 8 |
| **Routing** | React Router v7 |
| **Styling** | Tailwind CSS v4 with CSS custom properties |
| **Charts** | Recharts |
| **Icons** | Lucide React |
| **HTTP Client** | Axios |
| **Notifications** | React Hot Toast |
| **State Management** | React Context API (Auth, App, Theme) |
| **Linting** | ESLint |

## Project Structure

```
src/
├── components/        # Reusable UI components (Logo, ChatMessage, Modal, etc.)
├── constants/         # Route definitions, provider configs, filter options
├── context/           # React Contexts (AuthContext, AppContext, ThemeContext)
├── data/              # Static JSON fixtures (users, dashboard, chat)
├── hooks/             # Custom hooks (useAsync, useForm)
├── layouts/           # MainLayout and Sidebar
├── pages/             # Route-level pages (Chat, Configuration, Dashboard, Profile, Login, Signup)
├── routes/            # AppRoutes, ProtectedRoute, PublicRoute
├── services/          # API service layers (auth, chat, config, dashboard)
└── utils/             # Helpers (storage, validators, chatMatcher)
```

## Pre-requisites

### System Requirements

| Tool | Minimum Version | Check Command |
|------|----------------|---------------|
| **Node.js** | 18+ | `node -v` |
| **npm** | 9+ | `npm -v` |
| **Git** | 2.30+ | `git --version` |

> If you don't have Node.js installed, download it from [nodejs.org](https://nodejs.org/) (the LTS version includes npm).

### Project Setup

1. **Clone the repository**

   ```bash
   git clone <your-repo-url>
   cd cloudsense
   ```

2. **Install dependencies**

   ```bash
   npm install
   ```

   This reads `package.json` and `package-lock.json` to install the exact dependency versions into `node_modules/`.

3. **Start the development server**

   ```bash
   npm run dev
   ```

   The app will be available at `http://localhost:3000/` with hot module replacement — any code changes reflect instantly in the browser.

### Available Scripts

| Command | Description |
|---------|-------------|
| `npm run dev` | Start development server with hot-reload |
| `npm run build` | Create optimized production bundle in `dist/` |
| `npm run preview` | Serve the production build locally |
| `npm run lint` | Run ESLint to check for code issues |

### Production Build

```bash
npm run build && npm run preview
```

This builds the app into `dist/` and serves it locally so you can verify the production bundle before deployment.

### Notes for Contributors

- **Do NOT commit** `node_modules/` or `dist/` — they are in `.gitignore` and are regenerated locally.
- After pulling new changes, always run `npm install` in case dependencies have been updated.
- `package-lock.json` is committed to the repo to ensure consistent dependency versions across all machines.

### Demo Credentials

| Email | Password |
|-------|----------|
| admin@cloudsense.ai | password123 |
| demo@cloudsense.ai | demo1234 |

## License

This project is part of a hackathon submission and is provided as-is for demonstration purposes.
