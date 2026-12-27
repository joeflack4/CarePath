# The modules on their own, without an account: every provider is a mock.

mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = {
      account_id = "123456789012"
    }
  }
  mock_data "aws_availability_zones" {
    defaults = {
      names = ["us-east-1a", "us-east-1b"]
    }
  }
  mock_data "aws_ec2_managed_prefix_list" {
    defaults = {
      id = "pl-cloudfront"
    }
  }
  mock_resource "aws_iam_role" {
    defaults = {
      arn = "arn:aws:iam::123456789012:role/mock"
    }
  }
}

mock_provider "kubernetes" {}

mock_provider "time" {}

variables {
  admin_cidrs = ["203.0.113.7/32"]
}

run "the_front_door" {
  command = plan

  module {
    source = "../../modules/front_door"
  }

  variables {
    name_prefix            = "carepath-demo"
    frontend               = true
    agent_callbacks        = true
    vpc_id                 = "vpc-test"
    private_subnet_ids     = ["subnet-a", "subnet-b"]
    node_security_group_id = "sg-nodes"
    node_autoscaling_group = "asg"
    services = {
      "db-api"     = { port = 8001, node_port = 30001, health_path = "/health" }
      "chat-api"   = { port = 8002, node_port = 30002, health_path = "/health" }
      "agents-api" = { port = 8003, node_port = 30003, health_path = "/api/health" }
    }
  }

  assert {
    condition     = aws_lb.main.internal && aws_lb.main.load_balancer_type == "application"
    error_message = "The load balancer has a public address"
  }

  assert {
    condition     = aws_lb.main.xff_header_processing_mode == "preserve" && aws_lb.main.idle_timeout == 120 && aws_lb.main.drop_invalid_header_fields
    error_message = "The load balancer would add its own address after CloudFront's, or changed otherwise"
  }

  # One private connection, and each service's origin says which it is
  assert {
    condition = (aws_cloudfront_vpc_origin.alb.vpc_origin_endpoint_config[0].http_port == 80 &&
      toset([for origin in aws_cloudfront_distribution.main[0].origin : "${origin.origin_id}=${one(origin.custom_header).value}" if origin.origin_id != "page"]) ==
    toset(["db-api=db-api", "chat-api=chat-api", "agents-api=agents-api"]))
    error_message = "A service's origin doesn't name it"
  }

  assert {
    condition = (aws_lb_listener.http.default_action[0].fixed_response[0].status_code == "404" &&
      alltrue([for name, rule in aws_lb_listener_rule.service :
    one(one(rule.condition).http_header).http_header_name == "X-Carepath-Service" && one(one(one(rule.condition).http_header).values) == name]))
    error_message = "The load balancer doesn't pick the service by its header"
  }

  # The only way in to the load balancer is from CloudFront, in one rule (the list counts as 55 of a group's 60)
  assert {
    condition = (aws_vpc_security_group_ingress_rule.cloudfront.prefix_list_id == "pl-cloudfront" &&
      aws_vpc_security_group_ingress_rule.cloudfront.cidr_ipv4 == null &&
    aws_vpc_security_group_ingress_rule.cloudfront.from_port == 80 && aws_vpc_security_group_ingress_rule.cloudfront.to_port == 80)
    error_message = "Others than CloudFront can reach the load balancer"
  }

  assert {
    condition = alltrue([for rule in aws_vpc_security_group_ingress_rule.nodes_from_alb :
    rule.cidr_ipv4 == null && rule.from_port == rule.to_port && rule.from_port >= 30001])
    error_message = "The nodes' ports are open to more than the load balancer"
  }

  assert {
    condition     = aws_s3_bucket_public_access_block.page[0].restrict_public_buckets && aws_s3_bucket_public_access_block.page[0].block_public_policy
    error_message = "The page's bucket is public"
  }

  # A missing page gets the app by a function on that one behaviour, so that an API's 404 stays a 404
  assert {
    condition     = length(aws_cloudfront_distribution.main[0].custom_error_response) == 0
    error_message = "Errors of the API would turn into the page"
  }
}

run "no_page_without_the_app" {
  command = plan

  module {
    source = "../../modules/front_door"
  }

  variables {
    name_prefix            = "carepath-demo"
    frontend               = false
    agent_callbacks        = false
    vpc_id                 = "vpc-test"
    private_subnet_ids     = ["subnet-a"]
    node_security_group_id = "sg-nodes"
    node_autoscaling_group = "asg"
    services               = { "agents-api" = { port = 8003, node_port = 30003, health_path = "/api/health" } }
  }

  assert {
    condition     = length(aws_s3_bucket.page) == 0 && aws_cloudfront_distribution.main[0].default_cache_behavior[0].target_origin_id == "agents-api"
    error_message = "A page without the app"
  }

  assert {
    condition     = strcontains(aws_cloudfront_function.path["nothing"].code, "statusCode: 404")
    error_message = "The other paths of agents-api can be reached"
  }
}

run "each_workload_is_hardened_and_reads_only_its_own" {
  command = plan

  module {
    source = "../../modules/workloads"
  }

  variables {
    namespace    = "carepath-demo"
    cluster_name = "test-cluster"
    aws_region   = "us-east-1"
    workloads = {
      one = { part = "app", image = "one:1", uid = 10001, port = 8001, secrets = { A = "/carepath/demo/one/A" } }
      two = { part = "app", image = "two:1", uid = 10001, port = 8002 }
    }
  }

  assert {
    condition = jsondecode(aws_iam_role_policy.read_secrets["one"].policy).Statement[0].Resource == [
      "arn:aws:ssm:us-east-1:123456789012:parameter/carepath/demo/one/A"
    ]
    error_message = "A workload may read other parameters than its own"
  }

  assert {
    condition = (keys(aws_iam_role.workload) == ["one"] &&
    jsondecode(aws_iam_role.workload["one"].assume_role_policy).Statement[0].Condition.StringEquals["aws:RequestTag/kubernetes-service-account"] == "one")
    error_message = "A role could be taken by another service account"
  }

  assert {
    condition = alltrue([for deployment in kubernetes_deployment_v1.workload : (
      deployment.spec[0].template[0].spec[0].security_context[0].run_as_non_root &&
      deployment.spec[0].template[0].spec[0].security_context[0].seccomp_profile[0].type == "RuntimeDefault" &&
      !deployment.spec[0].template[0].spec[0].automount_service_account_token &&
      !deployment.spec[0].template[0].spec[0].container[0].security_context[0].allow_privilege_escalation &&
      deployment.spec[0].template[0].spec[0].container[0].security_context[0].capabilities[0].drop == tolist(["ALL"]) &&
      length(deployment.spec[0].template[0].spec[0].container[0].resources[0].limits) == 2
    )])
    error_message = "A pod is not hardened"
  }

  assert {
    condition = (one([for v in kubernetes_deployment_v1.workload["one"].spec[0].template[0].spec[0].volume : v if v.name == "secrets"]).empty_dir[0].medium == "Memory" &&
      kubernetes_deployment_v1.workload["one"].spec[0].template[0].spec[0].init_container[0].name == "read-secrets" &&
    time_sleep.pod_identity.create_duration == "30s")
    error_message = "A workload doesn't read its secrets into memory, after its role has arrived"
  }
}

run "a_part_without_a_port_and_one_without_a_pod" {
  command = plan

  module {
    source = "../../modules/workloads"
  }

  variables {
    namespace    = "carepath-demo"
    cluster_name = "test-cluster"
    aws_region   = "us-east-1"
    workloads = {
      one   = { part = "app", image = "one:1", uid = 10001, probe_command = ["true"] }
      job   = { part = "app", image = "job:1", uid = 10001, secrets = { A = "/carepath/demo/job/A" }, identity_only = true }
      plain = { part = "app", image = "two:1", uid = 10001, port = 8002 }
    }
  }

  assert {
    condition     = keys(kubernetes_deployment_v1.workload) == ["one", "plain"] && keys(aws_iam_role.workload) == ["job"]
    error_message = "A job's identity has a pod, or has no role"
  }

  assert {
    condition = (kubernetes_deployment_v1.workload["one"].spec[0].template[0].spec[0].container[0].liveness_probe[0].exec[0].command == tolist(["true"]) &&
      length(kubernetes_deployment_v1.workload["one"].spec[0].template[0].spec[0].container[0].liveness_probe[0].tcp_socket) == 0 &&
      length(kubernetes_deployment_v1.workload["plain"].spec[0].template[0].spec[0].container[0].liveness_probe[0].tcp_socket) == 1 &&
    kubernetes_deployment_v1.workload["plain"].spec[0].template[0].spec[0].container[0].liveness_probe[0].period_seconds == 20)
    error_message = "A probe by command, or the usual one, is wrong"
  }
}

run "a_secret_in_a_manifest_is_refused" {
  command = plan

  module {
    source = "../../modules/workloads"
  }

  variables {
    namespace    = "carepath-demo"
    cluster_name = "test-cluster"
    aws_region   = "us-east-1"
    workloads = {
      one = { part = "app", image = "one:1", uid = 10001, port = 8001, env = { A = "x" }, secrets = { A = "/carepath/demo/one/A" } }
    }
  }

  expect_failures = [kubernetes_deployment_v1.workload]
}

run "one_nat_gateway" {
  command = plan

  module {
    source = "../../modules/network"
  }

  variables {
    name_prefix  = "carepath-demo"
    cluster_name = "test-cluster"
  }

  assert {
    condition     = length(aws_nat_gateway.main) == 1 && length(aws_route_table.private) == 2
    error_message = "More than one NAT gateway"
  }
}

run "google_may_call_one_model" {
  command = plan

  module {
    source = "../../modules/google_to_bedrock"
  }

  variables {
    name_prefix               = "carepath-demo"
    google_service_account_id = "123456789012345678901"
    bedrock_model             = "global.anthropic.claude-haiku-5-5"
    bedrock_region            = "us-east-1"
  }

  assert {
    condition = (jsondecode(aws_iam_role.google.assume_role_policy).Statement[0].Condition.StringEquals["accounts.google.com:oaud"] == "carepath-bedrock" &&
      jsondecode(aws_iam_role.google.assume_role_policy).Statement[0].Condition.StringEquals["accounts.google.com:sub"] == "123456789012345678901" &&
    aws_iam_role.google.max_session_duration == 3600)
    error_message = "Another Google identity could take the role, or for longer"
  }

  assert {
    condition     = length(jsondecode(aws_iam_role_policy.bedrock.policy).Statement) == 3
    error_message = "Not AWS's three statements"
  }
}
