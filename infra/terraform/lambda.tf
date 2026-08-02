resource "aws_iam_role" "agent_lambda" {
  name = "${local.name_prefix}-agent-lambda"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action = "sts:AssumeRole"
      Effect = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "agent_lambda_basic" {
  role       = aws_iam_role.agent_lambda.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

# Data + catalog access
resource "aws_iam_role_policy" "agent_lambda_data" {
  role = aws_iam_role.agent_lambda.name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "s3:GetObject",
          "s3:ListBucket",
          "s3:PutObject",
        ]
        Resource = [
          aws_s3_bucket.data.arn,
          "${aws_s3_bucket.data.arn}/*",
          aws_s3_bucket.athena_results.arn,
          "${aws_s3_bucket.athena_results.arn}/*",
        ]
      },
      {
        Effect = "Allow"
        Action = [
          "athena:StartQueryExecution",
          "athena:GetQueryExecution",
          "athena:GetQueryResults",
          "athena:StopQueryExecution",
        ]
        Resource = aws_athena_workgroup.main.arn
      },
      {
        Effect = "Allow"
        Action = ["glue:GetDatabase","glue:GetTable","glue:GetPartitions"]
        Resource = "*"
      },
      {
        Effect = "Allow"
        Action = ["ssm:GetParameter"]
        Resource = "arn:aws:ssm:${data.aws_region.current.name}:${local.account_id}:parameter${var.anthropic_api_key_ssm_name}"
      },
      {
        Effect = "Allow"
        Action = ["cloudwatch:PutMetricData"]
        Resource = "*"
        Condition = {
          StringEquals = { "cloudwatch:namespace" = "ObservabilityFullStack" }
        }
      },
    ]
  })
}

resource "aws_lambda_function" "agent" {
  function_name = "${local.name_prefix}-agent"
  role          = aws_iam_role.agent_lambda.arn
  package_type  = "Image"
  image_uri     = var.lambda_image_uri

  memory_size   = 2048
  timeout       = 60
  architectures = ["x86_64"]

  environment {
    variables = {
      STORAGE_BACKEND             = "s3"
      DATA_BUCKET                 = aws_s3_bucket.data.bucket
      DATA_PREFIX                 = var.project
      ATHENA_DATABASE             = aws_glue_catalog_database.main.name
      ATHENA_WORKGROUP            = aws_athena_workgroup.main.name
      ATHENA_OUTPUT_LOCATION      = "s3://${aws_s3_bucket.athena_results.bucket}/"
      CLOUDWATCH_ENABLED          = "true"
      CLOUDWATCH_NAMESPACE        = "ObservabilityFullStack"
      OTEL_SERVICE_NAME           = "sec-edgar-agent-lambda"
      ANTHROPIC_API_KEY_SSM_NAME  = var.anthropic_api_key_ssm_name
      ENV                         = var.environment
      LOG_JSON                    = "true"
    }
  }

  tracing_config { mode = "Active" }  # X-Ray sampling

  # Reserved concurrency to cap Anthropic spend
  reserved_concurrent_executions = 10
}

resource "aws_lambda_function_url" "agent" {
  count               = var.expose_function_url ? 1 : 0
  function_name       = aws_lambda_function.agent.function_name
  authorization_type  = "AWS_IAM"
  invoke_mode         = "BUFFERED"
}

output "agent_lambda_arn" { value = aws_lambda_function.agent.arn }
output "agent_function_url" {
  value = try(aws_lambda_function_url.agent[0].function_url, null)
}
