@echo off
title Ganyan Buluttan Yerel Senkronizasyon
cd /d "%~dp0"
echo Buluttaki (ganyan-state) guncel veritabani, modeller ve hafiza cekiliyor...
git fetch origin ganyan-state --depth=1
if errorlevel 1 (
    echo HATA: ganyan-state dali henuz bulunamadi. Once GitHub Actions bir kez calismalidir.
    pause
    exit /b 1
)
if not exist "cloud_state" mkdir cloud_state
git show FETCH_HEAD:ganyan_state_bundle.tar.gz > cloud_state\ganyan_state_bundle.tar.gz
".venv\Scripts\python.exe" -m backend.cli unpack-state --file cloud_state\ganyan_state_bundle.tar.gz
echo.
echo Senkronizasyon tamamlandi! start_ganyan.bat ile yerel paneli acabilirsiniz.
pause
