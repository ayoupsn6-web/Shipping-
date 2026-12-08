import html
import json
import logging
import os
import random
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatMemberStatus, ParseMode
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("shippering")

TOKEN = os.environ["BOT_TOKEN"]
TZ = ZoneInfo(os.environ.get("TZ_NAME", "Asia/Riyadh"))
DATA_FILE = Path(os.environ.get("DATA_FILE", "data.json"))
DEFAULT_MIN = 5

TEXTS = {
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
        "group_only": "هذا الأمر يعمل داخل المجموعات فقط.",
        "admin_only": "هذا الأمر لمدراء المحادثة فقط.",
        "need": "المرشحين غير كافيين. الحالي: {n}، المطلوب: {m}. استمروا بالكتابة في المحادثة 💬",
        "already": "💕 ثنائي اليوم تم اختياره:\n{a} ❤️ {b}",
        "picked": "💘 ثنائي اليوم هو:\n{a} ❤️ {b}\nمبروك! 🎉",
        "last_empty": "ما فيه ثنائيات مختارة للحين.",
        "last_title": "🕘 آخر الثنائيات:",
        "top_empty": "ما فيه إحصائيات للحين.",
        "top_title": "🏆 أكثر العشاق:",
        "times": "مرة",
        "mystats": "📊 إحصائياتك:\nعدد مرات اختيارك: {n}\nآخر شريك: {p}",
        "none": "—",
        "lang_pick": "اختر لغة البوت:",
        "lang_set": "تم تغيير اللغة ✅",
        "autopin_on": "تم تفعيل التثبيت التلقائي ✅ (لازم البوت يكون أدمن بصلاحية التثبيت)",
        "autopin_off": "تم إيقاف التثبيت التلقائي.",
        "setmin_usage": "الاستخدام: /setminusers 5\nالحالي: {m} (من 2 إلى 200)",
        "setmin_ok": "تم تحديد أقل عدد مرشحين: {m} ✅",
    },
    "en": {
        "help": (
            "💕 SHIPPERING picks the couple of the day in group chats. "
            "Anyone who writes a message in the chat is added to the candidates list. "
            "Add this bot to your chat and wait until enough candidates are collected before using the command.\n\n"
            "/help — this message\n"
            "/shipping — pick the couple of the day\n"
            "/last — last picked couples\n"
            "/lang — choose bot language (admins only)\n"
            "/top — top lovers\n"
            "/mystats — your stats\n"
            "/autopin — auto pin (silently) the couple (bot must be admin)\n"
            "/setminusers — set minimum candidates needed"
        ),
        "group_only": "This command works in groups only.",
        "admin_only": "This command is for chat admins only.",
        "need": "Not enough candidates. Current: {n}, required: {m}. Keep chatting 💬",
        "already": "💕 Today's couple is already picked:\n{a} ❤️ {b}",
        "picked": "💘 Couple of the day:\n{a} ❤️ {b}\nCongrats! 🎉",
        "last_empty": "No couples picked yet.",
        "last_title": "🕘 Last couples:",
        "top_empty": "No stats yet.",
        "top_title": "🏆 Top lovers:",
        "times": "times",
        "mystats": "📊 Your stats:\nTimes picked: {n}\nLast partner: {p}",
        "none": "—",
        "lang_pick": "Choose the bot language:",
        "lang_set": "Language changed ✅",
        "autopin_on": "Auto pin enabled ✅ (bot must be admin with pin rights)",
        "autopin_off": "Auto pin disabled.",
        "setmin_usage": "Usage: /setminusers 5\nCurrent: {m} (2 to 200)",
        "setmin_ok": "Minimum candidates set to {m} ✅",
    },
}

DB: dict = {}


# ---------- storage ----------
def load_db():
    global DB
    if DATA_FILE.exists():
        try:
            DB = json.loads(DATA_FILE.read_text(encoding="utf-8"))
        except Exception:
            log.exception("failed to load data, starting empty")
            DB = {}


def save_db():
    tmp = DATA_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(DB, ensure_ascii=False), encoding="utf-8")
    tmp.replace(DATA_FILE)


def get_chat(chat_id: int) -> dict:
    return DB.setdefault(
        str(chat_id),
        {
            "lang": "ar",
            "min": DEFAULT_MIN,
            "autopin": False,
            "users": {},
            "today": None,
            "history": [],
            "stats": {},
        },
    )


# ---------- helpers ----------
def mention(uid, name) -> str:
    return f'<a href="tg://user?id={uid}">{html.escape(name)}</a>'


def display_name(user) -> str:
    return user.full_name or user.username or str(user.id)


async def is_admin(update: Update, context: ContextTypes.DEFAULT_TYPE, user_id: int) -> bool:
    try:
        m = await context.bot.get_chat_member(update.effective_chat.id, user_id)
        return m.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER)
    except Exception:
        return False


async def group_ctx(update: Update):
    """Return (chat_data, texts) or None if not in a group."""
    chat = update.effective_chat
    if chat.type == "private":
        await update.message.reply_text(TEXTS["ar"]["group_only"] + "\n" + TEXTS["en"]["group_only"])
        return None
    c = get_chat(chat.id)
    return c, TEXTS[c["lang"]]


# ---------- collecting candidates ----------
async def record(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not user or user.is_bot or not update.message:
        return
    c = get_chat(update.effective_chat.id)
    uid, name = str(user.id), display_name(user)
    if c["users"].get(uid) != name:
        c["users"][uid] = name
        save_db()


# ---------- commands ----------
async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    lang = get_chat(chat.id)["lang"] if chat.type != "private" else "ar"
    await update.message.reply_text(TEXTS[lang]["help"])


async def shipping(update: Update, context: ContextTypes.DEFAULT_TYPE):
    ctx = await group_ctx(update)
    if not ctx:
        return
    c, t = ctx
    today = datetime.now(TZ).date().isoformat()
    td = c.get("today")
    if td and td["date"] == today:
        await update.message.reply_text(
            t["already"].format(a=mention(td["a"], td["an"]), b=mention(td["b"], td["bn"])),
            parse_mode=ParseMode.HTML,
        )
        return

    users = c["users"]
    if len(users) < c["min"] or len(users) < 2:
        await update.message.reply_text(t["need"].format(n=len(users), m=max(c["min"], 2)))
        return

    a, b = random.sample(list(users), 2)
    an, bn = users[a], users[b]
    c["today"] = {"date": today, "a": a, "an": an, "b": b, "bn": bn}
    c["history"].append({"date": today, "a": a, "an": an, "b": b, "bn": bn})
    c["history"] = c["history"][-50:]
    for uid, name, partner in ((a, an, bn), (b, bn, an)):
        s = c["stats"].setdefault(uid, {"name": name, "count": 0, "partner": None})
        s["name"], s["partner"] = name, partner
        s["count"] += 1
    save_db()

    msg = await update.message.reply_text(
        t["picked"].format(a=mention(a, an), b=mention(b, bn)),
        parse_mode=ParseMode.HTML,
    )
    if c["autopin"]:
        try:
            await context.bot.pin_chat_message(
                update.effective_chat.id, msg.message_id, disable_notification=True
            )
        except Exception as e:
            log.warning("pin failed: %s", e)


async def last(update: Update, context: ContextTypes.DEFAULT_TYPE):
    ctx = await group_ctx(update)
    if not ctx:
        return
    c, t = ctx
    if not c["history"]:
        await update.message.reply_text(t["last_empty"])
        return
    lines = [t["last_title"]]
    for h in reversed(c["history"][-10:]):
        lines.append(f"{h['date']}: {html.escape(h['an'])} ❤️ {html.escape(h['bn'])}")
    await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)


async def top(update: Update, context: ContextTypes.DEFAULT_TYPE):
    ctx = await group_ctx(update)
    if not ctx:
        return
    c, t = ctx
    if not c["stats"]:
        await update.message.reply_text(t["top_empty"])
        return
    ranked = sorted(c["stats"].values(), key=lambda s: s["count"], reverse=True)[:10]
    lines = [t["top_title"]]
    for i, s in enumerate(ranked, 1):
        lines.append(f"{i}. {html.escape(s['name'])} — {s['count']} {t['times']}")
    await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)


async def mystats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    ctx = await group_ctx(update)
    if not ctx:
        return
    c, t = ctx
    s = c["stats"].get(str(update.effective_user.id))
    n = s["count"] if s else 0
    p = html.escape(s["partner"]) if s and s["partner"] else t["none"]
    await update.message.reply_text(t["mystats"].format(n=n, p=p), parse_mode=ParseMode.HTML)


async def lang_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    ctx = await group_ctx(update)
    if not ctx:
        return
    c, t = ctx
    if not await is_admin(update, context, update.effective_user.id):
        await update.message.reply_text(t["admin_only"])
        return
    kb = InlineKeyboardMarkup(
        [[
            InlineKeyboardButton("العربية 🇸🇦", callback_data="lang:ar"),
            InlineKeyboardButton("English 🇬🇧", callback_data="lang:en"),
        ]]
    )
    await update.message.reply_text(t["lang_pick"], reply_markup=kb)


async def lang_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    c = get_chat(q.message.chat.id)
    try:
        m = await context.bot.get_chat_member(q.message.chat.id, q.from_user.id)
        ok = m.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER)
    except Exception:
        ok = False
    if not ok:
        await q.answer(TEXTS[c["lang"]]["admin_only"], show_alert=True)
        return
    c["lang"] = q.data.split(":")[1]
    save_db()
    await q.answer()
    await q.edit_message_text(TEXTS[c["lang"]]["lang_set"])


async def autopin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    ctx = await group_ctx(update)
    if not ctx:
        return
    c, t = ctx
    if not await is_admin(update, context, update.effective_user.id):
        await update.message.reply_text(t["admin_only"])
        return
    c["autopin"] = not c["autopin"]
    save_db()
    await update.message.reply_text(t["autopin_on"] if c["autopin"] else t["autopin_off"])


async def setminusers(update: Update, context: ContextTypes.DEFAULT_TYPE):
    ctx = await group_ctx(update)
    if not ctx:
        return
    c, t = ctx
    if not await is_admin(update, context, update.effective_user.id):
        await update.message.reply_text(t["admin_only"])
        return
    try:
        n = int(context.args[0])
        if not 2 <= n <= 200:
            raise ValueError
    except (IndexError, ValueError):
        await update.message.reply_text(t["setmin_usage"].format(m=c["min"]))
        return
    c["min"] = n
    save_db()
    await update.message.reply_text(t["setmin_ok"].format(m=n))


# ---------- tiny web server (keeps Render web service + UptimeRobot happy) ----------
class Ping(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"OK")

    do_HEAD = do_GET

    def log_message(self, *args):
        pass


def start_web():
    port = int(os.environ.get("PORT", "10000"))
    server = HTTPServer(("0.0.0.0", port), Ping)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    log.info("web server on port %s", port)


def main():
    load_db()
    start_web()
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler(["start", "help"], help_cmd))
    app.add_handler(CommandHandler("shipping", shipping))
    app.add_handler(CommandHandler("last", last))
    app.add_handler(CommandHandler("top", top))
    app.add_handler(CommandHandler("mystats", mystats))
    app.add_handler(CommandHandler("lang", lang_cmd))
    app.add_handler(CommandHandler("autopin", autopin))
    app.add_handler(CommandHandler("setminusers", setminusers))
    app.add_handler(CallbackQueryHandler(lang_cb, pattern=r"^lang:"))
    app.add_handler(
        MessageHandler(filters.ChatType.GROUPS & ~filters.COMMAND, record), group=1
    )
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
