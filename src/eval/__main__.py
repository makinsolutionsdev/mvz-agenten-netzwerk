"""Eval: `python -m src.eval` (aufgerufen von `make eval`).

Baut je Lauf ein eigenes Netz im Prozess (eigene SQLite-Datei, eigenes fakeredis; mit `EVAL_REDIS_URL`
ein echtes Redis in einer leeren Datenbank), lässt die Fälle der Generatoren durchlaufen, misst die
Kennzahlen gegen das Gold und schreibt `docs/eval-report.md` und `docs/eval-report.json`.

Umgebung: `EVAL_FAELLE` (Fälle je Falltyp, Standard 50), `EVAL_WIEDERHOLUNGEN` (Standard 3), `LLM_MODE`
(Standard `mock`), `EVAL_REDIS_URL` (optional), `EVAL_ORDNER` (Arbeitsordner, Standard: neuer Ordner
unter dem System-Temp), `EVAL_BERICHT_ORDNER` (Standard `docs/`).

Rückgabewert: 0, wenn jeder Fall in jedem Lauf in einem Endzustand ist und der Bericht geschrieben wurde;
sonst 1. Qualitätsschwellen bestimmen den Rückgabewert nicht.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.eval.bericht import markdown
from src.eval.lauf import (
    MAX_S_JE_LAUF,
    PARALLEL,
    ein_lauf,
    kennzahlen_berechnen,
    kritiker_proben,
    vollstaendig,
)
from src.eval.netz import einstellungen_text
from src.eval.verfaelschung import KATALOG

ROOT = Path(__file__).resolve().parents[2]
BEFEHL = "make eval  (python -m src.eval)"

log = logging.getLogger("eval")


def _int(name: str, default: int) -> int:
    wert = int(os.environ.get(name) or default)
    if wert < 1:
        raise ValueError(f"{name} muss mindestens 1 sein")
    return wert


def befehl() -> str:
    """Der Befehl des Laufs mit den Umgebungsvariablen, die vom Standard abweichen."""
    teile = [
        f"{name}={os.environ[name]}"
        for name in ("EVAL_FAELLE", "EVAL_WIEDERHOLUNGEN")
        if os.environ.get(name)
    ]
    if (os.environ.get("LLM_MODE") or "mock").lower() != "mock":
        teile.append(f"LLM_MODE={os.environ['LLM_MODE']}")
    if os.environ.get("EVAL_REDIS_URL"):
        teile.append("EVAL_REDIS_URL=…")
    return " ".join([*teile, BEFEHL])


PRUEFUNG = "Prüfung über `make`, ohne docs/ und STAND/README/CLAUDE"
UNGESICHERT = f"Code im Arbeitsbaum weicht vom Commit ab ({PRUEFUNG})"
UNGEPRUEFT = (
    "Arbeitsbaum ungeprüft: ohne `EVAL_COMMIT` lässt sich nicht feststellen, ob der Code vom Commit abwich"
)


def commit_angabe(kennung: str) -> str:
    """Wortlaut für den Kopf aus der Commit-Kennung, die `make` übergibt (B47-1, B47-9): Endet sie auf
    `-dirty`, sagt der Bericht ausdrücklich, dass der gemessene Code vom Commit abweicht; sonst, dass die
    Prüfung keine Abweichung fand. Wie `make` prüft, steht im Makefile, nicht hier."""
    kennung = kennung.strip()
    if kennung.endswith("-dirty"):
        return f"{kennung} (-dirty: {UNGESICHERT}; gemessen wurde nicht genau dieser Commit)"
    return f"{kennung} (Code im Arbeitsbaum entspricht dem Commit; {PRUEFUNG})"


def commit(root: Path = ROOT) -> str:
    """Commit des Laufs. Mit `EVAL_COMMIT` (von `make eval` übergeben) samt Kennzeichen `-dirty`, wenn der Code
    im Arbeitsbaum vom Commit abweicht. Ohne `EVAL_COMMIT` wird der Commit aus `.git` gelesen, ohne
    Git aufzurufen; ob der Arbeitsbaum dem Commit entspricht, ist dann nicht feststellbar und steht so im
    Bericht (kein stilles „sauber“). In einem Worktree zeigt `.git` auf einen Pfad außerhalb des Repos; ist er
    nicht lesbar (z. B. im Container), steht das so im Bericht."""
    if os.environ.get("EVAL_COMMIT", "").strip():
        return commit_angabe(os.environ["EVAL_COMMIT"])
    gelesen = _commit_aus_git(root)
    if gelesen is None:
        return "nicht lesbar (Git-Verzeichnis im Lauf nicht erreichbar)"
    return f"{gelesen} ({UNGEPRUEFT})"


def _commit_aus_git(root: Path) -> str | None:
    git = root / ".git"
    try:
        if git.is_file():
            git = Path(git.read_text().split("gitdir:", 1)[1].strip())
        head = (git / "HEAD").read_text().strip()
        if not head.startswith("ref:"):
            return head[:12]
        ref = head.split(" ", 1)[1].strip()
        common = git
        if (git / "commondir").exists():
            common = (git / (git / "commondir").read_text().strip()).resolve()
        for basis in (git, common):
            if (basis / ref).exists():
                return f"{(basis / ref).read_text().strip()[:12]}, Zweig {ref.rsplit('/', 1)[-1]}"
        for basis in (git, common):
            packed = basis / "packed-refs"
            if packed.exists():
                for zeile in packed.read_text().splitlines():
                    if zeile.endswith(" " + ref):
                        return f"{zeile.split()[0][:12]}, Zweig {ref.rsplit('/', 1)[-1]}"
    except (OSError, IndexError):
        pass
    return None


async def eval_laufen(
    je_typ: int,
    wiederholungen: int,
    llm_mode: str,
    ordner: str,
    redis_url: str | None = None,
    parallel: int = PARALLEL,
    max_s: float = MAX_S_JE_LAUF,
) -> dict[str, Any]:
    beginn = time.monotonic()
    laeufe = []
    for nummer in range(1, wiederholungen + 1):
        log.info("Lauf %s von %s: %s Fälle je Falltyp", nummer, wiederholungen, je_typ)
        laeufe.append(await ein_lauf(ordner, nummer, je_typ, llm_mode, redis_url, parallel, max_s))
        log.info("Lauf %s fertig nach %s s", nummer, laeufe[-1]["dauer_s"])
    log.info("Kritiker-Messung auf den Fällen aus Lauf 1")
    proben = await kritiker_proben(ordner, laeufe[0], llm_mode)
    ok, gruende = vollstaendig(laeufe, wiederholungen)
    return {
        "befehl": befehl(),
        "datum": datetime.now(UTC).isoformat(timespec="seconds"),
        "commit": commit(),
        "modus": llm_mode,
        "faelle_je_typ": je_typ,
        "wiederholungen": wiederholungen,
        "faelle_je_lauf": laeufe[0]["faelle"],
        "faelle_gesamt": sum(lauf["faelle"] for lauf in laeufe),
        "proben": len(proben),
        "vollstaendig": ok,
        "unvollstaendig_gruende": gruende,
        "einstellungen": einstellungen_text(llm_mode == "live"),
        "stubs": laeufe[0]["stubs"],
        "laeufe": [
            {key: lauf[key] for key in lauf if key not in ("akten", "aufrufe", "schritte", "playbooks")}
            for lauf in laeufe
        ],
        "kennzahlen": kennzahlen_berechnen(laeufe, proben),
        "katalog": [
            {
                "name": v.name,
                "kritiker": v.kritiker,
                "befundart": v.befundart,
                "playbooks": list(v.playbooks),
                "beschreibung": v.beschreibung,
            }
            for v in KATALOG
        ],
        "kritiker_proben": proben,
        "laufzeit_s": round(time.monotonic() - beginn, 1),
    }


def schreibe(daten: dict[str, Any], ziel: Path) -> tuple[Path, Path]:
    ziel.mkdir(parents=True, exist_ok=True)
    md, js = ziel / "eval-report.md", ziel / "eval-report.json"
    js.write_text(json.dumps(daten, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    md.write_text(markdown(daten), encoding="utf-8")
    return md, js


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    # Die Agenten melden jeden Schritt; für die Eval reicht, was schiefgeht.
    for name in ("agent", "engine", "runner", "llm"):
        logging.getLogger(name).setLevel(logging.WARNING)
    try:
        je_typ = _int("EVAL_FAELLE", 50)
        wiederholungen = _int("EVAL_WIEDERHOLUNGEN", 3)
    except ValueError as exc:
        print(f"Eval: {exc}", file=sys.stderr)
        return 1
    llm_mode = (os.environ.get("LLM_MODE") or "mock").lower()
    if llm_mode not in ("mock", "live"):
        print(f"Eval: LLM_MODE={llm_mode!r} ist weder mock noch live", file=sys.stderr)
        return 1
    ordner = os.environ.get("EVAL_ORDNER") or tempfile.mkdtemp(prefix="eval-")
    ziel = Path(os.environ.get("EVAL_BERICHT_ORDNER") or ROOT / "docs")
    try:
        daten = asyncio.run(
            eval_laufen(je_typ, wiederholungen, llm_mode, ordner, os.environ.get("EVAL_REDIS_URL") or None)
        )
    except Exception:
        log.exception("Eval abgebrochen, kein Bericht geschrieben")
        return 1
    md, js = schreibe(daten, ziel)
    print(f"Bericht: {md} und {js}; Laufzeit {daten['laufzeit_s']} s; vollständig: {daten['vollstaendig']}")
    for grund in daten["unvollstaendig_gruende"]:
        print(f"  unvollständig: {grund}")
    return 0 if daten["vollstaendig"] else 1


if __name__ == "__main__":
    sys.exit(main())
