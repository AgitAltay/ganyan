@echo off
title Ganyan GitHub Bulut Yayinlayici
cd /d "%~dp0"
echo ========================================================
echo  Ganyan Intelligence - GitHub 7/24 Bulut Yayin Araci
echo ========================================================
if not exist ".git" (
    git init -b main
)
echo Statik mobil veri paketi guncelleniyor...
".venv\Scripts\python.exe" -m backend.cli export-static
echo.
set /p REPO_URL="GitHub depo URL'sini yapistirin (orn: https://github.com/kullanici/ganyan.git): "
if not "%REPO_URL%"=="" (
    git remote remove origin 2>nul
    git remote add origin %REPO_URL%
)
git add .
git commit -m "feat: Ganyan Intelligence 7/24 bulut ve T-30 dk motoru"
git push -u origin main
echo.
echo Yukleme tamamlandi! Simdi GitHub / Settings / Pages / Source: GitHub Actions secin
echo ve Settings / Secrets / Actions altina TELEGRAM_BOT_TOKEN ile TELEGRAM_CHAT_ID ekleyin.
pause
