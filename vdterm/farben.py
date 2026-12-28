"""Farben des Visual Death Cockpit: ruhiges Dunkelgrau, Orange für Titel, Blau für Kurven; Neongrün nur für „NEU“."""
from PyQt6.QtGui import QColor

BLAU, BLAU2, ORANGE, GRUEN, ROT = "#5aa0e6", "#5aa0e6", "#f5a623", "#39ff14", "#ff1020"
BG, KACHEL, KOPF, RAND, TEXT, GEDAEMPFT = "#1a1c22", "#1d1f26", "#252833", "#383b47", "#e7e8ec", "#9a9eab"
FELD, AKTIV, GUT = "#1d1f26", "#2c303b", "#3ddc5a"      # Balkengrund, gewählt/darüber, Zone „alles gut“
AMPEL = ((0.0, "#2ecc71"), (0.5, "#e8d44d"), (0.75, "#f5a623"), (1.0, "#ff1020"))   # Limit-Balken und CPU: grün → rot
SCHNELL = "#46e08a"      # Upload-Kurve (nicht das Neon-Grün für NEU)
MINT = "#7fd1ae"   # Erfolg (kein Türkis)

# Die 16 Terminalfarben im VD-Ton (kein Türkis: „cyan“ ist ein helles Blau)
ANSI = {
    "black": "#1b1e26", "red": "#e5484d", "green": MINT, "brown": "#ffb865", "yellow": "#ffb865", "blue": BLAU,
    "magenta": "#c58af9", "cyan": "#8ab4f8", "white": "#c9ccd6",
}
ANSI_HELL = {
    "black": "#4a4f60", "red": "#ff6b70", "green": "#9be3c6", "brown": "#ffd08a", "yellow": "#ffd08a", "blue": BLAU2,
    "magenta": "#d9a8ff", "cyan": "#b4cffb", "white": TEXT,
}
_BASIS16 = ["black", "red", "green", "brown", "blue", "magenta", "cyan", "white"]


def aus_256(i: int) -> QColor:
    if i < 8:
        return QColor(ANSI[_BASIS16[i]])
    if i < 16:
        return QColor(ANSI_HELL[_BASIS16[i - 8]])
    if i < 232:
        i -= 16
        r, g, b = i // 36, (i % 36) // 6, i % 6
        s = lambda v: 0 if v == 0 else 55 + v * 40   # noqa: E731
        return QColor(s(r), s(g), s(b))
    grau = 8 + (i - 232) * 10
    return QColor(grau, grau, grau)


def terminalfarbe(wert, fett: bool, vorgabe: QColor) -> QColor:
    """pyte liefert Namen („red“), 256er-Nummern („123“) oder 24-Bit-Hex („ff8800“)."""
    if wert in (None, "default"):
        return vorgabe
    if wert in ANSI:
        return QColor((ANSI_HELL if fett else ANSI)[wert])
    if isinstance(wert, str) and len(wert) == 6:
        try:
            return QColor(f"#{wert}")
        except ValueError:
            return vorgabe
    if isinstance(wert, str) and wert.isdigit():
        return aus_256(int(wert))
    return vorgabe
