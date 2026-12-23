"""La liste « Mes films » : quels fichiers vont ensemble et où en est chaque film (sans interface).

Gardée dans films.json, à côté de l'application. Elle ne contient que des chemins : retirer un film de la liste
n'efface aucun fichier."""

import json
import os
import re
import threading
import uuid
from dataclasses import asdict, dataclass, field, fields
from datetime import date
from pathlib import Path

import journal
from commun import base_video, decouper_srt, dossier_application, langue_courte, normaliser, video_du_srt
from telechargement import (
    LANGUE_UTILISATEUR, NOMS_CODECS, NOMS_LANGUES, code_srt, etiquette_resolution, nom_langue, srt_a_cote, titre_video
)

FICHIER_FILMS = dossier_application() / "films.json"

JAMAIS, RECALE, FOURNI, EN_PHASE = "jamais vérifié", "recalé", "fourni avec la vidéo", "en phase"
RE_ANNEE = re.compile(r"^(.+?)[ .]*[.(\[]((?:19|20)\d{2})[)\]]?$")     # « Film (1999) », « Film.1999 »


@dataclass
class Piste:
    """Une langue de sous-titres d'un film, dans sa version actuelle."""
    code: str                   # « fr », « fr-forced »… ou "" si le nom du fichier ne le dit pas
    chemin: str
    etat: str = JAMAIS
    versions: list = field(default_factory=list)    # tous les SRT de cette langue, du plus récent au plus ancien

    @property
    def nom(self):
        return nom_langue(self.code) if self.code else "Langue inconnue"

    @property
    def fichier(self):
        return Path(self.chemin)


@dataclass
class Film:
    titre: str
    annee: str = ""
    video: str = ""             # "" : SRT seul
    ajout: str = ""             # AAAA-MM-JJ, affiché JJ/MM/AAAA
    id: str = ""
    srts: list = field(default_factory=list)        # SRT ajoutés à la main, même sans le nom de la vidéo
    etats: dict = field(default_factory=dict)       # chemin -> état, quand le nom du fichier ne suffit pas
    langues: dict = field(default_factory=dict)     # chemin -> langue indiquée par l'utilisateur
    actuels: dict = field(default_factory=dict)     # langue -> version choisie
    infos: dict = field(default_factory=dict)       # ce que ffprobe a dit de la vidéo (voir noter_infos)
    pistes: list = field(default_factory=list)      # [Piste], tenues à jour par actualiser()
    resultat: str = ""          # dernier MKV assemblé

    def nom_complet(self):
        return f"{self.titre} ({self.annee})" if self.annee else self.titre

    def piste(self, code):
        return next((p for p in self.pistes if p.code == code), None)

    def principal(self):
        """Le fichier qui dit où est le film."""
        return Path(self.video or (self.pistes[0].chemin if self.pistes else (self.srts or ["?"])[0]))

    def absent(self):
        return not self.principal().exists()

    # --- Quels SRT, dans quel état ---
    def actualiser(self):
        """Relit le dossier du film. À appeler hors de l'interface si le disque peut être lent."""
        trouves, vus = {}, set()
        candidats = [Path(s) for s in self.srts]
        if self.video:
            candidats += srt_a_cote(self.video)
        else:
            for s in list(candidats):       # SRT seul : ses autres versions, dans le même dossier
                base = normaliser(decouper_srt(s)[0])
                try:
                    candidats += [p for p in s.parent.glob("*.srt") if normaliser(decouper_srt(p)[0]) == base]
                except OSError:
                    pass
        for p in candidats:
            try:
                cle = os.path.normcase(p)       # le même fichier, écrit avec d'autres majuscules
                if ".en-cours" not in p.name and cle not in vus:
                    trouves[str(p)] = p.stat().st_mtime
                    vus.add(cle)
            except OSError:
                pass
        par_langue = {}
        for chemin in sorted(trouves, key=trouves.get, reverse=True):
            par_langue.setdefault(self.langue(chemin), []).append(chemin)
        pistes = []
        for code, chemins in par_langue.items():
            actuel = self.actuels.get(code)
            if actuel not in chemins:
                actuel = chemins[0]
            pistes.append(Piste(code, actuel, self.etat(actuel), chemins))
        # Déjà en phase d'abord : c'est le guide pour recaler les autres
        self.pistes = sorted(pistes, key=lambda p: (p.etat == JAMAIS, p.code != "en", p.code))
        return self

    def langue(self, chemin):
        if chemin in self.langues:
            return self.langues[chemin]
        if self.video:
            return code_srt(chemin, self.video) or decouper_srt(chemin)[1]
        return langue_courte(decouper_srt(chemin)[1])

    def etat(self, chemin):
        if chemin in self.etats:
            return self.etats[chemin]
        return RECALE if "recale" in decouper_srt(chemin)[2] else JAMAIS

    def choisir_version(self, chemin, etat=None):
        chemin = str(Path(chemin))      # la fenêtre « Ouvrir » de Qt donne des / même sous Windows
        if chemin not in self.srts:
            self.srts.append(chemin)
        if etat:
            self.etats[chemin] = etat
        self.actuels[self.langue(chemin)] = chemin
        return self.actualiser()

    # --- Vidéo ---
    def noter_infos(self, infos):
        """infos : InfosVideo (telechargement.py)."""
        v = infos.video
        self.infos = {
            "duree": infos.duree, "taille": infos.taille, "codec": v.codec if v else "",
            "resolution": etiquette_resolution(v.largeur, v.hauteur) if v else "", "ips": infos.ips or 0,
            "audios": [[p.langue, p.titre] for p in infos.de_genre("audio")],
            "sous_titres": [[p.langue, p.titre, p.codec] for p in infos.de_genre("subtitle")]}
        if infos.annee and not self.annee:
            self.annee = infos.annee

    def codec(self):
        c = self.infos.get("codec", "")
        return NOMS_CODECS.get(c, c.upper())

    def a_recaler(self):
        """La piste jamais vérifiée à proposer : le français d'abord."""
        return min((p for p in self.pistes if p.etat == JAMAIS), key=lambda p: not p.code.startswith("fr"), default=None)

    def a_faire(self):
        """(texte du bouton, action) : la suite logique pour ce film."""
        if not self.video:
            return "Traduire", "traduire"
        if not self.pistes:
            return "Ouvrir", "ouvrir"
        francais = [p for p in self.pistes if p.code.partition("-")[0] == LANGUE_UTILISATEUR]
        en_phase = [p for p in francais or self.pistes if p.etat != JAMAIS]
        if not en_phase:
            piste = self.a_recaler()
            return (f"Recaler {avec_article(piste.nom)}" if piste.code in NOMS_LANGUES else "Recaler"), "ouvrir"
        if not francais:
            return "Traduire en français", "traduire"
        if not self.resultat or not Path(self.resultat).exists():
            return "Assembler le MKV", "assembler"
        return "Ouvrir", "ouvrir"


def titre_et_annee(nom):
    m = RE_ANNEE.match(nom.strip())
    annee = ""
    if m and int(m[2]) <= date.today().year + 1:        # « Blade.Runner.2049 » garde son 2049
        nom, annee = m[1], m[2]
    if " " not in nom:                                  # « Mon.Film.Preferé »
        nom = re.sub(r"[._]+", " ", nom)
    return nom.strip(" .-_") or "Sans titre", annee


def avec_article(langue):
    """« Français » -> « le français », « Anglais » -> « l'anglais »."""
    langue = langue[:1].lower() + langue[1:]
    return f"l'{langue}" if normaliser(langue)[:1] in "aeiouh" else f"le {langue}"


class Bibliotheque:
    def __init__(self, fichier=None):
        self.fichier = Path(fichier or FICHIER_FILMS)
        self._verrou = threading.RLock()
        self.films = []
        self._charger()

    def _charger(self):
        try:
            contenu = json.loads(self.fichier.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError) as e:
            journal.noter("Lecture de films.json", e)
            try:        # illisible : mis de côté plutôt que remplacé par une liste vide
                self.fichier.replace(self.fichier.with_suffix(".abime.json"))
            except OSError:
                pass
            return
        connus, connus_piste = {f.name for f in fields(Film)}, {f.name for f in fields(Piste)}
        for d in contenu.get("films", []) if isinstance(contenu, dict) else []:
            try:
                film = Film(**{k: v for k, v in d.items() if k in connus})
                film.pistes = [Piste(**{k: v for k, v in p.items() if k in connus_piste}) for p in film.pistes]
                self.films.append(film)
            except (TypeError, AttributeError) as e:
                journal.noter("Un film illisible dans films.json", e)

    def enregistrer(self):
        with self._verrou:
            try:
                provisoire = self.fichier.with_suffix(".tmp")
                provisoire.write_text(json.dumps({"films": [asdict(f) for f in self.films]}, ensure_ascii=False, indent=1),
                                      encoding="utf-8")
                provisoire.replace(self.fichier)
            except OSError as e:
                journal.noter("Enregistrement de films.json", e)

    def trouver(self, id_):
        return next((f for f in self.films if f.id == id_), None)

    def _nouveau(self, **valeurs):
        film = Film(id=uuid.uuid4().hex[:12], ajout=date.today().isoformat(), **valeurs)
        self.films.insert(0, film)
        return film

    def ajouter_video(self, video, srts=(), etat=None):
        """Le film de cette vidéo, créé s'il n'est pas dans la liste. etat : celui des SRT donnés."""
        video = Path(video)
        with self._verrou:
            film = next((f for f in self.films if f.video and _meme(f.video, video)), None)
            if film is None:        # un SRT seul qui attendait cette vidéo ?
                film = next((f for f in self.films if not f.video and f.srts
                             and any(_meme(video_du_srt(s) or "", video) for s in f.srts)), None)
            if film is None:
                titre, annee = titre_et_annee(titre_video(base_video(video.stem)))
                film = self._nouveau(titre=titre, annee=annee)
            film.video = str(video)
            for s in map(str, srts):
                if s not in film.srts:
                    film.srts.append(s)
                if etat:
                    film.etats[s] = etat
            film.actualiser()
            self.enregistrer()
            return film

    def ajouter_srt(self, srt):
        """Le film de ce SRT : celui de la vidéo du même nom, sinon un film sans vidéo."""
        srt = Path(srt)
        with self._verrou:
            video = video_du_srt(srt)
            film = next((f for f in self.films if any(_meme(s, srt) for s in [*f.srts, *(p.chemin for p in f.pistes)])),
                        None)
            if film is None and video is not None:
                film = self.ajouter_video(video)
            if film is None:
                base = normaliser(decouper_srt(srt)[0])
                film = next((f for f in self.films if not f.video and any(
                    normaliser(decouper_srt(s)[0]) == base and Path(s).parent == srt.parent for s in f.srts)), None)
            if film is None:
                titre, annee = titre_et_annee(titre_video(decouper_srt(srt)[0]))
                film = self._nouveau(titre=titre, annee=annee)
            film.choisir_version(srt)
            self.enregistrer()
            return film

    def retirer(self, film):
        with self._verrou:
            if film in self.films:
                self.films.remove(film)
            self.enregistrer()


def _meme(a, b):
    """Même fichier, quelles que soient les majuscules sous Windows."""
    return bool(a) and bool(b) and os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def date_fr(iso):
    """AAAA-MM-JJ -> JJ/MM/AAAA."""
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", iso or "")
    return f"{m[3]}/{m[2]}/{m[1]}" if m else ""
