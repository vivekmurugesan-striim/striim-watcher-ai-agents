.PHONY: up down dev dev-down logs test-api lint-api lint-packages test-appdb test-agents test-orchestrator test-web lint-web

up:            ## Build and run the full stack (http://localhost:8080)
	docker compose up -d --build

down:
	docker compose down

dev:            ## Run the dev stack with hot reload (web on :5173, api on :8000)
	docker compose -f docker-compose.dev.yml up --build

dev-down:
	docker compose -f docker-compose.dev.yml down

logs:
	docker compose logs -f

test-api:        ## Run API unit tests locally (needs a venv with apps/api[dev] installed)
	cd apps/api && pytest

lint-api:
	cd apps/api && ruff check . && mypy app

lint-packages:   ## Lint + typecheck every packages/* workspace package
	ruff check packages
	mypy --ignore-missing-imports packages/appdb/appdb packages/connectors/connectors \
		packages/modelrouter/modelrouter packages/agents/sw_agents packages/orchestrator/orchestrator

test-appdb:      ## Run appdb package tests (needs a venv with packages/appdb[dev] installed)
	pytest packages/appdb/tests

test-agents:     ## Run agent tests (needs a venv with packages/agents[dev] installed)
	pytest packages/agents/tests

test-orchestrator:  ## Run orchestrator package tests (needs a venv with packages/orchestrator[dev] installed)
	pytest packages/orchestrator/tests

test-web:
	cd apps/web && npm run typecheck && npm run build

lint-web:
	cd apps/web && npm run lint
