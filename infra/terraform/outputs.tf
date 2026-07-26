output "region"         { value = data.aws_region.current.name }
output "account_id"     { value = local.account_id }
output "resource_prefix"{ value = local.name_prefix }

output "quickstart" {
  value = <<EOT
# --- After apply -----------------------------------------------------------
# 1. Build & push the agent image
#    aws ecr get-login-password --region ${data.aws_region.current.name} \
#      | docker login --username AWS --password-stdin ${local.account_id}.dkr.ecr.${data.aws_region.current.name}.amazonaws.com
#    docker build -f Dockerfile.lambda -t observability-full-stack-agent .
#    docker tag observability-full-stack-agent:latest ${aws_ecr_repository.agent.repository_url}:latest
#    docker push ${aws_ecr_repository.agent.repository_url}:latest
#
# 2. Trigger the daily pipeline manually
#    aws stepfunctions start-execution \
#      --state-machine-arn ${aws_sfn_state_machine.pipeline.arn}
#
# 3. Query Athena
#    aws athena start-query-execution \
#      --query-string "SELECT * FROM ${aws_glue_catalog_database.main.name}.gold_financials LIMIT 10" \
#      --work-group ${aws_athena_workgroup.main.name} \
#      --result-configuration OutputLocation=s3://${aws_s3_bucket.athena_results.bucket}/
EOT
}
