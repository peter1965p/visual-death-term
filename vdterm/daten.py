"""Daten für Dock und Palette: SSH-Hosts und Befehlsverlauf."""
import json
import os
import re
import shutil
import socket
import time
from pathlib import Path

KONFIG = Path(os.environ.get("VDTERM_KONFIG", str(Path.home() / ".config/visual-death/term")))
HOSTS_DATEI = KONFIG / "hosts.json"


def ssh_hosts(config: Path | None = None) -> list[dict]:
    """Host-Einträge aus ~/.ssh/config (ohne Platzhalter). {"name": …, "ziel": „ssh <name>“-Ziel, "adresse": …}"""
    config = config or Path.home() / ".ssh/config"
    aus, aktuell = [], None
    try:
        zeilen = config.read_text(errors="replace").splitlines()
    except OSError:
        return []
    for z in zeilen:
        z = z.split("#", 1)[0].strip()
        m = re.match(r"(?i)host\s+(.+)", z)
        if m:
            aktuell = []
            for name in m.group(1).split():
                if not any(c in name for c in "*?!"):
                    eintrag = {"name": name, "ziel": name, "adresse": ""}
                    aktuell.append(eintrag)
                    aus.append(eintrag)
            continue
        m = re.match(r"(?i)hostname\s+(\S+)", z)
        if m and aktuell:
            for eintrag in aktuell:
                eintrag["adresse"] = eintrag["adresse"] or m.group(1)
    return aus


def eigene_hosts() -> list[dict]:
    try:
        d = json.loads(HOSTS_DATEI.read_text())
        return [h for h in d if isinstance(h, dict) and h.get("name") and h.get("ziel")]
    except (OSError, ValueError):
        return []


def host_speichern(name: str, ziel: str) -> None:
    name, ziel = name.strip(), ziel.strip()
    if not name or not ziel or not ziel_gueltig(ziel):
        raise ValueError("Name und Ziel (user@host oder host) werden gebraucht.")
    liste = [h for h in eigene_hosts() if h["name"] != name] + [{"name": name, "ziel": ziel}]
    KONFIG.mkdir(parents=True, exist_ok=True)
    HOSTS_DATEI.write_text(json.dumps(liste, ensure_ascii=False, indent=1))


def host_entfernen(name: str) -> None:
    liste = [h for h in eigene_hosts() if h["name"] != name]
    KONFIG.mkdir(parents=True, exist_ok=True)
    HOSTS_DATEI.write_text(json.dumps(liste, ensure_ascii=False, indent=1))


def ziel_gueltig(ziel: str) -> bool:
    """Nur Zeichen, die in einem Host- oder user@host-Namen vorkommen – nie etwas, das ssh als Option oder die Shell als Befehl liest."""
    return bool(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.\-@:\[\]]{0,200}", ziel))


def aws_eintrag(config: Path | None = None, vorhanden: bool | None = None) -> dict | None:
    """Dock-Eintrag „aws“: lokaler Reiter, in dem die AWS-CLI mit Profil und Region bereitsteht (nur wenn aws installiert und eingerichtet ist).
    Gelesen wird nur ~/.aws/config (Profilnamen, Region) – nie die Zugangsdaten."""
    if vorhanden is None:
        vorhanden = shutil.which("aws") is not None
    config = config or Path.home() / ".aws/config"
    if not vorhanden:
        return None
    try:
        text = config.read_text(errors="replace")
    except OSError:
        return None
    profile: dict[str, str] = {}
    aktuell = None
    for z in text.splitlines():
        z = z.split("#", 1)[0].strip()
        m = re.fullmatch(r"\[(?:profile\s+)?([A-Za-z0-9_.\-]+)\]", z)
        if m:
            aktuell = m.group(1)
            profile.setdefault(aktuell, "")
        elif aktuell and (m := re.fullmatch(r"region\s*=\s*([a-z0-9\-]+)", z)):
            profile[aktuell] = m.group(1)
    if not profile:
        return None
    name = "claude-admin" if "claude-admin" in profile else next(iter(profile))
    umgebung = {"AWS_PROFILE": name, "AWS_PAGER": ""}
    if profile[name]:
        umgebung["AWS_DEFAULT_REGION"] = profile[name]
    return {"name": "aws", "ziel": "", "art": "aws", "umgebung": umgebung,
            "adresse": f"Profil {name}" + (f" · {profile[name]}" if profile[name] else "")}


def alle_hosts() -> list[dict]:
    gesehen, aus = set(), []
    for h in eigene_hosts() + ssh_hosts():
        if h["name"] not in gesehen and ziel_gueltig(h["ziel"]):
            gesehen.add(h["name"])
            aus.append(h)
    aws = aws_eintrag()
    if aws and aws["name"] not in gesehen:
        aus.append(aws)
    return aus


def rechnername() -> str:
    return socket.gethostname().split(".")[0]


def verlauf_dateien() -> list[Path]:
    dateien = []
    if os.environ.get("HISTFILE"):
        dateien.append(Path(os.environ["HISTFILE"]))
    dateien += [Path.home() / ".bash_history", Path.home() / ".zsh_history"]
    gesehen, aus = set(), []
    for d in dateien:
        if d not in gesehen and d.is_file():
            gesehen.add(d)
            aus.append(d)
    return aus


def _eintraege(datei: Path) -> list[dict]:
    try:
        zeilen = datei.read_text(errors="replace").splitlines()
    except OSError:
        return []
    aus, zeit = [], 0
    for z in zeilen:
        if re.fullmatch(r"#\d{9,11}", z):          # bash mit HISTTIMEFORMAT
            zeit = int(z[1:])
            continue
        m = re.match(r": (\d{9,11}):\d+;(.*)", z)   # zsh, erweitertes Format
        if m:
            z, zeit = m.group(2), int(m.group(1))
        if z.strip():
            aus.append({"befehl": z.rstrip(), "zeit": zeit})
        zeit = 0
    return aus


def verlauf(dateien: list[Path] | None = None, grenze: int = 3000) -> list[dict]:
    """Befehle, neueste zuerst, ohne Doppelte. {"befehl": …, "zeit": Epochensekunden oder 0}"""
    alle = []
    for d in dateien if dateien is not None else verlauf_dateien():
        alle += _eintraege(d)
    gesehen, aus = set(), []
    for e in reversed(alle):
        if e["befehl"] not in gesehen:
            gesehen.add(e["befehl"])
            aus.append(e)
            if len(aus) >= grenze:
                break
    return aus


def vor(zeit: float, jetzt: float | None = None) -> str:
    if not zeit:
        return ""
    d = int((jetzt or time.time()) - zeit)
    if d < 60:
        return "gerade eben"
    if d < 3600:
        return f"vor {d // 60} Min"
    if d < 86400:
        return f"vor {d // 3600} Std"
    return f"vor {d // 86400} Tg"
