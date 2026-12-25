"""Schwebende Befehlspalette: Verlauf, Hosts und Aktionen, mit einer Eingabezeile zum Filtern."""
import time

from PyQt6.QtCore import QEvent, QRect, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import QLabel, QLineEdit, QListWidget, QListWidgetItem, QStyle, QStyledItemDelegate, QWidget

from . import daten
from . import farben as f
from .design import symbol, symbol_zeichnen

ROLLE = Qt.ItemDataRole.UserRole
KOPF = "kopf"


class Zeilen(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(0, 26 if index.data(ROLLE + 1) == KOPF else 40)

    def paint(self, p, option, index):
        art, rechts, zeichen = index.data(ROLLE + 1), index.data(ROLLE + 2) or "", index.data(ROLLE + 3)
        r = option.rect
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if art == KOPF:
            fo = QFont(option.font)
            fo.setPixelSize(11)
            fo.setBold(True)
            fo.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.5)
            p.setFont(fo)
            p.setPen(QColor(f.BLAU2))
            p.drawText(r.adjusted(14, 6, 0, 0), Qt.AlignmentFlag.AlignVCenter, index.data(Qt.ItemDataRole.DisplayRole))
            return p.restore()
        aktiv = bool(option.state & QStyle.StateFlag.State_Selected)
        if aktiv:
            p.setPen(QPen(QColor(f.BLAU), 1))
            p.setBrush(QColor(47, 125, 246, 55))
            p.drawRoundedRect(QRectF(r).adjusted(4, 1, -4, -1), 12, 12)
        p.translate(r.x() + 18, r.y() + 11)
        symbol_zeichnen(p, zeichen, 18, f.BLAU2 if aktiv else f.GEDAEMPFT)
        p.translate(-(r.x() + 18), -(r.y() + 11))
        mono = art == "verlauf"
        fo = QFont("DejaVu Sans Mono" if mono else option.font.family())
        fo.setPixelSize(14 if mono else 14)
        p.setFont(fo)
        p.setPen(QColor(f.TEXT))
        text = index.data(Qt.ItemDataRole.DisplayRole)
        platz = r.width() - 60 - 130
        text = p.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, platz)
        p.drawText(QRect(r.x() + 50, r.y(), platz, r.height()), Qt.AlignmentFlag.AlignVCenter, text)
        kl = QFont(option.font)
        kl.setPixelSize(12)
        p.setFont(kl)
        p.setPen(QColor(f.GEDAEMPFT))
        p.drawText(QRect(r.right() - 150, r.y(), 120, r.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, rechts)
        if aktiv:
            p.setPen(QColor(f.ORANGE))
            p.drawText(QRect(r.right() - 30, r.y(), 20, r.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, "↵")
        p.restore()


class Palette(QWidget):
    """Deckt das Fenster ab (Klick daneben schließt) und trägt in der Mitte oben die Karte."""
    verlauf_einfuegen = pyqtSignal(str, bool)   # Befehl, sofort ausführen
    host_oeffnen = pyqtSignal(dict)

    def __init__(self, eltern: QWidget):
        super().__init__(eltern)
        self.aktionen: list[tuple[str, str, object]] = []
        self.eintraege: list[dict] = []
        self.hosts: list[dict] = []
        self.hide()
        self.karte = QWidget(self)
        self.karte.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.suche = QLineEdit(self.karte)
        self.suche.setPlaceholderText("Befehl, Verlauf oder Host …")
        self.suche.setStyleSheet("QLineEdit { background: transparent; border: none; font-size: 17px; padding: 0 4px; }")
        self.suche.textChanged.connect(self.fuellen)
        self.suche.installEventFilter(self)
        self.liste = QListWidget(self.karte)
        self.liste.setFrameShape(QListWidget.Shape.NoFrame)
        self.liste.setStyleSheet("QListWidget { background: transparent; border: none; outline: none; } QListWidget::item { border: none; }")
        self.liste.setItemDelegate(Zeilen(self.liste))
        self.liste.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.liste.setMouseTracking(True)
        self.liste.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
        self.liste.itemClicked.connect(lambda i: self.waehlen(i, False))
        self.fuss = QLabel("↑ ↓ wählen   ↵ einfügen   Strg ↵ ausführen   Esc schließt", self.karte)
        self.fuss.setStyleSheet(f"color:{f.GEDAEMPFT}; font-size:11px;")
        self.leer = QLabel("Nichts gefunden", self.karte)
        self.leer.setStyleSheet(f"color:{f.GEDAEMPFT};")
        self.leer.hide()

    # --- Aufbau ---
    def oeffnen(self, aktionen, hosts=None, eintraege=None):
        self.aktionen = aktionen
        self.hosts = daten.alle_hosts() if hosts is None else hosts
        self.eintraege = daten.verlauf(grenze=1500) if eintraege is None else eintraege
        self.setGeometry(self.parentWidget().rect())
        self._anordnen()
        self.suche.clear()
        self.fuellen("")
        self.show()
        self.raise_()
        self.suche.setFocus()

    def _anordnen(self):
        w = min(680, max(360, self.width() - 80))
        h = min(420, max(240, self.height() - 120))
        x, y = (self.width() - w) // 2, min(110, self.height() // 6)
        self.karte.setGeometry(x, y, w, h)
        self.suche.setGeometry(58, 14, w - 190, 36)
        self.liste.setGeometry(10, 70, w - 20, h - 70 - 34)
        self.fuss.setGeometry(26, h - 28, w - 52, 20)
        self.leer.setGeometry(26, 90, w - 52, 24)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._anordnen()

    def fuellen(self, text: str = ""):
        woerter = text.lower().split()
        passt = lambda s: all(w in s.lower() for w in woerter)   # noqa: E731
        gruppen = []
        v = [e for e in self.eintraege if passt(e["befehl"])][: 40 if woerter else 8]
        h = [x for x in self.hosts if passt(x["name"] + " " + x.get("adresse", ""))][:12]
        a = [x for x in self.aktionen if passt(x[0])]
        if woerter:
            gruppen = [("VERLAUF", v), ("HOSTS", h), ("AKTIONEN", a)]
        else:
            gruppen = [("HOSTS", h), ("VERLAUF", v), ("AKTIONEN", a)]
        self.liste.clear()
        erste = None
        for name, inhalt in gruppen:
            if not inhalt:
                continue
            kopf = QListWidgetItem(name)
            kopf.setData(ROLLE + 1, KOPF)
            kopf.setFlags(Qt.ItemFlag.NoItemFlags)
            self.liste.addItem(kopf)
            for x in inhalt:
                if name == "VERLAUF":
                    i = QListWidgetItem(x["befehl"])
                    i.setData(ROLLE, ("verlauf", x["befehl"]))
                    i.setData(ROLLE + 1, "verlauf")
                    i.setData(ROLLE + 2, daten.vor(x["zeit"]))
                    i.setData(ROLLE + 3, "clock")
                elif name == "HOSTS":
                    i = QListWidgetItem(x["name"])
                    i.setData(ROLLE, ("host", x))
                    i.setData(ROLLE + 1, "host")
                    i.setData(ROLLE + 2, x.get("adresse") or x["ziel"])
                    i.setData(ROLLE + 3, "host")
                else:
                    i = QListWidgetItem(x[0])
                    i.setData(ROLLE, ("aktion", x[2]))
                    i.setData(ROLLE + 1, "aktion")
                    i.setData(ROLLE + 2, "")
                    i.setData(ROLLE + 3, x[1])
                self.liste.addItem(i)
                erste = erste or i
        if erste:
            self.liste.setCurrentItem(erste)
        self.leer.setVisible(erste is None)

    # --- Bedienung ---
    def _schritt(self, d: int):
        n = self.liste.count()
        r = self.liste.currentRow()
        while 0 <= r + d < n:
            r += d
            if self.liste.item(r).flags() & Qt.ItemFlag.ItemIsEnabled:
                self.liste.setCurrentRow(r)
                return

    def eventFilter(self, o, e):
        if o is self.suche and e.type() == QEvent.Type.KeyPress:
            k = e.key()
            if k == Qt.Key.Key_Down:
                self._schritt(1)
                return True
            if k == Qt.Key.Key_Up:
                self._schritt(-1)
                return True
            if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                i = self.liste.currentItem()
                if i:
                    self.waehlen(i, bool(e.modifiers() & Qt.KeyboardModifier.ControlModifier))
                return True
            if k == Qt.Key.Key_Escape:
                self.schliessen()
                return True
        return super().eventFilter(o, e)

    def waehlen(self, item, sofort: bool):
        art, wert = item.data(ROLLE)
        self.schliessen()
        if art == "verlauf":
            self.verlauf_einfuegen.emit(wert, sofort)
        elif art == "host":
            self.host_oeffnen.emit(wert)
        else:
            wert()

    def schliessen(self):
        self.hide()
        p = self.parentWidget()
        if p:
            p.setFocus()
        self.geschlossen()

    def geschlossen(self):
        """Haken für das Hauptfenster: Fokus zurück ins Terminal."""

    def mousePressEvent(self, e):
        if not self.karte.geometry().contains(e.position().toPoint()):
            self.schliessen()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.schliessen()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(5, 6, 10, 150))
        k = self.karte.geometry()
        for i in range(18, 0, -2):
            p.setPen(QPen(QColor(0, 0, 0, 12), i * 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(k).adjusted(-i / 2, -i / 2 + 8, i / 2, i / 2 + 8), 22, 22)
        for i, a in ((7, 10), (5, 18), (3, 30)):
            p.setPen(QPen(QColor(255, 154, 46, a), i))
            p.drawRoundedRect(QRectF(k).adjusted(-i / 2, -i / 2, i / 2, i / 2), 22, 22)
        p.setPen(QPen(QColor("#3a4156"), 1))
        p.setBrush(QColor(18, 21, 30, 250))
        p.drawRoundedRect(QRectF(k), 22, 22)
        p.setPen(QPen(QColor(f.RAND), 1))
        p.drawLine(k.x() + 16, k.y() + 62, k.right() - 16, k.y() + 62)
        p.translate(k.x() + 24, k.y() + 22)
        symbol_zeichnen(p, "search", 22, f.ORANGE)
        p.end()
