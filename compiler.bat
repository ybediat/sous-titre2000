@echo off
rem ============================================================================
rem  Compile soustitre20003.py en un seul exe : SousTitres2000.exe (a cote de ce .bat)
rem  Les autres modules (tous les .py de ce dossier, sauf tests)
rem  sont suivis et inclus automatiquement par Nuitka : ils doivent rester a cote.
rem
rem  Prerequis (deja presents sur ce PC le 29/11/2026) :
rem    - Python 3.14 avec pysrt, requests, ctranslate2, sentencepiece, python-mpv
rem    - Visual Studio Build Tools (compilateur C de Microsoft)
rem    - libmpv-2.dll (moteur video du lecteur integre), INCLUSE dans l'exe :
rem      prise a cote de ce .bat si elle y est, sinon dans Stremio.
rem      L'exe fonctionne donc sur un PC sans mpv ni Stremio.
rem    - icone.ico (icone de l'exe), a cote de ce .bat
rem  Nuitka est installe / mis a jour automatiquement ci-dessous.
rem
rem  Duree : 8 a 15 minutes. Le dossier "modeles" doit rester a cote de l'exe.
rem  Taille : ~70 Mo au lieu de ~37 Mo (la DLL fait 118 Mo, compressee dans l'exe).
rem ============================================================================
setlocal
cd /d "%~dp0"

set SOURCE=soustitre20003.py
set SORTIE=SousTitres2000.exe
set VERSION=3.1

echo.
echo [1/4] Installation / mise a jour de Nuitka...
python -m pip install --upgrade nuitka zstandard -q
if errorlevel 1 goto erreur

echo.
echo [2/4] Verification des bibliotheques de l'application...
python -c "import pysrt, requests, ctranslate2, sentencepiece, tkinter; import importlib.util as u; assert u.find_spec('mpv')" 2>nul
if errorlevel 1 (
    echo Il manque une bibliotheque. Installez-les avec :
    echo     python -m pip install pysrt requests ctranslate2 sentencepiece python-mpv
    goto erreur
)

echo.
echo [3/4] Recherche de libmpv-2.dll (lecteur integre)...
set MPV_DLL=
if exist "%~dp0libmpv-2.dll" set "MPV_DLL=%~dp0libmpv-2.dll"
if not defined MPV_DLL if exist "%LOCALAPPDATA%\Programs\Stremio\libmpv-2.dll" set "MPV_DLL=%LOCALAPPDATA%\Programs\Stremio\libmpv-2.dll"
if not defined MPV_DLL (
    echo libmpv-2.dll introuvable : copiez-la a cote de ce .bat, puis relancez.
    echo On la trouve dans Stremio, ou dans les archives "mpv-dev-x86_64" de mpv pour Windows.
    goto erreur
)
echo     %MPV_DLL%

echo.
echo [4/4] Compilation (8 a 15 minutes, c'est normal)...
python -m nuitka ^
    --onefile ^
    --enable-plugin=tk-inter ^
    --include-module=mpv ^
    --include-data-files="%MPV_DLL%=libmpv-2.dll" ^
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
echo Termine : %~dp0%SORTIE%
pause
exit /b 0

:erreur
echo.
echo *** La compilation a echoue : voir les messages ci-dessus. ***
pause
exit /b 1
