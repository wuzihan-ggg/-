@echo off
cd /d "%~dp0"
if not exist .venv\.installed (
  py -3.12 -m venv .venv || exit /b 1
  .venv\Scripts\python -m pip install -r backend\requirements.txt || exit /b 1
  type nul > .venv\.installed
)
if not exist frontend\dist\index.html (
  pushd frontend
  call npm ci || exit /b 1
  call npm run build || exit /b 1
  popd
)
.venv\Scripts\python backend\launch.py
