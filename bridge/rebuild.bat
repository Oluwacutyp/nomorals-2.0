@echo off
rem Rebuild the WhatsApp bridge binaries from current sources
rem (wave 49 pipeline: stale-check, toolchain check, staged build,
rem handshake verification, atomic swap, rollback backup).
rem   bridge\rebuild.bat [--check^|--dry-run^|--force^|--rollback]
setlocal
cd /d "%~dp0.."
py -3 -m nomorals.social.chat.whatsapp_bridge_rebuild %*
if errorlevel 1 python -m nomorals.social.chat.whatsapp_bridge_rebuild %*
endlocal
