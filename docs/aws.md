# AWS deployment

The full stack is expressed as Terraform under [`infra/terraform/`](../infra/terraform). Below is the resource inventory and the "why".

## Resources created

| Resource | Terraform file | Purpose |
| :--- | :--- | :--- |
| `aws_s3_bucket.data` | `s3.tf` | Medallion data lake, versioned + SSE-S3 |
| `aws_s3_bucket.athena_results` | `s3.tf` | Query result bucket with 7-day expiration |
| `aws_s3_bucket_lifecycle_configuration` | `s3.tf` | Bronze → Glacier after 90 days |
| `aws_glue_catalog_database.main` | `glue.tf` | Hive metastore for Athena + Redshift Spectrum |
| `aws_glue_crawler.medallion` | `glue.tf` | Daily crawler covering all four layers |
| `aws_athena_workgroup.main` | `glue.tf` | 1 GB per-query scan cap, CloudWatch metrics on |
| `aws_ecr_repository.agent` | `pipeline.tf` | Container image for the agent Lambda |
| `aws_lambda_function.agent` | `lambda.tf` | Container-based agent, arm64, 2 GB, 60 s timeout, 10 reserved concurrency |
| `aws_lambda_function_url.agent` | `lambda.tf` | IAM-authenticated invocation URL |
| `aws_sfn_state_machine.pipeline` | `pipeline.tf` | Bronze → Silver → Gold → Features → RegisterCatalog |
| `aws_scheduler_schedule.pipeline_daily` | `pipeline.tf` | EventBridge Scheduler cron 05:00 UTC |
| IAM roles for Glue, Lambda, SFN, Scheduler | scattered | Least-privilege, resource-scoped where possible |

## Networking notes

The default template uses public S3 + Glue endpoints. For a locked-down VPC deployment:

1. Add a `aws_vpc_endpoint` for `com.amazonaws.<region>.s3` (Gateway) and one Interface endpoint each for `athena`, `glue`, `logs`, `secretsmanager` (or SSM).
2. Move the Lambda into `vpc_config`. Cold starts add ~2s on first invocation.
3. Drop the `aws_lambda_function_url` and put the function behind API Gateway + WAF instead.

## Cost knobs

The bill is dominated by three things — all capped by default:

| Item | Cap | Where |
| :--- | :--- | :--- |
| Anthropic API spend | 10 concurrent Lambda invocations | `reserved_concurrent_executions` in `lambda.tf` |
| Athena scan | 500 MB / query (agent), 1 GB / query (workgroup) | `athena_client.py` + `aws_athena_workgroup` |
| S3 | Bronze → Glacier after 90 days | `aws_s3_bucket_lifecycle_configuration` |
| Query results | 7-day TTL | second lifecycle rule |

## Observability integration on AWS

Two paths, non-exclusive:

- **AWS-native**: Set `CLOUDWATCH_ENABLED=true`; agent + batch jobs emit metrics to CloudWatch. Lambda uses X-Ray active tracing.
- **OTel + Grafana**: Deploy the [ADOT Collector](https://aws.amazon.com/otel/) as a Lambda extension or an ECS sidecar; point `OTEL_EXPORTER_OTLP_ENDPOINT` at it. All spans/metrics/logs flow to Tempo/Prometheus/Loki running on EKS or Amazon Managed Grafana / Prometheus.

## Secret handling

The Anthropic API key is fetched at Lambda cold start from SSM Parameter Store at `/observability-full-stack/anthropic-api-key` (name is configurable via `var.anthropic_api_key_ssm_name`). The IAM policy is scoped to that single parameter — no wildcard SSM access.

For higher-value deployments, swap SSM for Secrets Manager with automatic rotation. The Lambda handler doesn't care.

## Manual apply

```bash
cd infra/terraform
terraform init
terraform plan \
    -var="data_bucket_name=my-globally-unique-lakehouse" \
    -var="lambda_image_uri=<account>.dkr.ecr.us-east-1.amazonaws.com/observability-full-stack-agent:latest"
terraform apply
```

## From-scratch bootstrap

1. Create the SSM parameter with the Anthropic key.
2. `terraform apply` — this creates the ECR repo among other things.
3. Build and push the Lambda image (see the `terraform output quickstart`).
4. Trigger the state machine manually the first time to seed all four layers.
5. Point Grafana or CloudWatch dashboards at the emitted metrics.

## Redshift Spectrum

`infra/sql/redshift_spectrum.sql` mounts the Glue catalog as an external schema so a Redshift cluster can query the S3 medallion without ingestion. A materialised view (`mv_top_movers`) refreshes nightly for the BI tier.

This is the pattern you want if you have Tableau / Power BI on Redshift and want to expose the lakehouse without a second ETL.
