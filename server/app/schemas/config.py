"""
Cloud configuration Pydantic models.

Defines request/response schemas for cloud provider credential management.
AWS uses STS AssumeRole: users provide a role_arn and external_id.
"""

import re

from pydantic import BaseModel, field_validator

_ARN_PATTERN = re.compile(r"^arn:aws:iam::\d{12}:role/.+$")


class AWSConfigRequest(BaseModel):
    role_arn: str
    external_id: str

    @field_validator("role_arn")
    @classmethod
    def validate_role_arn(cls, v: str) -> str:
        v = v.strip()
        if not _ARN_PATTERN.match(v):
            raise ValueError(
                "Invalid Role ARN format. Expected: arn:aws:iam::<account-id>:role/<role-name>"
            )
        return v

    @field_validator("external_id")
    @classmethod
    def validate_external_id(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 2 or len(v) > 100:
            raise ValueError("External ID must be between 2 and 100 characters")
        return v


class ConfigRequest(BaseModel):
    config: dict

    @field_validator("config")
    @classmethod
    def validate_config_size(cls, v):
        if len(v) > 20:
            raise ValueError("Configuration must have 20 or fewer fields")
        for key, val in v.items():
            if not isinstance(key, str) or len(key) > 100:
                raise ValueError(f"Key '{key}' is invalid (must be string, max 100 chars)")
            if isinstance(val, str) and len(val) > 5000:
                raise ValueError(f"Value for '{key}' exceeds 5000 characters")
        return v


class ConfigResponse(BaseModel):
    success: bool
    message: str
    provider: str | None = None
    config: dict | None = None
    external_id: str | None = None
    role_arn: str | None = None


class ConfigGetResponse(BaseModel):
    provider: str
    config: dict
    external_id: str | None = None
    role_arn: str | None = None
