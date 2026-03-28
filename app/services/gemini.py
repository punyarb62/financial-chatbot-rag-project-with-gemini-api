"""Gemini API client — token-optimized wrapper.

EasyOCR extracts text locally (free) -> Gemini parses text only (no vision, cheap).
"""

import json
import logging
from datetime import datetime

from google import genai
from google.genai import types

logger = logging.getLogger(__name__)

from app.config import get_settings

settings = get_settings()

client = genai.Client(api_key=settings.gemini_api_key)

FLASH_MODEL = "gemini-2.5-flash-lite"
EMBEDDING_MODEL = "gemini-embedding-001"

# --- Slip Parsing (text-only, no vision) ---

SLIP_SYSTEM = (
    "คุณคือระบบแปลงข้อความจากสลิปโอนเงินไทยเป็น JSON ตอบ JSON เท่านั้น ห้ามตอบอย่างอื่น"
)

SLIP_PROMPT_TEMPLATE = (
    'วันนี้คือ {today} '
    'จากข้อความ OCR ของสลิปโอนเงิน ดึงข้อมูลตอบ JSON: '
    '{{"amount":number,"payee":"string","date":"DD/MM/YYYY","category":"string","note":"string"}} '
    "กฎวันที่: "
    "1) ปี 2 หลัก เช่น 26 → 2026 "
    "2) พ.ศ. เช่น 2569 → ลบ 543 = 2026 "
    "3) เดือนภาษาอังกฤษ เช่น Mar → 03 "
    "category เลือกจาก: อาหาร,เครื่องดื่ม,ช้อปปิ้ง,เดินทาง,สาธารณูปโภค,สุขภาพ,บันเทิง,โอนเงิน,อื่นๆ "
    "ถ้าไม่มีข้อมูลให้ใส่ null\n\n"
    "ข้อความ OCR:\n{ocr_text}"
)


async def parse_slip_text(ocr_text: str) -> dict | None:
    """Parse OCR text into structured expense data (text-only, no vision)."""
    today = datetime.now().strftime("%d/%m/%Y")
    prompt = SLIP_PROMPT_TEMPLATE.format(today=today, ocr_text=ocr_text)

    response = await client.aio.models.generate_content(
        model=FLASH_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=SLIP_SYSTEM,
            response_mime_type="application/json",
            temperature=0.0,
            max_output_tokens=200,
        ),
    )
    try:
        logger.info(f"Gemini parse response: {response.text}")
        return json.loads(response.text)
    except (json.JSONDecodeError, AttributeError) as e:
        logger.error(f"Failed to parse response: {e}, raw: {response.text}")
        return None


# --- Manual Entry Parsing ---

MANUAL_SYSTEM = "แปลงข้อความเป็น JSON เท่านั้น ห้ามตอบอย่างอื่น"

MANUAL_PROMPT_TEMPLATE = (
    'วันนี้คือ {today} '
    'แปลงข้อความนี้เป็น JSON: {{"amount":number,"payee":"string","date":"DD/MM/YYYY","category":"string","type":"expense_or_income"}} '
    "กฎ: "
    "ถ้ามีคำว่า รายรับ/ได้เงิน/เงินเดือน/รับเงิน/income → type=income "
    "ถ้ามีคำว่า จ่าย/ค่า/ซื้อ/expense หรือไม่ระบุ → type=expense "
    "category สำหรับ expense: อาหาร,เครื่องดื่ม,ช้อปปิ้ง,เดินทาง,สาธารณูปโภค,สุขภาพ,บันเทิง,โอนเงิน,อื่นๆ "
    "category สำหรับ income: เงินเดือน,ฟรีแลนซ์,ลงทุน,ของขวัญ,อื่นๆ "
    "ถ้าไม่ระบุวันที่ ให้ใช้วันนี้ "
    "ถ้าไม่มีข้อมูลให้ใส่ null\n\n"
    "ข้อความ: {text}"
)


async def parse_manual_entry(text: str) -> dict | None:
    """Parse free-text manual income/expense entry."""
    today = datetime.now().strftime("%d/%m/%Y")
    prompt = MANUAL_PROMPT_TEMPLATE.format(today=today, text=text)

    response = await client.aio.models.generate_content(
        model=FLASH_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=MANUAL_SYSTEM,
            response_mime_type="application/json",
            temperature=0.0,
            max_output_tokens=150,
        ),
    )
    try:
        logger.info(f"Gemini manual entry response: {response.text}")
        return json.loads(response.text)
    except (json.JSONDecodeError, AttributeError) as e:
        logger.error(f"Failed to parse manual entry: {e}, raw: {response.text}")
        return None


# --- Budget Parsing ---

BUDGET_SYSTEM = "แปลงข้อความตั้งงบเป็น JSON เท่านั้น"
BUDGET_PROMPT = (
    'แปลงข้อความตั้งงบเป็น JSON: {{"amount":number,"category":"string"}} '
    "ถ้าไม่ระบุหมวด ให้ category = '_total' (งบรวม) "
    "ถ้าระบุหมวด เช่น 'งบอาหาร 5000' ให้ category = 'อาหาร' "
    "ข้อความ: "
)


async def parse_budget(text: str) -> dict | None:
    """Parse budget setting text."""
    response = await client.aio.models.generate_content(
        model=FLASH_MODEL,
        contents=BUDGET_PROMPT + text,
        config=types.GenerateContentConfig(
            system_instruction=BUDGET_SYSTEM,
            response_mime_type="application/json",
            temperature=0.0,
            max_output_tokens=80,
        ),
    )
    try:
        return json.loads(response.text)
    except (json.JSONDecodeError, AttributeError):
        return None


# --- Intent Detection ---

INTENT_SYSTEM = "จำแนกเจตนาของข้อความ ตอบ JSON เท่านั้น"
INTENT_PROMPT = (
    'จำแนกข้อความนี้เป็น intent ตอบ JSON: {"intent":"string","month":number_or_null,"year":number_or_null}\n'
    "\n"
    "กฎสำคัญ:\n"
    "- help = ถามวิธีใช้ Bot เท่านั้น เช่น 'ช่วย' 'วิธีใช้' 'ทำอะไรได้บ้าง' 'help' 'เมนู'\n"
    "- summary = ต้องการดูยอดรวม/สรุปตัวเลข เช่น 'สรุป' 'เดือนนี้ใช้เท่าไหร่' 'ใช้ไปกี่บาท' 'สรุปเดือน 2'\n"
    "- category = ต้องการดูแยกตามหมวดหมู่ เช่น 'แยกหมวด' 'หมวดอะไรบ้าง'\n"
    "- recent = ต้องการดูรายการ เช่น 'รายการล่าสุด' 'ดูรายการ' 'แสดงรายการ'\n"
    "- delete = ต้องการลบรายการ เช่น 'ลบรายการล่าสุด' 'ยกเลิกรายการ'\n"
    "- add_income = บันทึกรายรับ เช่น 'รายรับ 50000 เงินเดือน' 'ได้เงิน 1000' 'รับเงิน 5000'\n"
    "- add_expense = บันทึกรายจ่ายด้วยข้อความ เช่น 'จ่าย 200 ข้าว' 'ค่าแท็กซี่ 150' 'ซื้อกาแฟ 60'\n"
    "- balance = ดูยอดคงเหลือ รายรับ-รายจ่าย เช่น 'คงเหลือ' 'รายรับรายจ่าย' 'balance' 'เงินเหลือเท่าไหร่'\n"
    "- budget_set = ตั้งงบประมาณ เช่น 'ตั้งงบ 20000' 'งบอาหาร 5000' 'ตั้งงบเดือนนี้ 30000'\n"
    "- budget_check = เช็คงบประมาณ เช่น 'เช็คงบ' 'งบเหลือเท่าไหร่' 'ดูงบ'\n"
    "- export = ส่งออกข้อมูล เช่น 'ส่ง CSV' 'export' 'ส่งข้อมูล' 'ดาวน์โหลด'\n"
    "- chart = แสดงกราฟ เช่น 'กราฟ' 'chart' 'แสดงกราฟ' 'กราฟเดือนนี้'\n"
    "- insights = วิเคราะห์การเงิน/คะแนน/สถิติ เช่น 'วิเคราะห์' 'คะแนน' 'สถิติ' 'insights' 'สุขภาพการเงิน'\n"
    "- chat = อื่นๆ ทั้งหมด: ทักทาย, ขอคำแนะนำเฉพาะเจาะจง, ถามความเห็น, คุยทั่วไป\n"
    "\n"
    "ตัวอย่าง:\n"
    '"ควรประหยัดอะไร" → chat\n'
    '"ใช้อะไรเยอะสุด" → chat\n'
    '"สรุปเดือนนี้" → summary\n'
    '"รายรับ 50000 เงินเดือน" → add_income\n'
    '"จ่ายค่าข้าว 200" → add_expense\n'
    '"กาแฟ 60" → add_expense\n'
    '"ตั้งงบ 20000" → budget_set\n'
    '"เช็คงบ" → budget_check\n'
    '"ส่ง CSV" → export\n'
    '"กราฟ" → chart\n'
    '"วิเคราะห์" → insights\n'
    '"คะแนนการเงิน" → insights\n'
    '"คงเหลือ" → balance\n'
    '"สวัสดี" → chat\n'
    "\n"
    "ถ้าไม่แน่ใจ → chat\n"
    "\n"
    "ข้อความ: "
)


async def detect_intent(text: str) -> dict:
    """Detect user intent from text message."""
    response = await client.aio.models.generate_content(
        model=FLASH_MODEL,
        contents=INTENT_PROMPT + text,
        config=types.GenerateContentConfig(
            system_instruction=INTENT_SYSTEM,
            response_mime_type="application/json",
            temperature=0.0,
            max_output_tokens=80,
        ),
    )
    try:
        return json.loads(response.text)
    except (json.JSONDecodeError, AttributeError):
        return {"intent": "chat"}


# --- Embeddings ---


async def embed_text(text: str) -> list[float]:
    """Generate embedding for a single text."""
    result = await client.aio.models.embed_content(
        model=EMBEDDING_MODEL,
        contents=text,
    )
    return result.embeddings[0].values


# --- RAG Chat ---

RAG_SYSTEM_TEMPLATE = (
    "คุณคือ BankBothBaby ผู้ช่วยการเงินส่วนตัว พูดภาษาไทยเป็นกันเอง ใช้ครับ/ค่ะ "
    "ตอบกระชับ ตรงประเด็น แต่เป็นมิตร ใช้ emoji พอประมาณ "
    "ใช้ข้อมูลที่ให้มาวิเคราะห์ ถ้าไม่มีข้อมูลให้บอกตรงๆ "
    "ให้คำแนะนำการเงินที่เป็นประโยชน์ เช่น หมวดไหนใช้เยอะ ควรลดอะไร "
    "ถ้าถามนอกเรื่องการเงิน ให้ตอบสั้นๆ แล้วชวนกลับมาเรื่องการเงิน "
    "ข้อมูลมีทั้งรายรับ(income)และรายจ่าย(expense) "
    "วันนี้คือ {today}"
)


async def chat_with_context(query: str, context: str) -> str:
    """Answer a user query using retrieved expense context."""
    today = datetime.now().strftime("%d/%m/%Y")
    system = RAG_SYSTEM_TEMPLATE.format(today=today)
    user_prompt = f"ข้อมูลค่าใช้จ่าย:\n{context}\n\nคำถาม: {query}"

    response = await client.aio.models.generate_content(
        model=FLASH_MODEL,
        contents=user_prompt,
        config=types.GenerateContentConfig(
            system_instruction=system,
            temperature=0.3,
            max_output_tokens=400,
        ),
    )
    return response.text or "ขออภัย ไม่สามารถตอบได้ในขณะนี้"
