# The worker nodes, checked without an account: every provider is a mock.

mock_provider "aws" {}

mock_provider "tls" {}

variables {
  cluster_name       = "test-cluster"
  vpc_id             = "vpc-test"
  private_subnet_ids = ["subnet-a"]
  public_subnet_ids  = ["subnet-b"]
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
