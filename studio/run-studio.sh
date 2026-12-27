#!/usr/bin/env bash
# Démarre le studio local sur http://localhost:8000
# Variables utiles : STUDIO_PORT (défaut 8000), STUDIO_HOST (défaut 127.0.0.1),
#                     STUDIO_WHISPER_MODEL=/chemin/modele-local (sinon transcription en mode démo),
#                     STUDIO_FONT_BOLD / STUDIO_FONT_REGULAR (polices pour les cartons de scène).
set -euo pipefail
cd "$(dirname "$0")"
exec "${PYTHON:-python3}" server.py "$@"
