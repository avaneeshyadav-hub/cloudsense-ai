"""AWS provider — collects EC2 resources, costs, metrics, and alarms via boto3."""

from __future__ import annotations

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import boto3

from app.providers.base import CloudProvider, CollectionResult

logger = logging.getLogger(__name__)

_MAX_REGION_WORKERS = 5
_METRIC_PERIOD = 3600  # 1-hour data points
_METRIC_STAT = "Average"

# Mapping of CloudWatch alarm states to normalised severity
_ALARM_SEVERITY: dict[str, str] = {
    "ALARM": "critical",
    "INSUFFICIENT_DATA": "warning",
    "OK": "info",
}


def _boto_client(service: str, credentials: dict, region: str = "us-east-1"):
    from botocore.config import Config as BotoConfig

    kwargs = {
        "service_name": service,
        "region_name": region,
        "aws_access_key_id": credentials["accessKeyId"],
        "aws_secret_access_key": credentials["secretAccessKey"],
        "config": BotoConfig(connect_timeout=10, read_timeout=30, retries={"max_attempts": 1}),
    }
    if credentials.get("sessionToken"):
        kwargs["aws_session_token"] = credentials["sessionToken"]
    return boto3.client(**kwargs)


def _tags_to_dict(tag_list: list[dict] | None) -> dict | None:
    if not tag_list:
        return None
    return {t["Key"]: t["Value"] for t in tag_list}


def _name_from_tags(tag_list: list[dict] | None) -> str | None:
    if not tag_list:
        return None
    for t in tag_list:
        if t["Key"] == "Name":
            return t["Value"]
    return None


class AWSProvider(CloudProvider):
    """Collects EC2-related data from AWS using boto3."""

    # ------------------------------------------------------------------
    # discover_regions
    # ------------------------------------------------------------------

    async def discover_regions(self, credentials: dict) -> list[str]:
        def _fetch():
            ec2 = _boto_client("ec2", credentials, "us-east-1")
            resp = ec2.describe_regions(
                Filters=[{"Name": "opt-in-status", "Values": ["opt-in-not-required", "opted-in"]}]
            )
            return [r["RegionName"] for r in resp["Regions"]]

        return await asyncio.to_thread(_fetch)

    # ------------------------------------------------------------------
    # collect_resources
    # ------------------------------------------------------------------

    async def collect_resources(
        self, credentials: dict, regions: list[str] | None = None
    ) -> CollectionResult:
        if regions is None:
            regions = await self.discover_regions(credentials)

        def _collect_region(region: str) -> tuple[list[dict], list[dict]]:
            ec2 = _boto_client("ec2", credentials, region)
            paginator = ec2.get_paginator("describe_instances")
            base, detail = [], []
            for page in paginator.paginate(
                Filters=[{
                    "Name": "instance-state-name",
                    "Values": ["running", "stopped", "pending", "stopping"],
                }]
            ):
                for reservation in page["Reservations"]:
                    for inst in reservation["Instances"]:
                        tags = inst.get("Tags")
                        base.append({
                            "provider": "aws",
                            "resource_type": "compute",
                            "resource_id": inst["InstanceId"],
                            "name": _name_from_tags(tags),
                            "region": region,
                            "state": inst["State"]["Name"],
                        })
                        detail.append({
                            "_resource_id": inst["InstanceId"],
                            "instance_type": inst["InstanceType"],
                            "availability_zone": inst["Placement"]["AvailabilityZone"],
                            "launch_time": inst.get("LaunchTime"),
                            "platform": inst.get("Platform", "linux"),
                            "vpc_id": inst.get("VpcId"),
                            "subnet_id": inst.get("SubnetId"),
                            "public_ip": inst.get("PublicIpAddress"),
                            "private_ip": inst.get("PrivateIpAddress"),
                            "image_id": inst.get("ImageId"),
                            "key_name": inst.get("KeyName"),
                            "tags": _tags_to_dict(tags),
                        })
            return base, detail

        loop = asyncio.get_running_loop()
        with ThreadPoolExecutor(max_workers=_MAX_REGION_WORKERS) as pool:
            futures = [loop.run_in_executor(pool, _collect_region, r) for r in regions]
            results = await asyncio.gather(*futures, return_exceptions=True)

        all_base, all_detail = [], []
        for result in results:
            if isinstance(result, Exception):
                logger.error("Error collecting EC2 resources: %s", result)
                continue
            base, detail = result
            all_base.extend(base)
            all_detail.extend(detail)

        return CollectionResult(base_records=all_base, detail_records=all_detail)

    # ------------------------------------------------------------------
    # collect_costs
    # ------------------------------------------------------------------

    async def collect_costs(self, credentials: dict, days: int = 90) -> CollectionResult:
        def _fetch():
            ce = _boto_client("ce", credentials, "us-east-1")
            end_date = date.today()
            start_date = end_date - timedelta(days=days)

            resp = ce.get_cost_and_usage(
                TimePeriod={"Start": start_date.isoformat(), "End": end_date.isoformat()},
                Granularity="DAILY",
                Filter={
                    "Dimensions": {
                        "Key": "SERVICE",
                        "Values": ["Amazon Elastic Compute Cloud - Compute"],
                    }
                },
                Metrics=["UnblendedCost"],
                GroupBy=[
                    {"Type": "DIMENSION", "Key": "REGION"},
                    {"Type": "DIMENSION", "Key": "INSTANCE_TYPE"},
                ],
            )

            base, detail = [], []
            for time_result in resp.get("ResultsByTime", []):
                period_date = date.fromisoformat(time_result["TimePeriod"]["Start"])
                for group in time_result.get("Groups", []):
                    keys = group["Keys"]
                    region = keys[0] if len(keys) > 0 else None
                    instance_type = keys[1] if len(keys) > 1 else None
                    amount_str = group["Metrics"]["UnblendedCost"]["Amount"]
                    currency = group["Metrics"]["UnblendedCost"].get("Unit", "USD")

                    base.append({
                        "provider": "aws",
                        "service_name": "Amazon Elastic Compute Cloud - Compute",
                        "resource_type": "compute",
                        "region": region,
                        "amount": Decimal(amount_str),
                        "currency": currency,
                        "period_date": period_date,
                    })
                    detail.append({
                        "_period_date": period_date,
                        "_region": region,
                        "instance_type": instance_type,
                        "usage_type": None,
                        "linked_account_id": None,
                    })
            return base, detail

        base, detail = await asyncio.to_thread(_fetch)
        return CollectionResult(base_records=base, detail_records=detail)

    # ------------------------------------------------------------------
    # collect_metrics
    # ------------------------------------------------------------------

    async def collect_metrics(
        self,
        credentials: dict,
        resource_ids_by_region: dict[str, list[str]],
        days: int = 7,
    ) -> CollectionResult:
        start_time = datetime.now(timezone.utc) - timedelta(days=days)
        end_time = datetime.now(timezone.utc)

        def _collect_region_metrics(region: str, instance_ids: list[str]) -> tuple[list[dict], list[dict]]:
            cw = _boto_client("cloudwatch", credentials, region)
            base, detail = [], []

            # Batch instances to avoid hitting GetMetricData query limit (500 metrics per call)
            batch_size = 50
            for batch_start in range(0, len(instance_ids), batch_size):
                batch = instance_ids[batch_start:batch_start + batch_size]
                queries = []
                id_map = {}  # query_id → (instance_id, metric_name, unit)

                for idx, iid in enumerate(batch):
                    safe = iid.replace("-", "_")
                    for metric_name, cw_metric, unit in [
                        ("cpu_utilization", "CPUUtilization", "percent"),
                        ("network_in", "NetworkIn", "bytes"),
                        ("network_out", "NetworkOut", "bytes"),
                    ]:
                        qid = f"{metric_name}_{safe}_{idx}"
                        id_map[qid] = (iid, metric_name, unit)
                        queries.append({
                            "Id": qid,
                            "MetricStat": {
                                "Metric": {
                                    "Namespace": "AWS/EC2",
                                    "MetricName": cw_metric,
                                    "Dimensions": [{"Name": "InstanceId", "Value": iid}],
                                },
                                "Period": _METRIC_PERIOD,
                                "Stat": _METRIC_STAT,
                            },
                        })

                    # Attempt memory from CWAgent (may not exist)
                    qid_mem = f"memory_{safe}_{idx}"
                    id_map[qid_mem] = (iid, "memory_utilization", "percent")
                    queries.append({
                        "Id": qid_mem,
                        "MetricStat": {
                            "Metric": {
                                "Namespace": "CWAgent",
                                "MetricName": "mem_used_percent",
                                "Dimensions": [{"Name": "InstanceId", "Value": iid}],
                            },
                            "Period": _METRIC_PERIOD,
                            "Stat": _METRIC_STAT,
                        },
                    })

                if not queries:
                    continue

                try:
                    resp = cw.get_metric_data(
                        MetricDataQueries=queries,
                        StartTime=start_time,
                        EndTime=end_time,
                    )
                except Exception as e:
                    logger.error("CloudWatch GetMetricData failed in %s: %s", region, e)
                    continue

                for result in resp.get("MetricDataResults", []):
                    qid = result["Id"]
                    if qid not in id_map:
                        continue
                    iid, metric_name, unit = id_map[qid]
                    namespace = "CWAgent" if metric_name == "memory_utilization" else "AWS/EC2"

                    for ts, val in zip(result["Timestamps"], result["Values"]):
                        base.append({
                            "provider": "aws",
                            "resource_id": iid,
                            "resource_type": "compute",
                            "region": region,
                            "metric_name": metric_name,
                            "metric_value": val,
                            "metric_unit": unit,
                            "timestamp": ts,
                        })
                        detail.append({
                            "_resource_id": iid,
                            "_timestamp": ts,
                            "_metric_name": metric_name,
                            "namespace": namespace,
                            "dimensions": [{"Name": "InstanceId", "Value": iid}],
                            "period": _METRIC_PERIOD,
                            "stat": _METRIC_STAT,
                        })

            return base, detail

        loop = asyncio.get_running_loop()
        with ThreadPoolExecutor(max_workers=_MAX_REGION_WORKERS) as pool:
            futures = [
                loop.run_in_executor(pool, _collect_region_metrics, region, ids)
                for region, ids in resource_ids_by_region.items()
                if ids
            ]
            results = await asyncio.gather(*futures, return_exceptions=True)

        all_base, all_detail = [], []
        for result in results:
            if isinstance(result, Exception):
                logger.error("Error collecting CloudWatch metrics: %s", result)
                continue
            base, detail = result
            all_base.extend(base)
            all_detail.extend(detail)

        return CollectionResult(base_records=all_base, detail_records=all_detail)

    # ------------------------------------------------------------------
    # collect_alerts
    # ------------------------------------------------------------------

    async def collect_alerts(self, credentials: dict, regions: list[str]) -> CollectionResult:
        def _collect_region_alarms(region: str) -> tuple[list[dict], list[dict]]:
            cw = _boto_client("cloudwatch", credentials, region)
            paginator = cw.get_paginator("describe_alarms")
            base, detail = [], []

            for page in paginator.paginate(AlarmTypes=["MetricAlarm", "CompositeAlarm"]):
                for alarm in page.get("MetricAlarms", []):
                    state = alarm["StateValue"]
                    base.append({
                        "provider": "aws",
                        "alert_id": alarm["AlarmArn"],
                        "name": alarm["AlarmName"],
                        "state": state.lower(),
                        "severity": _ALARM_SEVERITY.get(state, "info"),
                        "message": alarm.get("AlarmDescription"),
                        "region": region,
                        "is_resolved": state == "OK",
                    })
                    detail.append({
                        "_alarm_arn": alarm["AlarmArn"],
                        "alarm_arn": alarm["AlarmArn"],
                        "metric_name": alarm.get("MetricName"),
                        "namespace": alarm.get("Namespace"),
                        "comparison": alarm.get("ComparisonOperator"),
                        "threshold": alarm.get("Threshold"),
                        "dimensions": alarm.get("Dimensions"),
                        "state_reason": alarm.get("StateReason"),
                    })

                for alarm in page.get("CompositeAlarms", []):
                    state = alarm["StateValue"]
                    base.append({
                        "provider": "aws",
                        "alert_id": alarm["AlarmArn"],
                        "name": alarm["AlarmName"],
                        "state": state.lower(),
                        "severity": _ALARM_SEVERITY.get(state, "info"),
                        "message": alarm.get("AlarmDescription"),
                        "region": region,
                        "is_resolved": state == "OK",
                    })
                    detail.append({
                        "_alarm_arn": alarm["AlarmArn"],
                        "alarm_arn": alarm["AlarmArn"],
                        "metric_name": None,
                        "namespace": None,
                        "comparison": None,
                        "threshold": None,
                        "dimensions": None,
                        "state_reason": alarm.get("StateReason"),
                    })

            return base, detail

        loop = asyncio.get_running_loop()
        with ThreadPoolExecutor(max_workers=_MAX_REGION_WORKERS) as pool:
            futures = [loop.run_in_executor(pool, _collect_region_alarms, r) for r in regions]
            results = await asyncio.gather(*futures, return_exceptions=True)

        all_base, all_detail = [], []
        for result in results:
            if isinstance(result, Exception):
                logger.error("Error collecting CloudWatch alarms: %s", result)
                continue
            base, detail = result
            all_base.extend(base)
            all_detail.extend(detail)

        return CollectionResult(base_records=all_base, detail_records=all_detail)
