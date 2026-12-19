#!/usr/bin/env bash
# Push updated jam_companion.py wirelessly to the Pimoroni Presto in OTA mode.
# Usage: ./push_ota.sh 192.168.1.55
set -euo pipefail

PRESTO_IP="${1:-192.168.1.55}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_FILE="${SCRIPT_DIR}/jam_companion.py"

python3 -m py_compile "${APP_FILE}"
echo "Syntax check OK. Pushing ${APP_FILE} -> http://${PRESTO_IP}/upload ..."
curl -fsS -X POST --data-binary @"${APP_FILE}" "http://${PRESTO_IP}/upload"
