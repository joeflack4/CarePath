.PHONY: help targets target-on target-off runs-on require-aws-on install-dev install-features test test-e2e user-guide-media run-combined \
guidelines-load run-guidelines hub-up hub-down hub-check hub-logs k8s-restart-hub \
install-db-api install-chat install-chat-llm run-db-api run-chat generate-synthetic load-synthetic download-llm-model test-triage test-triage-cloud \
test-triage-local mongo-local-install-macos mongo-local-start-macos docker-build-db-api docker-build-chat docker-build-agents docker-build-combined \
docker-run-combined docker-build-all aws-login aws-secret aws-secrets aws-secrets-check aws-google-setup aws-secrets-remove aws-init aws-plan \
aws-up aws-apply aws-down aws-budget require-aws-account aws-images aws-page aws-tunnel aws-status aws-leftovers ecr-login tf-init tf-plan tf-apply tf-destroy deploy-db-api deploy-chat \
deploy-all docker-push-all docker-push-db-api docker-push-chat k8s-config k8s-status k8s-get-urls k8s-pods-list k8s-logs k8s-restart-db-api \
k8s-restart-chat k8s-restart-agents k8s-history k8s-rollback-db-api k8s-rollback-chat frontend-install frontend-build frontend-deploy \
frontend-dev frontend-dev-local frontend-dev-cloud

# Default target
help:
	@echo "CarePath AI - Available Make Targets"
	@echo ""
	@echo "Deployment targets (switches are in deploy/targets.json):"
	@echo "  make targets             - Show which targets are on"
	@echo "  make target-on t=TARGET  - Switch a target on (t=aws or t=cloudrun)"
	@echo "  make target-off t=TARGET - Switch a target off"
	@echo "  make runs-on t=aws app=eks agents=cloudrun ingestion=eks - Choose what runs where (app, ingestion: cloudrun|eks, agents: cloudrun|aws)"
	@echo ""
	@echo "AWS (docs/deploy.md). It costs money while it runs. yes=1 asks nothing:"
	@echo "  make aws-budget limit=N email=X - A monthly budget with email alerts. Do this first"
	@echo "  make aws-secrets         - Make the generated secrets that are missing"
	@echo "  make aws-secret name=X   - Add or change one secret (asks for it, hidden)"
	@echo "  make aws-secrets-check   - Show which secrets are there (never their values)"
	@echo "  make aws-google-setup    - For the mixed choices: the Cloud Run side's account and secrets"
	@echo "  make aws-secrets-remove  - Delete the parameters (asks first)"
	@echo "  make aws-plan            - Show what would change"
	@echo "  make aws-up              - Create and deploy everything that runs on AWS (needs aws on)"
	@echo "                             public=0: no public address (CloudFront). Then: make aws-tunnel"
	@echo "  make aws-status          - Addresses and pods"
	@echo "  make aws-down            - Destroy it all (also works with aws off)"
	@echo "  make aws-leftovers       - List what is left that costs money"
	@echo ""
	@echo "Tests and the single-service app:"
	@echo "  make install-dev         - Install what the tests need"
	@echo "  make test                - Run the Python tests (both deployment shapes)"
	@echo "  make test-e2e            - Run the browser tests against http://localhost:8080"
	@echo "  make user-guide-media    - Take the user guide's screenshots and GIFs again (only=chat for some)"
	@echo "  make run-combined        - Run everything as one service on port 8080, no MongoDB needed"
	@echo "  make docker-run-combined - The same, in the Cloud Run container"
	@echo "  make guidelines-load     - Fill the guideline search's database from data/guidelines"
	@echo "  make run-guidelines      - Start the guideline search on port 8020"
	@echo "  make hub-up              - Start the data hub with Docker: Kafka, Airflow, Postgres, its API on port 8010"
	@echo "  make hub-check           - Send it sample files and check what comes out"
	@echo "  make hub-logs s=NAME     - Follow its logs (all services without s)"
	@echo "  make hub-down            - Stop it (v=1 deletes its data too)"
	@echo ""
	@echo "Development:"
	@echo "  make install-db-api      - Install dependencies for service_db_api"
	@echo "  make install-chat        - Install dependencies for service_chat"
	@echo "  make install-chat-llm    - Install LLM dependencies for service_chat"
	@echo "  make run-db-api          - Run db API locally with uvicorn"
	@echo "  make run-chat            - Run chat API locally with uvicorn"
	@echo "  make generate-synthetic  - Generate synthetic data files"
	@echo "  make load-synthetic      - Load synthetic data into MongoDB"
	@echo "  make download-llm-model  - Download Qwen3-4B-Thinking-2507 model"
	@echo "  make test-triage         - Test the /triage endpoint (requires services running)"
	@echo "                             Usage: make test-triage m='your question here'"
	@echo ""
	@echo "Docker / Build:"
	@echo "  make docker-build-db-api - Build Docker image for db-api"
	@echo "  make docker-build-chat   - Build Docker image for chat-api"
	@echo "  make docker-build-agents - Build Docker image for the agent service on AWS"
	@echo ""
	@echo "Kubernetes (AWS):"
	@echo "  make k8s-config          - Configure kubectl for the cluster"
	@echo "  make k8s-status          - Show deployments, pods and services"
	@echo "  make k8s-logs s=SERVICE  - View logs (db-api, chat-api, agents-api, agents-worker, temporal,"
	@echo "                             hub, kafka, airflow-api-server, airflow-scheduler, airflow-dag-processor, airflow-triggerer)"
	@echo "  make k8s-restart-hub     - Restart the hub and Airflow"
	@echo "  make k8s-restart-db-api  - Restart pods (also -chat, -agents), for a new secret"
	@echo "  make k8s-rollback-chat   - Go back one version (also -db-api)"
	@echo ""
	@echo "Frontend:"
	@echo "  make frontend-install        - Install frontend dependencies"
	@echo "  make frontend-dev-local      - Run frontend dev server (local APIs)"
	@echo "  make frontend-dev-cloud      - Run frontend dev server (APIs on AWS)"
	@echo ""
	@echo "Load Testing:"
	@echo "  make install-load-tests      - Install Locust load testing dependencies"
	@echo "  make load-test-db-api        - Run DB API load test (default settings)"
	@echo "  make load-test-chat          - Run Chat API load test (default settings)"
	@echo "  make load-test-db-api-10rps  - DB API load test at 10 RPS"
	@echo "  make load-test-db-api-100rps - DB API load test at 100 RPS"
	@echo "  make load-test-db-api-1000rps - DB API load test at 1000 RPS"
	@echo "  make load-test-chat-10rps    - Chat API load test at 10 RPS"
	@echo "  make load-test-chat-100rps   - Chat API load test at 100 RPS"
	@echo "  make load-test-chat-1000rps  - Chat API load test at 1000 RPS"
	@echo "  make load-test-web-db-api    - Start Locust web UI for DB API"
	@echo "  make load-test-web-chat      - Start Locust web UI for Chat API"
	@echo "  make load-test-results       - Display results from last load test"

# What the shell or the command line says about a deployment wins over .env, such as: make aws-up DEPLOY_AWS_REGION=us-east-1
FROM_SHELL := DEPLOY_AWS_REGION DEPLOY_AWS_PROFILE DEPLOY_AWS_ACCOUNT_ID DEPLOY_ADMIN_CIDR APP_ON_CLOUDRUN_URL AGENTS_ON_CLOUDRUN_URL
$(foreach name,$(FROM_SHELL),$(if $(filter environment,$(origin $(name))),$(eval SHELL_$(name) := $$($(name)))))

ifneq (,$(wildcard .env))
include .env
export  # export included vars to child processes
endif

$(foreach name,$(FROM_SHELL),$(if $(filter undefined,$(origin SHELL_$(name))),,$(eval $(name) := $$(SHELL_$(name)))))

# Include load testing targets
include Makefile.load_tests

# The live Cloud Run service. For AWS, pass the address from `make aws-status`.
DEMO_CHAT_SERVICE_URL ?= https://carepath-358109219573.us-central1.run.app/api

# Local ports. Override them to run several copies side by side, e.g. `make run-combined PORT=8090`
PORT ?= 8080
# Lab messages arrive here. Only this computer can reach it
MLLP_PORT ?= 2575
# How the DB API recognises the chat service, for the two run on this computer only. Deployments make their own
LOCAL_SERVICE_TOKEN := local-only-not-a-secret-service-token
DB_PORT ?= 8001
CHAT_PORT ?= 8002
FRONTEND_PORT ?= 5173

# Deployment targets
TARGETS_FILE := deploy/targets.json

targets:
	@python3 scripts/targets.py list

target-on target-off:
	@python3 scripts/targets.py $(subst target-,,$@) "$(t)"
	@case "$(t)-$@" in \
		cloudrun-*|staging-*|uat-*) echo "Merge this change to main, then run the Deploy workflow, to apply it.";; \
		aws-target-on) echo "Run 'make aws-up' to deploy. This costs money while it runs.";; \
		aws-target-off) echo "If AWS is running, run 'make aws-down' to take it down.";; \
	esac

# What of a deployment runs where. Take a part off AWS only after "make aws-down"
runs-on:
	@[ -n "$(t)" ] && [ -n "$(app)$(agents)$(ingestion)" ] || { echo "Usage: make runs-on t=aws app=cloudrun|eks agents=cloudrun|aws ingestion=cloudrun|eks"; exit 1; }
	@$(if $(app),python3 scripts/targets.py set $(t) app $(app) > /dev/null,true)
	@$(if $(agents),python3 scripts/targets.py set $(t) agents $(agents) > /dev/null,true)
	@$(if $(ingestion),python3 scripts/targets.py set $(t) ingestion $(ingestion) > /dev/null,true)
	@python3 scripts/targets.py list

require-aws-on:
	@python3 -c 'import json, sys; json.load(open("$(TARGETS_FILE)"))["aws"]["enabled"] or sys.exit("AWS is switched off in $(TARGETS_FILE). To switch it on: make target-on t=aws")'

# AWS secrets, in SSM Parameter Store (deploy/aws-secrets.json). They work while AWS is off, and cost nothing
aws-secret:
	@python3 scripts/aws_secrets.py put $(name)

aws-secrets:
	@python3 scripts/aws_secrets.py put-all-generated

aws-secrets-check:
	@python3 scripts/aws_secrets.py check

aws-google-setup:
	@python3 scripts/aws_secrets.py google-setup

aws-secrets-remove:
	@python3 scripts/aws_secrets.py remove-all $(if $(filter 1,$(yes)),--yes)

# Tests and the single-service app
install-dev:
	pip install -r requirements-dev.txt

install-features:
	@echo "The features need nothing beyond 'make install-dev' and 'make frontend-install'"

test:
	python -m pytest

test-e2e:
	cd frontend_chat && BASE_URL=http://localhost:$(PORT) npm run test:e2e

# Starts its own mock copy of the app on port 8147. Needs ffmpeg. See docs/user-guide-media.md
user-guide-media:
	cd frontend_chat && VITE_DB_API_URL=/api VITE_CHAT_API_URL=/api npm run build
	ONLY=$(only) PORT=8147 node scripts/user-guide-media.mjs

run-combined:
	cd frontend_chat && VITE_DB_API_URL=/api VITE_CHAT_API_URL=/api npm run build
	@# Without a .env or a chosen model, use mock mode, which needs no accounts or keys
	if [ -z "$$DEFAULT_LLM_MODE" ] && [ ! -f .env ]; then export DEFAULT_LLM_MODE=mock; fi; \
	DATA_STORE=memory MLLP_PORT=$(MLLP_PORT) uvicorn service_combined.main:app --port $(PORT)

# The data hub on this computer (docs/design-data-hub.md). HUB_URL and HUB_APP_KEY from .env, the shell or the command line
# reach run-combined, as every such setting does
HUB_COMPOSE := docker compose -f docker-compose.hub.yml

hub-up:
	$(HUB_COMPOSE) up --build --detach --wait

hub-down:
	$(HUB_COMPOSE) down --remove-orphans $(if $(filter 1,$(v)),--volumes)

hub-check:
	python scripts/hub_check.py

hub-logs:
	$(HUB_COMPOSE) logs --tail=100 --follow $(s)

# The guideline search on this computer (docs/design-guidelines.md). GUIDE_DATABASE_URL and GUIDE_APP_KEY from the shell or .env
guidelines-load:
	python scripts/load_guidelines.py

run-guidelines:
	uvicorn service_guidelines.main:app --port 8020 --no-server-header

# Development targets
install-db-api:
	@echo "Installing dependencies for service_db_api..."
	pip install -r service_db_api/requirements.txt

install-chat:
	@echo "Installing dependencies for service_chat..."
	pip install -r service_chat/requirements.txt

install-chat-llm:
	@echo "Installing LLM dependencies for service_chat..."
	pip install -r service_chat/requirements-local-llm.txt

run-db-api:
	@echo "Starting service_db_api on port $(DB_PORT)..."
	SERVICE_TOKEN=$(LOCAL_SERVICE_TOKEN) PAGE_IS_ELSEWHERE=true MLLP_PORT=$(MLLP_PORT) uvicorn service_db_api.main:app --reload --port $(DB_PORT)

run-chat:
	@echo "Starting service_chat on port $(CHAT_PORT)..."
	SERVICE_TOKEN=$(LOCAL_SERVICE_TOKEN) DB_API_BASE_URL=http://localhost:$(DB_PORT) uvicorn service_chat.main:app --reload --port $(CHAT_PORT)

generate-synthetic:
	@echo "Generating synthetic data files..."
	python scripts/generate_synthetic_data.py

load-synthetic:
	@echo "Loading synthetic data into MongoDB..."
	python scripts/load_synthetic_data.py --drop

download-llm-model:
	@echo "Downloading Qwen3-4B-Thinking-2507 model from Hugging Face..."
	@echo "This may take a while (~8GB download)..."
	MODEL_CACHE_DIR=./models python -m service_chat.utils.download_model
	@echo ""
	@echo "To use this model locally, set in .env:"
	@echo "  MODEL_CACHE_DIR=./models"
	@echo "  DEFAULT_LLM_MODE=Qwen3-4B-Thinking-2507"

# The page and API are at different addresses here, so signing in returns the session to send along
test-triage-local:
	@echo "Testing /triage endpoint..."
	@session="$$(curl -fsS http://localhost:$(DB_PORT)/auth/login -H "Content-Type: application/json" \
		-d '{"role": "admin"}' | python -c 'import json, sys; print(json.load(sys.stdin)["session"])')"; \
	curl -s -X POST http://localhost:$(CHAT_PORT)/triage \
		-H "Authorization: Bearer $$session" \
		-H "Content-Type: application/json" \
		-d '{"patient_mrn": "P000123", "query": "$(if $(m),$(m),What are my current medications?)"}' | python -m json.tool
	@echo ""
	@echo "✅ Test complete"

test-triage-cloud:
	@echo "Testing /triage endpoint..."
	@cookie="$$(curl -fsS -D - -o /dev/null $(DEMO_CHAT_SERVICE_URL)/auth/login -H "Content-Type: application/json" \
		-d '{"role": "admin"}' | grep -io 'carepath_session=[^;]*')"; \
	curl -s -X POST $(DEMO_CHAT_SERVICE_URL)/triage \
		-H "Cookie: $$cookie" \
		-H "Content-Type: application/json" \
		-d '{"patient_mrn": "P000123", "query": "$(if $(m),$(m),What are my current medications?)"}' | python -m json.tool
	@echo ""
	@echo "✅ Test complete"

test-triage: test-triage-cloud

mongo-local-install-macos:
	brew tap mongodb/brew
	brew install mongodb-community@7.0

mongo-local-start-macos:
	brew services start mongodb-community@7.0

# Docker / Build targets
docker-build-db-api:
	@echo "Building Docker image for db-api (linux/amd64)..."
	docker build --platform linux/amd64 --target db-api -t carepath-db-api:latest .

# LOCAL_LLM=true adds the libraries for running models in the container
LOCAL_LLM ?= false

docker-build-chat:
	@echo "Building Docker image for chat-api (linux/amd64)..."
	docker build --platform linux/amd64 --target chat-api --build-arg LOCAL_LLM=$(LOCAL_LLM) -t carepath-chat-api:latest .

docker-build-agents:
	@echo "Building Docker image for the agent service (linux/amd64)..."
	docker build --platform linux/amd64 --target agents -t carepath-agents:latest .

docker-build-combined:
	docker build -t carepath:latest .

docker-run-combined: docker-build-combined
	docker run --rm -p $(PORT):8080 --memory 512m carepath:latest

docker-build-all: docker-build-db-api docker-build-chat docker-build-combined

# AWS: Terraform, images and the page. Region and profile come from .env (DEPLOY_AWS_REGION, DEPLOY_AWS_PROFILE)
TF_DIR := infra/terraform/envs/demo
AWS_ENV = $(if $(DEPLOY_AWS_PROFILE),AWS_PROFILE=$(DEPLOY_AWS_PROFILE)) AWS_REGION=$(DEPLOY_AWS_REGION)
PROFILE = $(if $(DEPLOY_AWS_PROFILE),--profile $(DEPLOY_AWS_PROFILE))
TF = cd $(TF_DIR) && $(AWS_ENV) terraform
# The images' tag: the commit, so a new image starts new pods. With uncommitted changes, also a mark of what changed
IMAGE_TAG ?= $(shell git rev-parse --short HEAD 2>/dev/null)$(shell git status --porcelain 2>/dev/null | grep -q . && { git status --porcelain; git diff HEAD; } | git hash-object --stdin | cut -c1-8 | sed 's/^/-/')
# admin_cidrs is in terraform.tfvars, or DEPLOY_ADMIN_CIDR in .env. The two addresses are for the mixed choices
ACCOUNT_VAR = -var aws_account_id=$(DEPLOY_AWS_ACCOUNT_ID)
TF_VARS = -var aws_region=$(DEPLOY_AWS_REGION) $(ACCOUNT_VAR) -var image_tag=$(IMAGE_TAG) \
	$(if $(DEPLOY_ADMIN_CIDR),-var 'admin_cidrs=["$(DEPLOY_ADMIN_CIDR)"]') \
	$(if $(filter 0,$(public)),-var public_address=false) \
	$(if $(APP_ON_CLOUDRUN_URL),-var app_tools_url=$(APP_ON_CLOUDRUN_URL)/agent-tools) \
	$(if $(AGENTS_ON_CLOUDRUN_URL),-var agent_service_url=$(AGENTS_ON_CLOUDRUN_URL))
REDACT = sed -E 's/(^|[^0-9])[0-9]{12}([^0-9]|$$)/\1<account>\2/g'
AUTO = $(if $(filter 1,$(yes)),-auto-approve -input=false)
# Of "app agents ingestion", what of the aws deployment runs on AWS. The data hub only if it's switched on
ON_AWS = $(shell python3 -c 'import json; t = json.load(open("$(TARGETS_FILE)"))["aws"]; r = t["runs_on"]; hub = t.get("ingestion", {}).get("enabled"); print(*[p for p, v in (("app", "eks"), ("agents", "aws"), ("ingestion", "eks")) if r.get(p) == v and (p != "ingestion" or hub)])')

# Before anything is made or destroyed: say where, so that it can't be the wrong account. Neither value is printed
require-aws-account:
	@[ -n "$(DEPLOY_AWS_PROFILE)" ] || { echo "Set DEPLOY_AWS_PROFILE (.env): without it, whichever account is the default would be used."; exit 1; }
	@[ -n "$(DEPLOY_AWS_ACCOUNT_ID)" ] || { echo "Set DEPLOY_AWS_ACCOUNT_ID (.env): the one account that may be changed."; exit 1; }
	@[ -n "$(DEPLOY_AWS_REGION)" ] || { echo "Set DEPLOY_AWS_REGION (.env)."; exit 1; }

aws-budget: require-aws-account
	@[ -n "$(limit)" ] && [ -n "$(email)" ] || { echo "Usage: make aws-budget limit=50 email=you@example.com"; exit 1; }
	@cd infra/terraform/envs/budget && $(AWS_ENV) terraform init -input=false && \
		$(AWS_ENV) terraform apply $(ACCOUNT_VAR) -var monthly_limit_usd=$(limit) -var email=$(email) $(AUTO)

aws-login:
	@aws sso login $(PROFILE)
	@aws sts get-caller-identity $(PROFILE)

aws-init tf-init:
	@$(TF) init -input=false -backend-config=backend.hcl

aws-plan tf-plan: require-aws-on require-aws-account
	@$(TF) plan $(TF_VARS)

aws-apply tf-apply: require-aws-on require-aws-account aws-secrets-check
	@$(TF) apply $(TF_VARS) $(AUTO)

# From nothing to running, for whatever runs_on says. Also the way to roll out a change
aws-up: require-aws-on require-aws-account
	@[ -n "$(ON_AWS)" ] || { echo "Nothing of the aws deployment runs on AWS (make runs-on). If it still runs there: make aws-down"; exit 1; }
	@echo "On AWS: $(ON_AWS). This costs money until 'make aws-down' (docs/deploy.md)."
	@[ "$(yes)" = "1" ] || { read -p "Continue? [y/N] " confirm; [ "$$confirm" = "y" ] || { echo "Aborted."; exit 1; }; }
	@$(MAKE) --no-print-directory aws-init aws-secrets aws-secrets-check
	@echo "Image registries first: the pods can't start without their images"
	@$(TF) apply $(TF_VARS) -target=module.ecr $(AUTO)
	@$(MAKE) --no-print-directory aws-images IMAGE_TAG=$(IMAGE_TAG)
	@$(MAKE) --no-print-directory aws-apply IMAGE_TAG=$(IMAGE_TAG)
	@$(MAKE) --no-print-directory aws-page aws-status

# The parts that the state holds, not the ones targets.json names now, which may have changed since. A part that was never
# made is left out, so that its secrets aren't asked for
DOWN_PARTS = $$(cd $(CURDIR) && $(TF) state list | python3 -c 'import sys; s = sys.stdin.read(); agents = "module.agents" in s; hub = "module.ingestion" in s; app = "module.app" in s or ("module.eks" in s and not agents and not hub); print("-var app_runs_on=%s -var agents_run_on=%s -var ingestion_runs_on=%s -var ingestion_enabled=%s" % ("eks" if app else "cloudrun", "aws" if agents else "cloudrun", "eks" if hub else "cloudrun", "true" if hub else "false"))')

# Also with the switch off. The address range is a placeholder: destroy doesn't use it
aws-down: require-aws-account aws-init
	@echo "This destroys everything that Terraform made for CarePath on AWS, the databases and their data included."
	@$(TF) destroy -var aws_region=$(DEPLOY_AWS_REGION) $(ACCOUNT_VAR) $(DOWN_PARTS) \
		-var 'admin_cidrs=["192.0.2.1/32"]' $(AUTO)
	@echo "Now check that nothing is left: make aws-leftovers. The secrets stay, and cost nothing (make aws-secrets-remove)."

tf-destroy: aws-down

ecr-login:
	@aws ecr get-login-password --region $(DEPLOY_AWS_REGION) $(PROFILE) | \
		docker login --username AWS --password-stdin $$($(TF) output -json repo_urls | python3 -c 'import json, sys; print(next(iter(json.load(sys.stdin).values())).split("/")[0])')

# Builds and pushes each image that has a registry, so only those of what runs on AWS
aws-images docker-push-all: require-aws-on ecr-login
	@set -e; repos=$$($(TF) output -json repo_urls | python3 -c 'import json, sys; [print(f"{n}={u}") for n, u in json.load(sys.stdin).items()]'); \
	cd $(CURDIR); for repo in $$repos; do \
		docker build --platform linux/amd64 --target $${repo%%=*} -t $${repo#*=}:$(IMAGE_TAG) .; \
		docker push $${repo#*=}:$(IMAGE_TAG); \
	done

# The page to S3, if the app is on AWS. The APIs share its address, under /api
aws-page frontend-deploy: require-aws-on
	@case " $(ON_AWS) " in \
		*" app "*) $(MAKE) --no-print-directory frontend-build aws-page-upload;; \
		*) echo "The app isn't on AWS, so there's no page to upload.";; \
	esac

.PHONY: aws-page-upload
aws-page-upload:
	@set -e; bucket=$$($(TF) output -raw page_bucket); id=$$($(TF) output -raw distribution_id); cd $(CURDIR); \
	$(AWS_ENV) aws s3 sync $(FRONTEND_DIR)/dist/ s3://$$bucket/ --delete; \
	[ -z "$$id" ] || $(AWS_ENV) aws cloudfront create-invalidation --distribution-id $$id --paths "/*" > /dev/null

# Without a public address (public=0): the page built here, and the APIs through kubectl, at http://localhost:8090
aws-tunnel: k8s-config
	@python3 scripts/aws_tunnel.py

aws-status:
	@{ ($(TF) output); $(MAKE) --no-print-directory k8s-config k8s-status; } 2>&1 | $(REDACT)

# Reads only. Exits 1 if something of CarePath's that costs money is left
aws-leftovers:
	@python3 scripts/aws_leftovers.py

# Older names, which do the whole roll-out
deploy-all deploy-db-api deploy-chat docker-push-db-api docker-push-chat: aws-up

# Kubernetes (AWS)
K8S_NAMESPACE := carepath-demo
K8S_CLUSTER_NAME := carepath-demo-eks

k8s-config:
	@aws eks update-kubeconfig --region $(DEPLOY_AWS_REGION) --name $(K8S_CLUSTER_NAME) $(PROFILE) 2>&1 | $(REDACT)

k8s-status k8s-pods-list k8s-get-urls:
	@kubectl get deployments,pods,services,jobs,hpa -n $(K8S_NAMESPACE) -o wide | $(REDACT)

k8s-logs:
	@[ -n "$(s)" ] || { echo "Usage: make k8s-logs s=db-api|chat-api|agents-api|agents-worker|temporal|hub|kafka|airflow-api-server|airflow-scheduler|airflow-dag-processor|airflow-triggerer"; exit 1; }
	kubectl logs -l app=$(s) -n $(K8S_NAMESPACE) --tail=100 -f

k8s-restart-db-api k8s-restart-chat:
	kubectl rollout restart deployment/$(if $(filter %-chat,$@),chat-api,db-api) -n $(K8S_NAMESPACE)

k8s-restart-agents:
	kubectl rollout restart deployment/agents-api deployment/agents-worker -n $(K8S_NAMESPACE)

k8s-restart-hub:
	kubectl rollout restart $(addprefix deployment/,hub airflow-api-server airflow-scheduler airflow-dag-processor airflow-triggerer) -n $(K8S_NAMESPACE)

k8s-rollback-db-api k8s-rollback-chat:
	kubectl rollout undo deployment/$(if $(filter %-chat,$@),chat-api,db-api) -n $(K8S_NAMESPACE)

k8s-history:
	kubectl rollout history deployment -n $(K8S_NAMESPACE)

# Frontend
FRONTEND_DIR := frontend_chat

frontend-install:
	cd $(FRONTEND_DIR) && npm install

frontend-dev-local:
	@echo "Make sure db-api (port $(DB_PORT)) and chat-api (port $(CHAT_PORT)) are running locally"
	cd $(FRONTEND_DIR) && VITE_DB_API_URL=http://localhost:$(DB_PORT) VITE_CHAT_API_URL=http://localhost:$(CHAT_PORT) npm run dev -- --port $(FRONTEND_PORT)

frontend-dev-cloud:
	@[ -n "$(DEMO_DB_API_URL)" ] || { echo "Usage: make frontend-dev-cloud DEMO_DB_API_URL=https://ADDRESS/api DEMO_CHAT_SERVICE_URL=https://ADDRESS/api"; exit 1; }
	cd $(FRONTEND_DIR) && VITE_DB_API_URL=$(DEMO_DB_API_URL) VITE_CHAT_API_URL=$(DEMO_CHAT_SERVICE_URL) npm run dev

frontend-dev: frontend-dev-local

# For AWS and for the single service alike: the APIs are at the page's address, under /api
frontend-build:
	cd $(FRONTEND_DIR) && npm ci && VITE_DB_API_URL=/api VITE_CHAT_API_URL=/api npm run build
