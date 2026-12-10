import os
import shutil
import sys

from aiohttp import web
from pyrogram import Client, idle
from pyrogram.types import BotCommand

from config import API_ID, API_HASH, BOT_TOKEN, DOWNLOAD_DIR, ADMINS, missing_settings
from database.database import init_db

# Health check port for Koyeb / Render
HEALTH_CHECK_PORT = int(os.environ.get("PORT", 8000))


async def health_check(request):
    """Health check endpoint for Koyeb"""
    return web.Response(text="OK", status=200)


async def start_health_server():
    """Start health check HTTP server"""
    web_app = web.Application()
    web_app.router.add_get("/", health_check)
    web_app.router.add_get("/health", health_check)

    runner = web.AppRunner(web_app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", HEALTH_CHECK_PORT)
    await site.start()
    print(f"Health check server running on port {HEALTH_CHECK_PORT}")
    return runner


def cleanup_downloads():
    """Clean up downloads folder on bot startup"""
    os.makedirs(DOWNLOAD_DIR, exist_ok=True)
    for item in os.listdir(DOWNLOAD_DIR):
        item_path = os.path.join(DOWNLOAD_DIR, item)
        try:
            if os.path.isdir(item_path):
                shutil.rmtree(item_path)
            else:
                os.remove(item_path)
        except Exception as e:
            print(f"Error cleaning up {item_path}: {e}")
    print(f"Cleaned up {DOWNLOAD_DIR} folder")


# in_memory: the login is not kept in a .session file. A saved session from an old
# or revoked BOT_TOKEN would otherwise keep being used (and fail) after the token changes.
app = Client(
    "unzip_bot",
    api_id=API_ID,
    api_hash=API_HASH,
    bot_token=BOT_TOKEN,
    plugins=dict(root="plugins"),
    sleep_threshold=60,  # Wait automatically for short flood limits
    workers=8,
    in_memory=True,
)


async def set_bot_commands():
    """Set bot commands menu"""
    commands = [
        BotCommand("start", "Start the bot"),
        BotCommand("help", "Get help and usage info"),
        BotCommand("unzip", "Extract archive file"),
        BotCommand("settings", "Configure file upload settings"),
        BotCommand("myplan", "Check your current plan"),
        BotCommand("premium", "Purchase premium subscription"),
        BotCommand("redeem", "Redeem a premium code"),
        BotCommand("cancel", "Cancel ongoing process")
    ]
    try:
        await app.set_bot_commands(commands)
    except Exception as e:
        print(f"Could not set bot commands: {e}")


async def main():
    runner = await start_health_server()
    try:
        await app.start()
    except Exception as e:
        text = str(e).upper()
        if "ACCESS_TOKEN" in text or "AUTH_KEY" in text or "UNAUTHORIZED" in text:
            print("❌ BOT_TOKEN was rejected by Telegram. Get the current token from @BotFather "
                  "(/mybots → your bot → API Token) and update it in your settings.")
        elif "API_ID" in text or "API_HASH" in text:
            print("❌ API_ID / API_HASH are wrong. Get them from https://my.telegram.org → API development tools.")
        await runner.cleanup()
        raise

    await set_bot_commands()
    me = app.me
    print(f"Running as @{me.username}" if me and me.username else "Running...")

    for admin_id in ADMINS:
        try:
            await app.send_message(admin_id, "✅ Bot started.")
        except Exception:
            pass

    await idle()
    await app.stop()
    await runner.cleanup()


if __name__ == "__main__":
    print("Starting Unzip Bot...")

    missing = missing_settings()
    if missing:
        sys.exit("❌ Missing settings: " + ", ".join(missing) + " (set them in .env or your hosting's environment variables)")
    if not ADMINS:
        print("⚠️ ADMINS is empty: admin commands won't work for anyone.")

    cleanup_downloads()
    init_db()

    app.run(main())
