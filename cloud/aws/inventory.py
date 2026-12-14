from botocore.exceptions import ClientError

from cloud.base import DiscoveredResource


def _tags(raw) -> dict:
    return {t["Key"]: t["Value"] for t in raw or []}


def discover_ec2(session, region: str) -> list[DiscoveredResource]:
    ec2 = session.client("ec2", region_name=region)
    resources: list[DiscoveredResource] = []
    instance_types: set[str] = set()
    raw_instances = []
    for page in ec2.get_paginator("describe_instances").paginate():
        for reservation in page.get("Reservations", []):
            for inst in reservation.get("Instances", []):
                raw_instances.append(inst)
                instance_types.add(inst["InstanceType"])
    type_meta = {}
    if instance_types:
        type_resp = ec2.describe_instance_types(InstanceTypes=list(instance_types))
        for info in type_resp.get("InstanceTypes", []):
            type_meta[info["InstanceType"]] = {
                "vcpu": info["VCpuInfo"]["DefaultVCpus"],
                "memory_gb": info["MemoryInfo"]["SizeInMiB"] / 1024,
            }
    for inst in raw_instances:
        tags = _tags(inst.get("Tags"))
        itype = inst["InstanceType"]
        meta = type_meta.get(itype, {})
        resources.append(
            DiscoveredResource(
                provider_resource_id=inst.get("InstanceId", ""),
                service="ec2",
                resource_type=itype,
                region=region,
                name=tags.get("Name", ""),
                state=inst.get("State", {}).get("Name", ""),
                tags=tags,
                attributes={
                    "vcpu": meta.get("vcpu"),
                    "memory_gb": meta.get("memory_gb"),
                    "platform": "Windows" if inst.get("Platform") == "windows" else "Linux",
                    "launch_time": inst.get("LaunchTime").isoformat() if inst.get("LaunchTime") else None,
                    "arn": inst.get("InstanceId"),
                },
            )
        )
    return resources


def discover_ebs(session, region: str) -> list[DiscoveredResource]:
    ec2 = session.client("ec2", region_name=region)
    resources = []
    for page in ec2.get_paginator("describe_volumes").paginate():
        for vol in page.get("Volumes", []):
            tags = _tags(vol.get("Tags"))
            resources.append(
                DiscoveredResource(
                    provider_resource_id=vol["VolumeId"],
                    service="ebs",
                    resource_type=vol.get("VolumeType", "gp3"),
                    region=region,
                    name=tags.get("Name", ""),
                    state=vol.get("State", ""),
                    tags=tags,
                    attributes={
                        "size_gb": vol.get("Size"),
                        "size_bytes": int(vol.get("Size") or 0) * 1024 * 1024 * 1024,
                        "iops": vol.get("Iops"),
                        "encrypted": vol.get("Encrypted"),
                        "attachments": len(vol.get("Attachments") or []),
                    },
                )
            )
    return resources


def discover_eip(session, region: str) -> list[DiscoveredResource]:
    ec2 = session.client("ec2", region_name=region)
    resources = []
    for addr in ec2.describe_addresses().get("Addresses", []):
        associated = bool(addr.get("AssociationId") or addr.get("InstanceId"))
        resources.append(
            DiscoveredResource(
                provider_resource_id=addr.get("AllocationId") or addr.get("PublicIp", ""),
                service="eip",
                resource_type="elastic-ip",
                region=region,
                name=addr.get("PublicIp", ""),
                state="associated" if associated else "unassociated",
                tags=_tags(addr.get("Tags")),
                attributes={"public_ip": addr.get("PublicIp"), "domain": addr.get("Domain")},
            )
        )
    return resources


def discover_rds(session, region: str) -> list[DiscoveredResource]:
    rds = session.client("rds", region_name=region)
    resources = []
    for page in rds.get_paginator("describe_db_instances").paginate():
        for db in page.get("DBInstances", []):
            resources.append(
                DiscoveredResource(
                    provider_resource_id=db["DBInstanceIdentifier"],
                    service="rds",
                    resource_type=db.get("DBInstanceClass", ""),
                    region=region,
                    name=db.get("DBInstanceIdentifier", ""),
                    state=db.get("DBInstanceStatus", ""),
                    tags={},
                    attributes={
                        "engine": db.get("Engine"),
                        "multi_az": db.get("MultiAZ"),
                        "storage_gb": db.get("AllocatedStorage"),
                        "size_gb": db.get("AllocatedStorage"),
                    },
                )
            )
    return resources


def discover_lambda(session, region: str) -> list[DiscoveredResource]:
    client = session.client("lambda", region_name=region)
    resources = []
    for page in client.get_paginator("list_functions").paginate():
        for fn in page.get("Functions", []):
            resources.append(
                DiscoveredResource(
                    provider_resource_id=fn["FunctionArn"],
                    service="lambda",
                    resource_type=fn.get("Runtime") or "lambda",
                    region=region,
                    name=fn.get("FunctionName", ""),
                    state="active",
                    tags={},
                    attributes={
                        "memory_mb": fn.get("MemorySize"),
                        "timeout": fn.get("Timeout"),
                        "package_type": fn.get("PackageType"),
                    },
                )
            )
    return resources


def discover_elb(session, region: str) -> list[DiscoveredResource]:
    elbv2 = session.client("elbv2", region_name=region)
    resources = []
    for page in elbv2.get_paginator("describe_load_balancers").paginate():
        for lb in page.get("LoadBalancers", []):
            resources.append(
                DiscoveredResource(
                    provider_resource_id=lb["LoadBalancerArn"],
                    service="elb",
                    resource_type=lb.get("Type", "application"),
                    region=region,
                    name=lb.get("LoadBalancerName", ""),
                    state=lb.get("State", {}).get("Code", ""),
                    tags={},
                    attributes={"scheme": lb.get("Scheme")},
                )
            )
    return resources


def discover_s3(session) -> list[DiscoveredResource]:
    s3 = session.client("s3")
    resources = []
    for bucket in s3.list_buckets().get("Buckets", []):
        name = bucket["Name"]
        region = "us-east-1"
        try:
            loc = s3.get_bucket_location(Bucket=name).get("LocationConstraint")
            if not loc:
                region = "us-east-1"
            elif loc == "EU":
                region = "eu-west-1"
            else:
                region = loc
        except ClientError:
            pass
        created = bucket.get("CreationDate")
        tags = {}
        try:
            tagging = s3.get_bucket_tagging(Bucket=name)
            tags = {item["Key"]: item["Value"] for item in tagging.get("TagSet") or []}
        except ClientError:
            tags = {}
        resources.append(
            DiscoveredResource(
                provider_resource_id=name,
                service="s3",
                resource_type="bucket",
                region=region,
                name=name,
                state="active",
                tags=tags,
                attributes={
                    "created_at": created.isoformat() if created else None,
                },
            )
        )
    return resources


def discover_dynamodb(session, region: str) -> list[DiscoveredResource]:
    client = session.client("dynamodb", region_name=region)
    resources = []
    for page in client.get_paginator("list_tables").paginate():
        for name in page.get("TableNames") or []:
            try:
                table = client.describe_table(TableName=name).get("Table") or {}
            except ClientError:
                table = {"TableName": name}
            resources.append(
                DiscoveredResource(
                    provider_resource_id=table.get("TableArn") or name,
                    service="dynamodb",
                    resource_type=table.get("BillingModeSummary", {}).get("BillingMode") or "PROVISIONED",
                    region=region,
                    name=table.get("TableName") or name,
                    state=(table.get("TableStatus") or "active").lower(),
                    tags={},
                    attributes={
                        "item_count": table.get("ItemCount"),
                        "size_bytes": table.get("TableSizeBytes") or 0,
                        "created_at": table["CreationDateTime"].isoformat() if table.get("CreationDateTime") else None,
                    },
                )
            )
    return resources


def discover_nat(session, region: str) -> list[DiscoveredResource]:
    ec2 = session.client("ec2", region_name=region)
    resources = []
    for page in ec2.get_paginator("describe_nat_gateways").paginate():
        for nat in page.get("NatGateways") or []:
            if nat.get("State") == "deleted":
                continue
            tags = _tags(nat.get("Tags"))
            created = nat.get("CreateTime")
            resources.append(
                DiscoveredResource(
                    provider_resource_id=nat.get("NatGatewayId", ""),
                    service="nat",
                    resource_type="nat-gateway",
                    region=region,
                    name=tags.get("Name") or nat.get("NatGatewayId", ""),
                    state=(nat.get("State") or "available").lower(),
                    tags=tags,
                    attributes={
                        "vpc_id": nat.get("VpcId"),
                        "created_at": created.isoformat() if created else None,
                    },
                )
            )
    return resources


def discover_cloudfront(session) -> list[DiscoveredResource]:
    resources = []
    try:
        client = session.client("cloudfront")
        pages = client.get_paginator("list_distributions").paginate()
    except ClientError:
        return resources
    try:
        for page in pages:
            items = ((page.get("DistributionList") or {}).get("Items")) or []
            for dist in items:
                dist_id = dist.get("Id") or ""
                aliases = ((dist.get("Aliases") or {}).get("Items")) or []
                origins = []
                for origin in ((dist.get("Origins") or {}).get("Items")) or []:
                    origins.append(origin.get("DomainName") or "")
                modified = dist.get("LastModifiedTime")
                enabled = bool(dist.get("Enabled"))
                resources.append(
                    DiscoveredResource(
                        provider_resource_id=dist_id,
                        service="cloudfront",
                        resource_type="distribution",
                        region="global",
                        name=dist.get("Comment") or (aliases[0] if aliases else dist.get("DomainName") or dist_id),
                        state="enabled" if enabled else "disabled",
                        tags={},
                        attributes={
                            "domain": dist.get("DomainName") or "",
                            "aliases": aliases,
                            "origins": [item for item in origins if item],
                            "enabled": enabled,
                            "last_modified_at": modified.isoformat() if modified else None,
                            "status": dist.get("Status") or "",
                        },
                    )
                )
    except ClientError:
        return resources
    return resources


SCANNERS = {
    "ec2": discover_ec2,
    "ebs": discover_ebs,
    "eip": discover_eip,
    "rds": discover_rds,
    "lambda": discover_lambda,
    "elb": discover_elb,
    "dynamodb": discover_dynamodb,
    "nat": discover_nat,
}
