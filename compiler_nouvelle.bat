@echo off
rem ============================================================================
rem  NOUVELLE INTERFACE : compile soustitres2000.py en SousTitres2000-nouveau.exe
rem  L'ancienne interface se compile toujours avec compiler.bat (SousTitres2000.exe) :
rem  les deux exe peuvent rester cote a cote.
rem
rem  Pour essayer sans compiler : lancer_nouvelle.bat
rem
rem  Prerequis : comme compiler.bat, plus PySide6 (installe tout seul ci-dessous).
rem  Pas d'archive a publier pour l'instant : c'est une version d'essai, et il faudrait
rem  y joindre les licences de Qt / PySide6 (LGPL) et de la police Archivo (OFL).
rem
rem  Duree : 10 a 20 minutes. Le dossier "modeles" doit rester a cote de l'exe.
rem ============================================================================
setlocal
cd /d "%~dp0"

set SOURCE=soustitres2000.py
set SORTIE=SousTitres2000-nouveau.exe
set VERSION=0.2.0

echo.
echo [1/4] Installation / mise a jour de Nuitka et PySide6...
python -m pip install --upgrade nuitka zstandard PySide6-Essentials -q
if errorlevel 1 goto erreur

echo.
echo [2/4] Verification des bibliotheques de l'application...
python -c "import requests, ctranslate2, sentencepiece, PySide6.QtWidgets; import importlib.util as u; assert u.find_spec('mpv')" 2>nul
if errorlevel 1 (
    echo Il manque une bibliotheque. Installez-les avec :
    echo     python -m pip install requests ctranslate2 sentencepiece python-mpv
    goto erreur
)

echo.
echo [3/4] libmpv-2.dll (lecteur integre)...
python publication.py mpv
if errorlevel 1 goto erreur
set "MPV_DLL=%~dp0mpv-lgpl\libmpv-2.dll"

echo.
echo [4/4] Compilation (10 a 20 minutes, c'est normal)...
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
echo Termine : %~dp0%SORTIE%
pause
exit /b 0

:erreur
echo.
echo *** La compilation a echoue : voir les messages ci-dessus. ***
pause
exit /b 1
