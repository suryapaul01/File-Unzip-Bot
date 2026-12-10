from pyrogram import Client, filters
from pyrogram.types import Message
from utils.quota_manager import get_user_stats, register_user
from utils.helpers import format_size, format_date


@Client.on_message(filters.command("myplan") & filters.private)
async def myplan_command(client: Client, message: Message):
    """Handle /myplan command"""
    user_id = message.from_user.id

    stats = get_user_stats(user_id)
    if not stats:
        register_user(message.from_user)
        stats = get_user_stats(user_id)

    tier_name = {
        'free': '🆓 Free',
        'premium': '💎 Premium',
        'ultra_premium': '⭐ Ultra Premium'
    }.get(stats['tier'], stats['tier'])

    text = "📊 **Your Plan Details**\n\n"
    text += f"**Current Tier:** {tier_name}\n"
    text += f"**Daily Usage:** {stats['daily_used']}/{stats['daily_limit']} files\n"
    text += f"**Max File Size:** {format_size(stats['max_file_size'])}\n"

    if stats['tier'] in ['premium', 'ultra_premium'] and stats['premium_expiry']:
        text += f"**Premium Expires:** {format_date(stats['premium_expiry'])}\n"

    text += f"\n**Member Since:** {format_date(stats['join_date'])}\n"
    text += "Daily usage resets at midnight (India time).\n"

    if stats['tier'] == 'free':
        text += "\n💡 Want more quota? Check /premium"

    await message.reply_text(text)
