"""Réglages et outils communs à toute l'application (langues, dossiers, noms de fichiers)."""

import os
import re
import unicodedata
import shutil
import signal
import subprocess
import sys
from pathlib import Path

# === CONFIGURATION ===
LANGUAGES = {
    "Anglais": "en",
    "Français": "fr",
    "Néerlandais": "nl",
    "Espagnol": "es",
    "Italien": "it",
    "Allemand": "de",
    "Portugais": "pt",
}

LANGUE_AUTO = "Détection auto"

# Codes de langue à 3 lettres (ISO 639-2) : ce que les lecteurs lisent dans un MKV
CODES_ISO3 = {"fr": "fra", "en": "eng", "it": "ita", "de": "deu", "es": "spa", "nl": "nld", "pt": "por",
              "ja": "jpn", "ko": "kor", "zh": "zho", "ru": "rus", "pl": "pol", "ar": "ara", "sv": "swe",
              "da": "dan", "no": "nor", "fi": "fin", "tr": "tur", "el": "ell", "cs": "ces", "hu": "hun",
              "ro": "ron"}
# L'inverse, avec les anciennes variantes (« fre » pour « fra »…)
NOMS_ISO3 = {v: k for k, v in CODES_ISO3.items()} | {"fre": "fr", "ger": "de", "dut": "nl", "chi": "zh",
                                                      "gre": "el", "cze": "cs", "rum": "ro"}
# « La.fin.srt », « Dan.srt » : ces deux codes sont d'abord des mots, on ne les lit pas comme une langue
for _mot in ("fin", "dan"):
    del NOMS_ISO3[_mot]

EXTENSIONS_VIDEO = (".mkv", ".mp4", ".avi", ".m4v", ".mov", ".wmv", ".ts", ".webm", ".mpg", ".mpeg")

DELAI_RESEAU = (10, 30)      # secondes : connexion, réponse — sans ça une requête peut bloquer à vie

RE_LETTRE = re.compile(r"[^\W\d_]")


def secondes(subrip_time):
    return subrip_time.ordinal / 1000


def a_traduire(texte):
    """Rien à traduire s'il n'y a aucune lettre (« ♪ », « ... », « 1984 »)."""
    return bool(RE_LETTRE.search(texte))


def normaliser(texte, casse=True):
    """Texte comparable : forme Unicode unique, espaces insécables remplacés, espaces réduits,
    minuscules (sauf casse=False). Évite qu'une même clé soit vue comme deux clés différentes."""
    texte = unicodedata.normalize("NFKC", str(texte or ""))
    texte = texte.replace("\u00a0", " ").replace("\u202f", " ")
    texte = " ".join(texte.split())
    return texte.casefold() if casse else texte


def encodage_texte(donnees):
    """Encodage d'un fichier de sous-titres, d'après ses octets. UTF-16 (« Unicode » du Bloc-notes)
    est reconnu à sa marque de début ou, sans elle, à ses octets nuls."""
    if donnees[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return "utf-16"
    debut = donnees[:2000]
    if debut.count(0) > len(debut) // 4:
        return "utf-16-le" if debut[1::2].count(0) >= debut[0::2].count(0) else "utf-16-be"
    for encodage in ("utf-8-sig", "cp1252"):
        try:
            donnees.decode(encodage)
            return encodage
        except UnicodeDecodeError:
            continue
    return "latin-1"    # accepte n'importe quel octet


def langue_courte(code):
    """Code à 2 lettres : « eng » → « en », « fre-forced » → « fr-forced » ; les autres inchangés."""
    base, tiret, precision = (code or "").partition("-")
    return NOMS_ISO3.get(base.lower(), base) + tiret + precision


# === CONVENTION DE NOMMAGE ===
# Vidéos : « Titre.résolution.codec.langue[.SUBTITLE].mkv » (voir telechargement.nom_video), par ex.
#   La Chimère.1080p.H264.IT.mkv · La Chimère.1080p.HEVC.MULTI.SUBTITLE.mkv
# Sous-titres : le nom de la vidéo (sans SUBTITLE), la langue en minuscules, puis les étiquettes :
#   La Chimère.1080p.H264.IT.fr.srt · ….fr.recale.srt · ….fr.recale.recompte.srt · ….fr.lisible.srt · ….en.srt (traduit)
# Un doublon prend un numéro : ….fr.recale.2.srt
ETIQUETTE_SOUS_TITRES = "SUBTITLE"     # vidéo dont les sous-titres sont intégrés dans le MKV
ETIQUETTES_SRT = ("recale", "recompte", "lisible", "trad")     # dans cet ordre
RE_LANGUE_SRT = re.compile(r"^[a-z]{2}(?:-[a-z0-9]+)?$")    # fr, en, fr-forced, en-sdh…
# Anciens noms (avant la convention) : film_recalé.srt, film_recalé_recompte_2.srt, film_FR.srt
# (un numéro seulement derrière une étiquette : « Blade_Runner_2049 » garde son 2049)
RE_ANCIENNES_ETIQUETTES = re.compile(r"_(recalé|recompte|trad)(?:_\d+)?$", re.I)
RE_ANCIENNE_LANGUE = re.compile(r"[_-]([A-Za-z]{2})$")


def base_video(stem):
    """Le nom d'une vidéo sans l'étiquette SUBTITLE ni numéro de doublon : c'est le début du nom
    de ses SRT. « La Chimère.1080p.H264.IT.SUBTITLE.2 » → « La Chimère.1080p.H264.IT »."""
    morceaux = stem.split(".")
    # Un numéro seulement derrière une étiquette en capitales : « Apollo.13 » garde son 13
    if len(morceaux) > 2 and morceaux[-1].isdigit() and morceaux[-2].isupper():
        morceaux.pop()
    if len(morceaux) > 1 and morceaux[-1] == ETIQUETTE_SOUS_TITRES:
        morceaux.pop()
    return ".".join(morceaux)


def decouper_srt(chemin):
    """(base, langue, étiquettes) d'un SRT : « X.fr.recale.2.srt » → ("X", "fr", ["recale"]).
    Comprend aussi les anciens noms : « film_FR_recalé.srt » → ("film", "fr", ["recale"])."""
    morceaux = Path(chemin).stem.split(".")
    etiquettes = []
    # Un numéro seulement derrière une étiquette ou une langue : « Blade.Runner.2049.srt » garde son 2049
    if len(morceaux) > 2 and morceaux[-1].isdigit() and (morceaux[-2].lower() in ETIQUETTES_SRT
                                                         or morceaux[-2].split("-")[0] in LANGUAGES.values()):
        morceaux.pop()
    while len(morceaux) > 1 and morceaux[-1].lower() in ETIQUETTES_SRT:
        etiquettes.insert(0, morceaux.pop().lower())
    langue = ""
    if len(morceaux) > 1 and (RE_LANGUE_SRT.match(morceaux[-1]) or morceaux[-1].split("-")[0] in NOMS_ISO3):
        langue = langue_courte(morceaux.pop())      # « film.eng.srt » : langue « en »
    base = ".".join(morceaux)
    while True:     # anciens noms : étiquettes et langue collées par « _ »
        m = RE_ANCIENNES_ETIQUETTES.search(base)
        if m:
            e = "recale" if m.group(1).lower() == "recalé" else m.group(1).lower()
            if e not in etiquettes:
                etiquettes.insert(0, e)
            base = base[:m.start()]
            continue
        m = RE_ANCIENNE_LANGUE.search(base)
        if not langue and m and m.group(1).lower() in LANGUAGES.values():
            langue, base = m.group(1).lower(), base[:m.start()]
            continue
        break
    etiquettes.sort(key=ETIQUETTES_SRT.index)
    return base, langue, etiquettes


# Mots qui, après un espace ou un tiret, décrivent le sous-titre et non un autre titre :
# « Film fr.srt » va avec « Film.mkv », pas « Film 2.srt » ni « Film Le Retour.srt »
MOTS_SOUS_TITRES = ({"forced", "sdh", "cc", "sub", "subs", "vf", "vo", "vostfr", "st", *ETIQUETTES_SRT, "recalé"}
                    | set(CODES_ISO3) | set(NOMS_ISO3) | {normaliser(nom) for nom in LANGUAGES})


def va_avec(nom_srt_, nom_base):
    """Vrai si un SRT (nom sans extension) va avec une vidéo (nom sans extension ni SUBTITLE) : il
    commence par son nom, suivi d'une vraie séparation. « Episode 10 » ne va pas avec « Episode 1 »."""
    nom, base = normaliser(nom_srt_), normaliser(nom_base)
    if not base or not nom.startswith(base):
        return False
    reste = nom[len(base):]
    if not reste or reste[0] in "([":
        return True
    if reste[0] not in " ._-":
        return False
    mot = re.split(r"[ ._\-()\[\]]+", reste.lstrip(" ._-"))[0]
    if re.fullmatch(r"\d{1,3}", mot):       # « Film.2 », « Film - 03 » : une suite, un autre épisode
        return False
    return reste[0] in "._" or mot in MOTS_SOUS_TITRES


def video_du_srt(srt, fichiers=None):
    """La vidéo du même dossier qui va avec ce SRT, ou None. Le nom le plus long l'emporte ; à égalité,
    la version SANS sous-titres intégrés (le lecteur afficherait sinon ceux du MKV en plus du SRT)."""
    srt = Path(srt)
    if fichiers is None:
        try:
            fichiers = list(srt.parent.iterdir())
        except OSError:
            return None
    candidates = [f for f in fichiers if f.suffix.lower() in EXTENSIONS_VIDEO and va_avec(srt.stem, base_video(f.stem))]
    return max(candidates, key=lambda f: (len(base_video(f.stem)), -len(f.stem)), default=None)


def nom_srt(dossier, base, langue, etiquettes, eviter=None):
    """Chemin « base.langue.étiquettes.srt » libre (numéroté si besoin). eviter : un fichier à ne
    jamais renvoyer (la source qu'on ne doit pas écraser)."""
    debut = ".".join(m for m in (base, langue, *etiquettes) if m)
    n = 1
    while True:
        sortie = Path(dossier) / f"{debut}{'' if n == 1 else f'.{n}'}.srt"
        if not sortie.exists() and (eviter is None or sortie != Path(eviter)):
            return sortie
        n += 1


def chemin_version(chemin, etiquette):
    """Nouvelle version d'un SRT : « X.fr.srt » → « X.fr.recale.srt » ; recaler à nouveau donne
    « X.fr.recale.2.srt » (pas « recale.recale ») ; renuméroter ensuite → « X.fr.recale.recompte.srt ».
    Jamais un fichier existant : chaque version reste disponible."""
    chemin = Path(chemin)
    base, langue, etiquettes = decouper_srt(chemin)
    if etiquette not in etiquettes:
        etiquettes = sorted([*etiquettes, etiquette], key=ETIQUETTES_SRT.index)
    return nom_srt(chemin.parent, base, langue, etiquettes, eviter=chemin)


class Interrompu(Exception):
    """L'utilisateur a demandé l'arrêt."""


def taille_lisible(octets):
    return f"{octets / 2**30:.2f} Go".replace(".", ",") if octets >= 2**30 else f"{octets / 2**20:.0f} Mo"


MARGE_DISQUE = 200 * 2**20      # toujours laissés libres : Windows supporte mal un disque plein


def verifier_place(dossier, besoin):
    """Lève RuntimeError s'il n'y a pas `besoin` octets (plus une marge) de libres sur le disque de `dossier`.
    besoin : estimation, 0 si inconnue (on vérifie alors la marge seule)."""
    try:
        libre = shutil.disk_usage(dossier).free
    except OSError:
        return      # disque réseau qui ne répond pas à la question : on ne bloque pas pour autant
    if libre < besoin + MARGE_DISQUE:
        disque = Path(dossier).resolve().anchor.rstrip("\\") or str(dossier)
        ou = f"le disque {disque}" if disque != "/" else "ce disque"
        raise RuntimeError(f"pas assez de place sur {ou} : il faut environ {taille_lisible(besoin + MARGE_DISQUE)} "
                           f"et il reste {taille_lisible(libre)}. Libérez de la place, puis réessayez.")


def dossier_application():
    """Dossier du script… ou de l'exe une fois compilé. Un exe « fichier unique » (Nuitka,
    PyInstaller) s'extrait dans un dossier temporaire vidé à la fermeture : __file__ y pointe,
    alors que sys.argv[0] reste le vrai chemin de l'exe."""
    if "__compiled__" in globals() or getattr(sys, "frozen", False):
        return Path(sys.argv[0]).resolve().parent
    return Path(__file__).resolve().parent


def sans_veille(cible):
    """Enveloppe la fonction d'un thread de travail : tant qu'elle tourne, Windows ne met pas
    le PC en veille ni en veille prolongée par inactivité (l'écran, lui, peut s'éteindre).
    L'état est propre au thread : Windows le relâche de lui-même si le thread meurt.
    Sous Linux, c'est systemd-inhibit qui joue ce rôle (voir _anti_veille_linux)."""
    def enveloppe(*args, **kwargs):
        if not WINDOWS:
            return _anti_veille_linux(cible, args, kwargs)
        import ctypes
        ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
        noyau = ctypes.windll.kernel32
        noyau.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
        try:
            return cible(*args, **kwargs)
        finally:
            noyau.SetThreadExecutionState(ES_CONTINUOUS)
    return enveloppe


# =====================================================================
# Différences entre systèmes (Windows / Linux)
# =====================================================================
# Tout ce qui change d'un système à l'autre est regroupé ici : le reste du code appelle ces
# fonctions sans savoir sur quel système il tourne. Sous Windows, elles font exactement ce que
# faisait le code avant le portage.
WINDOWS = sys.platform == "win32"

SANS_CONSOLE = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # Windows : pas de fenêtre noire qui clignote


def nom_outil(nom):
    """Nom du fichier d'un outil en ligne de commande : « ffmpeg » → « ffmpeg.exe » sous Windows."""
    return f"{nom}.exe" if WINDOWS else nom


def options_processus():
    """Options de subprocess.Popen / run pour lancer un outil.
    Windows : sans fenêtre de console. Linux : dans sa propre session (donc son propre groupe de
    processus), pour pouvoir couper d'un coup l'outil ET ses enfants (yt-dlp lance ffmpeg)."""
    if WINDOWS:
        return {"creationflags": SANS_CONSOLE}
    return {"start_new_session": True}


def arreter_arbre(proc):
    """Coupe un processus lancé avec options_processus() ET tous ses enfants.
    Windows : taskkill /T. Linux : signal au groupe de processus entier (os.killpg)."""
    try:
        if WINDOWS:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], stdin=subprocess.DEVNULL,
                           capture_output=True, creationflags=SANS_CONSOLE, timeout=15)
        else:
            # Le groupe porte le numéro du processus lancé (start_new_session=True)
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass    # déjà terminé, ou groupe introuvable : proc.kill() ci-dessous fait le reste
    try:
        proc.kill()     # au cas où la coupure du groupe aurait échoué
    except OSError:
        pass


def montrer_fichier(chemin):
    """Ouvre le dossier d'un fichier dans le gestionnaire de fichiers.
    Windows : l'explorateur avec le fichier sélectionné. Linux : xdg-open sur le dossier
    (xdg-open ne sait pas sélectionner un fichier)."""
    chemin = Path(chemin)
    if WINDOWS:
        subprocess.Popen(["explorer", "/select,", str(chemin)])
        return
    dossier = chemin if chemin.is_dir() else chemin.parent
    try:
        subprocess.Popen(["xdg-open", str(dossier)], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass    # xdg-open absent (installation minimale) : rien à faire de plus


# mpv essaie ces sorties dans l'ordre. Sous Linux, sa liste d'office contient « sdl », qui ignore la fenêtre
# qu'on lui donne et en ouvre une autre (PC sans accélération graphique, machine virtuelle).
SORTIES_VIDEO = None if WINDOWS else "gpu,xv,x11"


def preparer_affichage():
    """Linux : fait passer Qt et mpv par X11 (XWayland au besoin). À appeler avant de créer la fenêtre."""
    if WINDOWS:
        return
    os.environ.setdefault("QT_QPA_PLATFORM", "xcb")
    # Sur un bureau Wayland, mpv préfère sinon Wayland et ouvre la vidéo dans une fenêtre à part.
    # Vide plutôt que supprimée : absente, elle vaudrait « wayland-0 », le bureau d'Ubuntu
    os.environ["WAYLAND_DISPLAY"] = ""


# --- Polices de l'interface ---
# Segoe UI et Consolas n'existent que sous Windows. Sous Linux, Tk les remplacerait par une
# police par défaut souvent laide : on prend DejaVu, installée d'office sur Ubuntu.
# Windows a une graisse « Semibold » sous forme de famille à part ; ailleurs on prend le gras.
if WINDOWS:
    FAMILLE_TEXTE, FAMILLE_DEMI_GRAS, FAMILLE_MONO = "Segoe UI", "Segoe UI Semibold", "Consolas"
else:
    FAMILLE_TEXTE, FAMILLE_DEMI_GRAS, FAMILLE_MONO = "DejaVu Sans", "DejaVu Sans", "DejaVu Sans Mono"


def police(taille, demi_gras=False):
    """Police de texte de l'interface, par ex. police(10) ou police(9, demi_gras=True)."""
    if not demi_gras:
        return (FAMILLE_TEXTE, taille)
    return (FAMILLE_DEMI_GRAS, taille) if WINDOWS else (FAMILLE_DEMI_GRAS, taille, "bold")


def police_mono(taille):
    """Police à chasse fixe (heures, durées)."""
    return (FAMILLE_MONO, taille)


def _anti_veille_linux(cible, args, kwargs):
    """Linux : tant que la fonction tourne, systemd-inhibit empêche la mise en veille par
    inactivité. Sans systemd-inhibit (autre distribution), on travaille sans protection."""
    verrou = None
    if shutil.which("systemd-inhibit"):
        try:
            verrou = subprocess.Popen(
                ["systemd-inhibit", "--what=idle:sleep", "--who=Sous-titres 2000",
                 "--why=Traitement en cours", "--mode=block", "sleep", "infinity"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True)
        except OSError:
            verrou = None
    try:
        return cible(*args, **kwargs)
    finally:
        if verrou is not None:
            arreter_arbre(verrou)   # coupe systemd-inhibit et son « sleep » : la veille est rendue


# --- Molette de la souris ---
# Windows envoie <MouseWheel> avec event.delta (±120). Sous Linux (X11, Tk 8.6), la molette
# arrive en clics des boutons 4 (vers le haut) et 5 (vers le bas), sans delta.
EVENEMENTS_MOLETTE = ("<MouseWheel>",) if WINDOWS else ("<MouseWheel>", "<Button-4>", "<Button-5>")


def sens_molette(event):
    """-1 si la molette monte, 1 si elle descend, quel que soit le système."""
    if getattr(event, "num", None) == 4:
        return -1
    if getattr(event, "num", None) == 5:
        return 1
    return -1 if event.delta > 0 else 1
