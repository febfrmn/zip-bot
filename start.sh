#!/bin/bash
# zip-bot service wrapper — jalankan dari mana aja
cd "$(dirname "$0")"
set -a; [ -f bot.env ] && source bot.env; set +a
exec ./venv/bin/python zip_bot.py
