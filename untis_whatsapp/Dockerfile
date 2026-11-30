# Overlay on the published WhatsApp add-on image: adds TTS-only calls (no OpenAI),
# Web UI allowlists for outgoing and incoming calls, and the bundled
# Home Assistant integration "Untis Benachrichtigungen".
FROM ghcr.io/moryoav/whatsapp-addon:3.5.0
RUN apk add --no-cache ffmpeg
COPY voice/calls.js voice/options.js voice/app.js voice/routes.js voice/allowlist.js voice/untis.js /app/voice/
COPY voice/bridge/bridge.py /app/voice/bridge/bridge.py
COPY webui/workspace.html webui/workspace.js webui/workspace.css /app/base/webui/
COPY untis_notify /app/untis_notify
