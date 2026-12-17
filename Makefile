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

# Nach dem Start prüfen, wer auf dem Dashboard-Port antwortet (NP16-1): Manche Docker-Laufzeiten
# melden einen belegten Port nicht, dann antwortet dort still ein fremder Dienst.
define DASHBOARD_PRUEFEN
@p=$${DASHBOARD_PORT:-8080}; i=0; \
until curl -fsS -m 3 "http://127.0.0.1:$$p/api/health" 2>/dev/null | grep -qx '{"ok":true}'; do \
	i=$$((i+1)); \
	if [ $$i -ge 30 ]; then \
		echo "FEHLER: Auf 127.0.0.1:$$p antwortet nicht das Dashboard (Port belegt oder Dienst nicht gestartet)."; \
		echo "Das Netz läuft weiter. Abhilfe: make down, dann DASHBOARD_PORT=8081 make mock"; \
		exit 1; \
	fi; \
	sleep 2; \
done; \
echo "Dashboard: http://localhost:$$p"
endef

mock: ## ganzes Netzwerk im Mock-Modus starten
	$(COMPOSE) build engine
	LLM_MODE=mock $(COMPOSE) up -d
	$(DASHBOARD_PRUEFEN)

up: ## ganzes Netzwerk mit den Einstellungen aus .env starten
	$(COMPOSE) build engine
	$(COMPOSE) up -d
	$(DASHBOARD_PRUEFEN)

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
