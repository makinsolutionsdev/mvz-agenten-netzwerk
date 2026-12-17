"""Runbooks des Orchestrators: Maßnahmenkatalog, Auslöser-Tabelle, Laden und Prüfen.

Ein Runbook ist eine Markdown-Datei in `runbooks/` mit YAML-Kopf (`name`, `ausloeser`,
`erlaubte_massnahmen`, `standard_massnahme`, `grenzen`) und den vier Abschnitten `## Auslöser`,
`## Maßnahmen`, `## Grenzen`, `## Wann ein Mensch informiert wird`.

Beim Start werden alle sieben geladen und geprüft. Jeder Fehler (fehlende Datei, unbekannte Maßnahme,
fehlender Abschnitt, Kopf passt nicht zur Auslöser-Tabelle im Code, Grenze außerhalb des Erlaubten)
verhindert den Start des Orchestrators: Er soll nie mit einem halben Regelwerk entscheiden.

Was ausführbar ist, steht hier im Code und nicht im Runbook: Der Katalog `Massnahme` ist geschlossen.
Ein Runbook kann ihn nur einschränken, nie erweitern, und Grenzen nur nach unten setzen.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

import yaml

from src.core.config import ROOT

RUNBOOK_DIR = ROOT / "runbooks"


class Massnahme(StrEnum):
    """Geschlossener Katalog. Nichts anderes ist ausführbar: kein Neustart, kein Abbruch, keine
    Freigabe, keine Änderung an Ergebnissen, Budget oder Rate."""

    NICHTS_TUN = "nichts_tun"
    MENSCH_INFORMIEREN = "mensch_informieren"
    FALL_WIEDERHOLEN = "fall_wiederholen"
    FALL_ESKALIEREN = "fall_eskalieren"
    EINSPEISUNG_PAUSIEREN = "einspeisung_pausieren"


# Auslöser je Runbook (Vertrag Phase 4, Abschnitt 3). Der Kopf jedes Runbooks muss genau diese Liste
# nennen; so kann der Text nichts behaupten, was der Code nicht tut.
AUSLOESER: dict[str, tuple[str, ...]] = {
    "budget-knapp": ("ops.alert:budget-drossel", "ops.alert:budget-stopp"),
    "api-stoerung": ("ops.alert:rate-backoff", "cb:offen"),
    "rueckstau": ("ops.alert:backpressure-an", "ops.alert:events-stau"),
    "agent-fehlerhaeufung": (
        "ops.alert:agent-fehlerhaeufung",
        "ops.alert:prozess-ausgefallen",
        "ops.alert:neustart-gescheitert",
        "step.timeout:ohne-behandler",
    ),
    "kritiker-widerspruch": ("case.escalated:on_reject:krit-*",),
    "fall-ohne-playbook": ("case.no_playbook",),
    "dead-letter-voll": ("step.dead_letter:schwelle",),
}
NAMEN = tuple(AUSLOESER)
ABSCHNITTE = ("## Auslöser", "## Maßnahmen", "## Grenzen", "## Wann ein Mensch informiert wird")
KOPF_FELDER = ("name", "ausloeser", "erlaubte_massnahmen", "standard_massnahme", "grenzen")

# Obergrenzen im Code. Ein Runbook darf darunter bleiben, nie darüber.
PAUSE_MAX_S = 600  # wie INTAKE_PAUSE_MAX_S im Kern
MODELLAUFRUFE_PRO_STUNDE = 30  # alle Runbooks zusammen
ABKLINGZEIT_MAX_S = 86400.0
KARENZ_MAX_S = 60.0

# Erlaubte Schlüssel unter `grenzen` (alles Zahlen bis auf mensch_immer).
GRENZEN_FELDER = (
    "abklingzeit_s",  # Pflicht: so lange wird je (Runbook, Schlüssel) nicht neu entschieden
    "modellaufrufe_pro_stunde",  # höchstens so viele Modellaufrufe für dieses Runbook (0 = nie)
    "pause_sekunden",  # Dauer der Pause bei der Standardmaßnahme
    "pause_sekunden_max",  # größte Pause, die ein Vorschlag haben darf
    "mensch_immer",  # true: jede Entscheidung dieses Runbooks informiert einen Menschen
    "karenz_s",  # so lange wartet der Orchestrator nach dem Ereignis, bevor er entscheidet
    "schwelle",  # dead-letter-voll: ab so vielen Einträgen im Fenster
    "fenster_s",  # dead-letter-voll: Länge des Fensters in echten Sekunden
)


class RunbookError(Exception):
    """Runbooks fehlen oder sind ungültig. Verhindert den Start des Orchestrators."""


@dataclass(frozen=True)
class Runbook:
    name: str
    ausloeser: tuple[str, ...]
    erlaubt: tuple[Massnahme, ...]
    standard: Massnahme
    grenzen: dict[str, Any]
    text: str  # ganze Datei; geht als `knowledge` an das Modell

    @property
    def abklingzeit_s(self) -> float:
        return float(self.grenzen["abklingzeit_s"])

    @property
    def modellaufrufe_pro_stunde(self) -> int:
        """Nach unten überschreibbar: nie mehr als die Konstante im Code."""
        return min(
            MODELLAUFRUFE_PRO_STUNDE,
            int(self.grenzen.get("modellaufrufe_pro_stunde", MODELLAUFRUFE_PRO_STUNDE)),
        )

    @property
    def pause_sekunden(self) -> int:
        return int(self.grenzen.get("pause_sekunden", 0))

    @property
    def pause_sekunden_max(self) -> int:
        return min(PAUSE_MAX_S, int(self.grenzen.get("pause_sekunden_max", self.pause_sekunden)))

    @property
    def mensch_immer(self) -> bool:
        return bool(self.grenzen.get("mensch_immer", False))

    @property
    def karenz_s(self) -> float:
        return float(self.grenzen.get("karenz_s", 0.0))


def _zahl(wert: Any) -> bool:
    return isinstance(wert, (int, float)) and not isinstance(wert, bool) and math.isfinite(wert)


def _kopf_und_text(inhalt: str) -> tuple[Any, str]:
    """Trennt den YAML-Kopf (zwischen zwei Zeilen `---`) vom Text."""
    zeilen = inhalt.splitlines()
    if not zeilen or zeilen[0].strip() != "---":
        raise ValueError("YAML-Kopf fehlt (die Datei muss mit --- beginnen)")
    for nummer in range(1, len(zeilen)):
        if zeilen[nummer].strip() == "---":
            kopf = yaml.safe_load("\n".join(zeilen[1:nummer]))
            return kopf, "\n".join(zeilen[nummer + 1 :])
    raise ValueError("YAML-Kopf ist nicht abgeschlossen (zweite Zeile --- fehlt)")


def _pruefe_grenzen(name: str, grenzen: Any, erlaubt: list[str], fehler: list[str]) -> None:
    if not isinstance(grenzen, dict):
        fehler.append(f"{name}: grenzen muss eine Zuordnung sein")
        return
    for feld in sorted(set(map(str, grenzen)) - set(GRENZEN_FELDER)):
        fehler.append(f"{name}: unbekannte Grenze {feld!r}")
    for feld, wert in grenzen.items():
        if feld == "mensch_immer":
            if not isinstance(wert, bool):
                fehler.append(f"{name}: grenzen.mensch_immer muss true oder false sein")
        elif feld in GRENZEN_FELDER and (not _zahl(wert) or wert < 0):
            fehler.append(f"{name}: grenzen.{feld} muss eine Zahl ab 0 sein")
    if fehler:
        return
    if "abklingzeit_s" not in grenzen:
        fehler.append(f"{name}: grenzen.abklingzeit_s fehlt")
    elif grenzen["abklingzeit_s"] > ABKLINGZEIT_MAX_S:
        fehler.append(f"{name}: grenzen.abklingzeit_s über {ABKLINGZEIT_MAX_S:.0f} s")
    if grenzen.get("karenz_s", 0) > KARENZ_MAX_S:
        fehler.append(f"{name}: grenzen.karenz_s über {KARENZ_MAX_S:.0f} s")
    anzahl = grenzen.get("modellaufrufe_pro_stunde", 0)
    if anzahl != int(anzahl):
        fehler.append(f"{name}: grenzen.modellaufrufe_pro_stunde muss eine ganze Zahl sein")
    if Massnahme.EINSPEISUNG_PAUSIEREN.value in erlaubt:
        pause = grenzen.get("pause_sekunden")
        hoechstens = grenzen.get("pause_sekunden_max")
        if pause is None or hoechstens is None:
            fehler.append(
                f"{name}: einspeisung_pausieren braucht grenzen.pause_sekunden und pause_sekunden_max"
            )
        elif not 1 <= pause <= hoechstens <= PAUSE_MAX_S:
            fehler.append(
                f"{name}: es muss gelten 1 <= pause_sekunden <= pause_sekunden_max <= {PAUSE_MAX_S} "
                f"(ist {pause}, {hoechstens})"
            )
    if name == "dead-letter-voll":
        if not grenzen.get("schwelle") or grenzen["schwelle"] < 1 or not grenzen.get("fenster_s"):
            fehler.append(f"{name}: braucht grenzen.schwelle (ab 1) und grenzen.fenster_s (größer 0)")


def pruefe_runbook(name: str, inhalt: str) -> tuple[Runbook | None, list[str]]:
    """Prüft den Inhalt einer Runbook-Datei. Gibt (Runbook oder None, Fehlerliste) zurück."""
    fehler: list[str] = []
    try:
        kopf, text = _kopf_und_text(inhalt)
    except (ValueError, yaml.YAMLError) as exc:
        return None, [f"{name}: {exc}"]
    if not isinstance(kopf, dict):
        return None, [f"{name}: YAML-Kopf ist keine Zuordnung"]
    for feld in KOPF_FELDER:
        if feld not in kopf:
            fehler.append(f"{name}: Feld {feld!r} fehlt im Kopf")
    for feld in sorted(set(map(str, kopf)) - set(KOPF_FELDER)):
        fehler.append(f"{name}: unbekanntes Feld {feld!r} im Kopf")
    if fehler:
        return None, fehler
    if kopf["name"] != name:
        fehler.append(f"{name}: name {kopf['name']!r} muss dem Dateinamen entsprechen")
    ausloeser = kopf["ausloeser"]
    if not isinstance(ausloeser, list) or sorted(map(str, ausloeser)) != sorted(AUSLOESER.get(name, ())):
        fehler.append(
            f"{name}: ausloeser passt nicht zur Auslöser-Tabelle im Code (erwartet {list(AUSLOESER.get(name, ()))})"
        )
    katalog = [m.value for m in Massnahme]
    erlaubt = kopf["erlaubte_massnahmen"]
    if not isinstance(erlaubt, list) or not erlaubt:
        fehler.append(f"{name}: erlaubte_massnahmen muss eine nicht leere Liste sein")
        erlaubt = []
    for massnahme in erlaubt:
        if massnahme not in katalog:
            fehler.append(f"{name}: unbekannte Maßnahme {massnahme!r} (Katalog: {', '.join(katalog)})")
    if len(set(map(str, erlaubt))) != len(erlaubt):
        fehler.append(f"{name}: erlaubte_massnahmen enthält Dubletten")
    standard = kopf["standard_massnahme"]
    if standard not in katalog:
        fehler.append(f"{name}: unbekannte Maßnahme {standard!r} als standard_massnahme")
    elif standard not in erlaubt:
        fehler.append(f"{name}: standard_massnahme {standard!r} steht nicht in erlaubte_massnahmen")
    _pruefe_grenzen(name, kopf["grenzen"], [str(m) for m in erlaubt], fehler)
    zeilen = [zeile.strip() for zeile in text.splitlines()]
    for abschnitt in ABSCHNITTE:
        if abschnitt not in zeilen:
            fehler.append(f"{name}: Abschnitt {abschnitt!r} fehlt")
    if fehler:
        return None, fehler
    return (
        Runbook(
            name=name,
            ausloeser=tuple(map(str, ausloeser)),
            erlaubt=tuple(Massnahme(m) for m in erlaubt),
            standard=Massnahme(standard),
            grenzen=dict(kopf["grenzen"]),
            text=inhalt,
        ),
        [],
    )


def lade_runbooks(verzeichnis: str | Path | None = None) -> dict[str, Runbook]:
    """Lädt und prüft alle sieben Runbooks. Wirft RunbookError mit allen gefundenen Fehlern."""
    basis = Path(verzeichnis) if verzeichnis else RUNBOOK_DIR
    fehler: list[str] = []
    runbooks: dict[str, Runbook] = {}
    if not basis.is_dir():
        raise RunbookError(f"Runbooks ungültig, Start abgebrochen:\n- Verzeichnis {basis} fehlt")
    for datei in sorted(basis.glob("*.md")):
        if datei.stem not in AUSLOESER:
            fehler.append(f"{datei.name}: unbekanntes Runbook (kein Auslöser im Code)")
    for name in NAMEN:
        datei = basis / f"{name}.md"
        if not datei.is_file():
            fehler.append(f"{name}: Datei {datei.name} fehlt")
            continue
        runbook, gefunden = pruefe_runbook(name, datei.read_text(encoding="utf-8"))
        fehler.extend(gefunden)
        if runbook is not None:
            runbooks[name] = runbook
    if fehler:
        raise RunbookError("Runbooks ungültig, Start abgebrochen:\n- " + "\n- ".join(fehler))
    return runbooks
