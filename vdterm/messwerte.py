"""Messwerte für den Monitor: System aus /proc, KI-Nutzung aus den Claude-Code-Dateien (im Hintergrund)."""
import json
import os
import shutil
import time
from collections import deque
from pathlib import Path

from PyQt6.QtCore import QObject, QThread, QTimer, pyqtSignal

from . import daten, nutzung


def grenzen_laden() -> dict:
    try:
        d = json.loads((daten.KONFIG / "term.json").read_text())
        g = d.get("grenzen", {})
        return {k: int(g[k]) for k in ("fenster", "woche", "kontext") if isinstance(g.get(k), (int, float)) and g[k] > 0}
    except (OSError, ValueError, AttributeError):
        return {}


def grenzen_speichern(g: dict) -> None:
    daten.KONFIG.mkdir(parents=True, exist_ok=True)
    datei = daten.KONFIG / "term.json"
    try:
        d = json.loads(datei.read_text())
    except (OSError, ValueError):
        d = {}
    d["grenzen"] = {k: int(v) for k, v in g.items() if v}
    datei.write_text(json.dumps(d, indent=1))


class _KiArbeit(QThread):
    fertig = pyqtSignal(dict)

    def __init__(self, leser, grenzen, eltern):
        super().__init__(eltern)
        self.leser, self.grenzen = leser, grenzen

    def run(self):
        try:
            self.leser.aktualisieren()
            self.fertig.emit(nutzung.auswerten(list(self.leser.eintraege.values()), grenzen=self.grenzen))
        except Exception:  # noqa: BLE001 – ein Lesefehler darf den Monitor nie stoppen
            self.fertig.emit({})


class Quelle(QObject):
    system = pyqtSignal(dict)
    ki = pyqtSignal(dict)

    def __init__(self, eltern=None):
        super().__init__(eltern)
        self.ki_da = nutzung.vorhanden()
        self.leser = nutzung.Leser() if self.ki_da else None
        self.letzte_ki: dict = {}
        self.letzte_sys: dict = {}
        self._cpu_alt = None
        self._netz_alt = None
        self.cpu_verlauf: deque = deque(maxlen=60)
        self._arbeit = None
        self._aus = False
        self.grenzen = grenzen_laden()
        self._t1 = QTimer(self)
        self._t1.timeout.connect(self.messen)
        self._t1.start(1500)
        self._t2 = QTimer(self)
        self._t2.timeout.connect(self.ki_lesen)
        self._t2.start(20000)
        QTimer.singleShot(300, self.messen)
        QTimer.singleShot(600, self.ki_lesen)

    def grenzen_setzen(self, g: dict):
        self.grenzen = g
        grenzen_speichern(g)
        self.ki_lesen()

    def messen(self):
        if self._aus:
            return
        cpu = self._cpu()
        if cpu is not None:
            self.cpu_verlauf.append(cpu)
        ram, swap = self._speicher()
        try:
            platte = shutil.disk_usage(Path.home())
            platte_pct = platte.used / platte.total
        except OSError:
            platte_pct = 0.0
        try:
            last = os.getloadavg()[0]
        except OSError:
            last = 0.0
        self.letzte_sys = {"cpu": cpu or 0.0, "ram": ram, "swap": swap, "platte": platte_pct, "last": last, "kerne": os.cpu_count() or 1,
                           "verlauf": list(self.cpu_verlauf), "netz": self._netz(), "laufzeit": self._laufzeit()}
        self.system.emit(self.letzte_sys)

    def _cpu(self):
        try:
            teile = [int(x) for x in Path("/proc/stat").read_text().split("\n", 1)[0].split()[1:]]
        except (OSError, ValueError):
            return None
        leer, gesamt = teile[3] + teile[4], sum(teile)
        alt, self._cpu_alt = self._cpu_alt, (leer, gesamt)
        if not alt or gesamt == alt[1]:
            return None
        return max(0.0, min(1.0, 1 - (leer - alt[0]) / (gesamt - alt[1])))

    @staticmethod
    def _speicher():
        werte = {}
        try:
            for z in Path("/proc/meminfo").read_text().splitlines():
                k, _, v = z.partition(":")
                werte[k] = int(v.split()[0])
        except (OSError, ValueError, IndexError):
            return 0.0, 0.0
        ram = 1 - werte.get("MemAvailable", 0) / werte["MemTotal"] if werte.get("MemTotal") else 0.0
        swap = 1 - werte.get("SwapFree", 0) / werte["SwapTotal"] if werte.get("SwapTotal") else 0.0
        return ram, swap

    def _netz(self):
        try:
            rx = tx = 0
            for z in Path("/proc/net/dev").read_text().splitlines()[2:]:
                name, _, rest = z.partition(":")
                if name.strip() == "lo":
                    continue
                t = rest.split()
                rx, tx = rx + int(t[0]), tx + int(t[8])
        except (OSError, ValueError, IndexError):
            return (0.0, 0.0)
        jetzt = time.time()
        alt, self._netz_alt = self._netz_alt, (jetzt, rx, tx)
        if not alt or jetzt == alt[0]:
            return (0.0, 0.0)
        return ((rx - alt[1]) / (jetzt - alt[0]), (tx - alt[2]) / (jetzt - alt[0]))

    @staticmethod
    def _laufzeit():
        try:
            return float(Path("/proc/uptime").read_text().split()[0])
        except (OSError, ValueError):
            return 0.0

    def ki_lesen(self):
        if self._aus or not self.ki_da or (self._arbeit and self._arbeit.isRunning()):
            return
        self._arbeit = _KiArbeit(self.leser, self.grenzen, self)
        self._arbeit.fertig.connect(self._ki_fertig)
        self._arbeit.start()

    def _ki_fertig(self, d: dict):
        if d:
            self.letzte_ki = d
            self.ki.emit(d)

    def beenden(self):
        self._aus = True
        self._t1.stop()
        self._t2.stop()
        if self._arbeit:
            self._arbeit.wait(8000)


def rate(b: float) -> str:
    for einheit in ("B/s", "KB/s", "MB/s", "GB/s"):
        if b < 1024 or einheit == "GB/s":
            return (f"{b:.0f}" if einheit == "B/s" else f"{b:.1f}".replace(".", ",")) + " " + einheit
        b /= 1024
    return ""


def laufzeit_text(s: float) -> str:
    t, h = int(s // 86400), int(s % 86400 // 3600)
    return f"{t} Tg {h} Std" if t else f"{h} Std {int(s % 3600 // 60)} Min"
