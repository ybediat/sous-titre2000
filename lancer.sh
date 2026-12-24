#!/usr/bin/env bash
# =============================================================================
#  Lance Sous-titres 2000 sous Linux (testé pour Ubuntu 24.04).
#
#  Premier lancement :
#    - vérifie les paquets système (venv, Qt, libmpv, ffmpeg, xdg-open) et propose
#      de les installer avec apt ;
#    - crée un environnement Python privé (.venv, à côté de ce script) et y installe
#      les paquets de requirements-linux.txt.
#  Lancements suivants : démarre directement l'application.
#
#  ./lancer.sh --raccourci   ajoute Sous-titres 2000 au menu des applications.
#
#  Le dossier « modeles » doit rester à côté du script, comme sous Windows.
# =============================================================================
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
DOSSIER="$PWD"
PYTHON_SYSTEME="${PYTHON:-/usr/bin/python3}"
VENV="$DOSSIER/.venv"

# --- 1. Paquets système ------------------------------------------------------
manquants=()
"$PYTHON_SYSTEME" -c "import ensurepip" 2>/dev/null || manquants+=(python3-venv)
# libmpv : libmpv2 sur Ubuntu 23.04 et plus, libmpv1 avant
# (grep sans -q : avec pipefail, -q coupe la lecture et fait échouer la commande de gauche)
if ! ldconfig -p 2>/dev/null | grep "libmpv\.so" >/dev/null; then
    if apt-cache show libmpv2 >/dev/null 2>&1; then manquants+=(libmpv2); else manquants+=(libmpv1); fi
fi
# Sans lui, Qt n'ouvre pas de fenêtre
ldconfig -p 2>/dev/null | grep "libxcb-cursor\.so" >/dev/null || manquants+=(libxcb-cursor0)
command -v ffmpeg >/dev/null || manquants+=(ffmpeg)
command -v xdg-open >/dev/null || manquants+=(xdg-utils)
fc-list 2>/dev/null | grep -i "DejaVu Sans" >/dev/null || manquants+=(fonts-dejavu-core)

if [ ${#manquants[@]} -gt 0 ]; then
    echo "Paquets système manquants : ${manquants[*]}"
    echo "Commande : sudo apt install ${manquants[*]}"
    read -r -p "Les installer maintenant ? [o/N] " reponse
    if [[ "${reponse,,}" == o* ]]; then
        sudo apt-get install -y "${manquants[@]}"
    else
        echo "Sans eux, certaines fonctions ne marcheront pas (lecteur intégré, téléchargement…)."
    fi
fi

# --- 2. Environnement Python privé --------------------------------------------
# Ubuntu interdit « pip install » sur le Python du système : on passe par un venv.
# On réinstalle les paquets si requirements-linux.txt a changé depuis la dernière fois.
TEMOIN="$VENV/.installe"
if [ ! -x "$VENV/bin/python" ]; then
    echo "Création de l'environnement Python (une seule fois)…"
    "$PYTHON_SYSTEME" -m venv "$VENV"
fi
if [ ! -f "$TEMOIN" ] || [ requirements-linux.txt -nt "$TEMOIN" ]; then
    echo "Installation des paquets Python (une à deux minutes la première fois)…"
    "$VENV/bin/python" -m pip install -q --upgrade pip
    "$VENV/bin/python" -m pip install -q -r requirements-linux.txt
    touch "$TEMOIN"
fi

# --- 3. Raccourci dans le menu (facultatif) ----------------------------------
if [ "${1:-}" = "--raccourci" ]; then
    ICONES="$HOME/.local/share/icons/hicolor/256x256/apps"
    APPLIS="$HOME/.local/share/applications"
    mkdir -p "$ICONES" "$APPLIS"
    # Le menu veut un PNG : on le tire de icone.ico
    "$VENV/bin/python" -c "
import sys
from PySide6.QtGui import QImageReader
lecteur = QImageReader(sys.argv[1])
images = [lecteur.read() for i in range(lecteur.imageCount()) if lecteur.jumpToImage(i)]
max(images, key=lambda i: i.width()).scaled(256, 256).save(sys.argv[2])" "$DOSSIER/icone.ico" "$ICONES/soustitres2000.png"
    cat > "$APPLIS/soustitres2000.desktop" <<FIN
[Desktop Entry]
Type=Application
Name=Sous-titres 2000
Comment=Recalage et traduction de sous-titres SRT
Exec="$DOSSIER/lancer.sh"
Icon=soustitres2000
Terminal=false
Categories=AudioVideo;Video;
StartupWMClass=SousTitres2000
FIN
    echo "Raccourci ajouté au menu des applications."
    exit 0
fi

# --- 4. Lancement ------------------------------------------------------------
exec "$VENV/bin/python" soustitres2000.py "$@"
