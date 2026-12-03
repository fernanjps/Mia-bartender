#!/usr/bin/env bash
set -u

APP_DIR="$HOME/proyecto_mia"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
export PYTHONUNBUFFERED=1

# Asegurar salida de audio del adaptador USB al máximo
amixer -c 2 sset Speaker 100% unmute >/dev/null 2>&1 || true
wpctl set-volume @DEFAULT_AUDIO_SINK@ 1.35 >/dev/null 2>&1 || true

# Arrancar server.py solo si no está ya corriendo
if ! pgrep -f '[p]royecto_mia/server\.py' >/dev/null 2>&1; then
    cd "$APP_DIR" && nohup "$APP_DIR/venv/bin/python" -u "$APP_DIR/server.py" >> "$APP_DIR/mia_server.log" 2>&1 &
fi

# Esperar hasta 30 segundos (en pasos de 0.5s) a que Flask/SocketIO responda en localhost:5000
for _ in $(seq 1 60); do
    if curl -sf http://localhost:5000/favicon.ico >/dev/null 2>&1; then
        break
    fi
    sleep 0.5
done

# Lanzar Chromium en pantalla completa (modo kiosko, sin pedir clave del llavero)
if ! pgrep -f 'chromium.*--kiosk' >/dev/null 2>&1; then
    nohup chromium --kiosk --password-store=basic --no-first-run --disable-session-crashed-bubble --disable-features=TranslateUI --check-for-update-interval=31536000 --noerrdialogs --disable-infobars --autoplay-policy=no-user-gesture-required http://localhost:5000 >> "$APP_DIR/mia_kiosk.log" 2>&1 &
fi
