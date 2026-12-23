"""Les travaux : téléchargements, traductions et vidéos dans une seule liste. Un à la fois de chaque sorte ; les
sortes avancent en parallèle. La liste n'est pas gardée d'une session à l'autre."""

import itertools
import threading

import requests
from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QFrame, QProgressBar, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

import journal
from commun import Interrompu, montrer_fichier
from moteur import GoogleRefuse

from .outils_ui import bouton, colonne, en_flot, en_fond, ligne, texte, vider

SORTES = {"outils": "Installation", "dl": "Téléchargement", "trad": "Traduction", "mkv": "Vidéo"}
ATTENTE, COURS, FINI, RATE, ARRETE = "attente", "cours", "fini", "raté", "arrêté"
INCONNUS = ("", "NA", "Unknown", "Unknown B/s")     # ce que yt-dlp ne sait pas


class Travail:
    """Sert aussi de suivi au moteur : dire() et avancer() sont appelés depuis le fil du travail."""
    numeros = itertools.count(1)

    def __init__(self, sorte, titre, detail, faire, fini=None, cle=None):
        self.id = next(self.numeros)
        self.sorte, self.titre, self.detail = sorte, titre, detail
        self.faire, self.fini, self.cle = faire, fini, cle      # faire(suivi, arret) -> résultat
        self.arret = threading.Event()
        self.remettre()

    def remettre(self):
        self.etat, self.etape, self.pourcent, self.fichier = ATTENTE, "", None, None
        self.arret.clear()

    def dire(self, contenu):
        if contenu:
            self.etape, self.pourcent = contenu, None

    def avancer(self, quoi, pourcent, vitesse="", reste=""):
        try:
            self.pourcent = max(0.0, min(100.0, float(str(pourcent).rstrip("% ").strip())))
        except ValueError:
            pass
        morceaux = [quoi]
        if vitesse not in INCONNUS:
            morceaux.append(vitesse)
        if reste not in INCONNUS:
            morceaux.append(f"reste {reste}")
        self.etape = " · ".join(morceaux)

    def actif(self):
        return self.etat in (ATTENTE, COURS)


class Travaux(QObject):
    change = Signal()                   # la liste ou un état a changé
    annonce = Signal(str, bool)         # (texte, est une erreur)

    def __init__(self):
        super().__init__()
        self.liste = []
        self.ferme = False

    def ajouter(self, travail):
        self.liste.append(travail)
        self._suivant(travail.sorte)
        self.change.emit()
        return travail

    def actifs(self):
        return [t for t in self.liste if t.actif()]

    def existe(self, cle):
        return any(t.cle == cle and t.actif() for t in self.liste)

    def _suivant(self, sorte):
        if self.ferme or any(t.sorte == sorte and t.etat == COURS for t in self.liste):
            return
        t = next((t for t in self.liste if t.sorte == sorte and t.etat == ATTENTE), None)
        if t is None:
            return
        t.etat, t.etape = COURS, "Démarrage…"
        en_fond(lambda: t.faire(t, t.arret), lambda r: self._fini(t, r), lambda e: self._rate(t, e), veille=False)

    def _fini(self, t, resultat):
        t.etat, t.etape, t.pourcent = FINI, "", None
        try:
            if t.fini is not None:
                t.etape = t.fini(resultat) or ""        # peut aussi poser t.fichier
        except Exception as e:
            journal.noter(f"Fin du travail « {t.titre} »", e)
        self.annonce.emit(f"Terminé : {t.titre}", False)
        self._suivant(t.sorte)
        self.change.emit()

    def _rate(self, t, e):
        if isinstance(e, Interrompu):
            t.etat, t.etape = ARRETE, ""
        else:
            journal.noter(f"{SORTES[t.sorte]} : {t.titre}", e)
            t.etat = RATE
            t.etape = (f"Erreur réseau ({type(e).__name__}). Vérifiez la connexion, puis réessayez."
                       if isinstance(e, requests.RequestException) else str(e) or type(e).__name__)
            self.annonce.emit(f"Échec : {t.titre}", True)
            if isinstance(e, GoogleRefuse):     # insister aggraverait le blocage
                for autre in self.liste:
                    if autre.sorte == "trad" and autre.etat == ATTENTE:
                        autre.etat, autre.etape = RATE, "Non lancée : Google refuse les traductions pour l'instant."
        self._suivant(t.sorte)
        self.change.emit()

    # --- Commandes ---
    def arreter(self, t):
        t.arret.set()
        t.etape, t.pourcent = "Arrêt en cours…", None
        self.change.emit()

    def retirer(self, t):
        if t.etat != COURS and t in self.liste:
            self.liste.remove(t)
            self.change.emit()

    def passer_avant(self, t):
        i = self.liste.index(t)
        j = next((k for k in range(i - 1, -1, -1) if self.liste[k].sorte == t.sorte and self.liste[k].etat == ATTENTE), None)
        if j is not None:
            self.liste.insert(j, self.liste.pop(i))
            self.change.emit()

    def reessayer(self, t):
        t.remettre()
        self.liste.append(self.liste.pop(self.liste.index(t)))
        self._suivant(t.sorte)
        self.change.emit()

    def effacer_finis(self):
        self.liste = [t for t in self.liste if t.actif()]
        self.change.emit()

    def tout_arreter(self):
        self.ferme = True
        for t in self.liste:
            t.arret.set()


class LigneTravail(QFrame):
    def __init__(self, travaux, t):
        super().__init__()
        self.setObjectName("ligne")
        self.t, self.etat = t, t.etat
        d = colonne(self, (0, 12, 0, 14), 5)
        self.droite = texte("", "gras", retour=False)
        titre = texte(t.titre, "gras")
        titre.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        d.addLayout(ligne(titre, self.droite))
        d.addWidget(texte(f"{SORTES[t.sorte]} · {t.detail}" if t.detail else SORTES[t.sorte], "doux"))
        self.barre = QProgressBar()
        self.barre.setTextVisible(False)
        self.barre.setVisible(t.etat == COURS)
        d.addWidget(self.barre)
        self.etape = texte("", "doux", selectionnable=True)
        d.addWidget(self.etape)
        boutons = []
        if t.etat == COURS:
            boutons.append(bouton("Arrêter", lambda: travaux.arreter(t)))
        elif t.etat == ATTENTE:
            boutons += [bouton("Passer avant", lambda: travaux.passer_avant(t)),
                        bouton("Retirer", lambda: travaux.retirer(t))]
        else:
            if t.etat != FINI:
                boutons.append(bouton("Réessayer", lambda: travaux.reessayer(t), "principal"))
            if t.fichier:
                boutons.append(bouton("Ouvrir le dossier", lambda: montrer_fichier(t.fichier)))
            boutons.append(bouton("Effacer", lambda: travaux.retirer(t)))
        d.addWidget(en_flot(*boutons))
        self.suivre()

    def suivre(self):
        t = self.t
        if t.etat == COURS:
            if t.pourcent is None:
                self.barre.setRange(0, 0)       # étape sans pourcentage : la barre va et vient
            else:
                self.barre.setRange(0, 1000)
                self.barre.setValue(round(t.pourcent * 10))
        self.droite.setText({COURS: "" if t.pourcent is None else f"{int(t.pourcent)} %", ATTENTE: "En attente",
                             FINI: "Terminé", RATE: "Échec", ARRETE: "Arrêté"}[t.etat])
        self.etape.setText(t.etape)
        self.etape.setVisible(bool(t.etape))


class PanneauTravaux(QFrame):
    """À droite de l'écran courant, et non par-dessus : la vidéo recouvrirait le panneau."""

    def __init__(self, travaux, fermer):
        super().__init__()
        self.setObjectName("panneau")
        self.setFixedWidth(400)
        self.travaux, self.lignes = travaux, []
        d = colonne(self, (20, 18, 8, 0), 8)
        haut = ligne(texte("Travaux", "titre", retour=False), None, bouton("Fermer", fermer))
        haut.setContentsMargins(0, 0, 12, 0)
        d.addLayout(haut)
        zone = QScrollArea()
        zone.setWidgetResizable(True)
        interieur = QWidget()
        self.contenu = QVBoxLayout(interieur)
        self.contenu.setContentsMargins(0, 0, 12, 20)
        self.contenu.setSpacing(0)
        zone.setWidget(interieur)
        d.addWidget(zone, 1)
        travaux.change.connect(self.refaire)
        self.minuteur = QTimer(self, interval=250)
        self.minuteur.timeout.connect(lambda: [l.suivre() for l in self.lignes if l.t.etat == l.etat])
        self.minuteur.start()

    def showEvent(self, ev):
        self.refaire()
        super().showEvent(ev)

    def refaire(self):
        if not self.isVisible() and self.lignes:
            return
        vider(self.contenu)
        self.lignes = [LigneTravail(self.travaux, t) for t in self.travaux.liste]
        for l in self.lignes:
            self.contenu.addWidget(l)
        if not self.lignes:
            self.contenu.addWidget(texte("Rien en cours. Les téléchargements, les traductions et les vidéos à fabriquer "
                                         "s'affichent ici, tous ensemble.", "doux"))
        elif any(not t.actif() for t in self.travaux.liste):
            self.contenu.addSpacing(12)
            self.contenu.addWidget(bouton("Effacer ce qui est terminé", self.travaux.effacer_finis, "lien"))
        self.contenu.addStretch(1)
