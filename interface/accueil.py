"""L'accueil : une seule entrée pour tout (adresse, vidéo, SRT) et l'étagère « Mes films »."""

import re
from pathlib import Path

from PySide6.QtCore import QPoint, QRectF, QSize, Qt
from PySide6.QtGui import QPainter, QPainterPath
from PySide6.QtWidgets import (
    QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QMenu, QScrollArea,
    QSizePolicy, QWidget
)

from autres_formats import EXTENSIONS_SOUS_TITRES
from bibliotheque import FOURNI, JAMAIS, date_fr
from commun import EXTENSIONS_VIDEO, WINDOWS, montrer_fichier, normaliser, taille_lisible
from telechargement import (
    CHOIX_CONNEXION, CONNEXION_AUCUNE, CONNEXION_FICHIER, LANGUE_UTILISATEUR, NAVIGATEURS, NIVEAUX_COMPRESSION,
    NOMS_LANGUES, dossier_playlist, duree_courte, ecrire_reglages, entrees_playlist, est_auto, lire_deja_telecharges,
    lire_reglages, marque_playlist, pistes_disponibles
)

from .outils_ui import (
    Liste, SuiviMuet, bouton, case, colonne, demander, en_flot, en_fond, ligne, pluriel, texte, vider
)
from .puces import Puces
from .theme import couleur
from .travaux import Travail

SON_SEUL = "son"
RE_SITE = re.compile(r"(?:www\.|(?:[a-z0-9-]+\.)+(?:com|fr|tv|org|net|be|ch|eu|io)/)", re.I)


def reconnaitre(saisie):
    """(genre, valeur nettoyée) : « adresse », « srt », « video », « inconnu » ou None si rien n'est saisi."""
    # Collé depuis l'explorateur (« Copier en tant que chemin ») : entre guillemets. Le nom d'un fichier peut contenir
    # de vraies espaces insécables : on ne normalise que si le fichier n'existe pas tel quel
    brut = saisie.strip().strip("\"'").strip()
    if not brut:
        return None, ""
    propre = normaliser(brut, casse=False)
    if re.match(r"https?://", propre, re.I):
        return "adresse", propre
    chemin = brut[8 if WINDOWS else 7:] if brut.lower().startswith("file://") else brut
    for candidat in (chemin, propre):
        try:
            existe = Path(candidat).is_file()
        except (OSError, ValueError):
            existe = False
        if existe:
            suffixe = Path(candidat).suffix.lower()
            return ("srt" if suffixe in EXTENSIONS_SOUS_TITRES else "video" if suffixe in EXTENSIONS_VIDEO else "inconnu"), candidat
    if RE_SITE.match(propre):
        return "adresse", "https://" + propre
    return ("absent" if Path(propre).suffix.lower() in (*EXTENSIONS_SOUS_TITRES, *EXTENSIONS_VIDEO) else "inconnu"), propre


def dossier_par_defaut():
    garde = lire_reglages().get("dossier")
    if garde and Path(garde).is_dir():
        return Path(garde)
    videos = Path.home() / "Videos"
    return videos if videos.is_dir() else Path.home()


class Accueil(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.choisis = set()            # films cochés
        self.absents = set()
        self.formulaire = None
        self._numero = 0                # analyse en cours : une réponse en retard est ignorée
        d = colonne(self, 0, 0)
        zone = QScrollArea()
        zone.setWidgetResizable(True)
        zone.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        page = QWidget()
        self.d_page = colonne(page, 0, 0)
        zone.setWidget(page)
        d.addWidget(zone, 1)

        # --- Entrée ---
        entree = QFrame()
        entree.setObjectName("entree")
        self.d_entree = _centre(entree, (0, 34, 0, 34), 16)
        self.d_entree.addWidget(texte("Quel film voulez-vous sous-titrer ?", "grand"))
        self.adresse = QLineEdit()
        self.adresse.setObjectName("adresse")
        self.adresse.setPlaceholderText("Collez une adresse, déposez une vidéo ou des sous-titres")
        self.adresse.setAccessibleName("Adresse ou fichier")
        self.adresse.setClearButtonEnabled(True)
        self.adresse.returnPressed.connect(self.ajouter)
        ajouter = bouton("Ajouter", self.ajouter, "principal")
        parcourir = bouton("Parcourir…", self.parcourir, "velours")
        for b in (ajouter, parcourir):
            b.setMinimumHeight(48)
        rang = ligne(self.adresse, ajouter, parcourir, espace=10)
        rang.setStretch(0, 1)
        self.d_entree.addLayout(rang)
        self.zone_analyse = colonne()
        self.d_entree.addLayout(self.zone_analyse)
        self.d_page.addWidget(entree)

        # --- Étagère ---
        bas = QWidget()
        self.d_etagere = _centre(bas, (0, 26, 0, 40), 0)
        self.d_page.addWidget(bas)
        self.d_page.addStretch(1)

        # --- Films cochés ---
        self.lot = QFrame()
        self.lot.setObjectName("lot")
        self.d_lot = colonne(self.lot, (28, 10, 28, 10))
        d.addWidget(self.lot)
        self.lot.hide()

    # ------------------------------------------------------------------ Étagère
    def montrer(self):
        self.refaire()
        self.adresse.setFocus()
        films = list(self.app.biblio.films)

        def relire():       # hors de l'interface : un disque externe peut mettre du temps à répondre
            absents = {f.id for f in films if f.absent()}
            for f in films:
                if f.id not in absents:
                    f.actualiser()
            return absents

        def fini(absents):
            self.absents = absents
            self.refaire()
            for f in films:
                if f.video and not f.infos and f.id not in absents:
                    self.app.analyser_film(f)
        en_fond(relire, fini)

    def refaire(self):
        vider(self.d_etagere)
        films = self.app.biblio.films
        self.choisis &= {f.id for f in films}
        self.d_etagere.addWidget(texte("Mes films", "titre"))
        self.d_etagere.addSpacing(8)
        if not films:
            self.d_etagere.addWidget(texte("Encore aucun film. Collez l'adresse d'une vidéo, ou déposez ici une vidéo ou "
                                           "des sous-titres : le film viendra se ranger dans cette liste.", "doux"))
        for f in films:
            self.d_etagere.addWidget(LigneFilm(self, f))
        self._refaire_lot()

    def cocher(self, film, oui):
        (self.choisis.add if oui else self.choisis.discard)(film.id)
        self._refaire_lot()

    def _films_choisis(self):
        return [f for f in self.app.biblio.films if f.id in self.choisis]

    def _refaire_lot(self):
        vider(self.d_lot)
        n = len(self.choisis)
        self.lot.setVisible(bool(n))
        if not n:
            return
        alleger = bouton("Alléger en HEVC", None, "velours")
        menu = QMenu(alleger)
        for niveau in NIVEAUX_COMPRESSION:
            menu.addAction(niveau, lambda x=niveau: self._alleger(x))
        alleger.clicked.connect(lambda: menu.exec(alleger.mapToGlobal(alleger.rect().topLeft())
                                                  - QPoint(0, menu.sizeHint().height())))
        self.d_lot.addWidget(en_flot(
            texte(pluriel(n, "film choisi", "films choisis"), retour=False),
            bouton("Traduire à la suite", lambda: self.app.traduire(self._films_choisis()), "velours"), alleger,
            bouton("Retirer de la liste", self._retirer_lot, "velours"),
            bouton("Annuler", self.decocher, "lienvelours")))

    def decocher(self):
        self.choisis.clear()
        self.refaire()

    def _alleger(self, niveau):
        films = [f for f in self._films_choisis() if f.video and f.infos.get("codec") != "hevc"]
        if not films:
            self.app.dire("Ces films sont déjà en HEVC, ou n'ont pas de vidéo.", erreur=True)
        elif self.app.accord_outils(False):
            for f in films:
                self.app.lancer_assemblage(f, [], (None, niveau))
            self.decocher()

    def _retirer_lot(self):
        for f in self._films_choisis():
            self.app.biblio.retirer(f)
        self.decocher()
        self.app.dire("Retirés de la liste. Les fichiers n'ont pas bougé.")

    def retirer(self, film):
        self.app.biblio.retirer(film)
        self.refaire()
        self.app.dire(f"« {film.titre} » retiré de la liste. Les fichiers n'ont pas bougé.")

    # ------------------------------------------------------------------ Entrée
    def parcourir(self):
        fichiers, _ = QFileDialog.getOpenFileNames(self, "Vidéos ou sous-titres", str(dossier_par_defaut()),
                                                   self.app.FILTRE_TOUT)
        if fichiers:
            self.app.ajouter_fichiers(fichiers)

    def ajouter(self):
        genre, valeur = reconnaitre(self.adresse.text())
        if genre is None:
            return
        if genre in ("srt", "video"):
            self.fermer_analyse()
            self.app.ajouter_fichiers([valeur])
        elif genre == "adresse":
            self._analyser(valeur)
        else:
            self._message("Ce fichier est introuvable." if genre == "absent" else
                          "Je ne reconnais ni une adresse, ni une vidéo, ni des sous-titres. Une adresse commence par https://, "
                          "un fichier finit par .mkv, .mp4, .srt, .vtt, .ass…")

    def fermer_analyse(self):
        self._numero += 1
        self.formulaire = None
        self.app.arret_analyse.set()
        vider(self.zone_analyse)
        self.adresse.clear()

    def _message(self, contenu, attente=False):
        vider(self.zone_analyse)
        cadre = QFrame()
        cadre.setObjectName("analyse")
        d = colonne(cadre, 20, 10)
        e = texte(contenu, selectionnable=True)
        d.addWidget(e)
        if attente:
            d.addLayout(ligne(bouton("Annuler", self.fermer_analyse), None))
        self.zone_analyse.addWidget(cadre)
        return e

    def _analyser(self, url):
        playlist = False
        # Vidéo ouverte depuis une playlist : laquelle des deux veut-on ?
        if re.search(r"[?&]list=", url, re.I) and re.search(r"[?&]v=", url, re.I):
            playlist = demander(self, "Vidéo d'une playlist", "Cette adresse ouvre une vidéo qui fait partie d'une playlist.",
                                "Toute la playlist", "Seulement cette vidéo")
        if not self.app.accord_outils():
            return
        self._numero += 1
        numero = self._numero
        arret = self.app.nouvelle_analyse()
        etiquette = self._message("Lecture de la page…", attente=True)

        def dire(contenu):
            if numero == self._numero:
                etiquette.setText(contenu)

        def fini(info):
            self.app.vignettes.reessayer()      # ffmpeg vient peut-être d'arriver
            if numero != self._numero:
                return
            vider(self.zone_analyse)
            if info.get("_type") == "playlist":
                entrees = entrees_playlist(info)
                if not entrees:
                    self._message("Aucune vidéo accessible dans cette playlist.")
                    return
                self.formulaire = FormulairePlaylist(self, url, info, entrees)
            else:
                self.formulaire = FormulaireVideo(self, url, info)
            self.zone_analyse.addWidget(self.formulaire)

        def rate(e):
            if numero == self._numero and not arret.is_set():
                self._message(f"La page n'a pas pu être lue : {e}")
        en_fond(lambda: self.app.moteur.analyser_adresse(url, playlist, SuiviMuet(dire), arret), fini, rate)


def _centre(parent, marges, espace, largeur=1100):
    """Colonne centrée, jamais plus large que `largeur`."""
    d = QHBoxLayout(parent)
    d.setContentsMargins(28, marges[1], 28, marges[3])
    d.addStretch(1)
    interieur = QWidget()
    interieur.setMaximumWidth(largeur)
    interieur.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    d.addWidget(interieur, 1000)
    d.addStretch(1)
    return colonne(interieur, 0, espace)


class Affiche(QWidget):
    """Une image du film, coins arrondis."""

    def __init__(self, app, film):
        super().__init__()
        self.app, self.film = app, film
        self.setFixedSize(QSize(148, 83))
        app.vignettes.prete.connect(self.update)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        contour = QPainterPath()
        contour.addRoundedRect(QRectF(self.rect()), 8, 8)
        p.setClipPath(contour)
        p.fillRect(self.rect(), couleur("velours"))
        f = self.film
        image = self.app.vignettes.image(f.video, max(5, (f.infos.get("duree") or 0) * 0.12)) if (
            f.video and f.infos) else None
        if image is not None:
            e = max(self.width() / image.width(), self.height() / image.height())
            l, h = image.width() * e, image.height() * e
            p.drawPixmap(QRectF((self.width() - l) / 2, (self.height() - h) / 2, l, h), image, QRectF(image.rect()))
        elif not f.video:
            p.setPen(couleur("sur_velours"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "SRT seul")


class LigneFilm(QFrame):
    def __init__(self, accueil, f):
        super().__init__()
        self.setObjectName("ligne")
        app, absent = accueil.app, f.id in accueil.absents
        d = QHBoxLayout(self)
        d.setContentsMargins(0, 14, 0, 14)
        d.setSpacing(16)
        c = case("", f.id in accueil.choisis, lambda oui: accueil.cocher(f, oui))
        c.setAccessibleName(f"Choisir {f.titre}")
        d.addWidget(c)
        d.addWidget(Affiche(app, f))
        milieu = colonne(espace=5)
        titre = bouton(f.titre, lambda: app.ouvrir(f) if f.video or absent else app.traduire([f]), "titre")
        titre.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        titre.setToolTip(str(f.principal()))
        i = f.infos
        details = [f.annee]
        if f.video:
            details += [duree_courte(i.get("duree")), " ".join(x for x in (i.get("resolution"), f.codec()) if x),
                        taille_lisible(i["taille"]) if i.get("taille") else ""]
        else:
            details.append("sans vidéo")
        details.append(f"ajouté le {date_fr(f.ajout)}")
        milieu.addStretch(1)
        milieu.addWidget(titre)
        milieu.addWidget(texte(" · ".join(x for x in details if x), "doux"))
        if absent:
            milieu.addWidget(texte("Fichier introuvable : déplacé, supprimé, ou disque débranché.", "etat"))
        elif f.pistes:
            milieu.addWidget(en_flot(*(texte(f"{p.nom}, {p.etat}", "etat" if p.etat == JAMAIS else "fait", retour=False)
                                       for p in f.pistes), espace=6, espace_lignes=6))
        elif i.get("sous_titres"):
            milieu.addWidget(texte(pluriel(len(i["sous_titres"]), "sous-titre") + " dans la vidéo", "doux"))
        milieu.addStretch(1)
        d.addLayout(milieu, 1)
        mots, action = ("Ouvrir", "ouvrir") if absent else f.a_faire()
        d.addWidget(bouton(mots, lambda: app.faire(f, action), None if mots == "Ouvrir" else "principal"))
        # Traduire et recaler sont toujours à portée, quelle que soit la suite conseillée
        if f.pistes and not absent:
            if action != "traduire":
                d.addWidget(bouton("Traduire", lambda: app.traduire([f])))
            elif not f.video:
                d.addWidget(bouton("Recaler", lambda: app.ouvrir(f)))
        plus = bouton("⋯", None, "outil", "Autres actions")
        plus.setAccessibleName(f"Autres actions pour {f.titre}")
        menu = QMenu(plus)
        menu.addAction("Ouvrir le dossier", lambda: montrer_fichier(f.principal()))
        if f.video and not absent:
            menu.addAction("Assembler le MKV", lambda: app.assembler(f))
        menu.addSeparator()
        menu.addAction("Retirer de la liste", lambda: accueil.retirer(f))
        plus.clicked.connect(lambda: menu.exec(plus.mapToGlobal(plus.rect().bottomLeft())))
        d.addWidget(plus)


# ---------------------------------------------------------------------- Téléchargement
class Formulaire(QFrame):
    """Ce qui est commun à une vidéo et à une playlist : qualité, dossier, connexion, allègement."""

    def __init__(self, accueil, url):
        super().__init__()
        self.setObjectName("analyse")
        self.accueil, self.app, self.url = accueil, accueil.app, url
        self.dossier = dossier_par_defaut()
        self.d = colonne(self, (22, 18, 22, 18), 12)

    def _liste_qualites(self, hauteurs):
        self.qualite = Liste([(None, "la meilleure qualité"), *((h, f"{h}p") for h in hauteurs),
                              (SON_SEUL, "le son seul (MP3)")], None, lambda _: self._maj(), "phrase")
        return self.qualite

    def _avances(self):
        """« Dossier, connexion, allègement », replié d'office."""
        self.boite = QWidget()
        g = QGridLayout(self.boite)
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(14)
        g.setColumnStretch(1, 1)
        self.e_dossier = texte("", retour=True)
        g.addWidget(texte("Enregistrer dans", "gras", retour=False), 0, 0)
        g.addWidget(self.e_dossier, 0, 1)
        g.addWidget(bouton("Changer…", self._changer_dossier), 0, 2)
        g.addWidget(texte("Vidéo réservée à un compte", "gras", retour=False), 1, 0)
        noms = {CONNEXION_AUCUNE: "Sans connexion", **{n: f"Session ouverte dans {n}" for n in NAVIGATEURS}}
        self.connexion = Liste([(c, noms.get(c, c)) for c in CHOIX_CONNEXION], self.app.moteur.connexion[0],
                               self._changer_connexion)
        g.addLayout(ligne(self.connexion, None), 1, 1, 1, 2)
        g.addWidget(texte("Alléger en HEVC ensuite", "gras", retour=False), 2, 0)
        self.allegement = Liste([(None, "Non"), *((n, n) for n in NIVEAUX_COMPRESSION)], None)
        g.addLayout(ligne(self.allegement, None), 2, 1, 1, 2)
        self.integrer = case("Mettre tout de suite les sous-titres dans le MKV", lire_reglages().get("integrer") is True,
                             lambda oui: ecrire_reglages(integrer=oui))
        self.integrer.setToolTip("Sans cette case, les SRT restent à côté de la vidéo : vous pouvez les vérifier et les "
                                 "traduire, puis tout assembler à la fin.")
        g.addWidget(self.integrer, 3, 0, 1, 3)
        self.conseil = texte("Aucun mot de passe n'est demandé : l'appli réutilise la session ouverte dans votre navigateur. "
                             + ("Sous Windows, Chrome et Edge ne se laissent plus lire : prenez Firefox, ou un fichier "
                                "cookies.txt. " if WINDOWS else "") +
                             "Les vidéos protégées contre la copie (DRM) ne peuvent pas être téléchargées.", "doux")
        g.addWidget(self.conseil, 4, 0, 1, 3)
        self.boite.hide()
        self.b_avances = bouton("Dossier, connexion, allègement", self._deplier, "lien")
        self.d.addLayout(ligne(self.b_avances, None))
        self.d.addWidget(self.boite)

    def _deplier(self):
        self.boite.setVisible(self.boite.isHidden())

    def _fin(self):
        self.b_lancer = bouton("Télécharger", self.lancer, "principal")
        self.d.addLayout(ligne(self.b_lancer, bouton("Annuler", self.accueil.fermer_analyse), None))

    def _changer_dossier(self):
        choix = QFileDialog.getExistingDirectory(self, "Dossier où enregistrer les vidéos", str(self.dossier))
        if choix:
            self.dossier = Path(choix)
            ecrire_reglages(dossier=choix)
            self._maj()

    def _changer_connexion(self, choix):
        moteur = self.app.moteur
        fichier = moteur.fichier_cookies
        if choix == CONNEXION_FICHIER:
            fichier, _ = QFileDialog.getOpenFileName(self, "Fichier de cookies (cookies.txt)",
                                                     str(Path(fichier).parent) if fichier else "", "Cookies (*.txt)")
            if not fichier:
                self.connexion.choisir(moteur.connexion[0])
                return
        moteur.choisir_connexion(choix, fichier)
        self.connexion.choisir(moteur.connexion[0])

    def _travail(self, titre, detail, t):
        """Met un téléchargement dans la file ; à la fin, le film arrive sur l'étagère."""
        app = self.app
        # Un nouveau sous-dossier d'une playlist n'existe pas encore
        travail = Travail("dl", titre, detail, lambda suivi, arret: app.moteur.telecharger(t, suivi, arret), cle=t["cle"])

        def fini(resultat):
            fichier, srts, gain, integres = resultat
            travail.fichier = fichier
            if t["audio_seul"]:
                return f"Créé : {Path(fichier).name}"
            film = app.biblio.ajouter_video(fichier, srts, FOURNI)
            app.analyser_film(film)
            app.film_change(film)
            compte = pluriel(integres, "sous-titre intégré", "sous-titres intégrés") if integres else (
                pluriel(len(srts), "sous-titre") + " à côté" if srts else "sans sous-titres")
            if gain:
                compte += (f", {taille_lisible(gain[0])} → {taille_lisible(gain[1])}" if gain[1]
                           else ", compression inutile ici")
            return f"{Path(fichier).name} ({compte})"
        travail.fini = fini
        app.travaux.ajouter(travail)

    def _commun(self):
        q = self.qualite.valeur()
        son = q == SON_SEUL
        return {"dossier": self.dossier, "audio_seul": son, "hauteur": None if son else q,
                "integrer": self.integrer.isChecked(), "langues_st": [],
                "compression": (None, self.allegement.valeur()) if self.allegement.valeur() and not son else None}

    def _creer_dossier(self, dossier):
        try:
            Path(dossier).mkdir(parents=True, exist_ok=True)
            return True
        except OSError as e:
            self.app.dire(f"Ce dossier ne peut pas être utilisé : {e.strerror or e}", erreur=True)
            return False


class FormulaireVideo(Formulaire):
    def __init__(self, accueil, url, info):
        super().__init__(accueil, url)
        self.info = info
        self.audios, hauteurs, self.sous_titres, proposee = pistes_disponibles(info)
        d = self.d
        d.addWidget(texte(info.get("title") or "Sans titre", "titre"))
        d.addWidget(texte(" · ".join(x for x in (
            duree_courte(info.get("duration")), f"jusqu'en {hauteurs[0]}p" if hauteurs else "",
            pluriel(len(self.audios), "piste audio", "pistes audio") if len(self.audios) > 1 else "",
            pluriel(len(self.sous_titres), "langue de sous-titres", "langues de sous-titres") if self.sous_titres
            else "aucun sous-titre proposé", info.get("extractor_key") or "") if x), "doux"))
        d.addWidget(en_flot(texte("Télécharger en", "phrase", retour=False), self._liste_qualites(hauteurs)))
        self.titre_son = texte("Avec le son", "sous")
        self.choix_son = Puces([(a.format_id, a.libelle) for a in self.audios],
                               [proposee.format_id] if proposee else [])
        self.choix_son.change.connect(self._maj)
        if len(self.audios) > 1:
            d.addWidget(self.titre_son)
            d.addWidget(self.choix_son)
        self.titre_st = texte("Et les sous-titres", "sous")
        # Coché d'office : le vrai sous-titre français, jamais une piste automatique
        self.choix_st = Puces(self.sous_titres, [c for c, nom in self.sous_titres
                                                 if c == LANGUE_UTILISATEUR and not est_auto(nom)])
        if self.sous_titres:
            d.addWidget(self.titre_st)
            d.addWidget(self.choix_st)
        self._avances()
        self._fin()
        self._maj()

    def _maj(self):
        son = self.qualite.valeur() == SON_SEUL
        self.titre_st.setVisible(bool(self.sous_titres) and not son)
        self.choix_st.setVisible(bool(self.sous_titres) and not son)
        self.integrer.setEnabled(not son)
        self.allegement.setEnabled(not son)
        self.b_lancer.setEnabled(not self.audios or bool(self.choix_son.choisis()))
        self.b_lancer.setToolTip("" if self.b_lancer.isEnabled() else "Choisissez au moins une piste audio")
        self.e_dossier.setText(str(self.dossier))

    def lancer(self):
        if self.app.travaux.existe(self.url) and not demander(
                self, "Déjà dans les travaux", "Cette vidéo est déjà en cours ou en attente. L'ajouter encore ?", "Ajouter"):
            return
        if not self.app.accord_outils() or not self._creer_dossier(self.dossier):
            return
        voulus = set(self.choix_son.choisis())
        t = self._commun()
        codes = [] if t["audio_seul"] else self.choix_st.choisis()
        # Dans l'ordre affiché : la première piste audio sera celle jouée d'office
        t |= {"url": self.url, "cle": self.url, "audios": [a for a in self.audios if a.format_id in voulus], "codes": codes,
              "libelles_st": dict(self.sous_titres)}
        noms = dict(self.sous_titres)
        self._travail(self.info.get("title") or self.url,
                      self.qualite.currentText() + (f", sous-titres : {', '.join(noms[c] for c in codes)}" if codes else ""), t)
        self.accueil.fermer_analyse()
        self.app.dire("Ajouté aux travaux", "Voir", self.app.montrer_travaux)


class FormulairePlaylist(Formulaire):
    def __init__(self, accueil, url, info, entrees):
        super().__init__(accueil, url)
        self.info, self.entrees = info, entrees
        self.titre = info.get("title") or info.get("id") or "Playlist"
        self.marque = marque_playlist(info)
        self.racine = self.dossier
        d = self.d
        d.addWidget(texte(self.titre, "titre"))
        self.resume = texte("", "doux")
        d.addWidget(self.resume)
        self.liste = QListWidget()
        self.liste.setFixedHeight(min(320, 24 + 36 * len(entrees)))
        self.liste.itemChanged.connect(lambda _: self._maj())
        d.addWidget(self.liste)
        d.addWidget(en_flot(bouton("Seulement les nouvelles", self._nouvelles), bouton("Toutes", lambda: self._toutes(True)),
                            bouton("Aucune", lambda: self._toutes(False))))
        d.addWidget(en_flot(texte("Télécharger en", "phrase", retour=False),
                            self._liste_qualites((2160, 1440, 1080, 720, 480, 360))))
        self.titre_st = texte("Avec les sous-titres, quand ils existent", "sous")
        self.choix_st = Puces(sorted(NOMS_LANGUES.items(), key=lambda c: (c[0] != LANGUE_UTILISATEUR, c[1])),
                              [LANGUE_UTILISATEUR])
        d.addWidget(self.titre_st)
        d.addWidget(self.choix_st)
        self._avances()
        self._fin()
        self._remplir()

    def _remplir(self):
        """Refait la liste : ce qui est déjà téléchargé dépend du dossier."""
        self.racine = self.dossier
        self.sous_dossier = dossier_playlist(self.racine, self.titre, self.marque)
        deja = lire_deja_telecharges(self.sous_dossier)
        self.notes = {k: "déjà téléchargée" if e["cle"] in deja else "déjà dans les travaux"
                      for k, e in enumerate(self.entrees) if e["cle"] in deja or self.app.travaux.existe(e["cle"])}
        nb = sum(e["cle"] in deja for e in self.entrees)
        self.resume.setText(f"Playlist de {pluriel(len(self.entrees), 'vidéo')}"
                            + (f", dont {pluriel(nb, 'déjà téléchargée', 'déjà téléchargées')}" if nb else ""))
        self.liste.blockSignals(True)
        self.liste.clear()
        for k, e in enumerate(self.entrees):
            suite = self.notes.get(k) or duree_courte(e["duree"])
            element = QListWidgetItem(f"{k + 1}. {e['titre']}" + (f"   ({suite})" if suite else ""))
            element.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            element.setCheckState(Qt.CheckState.Unchecked if k in self.notes else Qt.CheckState.Checked)
            self.liste.addItem(element)
        self.liste.blockSignals(False)
        self._maj()

    def _cochees(self):
        return [k for k in range(self.liste.count()) if self.liste.item(k).checkState() == Qt.CheckState.Checked]

    def _toutes(self, oui, seulement=None):
        self.liste.blockSignals(True)
        for k in range(self.liste.count()):
            self.liste.item(k).setCheckState(Qt.CheckState.Checked if oui and (seulement is None or k in seulement)
                                             else Qt.CheckState.Unchecked)
        self.liste.blockSignals(False)
        self._maj()

    def _nouvelles(self):
        self._toutes(True, set(range(len(self.entrees))) - set(self.notes))

    def _maj(self):
        if self.racine != self.dossier:
            self._remplir()
            return
        son = self.qualite.valeur() == SON_SEUL
        for e in (self.titre_st, self.choix_st):
            e.setVisible(not son)
        self.integrer.setEnabled(not son)
        self.allegement.setEnabled(not son)
        n = len(self._cochees())
        self.b_lancer.setEnabled(bool(n))
        self.b_lancer.setText(f"Télécharger {pluriel(n, 'vidéo')}" if n else "Télécharger")
        self.e_dossier.setText(str(self.sous_dossier))

    def lancer(self):
        if not self.app.accord_outils() or not self._creer_dossier(self.sous_dossier):
            return
        choix = self._cochees()
        langues = [] if self.qualite.valeur() == SON_SEUL else self.choix_st.choisis()
        for k in choix:
            e = self.entrees[k]
            t = self._commun() | {"dossier": self.sous_dossier, "url": e["url"], "cle": e["cle"], "audios": None, "codes": [],
                                  "libelles_st": {}, "langues_st": langues, "marque": self.marque, "a_noter": True}
            self._travail(e["titre"], f"{self.titre}, {self.qualite.currentText()}", t)
        self.accueil.fermer_analyse()
        self.app.dire(f"{pluriel(len(choix), 'vidéo ajoutée', 'vidéos ajoutées')} aux travaux", "Voir",
                      self.app.montrer_travaux)
