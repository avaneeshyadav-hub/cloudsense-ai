"""Azure RBAC roles required by CloudSense (dashboard + MCP tools).

CloudSense's service principal performs read-only calls against Compute,
Azure Monitor, and Cost Management. Granting the three built-in roles below
at subscription scope is the simplest configuration that covers every API
the backend collector and the MCP tools call today.
"""

AZURE_REQUIRED_ROLES = [
    {
        "role": "Reader",
        "purpose": "List subscriptions, locations, virtual machines, and metric alert rules",
    },
    {
        "role": "Monitoring Reader",
        "purpose": "Read Azure Monitor platform and guest metrics for CPU, network, and memory",
    },
    {
        "role": "Cost Management Reader",
        "purpose": "Query the Cost Management API for daily per-VM cost breakdowns",
    },
]
