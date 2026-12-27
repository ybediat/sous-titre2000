"""La fenêtre : l'en-tête (où l'on est, messages, travaux) et les trois écrans."""

import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QMainWindow, QProgressBar, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget
)

import journal
from autres_formats import EXTENSIONS_AUTRES, EXTENSIONS_SOUS_TITRES, convertir_en_srt
from bibliotheque import Bibliotheque
from commun import EXTENSIONS_VIDEO
from moteur import Moteur
from onde import nettoyer_cache
from telechargement import DOSSIER_OUTILS, PROCESSUS_EN_COURS, arreter_processus, dossier_ffmpeg, outils_manquants

from .accueil import Accueil
from .assemblage import Assemblage
from .etabli import Etabli
from .outils_ui import FILS, SuiviMuet, bouton, demander, en_fond, motifs, pluriel, texte
from .traduction import Traduction
from .travaux import COURS, PanneauTravaux, Travail, Travaux
from .vignettes import Vignettes

NOM = "Sous-titres 2000"


class Fenetre(QMainWindow):
    FILTRE_VIDEO = f"Vidéos ({motifs(EXTENSIONS_VIDEO)})"
    FILTRE_TOUT = f"Vidéos et sous-titres ({motifs((*EXTENSIONS_VIDEO, *EXTENSIONS_SOUS_TITRES))})"

    def __init__(self, theme):
        super().__init__()
        self.theme = theme
        self.arret = threading.Event()              # fermeture de l'application
        self.arret_analyse = threading.Event()
        self.biblio = Bibliotheque()
        self.moteur = Moteur()
        self.travaux = Travaux()
        self.vignettes = Vignettes()
        self.ferme = False
        self.setWindowTitle(NOM)
        self.setAcceptDrops(True)
        self.setMinimumSize(980, 640)

        centre = QWidget()
        self.setCentralWidget(centre)
        d = QVBoxLayout(centre)
        d.setContentsMargins(0, 0, 0, 0)
        d.setSpacing(0)
        d.addWidget(self._entete())
        milieu = QHBoxLayout()
        milieu.setSpacing(0)
        d.addLayout(milieu, 1)
        self.ecrans = QStackedWidget()
        self.accueil, self.etabli, self.traduction = Accueil(self), Etabli(self), Traduction(self)
        for e in (self.accueil, self.etabli, self.traduction):
            self.ecrans.addWidget(e)
        milieu.addWidget(self.ecrans, 1)
        self.panneau = PanneauTravaux(self.travaux, self.montrer_travaux)
        self.panneau.hide()
        milieu.addWidget(self.panneau)

        self.travaux.change.connect(self._maj_travaux)
        self.travaux.annonce.connect(self._annoncer)
        self._minuteur_barre = QTimer(self, interval=300)
        self._minuteur_barre.timeout.connect(self._avancer_barre)
        self._minuteur_message = QTimer(self, singleShot=True)
        self._minuteur_message.timeout.connect(self._effacer_message)
        self._maj_travaux()
        self.aller_accueil()
        en_fond(nettoyer_cache)

    # ------------------------------------------------------------------ En-tête
    def _entete(self):
        entete = QFrame()
        entete.setObjectName("entete")
        entete.setFixedHeight(58)
        d = QHBoxLayout(entete)
        d.setContentsMargins(20, 8, 20, 8)
        d.setSpacing(14)
        self.b_retour = bouton("Mes films", self.retour, "velours")
        self.titre = texte(NOM, retour=False)
        self.titre.setObjectName("nom")
        self.titre.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        self.titre.setMinimumWidth(60)
        d.addWidget(self.b_retour)
        d.addWidget(self.titre)
        self.b_traduire = bouton("Traduire", lambda: self.etabli.traduire(), "principal", "Traduire les sous-titres de ce film")
        d.addWidget(self.b_traduire)
        # Les messages vivent ici : par-dessus la vidéo, ils seraient cachés par elle
        self.message = texte("")
        self.message.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.message.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        d.addWidget(self.message, 1)
        self.b_message = bouton("", self._agir, "velours")
        self.b_message.hide()
        d.addWidget(self.b_message)
        coin = QVBoxLayout()
        coin.setSpacing(3)
        self.b_travaux = bouton("Travaux", self.montrer_travaux, "velours")
        self.barre = QProgressBar()
        self.barre.setTextVisible(False)
        self.barre.setRange(0, 1000)
        coin.addWidget(self.b_travaux)
        coin.addWidget(self.barre)
        d.addLayout(coin)
        self._action = None
        return entete

    def dire(self, contenu, action=None, fonction=None, erreur=False):
        """Message dans l'en-tête, avec au besoin un bouton (« Annuler », « Voir »)."""
        self.message.setText(contenu)
        self.message.setToolTip(contenu)
        self._action = fonction
        self.b_message.setText(action or "")
        self.b_message.setVisible(bool(action))
        # Le temps de lire : plus long si le texte l'est, ou s'il y a quelque chose à faire
        self._minuteur_message.start(3000 + 60 * len(contenu) + (5000 if action or erreur else 0))

    def _agir(self):
        fonction = self._action
        self._effacer_message()
        if fonction is not None:
            fonction()

    def _effacer_message(self):
        self.message.clear()
        self.message.setToolTip("")
        self.b_message.hide()
        self._action = None

    def _annoncer(self, contenu, erreur):
        if self.panneau.isVisible():
            return      # déjà sous les yeux
        self.dire(contenu, "Voir", self.montrer_travaux, erreur)

    def _maj_travaux(self):
        n = len(self.travaux.actifs())
        self.b_travaux.setText(f"Travaux ({n})" if n else "Travaux")
        self.barre.setVisible(bool(n))
        (self._minuteur_barre.start if n else self._minuteur_barre.stop)()
        if not any(t.sorte == "trad" for t in self.travaux.actifs()):
            self.moteur.google_refuse = False       # la prochaine série retentera Google
        self._avancer_barre()

    def _avancer_barre(self):
        valeurs = [t.pourcent for t in self.travaux.liste if t.etat == COURS and t.pourcent is not None]
        self.barre.setValue(round(max(valeurs, default=0) * 10))

    def montrer_travaux(self):
        ouvert = not self.panneau.isVisible()
        self.panneau.setVisible(ouvert)
        self.etabli.cadre_insp.setVisible(not ouvert)       # même place : la vidéo garde sa taille

    # ------------------------------------------------------------------ Écrans
    def _montrer(self, ecran, titre, retour=None):
        self.ecrans.setCurrentWidget(ecran)
        self.titre.setText(titre)
        self.titre.setToolTip(titre)
        self.b_retour.setVisible(retour is not None)
        self.b_retour.setText(retour or "")
        self.maj_traduire()
        self.setWindowTitle(NOM if ecran is self.accueil else f"{titre} - {NOM}")

    def maj_traduire(self):
        """« Traduire » dans l'en-tête : dès qu'un film ouvert a des sous-titres."""
        film = self.etabli.film
        self.b_traduire.setVisible(self.ecrans.currentWidget() is self.etabli and film is not None and bool(film.pistes))

    def aller_accueil(self):
        self.etabli.quitter()
        self._montrer(self.accueil, NOM)
        self.accueil.montrer()

    def ouvrir(self, film):
        self._montrer(self.etabli, film.nom_complet(), "Mes films")
        self.etabli.ouvrir(film)

    def traduire(self, films, sources=None):
        films = [f for f in films if f.pistes]
        if not films:
            self.dire("Aucun sous-titre à traduire : ajoutez-en d'abord à ce film.", erreur=True)
            return
        self.etabli.en_pause()
        self._montrer(self.traduction, "Traduction", "Retour au film" if self.etabli.film else "Mes films")
        self.traduction.ouvrir(films, sources)

    def retour(self):
        if self.ecrans.currentWidget() is self.traduction and self.etabli.film is not None:
            self.ouvrir(self.etabli.film)
        elif not self.etabli.non_enregistre() or demander(
                self, "Repères non enregistrés", "Les repères posés sur ce film ne sont pas enregistrés.",
                "Quitter sans enregistrer", "Rester"):
            self.aller_accueil()

    def faire(self, film, action):
        {"ouvrir": self.ouvrir, "traduire": lambda f: self.traduire([f]), "assembler": self.assembler}[action](film)

    def film_change(self, film):
        """Un travail vient d'ajouter quelque chose à ce film."""
        if self.etabli.film is film:
            if self.ecrans.currentWidget() is self.etabli:
                self.etabli.actualiser()
        if self.ecrans.currentWidget() is self.accueil:
            self.accueil.refaire()

    # ------------------------------------------------------------------ Outils et fichiers
    def accord_outils(self, besoin_ytdlp=True):
        """Rien ne se télécharge sans l'accord de l'utilisateur."""
        manquants = outils_manquants(besoin_ytdlp)
        if not manquants:
            return True
        liste = "\n".join(f"• {m}" for m in manquants)
        return demander(self, "Téléchargement nécessaire",
                        f"Pour continuer, l'appli doit télécharger depuis GitHub (une seule fois) :\n\n{liste}\n\n"
                        f"Dossier : {DOSSIER_OUTILS}", "Télécharger")

    def installer_ffmpeg(self):
        if self.travaux.existe("ffmpeg") or not self.accord_outils(False):
            return

        def fini(_):
            self.vignettes.reessayer()
            e = self.etabli
            if e.film is not None:
                e._lire_onde()
                if e.film.video and not e.film.infos:
                    e._analyser()
                e.dessiner()
            return "ffmpeg est installé"
        self.travaux.ajouter(Travail("outils", "ffmpeg", "", self.moteur.preparer_ffmpeg, fini, "ffmpeg"))

    def nouvelle_analyse(self):
        """Une seule page lue à la fois : la précédente est abandonnée."""
        self.arret_analyse.set()
        self.arret_analyse = threading.Event()
        return self.arret_analyse

    def analyser_film(self, film):
        """Durée, résolution… pour l'étagère, si ffmpeg est déjà là."""
        if not film.video or dossier_ffmpeg() is None:
            return

        def fini(infos):
            film.noter_infos(infos)
            self.biblio.enregistrer()
            if self.ecrans.currentWidget() is self.accueil:
                self.accueil.refaire()
        en_fond(lambda: self.moteur.analyser_video(film.video, SuiviMuet(), self.arret), fini)

    def ajouter_fichiers(self, chemins):
        """Vidéos et sous-titres choisis ou déposés. Les VTT et ASS sont d'abord convertis en SRT, à côté d'eux."""
        prets, convertis, rates = [], [], []
        for c in map(Path, chemins):
            if c.suffix.lower() not in EXTENSIONS_AUTRES:
                prets.append(c)
                continue
            try:
                srt, bilan = convertir_en_srt(c)
            except (OSError, ValueError) as e:
                journal.noter(f"Conversion de {c}", e)
                rates.append(f"{c.name} : {e.strerror if isinstance(e, OSError) and e.strerror else e}")
                continue
            prets.append(srt)
            convertis.append((srt, bilan))
        if prets or not rates:
            self._ajouter_prets(prets)
        # Après coup : ces messages remplacent « film ajouté à la liste », qui se voit déjà à l'écran
        if rates:
            self.dire("Conversion impossible. " + " ; ".join(rates), erreur=True)
        elif len(convertis) == 1:
            srt, bilan = convertis[0]
            self.dire(f"Converti en SRT : {srt.name}" + (f". {bilan.resume().capitalize()}" if bilan.resume() else ""))
        elif convertis:
            self.dire(f"{len(convertis)} fichiers convertis en SRT, à côté des originaux")

    def _ajouter_prets(self, chemins):
        """Un seul film : on l'ouvre tout de suite."""
        videos = [c for c in chemins if c.suffix.lower() in EXTENSIONS_VIDEO]
        srts = [c for c in chemins if c.suffix.lower() == ".srt"]
        if not videos and not srts:
            self.dire("Ni vidéo ni sous-titres (SRT, VTT, ASS) dans ce que vous avez déposé.", erreur=True)
            return
        e = self.etabli
        if self.ecrans.currentWidget() is e and e.film is not None and len(chemins) == 1:
            if srts:
                e.ajouter_srt(srts[0])
                return
            if not e.film.video:
                e.film.video, e.film.infos = str(videos[0]), {}
                e.film.actualiser()
                self.biblio.enregistrer()
                e.ouvrir(e.film)
                return
        # Une vidéo et un SRT déposés ensemble vont ensemble, même si leurs noms diffèrent
        if len(videos) == 1 and srts:
            films = [self.biblio.ajouter_video(videos[0], srts)]
        else:
            films = [self.biblio.ajouter_video(v) for v in videos] + [self.biblio.ajouter_srt(s) for s in srts]
        uniques = list({f.id: f for f in films}.values())
        self.accueil.adresse.clear()
        if len(uniques) == 1 and self.ecrans.currentWidget() is self.accueil:
            if videos:
                self.ouvrir(uniques[0])
            else:       # un SRT seul : on vient d'abord le traduire ; « Recaler » est sur la page
                self.traduire(uniques, {uniques[0].id: str(srts[-1])})
        else:
            if self.ecrans.currentWidget() is self.accueil:
                self.accueil.montrer()
            self.dire(f"{pluriel(len(uniques), 'film ajouté', 'films ajoutés')} à la liste")

    # ------------------------------------------------------------------ Assemblage
    def assembler(self, film):
        if not self.accord_outils(False):
            return
        self.etabli.lecteur.lire(False)
        Assemblage(self, film, self.etabli.niveaux.get(film.id), self.etabli.encodeur).exec()

    def lancer_assemblage(self, film, srts, compression):
        video = film.video

        def fini(resultat):
            sortie, compte_rendu = resultat
            if sortie is not None:
                travail.fichier = sortie
                film.resultat = str(sortie)
                self.biblio.enregistrer()
                self.film_change(film)
            return compte_rendu
        detail = " et ".join(x for x in (f"allègement ({compression[1].lower()})" if compression else "",
                                         pluriel(len(srts), "sous-titre") if srts else "") if x)
        travail = Travail("mkv", film.nom_complet(), detail,
                          lambda suivi, arret: self.moteur.assembler(video, srts, compression, suivi, arret), fini)
        self.travaux.ajouter(travail)
        self.dire("Ajouté aux travaux", "Voir", self.montrer_travaux)

    # ------------------------------------------------------------------ Dépôt et fermeture
    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls() or ev.mimeData().hasText():
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        fichiers = [u.toLocalFile() for u in ev.mimeData().urls() if u.isLocalFile()]
        # Après l'événement : une question posée ici bloquerait l'explorateur
        if fichiers:
            QTimer.singleShot(0, lambda: self.ajouter_fichiers(fichiers))
        elif ev.mimeData().hasText() and self.ecrans.currentWidget() is self.accueil:
            self.accueil.adresse.setText(ev.mimeData().text().strip())
            QTimer.singleShot(0, self.accueil.ajouter)
        ev.acceptProposedAction()

    def closeEvent(self, ev):
        if self.ferme:
            return ev.accept()
        n = len(self.travaux.actifs())
        if n and not demander(self, "Travaux en cours", f"{pluriel(n, 'travail', 'travaux')} en cours ou en attente. "
                              "Quitter quand même ?", "Quitter", "Rester"):
            return ev.ignore()
        if self.etabli.non_enregistre() and not demander(
                self, "Repères non enregistrés", "Les repères posés sur ce film ne sont pas enregistrés.",
                "Quitter sans enregistrer", "Rester"):
            return ev.ignore()
        self.ferme = True
        ev.accept()
        self.hide()             # la fenêtre disparaît tout de suite ; le ménage se fait derrière
        self._menage()

    def _menage(self):
        fin = time.monotonic() + 6
        self.arret.set()
        self.arret_analyse.set()
        self.travaux.tout_arreter()
        self.vignettes.fermer()
        if self.etabli.onde is not None:
            self.etabli.onde.arret.set()
        self.etabli.minuteur.stop()
        self.biblio.enregistrer()
        # yt-dlp et ffmpeg ne doivent pas continuer seuls. Chacun est coupé dans son fil : c'est parfois long
        fils = [threading.Thread(target=arreter_processus, args=(p,), daemon=True) for p in list(PROCESSUS_EN_COURS)]
        for f in fils:
            f.start()
        fils += [f for f in (self.etabli.lecteur.terminer(), *FILS) if f is not None]
        while any(f.is_alive() for f in fils) and time.monotonic() < fin:
            QApplication.processEvents()
            time.sleep(0.02)


def surveiller(fenetre):
    """Erreurs que personne n'attrape : notées dans le journal, et signalées."""
    def noter(genre, erreur, trace):
        journal.noter("Erreur interne", erreur)
        try:
            fenetre.dire(f"Erreur interne, notée dans {journal.FICHIER_JOURNAL.name}.", erreur=True)
        except Exception:
            pass        # fenêtre en cours de fermeture

    def fil(infos):
        if infos.exc_value is not None:
            journal.noter("Erreur interne (fil de travail)", infos.exc_value)
    sys.excepthook = noter
    threading.excepthook = fil
