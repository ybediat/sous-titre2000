#!/usr/bin/env bash
# =============================================================================
#  Compile soustitres2000.py en un seul programme Linux : SousTitres2000 (à côté
#  de ce script). L'équivalent de compiler.bat, qui ne marche que sous Windows.
#
#  Le programme ne démarre pas sur un Linux plus ancien que celui où il est
#  compilé : compiler sur la plus vieille version visée.
#
#  libmpv (le lecteur vidéo) n'est PAS incluse : celle d'Ubuntu est sous GPL,
#  incompatible avec les bibliothèques d'Intel de la traduction hors ligne.
#  Nuitka n'inclut pas non plus les petites bibliothèques de fenêtre demandées par Qt :
#  sans elles, le programme refuse de démarrer. L'utilisateur installe donc le tout
#  une fois pour toutes, avec la commande PAQUETS_UTILISATEUR ci-dessous.
#
#  À la fin, le dossier « publication » contient l'archive à mettre en ligne : le programme
#  et toutes les licences. GitHub peut aussi compiler : .github/workflows/compiler.yml.
#
#  Le dossier « modeles » doit rester à côté du programme.
# =============================================================================
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"

SOURCE=soustitres2000.py
SORTIE=SousTitres2000
VERSION=$(sed -n 's/^set VERSION=\([0-9.]*\).*/\1/p' compiler.bat)     # une seule version pour Windows et Linux
[ -n "$VERSION" ] || { echo "VERSION introuvable dans compiler.bat."; exit 1; }
PAQUETS_UTILISATEUR="libmpv2 libxcb-cursor0"     # les deux seuls absents d'un Ubuntu 24.04 de bureau
PYTHON_SYSTEME="${PYTHON:-/usr/bin/python3}"
VENV="$PWD/.venv-compilation"       # à part de celui de lancer.sh, qui n'a pas besoin de Nuitka

echo "[1/5] Outils de compilation..."
manquants=()
command -v gcc >/dev/null || manquants+=(gcc)
command -v patchelf >/dev/null || manquants+=(patchelf)
"$PYTHON_SYSTEME" -c "import ensurepip" 2>/dev/null || manquants+=(python3-venv)
"$PYTHON_SYSTEME" -c "import sysconfig, os, sys; sys.exit(not os.path.exists(sysconfig.get_path('include') + '/Python.h'))" \
    || manquants+=(python3-dev)
if [ ${#manquants[@]} -gt 0 ]; then
    echo "Il manque des paquets. Installez-les avec :"
    echo "    sudo apt install ${manquants[*]}"
    exit 1
fi

echo "[2/5] Bibliothèques Python..."
[ -x "$VENV/bin/python" ] || "$PYTHON_SYSTEME" -m venv "$VENV"
"$VENV/bin/python" -m pip install -q --upgrade pip
"$VENV/bin/python" -m pip install -q --upgrade nuitka zstandard -r requirements-linux.txt

echo "[3/5] Compilation (plusieurs minutes, c'est normal)..."
mkdir -p publication
# readline est exclu : c'est une bibliothèque GPL, et l'application ne s'en sert pas
"$VENV/bin/python" -m nuitka \
    --onefile \
    --enable-plugin=pyside6 \
    --nofollow-import-to=tkinter \
    --nofollow-import-to=readline \
    --include-module=mpv \
    --include-data-files="$PWD/icone.ico=icone.ico" \
    --include-data-dir="$PWD/interface/polices=interface/polices" \
    --include-data-dir="$PWD/interface/images=interface/images" \
    --noinclude-dlls='libcudnn*' \
    --noinclude-dlls='libmpv*' \
    --assume-yes-for-downloads \
    --remove-output \
    --report="$PWD/publication/rapport-linux.xml" \
    --output-dir="$PWD" \
    --output-filename="$SORTIE" \
    --product-version="$VERSION" \
    "$SOURCE"

echo "[4/5] Archive à publier..."
"$VENV/bin/python" publication.py linux "$VERSION"

echo "[5/5] Terminé : $PWD/$SORTIE ($(du -h "$SORTIE" | cut -f1))"
echo "Avant le premier lancement, sur chaque ordinateur : sudo apt install $PAQUETS_UTILISATEUR"
