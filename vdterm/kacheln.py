"""Kacheln: Rahmen mit Kopfzeile um ein Terminal oder den Monitor, dazu die Suchleiste."""
from PyQt6.QtCore import QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QToolButton, QVBoxLayout, QWidget

from . import farben as f
from .design import haende, symbol
from .emulator import Terminal
from .monitor import Monitor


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
        p.setPen(QPen(QColor(f.ORANGE if self.aktiv else f.RAND), 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r, 13, 13)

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
        self.punkt.setStyleSheet("color:#4a4e5c; font-size:11px;")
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
        self.punkt.setStyleSheet(f"color:{f.ORANGE if a else '#4a4e5c'}; font-size:11px;")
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
