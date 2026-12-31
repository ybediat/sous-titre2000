@echo off
rem ============================================================================
rem  Compile soustitres2000.py en un seul exe : SousTitres2000.exe (a cote de ce .bat)
rem  Les autres modules (.py de ce dossier et dossier "interface") sont inclus
rem  automatiquement par Nuitka : ils doivent rester a cote.
rem
rem  Prerequis :
rem    - Python 3.14 avec requests, ctranslate2, sentencepiece, python-mpv
rem    - Visual Studio Build Tools (compilateur C de Microsoft)
rem  Nuitka, PySide6 (la fenetre) et libmpv-2.dll (le lecteur, version LGPL, la seule
rem  publiable avec le reste) sont recuperes automatiquement ci-dessous.
rem
rem  Pour lancer l'application sans la compiler : lancer.bat
rem
rem  A la fin, le dossier "publication" contient l'archive a mettre en ligne :
rem  l'exe et toutes les licences. Son nom vient de VERSION, ci-dessous.
rem
rem  GitHub peut aussi compiler : onglet Actions, "Compiler l'application" (.github\workflows\compiler.yml).
rem  VERSION sert aussi a compiler.sh et a la version publiee sur GitHub : ne la changer qu'ici.
rem
rem  Duree : 10 a 20 minutes. Le dossier "modeles" doit rester a cote de l'exe.
rem ============================================================================
setlocal
cd /d "%~dp0"

set SOURCE=soustitres2000.py
set SORTIE=SousTitres2000.exe
set VERSION=0.1.2

echo.
echo [1/5] Mise a jour de Nuitka, installation de PySide6 s'il manque...
python -m pip install --upgrade nuitka zstandard -q
if errorlevel 1 goto erreur
rem PySide6 : installe seulement s'il manque. Le mettre a jour a moitie derangerait le PySide6 complet d'autres projets
python -c "import PySide6.QtWidgets" 2>nul
if errorlevel 1 python -m pip install PySide6-Essentials -q
if errorlevel 1 goto erreur

echo.
echo [2/5] Verification des bibliotheques de l'application...
python -c "import requests, ctranslate2, sentencepiece, PySide6.QtWidgets; import importlib.util as u; assert u.find_spec('mpv')" 2>nul
if errorlevel 1 (
    echo Il manque une bibliotheque. Installez-les avec :
    echo     python -m pip install requests ctranslate2 sentencepiece python-mpv
    goto erreur
)

echo.
echo [3/5] libmpv-2.dll (lecteur integre)...
python publication.py mpv
if errorlevel 1 goto erreur
set "MPV_DLL=%~dp0mpv-lgpl\libmpv-2.dll"

echo.
echo [4/5] Compilation (10 a 20 minutes, c'est normal)...
python -m nuitka ^
    --onefile ^
    --enable-plugin=pyside6 ^
    --nofollow-import-to=tkinter ^
    --include-module=mpv ^
    --include-data-files="%MPV_DLL%=libmpv-2.dll" ^
    --include-data-files="%~dp0icone.ico=icone.ico" ^
    --include-data-dir="%~dp0interface\polices=interface\polices" ^
    --include-data-dir="%~dp0interface\images=interface\images" ^
    --noinclude-dlls=cudnn* ^
    --msvc=latest ^
    --assume-yes-for-downloads ^
    --windows-console-mode=disable ^
    --remove-output ^
    --output-dir="%~dp0." ^
    --output-filename=%SORTIE% ^
    --windows-icon-from-ico="%~dp0icone.ico" ^
    --product-name="Sous-titres 2000" ^
    --file-description="Recalage et traduction de sous-titres SRT" ^
    --product-version=%VERSION% ^
    --file-version=%VERSION% ^
    %SOURCE%
if errorlevel 1 goto erreur

echo.
echo [5/5] Archive a publier...
python publication.py zip %VERSION%
if errorlevel 1 goto erreur

echo.
echo Termine : %~dp0%SORTIE%
echo A mettre en ligne : l'archive .zip du dossier "publication"
rem Pas de pause sur GitHub (qui definit la variable CI) : personne ne pourrait appuyer sur une touche
if not defined CI pause
exit /b 0

:erreur
echo.
echo *** La compilation a echoue : voir les messages ci-dessus. ***
if not defined CI pause
exit /b 1
