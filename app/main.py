import asyncio
import logging
import time
import uuid
import os
from contextlib import asynccontextmanager
from datetime import datetime

import httpx
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import Response
from linebot.v3 import WebhookParser
from linebot.v3.messaging import (
    AsyncApiClient,
    AsyncMessagingApi,
    Configuration,
    PushMessageRequest,
    TextMessage,
    ImageMessage,
)
from linebot.v3.webhooks import MessageEvent, ImageMessageContent, TextMessageContent
from linebot.v3.exceptions import InvalidSignatureError

from app.config import get_settings
from app.database import init_db, async_session, Expense, LineUser, ProcessedMessage
from app.services.gemini import parse_slip_text, parse_manual_entry, parse_budget, embed_text, detect_intent
from app.services.ocr import extract_text
from app.services.rag import answer_query
from app.services.analytics import (
    get_monthly_summary,
    get_monthly_income,
    get_balance,
    get_category_breakdown,
    get_top_payees,
    get_recent_expenses,
    get_total_all_time,
    delete_last_expense,
    set_budget,
    get_budget_status,
    check_budget_alert,
    get_daily_spending,
    get_all_transactions,
    format_monthly_summary,
    format_recent_expenses,
    format_balance,
    format_budget_status,
)
from app.services.export import generate_csv
from app.services.charts import generate_pie_chart, generate_daily_bar_chart, generate_income_expense_chart
from app.services.insights import generate_insights, get_streak

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

settings = get_settings()

# Temp storage for downloadable files (CSV) and images (charts)
TEMP_FILES: dict[str, tuple[bytes, str, float]] = {}  # token -> (data, content_type, expire_time)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    logger.info("Database initialized")
    yield


app = FastAPI(title="BankBothBaby", lifespan=lifespan)

config = Configuration(access_token=settings.line_channel_access_token)
async_api_client = AsyncApiClient(config)
line_api = AsyncMessagingApi(async_api_client)
parser = WebhookParser(settings.line_channel_secret)


# --- Help & Welcome ---

HELP_TEXT = """🏦 BankBothBaby — ผู้ช่วยการเงินส่วนตัว

📸 ส่งรูปสลิป → บันทึกอัตโนมัติ

✏️ พิมพ์บันทึกได้เลย:
  จ่าย 200 ข้าวมันไก่
  กาแฟ 60
  รายรับ 50000 เงินเดือน

📊 ดูข้อมูล:
  สรุป · แยกหมวด · คงเหลือ · รายการล่าสุด

💰 งบประมาณ:
  ตั้งงบ 20000 · งบอาหาร 5000 · เช็คงบ

🧠 วิเคราะห์:
  วิเคราะห์ · กราฟ · ส่ง CSV

🗑️ ลบรายการล่าสุด

💬 ถาม AI อะไรก็ได้ เช่น ควรประหยัดอะไร"""


def _greeting() -> str:
    """Time-aware Thai greeting."""
    h = datetime.now().hour
    if h < 12:
        return "สวัสดีตอนเช้า"
    elif h < 17:
        return "สวัสดีตอนบ่าย"
    else:
        return "สวัสดีตอนเย็น"


def _welcome_text(name: str) -> str:
    return (
        f"🎉 {_greeting()}ครับคุณ {name}!\n"
        f"ยินดีต้อนรับสู่ BankBothBaby\n\n"
        f"ผมเป็นผู้ช่วยจัดการการเงินส่วนตัวของคุณ\n"
        f"เริ่มต้นง่ายๆ แค่:\n\n"
        f"📸 ส่งรูปสลิป → บันทึกให้เลย\n"
        f"✏️ พิมพ์ 'กาแฟ 60' → บันทึกทันที\n"
        f"💵 พิมพ์ 'รายรับ 50000' → เพิ่มรายรับ\n\n"
        f"พิมพ์ 'ช่วย' เพื่อดูทุกฟีเจอร์ครับ"
    )


# --- Utilities ---

async def get_ngrok_url() -> str:
    """Get public ngrok URL for serving files."""
    if settings.base_url:
        return settings.base_url
    try:
        async with httpx.AsyncClient() as http:
            resp = await http.get("http://ngrok:4040/api/tunnels", timeout=3)
            data = resp.json()
            return data["tunnels"][0]["public_url"]
    except Exception:
        return "http://localhost:8000"


async def push(user_id: str, text: str):
    """Send push text message."""
    try:
        logger.info(f"Pushing {len(text)} chars to {user_id[:10]}...")
        await line_api.push_message(
            PushMessageRequest(to=user_id, messages=[TextMessage(text=text)])
        )
        logger.info("Push sent OK")
    except Exception as e:
        logger.error(f"Push message failed: {e}")


async def push_image(user_id: str, image_url: str):
    """Send push image message."""
    try:
        logger.info(f"Pushing image to {user_id[:10]}...")
        await line_api.push_message(
            PushMessageRequest(
                to=user_id,
                messages=[ImageMessage(original_content_url=image_url, preview_image_url=image_url)],
            )
        )
        logger.info("Push image sent OK")
    except Exception as e:
        logger.error(f"Push image failed: {e}")


async def upsert_user(user_id: str) -> tuple[str, bool]:
    """Fetch LINE profile and upsert into line_users table."""
    try:
        profile = await line_api.get_profile(user_id)
        display_name = profile.display_name
        picture_url = profile.picture_url
    except Exception:
        display_name = user_id
        picture_url = None

    is_new = False
    async with async_session() as session:
        existing = await session.get(LineUser, user_id)
        if existing:
            existing.display_name = display_name
            existing.picture_url = picture_url
        else:
            is_new = True
            session.add(LineUser(
                line_user_id=user_id, display_name=display_name, picture_url=picture_url,
            ))
        await session.commit()

    return display_name, is_new


def cleanup_temp_files():
    """Remove expired temp files."""
    now = time.time()
    expired = [k for k, (_, _, exp) in TEMP_FILES.items() if now > exp]
    for k in expired:
        del TEMP_FILES[k]


# --- File serving endpoints ---

@app.get("/file/{token}")
async def serve_file(token: str):
    """Serve a temporary file (CSV or chart image)."""
    cleanup_temp_files()
    if token not in TEMP_FILES:
        raise HTTPException(404, "File not found or expired")
    data, content_type, _ = TEMP_FILES[token]
    headers = {}
    if "csv" in content_type:
        headers["Content-Disposition"] = f"attachment; filename=bankbothbaby_{token[:8]}.csv"
    return Response(content=data, media_type=content_type, headers=headers)


# --- Webhook ---

@app.post("/webhook")
async def webhook(request: Request):
    signature = request.headers.get("X-Line-Signature", "")
    body = (await request.body()).decode("utf-8")

    try:
        events = parser.parse(body, signature)
    except InvalidSignatureError:
        raise HTTPException(400, "Invalid signature")

    for event in events:
        if not isinstance(event, MessageEvent):
            continue

        user_id = event.source.user_id
        message_id = event.message.id

        # Dedup
        async with async_session() as session:
            existing = await session.get(ProcessedMessage, message_id)
            if existing:
                logger.info(f"Skipping duplicate: {message_id}")
                continue
            session.add(ProcessedMessage(message_id=message_id))
            await session.commit()

        if isinstance(event.message, ImageMessageContent):
            asyncio.create_task(process_image(event, user_id))
        elif isinstance(event.message, TextMessageContent):
            asyncio.create_task(process_text(event, user_id))

    return "OK"


# --- Image Processing ---

async def process_image(event: MessageEvent, user_id: str):
    """Background: download slip → OCR → parse → save → push."""
    display_name, is_new = await upsert_user(user_id)
    if is_new:
        await push(user_id, _welcome_text(display_name))
    message_id = event.message.id

    # Quick acknowledgment so user knows we're working on it
    await push(user_id, "📸 ได้รับสลิปแล้ว กำลังอ่าน...")

    async with httpx.AsyncClient() as http:
        resp = await http.get(
            f"https://api-data.line.me/v2/bot/message/{message_id}/content",
            headers={"Authorization": f"Bearer {settings.line_channel_access_token}"},
        )
        if resp.status_code != 200:
            await push(user_id, "❌ ไม่สามารถดาวน์โหลดรูปได้")
            return
        image_bytes = resp.content

    t0 = time.time()
    try:
        ocr_text = await asyncio.get_event_loop().run_in_executor(None, extract_text, image_bytes)
    except Exception as e:
        logger.error(f"OCR error: {e}")
        await push(user_id, "❌ ไม่สามารถอ่านรูปได้ ลองส่งรูปที่ชัดกว่านี้")
        return
    logger.info(f"OCR took {time.time()-t0:.1f}s")

    if not ocr_text or len(ocr_text.strip()) < 5:
        await push(user_id, "🤔 ไม่พบข้อความในรูป")
        return

    try:
        data = await parse_slip_text(ocr_text)
    except Exception as e:
        logger.error(f"Gemini error: {e}")
        await push(user_id, "⚠️ ระบบ AI ไม่พร้อมใช้งาน ลองใหม่อีกครั้ง")
        return

    if not data or not data.get("amount"):
        await push(user_id, "🤔 ไม่สามารถอ่านสลิปได้ ลองส่งรูปที่ชัดกว่านี้")
        return

    amount = float(data["amount"])
    payee = data.get("payee") or "ไม่ระบุ"
    date = data.get("date") or datetime.now().strftime("%d/%m/%Y")
    category = data.get("category") or "อื่นๆ"
    note = data.get("note")

    raw_text = f"รายจ่าย {date} {amount:.0f}บาท {payee} {category}"
    if note:
        raw_text += f" {note}"
    embedding = await embed_text(raw_text)

    async with async_session() as session:
        session.add(Expense(
            line_user_id=user_id, line_message_id=message_id, type="expense",
            amount=amount, payee=payee, date=date, category=category,
            note=note, raw_text=raw_text, embedding=embedding,
        ))
        await session.commit()
        summary = await get_monthly_summary(session, user_id)
        budget_alert = await check_budget_alert(session, user_id)

    reply = (
        f"✅ บันทึกแล้วครับ!\n\n"
        f"💸 {amount:,.0f} บาท → {payee}\n"
        f"📂 {category} · 📅 {date}"
    )
    if note:
        reply += f"\n📝 {note}"
    reply += f"\n\n📊 เดือนนี้ใช้ไปแล้ว {summary['total']:,.0f} บาท ({summary['count']} รายการ)"
    if budget_alert:
        reply += f"\n\n{budget_alert}"

    # Smart tip based on context
    if summary["count"] == 1:
        reply += "\n\n💡 Tip: พิมพ์ 'ตั้งงบ 20000' เพื่อตั้งงบเดือนนี้"
    elif summary["count"] % 10 == 0:
        reply += "\n\n💡 Tip: พิมพ์ 'วิเคราะห์' เพื่อดูคะแนนสุขภาพการเงิน"

    await push(user_id, reply)
    logger.info(f"[{display_name}] Saved expense: {raw_text}")


# --- Text Processing ---

async def process_text(event: MessageEvent, user_id: str):
    """Background: detect intent → route → push result."""
    display_name, is_new = await upsert_user(user_id)
    if is_new:
        await push(user_id, _welcome_text(display_name))

    query = event.message.text.strip()
    if not query:
        return

    try:
        intent_data = await detect_intent(query)
        intent = intent_data.get("intent", "chat")
        month = intent_data.get("month")
        year = intent_data.get("year")
        logger.info(f"[{display_name}] '{query}' → {intent}")

        async with async_session() as session:
            if intent == "summary":
                await handle_summary(session, user_id, month, year)
            elif intent == "category":
                await handle_category(session, user_id, month, year)
            elif intent == "recent":
                await handle_recent(session, user_id)
            elif intent == "delete":
                await handle_delete(session, user_id)
            elif intent == "help":
                await push(user_id, HELP_TEXT)
            elif intent == "add_income":
                await handle_add_manual(session, user_id, query, display_name, force_type="income")
            elif intent == "add_expense":
                await handle_add_manual(session, user_id, query, display_name, force_type="expense")
            elif intent == "balance":
                await handle_balance(session, user_id, month, year)
            elif intent == "budget_set":
                await handle_budget_set(session, user_id, query)
            elif intent == "budget_check":
                await handle_budget_check(session, user_id)
            elif intent == "export":
                await handle_export(session, user_id, month, year)
            elif intent == "chart":
                await handle_chart(session, user_id, month, year)
            elif intent == "insights":
                await handle_insights(session, user_id)
            else:
                answer = await answer_query(session, user_id, query)
                await push(user_id, answer)

    except Exception as e:
        logger.error(f"Process text error: {e}")
        await push(user_id, "ขอโทษครับ มีข้อผิดพลาดเกิดขึ้น ลองส่งใหม่อีกครั้งนะครับ")


# --- Handlers ---

async def handle_summary(session, user_id: str, month=None, year=None):
    kwargs = {}
    if month:
        kwargs["month"] = month
    if year:
        kwargs["year"] = year

    summary = await get_monthly_summary(session, user_id, **kwargs)
    if summary["count"] == 0:
        await push(user_id,
            f"📊 ยังไม่มีรายจ่ายในเดือน {summary['month']}/{summary['year']} ครับ\n\n"
            f"💡 ส่งรูปสลิปหรือพิมพ์ 'กาแฟ 60' เพื่อเริ่มบันทึก")
        return

    categories = await get_category_breakdown(session, user_id, **kwargs)
    top_payees = await get_top_payees(session, user_id, **kwargs)

    # Get previous month for comparison
    prev_m = (summary["month"] - 2) % 12 + 1
    prev_y = summary["year"] if summary["month"] > 1 else summary["year"] - 1
    prev_summary = await get_monthly_summary(session, user_id, year=prev_y, month=prev_m)

    text = format_monthly_summary(summary, categories, top_payees, prev_summary)

    all_time = await get_total_all_time(session, user_id)
    if all_time["income_total"] > 0:
        text += f"\n\n🏦 ยอดรวม: จ่าย {all_time['expense_total']:,.0f}฿ · รับ {all_time['income_total']:,.0f}฿ · เหลือ {all_time['net']:,.0f}฿"

    text += "\n\n💡 พิมพ์ 'กราฟ' ดูเป็นภาพ · 'วิเคราะห์' ดูคะแนนการเงิน"

    await push(user_id, text)


async def handle_category(session, user_id: str, month=None, year=None):
    kwargs = {}
    if month:
        kwargs["month"] = month
    if year:
        kwargs["year"] = year

    categories = await get_category_breakdown(session, user_id, **kwargs)
    if not categories:
        await push(user_id, "📂 ไม่พบข้อมูลหมวดหมู่")
        return

    summary = await get_monthly_summary(session, user_id, **kwargs)
    lines = [f"📂 แยกหมวดเดือน {summary['month']}/{summary['year']}:", ""]
    for c in categories:
        pct = (c["total"] / summary["total"] * 100) if summary["total"] > 0 else 0
        bar = "█" * max(1, int(pct / 5))
        lines.append(f"{c['category']}")
        lines.append(f"  {c['total']:,.0f}฿ ({c['count']} รายการ) {bar} {pct:.0f}%")

    lines.append(f"\n💰 รวม: {summary['total']:,.0f} บาท")
    await push(user_id, "\n".join(lines))


async def handle_recent(session, user_id: str):
    expenses = await get_recent_expenses(session, user_id)
    await push(user_id, format_recent_expenses(expenses))


async def handle_delete(session, user_id: str):
    deleted = await delete_last_expense(session, user_id)
    if deleted:
        icon = "💵" if deleted["type"] == "income" else "💸"
        tx_label = "รายรับ" if deleted["type"] == "income" else "รายจ่าย"
        await push(user_id,
            f"🗑️ ลบ{tx_label}ล่าสุดแล้วครับ\n\n"
            f"   {icon} {deleted['amount']:,.0f} บาท → {deleted['payee']}\n"
            f"   📅 {deleted['date']}")
    else:
        await push(user_id, "ไม่มีรายการให้ลบครับ")


async def handle_add_manual(session, user_id: str, query: str, display_name: str, force_type: str = None):
    """Handle manual income/expense entry via text."""
    try:
        data = await parse_manual_entry(query)
    except Exception as e:
        logger.error(f"Manual entry parse error: {e}")
        await push(user_id, "⚠️ ไม่สามารถอ่านข้อความได้ ลองพิมพ์ใหม่ เช่น 'จ่าย 200 ข้าว'")
        return

    if not data or not data.get("amount"):
        await push(user_id, "🤔 ไม่เข้าใจข้อความ ลองพิมพ์ เช่น 'จ่าย 200 ข้าว' หรือ 'รายรับ 50000 เงินเดือน'")
        return

    amount = float(data["amount"])
    payee = data.get("payee") or "ไม่ระบุ"
    date = data.get("date") or datetime.now().strftime("%d/%m/%Y")
    category = data.get("category") or "อื่นๆ"
    tx_type = force_type or data.get("type", "expense")

    raw_text = f"{'รายรับ' if tx_type == 'income' else 'รายจ่าย'} {date} {amount:.0f}บาท {payee} {category}"
    embedding = await embed_text(raw_text)

    session.add(Expense(
        line_user_id=user_id, type=tx_type,
        amount=amount, payee=payee, date=date, category=category,
        raw_text=raw_text, embedding=embedding,
    ))
    await session.commit()

    if tx_type == "income":
        balance = await get_balance(session, user_id)
        net = balance["net"]
        net_emoji = "🟢" if net >= 0 else "🔴"
        reply = (
            f"💵 บันทึกรายรับแล้วครับ!\n\n"
            f"   +{amount:,.0f} บาท ← {payee}\n"
            f"   📂 {category} · 📅 {date}\n\n"
            f"💰 สรุปเดือนนี้:\n"
            f"   รายรับ {balance['income_total']:,.0f} · รายจ่าย {balance['expense_total']:,.0f}\n"
            f"   {net_emoji} คงเหลือ {'+' if net >= 0 else ''}{net:,.0f} บาท"
        )
    else:
        summary = await get_monthly_summary(session, user_id)
        budget_alert = await check_budget_alert(session, user_id)
        reply = (
            f"✅ บันทึกแล้วครับ!\n\n"
            f"   💸 {amount:,.0f} บาท → {payee}\n"
            f"   📂 {category} · 📅 {date}\n\n"
            f"📊 เดือนนี้ใช้ไปแล้ว {summary['total']:,.0f} บาท ({summary['count']} รายการ)"
        )
        if budget_alert:
            reply += f"\n\n{budget_alert}"

    await push(user_id, reply)
    logger.info(f"[{display_name}] Manual {tx_type}: {raw_text}")


async def handle_balance(session, user_id: str, month=None, year=None):
    kwargs = {}
    if month:
        kwargs["month"] = month
    if year:
        kwargs["year"] = year
    balance = await get_balance(session, user_id, **kwargs)
    await push(user_id, format_balance(balance))


async def handle_budget_set(session, user_id: str, query: str):
    try:
        data = await parse_budget(query)
    except Exception as e:
        logger.error(f"Budget parse error: {e}")
        await push(user_id, "⚠️ ไม่เข้าใจ ลองพิมพ์ 'ตั้งงบ 20000' หรือ 'งบอาหาร 5000'")
        return

    if not data or not data.get("amount"):
        await push(user_id, "🤔 ไม่เข้าใจ ลองพิมพ์ 'ตั้งงบ 20000' หรือ 'งบอาหาร 5000'")
        return

    amount = float(data["amount"])
    category = data.get("category", "_total")

    await set_budget(session, user_id, category, amount)

    name = "งบรายเดือน" if category == "_total" else f"งบ{category}"
    summary = await get_monthly_summary(session, user_id)
    spent = summary["total"]
    pct = (spent / amount * 100) if amount > 0 else 0
    remaining = max(0, amount - spent)

    filled = min(20, int(pct / 5))
    bar = "█" * filled + "░" * (20 - filled)

    await push(user_id,
        f"✅ ตั้ง{name} {amount:,.0f} บาทแล้วครับ\n\n"
        f"   {bar} {pct:.0f}%\n"
        f"   💸 ใช้แล้ว {spent:,.0f} · 💰 เหลือ {remaining:,.0f}\n\n"
        f"💡 พิมพ์ 'เช็คงบ' เพื่อดูสถานะได้ทุกเมื่อ")


async def handle_budget_check(session, user_id: str):
    status = await get_budget_status(session, user_id)
    await push(user_id, format_budget_status(status))


async def handle_export(session, user_id: str, month=None, year=None):
    kwargs = {}
    if month:
        kwargs["month"] = month
    if year:
        kwargs["year"] = year

    transactions = await get_all_transactions(session, user_id, **kwargs)
    if not transactions:
        await push(user_id, "📎 ไม่มีรายการให้ส่งออก")
        return

    csv_data = generate_csv(transactions)
    token = str(uuid.uuid4())
    TEMP_FILES[token] = (csv_data.encode("utf-8-sig"), "text/csv; charset=utf-8", time.time() + 3600)

    base_url = await get_ngrok_url()
    now = datetime.now()
    m = month or now.month
    y = year or now.year

    await push(user_id,
        f"📎 ไฟล์พร้อมแล้วครับ!\n\n"
        f"📊 {len(transactions)} รายการ เดือน {m}/{y}\n"
        f"🔗 กดลิงก์เพื่อดาวน์โหลด:\n"
        f"{base_url}/file/{token}\n\n"
        f"⏰ ลิงก์ใช้ได้ 1 ชั่วโมง\n"
        f"💡 เปิดไฟล์ได้ใน Excel หรือ Google Sheets")


async def handle_chart(session, user_id: str, month=None, year=None):
    kwargs = {}
    if month:
        kwargs["month"] = month
    if year:
        kwargs["year"] = year

    now = datetime.now()
    m = month or now.month
    y = year or now.year

    base_url = await get_ngrok_url()
    sent = False

    # Pie chart — category breakdown
    categories = await get_category_breakdown(session, user_id, **kwargs)
    if categories:
        pie_bytes = await asyncio.get_event_loop().run_in_executor(
            None, generate_pie_chart, categories
        )
        if pie_bytes:
            token = str(uuid.uuid4())
            TEMP_FILES[token] = (pie_bytes, "image/png", time.time() + 3600)
            await push_image(user_id, f"{base_url}/file/{token}")
            sent = True

    # Bar chart — daily spending
    daily = await get_daily_spending(session, user_id, **kwargs)
    if daily:
        bar_bytes = await asyncio.get_event_loop().run_in_executor(
            None, generate_daily_bar_chart, daily, m, y
        )
        if bar_bytes:
            token = str(uuid.uuid4())
            TEMP_FILES[token] = (bar_bytes, "image/png", time.time() + 3600)
            await push_image(user_id, f"{base_url}/file/{token}")
            sent = True

    # Income vs Expense chart
    balance = await get_balance(session, user_id, **kwargs)
    if balance["income_total"] > 0 or balance["expense_total"] > 0:
        ie_bytes = await asyncio.get_event_loop().run_in_executor(
            None, generate_income_expense_chart,
            balance["income_total"], balance["expense_total"], m, y
        )
        if ie_bytes:
            token = str(uuid.uuid4())
            TEMP_FILES[token] = (ie_bytes, "image/png", time.time() + 3600)
            await push_image(user_id, f"{base_url}/file/{token}")
            sent = True

    if sent:
        await push(user_id, f"📈 กราฟเดือน {m}/{y} ครับ\n\n💡 พิมพ์ 'สรุป' ดูตัวเลข · 'วิเคราะห์' ดูคะแนน")
    else:
        await push(user_id, "ยังไม่มีข้อมูลเพียงพอสำหรับสร้างกราฟครับ\nลองบันทึกรายการสัก 2-3 รายการก่อนนะ")


async def handle_insights(session, user_id: str):
    """Financial insights + streak + score. Pure SQL, zero tokens."""
    insights_text = await generate_insights(session, user_id)
    if not insights_text:
        await push(user_id, "📊 ยังไม่มีข้อมูลเพียงพอสำหรับวิเคราะห์\nลองบันทึกค่าใช้จ่ายสัก 2-3 รายการก่อน")
        return

    streak = await get_streak(session, user_id)
    if streak["streak"] > 0:
        streak_text = f"\n\n🔥 บันทึกติดต่อกัน {streak['streak']} วัน! (รวม {streak['total_days']} วัน)"
    else:
        streak_text = ""

    await push(user_id, insights_text + streak_text)


@app.get("/health")
async def health():
    return {"status": "ok"}
