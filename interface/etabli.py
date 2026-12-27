"""L'établi : la vidéo, le ruban et, à droite, ce qu'on peut faire de la piste choisie."""

from pathlib import Path

from PySide6.QtCore import QEvent, QRectF, Qt, QTimer
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLineEdit, QScrollArea, QSizePolicy, QStackedWidget,
    QVBoxLayout, QWidget
)

import journal
from autres_formats import EXTENSIONS_SOUS_TITRES
from bibliotheque import EN_PHASE, FOURNI, JAMAIS, RECALE, avec_article
from calage_son import RAYON, trouver_debut
from commun import LANGUAGES, nom_srt, base_video, normaliser, taille_lisible
from moteur import SOUS_TITRES_TEXTE
from onde import Onde
from recalage import format_ecart, format_temps, vlc_time_to_timedelta
from session_recalage import RecalageImpossible, SessionRecalage
from telechargement import (
    ENCODEURS_HEVC, NIVEAUX_COMPRESSION, dossier_ffmpeg, duree_courte, ecrire_reglages, lire_reglages,
    nom_langue
)

from .icones import poser
from .lecteur import Lecteur
from .outils_ui import (
    BoutonRiche, Liste, SuiviMuet, bouton, bouton_choix, case, colonne, en_flot, en_fond, ligne, motifs, pluriel, texte,
    trait, vider
)
from .ruban import AIMANT, IMAGE, SON, Carte, Courbe, Rangee, Ruban, heure_courte
from .theme import C, couleur

HEURE_INCONNUE = "Heure non reconnue. Exemples : 0:12:41,5 ou 1h20m5s"
CONTREDIT = "Ce repère contredit les autres : deux répliques seraient inversées."


def lire_heure(saisie):
    """Secondes, ou None. Espaces insécables, majuscules et chiffres pleine largeur compris."""
    d = vlc_time_to_timedelta(normaliser(saisie))
    return None if d is None else d.total_seconds()


class Etabli(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app                  # la fenêtre : messages, travaux, bibliothèque
        self.film = None
        self.selection = None           # IMAGE, SON ou chemin du SRT
        self.sessions = {}              # chemin -> SessionRecalage
        self.edition = False            # la piste choisie est en cours de recalage
        self.zone, self.cible = None, None      # réplique à placer : tranche conseillée et rang
        self.verification = False
        self.t = 0.0                    # tête de lecture quand il n'y a pas de vidéo
        self.niveaux = {}               # film -> allègement choisi
        self.audio = 0                  # piste écoutée
        self.onde = None
        self._derniere_heure = None
        self._a_la_fin = None           # heure où arrêter une réécoute
        reglages = lire_reglages()
        self.cacher = reglages.get("cacher_fin", True) is not False
        self.muet = reglages.get("son_coupe") is True
        self.encodeur = None            # None : automatique
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAcceptDrops(True)
        self._construire()
        self.minuteur = QTimer(self, interval=33)
        self.minuteur.timeout.connect(self._battre)
        app.theme.change.connect(lambda: (self._icones(), self.film and self.dessiner()))

    # ------------------------------------------------------------------ Construction
    def _construire(self):
        principal = QHBoxLayout(self)
        principal.setContentsMargins(0, 0, 0, 0)
        principal.setSpacing(0)
        gauche = QVBoxLayout()
        gauche.setSpacing(0)
        principal.addLayout(gauche, 1)

        self.ecran = QStackedWidget()
        self.lecteur = Lecteur()
        self.lecteur.couper_son(self.muet)
        self.lecteur.charge.connect(self._video_prete)
        self.lecteur.echec.connect(self._video_illisible)
        self.lecteur.clique.connect(self.lire)
        self.ecran.addWidget(self.lecteur)
        self.sans_video = QWidget()
        d = colonne(self.sans_video, 40, 12)
        d.addStretch(1)
        self.titre_sans = texte("", "titre")
        self.texte_sans = texte("")
        self.bouton_associer = bouton("Associer une vidéo", self.associer, "principal")
        d.addWidget(self.titre_sans)
        d.addWidget(self.texte_sans)
        d.addLayout(ligne(self.bouton_associer, None))
        d.addStretch(1)
        self.ecran.addWidget(self.sans_video)
        gauche.addWidget(self.ecran, 1)

        # --- Commandes ---
        self.b_avant = bouton("", lambda: self.image(-1), "outil", "Image précédente (←)")
        self.b_lire = bouton("", self.lire, "outil", "Lire ou mettre en pause (Espace)")
        self.b_apres = bouton("", lambda: self.image(1), "outil", "Image suivante (→)")
        self.champ_heure = QLineEdit()
        self.champ_heure.setObjectName("heure")
        self.champ_heure.setFixedWidth(150)
        self.champ_heure.setToolTip("Tapez une heure pour y aller : 0:12:41,5 ou 1h20m5s")
        self.champ_heure.setAccessibleName("Heure dans le film")
        self.champ_heure.returnPressed.connect(self._aller_a_la_saisie)
        self.b_son = bouton("", self._basculer_son, "outil", "Couper ou remettre le son (M)")
        self.b_moins = bouton("", lambda: self.ruban.zoomer(1 / 1.4), "outil", "Voir plus large (Ctrl + molette)")
        self.b_plus = bouton("", lambda: self.ruban.zoomer(1.4), "outil", "Voir de plus près (Ctrl + molette)")
        self.case_cacher = case("Cacher la fin", self.cacher, self._basculer_cache)
        self.case_cacher.setToolTip("Les répliques et les images de la deuxième moitié ne sont pas montrées")
        barre = ligne(self.b_avant, self.b_lire, self.b_apres, self.champ_heure, self.b_son, None, self.case_cacher,
                      self.b_moins, self.b_plus)
        barre.setContentsMargins(12, 8, 12, 4)
        gauche.addLayout(barre)
        self._icones()

        self.carte = Carte()
        self.carte.aller.connect(self._glisser_vers)
        gauche.addWidget(self.carte)

        # --- Ruban, avec le nom des pistes à gauche ---
        self.ruban = Ruban(self.app.vignettes)
        self.ruban.aller.connect(self._glisser_vers)
        self.ruban.choisie.connect(self.choisir)
        self.ruban.replique.connect(self._viser)
        self.ruban.deplacee.connect(self._lachee)
        self.ruban.glisse.connect(self._pendant_le_glisse)
        self.ruban.refus.connect(lambda m: self.app.dire(m, erreur=True))
        banc = QWidget()
        d = QHBoxLayout(banc)
        d.setContentsMargins(0, 0, 0, 0)
        d.setSpacing(0)
        self.tetes = QWidget()
        self.tetes.setFixedWidth(168)
        self.d_tetes = colonne(self.tetes, 0, 0)
        d.addWidget(self.tetes, 0, Qt.AlignmentFlag.AlignTop)
        d.addWidget(self.ruban, 1, Qt.AlignmentFlag.AlignTop)
        self.zone_ruban = QScrollArea()
        self.zone_ruban.setWidgetResizable(True)
        self.zone_ruban.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.zone_ruban.setWidget(banc)
        self.zone_ruban.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        gauche.addWidget(self.zone_ruban)

        # --- Panneau de droite ---
        cadre = self.cadre_insp = QFrame()
        cadre.setObjectName("inspecteur")
        cadre.setFixedWidth(372)
        d = colonne(cadre, 0, 0)
        zone = QScrollArea()
        zone.setWidgetResizable(True)
        zone.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        zone.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        interieur = QWidget()
        self.d_insp = colonne(interieur, (20, 18, 20, 20), 12)
        zone.setWidget(interieur)
        d.addWidget(zone)
        principal.addWidget(cadre)

    def _icones(self):
        poser(self.b_avant, "avant")
        poser(self.b_lire, "pause" if self.lecteur.en_lecture() else "lire")
        poser(self.b_apres, "apres")
        poser(self.b_son, "muet" if self.muet else "son")
        poser(self.b_moins, "moins")
        poser(self.b_plus, "plus")

    # ------------------------------------------------------------------ Film
    def ouvrir(self, film):
        nouveau = self.film is not film
        if nouveau:
            self.quitter()
            self.film = film
            self.audio = 0
            self.t = 0.0
            self._derniere_heure = None
            self._ouvrir_video()
        elif self.lecteur.video is None and film.video:
            self._ouvrir_video()
        self.minuteur.start()
        self.setFocus()
        self.actualiser(garder=not nouveau)
        en_fond(film.actualiser, lambda _: self.film is film and self.actualiser())     # le dossier a pu changer

    def quitter(self):
        """On sort de l'établi : la vidéo est fermée, les repères non enregistrés sont oubliés."""
        self.minuteur.stop()
        self.lecteur.lire(False)
        self.lecteur.fermer_video()
        if self.onde is not None:
            self.onde.arret.set()
        self.onde = self.ruban.onde = None
        self.film, self.selection, self.sessions = None, None, {}
        self.edition = self.verification = False

    def en_pause(self):
        """Établi caché par un autre écran, mais pas quitté."""
        self.lecteur.lire(False)
        self.minuteur.stop()

    def non_enregistre(self):
        return any(s.reperes for s in self.sessions.values())

    def oublier(self, chemin):
        """Ce SRT vient d'être réécrit : il sera relu."""
        self.sessions.pop(str(chemin), None)

    def _ouvrir_video(self):
        f = self.film
        if f.video and Path(f.video).exists():
            self.ecran.setCurrentWidget(self.lecteur)
            if self.lecteur.ouvrir(f.video):
                if not f.infos:
                    self._analyser()
                self._lire_onde()
                return
            self._message_ecran("Le lecteur vidéo n'est pas disponible",
                                "Il manque libmpv à côté de l'application. Vous pouvez quand même noter les heures lues "
                                "dans votre lecteur habituel, à droite.", False)
        elif f.video:
            self._message_ecran("La vidéo n'est plus à sa place", f"{f.video}\nSi vous l'avez déplacée, indiquez où "
                                "elle se trouve.", True)
        else:
            self._message_ecran("Pas de vidéo pour ce SRT", "Vous pouvez en associer une, ou noter les heures lues "
                                "dans votre lecteur habituel, à droite.", True)
        self.lecteur.fermer_video()
        self._lire_onde()

    def _message_ecran(self, titre, detail, associer):
        self.titre_sans.setText(titre)
        self.texte_sans.setText(detail)
        self.bouton_associer.setVisible(associer)
        self.ecran.setCurrentWidget(self.sans_video)

    def _video_illisible(self, message):
        if self.film is not None:
            self.lecteur.fermer_video()
            self._message_ecran("Cette vidéo ne s'ouvre pas", message + " Le fichier est peut-être incomplet.", True)

    def _video_prete(self, duree):
        if self.film is None:
            return
        self.ruban.duree = self.carte.duree = self.lecteur.duree or duree or self._fin()
        self.lecteur.piste_audio(self.audio)
        self.lecteur.aller(self.t)
        self._dessiner()

    def _analyser(self):
        """Durée, codec, pistes de la vidéo : pour l'étagère et le panneau de droite."""
        film = self.film

        def fini(infos):
            film.noter_infos(infos)
            self.app.biblio.enregistrer()
            if self.film is film:
                self.inspecteur()
        if dossier_ffmpeg() is not None:
            en_fond(lambda: self.app.moteur.analyser_video(film.video, SuiviMuet(), self.app.arret), fini)

    def _lire_onde(self):
        if self.onde is not None:
            self.onde.arret.set()
        self.onde = self.ruban.onde = None
        f = self.film
        if not f.video or not Path(f.video).exists():
            self.ruban.message_son = "Associez une vidéo pour voir la voix"
            return
        ffmpeg = dossier_ffmpeg()
        if ffmpeg is None:
            self.ruban.message_son = "Il faut ffmpeg pour dessiner le son : cliquez sur « Son »"
            return
        try:
            onde = Onde(f.video, self.audio)
        except OSError:
            return
        self.onde = self.ruban.onde = onde

        def fini(_):
            if onde.erreur:
                self.ruban.message_son = "Le son de cette vidéo n'a pas pu être lu"
                if self.ruban.onde is onde:
                    self.ruban.onde = self.onde = None
            self.ruban.update()
        en_fond(lambda: onde.lire(ffmpeg), fini)

    def associer(self):
        depart = str(self.film.principal().parent)
        fichier, _ = QFileDialog.getOpenFileName(self, "Quelle vidéo ?", depart, self.app.FILTRE_VIDEO)
        self.setFocus()
        if fichier:
            self.film.video, self.film.infos = str(Path(fichier)), {}
            self.film.actualiser()
            self.app.biblio.enregistrer()
            self._ouvrir_video()
            self.actualiser()

    # ------------------------------------------------------------------ Pistes
    def _fin(self):
        fins = [s.fin for s in self.sessions.values()]
        return self.lecteur.duree or (self.film.infos.get("duree") or 0 if self.film else 0) or max(fins, default=0) + 30

    def piste(self):
        return next((p for p in self.film.pistes if p.chemin == self.selection), None) if self.film else None

    def session(self):
        return self.sessions.get(self.selection)

    def actualiser(self, garder=True):
        """Relit les pistes du film. garder : la piste en cours reste choisie, avec ses repères."""
        f = self.film
        if f is None:
            return
        for p in f.pistes:
            s = self.sessions.get(p.chemin)
            if s is None or (not s.reperes and s.perime()):
                try:
                    self.sessions[p.chemin] = SessionRecalage(p.chemin)
                except Exception as e:
                    journal.noter(f"Lecture de {p.chemin}", e)
                    self.app.dire(f"{Path(p.chemin).name} : {e}", erreur=True)
        lisibles = [p for p in f.pistes if p.chemin in self.sessions]
        self.ruban.rangees = [Rangee(p.chemin, self.sessions[p.chemin], p.etat != JAMAIS) for p in lisibles]
        self.ruban.video = f.video if f.video and Path(f.video).exists() else None
        self.ruban.duree = self.carte.duree = self._fin()
        choix = self.selection
        if not garder or choix not in (IMAGE, SON, *(p.chemin for p in lisibles)):
            a_faire = f.a_recaler()
            choix = (a_faire.chemin if a_faire and a_faire.chemin in self.sessions
                     else lisibles[0].chemin if lisibles else IMAGE)
            self.selection = None
        self.choisir(choix)

    def choisir(self, cle):
        if cle != self.selection:
            avant = self.session()
            if self.edition and avant is not None and avant.reperes:
                self.app.dire("Vos repères sont gardés : revenez sur la piste pour finir.")
            self.selection = cle
            self.verification = False
            p = self.piste()
            self.edition = p is not None and (p.etat == JAMAIS or bool(self.session().reperes))
            self.zone = self.cible = None
            if self.edition:
                self._suivante(aller=not self.lecteur.en_lecture())
        self.dessiner()

    def recaler_encore(self):
        self.edition = True
        self._suivante()
        self.dessiner()

    # ------------------------------------------------------------------ Tête de lecture
    def heure(self):
        return self.lecteur.heure() if self.lecteur.video is not None else self.t

    def aller(self, t):
        t = max(0.0, min(t, self._fin()))
        self._a_la_fin = None
        self.t = t
        if self.lecteur.video is not None:
            self.lecteur.aller(t)
        self._battre()

    def _glisser_vers(self, t):
        self.lecteur.lire(False)
        self.aller(t)

    def lire(self):
        if self.lecteur.video is None:
            return
        self._a_la_fin = None
        self.lecteur.basculer()
        self._icones()

    def image(self, sens):
        if self.lecteur.video is None:
            self.aller(self.t + sens / 25)
        else:
            self.lecteur.image(sens)
            self._icones()

    def _aller_a_la_saisie(self):
        t = lire_heure(self.champ_heure.text())
        self.setFocus()
        if t is None:
            self.app.dire(HEURE_INCONNUE, erreur=True)
        else:
            self._glisser_vers(t)

    def _basculer_son(self):
        self.muet = not self.muet
        self.lecteur.couper_son(self.muet)
        ecrire_reglages(son_coupe=self.muet)
        self._icones()

    def _basculer_cache(self, oui):
        self.cacher = oui
        ecrire_reglages(cacher_fin=oui)
        self._dessiner()

    def _battre(self):
        """30 fois par seconde : l'heure, le ruban et le sous-titre suivent la vidéo."""
        if self.film is None:
            return
        t = self.heure()
        lecture = self.lecteur.en_lecture()
        if self._a_la_fin is not None and lecture and t >= self._a_la_fin:
            self._a_la_fin = None
            self.lecteur.lire(False)
        if lecture != getattr(self, "_lecture", None):
            self._lecture = lecture
            self._icones()
        if self.lecteur.video is not None and self.lecteur.pret():
            self.t = t
        if self._derniere_heure != t:
            self._derniere_heure = t
            self.ruban.t = self.carte.t = t
            self.ruban.update()
            self.carte.update()
            if not self.champ_heure.hasFocus():
                self.champ_heure.setText(format_temps(t).replace(".", ","))
        elif self.onde is not None and not self.onde.complete:
            self.ruban.update()
        self._sous_titre(t)

    def _sous_titre(self, t):
        s = self.session() or next((r.session for r in self.ruban.rangees), None)
        i = s.a_l_heure(t) if s else None
        self.lecteur.sous_titre(s.subs[i].text if i is not None else "")

    # ------------------------------------------------------------------ Repères
    def _suivante(self, aller=True):
        """Vise la prochaine réplique conseillée sans repère."""
        s = self.session()
        self.zone = s.prochaine()
        self.cible = s.conseillee(self.zone) if self.zone is not None else None
        if self.cible is not None and aller:
            self.aller(s.debut(self.cible) - 1)

    def viser_zone(self, k):
        s = self.session()
        self.zone, self.cible = k, s.conseillee(k)
        self.aller((s.reperes[self.cible] if self.cible in s.reperes else s.debut(self.cible)) - 1)
        self.dessiner()

    def _viser(self, i):
        """Réplique cliquée dans le ruban : on peut recaler sur n'importe laquelle."""
        zones = self.session().conseillees()
        self.zone = zones.index(i) if i in zones else None
        self.cible = i
        self.verification = False
        self.dessiner()

    def cest_ici(self):
        """La réplique visée commence à l'heure affichée ; le son donne ensuite son début exact."""
        s = self.session()
        if not self.edition or self.verification or self.cible is None or s is None:
            return
        if self.lecteur.video is None:
            return
        t = self.lecteur.heure_sure()
        if t is None:       # l'image n'est pas encore celle demandée : un appui trop rapide
            return
        self._poser(self.cible, t, RAYON)

    def poser_saisie(self, saisie):
        t = lire_heure(saisie)
        if t is None:
            self.app.dire(HEURE_INCONNUE, erreur=True)
        elif self.cible is not None:
            self._poser(self.cible, t, 0)
        self.setFocus()

    def _lachee(self, i, t, sur_la_voix):
        """Réplique glissée dans le ruban. L'aimant travaille sur le dessin : on affine sur le vrai son."""
        self.cible = i
        zones = self.session().conseillees()
        self.zone = zones.index(i) if i in zones else None
        self._poser(i, t, AIMANT if sur_la_voix else 0, glisse=True)

    def _poser(self, i, t, rayon, glisse=False):
        s = self.session()
        if not glisse:
            if s.contredit(i, t):
                self.app.dire(CONTREDIT, erreur=True)
                return
            s.poser(i, t)
        voulu = rayon
        rayon = min(rayon, s.rayon_de_calage(i)) if rayon else 0
        self._suivante(aller=not glisse and not self.lecteur.en_lecture())
        if self.cible is None:
            self.cible = i
            self.zone = None
        self.dessiner()
        ffmpeg = dossier_ffmpeg()
        if not rayon or ffmpeg is None or self.lecteur.video is None:
            if glisse and voulu:
                self.app.dire("Repère posé, calé sur le début de la voix")
            elif voulu and ffmpeg is not None:
                self.app.dire("Repère posé à votre heure : pas de silence avant cette réplique")
            else:
                self.app.dire("Repère posé")
            return
        video, piste, origine = self.film.video, self.audio, self.lecteur.origine

        def fini(voix):
            if s.reperes.get(i) != t:       # déplacé ou retiré entre-temps
                return
            if voix is None or s.contredit(i, voix):
                self.app.dire("Repère posé" if glisse else
                              "Repère posé à votre heure : pas de début de voix net ici")
                return
            s.poser(i, voix)
            self.dessiner()

            def revenir():
                if s.reperes.get(i) == voix:
                    s.poser(i, t)
                    self.dessiner()
            if abs(voix - t) < 0.02:
                self.app.dire("Repère posé, pile sur la voix")
            elif glisse:
                self.app.dire("Repère posé, calé sur le début de la voix")
            else:
                self.app.dire(f"Repère posé, calé sur la voix ({format_ecart(voix - t, 2)})",
                              "Garder mon heure", revenir)
        en_fond(lambda: trouver_debut(ffmpeg, video, t, piste, rayon, origine), fini,
                lambda e: (journal.noter("Calage sur le son", e), self.app.dire("Repère posé")))

    def _pendant_le_glisse(self):
        self._battre()
        self._sous_titre(self.heure())
        self._maj_carte()

    def autre_replique(self):
        s = self.session()
        self.cible = s.autre_replique(self.zone)
        self.aller(s.debut(self.cible) - 1)
        self.dessiner()

    def oter(self):
        self.session().retirer(self.cible)
        self.dessiner()

    def recommencer(self):
        self.session().recommencer()
        self.verification = False
        self._suivante()
        self.dessiner()

    # --- Vérification et enregistrement ---
    def verifier(self):
        s = self.session()
        self.verification = True
        self.zone, self.cible = None, s.controle()
        self.dessiner()
        self.revoir()

    def revoir(self):
        s = self.session()
        if self.cible is None:
            return
        self.aller(s.debut(self.cible) - 2)
        if self.lecteur.video is not None:
            self._a_la_fin = s.fin_de(self.cible) + 1.5
            self.lecteur.lire(True)
            self._icones()

    def reprendre(self):
        self.verification = False
        self.lecteur.lire(False)
        self._suivante(aller=False)
        self.dessiner()

    def enregistrer(self):
        p, s, f = self.piste(), self.session(), self.film
        self.lecteur.lire(False)
        ancien = p.chemin
        try:
            sortie, retires, bilan = s.enregistrer()
        except (RecalageImpossible, OSError) as e:
            self.app.dire(str(e), erreur=True)
            return
        self._nouvelle_version(p, sortie, RECALE)
        s.recommencer()

        def annuler():      # l'ancienne version redevient la bonne ; le nouveau fichier reste dans le dossier
            f.choisir_version(ancien)
            self.app.biblio.enregistrer()
            if self.film is f:
                self.selection = ancien
                self.edition = f.etat(ancien) == JAMAIS
                self.actualiser()
        self.app.dire(f"Enregistré : {Path(sortie).name}"
                      + (f" ({pluriel(retires, 'sous-titre retiré', 'sous-titres retirés')}, avant le début du film)"
                         if retires else "")
                      + (f". {bilan.resume().capitalize()}" if bilan.resume() else ""), "Annuler", annuler)

    def _nouvelle_version(self, p, sortie, etat):
        f = self.film
        if p.code and f.langue(str(sortie)) != p.code:      # langue indiquée à la main : elle suit
            f.langues[str(sortie)] = p.code
        f.choisir_version(sortie, etat)
        self.app.biblio.enregistrer()
        self.selection, self.edition, self.verification = str(sortie), False, False
        self.actualiser()

    def trier(self):
        p, s = self.piste(), self.session()
        try:
            sortie = s.trier()
        except OSError as e:
            self.app.dire(str(e), erreur=True)
            return
        self._nouvelle_version(p, sortie, p.etat)
        self.edition = p.etat == JAMAIS
        if self.edition:
            self._suivante(aller=False)
        self.dessiner()
        self.app.dire(f"Trié et renuméroté : {sortie.name}")

    def rendre_lisible(self):
        p, s, f = self.piste(), self.session(), self.film
        ancien, etat = p.chemin, p.etat
        try:
            sortie, bilan = s.rendre_lisible()
        except OSError as e:
            self.app.dire(str(e), erreur=True)
            return
        self._nouvelle_version(p, sortie, etat)
        self.edition = etat == JAMAIS
        if self.edition:
            self._suivante(aller=False)
        self.dessiner()

        def annuler():
            if self.film is f:
                self.changer_version(ancien)
            else:
                f.choisir_version(ancien)
                self.app.biblio.enregistrer()
        self.app.dire(f"Enregistré : {sortie.name}. {bilan.resume().capitalize()}", "Annuler", annuler)

    def deja_en_phase(self):
        p = self.piste()
        self.film.choisir_version(p.chemin, EN_PHASE)
        self.app.biblio.enregistrer()
        self.edition = False
        self.actualiser()

    def changer_langue(self, code):
        p = self.piste()
        self.film.langues[p.chemin] = code
        self.film.actuels[code] = p.chemin
        self.film.actualiser()
        self.app.biblio.enregistrer()
        self.actualiser()

    def changer_version(self, chemin):
        self.film.choisir_version(chemin)
        self.app.biblio.enregistrer()
        self.selection = chemin
        self.edition = self.film.etat(chemin) == JAMAIS
        self.actualiser()
        if self.edition:
            self._suivante(aller=False)
            self.dessiner()

    # ------------------------------------------------------------------ Dessin
    def dessiner(self):
        self._tetes()
        self._dessiner()
        self.inspecteur()
        self.app.maj_traduire()

    def traduire(self):
        """La piste choisie dans le ruban, sinon la mieux placée pour être traduite."""
        p = self.piste()
        self.app.traduire([self.film], {self.film.id: p.chemin} if p else None)

    def _dessiner(self):
        fin = self._fin()
        limite = fin / 2 if self.cacher else None
        self.ruban.cache_apres = self.carte.cache_apres = limite
        self.ruban.selection, self.ruban.cible = self.selection, self.cible
        self.ruban.editable = self.edition and not self.verification
        self._maj_carte()
        self.ruban.refaire()
        haut = self.ruban.sizeHint().height()
        self.zone_ruban.setFixedHeight(min(haut, max(210, int(self.height() * 0.46))) + 1)
        self._derniere_heure = None
        self._battre()

    def _maj_carte(self):
        s = self.session()
        en_cours = self.edition and s is not None
        self.carte.reperes = list(s.reperes.values()) if en_cours else []
        self.carte.conseils = [s.debut(i) for i in s.conseillees() if i not in s.reperes] if en_cours else []
        self.carte.update()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if self.film is not None:
            self._dessiner()

    def _tetes(self):
        vider(self.d_tetes)
        self.d_tetes.addSpacing(26)
        f, i = self.film, self.film.infos
        noms = {IMAGE: ("Image", " ".join(x for x in (i.get("resolution"), f.codec()) if x) if f.video else "pas de vidéo"),
                SON: ("Son", nom_langue(i["audios"][self.audio][0]) if len(i.get("audios") or []) > self.audio
                      and i["audios"][self.audio][0] not in ("", "und") else "")}
        for p in f.pistes:
            noms[p.chemin] = (p.nom, p.etat)
        for cle, h in self.ruban.hauteurs():
            nom, detail = noms.get(cle, ("", ""))
            b = BoutonRiche("piste", lambda c=cle: self.choisir(c), cle == self.selection, f"{nom}, {detail}")
            d = colonne(b, (14, 4, 8, 4), 0)
            d.addStretch(1)
            for contenu, genre in ((nom, "gras"), (detail, "doux")):
                if contenu:
                    e = b.ligne_texte(d, contenu, genre, retour=False)
                    e.setStyleSheet((f"color: {C['sur_accent']};" if cle == self.selection else "")
                                    + ("font-size: 13px;" if genre == "doux" else ""))
            d.addStretch(1)
            b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            boite = QWidget()       # exactement la hauteur de la piste dans le ruban
            boite.setFixedHeight(h)
            colonne(boite).addWidget(b)
            self.d_tetes.addWidget(boite)

    def inspecteur(self):
        """Refait le panneau de droite."""
        if self.film is None:
            return
        vider(self.d_insp)
        d = self.d_insp
        if self.selection == IMAGE:
            self._insp_image(d)
        elif self.selection == SON:
            self._insp_son(d)
        elif self.piste() is not None and self.session() is not None:
            self._insp_piste(d)
        d.addStretch(1)

    def _insp_image(self, d):
        f = self.film
        d.addWidget(texte("Image", "titre"))
        if not f.video:
            d.addWidget(texte("Aucune vidéo associée."))
            d.addWidget(bouton("Associer une vidéo", self.associer, "principal"))
            self._ajout_srt(d)
            return
        i = f.infos
        if not i:
            d.addWidget(texte(Path(f.video).name, "doux"))
            if dossier_ffmpeg() is None:
                d.addWidget(texte("Il manque ffmpeg pour lire les détails de la vidéo, dessiner le son et assembler un MKV."))
                d.addWidget(bouton("Installer ffmpeg", self.app.installer_ffmpeg, "principal"))
            else:
                d.addWidget(texte("Lecture des détails…", "doux"))
            self._ajout_srt(d)
            return
        d.addWidget(texte(" · ".join(x for x in (i.get("resolution"), f.codec(), duree_courte(i.get("duree")),
                                                 taille_lisible(i.get("taille", 0))) if x), "doux"))
        d.addWidget(texte("Alléger la vidéo ?", "sous"))
        if i.get("codec") == "hevc":
            d.addWidget(texte("Elle est déjà en HEVC : le gain serait faible."))
        attendus = ENCODEURS_HEVC[self.encodeur or "x265"]["attendu"]
        niveau = self.niveaux.get(f.id)
        for nom, detail in ((None, taille_lisible(i.get("taille", 0))), *((n, attendus[n]) for n in NIVEAUX_COMPRESSION)):
            d.addWidget(bouton_choix(nom or "Garder telle quelle", detail, lambda n=nom: self._alleger(n), niveau == nom))
        d.addWidget(texte("Calculé par", "doux"))
        d.addWidget(Liste([(None, "Automatique"), *((k, e["nom"]) for k, e in ENCODEURS_HEVC.items())], self.encodeur,
                          self._changer_encodeur))
        d.addWidget(bouton("Assembler le MKV", lambda: self.app.assembler(f), "principal"))
        dedans = i.get("sous_titres") or []
        if dedans:
            d.addWidget(trait())
            d.addWidget(texte("Sous-titres déjà dans la vidéo", "sous"))
            for rang, (langue, titre, codec) in enumerate(dedans):
                nom = titre or (nom_langue(langue) if langue and langue != "und" else f"Piste {rang + 1}")
                if codec in SOUS_TITRES_TEXTE:
                    d.addLayout(ligne(texte(nom), None, bouton(
                        "Extraire en SRT", lambda r=rang, l=langue: self._extraire(r, l))))
                else:
                    d.addWidget(texte(f"{nom} : ce sont des images, pas du texte.", "doux"))
        self._ajout_srt(d)

    def _ajout_srt(self, d):
        d.addWidget(trait())
        d.addWidget(bouton("Ajouter des sous-titres à ce film", self.ajouter_srt))

    def ajouter_srt(self, fichier=None):
        if fichier is None:
            fichier, _ = QFileDialog.getOpenFileName(self, "Quels sous-titres ?", str(self.film.principal().parent),
                                                     f"Sous-titres ({motifs(EXTENSIONS_SOUS_TITRES)})")
            self.setFocus()
            if fichier:         # un VTT ou un ASS est d'abord converti
                self.app.ajouter_fichiers([fichier])
        elif fichier:
            fichier = Path(fichier)
            self.film.choisir_version(fichier)
            self.app.biblio.enregistrer()
            self.selection, self.edition = None, False
            self.sessions.pop(str(fichier), None)
            self.actualiser()
            if str(fichier) in self.sessions:
                self.choisir(str(fichier))

    def _alleger(self, niveau):
        self.niveaux[self.film.id] = niveau
        self.inspecteur()

    def _changer_encodeur(self, cle):
        self.encodeur = cle
        self.inspecteur()

    def _extraire(self, rang, langue):
        f = self.film
        video = Path(f.video)
        code = langue if langue and langue != "und" else ""
        sortie = nom_srt(video.parent, base_video(video.stem), code, [])

        def fini(chemin):
            f.choisir_version(chemin, FOURNI)
            self.app.biblio.enregistrer()
            self.app.dire(f"Extrait : {Path(chemin).name}")
            if self.film is f:
                self.actualiser()
        self.app.dire("Extraction du sous-titre…")
        en_fond(lambda: self.app.moteur.extraire_srt(video, rang, sortie, SuiviMuet(), self.app.arret), fini,
                lambda e: self.app.dire(f"Extraction impossible : {e}", erreur=True))

    def _insp_son(self, d):
        audios = self.film.infos.get("audios") or []
        d.addWidget(texte("Son", "titre"))
        if not self.film.video:
            d.addWidget(texte("Associez une vidéo pour voir et entendre la voix."))
            return
        if dossier_ffmpeg() is None:
            d.addWidget(texte("Il manque ffmpeg, l'outil qui lit le son. Avec lui, la voix se dessine dans le ruban et "
                              "les repères se calent dessus tout seuls."))
            d.addWidget(bouton("Installer ffmpeg", self.app.installer_ffmpeg, "principal"))
            return
        d.addWidget(texte("C'est la piste que l'appli écoute pour caler les répliques. En 5.1, elle prend surtout la "
                          "voie centrale, celle des dialogues."))
        if len(audios) > 1:
            d.addWidget(texte("Piste écoutée", "sous"))
            for rang, (langue, titre) in enumerate(audios):
                nom = titre or (nom_langue(langue) if langue and langue != "und" else f"Piste {rang + 1}")
                d.addWidget(bouton_choix(nom, "", lambda r=rang: self._changer_audio(r), rang == self.audio))
            d.addWidget(texte("Choisissez la version originale : c'est elle que suivent les sous-titres.", "doux"))

    def _changer_audio(self, rang):
        self.audio = rang
        self.lecteur.piste_audio(rang)
        self._lire_onde()
        self.dessiner()

    def _insp_piste(self, d):
        f, p, s = self.film, self.piste(), self.session()
        d.addWidget(texte(p.nom, "titre"))
        d.addWidget(texte(Path(p.chemin).name.replace(".", ".\u200b"), "doux"))
        if not p.code:
            d.addWidget(texte("Quelle est sa langue ?", "gras"))
            d.addWidget(Liste([("", "À préciser"), *((c, n) for n, c in LANGUAGES.items())], "",
                              lambda c: c and self.changer_langue(c)))
        if len(p.versions) > 1 and not self.edition:
            d.addWidget(texte("Version utilisée", "gras"))
            liste = Liste([(v, Path(v).name) for v in p.versions], p.chemin, self.changer_version)
            liste.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            d.addWidget(liste)
        if self.edition and self.verification:
            self._insp_verification(d, s)
            return
        if self.edition:
            self._insp_recalage(d, p, s)
        else:
            d.addWidget(texte({FOURNI: "Fournie avec la vidéo, déjà en phase."}.get(p.etat, "En phase avec le film."),
                              "gros"))
            if p.etat == RECALE:
                d.addWidget(texte("L'ancien fichier est toujours dans le dossier.", "doux"))
            d.addWidget(bouton("Recaler encore" if p.etat == RECALE else "Recaler quand même", self.recaler_encore))
        d.addWidget(trait())
        if f.video:
            d.addWidget(bouton("Assembler le MKV", lambda: self.app.assembler(f)))
        bilan = s.lisibilite()
        if bilan.corrections and not s.reperes:     # avec des repères, « Enregistrer le recalage » s'en charge
            d.addWidget(bouton("Corriger la lisibilité", self.rendre_lisible, bulle="Dans un nouveau fichier. Ni les mots "
                               "ni le début des répliques ne changent"))
            d.addWidget(texte(f"À faire : {bilan.corrige()}.", "doux"))
        if bilan.restes:
            d.addWidget(texte(f"À savoir : {bilan.reste()}, sans correction possible.", "doux"))
        d.addWidget(bouton("Trier et renuméroter", self.trier, "lien",
                           "Remet les sous-titres dans l'ordre et refait leurs numéros, dans un nouveau fichier"))

    def _insp_verification(self, d, s):
        if self.cible is None:
            d.addWidget(texte("Parcourez le film pour vérifier.", "gros"))
            d.addWidget(texte("Ce fichier est trop court pour proposer une réplique de contrôle.", "doux"))
        else:
            d.addWidget(texte("Cette réplique tombe-t-elle juste ?", "gros"))
            d.addWidget(texte(f"« {self._visible(s, self.cible)} »"))
            d.addWidget(texte("Elle n'a pas servi au calcul. Si elle colle à la voix, le reste aussi."
                              if self.lecteur.video else
                              f"Elle doit s'entendre à {format_temps(s.debut(self.cible))[:8]} dans votre lecteur.", "doux"))
            if self.lecteur.video:
                d.addWidget(bouton("Revoir le passage", self.revoir))
        alerte = s.alerte()
        if alerte:
            d.addWidget(texte(alerte.lstrip("⚠ "), "doux"))
        d.addWidget(bouton("Oui, enregistrer le recalage", self.enregistrer, "principal"))
        d.addWidget(bouton("Non, reprendre les repères", self.reprendre, "lien"))

    def _visible(self, s, i):
        """Texte d'une réplique, sauf si elle dévoilerait la fin du film."""
        cache = self.cacher and s.debut(i) > self._fin() / 2
        return "Réplique de la fin du film, cachée" if cache else s.textes[i]

    def _etat_recalage(self, s):
        n = len(s.reperes)
        if not n:
            if self.lecteur.video is None:
                return "À quelle heure entendez-vous cette réplique ?", ("Notez l'heure lue dans votre lecteur. Toute la "
                                                                         "piste suivra.")
            guide = next((p for p in self.film.pistes if p.etat != JAMAIS and p.chemin != self.selection), None)
            return "Glissez une réplique sous la voix qui la prononce.", (
                "Toute la piste suit. Repérez la bosse du son"
                + (f", ou servez-vous de la piste bleue : {avec_article(guide.nom)} est déjà en phase." if guide else "."))
        if n == 1:
            return "Tout est décalé d'autant.", ("Un deuxième repère, plus loin dans le film, dira si la vitesse est la "
                                                 "même.")
        if s.inhabituel():
            return "Un repère est sans doute mal placé.", "L'étirement obtenu est inhabituel. Reprenez le dernier."
        titre = ("Simple décalage, même vitesse." if s.simple else
                 f"Décalé, et {'plus rapide' if s.echelle > 1 else 'plus lent'} que le film. Les deux sont corrigés.")
        doute = s.imprecision()
        if doute > 1:
            return titre, (f"Les repères sont proches : la fin du film peut encore bouger de {doute:.0f} s environ. "
                           "Posez-en un plus loin.")
        return titre, "Vous pouvez vérifier, ou ajouter un repère pour plus de précision."

    def _insp_recalage(self, d, p, s):
        titre, detail = self._etat_recalage(s)
        d.addWidget(texte(titre, "gros"))
        d.addWidget(texte(detail, "doux"))
        if s.reperes:
            d.addWidget(Courbe(s, lambda e: format_ecart(e, 1)))
        d.addWidget(texte("Répliques faciles à repérer", "sous"))
        for k in range(len(s.zones)):
            i = s.conseillee(k)
            self._replique(d, s, i, k == self.zone, lambda k=k: self.viser_zone(k), True)
        ailleurs = {i for i in s.reperes if i not in s.conseillees()}
        if self.cible is not None and self.zone is None and self.cible not in s.conseillees():
            ailleurs.add(self.cible)
        if ailleurs:
            d.addWidget(texte("Choisies dans le ruban", "sous"))
            for i in sorted(ailleurs):
                self._replique(d, s, i, i == self.cible, lambda i=i: (self._viser(i), self.aller(s.debut(i) - 1)), False)
        if s.reperes:
            d.addLayout(ligne(bouton("Vérifier", self.verifier, "principal"), bouton("Recommencer", self.recommencer),
                              None))
        elif p.etat == JAMAIS:
            d.addWidget(bouton("Elle est déjà en phase", self.deja_en_phase, "lien"))

    def _replique(self, d, s, i, active, viser, conseillee):
        pose = i in s.reperes
        contenu = self._visible(s, i)
        heure = f"posé à {format_temps(s.reperes[i]).replace('.', ',')}" if pose else heure_courte(s.debut(i))
        b = BoutonRiche("repere", viser, active, f"{contenu}, {heure}")
        interieur = QHBoxLayout(b)
        interieur.setContentsMargins(0, 6, 0, 6)
        interieur.setSpacing(10)
        interieur.addWidget(_Point(pose, active), 0, Qt.AlignmentFlag.AlignTop)
        droite = colonne(espace=1)
        b.ligne_texte(droite, contenu, "gras" if active else None)
        b.ligne_texte(droite, heure, "doux")
        interieur.addLayout(droite, 1)
        d.addWidget(b)
        if not active:
            return
        if self.lecteur.video is not None:
            d.addWidget(bouton("C'est ici (Entrée)", self.cest_ici, "principal"))
        saisie = QLineEdit()
        saisie.setPlaceholderText("ou l'heure : 0:12:41,5")
        saisie.setAccessibleName("Heure où la réplique s'entend")
        saisie.returnPressed.connect(lambda: self.poser_saisie(saisie.text()))
        d.addLayout(ligne(saisie, bouton("Poser", lambda: self.poser_saisie(saisie.text()))))
        liens = []
        if conseillee and len(s.zones[self.zone]) > 1:
            liens.append(bouton("Autre réplique", self.autre_replique, "lien", "Proposer une autre réplique du même passage"))
        if pose:
            liens.append(bouton("Ôter ce repère", self.oter, "lien"))
        if liens:
            d.addWidget(en_flot(*liens))

    # ------------------------------------------------------------------ Clavier, souris, dépôt
    def keyPressEvent(self, ev):
        actif = self.app.focusWidget()
        if self.film is None or isinstance(actif, (QLineEdit, QComboBox)):
            return super().keyPressEvent(ev)        # la touche a déjà servi au champ
        touche, maj = ev.key(), bool(ev.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if touche == Qt.Key.Key_Space:
            self.lire()
        elif touche in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if isinstance(actif, QAbstractButton):  # atteint avec Tab
                actif.click()
            elif not ev.isAutoRepeat():
                self.cest_ici()
        elif touche in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            sens = 1 if touche == Qt.Key.Key_Right else -1
            if maj:
                self._glisser_vers(self.heure() + sens)
            else:
                self.image(sens)
        elif touche == Qt.Key.Key_M:
            self._basculer_son()
        else:
            super().keyPressEvent(ev)

    def mousePressEvent(self, ev):
        self.setFocus()         # un clic hors d'un champ rend le clavier au lecteur
        super().mousePressEvent(ev)

    def changeEvent(self, ev):
        if ev.type() == QEvent.Type.StyleChange and self.film is not None:
            self.ruban.update()
        super().changeEvent(ev)


class _Point(QWidget):
    """Pastille d'une réplique : vide, visée ou posée."""

    def __init__(self, pose, active):
        super().__init__()
        self.pose, self.active = pose, active
        self.setFixedSize(18, 22)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(couleur("accent" if self.pose or self.active else "doux"), 2.5))
        p.setBrush(couleur("accent") if self.pose else Qt.BrushStyle.NoBrush)
        p.drawEllipse(QRectF(2, 4, 14, 14))
