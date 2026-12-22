locals {
  pattern = jsonencode({
    source        = ["aws.signin"]
    "detail-type" = ["AWS Service Event via CloudTrail"]
    account       = [var.account_id]
    detail = {
      eventSource         = ["signin.amazonaws.com"]
      eventName           = ["CredentialVerification"]
      additionalEventData = { CredentialType = ["PASSWORD"] }
      serviceEventDetails = { CredentialVerification = ["Failure"] }
      userIdentity = {
        type       = ["IdentityCenterUser"]
        onBehalfOf = { identityStoreArn = [local.store_arn], userId = [local.user_id] }
      }
    }
  })
}

resource "aws_cloudwatch_event_bus" "demo" {
  name = local.name
}

resource "aws_cloudwatch_event_rule" "collect" {
  for_each      = local.regions
  region        = each.key
  name          = "${local.name}-collect"
  event_pattern = local.pattern
}

resource "aws_iam_role" "forward" {
  name = "${local.name}-forward"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow", Principal = { Service = "events.amazonaws.com" }, Action = "sts:AssumeRole"
      Condition = {
        ArnEquals = { "aws:SourceArn" = [for r in aws_cloudwatch_event_rule.collect : r.arn] }
      }
    }]
  })
}

resource "aws_iam_role_policy" "forward" {
  name = local.name
  role = aws_iam_role.forward.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = "events:PutEvents"
      Resource = aws_cloudwatch_event_bus.demo.arn
    }]
  })
}

resource "aws_cloudwatch_event_target" "forward" {
  for_each   = aws_cloudwatch_event_rule.collect
  region     = each.key
  target_id  = "SendToPrimary"
  rule       = each.value.name
  arn        = aws_cloudwatch_event_bus.demo.arn
  role_arn   = aws_iam_role.forward.arn
  depends_on = [aws_iam_role_policy.forward, aws_cloudwatch_event_target.invoke]
}

resource "aws_cloudwatch_event_rule" "dispatch" {
  name           = "${local.name}-dispatch"
  event_bus_name = aws_cloudwatch_event_bus.demo.name
  event_pattern  = local.pattern
}

resource "aws_lambda_permission" "events" {
  statement_id  = "AllowDemoRule"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.demo.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.dispatch.arn
}

resource "aws_cloudwatch_event_target" "invoke" {
  target_id      = "Lockout"
  rule           = aws_cloudwatch_event_rule.dispatch.name
  event_bus_name = aws_cloudwatch_event_bus.demo.name
  arn            = aws_lambda_function.demo.arn
  depends_on     = [aws_lambda_permission.events]
}
