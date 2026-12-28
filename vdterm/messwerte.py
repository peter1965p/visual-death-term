"""Messwerte für den Monitor: System aus /proc, KI-Nutzung aus den Claude-Code-Dateien (im Hintergrund)."""
import json
import re
import os
import shutil
import atexit
import threading
import time
import weakref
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


BLOCKNAMEN = {"ki": "Claude-Nutzung", "stunden": "Token pro Stunde", "cpu": "Prozessor", "ram": "Arbeitsspeicher", "netz": "Netzwerk",
              "temps": "Temperaturen", "platten": "Platten", "disk": "Datenträger-Rate", "ollama": "Ollama (falls es läuft)"}


class Bloecke(QObject):
    """Welche Blöcke die Monitore zeigen (gilt für alle Monitor-Kacheln, gespeichert in term.json)."""
    geaendert = pyqtSignal()

    def __init__(self, datei: Path | None = None):
        super().__init__()
        self.datei = datei or daten.KONFIG / "term.json"
        self.aktiv = set(BLOCKNAMEN)
        try:
            gespeichert = json.loads(self.datei.read_text()).get("bloecke")
            if isinstance(gespeichert, list):
                self.aktiv = {b for b in gespeichert if b in BLOCKNAMEN}
        except (OSError, ValueError, AttributeError):
            pass

    def an(self, name: str) -> bool:
        return name in self.aktiv

    def setzen(self, name: str, an: bool):
        if name not in BLOCKNAMEN or (name in self.aktiv) == an:
            return
        (self.aktiv.add if an else self.aktiv.discard)(name)
        try:
            d = json.loads(self.datei.read_text())
        except (OSError, ValueError):
            d = {}
        d["bloecke"] = sorted(self.aktiv)
        self.datei.parent.mkdir(parents=True, exist_ok=True)
        self.datei.write_text(json.dumps(d, indent=1))
        self.geaendert.emit()


_bloecke: Bloecke | None = None


def bloecke() -> Bloecke:
    global _bloecke
    if _bloecke is None:
        _bloecke = Bloecke()
    return _bloecke


class _KiArbeit(QThread):
    fertig = pyqtSignal(dict)

    def __init__(self, leser, grenzen, eltern):
        super().__init__(eltern)
        self.leser, self.grenzen = leser, grenzen

    def run(self):
        try:
            self.leser.aktualisieren()
            self.fertig.emit(nutzung.auswerten(list(self.leser.eintraege.values()), grenzen=self.grenzen, wechsel=self.leser.wechsel))
        except Exception:  # noqa: BLE001 – ein Lesefehler darf den Monitor nie stoppen
            self.fertig.emit({})


_LEBENDE: "weakref.WeakSet" = weakref.WeakSet()


def alle_beenden():
    """Beendet alle noch laufenden Messquellen (Threads, ssh-Prozesse); wird beim Programmende aufgerufen, damit Qt nie einen laufenden Thread zerstört."""
    for q in list(_LEBENDE):
        try:
            q.beenden()
        except RuntimeError:       # das Qt-Objekt ist schon abgebaut
            pass


atexit.register(alle_beenden)


class Quelle(QObject):
    system = pyqtSignal(dict)
    ki = pyqtSignal(dict)
    ollama = pyqtSignal(object)
    _ollama_fertig = pyqtSignal(object)

    def __init__(self, eltern=None):
        super().__init__(eltern)
        _LEBENDE.add(self)
        self._ollama_fertig.connect(self._ollama_da)
        self.ki_da = nutzung.vorhanden()
        self.leser = nutzung.Leser() if self.ki_da else None
        self.letzte_ki: dict = {}
        self.letzte_sys: dict = {}
        self._cpu_alt = None
        self._netz_alt = None
        self._io_alt = None
        self.io_verlauf: deque = deque(maxlen=120)
        self.letzte_ollama = None
        self._ollama_arbeit = None
        self._platten, self._platten_zeit = [], 0.0
        self._proz_alt, self._proz_zeit, self._top = {}, 0.0, []
        self._kern_alt = []
        self._modell = cpu_modell()
        self.cpu_verlauf: deque = deque(maxlen=120)
        self.netz_verlauf: deque = deque(maxlen=120)
        self._arbeit = None
        self._aus = False
        self.grenzen = grenzen_laden()
        self._t1 = QTimer(self)
        self._t1.timeout.connect(self.messen)
        self._t1.start(1500)
        self._t2 = QTimer(self)
        self._t2.timeout.connect(self.ki_lesen)
        self._t2.start(20000)
        self._t3 = QTimer(self)
        self._t3.timeout.connect(self.ollama_lesen)
        self._t3.start(6000)
        QTimer.singleShot(300, self.messen)
        QTimer.singleShot(600, self.ki_lesen)
        QTimer.singleShot(1200, self.ollama_lesen)

    def ollama_lesen(self):
        if self._aus or (self._ollama_arbeit is not None and self._ollama_arbeit.is_alive()):
            return
        # normaler Hintergrund-Thread statt QThread: beim Beenden mitten in der Abfrage gibt es so nie einen Qt-Abbruch

        def abfragen():
            ergebnis = ollama_abfragen()
            try:
                self._ollama_fertig.emit(ergebnis)
            except RuntimeError:     # das Qt-Objekt ist schon weg
                pass
        self._ollama_arbeit = threading.Thread(target=abfragen, daemon=True)
        self._ollama_arbeit.start()

    def _ollama_da(self, daten_):
        if not self._aus:
            self.letzte_ollama = daten_
            self.ollama.emit(daten_)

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
        voll = self._speicher_voll()
        try:
            platte = shutil.disk_usage(Path.home())
            platte_pct = platte.used / platte.total
        except OSError:
            platte_pct = 0.0
        try:
            last = os.getloadavg()[0]
        except OSError:
            last = 0.0
        jetzt = time.time()
        if jetzt - self._proz_zeit >= 3:
            neu = prozess_ticks()
            self._top = top_prozesse(neu, self._proz_alt, jetzt - self._proz_zeit)
            self._proz_alt, self._proz_zeit = neu, jetzt
        if jetzt - self._platten_zeit > 10:
            self._platten, self._platten_zeit = platten(), jetzt
        self.letzte_sys = {"cpu": cpu or 0.0, "ram": ram, "swap": swap, "platte": platte_pct, "last": last, "kerne": os.cpu_count() or 1,
                           "verlauf": list(self.cpu_verlauf), "netz": self._netz(), "laufzeit": self._laufzeit(),
                           "ram_gb": voll[0], "swap_gb": voll[1], "platten": self._platten, "temps": temperaturen(), "luefter": luefter(),
                           "modell": self._modell, "top": self._top}
        kerne = kern_ticks(_lesen(Path("/proc/stat")))
        self.letzte_sys["kern_last"] = [max(0.0, min(1.0, 1 - (l - al) / (g - ag))) if g > ag else 0.0
                                        for (l, g), (al, ag) in zip(kerne, self._kern_alt)]
        self._kern_alt = kerne
        self.letzte_sys["kern_ghz"] = kern_takte(len(self.letzte_sys["kern_last"]))
        self.netz_verlauf.append(self.letzte_sys["netz"])
        self.letzte_sys["netz_verlauf"] = list(self.netz_verlauf)
        self.letzte_sys["io"] = self._io()
        self.io_verlauf.append(self.letzte_sys["io"])
        self.letzte_sys["io_verlauf"] = list(self.io_verlauf)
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

    @staticmethod
    def _speicher_voll():
        w = {}
        try:
            for z in Path("/proc/meminfo").read_text().splitlines():
                k, _, v = z.partition(":")
                w[k] = int(v.split()[0]) * 1024
        except (OSError, ValueError, IndexError):
            return ((0, 0), (0, 0))
        ram = (w.get("MemTotal", 0) - w.get("MemAvailable", 0), w.get("MemTotal", 0))
        swap = (w.get("SwapTotal", 0) - w.get("SwapFree", 0), w.get("SwapTotal", 0))
        return ram, swap

    def _io(self):
        lesen, schreiben = platten_io()
        jetzt = time.time()
        alt, self._io_alt = self._io_alt, (jetzt, lesen, schreiben)
        if not alt or jetzt == alt[0]:
            return (0.0, 0.0)
        return (max(0.0, (lesen - alt[1]) / (jetzt - alt[0])), max(0.0, (schreiben - alt[2]) / (jetzt - alt[0])))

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
        self._t3.stop()
        if self._arbeit:
            self._arbeit.wait(8000)
        if self._ollama_arbeit:
            self._ollama_arbeit.join(1.5)


HWMON = Path("/sys/class/hwmon")
_NAMEN = {"k10temp": "CPU", "coretemp": "CPU", "zenpower": "CPU", "nvme": "NVMe", "amdgpu": "GPU", "radeon": "GPU", "nouveau": "GPU",
          "acpitz": "Board", "iwlwifi_1": "WLAN", "pch_cannonlake": "Chipsatz", "pch_skylake": "Chipsatz"}
_HAUPT = ("Tctl", "Package id 0", "Composite", "edge", "temp1")
DATEISYSTEME = {"ext4", "ext3", "btrfs", "xfs", "vfat", "f2fs", "ntfs", "ntfs3", "exfat", "zfs", "fuseblk"}


def _lesen(pfad: Path) -> str:
    try:
        return pfad.read_text().strip()
    except OSError:
        return ""


def temperaturen(wurzel: Path = HWMON) -> list[tuple[str, float]]:
    """Ein Hauptsensor je Gerät, z. B. [("CPU", 49.0), ("NVMe", 36.0), ("GPU", 49.0), ("Board", 30.0)]."""
    aus, zaehler = [], {}
    for h in sorted(wurzel.glob("hwmon*"), key=lambda p: int(p.name[5:] or 0) if p.name[5:].isdigit() else 0):
        name = _lesen(h / "name")
        sensoren = {}
        for t in h.glob("temp*_input"):
            roh = _lesen(t)
            if roh.lstrip("-").isdigit():
                sensoren[_lesen(Path(str(t)[:-6] + "_label")) or t.name[:-6]] = int(roh) / 1000
        if not sensoren:
            continue
        wahl = next((k for k in _HAUPT if k in sensoren), next(iter(sensoren)))
        titel = _NAMEN.get(name, name or h.name)
        zaehler[titel] = zaehler.get(titel, 0) + 1
        aus.append((titel if zaehler[titel] == 1 else f"{titel} {zaehler[titel]}", sensoren[wahl]))
    return aus


def luefter(wurzel: Path = HWMON) -> list[int]:
    aus = []
    for f in sorted(wurzel.glob("hwmon*/fan*_input")):
        roh = _lesen(f)
        if roh.isdigit() and int(roh) > 0:
            aus.append(int(roh))
    return aus


def platten(mounts: Path = Path("/proc/mounts")) -> list[dict]:
    """Eingehängte Datenträger, je Gerät ein Eintrag (bei btrfs-Unterlaufwerken der erste Einhängepunkt)."""
    aus, gesehen = [], set()
    for z in _lesen(mounts).splitlines():
        t = z.split()
        if len(t) < 3 or t[2] not in DATEISYSTEME or not t[0].startswith("/") or t[0] in gesehen:
            continue
        gesehen.add(t[0])
        mp = t[1].replace("\\040", " ")
        try:
            v = os.statvfs(mp)
        except OSError:
            continue
        gesamt = v.f_blocks * v.f_frsize
        if gesamt <= 0:
            continue
        aus.append({"ort": mp, "gesamt": gesamt, "belegt": gesamt - v.f_bfree * v.f_frsize})
    return aus


_PLATTE_NAME = re.compile(r"^(sd[a-z]+|hd[a-z]+|vd[a-z]+|xvd[a-z]+|nvme\d+n\d+|mmcblk\d+)$")


def platten_io(diskstats: Path = Path("/proc/diskstats")) -> tuple[int, int]:
    """Gelesene und geschriebene Bytes aller ganzen Datenträger seit dem Start (Partitionen zählen nicht doppelt)."""
    lesen = schreiben = 0
    for z in _lesen(diskstats).splitlines():
        t = z.split()
        if len(t) >= 10 and _PLATTE_NAME.match(t[2]):
            try:
                lesen += int(t[5]) * 512
                schreiben += int(t[9]) * 512
            except ValueError:
                continue
    return lesen, schreiben


OLLAMA_URL = "http://127.0.0.1:11434"


def ollama_abfragen(url: str = OLLAMA_URL, zeitlimit: float = 0.6) -> dict | None:
    """Geladene Ollama-Modelle (GET /api/ps). None = Ollama läuft nicht oder antwortet nicht; es wird nie etwas gesendet außer dieser Abfrage an den eigenen Rechner."""
    import urllib.request
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/api/ps", timeout=zeitlimit) as r:
            roh = json.loads(r.read(200_000).decode("utf-8", "replace"))
    except (OSError, ValueError):
        return None
    modelle = []
    for m in roh.get("models", []) if isinstance(roh, dict) else []:
        if not isinstance(m, dict):
            continue
        try:
            modelle.append({"name": str(m.get("name") or m.get("model") or "?")[:40], "groesse": int(m.get("size") or 0),
                            "vram": int(m.get("size_vram") or 0), "bis": str(m.get("expires_at") or "")})
        except (TypeError, ValueError):
            continue
    return {"modelle": modelle}


SEITE = os.sysconf("SC_PAGE_SIZE")
TAKT = os.sysconf("SC_CLK_TCK")


def prozess_ticks(proc: Path = Path("/proc")) -> dict[int, tuple[str, int, int]]:
    """pid → (Name, CPU-Ticks gesamt, Speicher in Byte)."""
    aus = {}
    for d in proc.iterdir():
        if not d.name.isdigit():
            continue
        try:
            roh = (d / "stat").read_text()
            name = roh[roh.index("(") + 1:roh.rindex(")")]
            t = roh[roh.rindex(")") + 2:].split()
            rss = int((d / "statm").read_text().split()[1]) * SEITE
            aus[int(d.name)] = (name, int(t[11]) + int(t[12]), rss)
        except (OSError, ValueError, IndexError):
            continue
    return aus


def top_prozesse(neu: dict, alt: dict, dt: float, anzahl: int = 5) -> list[tuple[str, float, int]]:
    """Die Prozesse mit der meisten CPU-Zeit seit der letzten Messung: (Name, % eines Kerns, Speicher)."""
    if dt <= 0:
        return []
    zeilen = []
    for pid, (name, ticks, rss) in neu.items():
        if pid in alt:
            zeilen.append((name, (ticks - alt[pid][1]) / TAKT / dt * 100, rss))
    zeilen.sort(key=lambda z: (z[1], z[2]), reverse=True)
    return zeilen[:anzahl]


def kern_ticks(text: str) -> list[tuple[int, int]]:
    """/proc/stat → je Thread (Leerlauf, gesamt)."""
    aus = []
    for z in text.splitlines():
        if z.startswith("cpu") and z[3:4].isdigit():
            t = [int(x) for x in z.split()[1:9]]
            aus.append((t[3] + t[4], sum(t)))
    return aus


def kern_takte(anzahl: int, wurzel: Path = Path("/sys/devices/system/cpu")) -> list[float]:
    """GHz je Thread; leer, wenn der Kernel keinen Takt nennt."""
    try:
        return [int((wurzel / f"cpu{i}/cpufreq/scaling_cur_freq").read_text()) / 1e6 for i in range(anzahl)]
    except (OSError, ValueError):
        return []


def cpu_modell() -> str:
    for z in _lesen(Path("/proc/cpuinfo")).splitlines():
        if z.startswith("model name"):
            return " ".join(z.split(":", 1)[1].split()).replace("(R)", "").replace("(TM)", "").replace(" Processor", "")
    return ""


def groesse(b: float) -> str:
    gb = b / 1024 ** 3
    return f"{gb / 1024:.1f} TB".replace(".", ",") if gb >= 1000 else f"{gb:.0f} GB" if gb >= 100 else f"{gb:.1f} GB".replace(".", ",")


def rate(b: float) -> str:
    for einheit in ("B/s", "KB/s", "MB/s", "GB/s"):
        if b < 1024 or einheit == "GB/s":
            return (f"{b:.0f}" if einheit == "B/s" else f"{b:.1f}".replace(".", ",")) + " " + einheit
        b /= 1024
    return ""


def laufzeit_text(s: float) -> str:
    t, h = int(s // 86400), int(s % 86400 // 3600)
    return f"{t} Tg {h} Std" if t else f"{h} Std {int(s % 3600 // 60)} Min"


FERN_SKRIPT = r"""
echo "model $(grep -m1 'model name' /proc/cpuinfo | cut -d: -f2)"
echo "kerne $(grep -c '^processor' /proc/cpuinfo)"
while :; do
  echo "@@"
  echo "stat $(head -1 /proc/stat)"
  grep -E '^(MemTotal|MemAvailable|SwapTotal|SwapFree):' /proc/meminfo
  echo "load $(cat /proc/loadavg)"
  echo "up $(cat /proc/uptime)"
  awk -F'[: ]+' 'NR>2 && $2!="lo" {rx+=$3; tx+=$11} END {print "net", rx+0, tx+0}' /proc/net/dev
  awk '$3 ~ /^(sd[a-z]+|hd[a-z]+|vd[a-z]+|xvd[a-z]+|nvme[0-9]+n[0-9]+|mmcblk[0-9]+)$/ {r+=$6; w+=$10} END {print "io", r*512, w*512}' /proc/diskstats 2>/dev/null
  for h in /sys/class/hwmon/hwmon*; do
    [ -r "$h/name" ] || continue
    echo "hw $(cat "$h/name")"
    for t in "$h"/temp*_input; do
      [ -r "$t" ] || continue
      l=$(cat "${t%_input}_label" 2>/dev/null | tr ' ' '_')
      echo "t ${l:--} $(cat "$t")"
    done
  done
  df -P -k 2>/dev/null | awk 'NR>1 && $1 ~ /^\/dev\// {print "disk", $1, $6, $2, $3}'
  LC_ALL=C top -b -n 2 -d 1 2>/dev/null | awk '/^top -/ {f++} f==2 && $1 ~ /^[0-9]+$/ && $12!="top" && $12!="ps" && $12!="awk" && $12!="sh" && $12!="sleep" && n<5 {
    r=$6; if (r ~ /m$/) r=r*1024; else if (r ~ /g$/) r=r*1048576; else if (r ~ /t$/) r=r*1073741824; n++; print "top", $9, int(r), $12}'
  sleep 1
done
"""


def fern_auswerten(zeilen: list[str], alt: dict, jetzt: float) -> tuple[dict, dict]:
    """Ein Messblock der fernen Maschine → dasselbe Wörterbuch wie beim lokalen Monitor; alt = Zustand der letzten Messung."""
    neu = dict(alt)
    w: dict = {"cpu": 0.0, "ram": 0.0, "swap": 0.0, "platte": 0.0, "last": 0.0, "kerne": alt.get("kerne", 1), "laufzeit": 0.0, "netz": (0.0, 0.0),
               "ram_gb": (0, 0), "swap_gb": (0, 0), "platten": [], "temps": [], "luefter": [], "modell": alt.get("modell", ""), "top": [], "io": (0.0, 0.0)}
    mem, geraet, sensoren, geraete, gesehen, zaehler = {}, None, {}, [], set(), {}
    for z in zeilen:
        t = z.split()
        if not t:
            continue
        try:
            if t[0] == "stat":
                f = [int(x) for x in t[2:10]]
                leer, gesamt = f[3] + f[4], sum(f)
                a = alt.get("cpu")
                if a and gesamt > a[1]:
                    w["cpu"] = max(0.0, min(1.0, 1 - (leer - a[0]) / (gesamt - a[1])))
                neu["cpu"] = (leer, gesamt)
            elif t[0].rstrip(":") in ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree"):
                mem[t[0].rstrip(":")] = int(t[1]) * 1024
            elif t[0] == "load":
                w["last"] = float(t[1])
            elif t[0] == "up":
                w["laufzeit"] = float(t[1])
            elif t[0] == "net":
                rx, tx = int(t[1]), int(t[2])
                a = alt.get("netz")
                if a and jetzt > a[0]:
                    w["netz"] = (max(0.0, (rx - a[1]) / (jetzt - a[0])), max(0.0, (tx - a[2]) / (jetzt - a[0])))
                neu["netz"] = (jetzt, rx, tx)
            elif t[0] == "io":
                lesen_, schreiben_ = int(float(t[1])), int(float(t[2]))
                a = alt.get("io")
                if a and jetzt > a[0]:
                    w["io"] = (max(0.0, (lesen_ - a[1]) / (jetzt - a[0])), max(0.0, (schreiben_ - a[2]) / (jetzt - a[0])))
                neu["io"] = (jetzt, lesen_, schreiben_)
            elif t[0] == "hw":
                if geraet is not None and sensoren:
                    geraete.append((geraet, sensoren))
                geraet, sensoren = t[1], {}
            elif t[0] == "t" and geraet is not None:
                sensoren["temp" + str(len(sensoren) + 1) if t[1] == "-" else t[1].replace("_", " ")] = int(t[2]) / 1000
            elif t[0] == "disk" and t[1] not in gesehen:
                gesehen.add(t[1])
                gesamt_b, belegt_b = int(t[3]) * 1024, int(t[4]) * 1024
                if gesamt_b > 0:
                    w["platten"].append({"ort": t[2], "gesamt": gesamt_b, "belegt": belegt_b})
            elif t[0] == "top":
                w["top"].append((t[3], float(t[1]), int(t[2]) * 1024))
            elif t[0] == "model":
                neu["modell"] = w["modell"] = " ".join(t[1:]).replace("(R)", "").replace("(TM)", "").replace(" Processor", "")
            elif t[0] == "kerne":
                neu["kerne"] = w["kerne"] = int(t[1])
        except (ValueError, IndexError):
            continue
    if geraet is not None and sensoren:
        geraete.append((geraet, sensoren))
    for name, sens in geraete:
        wahl = next((k for k in _HAUPT if k in sens), next(iter(sens)))
        titel = _NAMEN.get(name, name)
        zaehler[titel] = zaehler.get(titel, 0) + 1
        w["temps"].append((titel if zaehler[titel] == 1 else f"{titel} {zaehler[titel]}", sens[wahl]))
    if mem.get("MemTotal"):
        w["ram"] = 1 - mem.get("MemAvailable", 0) / mem["MemTotal"]
        w["ram_gb"] = (mem["MemTotal"] - mem.get("MemAvailable", 0), mem["MemTotal"])
    if mem.get("SwapTotal"):
        w["swap"] = 1 - mem.get("SwapFree", 0) / mem["SwapTotal"]
        w["swap_gb"] = (mem["SwapTotal"] - mem.get("SwapFree", 0), mem["SwapTotal"])
    if w["platten"]:
        w["platte"] = w["platten"][0]["belegt"] / w["platten"][0]["gesamt"]
    if "modell" not in neu:
        neu["modell"] = ""
    return w, neu


class FernQuelle(QObject):
    """Messwerte einer fernen Maschine über SSH (Schlüsselanmeldung, kein Passwort); gleiche Schnittstelle wie Quelle, nur ohne KI."""
    system = pyqtSignal(dict)
    ki = pyqtSignal(dict)
    status_geaendert = pyqtSignal(str)
    ollama = pyqtSignal(object)

    def __init__(self, ziel: str, eltern=None):
        super().__init__(eltern)
        if not daten.ziel_gueltig(ziel):
            raise ValueError("ungültiges Ziel")
        _LEBENDE.add(self)
        self.ziel, self.ki_da, self.grenzen = ziel, False, {}
        self.letzte_ki, self.letzte_sys, self.status = {}, {}, "verbinde …"
        self.cpu_verlauf: deque = deque(maxlen=120)
        self.netz_verlauf: deque = deque(maxlen=120)
        self.io_verlauf: deque = deque(maxlen=120)
        self.letzte_ollama = None
        self._zustand: dict = {}
        self._block: list[str] = []
        self._puffer = b""
        self._zeit = 0.0
        self._proc = None

    def starten(self):
        from PyQt6.QtCore import QProcess
        self._proc = QProcess(self)
        self._proc.readyReadStandardOutput.connect(self._lesen)
        self._proc.readyReadStandardError.connect(self._fehler)
        self._proc.finished.connect(self._ende)
        self._proc.start("ssh", ["-o", "BatchMode=yes", "-o", "ConnectTimeout=6", "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=3",
                                 "-T", "--", self.ziel, "sh", "-s"])
        self._proc.write(FERN_SKRIPT.encode())
        self._proc.closeWriteChannel()

    def _setze_status(self, t: str):
        if t != self.status:
            self.status = t
            self.status_geaendert.emit(t)

    def _lesen(self):
        self._puffer += bytes(self._proc.readAllStandardOutput())
        *zeilen, self._puffer = self._puffer.split(b"\n")
        for z in zeilen:
            z = z.decode("utf-8", "replace").strip()
            if z == "@@":
                self._block_fertig()
                self._block = []
            else:
                self._block.append(z)

    def _block_fertig(self):
        if not any(z.startswith("stat ") for z in self._block):
            if self._block:      # die Kopfzeilen (model, kerne) gehören zum ersten Block
                _, self._zustand = fern_auswerten(self._block, self._zustand, time.time())
            return
        w, self._zustand = fern_auswerten(self._block, self._zustand, time.time())
        self.cpu_verlauf.append(w["cpu"])
        self.netz_verlauf.append(w["netz"])
        self.io_verlauf.append(w["io"])
        w["verlauf"], w["netz_verlauf"], w["io_verlauf"] = list(self.cpu_verlauf), list(self.netz_verlauf), list(self.io_verlauf)
        self.letzte_sys = w
        self._setze_status("")
        self.system.emit(w)

    def _fehler(self):
        t = bytes(self._proc.readAllStandardError()).decode("utf-8", "replace").strip().splitlines()
        if t:
            self._setze_status("keine Verbindung: " + t[-1][:90])

    def _ende(self, *_):
        if not self.letzte_sys:
            self._setze_status(self.status if self.status.startswith("keine") else "keine Verbindung (SSH-Schlüssel nötig)")
        else:
            self._setze_status("Verbindung beendet")

    def beenden(self):
        if self._proc is not None:
            self._proc.blockSignals(True)
            self._proc.kill()
            self._proc.waitForFinished(2000)
