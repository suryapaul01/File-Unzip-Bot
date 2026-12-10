import asyncio
import os
import random
import re
import time

from PIL import Image
from pyrogram import Client, filters
from pyrogram.enums import ParseMode
from pyrogram.errors import FloodWait, MessageNotModified
from pyrogram.types import Message

from config import DOWNLOAD_DIR, MAX_CONCURRENT_DOWNLOADS, MAX_FILES_PER_ARCHIVE
from database.database import bot_config_collection
from database.user_settings_helper import get_user_settings
from plugins.cancel import start_process, end_process, is_cancelled, is_busy, update_process
from plugins.force_sub import check_force_subscription
from utils.file_handler import download_file, extract_archive, get_all_files, cleanup_files, safe_name
from utils.filename_transformer import transform_filename, render_caption, get_file_type, safe_output_name
from utils.helpers import format_size, format_duration, progress_bar, esc, is_archive_file
from utils.quota_manager import check_user_quota, check_file_size, increment_user_quota

# Only a few archives are processed at once (disk and RAM are small on free hosting)
TASK_SLOTS = asyncio.Semaphore(MAX_CONCURRENT_DOWNLOADS)

# Telegram limit for files sent by bots
MAX_UPLOAD_SIZE = 2000 * 1024 * 1024

LINK_RE = re.compile(
    r"(?:https?://)?(?:www\.)?(?:t|telegram)\.me/(c/)?([A-Za-z0-9_]+)/(?:\d+/)?(\d+)",
    re.IGNORECASE,
)


class Cancelled(Exception):
    pass


def _is_stop(exc):
    """pyrogram's StopTransmission (raised when /cancel stops a transfer)"""
    return "stoptransmission" in type(exc).__name__.lower()


async def safe_edit(message, text, **kwargs):
    try:
        await message.edit_text(text, **kwargs)
    except MessageNotModified:
        pass
    except FloodWait as e:
        await asyncio.sleep(min(e.value, 30))
    except Exception:
        pass


def make_progress(client, status_msg, user_id, title):
    """Progress callback for downloads/uploads: updates every ~8s, stops on /cancel"""
    state = {"last": 0.0, "start": time.time()}

    async def progress(current, total):
        if is_cancelled(user_id):
            client.stop_transmission()
        now = time.time()
        if not total or current >= total or now - state["last"] < 8:
            return
        state["last"] = now
        elapsed = now - state["start"]
        speed = current / elapsed if elapsed > 0 else 0
        eta = (total - current) / speed if speed > 0 else 0
        await safe_edit(
            status_msg,
            f"<b>{title}</b>\n\n"
            f"{progress_bar(current, total, width=15)}\n"
            f"<b>Size:</b> {format_size(current)} / {format_size(total)}\n"
            f"<b>Speed:</b> {format_size(speed)}/s\n"
            f"<b>ETA:</b> {format_duration(eta)}\n\n"
            f"Use /cancel to stop",
            parse_mode=ParseMode.HTML,
        )

    return progress


def parse_password(text):
    """/unzip "pass word" → pass word ; /unzip pass → pass"""
    parts = (text or "").split(maxsplit=1)
    if len(parts) < 2:
        return None
    value = parts[1].strip()
    match = re.fullmatch(r'"(.*)"|\'(.*)\'|“(.*)”', value, re.DOTALL)
    if match:
        value = next(g for g in match.groups() if g is not None)
    return value or None


@Client.on_message(filters.command("unzip") & filters.private)
async def unzip_command(client: Client, message: Message):
    """Handle /unzip command"""
    user_id = message.from_user.id

    is_subscribed, buttons = await check_force_subscription(client, user_id)
    if not is_subscribed:
        await message.reply_text(
            "❌ **Access Denied!**\n\n"
            "You must join the following channels to use this bot:",
            reply_markup=buttons
        )
        return

    args = (message.text or "").split(maxsplit=1)
    arg_text = args[1].strip() if len(args) > 1 else ""

    # /unzip https://t.me/channel/123 [password]
    link_match = LINK_RE.match(arg_text)
    if link_match:
        rest = arg_text[link_match.end():].strip()
        await handle_telegram_link(client, message, link_match.group(0), parse_password(f"x {rest}"))
        return

    replied_msg = message.reply_to_message
    if not replied_msg:
        await message.reply_text(
            "❌ **Invalid Usage!**\n\n"
            "Please reply to a file or Telegram link with:\n"
            "• `/unzip` - for files without password\n"
            "• `/unzip \"password\"` - for password-protected files"
        )
        return

    password = parse_password(message.text)

    if replied_msg.document:
        await handle_file_extraction(client, message, replied_msg, password)
        return

    link_text = replied_msg.text or replied_msg.caption or ""
    found = LINK_RE.search(link_text)
    if found:
        await handle_telegram_link(client, message, found.group(0), password)
        return

    if replied_msg.video or replied_msg.audio or replied_msg.photo:
        await message.reply_text("❌ That is not an archive. Send the ZIP/RAR/7Z file as a **file** (document).")
        return

    await message.reply_text("❌ Please reply to a file or Telegram file link!")


async def handle_telegram_link(client: Client, message: Message, link: str, password: str):
    """Handle file extraction from a t.me link"""
    match = LINK_RE.search(link)
    if not match:
        await message.reply_text(
            "❌ Invalid link!\n\n"
            "Expected: `https://t.me/channelname/123` or `https://t.me/c/1234567890/123`"
        )
        return

    is_private, chat, msg_id = match.group(1), match.group(2), int(match.group(3))
    if is_private:
        if not chat.isdigit():
            await message.reply_text("❌ Invalid private channel link format!\n\nExpected: `https://t.me/c/1234567890/123`")
            return
        chat_id = int("-100" + chat)
    else:
        chat_id = chat

    try:
        file_msg = await client.get_messages(chat_id, msg_id)
    except Exception as e:
        error_str = str(e).lower()
        if any(x in error_str for x in ("peer_id_invalid", "peer id invalid", "channel_private", "channel_invalid",
                                        "username_not_occupied", "username_invalid")):
            await message.reply_text(
                "❌ Cannot access this channel!\n\n"
                "**Possible reasons:**\n"
                "• Channel is private and bot is not a member\n"
                "• Invalid link\n\n"
                "**For private channels:**\n"
                "Make sure the bot is added to the channel as admin."
            )
        else:
            await message.reply_text(f"❌ Error accessing message: {esc(e)}")
        return

    if not file_msg or getattr(file_msg, "empty", False) or not file_msg.document:
        await message.reply_text(
            "❌ No file found at the provided link!\n\n"
            "Make sure the link points to a message with a file attachment."
        )
        return

    await handle_file_extraction(client, message, file_msg, password)


async def prepare_thumbnail(client, settings, user_id):
    """Download the saved thumbnail and make it Telegram-ready (JPEG, max 320px)"""
    thumb = settings.get('thumbnail')
    if not thumb:
        return None
    if os.path.isfile(thumb):
        return thumb
    os.makedirs(DOWNLOAD_DIR, exist_ok=True)
    target = os.path.join(DOWNLOAD_DIR, f"thumb_{user_id}_{random.randint(10000, 99999)}.jpg")
    downloaded = None
    try:
        downloaded = await client.download_media(thumb, file_name=target + ".src")
        if not downloaded:
            return None
        with Image.open(downloaded) as img:
            img = img.convert("RGB")
            img.thumbnail((320, 320))
            img.save(target, "JPEG", quality=85)
        return target
    except Exception as e:
        print(f"Thumbnail error for {user_id}: {e}")
        return None
    finally:
        if downloaded and os.path.isfile(downloaded):
            os.remove(downloaded)


async def send_extracted_file(client, user_id, path, name, caption, settings, thumb, progress):
    """Send one file following the user's settings. Returns the sent message
    (None when the upload was stopped by /cancel)."""

    async def attempt(cap):
        common = dict(chat_id=user_id, caption=cap or "", parse_mode=ParseMode.HTML, progress=progress)
        if not settings.get('upload_as_document', True):
            file_type = get_file_type(name)
            try:
                if file_type == 'photo' and os.path.getsize(path) <= 10 * 1024 * 1024:
                    return await client.send_photo(photo=path, **common)
                if file_type == 'video':
                    return await client.send_video(
                        video=path, file_name=name, thumb=thumb, supports_streaming=True, **common
                    )
            except FloodWait:
                raise
            except Exception as e:
                if _is_stop(e):
                    raise
                # Telegram didn't accept it as a photo/video: send it as a file instead
        return await client.send_document(
            document=path, file_name=name, thumb=thumb, force_document=True, **common
        )

    for _ in range(3):
        try:
            try:
                return await attempt(caption)
            except FloodWait:
                raise
            except Exception as e:
                text = str(e).upper()
                if caption and not _is_stop(e) and ("CAPTION" in text or "ENTIT" in text or "PARSE" in text):
                    return await attempt(None)  # bad or too long caption: send without it
                raise
        except FloodWait as e:
            await asyncio.sleep(e.value + 1)
    raise RuntimeError("Telegram kept asking to wait (flood limit)")


async def handle_file_extraction(client: Client, message: Message, file_message: Message, password: str):
    """Check limits, then queue the extraction"""
    user_id = message.from_user.id

    file = file_message.document
    file_name = safe_name(file.file_name, f"file_{file_message.id}")
    file_size = file.file_size or 0

    if not is_archive_file(file_name):
        ext = file_name.lower().rsplit('.', 1)[-1] if '.' in file_name else ''
        await message.reply_text(
            f"❌ <b>Unsupported File Type!</b>\n\n"
            f"File: <code>{esc(file_name)}</code>\n"
            f"Extension: <code>.{esc(ext)}</code>\n\n"
            f"Please send only compressed files:\n"
            f".zip, .rar, .7z, .tar, .tar.gz, .tgz, .gz, .bz2, .xz",
            parse_mode=ParseMode.HTML,
        )
        return

    if is_busy(user_id):
        await message.reply_text("⏳ You already have an extraction running.\nWait for it to finish, or send /cancel to stop it.")
        return

    can_proceed, quota_msg, tier = check_user_quota(user_id)
    if not can_proceed:
        await message.reply_text(quota_msg)
        return

    can_proceed, size_msg = check_file_size(user_id, file_size)
    if not can_proceed:
        await message.reply_text(size_msg)
        return

    start_process(user_id, 'extraction', filename=file_name, status='queued')

    paths = []
    status_msg = None
    try:
        status_msg = await message.reply_text(
            f"<b>📦 Processing Archive</b>\n\n"
            f"<b>File:</b> <code>{esc(file_name)}</code>\n"
            f"<b>Size:</b> {format_size(file_size)}\n\n"
            f"⏳ Starting download...\n\n"
            f"Use /cancel to stop",
            parse_mode=ParseMode.HTML,
        )
        if TASK_SLOTS.locked():
            await safe_edit(
                status_msg,
                f"⏳ <b>Waiting in queue...</b>\n\n<code>{esc(file_name)}</code>\n"
                f"Other files are being extracted right now. Yours starts automatically.\n\n"
                f"Use /cancel to stop",
                parse_mode=ParseMode.HTML,
            )
        async with TASK_SLOTS:
            if is_cancelled(user_id):
                raise Cancelled()
            await process_archive(client, message, file_message, status_msg, file_name, file_size, password, paths)
    except Cancelled:
        await safe_edit(status_msg, "⏸️ Process cancelled by user.")
    except Exception as e:
        if _is_stop(e) or is_cancelled(user_id):
            await safe_edit(status_msg, "⏸️ Process cancelled by user.")
        else:
            print(f"Extraction error for {user_id}: {e!r}")
            if status_msg:
                await safe_edit(status_msg, f"❌ An error occurred: {esc(e)}", parse_mode=ParseMode.HTML)
    finally:
        end_process(user_id)
        await cleanup_files(paths)


async def process_archive(client, message, file_message, status_msg, file_name, file_size, password, paths):
    user_id = message.from_user.id

    # Download
    update_process(user_id, status='downloading')
    file_path, _, _ = await download_file(
        client, file_message, make_progress(client, status_msg, user_id, "📥 Downloading")
    )
    if file_path:
        paths.append(file_path)
    if is_cancelled(user_id):
        raise Cancelled()
    if not file_path or not os.path.isfile(file_path):
        await safe_edit(status_msg, "❌ Failed to download file!")
        return

    # Extract
    update_process(user_id, status='extracting')
    await safe_edit(status_msg, "📂 Extracting archive...\n\nUse /cancel to stop")

    started = time.time()

    async def ticker():
        while True:
            await asyncio.sleep(10)
            await safe_edit(
                status_msg,
                f"📂 Extracting archive... ({int(time.time() - started)}s)\n\n"
                f"Please wait, large files may take several minutes.\n\n"
                f"Use /cancel to stop"
            )

    ticker_task = asyncio.create_task(ticker())
    try:
        success, extract_dir, error_msg = await extract_archive(file_path, password, original_name=file_name)
    finally:
        ticker_task.cancel()

    if extract_dir:
        paths.append(extract_dir)
    if not success:
        await safe_edit(status_msg, error_msg or "❌ Extraction failed!")
        return
    if is_cancelled(user_id):
        raise Cancelled()

    # The archive itself is no longer needed: free the disk space before uploading
    await cleanup_files([file_path])

    all_files = await get_all_files(extract_dir)
    total_found = len(all_files)
    extracted_files = all_files[:MAX_FILES_PER_ARCHIVE]
    total_files = len(extracted_files)

    settings = get_user_settings(user_id)
    thumb = await prepare_thumbnail(client, settings, user_id)
    if thumb and thumb.startswith(DOWNLOAD_DIR):
        paths.append(thumb)

    log_channel_id = await get_log_channel()
    original_caption = file_message.caption or ""

    update_process(user_id, status='uploading')
    await safe_edit(
        status_msg,
        f"📤 **Uploading Files**\n\n{progress_bar(0, total_files)}\n"
        f"**Files:** 0 / {total_files} uploaded\n\nUse /cancel to stop"
    )

    sent_count = 0
    skipped = []
    failed = []

    for idx, path in enumerate(extracted_files, 1):
        if is_cancelled(user_id):
            await safe_edit(
                status_msg,
                f"⏸️ **Process Cancelled**\n\nSent {sent_count}/{total_files} files before cancellation."
            )
            if sent_count:
                increment_user_quota(user_id, file_name, file_size)
            return

        original_name = os.path.basename(path)
        size = os.path.getsize(path)
        if size == 0:
            skipped.append(f"{original_name} (empty)")
            continue
        if size > MAX_UPLOAD_SIZE:
            skipped.append(f"{original_name} ({format_size(size)}, over 2 GB)")
            continue

        new_name = safe_output_name(original_name, transform_filename(original_name, settings))
        caption = render_caption(settings, {
            'filename': new_name,
            'size': format_size(size),
            'extension': os.path.splitext(new_name)[1][1:],
            'caption': original_caption,
        })

        progress = make_progress(client, status_msg, user_id, f"📤 Uploading {idx}/{total_files}: {esc(new_name)[:60]}")
        sent_msg = None
        try:
            sent_msg = await send_extracted_file(client, user_id, path, new_name, caption, settings, thumb, progress)
        except Exception as e:
            if not (_is_stop(e) or is_cancelled(user_id)):
                failed.append(f"{original_name}: {e}")
        finally:
            try:
                os.remove(path)
            except OSError:
                pass

        if not sent_msg:
            continue  # failed, or stopped by /cancel (reported at the top of the loop)
        sent_count += 1

        await safe_edit(
            status_msg,
            f"📤 **Uploading Files**\n\n{progress_bar(idx, total_files)}\n"
            f"**Files:** {sent_count} / {total_files} uploaded\n\nUse /cancel to stop"
        )

        if log_channel_id:
            try:
                await sent_msg.copy(log_channel_id)
            except FloodWait as e:
                await asyncio.sleep(e.value + 1)
            except Exception:
                pass

    if is_cancelled(user_id):
        await safe_edit(status_msg, f"⏸️ **Process Cancelled**\n\nSent {sent_count}/{total_files} files before cancellation.")
        if sent_count:
            increment_user_quota(user_id, file_name, file_size)
        return

    if sent_count:
        increment_user_quota(user_id, file_name, file_size)

    lines = [
        "✅ <b>Extraction Complete!</b>" if sent_count else "❌ <b>No files could be sent.</b>",
        "",
        f"<b>Archive:</b> <code>{esc(file_name)}</code>",
        f"<b>Sent:</b> {sent_count} of {total_found} file(s)",
    ]
    if total_found > MAX_FILES_PER_ARCHIVE:
        lines.append(f"⚠️ Only the first {MAX_FILES_PER_ARCHIVE} files are sent per archive.")
    if skipped:
        lines.append("\n<b>Skipped:</b>\n" + "\n".join(f"• {esc(s)}" for s in skipped[:10]))
    if failed:
        lines.append("\n<b>Failed:</b>\n" + "\n".join(f"• {esc(s)[:150]}" for s in failed[:10]))
    if not sent_count:
        lines.append("\nThis did not count towards your daily limit.")

    await safe_edit(status_msg, "\n".join(lines)[:4000], parse_mode=ParseMode.HTML)


async def get_log_channel():
    """Get log channel ID from database"""
    try:
        config = bot_config_collection.find_one({"setting_name": "log_channel"})
        if config:
            return int(config['setting_value'])
        return None
    except Exception:
        return None
