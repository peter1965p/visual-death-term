"""Modellwahl für Claude Code: alle Modelle mit Verbrauch und eine Empfehlung zur Aufgabe.

Die Empfehlung entsteht lokal aus Stichwörtern, kostet also keine Token.
"""
import re

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QButtonGroup, QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QRadioButton, QVBoxLayout

from . import farben as f

# Verbrauch = API-Listenpreis im Verhältnis zu Sonnet (Stand 27.12.2026). Wie das Pro-Limit genau zählt, ist nicht veröffentlicht.
MODELLE = (
    ("haiku", "Haiku 5.5", "ab 0,05 ×", "Kleinkram: kurze Fragen, Tippfehler, Umbenennen, Übersetzen, Commit-Texte"),
    ("sonnet", "Sonnet 5.6", "1 ×", "Alltag: Funktionen bauen, Fehler beheben, Oberflächen, Skripte, Texte"),
    ("opusplan", "Opus-Plan", "1–2 ×", "Opus plant, Sonnet setzt um: größere Vorhaben (Planmodus mit Umschalt+Tab)"),
    ("opus", "Opus 5.6", "2 ×", "Schwieriges: Architektur, Sicherheit, hartnäckige Fehler, großer Umbau"),
    ("fable", "Fable 5.2", "4 ×", "Sehr lange, sehr schwere Aufgaben. Im Pro-Abo evtl. nur über Zusatzguthaben"),
)

STICHWOERTER = {      # Wortanfänge; geprüft wird von oben nach unten
    "fable": r"über nacht|tagelang|ganze[sn]? (projekt|codebase|system)|von grund auf|autonom|kommt nicht weiter",
    "opusplan": r"plane?\b|konzept|neue app|neues programm|mehrere schritte|feature komplett|großes? (feature|vorhaben)",
    "opus": r"architektur|sicherheit|security|audit|pentest|race|deadlock|speicherleck|refactor|umbau|migration|review|schwierig|"
            r"komplex|hartnäckig|immer noch|schon wieder|plexcall|verschlüssel|zahlung|stripe",
    "haiku": r"tippfehler|rechtschreib|hashtag|übersetz|umbenenn|commit|zusammenfass|kurze frage|was ist|was heißt|formulier|kürz",
}


def empfehlen(aufgabe: str, woche_pct: float = 0.0) -> tuple[str, str]:
    """Liefert (Kurzname, Begründung)."""
    text = aufgabe.lower()
    kurz = next((k for k, muster in STICHWOERTER.items() if re.search(r"\b(" + muster + ")", text)), "sonnet")
    if not text.strip():
        return "sonnet", "Sonnet ist der günstige Normalfall. Beschreib die Aufgabe für eine genauere Empfehlung."
    grund = {"haiku": "Einfache Aufgabe, das schafft das sparsamste Modell.",
             "sonnet": "Normale Entwicklungsarbeit, bestes Verhältnis aus Können und Verbrauch.",
             "opusplan": "Größeres Vorhaben: gründlich planen, günstig umsetzen.",
             "opus": "Hier lohnt sich mehr Denkleistung, sonst kosten Fehlversuche mehr.",
             "fable": "Sehr groß oder festgefahren. Erst Opus versuchen ist billiger."}[kurz]
    if kurz == "fable":
        kurz = "opus"
    if woche_pct >= 0.5 and kurz == "opus":
        return "opusplan", f"Schwierige Aufgabe, aber die Woche ist schon zu {int(woche_pct * 100)} % verbraucht: nur das Planen mit Opus."
    return kurz, grund


class ModellDialog(QDialog):
    def __init__(self, aktuell: str = "", woche_pct: float = 0.0, kontext: int = 0, eltern=None):
        super().__init__(eltern)
        self.setWindowTitle("Modell wählen")
        self.setMinimumWidth(640)
        self.woche_pct = woche_pct
        z = QVBoxLayout(self)
        z.setSpacing(10)
        self.aufgabe = QLineEdit()
        self.aufgabe.setPlaceholderText("Was hast du vor?  z. B. „Fehler beim Login beheben“")
        z.addWidget(self.aufgabe)
        self.gruppe = QButtonGroup(self)
        self.knoepfe = {}
        for kurz, name, verbrauch, wofuer in MODELLE:
            k = QRadioButton(f"{name}   ·   {verbrauch}" + ("   ·   läuft gerade" if name == aktuell else ""))
            k.setStyleSheet(f"QRadioButton {{ font-weight:600; }} QRadioButton:checked {{ color:{f.ORANGE}; }}")
            text = QLabel(wofuer)
            text.setStyleSheet(f"color:{f.GEDAEMPFT}; padding-left:24px;")
            self.gruppe.addButton(k)
            self.knoepfe[kurz] = k
            z.addWidget(k)
            z.addWidget(text)
        self.rat = QLabel()
        self.rat.setWordWrap(True)
        self.rat.setStyleSheet(f"color:{f.ORANGE}; font-weight:600;")
        z.addWidget(self.rat)
        hinweis = "Verbrauch nach API-Preisen, als Richtwert für dein Limit."
        if kontext > 50_000:
            hinweis += f" Ein Wechsel liest die {kontext // 1000} k Kontext neu ein: am günstigsten zu Beginn oder nach /clear."
        h = QLabel(hinweis)
        h.setWordWrap(True)
        h.setStyleSheet(f"color:{f.GEDAEMPFT}; font-size:11px;")
        z.addWidget(h)
        leiste = QHBoxLayout()
        leiste.addStretch(1)
        ab = QPushButton("Abbrechen")
        ab.clicked.connect(self.reject)
        self.wechseln = QPushButton("Wechseln")
        self.wechseln.setDefault(True)
        self.wechseln.clicked.connect(self.accept)
        leiste.addWidget(ab)
        leiste.addWidget(self.wechseln)
        z.addLayout(leiste)
        self.aufgabe.textChanged.connect(self._raten)
        self._raten("")
        self.aufgabe.setFocus(Qt.FocusReason.OtherFocusReason)

    def _raten(self, text: str):
        kurz, grund = empfehlen(text, self.woche_pct)
        self.knoepfe[kurz].setChecked(True)
        name = next(m[1] for m in MODELLE if m[0] == kurz)
        self.rat.setText(f"Empfehlung: {name}. {grund}")

    def gewaehlt(self) -> str:
        return next(k for k, knopf in self.knoepfe.items() if knopf.isChecked())
