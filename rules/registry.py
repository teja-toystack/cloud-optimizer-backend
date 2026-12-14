from .aws_ebs_unattached import EBSUnattachedRule
from .aws_ec2_rightsize import EC2RightsizeRule
from .aws_eip_unassociated import EIPUnassociatedRule
from .azure_acr_unused import AzureAcrUnusedRule
from .azure_disk_unattached import AzureDiskUnattachedRule
from .azure_idle_paid import AzureIdlePaidRule
from .azure_pip_unassociated import AzurePublicIpUnassociatedRule
from .azure_vm_rightsize import AzureVMRightsizeRule

_RULES = [
    EC2RightsizeRule(),
    EBSUnattachedRule(),
    EIPUnassociatedRule(),
    AzureVMRightsizeRule(),
    AzureDiskUnattachedRule(),
    AzurePublicIpUnassociatedRule(),
    AzureAcrUnusedRule(),
    AzureIdlePaidRule(),
]


def all_rules():
    return list(_RULES)
