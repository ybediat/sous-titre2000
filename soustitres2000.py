"""Sous-titres 2000 : point de départ de l'application (lancer.bat, lancer.sh, compiler.bat)."""

import locale
import os
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from commun import WINDOWS
from interface import outils_ui
from interface.fenetre import NOM, Fenetre, surveiller
from interface.theme import Theme
from telechargement import effacer_vieux_cookies


def main():
    if not WINDOWS:     # mpv ne sait se poser dans une fenêtre que par X11 (XWayland au besoin)
        os.environ.setdefault("QT_QPA_PLATFORM", "xcb")
    if WINDOWS:     # barre des tâches : l'icône de l'application, pas celle de Python
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SousTitres2000")
        except Exception:
            pass
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_DontCreateNativeWidgetSiblings)    # une seule vraie fenêtre : mpv
    app = QApplication(sys.argv)
    locale.setlocale(locale.LC_NUMERIC, "C")        # exigé par mpv, et Qt vient de le changer
    app.setApplicationName("SousTitres2000")
    app.setApplicationDisplayName(NOM)
    app.setDesktopFileName("soustitres2000")
    app.setStyle("Fusion")                          # le même aspect sous Windows et Linux
    app.setWindowIcon(QIcon(str(Path(__file__).resolve().parent / "icone.ico")))
    outils_ui.preparer_relais()
    theme = Theme(app)
    effacer_vieux_cookies()
    fenetre = Fenetre(theme)
    surveiller(fenetre)
    ecran = app.primaryScreen().availableGeometry()
    fenetre.resize(min(1380, ecran.width() - 40), min(880, ecran.height() - 60))
    fenetre.show()
    if len(sys.argv) > 1:       # fichiers déposés sur l'exe
        fenetre.ajouter_fichiers(sys.argv[1:])
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
