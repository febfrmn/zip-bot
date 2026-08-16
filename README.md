# zip-bot — Telegram Compression Bot 📦

Bot Telegram untuk kompres file jadi **ZIP / 7z / tar.gz** — full inline keyboard, no reply keyboard. File diproses in-memory, gak disimpan.

**v6** — fitur:
- 📦 ZIP (level 6) · 🗜 7z (level 5) · 📀 tar.gz (level 6)
- 🤖 Kirim ke AI — simpan file ke folder agent (owner only)
- 2GB/file · 2GB/batch (dengan Local Bot API Server)
- Download retry 3x, global error handler (gak ada tombol mati)

## Setup

```bash
git clone https://github.com/febfrmn/zip-bot.git
cd zip-bot
python3 -m venv venv
./venv/bin/pip install -r requirements.txt
cp bot.env.example bot.env
# isi BOT_TOKEN (dari @BotFather) + OWNER_ID (user ID lo)
chmod +x start.sh
./start.sh
```

### Local Bot API Server (opsional, buat limit 2GB)

Tanpa ini bot jalan di limit cloud 20MB/file. Buat 2GB:

```bash
# https://github.com/tdlib/telegram-bot-api
telegram-bot-api --api-id=API_ID --api-hash=API_HASH --local
# terus set di bot.env:
LOCAL_API=http://127.0.0.1:8081
```

## Env Vars

| Var | Wajib | Default | Keterangan |
|-----|-------|---------|------------|
| `BOT_TOKEN` | ✅ | — | Token dari @BotFather |
| `OWNER_ID` | ✅ | `0` | Telegram user ID owner (akses "Kirim ke AI") |
| `LOCAL_API` | ❌ | — | Base URL Local Bot API (limit 2GB) |
| `AI_DIR` | ❌ | `~/ai-files` | Folder simpan "Kirim ke AI" |

## Run via systemd

```
[Unit]
Description=zip-bot
After=network.target

[Service]
WorkingDirectory=/opt/zip-bot
ExecStart=/opt/zip-bot/start.sh
Restart=always

[Install]
WantedBy=multi-user.target
```

## Lisensi

FEB-FRMN Source-Available — non-commercial / no-resale. Credit ke [@febfrmn](https://github.com/febfrmn).
