from app.providers.aws.ec2_provider import AWSProvider
from app.providers.registry import register_provider

register_provider("aws", AWSProvider)

__all__ = ["AWSProvider"]
