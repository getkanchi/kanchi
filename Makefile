.PHONY: dev logs backend frontend build-ui seed demo-data help local local-down local-tasks test-e2e

help:
	@echo "Kanchi Development Commands"
	@echo "==========================="
	@echo "make dev      - Start both backend and frontend in development mode"
	@echo "make local    - Bootstrap an isolated sandbox with hot reload, Redis, worker and local OAuth"
	@echo "make local-down - Stop the sandbox Redis container (Ctrl-C stops the local processes)"
	@echo "make local-tasks - Submit sample success, failure and progress tasks"
	@echo "make test-e2e - Bootstrap and run browser tests against an isolated sandbox"
	@echo "make logs     - Tail unified log file (last 100 lines and follow)"
	@echo "make backend  - Start backend only"
	@echo "make frontend - Start frontend only"
	@echo "make build-ui - Build frontend assets for backend hosting"
	@echo "make seed     - Seed database with marketing/demo data (clears existing data)"
	@echo "make demo-data - Seed database with full demo dataset (clears existing data)"

local:
	python3 scripts/local.py serve

local-down:
	python3 scripts/local.py down

local-tasks:
	python3 scripts/local.py tasks

test-e2e:
	python3 scripts/local.py test

dev:
	@echo "Starting Kanchi in development mode..."
	@echo "Backend will run on http://localhost:8765"
	@echo "Frontend will run on http://localhost:3000"
	@echo "Unified logging enabled at agent/kanchi.log"
	@echo ""
	@trap 'kill 0' EXIT; \
	(cd agent && DEVELOPMENT_MODE=true poetry run python app.py) & \
	(cd frontend && npm run dev) & \
	wait

backend:
	@echo "Starting backend on http://localhost:8765..."
	@echo "To enable unified logging, set DEVELOPMENT_MODE=true"
	cd agent && poetry run python app.py

frontend:
	@echo "Starting frontend on http://localhost:3000..."
	cd frontend && npm run dev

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
	@echo "Seeding database with marketing/demo data..."
	@echo "This will clear existing data and populate with sample data for screenshots/demos."
	@read -p "Continue? [y/N] " -n 1 -r; \
	echo; \
	if [[ $$REPLY =~ ^[Yy]$$ ]]; then \
		cd agent && poetry run python seed_database.py --days 7; \
	else \
		echo "Cancelled."; \
	fi

demo-data:
	@echo "Seeding database with full demo dataset..."
	@echo "This will clear existing data and populate comprehensive demo data."
	@read -p "Continue? [y/N] " -n 1 -r; \
	echo; \
	if [[ $$REPLY =~ ^[Yy]$$ ]]; then \
		cd agent && poetry run python generate_demo_data.py --days 7 --tasks-per-day 40; \
	else \
		echo "Cancelled."; \
	fi
