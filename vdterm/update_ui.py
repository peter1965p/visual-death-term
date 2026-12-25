"""Bedienung des Selbst-Updates: im Hintergrund prüfen, vor dem Einspielen fragen, danach neu starten."""
from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtWidgets import QApplication, QMessageBox

from . import VERSION, update


class _Arbeit(QThread):
    fertig = pyqtSignal(object, str)

    def __init__(self, tun, eltern):
        super().__init__(eltern)
        self.tun = tun

    def run(self):
        try:
            self.fertig.emit(self.tun(), "")
        except Exception as e:  # noqa: BLE001 – Netz oder git dürfen das Programm nicht stören
            self.fertig.emit(None, str(e)[:300])


def suchen(fenster, laut: bool = False):
    """laut: von Hand ausgelöst, dann auch „ist aktuell“ und Fehler zeigen."""
    if update.paketverwaltet():
        if laut:
            QMessageBox.information(fenster, "Update", "Dieses Programm wird von pacman verwaltet. Neue Versionen kommen mit: sudo pacman -Syu")
        return
    if getattr(fenster, "update_arbeit", None) and fenster.update_arbeit.isRunning():
        return

    def gefunden(angaben, fehler):
        if fehler:
            return QMessageBox.warning(fenster, "Update", f"Update-Suche nicht möglich: {fehler}") if laut else None
        if not angaben:
            return QMessageBox.information(fenster, "Update", f"Version {VERSION} ist aktuell.") if laut else None
        frage = f"Version {angaben['version']} ist da (installiert: {VERSION}).\n\n{angaben['notizen'][:600]}\n\nJetzt einspielen und neu starten?"
        if QMessageBox.question(fenster, "Update", frage) == QMessageBox.StandardButton.Yes:
            einspielen(fenster, angaben)

    fenster.update_arbeit = _Arbeit(update.pruefen, fenster)
    fenster.update_arbeit.fertig.connect(gefunden)
    fenster.update_arbeit.start()


def einspielen(fenster, angaben):
    def fertig(_, fehler):
        if fehler:
            return QMessageBox.warning(fenster, "Update", fehler)
        fenster.neustart = True
        fenster.beenden = True
        QApplication.instance().quit()

    fenster.hinweis("Update wird geladen …")
    fenster.update_arbeit = _Arbeit(lambda: update.aktualisieren(angaben), fenster)
    fenster.update_arbeit.fertig.connect(fertig)
    fenster.update_arbeit.start()
