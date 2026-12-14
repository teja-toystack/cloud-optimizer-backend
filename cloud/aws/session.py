import boto3
from botocore.config import Config
from django.conf import settings

BOTO_CFG = Config(retries={"max_attempts": 10, "mode": "adaptive"}, user_agent_extra="cloud-optimizer")


def platform_session() -> boto3.Session:
    region = settings.AWS_REGION
    if settings.AWS_USE_INSTANCE_CREDENTIALS:
        return boto3.Session(region_name=region)
    return boto3.Session(
        aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
        aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
        region_name=region,
    )


def assumed_session(role_arn: str, external_id: str, session_name: str = "cloud-optimizer") -> boto3.Session:
    sts = platform_session().client("sts", config=BOTO_CFG)
    creds = sts.assume_role(
        RoleArn=role_arn,
        ExternalId=external_id,
        RoleSessionName=session_name,
        DurationSeconds=3600,
    )["Credentials"]
    return boto3.Session(
        aws_access_key_id=creds["AccessKeyId"],
        aws_secret_access_key=creds["SecretAccessKey"],
        aws_session_token=creds["SessionToken"],
        region_name=settings.AWS_REGION,
    )
