@echo off
rem One command: provision the bridge binaries into bridge\bin\.
rem Wave 63: binaries are no longer committed to git. Present ->
rem keep; missing -> fetch the sha256-pinned GitHub Release
rem artifact (bridge\ARTIFACTS.json); no artifact -> build from
rem source; neither -> labelled setup card. Owner stop:
rem NM_BRIDGE_PROVISION_STOP=1. See docs\BRIDGE_RELEASE_ARTIFACTS.md.
rem   bridge\fetch.bat [--check^|--fetch-only^|--all-platforms^|--json]
setlocal
cd /d "%~dp0.."
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 -m nomorals.bridge_artifacts --ensure --bridge all %*
) else (
  python -m nomorals.bridge_artifacts --ensure --bridge all %*
)
endlocal
