"""Kacheln: Rahmen mit Kopfzeile um ein Terminal oder den Monitor, dazu die Suchleiste."""
import os
from datetime import datetime

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMenu, QToolButton, QVBoxLayout, QWidget

from . import farben as f
from . import messwerte, nutzung
from .design import haende, symbol
from .emulator import Terminal


class Rahmen(QWidget):
    """Liegt über der Kachel und zeichnet nur den Rand (orange, wenn aktiv)."""

    def __init__(self, eltern):
        super().__init__(eltern)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.aktiv = False

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(.8, .8, -.8, -.8)
        if self.aktiv:
            for i, a in ((6, 10), (4, 18), (2, 30)):
                p.setPen(QPen(QColor(255, 154, 46, a), i))
                p.drawRoundedRect(r.adjusted(i / 2, i / 2, -i / 2, -i / 2), 12, 12)
        p.setPen(QPen(QColor(f.ORANGE if self.aktiv else f.RAND), 1.6 if self.aktiv else 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r, 12, 12)


class Suchleiste(QWidget):
    schliessen = pyqtSignal()

    def __init__(self, terminal: Terminal, eltern=None):
        super().__init__(eltern)
        self.terminal = terminal
        z = QHBoxLayout(self)
        z.setContentsMargins(12, 6, 12, 6)
        self.zeile = QLineEdit()
        self.zeile.setPlaceholderText("Suchen …  (Enter: weiter nach oben)")
        self.zeile.textChanged.connect(lambda t: self.terminal.suchen(t))
        self.zeile.returnPressed.connect(self._weiter)
        self.info = QLabel("")
        self.info.setStyleSheet(f"color:{f.GEDAEMPFT}; font-size:12px;")
        zu = QToolButton()
        zu.setObjectName("klein")
        zu.setIcon(symbol("close", f.GEDAEMPFT, 16))
        zu.setCursor(Qt.CursorShape.PointingHandCursor)
        zu.clicked.connect(self.zumachen)
        z.addWidget(self.zeile, 1)
        z.addWidget(self.info)
        z.addWidget(zu)
        self.hide()

    def _weiter(self):
        t = self.zeile.text()
        gefunden = self.terminal.weitersuchen(t) if t else False
        self.info.setText("" if gefunden or not t else "nichts gefunden")

    def zeigen(self):
        self.show()
        self.zeile.setFocus()
        self.zeile.selectAll()

    def zumachen(self):
        self.terminal.suchen("")
        self.hide()
        self.terminal.setFocus()
        self.schliessen.emit()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            return self.zumachen()
        super().keyPressEvent(e)


class Monitor(QWidget):
    """Systemmonitor; mit Claude Code auf dem Rechner zusätzlich der KI-Monitor."""
    aktiviert = pyqtSignal()

    def __init__(self, quelle: messwerte.Quelle, eltern=None):
        super().__init__(eltern)
        self.quelle = quelle
        self.setMinimumSize(220, 120)
        self.ki = quelle.letzte_ki
        self.sys = quelle.letzte_sys
        quelle.system.connect(self._system)
        quelle.ki.connect(self._ki)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.DefaultContextMenu)

    def titel(self) -> str:
        return "KI-Monitor — Claude Code" if self.quelle.ki_da else "Systemmonitor"

    def _system(self, d):
        self.sys = d
        self.update()

    def _ki(self, d):
        self.ki = d
        self.update()

    def mousePressEvent(self, e):
        self.aktiviert.emit()

    def contextMenuEvent(self, e):
        if not self.quelle.ki_da:
            return
        m = QMenu(self)
        m.addAction("Obergrenzen einstellen …").triggered.connect(self.grenzen_dialog)
        m.exec(e.globalPos())

    def grenzen_dialog(self):
        g = dict(self.quelle.grenzen)
        for schluessel, frage in (("fenster", "Obergrenze 5-Stunden-Fenster (Mio Token, 0 = höchster bisheriger Wert)"),
                                  ("woche", "Obergrenze Woche (Mio Token, 0 = höchster bisheriger Wert)"),
                                  ("kontext", "Kontextgröße (Mio Token, 0 = automatisch)")):
            wert, ok = QInputDialog.getDouble(self, "Obergrenzen", frage, g.get(schluessel, 0) / 1e6, 0, 100000, 2)
            if not ok:
                return
            g[schluessel] = int(wert * 1e6)
        self.quelle.grenzen_setzen({k: v for k, v in g.items() if v})

    # --- Zeichnen ---
    def _balken(self, p, x, y, w, wert, name, rechts, farbe2=f.BLAU2, links=130, rechts_b=170):
        p.setPen(QColor(f.GEDAEMPFT))
        p.drawText(QRectF(x, y - 12, links, 24), Qt.AlignmentFlag.AlignVCenter, name)
        bx, bw = x + links, max(20, w - links - rechts_b)
        p.setPen(QPen(QColor(f.RAND), 1))
        p.setBrush(QColor("#0b0d12"))
        p.drawRoundedRect(QRectF(bx, y - 7, bw, 14), 7, 7)
        wert = max(0.0, min(1.0, wert))
        if wert > 0:
            g = QLinearGradient(bx, 0, bx + bw, 0)
            g.setColorAt(0, QColor(f.BLAU))
            g.setColorAt(1, QColor(farbe2))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(g)
            p.drawRoundedRect(QRectF(bx, y - 7, max(14.0, bw * wert), 14), 7, 7)
        p.setPen(QColor(f.TEXT))
        p.drawText(QRectF(bx + bw + 12, y - 12, rechts_b - 12, 24), Qt.AlignmentFlag.AlignVCenter, rechts)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(f.KACHEL))
        w, h = self.width(), self.height()
        x = 20
        s = self.sys or {}
        k = self.ki or {}
        kopf = QColor(f.GEDAEMPFT)
        p.setFont(self.font())
        y = 18
        if self.quelle.ki_da:
            if not k:
                p.setPen(kopf)
                p.drawText(QRectF(x, y, w - 40, 24), "Nutzung wird gelesen …")
            else:
                spalten = [("Modell", nutzung.modellname(k["modell"]), f.ORANGE),
                           ("Sitzung", nutzung.dauer(k["sitzung_min"]) if k["sitzung_min"] else "–", f.TEXT),
                           ("Heute", nutzung.kurz(k["heute"]) + " Token", f.TEXT)]
                breite = max(120, (w - 40) // 3)
                grosse = self.font()
                grosse.setPixelSize(18)
                grosse.setBold(True)
                klein = self.font()
                klein.setPixelSize(11)
                for i, (name, wert, farbe) in enumerate(spalten):
                    p.setFont(klein)
                    p.setPen(kopf)
                    p.drawText(QPointF(x + i * breite, y + 8), name)
                    p.setFont(grosse)
                    p.setPen(QColor(farbe))
                    p.drawText(QPointF(x + i * breite, y + 32), wert)
                p.setFont(self.font())
                y += 70
                fenster = f"{int(k['fenster_pct'] * 100)} %  ·  Reset {nutzung.uhrzeit(k['fenster_reset'])}" if k["aktiv"] else "kein aktives Fenster"
                self._balken(p, x, y, w - 40, k["fenster_pct"] if k["aktiv"] else 0, "5-Stunden-Fenster", fenster, f.ORANGE)
                y += 36
                self._balken(p, x, y, w - 40, k["woche_pct"], "Woche (7 Tage)", f"{int(k['woche_pct'] * 100)} %  ·  {nutzung.kurz(k['woche'])}", f.BLAU2)
                y += 36
                self._balken(p, x, y, w - 40, k["kontext_pct"], "Kontext der Sitzung",
                             f"{int(k['kontext_pct'] * 100)} %  ·  {nutzung.kurz(k['kontext'])} von {nutzung.kurz(k['kontext_max'])}", f.ORANGE)
                y += 34
                if h > y + 150:
                    klein2 = self.font()
                    klein2.setPixelSize(10)
                    klein2.setBold(True)
                    klein2.setLetterSpacing(klein2.SpacingType.AbsoluteSpacing, 1.5)
                    p.setFont(klein2)
                    p.setPen(QColor(f.BLAU2))
                    p.drawText(QPointF(x, y + 8), "TOKEN PRO STUNDE (HEUTE)")
                    p.setFont(self.font())
                    hoehe = min(70, h - y - 130)
                    maxwert = max(k["stunden"]) or 1
                    jetzt = datetime.now().hour
                    bw = (w - 40) / 24
                    for i, v in enumerate(k["stunden"]):
                        if i > jetzt:
                            break
                        bh = max(2.0, v / maxwert * hoehe) if v else 1.5
                        p.setPen(Qt.PenStyle.NoPen)
                        p.setBrush(QColor(f.ORANGE if i == jetzt else f.BLAU))
                        p.drawRoundedRect(QRectF(x + i * bw, y + 16 + hoehe - bh, bw - 4, bh), 2, 2)
                    y += 16 + hoehe + 22
        if s:
            reihen = [("CPU", s["cpu"], f"{int(s['cpu'] * 100)} %"), ("RAM", s["ram"], f"{int(s['ram'] * 100)} %"),
                      ("Platte", s["platte"], f"{int(s['platte'] * 100)} %")]
            if not self.quelle.ki_da:
                y = 24
                reihen += [("Swap", s["swap"], f"{int(s['swap'] * 100)} %")]
            else:
                y = max(y, h - 24 - (len(reihen) - 1) * 0 - 56)
            if self.quelle.ki_da:
                # drei kleine Balken nebeneinander
                bw = (w - 40) / 3
                for i, (n, v, t) in enumerate(reihen):
                    bx = x + i * bw
                    p.setPen(kopf)
                    p.drawText(QPointF(bx, y + 4), n)
                    p.setPen(QPen(QColor(f.RAND), 1))
                    p.setBrush(QColor("#0b0d12"))
                    p.drawRoundedRect(QRectF(bx + 46, y - 6, bw - 120, 10), 5, 5)
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QColor(f.BLAU2))
                    p.drawRoundedRect(QRectF(bx + 46, y - 6, max(8.0, (bw - 120) * v), 10), 5, 5)
                    p.setPen(QColor(f.TEXT))
                    p.drawText(QPointF(bx + bw - 66, y + 4), t)
                p.setPen(kopf)
                klein = self.font()
                klein.setPixelSize(10)
                p.setFont(klein)
                grenze = "eingestellte Obergrenzen" if self.quelle.grenzen else "Obergrenze = höchster bisheriger Wert"
                fuss = f"Werte aus den lokalen Claude-Code-Sitzungen  ·  Rechtsklick: Obergrenzen  ·  {grenze}"
                p.drawText(QPointF(x, h - 12), p.fontMetrics().elidedText(fuss, Qt.TextElideMode.ElideRight, w - 40))
            else:
                for n, v, t in reihen:
                    self._balken(p, x, y, w - 40, v, n, t, f.ORANGE if v > .85 else f.BLAU2, links=90, rechts_b=90)
                    y += 36
                p.setPen(kopf)
                p.drawText(QPointF(x, y + 6), f"Last {s['last']:.2f}  ·  {s['kerne']} Kerne  ·  läuft seit {messwerte.laufzeit_text(s['laufzeit'])}")
                y += 26
                p.drawText(QPointF(x, y + 6), f"Netz  ↓ {messwerte.rate(s['netz'][0])}   ↑ {messwerte.rate(s['netz'][1])}")
                y += 28
                verlauf = s["verlauf"]
                if h > y + 60 and len(verlauf) > 1:
                    hh = min(90, h - y - 20)
                    bw = (w - 40) / 60
                    for i, v in enumerate(verlauf):
                        bx = x + (60 - len(verlauf) + i) * bw
                        bh = max(2.0, v * hh)
                        p.setPen(Qt.PenStyle.NoPen)
                        p.setBrush(QColor(f.BLAU))
                        p.drawRoundedRect(QRectF(bx, y + hh - bh, bw - 2, bh), 2, 2)
        p.end()


class Kachel(QFrame):
    aktiviert = pyqtSignal(object)
    schliessen = pyqtSignal(object)
    teilen = pyqtSignal(object, object)     # Kachel, Qt.Orientation

    def __init__(self, inhalt: QWidget, titel: str = "", tag: str = "", eltern=None):
        super().__init__(eltern)
        self.inhalt = inhalt
        self.feststehender_name = ""
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        z = QVBoxLayout(self)
        z.setContentsMargins(2, 2, 2, 2)
        z.setSpacing(0)
        self.kopf = QWidget()
        self.kopf.setFixedHeight(34)
        kz = QHBoxLayout(self.kopf)
        kz.setContentsMargins(14, 0, 8, 0)
        kz.setSpacing(6)
        self.punkt = QLabel("●")
        self.punkt.setStyleSheet("color:#444a5c; font-size:11px;")
        self.titel_label = QLabel(titel)
        self.titel_label.setStyleSheet("font-weight:600; font-size:12px;")
        self.tag = QLabel(tag)
        self.tag.setStyleSheet(f"color:{f.GRUEN}; font-weight:700; font-size:11px;")
        kz.addWidget(self.punkt)
        kz.addWidget(self.titel_label, 1)
        kz.addWidget(self.tag)
        self.tag.setVisible(bool(tag))
        for art, tip, ziel in (("split", "Nach rechts teilen", lambda: self.teilen.emit(self, Qt.Orientation.Horizontal)),
                               ("split_unten", "Nach unten teilen", lambda: self.teilen.emit(self, Qt.Orientation.Vertical)),
                               ("close", "Kachel schließen", lambda: self.schliessen.emit(self))):
            b = QToolButton()
            b.setObjectName("klein")
            b.setIcon(symbol(art, f.GEDAEMPFT, 16))
            b.setToolTip(tip)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(ziel)
            kz.addWidget(b)
        z.addWidget(self.kopf)
        haende(self.kopf)
        self.suche = None
        if isinstance(inhalt, Terminal):
            self.suche = Suchleiste(inhalt)
            z.addWidget(self.suche)
            inhalt.aktiv_geworden.connect(lambda: self.aktiviert.emit(self))
        elif isinstance(inhalt, Monitor):
            inhalt.aktiviert.connect(lambda: self.aktiviert.emit(self))
        z.addWidget(inhalt, 1)
        self.rahmen = Rahmen(self)
        self.rahmen.raise_()
        self.aktiv_setzen(False)

    def terminal(self) -> Terminal | None:
        return self.inhalt if isinstance(self.inhalt, Terminal) else None

    def aktiv_setzen(self, a: bool):
        self.rahmen.aktiv = a
        self.rahmen.update()
        self.punkt.setStyleSheet(f"color:{f.ORANGE if a else '#444a5c'}; font-size:11px;")
        self.titel_label.setStyleSheet(f"font-weight:600; font-size:12px; color:{f.TEXT if a else f.GEDAEMPFT};")

    def titel_setzen(self, t: str):
        if t != self.titel_label.text():
            self.titel_label.setText(t)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.rahmen.setGeometry(self.rect())
        self.rahmen.raise_()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(f.KOPF))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 12, 12)
        p.setBrush(QColor(f.KACHEL))
        p.drawRoundedRect(QRectF(2, 36, self.width() - 4, self.height() - 38), 10, 10)
        p.fillRect(QRectF(2, 36, self.width() - 4, 14), QColor(f.KACHEL))

    def aufraeumen(self):
        t = self.terminal()
        if t:
            t.beenden()
