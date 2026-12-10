import html
from datetime import datetime, timedelta

# India time (UTC+5:30). Dates are stored in MongoDB as naive UTC.
IST_OFFSET = timedelta(hours=5, minutes=30)


def esc(text):
    """Escape user-provided text (names, file names) for Telegram messages"""
    return html.escape(str(text if text is not None else ""), quote=False)


def ist_now():
    return datetime.utcnow() + IST_OFFSET


def format_size(bytes_size):
    """Convert bytes to human-readable format"""
    bytes_size = float(bytes_size or 0)
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if bytes_size < 1024.0:
            return f"{bytes_size:.2f} {unit}"
        bytes_size /= 1024.0
    return f"{bytes_size:.2f} PB"


def format_date(date):
    """Format a stored (UTC) datetime in India time"""
    if not date or not isinstance(date, datetime):
        return "Never"
    if date.tzinfo is not None:
        date = date.replace(tzinfo=None) - (date.utcoffset() or timedelta())
    return (date + IST_OFFSET).strftime("%d %b %Y, %I:%M %p") + " IST"


def format_duration(seconds):
    """Convert seconds to human-readable duration"""
    seconds = max(0, seconds or 0)
    if seconds < 60:
        return f"{int(seconds)}s"
    elif seconds < 3600:
        return f"{int(seconds // 60)}m {int(seconds % 60)}s"
    else:
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        return f"{hours}h {minutes}m"


def calculate_usdt_price(inr_price):
    """Convert INR to USDT (1 USDT = 100 INR)"""
    return round(inr_price / 100, 2)


def progress_bar(current, total, width=20):
    """Generate a horizontal progress bar"""
    if not total:
        return f"{'░' * width} 0.0%"
    current = min(current, total)
    percentage = (current / total) * 100
    filled = int(width * current / total)
    bar = '█' * filled + '░' * (width - filled)
    return f"{bar} {percentage:.1f}%"


def get_file_extension(filename):
    """Get file extension from filename"""
    if filename and '.' in filename:
        return filename.rsplit('.', 1)[1].lower()
    return ''


def is_archive_file(filename):
    """Check if file is a supported archive"""
    from config import SUPPORTED_EXTENSIONS
    ext = get_file_extension(filename)
    return f'.{ext}' in SUPPORTED_EXTENSIONS


async def reply_long(message, text, **kwargs):
    """Reply with text split into Telegram-sized parts (4096 chars)"""
    limit = 4000
    parts = []
    while len(text) > limit:
        cut = text.rfind("\n\n", 0, limit)
        if cut <= 0:
            cut = text.rfind("\n", 0, limit)
        if cut <= 0:
            cut = limit
        parts.append(text[:cut])
        text = text[cut:].lstrip("\n")
    parts.append(text)
    for part in parts:
        if part.strip():
            await message.reply_text(part, **kwargs)
