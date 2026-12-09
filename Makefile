.PHONY: help test test-backend test-frontend check check-backend check-frontend e2e \
	local local-down local-tasks test-e2e dev backend frontend build-ui logs seed

# Backend commands run from agent/ in agent/.venv when it exists (uv or venv), else through Poetry.
ifneq ($(wildcard agent/.venv/bin/python),)
AGENT_RUN := env PATH="$(CURDIR)/agent/.venv/bin:$$PATH"
else
AGENT_RUN := poetry run
endif

# Ports for make dev / backend / frontend; override like `make dev API_PORT=18765`.
API_PORT ?= 8765
UI_PORT ?= 3000

help:
	@echo "Kanchi development commands"
	@echo ""
	@echo "Verify a change:"
	@echo "  make test       Backend pytest and frontend unit tests"
	@echo "  make check      ruff check, ruff format --check, frontend lint, typecheck and API types"
	@echo "  make e2e        Browser tests against a mocked API (no Docker)"
	@echo "  make test-e2e   Browser tests against the full sandbox (needs Docker)"
	@echo ""
	@echo "Run Kanchi:"
	@echo "  make local      Isolated sandbox: Redis, worker, backend, frontend, local OAuth (needs Docker)"
	@echo "  make local-tasks  Submit sample success, failure and progress tasks to the sandbox"
	@echo "  make local-down Stop the sandbox Redis container (Ctrl-C stops the local processes)"
	@echo "  make dev        Backend and frontend with hot reload against your own broker"
	@echo "  make backend    Backend only, on API_PORT (default 8765)"
	@echo "  make frontend   Frontend dev server only, on UI_PORT (default 3000), proxying /api"
	@echo "  make build-ui   Build the frontend into agent/ui for the backend to serve"
	@echo "  make logs       Tail agent/kanchi.log (written when DEVELOPMENT_MODE=true)"
	@echo "  make seed       Replace the database contents with demo data (asks first)"

test: test-backend test-frontend

test-backend:
	cd agent && $(AGENT_RUN) pytest

test-frontend:
	cd frontend && npm run test:unit

check: check-backend check-frontend

check-backend:
	cd agent && $(AGENT_RUN) ruff check . ../scripts
	cd agent && $(AGENT_RUN) ruff format --check . ../scripts

check-frontend:
	cd frontend && npm run lint
	cd frontend && npm run typecheck
	cd frontend && npm run check:api

e2e:
	cd frontend && npm run test:e2e:mocked

local:
	python3 scripts/local.py serve

local-down:
	python3 scripts/local.py down

local-tasks:
	python3 scripts/local.py tasks

test-e2e:
	python3 scripts/local.py test

# The frontend calls the API on its own origin; KANCHI_LOCAL_BACKEND_URL makes the Nuxt dev
# server proxy /api to the backend and point the WebSocket at it (see frontend/nuxt.config.ts).
FRONTEND_DEV = cd frontend && KANCHI_LOCAL_BACKEND_URL=http://127.0.0.1:$(API_PORT) \
	NUXT_APP_BASE_URL=/ui/ npm run dev -- --host 127.0.0.1 --port $(UI_PORT)
BACKEND_DEV = cd agent && WS_HOST=127.0.0.1 WS_PORT=$(API_PORT) $(AGENT_RUN) python app.py

dev:
	@echo "Backend:  http://127.0.0.1:$(API_PORT)  broker: $${CELERY_BROKER_URL:-amqp://guest:guest@localhost:5672//}"
	@echo "Frontend: http://127.0.0.1:$(UI_PORT)/ui/"
	@echo "Database: $${DATABASE_URL:-sqlite:///kanchi.db (agent/kanchi.db)}; logs: agent/kanchi.log"
	@echo "No broker? Use make local instead."
	@trap 'kill 0' EXIT; \
	(export DEVELOPMENT_MODE=true; $(BACKEND_DEV)) & \
	($(FRONTEND_DEV)) & \
	wait

backend:
	@echo "Starting backend on http://127.0.0.1:$(API_PORT); set DEVELOPMENT_MODE=true for agent/kanchi.log"
	$(BACKEND_DEV)

frontend:
	@echo "Starting frontend on http://127.0.0.1:$(UI_PORT)/ui/, proxying /api to port $(API_PORT)"
	$(FRONTEND_DEV)

build-ui:
	@echo "Building frontend assets for backend hosting..."
	cd frontend && NUXT_APP_BASE_URL=/ui/ npm run generate
	rm -rf agent/ui
	mkdir -p agent/ui
	cp -R frontend/.output/public/. agent/ui

logs:
	@echo "Tailing unified log file (Ctrl+C to stop)..."
	tail -n 100 -f agent/kanchi.log

seed:
	@echo "Seeding the database at $${DATABASE_URL:-agent/kanchi.db} with demo data."
	@echo "This clears existing data and fills it with sample data for screenshots and demos."
	@printf "Continue? [y/N] "; \
	read reply; \
	case "$$reply" in \
		[Yy]*) cd agent && $(AGENT_RUN) python seed_database.py --days 7 ;; \
		*) echo "Cancelled." ;; \
	esac
