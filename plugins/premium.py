from pyrogram import Client, filters
from pyrogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from database.database import bot_config_collection
from config import PREMIUM_PLANS, ADMINS, ADMIN_CONTACT
from datetime import datetime
from urllib.parse import quote
import qrcode
import io

# Pricing configuration (in INR and USDT), from config.py
PRICING = PREMIUM_PLANS

# Store user purchase states
purchase_states = {}

PLANS_TEXT = (
    "💳 **Purchase Premium**\n\n"
    "Select your plan:\n\n"
    "**💎 Premium**\n"
    "• 2 GB max file size\n"
    "• 15 files per day\n"
    "• Priority support\n\n"
    "**⭐ Ultra Premium**\n"
    "• 2 GB max file size\n"
    "• 50 files per day\n"
    "• Premium support"
)


def plan_name(plan_type):
    return "Premium" if plan_type == "premium" else "Ultra Premium"


def plans_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("💎 Premium", callback_data="buy_premium")],
        [InlineKeyboardButton("⭐ Ultra Premium", callback_data="buy_ultra_premium")],
        [InlineKeyboardButton("❌ Cancel", callback_data="buy_cancel")]
    ])


def duration_screen(plan_type):
    buttons = [[InlineKeyboardButton(
        f"{days} Day{'s' if days > 1 else ''} - ₹{price['inr']}", callback_data=f"buy_dur_{days}"
    )] for days, price in PRICING[plan_type].items()]
    buttons.append([InlineKeyboardButton("⬅️ Back", callback_data="buy_back")])
    buttons.append([InlineKeyboardButton("❌ Cancel", callback_data="buy_cancel")])
    return f"💎 **{plan_name(plan_type)}**\n\nSelect duration:", InlineKeyboardMarkup(buttons)


def payment_screen(plan_type, duration):
    price_inr = PRICING[plan_type][duration]['inr']
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("💳 UPI Payment", callback_data="buy_pay_upi")],
        [InlineKeyboardButton("💰 Crypto (USD/USDT)", callback_data="buy_pay_crypto")],
        [InlineKeyboardButton("⬅️ Back", callback_data="buy_back")],
        [InlineKeyboardButton("❌ Cancel", callback_data="buy_cancel")]
    ])
    text = (
        f"💳 **Payment Method**\n\n"
        f"**Plan:** {plan_name(plan_type)}\n"
        f"**Duration:** {duration} day(s)\n"
        f"**Amount:** ₹{price_inr}\n\n"
        f"Choose your payment method:"
    )
    return text, keyboard


async def _edit(callback_query, text, keyboard):
    """Edit the message, or send a new one when it is a photo (QR screen)"""
    if callback_query.message.photo:
        try:
            await callback_query.message.delete()
        except Exception:
            pass
        await callback_query.message.reply_text(text, reply_markup=keyboard, quote=False)
    else:
        try:
            await callback_query.message.edit_text(text, reply_markup=keyboard)
        except Exception:
            pass


@Client.on_message(filters.command("premium") & filters.private)
async def premium_command(client: Client, message: Message):
    """Handle /premium command - start purchase flow"""
    purchase_states.pop(message.from_user.id, None)
    await message.reply_text(PLANS_TEXT, reply_markup=plans_keyboard())


@Client.on_callback_query(filters.regex("^buy_"))
async def purchase_callback(client: Client, callback_query: CallbackQuery):
    """Handle purchase flow callbacks"""
    user_id = callback_query.from_user.id
    data = callback_query.data
    state = purchase_states.get(user_id, {})

    if data == "buy_cancel":
        purchase_states.pop(user_id, None)
        try:
            await callback_query.message.delete()
        except Exception:
            pass
        await callback_query.answer("Purchase cancelled")
        return

    # Back: payment → duration → plans
    if data in ("buy_back", "buy_back_qr"):
        if 'duration' in state and 'plan_type' in state and data == "buy_back_qr":
            text, keyboard = payment_screen(state['plan_type'], state['duration'])
        elif 'duration' in state and 'plan_type' in state:
            del state['duration']
            text, keyboard = duration_screen(state['plan_type'])
        else:
            purchase_states.pop(user_id, None)
            text, keyboard = PLANS_TEXT, plans_keyboard()
        await _edit(callback_query, text, keyboard)
        await callback_query.answer()
        return

    if data in ["buy_premium", "buy_ultra_premium"]:
        plan_type = "premium" if data == "buy_premium" else "ultra_premium"
        purchase_states[user_id] = {"plan_type": plan_type}
        text, keyboard = duration_screen(plan_type)
        await _edit(callback_query, text, keyboard)
        await callback_query.answer()
        return

    if data.startswith("buy_dur_"):
        try:
            duration = int(data.split("_")[-1])
        except ValueError:
            await callback_query.answer()
            return
        if 'plan_type' not in state or duration not in PRICING[state['plan_type']]:
            await callback_query.answer("Session expired, please send /premium again", show_alert=True)
            return
        state['duration'] = duration
        text, keyboard = payment_screen(state['plan_type'], duration)
        await _edit(callback_query, text, keyboard)
        await callback_query.answer()
        return

    if data in ("buy_pay_upi", "buy_pay_crypto"):
        if 'plan_type' not in state or 'duration' not in state:
            await callback_query.answer("Session expired, please send /premium again", show_alert=True)
            return
        plan_type, duration = state['plan_type'], state['duration']
        if data == "buy_pay_upi":
            await send_upi_screen(client, callback_query, plan_type, duration)
        else:
            await send_crypto_screen(callback_query, plan_type, duration)
        return

    await callback_query.answer()


async def send_upi_screen(client, callback_query, plan_type, duration):
    user_id = callback_query.from_user.id
    price_inr = PRICING[plan_type][duration]['inr']

    upi_config = bot_config_collection.find_one({"setting_name": "upi_payment"})
    if not upi_config or not upi_config.get('upi_id'):
        await callback_query.answer("UPI payment not configured. Please contact admin.", show_alert=True)
        return

    upi_id = upi_config['upi_id']
    bank_name = upi_config.get('bank_name') or 'Bank'
    payment_note = f"UNZIP{user_id}{duration}D"

    upi_url = (
        f"upi://pay?pa={quote(upi_id, safe='@.')}&pn={quote(bank_name)}"
        f"&am={price_inr}&cu=INR&tn={quote(payment_note)}"
    )

    qr = qrcode.QRCode(version=1, box_size=10, border=5)
    qr.add_data(upi_url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    bio = io.BytesIO()
    img.save(bio, 'PNG')
    bio.seek(0)
    bio.name = "upi_qr.png"

    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("📤 Send Payment Proof to Admin", url=ADMIN_CONTACT)],
        [InlineKeyboardButton("⬅️ Back", callback_data="buy_back_qr")],
        [InlineKeyboardButton("❌ Cancel", callback_data="buy_cancel")]
    ])

    caption = (
        f"💳 **UPI Payment**\n\n"
        f"**Plan:** {plan_name(plan_type)}\n"
        f"**Duration:** {duration} day(s)\n"
        f"**Amount:** ₹{price_inr}\n\n"
        f"**📱 Payment Steps:**\n"
        f"1. Scan QR code or use UPI ID below\n"
        f"2. Enter amount: ₹{price_inr}\n"
        f"3. **Important:** Add this note: `{payment_note}`\n"
        f"4. Complete payment\n"
        f"5. Take screenshot of successful payment\n"
        f"6. Click button below to send proof to admin\n\n"
        f"**UPI ID:** `{upi_id}`\n"
        f"**Bank:** {bank_name}\n"
        f"**Payment Note:** `{payment_note}`\n\n"
        f"When contacting admin, send:\n"
        f"📸 Payment screenshot\n"
        f"🆔 Your User ID: `{user_id}`\n"
        f"💎 Plan: {plan_name(plan_type)} ({duration}d)"
    )

    await callback_query.answer()
    try:
        await callback_query.message.delete()
    except Exception:
        pass
    await client.send_photo(user_id, photo=bio, caption=caption, reply_markup=keyboard)


async def send_crypto_screen(callback_query, plan_type, duration):
    user_id = callback_query.from_user.id
    price_usd = PRICING[plan_type][duration]['usdt']

    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("💬 Contact Admin", url=ADMIN_CONTACT)],
        [InlineKeyboardButton("⬅️ Back", callback_data="buy_back_qr")],
        [InlineKeyboardButton("❌ Cancel", callback_data="buy_cancel")]
    ])

    text = (
        f"💰 **Crypto Payment**\n\n"
        f"**Plan:** {plan_name(plan_type)}\n"
        f"**Duration:** {duration} day(s)\n"
        f"**Amount:** ≈ ${price_usd} USD\n\n"
        f"**📱 Payment Steps:**\n"
        f"1. Click 'Contact Admin' button below\n"
        f"2. Send this message to admin:\n\n"
        f"```\n"
        f"🔹 Purchase Request\n"
        f"User ID: {user_id}\n"
        f"Plan: {plan_name(plan_type)}\n"
        f"Duration: {duration} days\n"
        f"Amount: ${price_usd} USD\n\n"
        f"I want to pay with: [Your Crypto Choice]\n"
        f"(Bitcoin/USDT/ETH/etc.)\n"
        f"```\n\n"
        f"3. Admin will provide crypto address\n"
        f"4. Send payment and share transaction ID\n"
        f"5. Admin will verify and send redeem code\n\n"
        f"⚠️ **Please specify which cryptocurrency you prefer!**"
    )
    await _edit(callback_query, text, keyboard)
    await callback_query.answer()


# Admin command to configure UPI
@Client.on_message(filters.command("setupi") & filters.private)
async def set_upi_command(client: Client, message: Message):
    """Admin command to set UPI payment details"""
    if message.from_user.id not in ADMINS:
        await message.reply_text("❌ This command is for admins only!")
        return

    parts = message.text.split(maxsplit=2)
    if len(parts) != 3 or "@" not in parts[1]:
        await message.reply_text(
            "❌ **Invalid Usage!**\n\n"
            "**Format:** `/setupi <upi_id> <bank_name>`\n\n"
            "**Example:** `/setupi someone@paytm PayTM Bank`"
        )
        return

    upi_id = parts[1].strip()
    bank_name = parts[2].strip()

    bot_config_collection.update_one(
        {"setting_name": "upi_payment"},
        {"$set": {
            "upi_id": upi_id,
            "bank_name": bank_name,
            "updated_at": datetime.utcnow()
        }},
        upsert=True
    )

    await message.reply_text(
        f"✅ **UPI Payment Configured!**\n\n"
        f"**UPI ID:** `{upi_id}`\n"
        f"**Bank Name:** {bank_name}\n\n"
        f"Users can now purchase premium using UPI!"
    )
