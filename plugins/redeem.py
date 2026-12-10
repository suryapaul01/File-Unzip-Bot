from pyrogram import Client, filters
from pyrogram.types import Message
from database.database import redeem_codes_collection, users_collection
from datetime import datetime, timedelta
from utils.helpers import format_date
from utils.quota_manager import register_user
import random
import string


def generate_code():
    """Generate a 6-digit alphanumeric code"""
    return ''.join(random.choices(string.ascii_uppercase + string.digits, k=6))


def apply_plan(user, plan_type, duration_days):
    """Work out the new expiry: upgrade, extend the same plan, or start fresh.
    Returns (premium_expiry, action)."""
    now = datetime.utcnow()
    current_tier = user.get('tier') or 'free'
    current_expiry = user.get('premium_expiry')
    if current_tier != 'free' and (not current_expiry or current_expiry < now):
        current_tier = 'free'  # expired

    tier_hierarchy = {'free': 0, 'premium': 1, 'ultra_premium': 2}
    new_level = tier_hierarchy.get(plan_type, 0)
    current_level = tier_hierarchy.get(current_tier, 0)

    if new_level > current_level:
        return now + timedelta(days=duration_days), "upgraded" if current_tier != 'free' else "activated"
    if new_level == current_level and current_tier != 'free':
        return current_expiry + timedelta(days=duration_days), "extended"
    if new_level < current_level:
        # Lower plan while a better one is active: add the days to the better plan
        return current_expiry + timedelta(days=duration_days), "extended"
    return now + timedelta(days=duration_days), "activated"


@Client.on_message(filters.command("redeem") & filters.private)
async def redeem_command(client: Client, message: Message):
    """Handle /redeem command for users with smart upgrade/extend logic"""
    user_id = message.from_user.id

    parts = message.text.split()
    if len(parts) != 2:
        await message.reply_text(
            "❌ **Invalid Usage!**\n\n"
            "**Format:** `/redeem CODE123`\n\n"
            "**Example:** `/redeem ABC123`"
        )
        return

    code = parts[1].strip().strip('`"\'').upper()

    # Claim the code in one step, so two people can't use the same code
    redeem_code = redeem_codes_collection.find_one_and_update(
        {"code": code, "is_used": {"$ne": True}},
        {"$set": {"is_used": True, "used_by": user_id, "used_date": datetime.utcnow()}}
    )

    if not redeem_code:
        if redeem_codes_collection.find_one({"code": code}):
            await message.reply_text("❌ This code has already been used!")
        else:
            await message.reply_text("❌ Invalid redeem code!")
        return

    plan_type = redeem_code['plan_type']
    duration_days = int(redeem_code['duration_days'])

    user = users_collection.find_one({"id": user_id}) or register_user(message.from_user)
    premium_expiry, action = apply_plan(user, plan_type, duration_days)
    new_tier = plan_type
    if action == "extended" and (user.get('tier') == 'ultra_premium'):
        new_tier = 'ultra_premium'

    users_collection.update_one(
        {"id": user_id},
        {"$set": {"tier": new_tier, "premium_expiry": premium_expiry}}
    )

    status_msg = {
        "upgraded": "⬆️ **Plan Upgraded!**",
        "extended": "➕ **Plan Extended!**",
    }.get(action, "🎉 **Plan Activated!**")

    await message.reply_text(
        f"{status_msg}\n\n"
        f"**Plan:** {new_tier.replace('_', ' ').title()}\n"
        f"**Duration:** +{duration_days} days\n"
        f"**Valid Until:** {format_date(premium_expiry)}\n\n"
        f"Use /myplan to see your new limits!"
    )
