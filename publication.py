"""Prépare la version à publier. Lancé par compiler.bat et compiler.sh ; ne fait pas partie de l'application.

    python publication.py mpv              récupère une libmpv sous licence LGPL, à inclure dans l'exe
    python publication.py zip 0.1.0        range l'exe et toutes les licences dans une archive .zip
    python publication.py linux 0.1.0      la même chose pour le programme Linux, dans une archive .tar.gz

Pourquoi une libmpv particulière : la version courante (celle de Stremio, par exemple) est sous GPL,
incompatible avec les bibliothèques d'Intel qu'utilise la traduction hors ligne."""

import hashlib
import importlib.metadata
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree

DOSSIER = Path(__file__).resolve().parent
DOSSIER_MPV = DOSSIER / "mpv-lgpl"
DLL = "libmpv-2.dll"
PROVENANCE = "libmpv-provenance.txt"
EXE = "SousTitres2000.exe"
PROGRAMME_LINUX = "SousTitres2000"
RAPPORT_LINUX = "rapport-linux.xml"     # écrit par Nuitka dans « publication » : la liste de ce qu'il a inclus

PAGE_MPV = "https://github.com/zhongfly/mpv-winbuild/releases"
URL_MPV = "https://api.github.com/repos/zhongfly/mpv-winbuild/releases/latest"
# Pas les variantes « x86_64-v3 » : elles ne marchent que sur les processeurs récents
RE_ARCHIVE_MPV = re.compile(r"mpv-dev-lgpl-x86_64-\d{8}-git-[0-9a-f]+\.7z")
RE_FFMPEG = re.compile(r"ffmpeg-lgpl-x86_64-git-([0-9a-f]+)\.7z")

# Bibliothèques Python incluses dans l'exe ; les facultatives ne sont peut-être pas installées
BIBLIOTHEQUES = ("requests", "urllib3", "certifi", "idna", "charset-normalizer", "ctranslate2", "numpy", "PyYAML",
                 "sentencepiece", "python-mpv", "PySide6-Essentials", "shiboken6", "nuitka")
FACULTATIVES = ("chardet",)
# Paquets d'Ubuntu et de Debian dont une bibliothèque peut être incluse dans le programme Linux : aucun n'est sous GPL
# (leurs fichiers de licence citent parfois la GPL, mais pour des outils ou des tests absents de la bibliothèque)
PAQUETS_LINUX = {"libbz2-1.0", "libexpat1", "libffi8", "liblzma5", "libsqlite3-0", "libssl3", "libssl3t64", "libuuid1",
                 "libzstd1", "zlib1g"}
RE_LICENCE = re.compile(r"(licen[cs]e|copying|notice)", re.I)


class Erreur(Exception):
    """Problème expliqué à l'utilisateur."""


def est_lgpl(dll):
    """Faux si la DLL contient la version GPL de FFmpeg : ses options de compilation y sont écrites."""
    contenu = Path(dll).read_bytes()
    return b"--enable-gpl" not in contenu and b"--enable-nonfree" not in contenu


def mpv_prete():
    dll = DOSSIER_MPV / DLL
    return dll.exists() and (DOSSIER_MPV / PROVENANCE).exists() and est_lgpl(dll)


def extraire_7z(archive, dossier):
    """Windows sait ouvrir les .7z avec son propre « tar » ; sinon, 7-Zip s'il est installé."""
    outils = [[Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "tar.exe", "-xf", archive, "-C", dossier]]
    for racine in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if racine:
            outils.append([Path(racine) / "7-Zip" / "7z.exe", "x", "-y", f"-o{dossier}", archive])
    for commande in outils:
        try:
            if subprocess.run([str(c) for c in commande], capture_output=True).returncode == 0:
                return
        except OSError:
            continue
    raise Erreur("impossible d'ouvrir l'archive .7z : installez 7-Zip (https://www.7-zip.org), puis relancez.")


def recuperer_mpv():
    if mpv_prete():
        print(f"    libmpv LGPL déjà là : {DOSSIER_MPV}")
        return
    import requests
    print("    Recherche de la dernière libmpv LGPL...")
    try:
        # Sur GitHub Actions, l'adresse est partagée : sans jeton, la limite de demandes est vite atteinte
        jeton = os.environ.get("GITHUB_TOKEN")
        r = requests.get(URL_MPV, headers={"Authorization": f"Bearer {jeton}"} if jeton else None, timeout=30)
        r.raise_for_status()
        version = r.json()
    except (requests.RequestException, ValueError) as e:
        raise Erreur(f"page de téléchargement de libmpv inaccessible ({e}).") from e
    fichiers = {f["name"]: f for f in version.get("assets", [])}
    nom = next((n for n in fichiers if RE_ARCHIVE_MPV.fullmatch(n)), None)
    if nom is None:
        raise Erreur(f"pas de libmpv LGPL dans la dernière version : voir {PAGE_MPV}")
    fichier = fichiers[nom]
    empreinte = (fichier.get("digest") or "").removeprefix("sha256:")
    if not empreinte:
        raise Erreur(f"GitHub ne donne pas l'empreinte de {nom} : téléchargement impossible à vérifier.")
    print(f"    Téléchargement de {nom} ({fichier['size'] >> 20} Mo)...")
    with tempfile.TemporaryDirectory(prefix="st2000_mpv_", ignore_cleanup_errors=True) as tmp:
        archive, extrait = Path(tmp) / nom, Path(tmp) / "extrait"
        extrait.mkdir()
        calcul = hashlib.sha256()
        try:
            with requests.get(fichier["browser_download_url"], stream=True, timeout=30) as r, open(archive, "wb") as f:
                r.raise_for_status()
                for bloc in r.iter_content(1 << 20):
                    f.write(bloc)
                    calcul.update(bloc)
        except requests.RequestException as e:
            raise Erreur(f"téléchargement de libmpv interrompu ({e}).") from e
        if calcul.hexdigest() != empreinte:
            raise Erreur("le fichier téléchargé est abîmé (empreinte différente) : relancez.")
        extraire_7z(archive, extrait)
        dll = next(extrait.rglob(DLL), None)
        if dll is None:
            raise Erreur(f"{DLL} absente de {nom}.")
        if not est_lgpl(dll):
            raise Erreur(f"{nom} contient des éléments GPL : ne pas la publier.")
        DOSSIER_MPV.mkdir(exist_ok=True)
        shutil.move(str(dll), str(DOSSIER_MPV / DLL))
    # Adresses du code source exact : le nom de l'archive et celui de FFmpeg portent leur numéro de version
    mpv = nom.rsplit("-git-", 1)[1].removesuffix(".7z")
    ffmpeg = next((m[1] for m in map(RE_FFMPEG.fullmatch, fichiers) if m), None)
    source_ffmpeg = (f"https://github.com/FFmpeg/FFmpeg/tree/{ffmpeg}" if ffmpeg
                     else "https://github.com/FFmpeg/FFmpeg (version du même jour)")
    (DOSSIER_MPV / PROVENANCE).write_text(
        f"{DLL}, distribuée sans modification\n\n"
        f"Archive d'origine : {nom}\nPage : {PAGE_MPV}/tag/{version['tag_name']}\n"
        f"SHA-256 de l'archive : {empreinte}\nTéléchargée le : {datetime.now():%d/%m/%Y}\n\n"
        f"Licences : LGPL 2.1 ou plus (mpv), LGPL 3 (FFmpeg, inclus)\n\n"
        f"Code source de mpv : https://github.com/mpv-player/mpv/tree/{mpv}\n"
        f"Code source de FFmpeg : {source_ffmpeg}\n"
        f"Scripts de compilation : https://github.com/zhongfly/mpv-winbuild/tree/{version['tag_name']}\n",
        encoding="utf-8")
    print("    libmpv LGPL prête.")


def licences_bibliotheques():
    """[(chemin dans l'archive, contenu)] : les licences fournies par chaque bibliothèque installée."""
    resultat, versions = [], []
    for nom in BIBLIOTHEQUES + FACULTATIVES:
        try:
            paquet = importlib.metadata.distribution(nom)
        except importlib.metadata.PackageNotFoundError:
            if nom in FACULTATIVES:
                continue
            raise Erreur(f"bibliothèque {nom} introuvable : sa licence ne peut pas être jointe.") from None
        infos = paquet.metadata
        licence = infos.get("License-Expression") or (infos.get("License") or "").split("\n")[0] or "voir ses fichiers"
        versions.append(f"{infos['Name']} {paquet.version} : {licence}")
        for f in paquet.files or ():
            # Seulement les fichiers de licence du paquet, pas un module Python qui porterait ce nom
            if RE_LICENCE.search(f.name) and f.suffix not in (".py", ".pyc", ".pyd", ".dll") and f.locate().is_file():
                chemin = "/".join(p for p in f.parts if p != "..")
                resultat.append((f"bibliotheques/{infos['Name']}/{chemin}", f.locate().read_bytes()))
    versions.append(f"Python {sys.version.split()[0]}")
    resultat.append(("bibliotheques/versions.txt", ("\n".join(versions) + "\n").encode("utf-8")))
    return resultat


def verifier_programme(nom):
    """Refuse un programme absent, ou compilé avant la dernière modification du code."""
    programme = DOSSIER / nom
    if not programme.exists():
        raise Erreur(f"{nom} n'existe pas : la compilation a échoué ?")
    code = [p for p in DOSSIER.glob("*.py") if p.name != "publication.py"] + list((DOSSIER / "interface").rglob("*.*"))
    if any(p.stat().st_mtime > programme.stat().st_mtime for p in code if "__pycache__" not in p.parts):
        raise Erreur(f"{nom} est plus ancien que le code : recompilez avant de publier.")


def contenu_commun(programme):
    """[(chemin dans l'archive, contenu)] pour Windows et Linux.
    Liste fermée : ni réglages, ni cookies, ni journal ne peuvent s'y glisser."""
    fichiers = [(f, DOSSIER / f) for f in (programme, "README.md", "LICENSE")]
    fichiers += [(f"licences/{f.name}", f) for f in sorted((DOSSIER / "licences").glob("*.txt"))]
    fichiers.append(("licences/Archivo-OFL.txt", DOSSIER / "interface" / "polices" / "OFL.txt"))
    return ([(chemin, f.read_bytes()) for chemin, f in fichiers]
            + [(f"licences/{chemin}", contenu) for chemin, contenu in licences_bibliotheques()])


def annoncer(sortie):
    print(f"    {sortie} ({sortie.stat().st_size >> 20} Mo)")
    print(f"    SHA-256 : {hashlib.sha256(sortie.read_bytes()).hexdigest()}")
    return sortie


def creer_archive(version):
    verifier_programme(EXE)
    if not mpv_prete():
        raise Erreur("libmpv LGPL absente : cet exe ne doit pas être publié.")
    nom = f"SousTitres2000-{version}-windows"
    sortie = DOSSIER / "publication" / f"{nom}.zip"
    sortie.parent.mkdir(exist_ok=True)
    contenu_archive = contenu_commun(EXE) + [(f"licences/{PROVENANCE}", (DOSSIER_MPV / PROVENANCE).read_bytes())]
    with zipfile.ZipFile(sortie, "w", zipfile.ZIP_DEFLATED) as z:
        for chemin, contenu in contenu_archive:
            z.writestr(f"{nom}/{chemin}", contenu)
    return annoncer(sortie)


def paquet_systeme(bibliotheque):
    """Paquet Ubuntu ou Debian qui a installé ce fichier, ou None."""
    # Le même fichier est vu sous /lib et sous /usr/lib, mais dpkg ne connaît qu'un des deux noms
    court = bibliotheque.removeprefix("/usr")
    for chemin in (court, f"/usr{court}"):
        try:
            r = subprocess.run(["dpkg", "-S", chemin], capture_output=True, text=True)
        except OSError:
            raise Erreur("dpkg est introuvable : l'archive Linux se prépare sous Ubuntu ou Debian.") from None
        if r.returncode == 0:
            return r.stdout.split(":")[0]
    return None


def licences_systeme(rapport):
    """[(chemin dans l'archive, contenu)] : les licences des bibliothèques du système incluses par Nuitka.
    Refuse toute bibliothèque imprévue, qui pourrait être sous GPL (readline, libmpv...)."""
    incluses = [e.get("source_path", "") for e in ElementTree.parse(rapport).iter()
                if e.tag in ("included_dll", "included_extension") and e.get("ignored") != "yes"]
    if not incluses:
        raise Erreur(f"{rapport.name} ne liste aucune bibliothèque : impossible de vérifier les licences.")
    paquets = set()
    for bibliotheque in incluses:
        if Path(bibliotheque).name.startswith("readline."):     # module de Python, mais lié à une bibliothèque GPL
            raise Erreur("le module readline (GPL) est dans le programme : ne pas le publier.")
        # Les chemins qui commencent par une variable (${sys.prefix}...) viennent de Python ou de ses bibliothèques,
        # dont les licences sont déjà jointes ; les autres viennent du système
        if bibliotheque.startswith("/"):
            paquet = paquet_systeme(bibliotheque)
            if paquet not in PAQUETS_LINUX:
                raise Erreur(f"bibliothèque imprévue dans le programme : {bibliotheque} (paquet {paquet or 'inconnu'}).\n"
                             "    Vérifiez sa licence, puis ajoutez son paquet à PAQUETS_LINUX si elle n'est pas sous GPL.")
            paquets.add(paquet)
    resultat = []
    for paquet in sorted(paquets):
        licence = Path("/usr/share/doc") / paquet / "copyright"
        if not licence.is_file():
            raise Erreur(f"licence du paquet {paquet} introuvable : elle ne peut pas être jointe.")
        resultat.append((f"licences/systeme/{paquet}.txt", licence.read_bytes()))
    return resultat


def creer_archive_linux(version):
    verifier_programme(PROGRAMME_LINUX)
    nom = f"SousTitres2000-{version}-linux-x86_64"
    sortie = DOSSIER / "publication" / f"{nom}.tar.gz"
    rapport = sortie.parent / RAPPORT_LINUX
    if not rapport.exists():
        raise Erreur(f"{RAPPORT_LINUX} absent : lancez compiler.sh, qui le crée.")
    contenu_archive = contenu_commun(PROGRAMME_LINUX) + licences_systeme(rapport)
    # tar, et non zip : le programme reste exécutable une fois décompressé
    with tarfile.open(sortie, "w:gz") as t:
        for chemin, contenu in contenu_archive:
            infos = tarfile.TarInfo(f"{nom}/{chemin}")
            infos.size, infos.mtime = len(contenu), int(datetime.now().timestamp())
            infos.mode = 0o755 if chemin == PROGRAMME_LINUX else 0o644
            t.addfile(infos, io.BytesIO(contenu))
    return annoncer(sortie)


def main(arguments):
    try:
        if arguments == ["mpv"]:
            recuperer_mpv()
        elif len(arguments) == 2 and arguments[0] in ("zip", "linux") and re.fullmatch(r"[\w.-]+", arguments[1]):
            (creer_archive if arguments[0] == "zip" else creer_archive_linux)(arguments[1])
        else:
            print(__doc__)
            return 2
    except Erreur as e:
        print(f"    Problème : {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
