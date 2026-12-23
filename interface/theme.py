"""Couleurs, polices et style. Le velours d'une salle (prune), le framboise pour la piste qu'on travaille, le bleu
pour celle qui est déjà en phase. Suit le thème clair ou sombre du système."""

from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QPalette

CLAIR = {
    "fond": "#ffffff", "encre": "#2b1020", "doux": "#6f5163", "champ": "#f8e6ec", "champ2": "#f1d2dc",
    "trait": "#e6cbd6", "velours": "#4a1231", "velours2": "#67304d", "sur_velours": "#fdeef3", "sur_velours_doux": "#e3b7c9",
    "accent": "#c8103f", "accent2": "#a90c34", "sur_accent": "#ffffff", "guide": "#2444c4", "sur_guide": "#ffffff",
    "guide_doux": "#dfe5ff", "onde": "#8c5f77",
}
SOMBRE = {
    "fond": "#1d0d17", "encre": "#fbeef3", "doux": "#cba9ba", "champ": "#35182a", "champ2": "#4a2239",
    "trait": "#50293f", "velours": "#2c0f20", "velours2": "#4d2a3f", "sur_velours": "#fdeef3", "sur_velours_doux": "#e3b7c9",
    "accent": "#ff5c85", "accent2": "#ff7b9c", "sur_accent": "#2b0413", "guide": "#9db0ff", "sur_guide": "#0f1850",
    "guide_doux": "#25306b", "onde": "#a87f95",
}
C = dict(CLAIR)         # couleurs du moment : le même dictionnaire est mis à jour quand le thème change
FAMILLE = "Archivo"


def couleur(nom):
    return QColor(C[nom])


def police(taille, graisse=QFont.Weight.Normal):
    """Taille en pixels logiques : Qt l'agrandit seul sur les écrans en 125 % ou 150 %."""
    f = QFont(FAMILLE)
    f.setPixelSize(taille)
    f.setWeight(graisse)
    return f


def style():
    c = C
    return f"""
* {{ font-family: "{FAMILLE}"; font-size: 15px; color: {c['encre']}; }}
QMainWindow, QDialog, QStackedWidget, #page, #inspecteur, #panneau, QScrollArea, QScrollArea > QWidget > QWidget {{ background: {c['fond']}; }}
QScrollArea {{ border: 0; }}
QLabel {{ background: transparent; }}
QLabel[genre="titre"] {{ font-size: 24px; font-weight: 700; }}
QLabel[genre="grand"] {{ font-size: 40px; font-weight: 700; color: {c['sur_velours']}; }}
QLabel[genre="page"] {{ font-size: 32px; font-weight: 700; }}
QLabel[genre="gros"] {{ font-size: 20px; font-weight: 600; }}
QLabel[genre="sous"] {{ font-size: 17px; font-weight: 700; }}
QLabel[genre="gras"] {{ font-weight: 600; }}
QLabel[genre="doux"] {{ color: {c['doux']}; font-size: 14px; }}
QLabel[genre="phrase"] {{ font-size: 20px; font-weight: 600; }}
QLabel[genre="etat"] {{ background: {c['champ']}; border-radius: 5px; padding: 2px 9px; font-size: 13px; }}
QLabel[genre="fait"] {{ background: {c['guide_doux']}; border-radius: 5px; padding: 2px 9px; font-size: 13px; }}
QLabel[genre="velours"] {{ color: {c['sur_velours_doux']}; font-size: 14px; }}

QPushButton {{ background: {c['champ']}; border: 2px solid transparent; border-radius: 8px; padding: 8px 16px; font-weight: 600; min-height: 22px; }}
QPushButton:hover {{ background: {c['champ2']}; }}
QPushButton:focus {{ border-color: {c['guide']}; }}
QPushButton:disabled {{ color: {c['doux']}; background: {c['champ']}; }}
QPushButton[genre="principal"] {{ background: {c['accent']}; color: {c['sur_accent']}; }}
QPushButton[genre="principal"]:hover {{ background: {c['accent2']}; }}
QPushButton[genre="principal"]:disabled {{ background: {c['champ2']}; color: {c['doux']}; }}
QPushButton[genre="lien"] {{ background: transparent; text-decoration: underline; padding: 6px 6px; }}
QPushButton[genre="lien"]:hover {{ color: {c['accent']}; }}
QPushButton[genre="puce"] {{ border: 2px solid {c['trait']}; background: transparent; border-radius: 17px; padding: 5px 14px; }}
QPushButton[genre="puce"]:hover {{ background: {c['champ']}; }}
QPushButton[genre="puce"]:focus {{ border-color: {c['guide']}; }}
QPushButton[genre="puce"]:checked {{ background: {c['accent']}; border-color: {c['accent']}; color: {c['sur_accent']}; }}
QPushButton[genre="puce"]:checked:focus {{ border-color: {c['guide']}; }}
QPushButton[genre="titre"] {{ background: transparent; font-size: 20px; font-weight: 700; text-align: left; padding: 0; }}
QPushButton[genre="titre"]:hover {{ color: {c['accent']}; }}
QPushButton[genre="velours"] {{ background: {c['velours2']}; color: {c['sur_velours']}; }}
QPushButton[genre="velours"]:hover {{ background: {c['accent']}; color: {c['sur_accent']}; }}
QPushButton[genre="lienvelours"] {{ background: transparent; color: {c['sur_velours']}; text-decoration: underline; padding: 6px 6px; }}
QPushButton[genre="repere"] {{ background: transparent; text-align: left; padding: 6px 0; font-weight: 400; }}
QPushButton[genre="repere"]:checked {{ font-weight: 700; }}
QPushButton[genre="choix"] {{ background: transparent; border: 2px solid {c['trait']}; text-align: left; padding: 10px 14px; }}
QPushButton[genre="choix"]:hover {{ background: {c['champ']}; }}
QPushButton[genre="choix"]:checked {{ background: {c['champ']}; border-color: {c['accent']}; }}
QPushButton[genre="piste"] {{ background: transparent; border: 0; border-bottom: 1px solid {c['trait']}; border-radius: 0; text-align: left; padding: 0 12px; }}
QPushButton[genre="piste"]:hover {{ background: {c['champ']}; }}
QPushButton[genre="piste"]:checked {{ background: {c['accent']}; color: {c['sur_accent']}; }}
QPushButton[genre="outil"] {{ padding: 6px 10px; min-width: 22px; }}

QLineEdit, QComboBox {{ background: {c['fond']}; border: 2px solid {c['trait']}; border-radius: 8px; padding: 7px 10px; min-height: 22px;
    selection-background-color: {c['accent']}; selection-color: {c['sur_accent']}; }}
QLineEdit:focus, QComboBox:focus {{ border-color: {c['guide']}; }}
QLineEdit#adresse {{ background: #ffffff; color: #2b1020; border: 0; border-radius: 10px; font-size: 18px; padding: 12px 16px; }}
QLineEdit#heure {{ border-color: transparent; font-size: 21px; font-weight: 600; padding: 4px 8px; }}
QLineEdit#heure:hover {{ background: {c['champ']}; }}
QComboBox::drop-down {{ border: 0; width: 26px; }}
QComboBox::down-arrow {{ image: url({_fleche()}); width: 12px; height: 8px; }}
QComboBox[genre="phrase"] {{ background: {c['champ']}; border: 0; border-bottom: 3px solid {c['accent']}; border-radius: 4px; font-size: 19px; font-weight: 700; }}
QComboBox QAbstractItemView, QMenu {{ background: {c['fond']}; border: 1px solid {c['trait']}; selection-background-color: {c['champ2']};
    selection-color: {c['encre']}; padding: 4px; outline: 0; }}
QMenu::item {{ padding: 7px 24px 7px 14px; border-radius: 5px; }}
QMenu::item:selected {{ background: {c['champ2']}; }}
QCheckBox {{ spacing: 9px; background: transparent; }}
QCheckBox::indicator {{ width: 18px; height: 18px; border: 2px solid {c['doux']}; border-radius: 5px; background: {c['fond']}; }}
QCheckBox::indicator:checked {{ background: {c['accent']}; border-color: {c['accent']}; image: url({_coche()}); }}
QCheckBox:focus {{ color: {c['guide']}; }}

#entete, #entree, #lot {{ background: {c['velours']}; }}
#entete QLabel {{ color: {c['sur_velours']}; }}
#entete QLabel#nom {{ font-size: 18px; font-weight: 700; }}
#entree QCheckBox, #lot QLabel {{ color: {c['sur_velours']}; font-weight: 600; }}
#analyse {{ background: {c['fond']}; border-radius: 12px; }}
#analyse QCheckBox {{ color: {c['encre']}; font-weight: 400; }}
#inspecteur {{ border-left: 1px solid {c['trait']}; }}
#panneau {{ border-left: 1px solid {c['trait']}; }}
#ligne {{ border-bottom: 1px solid {c['trait']}; }}
#trait {{ background: {c['trait']}; }}
QProgressBar {{ background: {c['champ2']}; border: 0; border-radius: 4px; max-height: 8px; min-height: 8px; }}
QProgressBar::chunk {{ background: {c['accent']}; border-radius: 4px; }}
#entete QProgressBar {{ background: {c['velours']}; max-height: 6px; min-height: 6px; }}
#entete QProgressBar::chunk {{ background: {c['sur_velours']}; }}
QListWidget {{ background: {c['fond']}; border: 2px solid {c['trait']}; border-radius: 8px; padding: 4px; outline: 0; }}
QListWidget::item {{ padding: 6px; border-radius: 5px; }}
QListWidget::item:selected, QListWidget::item:hover {{ background: {c['champ']}; color: {c['encre']}; }}
QListWidget::indicator {{ width: 18px; height: 18px; border: 2px solid {c['doux']}; border-radius: 5px; background: {c['fond']}; }}
QListWidget::indicator:checked {{ background: {c['accent']}; border-color: {c['accent']}; image: url({_coche()}); }}
QScrollBar:vertical {{ background: transparent; width: 12px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {c['champ2']}; border-radius: 5px; min-height: 40px; margin: 1px; }}
QScrollBar::handle:vertical:hover {{ background: {c['doux']}; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; height: 0; }}
QScrollBar:horizontal {{ height: 0; }}
QToolTip {{ background: {c['encre']}; color: {c['fond']}; border: 0; padding: 5px 8px; font-size: 13px; }}
"""


DOSSIER = Path(__file__).resolve().parent


def _image(nom):
    return f'"{(DOSSIER / "images" / nom).as_posix()}"'       # guillemets : le chemin peut contenir des espaces


def _coche():
    return _image("coche_sombre.png" if C["fond"] == SOMBRE["fond"] else "coche_clair.png")


def _fleche():
    return _image("fleche_sombre.png" if C["fond"] == SOMBRE["fond"] else "fleche_clair.png")


class Theme(QObject):
    """Applique le style, et le refait quand le système passe du clair au sombre."""
    change = Signal()

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        for f in sorted((DOSSIER / "polices").glob("*.ttf")):
            QFontDatabase.addApplicationFont(str(f))
        app.setFont(police(15))
        QGuiApplication.styleHints().colorSchemeChanged.connect(lambda _: self.appliquer())
        self.appliquer()

    def appliquer(self):
        sombre = QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
        C.update(SOMBRE if sombre else CLAIR)
        palette = QPalette()        # pour ce que le style ne couvre pas (texte d'invite, boîtes de dialogue)
        for role, nom in ((QPalette.ColorRole.Window, "fond"), (QPalette.ColorRole.Base, "fond"),
                          (QPalette.ColorRole.Text, "encre"), (QPalette.ColorRole.WindowText, "encre"),
                          (QPalette.ColorRole.PlaceholderText, "doux"), (QPalette.ColorRole.Highlight, "accent"),
                          (QPalette.ColorRole.HighlightedText, "sur_accent"), (QPalette.ColorRole.Button, "champ"),
                          (QPalette.ColorRole.ButtonText, "encre")):
            palette.setColor(role, couleur(nom))
        self.app.setPalette(palette)
        self.app.setStyleSheet(style())
        self.change.emit()
