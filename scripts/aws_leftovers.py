#!/usr/bin/env python3
"""List what is left in the AWS region that costs money, or could: for after "make aws-down".

  make aws-leftovers

It only reads (list and describe calls). Each thing is marked "tagged" if it carries CarePath's Project or Deployment tag,
"named" if only its name says it's CarePath's, and "other" if neither. Account ids are replaced by <account>. The report
goes to the screen and to infra/terraform/leftovers.txt. It exits 1 if anything of CarePath's that can cost money is
left, or if something couldn't be checked.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, NamedTuple, Optional, Set

REPORT = Path(__file__).resolve().parent.parent / "infra" / "terraform" / "leftovers.txt"
TAGS = {"Project": "CarePath", "Deployment": "aws"}


class Kind(NamedTuple):
    title: str
    command: str  # aws arguments
    items: str  # The answer's list. Dots go deeper, and a list on the way is opened
    name: str  # Keys of an item that name it, the first that is there
    billable: bool = True
    gone: tuple = ()  # States of things that are deleted and cost nothing
    everywhere: bool = False  # Not a region's


KINDS = [
    Kind("EKS clusters", "eks list-clusters", "clusters", ""),
    Kind("EC2 instances", "ec2 describe-instances", "Reservations.Instances", "InstanceId", gone=("terminated",)),
    Kind("EBS volumes", "ec2 describe-volumes", "Volumes", "VolumeId"),
    Kind("EBS snapshots", "ec2 describe-snapshots --owner-ids self", "Snapshots", "SnapshotId"),
    Kind("NAT gateways", "ec2 describe-nat-gateways", "NatGateways", "NatGatewayId", gone=("deleted",)),
    Kind("Elastic IPs", "ec2 describe-addresses", "Addresses", "AllocationId,PublicIp"),
    Kind("Network interfaces", "ec2 describe-network-interfaces", "NetworkInterfaces", "NetworkInterfaceId", billable=False),
    Kind("Load balancers", "elbv2 describe-load-balancers", "LoadBalancers", "LoadBalancerArn"),
    Kind("Classic load balancers", "elb describe-load-balancers", "LoadBalancerDescriptions", "LoadBalancerName"),
    Kind("Target groups", "elbv2 describe-target-groups", "TargetGroups", "TargetGroupArn", billable=False),
    Kind("RDS databases", "rds describe-db-instances", "DBInstances", "DBInstanceArn"),
    Kind("RDS snapshots", "rds describe-db-snapshots", "DBSnapshots", "DBSnapshotArn"),
    Kind("RDS automated backups", "rds describe-db-instance-automated-backups", "DBInstanceAutomatedBackups", "DBInstanceAutomatedBackupsArn"),
    Kind("RDS subnet groups", "rds describe-db-subnet-groups", "DBSubnetGroups", "DBSubnetGroupName", billable=False),
    Kind("ECR repositories", "ecr describe-repositories", "repositories", "repositoryArn"),
    Kind("CloudFront distributions", "cloudfront list-distributions", "DistributionList.Items", "ARN", everywhere=True),
    Kind("CloudFront VPC origins", "cloudfront list-vpc-origins", "VpcOriginList.Items", "Arn", billable=False, everywhere=True),
    Kind("Log groups", "logs describe-log-groups", "logGroups", "logGroupName"),
    Kind("S3 buckets", "s3api list-buckets", "Buckets", "Name", everywhere=True),
    Kind("Secrets Manager secrets", "secretsmanager list-secrets", "SecretList", "ARN"),
    Kind("SSM parameters", "ssm describe-parameters", "Parameters", "Name", billable=False),
]


class Found(NamedTuple):
    kind: Kind
    name: str
    mark: str  # tagged, named or other


def aws(command: str, region: str) -> Any:
    profile = os.environ.get("DEPLOY_AWS_PROFILE")
    done = subprocess.run(["aws", *command.split(), "--region", region, *(["--profile", profile] if profile else []),
                           "--output", "json", "--no-cli-pager"], capture_output=True, text=True)
    if done.returncode:
        code = re.search(r"An error occurred \((\w+)\)", done.stderr)
        raise RuntimeError(code[1] if code else f"exit {done.returncode}")
    return json.loads(done.stdout or "{}")


def dig(answer: Any, path: str) -> List[Any]:
    """The list at "a.b", with any list on the way opened."""
    found = [answer]
    for key in path.split("."):
        found = [value for item in found if isinstance(item, dict) and item.get(key) is not None
                 for value in (item[key] if isinstance(item[key], list) else [item[key]])]
    return found


def name_of(item: Any, keys: str) -> str:
    if isinstance(item, str):
        return item
    return next((item[key] for key in keys.split(",") if item.get(key)), "?")


def state_of(item: Any) -> str:
    if not isinstance(item, dict):
        return ""
    state = item.get("State", item.get("Status", ""))
    return state.get("Name", "") if isinstance(state, dict) else str(state)


def has_our_tag(tags: Any) -> bool:
    return any(TAGS.get(tag.get("Key")) == tag.get("Value") for tag in tags or [])


def mark(item: Any, name: str, tagged: Set[str]) -> str:
    own = item if isinstance(item, dict) else {}
    ids = {name, *(value for value in own.values() if isinstance(value, str) and len(value) > 7)}
    # The tagging service answers with whole addresses (ARNs), which end in the thing's id or name
    if has_our_tag(own.get("Tags") or own.get("TagList")) or ids & tagged or any(
            arn.endswith((f"/{one}", f":{one}")) for arn in tagged for one in ids):
        return "tagged"
    return "named" if "carepath" in name.lower() else "other"


def tagged_arns(region: str) -> Set[str]:
    arns: Set[str] = set()
    for place in dict.fromkeys((region, "us-east-1")):  # CloudFront's are listed in us-east-1
        for key, value in TAGS.items():
            answer = aws(f"resourcegroupstaggingapi get-resources --tag-filters Key={key},Values={value}", place)
            arns.update(entry["ResourceARN"] for entry in answer.get("ResourceTagMappingList", []))
    return arns


def survey(region: str) -> tuple[List[Found], List[str]]:
    """Everything of each kind, and what couldn't be asked."""
    found: List[Found] = []
    failed: List[str] = []
    try:
        tagged = tagged_arns(region)
    except RuntimeError as error:
        tagged, failed = set(), [f"tags: {error}"]
    for kind in KINDS:
        try:
            answer = aws(kind.command, "us-east-1" if kind.everywhere else region)
        except RuntimeError as error:
            failed.append(f"{kind.title}: {error}")
            continue
        for item in dig(answer, kind.items):
            if state_of(item) not in kind.gone:
                name = name_of(item, kind.name)
                found.append(Found(kind, name, mark(item, name, tagged)))
    return found, failed


def left(found: Iterable[Found]) -> List[Found]:
    """What of CarePath's is still there and can cost money."""
    return [thing for thing in found if thing.kind.billable and thing.mark != "other"]


def redact(text: str) -> str:
    return re.sub(r"(?<!\d)\d{12}(?!\d)", "<account>", text)


def report(region: str, found: List[Found], failed: List[str]) -> str:
    lines = [f"What is in {region}, for CarePath's clean-up", ""]
    for kind in KINDS:
        things = [thing for thing in found if thing.kind == kind]
        if things:
            lines.append(f"{kind.title}{'' if kind.billable else ' (free)'}: {len(things)}")
            lines += [f"  {thing.mark:7} {thing.name}" for thing in sorted(things, key=lambda t: (t.mark, t.name))]
    lines += [""] + [f"COULD NOT CHECK {reason}" for reason in failed]
    remaining = left(found)
    lines.append(f"{len(remaining)} thing(s) of CarePath's that can cost money are left." if remaining
                 else "Nothing of CarePath's that costs money was found." if not failed
                 else "Nothing found in what could be checked.")
    return redact("\n".join(lines)) + "\n"


def main(argv: Optional[List[str]] = None) -> None:
    region = os.environ.get("DEPLOY_AWS_REGION")
    if not region:
        sys.exit("Set DEPLOY_AWS_REGION (in .env), the region you deployed to.")
    found, failed = survey(region)
    text = report(region, found, failed)
    REPORT.write_text(text)
    print(text, end="")
    print(f"Saved to {REPORT}")
    sys.exit(1 if left(found) or failed else 0)


if __name__ == "__main__":
    main()
