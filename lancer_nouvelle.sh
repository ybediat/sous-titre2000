#!/usr/bin/env bash
# Lance la nouvelle interface sous Linux. Même environnement Python que lancer.sh, à lancer une fois avant :
# il vérifie les paquets système (libmpv, ffmpeg…).
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
VENV="$PWD/.venv"
if [ ! -x "$VENV/bin/python" ]; then
    echo "Lancez d'abord ./lancer.sh une fois : il prépare Python et les paquets nécessaires."
    exit 1
fi
if ! ldconfig -p | grep "libxcb-cursor\.so" >/dev/null; then
    echo "Il manque un paquet pour Qt. Commande : sudo apt install libxcb-cursor0"
    exit 1
fi
TEMOIN="$VENV/.installe-nouvelle"
if [ ! -f "$TEMOIN" ] || [ requirements-nouvelle.txt -nt "$TEMOIN" ]; then
    echo "Installation des paquets de la nouvelle interface…"
    "$VENV/bin/python" -m pip install -q -r requirements-nouvelle.txt
    touch "$TEMOIN"
fi
exec "$VENV/bin/python" soustitres2000.py "$@"
