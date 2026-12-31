"""Der Monitor im Kartenraster des Visual Death Cockpit, darüber die Faktenzeile mit der Modellwahl."""
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QDialog, QInputDialog, QMenu, QWidget

from . import farben as f
from . import limits, messwerte, nutzung
from .modellwahl import ModellDialog

RAND, LUECKE, INNEN = 10, 10, 16


def zone(anteil: float) -> str:
    """Zonenfarben des Cockpit: grün, ab 80 % orange, ab 95 % rot."""
    return f.ROT if anteil > 0.95 else f.ORANGE if anteil > 0.8 else f.GUT


def ampel(t: float) -> QColor:
    """Auslastung 0…1 auf der Skala f.AMPEL: wenig = grün, voll = rot."""
    t = max(0.0, min(1.0, t))
    for (a, fa), (b, fb) in zip(f.AMPEL, f.AMPEL[1:]):
        if t <= b:
            u, c, d = (t - a) / (b - a), QColor(fa), QColor(fb)
            return QColor(*(round(v + (w - v) * u) for v, w in zip(c.getRgb()[:3], d.getRgb()[:3])))
    return QColor(f.AMPEL[-1][1])


class Monitor(QWidget):
    """Systemmonitor; mit Claude Code auf dem Rechner zusätzlich der KI-Monitor. Mausrad blättert, wenn nicht alles passt."""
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
        self.versatz, self.inhalt_hoehe = 0.0, 0.0
        self.setMouseTracking(True)

    def titel(self) -> str:
        return "KI- & Systemmonitor — Claude Code" if self.quelle.ki_da else "Systemmonitor"

    def _system(self, d):
        self.sys = d
        self.update()

    def _ki(self, d):
        self.ki = d
        self.update()

    def _ollama(self, daten_):
        self.ollama_daten = daten_
        self.update()

    def aufraeumen(self):
        if isinstance(self.quelle, messwerte.FernQuelle):
            self.quelle.beenden()

    # --- Bedienung ---
    def mousePressEvent(self, e):
        self.aktiviert.emit()
        if e.button() == Qt.MouseButton.LeftButton and self.modell_feld.contains(e.position()):
            self.modell_waehlen()

    def mouseMoveEvent(self, e):
        if self.modell_feld.contains(e.position()):
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.unsetCursor()

    def wheelEvent(self, e):
        grenze = max(0.0, self.inhalt_hoehe - self.height())
        self.versatz = max(0.0, min(grenze, self.versatz - e.angleDelta().y() / 2))
        self.update()

    def modell_dialog(self) -> ModellDialog:
        k = self.ki or {}
        return ModellDialog(nutzung.modellname(k.get("modell", "")), limits.lesen().get("woche", (k.get("woche_pct", 0.0),))[0], k.get("kontext", 0), self.window())

    def modell_waehlen(self):
        d = self.modell_dialog()
        if d.exec() == QDialog.DialogCode.Accepted:
            self.modell_gewaehlt.emit(d.gewaehlt())
        d.deleteLater()

    def contextMenuEvent(self, e):
        m = QMenu(self)
        m.addSection("Angezeigte Karten")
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

    # --- Bausteine ---
    def _schrift(self, px: int, fett=False) -> QFont:
        s = QFont(self.font())
        s.setPixelSize(px)
        s.setBold(fett)
        return s

    def _text(self, p, r: QRectF, text: str, farbe=f.TEXT, px=13, fett=False, rechts=False, mitte=False) -> float:
        schrift = self._schrift(px, fett)
        p.setFont(schrift)
        p.setPen(QColor(farbe))
        fm = QFontMetricsF(schrift)
        text = fm.elidedText(text, Qt.TextElideMode.ElideRight, max(0.0, r.width()))
        seite = Qt.AlignmentFlag.AlignRight if rechts else Qt.AlignmentFlag.AlignHCenter if mitte else Qt.AlignmentFlag.AlignLeft
        p.drawText(r, seite | Qt.AlignmentFlag.AlignVCenter, text)
        return fm.horizontalAdvance(text)

    def _karte(self, p, r: QRectF, titel: str = "", neben: str = "") -> QRectF:
        """Zeichnet Karte und Titel, liefert die Innenfläche darunter."""
        p.setPen(QPen(QColor(f.RAND), 1))
        p.setBrush(QColor(f.KOPF))
        p.drawRoundedRect(r, 13, 13)
        x, y, w = r.x() + INNEN, r.y() + 11, r.width() - 2 * INNEN
        if not titel:
            return QRectF(x, y, w, r.height() - 22)
        breit = self._text(p, QRectF(x, y, w, 22), titel, f.ORANGE, 15, True)
        if neben:
            self._text(p, QRectF(x + breit + 10, y, w - breit - 10, 22), neben, f.GEDAEMPFT, 11, rechts=True)
        return QRectF(x, y + 30, w, r.bottom() - y - 30 - 10)

    def _balken(self, p, x, y, w, anteil: float, farbe: str | None = None):
        """8 px hoch wie im Cockpit; ohne Farbe läuft der Verlauf grün → rot über die ganze Schiene (Limits)."""
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(f.FELD))
        p.drawRoundedRect(QRectF(x, y, w, 8), 4, 4)
        anteil = max(0.0, min(1.0, anteil))
        if anteil <= 0:
            return
        if farbe:
            p.setBrush(QColor(farbe))
        else:
            g = QLinearGradient(x, 0, x + w, 0)
            for stelle, name in f.AMPEL:
                g.setColorAt(stelle, QColor(name))
            p.setBrush(g)
        p.drawRoundedRect(QRectF(x, y, max(8.0, w * anteil), 8), 4, 4)

    def _kurve(self, p, r: QRectF, reihen: list, hoechst: float, stand: str, legende=(), heiss=False):
        """Verlaufslinien mit Grundlinie, gestrichelter Mitte und Beschriftung darunter; heiss färbt nach Höhe."""
        if r.height() < 34:
            return
        unten, hoch = r.bottom() - 18, r.height() - 24
        p.setPen(QPen(QColor(f.RAND), 1))
        p.drawLine(QPointF(r.x(), unten), QPointF(r.right(), unten))
        p.setPen(QPen(QColor(f.RAND), 1, Qt.PenStyle.DashLine))
        p.drawLine(QPointF(r.x(), unten - hoch / 2), QPointF(r.right(), unten - hoch / 2))
        n = 120
        dx = r.width() / (n - 1)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for werte, farbe in reihen:
            if len(werte) < 2:
                continue
            weg = QPainterPath()
            for i, v in enumerate(werte):
                pt = QPointF(r.right() - (len(werte) - 1 - i) * dx, unten - max(0.0, min(1.0, v / hoechst)) * hoch)
                weg.lineTo(pt) if i else weg.moveTo(pt)
            if heiss:
                g = QLinearGradient(0, unten, 0, unten - hoch)
                for stelle, name in f.AMPEL:
                    g.setColorAt(stelle, QColor(name))
                p.setPen(QPen(QBrush(g), 2))
            else:
                p.setPen(QPen(QColor(farbe), 2))
            p.drawPath(weg)
        x = r.x()
        for name, farbe in legende:
            p.fillRect(QRectF(x, unten + 9, 10, 3), QColor(farbe))
            x += 15 + self._text(p, QRectF(x + 15, unten + 2, 90, 16), name, f.GEDAEMPFT, 11) + 12
        self._text(p, QRectF(x, unten + 2, r.right() - x, 16), stand, f.GEDAEMPFT, 11, rechts=True)

    # --- Karten ---
    def _fakten(self, p, r):
        i = self._karte(p, r)
        k, s = self.ki or {}, self.sys or {}
        werte = []
        if self.quelle.ki_da and self.bl.an("ki"):
            werte += [(nutzung.modellname(k["modell"]) if k else "…", "Modell"),
                      (nutzung.dauer(k["sitzung_min"]) if k.get("sitzung_min") else "–", "Sitzung"),
                      (nutzung.kurz(k.get("heute", 0)) + " Token", "heute")]
        if s:
            werte += [((s.get("modell") or "–").split(" with ")[0], f"{s['kerne']} Threads"), (f"{s['last']:.2f}".replace(".", ","), "Last"),
                      (messwerte.laufzeit_text(s["laufzeit"]), "läuft seit")]
        x = i.x()
        for wert, name in werte:
            ist_modell = name == "Modell" and not isinstance(self.quelle, messwerte.FernQuelle)
            fm = QFontMetricsF(self._schrift(15, True))
            text = wert + ("  ▾" if ist_modell else "")
            breite = max(fm.horizontalAdvance(text), QFontMetricsF(self._schrift(12)).horizontalAdvance(name)) + 4
            if x + breite > i.right():
                break
            self._text(p, QRectF(x, i.y() + 1, breite + 2, 20), text, f.ORANGE if ist_modell else f.TEXT, 15, True)
            self._text(p, QRectF(x, i.y() + 21, breite + 2, 18), name, f.GEDAEMPFT, 12)
            if ist_modell:
                self.modell_feld = QRectF(x - 8, r.y() + 4, breite + 16, r.height() - 8)
            x += breite + 30

    def _limits(self, p, r):
        echt = limits.lesen()
        i = self._karte(p, r, "Claude-Limits", "laut Claude Code" if echt else "Schätzung aus den lokalen Sitzungen")
        k = self.ki
        if not k:
            self._text(p, QRectF(i.x(), i.y(), i.width(), 20), "Nutzung wird gelesen …", f.GEDAEMPFT)
            return
        def zeile(name, schluessel, schaetzung, text):
            if schluessel not in echt:
                return (name, schaetzung, text, None)
            anteil, reset = echt[schluessel]
            wann = nutzung.uhrzeit(reset) if schluessel == "fenster" else datetime.fromtimestamp(reset).strftime("%d.%m. %H:%M")
            return (name, anteil, f"{round(anteil * 100)} %  ·  Reset {wann}", None)

        fenster = f"{int(k['fenster_pct'] * 100)} %  ·  Reset {nutzung.uhrzeit(k['fenster_reset'])}" if k["aktiv"] else "startet mit der nächsten Nachricht"
        zeilen = (zeile("5 Stunden", "fenster", k["fenster_pct"] if k["aktiv"] else 0, fenster),
                  zeile("Woche", "woche", k["woche_pct"], f"{int(k['woche_pct'] * 100)} %  ·  {nutzung.kurz(k['woche'])}"),
                  ("Kontext", k["kontext_pct"], f"{int(k['kontext_pct'] * 100)} %  ·  {nutzung.kurz(k['kontext'])} von {nutzung.kurz(k['kontext_max'])}", f.BLAU))
        rechts = min(230.0, i.width() * 0.45)
        for n, (name, anteil, text, farbe) in enumerate(zeilen):
            y = i.y() + n * 27
            self._text(p, QRectF(i.x(), y, 80, 20), name)
            self._balken(p, i.x() + 84, y + 6, max(20.0, i.width() - 84 - rechts - 10), anteil, farbe)
            self._text(p, QRectF(i.right() - rechts, y, rechts, 20), text, rechts=True, px=12, fett=True)

    def _stunden(self, p, r):
        i = self._karte(p, r, "Token je Stunde", "heute")
        k = self.ki
        if not k:
            return
        maxwert, jetzt = max(k["stunden"]) or 1, datetime.now().hour
        bw, hoch = i.width() / 24, i.height() - 16
        p.setPen(Qt.PenStyle.NoPen)
        for h, v in enumerate(k["stunden"]):
            bh = max(2.0, v / maxwert * hoch) if h <= jetzt else 2.0
            p.setBrush(QColor(f.ORANGE if h == jetzt else f.BLAU if h < jetzt else f.FELD))
            p.drawRoundedRect(QRectF(i.x() + h * bw, i.y() + hoch - bh, max(2.0, bw - 3), bh), 2, 2)
        for h in (0, 6, 12, 18):
            self._text(p, QRectF(i.x() + h * bw, i.y() + hoch + 2, 40, 14), f"{h} h", f.GEDAEMPFT, 10)

    def _cpu(self, p, r):
        s = self.sys
        i = self._karte(p, r, "Prozessor", f"{int(s['cpu'] * 100)} %")
        kerne = s.get("kern_last") or []
        takte = s.get("kern_ghz") or []
        y = i.y()
        if takte and i.height() > 170:
            mittel = f"{sum(takte) / len(takte):.2f} GHz".replace(".", ",")
            breit = self._text(p, QRectF(i.x(), y - 6, i.width(), 34), mittel, zone(s["cpu"]), 26, True)
            self._text(p, QRectF(i.x() + breit + 8, y + 2, i.width() - breit - 8, 20), "gerade, im Mittel", f.GEDAEMPFT)
            y += 32
        if kerne and i.width() / len(kerne) >= 22:
            sw = i.width() / len(kerne)
            saeule = min(34.0, sw - 8)
            hoch = max(36.0, min(130.0, i.height() - 150))
            for n, v in enumerate(kerne):
                mitte = i.x() + n * sw + sw / 2
                self._text(p, QRectF(mitte - 20, y - 3, 40, 14), f"{int(v * 100)}%", px=11, mitte=True)
                feld = QRectF(mitte - saeule / 2, y + 14, saeule, hoch)
                weg = QPainterPath()
                weg.addRoundedRect(feld, 6, 6)
                p.fillPath(weg, QColor(f.FELD))
                p.save()
                p.setClipPath(weg)
                p.fillRect(QRectF(feld.x(), feld.bottom() - hoch * v, saeule, hoch * v), QColor(zone(v)))
                p.restore()
                ghz = f"{takte[n]:.1f}".replace(".", ",") if n < len(takte) else ""
                self._text(p, QRectF(mitte - 20, y + hoch + 16, 40, 13), str(n), px=11, fett=True, mitte=True)
                if takte:
                    self._text(p, QRectF(mitte - 20, y + hoch + 29, 40, 13), ghz, f.GEDAEMPFT, 11, mitte=True)
            y += hoch + 46
        else:
            self._text(p, QRectF(i.x(), y, i.width(), 40), f"{int(s['cpu'] * 100)} %", zone(s["cpu"]), 30, True)
            y += 44
        self._kurve(p, QRectF(i.x(), y, i.width(), i.bottom() - y), [(s["verlauf"], f.BLAU)], 1.0, "bis 100 %", heiss=True)

    def _temps(self, p, r):
        s = self.sys
        i = self._karte(p, r, "Temperaturen", "°C")
        zeilen = [(n, g) for n, g in s["temps"]]
        for n, (name, grad) in enumerate(zeilen):
            y = i.y() + n * 25
            if y + 18 > i.bottom():
                return
            self._text(p, QRectF(i.x(), y, 74, 18), name)
            self._balken(p, i.x() + 80, y + 5, max(20.0, i.width() - 80 - 58), grad / 100, zone(grad / 100))
            self._text(p, QRectF(i.right() - 52, y, 52, 18), f"{grad:.0f} °C", fett=True, rechts=True)
        for n, rpm in enumerate(s.get("luefter", [])[:2]):
            y = i.y() + (len(zeilen) + n) * 25
            if y + 18 <= i.bottom():
                self._text(p, QRectF(i.x(), y, i.width(), 18), f"Lüfter {rpm} U/min", f.GEDAEMPFT)

    def _ram(self, p, r):
        s = self.sys
        belegt, gesamt = s["ram_gb"]
        i = self._karte(p, r, "Arbeitsspeicher", messwerte.groesse(gesamt))
        breit = self._text(p, QRectF(i.x(), i.y() - 4, i.width(), 38), f"{int(s['ram'] * 100)} %", zone(s["ram"]), 30, True)
        self._text(p, QRectF(i.x() + breit + 10, i.y() + 6, i.width() - breit - 10, 20), f"{messwerte.groesse(belegt)} belegt", f.GEDAEMPFT)
        self._balken(p, i.x(), i.y() + 40, i.width(), s["ram"], zone(s["ram"]))
        aus, aus_gesamt = s["swap_gb"]
        if aus_gesamt:
            self._text(p, QRectF(i.x(), i.y() + 56, i.width(), 18), "Auslagerung", f.GEDAEMPFT)
            self._text(p, QRectF(i.x(), i.y() + 56, i.width(), 18), f"{messwerte.groesse(aus)} von {messwerte.groesse(aus_gesamt)}", f.GEDAEMPFT, rechts=True)
            self._balken(p, i.x(), i.y() + 80, i.width(), s["swap"], zone(s["swap"]))

    def _netz(self, p, r):
        s = self.sys
        i = self._karte(p, r, "Netzwerk")
        rein, raus = s["netz"]
        self._text(p, QRectF(i.x(), i.y(), i.width() / 2, 18), f"↓ {messwerte.rate(rein)}", f.BLAU)
        self._text(p, QRectF(i.x() + i.width() / 2, i.y(), i.width() / 2, 18), f"↑ {messwerte.rate(raus)}", f.ORANGE, rechts=True)
        verlauf = s.get("netz_verlauf") or []
        spitze = max([max(a, b) for a, b in verlauf] + [10 * 1024.0])
        self._kurve(p, QRectF(i.x(), i.y() + 22, i.width(), i.height() - 22), [([a for a, _ in verlauf], f.BLAU), ([b for _, b in verlauf], f.ORANGE)],
                    spitze, f"bis {messwerte.rate(spitze)}", (("↓", f.BLAU), ("↑", f.ORANGE)))

    def _platten(self, p, r):
        s = self.sys
        i = self._karte(p, r, "Platten")
        y = i.y()
        kurve = self.bl.an("disk") and s.get("io_verlauf")
        for d in s["platten"][:6]:
            if y + 18 > i.bottom() - (62 if kurve else 0):
                break
            ort = "System /" if d["ort"] == "/" else d["ort"].replace(str(Path.home()), "~")
            anteil = d["belegt"] / d["gesamt"]
            self._text(p, QRectF(i.x(), y, 76, 18), ort)
            self._balken(p, i.x() + 80, y + 5, max(20.0, i.width() - 80 - 112), anteil, zone(anteil))
            self._text(p, QRectF(i.right() - 108, y, 108, 18), f"{messwerte.groesse(d['belegt'])} / {messwerte.groesse(d['gesamt'])}", px=11, rechts=True)
            y += 22
        if kurve:
            verlauf = s["io_verlauf"]
            spitze = max([max(a, b) for a, b in verlauf] + [1024 * 1024.0])
            self._kurve(p, QRectF(i.x(), y, i.width(), i.bottom() - y), [([a for a, _ in verlauf], f.BLAU), ([b for _, b in verlauf], f.ORANGE)],
                        spitze, f"bis {messwerte.rate(spitze)}", (("lesen", f.BLAU), ("schreiben", f.ORANGE)))

    def _ollama_karte(self, p, r):
        i = self._karte(p, r, "Ollama", "läuft")
        modelle = (self.ollama_daten or {}).get("modelle", [])
        if not modelle:
            self._text(p, QRectF(i.x(), i.y(), i.width(), 20), "kein Modell geladen", f.GEDAEMPFT)
        for n, m in enumerate(modelle[:5]):
            anteil = (m["vram"] / m["groesse"]) if m["groesse"] else 0.0
            y = i.y() + n * 23
            self._text(p, QRectF(i.x(), y, i.width() - 130, 20), m["name"])
            self._text(p, QRectF(i.right() - 130, y, 130, 20), f"{messwerte.groesse(m['groesse'])} · GPU {int(anteil * 100)} %", f.GEDAEMPFT, rechts=True)

    # --- Raster ---
    def _karten(self, spalten: int) -> list:
        """(Höhe, Breite in Spalten, Zeichenfunktion) in Reihenfolge; bei 2 und 3 Spalten werden die Zeilen aufgefüllt."""
        an, s, ki = self.bl.an, self.sys or {}, self.quelle.ki_da
        karten = [(62, spalten, self._fakten)]
        if ki and an("ki"):
            karten.append((126, 2, self._limits))
        if ki and an("stunden"):
            karten.append((126, 1 if spalten == 3 else 2, self._stunden))
        if not s:
            return karten
        if an("cpu"):
            karten.append((250, 2, self._cpu))
        if an("temps") and s.get("temps"):
            karten.append((250 if spalten == 3 else 182, 1, self._temps))
        if an("ram"):
            karten.append((182, 1, self._ram))
        if an("netz") and s.get("netz_verlauf") is not None:
            karten.append((182, 1, self._netz))
        if an("platten") and s.get("platten"):
            karten.append((182, 1, self._platten))
        if an("ollama") and self.ollama_daten is not None:
            karten.append((164, 1, self._ollama_karte))
        return karten

    def anordnen(self, breite: float, hoehe: float = 0.0) -> tuple[list, float]:
        """Verteilt die Karten auf Zeilen: [(Rechteck, Zeichenfunktion)], Gesamthöhe."""
        spalten = 3 if breite >= 840 else 2 if breite >= 520 else 1
        spalte = (breite - 2 * RAND - (spalten - 1) * LUECKE) / spalten
        zeilen, zeile, belegt = [], [], 0
        for mindest, breit, zeichnen in self._karten(spalten):
            breit = min(breit, spalten)
            if belegt + breit > spalten:
                zeilen.append(zeile)
                zeile, belegt = [], 0
            zeile.append([mindest, breit, zeichnen])
            belegt += breit
        if zeile:
            zeilen.append(zeile)
        hoehen = [max(k[0] for k in z) for z in zeilen]
        frei = hoehe - (sum(hoehen) + LUECKE * (len(zeilen) - 1) + 2 * RAND)
        wachsen = [n for n, z in enumerate(zeilen) if any(k[2] in (self._cpu, self._ram, self._netz, self._platten) for k in z)]
        for n in wachsen if frei > 0 else ():
            hoehen[n] += min(110.0, frei / len(wachsen))
        aus, y = [], float(RAND)
        for zeile, h in zip(zeilen, hoehen):
            zeile[-1][1] += spalten - sum(k[1] for k in zeile)      # letzte Karte füllt die Zeile
            x = float(RAND)
            for _, breit, zeichnen in zeile:
                w = breit * spalte + (breit - 1) * LUECKE
                aus.append((QRectF(x, y, w, h), zeichnen))
                x += w + LUECKE
            y += h + LUECKE
        return aus, y - LUECKE + RAND

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(f.BG))
        karten, self.inhalt_hoehe = self.anordnen(self.width(), self.height())
        self.versatz = max(0.0, min(self.versatz, self.inhalt_hoehe - self.height()))
        self.modell_feld = QRectF()
        p.translate(0, -self.versatz)
        for r, zeichnen in karten:
            zeichnen(p, r)
        self.modell_feld.translate(0, -self.versatz)
        status = getattr(self.quelle, "status", "")
        if not self.sys and status:
            self._text(p, QRectF(RAND, self.inhalt_hoehe, self.width() - 2 * RAND, 24), status, f.ORANGE if status.startswith("keine") else f.GEDAEMPFT)
        p.end()
