"""Quick test: call all 5 GCP tools and print their JSON output."""
import asyncio
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
load_dotenv(Path(__file__).parent / ".env")

sa_key = os.getenv("GCP_SERVICE_ACCOUNT_KEY")
if sa_key and not os.getenv("GCP_SERVICE_ACCOUNT_JSON"):
    os.environ["GCP_SERVICE_ACCOUNT_JSON"] = sa_key

sys.path.insert(0, str(Path(__file__).parent))

from gcp.tools import GCPTools

tools = GCPTools()

TODAY = "2025-04-22"
PAST  = "2025-01-01"


async def run():
    sep = "\n" + "=" * 70 + "\n"

    print(sep + "TOOL: list_compute_instances")
    out = await tools.list_compute_instances()
    print(json.dumps(json.loads(out), indent=2))

    print(sep + "TOOL: get_billing_data")
    out = await tools.get_billing_data(start_date=PAST, end_date=TODAY, group_by_service=True)
    print(json.dumps(json.loads(out), indent=2))

    print(sep + "TOOL: get_monitoring_metric")
    out = await tools.get_monitoring_metric(
        metric_type="compute.googleapis.com/instance/cpu/utilization",
        resource_type="gce_instance",
        minutes_back=60,
        aggregation="MEAN",
    )
    data = json.loads(out)
    # Truncate points for readability
    for ts in data.get("time_series", []):
        ts["points"] = ts["points"][:5]
    print(json.dumps(data, indent=2))

    print(sep + "TOOL: get_cost_forecast_gcp")
    out = await tools.get_cost_forecast(forecast_days=30, confidence_level=80)
    print(json.dumps(json.loads(out), indent=2))

    print(sep + "TOOL: get_billing_anomalies")
    out = await tools.get_billing_anomalies(start_date=PAST, end_date=TODAY, threshold_pct=20.0)
    print(json.dumps(json.loads(out), indent=2))


asyncio.run(run())
