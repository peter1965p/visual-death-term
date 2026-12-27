"""Kacheln: Rahmen mit Kopfzeile um ein Terminal oder den Monitor, dazu die Suchleiste."""
import os
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMenu, QToolButton, QVBoxLayout, QWidget

from . import farben as f
from . import messwerte, nutzung
from .design import haende, symbol
from .emulator import Terminal
from .modellwahl import ModellDialog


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


def ampel(t: float) -> QColor:
    """0 = rot (langsam/wenig) … 1 = grün (schnell/viel)."""
    t = max(0.0, min(1.0, t))
    return QColor.fromHsvF(t * 0.36, 0.85, 1.0)


def last_farbe(t: float) -> QColor:
    """Auslastung 0…1 auf der Skala f.AMPEL: wenig = grün, voll = rot."""
    t = max(0.0, min(1.0, t))
    for (a, fa), (b, fb) in zip(f.AMPEL, f.AMPEL[1:]):
        if t <= b:
            u, c, d = (t - a) / (b - a), QColor(fa), QColor(fb)
            return QColor(*(round(v + (w - v) * u) for v, w in zip(c.getRgb()[:3], d.getRgb()[:3])))
    return QColor(f.AMPEL[-1][1])


def upload_ampel(bytes_pro_s: float) -> QColor:
    """Logarithmisch: ab 10 KB/s rot, ab 5 MB/s grün."""
    import math
    return ampel(math.log10(max(bytes_pro_s, 1.0) / 10240) / math.log10(512) if bytes_pro_s > 10240 else 0.0)


class Monitor(QWidget):
    """Systemmonitor; mit Claude Code auf dem Rechner zusätzlich der KI-Monitor."""
    aktiviert = pyqtSignal()
    modell_gewaehlt = pyqtSignal(str)    # Kurzname für /model

    def __init__(self, quelle: messwerte.Quelle, eltern=None):
        super().__init__(eltern)
        self.quelle = quelle
        self.setMinimumSize(220, 120)
        self.ki = quelle.letzte_ki
        self.sys = quelle.letzte_sys
        quelle.system.connect(self._system)
        quelle.ki.connect(self._ki)
        if hasattr(quelle, "status_geaendert"):
            quelle.status_geaendert.connect(lambda _t: self.update())
        self.ollama_daten = getattr(quelle, "letzte_ollama", None)
        if hasattr(quelle, "ollama"):
            quelle.ollama.connect(self._ollama)
        self.bl = messwerte.bloecke()
        self.bl.geaendert.connect(self.update)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.DefaultContextMenu)
        self.modell_feld = QRectF()      # Klickfläche „Modell“, nur beim lokalen Monitor
        self.setMouseTracking(True)

    def titel(self) -> str:
        return "KI- & Systemmonitor — Claude Code" if self.quelle.ki_da else "Systemmonitor"

    def _system(self, d):
        self.sys = d
        self.update()

    def _ki(self, d):
        self.ki = d
        self.update()

    def mousePressEvent(self, e):
        self.aktiviert.emit()
        if e.button() == Qt.MouseButton.LeftButton and self.modell_feld.contains(e.position()):
            self.modell_waehlen()

    def mouseMoveEvent(self, e):
        if self.modell_feld.contains(e.position()):
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.unsetCursor()

    def modell_dialog(self) -> ModellDialog:
        k = self.ki or {}
        return ModellDialog(nutzung.modellname(k.get("modell", "")), k.get("woche_pct", 0.0), k.get("kontext", 0), self.window())

    def modell_waehlen(self):
        d = self.modell_dialog()
        if d.exec() == QDialog.DialogCode.Accepted:
            self.modell_gewaehlt.emit(d.gewaehlt())
        d.deleteLater()

    def contextMenuEvent(self, e):
        m = QMenu(self)
        m.addSection("Angezeigte Blöcke") if hasattr(m, "addSection") else None
        for name, text in messwerte.BLOCKNAMEN.items():
            if name in ("ki", "stunden") and not self.quelle.ki_da:
                continue
            a = m.addAction(text)
            a.setCheckable(True)
            a.setChecked(self.bl.an(name))
            a.triggered.connect(lambda an, n=name: self.bl.setzen(n, an))
        if self.quelle.ki_da:
            m.addSeparator()
            m.addAction("Obergrenzen einstellen …").triggered.connect(self.grenzen_dialog)
        m.exec(e.globalPos())

    def _ollama(self, daten_):
        self.ollama_daten = daten_
        self.update()

    def aufraeumen(self):
        if isinstance(self.quelle, messwerte.FernQuelle):
            self.quelle.beenden()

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
    def _schrift(self, px: int, fett=False, abstand=0.0):
        f_ = self.font()
        f_.setPixelSize(px)
        f_.setBold(fett)
        if abstand:
            f_.setLetterSpacing(f_.SpacingType.AbsoluteSpacing, abstand)
        return f_

    def _kopf(self, p, x, y, text, rechts="", breite=0):
        p.setFont(self._schrift(10, True, 1.5))
        p.setPen(QColor(f.BLAU2))
        p.drawText(QPointF(x, y + 8), text)
        if rechts and breite:
            p.setFont(self._schrift(11))
            p.setPen(QColor(f.GEDAEMPFT))
            p.drawText(QRectF(x, y - 4, breite, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       p.fontMetrics().elidedText(rechts, Qt.TextElideMode.ElideLeft, int(breite)))
        p.setFont(self.font())
        return y + 22

    def _balken(self, p, x, y, w, wert, name, rechts, farbe2=f.BLAU2, links=130, rechts_b=170, ampel=False):
        p.setPen(QColor(f.GEDAEMPFT))
        p.drawText(QRectF(x, y - 12, links, 24), Qt.AlignmentFlag.AlignVCenter, p.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, int(links - 6)))
        bx, bw = x + links, max(20, w - links - rechts_b)
        p.setPen(QPen(QColor(f.RAND), 1))
        p.setBrush(QColor("#0b0d12"))
        p.drawRoundedRect(QRectF(bx, y - 7, bw, 14), 7, 7)
        wert = max(0.0, min(1.0, wert))
        if wert > 0:
            g = QLinearGradient(bx, 0, bx + bw, 0)
            # Ampel: der Verlauf liegt über der ganzen Schiene, die Spitze zeigt also, wie nah das Limit ist
            for stelle, farbe in (f.AMPEL if ampel else ((0, f.BLAU), (1, farbe2))):
                g.setColorAt(stelle, QColor(farbe))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(g)
            p.drawRoundedRect(QRectF(bx, y - 7, max(14.0, bw * wert), 14), 7, 7)
        p.setPen(QColor(f.TEXT))
        p.drawText(QRectF(bx + bw + 10, y - 12, rechts_b - 10, 24), Qt.AlignmentFlag.AlignVCenter, p.fontMetrics().elidedText(rechts, Qt.TextElideMode.ElideRight, int(rechts_b - 10)))

    def _verlaufsgraph(self, p, x, y, w, h, werte, cpu_pct, netz_verlauf=None, netz_jetzt=None):
        """CPU als Fläche; mit netz_verlauf liegen Down (orange) und Up (hell) als dünne Linien im selben Graphen (eigene Skala bis zur Netz-Spitze)."""
        p.setPen(QPen(QColor(f.RAND), 1))
        p.setBrush(QColor("#0b0d12"))
        p.drawRoundedRect(QRectF(x, y, w, h), 8, 8)
        kopf_h = 30
        unten, hoch = y + h - 6, h - 6 - kopf_h
        p.setPen(QPen(QColor(f.RAND), 1, Qt.PenStyle.DotLine))
        p.drawLine(QPointF(x + 6, unten - hoch / 2), QPointF(x + w - 6, unten - hoch / 2))
        n = 120
        dx = (w - 12) / (n - 1)

        def linie(vals, farbe, breite, last=False):
            if len(vals) < 2:
                return
            punkte = [QPointF(x + 6 + (n - len(vals) + i) * dx, unten - max(0.0, min(1.0, v)) * hoch) for i, v in enumerate(vals)]
            if last:      # CPU: Farbe nach Höhe, 0 % grün … 100 % rot
                def verlauf(deckkraft_unten, deckkraft_oben):
                    g = QLinearGradient(0, unten, 0, unten - hoch)
                    for stelle, name in f.AMPEL:
                        c = QColor(name)
                        c.setAlpha(round(deckkraft_unten + (deckkraft_oben - deckkraft_unten) * stelle))
                        g.setColorAt(stelle, c)
                    return g
                fl = QPainterPath()
                fl.moveTo(punkte[0].x(), unten)
                for pt in punkte:
                    fl.lineTo(pt)
                fl.lineTo(punkte[-1].x(), unten)
                fl.closeSubpath()
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(verlauf(40, 130))
                p.drawPath(fl)
                farbe = verlauf(255, 255)
            p.setPen(QPen(QBrush(farbe) if last else QColor(farbe), breite))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPolyline(punkte)

        linie(werte, None, 1.6, True)
        spitze = 0.0
        if netz_verlauf:
            spitze = max([max(a, b) for a, b in netz_verlauf] + [10 * 1024.0])
            linie([a / spitze for a, _ in netz_verlauf], f.ORANGE, 1.2)
            linie([b / spitze for _, b in netz_verlauf], f.SCHNELL, 1.3)
        # Kopfzeile: CPU, dazu Netz-Werte in den Farben der Linien
        p.setFont(self._schrift(12, True))
        p.setPen(QColor(f.TEXT))
        fm = p.fontMetrics()
        p.drawText(QPointF(x + 12, y + 20), "CPU")
        wert = f"{cpu_pct} %"
        p.setPen(last_farbe(cpu_pct / 100))
        p.drawText(QPointF(x + 12 + fm.horizontalAdvance("CPU  "), y + 20), wert)
        cx = x + 12 + fm.horizontalAdvance("CPU  " + wert) + 18
        if netz_jetzt is not None and netz_verlauf:
            for pfeil, wert_n, farbe in (("↓", netz_jetzt[0], QColor(f.ORANGE)), ("↑", netz_jetzt[1], upload_ampel(netz_jetzt[1]))):
                p.setPen(farbe)
                t = f"{pfeil} {messwerte.rate(wert_n)}"
                if cx + fm.horizontalAdvance(t) > x + w - 12:
                    break
                p.drawText(QPointF(cx, y + 20), t)
                cx += fm.horizontalAdvance(t) + 14
            p.setFont(self._schrift(10))
            p.setPen(QColor(f.GEDAEMPFT))
            rest = int(x + w - 12 - cx)
            if rest > 90:
                p.drawText(QRectF(cx, y + 8, rest, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"Netz-Spitze {messwerte.rate(spitze)}")
        p.setFont(self.font())

    def _netzgraph(self, p, x, y, w, h, verlauf, beschriftung, farben=(f.ORANGE, f.SCHNELL), mindest=10 * 1024.0):
        """Zwei Linien (z. B. Down/Up oder Lesen/Schreiben) auf einer gemeinsamen Skala bis zur Spitze."""
        p.setPen(QPen(QColor(f.RAND), 1))
        p.setBrush(QColor("#0b0d12"))
        p.drawRoundedRect(QRectF(x, y, w, h), 8, 8)
        n = 120
        dx = (w - 12) / (n - 1)
        spitze = max([max(a, b) for a, b in verlauf] + [mindest])
        for index, farbe in enumerate(farben):
            if len(verlauf) < 2:
                break
            punkte = [QPointF(x + 6 + (n - len(verlauf) + i) * dx, y + h - 6 - min(1.0, v[index] / spitze) * (h - 32)) for i, v in enumerate(verlauf)]
            if index == 0:
                flaeche = QPainterPath()
                flaeche.moveTo(punkte[0].x(), y + h - 6)
                for pt in punkte:
                    flaeche.lineTo(pt)
                flaeche.lineTo(punkte[-1].x(), y + h - 6)
                flaeche.closeSubpath()
                c = QColor(farbe)
                g = QLinearGradient(0, y, 0, y + h)
                g.setColorAt(0, QColor(c.red(), c.green(), c.blue(), 80))
                g.setColorAt(1, QColor(c.red(), c.green(), c.blue(), 8))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(g)
                p.drawPath(flaeche)
            p.setPen(QPen(QColor(farbe), 1.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPolyline(punkte)
        p.setFont(self._schrift(12, True))
        p.setPen(QColor(f.TEXT))
        breite = p.fontMetrics().horizontalAdvance(beschriftung)
        p.drawText(QPointF(x + 12, y + 18), beschriftung)
        if x + 12 + breite + 110 < x + w:
            p.setFont(self._schrift(10))
            p.setPen(QColor(f.GEDAEMPFT))
            p.drawText(QRectF(x, y + 4, w - 10, 16), Qt.AlignmentFlag.AlignRight, f"Spitze {messwerte.rate(spitze)}")
        p.setFont(self.font())

    def _ollama_teil(self, p, x, y, w, grenze):
        o = self.ollama_daten
        y = self._kopf(p, x, y, "OLLAMA", "läuft" if o is not None else "", w)
        modelle = (o or {}).get("modelle", [])
        if not modelle:
            p.setPen(QColor(f.GEDAEMPFT))
            p.drawText(QPointF(x, y + 4), "kein Modell geladen")
            return y + 26
        for m in modelle[:4]:
            if y + 30 >= grenze:
                break
            anteil = (m["vram"] / m["groesse"]) if m["groesse"] else 0.0
            p.setPen(QColor(f.TEXT))
            p.drawText(QRectF(x, y - 10, w - 150, 20), Qt.AlignmentFlag.AlignVCenter, p.fontMetrics().elidedText(m["name"], Qt.TextElideMode.ElideRight, int(w - 156)))
            p.setPen(QColor(f.GEDAEMPFT))
            p.drawText(QRectF(x + w - 150, y - 10, 150, 20), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                       f"{messwerte.groesse(m['groesse'])}  ·  GPU {int(anteil * 100)} %")
            y += 24
        return y + 8

    def _ki_teil(self, p, x, y, w, h, system_platz):
        k = self.ki or {}
        kopf = QColor(f.GEDAEMPFT)
        if not k:
            p.setPen(kopf)
            p.drawText(QRectF(x, y, w - 40, 24), "Nutzung wird gelesen …")
            return y + 40
        zeigen_ki, zeigen_stunden = self.bl.an("ki"), self.bl.an("stunden")
        if not zeigen_ki and not zeigen_stunden:
            return y
        if not zeigen_ki:
            return self._stunden(p, x, y, w, h, system_platz, k)
        spalten = [("Modell", nutzung.modellname(k["modell"]), f.ORANGE),
                   ("Sitzung", nutzung.dauer(k["sitzung_min"]) if k["sitzung_min"] else "–", f.TEXT),
                   ("Heute", nutzung.kurz(k["heute"]) + " Token", f.TEXT)]
        breite = max(120, (w - 40) // 3)
        for i, (name, wert, farbe) in enumerate(spalten):
            p.setFont(self._schrift(11))
            p.setPen(kopf)
            p.drawText(QPointF(x + i * breite, y + 8), name)
            p.setFont(self._schrift(18, True))
            p.setPen(QColor(farbe))
            p.drawText(QPointF(x + i * breite, y + 32), wert)
        if not isinstance(self.quelle, messwerte.FernQuelle):
            p.setFont(self._schrift(18, True))
            bw = p.fontMetrics().horizontalAdvance(spalten[0][1])
            p.setPen(kopf)
            p.setFont(self._schrift(12))
            p.drawText(QPointF(x + bw + 8, y + 30), "▾")
            self.modell_feld = QRectF(x - 4, y - 4, min(breite - 4, max(bw + 26, 70)), 44)
        p.setFont(self.font())
        y += 70
        fenster = f"{int(k['fenster_pct'] * 100)} %  ·  Reset {nutzung.uhrzeit(k['fenster_reset'])}" if k["aktiv"] else "startet mit der nächsten Nachricht"
        self._balken(p, x, y, w - 40, k["fenster_pct"] if k["aktiv"] else 0, "5-Stunden-Fenster", fenster, ampel=True)
        y += 34
        self._balken(p, x, y, w - 40, k["woche_pct"], "Woche (7 Tage)", f"{int(k['woche_pct'] * 100)} %  ·  {nutzung.kurz(k['woche'])}", ampel=True)
        y += 34
        self._balken(p, x, y, w - 40, k["kontext_pct"], "Kontext der Sitzung",
                     f"{int(k['kontext_pct'] * 100)} %  ·  {nutzung.kurz(k['kontext'])} von {nutzung.kurz(k['kontext_max'])}", f.ORANGE)
        y += 30
        if not zeigen_stunden:
            return y
        return self._stunden(p, x, y, w, h, system_platz, k)

    def _stunden(self, p, x, y, w, h, system_platz, k):
        hoehe = min(64, h - y - system_platz - 40)
        if hoehe >= 28:
            y = self._kopf(p, x, y, "TOKEN PRO STUNDE (HEUTE)")
            maxwert = max(k["stunden"]) or 1
            jetzt = datetime.now().hour
            bw = (w - 40) / 24
            for i, v in enumerate(k["stunden"]):
                if i > jetzt:
                    break
                bh = max(2.0, v / maxwert * hoehe) if v else 1.5
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(f.ORANGE if i == jetzt else f.BLAU))
                p.drawRoundedRect(QRectF(x + i * bw, y + hoehe - bh, bw - 4, bh), 2, 2)
            y += hoehe + 18
        return y

    def _system_teil(self, p, x, y, w, h):
        s = self.sys or {}
        kopf = QColor(f.GEDAEMPFT)
        if not s:
            status = getattr(self.quelle, "status", "")
            if status:
                p.setPen(QColor(f.ORANGE if status.startswith("keine") else f.GEDAEMPFT))
                p.drawText(QRectF(x, y, w - 40, 60), Qt.TextFlag.TextWordWrap, status)
            return
        if y > 30:
            p.setPen(QPen(QColor(f.RAND), 1))
            p.drawLine(QPointF(x, y - 6), QPointF(x + w - 40, y - 6))
            y += 8
        an = self.bl.an
        y = self._kopf(p, x, y, "SYSTEM", s.get("modell", ""), w - 40)
        breit = w >= 640
        spalte = (w - 40 - 28) / 2 if breit else w - 40
        links_x, rechts_x = x, x + spalte + 28
        grenze = h - 14
        kombi = an("cpu") and an("netz") and bool(s.get("netz_verlauf"))
        hoehe_g = max(84 if kombi else 60, min(210 if kombi else 170, int((grenze - y) * (0.34 if kombi else 0.26))))
        ly = y
        if an("cpu") and ly + hoehe_g < grenze:
            self._verlaufsgraph(p, links_x, ly, spalte, hoehe_g, s["verlauf"], int(s["cpu"] * 100),
                                s.get("netz_verlauf") if kombi else None, s["netz"] if kombi else None)
            ly += hoehe_g + 20
        if an("ram"):
            reihen = [("RAM", s["ram"], f"{messwerte.groesse(s['ram_gb'][0])} / {messwerte.groesse(s['ram_gb'][1])}", f.ORANGE if s["ram"] > .85 else f.BLAU2)]
            if s["swap_gb"][1]:
                reihen.append(("Swap", s["swap"], f"{messwerte.groesse(s['swap_gb'][0])} / {messwerte.groesse(s['swap_gb'][1])}", f.BLAU2))
            for n, v, t, c in reihen:
                if ly + 14 < grenze:
                    self._balken(p, links_x, ly, spalte, v, n, t, c, links=52, rechts_b=130)
                    ly += 32
            if ly + 14 < grenze:
                p.setPen(kopf)
                p.drawText(QPointF(links_x, ly + 4), p.fontMetrics().elidedText(
                    f"Last {s['last']:.2f}  ·  {s['kerne']} Threads  ·  läuft seit {messwerte.laufzeit_text(s['laufzeit'])}", Qt.TextElideMode.ElideRight, int(spalte)))
                ly += 28
        if an("netz") and not kombi and s.get("netz_verlauf") and ly + 70 < grenze:
            hn = max(76, min(120, int((grenze - ly) * 0.22)))
            self._netzgraph(p, links_x, ly, spalte, hn, s["netz_verlauf"], f"Netz  ↓ {messwerte.rate(s['netz'][0])}   ↑ {messwerte.rate(s['netz'][1])}")
            ly += hn + 18
        if an("top") and s.get("top") and ly + 70 < grenze:
            ly = self._kopf(p, links_x, ly + 4, "TOP-PROZESSE", "CPU  ·  RAM", spalte)
            for name, cpu, rss in s["top"]:
                if ly + 14 >= grenze:
                    break
                p.setPen(QColor(f.TEXT))
                p.drawText(QRectF(links_x, ly - 10, spalte - 150, 20), Qt.AlignmentFlag.AlignVCenter,
                           p.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, int(spalte - 156)))
                p.setPen(QColor(f.ORANGE if cpu >= 50 else f.BLAU2))
                p.drawText(QRectF(links_x + spalte - 150, ly - 10, 70, 20), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, f"{cpu:.0f} %")
                p.setPen(kopf)
                p.drawText(QRectF(links_x + spalte - 76, ly - 10, 76, 20), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, messwerte.groesse(rss))
                ly += 22
        ry, rx = (y, rechts_x) if breit else (ly + 8, links_x)
        if an("temps") and s.get("temps") and ry + 40 < grenze:
            ry = self._kopf(p, rx, ry, "TEMPERATUREN")
            for name, grad in s["temps"]:
                if ry + 14 >= grenze:
                    break
                farbe = f.ROT if grad >= 85 else f.ORANGE if grad >= 70 else f.BLAU2
                self._balken(p, rx, ry, spalte, grad / 100, name, f"{grad:.0f} °C", farbe, links=64, rechts_b=64)
                ry += 30
            for rpm in s.get("luefter", [])[:2]:
                if ry + 14 < grenze:
                    p.setPen(kopf)
                    p.drawText(QPointF(rx, ry + 4), f"Lüfter   {rpm} U/min")
                    ry += 24
            ry += 10
        if an("platten") and s.get("platten") and ry + 40 < grenze:
            ry = self._kopf(p, rx, ry, "PLATTEN")
            for d in s["platten"][:6]:
                if ry + 14 >= grenze:
                    break
                ort = "System  /" if d["ort"] == "/" else d["ort"].replace(str(Path.home()), "~")
                pct = d["belegt"] / d["gesamt"]
                self._balken(p, rx, ry, spalte, pct, ort, f"{messwerte.groesse(d['belegt'])} / {messwerte.groesse(d['gesamt'])}",
                             f.ROT if pct > .92 else f.ORANGE if pct > .8 else f.BLAU2, links=96, rechts_b=120)
                ry += 30
            ry += 8
        if an("disk") and s.get("io_verlauf") and ry + 80 < grenze:
            hd = max(70, min(110, int((grenze - ry) * 0.3)))
            self._netzgraph(p, rx, ry, spalte, hd, s["io_verlauf"],
                            f"Platte  Lesen {messwerte.rate(s['io'][0])} · Schreiben {messwerte.rate(s['io'][1])}", farben=(f.BLAU2, f.ORANGE), mindest=1024 * 1024.0)
            ry += hd + 18
        if an("ollama") and self.ollama_daten is not None and ry + 50 < grenze:
            ry = self._ollama_teil(p, rx, ry, spalte, grenze)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(f.KACHEL))
        w, h = self.width(), self.height()
        x, y = 20, 18
        p.setFont(self.font())
        self.modell_feld = QRectF()
        if self.quelle.ki_da:
            y = self._ki_teil(p, x, y, w, h, system_platz=230)
        self._system_teil(p, x, y, w, h - (22 if self.quelle.ki_da else 0))
        if self.quelle.ki_da:
            p.setFont(self._schrift(10))
            p.setPen(QColor(f.GEDAEMPFT))
            grenze = "eingestellte Obergrenzen" if self.quelle.grenzen else "Obergrenze = höchster bisheriger Wert"
            fuss = f"Claude-Werte aus den lokalen Sitzungen  ·  Rechtsklick: Blöcke und Obergrenzen  ·  {grenze}"
            p.drawText(QPointF(x, h - 8), p.fontMetrics().elidedText(fuss, Qt.TextElideMode.ElideRight, w - 40))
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
        elif isinstance(self.inhalt, Monitor):
            self.inhalt.aufraeumen()
