@echo off
rem Lance l'application sans la compiler (la premiere fois : installe ce qui manque, dont PySide6, environ 80 Mo)
setlocal
cd /d "%~dp0"
python -c "import PySide6.QtWidgets" 2>nul
if errorlevel 1 (
    echo Installation de PySide6...
    python -m pip install PySide6-Essentials
    if errorlevel 1 goto erreur
)
python -c "import importlib.util as u; assert u.find_spec('requests') and u.find_spec('mpv')" 2>nul
if errorlevel 1 python -m pip install requests python-mpv
rem Traduction hors ligne : facultative, l'application marche sans
python -c "import importlib.util as u; assert u.find_spec('ctranslate2') and u.find_spec('sentencepiece')" 2>nul
if errorlevel 1 python -m pip install ctranslate2 sentencepiece
rem Lecteur video : libmpv-2.dll, la meme que pour la compilation (une seule fois)
if not exist "mpv-lgpl\libmpv-2.dll" (
    echo Recuperation du lecteur video...
    python publication.py mpv
)
rem pythonw : pas de fenetre noire. Les erreurs vont dans journal_erreurs.txt
start "" pythonw soustitres2000.py %*
exit /b 0

:erreur
echo.
echo *** PySide6 n'a pas pu etre installe : voir les messages ci-dessus. ***
pause
exit /b 1
