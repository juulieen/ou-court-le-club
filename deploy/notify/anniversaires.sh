#!/bin/sh
# Lancé par supercronic chaque heure de 8h à 21h. BIRTHDAY_ARGS="" => dry-run
# (défaut, sûr) ; BIRTHDAY_ARGS="--live" => envoi réel vers BIRTHDAY_CHAT_ID.
# Le message part au premier essai qui passe, puis la journée est marquée.
set -eu
echo "[anniversaires] $(date -u +%FT%TZ) run (args='${BIRTHDAY_ARGS:-}')"
exec python /app/anniversaires.py today ${BIRTHDAY_ARGS:-}
