data "aws_ssoadmin_instances" "current" {}

locals {
  name      = "idc-lockout-demo"
  regions   = setunion([var.region], var.additional_regions)
  store_id  = one(data.aws_ssoadmin_instances.current.identity_store_ids)
  store_arn = "arn:aws:identitystore::${var.account_id}:identitystore/${local.store_id}"
  user_id   = aws_identitystore_user.demo.user_id
}

# No assignments, group memberships or credentials are provisioned.
resource "aws_identitystore_user" "demo" {
  identity_store_id = local.store_id
  user_name         = local.name
  display_name      = "Lockout Demo"
  name {
    given_name  = "Lockout"
    family_name = "Demo"
  }
  dynamic "emails" {
    for_each = nonsensitive(var.test_email != null) ? [1] : []
    content {
      value   = var.test_email
      primary = true
      type    = "work"
    }
  }
}

resource "aws_dynamodb_table" "failures" {
  name         = local.name
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "UserId"
  attribute {
    name = "UserId"
    type = "S"
  }
  ttl {
    attribute_name = "ExpiresAt"
    enabled        = true
  }
}

resource "aws_cloudwatch_log_group" "demo" {
  name              = "/aws/lambda/${local.name}"
  retention_in_days = 7
}

resource "aws_iam_role" "function" {
  name = "${local.name}-lambda"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow", Principal = { Service = "lambda.amazonaws.com" }, Action = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "function" {
  name = local.name
  role = aws_iam_role.function.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["dynamodb:GetItem", "dynamodb:PutItem"]
        Resource = aws_dynamodb_table.failures.arn
      },
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.demo.arn}:*"
      },
      {
        Effect   = "Allow"
        Action   = ["identitystore:UpdateUser"]
        Resource = [local.store_arn, "arn:aws:identitystore:::user/${local.user_id}"]
      }
    ]
  })
}

data "archive_file" "function" {
  type        = "zip"
  source_file = "${path.module}/src/handler.py"
  output_path = "${path.module}/.terraform/handler.zip"
}

resource "aws_lambda_function" "demo" {
  function_name    = local.name
  role             = aws_iam_role.function.arn
  filename         = data.archive_file.function.output_path
  source_code_hash = data.archive_file.function.output_base64sha256
  runtime          = "python3.13"
  handler          = "handler.lambda_handler"
  timeout          = 30
  memory_size      = 128
  environment {
    variables = {
      ACCOUNT_ID     = var.account_id
      STORE_ARN      = local.store_arn
      TARGET_USER_ID = local.user_id
      TABLE_NAME     = aws_dynamodb_table.failures.name
      THRESHOLD      = tostring(var.threshold)
      WINDOW_SECONDS = tostring(var.window_seconds)
      REGIONS        = join(",", sort(tolist(local.regions)))
    }
  }
  depends_on = [aws_iam_role_policy.function]
}

output "demo" {
  value = {
    profile        = var.profile
    account        = var.account_id
    region         = var.region
    regions        = sort(tolist(local.regions))
    store_id       = local.store_id
    store_arn      = local.store_arn
    user_id        = local.user_id
    user_name      = aws_identitystore_user.demo.user_name
    table          = aws_dynamodb_table.failures.name
    function_name  = aws_lambda_function.demo.function_name
    rule           = aws_cloudwatch_event_rule.dispatch.name
    bus            = aws_cloudwatch_event_bus.demo.name
    threshold      = var.threshold
    window_seconds = var.window_seconds
  }
}
