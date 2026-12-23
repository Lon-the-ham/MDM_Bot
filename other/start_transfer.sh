#!/bin/bash
source ~/.bashrc
cd "$(dirname "$0")" || exit 1
# use the virtual environment's python if there is one, else the system python (as start_discordbot.sh)
PYTHON="$HOME/.env/bin/python"
[ -x "$PYTHON" ] || PYTHON=/usr/bin/python3
"$PYTHON" transfer_v3_to_v4.py
