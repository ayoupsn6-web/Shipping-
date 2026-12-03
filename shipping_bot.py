"""
SHIPPERING bot - ثنائي اليوم
التشغيل:
    pip install "python-telegram-bot>=21" tzdata
    export BOT_TOKEN="توكنك من BotFather"
    python shipping_bot.py
ملاحظات:
  - من BotFather: /setprivacy -> Disable  (عشان البوت يشوف كل الرسائل)
  - للتثبيت التلقائي لازم البوت يكون أدمن بصلاحية تثبيت الرسائل
"""
import html
import logging
import os
import random
import sqlite3
import threading
from collections import Counter
from http.server import BaseHTTPRequestHandler, HTTPServer
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from telegram import (
    BotCommand,
    BotCommandScopeAllChatAdministrators,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Update,
)
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

TOKEN = os.environ["BOT_TOKEN"]
TZ = ZoneInfo(os.getenv("TZ_NAME", "Asia/Riyadh"))  # غيّرها لمنطقتك إذا تبي
RESET_HOUR = 3  # الساعة 3 الفجر يتجدد الثنائي
DEFAULT_MIN_USERS = 3

logging.basicConfig(level=logging.INFO)

# ---------------------------------------------------------------- DB
db = sqlite3.connect("shipping.db", check_same_thread=False)
db.executescript(
    """
CREATE TABLE IF NOT EXISTS chats(
    chat_id INTEGER PRIMARY KEY,
    lang TEXT DEFAULT 'ar',
    autopin INTEGER DEFAULT 0,
    min_users INTEGER DEFAULT 3
);
CREATE TABLE IF NOT EXISTS users(
    chat_id INTEGER, user_id INTEGER, name TEXT,
    PRIMARY KEY(chat_id, user_id)
);
CREATE TABLE IF NOT EXISTS couples(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER, day TEXT,
    u1 INTEGER, n1 TEXT, u2 INTEGER, n2 TEXT
);
"""
)
db.commit()


def chat_settings(chat_id):
    db.execute("INSERT OR IGNORE INTO chats(chat_id, min_users) VALUES(?,?)", (chat_id, DEFAULT_MIN_USERS))
    db.commit()
    return db.execute(
        "SELECT lang, autopin, min_users FROM chats WHERE chat_id=?", (chat_id,)
    ).fetchone()


# ---------------------------------------------------------------- Texts
T = {
    "ar": {
        "help": (
            "💕 SHIPPERING هو بوت لإختيار ثنائي اليوم في المحادثات. "
            "أي شخص يقوم بكتابة رسالة في المحادثة سيضاف إلى قائمة المرشحين لثنائي اليوم. "
            "أضف هذا البوت لمحادثتك و إنتظر حتى يجمع عدداً كافيا من المرشحين قبل إرسال الأمر.\n\n"
            "/help — هذه الرسالة\n"
            "/shipping — إختر ثنائي اليوم\n"
            "/last — آخر الثنائيات المختارة\n"
            "/lang — إختر لغة البوت (لمدراء المحادثات فقط)\n"
            "/top — أكثر العشاق\n"
            "/mystats — إحصائياتك\n"
            "/autopin — تثبيت تلقائي (بدون إشعار) عند اختيار الثنائي (البوت لازم يكون أدمن)\n"
            "/setminusers — تحديد أقل عدد مرشحين لاختيار ثنائي"
        ),
        "need": "ما فيه مرشحين كفاية. نحتاج {n} على الأقل، والموجودين الحين {c}. خلّ الناس يسولفون شوي 😄",
        "admin_only": "هذا الأمر لمدراء المحادثة فقط.",
        "lang_pick": "إختر لغة البوت:",
        "lang_set": "تم تغيير اللغة ✅",
        "pin_on": "تم تفعيل التثبيت التلقائي ✅",
        "pin_off": "تم إيقاف التثبيت التلقائي ❌",
        "setmin_usage": "الاستخدام: /setminusers 5 (من 2 إلى 50)",
        "setmin_ok": "تم تحديد أقل عدد مرشحين: {n} ✅",
        "last_none": "ما تم اختيار أي ثنائي بعد.",
        "last_title": "💞 آخر الثنائيات:",
        "top_none": "ما فيه بيانات بعد.",
        "top_title": "🏆 أكثر العشاق:",
        "times": "مرة",
        "my_none": "ما تم اختيارك في أي ثنائي بعد.",
        "my_title": "📊 إحصائياتك:",
        "my_count": "عدد مرات اختيارك",
        "my_partner": "أكثر شريك",
        "groups_only": "هذا الأمر يعمل في المجموعات فقط.",
    },
    "en": {
        "help": (
            "💕 SHIPPERING picks the couple of the day in group chats. "
            "Anyone who writes a message is added to the candidates list. "
            "Add the bot to your chat and wait until enough candidates are collected before using the command.\n\n"
            "/help — this message\n"
            "/shipping — choose the couple of the day\n"
            "/last — last chosen couples\n"
            "/lang — choose bot language (chat admins only)\n"
            "/top — top lovers\n"
            "/mystats — your stats\n"
            "/autopin — autopin (silently) when a pair was chosen (bot must be admin)\n"
            "/setminusers — set minimum users to choose a pair"
        ),
        "need": "Not enough candidates. Need at least {n}, currently {c}.",
        "admin_only": "This command is for chat admins only.",
        "lang_pick": "Choose the bot language:",
        "lang_set": "Language changed ✅",
        "pin_on": "Autopin enabled ✅",
        "pin_off": "Autopin disabled ❌",
        "setmin_usage": "Usage: /setminusers 5 (from 2 to 50)",
        "setmin_ok": "Minimum users set to {n} ✅",
        "last_none": "No couples chosen yet.",
        "last_title": "💞 Last couples:",
        "top_none": "No data yet.",
        "top_title": "🏆 Top lovers:",
        "times": "times",
        "my_none": "You haven't been chosen yet.",
        "my_title": "📊 Your stats:",
        "my_count": "Times chosen",
        "my_partner": "Top partner",
        "groups_only": "This command works in groups only.",
    },
}


def tr(chat_id, key, **kw):
    lang = chat_settings(chat_id)[0]
    return T.get(lang, T["ar"])[key].format(**kw)


# ---------------------------------------------------------------- Helpers
def day_key():
    return (datetime.now(TZ) - timedelta(hours=RESET_HOUR)).strftime("%Y-%m-%d")


def seconds_to_reset():
    now = datetime.now(TZ)
    nxt = now.replace(hour=RESET_HOUR, minute=0, second=0, microsecond=0)
    if now >= nxt:
        nxt += timedelta(days=1)
    return int((nxt - now).total_seconds())


def mention(uid, name):
    return f'<a href="tg://user?id={uid}">{html.escape(name)}</a>'


def couple_text(u1, n1, u2, n2):
    s = seconds_to_reset()
    h, m, sec = s // 3600, (s % 3600) // 60, s % 60
    return (
        "Couple of the day has been chosen:\n"
        f"{mention(u1, n1)} + {mention(u2, n2)} = ❤️\n"
        f"[{u1}, {u2}]\n\n"
        f"New couple of the day may be chosen in {h} hours {m} minutes {sec} seconds"
    )


async def is_admin(update: Update, user_id: int) -> bool:
    try:
        m = await update.effective_chat.get_member(user_id)
        return m.status in ("administrator", "creator")
    except Exception:
        return False


def group_only(func):
    async def wrapper(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type == "private":
            await update.message.reply_text(T["ar"]["groups_only"])
            return
        await func(update, ctx)

    return wrapper


# ---------------------------------------------------------------- Tracking
async def track(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    msg, user = update.effective_message, update.effective_user
    if not msg or not user or user.is_bot or msg.sender_chat or msg.via_bot:
        return
    chat_id = update.effective_chat.id
    db.execute(
        "INSERT INTO users(chat_id, user_id, name) VALUES(?,?,?) "
        "ON CONFLICT(chat_id, user_id) DO UPDATE SET name=excluded.name",
        (chat_id, user.id, user.full_name),
    )
    db.commit()


# ---------------------------------------------------------------- Commands
async def help_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    await update.message.reply_text(tr(chat_id, "help"))


@group_only
async def shipping(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    cid = chat.id
    lang, autopin, min_users = chat_settings(cid)

    row = db.execute(
        "SELECT u1, n1, u2, n2 FROM couples WHERE chat_id=? AND day=?", (cid, day_key())
    ).fetchone()
    if row:  # فيه ثنائي اليوم أصلاً
        await update.message.reply_text(couple_text(*row), parse_mode=ParseMode.HTML)
        return

    users = db.execute("SELECT user_id, name FROM users WHERE chat_id=?", (cid,)).fetchall()
    if len(users) < min_users:
        await update.message.reply_text(tr(cid, "need", n=min_users, c=len(users)))
        return

    random.shuffle(users)
    picked = []
    for uid, name in users:  # نتأكد إن الشخص باقي في القروب وما هو بوت
        try:
            m = await chat.get_member(uid)
            if m.status in ("left", "kicked") or m.user.is_bot:
                db.execute("DELETE FROM users WHERE chat_id=? AND user_id=?", (cid, uid))
                continue
            picked.append((uid, m.user.full_name))
        except Exception:
            continue
        if len(picked) == 2:
            break
    db.commit()

    if len(picked) < 2:
        await update.message.reply_text(tr(cid, "need", n=max(min_users, 2), c=len(picked)))
        return

    (u1, n1), (u2, n2) = picked
    db.execute(
        "INSERT INTO couples(chat_id, day, u1, n1, u2, n2) VALUES(?,?,?,?,?,?)",
        (cid, day_key(), u1, n1, u2, n2),
    )
    db.commit()

    sent = await update.message.reply_text(couple_text(u1, n1, u2, n2), parse_mode=ParseMode.HTML)
    if autopin:
        try:
            await ctx.bot.pin_chat_message(cid, sent.message_id, disable_notification=True)
        except Exception as e:
            logging.warning("pin failed: %s", e)


@group_only
async def last(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    cid = update.effective_chat.id
    rows = db.execute(
        "SELECT day, u1, n1, u2, n2 FROM couples WHERE chat_id=? ORDER BY id DESC LIMIT 10", (cid,)
    ).fetchall()
    if not rows:
        await update.message.reply_text(tr(cid, "last_none"))
        return
    lines = [tr(cid, "last_title")]
    for day, u1, n1, u2, n2 in rows:
        lines.append(f"{day} — {mention(u1, n1)} + {mention(u2, n2)} ❤️")
    await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)


@group_only
async def top(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    cid = update.effective_chat.id
    rows = db.execute(
        """SELECT uid, MAX(n), COUNT(*) c FROM (
               SELECT u1 uid, n1 n FROM couples WHERE chat_id=?
               UNION ALL
               SELECT u2 uid, n2 n FROM couples WHERE chat_id=?
           ) GROUP BY uid ORDER BY c DESC LIMIT 10""",
        (cid, cid),
    ).fetchall()
    if not rows:
        await update.message.reply_text(tr(cid, "top_none"))
        return
    t = tr(cid, "times")
    lines = [tr(cid, "top_title")]
    for i, (uid, name, c) in enumerate(rows, 1):
        lines.append(f"{i}. {mention(uid, name)} — {c} {t}")
    await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)


@group_only
async def mystats(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    cid, me = update.effective_chat.id, update.effective_user.id
    rows = db.execute(
        "SELECT u1, n1, u2, n2 FROM couples WHERE chat_id=? AND (u1=? OR u2=?)", (cid, me, me)
    ).fetchall()
    if not rows:
        await update.message.reply_text(tr(cid, "my_none"))
        return
    partners, names = Counter(), {}
    for u1, n1, u2, n2 in rows:
        pid, pn = (u2, n2) if u1 == me else (u1, n1)
        partners[pid] += 1
        names[pid] = pn
    pid, k = partners.most_common(1)[0]
    t = tr(cid, "times")
    text = (
        f"{tr(cid, 'my_title')}\n"
        f"{tr(cid, 'my_count')}: {len(rows)}\n"
        f"{tr(cid, 'my_partner')}: {mention(pid, names[pid])} ({k} {t})"
    )
    await update.message.reply_text(text, parse_mode=ParseMode.HTML)


@group_only
async def lang(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    cid = update.effective_chat.id
    if not await is_admin(update, update.effective_user.id):
        await update.message.reply_text(tr(cid, "admin_only"))
        return
    kb = InlineKeyboardMarkup(
        [[InlineKeyboardButton("العربية 🇸🇦", callback_data="lang:ar"),
          InlineKeyboardButton("English 🇬🇧", callback_data="lang:en")]]
    )
    await update.message.reply_text(tr(cid, "lang_pick"), reply_markup=kb)


async def lang_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    cid = q.message.chat.id
    try:
        m = await q.message.chat.get_member(q.from_user.id)
        ok = m.status in ("administrator", "creator")
    except Exception:
        ok = False
    if not ok:
        await q.answer(T[chat_settings(cid)[0]]["admin_only"], show_alert=True)
        return
    new = q.data.split(":")[1]
    db.execute("UPDATE chats SET lang=? WHERE chat_id=?", (new, cid))
    db.commit()
    await q.answer()
    await q.edit_message_text(T[new]["lang_set"])


@group_only
async def autopin(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    cid = update.effective_chat.id
    if not await is_admin(update, update.effective_user.id):
        await update.message.reply_text(tr(cid, "admin_only"))
        return
    cur = chat_settings(cid)[1]
    db.execute("UPDATE chats SET autopin=? WHERE chat_id=?", (0 if cur else 1, cid))
    db.commit()
    await update.message.reply_text(tr(cid, "pin_off" if cur else "pin_on"))


@group_only
async def setminusers(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    cid = update.effective_chat.id
    if not await is_admin(update, update.effective_user.id):
        await update.message.reply_text(tr(cid, "admin_only"))
        return
    try:
        n = int(ctx.args[0])
        assert 2 <= n <= 50
    except Exception:
        await update.message.reply_text(tr(cid, "setmin_usage"))
        return
    chat_settings(cid)
    db.execute("UPDATE chats SET min_users=? WHERE chat_id=?", (n, cid))
    db.commit()
    await update.message.reply_text(tr(cid, "setmin_ok", n=n))


# ---------------------------------------------------------------- Main
async def post_init(app: Application):
    await app.bot.set_my_commands([
        BotCommand("help", "Bot introduction and commands list"),
        BotCommand("shipping", "Choose a couple of the day"),
        BotCommand("last", "Last chosen couples"),
        BotCommand("top", "Top lovers"),
        BotCommand("mystats", "Your stats"),
    ])
    await app.bot.set_my_commands(
        [
            BotCommand("help", "Bot introduction and commands list"),
            BotCommand("shipping", "Choose a couple of the day"),
            BotCommand("last", "Last chosen couples"),
            BotCommand("top", "Top lovers"),
            BotCommand("mystats", "Your stats"),
            BotCommand("lang", "Choose bot language"),
            BotCommand("autopin", "Toggle autopin"),
            BotCommand("setminusers", "Set minimum users to choose a pair"),
        ],
        scope=BotCommandScopeAllChatAdministrators(),
    )


class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"OK")

    do_HEAD = do_GET

    def log_message(self, *args):
        pass


def start_health_server():
    port = int(os.getenv("PORT", "10000"))
    server = HTTPServer(("0.0.0.0", port), Health)
    threading.Thread(target=server.serve_forever, daemon=True).start()


def main():
    start_health_server()
    app = Application.builder().token(TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler(["help", "start"], help_cmd))
    app.add_handler(CommandHandler("shipping", shipping))
    app.add_handler(CommandHandler("last", last))
    app.add_handler(CommandHandler("top", top))
    app.add_handler(CommandHandler("mystats", mystats))
    app.add_handler(CommandHandler("lang", lang))
    app.add_handler(CommandHandler("autopin", autopin))
    app.add_handler(CommandHandler("setminusers", setminusers))
    app.add_handler(CallbackQueryHandler(lang_cb, pattern=r"^lang:"))
    app.add_handler(MessageHandler(filters.ChatType.GROUPS, track), group=1)
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
