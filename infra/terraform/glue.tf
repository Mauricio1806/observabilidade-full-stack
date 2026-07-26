resource "aws_glue_catalog_database" "main" {
  name        = replace(var.project, "-", "_")
  description = "SEC EDGAR medallion catalog"
}

resource "aws_iam_role" "glue_crawler" {
  name = "${local.name_prefix}-glue-crawler"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action = "sts:AssumeRole"
      Effect = "Allow"
      Principal = { Service = "glue.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "glue_service" {
  role       = aws_iam_role.glue_crawler.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSGlueServiceRole"
}

resource "aws_iam_role_policy" "glue_s3" {
  role = aws_iam_role.glue_crawler.name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["s3:GetObject", "s3:ListBucket"]
      Resource = [
        aws_s3_bucket.data.arn,
        "${aws_s3_bucket.data.arn}/*",
      ]
    }]
  })
}

resource "aws_glue_crawler" "medallion" {
  name          = "${local.name_prefix}-medallion"
  database_name = aws_glue_catalog_database.main.name
  role          = aws_iam_role.glue_crawler.arn
  schedule      = "cron(0 6 * * ? *)"  # 06:00 UTC daily

  s3_target {
    path = "s3://${aws_s3_bucket.data.bucket}/${var.project}/bronze/"
  }
  s3_target {
    path = "s3://${aws_s3_bucket.data.bucket}/${var.project}/silver/"
  }
  s3_target {
    path = "s3://${aws_s3_bucket.data.bucket}/${var.project}/gold/"
  }
  s3_target {
    path = "s3://${aws_s3_bucket.data.bucket}/${var.project}/features/"
  }
}

resource "aws_athena_workgroup" "main" {
  name = local.name_prefix
  configuration {
    enforce_workgroup_configuration = true
    publish_cloudwatch_metrics_enabled = true
    bytes_scanned_cutoff_per_query = 1073741824  # 1 GB safety cap
    result_configuration {
      output_location = "s3://${aws_s3_bucket.athena_results.bucket}/"
      encryption_configuration { encryption_option = "SSE_S3" }
    }
  }
}

output "glue_database"     { value = aws_glue_catalog_database.main.name }
output "athena_workgroup"  { value = aws_athena_workgroup.main.name }
