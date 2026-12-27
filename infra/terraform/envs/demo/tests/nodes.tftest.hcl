# The worker nodes, checked without an account: every provider is a mock.

mock_provider "aws" {}

mock_provider "tls" {}

variables {
  cluster_name       = "test-cluster"
  vpc_id             = "vpc-test"
  private_subnet_ids = ["subnet-a"]
  public_subnet_ids  = ["subnet-b"]
  admin_cidrs        = ["203.0.113.7/32"]
}

run "pods_cannot_take_the_node_role" {
  command = plan

  module {
    source = "../../modules/eks"
  }

  assert {
    condition = (aws_launch_template.nodes.metadata_options[0].http_tokens == "required" &&
    aws_launch_template.nodes.metadata_options[0].http_put_response_hop_limit == 1)
    error_message = "A pod could reach the node's metadata, and with it the node's role"
  }

  assert {
    condition     = length(aws_eks_node_group.main.launch_template) == 1
    error_message = "The node group doesn't use the launch template"
  }

  assert {
    condition     = aws_launch_template.nodes.block_device_mappings[0].ebs[0].volume_size == 20
    error_message = "The nodes' disk changed size"
  }
}

run "the_cluster" {
  command = plan

  module {
    source = "../../modules/eks"
  }

  assert {
    condition     = aws_eks_cluster.main.version == "1.36" && aws_eks_cluster.main.upgrade_policy[0].support_type == "STANDARD"
    error_message = "The cluster could fall into extended support"
  }

  assert {
    condition     = aws_eks_cluster.main.vpc_config[0].public_access_cidrs == toset(["203.0.113.7/32"])
    error_message = "Others can reach the cluster's API"
  }

  assert {
    condition     = aws_cloudwatch_log_group.cluster.name == "/aws/eks/test-cluster/cluster" && aws_cloudwatch_log_group.cluster.retention_in_days == 7
    error_message = "destroy would leave the audit log behind"
  }

  assert {
    condition     = jsondecode(aws_eks_addon.vpc_cni.configuration_values).enableNetworkPolicy == "true"
    error_message = "Network policies aren't enforced"
  }

  assert {
    condition     = aws_eks_node_group.main.instance_types == tolist(["t3.large"]) && aws_eks_node_group.main.scaling_config[0].desired_size == 1
    error_message = "More or other nodes than one t3.large"
  }
}

run "the_whole_internet_is_refused" {
  command = plan

  module {
    source = "../../modules/eks"
  }

  variables {
    admin_cidrs = ["0.0.0.0/0"]
  }

  expect_failures = [var.admin_cidrs]
}
