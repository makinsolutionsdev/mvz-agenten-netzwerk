# Alle Läufe finden im Container statt (lokal wird nur Docker gebraucht).
COMPOSE ?= docker compose
RUN_TEST = $(COMPOSE) --profile test run --rm --no-deps test
# Commit für Berichte; „-dirty“, wenn der gemessene Code ungesicherte Änderungen hat (B47-1). Nicht mit
# gezählt werden docs/ (Berichte, Protokolle) und die Markdown-Dateien im Wurzelordner (STAND, README,
# CLAUDE): Sie sind kein Code und werden während der Läufe laufend geschrieben. Neue, unversionierte Dateien
# zählen mit (B47-9), ignorierte nicht.
KENNUNG_PFADE = . ':(exclude)docs' ':(exclude)STAND.md' ':(exclude)README.md' ':(exclude)CLAUDE.md'
COMMIT_KENNUNG = $$(git rev-parse --short HEAD 2>/dev/null)$$(test -z "$$(git status --porcelain --untracked-files=all -- $(KENNUNG_PFADE) 2>/dev/null)" || echo -dirty)

.PHONY: setup test test-int lint mock up down logs ps chaos eval sessions dauerlauf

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

# Chaos-Test (T64): startet das Mock-Netz, falls es nicht läuft, und stört es CHAOS_MINUTES lang (Standard 10).
# Der Test läuft in einem eigenen Container mit dem Datenvolumen und Redis des Netzes; docs/ ist eingehängt.
# Das Netz läuft danach weiter (make down beendet es).
chaos: ## Chaos-Test gegen das Mock-Netz, Bericht in docs/chaos-report.md
	$(COMPOSE) build engine
	LLM_MODE=mock CASES_PER_HOUR=$${CHAOS_CASES_PER_HOUR:-1200} $(COMPOSE) up -d
	$(DASHBOARD_PRUEFEN)
	CHAOS_COMMIT=$(COMMIT_KENNUNG) LLM_MODE=mock $(COMPOSE) run --rm --no-deps -T \
		-e CHAOS_COMMIT -e CHAOS_MINUTES -e CHAOS_SEED -e CHAOS_SETTLE_S \
		-e CHAOS_SABOTAGE -v "$(CURDIR)/docs:/app/docs" engine python -m src.chaos

# Dauerlauf (T72): startet das Mock-Netz, falls es nicht läuft, und beobachtet es DAUERLAUF_MINUTES lang
# (Standard 60) ohne Eingriff. Danach Prüfung auf Verlust, Dubletten, Fortschritt je Playbook.
# Für einen sauberen Nachweis in eigenem Projekt mit frischem Volume starten (COMPOSE_PROJECT_NAME).
dauerlauf: ## 1-h-Lauf ohne Eingriff gegen das Mock-Netz, Bericht in docs/dauerlauf-report.md
	$(COMPOSE) build engine
	LLM_MODE=mock CASES_PER_HOUR=$${DAUERLAUF_CASES_PER_HOUR:-120} $(COMPOSE) up -d
	$(DASHBOARD_PRUEFEN)
	DAUERLAUF_COMMIT=$(COMMIT_KENNUNG) LLM_MODE=mock $(COMPOSE) run --rm --no-deps -T \
		-e DAUERLAUF_COMMIT -e DAUERLAUF_MINUTES -e DAUERLAUF_INTERVALL_S -e DAUERLAUF_SETTLE_S \
		-v "$(CURDIR)/docs:/app/docs" engine python -m src.dauerlauf

# Eval (T63): eigenes Netz im Prozess, eigener Speicher; berührt kein laufendes Netz.
eval: ## Kennzahlen gegen den Goldstandard, Bericht in docs/eval-report.md
	EVAL_COMMIT=$(COMMIT_KENNUNG) $(COMPOSE) --profile test run --rm --no-deps \
		-e EVAL_COMMIT -e EVAL_FAELLE -e EVAL_WIEDERHOLUNGEN -e LLM_MODE test python -m src.eval

sessions: ## Session-Logs geschwärzt nach docs/session-logs exportieren
	python3 scripts/export_sessions.py
