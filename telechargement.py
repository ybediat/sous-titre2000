"""Téléchargement de vidéos (yt-dlp + ffmpeg, récupérés à la première utilisation),
choix des pistes, assemblage MKV et compression HEVC. Aucune interface ici."""

import json
import os
import shutil
import subprocess
import tempfile
import tarfile
import zipfile
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import requests

import journal
from commun import (CODES_ISO3, DELAI_RESEAU, ETIQUETTE_SOUS_TITRES, NOMS_ISO3, WINDOWS, Interrompu, LANGUAGES,
                    arreter_arbre, base_video, dossier_application, encodage_texte, langue_courte, nom_outil,
                    normaliser, options_processus, va_avec, verifier_place, video_du_srt)


# =====================================================================
# Téléchargement de vidéos (yt-dlp + ffmpeg, récupérés à la première utilisation)
# =====================================================================
# yt-dlp n'est PAS compilé dans l'exe : les sites (Arte…) changent souvent et yt-dlp publie des
# correctifs presque chaque semaine ; un yt-dlp.exe à part se met à jour seul (yt-dlp -U).
# ffmpeg assemble la vidéo et la piste audio choisie. Arte (constaté le 30/11/2026) sert un seul
# flux HLS « multi-audio » : la VO n'y est qu'une piste audio non marquée par défaut, à côté de
# la VF — d'où l'échec des outils qui prennent « la meilleure piste audio » sans demander laquelle.
DOSSIER_OUTILS = dossier_application() / "outils"

# Linux : yt-dlp_linux est un binaire autonome (pas besoin de Python) qui se met lui aussi à jour
# seul avec « yt-dlp -U ». On le range sous le nom « yt-dlp ».
if WINDOWS:
    URL_YTDLP = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe"
    TAILLE_YTDLP = "≈ 18 Mo"
else:
    URL_YTDLP = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp_linux"
    TAILLE_YTDLP = "≈ 40 Mo"

if WINDOWS:
    # Version « shared » : ~90 Mo à télécharger, contre ~200 Mo pour la version en un seul exe
    URL_FFMPEG = ("https://github.com/yt-dlp/FFmpeg-Builds/releases/download/latest/"
                  "ffmpeg-master-latest-win64-gpl-shared.zip")
    TAILLE_FFMPEG = "≈ 90 Mo"
else:
    # Linux : de préférence le ffmpeg du système (sudo apt install ffmpeg), trouvé tout seul.
    # Sinon, cette version « statique » (aucune bibliothèque à côté), archive .tar.xz.
    URL_FFMPEG = ("https://github.com/yt-dlp/FFmpeg-Builds/releases/download/latest/"
                  "ffmpeg-master-latest-linux64-gpl.tar.xz")
    TAILLE_FFMPEG = "≈ 65 Mo"

# Deno : moteur JavaScript dont yt-dlp se sert pour les calculs imposés par YouTube avant de donner ses
# fichiers. Sans lui, YouTube refuse une partie des téléchargements (« HTTP Error 403 »), au hasard des essais.
URL_DENO = ("https://github.com/denoland/deno/releases/latest/download/"
            + ("deno-x86_64-pc-windows-msvc.zip" if WINDOWS else "deno-x86_64-unknown-linux-gnu.zip"))
TAILLE_DENO = "≈ 44 Mo"

QUALITE_MAX = "La meilleure"

NOMS_LANGUES = {code: nom for nom, code in LANGUAGES.items()}

NOMS_LANGUES.update({"ja": "Japonais", "ko": "Coréen", "zh": "Chinois", "ru": "Russe", "pl": "Polonais",
                     "ar": "Arabe", "sv": "Suédois", "da": "Danois", "no": "Norvégien", "fi": "Finnois",
                     "tr": "Turc", "el": "Grec", "cs": "Tchèque", "hu": "Hongrois", "ro": "Roumain"})

PRECISIONS_SOUS_TITRES = {"forced": "forcés", "acc": "sourds et malentendants", "sdh": "sourds et malentendants",
                          "orig": "original"}

RE_VO = re.compile(r"\bVO\b|\boriginal", re.I)

MARQUE_AUTO = " (auto)"     # fin du libellé des sous-titres automatiques (YouTube)
LANGUE_UTILISATEUR = "fr"    # sous-titres placés en tête du MKV et affichés d'office pour une VO

PROCESSUS_EN_COURS = set()   # yt-dlp lancés, coupés si l'on quitte l'application


# --- Recompression HEVC (facultative) ---
# Mesuré le 01/12/2026 sur 3 min de « La Chimère » (Arte 1080p H.264, ~3,3 Mbit/s sur cet extrait),
# RTX 3060 / Ryzen 5 5600X, qualité notée par VMAF (100 = identique à la source Arte) :
#   x265 medium  crf 22 : 81 % de la taille, VMAF 95,7 | crf 24 : 62 %, 94,0 | crf 26 : 48 %, 91,8 — ~1,7× temps réel
#   NVENC p7 hq  cq 30  : 76 %, VMAF 93,9 | cq 32 : 58 %, 91,7 | cq 34 : 45 %, 89,0 — ~5,7× temps réel
#   (NVENC à cq 24 / 27 donnait un fichier PLUS GROS que la source : 162 % / 111 %)
# À qualité égale x265 est donc nettement plus compact : c'est lui que prend le mode automatique.
# Intel (QSV) et AMD (AMF) ne sont pas proposés : pas de matériel pour les régler et les vérifier.
MODE_AUTO, MODE_AVANCE = "Automatique", "Avancé"

NIVEAUX_COMPRESSION = ("Haute qualité", "Équilibré", "Compact")

NIVEAU_DEFAUT = "Équilibré"

GAIN_MINIMAL = 0.9    # vidéo recompressée gardée seulement si elle fait moins de 90 % de l'originale

ENCODEURS_HEVC = {    # dans l'ordre de préférence du mode automatique
    "x265": {
        "nom": "Processeur (x265)",
        "args": lambda niveau: ["-c:v", "libx265", "-preset", "medium",
                                "-crf", str({"Haute qualité": 22, "Équilibré": 24, "Compact": 26}[niveau]),
                                "-x265-params", "log-level=error"],
        "attendu": {"Haute qualité": "≈ 80 % de la taille, perte invisible, ~35 min par heure de film",
                    "Équilibré": "≈ 60 % de la taille, perte quasi invisible, ~35 min par heure de film",
                    "Compact": "≈ 50 % de la taille, légère perte, ~30 min par heure de film"},
    },
    "nvenc": {
        "nom": "Carte graphique NVIDIA (rapide)",
        "args": lambda niveau: ["-c:v", "hevc_nvenc", "-preset", "p7", "-tune", "hq", "-rc", "vbr",
                                "-cq", str({"Haute qualité": 30, "Équilibré": 32, "Compact": 34}[niveau]),
                                "-b:v", "0", "-spatial-aq", "1", "-temporal-aq", "1", "-rc-lookahead", "32"],
        "attendu": {"Haute qualité": "≈ 75 % de la taille, perte quasi invisible, ~10 min par heure de film",
                    "Équilibré": "≈ 60 % de la taille, légère perte, ~10 min par heure de film",
                    "Compact": "≈ 45 % de la taille, perte visible, ~10 min par heure de film"},
    },
}


def outil_ytdlp():
    """Toujours notre propre copie (même si un yt-dlp est installé ailleurs, par pip par exemple) :
    elle seule peut se mettre à jour toute seule avec « yt-dlp -U »."""
    local = DOSSIER_OUTILS / nom_outil("yt-dlp")
    return local if local.exists() else None


def outil_deno():
    """Notre propre copie, comme yt-dlp : celle du système peut être trop ancienne pour lui."""
    local = DOSSIER_OUTILS / nom_outil("deno")
    return local if local.exists() else None


def installer_deno(signaler, arret):
    """Range Deno à côté de yt-dlp. Un échec n'arrête rien : les autres sites n'en ont pas besoin,
    et YouTube accepte quand même une partie des téléchargements."""
    archive = DOSSIER_OUTILS / "deno.zip"
    dest = DOSSIER_OUTILS / nom_outil("deno")
    provisoire = dest.with_name(dest.name + ".extraction")      # jamais d'outil à moitié écrit
    try:
        telecharger_fichier(URL_DENO, archive, "Téléchargement de Deno", signaler, arret)
        signaler("Installation de Deno…")
        with zipfile.ZipFile(archive) as z, z.open(dest.name) as src, open(provisoire, "wb") as dst:
            shutil.copyfileobj(src, dst, 1 << 20)
        if not WINDOWS:
            provisoire.chmod(0o755)
        provisoire.replace(dest)
    except (OSError, KeyError, zipfile.BadZipFile) as e:    # OSError : erreurs réseau de requests comprises
        journal.noter("Installation de Deno", e)
    finally:
        for f in (archive, provisoire):
            f.unlink(missing_ok=True)


def dossier_ffmpeg():
    local = DOSSIER_OUTILS / "ffmpeg"
    if (local / nom_outil("ffmpeg")).exists():
        return local
    trouve = shutil.which("ffmpeg")
    return Path(trouve).parent if trouve else None


def telecharger_fichier(url, dest, libelle, signaler, arret):
    """Télécharge url dans dest, via un fichier provisoire : jamais d'outil à moitié écrit."""
    provisoire = dest.with_name(dest.name + ".telechargement")
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        with requests.get(url, stream=True, timeout=DELAI_RESEAU) as r:
            r.raise_for_status()
            total, recu = int(r.headers.get("content-length") or 0), 0
            with open(provisoire, "wb") as f:
                for bloc in r.iter_content(1 << 20):
                    if arret.is_set():
                        raise Interrompu
                    f.write(bloc)
                    recu += len(bloc)
                    avance = f"{recu * 100 // total} %" if total else f"{recu >> 20} Mo"
                    signaler(f"{libelle} (une seule fois) : {avance}")
        provisoire.replace(dest)
    finally:
        provisoire.unlink(missing_ok=True)


def outils_manquants(besoin_ytdlp=True):
    """Ce que installer_outils devrait télécharger, avec la taille annoncée : à montrer à
    l'utilisateur AVANT (rien ne se télécharge sans son accord). Liste vide : tout est là."""
    manquants = []
    if besoin_ytdlp and outil_ytdlp() is None:
        manquants.append(f"yt-dlp, l'outil qui récupère les vidéos ({TAILLE_YTDLP})")
    if besoin_ytdlp and outil_deno() is None:
        manquants.append(f"Deno, dont yt-dlp a besoin pour YouTube ({TAILLE_DENO})")
    if dossier_ffmpeg() is None:
        manquants.append(f"ffmpeg, l'outil qui assemble et convertit les vidéos ({TAILLE_FFMPEG})")
    return manquants


def installer_outils(signaler, arret, besoin_ytdlp=True):
    """yt-dlp et ffmpeg, téléchargés au besoin dans « outils ». Renvoie (yt-dlp, dossier de ffmpeg) ;
    yt-dlp vaut None si besoin_ytdlp est faux et qu'il n'est pas déjà là (vidéo locale : ffmpeg seul).
    L'accord de l'utilisateur est demandé avant, dans l'interface (voir outils_manquants)."""
    ytdlp = outil_ytdlp()
    if ytdlp is None and besoin_ytdlp:
        ytdlp = DOSSIER_OUTILS / nom_outil("yt-dlp")
        telecharger_fichier(URL_YTDLP, ytdlp, "Téléchargement de yt-dlp", signaler, arret)
        if not WINDOWS:
            ytdlp.chmod(0o755)      # Linux : un fichier téléchargé n'est pas exécutable d'office
    if besoin_ytdlp and outil_deno() is None:
        installer_deno(signaler, arret)
    ffmpeg = dossier_ffmpeg()
    if ffmpeg is None:
        ffmpeg = DOSSIER_OUTILS / "ffmpeg"
        archive = DOSSIER_OUTILS / ("ffmpeg.zip" if WINDOWS else "ffmpeg.tar.xz")
        extraction = DOSSIER_OUTILS / "ffmpeg.extraction"
        try:
            telecharger_fichier(URL_FFMPEG, archive, "Téléchargement de ffmpeg", signaler, arret)
            signaler("Installation de ffmpeg…")
            shutil.rmtree(extraction, ignore_errors=True)
            extraction.mkdir(parents=True)
            if WINDOWS:
                with zipfile.ZipFile(archive) as z:
                    for nom in z.namelist():
                        p = Path(nom)
                        # Seulement bin/ : ffmpeg.exe, ffprobe.exe et leurs DLL (ffplay ne sert à rien)
                        if nom.endswith("/") or len(p.parts) < 2 or p.parts[-2] != "bin" \
                                or p.name.lower() == "ffplay.exe":
                            continue
                        with z.open(nom) as src, open(extraction / p.name, "wb") as dst:
                            shutil.copyfileobj(src, dst, 1 << 20)
            else:
                with tarfile.open(archive, "r:xz") as t:
                    for membre in t.getmembers():
                        p = Path(membre.name)
                        # Seulement bin/ffmpeg et bin/ffprobe (version statique : rien d'autre à prendre)
                        if not membre.isfile() or len(p.parts) < 2 or p.parts[-2] != "bin" \
                                or p.name not in ("ffmpeg", "ffprobe"):
                            continue
                        with t.extractfile(membre) as src, open(extraction / p.name, "wb") as dst:
                            shutil.copyfileobj(src, dst, 1 << 20)
                        (extraction / p.name).chmod(0o755)
            if not (extraction / nom_outil("ffmpeg")).exists():
                raise RuntimeError("archive de ffmpeg inattendue")
            shutil.rmtree(ffmpeg, ignore_errors=True)
            extraction.rename(ffmpeg)
        finally:
            archive.unlink(missing_ok=True)
            shutil.rmtree(extraction, ignore_errors=True)
    return ytdlp, ffmpeg


def arreter_processus(proc):
    """Coupe un outil ET ses enfants. yt-dlp.exe tourne en deux processus (un lanceur, puis le
    vrai yt-dlp) et lance lui-même ffmpeg pour l'assemblage : proc.kill() n'arrête que le lanceur,
    et l'assemblage continuait jusqu'au bout après « Arrêter » (constaté le 04/12/2026).
    Windows : taskkill /T ; Linux : tout le groupe de processus (voir commun.arreter_arbre)."""
    arreter_arbre(proc)


def executer(commande, arret, ligne=None, env=None):
    """Lance un outil (yt-dlp, ffmpeg) et passe chaque ligne de sa sortie à ligne().
    Renvoie (code de retour, lignes)."""
    proc = subprocess.Popen([str(c) for c in commande], stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8",
                            errors="replace", env=env, **options_processus())
    PROCESSUS_EN_COURS.add(proc)

    def guetter():  # « Arrêter » : on coupe l'outil (et ses enfants) sans attendre la ligne suivante
        while proc.poll() is None:
            if arret.wait(0.3):
                arreter_processus(proc)
                return
    threading.Thread(target=guetter, daemon=True).start()
    lignes = []
    try:
        for l in proc.stdout:
            l = l.rstrip("\r\n")
            lignes.append(l)
            if ligne:
                ligne(l)
        proc.wait()
    except BaseException:       # ligne() a renoncé (place insuffisante…) : l'outil ne doit pas continuer seul
        arreter_processus(proc)
        proc.wait()
        raise
    finally:
        proc.stdout.close()
        PROCESSUS_EN_COURS.discard(proc)
    if arret.is_set():
        raise Interrompu
    return proc.returncode, lignes


PREFIXE_COOKIES = "st2000_cookies_"


def effacer_vieux_cookies(age_min=24 * 3600):
    """Au démarrage : copies de cookies laissées par une session coupée net (panne, processus tué).
    Seulement celles de plus d'un jour : une autre fenêtre de l'application peut se servir des récentes."""
    for f in Path(tempfile.gettempdir()).glob(PREFIXE_COOKIES + "*.txt"):
        try:
            if time.time() - f.stat().st_mtime > age_min:
                f.unlink()
        except OSError:
            pass


# YouTube refuse parfois le fichier après avoir donné la page. yt-dlp redemande alors une nouvelle adresse,
# souvent acceptée. Seul ce refus est retenté : un 403 sur la page (vidéo bloquée dans le pays…) est définitif.
ESSAIS_403 = 3
PAUSE_403 = 3       # secondes
RE_REFUS_403 = re.compile(r"unable to download video data\b.*\b403\b", re.I)


def fichier_refuse(lignes):
    """Vrai si le site a refusé d'envoyer le fichier (403) alors que sa page a été lue."""
    return any(l.startswith("ERROR:") and RE_REFUS_403.search(l) for l in lignes)


def telecharger_ytdlp(ytdlp, args, arret, ligne, signaler):
    """executer_ytdlp pour un téléchargement : recommence tout seul quand le site refuse le fichier (403)."""
    for essai in range(1, ESSAIS_403 + 1):
        code, lignes = executer_ytdlp(ytdlp, args, arret, ligne)
        if code == 0 or essai == ESSAIS_403 or not fichier_refuse(lignes):
            return code, lignes
        signaler(f"Refusé par le site : nouvel essai ({essai + 1}/{ESSAIS_403})…")
        if arret.wait(PAUSE_403):
            raise Interrompu
        if essai == 1:      # le nouvel essai peut tomber sur un autre format : ne pas compléter le fichier commencé
            args = ["--no-continue", *args]


def executer_ytdlp(ytdlp, args, arret, ligne=None):
    # PATH : yt-dlp y cherche Deno (à côté de lui, il ne le trouve pas sous Linux)
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1",
               PATH=os.pathsep.join([str(DOSSIER_OUTILS), os.environ.get("PATH", "")]))
    args = list(args)
    copie = None
    if "--cookies" in args:
        # yt-dlp RÉÉCRIT le fichier de cookies en sortie : deux yt-dlp en même temps (analyse + file)
        # pouvaient l'abîmer, et un fichier en lecture seule le faisait finir en erreur après un
        # téléchargement réussi. Chaque lancement travaille donc sur sa propre copie, effacée après
        # (mkstemp : lisible par l'utilisateur seul). L'original n'est jamais modifié.
        k = args.index("--cookies") + 1
        fd, copie = tempfile.mkstemp(prefix=PREFIXE_COOKIES, suffix=".txt")
        os.close(fd)
        try:
            shutil.copyfile(args[k], copie)
        except OSError:
            Path(copie).unlink(missing_ok=True)
            raise RuntimeError("le fichier cookies.txt choisi est introuvable ou illisible : "
                               "choisissez-le de nouveau dans « Connexion ».")
        args[k] = copie
    try:
        return executer([ytdlp, "--encoding", "utf-8", *args], arret, ligne, env)
    finally:
        if copie:
            Path(copie).unlink(missing_ok=True)


# --- 2 et 5 : noms de fichiers ---
# Sous Windows, un chemin complet ne doit pas dépasser 260 caractères (au-delà, Python, yt-dlp et
# ffmpeg échouent). On garde une marge pour « .part », « .f399 », « .fr-forced.srt »…
LIMITE_CHEMIN = 250
# Caractères interdits par Windows (: ? " * | < >) remplacés par yt-dlp sur tous les systèmes :
# sous Linux, un titre « Alien : le retour » posait problème sur un disque NTFS / exFAT ou une
# fois copié sous Windows. (Sous Windows, yt-dlp le fait déjà de lui-même.)
ARGS_NOMS_FICHIERS = ["--windows-filenames"]


def modele_sortie(dossier):
    """Modèle « -o » de yt-dlp : le titre, raccourci pour que le chemin reste valable.
    Windows : en caractères, d'après la longueur du dossier ; Linux : 200 octets (limite 255 par nom)."""
    if not WINDOWS:
        return "%(title).200B.%(ext)s"
    place = LIMITE_CHEMIN - len(str(dossier)) - len("\\.f1234-drc.mp4.part") - 15
    return f"%(title).{max(30, min(150, place))}s.%(ext)s"


def raccourcir(texte, longueur):
    """Coupe un titre à `longueur` caractères, sans laisser d'espace ni de point final."""
    return texte if len(texte) <= longueur else (texte[:longueur].rstrip(" .-_") or texte[:longueur])


def erreur_ytdlp(lignes, connexion=""):
    """Le message d'erreur de yt-dlp, sans le préfixe « ERROR: [site] id: », remplacé par une
    explication claire dans les cas connus (DRM, compte requis, cookies illisibles).
    connexion : nom de la connexion utilisée (« Firefox », « Fichier cookies.txt »…), "" si aucune."""
    # Connexion coupée : yt-dlp écrit « ERROR: », un retour chariot, puis la cause, lue comme une autre ligne
    lignes = re.sub(r"^ERROR:\s*\n+", "ERROR: ", "\n".join(lignes), flags=re.M).split("\n") if lignes else []
    brut = next((re.sub(r"^ERROR:\s*(\[[^\]]+\]\s*[^:]*:\s*)?", "", l).strip()
                 for l in reversed(lignes) if l.startswith("ERROR:")), None)
    if brut is None:
        brut = lignes[-1].strip() if lignes else "erreur inconnue"
    # Seulement les lignes d'erreur : un titre de vidéo (« … Premium … ») ne doit rien déclencher
    erreurs = [l for l in lignes if l.startswith("ERROR:")] or [brut]
    # Les avertissements ne comptent que si l'erreur elle-même ne dit rien (« format indisponible ») :
    # un simple conseil de yt-dlp (« … use --cookies … ») n'est pas la cause d'une page introuvable
    if re.search(r"requested format|no video formats|only images", normaliser(brut)):
        erreurs += [l for l in lignes if l.startswith("WARNING:")]
    journal.noter("Message de yt-dlp", "\n".join([l for l in lignes if l.startswith(("ERROR:", "WARNING:"))] or lignes[-10:]))
    return message_clair("\n".join(erreurs), connexion) or brut


# =====================================================================
# Connexion aux sites qui demandent un compte (cookies)
# =====================================================================
# yt-dlp réutilise la session ouverte dans un navigateur (--cookies-from-browser) ou un fichier
# cookies.txt exporté (--cookies). Aucun mot de passe n'est demandé ni enregistré par l'application.
# Mesuré/constaté en 2026 : sous Windows, Chrome et Edge (et les navigateurs Chromium) chiffrent
# leurs cookies avec une clé liée à leur propre exe (« app-bound encryption », Chrome 127+) : aucun
# autre programme ne peut plus les lire. Firefox les garde lisibles : c'est lui qu'on conseille.
NAVIGATEURS = {"Firefox": "firefox", "Chrome": "chrome", "Edge": "edge", "Brave": "brave",
               "Opera": "opera", "Vivaldi": "vivaldi"}
if not WINDOWS:
    NAVIGATEURS["Chromium"] = "chromium"
CONNEXION_AUCUNE = "Aucune"
CONNEXION_FICHIER = "Fichier cookies.txt…"
CHOIX_CONNEXION = [CONNEXION_AUCUNE, *NAVIGATEURS, CONNEXION_FICHIER]
FICHIER_REGLAGES = dossier_application() / "reglages.json"


def args_connexion(choix, fichier_cookies=None):
    """Arguments yt-dlp de la connexion choisie (liste vide : vidéos publiques seulement)."""
    if choix in NAVIGATEURS:
        return ["--cookies-from-browser", NAVIGATEURS[choix]]
    if choix == CONNEXION_FICHIER and fichier_cookies and Path(fichier_cookies).is_file():
        return ["--cookies", str(fichier_cookies)]
    return []


_verrou_reglages = threading.Lock()     # un fil de travail et l'interface peuvent les écrire en même temps


def lire_reglages():
    """Réglages gardés d'une session à l'autre (dict vide si absents ou illisibles)."""
    try:
        with open(FICHIER_REGLAGES, encoding="utf-8") as f:
            reglages = json.load(f)
        return reglages if isinstance(reglages, dict) else {}
    except (OSError, ValueError):
        return {}


def ecrire_reglages(**valeurs):
    """Met à jour les réglages gardés. Silencieux si le dossier n'est pas modifiable."""
    with _verrou_reglages:
        reglages = lire_reglages()
        reglages.update(valeurs)
        try:
            with open(FICHIER_REGLAGES, "w", encoding="utf-8") as f:
                json.dump(reglages, f, ensure_ascii=False, indent=2)
        except OSError:
            pass


class MiseAJourYtdlp:
    """Quand chercher une nouvelle version de yt-dlp : une fois par jour, pas à chaque lancement. Une
    fois de plus après un échec : c'est souvent un site qui a changé, corrigé par la dernière version."""

    def __init__(self):
        self.essayee = False        # déjà cherchée depuis le lancement (même sans succès : hors ligne…)
        self.apres_echec = False    # la recherche supplémentaire a déjà été accordée

    def a_faire(self):
        return not self.essayee and normaliser(lire_reglages().get("ytdlp_verifie")) != self._aujourdhui()

    def chercher(self, ytdlp, arret):
        self.essayee = True
        try:
            if executer_ytdlp(ytdlp, ["-U"], arret)[0] == 0:
                self.noter_faite()
        except Interrompu:
            self.essayee = False
            raise
        except Exception as e:      # on garde la version présente
            journal.noter("Mise à jour de yt-dlp", e)

    def noter_faite(self):
        self.essayee = True
        ecrire_reglages(ytdlp_verifie=self._aujourdhui())

    def noter_echec(self):
        """Un téléchargement ou une analyse a échoué : la prochaine tentative cherchera une mise à jour."""
        if not self.apres_echec:
            self.apres_echec, self.essayee = True, False
            ecrire_reglages(ytdlp_verifie="")

    @staticmethod
    def _aujourdhui():
        return time.strftime("%d/%m/%Y")


# Début d'une ligne d'erreur : « ERROR: [youtube] aDrMx42: ». Ni lui ni les adresses ne disent la cause,
# mais ils peuvent contenir « drm », « account », « premium »…
RE_DEBUT_ERREUR = re.compile(r"^(?:ERROR|WARNING):\s*(?:\[[^\]]+\]\s*(?:\S+:\s)?)?", re.M)
RE_ADRESSE = re.compile(r"(?:https?://|www\.)\S+", re.I)
# Tournures par lesquelles un site demande vraiment un compte ou un abonnement
RE_COMPTE = re.compile(
    r"\bsign(?:ed)?[ -]?in\b|\blog(?:ged)?[ -]?in\b|--cookies|registered users|members?[- ]only"
    r"|\b(?:available|only|reserved)\b.{0,40}\b(?:members|subscribers|premium)\b"
    r"|\bprivate video\b|\bvideo is private\b|\bsubscribers?[- ]only\b|\bsubscribe to\b|\bsubscription\b"
    r"|\bpremium (?:members?|subscribers?|account|content|video)|\bauthentication (?:is )?(?:required|needed)"
    r"|\brequires? (?:an? )?(?:authentication|account|payment)|\baccount (?:is )?(?:required|needed)|\bneed an account")


def message_clair(texte, connexion=""):
    """Explication en français d'une erreur connue de yt-dlp, ou None. texte : ses lignes d'erreur."""
    t = normaliser(RE_ADRESSE.sub(" ", RE_DEBUT_ERREUR.sub("", texte)))
    nav = connexion if connexion in NAVIGATEURS else "le navigateur"
    if "no space left" in t or "not enough space" in t:
        return "le disque est plein. Libérez de la place, puis réessayez."
    if re.search(r"\bdrm\b", t):
        return ("cette vidéo est protégée contre la copie (DRM) : elle ne peut pas être téléchargée, "
                "même avec un compte.")
    if "could not copy" in t and "cookie" in t:
        return (f"impossible de lire les cookies de {nav} : fermez-le complètement (toutes ses fenêtres, "
                "et l'icône près de l'horloge), puis réessayez.")
    if "dpapi" in t or "10927" in t or "app-bound" in t or "app bound" in t or ("decrypt" in t and "cookie" in t):
        return (f"{nav} chiffre ses cookies et ne les laisse plus lire aux autres programmes. Connectez-vous "
                "au site dans Firefox et choisissez « Firefox » dans « Connexion », ou utilisez un fichier "
                "cookies.txt.")
    if "could not find" in t and "cookies database" in t:
        return f"aucun profil {nav} trouvé sur ce PC : choisissez un autre navigateur dans « Connexion »."
    if "cookies file" in t or ("netscape" in t and "cookie" in t):
        return "le fichier cookies.txt choisi est illisible : exportez-le de nouveau (format Netscape)."
    if re.search(r"not a (?:ro)?bot\b", t):     # YouTube : une protection du site, pas une vidéo réservée
        if connexion and connexion != CONNEXION_AUCUNE:
            return (f"le site soupçonne un robot, malgré la connexion « {connexion} » : ouvrez une vidéo du site "
                    "dans votre navigateur pour vérifier que vous y êtes connecté, ou réessayez plus tard.")
        return ("le site soupçonne un robot (trop de demandes depuis votre connexion Internet) : réessayez plus "
                "tard, ou choisissez dans « Connexion » un navigateur où vous êtes connecté à ce site.")
    if RE_COMPTE.search(t) and "http error 404" not in t:     # page introuvable : le compte n'y est pour rien
        if connexion and connexion != CONNEXION_AUCUNE:
            return (f"cette vidéo demande un compte, et la connexion « {connexion} » ne suffit pas : vérifiez "
                    "que vous êtes bien connecté au site (et que votre compte a accès à cette vidéo).")
        return ("cette vidéo demande un compte : connectez-vous au site dans votre navigateur, puis "
                "choisissez ce navigateur dans « Connexion » (en haut de l'onglet).")
    if RE_REFUS_403.search(t):
        conseil = ("" if connexion and connexion != CONNEXION_AUCUNE else
                   " Si cela continue, connectez-vous au site dans Firefox et choisissez « Firefox » dans « Connexion ».")
        return ("le site a refusé d'envoyer le fichier (erreur 403), malgré plusieurs essais. C'est souvent "
                f"passager : réessayez dans quelques minutes.{conseil}")
    return None


def nom_langue(code):
    base = langue_courte(code).split("-")[0].lower()
    return NOMS_LANGUES.get(base, code or "")


def libelle_audio(f):
    m = re.search(r"audio_\d+-(.+)$", f.get("format_id") or "")
    if m:  # Arte : « italien__VO_ » = nom de la piste, espaces et parenthèses remplacés par _
        nom = " ".join(m.group(1).replace("_", " ").split())
    else:
        nom = f.get("format_note") or ""
    langue = nom_langue(f.get("language"))
    if langue and langue.lower() not in nom.lower():
        nom = f"{langue} · {nom}" if nom else langue
    nom = nom or f.get("format_id") or "?"
    return nom[0].upper() + nom[1:]


def libelle_sous_titres(code, pistes):
    base, _, precision = code.partition("-")
    nom = nom_langue(base)
    precision = PRECISIONS_SOUS_TITRES.get(precision.lower(), precision)
    nom = f"{nom} ({precision})" if precision else nom
    titre = next((p.get("name") for p in pistes if p.get("name")), None)
    return f"{nom} — {titre}" if titre and titre.lower() != nom.lower() else nom


@dataclass
class PisteAudio:
    libelle: str
    format_id: str
    langue: str = ""    # code donné par le site (« it », « fr »…)


def cle_adresse_sous_titre(url):
    """Ce qui distingue deux fichiers de sous-titres. En général le nom du fichier (Arte, voir
    pistes_disponibles). Mais YouTube sert toutes les langues par la même adresse « …/timedtext »,
    la langue étant dans les paramètres : sans eux, toutes les pistes passaient pour des doublons
    de la première (constaté le 07/12/2026 : seule la piste arabe restait)."""
    chemin, _, parametres = url.partition("?")
    nom = chemin.rsplit("/", 1)[-1]
    return nom if "." in nom else f"{nom}?{parametres}"


def pistes_disponibles(info):
    """Ce que propose la vidéo : pistes audio (la VO d'abord, puis celle que le site met par
    défaut), qualités, sous-titres [(code, libellé)], et la piste à cocher d'office."""
    defaut = set((info.get("format_id") or "").split("+"))
    audios = {}   # libellé -> format (le meilleur débit pour un même libellé)
    hauteurs = set()
    for f in info.get("formats") or []:
        if f.get("ext") == "mhtml":   # vignettes (« storyboards »)
            continue
        if f.get("vcodec") == "none" and f.get("acodec") != "none":
            lib = libelle_audio(f)
            garde = audios.get(lib)
            if garde is None or (f.get("tbr") or f.get("abr") or 0) > (garde.get("tbr") or garde.get("abr") or 0):
                audios[lib] = f
        elif f.get("vcodec") not in (None, "none") and f.get("height"):
            # Le plus petit côté : une vidéo verticale 1080×1920 est du 1080p
            hauteurs.add(min(f["height"], f.get("width") or f["height"]))
    liste = [PisteAudio(lib, f["format_id"], f.get("language") or "") for lib, f in audios.items()]
    liste.sort(key=lambda a: (not RE_VO.search(a.libelle), a.format_id not in defaut))
    proposee = liste[0] if liste else None
    # Sur Arte, la piste « it » (sous-titres forcés de la VO) pointe vers le même fichier que
    # « fr » (VOSTF complets), servi par un autre serveur (cmafhlssub au lieu de cmafhls) :
    # constaté le 30/11/2026. On compare donc les noms de fichier, pas les adresses entières.
    sous_titres, adresses = [], set()
    for code, pistes in (info.get("subtitles") or {}).items():
        adresse = next((cle_adresse_sous_titre(p["url"]) for p in pistes if p.get("url")), None)
        if code in ("live_chat", "danmaku") or (adresse and adresse in adresses):
            continue
        adresses.add(adresse)
        sous_titres.append((code, libelle_sous_titres(code, pistes)))
    # Puis les sous-titres automatiques (reconnaissance vocale et traductions de YouTube) :
    # après les vrais, et jamais pour une langue qui a déjà une vraie piste
    sous_titres += sous_titres_automatiques(info, set(info.get("subtitles") or {}))
    return liste, sorted(hauteurs, reverse=True), sous_titres, proposee


def est_auto(libelle):
    """Vrai pour une piste de sous-titres automatique (libellé finissant par « (auto) »)."""
    return (libelle or "").endswith(MARQUE_AUTO)


def sous_titres_automatiques(info, deja):
    """Sous-titres automatiques de la vidéo [(code, libellé « … (auto) »)], une piste au plus par
    langue, et aucune pour une langue qui a déjà une vraie piste (deja : codes des vraies pistes).
    Ordre : la langue parlée dans la vidéo, puis le français, puis l'ordre alphabétique.
    YouTube traduit chaque vraie piste dans une centaine de langues (code « fr-ar » : français
    traduit de la piste arabe ; yt-dlp ne les donne qu'avec --write-auto-subs) : avec 40 vraies
    pistes, cela fait 4000 choix. On garde une seule source par langue : la vraie piste dans la
    langue de la vidéo, sinon la première vraie piste, sinon la reconnaissance vocale."""
    auto = info.get("automatic_captions") or {}
    bases_reelles = {normaliser(c.partition("-")[0]) for c in deja}
    # yt-dlp donne la langue parlée deux fois : « ar » et « ar-orig » (même contenu)
    originales = {code[:-len("-orig")] for code in auto if code.endswith("-orig")}
    langue_video = normaliser((info.get("language") or "").partition("-")[0])
    ordre_sources = list(deja)

    def rang_source(code):
        """Plus petit = meilleure source pour cette langue."""
        source = code.partition("-")[2]
        if source in deja:      # traduction d'une vraie piste : écrite par un humain, puis traduite
            return (normaliser(source.partition("-")[0]) != langue_video, ordre_sources.index(source))
        return (True, len(ordre_sources))   # reconnaissance vocale (ou sa traduction)

    meilleures = {}     # langue -> code retenu
    for code in auto:
        if code in ("live_chat", "danmaku") or code in deja or code.endswith("-orig"):
            continue
        base = normaliser(code.partition("-")[0])
        if base in bases_reelles:
            continue    # une vraie piste existe dans cette langue : elle est toujours meilleure
        garde = meilleures.get(base)
        if garde is None or rang_source(code) < rang_source(garde):
            meilleures[base] = code

    def ordre(code):
        base = normaliser(code.partition("-")[0])
        return (code not in originales, base != LANGUE_UTILISATEUR, normaliser(nom_langue(base)))

    resultat = []
    for code in sorted(meilleures.values(), key=ordre):
        base, _, source = code.partition("-")
        if source in deja:
            libelle = f"{nom_langue(base)} (traduit de : {nom_langue(source).lower()})"
        else:
            libelle = libelle_sous_titres(code, [])
        if code in originales:
            libelle += " — langue de la vidéo"
        resultat.append((code, libelle + MARQUE_AUTO))
    return resultat


# Infos de la page écrites dans le fichier par yt-dlp : titre, résumé, adresse d'origine, série /
# saison / épisode, chapitres. La date écrite par défaut est celle de la mise en ligne : si le site
# donne l'année de sortie (release_year), elle la remplace et va aussi dans DATE_RELEASED, d'où le
# nom « Titre (Année) ». Sinon (Arte, YouTube le plus souvent) : pas d'année.
# La miniature est à demander en plus : intégrée au MP3, ou jointe au MKV par assembler_mkv.
ARGS_INFOS_YTDLP = ["--embed-metadata", "--embed-chapters",
                    "--parse-metadata", r"release_year:(?P<meta_date>\d{4})",
                    "--parse-metadata", r"release_year:(?P<meta_date_released>\d{4})"]


def selection_formats(audio_ids):
    """Format yt-dlp : la vidéo + les pistes audio choisies, avec un repli sur le fichier tout fait."""
    return f"bv*+{'+'.join(audio_ids) if audio_ids else 'ba'}/b"


def tri_formats(hauteur):
    """Tri « -S » de yt-dlp : la résolution D'ABORD (avec le codec en tête, la 4K, qui n'existe souvent
    qu'en VP9 / AV1, n'était jamais prise), puis H.264 à résolution égale (lu partout).
    « res » est le plus petit côté : une vidéo verticale est bien traitée. « res:1080 » : la meilleure
    jusqu'à 1080p, sinon la plus petite au-dessus."""
    return f"res:{hauteur},vcodec:h264" if hauteur else "res,vcodec:h264"


def code_iso3(code):
    return CODES_ISO3.get((code or "").split("-")[0].lower(), "")


def sous_titre_par_defaut(langue_audio, codes):
    """Rang de la piste de sous-titres à afficher d'office, ou None.
    VO avec des sous-titres d'une autre langue : les sous-titres complets. Audio dans la langue
    des sous-titres : seulement les « forcés » (panneaux, passages en langue étrangère)."""
    base = (langue_audio or "").split("-")[0].lower()
    for k, code in enumerate(codes):
        b, _, precision = code.partition("-")
        if b.lower() == base and precision.lower() == "forced":
            return k
    if any(c.partition("-")[0].lower() == base for c in codes):
        return None     # on comprend déjà la langue : pas de sous-titres d'office
    complets = [k for k, code in enumerate(codes) if not code.partition("-")[2]]
    # Le français d'abord (la langue de l'application), sinon les premiers complets venus
    return next((k for k in complets if codes[k].lower() == LANGUE_UTILISATEUR), complets[0] if complets else None)


def encodeurs_disponibles(ffmpeg, arret):
    """Encodeurs HEVC qui marchent vraiment ici : ffmpeg les liste tous (NVIDIA, Intel, AMD…)
    même sans la carte correspondante, on encode donc une seconde d'image de test avec chacun."""
    marchent = []
    for cle in ENCODEURS_HEVC:
        test = [ffmpeg / nom_outil("ffmpeg"), "-hide_banner", "-nostdin", "-loglevel", "error", "-f", "lavfi",
                "-i", "testsrc2=size=1280x720:rate=25", "-t", "1", *ENCODEURS_HEVC[cle]["args"](NIVEAU_DEFAUT),
                "-f", "null", "-"]
        try:
            code, lignes = executer(test, arret)
        except OSError:
            continue
        if code == 0 and not any("Nothing was written" in l for l in lignes):
            marchent.append(cle)
    return marchent


def encodeur_auto(encodeurs):
    """Le mode automatique : le premier disponible dans l'ordre de préférence de ENCODEURS_HEVC."""
    return encodeurs[0] if encodeurs else None


def sonder_video(ffmpeg, video, arret):
    """(nombre de pistes audio, durée en secondes, images par seconde de la vidéo) d'un fichier
    vidéo ; (-1, 0, 0) s'il est illisible. Une valeur inconnue vaut 0."""
    sonde = [ffmpeg / nom_outil("ffprobe"), "-v", "error",
             "-show_entries", "stream=codec_type,avg_frame_rate:format=duration", "-of", "default=nw=1", video]
    code, lignes = executer(sonde, arret)
    if code != 0:
        return -1, 0.0, 0.0
    nb_audio, type_flux, ips = 0, "", 0.0
    for l in lignes:
        cle, _, valeur = l.strip().partition("=")
        if cle == "codec_type":
            type_flux = valeur
            nb_audio += valeur == "audio"
        elif cle == "avg_frame_rate" and type_flux == "video" and not ips:
            num, _, den = valeur.partition("/")
            try:
                ips = float(num) / float(den or 1)
            except (ValueError, ZeroDivisionError):
                pass
    duree = next((l.split("=", 1)[1] for l in lignes if l.startswith("duration=")), "0")
    try:
        return nb_audio, float(duree), ips
    except ValueError:
        return nb_audio, 0.0, ips


def erreur_ffmpeg(lignes):
    """La cause donnée par ffmpeg. Un disque plein est annoncé dans une ligne parmi d'autres."""
    journal.noter("Message de ffmpeg", "\n".join(lignes[-15:]))
    for l in lignes:
        if "no space left" in normaliser(l) or "not enough space" in normaliser(l):
            return "le disque est plein. Libérez de la place, puis réessayez."
    return lignes[-1] if lignes else "erreur de ffmpeg"


def suiveur_progression(duree, ips, avancement):
    """Lecteur des blocs « -progress » de ffmpeg qui appelle avancement(fraction, vitesse,
    secondes restantes). duree (s) et ips (images par seconde) : 0 si inconnus."""
    images = duree * ips      # nombre d'images de la vidéo (0 si inconnu)

    # Avancement compté en IMAGES vidéo encodées (frame=, fps=), pas avec out_time_us : ce
    # dernier suit la piste la plus avancée, et les sous-titres et l'audio, simplement copiés,
    # arrivent presque à la fin du film dès le début. Constaté le 01/12/2026 : barre bloquée
    # à 99,3 % pendant tout l'encodage d'un film de 1 h 34 (6 SRT, dernier à 01:34:11).
    def suivre(l):      # un bloc de « -progress » : frame=…, fps=…, out_time_us=…, speed=…, progress=…
        cle, _, valeur = l.partition("=")
        try:
            if cle in ("frame", "fps", "out_time_us"):
                setattr(suivre, cle, float(valeur))
        except ValueError:
            return
        if cle != "progress" or not avancement:
            return
        if images and suivre.frame:
            fait = min(1.0, suivre.frame / images)
            reste = (images - suivre.frame) / suivre.fps if suivre.fps > 0 else None
            vitesse = f"{suivre.fps / ips:.2f}x" if suivre.fps > 0 else ""
        elif duree:     # cadence inconnue : repli sur l'heure de sortie (moins fiable)
            fait, reste, vitesse = min(1.0, suivre.out_time_us / 1e6 / duree), None, ""
        else:
            return
        avancement(fait, vitesse, reste)
    suivre.frame = suivre.fps = suivre.out_time_us = 0.0
    return suivre


def options_sous_titres(sous_titres, premier, defaut):
    """Arguments ffmpeg : langue, nom et drapeaux des SRT ajoutés [(chemin, code, libellé)].
    premier : rang du premier dans le MKV ; defaut : celui affiché d'office (rang dans la liste, ou None)."""
    options = []
    for k, (_, code_st, libelle) in enumerate(sous_titres):
        n = premier + k
        if code_iso3(code_st):
            options += [f"-metadata:s:s:{n}", f"language={code_iso3(code_st)}"]
        drapeaux = []
        if k == defaut:
            drapeaux.append("default")
        if code_st.partition("-")[2].lower() == "forced":
            drapeaux.append("forced")
        options += [f"-metadata:s:s:{n}", f"title={libelle}", f"-disposition:s:{n}", "+".join(drapeaux) or "0"]
    return options


def ecrire_mkv(cmd, provisoire, source, arret, encodage, duree, ips, avancement):
    """Lance ffmpeg vers le fichier `provisoire`. encodage : la vidéo est recompressée (sinon copiée).
    Renvoie False si la recompression ne fait pas gagner assez sur `source` : rien n'est gardé."""
    cmd = [*cmd, *(encodage or [])]
    if avancement:      # aussi en simple copie : sur un gros fichier, elle dure assez pour être suivie
        cmd += ["-progress", "pipe:1", "-nostats"]
    code, lignes = executer([*cmd, provisoire], arret, suiveur_progression(duree, ips, avancement) if avancement else None)
    if code != 0 or not provisoire.exists():
        raise RuntimeError(erreur_ffmpeg([l for l in lignes if "=" not in l] or lignes))
    if encodage and provisoire.stat().st_size > GAIN_MINIMAL * source.stat().st_size:
        provisoire.unlink()     # source déjà très compressée
        return False
    return True


def assembler_mkv(ffmpeg, video, audios, sous_titres, arret, encodage=None, avancement=None, info=None,
                  pochette=None):
    """Réécrit le MKV : chaque piste audio reçoit sa langue et son nom, la première est seule
    « par défaut » ; les SRT [(chemin, code, libellé)] y sont ajoutés. Sans ça, yt-dlp laisse des
    pistes audio sans nom et toutes « par défaut ».
    encodage (arguments ffmpeg, voir ENCODEURS_HEVC) : la vidéo est en plus recompressée. L'audio et
    les sous-titres sont toujours copiés. avancement(fraction, vitesse, secondes restantes) suit le
    travail, recompression ou simple copie ; info(texte) annonce une nouvelle étape.
    pochette : image JPEG jointe au MKV (miniature de la page), ou None.
    Renvoie True si la vidéo recompressée a été gardée, False sinon (pas assez de gain)."""
    verifier_place(video.parent, video.stat().st_size)      # le MKV est écrit à côté avant de remplacer l'autre
    nb_audio, duree, ips = sonder_video(ffmpeg, video, arret)
    provisoire = video.with_name(video.stem + ".assemblage.mkv")
    cmd = [ffmpeg / nom_outil("ffmpeg"), "-hide_banner", "-nostdin", "-y", "-loglevel", "error", "-i", video]
    for chemin, _, _ in sous_titres:
        cmd += ["-i", chemin]
    cmd += ["-map", "0:v?", "-map", "0:a?"]
    for k in range(len(sous_titres)):
        cmd += ["-map", f"{k + 1}:0"]
    cmd += ["-c", "copy"]
    if pochette is not None and Path(pochette).exists():
        # Miniature de la page jointe au MKV (pièce jointe « cover.jpg » : Kodi, Jellyfin, Plex et
        # l'explorateur l'affichent). Jointe ici et non par yt-dlp : ffmpeg relit une pochette
        # jointe comme une piste vidéo et la recopiait en vraie piste vidéo d'une image.
        cmd += ["-attach", pochette, "-metadata:s:t:0", "mimetype=image/jpeg",
                "-metadata:s:t:0", "filename=cover.jpg"]
    if nb_audio == len(audios):     # sinon (repli sur une piste unique) : on ne devine pas
        for k, a in enumerate(audios):
            if code_iso3(a.langue):
                cmd += [f"-metadata:s:a:{k}", f"language={code_iso3(a.langue)}"]
            cmd += [f"-metadata:s:a:{k}", f"title={a.libelle}",
                    f"-disposition:a:{k}", "default" if k == 0 else "0"]
    defaut = sous_titre_par_defaut(audios[0].langue if audios else "", [c for _, c, _ in sous_titres])
    cmd += options_sous_titres(sous_titres, 0, defaut)
    try:
        if not ecrire_mkv(cmd, provisoire, video, arret, encodage, duree, ips, avancement):
            if info:
                info("Compression inutile ici (gain trop faible) : finalisation de la vidéo d'origine…")
            return assembler_mkv(ffmpeg, video, audios, sous_titres, arret, avancement=avancement, pochette=pochette)
        provisoire.replace(video)
        return bool(encodage)
    finally:
        provisoire.unlink(missing_ok=True)


# =====================================================================
# Vidéo déjà sur le disque : intégrer des SRT, recompresser
# =====================================================================
# Le fichier d'origine n'est JAMAIS modifié : le résultat est un nouveau MKV à côté.
# Les pistes déjà présentes (audio, sous-titres, polices jointes, chapitres) sont gardées telles quelles.
# Langue d'une piste de MKV : ici « fin » et « dan » sont sans ambiguïté
LANGUES_MKV = NOMS_ISO3 | {"fin": "fi", "dan": "da"}

# Sous-titres qu'un MKV ne sait pas contenir tels quels (MP4 : mov_text) : convertis en SRT
SOUS_TITRES_A_CONVERTIR = {"mov_text"}


@dataclass
class PisteLocale:
    genre: str          # "video", "audio", "subtitle"
    codec: str = ""
    langue: str = ""    # code à 2 lettres si reconnu, sinon le code tel quel (« und » = inconnu)
    titre: str = ""
    defaut: bool = False
    force: bool = False
    hauteur: int = 0
    largeur: int = 0
    ips: float = 0.0


@dataclass
class InfosVideo:
    duree: float = 0.0
    taille: int = 0
    pistes: list = None
    annee: str = ""     # année de sortie (tag DATE_RELEASED ou YEAR du fichier), "" si inconnue

    def de_genre(self, genre):
        return [p for p in self.pistes if p.genre == genre]

    @property
    def video(self):
        return next(iter(self.de_genre("video")), None)

    @property
    def ips(self):
        return self.video.ips if self.video else 0.0

    def langue_audio(self):
        """Langue de la piste audio jouée d'office (la première si aucune ne l'est)."""
        audios = self.de_genre("audio")
        piste = next((a for a in audios if a.defaut), audios[0] if audios else None)
        return piste.langue if piste and piste.langue != "und" else ""


def analyser_video_locale(ffmpeg, video, arret):
    """InfosVideo d'un fichier vidéo (ffprobe). Lève RuntimeError s'il est illisible."""
    sonde = [ffmpeg / nom_outil("ffprobe"), "-v", "error",
             "-show_entries", "stream=index,codec_type,codec_name,width,height,avg_frame_rate"
                              ":stream_tags=language,title:stream_disposition=default,forced,attached_pic"
                              ":format=duration,size:format_tags=date_released,year,date",
             "-of", "default=nw=1", video]
    code, lignes = executer(sonde, arret)
    if code != 0:
        raise RuntimeError(f"fichier illisible ({lignes[-1].strip() if lignes else 'erreur de ffprobe'})")
    infos, piste, image_jointe = InfosVideo(pistes=[]), None, False

    def ranger():
        if piste is not None and piste.genre in ("video", "audio", "subtitle") and not image_jointe:
            infos.pistes.append(piste)

    for l in lignes:
        cle, _, valeur = l.strip().partition("=")
        if cle == "index":      # début d'une nouvelle piste
            ranger()
            piste, image_jointe = PisteLocale(genre=""), False
        elif piste is None and normaliser(cle) in ("tag:date_released", "tag:year"):
            infos.annee = infos.annee or annee_valide(valeur)   # tags du fichier, après ses pistes
        elif piste is None and normaliser(cle) == "tag:date" and re.fullmatch(r"\d{4}", normaliser(valeur)):
            # DATE réduite à une année : celle de sortie (yt-dlp y met sinon la date complète de mise
            # en ligne, AAAAMMJJ, qu'on ignore). Le MP4 ne garde pas DATE_RELEASED, seulement DATE.
            infos.annee = infos.annee or annee_valide(valeur)
        elif piste is None:
            if cle == "duration":
                try:
                    infos.duree = float(valeur)
                except ValueError:
                    pass
            elif cle == "size":
                infos.taille = int(valeur) if valeur.isdigit() else 0
        elif cle == "codec_type":
            piste.genre = valeur
        elif cle == "codec_name":
            piste.codec = valeur
        elif cle == "height" and valeur.isdigit():
            piste.hauteur = int(valeur)
        elif cle == "width" and valeur.isdigit():
            piste.largeur = int(valeur)
        elif cle == "avg_frame_rate":
            num, _, den = valeur.partition("/")
            try:
                piste.ips = float(num) / float(den or 1)
            except (ValueError, ZeroDivisionError):
                pass
        elif cle == "TAG:language":
            piste.langue = LANGUES_MKV.get(valeur.lower(), valeur.lower())
        elif cle == "TAG:title":
            piste.titre = valeur
        elif cle == "DISPOSITION:default":
            piste.defaut = valeur == "1"
        elif cle == "DISPOSITION:forced":
            piste.force = valeur == "1"
        elif cle == "DISPOSITION:attached_pic":
            image_jointe = valeur == "1"    # jaquette d'un MP4 : pas une vraie piste vidéo
        elif cle in ("duration", "size"):   # les lignes du format arrivent après les pistes
            ranger()
            piste = None
            if cle == "duration":
                try:
                    infos.duree = float(valeur)
                except ValueError:
                    pass
            else:
                infos.taille = int(valeur) if valeur.isdigit() else 0
    ranger()
    if not infos.video:
        raise RuntimeError("aucune piste vidéo dans ce fichier.")
    return infos


def code_srt(srt, video):
    """Langue d'un SRT d'après son nom : « film.fr.srt », « film.fr-forced.srt »,
    « film.en_recalé.srt » → fr, fr-forced, en. Chaîne vide si rien de reconnaissable."""
    nom = normaliser(Path(srt).stem)
    base = normaliser(base_video(Path(video).stem))
    reste = nom[len(base):] if nom.startswith(base) else nom
    for morceau in reversed([m for m in re.split(r"[.\s]", reste) if m]):
        morceau = morceau.split("_")[0]      # « fr_recalé » → « fr »
        langue, _, precision = morceau.partition("-")
        if langue in NOMS_LANGUES or langue in CODES_ISO3 or langue in NOMS_ISO3:
            return langue_courte(morceau)       # « film.eng.srt » → « en »
    return ""


def srt_a_cote(video):
    """Les SRT du dossier qui vont avec la vidéo (voir commun.va_avec), sauf ceux qui vont encore mieux
    avec une autre vidéo du dossier."""
    video = Path(video)
    base = base_video(video.stem)
    try:
        fichiers = sorted(video.parent.iterdir())
    except OSError:
        return []
    resultat = []
    for p in fichiers:
        if p.suffix.lower() == ".srt" and va_avec(p.stem, base):
            meilleure = video_du_srt(p, fichiers)
            if meilleure is None or len(base_video(meilleure.stem)) <= len(base):
                resultat.append(p)
    return resultat


def libelle_srt(srt, video):
    """(code de langue, libellé de piste) proposés pour un SRT à intégrer."""
    code = code_srt(srt, video)
    if code:
        return code, libelle_sous_titres(code, [])
    return "", Path(srt).stem


# --- Nom des vidéos : « Titre.résolution.codec.langue[.SUBTITLE].mkv » (voir commun.py) ---
# Mots qui, dans un nom de fichier, ne font plus partie du titre (noms « à la scène » compris)
MOTS_TECHNIQUES = {"4k", "uhd", "x264", "h264", "x265", "h265", "hevc", "av1", "vp9", "xvid", "divx", "mpeg2",
                   "multi", "french", "truefrench", "vostfr", "vff", "vfq", "vf", "vo", "subfrench", "bluray",
                   "bdrip", "brrip", "webrip", "web-dl", "webdl", "web", "hdtv", "dvdrip", "hdlight", "10bit",
                   ETIQUETTE_SOUS_TITRES.lower()}
RE_RESOLUTION = re.compile(r"^\d{3,4}p$", re.I)
NOMS_CODECS = {"h264": "H264", "hevc": "HEVC", "av1": "AV1", "vp9": "VP9", "mpeg4": "XVID",
               "mpeg2video": "MPEG2", "vc1": "VC1"}


def titre_video(stem):
    """Le titre seul, d'après un nom de fichier : « La Chimère.1080p.H264.IT » → « La Chimère »,
    « Impossible.2025.1080p.french.xvid » → « Impossible.2025 ». Sans mot technique : tout le nom."""
    morceaux = base_video(stem).split(".")
    for k, m in enumerate(morceaux):
        if k > 0 and (RE_RESOLUTION.match(m) or m.lower() in MOTS_TECHNIQUES):
            return ".".join(morceaux[:k]).strip(" .-_") or stem
    return ".".join(morceaux)


RE_ANNEE_DANS_TITRE = re.compile(r"(?:[.(\[])(?:19|20)\d{2}[)\]]?$")    # « Film (1999) », « Film.1999 »


def annee_valide(texte):
    """« 2023 », « 2023-05-12 », « 20230512 » → « 2023 » ; "" si ce n'est pas une année plausible."""
    m = re.match(r"\s*((?:18|19|20)\d{2})", normaliser(texte or ""))
    return m.group(1) if m else ""


def titre_avec_annee(titre, annee):
    """« La Chimère » + 2023 → « La Chimère (2023) » (format reconnu par Plex, Jellyfin, Kodi).
    Sans année connue, ou si le titre la porte déjà, il reste tel quel."""
    # « Blade Runner 2049 » (2017) prend son année ; « Impossible 2025 » (2025) l'a déjà
    if not annee or RE_ANNEE_DANS_TITRE.search(titre.strip()) or re.search(rf"\b{annee}$", titre.strip()):
        return titre
    return f"{titre} ({annee})"


def etiquette_resolution(largeur, hauteur):
    """1080p pour un 1920×800 (format cinéma) comme pour un 1920×1080 : la largeur compte d'abord."""
    if largeur and hauteur > largeur:       # vidéo verticale (téléphone) : 1080×1920 est du 1080p
        largeur, hauteur = hauteur, largeur
    for mini_l, mini_h, nom in ((3200, 1800, "2160p"), (2200, 1300, "1440p"), (1700, 950, "1080p"),
                                (1100, 650, "720p")):
        if largeur >= mini_l or hauteur >= mini_h:
            return nom
    return f"{hauteur}p" if hauteur else ""


def etiquette_langue(infos):
    """FR, IT… (langue de l'audio, toutes pistes confondues), MULTI si elles diffèrent, rien si inconnue.
    Une piste sans langue (« und » : commentaire, audiodescription…) ne compte pas."""
    langues = {a.langue for a in infos.de_genre("audio")} - {"", "und"}
    if len(langues) > 1:
        return "MULTI"
    return next(iter(langues), "").upper()


def nom_video(dossier, titre, infos, codec=None, sous_titres=None, eviter=None, extension=".mkv"):
    """Chemin « Titre.1080p.H264.IT[.SUBTITLE].mkv » libre dans `dossier` (« ….2.mkv » si pris).
    codec : celui qu'aura la vidéo s'il change (recompression) ; sous_titres : le MKV en contiendra-t-il
    (par défaut : ceux de `infos`) ; eviter : le fichier qu'on renomme (il peut garder son nom)."""
    v = infos.video
    morceaux = [titre, etiquette_resolution(v.largeur, v.hauteur) if v else "",
                NOMS_CODECS.get(codec or (v.codec if v else ""), (codec or (v.codec if v else "")).upper()),
                etiquette_langue(infos)]
    if sous_titres if sous_titres is not None else bool(infos.de_genre("subtitle")):
        morceaux.append(ETIQUETTE_SOUS_TITRES)
    debut = ".".join(m for m in morceaux if m)
    n = 1
    while True:
        candidat = Path(dossier) / f"{debut}{'' if n == 1 else f'.{n}'}{extension}"
        if eviter is not None and os.path.normcase(candidat) == os.path.normcase(eviter):
            return candidat
        if not candidat.exists():
            return candidat
        n += 1


def chemin_resultat_local(video, infos, compresse, nb_ajoutes):
    """Nom du MKV produit à partir d'une vidéo locale (jamais un fichier existant, ni l'original)."""
    video = Path(video)
    return nom_video(video.parent, titre_avec_annee(titre_video(video.stem), infos.annee), infos,
                     codec="hevc" if compresse else None,
                     sous_titres=bool(nb_ajoutes or infos.de_genre("subtitle")))


def nom_dossier_film(titre, longueur=120):
    """Nom de dossier valable sous Windows (pas de point ni d'espace final, pas de nom réservé)."""
    nom = " ".join(re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", titre).split()).strip(" .")
    if not nom or nom.split(".")[0].upper() in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                                                *(f"LPT{i}" for i in range(1, 10))}:
        nom = f"{nom} (film)".strip()
    return nom[:longueur].strip(" .")


PREFIXE_CHANTIER = "_telechargement_"


def creer_chantier(dossier):
    """Sous-dossier provisoire où yt-dlp travaille. Tout y reste jusqu'à la fin : un arrêt n'a qu'à
    l'effacer (miniature et sous-titres compris), et rien de ce que contient déjà `dossier` n'est touché."""
    Path(dossier).mkdir(parents=True, exist_ok=True)
    effacer_vieux_chantiers(dossier)
    # Pas mkdtemp : sous Windows, il réserve le dossier à l'utilisateur seul, et les vidéos déplacées
    # ensuite garderaient ces droits (illisibles pour Plex, un partage réseau…)
    while True:
        chantier = Path(dossier) / f"{PREFIXE_CHANTIER}{os.urandom(4).hex()}"
        try:
            chantier.mkdir()
            return chantier
        except FileExistsError:
            continue


def effacer_vieux_chantiers(dossier, age_min=24 * 3600):
    """Chantiers laissés par une session coupée net (panne de courant…) : ceux où rien n'a bougé depuis un
    jour. Une autre fenêtre de l'application peut se servir des récents."""
    for d in Path(dossier).glob(PREFIXE_CHANTIER + "*"):
        try:
            if (re.fullmatch(PREFIXE_CHANTIER + r"[0-9a-f]{8}", d.name) and d.is_dir() and not d.is_symlink()
                    and time.time() - max(f.stat().st_mtime for f in [d, *d.rglob("*")]) > age_min):
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass


def effacer_chantier(chantier):
    """Un outil tout juste coupé peut garder son fichier ouvert un instant : quelques essais."""
    for _ in range(6):
        shutil.rmtree(chantier, ignore_errors=True)
        if not Path(chantier).exists():
            return
        time.sleep(0.5)


def sortir_du_chantier(fichier, dossier):
    """Déplace un fichier fini dans `dossier`, sans jamais en remplacer un autre (« Titre.2.mp3 »)."""
    fichier = Path(fichier)
    n = 1
    while True:
        cible = Path(dossier) / f"{fichier.stem}{'' if n == 1 else f'.{n}'}{fichier.suffix}"
        if not cible.exists():
            return fichier.replace(cible)
        n += 1


def renommer_selon_convention(ffmpeg, video, srts, arret, racine):
    """Après un téléchargement : la vidéo prend le nom « Titre.1080p.H264.IT….mkv » (d'après ses
    vraies pistes) et ses SRT la suivent (« ….fr.srt »). Le tout va dans un dossier « Titre » de
    `racine` (créé au besoin, partagé si le film y est déjà). Titre suivi de l'année de
    sortie si le fichier la porte : « Titre (2023) ». Renvoie (vidéo, SRT)."""
    infos = analyser_video_locale(ffmpeg, video, arret)
    # L'année vient des tags que yt-dlp vient d'écrire (voir ARGS_INFOS_YTDLP) : rien si le site
    # ne la donne pas (la date de mise en ligne n'est pas celle du film)
    base = titre_video(video.stem)
    titre = titre_avec_annee(base, infos.annee)
    if WINDOWS:
        # Le titre figure deux fois (dossier + fichier) : chacun a droit à la moitié de la place
        # restante, moins « .2160p.HEVC.MULTI.SUBTITLE.2.mkv » / « .fr-forced.srt »
        place = (LIMITE_CHEMIN - len(str(racine)) - 2 - 40) // 2
        place = max(20, place)
        if len(titre) > place:
            base = raccourcir(base, max(10, place - (len(titre) - len(base))))
            titre = titre_avec_annee(base, infos.annee)
    dossier = Path(racine) / nom_dossier_film(titre)
    cree = not dossier.exists()
    dossier.mkdir(exist_ok=True)
    cible = nom_video(dossier, titre, infos, extension=video.suffix.lower())
    ancien_debut, nouveau_debut = video.stem + ".", base_video(cible.stem) + "."
    if cible != video:
        try:
            video.replace(cible)
        except OSError:
            if cree:    # pas de dossier vide laissé derrière : la vidéo garde sa place
                try:
                    dossier.rmdir()
                except OSError:
                    pass
            raise
    renommes = []
    for p in srts:
        nouveau = p.with_name(nouveau_debut + p.name[len(ancien_debut):]) if p.name.startswith(ancien_debut) else p
        # Nom déjà pris (même film téléchargé deux fois) : « ….fr.2.srt ». Un SRT ne doit jamais rester
        # dans le chantier, qui va être effacé
        n, libre = 1, dossier / nouveau.name
        while libre.exists():
            n += 1
            libre = dossier / f"{nouveau.stem}.{n}{nouveau.suffix}"
        try:
            p.replace(libre)
        except OSError:     # tenu un instant par un antivirus : on garde au moins une copie
            shutil.copyfile(p, libre)
        renommes.append(libre)
    return cible, renommes


def srt_en_utf8(chemin, dossier, rang):
    """Le SRT à donner à ffmpeg, qui attend de l'UTF-8 : le fichier lui-même s'il l'est déjà, sinon une
    copie convertie dans `dossier` (temporaire)."""
    donnees = Path(chemin).read_bytes()
    encodage = encodage_texte(donnees)
    if encodage == "utf-8-sig":
        return Path(chemin)
    copie = Path(dossier) / f"{rang}.srt"
    copie.write_bytes(donnees.decode(encodage, errors="replace").lstrip("\ufeff").encode("utf-8"))
    return copie


# Miniatures qu'un MKV peut porter en pièce jointe : codec → (extension, type)
IMAGES_JOINTES = {"mjpeg": ("jpg", "image/jpeg"), "png": ("png", "image/png"), "gif": ("gif", "image/gif"),
                  "bmp": ("bmp", "image/bmp"), "tiff": ("tiff", "image/tiff"), "webp": ("webp", "image/webp")}


def extraire_miniatures(ffmpeg, video, dossier, arret):
    """Miniatures de `video` (pochette d'un MKV, jaquette d'un MP4), copiées dans `dossier` sans être
    réencodées : ([(image, nom, type)], nombre d'autres pièces jointes, comme les polices).
    Une miniature illisible est laissée de côté : elle ne doit pas empêcher de traiter la vidéo."""
    sonde = [ffmpeg / nom_outil("ffprobe"), "-v", "error", "-show_entries",
             "stream=index,codec_type,codec_name:stream_disposition=attached_pic:stream_tags=filename",
             "-of", "default=nw=1", video]
    flux = []
    for l in executer(sonde, arret)[1]:
        cle, _, valeur = l.strip().partition("=")
        if cle == "index":
            flux.append({})
        if flux:
            flux[-1][normaliser(cle)] = valeur
    images = []
    for f in flux:
        if f.get("disposition:attached_pic") != "1" or f.get("codec_name") not in IMAGES_JOINTES:
            continue
        extension, genre = IMAGES_JOINTES[f["codec_name"]]
        image = Path(dossier) / f"miniature_{len(images)}.{extension}"
        code, lignes = executer([ffmpeg / nom_outil("ffmpeg"), "-hide_banner", "-nostdin", "-y", "-loglevel", "error",
                                 "-i", video, "-map", f"0:{f['index']}", "-c", "copy", "-frames:v", "1",
                                 "-f", "image2", "-update", "1", image], arret)
        if code == 0 and image.exists() and image.stat().st_size:
            images.append((image, f.get("tag:filename") or f"cover.{extension}", genre))
        else:
            journal.noter("Miniature non reprise", "\n".join(lignes[-15:]))
    return images, sum(f.get("codec_type") == "attachment" for f in flux)


def traiter_video_locale(ffmpeg, video, infos, sous_titres, arret, encodage=None, avancement=None, info=None):
    """Nouveau MKV à côté de `video` : ses pistes (vidéo recompressée si `encodage`), plus les SRT
    [(chemin, code, libellé)] ajoutés après les sous-titres déjà présents. info(texte) : annonce une étape.
    Renvoie (chemin du résultat ou None, compression gardée). Si la compression ne fait pas gagner
    assez, la vidéo est copiée telle quelle quand il y a des SRT à intégrer ; sinon rien n'est créé."""
    video = Path(video)
    if not video.exists():
        raise RuntimeError("la vidéo a été déplacée, renommée ou supprimée.")
    # Avant de commencer : une compression d'une heure ne doit pas échouer à la fin faute de place. On
    # compte la taille d'origine, le résultat ne la dépasse pas (compression sans gain : simple copie)
    verifier_place(video.parent, video.stat().st_size)
    existants = infos.de_genre("subtitle")
    provisoire = video.with_name(video.stem + ".en-cours.mkv")
    convertis = tempfile.TemporaryDirectory(prefix="st2000_srt_", ignore_cleanup_errors=True)
    # genpts : les AVI et MPG n'ont pas toutes leurs heures d'affichage, et le MKV les exige
    cmd = [ffmpeg / nom_outil("ffmpeg"), "-hide_banner", "-nostdin", "-y", "-loglevel", "error",
           "-fflags", "+genpts", "-i", video]
    for k, (chemin, _, _) in enumerate(sous_titres):
        cmd += ["-i", srt_en_utf8(chemin, convertis.name, k)]
    # 0:V (majuscule) : les vraies vidéos, sans la miniature, qu'on ne doit pas réencoder. ffmpeg la relit
    # comme une piste vidéo, même jointe à un MKV : elle est donc extraite, puis jointe de nouveau
    cmd += ["-map", "0:V?", "-map", "0:a?", "-map", "0:s?"]
    for k in range(len(sous_titres)):
        cmd += ["-map", f"{k + 1}:0"]
    cmd += ["-map", "0:t?", "-c", "copy"]
    miniatures, nb_jointes = extraire_miniatures(ffmpeg, video, convertis.name, arret)
    for k, (image, nom, genre) in enumerate(miniatures, nb_jointes):     # après les polices (0:t)
        cmd += ["-attach", image, f"-metadata:s:t:{k}", f"mimetype={genre}", f"-metadata:s:t:{k}", f"filename={nom}"]
    for k, piste in enumerate(existants):
        if piste.codec in SOUS_TITRES_A_CONVERTIR:
            cmd += [f"-c:s:{k}", "srt"]
    # Sous-titres affichés d'office : seulement si le fichier n'en affiche pas déjà
    codes = [c for _, c, _ in sous_titres]
    defaut = None if any(p.defaut for p in existants) else sous_titre_par_defaut(infos.langue_audio(), codes)
    cmd += options_sous_titres(sous_titres, len(existants), defaut)
    try:
        if not ecrire_mkv(cmd, provisoire, video, arret, encodage, infos.duree, infos.ips, avancement):
            if not sous_titres:
                return None, False
            if info:    # sinon la barre resterait figée sur « Compression HEVC » pendant la copie
                info("Compression inutile ici (gain trop faible) : intégration des sous-titres à la vidéo "
                     "d'origine…")
            return traiter_video_locale(ffmpeg, video, infos, sous_titres, arret,
                                        avancement=avancement)[0], False
        sortie = chemin_resultat_local(video, infos, bool(encodage), len(sous_titres))
        provisoire.replace(sortie)
        return sortie, bool(encodage)
    finally:
        convertis.cleanup()
        provisoire.unlink(missing_ok=True)


# =====================================================================
# Playlists : liste des vidéos, reprise (seulement les nouvelles)
# =====================================================================
# Dans le sous-dossier d'une playlist, ce fichier garde une ligne par vidéo déjà récupérée
# (« site identifiant »). Au prochain passage sur la même playlist, seules les nouvelles vidéos
# sont cochées. Le supprimer suffit pour tout reproposer.
FICHIER_DEJA_TELECHARGES = "_deja_telecharges.txt"
# Ligne « # playlist <site> <identifiant> » du même fichier : retrouve le sous-dossier même si la
# playlist a été renommée sur le site depuis (le nom du dossier vient de son titre).
MARQUE_PLAYLIST = "# playlist "


def cle_video(site, identifiant):
    """Clé d'une vidéo dans le fichier des vidéos déjà récupérées. Le site en minuscules, mais
    l'identifiant garde sa casse : sur YouTube, « aBc » et « abc » sont deux vidéos différentes."""
    return f"{normaliser(site)} {normaliser(identifiant, casse=False)}"


def est_sous_playlist(e):
    """Entrée qui est elle-même une playlist : onglet d'une chaîne YouTube (Vidéos, Shorts, Direct),
    playlist d'une page « Playlists »… (ie_key YoutubeTab, SoundcloudPlaylist…)."""
    return e.get("_type") == "playlist" or (e.get("ie_key") or "").endswith(("Tab", "Playlist", "Set"))


def onglet_videos(info):
    """Adresse de l'onglet « Vidéos » d'une chaîne analysée avec --flat-playlist (ses entrées sont des
    onglets, pas des vidéos), ou None. Les Shorts et les directs ne sont pas pris d'office."""
    for e in info.get("entries") or []:
        url = (e or {}).get("url") or ""
        if est_sous_playlist(e) and re.search(r"/videos/?$", url, re.I):
            return url
    return None


def entrees_playlist(info):
    """Vidéos d'une playlist analysée avec --flat-playlist : [dict(url, titre, duree, cle)].
    Les entrées sans adresse (vidéo privée, supprimée…) et celles qui sont elles-mêmes des
    playlists (onglets d'une chaîne) sont écartées."""
    entrees = []
    for e in info.get("entries") or []:
        if not e or est_sous_playlist(e):
            continue
        url = e.get("url") or e.get("webpage_url")
        if not url or not re.match(r"https?://", url, re.I):
            continue
        site = e.get("ie_key") or info.get("extractor_key") or ""
        identifiant = e.get("id") or url
        entrees.append({"url": url, "titre": e.get("title") or identifiant, "duree": e.get("duration"),
                        "cle": cle_video(site, identifiant)})
    return entrees


def _lignes_deja(dossier):
    """Lignes du fichier des vidéos déjà récupérées, normalisées ([] s'il n'existe pas).
    utf-8-sig : un fichier réenregistré par le Bloc-notes commence par un BOM, qui collait à la
    première clé (elle n'était plus reconnue)."""
    try:
        texte = (Path(dossier) / FICHIER_DEJA_TELECHARGES).read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return []
    return [normaliser(l.lstrip("\ufeff"), casse=False) for l in texte.splitlines()]


def lire_deja_telecharges(dossier):
    """Clés des vidéos déjà récupérées dans ce dossier de playlist (ensemble vide s'il n'y en a pas)."""
    return {cle_video(*l.split(" ", 1)) for l in _lignes_deja(dossier) if " " in l and not l.startswith("#")}


def marque_playlist(info):
    """Identité d'une playlist (« youtubetab PLxxxx ») ; "" si le site n'en donne pas."""
    return cle_video(info.get("extractor_key") or "", info["id"]) if info.get("id") else ""


def _a_la_marque(dossier, marque):
    return f"{MARQUE_PLAYLIST}{marque}" in _lignes_deja(dossier)


def dossier_playlist(racine, titre, marque):
    """Sous-dossier d'une playlist dans `racine` : celui qui porte déjà sa marque (playlist renommée
    sur le site depuis le dernier passage), sinon « racine/Titre de la playlist ».
    Nom limité à 80 caractères : il s'ajoute au dossier du film et au nom du fichier."""
    par_titre = Path(racine) / nom_dossier_film(titre, 80)
    if marque and not _a_la_marque(par_titre, marque):
        try:
            for d in sorted(Path(racine).iterdir()):
                if d.is_dir() and _a_la_marque(d, marque):
                    return d
        except OSError:
            pass
    return par_titre


_verrou_deja = threading.Lock()


def noter_telecharge(dossier, cle, marque=""):
    """Ajoute une vidéo réussie au fichier des vidéos déjà récupérées de la playlist (et la marque
    de la playlist si elle n'y est pas encore)."""
    if not cle:
        return
    with _verrou_deja:
        a_ecrire = []
        if marque and not _a_la_marque(dossier, marque):
            a_ecrire.append(MARQUE_PLAYLIST + marque)
        if cle not in lire_deja_telecharges(dossier):
            a_ecrire.append(cle)
        if not a_ecrire:
            return
        Path(dossier).mkdir(parents=True, exist_ok=True)
        with open(Path(dossier) / FICHIER_DEJA_TELECHARGES, "a", encoding="utf-8") as f:
            f.write("".join(l + "\n" for l in a_ecrire))


def sous_titres_voulus(sous_titres, langues):
    """Parmi les sous-titres proposés [(code, libellé)], ceux dont la langue est dans langues
    (codes à deux lettres : « fr », « en »…). « fr-forced » compte comme du français.
    Les sous-titres automatiques ne sont jamais pris d'office."""
    voulues = {normaliser(l) for l in langues}
    return [code for code, libelle in sous_titres
            if normaliser(code.partition("-")[0]) in voulues and not est_auto(libelle)]


def duree_courte(secondes):
    """« 1 h 05 », « 42 min », « 0:45 » pour moins d'une minute, ou « » si inconnue."""
    if not secondes:
        return ""
    secondes = int(secondes)
    if secondes < 60:
        return f"0:{secondes:02d}"
    h, m = divmod(secondes // 60, 60)
    return f"{h} h {m:02d}" if h else f"{m} min"
