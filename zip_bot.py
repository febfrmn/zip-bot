#!/usr/bin/env python3
"""zip-bot v6 — Full inline keyboard. No reply keyboard.

Flow:
  /start → inline menu (ZIP / 7z / tar.gz / Info)
  Klik format → "kirim file sekarang" → file masuk → langsung kompres
  Kirim file tanpa pilih → inline keyboard pilih format (ZIP/7z/tar/AI)

Local Bot API Server = download/upload sampai 2GB/file (bukan 20MB).
File diproses in-memory, ga disimpen.
"""
import asyncio, io, logging, os, subprocess, tempfile, time, zipfile
from functools import partial
from pathlib import Path

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardRemove
from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, filters, ContextTypes
from telegram.request import HTTPXRequest

_BIG_REQ = HTTPXRequest(read_timeout=3600, write_timeout=3600, connect_timeout=30, pool_timeout=60,
                        media_write_timeout=3600)

BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
if not BOT_TOKEN:
    raise SystemExit("BOT_TOKEN env missing")

OWNER_ID = int(os.environ.get("OWNER_ID", "0"))

LOCAL_API = os.environ.get("LOCAL_API", "").strip()
BASE_URL = f"{LOCAL_API}/bot" if LOCAL_API else None
BASE_FILE_URL = f"{LOCAL_API}/file/bot" if LOCAL_API else None

logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
log = logging.getLogger("zip-bot")

MAX_PER_FILE = 2000 * 1024 * 1024
MAX_TOTAL = 2000 * 1024 * 1024
LIMIT_LABEL = "2GB/file · 2GB/batch"


def sanitize(name: str) -> str:
    base = Path(name or "file").name
    return "".join(c for c in base if c not in '\\/:*?"<>|') or "file"


async def dl_bytes(obj, max_retries=3):
    last_err = None
    for attempt in range(max_retries):
        try:
            file = await obj.get_file()
            data = await file.download_as_bytearray()
            if not data:
                raise IOError("download kosong")
            return bytes(data)
        except Exception as e:
            last_err = e
            log.warning("dl attempt %d/%d gagal: %s", attempt + 1, max_retries, e)
            if attempt < max_retries - 1:
                await asyncio.sleep(2 * (attempt + 1))
    raise last_err


def make_zip(data, level=6):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=level) as zf:
        for n, d in data:
            zf.writestr(sanitize(n), d)
    return buf.getvalue()


def make_7z(data, level=5):
    with tempfile.TemporaryDirectory() as tmp:
        tmpd = Path(tmp)
        for n, d in data:
            (tmpd / sanitize(n)).write_bytes(d)
        out = tmpd / "out.7z"
        subprocess.run(["7z", "a", f"-mx={level}", str(out)] + [str(f) for f in tmpd.iterdir() if f.name != "out.7z"],
                       capture_output=True, timeout=600)
        return out.read_bytes() if out.exists() else b""


def make_targz(data, level=6):
    import tarfile
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", compresslevel=level) as tf:
        for n, d in data:
            ti = tarfile.TarInfo(name=sanitize(n))
            ti.size = len(d)
            tf.addfile(ti, io.BytesIO(d))
    return buf.getvalue()


FN = {"zip": make_zip, "7z": make_7z, "tar.gz": make_targz}
EXT = {"zip": ".zip", "7z": ".7z", "tar.gz": ".tar.gz"}


def fmt_time(s):
    return f"{s:.0f}s" if s < 60 else f"{s//60}m{s%60:.0f}s"


def fmt_size(b):
    b = max(b, 0)
    if b >= 1024**3:
        return f"{b/1024**3:.2f}GB"
    if b >= 1024**2:
        return f"{b/1024**2:.1f}MB"
    if b >= 1024:
        return f"{b/1024:.0f}KB"
    return f"{b}B"


# ── Inline Keyboards ──

def kb_main():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📦 ZIP", callback_data="m_zip"),
         InlineKeyboardButton("🗜 7z", callback_data="m_7z"),
         InlineKeyboardButton("📀 tar.gz", callback_data="m_tar")],
        [InlineKeyboardButton("🤖 Kirim ke AI", callback_data="m_ai")],
        [InlineKeyboardButton("ℹ️ Info", callback_data="m_info")],
    ])


def kb_fmt_pick(user_id: int = 0):
    """Inline keyboard muncul setelah file masuk — pilih format."""
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📦 ZIP", callback_data="z_zip_6"),
         InlineKeyboardButton("🗜 7z", callback_data="z_7z_5")],
        [InlineKeyboardButton("📀 tar.gz", callback_data="z_tar.gz_6"),
         InlineKeyboardButton("🤖 Kirim ke AI", callback_data="z_ai")],
    ])


def kb_back():
    return InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="m_back")]])


# ── Handlers ──

async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    ctx.user_data.clear()
    # Hapus old reply keyboard yang nempel dari versi lama (text harus non-empty)
    await msg.reply_text("✅", reply_markup=ReplyKeyboardRemove())
    await msg.reply_text(
        "*📦 CompressBot*\n\n"
        "Klik format di bawah, terus kirim file.\n"
        "Atau langsung kirim file — pilih format setelahnya.\n\n"
        f"Limit: {LIMIT_LABEL}",
        parse_mode="Markdown", reply_markup=kb_main())


async def info(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(
        "*ℹ️ CompressBot*\n\n"
        "• 📦 ZIP — kompatibel semua\n"
        "• 🗜 7z — rasio paling kecil\n"
        "• 📀 tar.gz — linux native\n"
        "• 🤖 Kirim ke AI — kirim file ke agent (owner only)\n\n"
        f"Limit: {LIMIT_LABEL}.\n"
        "File ga disimpen — memory only.",
        parse_mode="Markdown", reply_markup=kb_back())


async def handle_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    """Non-command text → show main menu."""
    await start(update, ctx)


async def cmd_fmt(update: Update, ctx: ContextTypes.DEFAULT_TYPE, fmt: str, label: str) -> None:
    """/zip /7z /tar → info aja, user kirim file sendiri."""
    await update.effective_message.reply_text(
        f"{label} mode.\nKirim file — pilih format setelahnya.",
        reply_markup=kb_main())


async def handle_files(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    """File masuk → download → tampilkan inline keyboard pilih format."""
    msg = update.effective_message
    if not msg:
        return

    items = []
    if msg.document:
        items.append((msg.document.file_name or "file.bin", msg.document, msg.document.file_size or 0))
    if msg.photo:
        items.append(("photo.jpg", msg.photo[-1], msg.photo[-1].file_size or 0))
    if msg.video:
        items.append((msg.video.file_name or "video.mp4", msg.video, msg.video.file_size or 0))
    if msg.audio:
        items.append((msg.audio.file_name or "audio.mp3", msg.audio, msg.audio.file_size or 0))
    if msg.voice:
        items.append(("voice.ogg", msg.voice, msg.voice.file_size or 0))
    if msg.animation:
        items.append((msg.animation.file_name or "anim.gif", msg.animation, msg.animation.file_size or 0))

    if not items:
        await start(update, ctx)
        return

    for name, _, sz in items:
        if sz > MAX_PER_FILE:
            await msg.reply_text(f"❌ {name} terlalu gede ({fmt_size(sz)} > {fmt_size(MAX_PER_FILE)}).", reply_markup=kb_main())
            return
    total = sum(sz for _, _, sz in items)
    if total > MAX_TOTAL:
        await msg.reply_text(f"❌ Total terlalu gede ({fmt_size(total)} > {fmt_size(MAX_TOTAL)}).", reply_markup=kb_main())
        return

    status = await msg.reply_text(f"⏳ Download {len(items)} file ({fmt_size(total)})...")
    try:
        files_data = []
        for name, fobj, _ in items:
            data = await dl_bytes(fobj)
            files_data.append((name, data))
    except Exception as e:
        log.exception("download failed")
        await status.edit_text(f"❌ Gagal download: {e}")
        return
    await status.delete()

    ctx.user_data["files"] = files_data
    ctx.user_data["total_sz"] = total

    # Mode "Kirim ke AI" dari menu → langsung simpen, tanpa pilih format
    if ctx.user_data.pop("send_to_ai", False):
        await save_to_ai(msg, ctx)
        return

    # Selalu tampilkan inline keyboard pilihan (ZIP/7z/tar/AI)
    await msg.reply_text(
        f"📁 {len(files_data)} file · {fmt_size(total)}\n\nPilih format:",
        reply_markup=kb_fmt_pick(msg.from_user.id if msg.from_user else 0))


async def compress_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    await q.answer()
    data = q.data
    msg = q.message

    # ── Menu callbacks ──
    if data == "m_back":
        return await q.edit_message_text("📦 CompressBot", reply_markup=kb_main())
    if data == "m_info":
        return await q.edit_message_text(
            "ℹ️ CompressBot\n\n"
            "• 📦 ZIP — kompatibel semua\n"
            "• 🗜 7z — rasio paling kecil\n"
            "• 📀 tar.gz — linux native\n"
            "• 🤖 Kirim ke AI — owner only\n\n"
            f"Limit: {LIMIT_LABEL}.\n"
            "File ga disimpen — memory only.",
            reply_markup=kb_back())
    if data == "m_zip":
        return await q.edit_message_text("📦 Mode ZIP dipilih.\nKirim file sekarang!", reply_markup=kb_back())
    if data == "m_7z":
        return await q.edit_message_text("🗜 Mode 7z dipilih.\nKirim file sekarang!", reply_markup=kb_back())
    if data == "m_tar":
        return await q.edit_message_text("📀 Mode tar.gz dipilih.\nKirim file sekarang!", reply_markup=kb_back())
    if data == "m_ai":
        if q.from_user.id != OWNER_ID:
            await q.answer()
            return await ctx.bot.send_message(q.message.chat.id, "Khusus owner 🙅")
        ctx.user_data["send_to_ai"] = True
        return await q.edit_message_text(
            "🤖 Kirim ke AI mode.\nKirim file sekarang — langsung kesimpen buat agent.",
            reply_markup=kb_back())

    # ── AI callback ──
    if data == "z_ai":
        if q.from_user.id != OWNER_ID:
            await q.answer()
            return await ctx.bot.send_message(q.message.chat.id, "Khusus owner 🙅")
        files = ctx.user_data.get("files")
        if not files:
            await q.edit_message_text("Session expired, kirim ulang file.")
            return
        await save_to_ai(msg, ctx)
        return

    # ── Compress callbacks: z_zip_6 / z_7z_5 / z_tar.gz_6 ──
    files = ctx.user_data.get("files")
    if not files:
        await q.edit_message_text("Session expired, kirim ulang file.")
        return

    parts = data.split("_", 2)
    if len(parts) == 3 and parts[0] == "z":
        await do_compress(msg, ctx, parts[1], int(parts[2]))


async def save_to_ai(msg, ctx) -> None:
    """Simpan file ke ~/workspace/ai-files/. Dipakai dari mode menu atau tombol z_ai."""
    files = ctx.user_data.get("files")
    if not files:
        await msg.reply_text("Session expired, kirim ulang file.")
        return
    ai_dir = Path(os.environ.get("AI_DIR", str(Path.home() / "ai-files")))
    ai_dir.mkdir(parents=True, exist_ok=True)
    saved = []
    try:
        for name, data_bytes in files:
            safe = sanitize(name)
            ts = int(time.time())
            dest = ai_dir / f"{ts}_{safe}"
            dest.write_bytes(data_bytes)
            saved.append((dest.name, len(data_bytes)))
        ctx.user_data.pop("files", None)
        ctx.user_data.pop("total_sz", None)
        lines = "\n".join(f"• {n} — {fmt_size(sz)}" for n, sz in saved)
        await msg.reply_text(
            f"🤖 Kirim ke AI — tersimpan!\n\n{lines}\n\n📂 {ai_dir}\n\nFile siap diambil agent. ✅")
    except Exception as e:
        log.exception("ai save failed")
        await msg.reply_text(f"❌ Gagal simpan ke AI: {e}")


async def do_compress(msg, ctx, fmt, level):
    files = ctx.user_data.pop("files", [])
    total_sz = ctx.user_data.pop("total_sz", 1)
    if not files:
        await msg.reply_text("Session expired.")
        return

    fn = FN.get(fmt)
    if not fn:
        await msg.reply_text(f"Format {fmt} gak dikenal.")
        return

    stat = await msg.reply_text(f"⏳ Kompres {len(files)} file → {fmt}")
    try:
        t0 = time.time()
        result = await asyncio.to_thread(fn, files, level)
        el = time.time() - t0
    except FileNotFoundError:
        await stat.edit_text("❌ 7z ga terinstall — apt install p7zip-full")
        return
    except Exception as e:
        log.exception("compress failed")
        await stat.edit_text(f"❌ Gagal: {e}")
        return

    if not result:
        await stat.edit_text("❌ Hasil kosong.")
        return

    fname = f"archive_{int(time.time())}{EXT[fmt]}"
    ratio = (1 - len(result) / total_sz) * 100 if total_sz else 0
    try:
        await msg.reply_document(
            document=io.BytesIO(result), filename=fname,
            caption=f"✅ {len(files)} file · {fmt_size(len(result))} · {ratio:.0f}% lebih kecil · {fmt_time(el)}")
    except Exception as e:
        log.exception("reply failed")
        await stat.edit_text(f"❌ Gagal kirim: {e}")
        return
    await stat.delete()


async def global_error_handler(update: object, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    """Catch all errors → log + notify user. Prevents silent dead buttons."""
    log.exception("Unhandled error: %s", ctx.error)
    if isinstance(update, Update) and update.effective_chat:
        try:
            await ctx.bot.send_message(
                update.effective_chat.id,
                f"❌ Error: {type(ctx.error).__name__}: {ctx.error}",
                reply_markup=kb_main())
        except Exception:
            pass


def main() -> None:
    builder = Application.builder().token(BOT_TOKEN)
    if BASE_URL:
        builder = builder.base_url(BASE_URL).base_file_url(BASE_FILE_URL)
        log.info("Using LOCAL Bot API: %s (2GB limit)", LOCAL_API)
    else:
        log.warning("LOCAL_API not set — falling back to cloud (20MB limit)")
    builder = builder.request(_BIG_REQ).get_updates_request(_BIG_REQ)
    app = builder.build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("info", info))
    app.add_handler(CommandHandler("zip", partial(cmd_fmt, fmt="zip", label="ZIP")))
    app.add_handler(CommandHandler("7z", partial(cmd_fmt, fmt="7z", label="7z")))
    app.add_handler(CommandHandler("tar", partial(cmd_fmt, fmt="tar.gz", label="tar.gz")))
    app.add_handler(CommandHandler("targz", partial(cmd_fmt, fmt="tar.gz", label="tar.gz")))
    app.add_handler(CommandHandler("gzip", partial(cmd_fmt, fmt="tar.gz", label="tar.gz")))
    app.add_handler(CommandHandler("gz", partial(cmd_fmt, fmt="tar.gz", label="tar.gz")))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    app.add_handler(MessageHandler(filters.ATTACHMENT & ~filters.COMMAND, handle_files))
    app.add_handler(CallbackQueryHandler(compress_cb))
    app.add_error_handler(global_error_handler)
    log.info("zip-bot v6 running (full inline)")
    app.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)


if __name__ == "__main__":
    main()
