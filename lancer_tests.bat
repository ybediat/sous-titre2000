@echo off
rem Verifie le programme apres une modification : a lancer avant compiler.bat (moins d'une minute)
setlocal
cd /d "%~dp0"
python -m unittest discover -s tests -t .
set RESULTAT=%errorlevel%
echo.
if not "%RESULTAT%"=="0" (echo *** Au moins un test a echoue : voir ci-dessus. ***) else (echo Tout va bien.)
pause
