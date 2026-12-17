# Fehlerprotokoll

Wo ein Agent (auch der Lead) danebenlag und wie gegengesteuert wurde. Geführt vom Lead.
Jeder Eintrag: Was war falsch, wie fiel es auf, was wurde geändert, was verhindert die Wiederholung.

| Nr. | Datum | Phase | Wer | Was lag daneben | Wie aufgefallen | Gegenmaßnahme | Schutz vor Wiederholung |
|---|---|---|---|---|---|---|---|
| F01 | 2026-12-17 | 0 | Auftrag/Lead | Auftrag nennt 30 LLM- und 10 regelbasierte Agenten, die Agentenliste ergibt 31/9 | Lead zählte beim Planen nach | `ueb-fristen-waechter` wird regelbasiert (E02, freigegeben) | Test zählt die Registry: 40 Agenten, 30 LLM, 10 regelbasiert |
| F02 | 2026-12-17 | 0 | Lead (B00) | Zerlegungsplan nannte „12 Prüfer“, die Tabelle hat 13 | Lead rechnete die Tabelle gegen | Text korrigiert | Zahlen in Dokumenten nur aus der Tabelle ableiten |
| F03 | 2026-12-17 | 0 | Lead (B00) | Sperr-Hook ließ `rm -rf ~/` durch (Muster verlangte Leerzeichen nach dem Pfad) | Eigener Test `tests/test_hooks.py` schlug fehl | Muster korrigiert, Test grün | Test bleibt in der Suite (25 Fälle) |
| F04 | 2026-12-17 | 0 | Lead (B00) | Erster Hook-Test als Shell-Befehl enthielt das Wort für die Secret-Datei und wurde vom frisch aktivierten Hook selbst blockiert | Hook-Fehlermeldung | Test als pytest-Datei, Dateiname im Test zusammengesetzt | Zeigt nebenbei: Sperre ist in der laufenden Session aktiv |
| F05 | 2026-12-17 | 0 | Lead (B00) | Erster Session-Export enthielt den lokalen Benutzernamen außerhalb von Pfaden (z. B. in `ls`-Ausgaben) | Suche im Testexport | Benutzername wird überall ersetzt | Abgabeprüfer B37 durchsucht den Export erneut |
| F06 | 2026-12-17 | 0 | Lead (B00) | Entwurf sah „erzwungenen Tool-Aufruf“ für strukturierte Ausgabe vor; aktuelle Modelle lehnen erzwungenes `tool_choice` mit Fehler 400 ab | Dokumentationsprüfung vor dem Bau (Regel „nicht raten“) | `llm.call` nutzt strikte Tool-Schemas mit automatischer Tool-Wahl, prüft auf Tool-Aufruf und fragt einmal nach | Annahme A03 in STAND.md, Live-Test sobald Key vorliegt |
| F07 | 2026-12-17 | 1 | Lead (B00) | Zwei Sammelbefehle wurden vom Sperr-Hook abgelehnt, weil irgendwo im Befehlstext der Name der Secret-Datei vorkam (einmal in einem Kommentar der Compose-Datei, einmal in einem Test) | Hook-Fehlermeldung | Dateien mit solchem Inhalt über das Schreibwerkzeug statt über die Shell angelegt | Sperre bleibt bewusst streng (lieber einmal zu oft blockiert) |
| F08 | 2026-12-17 | 1 | Lead (B00) | Erster Compose-Start: alle Dienste in Neustart-Schleife, weil das Image vor dem Code gebaut worden war | `docker compose ps` und Logs („No module named src.core.runner“) | Image neu gebaut | `make mock` und `make up` bauen immer mit `--build` |
| F09 | 2026-12-17 | 1 | Lead (B00) | Erster manueller Ausfalltest lief ins Leere: Shell-Variable mit Leerzeichen wurde von zsh nicht als Befehl zerlegt, die Kill-Befehle kamen nie an; die Ausgabe sah trotzdem „gesund“ aus | Fehlermeldung „command not found“ und fehlende Neustart-Einträge | Test mit Shell-Funktion wiederholt, Neustart in den Logs belegt | Ausfalltests gelten nur mit Beleg aus den Logs als bestanden; `make chaos` (Phase 4) prüft das automatisch |
| F10 | 2026-12-17 | 1 | Lead (B00) | Neustart-Zähler der Agenten ging beim Absturz des ganzen Prozesses verloren (nur im Arbeitsspeicher) | Abfrage von `agent_status` nach dem Ausfalltest zeigte 0 Neustarts | Supervisor liest den Zähler beim Start aus SQLite | Prüfer B01 kontrolliert |
| F11 | 2026-12-17 | 1 | Lead (B00) | Ein eigener Test war falsch (prüfte die falsche Nachricht in einer gemeinsam genutzten Liste) | Testlauf schlug fehl | Test korrigiert | – |

