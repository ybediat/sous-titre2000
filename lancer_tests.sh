#!/usr/bin/env bash
# Vérifie le programme après une modification (moins d'une minute)
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
PYTHON="$PWD/.venv/bin/python"      # celui de lancer.sh, s'il a déjà servi
[ -x "$PYTHON" ] || PYTHON=python3
if "$PYTHON" -m unittest discover -s tests -t .; then echo "Tout va bien."; else echo "*** Au moins un test a échoué. ***"; exit 1; fi
