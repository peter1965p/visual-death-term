# Visual Death Term

Das Terminal der Visual-Death-Familie: **Reiter, Kacheln, Befehlspalette und ein KI-Monitor** in einem dunklen Blau-Orange-Look.

- **Reiter** für mehrere Terminals, jeder Reiter mit eigenen **Kacheln** (nach rechts oder unten teilen, beliebig verschachtelt).
- **Befehlspalette** (Strg K, solange nur die Shell im Vordergrund ist; sonst Strg ⇧ K oder Klick auf die Suchleiste): schwebende Suche über Verlauf, SSH-Hosts und Aktionen. ↵ fügt ein, Strg ↵ führt aus.
- **Host-Dock** unten: Klick öffnet `ssh <host>` in einem neuen Reiter. Hosts kommen aus `~/.ssh/config`; eigene Hosts über „+ Host“. Ist die AWS-CLI eingerichtet, gibt es zusätzlich `aws`: ein lokaler Reiter mit Profil und Region aus `~/.aws/config` (Zugangsdaten werden nie gelesen).
- **Monitor-Kachel:** Systemmonitor mit Prozessor (Takt, Säule je Thread, Verlauf), Arbeitsspeicher, Netzwerk (↓ blau, ↑ orange), Temperaturen (CPU, NVMe, GPU, Board …), Platten, Datenträger-Rate (Lesen/Schreiben) und Lüftern. Läuft **Ollama** auf dem Rechner, zeigt ein Block die geladenen Modelle samt GPU-Anteil (nur eine lokale Abfrage an 127.0.0.1). Ist **Claude Code** auf dem Rechner, steht darüber die KI-Nutzung mit Modell, Sitzungsdauer, Token heute, 5-Stunden-Fenster, Woche, Kontextfüllung und Token pro Stunde. Karten im Stil des Visual Death Cockpit; Rechtsklick wählt, welche angezeigt werden, das Mausrad blättert.
- **Modellwahl:** Klick auf den Modellnamen im KI-Monitor zeigt alle Modelle mit ihrem Verbrauch und empfiehlt eines zur beschriebenen Aufgabe (lokal, ohne Token). „Wechseln“ schickt `/model` an das Claude-Code-Pane des Reiters.
- **Monitor für SSH-Hosts:** Rechtsklick auf einen Host im Dock (oder Strg+K → „Monitor-Kachel: …“) öffnet eine Kachel mit den Messwerten der fernen Maschine. Es wird nur lesend per SSH-Schlüssel gemessen (`BatchMode`, kein Passwort), auf dem Host wird nichts installiert.
- Echte **bash** als Standard (kein fish), 24-Bit-Farben, Verlauf, Auswahl mit der Maus, geklammertes Einfügen, Suche (Strg ⇧ F), Zoom (Strg +/−/Mausrad).
- Beim Schließen wird gefragt, wenn noch Programme laufen. Selbst-Update über GitHub-Releases.

## Starten

```sh
pip install PyQt6 pyte
python3 -m vdterm [--ordner PFAD] [--rahmen] [-e BEFEHL …]
```

`--rahmen` nutzt die normale Fensterleiste des Systems statt der eigenen Kopfleiste (auch `VDTERM_RAHMEN=1`).
Eine andere Shell nur ausdrücklich: `VDTERM_SHELL=/pfad/zur/shell`.

## Tastenkürzel

| Kürzel | Aktion |
|---|---|
| Strg ⇧ T | neuer Reiter |
| Strg ⇧ D / Strg ⇧ E | Kachel nach rechts / nach unten teilen |
| Strg ⇧ W | Kachel schließen |
| Strg K · Strg ⇧ K | Befehlspalette (Strg K nur im Leerlauf der Shell, in vim/claude … bleibt es beim Programm) |
| Strg ⇧ F | Suchen |
| Strg ⇧ C / V / A | kopieren / einfügen / alles auswählen |
| Strg ⇧ ←→↑↓ | zwischen Kacheln wechseln |
| Strg ⇧ Bild↑↓, Alt+1…9 | zwischen Reitern wechseln |
| Strg + / − / 0, Strg + Mausrad | Schrift größer / kleiner / zurück |
| Shift Bild↑↓, Mausrad | im Verlauf blättern |
| F11 | Vollbild |

Läuft ein Programm im Vordergrund, geht Strg K an dieses Programm; Strg ⇧ K öffnet die Palette immer. Der Verlauf kommt aus der bash-Verlaufsdatei; neue Befehle bekommen Zeiten („vor 2 Min“).

## KI-Monitor – was die Zahlen bedeuten

Die Werte stammen aus den lokalen Sitzungsdateien von Claude Code (`~/.claude/projects`), gelesen nur auf diesem Rechner. Das Limit deines Abos kennt der Rechner nicht: Die Prozentwerte beziehen sich auf den höchsten bisherigen Wert (5-Stunden-Fenster: letzte 30 Tage, Woche: beliebige 7 Tage) oder auf eine Obergrenze, die du per Rechtsklick auf den Monitor einstellst. Es sind Schätzungen, keine Zahlen von Anthropic. Der Cache-Lesezugriff zählt nicht mit.

## Lizenz

GPL-3.0

## Echte Claude-Limits im Monitor

Claude Code gibt die Abo-Limits nur an eine Statuszeile. Wer sie statt der Schätzung sehen will, trägt in `~/.claude/settings.json` ein:

```json
"statusLine": { "type": "command", "command": "python3 -B \"$HOME/Programme/visual-death-term/vdterm/limits.py\"" }
```

Beim Systempaket den Pfad entsprechend anpassen. Gespeichert werden nur Prozentwerte und Reset-Zeiten.
