from pyrogram import Client, filters
from pyrogram.enums import ChatMemberStatus
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery
from pyrogram.errors import UserNotParticipant, MessageNotModified
from database.database import force_sub_channels_collection
from config import MAX_FORCE_SUB_CHANNELS

NOT_MEMBER = {ChatMemberStatus.LEFT, ChatMemberStatus.BANNED}


async def _invite_link(client, channel):
    if channel.get('username'):
        return f"https://t.me/{channel['username']}"
    if channel.get('invite_link'):
        return channel['invite_link']
    try:
        chat = await client.get_chat(channel['channel_id'])
        link = chat.invite_link or await client.export_chat_invite_link(channel['channel_id'])
        if link:
            force_sub_channels_collection.update_one(
                {"channel_id": channel['channel_id']}, {"$set": {"invite_link": link}}
            )
        return link
    except Exception as e:
        print(f"Could not get invite link for {channel.get('channel_id')}: {e}")
        return None


async def check_force_subscription(client: Client, user_id: int):
    """
    Check if user is subscribed to all force sub channels (up to 4)
    Returns: (is_subscribed: bool, buttons: InlineKeyboardMarkup)
    """
    channels = list(force_sub_channels_collection.find().limit(MAX_FORCE_SUB_CHANNELS))

    if not channels:
        return True, None

    not_subscribed = []

    for channel in channels:
        identifier = channel.get('channel_id') or channel.get('username')
        try:
            member = await client.get_chat_member(identifier, user_id)
            if member.status in NOT_MEMBER:
                not_subscribed.append(channel)
        except UserNotParticipant:
            not_subscribed.append(channel)
        except Exception as e:
            # The bot lost access to this channel (not admin / removed). Don't lock
            # every user out because of that; the admin sees it in the logs.
            print(f"Force sub check failed for {identifier} (is the bot still admin there?): {e}")

    if not not_subscribed:
        return True, None

    buttons_list = []
    row = []
    for channel in not_subscribed:
        link = await _invite_link(client, channel)
        if not link:
            continue
        title = (channel.get('channel_title') or 'Channel')[:25]
        row.append(InlineKeyboardButton(f"📢 {title}", url=link))
        if len(row) == 2:
            buttons_list.append(row)
            row = []
    if row:
        buttons_list.append(row)

    buttons_list.append([InlineKeyboardButton("✅ I Joined, Verify", callback_data="verify_subscription")])
    return False, InlineKeyboardMarkup(buttons_list)


@Client.on_callback_query(filters.regex("^verify_subscription$"))
async def verify_subscription_callback(client: Client, callback_query: CallbackQuery):
    """Handle subscription verification callback"""
    user_id = callback_query.from_user.id

    is_subscribed, buttons = await check_force_subscription(client, user_id)

    if is_subscribed:
        await callback_query.answer("✅ Verified!")
        try:
            await callback_query.message.edit_text(
                "✅ **Verified!**\n\n"
                "Thank you for joining! You can now use the bot.\n\n"
                "Reply to your archive with /unzip again."
            )
        except MessageNotModified:
            pass
    else:
        await callback_query.answer("❌ Please join all channels first!", show_alert=True)
        try:
            await callback_query.message.edit_reply_markup(buttons)
        except Exception:
            pass
