from datetime import datetime
from database.database import users_collection, downloads_collection
from config import USER_LIMITS
from utils.helpers import IST_OFFSET


def register_user(user):
    """Create the user if missing and keep name/username current.
    Called for every private message, so /start is not required."""
    if not user:
        return None
    now = datetime.utcnow()
    users_collection.update_one(
        {"id": user.id},
        {
            "$set": {
                "username": user.username,
                "first_name": user.first_name,
                "is_banned": False,
            },
            "$setOnInsert": {
                "join_date": now,
                "tier": "free",
                "daily_count": 0,
                "last_reset": now,
            },
        },
        upsert=True,
    )
    return users_collection.find_one({"id": user.id})


def _ist_day(date):
    return (date + IST_OFFSET).date()


def _refresh_user(user):
    """Expire premium and reset the daily count (at midnight India time)."""
    now = datetime.utcnow()
    updates = {}

    if user.get('tier') in ['premium', 'ultra_premium']:
        expiry = user.get('premium_expiry')
        if expiry and expiry < now:
            updates["tier"] = "free"
            updates["premium_expiry"] = None

    last_reset = user.get('last_reset')
    if not isinstance(last_reset, datetime) or _ist_day(last_reset) != _ist_day(now):
        updates["daily_count"] = 0
        updates["last_reset"] = now

    if updates:
        users_collection.update_one({"id": user["id"]}, {"$set": updates})
        user.update(updates)
    return user


def _get_user(user_id):
    user = users_collection.find_one({"id": user_id})
    if user:
        _refresh_user(user)
    return user


def check_user_quota(user_id):
    """
    Check if user has remaining quota for the day
    Returns: (can_proceed: bool, message: str, current_tier: str)
    """
    user = _get_user(user_id)

    if not user:
        return False, "Please use /start first to register.", "free"

    tier = user.get('tier') or 'free'
    tier_limits = USER_LIMITS.get(tier, USER_LIMITS['free'])
    daily_limit = tier_limits['daily_files']

    if user.get('daily_count', 0) >= daily_limit:
        return False, (
            f"❌ Daily limit reached! You can extract {daily_limit} file(s) per day.\n"
            f"Your limit resets at midnight (India time).\n"
            f"Upgrade to premium for more quota: /premium"
        ), tier

    return True, "OK", tier


def check_file_size(user_id, file_size):
    """
    Check if file size is within user's tier limit
    Returns: (can_proceed: bool, message: str)
    """
    user = _get_user(user_id)

    if not user:
        return False, "Please use /start first to register."

    tier_limits = USER_LIMITS.get(user.get('tier') or 'free', USER_LIMITS['free'])
    max_size = tier_limits['max_size_bytes']

    if (file_size or 0) > max_size:
        from utils.helpers import format_size
        return False, (
            f"❌ File too large! Your tier allows max {format_size(max_size)}\n"
            f"File size: {format_size(file_size)}\nUpgrade to premium: /premium"
        )

    return True, "OK"


def increment_user_quota(user_id, filename, file_size):
    """Increment user's daily count and log download"""
    users_collection.update_one(
        {"id": user_id},
        {"$inc": {"daily_count": 1}}
    )

    downloads_collection.insert_one({
        "user_id": user_id,
        "filename": filename,
        "size": file_size or 0,
        "timestamp": datetime.utcnow()
    })


def get_user_stats(user_id):
    """
    Get user statistics
    Returns: dict with user info
    """
    user = _get_user(user_id)

    if not user:
        return None

    tier = user.get('tier') or 'free'
    tier_limits = USER_LIMITS.get(tier, USER_LIMITS['free'])

    return {
        'tier': tier,
        'daily_used': user.get('daily_count', 0),
        'daily_limit': tier_limits['daily_files'],
        'max_file_size': tier_limits['max_size_bytes'],
        'premium_expiry': user.get('premium_expiry'),
        'join_date': user.get('join_date') or datetime.utcnow()
    }


def reset_all_quotas():
    """Reset all users' daily quotas (for scheduled task)"""
    result = users_collection.update_many(
        {},
        {"$set": {"daily_count": 0, "last_reset": datetime.utcnow()}}
    )
    print(f"✅ Reset quotas for {result.modified_count} users")
