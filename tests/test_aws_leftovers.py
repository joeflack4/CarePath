"""scripts/aws_leftovers.py with a stand-in for the AWS CLI. No AWS."""
import json
import os
import subprocess
import sys

import pytest

from scripts import aws_leftovers

ACCOUNT = "123456789012"
ARN = f"arn:aws:ec2:us-east-1:{ACCOUNT}:volume/vol-0123456789"


@pytest.fixture
def account(monkeypatch, tmp_path):
    """Answers each command from a dict: "service action" -> answer, or an exception."""
    answers = {}

    def aws(command, region):
        words = command.split()
        answer = answers.get(f"{words[0]} {words[1]}", {})
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(aws_leftovers, "aws", aws)
    monkeypatch.setattr(aws_leftovers, "REPORT", tmp_path / "leftovers.txt")
    monkeypatch.setenv("DEPLOY_AWS_REGION", "us-east-1")
    return answers


def run(capsys):
    with pytest.raises(SystemExit) as done:
        aws_leftovers.main()
    return done.value.code, capsys.readouterr().out


def test_an_empty_account_is_clean(account, capsys):
    code, text = run(capsys)
    assert code == 0 and "Nothing of CarePath's that costs money was found." in text
    assert aws_leftovers.REPORT.read_text() in text


def test_what_is_left_is_listed_marked_and_without_the_account(account, capsys):
    account.update({
        "resourcegroupstaggingapi get-resources": {"ResourceTagMappingList": [{"ResourceARN": ARN}]},
        "ec2 describe-volumes": {"Volumes": [{"VolumeId": "vol-0123456789"}, {"VolumeId": "vol-9999999999"}]},
        "ec2 describe-instances": {"Reservations": [{"Instances": [{"InstanceId": "i-gone", "State": {"Name": "terminated"},
                                                                    "Tags": [{"Key": "Project", "Value": "CarePath"}]}]}]},
        "ec2 describe-nat-gateways": {"NatGateways": [{"NatGatewayId": "nat-old", "State": "deleted"}]},
        "logs describe-log-groups": {"logGroups": [{"logGroupName": "/aws/eks/carepath-demo-cluster/cluster"}]},
        "ecr describe-repositories": {"repositories": [{"repositoryArn": f"arn:aws:ecr:us-east-1:{ACCOUNT}:repository/carepath-agents"}]},
        "eks list-clusters": {"clusters": ["somebody-elses"]},
    })
    code, text = run(capsys)
    assert code == 1 and ACCOUNT not in text and "<account>" in text
    assert "tagged  vol-0123456789" in text and "other   vol-9999999999" in text and "other   somebody-elses" in text
    assert "named   /aws/eks/carepath-demo-cluster/cluster" in text
    assert "i-gone" not in text and "nat-old" not in text
    assert "3 thing(s) of CarePath's that can cost money are left." in text


def test_free_things_and_other_peoples_do_not_fail(account, capsys):
    account.update({
        "ssm describe-parameters": {"Parameters": [{"Name": "/carepath/demo/shared/SERVICE_TOKEN"}]},
        "s3api list-buckets": {"Buckets": [{"Name": "somebody-elses"}]},
    })
    code, text = run(capsys)
    assert code == 0 and "SSM parameters (free): 1" in text


def test_what_could_not_be_checked_is_not_clean(account, capsys):
    account["rds describe-db-instances"] = RuntimeError("AccessDeniedException")
    code, text = run(capsys)
    assert code == 1 and "COULD NOT CHECK RDS databases: AccessDeniedException" in text
    assert "was found." not in text


def test_an_error_says_only_its_code(tmp_path, monkeypatch):
    program = tmp_path / "aws"
    program.write_text(f"#!{sys.executable}\nimport sys\nsys.exit('An error occurred (AccessDenied): user {ACCOUNT}')\n")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    with pytest.raises(RuntimeError, match="^AccessDenied$"):
        aws_leftovers.aws("eks list-clusters", "us-east-1")


def test_it_only_reads():
    assert all(kind.command.split()[1].split("-")[0] in ("list", "describe") for kind in aws_leftovers.KINDS)
