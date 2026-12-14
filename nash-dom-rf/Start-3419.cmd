@echo off
setlocal
set "PSK_BIND_IP=0.0.0.0"
set "PSK_PORT=3419"
set "PSK_PUBLIC_BASE_URL=http://192.168.51.220:3419"
docker compose -p psk-domrf-7092 -f "%~dp0compose.yaml" up -d --build
if errorlevel 1 (
  echo Docker Compose could not start the catalog.
  pause
  exit /b 1
)
start "" "%PSK_PUBLIC_BASE_URL%/"
