@echo off
setlocal
set "BASE=%~dp0"
set "APPDATA=%BASE%datos\Roaming"
set "LOCALAPPDATA=%BASE%datos\Local"
set "XDG_DATA_HOME=%BASE%datos\share"
set "XDG_CONFIG_HOME=%BASE%datos\config"
set "XDG_CACHE_HOME=%BASE%cache"
set "ARGOS_PACKAGES_DIR=%BASE%datos\argos"
set "ARGOS_TRANSLATE_PACKAGE_DIR=%ARGOS_PACKAGES_DIR%"
set "HF_HOME=%BASE%cache\huggingface"
set "HF_HUB_CACHE=%HF_HOME%\hub"
set "HF_XET_CACHE=%HF_HOME%\xet"
set "HF_HUB_DISABLE_TELEMETRY=1"
set "HF_HUB_DISABLE_XET=1"
set "HF_HUB_OFFLINE=1"
set "HF_HUB_DISABLE_SYMLINKS=1"
set "STANZA_RESOURCES_DIR=%BASE%datos\stanza"
set "PIP_CACHE_DIR=%BASE%cache\pip"
set "TEMP=%BASE%tmp"
set "TMP=%TEMP%"
set "PYTHONNOUSERSITE=1"
set "PYTHONPATH="
set "PYTHONHOME="
if not exist "%BASE%runtime\python.exe" (
    echo Falta runtime\python.exe. Consulta INSTALAR-TERPI.md.
    exit /b 1
)
if not exist "%TEMP%" mkdir "%TEMP%"
pushd "%BASE%terpi"
if "%~1"=="" (
    "%BASE%runtime\python.exe" -I Terpi.py
) else (
    "%BASE%runtime\python.exe" -I %*
)
set "RESULT=%ERRORLEVEL%"
popd
exit /b %RESULT%
