import os
import json
import sqlite3
import pytz
import dateparser
import httpx
import logging
from datetime import datetime, timedelta
from dotenv import load_dotenv
from telegram.request import HTTPXRequest
from telegram import Update
from telegram.ext import ApplicationBuilder, MessageHandler, CommandHandler, filters, ContextTypes

# ===== LOGGING (Error တွေကို မှတ်ထားဖို့) =====
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO
)
logger = logging.getLogger(__name__)

load_dotenv()

# ===== CONFIG =====
TOKEN = os.getenv("TELEGRAM_TOKEN")
API_KEY = os.getenv("GITHUB_TOKEN")
API_URL = "https://models.inference.ai.azure.com/chat/completions"
MODEL = "gpt-4o-mini"
MYANMAR_TZ = pytz.timezone('Asia/Yangon')

# Token တွေ ထည့်ထားခြင်း ရှိမရှိ စစ်ဆေးရန်
if not TOKEN or not API_KEY:
    print("❌ Error: TELEGRAM_TOKEN သို့မဟုတ် GITHUB_TOKEN မတွေ့ပါ။ .env ဖိုင်ကို စစ်ဆေးပါ။")
    exit(1)

# ===== DATABASE =====
try:
    conn = sqlite3.connect("bot.db", check_same_thread=False)
    cursor = conn.cursor()
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS tasks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        time TEXT,
        task TEXT,
        is_daily INTEGER DEFAULT 0
    )
    """)
    conn.commit()
except sqlite3.Error as e:
    print(f"❌ Database Error: {e}")
    exit(1)

# ===== AI FUNCTION =====
async def get_tasks_from_ai(text):
    payload = {
        "messages": [
            {
                "role": "system",
                "content": """
Analyze user input. 
1. Extract task and time.
2. Determine if it's a daily task (is_daily: 1 or 0). 
3. Generate a friendly human-like reminder message in Myanmar language.

Return ONLY JSON array exactly like this:
[{"time":"9pm", "task":"sleep", "is_daily": 1, "friendly_msg": "ညဉ့်နက်နေပြီ အိပ်ချိန်ရောက်ပြီနော်။"}]
"""
            },
            {"role": "user", "content": text}
        ],
        "model": MODEL,
        "temperature": 0.7
    }
    headers = {"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"}
    
    try:
        # Timeout ၃၀ စက္ကန့် သတ်မှတ်ထားတယ် (အင်တာနက်နှေးရင် bot ရပ်မနေအောင်)
        async with httpx.AsyncClient(timeout=30.0) as client:
            res = await client.post(API_URL, headers=headers, json=payload)
            res.raise_for_status() # HTTP Error တွေဆိုရင် exception ထွက်အောင်လုပ်မယ်

        content = res.json().get("choices", [{}])[0].get("message", {}).get("content", "")
        content = content.replace("```json", "").replace("```", "").strip()
        
        # AI က ပို့တဲ့စာသားက တကယ့် JSON ဟုတ်မဟုတ် စစ်မယ်
        return json.loads(content)

    except httpx.TimeoutException:
        logger.error("AI API Timeout: AI ဘက်မှ အကြောင်းပြန်ရန် ကြာနေပါသည်။")
        return []
    except json.JSONDecodeError:
        logger.error("AI JSON Error: AI မှ Format အမှား ပြန်ပို့လိုက်ပါသည်။")
        return []
    except Exception as e:
        logger.error(f"AI API Unexpected Error: {e}")
        return []

# ===== REMINDER FUNCTION =====
async def remind(context: ContextTypes.DEFAULT_TYPE):
    job = context.job
    try:
        await context.bot.send_message(job.chat_id, f"🔔 {job.data}")
    except Exception as e:
        logger.error(f"Failed to send reminder: {e}")

# ===== COMMAND: LIST TASKS =====
async def list_tasks(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        cursor.execute("SELECT time, task, is_daily FROM tasks ORDER BY time ASC")
        rows = cursor.fetchall()
        
        if not rows:
            await update.message.reply_text("📋 မှတ်ထားတဲ့ Task မရှိသေးပါဘူး။")
            return

        msg = "📋 သင်ခိုင်းထားတဲ့ List တွေပါ -\n\n"
        for row in rows:
            t_time = datetime.fromisoformat(row[0]).strftime('%I:%M %p')
            is_daily = " (နေ့တိုင်း)" if row[2] == 1 else ""
            msg += f"✨ {t_time} - {row[1]}{is_daily}\n"
        
        await update.message.reply_text(msg)
    except sqlite3.Error as e:
        logger.error(f"DB Fetch Error: {e}")
        await update.message.reply_text("❌ ဒေတာ ယူရာတွင် အမှားအယွင်း ဖြစ်သွားပါသည်။")

# ===== MAIN HANDLER =====
async def handle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return

    text = update.message.text
    chat_id = update.effective_chat.id
    now_mm = datetime.now(MYANMAR_TZ)

    msg_status = await update.message.reply_text("⏳ မှတ်သားနေပါတယ်...")
    
    tasks = await get_tasks_from_ai(text)

    if not tasks:
        await msg_status.edit_text("❌ နားမလည်လိုက်ဘူးဗျ။ (သို့မဟုတ်) အင်တာနက် အနည်းငယ် နှေးနေလို့ ပြန်ပြောပြပေးမလား။")
        return

   # ... handle function အစပိုင်း ...
    results = []
    for t in tasks:
        try:
            time_str = t.get("time")
            task_name = t.get("task", "Unknown Task")
            is_daily = int(t.get("is_daily", 0))
            friendly_msg = t.get("friendly_msg", f"{task_name} လုပ်ဖို့ အချိန်ရောက်ပါပြီ")

            if not time_str:
                continue

            dt = dateparser.parse(time_str, settings={"PREFER_DATES_FROM": "future", "RELATIVE_BASE": now_mm.replace(tzinfo=None)})
            
            if not dt:
                results.append(f"❌ အချိန် format နားမလည်ပါ - {time_str}")
                continue
            
            # --- ဒီအောက်ကနေစပြီး သင်ပြောတဲ့ code ကို အစားထိုးထည့်လိုက်ပါ ---

            # dateparser က naive object ပြန်ပေးရင် မြန်မာစံတော်ချိန် သတ်မှတ်မယ်
            if dt.tzinfo is None:
                dt = MYANMAR_TZ.localize(dt)
            
            if dt < now_mm: 
                dt += timedelta(days=1)

            # Job Schedule (နေ့တိုင်းဆိုရင် နေ့စဉ်အချိန်ပေးမယ်၊ တစ်ခါတည်းဆိုရင် exact date/time ပေးမယ်)
            if is_daily == 1:
                # နေ့တိုင်းအတွက် dt.time() မှာ timezone ပါဖို့လိုပါတယ်
                context.job_queue.run_daily(remind, dt.time().replace(tzinfo=MYANMAR_TZ), data=friendly_msg, chat_id=chat_id)
            else:
                context.job_queue.run_once(remind, dt, data=friendly_msg, chat_id=chat_id)

            # --- အစားထိုးတာ ပြီးပါပြီ ---

            # Database ထဲသိမ်းတဲ့ code ဆက်လာမယ်
            cursor.execute("INSERT INTO tasks (time, task, is_daily) VALUES (?, ?, ?)", (dt.isoformat(), task_name, is_daily))
            conn.commit()
            # ... ကျန်တဲ့ code များ ...

            results.append(f"✅ မှတ်ထားလိုက်ပြီ - {dt.strftime('%I:%M %p')}{' (နေ့တိုင်း)' if is_daily == 1 else ''}")
            
        except Exception as e:
            logger.error(f"Task Process Error: {e}")
            results.append(f"❌ မှတ်သားရာတွင် အမှားရှိနေပါသည်။")

    await msg_status.edit_text("\n".join(results) if results else "❌ ဘာမှ မှတ်စရာ မတွေ့ပါဘူး။")

# ===== GLOBAL ERROR HANDLER =====
async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    # Error ကို Log ထဲမှာ အရင်မှတ်မယ်
    logger.error("Exception while handling an update:", exc_info=context.error)
    
    # အကယ်၍ Error က အင်တာနက်ကြောင့်ဖြစ်တဲ့ TimedOut ဖြစ်နေရင် User ဆီ စာပြန်မပို့တော့ဘူး (စာပို့ရင် ထပ် Error တက်မှာမို့လို့)
    if "Timed out" in str(context.error):
        print("⚠️ Telegram API connection timed out. Skipping message reply to prevent recursive error.")
        return

    try:
        if isinstance(update, Update) and update.message:
            await update.message.reply_text("⚠️ ဆာဗာတွင် ယာယီ အမှားအယွင်း ဖြစ်သွားပါသည်။ ခဏနေမှ ပြန်စမ်းကြည့်ပါ။")
    except Exception as e:
        logger.error(f"Error handler failed to send message: {e}")
# ===== MAIN =====
if __name__ == "__main__":
    t_request = HTTPXRequest(connect_timeout=30, read_timeout=30)
    
    # ⭐ ဒီနေရာမှာ defaults ကို သုံးပြီး Timezone ထည့်ပေးရပါမယ်
    from telegram.ext import Defaults
    my_defaults = Defaults(tzinfo=MYANMAR_TZ)

    app = ApplicationBuilder() \
        .token(TOKEN) \
        .request(t_request) \
        .defaults(my_defaults) \
        .build()
    
    # ... (တခြား handlers များ) ...
    app.add_handler(CommandHandler("list", list_tasks))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle))
    app.add_error_handler(error_handler)
     
    print("🚀 Bot is running with Timezone fixed...")
    app.run_polling(drop_pending_updates=True)