from azure.mgmt.resourcegraph import ResourceGraphClient
from azure.mgmt.resourcegraph.models import QueryRequest, QueryRequestOptions

from cloud.base import DiscoveredResource

ARG_QUERY = """
Resources
| where type !startswith 'microsoft.authorization/'
| where type !in (
    'microsoft.insights/metricalerts',
    'microsoft.insights/activitylogalerts',
    'microsoft.insights/actiongroups',
    'microsoft.insights/scheduledqueryrules',
    'microsoft.insights/autoscalesettings'
)
| where type !startswith 'microsoft.alertsmanagement/'
| where type !startswith 'microsoft.security/'
| where type !startswith 'microsoft.policyinsights/'
| where type !startswith 'microsoft.advisor/'
| where type !startswith 'microsoft.guestconfiguration/'
| where type !startswith 'microsoft.operationsmanagement/'
| where type !startswith 'microsoft.resourcehealth/'
| where type !startswith 'microsoft.support/'
| where type !startswith 'microsoft.features/'
| where type !startswith 'microsoft.billing/'
| where type !startswith 'microsoft.consumption/'
| where type !startswith 'microsoft.costmanagement/'
| where type !startswith 'microsoft.capacity/'
| where type !startswith 'microsoft.maintenance/'
| where type !startswith 'microsoft.blueprint/'
| where type !startswith 'microsoft.kubernetesconfiguration/'
| where type !in ('microsoft.resources/deployments', 'microsoft.resources/templatespecs')
| where type != 'microsoft.sql/servers/databases' or name != 'master'
| extend createdTime = column_ifexists("createdTime", datetime(null))
| project id, name, type, location, resourceGroup, tags, sku, kind, properties, createdTime
"""

TYPE_MAP = {
    "microsoft.compute/virtualmachines": "vm",
    "microsoft.compute/virtualmachinescalesets": "vmss",
    "microsoft.compute/disks": "disk",
    "microsoft.compute/snapshots": "snapshot",
    "microsoft.compute/images": "image",
    "microsoft.compute/galleries": "image",
    "microsoft.compute/availabilitysets": "compute",
    "microsoft.network/publicipaddresses": "publicip",
    "microsoft.network/loadbalancers": "lb",
    "microsoft.network/applicationgateways": "lb",
    "microsoft.network/networkinterfaces": "nic",
    "microsoft.network/virtualnetworks": "vnet",
    "microsoft.network/networksecuritygroups": "nsg",
    "microsoft.network/natgateways": "nat",
    "microsoft.network/privateendpoints": "privateendpoint",
    "microsoft.network/privatednszones": "dns",
    "microsoft.network/dnszones": "dns",
    "microsoft.network/trafficmanagerprofiles": "trafficmanager",
    "microsoft.network/bastionhosts": "bastion",
    "microsoft.network/azurefirewalls": "firewall",
    "microsoft.network/routetables": "network",
    "microsoft.network/localnetworkgateways": "vpn",
    "microsoft.network/virtualnetworkgateways": "vpn",
    "microsoft.network/connections": "vpn",
    "microsoft.storage/storageaccounts": "storage",
    "microsoft.containerregistry/registries": "containerregistry",
    "microsoft.sql/servers": "sql",
    "microsoft.sql/servers/databases": "sql",
    "microsoft.sql/managedinstances": "sql",
    "microsoft.dbforpostgresql/flexibleservers": "sql",
    "microsoft.dbforpostgresql/servers": "sql",
    "microsoft.dbformysql/flexibleservers": "sql",
    "microsoft.dbformysql/servers": "sql",
    "microsoft.documentdb/databaseaccounts": "cosmos",
    "microsoft.cache/redis": "redis",
    "microsoft.web/sites": "appservice",
    "microsoft.web/serverfarms": "appserviceplan",
    "microsoft.containerinstance/containergroups": "aci",
    "microsoft.containerservice/managedclusters": "aks",
    "microsoft.app/containerapps": "containerapp",
    "microsoft.app/managedenvironments": "containerapp",
    "microsoft.keyvault/vaults": "keyvault",
    "microsoft.cdn/profiles": "cdn",
    "microsoft.eventhub/namespaces": "eventhub",
    "microsoft.servicebus/namespaces": "servicebus",
    "microsoft.logic/workflows": "logicapp",
    "microsoft.apimanagement/service": "apim",
    "microsoft.search/searchservices": "search",
    "microsoft.operationalinsights/workspaces": "loganalytics",
    "microsoft.recoveryservices/vaults": "backup",
    "microsoft.databricks/workspaces": "databricks",
    "microsoft.synapse/workspaces": "synapse",
    "microsoft.machinelearningservices/workspaces": "ml",
    "microsoft.datafactory/factories": "datafactory",
    "microsoft.batch/batchaccounts": "batch",
    "microsoft.automation/automationaccounts": "automation",
    "microsoft.cognitiveservices/accounts": "cognitive",
    "microsoft.signalrservice/signalr": "signalr",
    "microsoft.devices/iothubs": "iothub",
    "microsoft.streamanalytics/streamingjobs": "streamanalytics",
    "microsoft.notificationhubs/namespaces": "notificationhub",
    "microsoft.managedidentity/userassignedidentities": "identity",
    "microsoft.dashboard/grafana": "grafana",
    "microsoft.eventgrid/topics": "eventgrid",
    "microsoft.eventgrid/systemtopics": "eventgrid",
    "microsoft.dbforpostgresql/flexibleservers/databases": "sql",
    "microsoft.insights/datacollectionrules": "dcr",
    "microsoft.insights/datacollectionendpoints": "dcr",
    "microsoft.insights/components": "appinsights",
    "microsoft.network/networkwatchers": "networkwatcher",
    "microsoft.logic/workflows": "logicapp",
    "microsoft.web/connections": "connections",
}


def discover_all(credential, subscription_id: str) -> list[DiscoveredResource]:
    client = ResourceGraphClient(credential)
    skip_token = None
    rows: list[dict] = []
    while True:
        options = QueryRequestOptions(skip_token=skip_token, top=1000, result_format="objectArray")
        result = client.resources(
            QueryRequest(subscriptions=[subscription_id], query=ARG_QUERY, options=options)
        )
        data = result.data or []
        if isinstance(data, list):
            rows.extend(data)
        skip_token = getattr(result, "skip_token", None)
        if not skip_token:
            break
    resources: list[DiscoveredResource] = []
    for row in rows:
        converted = _from_arg(row)
        if converted:
            resources.append(converted)
    return resources


def _service_key(rtype: str, kind: str) -> str:
    if rtype == "microsoft.web/sites":
        return "function" if "functionapp" in (kind or "") else "appservice"
    if rtype in TYPE_MAP:
        return TYPE_MAP[rtype]
    return rtype.split("/")[0].replace("microsoft.", "") or "other"


def _sku_name(sku) -> str:
    if isinstance(sku, dict):
        return sku.get("name") or ""
    return str(sku or "")


def _provisioned_state(props: dict) -> str:
    raw = (
        props.get("provisioningState")
        or props.get("state")
        or props.get("status")
        or props.get("powerState")
        or "succeeded"
    )
    status = str(raw).lower()
    if "deallocated" in status or status in {"stopped", "disabled"}:
        return "stopped"
    if status in {"succeeded", "online", "ready", "running", "active", "available"}:
        return "active"
    return status or "active"


def _from_arg(row: dict) -> DiscoveredResource | None:
    rtype = (row.get("type") or "").lower()
    if not rtype or not row.get("id"):
        return None
    props = row.get("properties") or {}
    if not isinstance(props, dict):
        props = {}
    sku_name = _sku_name(row.get("sku"))
    tags = row.get("tags") or {}
    if not isinstance(tags, dict):
        tags = {}
    location = row.get("location") or "global"
    rid = row.get("id") or ""
    name = row.get("name") or ""
    kind = (row.get("kind") or "").lower()
    resource_group = row.get("resourceGroup")

    if rtype == "microsoft.compute/virtualmachines":
        power = (
            ((props.get("extended") or {}).get("instanceView") or {}).get("powerState") or {}
        ).get("code") or ""
        state = _vm_state(power)
        os_type = ((props.get("storageProfile") or {}).get("osDisk") or {}).get("osType") or "Linux"
        size = sku_name or ((props.get("hardwareProfile") or {}).get("vmSize") or "")
        return DiscoveredResource(
            provider_resource_id=rid,
            service="vm",
            resource_type=size,
            region=location,
            name=name,
            state=state,
            tags=tags,
            attributes={
                "platform": "Windows" if str(os_type).lower() == "windows" else "Linux",
                "resource_group": resource_group,
                "vm_size": size,
                "arm_type": rtype,
                "created_at": row.get("createdTime"),
            },
        )

    if rtype == "microsoft.compute/disks":
        disk_state = (props.get("diskState") or "").lower()
        state = "available" if disk_state in {"unattached", "reserved"} else disk_state or "unknown"
        return DiscoveredResource(
            provider_resource_id=rid,
            service="disk",
            resource_type=sku_name or "Standard_LRS",
            region=location,
            name=name,
            state=state,
            tags=tags,
            attributes={
                "size_gb": props.get("diskSizeGB") or 0,
                "disk_state": props.get("diskState"),
                "sku": sku_name,
                "resource_group": resource_group,
                "arm_type": rtype,
                "created_at": row.get("createdTime"),
            },
        )

    if rtype == "microsoft.network/publicipaddresses":
        associated = bool(props.get("ipConfiguration"))
        return DiscoveredResource(
            provider_resource_id=rid,
            service="publicip",
            resource_type=sku_name or "Standard",
            region=location,
            name=name,
            state="associated" if associated else "unassociated",
            tags=tags,
            attributes={
                "public_ip": props.get("ipAddress"),
                "sku": sku_name,
                "resource_group": resource_group,
                "arm_type": rtype,
            },
        )

    if rtype in {
        "microsoft.sql/servers/databases",
        "microsoft.sql/managedinstances",
        "microsoft.dbforpostgresql/flexibleservers",
        "microsoft.dbforpostgresql/servers",
        "microsoft.dbformysql/flexibleservers",
        "microsoft.dbformysql/servers",
    }:
        status = (props.get("status") or props.get("state") or "online").lower()
        if status in {"stopped", "disabled"}:
            state = "stopped"
        elif "online" in status or status in {"ready", "running", "succeeded"}:
            state = "running"
        else:
            state = status
        return DiscoveredResource(
            provider_resource_id=rid,
            service="sql",
            resource_type=sku_name or rtype.split("/")[-1],
            region=location,
            name=name,
            state=state,
            tags=tags,
            attributes={"engine": rtype.split("/")[0].split(".")[-1], "resource_group": resource_group, "arm_type": rtype},
        )

    service = _service_key(rtype, kind)
    resource_type = sku_name or kind or rtype.split("/")[-1]
    attrs = {"kind": kind, "resource_group": resource_group, "arm_type": rtype, "created_at": row.get("createdTime")}
    if rtype == "microsoft.storage/storageaccounts" and props.get("creationTime"):
        attrs["created_at"] = props.get("creationTime") or attrs["created_at"]
    return DiscoveredResource(
        provider_resource_id=rid,
        service=service,
        resource_type=resource_type,
        region=location,
        name=name,
        state=_provisioned_state(props),
        tags=tags,
        attributes=attrs,
    )


def _vm_state(power_code: str) -> str:
    code = (power_code or "").lower()
    if "deallocated" in code or code.endswith("/stopped"):
        return "stopped"
    if "running" in code:
        return "running"
    return code.split("/")[-1] if code else "unknown"
