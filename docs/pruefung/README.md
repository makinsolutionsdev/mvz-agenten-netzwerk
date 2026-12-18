# Prüfer-Tests

Originaltests der unabhängigen Prüfer, unverändert abgelegt. Sie gehören nicht zur Suite
(`make test` sammelt nur `tests/`) und sind von ruff ausgenommen.

- `phase1/b01/`: B01, Kern. Diese Tests bestehen, **wenn der Mangel vorhanden ist** (sie führen ihn vor).
- `phase1/b02/`: B02, Ablauf. Diese Tests behaupten die zugesagte Eigenschaft; ein roter Test war ein Befund.
  Stand nach der Behebung (2026-12-17): 14 bestehen, 9 schlagen fehl, 1 hängt
  (`test_timeout_feuert_waehrend_ergebnis_verarbeitet_wird`). Einordnung in STAND.md unter T17; sie stammt
  vom Lead selbst und ist deshalb noch nicht unabhängig nachgeprüft.

Ausführen (Docker Desktop kann temporäre Ordner nicht einhängen, deshalb per tar in eine Kopie; immer mit Zeitgrenze):

```bash
tar --no-xattrs -C docs/pruefung/phase1/b02 -cf - . | docker compose --profile test run --rm --no-deps -T test sh -c "mkdir -p /tmp/app && tar -C /app --exclude='./.[a-zA-Z]*' --exclude=./data -c . | tar -x -C /tmp/app && mkdir -p /tmp/app/tests/_b02 && tar -x -C /tmp/app/tests/_b02 && cd /tmp/app && timeout 200 pytest -q tests/_b02 -p no:cacheprovider"
```

Hinweis (B37-7): `--exclude=./data` lässt auch `data/knowledge` weg; Tests, die das Netz starten, scheitern dann mit
`WissensbasisFehler`. Für solche Tests `--exclude=./data` durch `--exclude=./data/*.db --exclude=./data/gold.jsonl` ersetzen.
