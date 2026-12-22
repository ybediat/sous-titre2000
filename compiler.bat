@echo off
rem ============================================================================
rem  Compile soustitre20003.py en un seul exe : SousTitres2000.exe (a cote de ce .bat)
rem  Les autres modules (tous les .py de ce dossier, sauf tests)
rem  sont suivis et inclus automatiquement par Nuitka : ils doivent rester a cote.
rem
rem  Prerequis (deja presents sur ce PC le 29/11/2026) :
rem    - Python 3.14 avec requests, ctranslate2, sentencepiece, python-mpv
rem    - Visual Studio Build Tools (compilateur C de Microsoft)
rem    - libmpv-2.dll (moteur video du lecteur integre), INCLUSE dans l'exe :
rem      telechargee automatiquement dans mpv-lgpl (version LGPL, la seule publiable
rem      avec le reste). L'exe fonctionne donc sur un PC sans mpv ni Stremio.
rem    - icone.ico (icone de l'exe), a cote de ce .bat
rem  Nuitka est installe / mis a jour automatiquement ci-dessous.
rem
rem  A la fin, le dossier "publication" contient l'archive a mettre en ligne :
rem  l'exe et toutes les licences. Son nom vient de PUBLICATION, ci-dessous.
rem
rem  Duree : 8 a 15 minutes. Le dossier "modeles" doit rester a cote de l'exe.
rem  Taille : ~70 Mo au lieu de ~37 Mo (la DLL fait 118 Mo, compressee dans l'exe).
rem ============================================================================
setlocal
cd /d "%~dp0"

set SOURCE=soustitre20003.py
set SORTIE=SousTitres2000.exe
set VERSION=3.1
set PUBLICATION=3.1-beta1

echo.
echo [1/5] Installation / mise a jour de Nuitka...
python -m pip install --upgrade nuitka zstandard -q
if errorlevel 1 goto erreur

echo.
echo [2/5] Verification des bibliotheques de l'application...
python -c "import requests, ctranslate2, sentencepiece, tkinter; import importlib.util as u; assert u.find_spec('mpv')" 2>nul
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
echo [4/5] Compilation (8 a 15 minutes, c'est normal)...
python -m nuitka ^
    --onefile ^
    --enable-plugin=tk-inter ^
    --include-module=mpv ^
    --include-data-files="%MPV_DLL%=libmpv-2.dll" ^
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
python publication.py zip %PUBLICATION%
if errorlevel 1 goto erreur

echo.
echo Termine : %~dp0%SORTIE%
echo A mettre en ligne : l'archive .zip du dossier "publication"
pause
exit /b 0

:erreur
echo.
echo *** La compilation a echoue : voir les messages ci-dessus. ***
pause
exit /b 1
