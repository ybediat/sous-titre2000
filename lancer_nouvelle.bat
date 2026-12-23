@echo off
rem Lance la nouvelle interface sans la compiler (la premiere fois : installe PySide6, environ 80 Mo)
setlocal
cd /d "%~dp0"
python -c "import PySide6.QtWidgets" 2>nul
if errorlevel 1 (
    echo Installation de PySide6...
    python -m pip install PySide6-Essentials
    if errorlevel 1 goto erreur
)
python -c "import requests; import importlib.util as u; assert u.find_spec('mpv')" 2>nul
if errorlevel 1 python -m pip install requests python-mpv
rem pythonw : pas de fenetre noire. Les erreurs vont dans journal_erreurs.txt
start "" pythonw soustitres2000.py %*
exit /b 0

:erreur
echo.
echo *** PySide6 n'a pas pu etre installe : voir les messages ci-dessus. ***
pause
exit /b 1
