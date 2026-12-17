# Alle Läufe finden im Container statt (lokal wird nur Docker gebraucht).
COMPOSE ?= docker compose
RUN_TEST = $(COMPOSE) --profile test run --rm --no-deps test

.PHONY: setup test test-int lint mock up down logs ps chaos eval sessions

setup: ## Image bauen, .env aus Vorlage anlegen, ruff für die Hooks lokal bereitstellen
	@test -f .env || cp .env.example .env
	@test -x .venv/bin/ruff || (python3 -m venv .venv && .venv/bin/pip -q install ruff)
	$(COMPOSE) build engine

test: ## ruff + pytest im Mock-Modus (fakeredis, keine API-Kosten)
	$(RUN_TEST) sh -c "ruff check . && ruff format --check . && pytest -q"

test-int: ## dieselbe Suite gegen echtes Redis
	$(COMPOSE) --profile test run --rm -e TEST_REDIS_URL=redis://redis:6379/15 test pytest -q

lint:
	$(RUN_TEST) sh -c "ruff check . && ruff format --check ."

mock: ## ganzes Netzwerk im Mock-Modus starten
	$(COMPOSE) build engine
	LLM_MODE=mock $(COMPOSE) up -d
	@echo "Dashboard: http://localhost:$${DASHBOARD_PORT:-8080} (Port belegt? DASHBOARD_PORT=8081 make mock)"

up: ## ganzes Netzwerk mit den Einstellungen aus .env starten
	$(COMPOSE) build engine
	$(COMPOSE) up -d

down:
	$(COMPOSE) down

logs:
	$(COMPOSE) logs -f --tail=50

ps:
	$(COMPOSE) ps

chaos: ## folgt in Phase 4
	@echo "make chaos wird in Phase 4 gebaut (Aufgabe T64)"; exit 1

eval: ## folgt in Phase 4
	@echo "make eval wird in Phase 4 gebaut (Aufgabe T63)"; exit 1

sessions: ## Session-Logs geschwärzt nach docs/session-logs exportieren
	python3 scripts/export_sessions.py
