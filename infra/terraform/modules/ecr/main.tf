# ECR Module - one image registry for each image that this deployment runs

resource "aws_ecr_repository" "service" {
  for_each = toset(var.names)

  name                 = "carepath-${each.key}"
  image_tag_mutability = "MUTABLE"
  force_delete         = true # So that destroy works with images in it

  image_scanning_configuration {
    scan_on_push = true
  }

  encryption_configuration {
    encryption_type = "AES256"
  }

  tags = {
    Name    = "carepath-${each.key}"
    Service = each.key
  }
}

resource "aws_ecr_lifecycle_policy" "service" {
  for_each = aws_ecr_repository.service

  repository = each.value.name

  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Keep the last 10 images"
      selection    = { tagStatus = "any", countType = "imageCountMoreThan", countNumber = 10 }
      action       = { type = "expire" }
    }]
  })
}
