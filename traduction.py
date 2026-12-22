"""Traduction des sous-titres : Google (en ligne) ou modèles OPUS-MT (hors ligne), découpage
en phrases, noms propres protégés. Aucune interface ici : tout est testable à part."""

import difflib
import json
import shutil
import zipfile
import unicodedata
import random
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import requests

from commun import (DELAI_RESEAU, Interrompu, a_traduire, decouper_srt, dossier_application, normaliser,
                    secondes)

# --- Ménager Google (sinon il bloque l'adresse IP pendant un moment) ---
# Moins de requêtes : des lots gros (4 000 caractères ≈ 80 sous-titres ; 4 400 testés sans souci).
# Requêtes espacées : ~1 toutes les 2,5 s, avec un peu de hasard pour ne pas avoir l'air d'un robot.
# (Testé le 22/11/2026 : 8 requêtes de 4 000 caractères en 15 s ont suffi à se faire bloquer.)
# (24/11/2026 : des 403 « Permission denied » en série ont fait croire à un blocage de l'IP ;
#  la vraie cause était une mauvaise adresse dans URL_GOOGLE, voir plus bas.)
# Un épisode de 700 sous-titres ≈ 8 requêtes ≈ 30 s par langue.
TAILLE_LOT_MAX = 4000        # caractères envoyés par requête (Google refuse au-delà de 5000)

SOUS_TITRES_PAR_LOT = 100    # sous-titres max par requête

INTERVALLE_REQUETES = 2.5    # secondes minimum entre deux requêtes (±20 %)

INTERVALLE_MAX = 8.0         # plafond quand on ralentit après un refus

PAUSES_REFUS = (5, 10, 20)   # secondes d'attente après un refus de Google, avant d'abandonner

ESSAIS_MAX = 4               # tentatives par requête en cas de problème réseau

LONGUEUR_LIGNE_MAX = 42      # norme usuelle des sous-titres : 42 caractères par ligne


# Adresse « gtx » gratuite. Ne pas confondre avec translation.googleapis.com/language/translate/v2 :
# c'est l'API Cloud payante, qui répond TOUJOURS 403 « Permission denied » sans clé d'API.
URL_GOOGLE = "https://translate.googleapis.com/translate_a/single"

# Un sous-titre par ligne : cette adresse de Google conserve les sauts de ligne
SEPARATEUR = "\n"

# Balises et notes de musique en début / fin de sous-titre ({\an8}, <i>, <font ...>, ♪) qu'on met
# de côté pendant la traduction (envoyé au modèle hors ligne, le ♪ disparaissait une fois sur trois)
RE_ENROBAGE = re.compile(r"^((?:\s*(?:\{[^}]*\}|</?[A-Za-z][^<>]*>|♪))*\s*)(.*?)"
                         r"((?:\s*(?:</?[A-Za-z][^<>]*>|♪))*\s*)$", re.S)


def separer_balises(texte):
    """« {\\an8}<i>Hello</i> » -> ("{\\an8}<i>", "Hello", "</i>")."""
    m = RE_ENROBAGE.match(texte)
    return m.group(1), m.group(2), m.group(3)


# Balises AU MILIEU d'un sous-titre : « I <i>really</i> mean it », « {\\i1}never{\\i0} »
RE_FRAGMENT = re.compile(r"(?P<o><(?P<b>\w+)[^>]*>)(?P<t>[^<>]*)(?P<f></(?P=b)>)"
                         r"|(?P<o2>\{\\(?P<b2>[ibu])1\})(?P<t2>[^{}]*)(?P<f2>\{\\(?P=b2)0\})", re.I)

RE_BALISE = re.compile(r"</?[A-Za-z][^<>]*>|\{[^}]*\}")   # « 1 < 2 et 3 > 2 » n'en est pas une

RE_BALISE_ENTRE_LIGNES = re.compile(r"</(\w+)>[ \t]*\n[ \t]*<\1(?:\s[^>]*)?>", re.I)


@dataclass
class Fragment:
    """Morceau balisé à l'intérieur d'un sous-titre : la balise est retirée avant la traduction (le
    moteur l'abîme) puis remise autour des mots traduits."""
    ouvre: str
    texte: str
    ferme: str
    ligne: int = None   # rang de la réplique si le morceau la couvre en entier, sinon None


def analyser_balises(texte):
    """(balises de début, texte sans aucune balise, balises de fin, [Fragment]) d'un sous-titre."""
    debut, interieur, fin = separer_balises(texte)
    # « <i>Une ligne</i>\n<i>et la suivante</i> » : une seule paire de balises suffit
    interieur = RE_BALISE_ENTRE_LIGNES.sub("\n", interieur)
    # Balises du bord qui ne vont pas ensemble (« <i>A</i> et <i>B</i> », « <i>A <b>B</b></i> ») : on
    # rend à l'intérieur celles qui s'y ouvrent ou s'y ferment
    while True:
        niveau = mini = 0
        for m in re.finditer(r"<(/?)\w[^>]*>", interieur):
            niveau += -1 if m.group(1) else 1
            mini = min(mini, niveau)
        ouvrante = re.search(r"<\w[^>]*>(?=[^<]*$)", debut) if mini < 0 else None
        fermante = re.match(r"([^<]*)(</\w+>)", fin) if mini >= 0 and niveau > 0 else None
        if ouvrante:
            interieur, debut = ouvrante.group(0) + interieur, debut[:ouvrante.start()] + debut[ouvrante.end():]
        elif fermante:
            interieur, fin = interieur + fermante.group(2), fermante.group(1) + fin[fermante.end():]
        else:
            break
    fragments = []
    for rang, ligne in enumerate(l for l in interieur.split("\n") if l.strip()):
        for m in RE_FRAGMENT.finditer(ligne):
            ouvre, contenu, ferme = m.group("o") or m.group("o2"), m.group("t") or m.group("t2"), m.group("f") or m.group("f2")
            if contenu and contenu.strip():
                entier = not RE_BALISE.sub("", ligne[:m.start()] + ligne[m.end():]).strip(" -–")
                fragments.append(Fragment(ouvre, contenu.strip(), ferme, rang if entier else None))
    return debut, RE_BALISE.sub("", interieur), fin, fragments


def remettre_fragments(texte, fragments, traductions):
    """Remet les balises intérieures dans la traduction. traductions : {texte du fragment: traduit}.
    Un fragment qu'on ne retrouve pas perd sa balise : mieux vaut pas d'italique qu'un mot au hasard."""
    lignes = texte.split("\n")
    nb = len(lignes)
    for f in fragments:
        if f.ligne is not None and f.ligne < nb and nb > 1:     # réplique entière d'un dialogue
            tiret, contenu = re.match(r"^((?:[-–]\s*)?)(.*)$", lignes[f.ligne]).groups()
            lignes[f.ligne] = f"{tiret}{f.ouvre}{contenu}{f.ferme}"
            continue
        entier = "\n".join(lignes)
        for mots in (traductions.get(f.texte), f.texte):
            mots = (mots or "").strip(" .!?…,;:\"«»").split()
            if not mots:
                continue
            m = re.search(r"(?<![\w<{/\\])" + r"\s+".join(map(re.escape, mots)) + r"(?![\w>}])", entier, re.I)
            if m:
                entier = entier[:m.start()] + f.ouvre + m.group(0) + f.ferme + entier[m.end():]
                break
        lignes = entier.split("\n")
    return "\n".join(lignes)


def reformater(traduit, original):
    """Remet la traduction (reçue sur une ligne) en forme de sous-titre.

    - dialogue « - ... / - ... » : une réplique par ligne, comme l'original ;
    - sinon : une ligne si elle tient en 42 caractères, deux lignes équilibrées au-delà.
    """
    texte = " ".join(traduit.split())
    texte = re.sub(r"\.{4,}", "...", texte)  # Google produit parfois « Elisabeth.... »
    lignes_orig = [l.strip() for l in original.split("\n") if l.strip()]
    if len(lignes_orig) >= 2 and all(l.startswith(("-", "–")) for l in lignes_orig):
        repliques = re.split(r"\s+(?=[-–]\s*\S)", texte)
        if len(repliques) == len(lignes_orig):
            return "\n".join(repliques)
    if len(texte) <= LONGUEUR_LIGNE_MAX:
        return texte
    coupe = meilleure_coupe(texte, len(texte) / 2, LONGUEUR_LIGNE_MAX)
    if coupe is None:
        return texte
    return texte[:coupe].rstrip() + "\n" + texte[coupe:].lstrip()


# Petits mots qu'on ne laisse jamais pendre en fin de ligne (« en / train de », « the / car »)
MOTS_ACCROCHES = {
    # français
    "le", "la", "les", "l'", "un", "une", "des", "du", "de", "d'", "à", "au", "aux", "en", "et",
    "ou", "que", "qu'", "qui", "ne", "n'", "je", "j'", "tu", "il", "elle", "on", "nous", "vous",
    "ils", "elles", "ce", "c'", "se", "s'", "me", "m'", "te", "t'", "mon", "ma", "mes", "ton",
    "ta", "tes", "son", "sa", "ses", "par", "pour", "sur", "dans", "avec", "sans", "très", "plus",
    # anglais
    "the", "a", "an", "of", "to", "and", "or", "in", "on", "at", "for", "with", "my", "your", "i",
    # néerlandais, espagnol, italien, allemand, portugais
    "de", "het", "een", "van", "en", "el", "los", "las", "lo", "y", "del", "il", "lo", "gli", "di",
    "da", "che", "e", "der", "die", "das", "ein", "eine", "und", "zu", "o", "os", "as", "do", "da",
}

PONCTUATION_FIN = (",", ".", ";", ":", "!", "?", "…", ")")


def meilleure_coupe(texte, cible, longueur_max=None):
    """Position (sur un espace) où couper `texte` au plus près de `cible`, en préférant :
    juste après une ponctuation, jamais après un petit mot (« en | train de »)."""
    meilleur, score_min = None, None
    for i, c in enumerate(texte):
        if c != " " or i == 0 or i == len(texte) - 1:
            continue
        gauche, droite = texte[:i].rstrip(), texte[i:].lstrip()
        if not gauche or not droite:
            continue
        score = abs(i - cible) / max(1, len(texte))
        if gauche.endswith(PONCTUATION_FIN):
            score -= 0.15
        dernier_mot = gauche.split(" ")[-1].lower()
        if dernier_mot in MOTS_ACCROCHES or len(dernier_mot) <= 1:
            score += 0.2
        if longueur_max and max(len(gauche), len(droite)) > longueur_max:
            score += 0.5
        if score_min is None or score < score_min:
            meilleur, score_min = i, score
    return meilleur


def decouper_en_lots(textes, max_car=TAILLE_LOT_MAX, max_nb=SOUS_TITRES_PAR_LOT):
    """Regroupe les indices des textes en lots bornés en caractères et en nombre."""
    lot, taille = [], 0
    for i, t in enumerate(textes):
        cout = len(t) + len(SEPARATEUR)
        if lot and (taille + cout > max_car or len(lot) >= max_nb):
            yield lot
            lot, taille = [], 0
        lot.append(i)
        taille += cout
    if lot:
        yield lot


def chemin_sortie(chemin, code_cible):
    """Traduction d'un SRT : la langue change, le reste du nom est gardé. « X.en.srt » → « X.fr.srt »,
    « X.en.recale.srt » → « X.fr.recale.srt », « film.srt » ou « film_EN.srt » → « film.fr.srt ».
    Le même nom à chaque fois (une nouvelle traduction remplace l'ancienne, après confirmation),
    mais jamais le fichier source."""
    chemin = Path(chemin)
    base, _, etiquettes = decouper_srt(chemin)
    sortie = chemin.with_name(".".join(m for m in (base, code_cible.lower(), *etiquettes) if m) + ".srt")
    if sortie == chemin:
        sortie = chemin.with_name(".".join(m for m in (base, code_cible.lower(), *etiquettes, "trad") if m) + ".srt")
    return sortie


def attribuer_sorties(couples):
    """Un fichier de sortie par traduction [(chemin source, code cible)], tous différents et jamais une
    des sources : « X.srt » et « X.en.srt » donnaient tous deux « X.fr.srt », le second écrasait le
    premier. Le suivant prend l'étiquette « trad » : « X.fr.trad.srt », « X.fr.trad.2.srt »…"""
    pris = {normaliser(chemin) for chemin, _ in couples}
    sorties = []
    for chemin, code in couples:
        sortie = chemin_sortie(chemin, code)
        if normaliser(sortie) in pris:
            base, langue, etiquettes = decouper_srt(sortie)
            debut = ".".join(m for m in (base, langue, *(e for e in etiquettes if e != "trad"), "trad") if m)
            n = 1
            while normaliser(sortie) in pris:
                sortie = sortie.with_name(f"{debut}{'' if n == 1 else f'.{n}'}.srt")
                n += 1
        pris.add(normaliser(sortie))
        sorties.append(sortie)
    return sorties


class TropDeRequetes(Exception):
    """Google refuse temporairement nos requêtes (429, 403, 503, ou page « captcha »)."""


# Erreurs qui touchent tout le lot, pas une ligne : inutile de reprendre ligne par ligne
# (sans ça, une coupure internet relance ~100 lignes × 4 essais : des dizaines de minutes).
# HTTPError aussi : une erreur 500 / 502 qui persiste après les essais vient de Google, pas d'une ligne.
ERREURS_DU_LOT = (Interrompu, TropDeRequetes, requests.ConnectionError, requests.Timeout,
                  requests.HTTPError)


def traduire_google(texte, source, cible):
    """Un appel à Google Traduction (adresse « gtx », celle des extensions de navigateur)."""
    r = requests.post(URL_GOOGLE, params={"client": "gtx", "sl": source, "tl": cible, "dt": "t"},
                      data={"q": texte}, timeout=DELAI_RESEAU)
    # Google ne bloque pas toujours par un 429 : 403 / 503, ou une page HTML de vérification
    if r.status_code in (403, 429, 503):
        raise TropDeRequetes()
    r.raise_for_status()
    try:
        donnees = r.json()
    except ValueError:
        raise TropDeRequetes() from None
    # La réponse découpe le texte en segments : [[["traduction", "original", …], …], …]
    return "".join(seg[0] for seg in donnees[0] if seg and seg[0])


# =====================================================================
# Moteur hors ligne : modèles OPUS-MT (Université d'Helsinki) du catalogue Argos Translate,
# utilisés SANS le paquet Argos (qui tire PyTorch & co, > 1 Go) : ctranslate2 + sentencepiece
# suffisent (~140 Mo), plus ~80 Mo par paire de langues, téléchargée à la première utilisation.
# Essais du 22/11/2026 sur un épisode de 737 sous-titres : traduire phrase par phrase, tiret de
# dialogue retiré, length_penalty 1.0 -> 5 sous-titres tronqués (Argos tel quel : 23), 12 s.
# =====================================================================
try:
    import ctranslate2
    import sentencepiece as spm
    HORS_LIGNE_DISPONIBLE = True
except ImportError:
    HORS_LIGNE_DISPONIBLE = False


URL_CATALOGUE = "https://raw.githubusercontent.com/argosopentech/argospm-index/main/index.json"


DOSSIER_MODELES = dossier_application() / "modeles"

COMMANDE_INSTALLATION = "python -m pip install ctranslate2 sentencepiece"


MOTEUR_GOOGLE = "Google (en ligne)"

MOTEUR_HORS_LIGNE = "Hors ligne (OPUS-MT)"

MOTEURS = [MOTEUR_GOOGLE, MOTEUR_HORS_LIGNE]


class ModeleIndisponible(Exception):
    """Pas de modèle pour cette paire de langues, ou bibliothèques absentes."""


class ModeleLocal:
    """Un modèle de traduction chargé en mémoire (une paire de langues)."""

    def __init__(self, dossier):
        self.traducteur = ctranslate2.Translator(str(dossier / "model"), device="cpu", compute_type="auto")
        self.sp = spm.SentencePieceProcessor(model_file=str(dossier / "sentencepiece.model"))
        meta = dossier / "metadata.json"
        self.prefixe = json.loads(meta.read_text("utf-8")).get("target_prefix", "") if meta.exists() else ""

    def traduire(self, phrases):
        if not phrases:
            return []
        jetons = [self.sp.encode(p, out_type=str) for p in phrases]
        prefixes = [[self.prefixe]] * len(jetons) if self.prefixe else None
        # length_penalty 1.0 (Argos met 0.2, ce qui favorise les traductions trop courtes)
        resultats = self.traducteur.translate_batch(jetons, target_prefix=prefixes, beam_size=4,
                                                    length_penalty=1.0, replace_unknowns=True,
                                                    max_batch_size=32)
        sorties = []
        for r in resultats:
            texte = self.sp.decode_pieces(r.hypotheses[0]).replace("▁", " ")
            if self.prefixe and texte.startswith(self.prefixe):
                texte = texte[len(self.prefixe):]
            sorties.append(" ".join(texte.split()))
        return sorties


_modeles_charges = {}

_verrou_modeles = threading.Lock()


def dossier_modele(source, cible):
    return DOSSIER_MODELES / f"{source}_{cible}"


def modele_installe(source, cible):
    d = dossier_modele(source, cible)
    return (d / "model" / "model.bin").exists() and (d / "sentencepiece.model").exists()


def telecharger_modele(source, cible, signaler, arret):
    """Télécharge le modèle depuis le catalogue Argos et n'en garde que l'utile
    (model/, sentencepiece.model, metadata.json) dans modeles/<source>_<cible>/."""
    signaler(f"Recherche du modèle {source}→{cible}…")
    reponse = requests.get(URL_CATALOGUE, timeout=DELAI_RESEAU)
    reponse.raise_for_status()  # sinon une page d'erreur donnait une obscure erreur JSON
    catalogue = reponse.json()
    entree = next((p for p in catalogue if p.get("from_code") == source and p.get("to_code") == cible), None)
    if not entree or not entree.get("links"):
        raise ModeleIndisponible(f"aucun modèle {source}→{cible} dans le catalogue")
    DOSSIER_MODELES.mkdir(exist_ok=True)
    archive = DOSSIER_MODELES / f"{source}_{cible}.telechargement"
    extraction = DOSSIER_MODELES / f"{source}_{cible}.extraction"
    try:
        with requests.get(entree["links"][0], stream=True, timeout=DELAI_RESEAU) as r:
            r.raise_for_status()
            total, recu = int(r.headers.get("content-length") or 0), 0
            with open(archive, "wb") as f:
                for bloc in r.iter_content(1 << 20):
                    if arret.is_set():
                        raise Interrompu
                    f.write(bloc)
                    recu += len(bloc)
                    avance = f"{recu * 100 // total} %" if total else f"{recu >> 20} Mo"
                    signaler(f"Téléchargement du modèle {source}→{cible} (une seule fois) : {avance}")
        signaler("Installation du modèle…")
        shutil.rmtree(extraction, ignore_errors=True)
        with zipfile.ZipFile(archive) as z:
            for nom in z.namelist():
                rel = Path(*Path(nom).parts[1:]) if len(Path(nom).parts) > 1 else None  # sans le dossier racine
                if rel is None or nom.endswith("/") or ".." in rel.parts:
                    continue
                if rel.parts[0] == "model" or str(rel) in ("sentencepiece.model", "metadata.json"):
                    dest = extraction / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(z.read(nom))
        if not (extraction / "sentencepiece.model").exists() or not (extraction / "model" / "model.bin").exists():
            raise ModeleIndisponible(f"format du modèle {source}→{cible} non pris en charge")
        shutil.rmtree(dossier_modele(source, cible), ignore_errors=True)
        extraction.rename(dossier_modele(source, cible))
    finally:
        archive.unlink(missing_ok=True)
        shutil.rmtree(extraction, ignore_errors=True)


def obtenir_modele(source, cible, signaler, arret, telechargement_permis=True):
    """Modèle chargé (téléchargé au besoin), gardé en mémoire pour les tâches suivantes."""
    with _verrou_modeles:
        if (source, cible) not in _modeles_charges:
            if not modele_installe(source, cible):
                if not telechargement_permis:
                    raise ModeleIndisponible(f"modèle {source}→{cible} non installé")
                telecharger_modele(source, cible, signaler, arret)
            signaler(f"Chargement du modèle {source}→{cible}…")
            _modeles_charges[(source, cible)] = ModeleLocal(dossier_modele(source, cible))
            signaler("")
        return _modeles_charges[(source, cible)]


def etapes_modeles(source, cible):
    """Les modèles passent tous par l'anglais : fr→nl = fr→en puis en→nl."""
    return [(source, cible)] if "en" in (source, cible) else [(source, "en"), ("en", cible)]


def modeles_manquants(source, cibles):
    """[(source, cible)] des modèles à télécharger pour traduire source vers chacune des cibles,
    sans doublon : à montrer à l'utilisateur AVANT de lancer (rien ne se télécharge sans son accord)."""
    manquants = []
    for cible in cibles:
        for etape in etapes_modeles(source, cible):
            if etape not in manquants and not modele_installe(*etape):
                manquants.append(etape)
    return manquants


def chaine_modeles(source, cible, signaler, arret, telechargement_permis=True):
    """[(source, cible, modèle)] — voir etapes_modeles. Sans telechargement_permis, un modèle
    absent donne ModeleIndisponible au lieu d'être téléchargé."""
    if not HORS_LIGNE_DISPONIBLE:
        raise ModeleIndisponible(f"bibliothèques absentes ({COMMANDE_INSTALLATION})")
    if source == "auto":
        raise ModeleIndisponible("le moteur hors ligne ne devine pas la langue : choisissez la langue d'origine")
    return [(s, c, obtenir_modele(s, c, signaler, arret, telechargement_permis))
            for s, c in etapes_modeles(source, cible)]


# Découpage pour le moteur hors ligne : une phrase / une réplique à la fois, tiret de dialogue
# mis de côté (traduit d'un bloc, le modèle saute des répliques entières)
RE_REPLIQUE = re.compile(r"\s+(?=[-–]\s*\S)")

RE_FIN_PHRASE = re.compile(r"(?<=[.!?…])\s+(?=[A-ZÀ-Ý\"'«¿¡])")


def segmenter(ligne):
    """« - No cars. - Everything's rented. » -> [("- ", "No cars."), ("- ", "Everything's rented.")]"""
    segments = []
    for replique in RE_REPLIQUE.split(ligne):
        m = re.match(r"^([-–])\s*(.*)$", replique)
        tiret, replique = (m.group(1) + " ", m.group(2)) if m else ("", replique)
        for k, phrase in enumerate(p for p in RE_FIN_PHRASE.split(replique) if p.strip()):
            segments.append((tiret if k == 0 else "", phrase))
    return segments or [("", ligne)]


# Répliques d'un mot que le modèle rend mal (« No. » -> « C'est pas vrai. ») : on les traduit nous-mêmes
REPLIQUES_COURTES = {
    "no": {"fr": "Non", "nl": "Nee", "es": "No", "it": "No", "de": "Nein", "pt": "Não"},
    "yes": {"fr": "Oui", "nl": "Ja", "es": "Sí", "it": "Sì", "de": "Ja", "pt": "Sim"},
    "yeah": {"fr": "Ouais", "nl": "Ja", "es": "Sí", "it": "Sì", "de": "Ja", "pt": "Sim"},
    "thanks": {"fr": "Merci", "nl": "Bedankt", "es": "Gracias", "it": "Grazie", "de": "Danke", "pt": "Obrigado"},
    "thank you": {"fr": "Merci", "nl": "Dank je", "es": "Gracias", "it": "Grazie", "de": "Danke", "pt": "Obrigado"},
    "okay": {"fr": "D'accord", "nl": "Oké", "es": "Vale", "it": "Va bene", "de": "Okay", "pt": "Está bem"},
    "ok": {"fr": "D'accord", "nl": "Oké", "es": "Vale", "it": "Va bene", "de": "Okay", "pt": "Está bem"},
    "hi": {"fr": "Salut", "nl": "Hoi", "es": "Hola", "it": "Ciao", "de": "Hallo", "pt": "Olá"},
    # « Hey » devenait « Bonjour » à chaque fois
    "hey": {"fr": "Hé", "nl": "Hé", "es": "Oye", "it": "Ehi", "de": "Hey", "pt": "Ei"},
    "oh": {"fr": "Oh", "nl": "Oh", "es": "Oh", "it": "Oh", "de": "Oh", "pt": "Oh"},
}


def replique_courte(phrase, cible):
    m = re.fullmatch(r"\s*([A-Za-z]+(?: you)?)\s*([.!?…]*)\s*", phrase)
    mots = REPLIQUES_COURTES.get(m.group(1).lower()) if m else None
    if not mots or cible not in mots:
        return None
    ponct = m.group(2) or "."
    if cible == "fr" and ponct[0] in "!?":
        ponct = " " + ponct  # typographie française
    return mots[cible] + ponct


RE_INTERJECTION = re.compile(r"\s*([A-Za-z]+(?: you)?)\s*,\s*(.+)", re.S)


def _minuscule(texte):
    return texte[:1].lower() + texte[1:]


def preparer_segment(phrase, source, cible, noms=()):
    """Ce qu'on traduit nous-mêmes avant le modèle hors ligne. Renvoie (debut, reste) :
    `debut` déjà traduit, `reste` à envoyer au modèle (None : rien à envoyer).

    - un nom tout seul AVEC ponctuation (« Frank. », « Siya ! ») reste tel quel : le modèle
      en faisait « C'est Frank. ». Le nom nu (« Eleven ») passe, lui, au modèle : c'est ainsi
      que traduire_noms apprend « Eleven » -> « Onze » pour pouvoir le défaire ensuite ;
    - une interjection en tête (« No, », « Hey, », « Okay, ») est traduite ici et retirée :
      le modèle inventait la suite (« No, Frank. » -> « Non, Frank. C'est pas vrai. »)."""
    debut = ""
    while True:
        m = re.fullmatch(r"\s*(\S.*?)\s*([.!?…,]*)\s*", phrase, re.S)
        if m and m.group(1) in noms and (m.group(2) or debut):
            nom = phrase.strip()
            if cible == "fr":
                nom = re.sub(r"\s*([!?]+)$", r" \1", nom)  # typographie française : « Frank ! »
            return debut + nom, None
        if source != "en":  # nos traductions toutes faites partent de l'anglais
            return debut, phrase
        court = replique_courte(phrase, cible)
        if court:
            return debut + (_minuscule(court) if debut else court), None
        m = RE_INTERJECTION.fullmatch(phrase)
        mots = REPLIQUES_COURTES.get(m.group(1).lower()) if m else None
        if not mots or cible not in mots:
            return debut, phrase
        debut += (_minuscule(mots[cible]) if debut else mots[cible]) + ", "
        phrase = m.group(2)


RE_MOTS = re.compile(r"[\w'’-]+")


def assembler_segment(debut, traduit, reste):
    """Recolle notre début et la traduction du modèle, et corrige ses petits travers :
    - « Non, » + « Je ne veux pas » -> « Non, je ne veux pas » ; la majuscule ne reste que si
      le premier mot est repris tel quel de l'anglais (un nom : « D'accord, Kirsten, … ») ;
    - point final ajouté par le modèle à un vers sans ponctuation (« si profond. ♪ ») : retiré."""
    fin = reste.rstrip()[-1:]
    if fin not in (".", "!", "?", "…") and re.search(r"[^.]\.$", traduit):
        traduit = traduit[:-1] + ("," if fin == "," else "")  # « partout, » pas « partout. »
    if not debut:
        return traduit
    premier = RE_MOTS.match(traduit)
    if not premier or premier.group(0) not in RE_MOTS.findall(reste):
        traduit = _minuscule(traduit)
    return debut + traduit


def fonction_hors_ligne(modeles, noms=()):
    """Fonction « texte (un sous-titre par ligne) -> traduction », même contrat que Google.
    `noms` : noms propres (un nom tout seul n'est pas envoyé au modèle)."""
    noms = set(noms)
    source_initiale, cible_finale = modeles[0][0], modeles[-1][1]

    def traduire(texte):
        segments = [segmenter(l) for l in texte.split("\n")]
        prepares = [preparer_segment(p, source_initiale, cible_finale, noms)
                    for segs in segments for _, p in segs]
        a_envoyer = [k for k, (_, reste) in enumerate(prepares) if reste is not None]
        plat = [prepares[k][1] for k in a_envoyer]
        for source, cible, modele in modeles:
            sorties = [replique_courte(p, cible) if source == "en" else None for p in plat]
            a_faire = [k for k, s in enumerate(sorties) if s is None]
            for k, t in zip(a_faire, modele.traduire([plat[k] for k in a_faire])):
                sorties[k] = t
            plat = sorties
        finals = [debut for debut, _ in prepares]
        for k, traduit in zip(a_envoyer, plat):
            debut, reste = prepares[k]
            finals[k] = assembler_segment(debut, traduit, reste)
        lignes, k = [], 0
        for segs in segments:
            lignes.append(" ".join(tiret + finals[k + j] for j, (tiret, _) in enumerate(segs)))
            k += len(segs)
        return "\n".join(lignes)
    return traduire


class Cadence:
    """Espacement minimal entre deux requêtes.

    UNE seule instance pour toute une série de traductions : enchaîner 3 langues ou
    10 fichiers ne fait pas aller plus vite. Après un refus de Google, l'espacement
    double (jusqu'à INTERVALLE_MAX) et le reste jusqu'à la fin de la série.
    """

    def __init__(self, intervalle=None):
        self.intervalle = INTERVALLE_REQUETES if intervalle is None else intervalle
        self._dernier = 0.0

    def attendre(self, dormir):
        cible = self.intervalle * random.uniform(0.8, 1.2)
        ecart = time.monotonic() - self._dernier
        if ecart < cible:
            dormir(cible - ecart)

    def noter_appel(self):
        self._dernier = time.monotonic()

    def ralentir(self):
        self.intervalle = min(INTERVALLE_MAX, max(self.intervalle, 0.5) * 2)


class Traducteur:
    """Traduit des textes par lots, pour UN couple de langues.

    - cache propre à l'instance (donc jamais mélangé entre deux langues cibles) ;
    - espacement des requêtes géré par une Cadence partagée ;
    - reprises avec attente croissante, annoncées via `signaler` (compte à rebours) ;
    - refus de Google : pauses de 5, 10 puis 20 s (PAUSES_REFUS), puis on abandonne
      (insister aggrave le blocage) ;
    - si le découpage revient abîmé, repli ligne par ligne ;
    - une ligne qui échoue malgré tout garde son texte d'origine (comptée dans `erreurs`).
    """

    def __init__(self, source, cible, arret, fonction=None, signaler=None, cadence=None):
        self.arret = arret
        self._brut = fonction or (lambda texte: traduire_google(texte, source, cible))
        self.signaler = signaler or (lambda texte: None)
        self.cadence = cadence or Cadence()
        self.cache = {}
        self.erreurs = 0

    def _dormir(self, duree):
        # Attente interruptible : « Arrêter » répond tout de suite
        if self.arret.wait(duree):
            raise Interrompu

    def _patienter(self, duree, motif):
        """Attente avec compte à rebours affiché, seconde par seconde."""
        fin = time.monotonic() + duree
        while (restant := fin - time.monotonic()) > 0:
            self.signaler(f"{motif} dans {int(restant) + 1} s")
            self._dormir(min(1.0, restant))
        self.signaler("")

    def _appel(self, texte, essais=ESSAIS_MAX):
        """`essais` borne les erreurs qui ne viennent pas du réseau (réponse vide, réponse
        illisible…) ; les vrais soucis réseau ont toujours droit à ESSAIS_MAX tentatives."""
        reseau = refus = 0
        while True:
            if self.arret.is_set():
                raise Interrompu
            self.cadence.attendre(self._dormir)
            try:
                try:
                    resultat = self._brut(texte)
                finally:
                    self.cadence.noter_appel()  # avant la pause éventuelle, pas après
                if not resultat:
                    raise ValueError("réponse vide")
                return resultat
            except TropDeRequetes:
                if refus == len(PAUSES_REFUS):
                    raise
                self.cadence.ralentir()  # on lève le pied pour tout le reste de la série
                attente = PAUSES_REFUS[refus] * random.uniform(1.0, 1.1)
                refus += 1
                self._patienter(attente, f"Google limite les requêtes — nouvel essai {refus}/{len(PAUSES_REFUS)}")
            except Exception as e:
                # Simple souci réseau : 1 s, 2 s, 4 s
                reseau += 1
                if reseau >= (ESSAIS_MAX if isinstance(e, requests.RequestException) else essais):
                    raise
                attente = 2 ** (reseau - 1) * random.uniform(0.9, 1.1)
                self._patienter(attente, f"Problème réseau ({type(e).__name__}) — essai {reseau + 1}/{ESSAIS_MAX}")

    def essayer_lot(self, textes):
        """Un seul appel pour tout le lot, SANS repli ligne par ligne (pour des extras comme la
        liste des noms : pas question d'y dépenser une requête par nom). None si ça rate."""
        try:
            brut = self._appel(SEPARATEUR.join(textes))
        except ERREURS_DU_LOT:
            raise
        except Exception:
            return None
        morceaux = [m.strip() for m in brut.strip().split(SEPARATEUR)]
        return morceaux if len(morceaux) == len(textes) else None

    def traduire_un(self, texte, essais=ESSAIS_MAX):
        if texte not in self.cache:
            self.cache[texte] = self._appel(texte, essais).strip()
        return self.cache[texte]

    def traduire_lot(self, textes):
        """Renvoie la liste traduite, dans le même ordre et de la même longueur."""
        a_faire = [t for t in dict.fromkeys(textes) if t not in self.cache]  # sans doublons
        if len(a_faire) == 1:
            self._traduire_ou_garder(a_faire[0])
        elif a_faire:
            morceaux = None
            try:
                brut = self._appel(SEPARATEUR.join(a_faire))
                morceaux = [m.strip() for m in brut.strip().split(SEPARATEUR)]
            except ERREURS_DU_LOT:
                raise
            except Exception:
                pass
            if morceaux and len(morceaux) == len(a_faire) and all(morceaux):
                self.cache.update(zip(a_faire, morceaux))
            else:
                # Repli ligne par ligne : UN essai par ligne (hors souci réseau), sinon ~100 lignes
                # × 4 essais × attentes = des dizaines de minutes et autant de requêtes à Google
                for t in a_faire:
                    self._traduire_ou_garder(t, essais=1)
        return [self.cache.get(t, t) for t in textes]

    def _traduire_ou_garder(self, texte, essais=ESSAIS_MAX):
        try:
            self.traduire_un(texte, essais)
        except ERREURS_DU_LOT:
            raise
        except Exception:
            self.erreurs += 1  # pas mis en cache : le texte d'origine sera conservé


# --- Bégaiements : « C-can he » donnait « C-il ne… » ; on envoie « Can he » ---
RE_BEGAIEMENT = re.compile(r"\b([^\W\d_])-(\1)", re.I)


def enlever_begaiements(texte):
    """« C-can » -> « Can », « W-W-What » -> « What », « I-I'm » -> « I'm »."""
    while True:
        nouveau = RE_BEGAIEMENT.sub(lambda m: m.group(1), texte)
        if nouveau == texte:
            return texte
        texte = nouveau


# --- Phrases à cheval sur plusieurs sous-titres ---
ECART_MAX_SUITE = 1.5    # secondes max entre deux sous-titres pour les considérer comme une seule phrase

SOUS_TITRES_PAR_PHRASE = 3


def est_dialogue(texte):
    lignes = [l.strip() for l in texte.split("\n") if l.strip()]
    return any(l.startswith(("-", "–")) for l in lignes)


def continue_sur(texte_a, texte_b):
    """Vrai si le sous-titre A se termine en milieu de phrase et que B en est la suite.
    Ex. « fasten your seat belt » + « and also make sure… » ; « it's just... » + « it's just grown-up stuff. »"""
    a, b = texte_a.rstrip(), texte_b.lstrip().lstrip(".… ")
    if not a or not b:
        return False
    if a.endswith((".", "!", "?", "♪", '"', "»", ")", "]", ":")) and not a.endswith(("...", "…")):
        return False
    return b[0].islower()


@dataclass
class Unite:
    """Un ou plusieurs sous-titres consécutifs traduits d'un seul bloc."""
    indices: list
    debut: str          # balises d'ouverture (communes)
    fin: str            # balises de fermeture
    originaux: list     # texte de chaque sous-titre, balises retirées
    fragments: list     # pour chaque sous-titre, ses morceaux balisés à l'intérieur


def preparer_unites(subs):
    unites = []
    for i, sub in enumerate(subs):
        debut, interieur, fin, fragments = analyser_balises(sub.text)
        if not a_traduire(interieur):
            continue
        prec = unites[-1] if unites else None
        if (prec and prec.indices[-1] == i - 1
                and len(prec.indices) < SOUS_TITRES_PAR_PHRASE
                and (prec.debut, prec.fin) == (debut, fin)
                and not est_dialogue(interieur) and not est_dialogue(prec.originaux[-1])
                and secondes(sub.start) - secondes(subs[i - 1].end) <= ECART_MAX_SUITE
                and continue_sur(prec.originaux[-1], interieur)):
            prec.indices.append(i)
            prec.originaux.append(interieur)
            prec.fragments.append(fragments)
        else:
            unites.append(Unite([i], debut, fin, [interieur], [fragments]))
    return unites


def repartir(traduit, originaux):
    """Redécoupe la traduction d'une phrase en autant de morceaux que de sous-titres,
    proportionnellement à la longueur des originaux, en coupant à un endroit naturel."""
    texte = " ".join(traduit.split())
    if len(originaux) == 1:
        return [texte]
    longueurs = [max(1, len(o)) for o in originaux]
    morceaux, reste = [], texte
    for k in range(len(longueurs) - 1):
        cible = len(reste) * longueurs[k] / sum(longueurs[k:])
        coupe = meilleure_coupe(reste, cible)
        if coupe is None:  # plus assez de mots : on garde le reste ensemble
            break
        morceaux.append(reste[:coupe].strip())
        reste = reste[coupe:].strip()
    morceaux.append(reste)
    morceaux += ["…"] * (len(originaux) - len(morceaux))  # cas extrême, ne devrait pas arriver
    return morceaux


# --- Noms propres ---
NE_PAS_PROTEGER = {
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
    "january", "february", "march", "april", "may", "june", "july", "august", "september",
    "october", "november", "december", "god", "mr", "mrs", "ms", "dr", "miss", "sir", "madam",
    "mom", "mommy", "dad", "daddy", "mum", "grandma", "grandpa", "christmas", "easter",
    "english", "french", "spanish", "german", "italian", "dutch", "american", "americans",
    "internet", "okay", "ok", "hey", "oh", "yeah", "yes", "no", "please", "thanks", "hello",
}

RE_MOT = re.compile(r"[^\W\d_][\w'’-]*")


NE_PAS_PROTEGER |= {"episode", "season", "chapter", "part"}  # génériques (« Season 01 Episode 05 »)

DETERMINANTS = {"the", "a", "an", "my", "your", "our", "his", "her", "their", "dear"}

ABREVIATIONS = {"st", "dr", "mr", "mrs", "ms", "mt", "ft"}  # « St. Deborah » : le point ne coupe pas le groupe

TITRES = {"dr", "mr", "mrs", "ms", "miss", "agent", "officer", "captain", "uncle", "aunt"}

LIAISONS = {"of"}  # « Museum of Civilization »


def _texte_brut(sub):
    return RE_BALISE.sub("", sub.text)


def analyser_noms(subs, minimum=2):
    """Devine les noms propres d'un fichier — une PROPOSITION, que l'utilisateur trie ensuite.
    Renvoie {mot: None si retenu, sinon le motif d'exclusion}.

    Retenu : mot toujours écrit avec une majuscule, au moins 2 fois, vu au moins une fois en
    milieu de phrase (« So shocking, Elizabeth »). Écarté :
    - précédé d'un déterminant (« the Prophet », « my Lord ») : une entité, pas un prénom ;
    - jamais seul, seulement accolé à d'autres majuscules (« Des Moines », « New York »)…
      sauf un nom de famille, accolé à un prénom vu seul ou à un titre (« Arthur Leander »,
      « Mr. Thompson »).
    Essai du 22/11/2026 sur 8 épisodes : 120 propositions -> 84.
    Ne marche pas pour l'allemand (tous les noms communs y ont une majuscule)."""
    majuscules, en_milieu, minuscules, seuls, determines = {}, set(), set(), set(), set()
    groupes = []
    for sub in subs:
        texte = _texte_brut(sub)
        mots = list(RE_MOT.finditer(texte))
        k = 0
        while k < len(mots):
            m = mots[k]
            mot = m.group(0)
            if mot[0].islower():
                minuscules.add(mot.lower())
                k += 1
                continue
            # Groupe de mots à majuscule qui se suivent : « Traveling Symphony », « St. Deborah »
            fin = k
            while fin + 1 < len(mots):
                entre = texte[mots[fin].end():mots[fin + 1].start()]
                suivant = mots[fin + 1].group(0)
                if suivant[0].isupper() and (entre == " " or (entre == ". " and mots[fin].group(0).lower() in ABREVIATIONS)):
                    fin += 1
                elif (suivant.lower() in LIAISONS and fin + 2 < len(mots) and mots[fin + 2].group(0)[0].isupper()
                      and entre == " " and texte[mots[fin + 1].end():mots[fin + 2].start()] == " "):
                    fin += 2
                else:
                    break
            groupe = [x.group(0) for x in mots[k:fin + 1] if x.group(0)[0].isupper()]
            avant = texte[:m.start()].rstrip(" \"'«“")
            milieu = bool(avant) and avant[-1] not in ".!?…-–:\n♪"
            mot_avant = re.search(r"([^\W\d_]+)[^\w.!?]*$", texte[:m.start()])
            determine = bool(mot_avant) and mot_avant.group(1).lower() in DETERMINANTS
            for i, w in enumerate(groupe):
                majuscules[w] = majuscules.get(w, 0) + 1
                if determine:
                    determines.add(w)
                if milieu or i > 0:
                    en_milieu.add(w)
            if len(groupe) == 1:
                seuls.add(mot)
            elif not determine:
                groupes.append(groupe)
            k = fin + 1
    # Noms de famille : ce qui suit, dans un groupe, un prénom vu seul ailleurs ou un titre
    for groupe in groupes:
        for precedent, w in zip(groupe, groupe[1:]):
            if precedent in seuls or precedent.lower() in TITRES:
                seuls.add(w)

    # Candidats : majuscule en milieu de phrase au moins une fois, au moins 2 fois, jamais en
    # minuscules (sinon c'est un mot courant : « The », « Baby »), forme plausible.
    # Les écartés par les règles ci-dessus sont rendus quand même, avec leur motif : l'interface
    # les montre décochés, l'utilisateur peut les recocher (la détection n'est jamais parfaite).
    resultat = {}
    for mot, n in majuscules.items():
        if (n < minimum or mot not in en_milieu or mot.lower() in minuscules
                or mot.lower() in NE_PAS_PROTEGER or "'" in mot or "’" in mot
                or enlever_begaiements(mot) != mot  # « I-I » n'est pas un nom
                or len(mot) < 2 or (mot.isupper() and len(mot) <= 2)):
            continue
        if mot in determines:
            resultat[mot] = MOTIF_DETERMINE
        elif mot not in seuls:
            resultat[mot] = MOTIF_ACCOLE
        else:
            resultat[mot] = None
    return resultat


MOTIF_DETERMINE = "écarté : précédé de « the », « a », « my »… — sans doute un titre ou une entité"

MOTIF_ACCOLE = "écarté : toujours accolé à un autre mot à majuscule (comme « Des » dans « Des Moines »)"


MOTS_ALLEMANDS = {"und", "der", "die", "das", "ist", "nicht", "ich", "du", "wir", "sie", "es", "ein",
                  "eine", "mit", "auf", "den", "dem", "zu", "was", "ja", "nein", "habe", "bin"}


def semble_allemand(subs):
    """Vrai si le fichier est sans doute en allemand (pour « Détection auto »)."""
    mots = [w for sub in subs[:300] for w in RE_MOT.findall(_texte_brut(sub).lower())]
    return len(mots) >= 50 and sum(w in MOTS_ALLEMANDS for w in mots) / len(mots) > 0.12


def detecter_noms(subs, minimum=2):
    """Les noms retenus seulement (voir analyser_noms)."""
    return sorted(m for m, motif in analyser_noms(subs, minimum).items() if motif is None)


def exemples_noms(subs, noms):
    """Pour chaque nom, une phrase où il apparaît (affichée au survol, pour aider à trier)."""
    exemples = {}
    for sub in subs:
        texte = " ".join(_texte_brut(sub).split())
        for nom in noms:
            if nom not in exemples and re.search(rf"\b{re.escape(nom)}\b", texte):
                exemples[nom] = texte
    return exemples


def _sans_accents(texte):
    return "".join(c for c in unicodedata.normalize("NFD", texte) if not unicodedata.combining(c)).lower()


def _motif_nom(nom):
    return re.compile(rf"(?<!\w){re.escape(nom)}(?!\w)")


def traduire_noms(traducteur, noms):
    """Apprend comment le moteur traduit chaque nom tout seul (« Hope » -> « Espoir ») :
    une seule requête par lot de noms, jamais de repli nom par nom.
    Renvoie {nom: traduction}, seulement pour les noms que le moteur change vraiment."""
    noms = list(noms)
    equivalents = {}
    for lot in decouper_en_lots(noms):
        traduits = traducteur.essayer_lot([noms[k] for k in lot])
        if traduits is None:
            continue  # tant pis : on garde au moins la correction par ressemblance
        for k, trad in zip(lot, traduits):
            nom, trad = noms[k], trad.strip(" .!?…,;:\"'«»")
            if (not trad or len(trad.split()) > 3 or _sans_accents(trad) == _sans_accents(nom)
                    or trad in noms):
                continue
            # Majuscule exigée : « Espoir » au milieu d'une phrase traduite vient du nom,
            # « espoir » peut être le mot courant
            equivalents[nom] = trad[0].upper() + trad[1:]
    return equivalents


def retablir_noms(traduit, original, noms, equivalents=None):
    """Remet les noms de l'original qui ont disparu de la traduction. Renvoie (texte, manquants).

    1. Un mot qui ressemble presque au nom : « Elisabeth » -> « Elizabeth ».
    2. Sinon, la traduction connue du nom (voir traduire_noms) : « Espoir » -> « Hope » ;
       remplacée autant de fois que le nom manque, pas plus.
    3. Sinon, le nom est rendu dans `manquants` (signalé à l'utilisateur, jamais deviné :
       un mot sans rapport, « City » -> « Ville », n'est pas touché)."""
    equivalents = equivalents or {}
    tous_les_noms = set(noms)
    manquants = []
    for nom in noms:
        motif = _motif_nom(nom)
        if not motif.search(original) or motif.search(traduit):
            continue
        cle = _sans_accents(nom)
        manque = len(motif.findall(original))
        # Mots qui ressemblent au nom. Jamais un autre nom de la liste (« Mary » n'est pas un
        # « Mark » abîmé), seuil 0,75 (« France » ≠ « Frank » : 0,73), et pas plus de
        # remplacements que d'occurrences manquantes, les plus ressemblants d'abord.
        candidats = []
        for m in re.finditer(r"\b[A-ZÀ-Ý][\w-]*", traduit):
            if m.group(0) in tous_les_noms:
                continue
            mot = _sans_accents(m.group(0))
            if mot[:1] != cle[:1] or abs(len(mot) - len(cle)) > 2:
                continue
            ratio = difflib.SequenceMatcher(None, mot, cle).ratio()
            if ratio >= 0.75:
                candidats.append((ratio, m.start(), m.end()))
        retenus = sorted(sorted(candidats, reverse=True)[:manque], key=lambda c: c[1], reverse=True)
        for _, debut, fin in retenus:  # de droite à gauche : les positions restent valables
            traduit = traduit[:debut] + nom + traduit[fin:]
        manque = len(motif.findall(original)) - len(motif.findall(traduit))
        if manque > 0 and nom in equivalents:
            traduit = _motif_nom(equivalents[nom]).sub(nom, traduit, count=manque)
        if not motif.search(traduit):
            manquants.append(nom)
    return traduit, manquants


# --- Prénoms de remplacement ---
# Un nom que le moteur traduit (« Hope » -> « Espoir ») est remplacé, le temps de la traduction,
# par un vrai prénom du même genre, puis remis. Le moteur le recopie tel quel ET accorde la phrase
# (« Greta est arrivée fatiguée »), ce que des balises du genre « ZQX1 » ne permettent pas.
# Test du 24/11/2026 (24 prénoms × 8 phrases ; Google vers 6 langues, hors ligne vers fr / nl) :
# ceux-ci ressortent intacts partout, avec le bon accord. Écartés : Ines, Fatima, Dario, Ivan, Nadia
# (accentués en es / pt / fr : Inès, Darío…) ; Ingrid, Wanda, Anouk, Kenza (accordés au masculin).
SUBSTITUTS = {
    "M": {"consonne": ["Boris", "Karim", "Kofi", "Tariq", "Milo", "Sven", "Bruno"],
          "voyelle": ["Igor", "Omar", "Otto"]},
    "F": {"consonne": ["Greta", "Leila", "Zelda"],
          "voyelle": ["Olga", "Irina"]},
}

TOUS_LES_SUBSTITUTS = [p for g in SUBSTITUTS.values() for liste in g.values() for p in liste]


def _initiale(nom):
    return "voyelle" if _sans_accents(nom[:1]) in "aeiouy" else "consonne"


def choisir_substituts(noms, genres, texte):
    """{nom: prénom de remplacement}, pour les noms dont le genre est connu. Même genre ; même
    initiale si possible (voyelle / consonne : « d'Ingrid » mais « de Hope ») ; jamais un prénom
    déjà présent dans le texte, ni un des noms, ni deux fois le même."""
    pris = set(noms)
    choix = {}
    for nom in noms:
        genre = genres.get(nom)
        if genre not in SUBSTITUTS:
            continue
        pref = _initiale(nom)
        autre = "consonne" if pref == "voyelle" else "voyelle"
        for prenom in SUBSTITUTS[genre][pref] + SUBSTITUTS[genre][autre]:
            if prenom not in pris and not _motif_nom(prenom).search(texte):
                choix[nom] = prenom
                pris.add(prenom)
                break
    return choix


def poser_substituts(texte, substituts):
    """« Hope, come here » -> « Greta, come here »."""
    for nom, prenom in substituts.items():
        texte = _motif_nom(nom).sub(prenom, texte)
    return texte


def retirer_substituts(texte, substituts):
    """« Greta, viens ici » -> « Hope, viens ici ». Le « s » du génitif suit (« Gretas » -> « Hopes »)."""
    for nom, prenom in substituts.items():
        texte = re.sub(rf"(?<!\w){re.escape(prenom)}(?=s?(?!\w))", nom, texte)
    return texte


# Pronoms sujets seulement : « her » / « him » désignent trop souvent quelqu'un d'autre
# (« Will is happy with her » : le « her », c'est Hope)
PRONOMS = {"M": {"he", "himself"}, "F": {"she", "herself"}}


def deviner_genres(subs, noms):
    """Genre probable de chaque nom ("M", "F" ou None), d'après le premier pronom sujet (he / she)
    qui le suit dans le même sous-titre (« Will arrived late and he was… »).
    Une PROPOSITION : l'utilisateur corrige d'un clic."""
    bruts = [" ".join(_texte_brut(sub).split()) for sub in subs]
    genres = {}
    for nom in noms:
        motif = _motif_nom(nom)
        compte = {"M": 0, "F": 0}
        for brut in bruts:
            for m in motif.finditer(brut):
                for w in re.findall(r"[a-z]+", brut[m.end():].lower()):
                    genre = next((g for g, p in PRONOMS.items() if w in p), None)
                    if genre:
                        compte[genre] += 1
                        break
        m, f = compte["M"], compte["F"]
        genres[nom] = "F" if f > 0 and f >= 2 * m else "M" if m > 0 and m >= 2 * f else None
    return genres


def traduire_fragments(traducteur, unites):
    """{texte: traduction} des morceaux balisés (« <i>really</i> » → « vraiment »), pour retrouver où
    remettre la balise. Une seule requête par lot, comme pour les noms."""
    textes = list(dict.fromkeys(f.texte for u in unites for fs in u.fragments for f in fs if a_traduire(f.texte)))
    traductions = {}
    for lot in decouper_en_lots(textes):
        traduits = traducteur.essayer_lot([textes[k] for k in lot])
        if traduits:
            traductions.update(zip((textes[k] for k in lot), traduits))
    return traductions


def traduire_sous_titres(subs, traducteur, progression=None, noms=(), genres=None):
    """Traduit les textes de `subs` (modifiés en place). progression(fait, total).
    `noms` : noms propres à ne pas traduire ; `genres` : {nom: "M" / "F"}, pour les prénoms de
    remplacement. Renvoie {nom: nombre de sous-titres} des noms qu'on n'a pas su rétablir."""
    unites = preparer_unites(subs)
    textes = [enlever_begaiements(" ".join(" ".join(u.originaux).split())) for u in unites]
    total = sum(len(u.indices) for u in unites)
    tout = "\n".join(textes)
    noms = [n for n in noms if _motif_nom(n).search(tout)]  # seulement ceux de ce fichier
    equivalents = traduire_noms(traducteur, noms) if noms else {}
    # Seuls les noms que le moteur traduit vraiment sont remplacés : les autres (« Frank »)
    # passent déjà sans souci, inutile de risquer la grammaire
    substituts = choisir_substituts([n for n in noms if n in equivalents], genres or {}, tout)
    envoyes = [poser_substituts(t, substituts) for t in textes]
    balises = traduire_fragments(traducteur, unites)
    manquants = {}
    fait = 0
    for lot in decouper_en_lots(envoyes):
        traduits = traducteur.traduire_lot([envoyes[k] for k in lot])
        for k, traduit in zip(lot, traduits):
            u = unites[k]
            fait += len(u.indices)
            if traduit == envoyes[k]:
                # Ligne non traduite (erreur), ou identique : les sous-titres restent EXACTEMENT
                # tels quels (bégaiements, découpage et retours à la ligne d'origine compris)
                continue
            # Prénom de remplacement abîmé ou perdu : retablir_noms prend le relais
            traduit = retirer_substituts(traduit, substituts)
            traduit, rates = retablir_noms(traduit, textes[k], noms, equivalents)
            for nom in rates:
                manquants[nom] = manquants.get(nom, 0) + 1
            for i, morceau, original, fragments in zip(u.indices, repartir(traduit, u.originaux), u.originaux,
                                                       u.fragments):
                subs[i].text = u.debut + remettre_fragments(reformater(morceau, original), fragments, balises) + u.fin
        if progression:
            progression(fait, total)
    return manquants


def resume_noms_manquants(manquants, maxi=3):
    """{"Will": 4, "Faith": 1} -> « 2 noms peut-être traduits : Will, Faith » (les plus fréquents d'abord)."""
    tries = sorted(manquants, key=lambda n: (-manquants[n], n.lower()))
    liste = ", ".join(tries[:maxi]) + ("…" if len(tries) > maxi else "")
    n = len(tries)
    return f"{n} nom{'s' if n > 1 else ''} peut-être traduit{'s' if n > 1 else ''} : {liste}"


@dataclass
class Tache:
    chemin: Path
    cible: str      # nom de la langue (clé de LANGUAGES)
    iid: str = ""   # ligne correspondante dans le tableau
    sortie: Path = None     # fichier à écrire, fixé au lancement (voir attribuer_sorties)
