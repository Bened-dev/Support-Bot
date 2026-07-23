import pymysql
import os
import tempfile
import logging
from datetime import datetime
from logging.handlers import TimedRotatingFileHandler
from telegram import Update, KeyboardButton, ReplyKeyboardMarkup, ReplyKeyboardRemove, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    ApplicationBuilder, CommandHandler, MessageHandler,
    CallbackQueryHandler, ContextTypes, filters
)

# ===== CREDENTIALS =====
BOT_TOKEN = ""

DB_CONFIG = {
    'host': '',
    'port': 3306,
    'user': '',
    'password': '',
    'db': '',
    'charset': 'utf8mb4',
    'cursorclass': pymysql.cursors.DictCursor
}
# =========================

# ===== LOGGING SETUP =====
LOG_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_FILE = os.path.join(LOG_DIR, "support_bot.log")

logger = logging.getLogger("support_bot")
logger.setLevel(logging.INFO)

file_handler = TimedRotatingFileHandler(
    LOG_FILE,
    when="midnight",
    interval=1,
    backupCount=30,
    encoding="utf-8"
)
file_handler.suffix = "%Y-%m-%d"
file_handler.setFormatter(logging.Formatter(
    "%(asctime)s | %(levelname)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
))

console_handler = logging.StreamHandler()
console_handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(message)s"))

logger.addHandler(file_handler)
logger.addHandler(console_handler)
# ===================================

def init_db():
    """Initializes the tables in the main database when the bot starts."""
    try:
        conn = pymysql.connect(**DB_CONFIG)
        with conn:
            with conn.cursor() as cursor:
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS users (
                        id INT AUTO_INCREMENT PRIMARY KEY,
                        telegram_id BIGINT NOT NULL UNIQUE,
                        tg_username VARCHAR(100),
                        phone_number VARCHAR(20),
                        support_status TINYINT DEFAULT 0,
                        initial_message TEXT DEFAULT NULL
                    )
                """)
                # Add the initial_message column if the table already existed without it
                cursor.execute("""
                    SELECT COUNT(*) as cnt FROM information_schema.COLUMNS
                    WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'users' AND COLUMN_NAME = 'initial_message'
                """, (DB_CONFIG['db'],))
                if cursor.fetchone()['cnt'] == 0:
                    cursor.execute("ALTER TABLE users ADD COLUMN initial_message TEXT DEFAULT NULL")
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS managers (
                        id INT AUTO_INCREMENT PRIMARY KEY,
                        telegram_id BIGINT NOT NULL UNIQUE,
                        phone_number VARCHAR(20),
                        tg_username VARCHAR(100) NULL 
                    )
                """) 
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS supervizers (
                        id INT AUTO_INCREMENT PRIMARY KEY,
                        telegram_id BIGINT NOT NULL UNIQUE,
                        phone_number VARCHAR(20) NOT NULL,
                        tg_username VARCHAR(100) NULL 
                    )
                """)
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS messages (
                        id INT AUTO_INCREMENT PRIMARY KEY,
                        user_id INT,
                        manager_id INT,
                        message_text TEXT,
                        timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
                        active TINYINT(1) DEFAULT 1,
                        FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE SET NULL ON UPDATE CASCADE,
                        FOREIGN KEY(manager_id) REFERENCES managers(id) ON DELETE SET NULL ON UPDATE CASCADE
                    )
                """)
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS ratings (
                        id INT AUTO_INCREMENT PRIMARY KEY,
                        message_id INT,
                        user_id INT,
                        manager_id INT,
                        rating TINYINT,
                        comment TEXT DEFAULT NULL,
                        timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
                        FOREIGN KEY(message_id) REFERENCES messages(id) ON DELETE SET NULL ON UPDATE CASCADE,
                        FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE SET NULL ON UPDATE CASCADE,
                        FOREIGN KEY(manager_id) REFERENCES managers(id) ON DELETE SET NULL ON UPDATE CASCADE
                    )
                """)
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS auto_replies (
                        id INT AUTO_INCREMENT PRIMARY KEY,
                        keywords TEXT NOT NULL,
                        reply_text TEXT NOT NULL,
                        created_by BIGINT,
                        created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                    )
                """)
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS auto_reply_feedback (
                        id INT AUTO_INCREMENT PRIMARY KEY,
                        auto_reply_id INT NOT NULL,
                        user_id INT,
                        reaction ENUM('like', 'dislike') NOT NULL,
                        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                        FOREIGN KEY(auto_reply_id) REFERENCES auto_replies(id) ON DELETE CASCADE,
                        FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE SET NULL
                    )
                """)
            conn.commit()
        logger.info("Database initialized | Tables created or already exist")
    except Exception as e:
        logger.error(f"Database initialization error | {e}")

def save_user(telegram_id, tg_username, phone_number_from_user):
    try:
        conn = pymysql.connect(**DB_CONFIG)
        with conn:
            with conn.cursor() as cursor:
                cursor.execute("SELECT id FROM users WHERE telegram_id = %s", (telegram_id,))
                if cursor.fetchone():
                    cursor.execute("""
                        UPDATE users SET tg_username = %s, phone_number = %s
                        WHERE telegram_id = %s
                    """, (tg_username, phone_number_from_user, telegram_id))
                    logger.info(f"User updated | telegram_id={telegram_id}")
                else:
                    cursor.execute("""
                        INSERT INTO users (telegram_id, tg_username, phone_number)
                        VALUES (%s, %s, %s)
                    """, (telegram_id, tg_username, phone_number_from_user))
                    logger.info(f"User saved | telegram_id={telegram_id}")
            conn.commit()
    except Exception as e:
        logger.error(f"Save user error | telegram_id={telegram_id} | {e}")

def is_user_registered(telegram_id):
    try:
        conn = pymysql.connect(**DB_CONFIG)
        with conn:
            with conn.cursor() as cursor:
                cursor.execute("SELECT id FROM users WHERE telegram_id = %s", (telegram_id,))
                return cursor.fetchone() is not None
    except Exception as e:
        logger.error(f"Check user registered error | telegram_id={telegram_id} | {e}")
        return False

def is_manager(telegram_id):
    try:
        conn = pymysql.connect(**DB_CONFIG)
        with conn:
            with conn.cursor() as cursor:
                cursor.execute("SELECT id FROM managers WHERE telegram_id = %s", (telegram_id,))
                manager_data = cursor.fetchone()
                return manager_data is not None
    except Exception as e:
        logger.error(f"Check manager error | telegram_id={telegram_id} | {e}")
        return False

def get_manager_db_id(telegram_id):
    try:
        conn = pymysql.connect(**DB_CONFIG)
        with conn:
            with conn.cursor() as cursor:
                cursor.execute("SELECT id FROM managers WHERE telegram_id = %s", (telegram_id,))
                manager_data = cursor.fetchone()
                return manager_data['id'] if manager_data else None
    except Exception as e:
        logger.error(f"Get manager DB ID error | telegram_id={telegram_id} | {e}")
        return None

def is_supervisor(telegram_id):
    try:
        conn = pymysql.connect(**DB_CONFIG)
        with conn:
            with conn.cursor() as cursor:
                cursor.execute("SELECT id FROM supervizers WHERE telegram_id = %s", (telegram_id,))
                return cursor.fetchone() is not None
    except Exception as e:
        logger.error(f"Check supervisor error | telegram_id={telegram_id} | {e}")
        return False

# --- NEW NOTIFICATION FUNCTION ---
async def notify_managers_about_new_user(context: ContextTypes.DEFAULT_TYPE, user_db_id: int):
    """Sends a notification to all managers about a new request in the queue (support_status = 1)."""
    manager_telegram_ids = []
    user_info = None
    try:
        conn = pymysql.connect(**DB_CONFIG)
        with conn:
            with conn.cursor() as cursor:
                # 1. Get the list of all managers
                cursor.execute("SELECT telegram_id, tg_username FROM managers")
                manager_rows = cursor.fetchall()
                manager_telegram_ids = [row['telegram_id'] for row in manager_rows]

                # 2. Get information about the new user
                cursor.execute("SELECT tg_username, phone_number, initial_message FROM users WHERE id = %s", (user_db_id,))
                user_info = cursor.fetchone()

    except Exception as e:
        logger.error(f"Get data for manager notification error | user_db_id={user_db_id} | {e}")
        return

    if not manager_telegram_ids or not user_info:
        logger.warning(f"No managers or user info for notification | user_db_id={user_db_id}")
        return

    username = user_info["tg_username"] or "N/A"
    phone = user_info["phone_number"] or "N/A"
    initial_msg = user_info.get("initial_message")

    notification_text = (
        f"🔔 <b>NEW SUPPORT REQUEST!</b>\n"
        f"<b>Request #{user_db_id}</b> is waiting in the queue.\n"
        f"Username: @{username if username != 'N/A' else '<i>not specified</i>'}\n"
        f"Phone: {phone}\n"
    )
    if initial_msg:
        preview = initial_msg[:300] + ("..." if len(initial_msg) > 300 else "")
        notification_text += f"📝 <i>Question: {preview}</i>\n"
    notification_text += f"\nYou can accept the request via 'Control panel'."

    button = InlineKeyboardButton("Go to 'Control panel' ⚙️", callback_data="open_control_panel")
    keyboard = InlineKeyboardMarkup([[button]])

    for manager_tg_id in manager_telegram_ids:
        try:
            await context.bot.send_message(
                chat_id=manager_tg_id,
                text=notification_text,
                reply_markup=keyboard,
                parse_mode='HTML'
            )
            logger.info(f"Notification sent to manager | manager_id={manager_tg_id} | user_db_id={user_db_id}")
        except Exception as e_send:
            logger.error(f"Send notification to manager error | manager_id={manager_tg_id} | {e_send}")

# --- HANDLER FOR THE NAVIGATION BUTTON FROM THE NOTIFICATION ---
async def open_control_panel_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    # Simply call control_panel_handler with the update object that contains the callback_query
    await control_panel_handler(update, context) 

# --- EXISTING FUNCTIONS ---

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.message.from_user
    telegram_id = user.id
    first_name = user.first_name

    if is_supervisor(telegram_id):
        assign_manager_button = KeyboardButton("Assign a manager")
        archive_button = KeyboardButton("Dialogue archive")
        rating_button = KeyboardButton("Operator ratings")
        ar_stats_button = KeyboardButton("Auto-reply statistics")
        supervisor_keyboard = ReplyKeyboardMarkup(
            [[assign_manager_button, archive_button], [rating_button, ar_stats_button]],
            resize_keyboard=True,
            one_time_keyboard=False
        )
        await update.message.reply_text(
            f"Welcome, Supervisor {first_name}! Choose an action.",
            reply_markup=supervisor_keyboard
        )
        return

    if is_manager(telegram_id):
        manager_id_internal = None
        is_in_active_chat = False
        
        try:
            conn_manager_check = pymysql.connect(**DB_CONFIG)
            with conn_manager_check:
                with conn_manager_check.cursor() as cursor_mc:
                    cursor_mc.execute("SELECT id FROM managers WHERE telegram_id = %s", (telegram_id,))
                    manager_row = cursor_mc.fetchone()
                    if manager_row:
                        manager_id_internal = manager_row["id"]
                        cursor_mc.execute("""
                            SELECT u.id 
                            FROM users u
                            JOIN messages msg ON u.id = msg.user_id
                            WHERE msg.manager_id = %s AND u.support_status = 2 AND msg.active = 1
                            ORDER BY msg.timestamp DESC LIMIT 1
                        """, (manager_id_internal,))
                        if cursor_mc.fetchone():
                            is_in_active_chat = True
        except Exception as e_mc:
            logger.error(f"Check manager active chat error in /start | manager_id={telegram_id} | {e_mc}")

        if is_in_active_chat:
            manager_chat_buttons = [
                [KeyboardButton("Transfer the client"), KeyboardButton("End the conversation")],
                [KeyboardButton("Client history")]
            ]
            manager_chat_keyboard = ReplyKeyboardMarkup(manager_chat_buttons, resize_keyboard=True, one_time_keyboard=False)
            await update.message.reply_text(
                f"Welcome, {first_name}! You are continuing an active dialogue.",
                reply_markup=manager_chat_keyboard
            )
        else:
            control_button = KeyboardButton("Control panel")
            auto_replies_button = KeyboardButton("Auto-replies")
            control_keyboard = ReplyKeyboardMarkup(
                [[control_button], [auto_replies_button]],
                resize_keyboard=True, one_time_keyboard=False
            )
            await update.message.reply_text(
                f"Welcome, {first_name}! You are authorized as a manager.",
                reply_markup=control_keyboard
            )
        return

    try:
        conn = pymysql.connect(**DB_CONFIG)
        user_db_id = None
        with conn:
            with conn.cursor() as cursor:
                cursor.execute("SELECT id, support_status FROM users WHERE telegram_id = %s", (telegram_id,))
                user_data = cursor.fetchone()

        if user_data:
            user_db_id = user_data["id"]
            support_status = user_data["support_status"]
            await update.message.reply_text(f"Welcome! Please describe your question - we're here for you.", reply_markup=ReplyKeyboardRemove())

            if support_status == 0:
                # Move to status 3 - waiting for a message from the user
                conn2 = pymysql.connect(**DB_CONFIG)
                with conn2:
                    with conn2.cursor() as cursor2:
                        cursor2.execute("UPDATE users SET support_status = 3, initial_message = NULL WHERE id = %s", (user_db_id,))
                    conn2.commit()
                await update.message.reply_text(
                    "Please describe your question - a support agent will join and reply as soon as possible."
                )
            elif support_status == 1:
                await update.message.reply_text("Thank you, your message has been received. A support agent will reply shortly - please stay in touch 🙂")
            elif support_status == 2:
                await update.message.reply_text("You are currently in a dialogue with a support agent. You can send messages - they receive everything.")
            elif support_status == 3:
                await update.message.reply_text(
                    "Please describe your question - a support agent will join and reply as soon as possible."
                )
            else:
                conn2 = pymysql.connect(**DB_CONFIG)
                with conn2:
                    with conn2.cursor() as cursor2:
                        cursor2.execute("UPDATE users SET support_status = 3, initial_message = NULL WHERE id = %s", (user_db_id,))
                    conn2.commit()
                await update.message.reply_text(
                    "Please describe your question - a support agent will join and reply as soon as possible."
                )
        else:
            button = KeyboardButton("Share phone number", request_contact=True)
            keyboard = ReplyKeyboardMarkup([[button]], resize_keyboard=True, one_time_keyboard=True)
            await update.message.reply_text("Hi! To connect to support, please share your phone number.", reply_markup=keyboard)
    except Exception as e:
        logger.error(f"/start handler error | user_id={telegram_id} | {e}")
        await update.message.reply_text("An error occurred. Please try again later.")

async def contact_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    contact = update.message.contact
    user = update.message.from_user
    telegram_id = user.id
    tg_username = user.username if user.username else None 
    phone_number = contact.phone_number
    if not phone_number.startswith('+'):
        phone_number = '+' + phone_number

    save_user(telegram_id, tg_username, phone_number)

    # Immediately set status 3 - ready to write a request
    try:
        conn = pymysql.connect(**DB_CONFIG)
        with conn:
            with conn.cursor() as cursor:
                cursor.execute("UPDATE users SET support_status = 3, initial_message = NULL WHERE telegram_id = %s", (telegram_id,))
            conn.commit()
    except Exception as e:
        logger.error(f"Set status 3 after contact error | user_id={telegram_id} | {e}")

    await update.message.reply_text("Thank you! You are now authorized.", reply_markup=ReplyKeyboardRemove())
    await update.message.reply_text(
        "Please describe your question - a support agent will join and reply as soon as possible."
    )


async def operator_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    telegram_id = update.message.from_user.id
    try:
        conn = pymysql.connect(**DB_CONFIG)
        with conn:
            with conn.cursor() as cursor:
                cursor.execute("SELECT id FROM users WHERE telegram_id = %s", (telegram_id,))
                if not cursor.fetchone():
                    await update.message.reply_text(
                        "Please authorize first using the /start command and provide your phone number.",
                        reply_markup=ReplyKeyboardRemove()
                    )
                    return

                cursor.execute("UPDATE users SET support_status = 3 WHERE telegram_id = %s", (telegram_id,))
            conn.commit()

        await update.message.reply_text(
            "Please describe your question - a support agent will receive it as soon as they connect.",
            reply_markup=ReplyKeyboardRemove()
        )

    except Exception as e:
        logger.error(f"Operator handler error | user_id={telegram_id} | {e}")
        await update.message.reply_text("An error occurred while trying to contact an operator. Please try again later.")


async def control_panel_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    manager_telegram_id = update.effective_user.id
    
    # Determine whether this is a CallbackQuery (from an inline button) or a Message (from a keyboard button/command)
    is_callback = update.callback_query is not None
    
    # Determine the message object we will work with
    message_to_use = update.callback_query.message if is_callback else update.message
        
    if not message_to_use:
        # Safeguard in case the message was deleted
        await context.bot.send_message(chat_id=manager_telegram_id, text="Could not find a message to reply to. Try /start.")
        return

    # Function for replying (reply_text)
    async def reply_func(text, reply_markup=None, parse_mode=None):
        return await message_to_use.reply_text(text, reply_markup=reply_markup, parse_mode=parse_mode)

    # Function for editing (edit_message_text), available only for callbacks
    async def edit_func(text, reply_markup=None, parse_mode=None):
        if is_callback:
            try:
                await update.callback_query.edit_message_text(text, reply_markup=reply_markup, parse_mode=parse_mode)
            except Exception as e:
                 # If the message was already edited or is outdated
                logger.warning(f"Edit message error in control_panel_handler | {e}")
                await reply_func(f"The previous list has been updated (an edit error occurred). New status:\n{text}", reply_markup=reply_markup, parse_mode=parse_mode)
        else:
            await reply_func(text, reply_markup, parse_mode) 
            
    # Check the manager role
    if not is_manager(manager_telegram_id):
        await reply_func("This function is available to managers only.")
        return
        
    # Remove the notification message if this is a callback
    if is_callback:
        try:
            # Edit the notification message to remove the button
            await edit_func("Opening the Control panel...")
            # Send the main list as a separate message
        except:
             # In case the message was already edited
            pass 
        
    try:
        conn = pymysql.connect(**DB_CONFIG)
        with conn:
            with conn.cursor() as cursor:
                cursor.execute("""
                    SELECT id, tg_username, phone_number, initial_message
                    FROM users
                    WHERE support_status = 1
                    ORDER BY id ASC
                """)
                users_waiting = cursor.fetchall()

        if not users_waiting:
            await reply_func("There are currently no users waiting for a response.")
            return

        await reply_func("Users waiting for a response:")
        
        # Send each request as a separate message
        for user_in_queue in users_waiting:
            user_id = user_in_queue["id"]
            username = user_in_queue["tg_username"] or "N/A"
            phone = user_in_queue["phone_number"] or "N/A"
            initial_msg = user_in_queue.get("initial_message")

            text = (
                f"<b>Request #{user_id}</b>\n"
                f"Username: @{username if username != 'N/A' else '<i>not specified</i>'}\n"
                f"Phone: {phone}"
            )
            if initial_msg:
                preview = initial_msg[:200] + ("..." if len(initial_msg) > 200 else "")
                text += f"\n📝 <i>Question: {preview}</i>"
            button = InlineKeyboardButton("Respond ✅", callback_data=f"respond_{user_id}")
            keyboard = InlineKeyboardMarkup([[button]])
            await reply_func(text, reply_markup=keyboard, parse_mode='HTML')

    except Exception as e:
        logger.error(f"Control panel handler error | manager_id={manager_telegram_id} | {e}")
        await reply_func("An error occurred while retrieving the list of waiting users.")

async def respond_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer() 
    manager_telegram_id = query.from_user.id

    data = query.data
    if not data.startswith("respond_"):
        await query.edit_message_text("Invalid command.")
        return

    try:
        user_id_to_respond = int(data.split("_")[1])

        conn = pymysql.connect(**DB_CONFIG)
        with conn:
            with conn.cursor() as cursor:
                cursor.execute("SELECT id FROM managers WHERE telegram_id = %s", (manager_telegram_id,))
                manager = cursor.fetchone()
                if not manager:
                    await query.edit_message_text("You are not authorized as a manager.")
                    return
                manager_id_internal = manager["id"]

                cursor.execute("""
                    SELECT u.support_status, u.telegram_id as user_telegram_id, msg.manager_id as current_manager_of_user
                    FROM users u
                    LEFT JOIN messages msg ON u.id = msg.user_id AND msg.active = 1
                    WHERE u.id = %s
                    ORDER BY msg.timestamp DESC LIMIT 1
                """, (user_id_to_respond,))
                user_status_data = cursor.fetchone()

                if not user_status_data:
                    await query.edit_message_text(f"User #{user_id_to_respond} not found.")
                    return

                if user_status_data['support_status'] == 2 and user_status_data['current_manager_of_user'] == manager_id_internal:
                        await query.edit_message_text(f"You are already chatting with user #{user_id_to_respond}.")
                        return
                elif user_status_data['support_status'] != 1:
                    await query.edit_message_text(f"User #{user_id_to_respond} is no longer waiting for a response or has been taken by another manager.")
                    try:
                        await query.delete_message()
                    except Exception as e_del:
                        logger.warning(f"Delete message after user taken error | {e_del}")
                    return
                
                user_telegram_id_to_notify = user_status_data['user_telegram_id']

                cursor.execute("""
                    INSERT INTO messages (manager_id, user_id, message_text, active)
                    VALUES (%s, %s, %s, 1)
                """, (manager_id_internal, user_id_to_respond, f"[System: Manager ID {manager_id_internal} ({query.from_user.username or query.from_user.first_name}) joined the chat.]\n"))

                cursor.execute("UPDATE users SET support_status = 2 WHERE id = %s", (user_id_to_respond,))

                # Retrieve and clear the client's previous question
                cursor.execute("SELECT initial_message FROM users WHERE id = %s", (user_id_to_respond,))
                initial_msg_row = cursor.fetchone()
                initial_message = initial_msg_row['initial_message'] if initial_msg_row else None
                if initial_message:
                    # Save initial_message into message_text for the dialogue archive
                    cursor.execute("""
                        UPDATE messages SET message_text = CONCAT(IFNULL(message_text, ''), %s)
                        WHERE manager_id = %s AND user_id = %s AND active = 1
                        ORDER BY timestamp DESC LIMIT 1
                    """, (f"[Client]: {initial_message}\n", manager_id_internal, user_id_to_respond))
                    cursor.execute("UPDATE users SET initial_message = NULL WHERE id = %s", (user_id_to_respond,))

                conn.commit()

        await query.edit_message_reply_markup(reply_markup=None)
        await query.message.reply_text(f"You have taken request #{user_id_to_respond}.")

        manager_chat_buttons = [
            [KeyboardButton("Transfer the client"), KeyboardButton("End the conversation")],
            [KeyboardButton("Client history")]
        ]
        manager_chat_keyboard = ReplyKeyboardMarkup(manager_chat_buttons, resize_keyboard=True, one_time_keyboard=False)
        await context.bot.send_message(
            chat_id=manager_telegram_id,
            text=f"You have started a dialogue with the user (ID: {user_id_to_respond}).\nYou can now chat.",
            reply_markup=manager_chat_keyboard
        )

        # Send the client's previously written question to the manager
        if initial_message:
            await context.bot.send_message(
                chat_id=manager_telegram_id,
                text=f"📝 Question from the client:\n{initial_message}"
            )

        logger.info(f"Manager took request | manager_id={manager_telegram_id} | user_id={user_id_to_respond}")

        if user_telegram_id_to_notify:
            await context.bot.send_message(
                chat_id=user_telegram_id_to_notify,
                text="A support agent has joined the chat and will answer your question shortly",
                reply_markup=ReplyKeyboardRemove()
            )
    except ValueError:
        await query.edit_message_text("Error in the request data.")
    except Exception as e:
        logger.error(f"Respond callback error | manager_id={manager_telegram_id} | {e}")
        await context.bot.send_message(chat_id=manager_telegram_id, text="An error occurred while trying to take the request. Please try refreshing the list.")

async def end_conversation_prompt(update: Update, context: ContextTypes.DEFAULT_TYPE):
    manager_telegram_id = update.message.from_user.id
    if not is_manager(manager_telegram_id): 
        return

    try:
        conn = pymysql.connect(**DB_CONFIG)
        with conn:
            with conn.cursor() as cursor:
                cursor.execute("SELECT id FROM managers WHERE telegram_id = %s", (manager_telegram_id,))
                manager_row = cursor.fetchone()
                if not manager_row: return
                manager_id_internal = manager_row["id"]

                cursor.execute("""
                    SELECT u.id as user_id_active
                    FROM users u
                    JOIN messages msg ON u.id = msg.user_id
                    WHERE msg.manager_id = %s AND u.support_status = 2 AND msg.active = 1
                    ORDER BY msg.timestamp DESC LIMIT 1
                """, (manager_id_internal,))
                active_chat = cursor.fetchone()

                if not active_chat:
                    await update.message.reply_text("You have no active conversations to end.")
                    control_button = KeyboardButton("Control panel")
                    auto_replies_btn = KeyboardButton("Auto-replies")
                    control_keyboard = ReplyKeyboardMarkup([[control_button], [auto_replies_btn]], resize_keyboard=True, one_time_keyboard=False)
                    await update.message.reply_text("Returning to the control panel.", reply_markup=control_keyboard)
                    return
                
                user_id_to_end = active_chat["user_id_active"]
    except Exception as e:
        logger.error(f"End conversation prompt error | manager_id={manager_telegram_id} | {e}")
        await update.message.reply_text("An error occurred while trying to initiate ending the conversation.")
        return
    confirmation_buttons = [
        [
            InlineKeyboardButton("Yes, end it 👍", callback_data=f"confirm_end_yes_{user_id_to_end}"),
            InlineKeyboardButton("No, cancel 👎", callback_data=f"confirm_end_cancel_{user_id_to_end}")
        ]
    ]
    confirmation_keyboard = InlineKeyboardMarkup(confirmation_buttons)
    await update.message.reply_text(
        f"Do you really want to end the conversation with client ID: {user_id_to_end}?",
        reply_markup=confirmation_keyboard
    )


async def confirm_end_conversation_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    manager_telegram_id = query.from_user.id
    data = query.data 

    try:
        parts = data.split("_")
        action_type = parts[2]
        user_id_to_process = int(parts[3])

        conn = pymysql.connect(**DB_CONFIG)
        with conn:
            with conn.cursor() as cursor:
                cursor.execute("SELECT id FROM managers WHERE telegram_id = %s", (manager_telegram_id,))
                manager_row = cursor.fetchone()
                if not manager_row:
                    await query.edit_message_text("Error: Manager not found.")
                    return
                manager_id_internal = manager_row["id"]
                
                cursor.execute("SELECT telegram_id FROM users WHERE id = %s", (user_id_to_process,))
                user_to_notify_row = cursor.fetchone()
                user_telegram_id_to_notify = user_to_notify_row["telegram_id"] if user_to_notify_row else None

                if action_type == "yes":
                    cursor.execute("""
                        SELECT id as msg_id FROM messages
                        WHERE user_id = %s AND manager_id = %s AND active = 1
                        ORDER BY timestamp DESC LIMIT 1
                    """, (user_id_to_process, manager_id_internal))
                    active_msg_row = cursor.fetchone()
                    if not active_msg_row:
                        await query.edit_message_text(f"The conversation with client ID: {user_id_to_process} has already been ended or transferred to another manager.")
                        control_button = KeyboardButton("Control panel")
                        auto_replies_btn = KeyboardButton("Auto-replies")
                        control_keyboard = ReplyKeyboardMarkup([[control_button], [auto_replies_btn]], resize_keyboard=True, one_time_keyboard=False)
                        await context.bot.send_message(chat_id=manager_telegram_id, text="Returning to the control panel.", reply_markup=control_keyboard)
                        return

                    cursor.execute("UPDATE users SET support_status = 3, initial_message = NULL WHERE id = %s AND support_status = 2", (user_id_to_process,))
                    cursor.execute("""
                        UPDATE messages SET active = 0, message_text = CONCAT(IFNULL(message_text, ''), %s)
                        WHERE manager_id = %s AND user_id = %s AND active = 1 
                        ORDER BY timestamp DESC LIMIT 1
                    """, (f"\n[System: Manager ID {manager_id_internal} ended the dialogue.]", manager_id_internal, user_id_to_process))
                    conn.commit()

                    await query.edit_message_text(f"The conversation with client ID: {user_id_to_process} has been ended.")
                    logger.info(f"Conversation ended | manager_id={manager_telegram_id} | user_id={user_id_to_process}")
                    control_button = KeyboardButton("Control panel")
                    auto_replies_btn = KeyboardButton("Auto-replies")
                    control_keyboard = ReplyKeyboardMarkup([[control_button], [auto_replies_btn]], resize_keyboard=True, one_time_keyboard=False)
                    await context.bot.send_message(
                        chat_id=manager_telegram_id,
                        text="You have returned to the control panel.",
                        reply_markup=control_keyboard
                    )

                    if user_telegram_id_to_notify:
                        closed_msg_id = active_msg_row["msg_id"]
                        rating_keyboard = InlineKeyboardMarkup([
                            [
                                InlineKeyboardButton("👍", callback_data=f"rate_up_{closed_msg_id}_{user_id_to_process}_{manager_id_internal}"),
                                InlineKeyboardButton("👎", callback_data=f"rate_down_{closed_msg_id}_{user_id_to_process}_{manager_id_internal}")
                            ]
                        ])
                        await context.bot.send_message(
                            chat_id=user_telegram_id_to_notify,
                            text="The request has been closed. Please rate your interaction with our support - it helps us get better.",
                            reply_markup=rating_keyboard
                        )
                
                elif action_type == "cancel":
                    await query.edit_message_text("Ending the conversation has been cancelled. You are continuing the dialogue.")
                else:
                    await query.edit_message_text("Unknown action.")
    except (IndexError, ValueError) as e_parse:
        logger.error(f"Parse callback_data error in confirm_end_conversation | data={data} | {e_parse}")
        await query.edit_message_text("Error in the data. Please try again.")
    except Exception as e:
        logger.error(f"Confirm end conversation error | manager_id={manager_telegram_id} | {e}")
        await query.edit_message_text("A serious error occurred while processing your request.")


async def get_free_managers(current_manager_db_id: int):
    free_managers = []
    try:
        conn = pymysql.connect(**DB_CONFIG)
        with conn:
            with conn.cursor() as cursor:
                cursor.execute("""
                    SELECT id, telegram_id, phone_number, tg_username 
                    FROM managers 
                    WHERE id != %s
                """, (current_manager_db_id,))
                potential_managers = cursor.fetchall()

                for manager in potential_managers:
                    cursor.execute("""
                        SELECT 1 
                        FROM messages msg
                        JOIN users u ON msg.user_id = u.id
                        WHERE msg.manager_id = %s AND msg.active = 1 AND u.support_status = 2
                        LIMIT 1
                    """, (manager['id'],))
                    if not cursor.fetchone():
                        free_managers.append(manager)
        return free_managers
    except Exception as e:
        logger.error(f"Get free managers error | {e}")
        return []

async def initiate_transfer_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    initiating_manager_telegram_id = update.message.from_user.id
    
    if not is_manager(initiating_manager_telegram_id):
        await update.message.reply_text("This function is available to managers only.")
        return

    initiating_manager_db_id = get_manager_db_id(initiating_manager_telegram_id)
    if not initiating_manager_db_id:
        await update.message.reply_text("Error: could not identify you as a manager.")
        return

    active_user_id = None
    active_user_telegram_id = None
    conn_check_chat = None
    try:
        conn_check_chat = pymysql.connect(**DB_CONFIG)
        with conn_check_chat:
            with conn_check_chat.cursor() as cursor:
                cursor.execute("""
                    SELECT u.id as user_db_id, u.telegram_id as user_tg_id
                    FROM users u
                    JOIN messages msg ON u.id = msg.user_id
                    WHERE msg.manager_id = %s AND u.support_status = 2 AND msg.active = 1
                    ORDER BY msg.timestamp DESC LIMIT 1
                """, (initiating_manager_db_id,))
                active_chat_info = cursor.fetchone()
                if active_chat_info:
                    active_user_id = active_chat_info["user_db_id"]
                    active_user_telegram_id = active_chat_info["user_tg_id"]
                else:
                    await update.message.reply_text("You have no active chat to transfer.")
                    control_button = KeyboardButton("Control panel")
                    auto_replies_btn = KeyboardButton("Auto-replies")
                    control_keyboard = ReplyKeyboardMarkup([[control_button], [auto_replies_btn]], resize_keyboard=True, one_time_keyboard=False)
                    await update.message.reply_text("Returning to the control panel.", reply_markup=control_keyboard)
                    return
    except Exception as e:
        logger.error(f"Check active chat for transfer error | manager_id={initiating_manager_telegram_id} | {e}")
        await update.message.reply_text("An error occurred while checking the active chat.")
        return
    finally:
        if conn_check_chat and conn_check_chat.open:
            conn_check_chat.close()
            
    free_managers_list = await get_free_managers(initiating_manager_db_id)

    if not free_managers_list:
        await update.message.reply_text("There are currently no free managers to transfer to.")
        return

    buttons = []
    for manager_data in free_managers_list:
        manager_id = manager_data["id"]
        display_name = manager_data["tg_username"] or manager_data["phone_number"] or f"Manager ID {manager_id}"
        buttons.append([
            InlineKeyboardButton(f"{display_name}", callback_data=f"dotransfer_{manager_id}_{active_user_id}")
        ])
    
    if not buttons:
        await update.message.reply_text("There are currently no free managers to transfer to.")
        return

    reply_markup = InlineKeyboardMarkup(buttons)
    await update.message.reply_text(
        f"Choose the manager to transfer the client to (request ID: {active_user_id}):",
        reply_markup=reply_markup
    )

async def process_transfer_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    initiating_manager_telegram_id = query.from_user.id

    try:
        data_parts = query.data.split("_")
        if len(data_parts) != 3 or data_parts[0] != "dotransfer":
            await query.edit_message_text("Error: invalid transfer data.")
            return
            
        new_manager_db_id = int(data_parts[1])
        user_db_id_to_transfer = int(data_parts[2])

        initiating_manager_db_id = get_manager_db_id(initiating_manager_telegram_id)
        if not initiating_manager_db_id:
            await query.edit_message_text("Error: could not identify you.")
            return

        conn = None
        try:
            conn = pymysql.connect(**DB_CONFIG)
            with conn.cursor() as cursor:
                cursor.execute("""
                    SELECT msg.id as message_id, u.telegram_id as user_telegram_id,
                           m_new.telegram_id as new_manager_telegram_id,
                           m_new.tg_username as new_manager_tg_username,
                           m_new.phone_number as new_manager_phone
                    FROM messages msg
                    JOIN users u ON msg.user_id = u.id
                    JOIN managers m_init ON msg.manager_id = m_init.id
                    JOIN managers m_new ON m_new.id = %s 
                    WHERE msg.user_id = %s AND msg.manager_id = %s AND msg.active = 1 AND u.support_status = 2
                    ORDER BY msg.timestamp DESC LIMIT 1
                """, (new_manager_db_id, user_db_id_to_transfer, initiating_manager_db_id))
                chat_details = cursor.fetchone()

                if not chat_details:
                    await query.edit_message_text("Could not transfer the chat: it may already be closed or transferred.")
                    return

                active_message_id = chat_details['message_id']
                user_telegram_id_to_notify = chat_details['user_telegram_id']
                new_manager_telegram_id_to_notify = chat_details['new_manager_telegram_id']
                new_manager_display_name = chat_details['new_manager_tg_username'] or chat_details['new_manager_phone'] or f"ID {new_manager_db_id}"

                cursor.execute("""
                    SELECT 1 FROM messages msg
                    JOIN users u ON msg.user_id = u.id
                    WHERE msg.manager_id = %s AND msg.active = 1 AND u.support_status = 2
                    LIMIT 1
                """, (new_manager_db_id,))
                if cursor.fetchone():
                    await query.edit_message_text(f"Manager {new_manager_display_name} just became busy. Try transferring to someone else or later.")
                    return

                transfer_log_message = f"\n\n[System: Chat transferred from manager ID {initiating_manager_db_id} ({query.from_user.username or query.from_user.first_name}) to manager ID {new_manager_db_id} ({new_manager_display_name})]\n"
                cursor.execute("""
                    UPDATE messages 
                    SET manager_id = %s, message_text = CONCAT(IFNULL(message_text, ''), %s)
                    WHERE id = %s
                """, (new_manager_db_id, transfer_log_message, active_message_id))
                
                conn.commit()

            await query.edit_message_text(f"The client (request ID: {user_db_id_to_transfer}) successfully transferred to manager {new_manager_display_name}.")

            control_button = KeyboardButton("Control panel")
            auto_replies_btn = KeyboardButton("Auto-replies")
            control_keyboard = ReplyKeyboardMarkup([[control_button], [auto_replies_btn]], resize_keyboard=True, one_time_keyboard=False)
            await context.bot.send_message(
                chat_id=initiating_manager_telegram_id,
                text="You have returned to the control panel.",
                reply_markup=control_keyboard
            )

            manager_chat_buttons = [
                [KeyboardButton("Transfer the client"), KeyboardButton("End the conversation")],
                [KeyboardButton("Client history")]
            ]
            manager_chat_keyboard = ReplyKeyboardMarkup(manager_chat_buttons, resize_keyboard=True, one_time_keyboard=False)
            await context.bot.send_message(
                chat_id=new_manager_telegram_id_to_notify,
                text=f"A client has been transferred to you (request ID: {user_db_id_to_transfer}). You can now chat.",
                reply_markup=manager_chat_keyboard
            )
            logger.info(f"Client transferred | from_manager={initiating_manager_telegram_id} | to_manager={new_manager_db_id} | user_id={user_db_id_to_transfer}")

            if user_telegram_id_to_notify:
                await context.bot.send_message(
                    chat_id=user_telegram_id_to_notify,
                    text="Your request has been transferred to another support agent. Please continue - they are already aware of the situation.",
                )

        except pymysql.Error as db_err:
            logger.error(f"DB error during chat transfer | {db_err}")
            await query.edit_message_text("A database error occurred while transferring the chat.")
        except Exception as e_inner:
            logger.error(f"Internal error during chat transfer | {e_inner}")
            await query.edit_message_text("An unexpected error occurred while transferring the chat.")
        finally:
            if conn and conn.open:
                conn.close()
    
    except (IndexError, ValueError) as e_parse:
        logger.error(f"Parse callback_data error for transfer | data={query.data} | {e_parse}")
        await query.edit_message_text("Error in the transfer data. Please try again.")
    except Exception as e_outer:
        logger.error(f"Outer error in process_transfer_callback_handler | {e_outer}")

        try:
            await query.edit_message_text("A serious error occurred while processing the client transfer.")
        except: 
            await context.bot.send_message(chat_id=initiating_manager_telegram_id, text="A serious error occurred while processing the client transfer.")


async def promote_user_to_manager(user_db_id: int, user_telegram_id: int, user_phone_number: str) -> tuple[bool, str]:
    """Assigns a user as a manager. user_db_id is the ID from the users table."""
    if not user_phone_number or user_phone_number == "N/A":
        return False, "Cannot assign a user without a phone number."
    try:
        conn = pymysql.connect(**DB_CONFIG)
        with conn:
            with conn.cursor() as cursor:
                cursor.execute("SELECT tg_username FROM users WHERE id = %s", (user_db_id,))
                user_info = cursor.fetchone()
                manager_tg_username = user_info['tg_username'] if user_info and user_info['tg_username'] else None
                
                cursor.execute("SELECT id FROM managers WHERE telegram_id = %s", (user_telegram_id,))
                if cursor.fetchone():
                    return False, f"The user with number {user_phone_number} (TG ID: {user_telegram_id}) is already a manager."

                cursor.execute("""
                    INSERT INTO managers (telegram_id, phone_number, tg_username)
                    VALUES (%s, %s, %s)
                """, (user_telegram_id, user_phone_number, manager_tg_username))
                conn.commit()
                logger.info(f"User promoted to manager | user_id={user_telegram_id} | phone={user_phone_number}")
                return True, f"The user {manager_tg_username or user_phone_number} (TG ID: {user_telegram_id}) has been successfully assigned as a manager."
    except pymysql.err.IntegrityError:
        logger.warning(f"User already manager (IntegrityError) | user_id={user_telegram_id}")
        return False, f"The user with TG ID {user_telegram_id} is already a manager (IntegrityError)."
    except Exception as e:
        logger.error(f"Promote user to manager error | user_id={user_telegram_id} | {e}")
        return False, f"An error occurred while assigning the manager: {e}"

async def get_all_users_for_supervisor():
    """Returns the list of all users (id, tg_username, phone_number) for assignment as a manager."""
    try:
        conn = pymysql.connect(**DB_CONFIG)
        with conn:
            with conn.cursor() as cursor:
                cursor.execute("SELECT id, telegram_id, tg_username, phone_number FROM users WHERE phone_number IS NOT NULL AND phone_number != ''")
                users = cursor.fetchall()
                return users
    except Exception as e:
        logger.error(f"Get all users for supervisor error | {e}")
        return []

async def assign_manager_prompt_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    supervisor_telegram_id = update.message.from_user.id
    if not is_supervisor(supervisor_telegram_id):
        await update.message.reply_text("This function is available to supervisors only.")
        return

    assign_menu = InlineKeyboardMarkup([
        [InlineKeyboardButton("All users", callback_data="assign_all")],
        [InlineKeyboardButton("🔍 Search by contact", callback_data="assign_search_prompt")]
    ])
    await update.message.reply_text("Assign a manager - choose an action:", reply_markup=assign_menu)


async def assign_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handles the manager assignment menu: all or search."""
    query = update.callback_query
    await query.answer()

    supervisor_id = query.from_user.id
    if not is_supervisor(supervisor_id):
        await query.edit_message_text("This action is available to supervisors only.")
        return

    action = query.data

    if action == "assign_search_prompt":
        context.user_data['awaiting_assign_search'] = True
        await query.edit_message_text(
            "🔍 Enter a search query:\n\n"
            "You can search by username or phone number.\n"
            "For example: @username, +1, 1234567890"
        )
        return

    # assign_all
    await show_assign_results(query, context, search_query=None)


async def show_assign_results(source, context, search_query=None):
    """Shows the list of users for assignment as a manager."""
    try:
        conn = pymysql.connect(**DB_CONFIG)
        with conn:
            with conn.cursor() as cursor:
                if search_query:
                    search_param = f"%{search_query}%"
                    cursor.execute("""
                        SELECT id, telegram_id, tg_username, phone_number
                        FROM users
                        WHERE phone_number IS NOT NULL AND phone_number != ''
                          AND (tg_username LIKE %s OR phone_number LIKE %s)
                    """, (search_param, search_param))
                else:
                    cursor.execute("""
                        SELECT id, telegram_id, tg_username, phone_number
                        FROM users
                        WHERE phone_number IS NOT NULL AND phone_number != ''
                    """)
                users_to_assign = cursor.fetchall()

        is_callback = hasattr(source, 'edit_message_text')

        if not users_to_assign:
            empty_text = f"For the query «{search_query}» no one was found." if search_query else "There are currently no registered users with phone numbers."
            if is_callback:
                await source.edit_message_text(empty_text)
            else:
                await source.message.reply_text(empty_text)
            return

        buttons = []
        for user_data in users_to_assign:
            user_id = user_data["id"]
            user_tg_id = user_data["telegram_id"]
            phone = user_data["phone_number"]
            username = user_data["tg_username"] or f"ID: {user_tg_id}"

            if is_manager(user_tg_id):
                button_text = f"✅ {username} ({phone}) - Already a manager"
                callback_data = f"noop_manager_{user_id}"
            else:
                button_text = f"{username} ({phone})"
                callback_data = f"promote_{user_id}_{user_tg_id}_{phone.replace('+', 'plus')}"
            buttons.append([InlineKeyboardButton(button_text, callback_data=callback_data)])

        if not buttons:
            no_result = "All found users are already managers." if search_query else "All registered users are already managers."
            if is_callback:
                await source.edit_message_text(no_result)
            else:
                await source.message.reply_text(no_result)
            return

        reply_markup = InlineKeyboardMarkup(buttons)
        header = f"🔍 Search results «{search_query}» ({len(buttons)}):" if search_query else f"User list ({len(buttons)}):"

        if is_callback:
            await source.edit_message_text(header, reply_markup=reply_markup)
        else:
            await source.message.reply_text(header, reply_markup=reply_markup)

    except Exception as e:
        logger.error(f"Show assign results error | search={search_query} | {e}")
        error_text = "An error occurred while loading the user list."
        is_callback = hasattr(source, 'edit_message_text')
        if is_callback:
            await source.edit_message_text(error_text)
        else:
            await source.message.reply_text(error_text)


async def assign_manager_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    supervisor_telegram_id = query.from_user.id

    if not is_supervisor(supervisor_telegram_id):
        await query.edit_message_text("This action is available to supervisors only.")
        return

    data = query.data
    
    if data.startswith("noop_manager_"):
        await query.edit_message_text("This user is already a manager.")
        return

    if not data.startswith("promote_"):
        await query.edit_message_text("Invalid command.")
        return

    try:
        parts = data.split("_")
        user_id_in_users_table = int(parts[1])
        user_telegram_id_to_promote = int(parts[2])
        
        actual_phone_number = None
        conn_check = pymysql.connect(**DB_CONFIG)
        with conn_check:
            with conn_check.cursor() as cursor_check:
                cursor_check.execute("SELECT phone_number FROM users WHERE id = %s AND telegram_id = %s", 
                                             (user_id_in_users_table, user_telegram_id_to_promote))
                user_details = cursor_check.fetchone()
                if user_details and user_details['phone_number']:
                    actual_phone_number = user_details['phone_number']
                else:
                    await query.edit_message_text(f"Could not find the user (ID: {user_id_in_users_table}, TG_ID: {user_telegram_id_to_promote}) or they have no phone number.")
                    return
        
        if not actual_phone_number:
            await query.edit_message_text(f"Cannot assign the user (ID: {user_id_in_users_table}) without a valid phone number in the database.")
            return

        success, message = await promote_user_to_manager(user_id_in_users_table, user_telegram_id_to_promote, actual_phone_number)
        
        await query.edit_message_text(message)

        if success:
            try:
                await context.bot.send_message(
                    chat_id=user_telegram_id_to_promote,
                    text="Congratulations! You have been assigned as a support manager."
                )
            except Exception as e_notify:
                logger.warning(f"Failed to notify new manager | manager_id={user_telegram_id_to_promote} | {e_notify}")

    except (IndexError, ValueError) as e_parse:
        logger.error(f"Parse callback_data error in assign_manager | data={data} | {e_parse}")
        await query.edit_message_text("Error in the data. Please try again.")
    except Exception as e:
        logger.error(f"Assign manager callback error | {e}")
        await query.edit_message_text("A serious error occurred while processing your request.")


async def archive_dialogues_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    supervisor_id = update.message.from_user.id
    if not is_supervisor(supervisor_id):
        return

    archive_menu = InlineKeyboardMarkup([
        [InlineKeyboardButton("All dialogues (last 50)", callback_data="archive_all")],
        [InlineKeyboardButton("🔍 Search by contact", callback_data="archive_search_prompt")]
    ])
    await update.message.reply_text("Dialogue archive - choose an action:", reply_markup=archive_menu)


async def archive_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handles the archive menu: all dialogues or search."""
    query = update.callback_query
    await query.answer()

    supervisor_id = query.from_user.id
    if not is_supervisor(supervisor_id):
        await query.edit_message_text("This action is available to supervisors only.")
        return

    action = query.data

    if action == "archive_search_prompt":
        context.user_data['awaiting_archive_search'] = True
        await query.edit_message_text(
            "🔍 Enter a search query:\n\n"
            "You can search by the client's or operator's username or phone number.\n"
            "For example: @username, +380, 0671234567"
        )
        return

    # archive_all - show all dialogues
    await show_archive_results(query, context, search_query=None)


async def archive_search_text_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handles a text search query from the supervisor."""
    supervisor_id = update.message.from_user.id
    if not is_supervisor(supervisor_id):
        return
    if not context.user_data.get('awaiting_archive_search'):
        return

    context.user_data.pop('awaiting_archive_search', None)
    search_query = update.message.text.strip()
    await show_archive_results(update, context, search_query=search_query)


async def show_archive_results(source, context, search_query=None):
    """Shows the archive results. source is either a CallbackQuery or an Update."""
    try:
        conn = pymysql.connect(**DB_CONFIG)
        with conn:
            with conn.cursor() as cursor:
                if search_query:
                    search_param = f"%{search_query}%"
                    cursor.execute("""
                        SELECT
                            msg.id,
                            msg.timestamp,
                            u.tg_username as user_username,
                            u.phone_number as user_phone,
                            m.tg_username as manager_username,
                            m.phone_number as manager_phone,
                            r.rating
                        FROM messages msg
                        LEFT JOIN users u ON msg.user_id = u.id
                        LEFT JOIN managers m ON msg.manager_id = m.id
                        LEFT JOIN ratings r ON r.message_id = msg.id AND r.user_id = msg.user_id
                        WHERE msg.active = 0
                          AND (
                            u.tg_username LIKE %s OR u.phone_number LIKE %s
                            OR m.tg_username LIKE %s OR m.phone_number LIKE %s
                          )
                        ORDER BY msg.timestamp DESC
                        LIMIT 50
                    """, (search_param, search_param, search_param, search_param))
                else:
                    cursor.execute("""
                        SELECT
                            msg.id,
                            msg.timestamp,
                            u.tg_username as user_username,
                            u.phone_number as user_phone,
                            m.tg_username as manager_username,
                            m.phone_number as manager_phone,
                            r.rating
                        FROM messages msg
                        LEFT JOIN users u ON msg.user_id = u.id
                        LEFT JOIN managers m ON msg.manager_id = m.id
                        LEFT JOIN ratings r ON r.message_id = msg.id AND r.user_id = msg.user_id
                        WHERE msg.active = 0
                        ORDER BY msg.timestamp DESC
                        LIMIT 50
                    """)
                archived_dialogues = cursor.fetchall()

        # Determine how to respond (callback vs message)
        is_callback = hasattr(source, 'edit_message_text')

        if not archived_dialogues:
            empty_text = "Nothing found for the query." if search_query else "The archive of completed dialogues is empty."
            if is_callback:
                await source.edit_message_text(empty_text)
            else:
                await source.message.reply_text(empty_text)
            return

        buttons = []
        for dialogue in archived_dialogues:
            dialogue_id = dialogue['id']
            user_display = dialogue['user_username'] or dialogue['user_phone'] or "N/A"
            manager_display = dialogue['manager_username'] or dialogue['manager_phone'] or "N/A"
            timestamp_str = dialogue['timestamp'].strftime('%Y-%m-%d %H:%M')
            rating_icon = ""
            if dialogue['rating'] is not None:
                rating_icon = " 👍" if dialogue['rating'] == 1 else " 👎"

            button_text = f"№{dialogue_id} ({timestamp_str}) | {user_display} <> {manager_display}{rating_icon}"
            buttons.append([
                InlineKeyboardButton(button_text, callback_data=f"view_archive_{dialogue_id}")
            ])

        reply_markup = InlineKeyboardMarkup(buttons)
        header = f"🔍 Search results «{search_query}» ({len(archived_dialogues)}):" if search_query else f"Dialogue archive ({len(archived_dialogues)}):"

        if is_callback:
            await source.edit_message_text(header, reply_markup=reply_markup)
        else:
            await source.message.reply_text(header, reply_markup=reply_markup)

        logger.info(f"Archive shown | search={'«' + search_query + '»' if search_query else 'all'} | count={len(archived_dialogues)}")

    except Exception as e:
        logger.error(f"Show archive results error | search={search_query} | {e}")
        error_text = "An error occurred while loading the archive."
        is_callback = hasattr(source, 'edit_message_text')
        if is_callback:
            await source.edit_message_text(error_text)
        else:
            await source.message.reply_text(error_text)


async def view_archive_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    supervisor_id = query.from_user.id
    if not is_supervisor(supervisor_id):
        await query.edit_message_text("This action is available to supervisors only.")
        return

    try:
        message_id = int(query.data.split("_")[2])
    except (IndexError, ValueError):
        await query.edit_message_text("Error: Invalid dialogue ID.")
        return

    dialogue_info = None
    try:
        conn = pymysql.connect(**DB_CONFIG)
        with conn:
            with conn.cursor() as cursor:
                cursor.execute("""
                    SELECT
                        msg.message_text,
                        msg.timestamp,
                        u.tg_username as user_username,
                        u.phone_number as user_phone,
                        m.tg_username as manager_username,
                        m.phone_number as manager_phone,
                        r.rating,
                        r.comment as rating_comment,
                        r.timestamp as rating_timestamp
                    FROM messages msg
                    LEFT JOIN users u ON msg.user_id = u.id
                    LEFT JOIN managers m ON msg.manager_id = m.id
                    LEFT JOIN ratings r ON r.message_id = msg.id AND r.user_id = msg.user_id
                    WHERE msg.id = %s
                """, (message_id,))
                dialogue_info = cursor.fetchone()

        if not dialogue_info:
            await query.edit_message_text("Dialogue not found.")
            return

        user_display = dialogue_info['user_username'] or dialogue_info['user_phone'] or "Unknown user"
        manager_display = dialogue_info['manager_username'] or dialogue_info['manager_phone'] or "Unknown manager"
        timestamp_str = dialogue_info['timestamp'].strftime('%Y-%m-%d %H:%M:%S')
        
        html_content = f"""
        <!DOCTYPE html>
        <html lang="en">
        <head>
            <meta charset="UTF-8">
            <title>Dialogue archive #{message_id}</title>
            <style>
                body {{ font-family: Arial, sans-serif; line-height: 1.6; margin: 20px; }}
                h1, h2 {{ color: #333; }}
                .message-container {{ border: 1px solid #ccc; border-radius: 8px; padding: 15px; margin-top: 20px; }}
                .message {{ padding: 8px; margin-bottom: 5px; border-radius: 5px; }}
                .user {{ background-color: #e1ffc7; text-align: left; }}
                .manager {{ background-color: #c7e1ff; text-align: left; }}
                .system {{ background-color: #f0f0f0; font-style: italic; color: #666; text-align: center; }}
                .meta {{ font-size: 0.9em; color: #555; border-bottom: 1px solid #eee; padding-bottom: 10px; margin-bottom: 10px; }}
                .rating-block {{ margin-top: 15px; padding: 12px; background: #fff8e1; border: 1px solid #ffe082; border-radius: 8px; }}
                .rating-block .comment {{ margin-top: 6px; font-style: italic; color: #555; }}
            </style>
        </head>
        <body>
            <h1>Dialogue archive #{message_id}</h1>
            <div class="meta">
                <p><strong>Date:</strong> {timestamp_str}</p>
                <p><strong>Client:</strong> {user_display}</p>
                <p><strong>Manager:</strong> {manager_display}</p>
            </div>
            <div class="message-container">
                <h2>Message history:</h2>
        """

        dialogue_text = dialogue_info['message_text'] or "[Dialogue is empty]"
        lines = dialogue_text.strip().split('\n')

        for line in lines:
            line_html = line.replace('<', '&lt;').replace('>', '&gt;')
            if line.startswith("Client"):
                html_content += f'<div class="message user">{line_html}</div>\n'
            elif line.startswith("Manager"):
                html_content += f'<div class="message manager">{line_html}</div>\n'
            elif line.startswith("[System:"):
                html_content += f'<div class="message system">{line_html}</div>\n'
            else:
                html_content += f'<div class="message user">{line_html}</div>\n'

        if dialogue_info['rating'] is not None:
            r_emoji = "👍 Positive" if dialogue_info['rating'] == 1 else "👎 Negative"
            r_time = dialogue_info['rating_timestamp'].strftime('%Y-%m-%d %H:%M') if dialogue_info.get('rating_timestamp') else ""
            html_content += f"""
                <div class="rating-block">
                    <strong>Client's rating:</strong> {r_emoji} {f'({r_time})' if r_time else ''}
"""
            if dialogue_info.get('rating_comment'):
                comment_html = dialogue_info['rating_comment'].replace('<', '&lt;').replace('>', '&gt;')
                html_content += f'                    <div class="comment">Comment: «{comment_html}»</div>\n'
            html_content += "                </div>\n"

        html_content += """
            </div>
        </body>
        </html>
        """

        temp_f = None
        try:
            with tempfile.NamedTemporaryFile('w', delete=False, suffix='.html', encoding='utf-8') as temp_f:
                temp_f.write(html_content)
                temp_file_path = temp_f.name
            
            await context.bot.send_document(
                chat_id=query.from_user.id,
                document=open(temp_file_path, 'rb'),
                filename=f"dialogue_{message_id}.html"
            )
            await query.edit_message_text(f"The HTML archive for dialogue #{message_id} has been sent.")

        finally:
            if temp_f:
                os.remove(temp_file_path)

    except Exception as e:
        logger.error(f"Create/send HTML archive error | message_id={message_id} | {e}")
        try:
            await query.edit_message_text("An error occurred while generating the archive.")
        except:
            await context.bot.send_message(chat_id=query.from_user.id, text="An error occurred while generating the archive.")


def check_auto_reply(user_message):
    """Checks the user's message for a match against auto-reply keywords.
    Returns (rule_id, reply_text) with the most matches, or (None, None)."""
    try:
        conn = pymysql.connect(**DB_CONFIG)
        with conn:
            with conn.cursor() as cursor:
                cursor.execute("SELECT id, keywords, reply_text FROM auto_replies")
                rules = cursor.fetchall()

        if not rules:
            return None, None

        user_msg_lower = user_message.lower()
        best_match_id = None
        best_match_text = None
        best_count = 0

        for rule in rules:
            keywords = [kw.strip().lower() for kw in rule["keywords"].split(",") if kw.strip()]
            match_count = sum(1 for kw in keywords if kw in user_msg_lower)
            if match_count > best_count:
                best_count = match_count
                best_match_id = rule["id"]
                best_match_text = rule["reply_text"]

        if best_count > 0:
            return best_match_id, best_match_text
        return None, None
    except Exception as e:
        logger.error(f"Check auto reply error | {e}")
        return None, None


# ===== AUTO-REPLY BUILDER =====

async def auto_replies_menu_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Auto-replies menu for the manager."""
    telegram_id = update.message.from_user.id
    if not is_manager(telegram_id):
        await update.message.reply_text("This function is available to managers only.")
        return

    buttons = InlineKeyboardMarkup([
        [InlineKeyboardButton("📋 View all", callback_data="ar_list")],
        [InlineKeyboardButton("➕ Add new", callback_data="ar_add_start")],
    ])
    await update.message.reply_text("Auto-replies - choose an action:", reply_markup=buttons)


async def ar_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handles all callbacks of the auto-reply builder."""
    query = update.callback_query
    await query.answer()
    data = query.data
    telegram_id = query.from_user.id

    if not is_manager(telegram_id):
        await query.edit_message_text("This action is available to managers only.")
        return

    # --- List of all auto-replies ---
    if data == "ar_list":
        try:
            conn = pymysql.connect(**DB_CONFIG)
            with conn:
                with conn.cursor() as cursor:
                    cursor.execute("SELECT id, keywords, reply_text FROM auto_replies ORDER BY id ASC")
                    rules = cursor.fetchall()

            if not rules:
                await query.edit_message_text("There are no auto-replies yet. Add the first one!")
                return

            buttons = []
            for rule in rules:
                keywords_preview = rule["keywords"][:40] + ("..." if len(rule["keywords"]) > 40 else "")
                buttons.append([InlineKeyboardButton(
                    f"#{rule['id']}: {keywords_preview}",
                    callback_data=f"ar_view_{rule['id']}"
                )])
            buttons.append([InlineKeyboardButton("⬅️ Back", callback_data="ar_back_menu")])

            await query.edit_message_text(
                f"Total auto-replies: {len(rules)}\nChoose one to view/edit:",
                reply_markup=InlineKeyboardMarkup(buttons)
            )
        except Exception as e:
            logger.error(f"AR list error | {e}")
            await query.edit_message_text("Error loading the list.")
        return

    # --- View a specific auto-reply ---
    if data.startswith("ar_view_"):
        rule_id = int(data.split("_")[2])
        try:
            conn = pymysql.connect(**DB_CONFIG)
            with conn:
                with conn.cursor() as cursor:
                    cursor.execute("SELECT id, keywords, reply_text FROM auto_replies WHERE id = %s", (rule_id,))
                    rule = cursor.fetchone()

            if not rule:
                await query.edit_message_text("Auto-reply not found.")
                return

            text = (
                f"<b>Auto-reply #{rule['id']}</b>\n\n"
                f"<b>Keywords:</b>\n{rule['keywords']}\n\n"
                f"<b>Reply:</b>\n{rule['reply_text']}"
            )
            buttons = InlineKeyboardMarkup([
                [InlineKeyboardButton("✏️ Edit keywords", callback_data=f"ar_edit_kw_{rule_id}")],
                [InlineKeyboardButton("✏️ Edit reply", callback_data=f"ar_edit_text_{rule_id}")],
                [InlineKeyboardButton("🗑 Delete", callback_data=f"ar_delete_confirm_{rule_id}")],
                [InlineKeyboardButton("⬅️ Back to list", callback_data="ar_list")]
            ])
            await query.edit_message_text(text, reply_markup=buttons, parse_mode="HTML")
        except Exception as e:
            logger.error(f"AR view error | rule_id={rule_id} | {e}")
            await query.edit_message_text("Error while loading.")
        return

    # --- Add a new one: request keywords ---
    if data == "ar_add_start":
        context.user_data['ar_state'] = 'awaiting_keywords'
        await query.edit_message_text(
            "Enter keywords separated by commas.\n\n"
            "For example: schedule, working hours, when are you open"
        )
        return

    # --- Edit keywords ---
    if data.startswith("ar_edit_kw_"):
        rule_id = int(data.split("_")[3])
        context.user_data['ar_state'] = 'editing_keywords'
        context.user_data['ar_edit_id'] = rule_id
        await query.edit_message_text("Enter the new keywords separated by commas:")
        return

    # --- Edit the reply text ---
    if data.startswith("ar_edit_text_"):
        rule_id = int(data.split("_")[3])
        context.user_data['ar_state'] = 'editing_reply'
        context.user_data['ar_edit_id'] = rule_id
        await query.edit_message_text("Enter the new reply text:")
        return

    # --- Deletion confirmation ---
    if data.startswith("ar_delete_confirm_"):
        rule_id = int(data.split("_")[3])
        buttons = InlineKeyboardMarkup([
            [InlineKeyboardButton("✅ Yes, delete", callback_data=f"ar_delete_yes_{rule_id}")],
            [InlineKeyboardButton("❌ Cancel", callback_data=f"ar_view_{rule_id}")]
        ])
        await query.edit_message_text(f"Do you really want to delete auto-reply #{rule_id}?", reply_markup=buttons)
        return

    # --- Deletion ---
    if data.startswith("ar_delete_yes_"):
        rule_id = int(data.split("_")[3])
        try:
            conn = pymysql.connect(**DB_CONFIG)
            with conn:
                with conn.cursor() as cursor:
                    cursor.execute("DELETE FROM auto_replies WHERE id = %s", (rule_id,))
                conn.commit()
            await query.edit_message_text(f"Auto-reply #{rule_id} deleted.")
            logger.info(f"Auto reply deleted | id={rule_id} | by={telegram_id}")
        except Exception as e:
            logger.error(f"AR delete error | rule_id={rule_id} | {e}")
            await query.edit_message_text("Error while deleting.")
        return

    # --- Back to menu ---
    if data == "ar_back_menu":
        buttons = InlineKeyboardMarkup([
            [InlineKeyboardButton("📋 View all", callback_data="ar_list")],
            [InlineKeyboardButton("➕ Add new", callback_data="ar_add_start")],
        ])
        await query.edit_message_text("Auto-replies - choose an action:", reply_markup=buttons)
        return


async def ar_feedback_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """The client pressed 👍 or 👎 on an auto-reply."""
    query = update.callback_query
    await query.answer()
    data = query.data  # ar_like_<rule_id>_<user_id> or ar_dislike_<rule_id>_<user_id>

    parts = data.split("_")
    reaction = parts[1]  # like or dislike
    rule_id = int(parts[2])
    user_id_internal = int(parts[3])

    try:
        conn = pymysql.connect(**DB_CONFIG)
        with conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO auto_reply_feedback (auto_reply_id, user_id, reaction) VALUES (%s, %s, %s)",
                    (rule_id, user_id_internal, reaction)
                )
            conn.commit()

        remaining_buttons = InlineKeyboardMarkup([
            [InlineKeyboardButton(
                "💬 Contact a support agent",
                callback_data=f"ar_connect_operator_{user_id_internal}"
            )]
        ])
        if reaction == "like":
            await query.edit_message_text(
                "Thank you for your rating! If you have any more questions, you can always reach out to a support agent again.",
                reply_markup=remaining_buttons
            )
        else:
            await query.edit_message_text(
                "Your question is trickier than it looks 😅. Would you like to bring a support agent into the chat? "
                "They will do everything they can to help you",
                reply_markup=remaining_buttons
            )
        logger.info(f"Auto-reply feedback | rule_id={rule_id} | user_id={user_id_internal} | reaction={reaction}")
    except Exception as e:
        logger.error(f"AR feedback error | {e}")


async def ar_connect_operator_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """The client pressed 'Contact an operator' after an auto-reply."""
    query = update.callback_query
    await query.answer()
    data = query.data

    user_id_internal = int(data.split("_")[3])

    try:
        conn = pymysql.connect(**DB_CONFIG)
        with conn:
            with conn.cursor() as cursor:
                cursor.execute("SELECT support_status FROM users WHERE id = %s", (user_id_internal,))
                user_row = cursor.fetchone()
                if not user_row or user_row["support_status"] != 3:
                    await query.edit_message_text("Your request has already been accepted or is being processed.")
                    return

                cursor.execute(
                    "UPDATE users SET support_status = 1 WHERE id = %s",
                    (user_id_internal,)
                )
            conn.commit()

        await query.edit_message_text(
            "Thank you! A support agent will join shortly. "
            "While you wait, please describe your question in more detail so we can help as quickly as possible."
        )
        await notify_managers_about_new_user(context, user_id_internal)
        logger.info(f"Client connected to operator after auto-reply | user_id={user_id_internal}")
    except Exception as e:
        logger.error(f"AR connect operator error | user_id={user_id_internal} | {e}")
        await query.edit_message_text("An error occurred. Try /start.")


async def chat_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.message.from_user
    telegram_id = user.id

    # Determine the message text for logging or the media caption
    text_content = update.message.text
    caption = update.message.caption
    
    # Build the representation for the database logs (text or media description)
    log_text = ""
    if text_content:
        log_text = text_content
    elif update.message.photo:
        log_text = f"[Photo] {caption if caption else ''}"
    elif update.message.video:
        log_text = f"[Video] {caption if caption else ''}"
    elif update.message.document:
        log_text = f"[File] {caption if caption else ''} ({update.message.document.file_name})"
    else:
        log_text = "[Unknown message type]"

    # Ignore commands and system buttons
    if log_text.startswith('/') or log_text in [
        "Control panel",
        "End the conversation", "Transfer the client", "Assign a manager",
        "Dialogue archive", "Operator ratings", "Client history", "Auto-replies",
        "Auto-reply statistics"
    ]:
        return

    conn = None
    try:
        conn = pymysql.connect(**DB_CONFIG)
        with conn:
            with conn.cursor() as cursor:
                # 1. CHECK: IS THIS A SUPERVISOR
                if is_supervisor(telegram_id):
                    search_text = text_content.strip() if text_content else log_text.strip()
                    if context.user_data.get('awaiting_archive_search'):
                        context.user_data.pop('awaiting_archive_search', None)
                        await show_archive_results(update, context, search_query=search_text)
                    elif context.user_data.get('awaiting_assign_search'):
                        context.user_data.pop('awaiting_assign_search', None)
                        await show_assign_results(update, context, search_query=search_text)
                    return

                cursor.execute("SELECT id, tg_username FROM managers WHERE telegram_id = %s", (telegram_id,))
                manager_row = cursor.fetchone()

                # --- LOGIC FOR THE MANAGER ---
                if manager_row:
                    manager_id_internal = manager_row["id"]
                    manager_name_display = manager_row["tg_username"] or user.first_name

                    # Handle input for the auto-reply builder
                    ar_state = context.user_data.get('ar_state')
                    if ar_state and text_content:
                        if ar_state == 'awaiting_keywords':
                            context.user_data['ar_new_keywords'] = text_content.strip()
                            context.user_data['ar_state'] = 'awaiting_reply_text'
                            await update.message.reply_text("Now enter the automatic reply text:")
                            return
                        elif ar_state == 'awaiting_reply_text':
                            keywords = context.user_data.pop('ar_new_keywords', '')
                            context.user_data.pop('ar_state', None)
                            try:
                                conn_ar = pymysql.connect(**DB_CONFIG)
                                with conn_ar:
                                    with conn_ar.cursor() as cur_ar:
                                        cur_ar.execute(
                                            "INSERT INTO auto_replies (keywords, reply_text, created_by) VALUES (%s, %s, %s)",
                                            (keywords, text_content.strip(), telegram_id)
                                        )
                                    conn_ar.commit()
                                await update.message.reply_text(
                                    f"✅ Auto-reply created!\n\n"
                                    f"<b>Keywords:</b> {keywords}\n"
                                    f"<b>Reply:</b> {text_content.strip()}",
                                    parse_mode="HTML"
                                )
                                logger.info(f"Auto reply created | keywords={keywords} | by={telegram_id}")
                            except Exception as e_ar:
                                logger.error(f"AR create error | {e_ar}")
                                await update.message.reply_text("Error while saving the auto-reply.")
                            return
                        elif ar_state == 'editing_keywords':
                            rule_id = context.user_data.pop('ar_edit_id', None)
                            context.user_data.pop('ar_state', None)
                            try:
                                conn_ar = pymysql.connect(**DB_CONFIG)
                                with conn_ar:
                                    with conn_ar.cursor() as cur_ar:
                                        cur_ar.execute("UPDATE auto_replies SET keywords = %s WHERE id = %s", (text_content.strip(), rule_id))
                                    conn_ar.commit()
                                await update.message.reply_text(f"✅ Keywords for auto-reply #{rule_id} updated.")
                                logger.info(f"AR keywords updated | id={rule_id} | by={telegram_id}")
                            except Exception as e_ar:
                                logger.error(f"AR edit keywords error | {e_ar}")
                                await update.message.reply_text("Error while updating.")
                            return
                        elif ar_state == 'editing_reply':
                            rule_id = context.user_data.pop('ar_edit_id', None)
                            context.user_data.pop('ar_state', None)
                            try:
                                conn_ar = pymysql.connect(**DB_CONFIG)
                                with conn_ar:
                                    with conn_ar.cursor() as cur_ar:
                                        cur_ar.execute("UPDATE auto_replies SET reply_text = %s WHERE id = %s", (text_content.strip(), rule_id))
                                    conn_ar.commit()
                                await update.message.reply_text(f"✅ Reply text for auto-reply #{rule_id} updated.")
                                logger.info(f"AR reply text updated | id={rule_id} | by={telegram_id}")
                            except Exception as e_ar:
                                logger.error(f"AR edit reply error | {e_ar}")
                                await update.message.reply_text("Error while updating.")
                            return

                    cursor.execute("""
                        SELECT msg.id as message_id, msg.user_id, u.telegram_id as user_chat_id
                        FROM messages msg
                        JOIN users u ON msg.user_id = u.id
                        WHERE msg.manager_id = %s AND msg.active = 1 AND u.support_status = 2
                        ORDER BY msg.timestamp DESC
                        LIMIT 1
                    """, (manager_id_internal,))
                    active_chat_session = cursor.fetchone()

                    if not active_chat_session:
                        await update.message.reply_text("It looks like you have no active chat. Use the 'Control panel'.")
                        return

                    user_telegram_id_recipient = active_chat_session["user_chat_id"]
                    message_record_id = active_chat_session["message_id"]
                    
                    # Send a copy of the message (supports photo, video, albums, text)
                    try:
                        await context.bot.copy_message(
                            chat_id=user_telegram_id_recipient,
                            from_chat_id=telegram_id,
                            message_id=update.message.message_id
                        )
                    except Exception as e_send:
                        await update.message.reply_text(f"Error while sending: {e_send}")
                        return

                    # Logging into the DB via CONCAT (thread-safe for albums)
                    log_line = f"\nManager ({manager_name_display}): {log_text}"
                    cursor.execute("""
                        UPDATE messages 
                        SET message_text = CONCAT(IFNULL(message_text, ''), %s) 
                        WHERE id = %s
                    """, (log_line, message_record_id))
                    conn.commit()
                    return

                # --- LOGIC FOR THE USER ---
                cursor.execute("SELECT id, support_status, tg_username, initial_message FROM users WHERE telegram_id = %s", (telegram_id,))
                user_row = cursor.fetchone()

                if user_row:
                    user_id_internal = user_row["id"]
                    user_support_status = user_row["support_status"]
                    user_name_display = user_row["tg_username"] or user.first_name

                    # Check: are we waiting for a comment on the rating
                    feedback_info = context.user_data.get('awaiting_feedback')
                    if feedback_info and user_support_status == 3:
                        fb_message_id = feedback_info['message_id']
                        fb_user_id = feedback_info['user_id']
                        comment_text = text_content if text_content else log_text
                        try:
                            cursor.execute(
                                "UPDATE ratings SET comment = %s WHERE message_id = %s AND user_id = %s",
                                (comment_text, fb_message_id, fb_user_id)
                            )
                            conn.commit()
                        except Exception as e_fb:
                            logger.error(f"Feedback comment save error | {e_fb}")
                        context.user_data.pop('awaiting_feedback', None)
                        await update.message.reply_text(
                            "Thank you for your feedback - it's very important to us! If you have any questions, please reach out."
                        )
                        logger.info(f"Feedback comment saved | message_id={fb_message_id} | user_id={fb_user_id}")
                        return

                    # Status 3: first message - check for an auto-reply
                    if user_support_status == 3:
                        new_part = text_content if text_content else log_text

                        # Check for an auto-reply by keywords
                        ar_rule_id, auto_reply_text = check_auto_reply(new_part)
                        if auto_reply_text:
                            ar_buttons = InlineKeyboardMarkup([
                                [
                                    InlineKeyboardButton("Yes, thanks 👍", callback_data=f"ar_like_{ar_rule_id}_{user_id_internal}"),
                                    InlineKeyboardButton("No, it didn't help 👎", callback_data=f"ar_dislike_{ar_rule_id}_{user_id_internal}")
                                ],
                                [InlineKeyboardButton(
                                    "💬 Contact a support agent",
                                    callback_data=f"ar_connect_operator_{user_id_internal}"
                                )]
                            ])
                            await update.message.reply_text(
                                f"{auto_reply_text}\n\n"
                                "Did this solve your question?\n"
                                "If you'd like to chat with a support agent, tap the button below.",
                                reply_markup=ar_buttons
                            )
                            # Accumulate all messages in case the client presses "Contact"
                            cursor.execute(
                                """UPDATE users SET initial_message =
                                   CASE WHEN initial_message IS NULL OR initial_message = ''
                                        THEN %s
                                        ELSE CONCAT(initial_message, '\n', %s)
                                   END
                                   WHERE id = %s""",
                                (new_part, new_part, user_id_internal)
                            )
                            conn.commit()
                            return

                        cursor.execute(
                            "UPDATE users SET initial_message = %s, support_status = 1 WHERE id = %s",
                            (new_part, user_id_internal)
                        )
                        conn.commit()
                        await update.message.reply_text(
                            "Thank you! A support agent will reply shortly. "
                            "You can keep writing - no message will be lost.",
                            reply_markup=ReplyKeyboardRemove()
                        )
                        await notify_managers_about_new_user(context, user_id_internal)
                        return

                    # Status 1: accumulate additional messages while waiting (without replying, to avoid spamming)
                    if user_support_status == 1:
                        new_part = text_content if text_content else log_text
                        to_append = "\n" + new_part
                        cursor.execute(
                            "UPDATE users SET initial_message = CONCAT(IFNULL(initial_message, ''), %s) WHERE id = %s",
                            (to_append, user_id_internal)
                        )
                        conn.commit()
                        return

                    if user_support_status == 0:
                        # Move to status 3 and handle as the first message
                        new_part = text_content if text_content else log_text
                        cursor.execute(
                            "UPDATE users SET initial_message = %s, support_status = 1 WHERE id = %s",
                            (new_part, user_id_internal)
                        )
                        conn.commit()
                        await update.message.reply_text(
                            "Thank you! A support agent will reply shortly. "
                            "You can keep writing - no message will be lost.",
                            reply_markup=ReplyKeyboardRemove()
                        )
                        await notify_managers_about_new_user(context, user_id_internal)
                        return

                    if user_support_status != 2:
                        return
                    
                    cursor.execute("""
                        SELECT msg.id as message_id, m.telegram_id as manager_chat_id
                        FROM messages msg
                        JOIN managers m ON msg.manager_id = m.id
                        WHERE msg.user_id = %s AND msg.active = 1
                        ORDER BY msg.timestamp DESC
                        LIMIT 1
                    """, (user_id_internal,))
                    active_chat_session = cursor.fetchone()

                    if not active_chat_session:
                        await update.message.reply_text("Active chat error. Try /start.")
                        return

                    manager_telegram_id_recipient = active_chat_session["manager_chat_id"]
                    message_record_id = active_chat_session["message_id"]

                    # Send a copy of the message to the manager
                    try:
                        await context.bot.copy_message(
                            chat_id=manager_telegram_id_recipient,
                            from_chat_id=telegram_id,
                            message_id=update.message.message_id
                        )
                    except Exception as e_send:
                        await update.message.reply_text("Could not send the message.")
                        return

                    # Logging into the DB via CONCAT
                    log_line = f"\nClient ({user_name_display}): {log_text}"
                    cursor.execute("""
                        UPDATE messages 
                        SET message_text = CONCAT(IFNULL(message_text, ''), %s) 
                        WHERE id = %s
                    """, (log_line, message_record_id))
                    conn.commit()
                    return
                
                await update.message.reply_text("You are not authorized. Press /start.")
    
    except pymysql.Error as db_err:
        logger.error(f"DB error in chat_handler | user_id={telegram_id} | {db_err}")
    except Exception as e:
        logger.error(f"Chat handler error | user_id={telegram_id} | {e}")
    finally:
        if conn and conn.open:
            conn.close()


async def submit_initial_request_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    telegram_id = update.message.from_user.id
    try:
        conn = pymysql.connect(**DB_CONFIG)
        with conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    "SELECT id, support_status, initial_message FROM users WHERE telegram_id = %s",
                    (telegram_id,)
                )
                user_row = cursor.fetchone()
                if not user_row or user_row["support_status"] != 3:
                    return
                if not user_row["initial_message"]:
                    await update.message.reply_text(
                        "You haven't written any messages yet. Please describe your question."
                    )
                    return
                user_id_internal = user_row["id"]
                cursor.execute(
                    "UPDATE users SET support_status = 1 WHERE id = %s",
                    (user_id_internal,)
                )
            conn.commit()
        await update.message.reply_text(
            "Your request has been passed to an operator. Please wait.",
            reply_markup=ReplyKeyboardRemove()
        )
        await notify_managers_about_new_user(context, user_id_internal)
    except Exception as e:
        logger.error(f"Submit initial request error | user_id={telegram_id} | {e}")


async def cancel_initial_request_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    telegram_id = update.message.from_user.id
    try:
        conn = pymysql.connect(**DB_CONFIG)
        with conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    "SELECT support_status FROM users WHERE telegram_id = %s",
                    (telegram_id,)
                )
                user_row = cursor.fetchone()
                if not user_row or user_row["support_status"] != 3:
                    return
                cursor.execute(
                    "UPDATE users SET support_status = 3, initial_message = NULL WHERE telegram_id = %s",
                    (telegram_id,)
                )
            conn.commit()
        await update.message.reply_text(
            "The request has been cancelled. If you need help, just send a new message.",
            reply_markup=ReplyKeyboardRemove()
        )
    except Exception as e:
        logger.error(f"Cancel initial request error | user_id={telegram_id} | {e}")


async def rate_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handles the operator rating (👍/👎) from the client."""
    query = update.callback_query
    await query.answer()

    try:
        parts = query.data.split("_")
        # rate_up_msgId_userId_managerId or rate_down_msgId_userId_managerId
        rating_value = 1 if parts[1] == "up" else 0
        message_id = int(parts[2])
        user_id = int(parts[3])
        manager_id = int(parts[4])

        conn = pymysql.connect(**DB_CONFIG)
        with conn:
            with conn.cursor() as cursor:
                # Check whether a rating already exists for this dialogue
                cursor.execute(
                    "SELECT id FROM ratings WHERE message_id = %s AND user_id = %s",
                    (message_id, user_id)
                )
                if cursor.fetchone():
                    await query.edit_message_text("You have already rated this conversation. Thank you!")
                    return

                cursor.execute(
                    "INSERT INTO ratings (message_id, user_id, manager_id, rating) VALUES (%s, %s, %s, %s)",
                    (message_id, user_id, manager_id, rating_value)
                )
            conn.commit()

        rating_emoji = "👍" if rating_value == 1 else "👎"
        comment_keyboard = InlineKeyboardMarkup([
            [
                InlineKeyboardButton("Add a comment", callback_data=f"feedback_comment_{message_id}_{user_id}"),
                InlineKeyboardButton("Skip", callback_data=f"feedback_skip_{message_id}_{user_id}")
            ]
        ])
        await query.edit_message_text(
            "Thank you for your rating!\nIf you'd like, leave a comment.",
            reply_markup=comment_keyboard
        )
        logger.info(f"Rating received | message_id={message_id} | user_id={user_id} | rating={rating_value}")

    except (IndexError, ValueError) as e:
        logger.error(f"Rate callback parse error | data={query.data} | {e}")
        await query.edit_message_text("Error while processing the rating.")
    except Exception as e:
        logger.error(f"Rate callback error | {e}")
        await query.edit_message_text("An error occurred. Thank you for your feedback!")


async def feedback_action_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handles actions after a rating: add a comment or skip."""
    query = update.callback_query
    await query.answer()

    try:
        parts = query.data.split("_")
        # feedback_comment_msgId_userId or feedback_skip_msgId_userId
        action = parts[1]
        message_id = int(parts[2])
        user_id = int(parts[3])

        if action == "skip":
            await query.edit_message_text(
                "Thank you! If you have any questions, please reach out - we're always here."
            )
            return

        if action == "comment":
            context.user_data['awaiting_feedback'] = {
                'message_id': message_id,
                'user_id': user_id
            }
            await query.edit_message_text(
                "Please write your comment - we read every review carefully."
            )

    except (IndexError, ValueError) as e:
        logger.error(f"Feedback action parse error | data={query.data} | {e}")
        await query.edit_message_text("Processing error.")
    except Exception as e:
        logger.error(f"Feedback action error | {e}")
        await query.edit_message_text("An error occurred.")


async def auto_reply_stats_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Shows like/dislike statistics for auto-replies to the supervisor."""
    supervisor_id = update.message.from_user.id
    if not is_supervisor(supervisor_id):
        return

    try:
        conn = pymysql.connect(**DB_CONFIG)
        with conn:
            with conn.cursor() as cursor:
                cursor.execute("""
                    SELECT
                        ar.id,
                        ar.keywords,
                        COUNT(f.id) as total,
                        SUM(CASE WHEN f.reaction = 'like' THEN 1 ELSE 0 END) as likes,
                        SUM(CASE WHEN f.reaction = 'dislike' THEN 1 ELSE 0 END) as dislikes
                    FROM auto_replies ar
                    LEFT JOIN auto_reply_feedback f ON ar.id = f.auto_reply_id
                    GROUP BY ar.id, ar.keywords
                    ORDER BY total DESC
                """)
                stats = cursor.fetchall()

                if not stats:
                    await update.message.reply_text("There are no auto-replies or ratings yet.")
                    return

                text_lines = ["<b>Auto-reply statistics</b>\n"]
                for row in stats:
                    keywords = row['keywords']
                    if len(keywords) > 40:
                        keywords = keywords[:40] + "…"
                    total = row['total']
                    likes = row['likes']
                    dislikes = row['dislikes']
                    if total > 0:
                        like_pct = round(likes / total * 100)
                        dislike_pct = round(dislikes / total * 100)
                        stat_line = f"👍 {likes} ({like_pct}%)  👎 {dislikes} ({dislike_pct}%)  - total: {total}"
                    else:
                        stat_line = "No ratings yet"

                    text_lines.append(
                        f"🔹 <b>#{row['id']}</b> [{keywords}]\n"
                        f"   {stat_line}\n"
                    )

                await update.message.reply_text("\n".join(text_lines), parse_mode="HTML")

    except Exception as e:
        logger.error(f"Auto reply stats error | {e}")
        await update.message.reply_text("An error occurred while loading the statistics.")


async def manager_ratings_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Shows a summary table of operator ratings to the supervisor."""
    supervisor_id = update.message.from_user.id
    if not is_supervisor(supervisor_id):
        return

    try:
        conn = pymysql.connect(**DB_CONFIG)
        with conn:
            with conn.cursor() as cursor:
                # Summary statistics for each manager
                cursor.execute("""
                    SELECT
                        m.tg_username,
                        m.phone_number,
                        COUNT(r.id) as total_ratings,
                        SUM(CASE WHEN r.rating = 1 THEN 1 ELSE 0 END) as positive,
                        SUM(CASE WHEN r.rating = 0 THEN 1 ELSE 0 END) as negative
                    FROM ratings r
                    JOIN managers m ON r.manager_id = m.id
                    GROUP BY r.manager_id, m.tg_username, m.phone_number
                    ORDER BY positive DESC, negative ASC
                """)
                stats = cursor.fetchall()

                if not stats:
                    await update.message.reply_text("There are no ratings yet.")
                    return

                text_lines = ["📊 <b>Operator ratings</b>\n"]
                for i, row in enumerate(stats, 1):
                    name = row['tg_username'] or row['phone_number'] or "N/A"
                    total = row['total_ratings']
                    pos = row['positive']
                    neg = row['negative']
                    pct = round(pos / total * 100) if total > 0 else 0
                    text_lines.append(
                        f"{i}. <b>{name}</b>\n"
                        f"   👍 {pos}  👎 {neg}  (total: {total}, positive: {pct}%)\n"
                    )

                # Latest ratings with comments
                cursor.execute("""
                    SELECT
                        r.rating,
                        r.comment,
                        r.timestamp,
                        m.tg_username as manager_name,
                        u.tg_username as user_name
                    FROM ratings r
                    JOIN managers m ON r.manager_id = m.id
                    JOIN users u ON r.user_id = u.id
                    WHERE r.comment IS NOT NULL AND r.comment != ''
                    ORDER BY r.timestamp DESC
                    LIMIT 10
                """)
                comments = cursor.fetchall()

                if comments:
                    text_lines.append("\n💬 <b>Latest comments:</b>\n")
                    for c in comments:
                        emoji = "👍" if c['rating'] == 1 else "👎"
                        mgr = c['manager_name'] or "N/A"
                        usr = c['user_name'] or "N/A"
                        ts = c['timestamp'].strftime('%d.%m %H:%M')
                        text_lines.append(
                            f"{emoji} <b>{mgr}</b> ← {usr} ({ts})\n"
                            f"   «{c['comment']}»\n"
                        )

                await update.message.reply_text(
                    "\n".join(text_lines),
                    parse_mode="HTML"
                )
                logger.info(f"Manager ratings shown | supervisor_id={supervisor_id}")

    except Exception as e:
        logger.error(f"Manager ratings handler error | supervisor_id={supervisor_id} | {e}")
        await update.message.reply_text("An error occurred while loading the ratings.")


async def client_history_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Shows the manager the archive of all dialogues of the current client."""
    manager_telegram_id = update.message.from_user.id

    if not is_manager(manager_telegram_id):
        return

    try:
        conn = pymysql.connect(**DB_CONFIG)
        with conn:
            with conn.cursor() as cursor:
                # Find the manager
                cursor.execute("SELECT id FROM managers WHERE telegram_id = %s", (manager_telegram_id,))
                manager_row = cursor.fetchone()
                if not manager_row:
                    await update.message.reply_text("Error: manager not found.")
                    return
                manager_id_internal = manager_row["id"]

                # Find this manager's active client
                cursor.execute("""
                    SELECT msg.user_id, u.tg_username, u.phone_number
                    FROM messages msg
                    JOIN users u ON msg.user_id = u.id
                    WHERE msg.manager_id = %s AND msg.active = 1 AND u.support_status = 2
                    ORDER BY msg.timestamp DESC LIMIT 1
                """, (manager_id_internal,))
                active_client = cursor.fetchone()

                if not active_client:
                    await update.message.reply_text("You have no active dialogue with a client.")
                    return

                client_user_id = active_client["user_id"]
                client_display = active_client["tg_username"] or active_client["phone_number"] or "Unknown"

                # All completed dialogues of this client
                cursor.execute("""
                    SELECT
                        msg.id,
                        msg.message_text,
                        msg.timestamp,
                        m.tg_username as manager_username,
                        m.phone_number as manager_phone,
                        r.rating,
                        r.comment as rating_comment
                    FROM messages msg
                    LEFT JOIN managers m ON msg.manager_id = m.id
                    LEFT JOIN ratings r ON r.message_id = msg.id AND r.user_id = msg.user_id
                    WHERE msg.user_id = %s AND msg.active = 0
                    ORDER BY msg.timestamp DESC
                """, (client_user_id,))
                dialogues = cursor.fetchall()

        if not dialogues:
            await update.message.reply_text(f"Client {client_display} has no previous dialogues.")
            return

        # Generate an HTML file with all dialogues
        html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Client history: {client_display}</title>
    <style>
        body {{ font-family: Arial, sans-serif; line-height: 1.6; margin: 20px; background: #f9f9f9; }}
        h1 {{ color: #333; }}
        .dialogue {{ border: 1px solid #ccc; border-radius: 8px; padding: 15px; margin-bottom: 20px; background: #fff; }}
        .dialogue-header {{ border-bottom: 1px solid #eee; padding-bottom: 10px; margin-bottom: 10px; color: #555; }}
        .message {{ padding: 6px 10px; margin-bottom: 4px; border-radius: 5px; }}
        .user {{ background-color: #e1ffc7; }}
        .manager {{ background-color: #c7e1ff; }}
        .system {{ background-color: #f0f0f0; font-style: italic; color: #666; text-align: center; }}
        .rating {{ margin-top: 10px; padding: 8px; background: #fff8e1; border-radius: 5px; font-size: 0.95em; }}
        .summary {{ color: #555; margin-bottom: 20px; }}
    </style>
</head>
<body>
    <h1>Client history: {client_display}</h1>
    <p class="summary">Total dialogues: {len(dialogues)}</p>
"""

        for d in dialogues:
            mgr_display = d['manager_username'] or d['manager_phone'] or "N/A"
            ts = d['timestamp'].strftime('%Y-%m-%d %H:%M')
            html_content += f"""
    <div class="dialogue">
        <div class="dialogue-header">
            <strong>Dialogue #{d['id']}</strong> | {ts} | Operator: {mgr_display}
        </div>
"""
            text = d['message_text'] or "[Dialogue is empty]"
            for line in text.strip().split('\n'):
                line_html = line.replace('<', '&lt;').replace('>', '&gt;')
                if line.startswith("Client"):
                    html_content += f'        <div class="message user">{line_html}</div>\n'
                elif line.startswith("Manager"):
                    html_content += f'        <div class="message manager">{line_html}</div>\n'
                elif line.startswith("[System:"):
                    html_content += f'        <div class="message system">{line_html}</div>\n'
                else:
                    html_content += f'        <div class="message user">{line_html}</div>\n'

            if d['rating'] is not None:
                r_emoji = "👍" if d['rating'] == 1 else "👎"
                comment_part = f' — «{d["rating_comment"]}»' if d.get("rating_comment") else ""
                html_content += f'        <div class="rating">Rating: {r_emoji}{comment_part}</div>\n'

            html_content += "    </div>\n"

        html_content += "</body>\n</html>"

        temp_f = None
        try:
            with tempfile.NamedTemporaryFile('w', delete=False, suffix='.html', encoding='utf-8') as temp_f:
                temp_f.write(html_content)
                temp_file_path = temp_f.name

            await context.bot.send_document(
                chat_id=manager_telegram_id,
                document=open(temp_file_path, 'rb'),
                filename=f"client_history_{client_display}.html"
            )
            await update.message.reply_text(
                f"The dialogue history of client {client_display} has been sent ({len(dialogues)} dialogues)."
            )
        finally:
            if temp_f:
                os.remove(temp_file_path)

        logger.info(f"Client history shown | manager_id={manager_telegram_id} | client_id={client_user_id} | dialogues={len(dialogues)}")

    except Exception as e:
        logger.error(f"Client history handler error | manager_id={manager_telegram_id} | {e}")
        await update.message.reply_text("An error occurred while loading the client history.")


def main():
    init_db()
    application = ApplicationBuilder().token(BOT_TOKEN).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(MessageHandler(filters.CONTACT, contact_handler))
    application.add_handler(MessageHandler(filters.TEXT & filters.Regex("^Assign a manager$"), assign_manager_prompt_handler))
    application.add_handler(MessageHandler(filters.TEXT & filters.Regex("^Dialogue archive$"), archive_dialogues_handler))
    application.add_handler(MessageHandler(filters.TEXT & filters.Regex("^Operator ratings$"), manager_ratings_handler))
    application.add_handler(MessageHandler(filters.TEXT & filters.Regex("^Auto-reply statistics$"), auto_reply_stats_handler))
    application.add_handler(MessageHandler(filters.TEXT & filters.Regex("^Client history$"), client_history_handler))
    application.add_handler(MessageHandler(filters.TEXT & filters.Regex("^Control panel$"), control_panel_handler))
    application.add_handler(MessageHandler(filters.TEXT & filters.Regex("^End the conversation$"), end_conversation_prompt))
    application.add_handler(MessageHandler(filters.TEXT & filters.Regex("^Transfer the client$"), initiate_transfer_handler))
    application.add_handler(CallbackQueryHandler(assign_manager_callback_handler, pattern=r"^(promote_|noop_manager_).+$"))
    application.add_handler(CallbackQueryHandler(view_archive_callback_handler, pattern=r"^view_archive_\d+$"))
    application.add_handler(CallbackQueryHandler(archive_menu_callback, pattern=r"^archive_(all|search_prompt)$"))
    application.add_handler(CallbackQueryHandler(assign_menu_callback, pattern=r"^assign_(all|search_prompt)$"))
    application.add_handler(CallbackQueryHandler(open_control_panel_callback, pattern=r"^open_control_panel$"))
    application.add_handler(CallbackQueryHandler(respond_callback, pattern=r"^respond_\d+$"))
    application.add_handler(CallbackQueryHandler(confirm_end_conversation_callback, pattern=r"^confirm_end_(yes|cancel)_\d+$"))
    application.add_handler(CallbackQueryHandler(process_transfer_callback_handler, pattern=r"^dotransfer_(\d+)_(\d+)$"))
    application.add_handler(CallbackQueryHandler(rate_callback, pattern=r"^rate_(up|down)_\d+_\d+_\d+$"))
    application.add_handler(CallbackQueryHandler(feedback_action_callback, pattern=r"^feedback_(comment|skip)_\d+_\d+$"))
    application.add_handler(MessageHandler(filters.TEXT & filters.Regex("^Auto-replies$"), auto_replies_menu_handler))
    application.add_handler(CallbackQueryHandler(ar_callback_handler, pattern=r"^ar_(list|add_start|view_|edit_kw_|edit_text_|delete_confirm_|delete_yes_|back_menu)"))
    application.add_handler(CallbackQueryHandler(ar_feedback_callback, pattern=r"^ar_(like|dislike)_\d+_\d+$"))
    application.add_handler(CallbackQueryHandler(ar_connect_operator_callback, pattern=r"^ar_connect_operator_\d+$"))
    chat_filters = (filters.TEXT | filters.PHOTO | filters.VIDEO | filters.Document.ALL) & (~filters.COMMAND)
    application.add_handler(MessageHandler(chat_filters, chat_handler))
    logger.info("Bot starting...")
    application.run_polling()
    logger.info("Bot stopped")
if __name__ == "__main__":
    main()
