"""Hauptfenster: Kopfleiste, Reiter, Kacheln, Dock, Palette."""
import os
import re
import shlex
from pathlib import Path

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, QUrl
from PyQt6.QtGui import QAction, QColor, QCursor, QDesktopServices, QGuiApplication, QKeySequence, QLinearGradient, QPainter, QPen, QShortcut
from PyQt6.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMenu, QMessageBox,
                             QPushButton, QScrollArea, QSplitter, QStackedWidget, QTabBar, QToolButton, QToolTip, QVBoxLayout, QWidget)

from . import VERSION, daten
from . import farben as f
from . import messwerte, update_ui
from .design import STIL, FensterKnopf, haende, logo_bild, logo_zeichnen, symbol
from .emulator import Terminal, standard_shell
from .kacheln import Kachel, Monitor
from .palette import Palette

RAND_FENSTER = 4
LAYOUTS = {"1": "S", "2": ("h", "S", "M"), "3": ("h", "S", ("v", "S", "M"))}
LAYOUT_NAMEN = {"1": "1 Kachel", "2": "2 Kacheln (Shell + Monitor)", "3": "3 Kacheln (2 Shells + Monitor)"}


def kurzer_pfad(p: str) -> str:
    h = str(Path.home())
    if p == h:
        return "~"
    return "~" + p[len(h):] if p.startswith(h + "/") else p


def laeuft_claude(t: Terminal) -> bool:
    name = t.vordergrund_programm()
    if not name and t.lebt and t.pid:      # ohne Shell davor ist Claude selbst das Programm der Kachel
        try:
            name = Path(f"/proc/{t.pid}/comm").read_text().strip()
        except OSError:
            pass
    return name == "claude"


def eingabe_offen(zeilen: list[str]) -> bool:
    """True, wenn das Eingabefeld von Claude Code zu sehen ist: Trennlinie, darunter „❯“ (keine nummerierte Auswahl)."""
    for oben, unten in zip(zeilen, zeilen[1:]):
        if oben.startswith("───") and unten.startswith(("❯", ">")) and not re.match(r"[❯>]\s*\d+\.", unten):
            return True
    return False


class Seite(QWidget):
    """Der Inhalt eines Reiters: ein Baum aus Teilern und Kacheln."""

    def __init__(self, fenster):
        super().__init__()
        self.fenster = fenster
        self.aktive: Kachel | None = None
        self.letzte_shell: Kachel | None = None   # zuletzt aktives Terminal (ein Klick in den Monitor ändert das nicht)
        self.wurzel: QSplitter | None = None
        self.z = QVBoxLayout(self)
        self.z.setContentsMargins(0, 0, 0, 0)

    def aufbauen(self, spec):
        w = self._bauen(spec)
        if isinstance(w, Kachel):
            s = QSplitter(Qt.Orientation.Horizontal)
            s.setHandleWidth(10)
            s.addWidget(w)
            w = s
        self.wurzel = w
        self.z.addWidget(w)
        kl = self.kacheln()
        if kl:
            self.aktiv_setzen(kl[0])

    def _bauen(self, spec):
        if isinstance(spec, str):
            return self._anbinden(self.fenster.neue_kachel(spec))
        richtung, a, b = spec
        s = QSplitter(Qt.Orientation.Horizontal if richtung == "h" else Qt.Orientation.Vertical)
        s.setHandleWidth(10)
        s.addWidget(self._bauen(a))
        s.addWidget(self._bauen(b))
        s.setSizes([600, 400])
        return s

    def _anbinden(self, k: Kachel) -> Kachel:
        k.aktiviert.connect(self.aktiv_setzen)
        k.schliessen.connect(self.fenster.kachel_schliessen)
        k.teilen.connect(self.fenster.kachel_teilen)
        t = k.terminal()
        if t:
            t.beendet.connect(lambda code, k=k: self.fenster.shell_beendet(k, code))
        return k

    def kacheln(self) -> list[Kachel]:
        aus = []

        def lauf(w):
            if isinstance(w, Kachel):
                aus.append(w)
            elif isinstance(w, QSplitter):
                for i in range(w.count()):
                    lauf(w.widget(i))
        if self.wurzel:
            lauf(self.wurzel)
        return aus

    def terminals(self) -> list[Terminal]:
        return [k.terminal() for k in self.kacheln() if k.terminal()]

    def aktiv_setzen(self, k: Kachel):
        if self.aktive is k:
            return
        if self.aktive is not None:
            try:
                self.aktive.aktiv_setzen(False)
            except RuntimeError:
                pass
        self.aktive = k
        if k.terminal():
            self.letzte_shell = k
        k.aktiv_setzen(True)
        self.fenster.kopf_aktualisieren()

    def fokus(self):
        k = self.aktive or (self.kacheln() or [None])[0]
        if k:
            (k.terminal() or k).setFocus()

    def teilen(self, kachel: Kachel, richtung: Qt.Orientation, neu: Kachel):
        self._anbinden(neu)
        eltern = kachel.parentWidget()
        if eltern.orientation() == richtung:
            i = eltern.indexOf(kachel)
            sizes = eltern.sizes()
            eltern.insertWidget(i + 1, neu)
            # nur die geteilte Kachel halbieren: die anderen (vor allem der Monitor) behalten ihre Breite
            halb = max(2, sizes[i] - eltern.handleWidth()) // 2
            eltern.setSizes(sizes[:i] + [halb, halb] + sizes[i + 1:])
        else:
            i = eltern.indexOf(kachel)
            sizes = eltern.sizes()
            s = QSplitter(richtung)
            s.setHandleWidth(10)
            eltern.insertWidget(i, s)
            s.addWidget(kachel)
            s.addWidget(neu)
            s.setSizes([500, 500])
            eltern.setSizes(sizes)
        self.aktiv_setzen(neu)
        (neu.terminal() or neu).setFocus()

    def entfernen(self, kachel: Kachel) -> bool:
        """True, wenn die Seite danach leer ist."""
        eltern = kachel.parentWidget()
        kachel.aufraeumen()
        kachel.setParent(None)
        kachel.deleteLater()
        if self.aktive is kachel:
            self.aktive = None
        while isinstance(eltern, QSplitter) and eltern is not self.wurzel and eltern.count() == 1:
            kind, grossel = eltern.widget(0), eltern.parentWidget()
            i = grossel.indexOf(eltern)
            sizes = grossel.sizes()
            grossel.insertWidget(i, kind)
            eltern.setParent(None)
            eltern.deleteLater()
            grossel.setSizes(sizes)
            eltern = grossel
        rest = self.kacheln()
        if rest:
            self.aktiv_setzen(rest[0] if self.aktive is None else self.aktive)
            self.fokus()
        return not rest

    def naechste(self, schritt: int):
        kl = self.kacheln()
        if len(kl) > 1 and self.aktive in kl:
            k = kl[(kl.index(self.aktive) + schritt) % len(kl)]
            self.aktiv_setzen(k)
            self.fokus()


class Kopfleiste(QWidget):
    """Ziehfläche des rahmenlosen Fensters."""

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.window().windowHandle():
            self.window().windowHandle().startSystemMove()

    def mouseDoubleClickEvent(self, e):
        self.window().umschalten_max()


class Dock(QWidget):
    def __init__(self, fenster):
        super().__init__()
        self.fenster = fenster
        self.setFixedHeight(46)
        z = QHBoxLayout(self)
        z.setContentsMargins(14, 4, 14, 6)
        z.setSpacing(8)
        self.flaeche = QWidget()
        self.reihe = QHBoxLayout(self.flaeche)
        self.reihe.setContentsMargins(0, 0, 0, 0)
        self.reihe.setSpacing(8)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(self.flaeche)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFixedHeight(34)
        self.scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget, QScrollArea > QWidget > QWidget { background: transparent; }")
        z.addWidget(self.scroll, 1)
        self.layout_knopf = QToolButton()
        self.layout_knopf.setObjectName("knopf")
        self.layout_knopf.setText("Layout")
        self.layout_knopf.setIcon(symbol("grid", f.TEXT, 16))
        self.layout_knopf.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.layout_knopf.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.layout_knopf.setFixedHeight(32)
        m = QMenu(self.layout_knopf)
        for k, name in LAYOUT_NAMEN.items():
            m.addAction(f"Neuer Reiter: {name}").triggered.connect(lambda _=False, k=k: fenster.neuer_reiter(layout=k))
        self.layout_knopf.setMenu(m)
        z.addWidget(self.layout_knopf)
        haende(self)
        self.knoepfe: dict[str, QPushButton] = {}
        self.aktiv = ""
        self.neu_aufbauen()

    def neu_aufbauen(self):
        while self.reihe.count():
            w = self.reihe.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.knoepfe = {}
        eigene = {h["name"] for h in daten.eigene_hosts()}
        lokal = daten.rechnername()
        eintraege = [{"name": lokal, "ziel": "", "adresse": ""}] + daten.alle_hosts()
        for h in eintraege:
            b = QPushButton(("● " if h["ziel"] else "● ") + h["name"])
            b.setFixedHeight(30)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            if h.get("art") == "aws":
                b.setToolTip(f"Neuer Reiter mit AWS-CLI bereit ({h['adresse']})")
            elif h.get("art") == "link":
                b.setToolTip(f"Öffnet die AWS-Konsole im Browser ({h['adresse']})")
                b.setText("☁ " + h["name"])
            else:
                b.setToolTip("Neuer lokaler Reiter" if not h["ziel"] else f"ssh {h['ziel']}" + (f"  ({h['adresse']})" if h.get("adresse") else ""))
            b.clicked.connect(lambda _=False, h=h: self.fenster.host_reiter(h))
            if h.get("ziel") and not h.get("art"):
                b.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                b.customContextMenuRequested.connect(lambda pos, h=h, b=b, eigen=h["name"] in eigene: self._host_menue(h, b, pos, eigen))
            self.knoepfe[h["name"]] = b
            self.reihe.addWidget(b)
        plus = QPushButton("+ Host")
        plus.setFixedHeight(30)
        plus.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        plus.clicked.connect(self.fenster.host_hinzufuegen)
        self.reihe.addWidget(plus)
        self.reihe.addStretch(1)
        haende(self.flaeche)
        self.markieren(self.aktiv or lokal)

    def _host_menue(self, h, b, pos, eigen):
        m = QMenu(self)
        m.addAction(f"Monitor-Kachel für „{h['name']}“ hinzufügen").triggered.connect(lambda: self.fenster.monitor_fuer_host(h))
        if eigen:
            m.addAction(f"„{h['name']}“ aus dem Dock entfernen").triggered.connect(lambda: (daten.host_entfernen(h["name"]), self.neu_aufbauen()))
        m.exec(b.mapToGlobal(pos))

    def markieren(self, name: str):
        self.aktiv = name
        for n, b in self.knoepfe.items():
            b.setStyleSheet(
                f"QPushButton {{ background:#1a1e29; border:1px solid {f.BLAU if n == name else f.RAND}; border-radius:15px; padding:0 16px; color:{f.TEXT if n == name else f.GEDAEMPFT}; }}"
                f"QPushButton:hover {{ border-color:{f.BLAU2}; color:{f.TEXT}; }}")


class HostDialog(QDialog):
    def __init__(self, eltern):
        super().__init__(eltern)
        self.setWindowTitle("Host hinzufügen")
        self.setMinimumWidth(380)
        z = QFormLayout(self)
        self.name = QLineEdit()
        self.name.setPlaceholderText("z. B. proxmox")
        self.ziel = QLineEdit()
        self.ziel.setPlaceholderText("user@192.168.178.210 oder Name aus ~/.ssh/config")
        z.addRow("Name im Dock", self.name)
        z.addRow("Ziel", self.ziel)
        tasten = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        tasten.accepted.connect(self.accept)
        tasten.rejected.connect(self.reject)
        z.addRow(tasten)


class Hauptfenster(QWidget):
    def __init__(self, ordner: str | None = None, befehl: list[str] | None = None, rahmen: bool | None = None):
        super().__init__()
        self.rahmenlos = not (rahmen if rahmen is not None else os.environ.get("VDTERM_RAHMEN") == "1")
        self.neustart = False
        self.beenden_bestaetigt = False
        self.setWindowTitle("Visual Death Term")
        self.setWindowIcon(symbol_logo())
        self.setStyleSheet(STIL)
        if self.rahmenlos:
            self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        self.setMouseTracking(True)
        self.resize(1500, 900)
        self.setMinimumSize(640, 420)
        self.quelle = messwerte.Quelle(self)
        self.hinweis_text = ""
        self.ordner_start = ordner

        aussen = QVBoxLayout(self)
        m = RAND_FENSTER if self.rahmenlos else 0
        aussen.setContentsMargins(m, m, m, m)
        aussen.setSpacing(0)
        aussen.addWidget(self._kopf())
        aussen.addWidget(self._reiterleiste())
        self.stapel = QStackedWidget()
        aussen.addWidget(self.stapel, 1)
        self.dock = Dock(self)
        aussen.addWidget(self.dock)
        self.palette = Palette(self)
        self.palette.verlauf_einfuegen.connect(self._verlauf_einfuegen)
        self.palette.host_oeffnen.connect(self.host_reiter)
        self.palette.geschlossen = self.fokus_zurueck
        self.kopf_such.clicked.connect(self.palette_oeffnen)
        self._kuerzel()
        self.info_timer = QTimer(self)
        self.info_timer.timeout.connect(self.infos)
        self.info_timer.start(1000)
        self.neuer_reiter(layout="2", befehl=befehl, ordner=ordner)
        if not os.environ.get("VDTERM_KEIN_UPDATE"):       # die Tests setzen das: sie sollen nie das Netz brauchen
            QTimer.singleShot(8000, lambda: update_ui.suchen(self))

    # --- Aufbau ---
    def _kopf(self) -> QWidget:
        k = Kopfleiste()
        k.setFixedHeight(56)
        z = QHBoxLayout(k)
        z.setContentsMargins(14, 8, 10, 8)
        z.setSpacing(10)
        logo = QLabel()
        logo.setPixmap(logo_bild(72).scaled(36, 36, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        logo.setFixedSize(36, 36)
        logo.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.kopf_titel = QLabel("Arbeitsplatz")
        self.kopf_titel.setStyleSheet("font-weight:700; font-size:14px;")
        self.kopf_titel.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        z.addWidget(logo)
        z.addWidget(self.kopf_titel)
        z.addStretch(1)
        self.kopf_such = QPushButton("  Befehl, Verlauf oder Host …")
        self.kopf_such.setObjectName("knopf")
        self.kopf_such.setIcon(symbol("search", f.GEDAEMPFT, 16))
        self.kopf_such.setMinimumWidth(320)
        self.kopf_such.setStyleSheet(f"QPushButton#knopf {{ text-align:left; color:{f.GEDAEMPFT}; background:#0b0d12; }}")
        self.kopf_such.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        hinweis = QLabel("Strg K")
        hinweis.setStyleSheet(f"color:{f.GEDAEMPFT}; font-family:'DejaVu Sans Mono'; font-size:11px;")
        hinweis.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        sz = QHBoxLayout(self.kopf_such)
        sz.setContentsMargins(0, 0, 14, 0)
        sz.addStretch(1)
        sz.addWidget(hinweis)
        z.addWidget(self.kopf_such)
        z.addStretch(1)
        for text, art, tip, ziel in (("Neu", "plus", "Neuer Reiter (Strg ⇧ T)", lambda: self.neuer_reiter()),
                                     ("Teilen", "split", "Aktive Kachel teilen (Strg ⇧ D)", lambda: self.teilen_aktive(Qt.Orientation.Horizontal)),
                                     ("Einfügen", "paste", "Aus der Zwischenablage einfügen (Strg ⇧ V)", self.einfuegen),
                                     ("Suchen", "search", "Im Terminal suchen (Strg ⇧ F)", self.suchen)):
            b = QPushButton(" " + text)
            b.setObjectName("knopf")
            b.setIcon(symbol(art, f.TEXT, 16))
            b.setToolTip(tip)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(ziel)
            z.addWidget(b)
        self.menue_knopf = QToolButton()
        self.menue_knopf.setObjectName("rund")
        self.menue_knopf.setIcon(symbol("menu", f.TEXT, 18))
        self.menue_knopf.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.menue_knopf.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.menue_knopf.setMenu(self._menue())
        z.addWidget(self.menue_knopf)
        if self.rahmenlos:
            z.addSpacing(6)
            z.setSpacing(6)
            self.max_knopf = None
            for art, ziel in (("min", self.showMinimized), ("max", self.umschalten_max), ("close", self.close)):
                b = FensterKnopf(art)
                b.clicked.connect(ziel)
                if art == "max":
                    self.max_knopf = b
                z.addWidget(b)
        haende(k)
        return k

    def _reiterleiste(self) -> QWidget:
        w = QWidget()
        w.setFixedHeight(46)
        z = QHBoxLayout(w)
        z.setContentsMargins(16, 0, 14, 0)
        z.setSpacing(4)
        self.reiter = QTabBar()
        self.reiter.setDrawBase(False)
        self.reiter.setExpanding(False)
        self.reiter.setMovable(True)
        self.reiter.setElideMode(Qt.TextElideMode.ElideRight)
        self.reiter.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.reiter.currentChanged.connect(self._reiter_gewaehlt)
        z.addWidget(self.reiter)
        plus = QToolButton()
        plus.setObjectName("rund")
        plus.setIcon(symbol("plus", f.TEXT, 16))
        plus.setToolTip("Neuer Reiter (Strg ⇧ T)")
        plus.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        plus.clicked.connect(lambda: self.neuer_reiter())
        z.addWidget(plus)
        z.addStretch(1)
        haende(w)
        return w

    def _menue(self) -> QMenu:
        m = QMenu(self)
        m.addAction("Neuer Reiter").triggered.connect(lambda: self.neuer_reiter())
        sub = m.addMenu("Neuer Reiter mit Layout")
        for k, name in LAYOUT_NAMEN.items():
            sub.addAction(name).triggered.connect(lambda _=False, k=k: self.neuer_reiter(layout=k))
        m.addAction("Monitor-Kachel hinzufügen").triggered.connect(self.monitor_dazu)
        m.addSeparator()
        m.addAction("Nach rechts teilen").triggered.connect(lambda: self.teilen_aktive(Qt.Orientation.Horizontal))
        m.addAction("Nach unten teilen").triggered.connect(lambda: self.teilen_aktive(Qt.Orientation.Vertical))
        m.addAction("Kachel schließen").triggered.connect(lambda: self.kachel_schliessen(self.aktuelle_seite().aktive) if self.aktuelle_seite() else None)
        m.addSeparator()
        m.addAction("Befehlspalette …").triggered.connect(self.palette_oeffnen)
        m.addAction("Schrift größer").triggered.connect(lambda: self.zoom(1))
        m.addAction("Schrift kleiner").triggered.connect(lambda: self.zoom(-1))
        m.addAction("Vollbild").triggered.connect(self.vollbild)
        m.addSeparator()
        m.addAction("Nach Updates suchen …").triggered.connect(lambda: update_ui.suchen(self, laut=True))
        m.addAction(f"Über Visual Death Term {VERSION}").triggered.connect(self.ueber)
        return m

    def _kuerzel(self):
        def k(taste, ziel):
            s = QShortcut(QKeySequence(taste), self)
            s.setContext(Qt.ShortcutContext.WindowShortcut)
            s.activated.connect(ziel)
        k("Ctrl+Shift+T", lambda: self.neuer_reiter())
        k("Ctrl+Shift+D", lambda: self.teilen_aktive(Qt.Orientation.Horizontal))
        k("Ctrl+Shift+E", lambda: self.teilen_aktive(Qt.Orientation.Vertical))
        k("Ctrl+Shift+W", lambda: self.kachel_schliessen(self.aktuelle_seite().aktive) if self.aktuelle_seite() else None)
        k("Ctrl+Shift+K", self.palette_oeffnen)
        k("Ctrl+Shift+F", self.suchen)
        k("Ctrl+Shift+PgUp", lambda: self.reiter_schritt(-1))
        k("Ctrl+Shift+PgDown", lambda: self.reiter_schritt(1))
        k("Ctrl+Shift+Right", lambda: self.kachel_schritt(1))
        k("Ctrl+Shift+Down", lambda: self.kachel_schritt(1))
        k("Ctrl+Shift+Left", lambda: self.kachel_schritt(-1))
        k("Ctrl+Shift+Up", lambda: self.kachel_schritt(-1))
        k("F11", self.vollbild)
        for i in range(1, 10):
            k(f"Alt+{i}", lambda i=i: self.reiter.setCurrentIndex(i - 1) if i - 1 < self.reiter.count() else None)

    # --- Reiter, Kacheln ---
    def neue_kachel(self, art: str, befehl=None, ordner=None, name: str = "", umgebung=None, vorsatz: str = "ssh ") -> Kachel:
        if art == "M":
            mon = Monitor(self.quelle)
            mon.modell_gewaehlt.connect(self.modell_setzen)
            k = Kachel(mon, mon.titel() + f"  ·  {daten.rechnername()}", "NEU")
            return k
        t = Terminal(befehl, ordner or self.ordner_start, umgebung=umgebung)
        k = Kachel(t, name or "Shell")
        k.feststehender_name = name
        k.vorsatz = vorsatz
        t.titel_geaendert.connect(lambda _t, k=k: self._kachel_titel(k))
        t.glocke.connect(lambda k=k: self._glocke(k))
        t.palette_gewuenscht.connect(self.palette_oeffnen)
        return k

    def aktuelle_seite(self) -> Seite | None:
        return self.stapel.currentWidget()

    def neuer_reiter(self, layout: str = "1", befehl=None, ordner=None, name: str = "", umgebung=None, vorsatz: str = "ssh "):
        if ordner is None and befehl is None and self.aktives_terminal():
            ordner = self.aktives_terminal().ordner() or None      # neuer Reiter öffnet im Ordner des aktuellen
        seite = Seite(self)
        spec = LAYOUTS[layout]
        erste = [True]
        orig = self.neue_kachel

        def fabrik(art):
            if art == "S" and erste[0]:
                erste[0] = False
                return orig("S", befehl, ordner, name, umgebung, vorsatz)
            return orig(art, ordner=ordner, umgebung=umgebung, vorsatz=vorsatz) if art == "S" else orig(art)
        self.neue_kachel = fabrik
        try:
            seite.aufbauen(spec)
        finally:
            del self.neue_kachel
        seite.name = name
        seite.untertitel = vorsatz.strip() or "AWS"
        self.stapel.addWidget(seite)
        i = self.reiter.addTab(name or "Shell")
        self.reiter.setTabData(i, seite)
        self.reiter.setCurrentIndex(i)
        self.kopf_aktualisieren()
        QTimer.singleShot(0, seite.fokus)
        return seite

    def host_reiter(self, h: dict):
        if h.get("art") == "link":
            if daten.url_gueltig(h.get("url", "")):
                QDesktopServices.openUrl(QUrl(h["url"]))
            return
        if h.get("art") == "aws":
            return self.neuer_reiter(name=h["name"], umgebung=h.get("umgebung"), vorsatz="")
        if not h.get("ziel"):
            return self.neuer_reiter()
        if not daten.ziel_gueltig(h["ziel"]):
            return
        self.neuer_reiter(befehl=["ssh", h["ziel"]], name=h["name"])

    def host_hinzufuegen(self):
        d = HostDialog(self)
        if d.exec() == QDialog.DialogCode.Accepted:
            try:
                daten.host_speichern(d.name.text(), d.ziel.text())
            except ValueError as e:
                return QMessageBox.warning(self, "Host", str(e))
            self.dock.neu_aufbauen()

    def _reiter_gewaehlt(self, i: int):
        if i >= 0:
            seite = self.reiter.tabData(i)
            if seite is not None:
                self.stapel.setCurrentWidget(seite)
                self.reiter.setTabTextColor(i, QColor(f.TEXT))
                QTimer.singleShot(0, seite.fokus)
        self.kopf_aktualisieren()

    def _seite_index(self, seite) -> int:
        for i in range(self.reiter.count()):
            if self.reiter.tabData(i) is seite:
                return i
        return -1

    def reiter_schritt(self, d: int):
        n = self.reiter.count()
        if n > 1:
            self.reiter.setCurrentIndex((self.reiter.currentIndex() + d) % n)

    def kachel_schritt(self, d: int):
        s = self.aktuelle_seite()
        if s:
            s.naechste(d)

    def teilen_aktive(self, richtung):
        s = self.aktuelle_seite()
        if s and s.aktive:
            self.kachel_teilen(s.aktive, richtung)

    def kachel_teilen(self, kachel: Kachel, richtung):
        s = self.aktuelle_seite()
        if not s:
            return
        if not kachel.terminal() and s.letzte_shell in s.kacheln():
            kachel = s.letzte_shell                 # „Teilen“ nach Klick in den Monitor teilt das Terminal, nicht den Monitor
        t = kachel.terminal()
        ordner = t.ordner() if t else None
        umgebung = t._start[2] if t else None      # AWS-Kacheln geben ihre Umgebung weiter (bei ssh ist sie leer)
        s.teilen(kachel, richtung, self.neue_kachel("S", ordner=ordner or None, umgebung=umgebung))

    def claude_kachel(self) -> Kachel | None:
        """Die Kachel des aktuellen Reiters, in der Claude Code läuft; bei mehreren die zuletzt benutzte."""
        s = self.aktuelle_seite()
        passend = [k for k in (s.kacheln() if s else []) if k.terminal() and laeuft_claude(k.terminal())]
        if not passend:
            return None
        return s.letzte_shell if s.letzte_shell in passend else passend[0]

    def modell_setzen(self, kurz: str):
        k = self.claude_kachel()
        if not k:
            return QToolTip.showText(QCursor.pos(), "In diesem Reiter läuft kein Claude Code.")
        t = k.terminal()
        if not eingabe_offen(t.screen.display):      # sonst würde Enter z. B. eine Rückfrage bestätigen
            return QToolTip.showText(QCursor.pos(), "Claude wartet gerade nicht auf eine Eingabe (offene Rückfrage?).")
        self.aktuelle_seite().aktiv_setzen(k)
        t.setFocus()
        t.zum_ende()
        t.schreiben(b"\x05\x15")                  # angefangenen Text wegnehmen (Strg Y holt ihn zurück)
        t.schreiben(f"/model {kurz}")
        QTimer.singleShot(250, lambda: t.schreiben("\r"))   # getrennt, sonst gilt es als Einfügen

    def monitor_dazu(self):
        s = self.aktuelle_seite()
        if s and s.aktive:
            s.teilen(s.aktive, Qt.Orientation.Horizontal, self.neue_kachel("M"))

    def monitor_fuer_host(self, h: dict):
        """Monitor-Kachel mit den Messwerten eines SSH-Hosts (Schlüsselanmeldung; ohne Schlüssel steht die Verbindungsmeldung in der Kachel)."""
        s = self.aktuelle_seite()
        if not s or not s.aktive or not h.get("ziel") or not daten.ziel_gueltig(h["ziel"]):
            return
        quelle = messwerte.FernQuelle(h["ziel"], self)
        mon = Monitor(quelle)
        k = Kachel(mon, f"Systemmonitor — {h['name']}")
        quelle.starten()
        s.teilen(s.aktive, Qt.Orientation.Horizontal, k)

    def kachel_schliessen(self, kachel: Kachel | None, nachfragen: bool = True):
        s = self.aktuelle_seite()
        if not s or kachel is None:
            return
        t = kachel.terminal()
        if nachfragen and t and t.vordergrund_programm():
            if QMessageBox.question(self, "Kachel schließen", f"In dieser Kachel läuft „{t.vordergrund_programm()}“. Trotzdem schließen?") != QMessageBox.StandardButton.Yes:
                return
        self._kachel_entfernen(s, kachel)

    def _kachel_entfernen(self, seite: Seite, kachel: Kachel):
        if seite.entfernen(kachel):
            i = self._seite_index(seite)
            self.reiter.blockSignals(True)
            self.reiter.removeTab(i)
            self.reiter.blockSignals(False)
            self.stapel.removeWidget(seite)
            seite.deleteLater()
            if self.reiter.count() == 0:
                self.beenden_bestaetigt = True
                return self.close()
            self.reiter.setCurrentIndex(min(i, self.reiter.count() - 1))
            self._reiter_gewaehlt(self.reiter.currentIndex())

    def shell_beendet(self, kachel: Kachel, code: int):
        if code in (0, -1, 129, 130, 143):   # normal beendet („exit“, Strg D) oder bewusst abgebrochen: Kachel verschwindet
            for i in range(self.stapel.count()):
                s = self.stapel.widget(i)
                if kachel in s.kacheln():
                    return QTimer.singleShot(0, lambda s=s, k=kachel: self._kachel_entfernen(s, k))
        # sonst bleibt die Meldung stehen (z. B. ssh gescheitert); Enter startet neu

    def _glocke(self, kachel: Kachel):
        for i in range(self.reiter.count()):
            s = self.reiter.tabData(i)
            if s is not self.aktuelle_seite() and kachel in s.kacheln():
                self.reiter.setTabTextColor(i, QColor(f.ORANGE))

    # --- Infos in Titeln ---
    def _kachel_titel(self, k: Kachel):
        t = k.terminal()
        if not t:
            return
        if k.feststehender_name:
            prog = t.vordergrund_programm()
            k.titel_setzen(f"{getattr(k, 'vorsatz', 'ssh ')}{k.feststehender_name}" + (f" — {prog}" if prog and prog != "ssh" else ""))
            return
        prog = t.vordergrund_programm() or Path(standard_shell()).name
        ordner = kurzer_pfad(t.ordner()) if t.ordner() else ""
        k.titel_setzen(f"{prog} — {ordner}" if ordner else prog)

    def infos(self):
        for i in range(self.reiter.count()):
            seite = self.reiter.tabData(i)
            if seite is None:
                continue
            for k in seite.kacheln():
                self._kachel_titel(k)
            k = seite.aktive
            t = k.terminal() if k else None
            if getattr(seite, "name", ""):
                text = seite.name
            elif t:
                o = t.ordner()
                text = (Path(o).name or "/") if o else "Shell"
                if t.vordergrund_programm():
                    text = f"{t.vordergrund_programm()} · {text}"
            else:
                text = "Monitor"
            if self.reiter.tabText(i) != text:
                self.reiter.setTabText(i, text)
        self.kopf_aktualisieren()

    def kopf_aktualisieren(self):
        s = self.aktuelle_seite()
        titel = "Arbeitsplatz"
        name = ""
        if s:
            k = s.aktive
            t = k.terminal() if k else None
            name = getattr(s, "name", "")
            if name:
                titel = f"{name}  ›  {getattr(s, 'untertitel', 'ssh')}"
            elif t and t.ordner():
                titel = f"{daten.rechnername()}  ›  {Path(t.ordner()).name or '/'}"
            else:
                titel = daten.rechnername()
        self.kopf_titel.setText(titel)
        self.dock.markieren(name or daten.rechnername())
        self.setWindowTitle(f"{titel} — Visual Death Term")

    # --- Aktionen ---
    def aktives_terminal(self) -> Terminal | None:
        s = self.aktuelle_seite()
        k = s.aktive if s else None
        return k.terminal() if k else None

    def einfuegen(self):
        t = self.aktives_terminal()
        if t:
            t.aus_zwischenablage()
            t.setFocus()

    def suchen(self):
        s = self.aktuelle_seite()
        k = s.aktive if s else None
        if k and k.suche:
            k.suche.zeigen()

    def zoom(self, d: int):
        for i in range(self.stapel.count()):
            for t in self.stapel.widget(i).terminals():
                t.zoom(d)

    def vollbild(self):
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def umschalten_max(self):
        self.showNormal() if self.isMaximized() else self.showMaximized()

    def _verlauf_einfuegen(self, befehl: str, sofort: bool):
        t = self.aktives_terminal()
        if t:
            t.einfuegen(befehl)
            if sofort:
                t.schreiben(b"\r")
            t.setFocus()

    def aktionen(self):
        return [("Neuer Reiter", "plus", lambda: self.neuer_reiter()),
                ("Nach rechts teilen", "split", lambda: self.teilen_aktive(Qt.Orientation.Horizontal)),
                ("Nach unten teilen", "split_unten", lambda: self.teilen_aktive(Qt.Orientation.Vertical)),
                ("Monitor-Kachel hinzufügen", "monitor", self.monitor_dazu),
                ("Neuer Reiter: 3 Kacheln", "grid", lambda: self.neuer_reiter(layout="3")),
                ("Im Terminal suchen", "search", self.suchen),
                ("Host hinzufügen …", "host", self.host_hinzufuegen),
                ("Schrift größer", "plus", lambda: self.zoom(1)),
                ("Schrift kleiner", "min", lambda: self.zoom(-1)),
                ("Vollbild", "max", self.vollbild),
                ("Nach Updates suchen", "bolt", lambda: update_ui.suchen(self, laut=True))] + [
            (f"Monitor-Kachel: {h['name']}", "monitor", lambda h=h: self.monitor_fuer_host(h))
            for h in daten.alle_hosts() if h.get("ziel") and not h.get("art")]

    def palette_oeffnen(self):
        self.palette.oeffnen(self.aktionen())

    def fokus_zurueck(self):
        s = self.aktuelle_seite()
        if s:
            s.fokus()

    def hinweis(self, text: str):
        self.hinweis_text = text
        self.setWindowTitle(text)

    def ueber(self):
        QMessageBox.information(self, "Visual Death Term", f"Visual Death Term {VERSION}\n\nTerminal der Visual-Death-Familie: Kacheln, Reiter, Befehlspalette und KI-Monitor.\nGPL-3.0 · github.com/peter1965p/visual-death-term")

    # --- Fenster: Ränder, Zeichnen, Schließen ---
    def _kanten(self, pos) -> Qt.Edge:
        if not self.rahmenlos or self.isMaximized() or self.isFullScreen():
            return Qt.Edge(0)
        m, k = 7, Qt.Edge(0)
        if pos.x() < m:
            k |= Qt.Edge.LeftEdge
        if pos.x() > self.width() - m:
            k |= Qt.Edge.RightEdge
        if pos.y() < m:
            k |= Qt.Edge.TopEdge
        if pos.y() > self.height() - m:
            k |= Qt.Edge.BottomEdge
        return k

    def mouseMoveEvent(self, e):
        k = self._kanten(e.position().toPoint())
        if k in (Qt.Edge.LeftEdge, Qt.Edge.RightEdge):
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        elif k in (Qt.Edge.TopEdge, Qt.Edge.BottomEdge):
            self.setCursor(Qt.CursorShape.SizeVerCursor)
        elif k in (Qt.Edge.LeftEdge | Qt.Edge.TopEdge, Qt.Edge.RightEdge | Qt.Edge.BottomEdge):
            self.setCursor(Qt.CursorShape.SizeFDiagCursor)
        elif k in (Qt.Edge.RightEdge | Qt.Edge.TopEdge, Qt.Edge.LeftEdge | Qt.Edge.BottomEdge):
            self.setCursor(Qt.CursorShape.SizeBDiagCursor)
        else:
            self.unsetCursor()

    def mousePressEvent(self, e):
        k = self._kanten(e.position().toPoint())
        if k and e.button() == Qt.MouseButton.LeftButton and self.windowHandle():
            self.windowHandle().startSystemResize(k)

    def changeEvent(self, e):
        super().changeEvent(e)
        for b in self.findChildren(FensterKnopf):
            b.update()
        if self.rahmenlos and getattr(self, "max_knopf", None):
            self.max_knopf.art = "restore" if self.isMaximized() else "max"
            self.max_knopf.update()
            self.layout().setContentsMargins(*(0 if self.isMaximized() or self.isFullScreen() else RAND_FENSTER,) * 4)

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(f.BG))
        if self.rahmenlos and not (self.isMaximized() or self.isFullScreen()):
            g = QLinearGradient(0, 0, self.width(), self.height())
            g.setColorAt(0, QColor(f.BLAU))
            g.setColorAt(1, QColor(f.ORANGE))
            p.setPen(QPen(g, 2))
            p.drawRect(QRectF(self.rect()).adjusted(1, 1, -1, -1))
        p.setPen(QPen(QColor(f.RAND), 1))
        p.drawLine(RAND_FENSTER if self.rahmenlos else 0, 56 + (RAND_FENSTER if self.rahmenlos else 0), self.width() - (RAND_FENSTER if self.rahmenlos else 0), 56 + (RAND_FENSTER if self.rahmenlos else 0))
        p.end()

    def closeEvent(self, e):
        if not self.beenden_bestaetigt:
            laufend = []
            for i in range(self.stapel.count()):
                for t in self.stapel.widget(i).terminals():
                    if t.vordergrund_programm():
                        laufend.append(t.vordergrund_programm())
            if laufend and QMessageBox.question(self, "Visual Death Term schließen",
                                                "Es laufen noch Programme: " + ", ".join(sorted(set(laufend))) + ".\n\nTrotzdem schließen?") != QMessageBox.StandardButton.Yes:
                return e.ignore()
        for i in range(self.stapel.count()):
            for k in self.stapel.widget(i).kacheln():
                k.aufraeumen()
        self.quelle.beenden()
        arbeit = getattr(self, "update_arbeit", None)       # eine laufende Update-Anfrage nicht mitten im Netz zerstören
        if arbeit is not None and arbeit.isRunning() and not arbeit.wait(3000):
            arbeit.terminate()
            arbeit.wait(500)
        e.accept()
        QApplication.instance().quit()


def symbol_logo():
    from PyQt6.QtGui import QIcon
    return QIcon(logo_bild(256))
