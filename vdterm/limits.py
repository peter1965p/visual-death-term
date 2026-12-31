"""Echte Abo-Limits von Claude Code.

Claude Code gibt sie nur an eine Statuszeile: Dieses Skript ist diese Statuszeile. Es merkt sich Prozentwerte und
Reset-Zeiten (sonst nichts) für den Monitor und gibt eine kurze Zeile aus."""
import json
import os
import sys
import time
from pathlib import Path

ABLAGE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "visual-death-term/limits.json"
FENSTER = {"fenster": "five_hour", "woche": "seven_day"}


def _zahl(w):
    return isinstance(w, (int, float)) and not isinstance(w, bool)


def lesen(jetzt: float | None = None, datei: Path = ABLAGE) -> dict:
    """{"fenster": (Anteil 0–1, Reset), "woche": …} – nur, was noch nicht abgelaufen ist."""
    jetzt = jetzt or time.time()
    try:
        d = json.loads(datei.read_text())
        return {k: (min(1.0, max(0.0, d[k][0] / 100)), d[k][1]) for k in FENSTER
                if k in d and _zahl(d[k][0]) and _zahl(d[k][1]) and d[k][1] > jetzt}
    except (OSError, ValueError, TypeError, IndexError, KeyError):
        return {}


def merken(eingabe: dict, datei: Path = ABLAGE) -> dict:
    werte = {}
    for name, feld in FENSTER.items():
        w = (eingabe.get("rate_limits") or {}).get(feld) or {}
        if _zahl(w.get("used_percentage")) and _zahl(w.get("resets_at")):
            werte[name] = [w["used_percentage"], w["resets_at"]]
    if werte:
        datei.parent.mkdir(parents=True, exist_ok=True)
        neu = datei.with_suffix(f".{os.getpid()}")
        neu.write_text(json.dumps(werte))
        neu.replace(datei)
    return werte


def main():
    try:
        werte = merken(json.load(sys.stdin))
        print(" · ".join(f"{t} {werte[k][0]:.0f} %" for k, t in (("fenster", "5 Std"), ("woche", "Woche")) if k in werte))
    except (OSError, ValueError, AttributeError, TypeError):
        print("")


if __name__ == "__main__":
    main()
