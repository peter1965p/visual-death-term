"""Das Terminal selbst: echte Shell über ein pty, Bildschirm über pyte, Zeichnen von Hand.

Kann: 24-Bit-Farben, Verlauf (Scrollback), Auswahl mit der Maus, Kopieren/Einfügen (auch geklammert), Programmtasten, Fenstergröße,
Titel, Arbeitsordner und Vordergrundprogramm der Shell, Suche im sichtbaren Bereich und im Verlauf."""
import fcntl
import os
import pty
import re
import signal
import struct
import termios
from pathlib import Path

import pyte
from PyQt6.QtCore import QEvent, QPoint, QRect, Qt, QTimer, pyqtSignal, QSocketNotifier
from PyQt6.QtGui import QClipboard, QColor, QFont, QFontDatabase, QFontMetrics, QGuiApplication, QPainter, QPen
from PyQt6.QtWidgets import QApplication, QMenu, QScrollBar, QWidget

from . import farben

SCHRIFTEN = ["MesloLGS Nerd Font Mono", "MesloLGS NF", "MesloLGM Nerd Font Mono", "Hack Nerd Font Mono", "JetBrains Mono", "DejaVu Sans Mono", "Monospace"]
RAND = 10   # Innenabstand in Pixeln
LEISTE_B = 10   # Breite der Scrollleiste
LEISTE_STIL = (
    "QScrollBar:vertical { background: transparent; width: 10px; margin: 0; }"
    "QScrollBar::handle:vertical { background: #383b47; border-radius: 3px; min-height: 36px; margin: 0 2px; }"
    "QScrollBar::handle:vertical:hover, QScrollBar::handle:vertical:pressed { background: #f5a623; }"
    "QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }"
    "QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }")

TASTEN = {
    Qt.Key.Key_Home: (b"\x1b[H", b"\x1bOH"), Qt.Key.Key_End: (b"\x1b[F", b"\x1bOF"),
    Qt.Key.Key_Insert: (b"\x1b[2~", b"\x1b[2~"), Qt.Key.Key_Delete: (b"\x1b[3~", b"\x1b[3~"),
    Qt.Key.Key_PageUp: (b"\x1b[5~", b"\x1b[5~"), Qt.Key.Key_PageDown: (b"\x1b[6~", b"\x1b[6~"),
    Qt.Key.Key_Backspace: (b"\x7f", b"\x7f"), Qt.Key.Key_Tab: (b"\t", b"\t"), Qt.Key.Key_Backtab: (b"\x1b[Z", b"\x1b[Z"),
    Qt.Key.Key_Return: (b"\r", b"\r"), Qt.Key.Key_Enter: (b"\r", b"\r"), Qt.Key.Key_Escape: (b"\x1b", b"\x1b"),
}
PFEILE = {Qt.Key.Key_Up: "A", Qt.Key.Key_Down: "B", Qt.Key.Key_Right: "C", Qt.Key.Key_Left: "D"}
FTASTEN = {Qt.Key.Key_F1: b"\x1bOP", Qt.Key.Key_F2: b"\x1bOQ", Qt.Key.Key_F3: b"\x1bOR", Qt.Key.Key_F4: b"\x1bOS",
           Qt.Key.Key_F5: b"\x1b[15~", Qt.Key.Key_F6: b"\x1b[17~", Qt.Key.Key_F7: b"\x1b[18~", Qt.Key.Key_F8: b"\x1b[19~",
           Qt.Key.Key_F9: b"\x1b[20~", Qt.Key.Key_F10: b"\x1b[21~", Qt.Key.Key_F11: b"\x1b[23~", Qt.Key.Key_F12: b"\x1b[24~"}


class Bildschirm(pyte.HistoryScreen):
    """pyte-Bildschirm, der zusätzlich Titel, Anwendungs-Pfeiltasten (DECCKM) und geklammertes Einfügen (2004) mitschreibt."""

    def __init__(self, spalten, zeilen, verlauf=10000):
        super().__init__(spalten, zeilen, history=verlauf, ratio=0.5)
        self.titel = ""
        self.anwendungs_pfeile = False
        self.geklammert = False
        self.glocke = False
        self.maus = set()          # eingeschaltete Maus-Meldungen (1000, 1002, 1003)
        self.maus_sgr = False      # 1006: erweiterte Koordinaten
        self.fokus_meldung = False  # 1004
        self.alt = False           # Alternativbildschirm (1049/1047/47)
        self._alt_sicherung = None

    def resize(self, lines=None, columns=None):
        """Wie übliche Terminals: zuerst fallen leere Zeilen unter dem Cursor weg, erst dann wandert oben etwas in den Verlauf.
        pyte schneidet immer oben ab – beim Kurz-kleiner-Werden (Bildschirm wacht auf) verschwand so der Prompt."""
        lines, columns = lines or self.lines, columns or self.columns
        if (lines, columns) == (self.lines, self.columns):
            return
        while self.history.position < self.history.size:      # erst ans Ende blättern
            self.next_page()
        if lines != self.lines:
            self._zeilen_anpassen(self.buffer, self.cursor, lines, verlauf=not self.alt)
            if self.alt:                                      # der verdeckte Hauptschirm zieht mit
                puffer, cursor, _ = self._alt_sicherung
                self._zeilen_anpassen(puffer, cursor, lines, verlauf=True)
                self._alt_sicherung = (puffer, cursor, None)
            self.lines = lines
        super().resize(lines, columns)                        # nur noch die Spalten
        self.set_margins()
        self.dirty = set(range(lines))

    def _zeilen_anpassen(self, puffer, cursor, neu: int, verlauf: bool):
        alt = self.lines
        if neu < alt:
            weg = max(0, cursor.y - (neu - 1))
            if verlauf:
                self.history.top.extend(puffer[y] for y in range(weg))
            zeilen = [puffer[y + weg] for y in range(neu)]
        else:
            weg = -min(neu - alt, len(self.history.top)) if verlauf else 0
            geholt = [self.history.top.pop() for _ in range(-weg)][::-1]
            zeilen = geholt + [puffer[y] for y in range(alt)]
        puffer.clear()
        puffer.update(enumerate(zeilen))
        cursor.y = max(0, min(neu - 1, cursor.y - weg))

    def _alt_ein(self):
        if self.alt:
            return
        import copy
        self._alt_sicherung = (copy.deepcopy(self.buffer), copy.copy(self.cursor), self.margins)
        self.alt = True
        self.erase_in_display(2)
        self.cursor_position()

    def _alt_aus(self):
        if not self.alt:
            return
        buf, cur, rand = self._alt_sicherung
        self.alt = False
        self.buffer.clear()
        self.buffer.update(buf)
        self.cursor.x, self.cursor.y = cur.x, cur.y
        self.cursor.attrs = cur.attrs
        self.margins = rand
        self._alt_sicherung = None
        self.ensure_vbounds()
        self.dirty = set(range(self.lines))

    def index(self):
        if self.alt:                      # im Alternativbildschirm gibt es keinen Verlauf
            return pyte.Screen.index(self)
        super().index()

    def reverse_index(self):
        if self.alt:
            return pyte.Screen.reverse_index(self)
        super().reverse_index()

    def set_title(self, param):
        self.titel = param

    def blaettern(self, n: int):
        """Um n Zeilen im Verlauf blättern (n > 0 nach oben, n < 0 nach unten); nutzt pyte, nur mit genauer Schrittweite."""
        if n == 0:
            return
        alt = self.history.ratio
        self.history = self.history._replace(ratio=(abs(n) - 0.5) / self.lines)
        try:
            (self.prev_page if n > 0 else self.next_page)()
        finally:
            self.history = self.history._replace(ratio=alt)

    def verlauf_zeilen(self) -> tuple[int, int]:
        """(Zeilen oberhalb des Bildes, Zeilen unterhalb des Bildes) im Verlauf."""
        return len(self.history.top), len(self.history.bottom)

    def bell(self, *args):
        self.glocke = True

    def set_mode(self, *modi, **kw):
        if kw.get("private"):
            if 1 in modi:
                self.anwendungs_pfeile = True
            if 2004 in modi:
                self.geklammert = True
            for m in (1000, 1002, 1003):
                if m in modi:
                    self.maus.add(m)
            if 1006 in modi:
                self.maus_sgr = True
            if 1004 in modi:
                self.fokus_meldung = True
            if any(m in modi for m in (47, 1047, 1049)):
                super().set_mode(*[m for m in modi if m not in (47, 1047, 1049)], **kw)
                return self._alt_ein()
        super().set_mode(*modi, **kw)

    def reset_mode(self, *modi, **kw):
        if kw.get("private"):
            if 1 in modi:
                self.anwendungs_pfeile = False
            if 2004 in modi:
                self.geklammert = False
            for m in (1000, 1002, 1003):
                if m in modi:
                    self.maus.discard(m)
            if 1006 in modi:
                self.maus_sgr = False
            if 1004 in modi:
                self.fokus_meldung = False
            if any(m in modi for m in (47, 1047, 1049)):
                super().reset_mode(*[m for m in modi if m not in (47, 1047, 1049)], **kw)
                return self._alt_aus()
        super().reset_mode(*modi, **kw)


def standard_shell() -> str:
    """Immer bash (kein fish, egal was $SHELL sagt); eine andere Shell nur ausdrücklich über VDTERM_SHELL."""
    wunsch = os.environ.get("VDTERM_SHELL", "")
    if wunsch and os.access(wunsch, os.X_OK):
        return wunsch
    for kandidat in ("/bin/bash", "/usr/bin/bash"):
        if os.access(kandidat, os.X_OK):
            return kandidat
    return os.environ.get("SHELL", "/bin/sh")


def schrift_waehlen(groesse: int = 12) -> QFont:
    vorhanden = set(QFontDatabase.families())
    name = next((s for s in SCHRIFTEN if s in vorhanden), "Monospace")
    f = QFont(name)
    f.setStyleHint(QFont.StyleHint.Monospace)
    f.setPixelSize(groesse + 3)
    f.setKerning(False)
    return f


# Folgen mit < > = (erweiterte Tasten, Versionsfragen) versteht pyte nicht: es läse „>4;2m“ als Unterstreichen.
_PRIVAT = re.compile(rb"\x1b\[(?:([<>=])([0-9;:]*)([ -/]*[@-~])|\?u|0?c)")
_ANGEFANGEN = re.compile(rb"\x1b(?:\[[<>=?]?[0-9;:]*[ -/]*)?$")


class TastenProtokoll:
    """Der Teil des Kitty-Tastaturprotokolls, den Claude Code & Co. brauchen: auf Fragen antworten und merken, ob es eingeschaltet ist."""

    def __init__(self):
        self.stapel: list[int] = []
        self._rest = b""

    @property
    def an(self) -> bool:
        return bool(self.stapel and self.stapel[-1])

    def filtern(self, daten: bytes) -> tuple[bytes, bytes]:
        """Ausgabe des Programms → (was der Bildschirm bekommt, was an das Programm zurückgeht)."""
        daten, self._rest = self._rest + daten, b""
        halb = _ANGEFANGEN.search(daten[-32:])
        if halb:                                      # Folge ist über zwei Lesevorgänge verteilt
            schnitt = len(daten) - len(halb.group(0))
            daten, self._rest = daten[:schnitt], daten[schnitt:]
        antwort = []

        def eine(m):
            art, werte, ende = m.group(1), m.group(2), m.group(3)
            if art is None:
                if m.group(0).endswith(b"u"):
                    antwort.append(b"\x1b[?%du" % (self.stapel[-1] if self.stapel else 0))
                else:
                    antwort.append(b"\x1b[?62;22c")
                return b""
            if ende == b"u":
                zahl = int(werte.split(b";")[0] or 0)
                if art == b">":
                    self.stapel = (self.stapel + [zahl])[-16:]
                elif art == b"<":
                    del self.stapel[max(0, len(self.stapel) - (zahl or 1)):]
                else:
                    self.stapel[-1:] = [zahl]
            return b""

        return _PRIVAT.sub(eine, daten), b"".join(antwort)


def enter_mit_zusatz(taste: int, mods) -> bytes | None:
    """Strg/Umschalt + Enter als eigene Taste (CSI u) – nur für Programme, die das angefordert haben."""
    if taste not in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
        return None
    strg = bool(mods & Qt.KeyboardModifier.ControlModifier)
    umschalt = bool(mods & Qt.KeyboardModifier.ShiftModifier)
    if not (strg or umschalt):
        return None
    return b"\x1b[13;%du" % (1 + (1 if umschalt else 0) + (4 if strg else 0))


def taste_zu_bytes(taste: int, mods, text: str, pfeile_anwendung: bool) -> bytes | None:
    """Tastendruck → Bytes für die Shell; None = nicht unsere Sache."""
    strg = bool(mods & Qt.KeyboardModifier.ControlModifier)
    alt = bool(mods & Qt.KeyboardModifier.AltModifier)
    umschalt = bool(mods & Qt.KeyboardModifier.ShiftModifier)
    if taste in PFEILE:
        ziel = PFEILE[taste]
        if strg or alt or umschalt:
            z = 1 + (1 if umschalt else 0) + (2 if alt else 0) + (4 if strg else 0)
            return f"\x1b[1;{z}{ziel}".encode()
        return (b"\x1bO" if pfeile_anwendung else b"\x1b[") + ziel.encode()
    if taste in FTASTEN:
        return FTASTEN[taste]
    if taste in TASTEN:
        b = TASTEN[taste][1 if pfeile_anwendung and taste in (Qt.Key.Key_Home, Qt.Key.Key_End) else 0]
        return (b"\x1b" + b) if alt and taste != Qt.Key.Key_Escape else b
    if strg and Qt.Key.Key_A <= taste <= Qt.Key.Key_Z and not umschalt:
        return bytes([taste - Qt.Key.Key_A + 1])
    if strg and taste == Qt.Key.Key_Space:
        return b"\x00"
    if strg and taste in (Qt.Key.Key_BracketLeft,):
        return b"\x1b"
    if strg and taste == Qt.Key.Key_Backslash:
        return b"\x1c"
    if strg and taste == Qt.Key.Key_BracketRight:
        return b"\x1d"
    if text and not (strg and umschalt):
        b = text.encode("utf-8", "ignore")
        return (b"\x1b" + b) if alt else b
    return None


class Terminal(QWidget):
    titel_geaendert = pyqtSignal(str)
    beendet = pyqtSignal(int)
    glocke = pyqtSignal()
    aktiv_geworden = pyqtSignal()
    kontextmenue = pyqtSignal(object)   # QMenu, in das das Hauptfenster seine Einträge setzen kann
    palette_gewuenscht = pyqtSignal()   # Strg K im Leerlauf der Shell

    def __init__(self, befehl: list[str] | None = None, ordner: str | None = None, eltern=None, verlauf: int = 10000, umgebung: dict | None = None):
        super().__init__(eltern)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setCursor(Qt.CursorShape.IBeamCursor)
        self.setMinimumSize(160, 60)
        self.groesse = 12
        self._schrift_setzen()
        self.hintergrund = QColor(farben.KACHEL)
        self.vordergrund = QColor(farben.TEXT)
        self.screen = Bildschirm(80, 24, verlauf)
        self.stream = pyte.ByteStream(self.screen)
        self.protokoll = TastenProtokoll()
        self.fd: int | None = None
        self.pid: int | None = None
        self.lebt = False
        self.exitcode = 0
        self._melder: QSocketNotifier | None = None
        self.auswahl: tuple[tuple[int, int], tuple[int, int]] | None = None
        self._anker: tuple[int, int] | None = None
        self.treffer: list[tuple[int, int, int]] = []   # (Zeile, Spalte, Länge) im sichtbaren Bereich
        self.suchtext = ""
        self._blinken = True
        self._zeichnen_geplant = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._neu_zeichnen)
        self._blink = QTimer(self)
        self._blink.timeout.connect(self._cursor_blinken)
        self._blink.start(560)
        self._titel_alt = ""
        self._start = (befehl, ordner, umgebung)
        self.leiste = QScrollBar(Qt.Orientation.Vertical, self)
        self.leiste.setStyleSheet(LEISTE_STIL)
        self.leiste.setCursor(Qt.CursorShape.ArrowCursor)
        self.leiste.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.leiste.valueChanged.connect(self._leiste_bewegt)
        self.leiste.hide()
        self._leiste_sperre = False
        self.starten(befehl, ordner, umgebung)

    # --- Schrift, Größe ---
    def _schrift_setzen(self):
        self.schrift = schrift_waehlen(self.groesse)
        self.fett = QFont(self.schrift)
        self.fett.setBold(True)
        m = QFontMetrics(self.schrift)
        self.zelle_b = max(1, m.horizontalAdvance("M"))
        self.zelle_h = max(1, m.height() + 2)
        self.oberlinie = m.ascent() + 1

    def zoom(self, delta: int):
        self.groesse = max(8, min(32, self.groesse + delta))
        self._schrift_setzen()
        self._angleichen(erzwingen=True)
        self.update()

    def _angleichen(self, erzwingen=False):
        spalten = max(10, (self.width() - 2 * RAND - LEISTE_B) // self.zelle_b)
        zeilen = max(3, (self.height() - 2 * RAND) // self.zelle_h)
        if erzwingen or (zeilen, spalten) != (self.screen.lines, self.screen.columns):
            self.screen.resize(zeilen, spalten)
            self._pty_groesse(zeilen, spalten)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.leiste.setGeometry(self.width() - LEISTE_B - 2, 4, LEISTE_B, max(10, self.height() - 8))
        self._angleichen()
        self._leiste_nachfuehren()

    # --- Scrollleiste ---
    def _leiste_nachfuehren(self):
        oben, unten = self.screen.verlauf_zeilen()
        self._leiste_sperre = True
        try:
            self.leiste.setRange(0, oben + unten)
            self.leiste.setPageStep(self.screen.lines)
            self.leiste.setSingleStep(1)
            self.leiste.setValue(oben)
        finally:
            self._leiste_sperre = False
        sichtbar = oben + unten > 0 and not self.screen.alt
        if sichtbar != self.leiste.isVisible():
            self.leiste.setVisible(sichtbar)
            self.leiste.raise_()

    def _leiste_bewegt(self, wert: int):
        if self._leiste_sperre:
            return
        oben, _ = self.screen.verlauf_zeilen()
        if wert != oben:
            self.screen.blaettern(oben - wert)
            self._leiste_nachfuehren()
            self.update()

    def blaettern(self, zeilen: int):
        self.screen.blaettern(zeilen)
        self._leiste_nachfuehren()
        self.update()

    # --- Prozess ---
    def starten(self, befehl=None, ordner=None, umgebung=None):
        if self.lebt:
            return
        self.protokoll = TastenProtokoll()
        pid, fd = pty.fork()
        if pid == 0:
            try:
                os.chdir(ordner or os.path.expanduser("~"))
            except OSError:
                pass
            os.environ.update({"TERM": "xterm-256color", "COLORTERM": "truecolor", "VDTERM": "1", "SHELL": standard_shell(), **(umgebung or {})})
            os.environ.pop("QT_QPA_PLATFORM", None)
            # bash schreibt den Verlauf sofort mit, damit die Befehlspalette auch Befehle der laufenden Sitzung kennt
            os.environ.setdefault("HISTTIMEFORMAT", "%d.%m. %H:%M  ")     # damit der Verlauf Zeiten kennt („vor 2 Min“)
            os.environ["PROMPT_COMMAND"] = "history -a" + (";" + os.environ["PROMPT_COMMAND"] if os.environ.get("PROMPT_COMMAND") else "")
            cmd = befehl or [standard_shell()]
            try:
                os.execvp(cmd[0], cmd)
            except OSError:
                os.execvp("/bin/sh", ["/bin/sh"])
            os._exit(1)
        self.pid, self.fd, self.lebt = pid, fd, True
        fcntl.fcntl(fd, fcntl.F_SETFL, os.O_NONBLOCK)
        self._melder = QSocketNotifier(fd, QSocketNotifier.Type.Read, self)
        self._melder.activated.connect(self._lesen)
        self._angleichen(erzwingen=True)

    def _lesen(self):
        if not self.lebt or self.fd is None:
            return
        try:
            daten = os.read(self.fd, 262144)
        except BlockingIOError:
            return
        except OSError:
            daten = b""
        if not daten:
            return self._ende()
        daten, antwort = self.protokoll.filtern(daten)
        if antwort:
            self.schreiben(antwort)
        self.stream.feed(daten)
        if self.screen.glocke:
            self.screen.glocke = False
            self.glocke.emit()
        if self.screen.titel != self._titel_alt:
            self._titel_alt = self.screen.titel
            self.titel_geaendert.emit(self._titel_alt)
        self._zeichnen_planen()

    def _ende(self):
        code = 0
        if self.pid:
            try:
                _, status = os.waitpid(self.pid, 0)
                code = os.waitstatus_to_exitcode(status)
            except (ChildProcessError, OSError):
                pass
        self.exitcode = code
        self._abbauen()
        self.stream.feed(f"\r\n\x1b[38;2;139;144;160m[Sitzung beendet, Code {code}]\x1b[0m\r\n".encode())
        self._zeichnen_planen()
        self.beendet.emit(code)

    def _abbauen(self):
        self.lebt = False
        if self._melder is not None:
            self._melder.setEnabled(False)
            self._melder = None
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None

    def beenden(self):
        """Fenster schließt: Shell und ihre Kinder sauber beenden."""
        if self.lebt and self.pid:
            try:
                os.killpg(os.getpgid(self.pid), signal.SIGHUP)
                os.waitpid(self.pid, os.WNOHANG)
            except (ProcessLookupError, PermissionError, ChildProcessError, OSError):
                pass
        self._abbauen()

    def _pty_groesse(self, zeilen, spalten):
        if self.fd is None:
            return
        try:
            fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", zeilen, spalten, 0, 0))
            if self.pid:
                os.kill(self.pid, signal.SIGWINCH)
        except OSError:
            pass

    def schreiben(self, daten: bytes | str):
        if self.lebt and self.fd is not None:
            if isinstance(daten, str):
                daten = daten.encode("utf-8", "ignore")
            try:
                os.write(self.fd, daten)
            except OSError:
                pass

    # --- Infos über die Shell ---
    def ordner(self) -> str:
        try:
            return os.readlink(f"/proc/{self.pid}/cwd") if self.pid else ""
        except OSError:
            return ""

    def vordergrund_programm(self) -> str:
        """Name des Programms im Vordergrund (leer, wenn nur die Shell da ist)."""
        if not self.lebt or self.fd is None or not self.pid:
            return ""
        try:
            pgrp = os.tcgetpgrp(self.fd)
            if pgrp == self.pid:
                return ""
            return Path(f"/proc/{pgrp}/comm").read_text().strip()
        except (OSError, ValueError):
            return ""

    # --- Einfügen, Kopieren ---
    def einfuegen(self, text: str):
        if not text:
            return
        if self.screen.geklammert:
            self.schreiben(b"\x1b[200~" + text.replace("\x1b", "").encode("utf-8", "ignore") + b"\x1b[201~")
        else:
            self.schreiben(text.replace("\r\n", "\n").replace("\n", "\r"))
        self.zum_ende()

    def aus_zwischenablage(self, auswahl=False):
        k = QGuiApplication.clipboard()
        self.einfuegen(k.text(QClipboard.Mode.Selection if auswahl else QClipboard.Mode.Clipboard))

    def ausgewaehlter_text(self) -> str:
        if not self.auswahl:
            return ""
        (z0, s0), (z1, s1) = self.auswahl
        zeilen = []
        for z in range(z0, z1 + 1):
            zeile = self.screen.display[z] if 0 <= z < self.screen.lines else ""
            a = s0 if z == z0 else 0
            b = s1 + 1 if z == z1 else len(zeile)
            zeilen.append(zeile[a:b].rstrip() if z != z1 else zeile[a:b].rstrip())
        return "\n".join(zeilen)

    def kopieren(self):
        t = self.ausgewaehlter_text()
        if t:
            QGuiApplication.clipboard().setText(t)

    def alles_auswaehlen(self):
        self.auswahl = ((0, 0), (self.screen.lines - 1, self.screen.columns - 1))
        self._auswahl_in_primaere()
        self.update()

    def _auswahl_in_primaere(self):
        t = self.ausgewaehlter_text()
        if t:
            QGuiApplication.clipboard().setText(t, QClipboard.Mode.Selection)

    # --- Verlauf ---
    def zum_ende(self):
        h = self.screen.history
        guard = 0
        while h.position < h.size and guard < 500:
            self.screen.next_page()
            guard += 1
        self._leiste_nachfuehren()
        self.update()

    def wheelEvent(self, e):
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            return self.zoom(1 if e.angleDelta().y() > 0 else -1)
        self._rad = getattr(self, "_rad", 0) + e.angleDelta().y()
        schritte = int(self._rad / 120 * 3) if abs(self._rad) >= 40 else 0   # 3 Zeilen je Rastung, feine Räder sammeln
        if schritte:
            self._rad = 0
            umschalt = bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            if self.lebt and self.screen.maus and not umschalt:
                self._rad_an_programm(schritte, e.position().toPoint())
            elif self.lebt and self.screen.alt and not umschalt:
                taste = b"\x1bOA" if self.screen.anwendungs_pfeile else b"\x1b[A"
                if schritte < 0:
                    taste = taste.replace(b"A", b"B")
                self.schreiben(taste * abs(schritte))     # less, vim …: Rad = Pfeiltasten, wie in xterm/Konsole
            elif not self.screen.alt:
                self.blaettern(schritte)
        e.accept()

    def _rad_an_programm(self, schritte: int, pos: QPoint):
        """Mausrad als Maus-Meldung an das Programm (Claude Code, tmux, mc …); SGR (1006) oder altes X10-Format."""
        zeile, spalte = self._zelle(pos)
        knopf = 64 if schritte > 0 else 65
        for _ in range(abs(schritte)):
            if self.screen.maus_sgr:
                self.schreiben(f"\x1b[<{knopf};{spalte + 1};{zeile + 1}M".encode())
            else:
                self.schreiben(b"\x1b[M" + bytes([32 + knopf, min(255, 32 + spalte + 1), min(255, 32 + zeile + 1)]))

    # --- Tastatur ---
    def event(self, e):
        if e.type() == QEvent.Type.ShortcutOverride:
            m, k = e.modifiers(), e.key()
            # Strg+Umschalt-Kombinationen und Alt+Ziffern gehören dem Fenster (Reiter, Kacheln, Palette), alles andere der Shell
            if (m & Qt.KeyboardModifier.ControlModifier and m & Qt.KeyboardModifier.ShiftModifier) or k == Qt.Key.Key_F11:
                return super().event(e)
            e.accept()
            return True
        if e.type() == QEvent.Type.FocusIn:
            self.aktiv_geworden.emit()
            if self.lebt and self.screen.fokus_meldung:
                self.schreiben(b"\x1b[I")
        elif e.type() == QEvent.Type.FocusOut and self.lebt and self.screen.fokus_meldung:
            self.schreiben(b"\x1b[O")
        return super().event(e)

    def keyPressEvent(self, e):
        if not self.lebt:
            if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.starten(*self._start)
            return
        m, k = e.modifiers(), e.key()
        if self.protokoll.an and (self.vordergrund_programm() or self._start[0]):
            b = enter_mit_zusatz(k, m)
            if b is not None:
                self.auswahl = None
                self.zum_ende()
                return self.schreiben(b)
        cs = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
        if m & cs == cs:
            if k == Qt.Key.Key_C:
                return self.kopieren()
            if k == Qt.Key.Key_V:
                return self.aus_zwischenablage()
            if k == Qt.Key.Key_A:
                return self.alles_auswaehlen()
            return
        if m & Qt.KeyboardModifier.ShiftModifier and k == Qt.Key.Key_Insert:
            return self.aus_zwischenablage(auswahl=True)
        if m & Qt.KeyboardModifier.ControlModifier and k in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            return self.zoom(1)
        if m & Qt.KeyboardModifier.ControlModifier and k == Qt.Key.Key_Minus:
            return self.zoom(-1)
        if m & Qt.KeyboardModifier.ControlModifier and k == Qt.Key.Key_0:
            self.groesse = 12
            return self.zoom(0)
        if m & Qt.KeyboardModifier.ShiftModifier and k in (Qt.Key.Key_PageUp, Qt.Key.Key_PageDown):
            return self.blaettern((self.screen.lines - 1) * (1 if k == Qt.Key.Key_PageUp else -1))
        if m & Qt.KeyboardModifier.ShiftModifier and k == Qt.Key.Key_End:
            return self.zum_ende()
        if m & Qt.KeyboardModifier.ShiftModifier and k == Qt.Key.Key_Home:
            return self.blaettern(10 ** 6)
        if k == Qt.Key.Key_K and m == Qt.KeyboardModifier.ControlModifier and not self.vordergrund_programm():
            return self.palette_gewuenscht.emit()      # Strg K öffnet die Palette, solange nur die Shell dran ist (in vim, claude … bleibt es beim Programm)
        b = taste_zu_bytes(k, m, e.text(), self.screen.anwendungs_pfeile)
        if b is not None:
            self.auswahl = None
            self.zum_ende()
            self.schreiben(b)

    # --- Maus: Auswahl, Einfügen, Menü ---
    def _zelle(self, p: QPoint) -> tuple[int, int]:
        z = min(max(0, (p.y() - RAND) // self.zelle_h), self.screen.lines - 1)
        s = min(max(0, (p.x() - RAND) // self.zelle_b), self.screen.columns - 1)
        return z, s

    def mousePressEvent(self, e):
        self.setFocus()
        if e.button() == Qt.MouseButton.LeftButton:
            self._anker = self._zelle(e.position().toPoint())
            self.auswahl = None
            self.update()
        elif e.button() == Qt.MouseButton.MiddleButton:
            self.aus_zwischenablage(auswahl=True)

    def mouseMoveEvent(self, e):
        if self._anker and e.buttons() & Qt.MouseButton.LeftButton:
            a, b = self._anker, self._zelle(e.position().toPoint())
            if b != a:
                self.auswahl = (min(a, b), max(a, b))
                self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._anker = None
            if self.auswahl:
                self._auswahl_in_primaere()

    def mouseDoubleClickEvent(self, e):
        z, s = self._zelle(e.position().toPoint())
        zeile = self.screen.display[z]
        a = b = s
        trenner = " \t\"'()[]{}<>|;,"
        while a > 0 and zeile[a - 1] not in trenner:
            a -= 1
        while b < len(zeile) - 1 and zeile[b + 1] not in trenner:
            b += 1
        self.auswahl = ((z, a), (z, b))
        self._auswahl_in_primaere()
        self.update()

    def contextMenuEvent(self, e):
        menue = QMenu(self)
        a = menue.addAction("Kopieren")
        a.setEnabled(bool(self.auswahl))
        a.triggered.connect(self.kopieren)
        menue.addAction("Einfügen").triggered.connect(lambda: self.aus_zwischenablage())
        menue.addAction("Alles auswählen").triggered.connect(self.alles_auswaehlen)
        menue.addSeparator()
        self.kontextmenue.emit(menue)
        menue.exec(e.globalPos())

    # --- Suche ---
    def suchen(self, text: str):
        """Markiert alle Treffer im sichtbaren Bereich; True, wenn es welche gibt."""
        self.suchtext = text
        self.treffer = []
        if text:
            klein = text.lower()
            for z, zeile in enumerate(self.screen.display):
                i = zeile.lower().find(klein)
                while i >= 0:
                    self.treffer.append((z, i, len(text)))
                    i = zeile.lower().find(klein, i + 1)
        self.update()
        return bool(self.treffer)

    def weitersuchen(self, text: str, seiten: int = 400) -> bool:
        """Findet den nächsten älteren Treffer: blättert im Verlauf nach oben, bis der Text im Bild steht."""
        if self.suchen(text):
            return True
        for _ in range(seiten):
            if self.screen.history.position <= 0:
                break
            self.screen.prev_page()
            if self.suchen(text):
                return True
        return False

    # --- Zeichnen ---
    def _cursor_blinken(self):
        self._blinken = not self._blinken
        if self.hasFocus() and not self.screen.cursor.hidden:
            self.update(self._cursor_rect().adjusted(-2, -2, 2, 2))

    def _zeichnen_planen(self):
        if not self._timer.isActive():
            self._timer.start(12)

    def _neu_zeichnen(self):
        self._leiste_nachfuehren()
        self.update()

    def _cursor_rect(self) -> QRect:
        c = self.screen.cursor
        return QRect(RAND + c.x * self.zelle_b, RAND + c.y * self.zelle_h, self.zelle_b, self.zelle_h)

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), self.hintergrund)
        p.setFont(self.schrift)
        cw, ch = self.zelle_b, self.zelle_h
        puffer = self.screen.buffer
        spalten = self.screen.columns
        auswahl = self.auswahl
        for z in range(self.screen.lines):
            zeile = puffer.get(z)
            if not zeile:
                continue
            y = RAND + z * ch
            for s, zeichen in zeile.items():
                if s >= spalten:
                    continue
                x = RAND + s * cw
                fg = farben.terminalfarbe(zeichen.fg, zeichen.bold, self.vordergrund)
                bg = farben.terminalfarbe(zeichen.bg, False, self.hintergrund)
                if zeichen.reverse:
                    fg, bg = bg, fg
                if auswahl and auswahl[0] <= (z, s) <= auswahl[1]:
                    bg = QColor(farben.BLAU)
                    bg.setAlpha(150)
                    p.fillRect(x, y, cw, ch, bg)
                elif bg != self.hintergrund:
                    p.fillRect(x, y, cw, ch, bg)
                d = zeichen.data
                if d and d != " ":
                    p.setFont(self.fett if zeichen.bold else self.schrift)
                    p.setPen(fg)
                    p.drawText(x, y + self.oberlinie, d)
                    if zeichen.underscore:
                        p.drawLine(x, y + ch - 2, x + cw, y + ch - 2)
        for z, s, n in self.treffer:
            r = QRect(RAND + s * cw, RAND + z * ch, n * cw, ch)
            farbe = QColor(farben.ORANGE)
            farbe.setAlpha(110)
            p.fillRect(r, farbe)
            p.setPen(QPen(QColor(farben.ORANGE), 1))
            p.drawRect(r.adjusted(0, 0, -1, -1))
        if not self.screen.cursor.hidden and self.screen.history.position >= self.screen.history.size:
            r = self._cursor_rect()
            orange = QColor(farben.ORANGE)
            if self.hasFocus() and self._blinken:
                p.fillRect(r, orange)
                zeichen = self.screen.buffer[self.screen.cursor.y].get(self.screen.cursor.x) if self.screen.cursor.y in self.screen.buffer else None
                if zeichen and zeichen.data.strip():
                    p.setFont(self.schrift)
                    p.setPen(QColor(farben.BG))
                    p.drawText(r.x(), r.y() + self.oberlinie, zeichen.data)
            elif not self.hasFocus():
                p.setPen(QPen(orange, 1))
                p.drawRect(r.adjusted(0, 0, -1, -1))
        if self.screen.history.position < self.screen.history.size:   # im Verlauf: kleiner Hinweis
            p.setFont(self.schrift)
            p.setPen(QColor(farben.GEDAEMPFT))
            hinweis = "▲ Verlauf – Eingabe springt nach unten"
            p.drawText(self.width() - p.fontMetrics().horizontalAdvance(hinweis) - 14 - LEISTE_B, 20, hinweis)
        p.end()
