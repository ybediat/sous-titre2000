"""Traduire un ou plusieurs films : langues, moteur, noms à ne pas traduire et aperçu."""

import copy
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLineEdit, QScrollArea, QSizePolicy, QWidget

import journal
from bibliotheque import EN_PHASE, JAMAIS
from commun import LANGUAGES, a_traduire, normaliser
from recalage import lire_srt, texte_brut
from telechargement import nom_langue
from traduction import (
    COMMANDE_INSTALLATION, DOSSIER_MODELES, HORS_LIGNE_DISPONIBLE, MOTEUR_GOOGLE, MOTEUR_HORS_LIGNE, analyser_noms,
    attribuer_sorties, deviner_genres, exemples_noms, modeles_manquants, semble_allemand
)

from .outils_ui import (
    Liste, SuiviMuet, bouton, bouton_choix, case, colonne, demander, en_flot, en_fond, ligne, pluriel, prevenir, texte,
    vider
)
from .travaux import Travail

MOTEURS = ((MOTEUR_GOOGLE, "Google, en ligne", "Meilleure qualité. Le texte est envoyé à Google. S'il bloque, le moteur hors "
            "ligne prend le relais quand il est déjà installé."),
           (MOTEUR_HORS_LIGNE, "Hors ligne", "Rien ne sort de l'ordinateur. Qualité un peu en dessous, environ 100 Mo par "
            "langue au premier usage."))
NB_APERCU = 5


class Nom:
    def __init__(self, nom, coche=True, genre=None, exemple="", motif=None, touche=False):
        self.nom, self.coche, self.genre = nom, coche, genre
        self.exemple, self.motif, self.touche = exemple, motif, touche


class Traduction(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.films, self.sources = [], {}
        self.cibles, self.moteur = set(), MOTEUR_GOOGLE
        self.noms = []
        self.subs = {}              # chemin -> sous-titres lus
        self.refaire_existantes = False
        self._numero = 0
        d = colonne(self, 0, 0)
        # Titre et boutons hors du défilement : « Lancer » reste sous les yeux, quelle que soit la longueur de la page
        haut = QFrame()
        haut.setObjectName("ligne")
        self.d_haut = self._colonne_centree(haut, (28, 22, 28, 16), 12)
        d.addWidget(haut)
        zone = QScrollArea()
        zone.setWidgetResizable(True)
        zone.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.page = QWidget()
        zone.setWidget(self.page)
        d.addWidget(zone)
        self.d = self._colonne_centree(self.page, (28, 20, 28, 40), 18)

    @staticmethod
    def _colonne_centree(parent, marges, espace):
        dehors = QHBoxLayout(parent)
        dehors.setContentsMargins(*marges)
        dehors.addStretch(1)
        interieur = QWidget()
        interieur.setMaximumWidth(1100)
        interieur.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        dehors.addWidget(interieur, 1000)
        dehors.addStretch(1)
        return colonne(interieur, 0, espace)

    # ------------------------------------------------------------------ Ouverture
    def ouvrir(self, films, sources=None):
        self.films = [f for f in films if f.pistes]
        self.sources = {f.id: (sources or {}).get(f.id) or self._source_conseillee(f).chemin for f in self.films}
        presentes = [{p.code.partition("-")[0] for p in f.pistes} for f in self.films]
        manque = next((c for c in ("fr", "en") if any(c not in p for p in presentes)), None)
        self.cibles = {manque} if manque else set()
        self.refaire_existantes = False
        self.noms = []
        self._construire()
        self._lire_noms()

    @staticmethod
    def _source_conseillee(f):
        """Une piste en phase et complète d'abord, en anglais si possible : c'est la mieux traduite."""
        return min(f.pistes, key=lambda p: ("-" in p.code, p.etat == JAMAIS, p.code != "en", p.code == "fr"))

    def _piste(self, f):
        return next((p for p in f.pistes if p.chemin == self.sources[f.id]), None)

    def _code(self, f):
        p = self._piste(f)
        return (p.code.partition("-")[0] if p else "") or "auto"

    def _lire_noms(self):
        """Propose les noms propres trouvés dans les sous-titres d'origine."""
        self._numero += 1
        numero = self._numero
        sources = [(self.sources[f.id], self._code(f)) for f in self.films]
        illisibles = []

        def travail():
            lus, trouves = {}, {}
            illisibles.clear()
            for chemin, code in sources:
                try:
                    subs = lus[chemin] = lire_srt(chemin)[0]
                except Exception as e:
                    journal.noter(f"Lecture de {chemin}", e)
                    illisibles.append(Path(chemin).name)
                    continue
                if code == "de" or (code == "auto" and semble_allemand(subs)):
                    continue            # en allemand, tous les noms communs ont une majuscule
                analyse = analyser_noms(subs)
                exemples = exemples_noms(subs, analyse)
                genres = deviner_genres(subs, list(analyse)) if code in ("en", "auto") else {}     # he, she
                for nom, motif in analyse.items():
                    if nom not in trouves or (trouves[nom].motif and not motif):
                        trouves[nom] = Nom(nom, motif is None, genres.get(nom), exemples.get(nom, ""), motif)
            return lus, trouves

        def fini(resultat):
            if numero != self._numero:
                return
            self.subs, trouves = resultat
            gardes = {n.nom: n for n in self.noms if n.touche}      # jamais changés derrière l'utilisateur
            self.noms = [*gardes.values(), *(n for n in trouves.values() if n.nom not in gardes)]
            self.noms.sort(key=lambda n: (not n.coche, normaliser(n.nom)))
            self._construire()
            if illisibles:
                self.app.dire(f"Illisible : {', '.join(illisibles)}", erreur=True)
        en_fond(travail, fini)

    # ------------------------------------------------------------------ Page
    def _construire(self):
        vider(self.d)
        d, seul = self.d, self.films[0] if len(self.films) == 1 else None
        self._refaire_haut()
        if seul is None:
            d.addWidget(texte(", ".join(f.titre for f in self.films), "doux"))
        gauche, droite = colonne(espace=10), colonne(espace=8)
        deux = QHBoxLayout()
        deux.setSpacing(44)
        deux.addLayout(gauche, 1)
        deux.addLayout(droite, 1)
        d.addLayout(deux)

        # --- Depuis, vers ---
        if seul is not None:
            gauche.addWidget(texte("À partir de", "sous"))
            liste = Liste([(p.chemin, f"{p.nom} ({p.etat})") for p in seul.pistes], self.sources[seul.id],
                          lambda c: self._changer_source(seul, c))
            gauche.addLayout(ligne(liste, None))
            if self._code(seul) == "auto":
                gauche.addWidget(texte("Sa langue n'est pas indiquée dans le nom du fichier : Google la devinera, le moteur "
                                       "hors ligne a besoin de la connaître.", "doux"))
                gauche.addLayout(ligne(Liste([("", "Langue d'origine…"), *((c, n) for n, c in LANGUAGES.items())], "",
                                             lambda c: c and self._dire_langue(seul, c)), None))
        gauche.addWidget(texte("Vers quelles langues ?", "sous"))
        codes = {self._code(f) for f in self.films}
        gauche.addWidget(en_flot(*(bouton(nom, lambda c=code: self._basculer(c), "puce", cochable=True,
                                          coche=code in self.cibles)
                                   for nom, code in sorted(LANGUAGES.items(), key=lambda x: (x[1] != "fr", x[0]))
                                   if codes != {code})))
        # --- Moteur ---
        gauche.addSpacing(10)
        gauche.addWidget(texte("Avec quel moteur ?", "sous"))
        for cle, nom, detail in MOTEURS:
            gauche.addWidget(bouton_choix(nom, detail, lambda c=cle: self._choisir_moteur(c), self.moteur == cle))
        # --- Aperçu ---
        gauche.addSpacing(10)
        gauche.addWidget(texte("Aperçu", "sous"))
        self.d_apercu = colonne(espace=8)
        gauche.addLayout(self.d_apercu)
        self.b_apercu = bouton("Traduire quelques répliques pour voir", self.apercu)
        self.b_apercu.setEnabled(bool(self.cibles and self.films))
        gauche.addLayout(ligne(self.b_apercu, None))
        gauche.addStretch(1)

        # --- Noms ---
        droite.addWidget(texte("Qui est qui ?", "sous"))
        droite.addWidget(texte("Un nom coché n'est pas traduit. Son genre sert à accorder les phrases : « elle est partie », "
                               "pas « il est parti ».", "doux"))
        self.saisie_nom = QLineEdit()
        self.saisie_nom.setPlaceholderText("Ajouter un nom")
        self.saisie_nom.setAccessibleName("Ajouter un nom")
        self.saisie_nom.returnPressed.connect(self._ajouter_nom)
        droite.addLayout(ligne(self.saisie_nom, bouton("Ajouter", self._ajouter_nom)))
        for n in self.noms:
            droite.addWidget(self._ligne_nom(n))
        if not self.noms:
            droite.addWidget(texte("Aucun nom trouvé pour l'instant.", "doux"))
        droite.addStretch(1)

    def _ligne_nom(self, n):
        w = QWidget()
        d = QHBoxLayout(w)
        d.setContentsMargins(0, 4, 0, 4)
        d.setSpacing(12)

        def cocher(oui):
            n.coche, n.touche = oui, True

        def genrer(g):
            n.genre, n.touche = g, True
        c = case("", n.coche, cocher)
        c.setAccessibleName(f"Ne pas traduire {n.nom}")
        d.addWidget(c)
        milieu = colonne(espace=0)
        milieu.addWidget(texte(n.nom, "gras"))
        if n.motif or n.exemple:
            milieu.addWidget(texte(n.motif or f"« {n.exemple} »", "doux"))
        d.addLayout(milieu, 1)
        genre = Liste([(None, "sans genre"), ("F", "elle"), ("M", "il")], n.genre, genrer)
        genre.setAccessibleName(f"Genre de {n.nom}")
        d.addWidget(genre)
        return w

    def _refaire_haut(self):
        """Titre, « Lancer » et « Annuler », en haut à gauche."""
        vider(self.d_haut)
        seul = self.films[0] if len(self.films) == 1 else None
        self.d_haut.addWidget(texte(f"Traduire {seul.titre}" if seul else f"Traduire {len(self.films)} films à la suite",
                                    "page"))
        existantes, n = self._deja_traduites(), len(self._taches())
        boutons = []
        if existantes:
            boutons.append(case(f"Refaire aussi {pluriel(existantes, 'traduction qui existe', 'traductions qui existent')}"
                                " déjà", self.refaire_existantes, self._refaire_aussi))
        lancer = bouton(f"Lancer {pluriel(n, 'traduction')}" if n else
                        "Déjà traduit dans ces langues" if self.cibles else "Choisissez une langue", self.lancer, "principal")
        lancer.setEnabled(bool(n))
        boutons[:0] = [lancer, bouton("Annuler", self.app.retour)]
        if seul is not None:
            boutons.insert(2, bouton("Recaler ces sous-titres", self.recaler, bulle="Les mettre en phase avec la vidéo"))
        self.d_haut.addWidget(en_flot(*boutons))

    def recaler(self):
        """Passe à l'établi, sur la piste choisie ici."""
        f = self.films[0]
        chemin = self.sources[f.id]
        self.app.ouvrir(f)
        if chemin in self.app.etabli.sessions:
            self.app.etabli.choisir(chemin)

    # ------------------------------------------------------------------ Choix
    def _changer_source(self, f, chemin):
        self.sources[f.id] = chemin
        self._construire()
        self._lire_noms()

    def _dire_langue(self, f, code):
        chemin = self.sources[f.id]
        f.langues[chemin] = code
        f.actualiser()
        self.app.biblio.enregistrer()
        self._construire()
        self._lire_noms()

    def _basculer(self, code):
        self.cibles ^= {code}
        self._construire()

    def _choisir_moteur(self, cle):
        self.moteur = cle
        self._construire()

    def _refaire_aussi(self, oui):
        self.refaire_existantes = oui
        self._refaire_haut()

    def _ajouter_nom(self):
        tous = [s for subs in self.subs.values() for s in subs]
        for saisi in self.saisie_nom.text().split(","):
            nom = normaliser(saisi, casse=False)
            if not nom:
                continue
            deja = next((n for n in self.noms if normaliser(n.nom) == normaliser(nom)), None)
            if deja is None:
                deja = Nom(nom, genre=deviner_genres(tous, [nom]).get(nom), exemple=exemples_noms(tous, [nom]).get(nom, ""))
            else:
                self.noms.remove(deja)
            deja.coche = deja.touche = True
            self.noms.insert(0, deja)
        self._construire()
        self.saisie_nom.setFocus()

    # ------------------------------------------------------------------ Travail
    def _couples(self):
        return [(f, c) for f in self.films for c in sorted(self.cibles, key=lambda c: (c != "fr", c))
                if c != self._code(f)]

    @staticmethod
    def _existe(f, cible):
        return f.piste(cible) is not None

    def _deja_traduites(self):
        return sum(self._existe(f, c) for f, c in self._couples())

    def _taches(self):
        return [(f, c) for f, c in self._couples() if self.refaire_existantes or not self._existe(f, c)]

    def _moteur_pret(self, taches):
        """Hors ligne : bibliothèques, langue d'origine et modèles. Rien ne se télécharge sans accord."""
        if self.moteur != MOTEUR_HORS_LIGNE:
            return True
        if not HORS_LIGNE_DISPONIBLE:
            prevenir(self, "Moteur hors ligne", "Le moteur hors ligne a besoin de deux bibliothèques (environ 140 Mo). "
                     f"Installez-les dans un terminal :\n\n{COMMANDE_INSTALLATION}")
            return False
        inconnus = [f.titre for f, _ in taches if self._code(f) == "auto"]
        if inconnus:
            prevenir(self, "Moteur hors ligne", "Le moteur hors ligne ne devine pas la langue. Indiquez la langue d'origine "
                     f"de : {', '.join(dict.fromkeys(inconnus))}.")
            return False
        manquants = list(dict.fromkeys(m for f, c in taches for m in modeles_manquants(self._code(f), [c])))
        if not manquants:
            return True
        liste = "\n".join(f"• {nom_langue(s)} vers {nom_langue(c).lower()}" for s, c in manquants)
        n = len(manquants)
        return demander(self, "Téléchargement nécessaire",
                        f"Le moteur hors ligne doit d'abord télécharger {pluriel(n, 'modèle')} de traduction (une seule fois, "
                        f"environ 100 Mo {'chacun, ' if n > 1 else ''}depuis le catalogue Argos Translate) :\n\n{liste}\n\n"
                        f"Dossier : {DOSSIER_MODELES}", "Télécharger")

    def _noms_choisis(self):
        noms = [n.nom for n in self.noms if n.coche]
        return noms, {n.nom: n.genre for n in self.noms if n.coche and n.genre}

    def apercu(self):
        couples = self._couples()
        if not couples or not self._moteur_pret(couples[:1]):
            return
        f, cible = couples[0]
        subs = self.subs.get(self.sources[f.id])
        if subs is None:
            return
        noms, genres = self._noms_choisis()
        # Des répliques qui se suivent et où l'on s'appelle par son nom : c'est là que ça se joue
        depart = next((i for i, s in enumerate(subs) if i > 5 and any(n in s.text for n in noms)), min(8, len(subs) - 1))
        extrait = copy.deepcopy(subs)
        extrait.data = [s for s in list(subs)[max(0, depart - 1):] if a_traduire(s.text)][:NB_APERCU]
        code, moteur = self._code(f), self.moteur
        self.b_apercu.setEnabled(False)
        self.b_apercu.setText("Traduction…")
        numero, boite, b = self._numero, self.d_apercu, self.b_apercu

        def fini(paires):
            if numero != self._numero or boite is not self.d_apercu:
                return
            vider(boite)
            boite.addWidget(texte(f"En {nom_langue(cible).lower()}", "doux"))
            for original, traduit in paires:
                boite.addWidget(texte(texte_brut(original), "doux"))
                boite.addWidget(texte(texte_brut(traduit), "gras"))
            b.setText("Traduire quelques répliques pour voir")
            b.setEnabled(True)

        def rate(e):
            if boite is self.d_apercu:
                b.setText("Réessayer l'aperçu")
                b.setEnabled(True)
            self.app.dire(f"Aperçu impossible : {str(e) or type(e).__name__}", erreur=True)
        en_fond(lambda: self.app.moteur.apercu(extrait, code, cible, moteur, noms, genres, SuiviMuet(), self.app.arret),
                fini, rate)

    def lancer(self):
        taches = self._taches()
        if not taches or not self._moteur_pret(taches):
            return
        en_cours = [(f, c) for f, c in taches if self.app.travaux.existe(self._cle(f, c))]
        taches = [x for x in taches if x not in en_cours]
        if not taches:
            self.app.dire("Ces traductions sont déjà dans les travaux.", "Voir", self.app.montrer_travaux)
            return
        sorties = attribuer_sorties([(Path(self.sources[f.id]), c) for f, c in taches])
        existants = [s for s in sorties if s.exists()]
        if existants:
            liste = "\n".join(f"• {s.name}" for s in existants[:6]) + ("\n…" if len(existants) > 6 else "")
            if not demander(self, "Fichiers existants",
                            f"{pluriel(len(existants), 'fichier existe déjà et sera remplacé', 'fichiers existent déjà et seront remplacés')}"
                            f" :\n\n{liste}", "Remplacer"):
                return
        noms, genres = self._noms_choisis()
        for (f, cible), sortie in zip(taches, sorties):
            self._ajouter(f, cible, sortie, noms, genres)
        self.app.dire(f"{pluriel(len(taches), 'traduction ajoutée', 'traductions ajoutées')} aux travaux", "Voir",
                      self.app.montrer_travaux)
        self.app.accueil.choisis.clear()
        self.app.retour()

    def _cle(self, f, cible):
        return f"trad {self.sources[f.id]} {cible}"

    def _ajouter(self, f, cible, sortie, noms, genres):
        app, source, moteur = self.app, self.sources[f.id], self.moteur
        t = {"srt": source, "source": self._code(f), "cible": cible, "sortie": sortie, "moteur": moteur, "noms": noms,
             "genres": genres}

        def fini(compte_rendu):
            travail.fichier = sortie
            app.etabli.oublier(sortie)
            f.langues[str(sortie)] = cible
            # Mêmes heures que l'original : ni plus ni moins vérifiée que lui
            f.choisir_version(sortie, JAMAIS if f.etat(source) == JAMAIS else EN_PHASE)
            app.biblio.enregistrer()
            app.film_change(f)
            return compte_rendu
        travail = Travail("trad", f"{f.titre} en {nom_langue(cible).lower()}",
                          "Google" if moteur == MOTEUR_GOOGLE else "hors ligne",
                          lambda suivi, arret: app.moteur.traduire(t, suivi, arret), fini, self._cle(f, cible))
        app.travaux.ajouter(travail)
