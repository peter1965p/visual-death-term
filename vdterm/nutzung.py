"""Claude-Code-Nutzung dieses Rechners, gelesen aus den lokalen Sitzungsdateien (~/.claude/projects/**/*.jsonl).

Gezählt werden Eingabe, Ausgabe und neu angelegter Cache („Token“); das Lesen aus dem Cache steht für sich, weil es ein Vielfaches ausmacht.
Das Limit des Abos kennt der Rechner nicht: Prozentwerte beziehen sich auf eine einstellbare Obergrenze, sonst auf den höchsten bisherigen Wert."""
import json
import os
import re
import time
from datetime import datetime, timedelta
from pathlib import Path

FENSTER = 5 * 3600
WECHSEL = "<local-command-stdout>Set model to "   # Ausgabe von /model in der Sitzungsdatei
WURZEL = Path(os.environ.get("VDTERM_CLAUDE", str(Path.home() / ".claude")))


def vorhanden() -> bool:
    return (WURZEL / "projects").is_dir()


class Leser:
    """Liest die Sitzungsdateien inkrementell (nur Neues seit dem letzten Lauf)."""

    def __init__(self, wurzel: Path | None = None):
        self.wurzel = wurzel or WURZEL
        self.stand: dict[Path, tuple[int, int]] = {}   # Datei → (gelesene Bytes, Größe)
        self.eintraege: dict[str, tuple] = {}          # Schlüssel → (Zeit, Token, Cache-Lesen, Modell, Kontext, Sitzung)
        self.wechsel: tuple[float, str] | None = None  # jüngstes /model: (Zeit, Name)

    def aktualisieren(self):
        for datei in (self.wurzel / "projects").glob("**/*.jsonl"):
            try:
                groesse = datei.stat().st_size
            except OSError:
                continue
            pos, _ = self.stand.get(datei, (0, 0))
            if groesse < pos:
                pos = 0
            if groesse == pos:
                continue
            try:
                with open(datei, "rb") as f:
                    f.seek(pos)
                    daten = f.read()
            except OSError:
                continue
            ende = daten.rfind(b"\n") + 1      # nur vollständige Zeilen
            for zeile in daten[:ende].split(b"\n"):
                if b'"usage"' in zeile:
                    self._zeile(zeile, datei.stem)
                elif b"Set model to " in zeile:
                    self._wechsel(zeile)
            self.stand[datei] = (pos + ende, groesse)

    def _wechsel(self, zeile: bytes):
        """Merkt sich /model, damit der Monitor schon vor der nächsten Antwort das neue Modell zeigt."""
        try:
            d = json.loads(zeile)
            text = d["message"]["content"]
            zeit = datetime.fromisoformat(d["timestamp"].replace("Z", "+00:00")).timestamp()
        except (ValueError, KeyError, AttributeError, TypeError):
            return
        if d.get("type") != "user" or not isinstance(text, str) or not text.startswith(WECHSEL):
            return      # nur die echte Befehlsausgabe, nicht zitierter Text
        rest = re.sub(r"\x1b\[[0-9;]*m", "", text[len(WECHSEL):]).split("</local-command-stdout>")[0]
        name = re.split(r" and saved| for this session| with |\n", rest)[0].replace("`", "").strip()
        if name and (self.wechsel is None or zeit >= self.wechsel[0]):
            self.wechsel = (zeit, name)

    def _zeile(self, zeile: bytes, sitzung: str):
        try:
            d = json.loads(zeile)
            m = d.get("message") or {}
            u = m.get("usage") or {}
            zeit = datetime.fromisoformat(d["timestamp"].replace("Z", "+00:00")).timestamp()
        except (ValueError, KeyError, AttributeError, TypeError):
            return
        if not isinstance(u, dict) or m.get("model") in (None, "<synthetic>"):
            return
        ein, aus = int(u.get("input_tokens") or 0), int(u.get("output_tokens") or 0)
        neu, lesen = int(u.get("cache_creation_input_tokens") or 0), int(u.get("cache_read_input_tokens") or 0)
        schluessel = f"{m.get('id') or ''}:{d.get('requestId') or ''}"
        if schluessel == ":":
            schluessel = f"{sitzung}:{zeit}:{ein}:{aus}"
        self.eintraege[schluessel] = (zeit, ein + aus + neu, lesen, str(m.get("model") or ""), ein + neu + lesen, sitzung)


def bloecke(eintraege: list[tuple]) -> list[dict]:
    """Fünf-Stunden-Fenster wie bei ccusage: Beginn = volle Stunde des ersten Eintrags, Ende = Beginn + 5 Std; ein neuer Eintrag
    nach dem Ende (oder nach 5 Std Pause) eröffnet das nächste."""
    aus, aktuell = [], None
    for e in sorted(eintraege):
        zeit = e[0]
        if aktuell is None or zeit >= aktuell["ende"] or zeit - aktuell["letzter"] >= FENSTER:
            beginn = datetime.fromtimestamp(zeit).replace(minute=0, second=0, microsecond=0).timestamp()
            aktuell = {"beginn": beginn, "ende": beginn + FENSTER, "token": 0, "letzter": zeit}
            aus.append(aktuell)
        aktuell["token"] += e[1]
        aktuell["letzter"] = zeit
    return aus


def auswerten(eintraege: list[tuple], jetzt: float | None = None, grenzen: dict | None = None, wechsel: tuple | None = None) -> dict:
    """Alles, was der Monitor zeigt."""
    jetzt = jetzt or time.time()
    grenzen = grenzen or {}
    ergebnis = {"da": bool(eintraege), "modell": "", "sitzung_min": 0, "heute": 0, "fenster": 0, "fenster_pct": 0.0, "fenster_reset": 0.0,
                "woche": 0, "woche_pct": 0.0, "kontext": 0, "kontext_pct": 0.0, "kontext_max": 0, "stunden": [0] * 24, "aktiv": False}
    if not eintraege:
        return ergebnis
    letzter = max(eintraege)
    ergebnis["modell"] = wechsel[1] if wechsel and wechsel[0] > letzter[0] else letzter[3]
    ergebnis["kontext"] = letzter[4]
    kmax = int(grenzen.get("kontext") or (1_000_000 if "1m" in letzter[3].lower() or letzter[4] > 200_000 else 200_000))
    ergebnis["kontext_max"] = kmax
    ergebnis["kontext_pct"] = min(1.0, letzter[4] / kmax) if kmax else 0.0
    mitternacht = datetime.fromtimestamp(jetzt).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    for e in eintraege:
        if e[0] >= mitternacht:
            ergebnis["heute"] += e[1]
            h = datetime.fromtimestamp(e[0]).hour
            ergebnis["stunden"][h] += e[1]
        if e[0] >= jetzt - 7 * 86400:
            ergebnis["woche"] += e[1]
    bl = bloecke(eintraege)
    if bl and bl[-1]["ende"] > jetzt and jetzt - bl[-1]["letzter"] < FENSTER:
        ergebnis["aktiv"] = True
        ergebnis["fenster"] = bl[-1]["token"]
        ergebnis["fenster_reset"] = bl[-1]["ende"]
    monat = [b for b in bl if b["beginn"] >= jetzt - 30 * 86400]
    fmax = int(grenzen.get("fenster") or max([b["token"] for b in monat] or [1]))
    ergebnis["fenster_pct"] = min(1.0, ergebnis["fenster"] / fmax) if fmax else 0.0
    wochen_hoechst = 0
    tage: dict[int, int] = {}
    for e in eintraege:
        tage[int(e[0] // 86400)] = tage.get(int(e[0] // 86400), 0) + e[1]
    for t in tage:   # höchste Summe über beliebige 7 Tage
        wochen_hoechst = max(wochen_hoechst, sum(v for k, v in tage.items() if t <= k < t + 7))
    wmax = int(grenzen.get("woche") or wochen_hoechst or 1)
    ergebnis["woche_pct"] = min(1.0, ergebnis["woche"] / wmax)
    # Sitzung: Dauer der jüngsten Sitzungsdatei, solange sie noch läuft (letzter Eintrag höchstens 30 Min her)
    zeiten = sorted(e[0] for e in eintraege if e[5] == letzter[5])
    if jetzt - zeiten[-1] < 1800:
        beginn = zeiten[-1]
        for z in reversed(zeiten):      # zurück, solange die Pausen unter 30 Minuten bleiben
            if beginn - z >= 1800:
                break
            beginn = z
        ergebnis["sitzung_min"] = int((jetzt - beginn) // 60)
    return ergebnis


def kurz(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}".replace(".", ",") + " Mio"
    if n >= 1000:
        return f"{n // 1000} k"
    return str(n)


def dauer(minuten: int) -> str:
    return f"{minuten // 60} Std {minuten % 60} Min" if minuten >= 60 else f"{minuten} Min"


def uhrzeit(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%H:%M")


def modellname(kennung: str) -> str:
    """„claude-sonnet-5-5“ → „Sonnet 5.5“, „claude-opus-4-1-20250805“ → „Opus 4.1“."""
    if " " in kennung:      # schon ein Anzeigename aus /model
        return kennung
    teile = [t for t in kennung.replace("claude-", "").split("-") if t and not (t.isdigit() and len(t) >= 6)]
    namen = [t.capitalize() for t in teile if not t.isdigit()]
    zahlen = [t for t in teile if t.isdigit()]
    return " ".join(namen + [".".join(zahlen)] if zahlen else namen) or "–"
