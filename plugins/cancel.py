from pyrogram import Client, filters
from pyrogram.types import Message


# Dictionary to store ongoing processes
user_processes = {}


@Client.on_message(filters.command("cancel") & filters.private)
async def cancel_command(client: Client, message: Message):
    """/cancel stops the running extraction, or a settings / admin step waiting for input"""
    user_id = message.from_user.id

    # A settings step waiting for text or a photo
    from plugins.settings import user_input_states, get_settings_status_text, get_main_menu_keyboard
    from database.user_settings_helper import get_user_settings
    if user_input_states.pop(user_id, None):
        await message.reply_text("❌ Input cancelled.")
        await message.reply_text(
            get_settings_status_text(get_user_settings(user_id)),
            reply_markup=get_main_menu_keyboard()
        )
        return

    # An admin step (/generate waiting for the number of codes)
    from plugins.admin import admin_states
    if admin_states.pop(user_id, None):
        await message.reply_text("❌ Code generation cancelled.")
        return

    if user_id not in user_processes or not user_processes[user_id].get('active'):
        await message.reply_text("❌ No ongoing process to cancel.")
        return

    user_processes[user_id]['cancel_requested'] = True

    await message.reply_text("✅ **Cancellation initiated!**\n\nYour process is being stopped...")


def start_process(user_id, process_type, **kwargs):
    """Register a new process for a user"""
    user_processes[user_id] = {
        'active': True,
        'cancel_requested': False,
        'type': process_type,
        **kwargs
    }


def update_process(user_id, **kwargs):
    if user_id in user_processes:
        user_processes[user_id].update(kwargs)


def end_process(user_id):
    """End a process for a user"""
    user_processes.pop(user_id, None)


def is_busy(user_id):
    return bool(user_processes.get(user_id, {}).get('active'))


def is_cancelled(user_id):
    """Check if user requested cancellation"""
    return bool(user_processes.get(user_id, {}).get('cancel_requested'))


def get_active_processes():
    """Get all active processes"""
    return [
        {'user_id': user_id, **process}
        for user_id, process in list(user_processes.items())
        if process.get('active')
    ]
