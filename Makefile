.PHONY: help up down ingest features agent test lint tf-fmt tf-plan tf-apply build-lambda

help:
	@echo "make up            - start Airflow + agent + observability stack"
	@echo "make down          - tear the stack down"
	@echo "make ingest        - run bronze -> silver -> gold locally (no Airflow)"
	@echo "make features      - build the feature store locally"
	@echo "make agent         - run the agent API locally without Docker"
	@echo "make test          - run pytest"
	@echo "make lint          - ruff check"
	@echo "make tf-fmt        - terraform fmt + validate"
	@echo "make tf-plan       - terraform plan (needs vars)"
	@echo "make build-lambda  - build the agent Lambda container image"

up:
	docker compose up -d

down:
	docker compose down

ingest:
	PYTHONPATH=. python -m src.ingestion.bronze
	PYTHONPATH=. python -m src.transformation.silver
	PYTHONPATH=. python -m src.transformation.gold

features:
	PYTHONPATH=. python -m src.feature_engineering.feature_store

agent:
	PYTHONPATH=. uvicorn src.agent.server:app --host 0.0.0.0 --port 8000 --reload

test:
	PYTHONPATH=. pytest -q

lint:
	ruff check src tests

tf-fmt:
	cd infra/terraform && terraform fmt -recursive -check && terraform validate

tf-plan:
	cd infra/terraform && terraform plan

tf-apply:
	cd infra/terraform && terraform apply

build-lambda:
	docker build -f Dockerfile.lambda -t observability-full-stack-agent:latest .
