"""AWS client utilities — shared auth for all MCP server providers."""
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent.parent.parent / ".env")

from boto3 import Session
from botocore.config import Config
from os import getenv


def get_aws_client_with_role(
    service_name: str,
    region_name: str | None = None,
    profile_name: str | None = None,
    credentials: dict | None = None,
):
    """Create a boto3 client, optionally using pre-assumed temporary credentials.

    When *credentials* is provided (keys: accessKeyId, secretAccessKey,
    sessionToken) the caller has already assumed the role, so the function
    creates a session directly from those temporary credentials.

    When *credentials* is ``None`` the function falls back to the .env-based
    STS AssumeRole flow (uses AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY /
    AWS_ROLE_ARN from the environment).

    Args:
        service_name: AWS service name (e.g. 'cloudwatch', 'ce', 'ec2').
        region_name: AWS region override.
        profile_name: Unused — kept for signature compatibility.
        credentials: Optional dict with already-assumed temporary credentials.

    Returns:
        boto3 client for *service_name*.
    """
    config = Config(user_agent_extra="")
    region = region_name or getenv("AWS_REGION", "ap-south-1")

    if credentials:
        session = Session(
            aws_access_key_id=credentials["accessKeyId"],
            aws_secret_access_key=credentials["secretAccessKey"],
            aws_session_token=credentials.get("sessionToken"),
        )
        return session.client(service_name, region_name=region, config=config)

    # Fallback: assume role using .env credentials
    access_key = getenv("AWS_ACCESS_KEY_ID")
    secret_key = getenv("AWS_SECRET_ACCESS_KEY")
    role_arn = getenv("AWS_ROLE_ARN")

    if not role_arn:
        raise ValueError(
            "AWS_ROLE_ARN must be set in the environment to use "
            "get_aws_client_with_role() without explicit credentials"
        )

    base_session = Session(
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
    )

    sts_client = base_session.client("sts", region_name=region, config=config)
    assumed = sts_client.assume_role(
        RoleArn=role_arn,
        RoleSessionName="mcp-cloudsense-session",
    )
    creds = assumed["Credentials"]

    role_session = Session(
        aws_access_key_id=creds["AccessKeyId"],
        aws_secret_access_key=creds["SecretAccessKey"],
        aws_session_token=creds["SessionToken"],
    )

    return role_session.client(service_name, region_name=region, config=config)
