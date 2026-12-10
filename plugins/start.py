from pyrogram import Client, filters
from pyrogram.types import Message
from config import START_MESSAGE
from utils.quota_manager import register_user


@Client.on_message(filters.private & filters.incoming, group=-1)
async def track_user(client: Client, message: Message):
    """Register every user who messages the bot (runs before all other handlers)"""
    if message.from_user and not message.from_user.is_bot:
        try:
            register_user(message.from_user)
        except Exception as e:
            print(f"Could not save user {message.from_user.id}: {e}")


@Client.on_callback_query(group=-1)
async def track_callback_user(client: Client, callback_query):
    if callback_query.from_user:
        try:
            register_user(callback_query.from_user)
        except Exception as e:
            print(f"Could not save user {callback_query.from_user.id}: {e}")


@Client.on_message(filters.command("start") & filters.private)
async def start_command(client: Client, message: Message):
    """Handle /start command"""
    await message.reply_text(START_MESSAGE)
