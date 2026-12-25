# Visual Death Term

Das Terminal der Visual-Death-Familie: **Reiter, Kacheln, Befehlspalette und ein KI-Monitor** in einem dunklen Blau-Orange-Look.

- **Reiter** für mehrere Terminals, jeder Reiter mit eigenen **Kacheln** (nach rechts oder unten teilen, beliebig verschachtelt).
- **Befehlspalette** (Strg ⇧ K): schwebende Suche über Verlauf, SSH-Hosts und Aktionen. ↵ fügt ein, Strg ↵ führt aus.
- **Host-Dock** unten: Klick öffnet `ssh <host>` in einem neuen Reiter. Hosts kommen aus `~/.ssh/config`; eigene Hosts über „+ Host“. Ist die AWS-CLI eingerichtet, gibt es zusätzlich `aws`: ein lokaler Reiter mit Profil und Region aus `~/.aws/config` (Zugangsdaten werden nie gelesen).
- **Monitor-Kachel:** Systemmonitor (CPU, RAM, Platte, Netz). Ist **Claude Code** auf dem Rechner, wird daraus der KI-Monitor mit Modell, Sitzungsdauer, Token heute, 5-Stunden-Fenster, Woche, Kontextfüllung und Token pro Stunde.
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
| Strg ⇧ K | Befehlspalette |
| Strg ⇧ F | Suchen |
| Strg ⇧ C / V / A | kopieren / einfügen / alles auswählen |
| Strg ⇧ ←→↑↓ | zwischen Kacheln wechseln |
| Strg ⇧ Bild↑↓, Alt+1…9 | zwischen Reitern wechseln |
| Strg + / − / 0, Strg + Mausrad | Schrift größer / kleiner / zurück |
| Shift Bild↑↓, Mausrad | im Verlauf blättern |
| F11 | Vollbild |

Strg K bleibt bewusst bei der Shell (readline: Zeile ab Cursor löschen).

## KI-Monitor – was die Zahlen bedeuten

Die Werte stammen aus den lokalen Sitzungsdateien von Claude Code (`~/.claude/projects`), gelesen nur auf diesem Rechner. Das Limit deines Abos kennt der Rechner nicht: Die Prozentwerte beziehen sich auf den höchsten bisherigen Wert (5-Stunden-Fenster: letzte 30 Tage, Woche: beliebige 7 Tage) oder auf eine Obergrenze, die du per Rechtsklick auf den Monitor einstellst. Es sind Schätzungen, keine Zahlen von Anthropic. Der Cache-Lesezugriff zählt nicht mit.

## Lizenz

GPL-3.0
