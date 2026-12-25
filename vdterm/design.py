"""Gezeichnete Symbole, Logo und Stilvorlage."""
from PyQt6.QtCore import QPointF, QRectF, QSize, Qt
from PyQt6.QtGui import QBrush, QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PyQt6.QtWidgets import QAbstractButton, QTabBar, QWidget

from . import farben as f

_cache: dict = {}


def _pen(farbe, breite=1.7):
    return QPen(QColor(farbe), breite, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)


def _kasten(p, x, y, w, h, r, farbe, fuellen=False):
    p.setPen(_pen(farbe))
    p.setBrush(QColor(farbe) if fuellen else Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(x, y, w, h), r, r)


def symbol_zeichnen(p: QPainter, art: str, s: float, farbe: str):
    p.setPen(_pen(farbe))
    p.setBrush(Qt.BrushStyle.NoBrush)
    L = lambda x1, y1, x2, y2: p.drawLine(QPointF(s * x1, s * y1), QPointF(s * x2, s * y2))   # noqa: E731
    if art == "plus":
        L(.5, .2, .5, .8); L(.2, .5, .8, .5)
    elif art == "close":
        L(.28, .28, .72, .72); L(.72, .28, .28, .72)
    elif art == "min":
        L(.25, .6, .75, .6)
    elif art == "max":
        _kasten(p, s * .26, s * .26, s * .48, s * .48, 2, farbe)
    elif art == "restore":
        _kasten(p, s * .22, s * .34, s * .44, s * .44, 2, farbe); L(.34, .24, .76, .24); L(.76, .24, .76, .66)
    elif art == "split":
        _kasten(p, 1, 2, s - 2, s - 4, 3, farbe); L(.5, 0.11, .5, .89)
    elif art == "split_unten":
        _kasten(p, 1, 2, s - 2, s - 4, 3, farbe); L(.06, .5, .94, .5)
    elif art == "search":
        p.drawEllipse(QPointF(s * .43, s * .43), s * .28, s * .28); L(.65, .65, .86, .86)
    elif art == "paste":
        _kasten(p, s * .2, s * .18, s * .6, s * .7, 3, farbe); _kasten(p, s * .36, s * .08, s * .28, s * .2, 2, farbe, True)
    elif art == "menu":
        for i in range(3):
            L(.18, .28 + i * .22, .82, .28 + i * .22)
    elif art == "copy":
        _kasten(p, s * .3, s * .12, s * .55, s * .62, 3, farbe); _kasten(p, s * .12, s * .28, s * .55, s * .62, 3, farbe)
    elif art == "host":
        _kasten(p, 2, 3, s - 4, s * .36, 3, farbe); _kasten(p, 2, s * .55, s - 4, s * .32, 3, farbe)
    elif art == "clock":
        p.drawEllipse(QPointF(s / 2, s / 2), s * .38, s * .38); L(.5, .5, .5, .25); L(.5, .5, .7, .55)
    elif art == "bolt":
        p.drawPolyline(QPolygonF([QPointF(s * x, s * y) for x, y in ((.58, .1), (.3, .55), (.5, .55), (.42, .9), (.72, .42), (.52, .42))]))
    elif art == "grid":
        for i in range(2):
            for j in range(2):
                _kasten(p, s * (.12 + i * .42), s * (.12 + j * .42), s * .34, s * .34, 2, farbe)
    elif art == "monitor":
        _kasten(p, s * .1, s * .16, s * .8, s * .55, 3, farbe); L(.35, .86, .65, .86); L(.5, .71, .5, .86)


def symbol(art: str, farbe: str = f.TEXT, groesse: int = 18) -> QIcon:
    schluessel = (art, farbe, groesse)
    if schluessel not in _cache:
        pm = QPixmap(groesse * 2, groesse * 2)
        pm.setDevicePixelRatio(2)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        symbol_zeichnen(p, art, groesse, farbe)
        p.end()
        _cache[schluessel] = QIcon(pm)
    return _cache[schluessel]


def logo_zeichnen(p: QPainter, x: float, y: float, s: float):
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(QColor(f.RAND), 1))
    p.setBrush(QColor("#0b0d12"))
    p.drawRoundedRect(QRectF(x, y, s, s), s * .24, s * .24)
    g = QLinearGradient(x, y, x + s, y + s)
    g.setColorAt(0, QColor(f.BLAU))
    g.setColorAt(1, QColor(f.ORANGE))
    p.setPen(QPen(QBrush(g), s * .11, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPolyline(QPolygonF([QPointF(x + s * .30, y + s * .30), QPointF(x + s * .52, y + s * .50), QPointF(x + s * .30, y + s * .70)]))
    p.drawLine(QPointF(x + s * .58, y + s * .72), QPointF(x + s * .76, y + s * .72))
    p.restore()


def logo_bild(s: int = 256) -> QPixmap:
    pm = QPixmap(s, s)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    logo_zeichnen(p, 1, 1, s - 2)
    p.end()
    return pm


class FensterKnopf(QAbstractButton):
    """Knopf der Fensterleiste im Stil der VisualDeath-Fensterdekoration: Kreis mit Ring (Schließen orange, sonst blau),
    beim Überfahren gefüllt, bei inaktivem Fenster blass. Maße und Zeichnung stammen aus den SVGs der Dekoration."""

    def __init__(self, art: str, eltern=None):
        super().__init__(eltern)
        self.art = art
        self.setFixedSize(26, 26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def sizeHint(self):
        return QSize(26, 26)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        aktiv = self.window().isActiveWindow() if self.window() else True
        p.setOpacity(1.0 if aktiv else 0.45)
        ring = QColor("#ff8a1f" if self.art == "close" else "#2f7df6")
        fuell = QColor(ring)
        fuell.setAlphaF(1.0 if self.isDown() else 0.85 if self.underMouse() else 0.0)
        p.translate(4, 4)                                   # 18×18 im 26×26-Feld
        p.setPen(QPen(ring, 1))
        p.setBrush(fuell)
        p.drawEllipse(QPointF(9, 9), 7.8, 7.8)
        glyph = QColor("#ffffff" if (self.underMouse() or self.isDown()) else "#e6edf7")
        p.setPen(QPen(glyph, 1.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.MiterJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        if self.art == "close":
            p.drawLine(QPointF(6, 6), QPointF(12, 12))
            p.drawLine(QPointF(12, 6), QPointF(6, 12))
        elif self.art == "max":
            p.drawRect(QRectF(5.5, 5.5, 7, 7))
        elif self.art == "min":
            p.drawLine(QPointF(5.5, 11.5), QPointF(12.5, 11.5))
        elif self.art == "restore":
            w = QPainterPath()
            w.addRect(QRectF(5.5, 7.5, 5, 5))
            w.moveTo(7.5, 7.5)
            w.lineTo(7.5, 5.5)
            w.lineTo(12.5, 5.5)
            w.lineTo(12.5, 10.5)
            w.lineTo(10.5, 10.5)
            p.drawPath(w)
        p.end()


def haende(wurzel: QWidget):
    """Alle Knöpfe und Reiter zeigen die Hand (sonst bleibt unter Wayland der Textcursor vom Terminal hängen)."""
    for w in wurzel.findChildren(QAbstractButton):
        w.setCursor(Qt.CursorShape.PointingHandCursor)
    for w in wurzel.findChildren(QTabBar):
        w.setCursor(Qt.CursorShape.PointingHandCursor)
    if isinstance(wurzel, (QAbstractButton, QTabBar)):
        wurzel.setCursor(Qt.CursorShape.PointingHandCursor)


STIL = f"""
* {{ font-family: "Noto Sans", "DejaVu Sans", sans-serif; font-size: 13px; color: {f.TEXT}; }}
QToolTip {{ background: {f.KOPF}; color: {f.TEXT}; border: 1px solid {f.RAND}; padding: 4px 8px; }}
QMenu {{ background: #12151c; border: 1px solid #3a4156; border-radius: 10px; padding: 6px; }}
QMenu::item {{ padding: 7px 26px 7px 14px; border-radius: 6px; }}
QMenu::item:selected {{ background: #1f3b6e; }}
QMenu::item:disabled {{ color: {f.GEDAEMPFT}; }}
QMenu::separator {{ height: 1px; background: {f.RAND}; margin: 5px 8px; }}
QPushButton#knopf, QToolButton#knopf {{ background: #1d212b; border: 1px solid {f.RAND}; border-radius: 17px; padding: 0 14px; min-height: 32px; }}
QPushButton#knopf:hover, QToolButton#knopf:hover {{ border-color: {f.BLAU}; background: #1a2740; }}
QPushButton#knopf:pressed, QToolButton#knopf:pressed {{ background: #14264a; }}
QToolButton#rund {{ background: #1d212b; border: 1px solid {f.RAND}; border-radius: 17px; min-width: 34px; max-width: 34px; min-height: 32px; max-height: 32px; }}
QToolButton#rund::menu-indicator {{ image: none; width: 0; }}
QToolButton#rund:hover {{ border-color: {f.BLAU}; background: #1a2740; }}
QToolButton#klein {{ background: transparent; border: none; border-radius: 6px; padding: 3px; }}
QToolButton#klein:hover {{ background: #232838; }}
QToolButton#fensterknopf {{ background: transparent; border: none; border-radius: 8px; min-width: 34px; min-height: 28px; }}
QToolButton#fensterknopf:hover {{ background: #232838; }}
QToolButton#schliessen:hover {{ background: {f.ROT}; }}
QLineEdit {{ background: #0b0d12; border: 1px solid {f.RAND}; border-radius: 12px; padding: 6px 12px; selection-background-color: {f.BLAU}; }}
QLineEdit:focus {{ border-color: {f.ORANGE}; }}
QTabBar {{ background: transparent; }}
QTabBar::tab {{ background: #1a1e29; color: {f.GEDAEMPFT}; border: 1px solid {f.RAND}; border-radius: 15px; padding: 6px 8px 6px 16px; margin: 4px 8px 4px 0; min-width: 90px; max-width: 220px; }}
QTabBar::tab:selected {{ color: {f.TEXT}; border-color: {f.BLAU}; background: #14264a; }}
QTabBar::tab:hover:!selected {{ border-color: #46506a; color: {f.TEXT}; }}
QSplitter::handle {{ background: transparent; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollBar:horizontal {{ height: 6px; background: transparent; }}
QScrollBar::handle:horizontal {{ background: #2a2f3c; border-radius: 3px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QDialog, QMessageBox, QInputDialog {{ background: #12151c; }}
QPushButton {{ background: #1d212b; border: 1px solid {f.RAND}; border-radius: 8px; padding: 6px 16px; }}
QPushButton:hover {{ border-color: {f.BLAU}; }}
QPushButton:default {{ border-color: {f.BLAU}; }}
"""
