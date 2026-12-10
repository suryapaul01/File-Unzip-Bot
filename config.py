import os
import re
from dotenv import load_dotenv

load_dotenv()


def _int_env(name, default=0):
    value = (os.getenv(name) or "").strip()
    try:
        return int(value) if value else default
    except ValueError:
        raise SystemExit(f"❌ {name} must be a number, got: {value!r}")


# Bot Configuration
API_ID = _int_env("API_ID")
API_HASH = (os.getenv("API_HASH") or "").strip()
BOT_TOKEN = (os.getenv("BOT_TOKEN") or "").strip()

# Admin Configuration: space or comma separated IDs ("123 456" or "123,456")
ADMINS = []
for _part in re.split(r"[\s,]+", os.getenv("ADMINS", "")):
    if _part.strip().lstrip("-").isdigit():
        ADMINS.append(int(_part))

# MongoDB Configuration
MONGODB_URI = (os.getenv("MONGODB_URI") or os.getenv("MONGO_URI") or "mongodb://localhost:27017/").strip()
DATABASE_NAME = (os.getenv("DATABASE_NAME") or "unzip_bot").strip()

# Contact used on the payment screens
ADMIN_CONTACT = (os.getenv("ADMIN_CONTACT") or "https://t.me/tataa_sumo").strip()
if ADMIN_CONTACT.startswith("@"):
    ADMIN_CONTACT = f"https://t.me/{ADMIN_CONTACT[1:]}"

# Download Configuration
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DOWNLOAD_DIR = os.path.join(BASE_DIR, "downloads")
MAX_CONCURRENT_DOWNLOADS = max(1, _int_env("MAX_CONCURRENT_TASKS", 3))
MAX_FILES_PER_ARCHIVE = 50


def missing_settings():
    """Names of required settings that are empty."""
    missing = []
    if not API_ID:
        missing.append("API_ID")
    if not API_HASH:
        missing.append("API_HASH")
    if not BOT_TOKEN:
        missing.append("BOT_TOKEN")
    return missing


# User Tier Limits
# Format: {tier: {"daily_files": count, "max_size_bytes": size}}
USER_LIMITS = {
    "free": {
        "daily_files": 1,
        "max_size_bytes": 1 * 1024 * 1024 * 1024,  # 1 GB
    },
    "premium": {
        "daily_files": 15,
        "max_size_bytes": 2 * 1024 * 1024 * 1024,  # 2 GB
    },
    "ultra_premium": {
        "daily_files": 50,
        "max_size_bytes": 2 * 1024 * 1024 * 1024,  # 2 GB
    }
}

# Premium Plans
# Format: {plan_type: {duration_days: {"inr": price, "usdt": price}}}
PREMIUM_PLANS = {
    "premium": {
        1: {"inr": 5, "usdt": 0.05},
        7: {"inr": 30, "usdt": 0.30},
        30: {"inr": 90, "usdt": 0.90}
    },
    "ultra_premium": {
        1: {"inr": 15, "usdt": 0.15},
        7: {"inr": 50, "usdt": 0.50},
        30: {"inr": 140, "usdt": 1.40}
    }
}

# Force Subscription
MAX_FORCE_SUB_CHANNELS = 4

# File Types (".tar.gz" etc. are matched by their last part)
SUPPORTED_EXTENSIONS = ['.zip', '.rar', '.7z', '.tar', '.gz', '.tgz', '.bz2', '.tbz2', '.xz', '.txz']

# Messages
START_MESSAGE = """
👋 **Welcome to Unzip Bot!**

I can help you extract compressed files easily!

**How to use:**
1️⃣ Send me any ZIP/RAR/7Z file
2️⃣ Reply to it with `/unzip` (or `/unzip "password"` if protected)
3️⃣ Get your extracted files!

**Features:**
✅ Support for password-protected archives
✅ Multiple archive formats (ZIP, RAR, 7Z, etc.)
✅ Fast extraction and delivery

📊 Use /myplan to check your usage
💎 Use /premium to upgrade your plan
❓ Use /help for detailed instructions
"""

HELP_MESSAGE = """
📖 **How to Use Unzip Bot**

**Step-by-Step Guide:**

1️⃣ **Send a File:**
   • Upload any compressed file (ZIP, RAR, 7Z, etc.)
   • Or forward a file from any chat
   • Or send a Telegram file link (t.me/channel/message)

2️⃣ **Extract the File:**
   • Reply to the file with `/unzip`
   • For password-protected files: `/unzip "your_password"`

3️⃣ **Receive Files:**
   • Bot will extract and send all files to you (up to 50 per archive)
   • Progress updates will be shown

**Available Commands:**
/start - Start the bot
/help - Show this help message
/unzip - Extract file (reply to file message)
/settings - Caption, thumbnail, file name and upload type
/myplan - Check current plan and usage
/premium - View premium plans
/redeem - Redeem premium code
/cancel - Cancel ongoing process

**User Tiers:**
🆓 **Free:** 1 file/day, 1GB max
💎 **Premium:** 15 files/day, 2GB max
⭐ **Ultra Premium:** 50 files/day, 2GB max

Daily limits reset at midnight (India time).

**Redeem Codes:**
Get premium codes and redeem with `/redeem CODE123`

**Supported Formats:**
.zip, .rar, .7z, .tar, .tar.gz, .tgz, .gz, .bz2, .xz
"""
