"""Petites briques partagées par les écrans : boutons, textes, mise en page, passage d'un fil à l'interface."""

import threading

from PySide6.QtCore import QObject, QPoint, QRect, QSize, Qt, Signal
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QLayout, QMessageBox, QPushButton, QSizePolicy,
    QVBoxLayout, QWidget
)

import journal
from commun import sans_veille


# --- Fils ---
class _Relais(QObject):
    """Fait exécuter une fonction par le fil de l'interface : les autres fils ne touchent jamais à Qt."""
    demande = Signal(object)

    def __init__(self):
        super().__init__()
        self.demande.connect(self._executer, Qt.ConnectionType.QueuedConnection)

    def _executer(self, fonction):
        try:
            fonction()
        except Exception as e:
            journal.noter("Erreur interne (interface)", e)


_relais = None
FILS = []       # fils de travail lancés : on les laisse finir leur ménage en quittant


def preparer_relais():
    global _relais
    _relais = _Relais()


def dans_l_interface(fonction):
    if _relais is not None:
        _relais.demande.emit(fonction)


def en_fond(travail, fini=None, rate=None, veille=True):
    """Lance travail() dans un fil ; fini(résultat) ou rate(erreur) sont appelés dans l'interface.
    veille : le PC peut s'endormir pendant ce travail."""
    def fil():
        try:
            resultat = travail()
        except Exception as e:
            erreur = e      # « e » disparaît à la fin du except
            if rate is not None:
                dans_l_interface(lambda: rate(erreur))
            else:
                journal.noter("Travail en arrière-plan", erreur)
            return
        if fini is not None:
            dans_l_interface(lambda: fini(resultat))
    FILS[:] = [f for f in FILS if f.is_alive()]
    f = threading.Thread(target=fil if veille else sans_veille(fil), daemon=True)
    FILS.append(f)
    f.start()
    return f


class SuiviMuet:
    """Suivi d'un travail dont l'avancement ne s'affiche pas. dire_ : fonction appelée dans l'interface."""

    def __init__(self, dire_=None):
        self._dire = dire_

    def dire(self, texte):
        if self._dire is not None and texte:
            dans_l_interface(lambda: self._dire(texte))

    def avancer(self, *_):
        pass


# --- Textes et boutons ---
def pluriel(n, mot, pluriel_=None):
    return f"{n} {mot if n < 2 else pluriel_ or mot + 's'}"


def motifs(extensions):
    """Pour le filtre d'une fenêtre « Ouvrir » : « *.srt *.vtt »."""
    return " ".join(f"*{e}" for e in extensions)


def texte(contenu="", genre=None, retour=True, selectionnable=False):
    e = QLabel(contenu)
    e.setTextFormat(Qt.TextFormat.PlainText)    # un titre de vidéo n'est jamais lu comme du HTML
    if genre:
        e.setProperty("genre", genre)
    e.setWordWrap(retour)
    if retour:
        e.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
    if selectionnable:
        e.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return e


def bouton(contenu, action=None, genre=None, bulle="", actif=True, cochable=False, coche=False):
    b = QPushButton(contenu.replace("&", "&&"))
    if genre:
        b.setProperty("genre", genre)
    if bulle:
        b.setToolTip(bulle)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setFocusPolicy(Qt.FocusPolicy.TabFocus)       # un clic ne vole pas Espace et Entrée au lecteur
    b.setCheckable(cochable)
    b.setChecked(coche)
    b.setEnabled(actif)
    if action is not None:
        b.clicked.connect(lambda *_: action())
    return b


class BoutonRiche(QPushButton):
    """Bouton sur plusieurs lignes : sa hauteur suit celle des textes posés dedans."""

    def __init__(self, genre, action, coche=False, nom=""):
        super().__init__()
        self.setProperty("genre", genre)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setCheckable(True)
        self.setChecked(coche)
        self.setAccessibleName(nom)
        p = self.sizePolicy()
        p.setHorizontalPolicy(QSizePolicy.Policy.Expanding)
        p.setHeightForWidth(True)
        self.setSizePolicy(p)
        self.clicked.connect(lambda *_: action())

    def ligne_texte(self, disposition, contenu, genre=None, retour=True):
        e = texte(contenu, genre, retour)
        e.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        disposition.addWidget(e)
        return e

    def heightForWidth(self, largeur):
        return self.layout().totalHeightForWidth(largeur) if self.layout().hasHeightForWidth() else self.sizeHint().height()

    def sizeHint(self):
        return self.layout().totalSizeHint()

    def minimumSizeHint(self):
        return self.layout().totalMinimumSize()


def bouton_choix(titre, detail, action, coche):
    """Une option avec son explication dessous."""
    b = BoutonRiche("choix", action, coche, f"{titre}. {detail}" if detail else titre)
    d = colonne(b, (16, 10, 16, 10), 1)
    b.ligne_texte(d, titre, "gras")
    if detail:
        b.ligne_texte(d, detail, "doux")
    return b


def case(contenu, coche=False, action=None):
    c = QCheckBox(contenu)
    c.setChecked(coche)
    c.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    c.setCursor(Qt.CursorShape.PointingHandCursor)
    if action is not None:
        c.toggled.connect(lambda oui: action(oui))
    return c


class Liste(QComboBox):
    """Liste déroulante de (valeur, texte). La molette ne change jamais le choix par mégarde."""

    def __init__(self, options=(), choix=None, action=None, genre=None):
        super().__init__()
        if genre:
            self.setProperty("genre", genre)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMaxVisibleItems(16)
        for valeur, nom in options:
            self.addItem(nom, valeur)
        self.choisir(choix)
        if action is not None:
            self.activated.connect(lambda _: action(self.valeur()))

    def valeur(self):
        return self.currentData()

    def choisir(self, valeur):
        for i in range(self.count()):
            if self.itemData(i) == valeur:
                self.setCurrentIndex(i)
                return

    def wheelEvent(self, ev):
        ev.ignore()


# --- Mise en page ---
def colonne(parent=None, marges=0, espace=10):
    d = QVBoxLayout(parent) if parent is not None else QVBoxLayout()
    d.setContentsMargins(*(marges if isinstance(marges, tuple) else (marges,) * 4))
    d.setSpacing(espace)
    return d


def ligne(*elements, espace=8, etirer=False):
    d = QHBoxLayout()
    d.setContentsMargins(0, 0, 0, 0)
    d.setSpacing(espace)
    for e in elements:
        if e is None:
            d.addStretch(1)
        elif isinstance(e, QLayout):
            d.addLayout(e)
        else:
            d.addWidget(e, 1 if etirer else 0)
    return d


def trait():
    t = QFrame()
    t.setObjectName("trait")
    t.setFixedHeight(1)
    return t


def vider(disposition):
    """Retire et détruit tout ce que contient une mise en page."""
    while (e := disposition.takeAt(0)) is not None:
        if e.widget() is not None:
            e.widget().hide()
            e.widget().deleteLater()
        elif e.layout() is not None:
            vider(e.layout())
            e.layout().deleteLater()


class Flot(QLayout):
    """Éléments à la suite, qui passent à la ligne comme les mots d'une phrase."""

    def __init__(self, parent=None, espace=8, espace_lignes=8):
        super().__init__(parent)
        self.setContentsMargins(0, 0, 0, 0)
        self._elements, self._espace, self._espace_lignes = [], espace, espace_lignes

    def addItem(self, e):
        self._elements.append(e)

    def count(self):
        return len(self._elements)

    def itemAt(self, i):
        return self._elements[i] if 0 <= i < len(self._elements) else None

    def takeAt(self, i):
        return self._elements.pop(i) if 0 <= i < len(self._elements) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, largeur):
        return self._placer(QRect(0, 0, largeur, 0), False)

    def setGeometry(self, r):
        super().setGeometry(r)
        self._placer(r, True)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        t = QSize()
        for e in self._elements:
            t = t.expandedTo(e.minimumSize())
        return t

    def _placer(self, r, pour_de_vrai):
        x, y, haut, rang = r.x(), r.y(), 0, []

        def poser_rang():
            if pour_de_vrai:
                for e, px, t in rang:       # centrés en hauteur sur leur ligne
                    e.setGeometry(QRect(QPoint(px, y + (haut - t.height()) // 2), t))
        for e in self._elements:
            if e.widget() is not None and e.widget().isHidden():
                continue
            t = e.sizeHint()
            t.setWidth(min(t.width(), max(1, r.width())))
            if rang and x + t.width() > r.right() + 1:
                poser_rang()
                x, y, haut, rang = r.x(), y + haut + self._espace_lignes, 0, []
            rang.append((e, x, t))
            x += t.width() + self._espace
            haut = max(haut, t.height())
        poser_rang()
        return y + haut - r.y()


def en_flot(*elements, espace=8, espace_lignes=8):
    w = QWidget()
    f = Flot(w, espace, espace_lignes)
    for e in elements:
        f.addWidget(e)
    p = w.sizePolicy()
    p.setHeightForWidth(True)
    w.setSizePolicy(p)
    return w


# --- Questions ---
def demander(parent, titre, message, oui="Continuer", non="Annuler"):
    b = QMessageBox(parent)
    b.setWindowTitle(titre)
    b.setTextFormat(Qt.TextFormat.PlainText)
    b.setText(message)
    accepter = b.addButton(oui, QMessageBox.ButtonRole.AcceptRole)
    accepter.setProperty("genre", "principal")
    refuser = b.addButton(non, QMessageBox.ButtonRole.RejectRole)
    b.setDefaultButton(accepter)
    b.setEscapeButton(refuser)
    b.exec()
    return b.clickedButton() is accepter


def prevenir(parent, titre, message):
    b = QMessageBox(parent)
    b.setWindowTitle(titre)
    b.setTextFormat(Qt.TextFormat.PlainText)
    b.setText(message)
    b.addButton("Fermer", QMessageBox.ButtonRole.AcceptRole)
    b.exec()


def fenetre_active():
    return QApplication.activeWindow()
