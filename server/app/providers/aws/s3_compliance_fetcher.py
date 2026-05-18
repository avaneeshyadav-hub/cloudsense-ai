"""S3 Compliance Data Fetcher.

Fetches raw compliance data for S3 buckets across all 15+ check categories.
Follows the same credential pattern as ec2_provider.py: all public functions
accept a pre-assumed ``credentials`` dict with keys accessKeyId,
secretAccessKey, sessionToken.

Run directly:  python s3_compliance_fetcher.py --buckets my-bucket
Import:        from s3_compliance_fetcher import fetch_all_buckets_compliance
"""

from __future__ import annotations

import json
from pathlib import Path
from os import getenv
from typing import Any

import boto3
from botocore.exceptions import ClientError


# ---------------------------------------------------------------------------
# Boto3 client factory — identical signature to ec2_provider._boto_client
# ---------------------------------------------------------------------------

def _boto_client(service: str, credentials: dict, region: str = "ap-south-1"):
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


# ---------------------------------------------------------------------------
# CLI-only helper: assume role from .env and return credentials dict
# ---------------------------------------------------------------------------

def _credentials_from_env() -> dict:
    """Load S3 compliance STS credentials from the project root .env.

    Reads S3_COMPLIANCE_ACCESS_KEY_ID, S3_COMPLIANCE_SECRET_ACCESS_KEY,
    and S3_COMPLIANCE_SESSION_TOKEN from <project-root>/.env.
    """
    import os
    from dotenv import load_dotenv

    project_root = Path(__file__).resolve().parent.parent.parent.parent.parent
    load_dotenv(project_root / ".env")

    access_key    = os.environ.get("S3_COMPLIANCE_ACCESS_KEY_ID")
    secret_key    = os.environ.get("S3_COMPLIANCE_SECRET_ACCESS_KEY")
    session_token = os.environ.get("S3_COMPLIANCE_SESSION_TOKEN")

    if not access_key or not secret_key:
        raise ValueError(
            "S3_COMPLIANCE_ACCESS_KEY_ID and S3_COMPLIANCE_SECRET_ACCESS_KEY "
            "must be set in the project root .env file."
        )

    return {
        "accessKeyId":     access_key,
        "secretAccessKey": secret_key,
        "sessionToken":    session_token or None,
    }


# ---------------------------------------------------------------------------
# Policy helper
# ---------------------------------------------------------------------------

def _parse_policy(raw: str | None) -> list[dict]:
    if not raw:
        return []
    try:
        doc = json.loads(raw)
    except json.JSONDecodeError:
        return []
    stmts = doc.get("Statement", [])
    return stmts if isinstance(stmts, list) else [stmts]


# ---------------------------------------------------------------------------
# Per-bucket check functions (each takes a ready-made boto3 client)
# ---------------------------------------------------------------------------

def _check_public_access_block(s3, bucket: str) -> dict:
    """Point 1 — BPA: all 4 flags must be True."""
    try:
        return s3.get_public_access_block(Bucket=bucket)["PublicAccessBlockConfiguration"]
    except ClientError as e:
        return {"error": str(e)}


def _get_bucket_policy_statements(raw_policy: str | None) -> dict:
    """Points 2, 3, 5, 6, 7, 9, 12, 14 — trimmed policy statements."""
    stmts = _parse_policy(raw_policy)
    return {
        "Statement": [
            {k: stmt[k] for k in ("Effect", "Principal", "Action", "Condition") if k in stmt}
            for stmt in stmts
        ]
    }


def _check_ownership_controls(s3, bucket: str) -> dict:
    """Point 4 — ObjectOwnership must be BucketOwnerEnforced."""
    try:
        rules = s3.get_bucket_ownership_controls(Bucket=bucket)["OwnershipControls"]["Rules"]
        return {"ObjectOwnership": rules[0]["ObjectOwnership"] if rules else None}
    except ClientError as e:
        if e.response["Error"]["Code"] == "OwnershipControlsNotFoundError":
            return {"ObjectOwnership": None}
        return {"error": str(e)}


def _check_access_points(s3control, account_id: str, bucket: str) -> dict:
    """Point 8 — list access points for the bucket."""
    try:
        pts = s3control.list_access_points(AccountId=account_id, Bucket=bucket).get("AccessPointList", [])
        return {
            "AccessPointList": [
                {"Name": p["Name"], "NetworkOrigin": p["NetworkOrigin"]}
                for p in pts
            ]
        }
    except ClientError as e:
        return {"error": str(e)}


def _check_acl(s3, bucket: str) -> dict:
    """Point 10 — Canonical ID audit."""
    try:
        resp   = s3.get_bucket_acl(Bucket=bucket)
        owner  = resp.get("Owner", {})
        grants = resp.get("Grants", [])
        return {
            "Owner": {"ID": owner.get("ID")},
            "Grants": [
                {
                    "Grantee":    {"Type": g["Grantee"]["Type"], "ID": g["Grantee"].get("ID")},
                    "Permission": g["Permission"],
                }
                for g in grants
                if g.get("Grantee", {}).get("Type") == "CanonicalUser"
            ],
        }
    except ClientError as e:
        return {"error": str(e)}


def _check_encryption(s3, kms, bucket: str) -> dict:
    """Points 11, 13, 15 — default encryption, KMS key rotation, bucket keys."""
    try:
        rules = s3.get_bucket_encryption(Bucket=bucket)[
            "ServerSideEncryptionConfiguration"]["Rules"]
        if not rules:
            return {}
        rule    = rules[0]
        default = rule.get("ApplyServerSideEncryptionByDefault", {})
        result: dict[str, Any] = {
            "SSEAlgorithm":   default.get("SSEAlgorithm"),
            "KMSMasterKeyID": default.get("KMSMasterKeyID"),
            "BucketKeyEnabled": rule.get("BucketKeyEnabled"),
        }
        if result["KMSMasterKeyID"]:
            try:
                rot = kms.get_key_rotation_status(KeyId=result["KMSMasterKeyID"])
                result["KeyRotationEnabled"] = rot.get("KeyRotationEnabled")
            except ClientError as e:
                result["KeyRotationError"] = str(e)
        return result
    except ClientError as e:
        if e.response["Error"]["Code"] == "ServerSideEncryptionConfigurationNotFoundError":
            return {}
        return {"error": str(e)}


def _check_versioning(s3, bucket: str) -> dict:
    """Points 20, 23 — versioning and MFA Delete."""
    try:
        resp = s3.get_bucket_versioning(Bucket=bucket)
        return {"Status": resp.get("Status"), "MFADelete": resp.get("MFADelete")}
    except ClientError as e:
        return {"error": str(e)}


def _check_replication(s3, bucket: str) -> dict:
    """Point 21 — Cross-Region Replication."""
    try:
        rules = s3.get_bucket_replication(Bucket=bucket)["ReplicationConfiguration"]["Rules"]
        return {
            "Rules": [
                {"Status": r["Status"], "Destination": {"Bucket": r["Destination"]["Bucket"]}}
                for r in rules
            ]
        }
    except ClientError as e:
        if e.response["Error"]["Code"] == "ReplicationConfigurationNotFoundError":
            return {"Rules": []}
        return {"error": str(e)}


def _check_aws_backup(backup, bucket: str) -> dict:
    """Point 22 — AWS Backup plan coverage."""
    bucket_arn = f"arn:aws:s3:::{bucket}"
    try:
        for plan in backup.list_backup_plans().get("BackupPlansList", []):
            plan_id = plan["BackupPlanId"]
            for sel in backup.list_backup_selections(BackupPlanId=plan_id).get("BackupSelectionsList", []):
                detail = backup.get_backup_selection(BackupPlanId=plan_id, SelectionId=sel["SelectionId"])
                if bucket_arn in detail["BackupSelection"].get("Resources", []):
                    return {"BackupPlanId": plan_id, "SelectionName": sel["SelectionName"]}
        return {}
    except ClientError as e:
        if e.response["Error"]["Code"] in ("AccessDeniedException", "AccessDenied"):
            return {}
        return {"error": str(e)}


def _check_logging(s3, bucket: str) -> dict:
    """Point 24 — server access logging."""
    try:
        cfg = s3.get_bucket_logging(Bucket=bucket).get("LoggingEnabled")
        if not cfg:
            return {}
        return {
            "LoggingEnabled": {
                "TargetBucket": cfg["TargetBucket"],
                "TargetPrefix": cfg.get("TargetPrefix"),
            }
        }
    except ClientError as e:
        return {"error": str(e)}


def _check_lifecycle(s3, bucket: str) -> dict:
    """Point 25 — lifecycle configuration."""
    try:
        rules = s3.get_bucket_lifecycle_configuration(Bucket=bucket).get("Rules", [])
        return {
            "Rules": [
                {k: r[k] for k in ("ID", "Status", "Expiration", "Transitions") if k in r}
                for r in rules
            ]
        }
    except ClientError as e:
        if e.response["Error"]["Code"] == "NoSuchLifecycleConfiguration":
            return {"Rules": []}
        return {"error": str(e)}


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def fetch_bucket_compliance(
    bucket: str,
    credentials: dict,
    account_id: str,
    region: str,
) -> dict:
    """Return a full compliance snapshot for a single bucket.

    Args:
        bucket:      S3 bucket name.
        credentials: Dict with accessKeyId, secretAccessKey, sessionToken.
        account_id:  AWS account ID (used for cross-account policy checks).
        region:      AWS region where the bucket lives.
    """
    s3        = _boto_client("s3",        credentials, region)
    kms       = _boto_client("kms",       credentials, region)
    backup    = _boto_client("backup",    credentials, region)
    s3control = _boto_client("s3control", credentials, region)

    raw_policy: str | None = None
    try:
        raw_policy = s3.get_bucket_policy(Bucket=bucket)["Policy"]
    except ClientError as e:
        if e.response["Error"]["Code"] != "NoSuchBucketPolicy":
            pass

    return {
        "bucket": bucket,
        "region": region,
        # Category 1: Public Exposure & Access Control
        "public_access_block":    _check_public_access_block(s3, bucket),
        "bucket_policy_analysis": _get_bucket_policy_statements(raw_policy),
        "ownership_controls":     _check_ownership_controls(s3, bucket),
        "access_points":          _check_access_points(s3control, account_id, bucket),
        "bucket_acl":             _check_acl(s3, bucket),
        # Category 2: Encryption & Transport Security
        "encryption":             _check_encryption(s3, kms, bucket),
        # Category 3: Backup, Durability & Governance
        "versioning":             _check_versioning(s3, bucket),
        "replication":            _check_replication(s3, bucket),
        "aws_backup":             _check_aws_backup(backup, bucket),
        "access_logging":         _check_logging(s3, bucket),
        "lifecycle":              _check_lifecycle(s3, bucket),
    }


def _discover_buckets(credentials: dict, region: str) -> list[str]:
    """Return all S3 bucket names using the first available discovery method.

    Tries three methods in order so the scan works even when the role
    lacks s3:ListAllMyBuckets:

    1. s3.list_buckets()                         — needs s3:ListAllMyBuckets
    2. resourcegroupstaggingapi.get_resources()  — needs tag:GetResources
    3. config.list_discovered_resources()        — needs config:ListDiscoveredResources
    """
    # Method 1: standard S3 list_buckets
    try:
        s3 = _boto_client("s3", credentials, region)
        buckets = [b["Name"] for b in s3.list_buckets().get("Buckets", [])]
        return buckets
    except ClientError as e:
        if e.response["Error"]["Code"] not in ("AccessDenied", "403"):
            raise

    # Method 2: Resource Groups Tagging API (region-agnostic, use us-east-1)
    try:
        tagging   = _boto_client("resourcegroupstaggingapi", credentials, "us-east-1")
        paginator = tagging.get_paginator("get_resources")
        buckets   = []
        for page in paginator.paginate(ResourceTypeFilters=["s3:bucket"]):
            for r in page.get("ResourceTagMappingList", []):
                # ARN format: arn:aws:s3:::bucket-name
                buckets.append(r["ResourceARN"].split(":::")[-1])
        if buckets:
            return buckets
    except ClientError:
        pass

    # Method 3: AWS Config (requires Config recorder to be enabled)
    try:
        cfg       = _boto_client("config", credentials, region)
        paginator = cfg.get_paginator("list_discovered_resources")
        buckets   = []
        for page in paginator.paginate(resourceType="AWS::S3::Bucket"):
            for r in page.get("resourceIdentifiers", []):
                buckets.append(r["resourceName"])
        if buckets:
            return buckets
    except ClientError:
        pass

    raise PermissionError(
        "Could not discover S3 buckets automatically. The role lacks:\n"
        "  s3:ListAllMyBuckets  (or)  tag:GetResources  (or)  config:ListDiscoveredResources\n\n"
        "Add one of those permissions to the role, or pass bucket names explicitly:\n"
        "  python s3_compliance_fetcher.py --buckets my-bucket-1 my-bucket-2"
    )


def fetch_all_buckets_compliance(
    credentials: dict,
    bucket_names: list[str] | None = None,
) -> list[dict]:
    """Fetch compliance data for every (or specified) S3 bucket.

    Args:
        credentials:  Dict with accessKeyId, secretAccessKey, sessionToken.
        bucket_names: Bucket names to scan. If None, all buckets are auto-
                      discovered using the first available method.

    Returns:
        List of per-bucket compliance dicts.
    """
    region     = getenv("AWS_REGION", "ap-south-1")
    s3_global  = _boto_client("s3",  credentials, region)
    sts        = _boto_client("sts", credentials, region)
    account_id = sts.get_caller_identity()["Account"]

    if bucket_names is None:
        bucket_names = _discover_buckets(credentials, region)

    results = []
    for name in bucket_names:
        try:
            loc      = s3_global.get_bucket_location(Bucket=name)
            b_region = loc.get("LocationConstraint") or "us-east-1"
            data     = fetch_bucket_compliance(name, credentials, account_id, b_region)
        except Exception as exc:
            data = {"bucket": name, "error": str(exc)}
        results.append(data)

    return results


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import argparse
    import sys

    parser = argparse.ArgumentParser(description="S3 Compliance Fetcher + LLM Analyser")
    parser.add_argument(
        "--buckets", nargs="+", metavar="BUCKET",
        help="Bucket names to scan (auto-discovers all if omitted)",
    )
    parser.add_argument(
        "--limit", type=int, default=3, metavar="N",
        help="Max buckets sent to the LLM (default: 3)",
    )
    parser.add_argument(
        "--provider", choices=["anthropic", "cerebras"],
        help="LLM provider (default: auto-detect from available API keys)",
    )
    parser.add_argument(
        "--output", default="s3_compliance_report.json",
        help="Raw compliance JSON output path (default: s3_compliance_report.json)",
    )
    args = parser.parse_args()

    # ── fetch compliance data ─────────────────────────────────────────────────
    try:
        creds = _credentials_from_env()
        data  = fetch_all_buckets_compliance(creds, args.buckets)
    except PermissionError as exc:
        print(f"\n[s3-compliance] ERROR: {exc}", file=sys.stderr)
        sys.exit(1)

    out_path = Path(args.output)
    out_path.write_text(json.dumps(data, indent=2, default=str))
    print(f"[s3-compliance] Raw report written to {out_path} ({len(data)} bucket(s)).")

    # ── send to LLM for analysis ──────────────────────────────────────────────
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from s3_compliance_llm import analyse_compliance

    subset = data[: args.limit]
    if len(data) > args.limit:
        print(f"[s3-compliance] Sending {args.limit} of {len(data)} bucket(s) to LLM (use --limit to change).")

    try:
        result = analyse_compliance(subset, provider=args.provider)
    except RuntimeError as exc:
        print(f"[s3-compliance] LLM ERROR: {exc}", file=sys.stderr)
        sys.exit(1)

    try:
        pretty = json.dumps(json.loads(result), indent=2)
    except json.JSONDecodeError:
        pretty = result

    print("\n" + "═" * 70)
    print("  S3 Compliance Analysis")
    print("═" * 70)
    print(pretty)
    print("═" * 70)