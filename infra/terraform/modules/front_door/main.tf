# Front door: the one public address. CloudFront serves HTTPS, and reaches the services through one private load balancer:
#
#   browser -> CloudFront (adds the caller's address to X-Forwarded-For) -> internal ALB -> node's port -> pod
#
# Each service is an origin of its own with the same private connection, and CloudFront marks its requests with the header
# X-Carepath-Service (over any that a caller sends). The load balancer picks the service by that header. It leaves
# X-Forwarded-For as it is, so CloudFront's is still the last address in it when a request reaches a pod, which is the one
# that carepath_common/limits.py counts (TRUST_X_FORWARDED_FOR). Nothing else can reach the load balancer: it has no public
# address, and accepts only CloudFront. No Kubernetes "LoadBalancer" service is used: Terraform wouldn't know of those.
#
# The load balancer overwrites X-Forwarded-Proto with "http", so the app knows that callers use HTTPS from APP_URL instead.

locals {
  header = "X-Carepath-Service"

  # Paths, and which service gets them. Order counts: the first match wins. Only what somebody outside needs is here
  behaviors = concat(
    contains(keys(var.services), "chat-api") ? [
      { path = "/api/triage*", service = "chat-api", function = "api" },
      { path = "/api/llm-modes", service = "chat-api", function = "api" },
    ] : [],
    contains(keys(var.services), "db-api") ? concat(
      [{ path = "/api/*", service = "db-api", function = "api" }],
      # The agents' way back into the app, for an agent service that isn't in this cluster
      var.agent_callbacks ? [
        { path = "/agent-tools/*", service = "db-api", function = "plain" },
        { path = "/agent-model/*", service = "db-api", function = "plain" },
      ] : [],
      # The addresses that the growth chart and its record server give each other, built from APP_URL
      [
        { path = "/fhir/*", service = "db-api", function = "plain" },
        { path = "/growth-chart/*", service = "db-api", function = "plain" },
      ],
    ) : [],
    contains(keys(var.services), "agents-api") ? [
      { path = "/agents-service/*", service = "agents-api", function = "agents" },
    ] : [],
  )

  functions = { for name in concat(["api", "plain", "agents"], var.frontend ? ["page"] : ["nothing"]) :
  name => file("${path.module}/functions/${name}.js") }

  default_origin = var.frontend ? "page" : "agents-api"
}

#================================
# Internal load balancer
#================================

resource "aws_security_group" "alb" {
  name        = "${var.name_prefix}-alb"
  description = "The internal load balancer: CloudFront in, the nodes out"
  vpc_id      = var.vpc_id
}

data "aws_ec2_managed_prefix_list" "cloudfront" {
  name = "com.amazonaws.global.cloudfront.origin-facing"
}

# CloudFront's private connection comes from the addresses in this list (AWS's first choice of the two for VPC origins:
# the other, its own security group, exists only after the connection does). The list counts as 55 rules of a group's 60
resource "aws_vpc_security_group_ingress_rule" "cloudfront" {
  security_group_id = aws_security_group.alb.id
  description       = "CloudFront only"
  prefix_list_id    = data.aws_ec2_managed_prefix_list.cloudfront.id
  ip_protocol       = "tcp"
  from_port         = 80
  to_port           = 80
}

resource "aws_vpc_security_group_egress_rule" "to_nodes" {
  for_each = var.services

  security_group_id            = aws_security_group.alb.id
  referenced_security_group_id = var.node_security_group_id
  ip_protocol                  = "tcp"
  from_port                    = each.value.node_port
  to_port                      = each.value.node_port
}

resource "aws_vpc_security_group_ingress_rule" "nodes_from_alb" {
  for_each = var.services

  security_group_id            = var.node_security_group_id
  description                  = "${each.key} from the load balancer"
  referenced_security_group_id = aws_security_group.alb.id
  ip_protocol                  = "tcp"
  from_port                    = each.value.node_port
  to_port                      = each.value.node_port
}

resource "aws_lb" "main" {
  name               = "${var.name_prefix}-alb"
  internal           = true
  load_balancer_type = "application"
  subnets            = var.private_subnet_ids # In two zones at least
  security_groups    = [aws_security_group.alb.id]

  idle_timeout               = 120
  drop_invalid_header_fields = true
  xff_header_processing_mode = "preserve"
}

resource "aws_lb_target_group" "service" {
  for_each = var.services

  name                 = "${var.name_prefix}-${each.key}"
  port                 = each.value.node_port
  protocol             = "HTTP"
  target_type          = "instance"
  vpc_id               = var.vpc_id
  deregistration_delay = 30

  health_check {
    protocol = "HTTP"
    path     = each.value.health_path
  }
}

# A request that names no service gets nothing
resource "aws_lb_listener" "http" {
  load_balancer_arn = aws_lb.main.arn
  port              = 80
  protocol          = "HTTP"

  default_action {
    type = "fixed-response"

    fixed_response {
      content_type = "text/plain"
      message_body = "Not found"
      status_code  = "404"
    }
  }
}

resource "aws_lb_listener_rule" "service" {
  for_each = var.services

  listener_arn = aws_lb_listener.http.arn
  priority     = index(sort(keys(var.services)), each.key) + 1

  condition {
    http_header {
      http_header_name = local.header
      values           = [each.key]
    }
  }

  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.service[each.key].arn
  }
}

resource "aws_autoscaling_attachment" "service" {
  for_each = var.services

  autoscaling_group_name = var.node_autoscaling_group
  lb_target_group_arn    = aws_lb_target_group.service[each.key].arn
}

#================================
# The page's files
#================================

# Private. Only this distribution reads it
resource "aws_s3_bucket" "page" {
  count = var.frontend ? 1 : 0

  bucket_prefix = "${var.name_prefix}-page-" # Bucket names are shared by all accounts
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "page" {
  count = var.frontend ? 1 : 0

  bucket                  = aws_s3_bucket.page[0].id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_cloudfront_origin_access_control" "page" {
  count = var.frontend ? 1 : 0

  name                              = "${var.name_prefix}-page"
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

resource "aws_s3_bucket_policy" "page" {
  count = var.frontend && var.public ? 1 : 0

  bucket = aws_s3_bucket.page[0].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "cloudfront.amazonaws.com" }
      Action    = "s3:GetObject"
      Resource  = "${aws_s3_bucket.page[0].arn}/*"
      Condition = { StringEquals = { "AWS:SourceArn" = aws_cloudfront_distribution.main[0].arn } }
    }]
  })

  depends_on = [aws_s3_bucket_public_access_block.page]
}

#================================
# CloudFront
#================================

# The one private connection, which every service's origin uses
resource "aws_cloudfront_vpc_origin" "alb" {
  vpc_origin_endpoint_config {
    name                   = "${var.name_prefix}-alb"
    arn                    = aws_lb.main.arn
    http_port              = 80
    https_port             = 443 # Required, and not used
    origin_protocol_policy = "http-only"

    origin_ssl_protocols {
      items    = ["TLSv1.2"]
      quantity = 1
    }
  }

  # The load balancer must be ready to take traffic when the connection is made
  depends_on = [aws_lb_listener_rule.service, aws_vpc_security_group_ingress_rule.cloudfront]
}

data "aws_cloudfront_cache_policy" "none" {
  name = "Managed-CachingDisabled"
}

data "aws_cloudfront_cache_policy" "page" {
  name = "Managed-CachingOptimized"
}

data "aws_cloudfront_origin_request_policy" "api" {
  name = "Managed-AllViewerExceptHostHeader"
}

resource "aws_cloudfront_function" "path" {
  for_each = local.functions

  name    = "${var.name_prefix}-${each.key}"
  runtime = "cloudfront-js-2.0"
  code    = each.value
}

# As SECURITY_HEADERS in service_combined/app.py
resource "aws_cloudfront_response_headers_policy" "security" {
  name = "${var.name_prefix}-security"

  security_headers_config {
    content_security_policy {
      content_security_policy = "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
      override                = true
    }
    content_type_options {
      override = true
    }
    frame_options {
      frame_option = "DENY"
      override     = true
    }
    referrer_policy {
      referrer_policy = "no-referrer"
      override        = true
    }
    strict_transport_security {
      access_control_max_age_sec = 31536000
      override                   = true
    }
  }

  custom_headers_config {
    items {
      header   = "Permissions-Policy"
      value    = "camera=(), geolocation=(), microphone=()"
      override = true
    }
  }
}

resource "aws_cloudfront_distribution" "main" {
  count = var.public ? 1 : 0

  enabled             = true
  is_ipv6_enabled     = true
  comment             = var.name_prefix
  price_class         = "PriceClass_100"
  default_root_object = var.frontend ? "index.html" : null

  dynamic "origin" {
    for_each = var.services
    content {
      origin_id   = origin.key
      domain_name = aws_lb.main.dns_name

      custom_header {
        name  = local.header
        value = origin.key
      }

      vpc_origin_config {
        vpc_origin_id       = aws_cloudfront_vpc_origin.alb.id
        origin_read_timeout = 60
      }
    }
  }

  dynamic "origin" {
    for_each = var.frontend ? [1] : []
    content {
      origin_id                = "page"
      domain_name              = aws_s3_bucket.page[0].bucket_regional_domain_name
      origin_access_control_id = aws_cloudfront_origin_access_control.page[0].id
    }
  }

  dynamic "ordered_cache_behavior" {
    for_each = local.behaviors
    content {
      path_pattern               = ordered_cache_behavior.value.path
      target_origin_id           = ordered_cache_behavior.value.service
      viewer_protocol_policy     = "https-only"
      allowed_methods            = ["GET", "HEAD", "OPTIONS", "PUT", "POST", "PATCH", "DELETE"]
      cached_methods             = ["GET", "HEAD"]
      cache_policy_id            = data.aws_cloudfront_cache_policy.none.id
      origin_request_policy_id   = data.aws_cloudfront_origin_request_policy.api.id
      response_headers_policy_id = aws_cloudfront_response_headers_policy.security.id

      function_association {
        event_type   = "viewer-request"
        function_arn = aws_cloudfront_function.path[ordered_cache_behavior.value.function].arn
      }
    }
  }

  # The page. Without one, there's nothing here: a 404 that no service is asked for
  default_cache_behavior {
    target_origin_id           = local.default_origin
    viewer_protocol_policy     = "redirect-to-https"
    allowed_methods            = ["GET", "HEAD", "OPTIONS"]
    cached_methods             = ["GET", "HEAD"]
    cache_policy_id            = var.frontend ? data.aws_cloudfront_cache_policy.page.id : data.aws_cloudfront_cache_policy.none.id
    response_headers_policy_id = aws_cloudfront_response_headers_policy.security.id
    compress                   = true

    function_association {
      event_type   = "viewer-request"
      function_arn = aws_cloudfront_function.path[var.frontend ? "page" : "nothing"].arn
    }
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  viewer_certificate {
    cloudfront_default_certificate = true
  }
}
