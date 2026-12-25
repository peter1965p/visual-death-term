"""Visual Death Term: python3 -m vdterm [--ordner PFAD] [--rahmen] [-e BEFEHL …]"""
import os
import sys


def main() -> int:
    args = sys.argv[1:]
    ordner, befehl, rahmen = None, None, None
    while args:
        a = args.pop(0)
        if a in ("-h", "--help"):
            print(__doc__)
            return 0
        if a in ("--version", "-V"):
            from . import VERSION
            print(VERSION)
            return 0
        if a == "--rahmen":
            rahmen = True
        elif a in ("--ordner", "--workdir") and args:
            ordner = args.pop(0)
        elif a.startswith("--ordner="):
            ordner = a.split("=", 1)[1]
        elif a in ("-e", "--") and args:
            befehl, args = args, []
        elif a.startswith("-"):
            # andere Programme rufen „ein Terminal“ mit allerlei Optionen auf (--hold, -T Titel …): nie daran scheitern
            if a in ("-T", "-t", "--title", "-name", "--name", "-class", "--class", "--profile") and args:
                args.pop(0)
        elif os.path.isdir(a):
            ordner = a
    if ordner and not os.path.isdir(ordner):
        ordner = None
    if not ordner:   # Aufrufe wie „Terminal hier öffnen“ setzen den Arbeitsordner; aus dem Menü startet es im Programmordner
        cwd, programm = os.getcwd(), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if cwd != "/" and not (cwd + "/").startswith(programm + "/"):
            ordner = cwd
    from PyQt6.QtWidgets import QApplication
    from .fenster import Hauptfenster
    from . import VERSION  # noqa: F401
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Visual Death Term")
    app.setDesktopFileName("visual-death-term")
    app.styleHints().setColorScheme(__import__("PyQt6.QtCore", fromlist=["Qt"]).Qt.ColorScheme.Dark)
    fenster = Hauptfenster(ordner=ordner, befehl=befehl, rahmen=rahmen)
    fenster.show()
    code = app.exec()
    if getattr(fenster, "neustart", False):
        os.execv(sys.executable, [sys.executable, "-m", "vdterm", *sys.argv[1:]])
    return code


if __name__ == "__main__":
    raise SystemExit(main())
