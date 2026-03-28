# BankBothBaby

A LINE Bot that tracks expenses from Thai bank transfer slips using EasyOCR + Gemini AI + RAG chatbot.

Built as an educational project demonstrating how OCR, LLM, RAG, Vector Database, and LINE Bot work together in a production-like system.

---

## Table of Contents

- [How It Works](#how-it-works)
- [Architecture](#architecture)
- [Key Concepts](#key-concepts)
- [Module Deep Dive](#module-deep-dive)
- [Token Optimization](#token-optimization)
- [Database Schema](#database-schema)
- [Features](#features)
- [Tech Stack](#tech-stack)
- [Project Structure](#project-structure)
- [Quick Start](#quick-start)
- [Docker Services](#docker-services)
- [Troubleshooting](#troubleshooting)
- [Learning Resources](#learning-resources)

---

## How It Works

### 1. Slip Image Processing Pipeline

When a user sends a bank slip photo, the system processes it through 7 stages:

```
User sends slip photo via LINE
        │
        ▼
┌──────────────────┐
│  LINE Platform   │  LINE stores the image on their server
│  (stores image)  │  and sends a webhook event to our bot
└────────┬─────────┘
         │  POST /webhook (with X-Line-Signature header)
         ▼
┌──────────────────┐
│  FastAPI Server  │  1. Validates LINE signature (HMAC-SHA256)
│  (main.py)       │  2. Checks message dedup (processed_messages table)
│                  │  3. Spawns background task (asyncio.create_task)
└────────┬─────────┘  4. Returns 200 OK immediately ← LINE needs this in 30s
         │
         │  (everything below runs in background)
         ▼
┌──────────────────┐
│  LINE Profile    │  Fetches user's display name + profile picture
│  API + DB upsert │  Inserts or updates line_users table
└────────┬─────────┘  New users get a welcome message
         │
         ▼
┌──────────────────┐
│  Download Image  │  GET https://api-data.line.me/v2/bot/message/{id}/content
│  (httpx)         │  Authorization: Bearer {channel_access_token}
└────────┬─────────┘  Returns raw JPEG bytes (~500KB-2MB)
         │
         ▼
┌──────────────────┐
│  Resize Image    │  LINE sends 2000-3000px images
│  (Pillow)        │  We shrink to 800px width using LANCZOS filter
│                  │  Quality set to 85% JPEG
└────────┬─────────┘  Result: ~3-4x faster OCR, minimal quality loss
         │
         ▼
┌──────────────────┐
│  EasyOCR         │  Open-source OCR engine (Thai + English)
│  (local, free)   │  Runs on CPU inside Docker container
│                  │  Uses CRAFT text detection + CRNN recognition
│                  │  paragraph=True groups nearby text into blocks
└────────┬─────────┘  Output: raw text lines joined by \n
         │            Cost: $0 (runs locally)
         │            Time: 5-15s depending on image complexity
         ▼
┌──────────────────┐
│  Gemini Flash    │  Receives ONLY the OCR text (not the image)
│  Lite (text-only)│  System prompt: "You are a Thai bank slip parser"
│                  │  User prompt includes:
│                  │    - Today's date (for year resolution)
│                  │    - Date parsing rules (2-digit year, Buddhist Era)
│                  │    - Category list to choose from
│                  │    - JSON output schema
│                  │  response_mime_type="application/json" forces clean output
└────────┬─────────┘  Output: {"amount", "payee", "date", "category", "note"}
         │            Cost: ~100 input + ~80 output tokens
         │            Time: 1-2s
         ▼
┌──────────────────┐
│  Gemini Embed    │  Creates a 3072-dimension vector from a compact summary
│  (embedding API) │  Input: "27/03/2026 2000บาท MR. SMITH โอนเงิน"
│                  │  Output: [0.012, -0.034, 0.056, ..., 0.078] (3072 floats)
└────────┬─────────┘  This vector enables semantic search later
         │            Cost: embedding API (very cheap)
         ▼
┌──────────────────┐
│  PostgreSQL      │  INSERT INTO expenses (line_user_id, amount, payee,
│  + pgvector      │    date, category, note, raw_text, embedding, ...)
│                  │  Also queries monthly summary for the response
└────────┬─────────┘  line_message_id UNIQUE constraint prevents duplicates
         │
         ▼
┌──────────────────┐
│  LINE Push API   │  POST https://api.line.me/v2/bot/message/push
│  (push message)  │  Sends formatted confirmation:
│                  │    "✅ Saved 2,000 THB → MR. SMITH
│                  │     📂 Category: Transfer
└──────────────────┘     📊 This month: 15,000 THB (8 items)"
```

### 2. RAG Chat — Retrieval-Augmented Generation

When a user asks a question about their expenses, the system uses RAG to find relevant data and generate an AI answer:

```
User types: "What did I spend the most on this month?"
        │
        ▼
┌──────────────────┐
│  Intent Detection│  Gemini classifies the message into one of:
│  (Gemini)        │  summary | category | recent | delete | help | chat
│                  │  For this question → "chat" (needs AI analysis)
└────────┬─────────┘  Cost: ~80 input + ~30 output tokens
         │
         ▼
┌──────────────────────────────────────────────────┐
│                 RAG Pipeline                      │
│                                                   │
│  Step 1: EMBED the question                       │
│  ┌────────────────────────────────────────────┐  │
│  │  "What did I spend the most on?"           │  │
│  │  → gemini-embedding-001                    │  │
│  │  → [0.12, -0.34, 0.56, ..., 0.78] (3072d) │  │
│  └──────────────────────┬─────────────────────┘  │
│                          │                        │
│  Step 2: RETRIEVE from database                   │
│  ┌──────────────────────▼─────────────────────┐  │
│  │  SELECT * FROM expenses                    │  │
│  │  WHERE line_user_id = 'Uxxxxx'             │  │
│  │  AND embedding IS NOT NULL                 │  │
│  │  ORDER BY embedding <=> query_vector       │  │
│  │  LIMIT 5;                                  │  │
│  │                                            │  │
│  │  Returns 5 most semantically similar       │  │
│  │  expense records to the question           │  │
│  └──────────────────────┬─────────────────────┘  │
│                          │                        │
│  Step 3: COMPRESS context (save tokens)           │
│  ┌──────────────────────▼─────────────────────┐  │
│  │  Instead of JSON (verbose):                │  │
│  │  {"date":"27/03/2026","amount":500,...}     │  │
│  │                                            │  │
│  │  Use pipe-delimited (60% fewer tokens):    │  │
│  │  วันที่|จำนวน|ร้าน|หมวด|หมายเหตุ             │  │
│  │  27/03/2026|500|ร้านA|อาหาร|-               │  │
│  │  26/03/2026|300|ร้านB|อาหาร|-               │  │
│  │  25/03/2026|200|ร้านC|เดินทาง|-              │  │
│  └──────────────────────┬─────────────────────┘  │
│                          │                        │
│  Step 4: GENERATE answer                          │
│  ┌──────────────────────▼─────────────────────┐  │
│  │  System: "You are BankBothBaby, an expense │  │
│  │  assistant. Answer in Thai. Today is        │  │
│  │  27/03/2026. Use only the given data."     │  │
│  │                                            │  │
│  │  User: "ข้อมูลค่าใช้จ่าย:\n{context}\n\n   │  │
│  │  คำถาม: What did I spend the most on?"      │  │
│  │                                            │  │
│  │  → Gemini Flash Lite generates answer      │  │
│  └──────────────────────┬─────────────────────┘  │
│                          │                        │
└──────────────────────────┼────────────────────────┘
                           ▼
                 ┌──────────────────┐
                 │  LINE Push API   │  "เดือนนี้ใช้จ่ายหมวดอาหาร
                 │                  │   มากที่สุด รวม 800 บาท..."
                 └──────────────────┘
```

### 3. Smart Routing — Intent-Based Dispatch

Not every question needs AI. The system classifies intent first, then picks the cheapest path:

```
User message
        │
        ▼
┌──────────────────────┐
│  Intent Detection    │  Gemini classifies into 6 intents
│  (1 Gemini call)     │  Can also extract month/year if specified
│                      │  e.g. "สรุปเดือน 2" → {intent:"summary", month:2}
└────────┬─────────────┘
         │
         ├── intent: "summary"   ──→  SQL: SUM(amount), COUNT(*), GROUP BY
         │   "สรุปเดือนนี้"           category — formatted with % bars
         │   "เดือนนี้ใช้เท่าไหร่"       Cost: 0 Gemini tokens (SQL only)
         │
         ├── intent: "category"  ──→  SQL: GROUP BY category, ORDER BY
         │   "แยกหมวด"               SUM(amount) DESC
         │   "หมวดไหนเยอะ"            Cost: 0 Gemini tokens
         │
         ├── intent: "recent"    ──→  SQL: ORDER BY created_at DESC LIMIT 10
         │   "รายการล่าสุด"            Cost: 0 Gemini tokens
         │
         ├── intent: "delete"    ──→  SQL: DELETE most recent expense
         │   "ลบรายการล่าสุด"          Returns deleted record details
         │                          Cost: 0 Gemini tokens
         │
         ├── intent: "help"      ──→  Returns static help text
         │   "ช่วย" / "help"          No database query, no AI
         │   "ทำอะไรได้บ้าง"          Cost: 0 tokens, 0 DB queries
         │
         └── intent: "chat"      ──→  Full RAG Pipeline
             "ควรประหยัดอะไร"          (embed → retrieve → compress → generate)
             "เดือนนี้กินข้าวเยอะไหม"    Cost: ~300 input + ~150 output tokens
             "วันนี้วันอะไร"
```

**Why route?** A "monthly summary" query answered via RAG would cost ~450 tokens and take 3-5 seconds. The same query via SQL costs 0 tokens and takes <100ms. Intent routing saves both money and time.

---

## Architecture

```
┌─────────────┐
│  LINE App   │  User's phone
│  (mobile)   │
└──────┬──────┘
       │  HTTPS (webhook events)
       ▼
┌─────────────┐
│   ngrok     │  Tunnels public HTTPS → local Docker
│  :4040 dash │  Free tier: random URL, changes on restart
└──────┬──────┘
       │  HTTP (internal)
       ▼
┌──────────────────────────────────────────────────┐
│                Docker Compose                     │
│                                                   │
│  ┌────────────────────────────────────────────┐  │
│  │  FastAPI App Container (:8000→8009)        │  │
│  │                                            │  │
│  │  ┌──────────────┐  ┌───────────────────┐  │  │
│  │  │   EasyOCR    │  │   Gemini API      │  │  │
│  │  │   (local)    │  │   (remote HTTPS)  │  │  │
│  │  │              │  │                   │  │  │
│  │  │  - CRAFT     │  │  - Flash Lite     │  │  │
│  │  │    detector  │  │    (parse/intent/ │  │  │
│  │  │  - CRNN      │  │     chat)         │  │  │
│  │  │    recognizer│  │  - Embedding-001  │  │  │
│  │  │  - Thai+EN   │  │    (vectors)      │  │  │
│  │  │    models    │  │                   │  │  │
│  │  └──────────────┘  └───────────────────┘  │  │
│  │                                            │  │
│  │  ┌──────────────────────────────────────┐  │  │
│  │  │  Services Layer                      │  │  │
│  │  │  ocr.py → gemini.py → rag.py        │  │  │
│  │  │           analytics.py               │  │  │
│  │  └──────────────────────────────────────┘  │  │
│  └─────────────────────┬──────────────────────┘  │
│                        │  asyncpg (async TCP)     │
│  ┌─────────────────────▼──────────────────────┐  │
│  │  PostgreSQL 16 Container (:5432)           │  │
│  │                                            │  │
│  │  Extensions: pgvector                      │  │
│  │  Tables: line_users, expenses,             │  │
│  │          processed_messages                │  │
│  │  Indexes: line_user_id, line_message_id    │  │
│  │  Volume: pgdata (persistent)               │  │
│  └────────────────────────────────────────────┘  │
│                                                   │
└───────────────────────────────────────────────────┘
```

---

## Key Concepts

### RAG (Retrieval-Augmented Generation)

**Problem:** LLMs only know their training data. They can't answer "How much did I spend on food this month?" because that's your private data.

**Solution:** RAG retrieves relevant data from your database, injects it into the prompt, and lets the LLM generate an answer grounded in real data.

**The 3 steps:**

| Step | What happens | Tool used |
|---|---|---|
| 1. Embed | Convert question to a vector (3072 numbers) | gemini-embedding-001 |
| 2. Retrieve | Find most similar vectors in PostgreSQL | pgvector cosine distance |
| 3. Generate | Send retrieved data + question to LLM | Gemini Flash Lite |

**Example walkthrough:**
```
User asks: "How much did I spend on food?"

Step 1 — EMBED:
  "How much did I spend on food?"
  → [0.12, -0.34, 0.56, ..., 0.78]  (3072 floats)

Step 2 — RETRIEVE:
  Query pgvector: find expenses where embedding is closest
  Results (top 5 by cosine similarity):
    1. "27/03/2026 500บาท ส้มตำ อาหาร"         similarity: 0.92
    2. "26/03/2026 300บาท ข้าวมันไก่ อาหาร"      similarity: 0.89
    3. "25/03/2026 200บาท กาแฟ เครื่องดื่ม"       similarity: 0.71
    4. "24/03/2026 150บาท ชาบู อาหาร"            similarity: 0.68
    5. "23/03/2026 100บาท แกร็บ เดินทาง"          similarity: 0.45

Step 3 — GENERATE:
  Prompt to Gemini:
    System: "You are BankBothBaby expense assistant..."
    Context: "วันที่|จำนวน|ร้าน|หมวด
              27/03/2026|500|ส้มตำ|อาหาร
              26/03/2026|300|ข้าวมันไก่|อาหาร
              ..."
    Question: "How much did I spend on food?"

  AI Answer: "เดือนนี้กินข้าวไป 950 บาท จาก 3 รายการ ส้มตำ 500,
              ข้าวมันไก่ 300, ชาบู 150 บาทครับ"
```

### EasyOCR — Local Text Extraction

EasyOCR is an open-source OCR engine that runs entirely on your machine. No API calls, no token cost. Supports 80+ languages including Thai and English simultaneously.

**Architecture of EasyOCR:**
```
Image Input
     │
     ▼
┌──────────────┐
│ CRAFT Model  │  Text detection — finds where text is in the image
│ (detector)   │  Outputs bounding boxes around text regions
└──────┬───────┘
       │
       ▼
┌──────────────┐
│ CRNN Model   │  Text recognition — reads what each text region says
│ (recognizer) │  Supports Thai + English character sets
└──────┬───────┘
       │
       ▼
┌──────────────┐
│ Post-process │  paragraph=True merges nearby boxes into logical groups
│ (grouping)   │  detail=0 returns text only (no coordinates)
└──────┬───────┘
       │
       ▼
  List of text strings
```

**Why EasyOCR instead of Gemini Vision?**

| | Gemini Vision | EasyOCR + Gemini Text |
|---|---|---|
| **Image sent to** | Google Cloud | Stays on your machine |
| **Token cost** | ~1000+ input tokens (image) | ~100 input tokens (text only) |
| **Privacy** | Image uploaded to Google | Image never leaves Docker |
| **Cost per slip** | ~$0.001 | ~$0.0001 (10x cheaper) |
| **Offline capable** | No | OCR stage works offline |

**How it works in this project (`app/services/ocr.py`):**

```python
# Singleton pattern — model loads once on first request, reused forever
_reader = None
def get_reader():
    global _reader
    if _reader is None:
        # Loads CRAFT (detector) + CRNN (recognizer) for Thai and English
        _reader = easyocr.Reader(["th", "en"], gpu=False)
    return _reader

# Resize for speed — critical optimization
# LINE sends 2000-3000px images, but OCR doesn't need that resolution
def _resize_image(image_bytes):
    img = Image.open(io.BytesIO(image_bytes))
    if img.width > 800:  # MAX_WIDTH = 800
        ratio = 800 / img.width
        new_size = (800, int(img.height * ratio))
        img = img.resize(new_size, Image.LANCZOS)  # high-quality downscale
    # Re-encode as JPEG at 85% quality
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return buf.getvalue()

# Extract text with paragraph grouping
def extract_text(image_bytes):
    image_bytes = _resize_image(image_bytes)  # shrink first
    reader = get_reader()
    results = reader.readtext(
        image_bytes,
        detail=0,        # text only, no bounding boxes
        paragraph=True    # merge nearby text into logical blocks
    )
    return "\n".join(results)
```

**Real OCR output from a Thai bank slip:**
```
transfer completed
27 Mar 26 15:30
นาย สมชาย ใจดี
MR. SOMCHAI JAIDEE
2,000.00 THB
ธนาคารกสิกรไทย
Fee 0.00
Ref. 2025032700001
```

**What Gemini does with this text (text-only, no image sent):**
```json
{
  "amount": 2000.00,
  "payee": "MR. SOMCHAI JAIDEE",
  "date": "27/03/2026",
  "category": "โอนเงิน",
  "note": null
}
```

**Performance optimizations:**
- Models pre-downloaded in Docker image (no first-request delay)
- Image resize 3000px → 800px = 3-4x faster OCR
- `paragraph=True` produces cleaner text for Gemini parsing
- `run_in_executor()` runs OCR in a thread pool (doesn't block async loop)

### The Two-Stage Pipeline: EasyOCR + Gemini

```
Stage 1: EasyOCR (local, free)          Stage 2: Gemini (remote, cheap)
┌─────────────────────────┐             ┌─────────────────────────┐
│  Input: JPEG bytes      │             │  Input: raw text string │
│  (500KB-2MB)            │             │  (~50-200 chars)        │
│                         │  raw text   │                         │
│  Process:               │────────────▶│  Process:               │
│  1. Resize to 800px     │             │  1. Parse date formats  │
│  2. CRAFT text detection│             │     (2-digit year,      │
│  3. CRNN text recognize │             │      Buddhist Era→CE)   │
│  4. Paragraph grouping  │             │  2. Extract amount      │
│                         │             │  3. Identify payee      │
│  Output: raw text       │             │  4. Auto-categorize     │
│  Cost: $0               │             │                         │
│  Time: 5-15s (CPU)      │             │  Output: structured JSON│
│  Privacy: image local   │             │  Cost: ~$0.0001         │
└─────────────────────────┘             │  Time: 1-2s             │
                                        └─────────────────────────┘
```

**Why two stages instead of sending image directly to Gemini Vision?**
1. **Cost** — Image tokens cost 10x more than text tokens
2. **Privacy** — The actual slip image stays on your machine
3. **Separation of concerns** — OCR reads pixels, Gemini understands meaning
4. **Thai date handling** — Gemini is much better at resolving ambiguous dates (Buddhist Era, 2-digit years, mixed Thai/English) than pure OCR

### Vector Embedding

Embedding converts text into numbers (vectors) that computers can compare for semantic meaning — not just keyword matching.

```
"500บาท ร้านอาหาร"    →  [0.12, -0.34, 0.56, ..., 0.78]  (3072 numbers)
"อาหาร 500 baht"      →  [0.11, -0.33, 0.55, ..., 0.77]  (very similar!)
"ค่าเดินทาง 100"      →  [0.89, 0.12, -0.45, ..., 0.23]  (very different)
```

**Why this matters:** Traditional keyword search for "food expenses" wouldn't find "ส้มตำ 500 บาท" because none of the words match. But vector search finds it because the embeddings are semantically close.

**How cosine similarity works:**
```
similarity = cos(angle between two vectors)
  = 1.0  → identical meaning
  = 0.0  → completely unrelated
  = -1.0 → opposite meaning

"restaurant 500"  vs  "food 500"     → similarity: 0.92 (very close)
"restaurant 500"  vs  "taxi 100"     → similarity: 0.31 (unrelated)
```

### pgvector

A PostgreSQL extension that adds vector data type and similarity search operators. This lets us store regular relational data AND vector embeddings in the same database.

```sql
-- Store a vector
INSERT INTO expenses (amount, payee, embedding)
VALUES (500, 'restaurant', '[0.12, -0.34, ...]');

-- Find 5 most similar expenses to a query vector
SELECT *, embedding <=> '[0.11, -0.33, ...]' AS distance
FROM expenses
WHERE line_user_id = 'Uxxxxx'
ORDER BY embedding <=> '[0.11, -0.33, ...]'  -- <=> is cosine distance
LIMIT 5;
```

**Why pgvector instead of Pinecone/Weaviate/Chroma?**
- No extra service to manage — it's just PostgreSQL
- SQL queries for analytics + vector search in one database
- Free, open-source, battle-tested
- Perfect for small-to-medium scale (our use case)

### Push vs Reply Messages (LINE API)

LINE provides two ways to send messages back to users:

| | Reply Message | Push Message |
|---|---|---|
| **Trigger** | Response to a webhook event | Can send anytime |
| **Token** | `replyToken` from event, expires in ~30s | Uses user's `userId` |
| **Cost** | Free (unlimited) | Free (1000 msgs/month on free plan) |
| **Problem** | If processing > 30s, token expires → silent failure | None |
| **Use case** | Simple, instant responses | Async processing results |

**Why this project uses Push Messages:**

```
Timeline of a slip processing request:

0s    LINE sends webhook event (includes replyToken)
0.1s  Webhook returns 200 OK
0.2s  Background task starts
0.3s  Image download (0.5-1s)
1s    Image resize (0.1s)
1.1s  EasyOCR processing (5-15s)
16s   Gemini text parsing (1-2s)
18s   Embedding generation (0.5s)
18.5s Database save (0.1s)
18.6s Send push message ← replyToken would have expired at 30s!
```

With Reply Message, any processing over 30s = user gets no response. Push Message has no time limit.

### Message Deduplication

**Problem:** LINE may re-deliver webhook events when:
- Your server restarts
- LINE doesn't receive 200 OK in time
- Network issues cause retries

Without dedup, the same slip image gets processed multiple times → duplicate expenses + wasted Gemini tokens.

**Solution — Two layers of protection:**

```
Layer 1: processed_messages table
┌─────────────────────────────────────────────┐
│  webhook arrives with message_id: "abc123"  │
│                                             │
│  SELECT FROM processed_messages             │
│  WHERE message_id = 'abc123';               │
│                                             │
│  ├── Found → SKIP (already processed)       │
│  │           Zero tokens spent              │
│  │                                          │
│  └── Not found → INSERT message_id          │
│                  → Process normally          │
└─────────────────────────────────────────────┘

Layer 2: UNIQUE constraint on expenses.line_message_id
  Even if Layer 1 fails (race condition), the database
  rejects duplicate inserts automatically.
```

### Background Processing (asyncio.create_task)

FastAPI runs on asyncio. We use `create_task` to run heavy processing without blocking the webhook response:

```python
# ❌ WRONG — webhook blocks until processing completes
# LINE timeout → retry → duplicate processing → token waste
@app.post("/webhook")
async def webhook():
    await process_image(event)  # 15-30 seconds!
    return "OK"  # too late, LINE already retried

# ✅ CORRECT — webhook returns instantly, work happens in background
@app.post("/webhook")
async def webhook():
    asyncio.create_task(process_image(event))  # fire and forget
    return "OK"  # LINE gets 200 in <100ms

# The background task runs independently:
async def process_image(event, user_id):
    image = await download_image(...)     # async HTTP
    ocr_text = await run_in_executor(     # sync OCR in thread pool
        None, extract_text, image
    )
    data = await parse_slip_text(ocr_text) # async Gemini API
    embedding = await embed_text(summary)  # async Gemini API
    await save_to_db(...)                  # async DB
    await push(user_id, result)            # async LINE API
```

**Why `run_in_executor` for EasyOCR?**
EasyOCR is synchronous (CPU-bound). Running it directly in an async function would block the entire event loop. `run_in_executor` moves it to a thread pool so other requests can still be processed.

---

## Module Deep Dive

### `app/services/ocr.py` — EasyOCR Service

| Function | Purpose |
|---|---|
| `get_reader()` | Singleton — initializes EasyOCR reader once with Thai+English models |
| `_resize_image(bytes)` | Downscales to 800px width using Pillow LANCZOS filter |
| `extract_text(bytes)` | Resize → OCR → join text lines. Called via `run_in_executor` |

**Key design decisions:**
- `gpu=False` — Docker doesn't have GPU access on Mac, CPU is the only option
- `MAX_WIDTH=800` — Sweet spot between OCR accuracy and speed
- `paragraph=True` — Groups scattered text into logical blocks
- `detail=0` — We only need text, not bounding box coordinates
- Models pre-downloaded in Dockerfile to avoid first-request delay

### `app/services/gemini.py` — Gemini API Client

| Function | Purpose | Model | Tokens |
|---|---|---|---|
| `parse_slip_text(ocr_text)` | Convert OCR text → structured JSON | Flash Lite | ~150 in, ~80 out |
| `detect_intent(text)` | Classify user message intent | Flash Lite | ~80 in, ~30 out |
| `embed_text(text)` | Generate 3072-dim vector | Embedding-001 | N/A |
| `chat_with_context(query, ctx)` | RAG answer generation | Flash Lite | ~200 in, ~150 out |

**Key design decisions:**
- `gemini-2.5-flash-lite` — No thinking mode, fastest response, cheapest
- `response_mime_type="application/json"` — Forces clean JSON output, no verbose explanation
- `temperature=0.0` for extraction/intent — Deterministic, consistent results
- `temperature=0.3` for chat — Slight creativity for natural conversation
- `max_output_tokens` capped per function — Prevents runaway responses
- Today's date injected into system prompts — AI knows current date

**Slip parsing prompt structure:**
```
System: "You are a Thai bank slip text parser. Respond in JSON only."

User: "Today is 27/03/2026.
From OCR text of a bank transfer slip, extract JSON:
{"amount":number, "payee":"string", "date":"DD/MM/YYYY", ...}

Date rules:
1) 2-digit year: 26 → 2026
2) Buddhist Era: 2569 → subtract 543 = 2026
3) English month: Mar → 03

OCR text:
transfer completed
27 Mar 26 15:30
MR. SOMCHAI JAIDEE
2,000.00 THB"
```

### `app/services/rag.py` — RAG Engine

| Function | Purpose |
|---|---|
| `retrieve_expenses(session, user_id, embedding, top_k)` | pgvector cosine search scoped to user |
| `compress_context(expenses)` | Convert records to pipe-delimited format |
| `answer_query(session, user_id, query)` | Full pipeline: embed → retrieve → compress → generate |

**Context compression example:**
```
# Before (JSON) — ~180 tokens:
[{"date":"27/03/2026","amount":500,"payee":"ส้มตำ","category":"อาหาร","note":null},
 {"date":"26/03/2026","amount":300,"payee":"ข้าวมันไก่","category":"อาหาร","note":null}]

# After (pipe-delimited) — ~70 tokens (60% savings):
วันที่|จำนวน|ร้าน|หมวด|หมายเหตุ
27/03/2026|500|ส้มตำ|อาหาร|-
26/03/2026|300|ข้าวมันไก่|อาหาร|-
```

### `app/services/analytics.py` — SQL Analytics

Pure SQL queries — no AI tokens used.

| Function | SQL Operation | Output |
|---|---|---|
| `get_monthly_summary()` | `SUM(amount)`, `COUNT(*)` filtered by `created_at` month | Total + count |
| `get_category_breakdown()` | `GROUP BY category`, `ORDER BY SUM DESC` | Category list with totals |
| `get_top_payees()` | `GROUP BY payee`, `ORDER BY SUM DESC LIMIT 5` | Top payees |
| `get_recent_expenses()` | `ORDER BY created_at DESC LIMIT 10` | Recent list |
| `get_total_all_time()` | `SUM(amount)`, `COUNT(*)` all records | Lifetime total |
| `delete_last_expense()` | `DELETE` most recent record | Deleted record |
| `format_monthly_summary()` | Python string formatting | Text with % bars |

**Key decision:** Monthly summaries use `created_at` (when you saved the expense) not the slip's printed date. "This month" means "expenses I recorded this month" regardless of when the transaction actually occurred.

### `app/main.py` — FastAPI Application

| Endpoint/Function | Purpose |
|---|---|
| `POST /webhook` | LINE webhook receiver — validates, deduplicates, dispatches |
| `GET /health` | Health check endpoint |
| `process_image()` | Background: download → OCR → parse → embed → save → push |
| `process_text()` | Background: intent → route to SQL or RAG → push |
| `push()` | Send LINE push message with error handling |
| `upsert_user()` | Fetch LINE profile → insert/update line_users |
| `handle_summary()` | SQL monthly summary with categories + top payees |
| `handle_category()` | SQL category breakdown with percentage bars |
| `handle_recent()` | SQL recent expenses list |
| `handle_delete()` | SQL delete most recent expense |

### `app/database.py` — Database Layer

Uses SQLAlchemy 2.0 async with asyncpg driver.

```python
# Connection pool — reuses connections for performance
engine = create_async_engine(DATABASE_URL, pool_size=5, max_overflow=5)

# Auto-setup on startup
async def init_db():
    await conn.execute("CREATE EXTENSION IF NOT EXISTS vector")  # enable pgvector
    await Base.metadata.create_all(...)  # create tables if not exist
```

### `app/config.py` — Configuration

Uses Pydantic Settings to load from `.env` file with validation:

| Setting | Default | Purpose |
|---|---|---|
| `line_channel_secret` | (required) | HMAC signature validation |
| `line_channel_access_token` | (required) | LINE API authentication |
| `gemini_api_key` | (required) | Gemini API authentication |
| `database_url` | `postgresql+asyncpg://bankbot:bankbot@db:5432/bankbot` | DB connection |
| `rag_top_k` | 5 | Number of records to retrieve for RAG |
| `embedding_dimension` | 3072 | gemini-embedding-001 output size |

---

## Token Optimization

### Strategy Summary

| # | Strategy | Implementation | Savings |
|---|---|---|---|
| 1 | **Local OCR** | EasyOCR reads text from images on your machine | ~1000 vision tokens saved per image |
| 2 | **Text-only parsing** | Send OCR text to Gemini, not the image | ~100 tokens vs ~1000+ for image |
| 3 | **JSON response mode** | `response_mime_type="application/json"` | No verbose AI explanation in output |
| 4 | **Capped output tokens** | `max_output_tokens` set per function | Prevents long/rambling responses |
| 5 | **SQL analytics** | Summaries/categories use SQL queries | 0 Gemini tokens for common queries |
| 6 | **Pipe-delimited context** | `date\|amount\|payee` instead of JSON | ~60% fewer RAG context tokens |
| 7 | **Top-k retrieval** | Only 5 most relevant records sent to AI | Bounded context window |
| 8 | **Intent routing** | Classify first, pick cheapest path | Many queries skip AI entirely |
| 9 | **Message dedup** | Skip duplicate LINE messages instantly | No tokens wasted on replays |
| 10 | **Short system prompts** | Thai prompts <50 tokens each | Minimal per-request overhead |

### Cost Per Request Type

| Action | Gemini Calls | Input Tokens | Output Tokens | Est. Cost |
|---|---|---|---|---|
| Send slip (OCR+parse+embed) | 2 | ~150 | ~80 | ~$0.0001 |
| AI question (RAG) | 3 | ~300 | ~150 | ~$0.0003 |
| Monthly summary (SQL) | 1 (intent) | ~80 | ~30 | ~$0.00005 |
| Category breakdown (SQL) | 1 (intent) | ~80 | ~30 | ~$0.00005 |
| Recent expenses (SQL) | 1 (intent) | ~80 | ~30 | ~$0.00005 |
| Help menu (static) | 1 (intent) | ~80 | ~30 | ~$0.00005 |

---

## Database Schema

### line_users
User profiles — fetched from LINE Profile API, updated on every interaction.

| Column | Type | Description |
|---|---|---|
| `line_user_id` | String(64) **PK** | LINE user ID (e.g. `Uea4efe68f...`) |
| `display_name` | String(256) | Display name from LINE profile |
| `picture_url` | Text | Profile picture URL |
| `updated_at` | DateTime(tz) | Auto-updated on every message |

### expenses
Expense records — one slip = one record. Core of the application.

| Column | Type | Description |
|---|---|---|
| `id` | Integer **PK** | Auto-increment |
| `line_user_id` | String(64) **INDEX** | Owner user (scopes all queries) |
| `line_message_id` | String(64) **UNIQUE** | LINE message ID (dedup constraint) |
| `amount` | Float | Transaction amount |
| `payee` | String(256) | Recipient name |
| `date` | String(32) | Date extracted from slip (DD/MM/YYYY) |
| `category` | String(64) | AI-assigned category |
| `note` | Text | Additional notes from slip |
| `raw_text` | Text | Compact summary used for embedding input |
| `embedding` | Vector(3072) | gemini-embedding-001 output vector |
| `created_at` | DateTime(tz) | When saved (used for monthly summaries) |

### processed_messages
Message deduplication table — prevents re-processing on LINE webhook replays.

| Column | Type | Description |
|---|---|---|
| `message_id` | String(64) **PK** | LINE message ID |
| `created_at` | DateTime(tz) | When first processed |

---

## Features

| Feature | User Input | Processing Path | Uses AI? |
|---|---|---|---|
| Record expense | Send slip image | OCR → Gemini Parse → Embed → Save | EasyOCR + Gemini |
| Monthly summary | "สรุปเดือนนี้" | Intent → SQL SUM/COUNT/GROUP BY | Intent only |
| Category breakdown | "แยกหมวด" | Intent → SQL GROUP BY category | Intent only |
| Recent expenses | "รายการล่าสุด" | Intent → SQL ORDER BY LIMIT 10 | Intent only |
| Delete last | "ลบรายการล่าสุด" | Intent → SQL DELETE | Intent only |
| AI analysis | "ควรประหยัดอะไร" | Intent → RAG pipeline | Full RAG |
| General chat | "สวัสดี" | Intent → RAG pipeline | Full RAG |
| Help menu | "ช่วย" | Intent → static text | Intent only |
| Welcome message | First interaction | Auto-detect new user | None |

**Auto-categorization options:**
อาหาร (food) | เครื่องดื่ม (drinks) | ช้อปปิ้ง (shopping) | เดินทาง (travel) | สาธารณูปโภค (utilities) | สุขภาพ (health) | บันเทิง (entertainment) | โอนเงิน (transfer) | อื่นๆ (other)

---

## Tech Stack

| Component | Technology | Version | Why this choice |
|---|---|---|---|
| Language | Python | 3.11 | Async support, AI ecosystem |
| Web Framework | FastAPI + Uvicorn | 0.115 | Async, background tasks, auto-docs |
| LINE SDK | line-bot-sdk | v3.14 | Official, async support |
| OCR Engine | EasyOCR | 1.7.2 | Free, Thai support, runs locally |
| Image Processing | Pillow | 11.1 | Image resize before OCR |
| LLM | Gemini 2.5 Flash Lite | latest | Fast, cheap, no thinking overhead |
| Embeddings | gemini-embedding-001 | latest | 3072-dim, good multilingual support |
| Database | PostgreSQL | 16 | Reliable, SQL analytics |
| Vector Search | pgvector | 0.3.6 | Vector search inside PostgreSQL |
| ORM | SQLAlchemy | 2.0 (async) | Async with asyncpg driver |
| DB Driver | asyncpg | 0.30 | Fastest async PostgreSQL driver |
| HTTP Client | httpx | 0.28 | Async HTTP for LINE image download |
| Config | pydantic-settings | 2.7 | Type-safe .env loading |
| Tunnel | ngrok | latest | Free HTTPS tunnel for webhooks |
| Container | Docker Compose | v2 | One-command multi-service deployment |

---

## Project Structure

```
bankbothbaby/
├── app/
│   ├── __init__.py
│   ├── config.py                # Pydantic settings loaded from .env
│   ├── database.py              # SQLAlchemy models + pgvector + init
│   ├── main.py                  # FastAPI app, webhook, routing, push
│   └── services/
│       ├── __init__.py
│       ├── ocr.py               # EasyOCR: singleton, resize, extract
│       ├── gemini.py            # Gemini: parse, intent, embed, chat
│       ├── rag.py               # RAG: retrieve, compress, generate
│       └── analytics.py         # SQL: summary, category, payees, delete
├── .env.example                 # Template — copy to .env and fill in
├── .gitignore                   # Ignores .env, __pycache__, .venv
├── requirements.txt             # Python dependencies (pinned versions)
├── Dockerfile                   # Python 3.11 + PyTorch CPU + EasyOCR
├── docker-compose.yml           # 3 services: app, db, ngrok
├── SETUP.md                     # Step-by-step setup guide (Thai)
└── README.md                    # This file
```

---

## Quick Start

```bash
# 1. Configure
cp .env.example .env
# Edit .env with your credentials (see SETUP.md for how to get them)

# 2. Build and run (first time takes 5-10 min to download dependencies)
docker-compose up --build

# 3. Get your public URL
# Open http://localhost:4040 → copy the https://xxx.ngrok-free.app URL

# 4. Set LINE webhook
# LINE Developers Console → Messaging API → Webhook URL
# Set to: https://xxx.ngrok-free.app/webhook
# Click Verify → should show "Success"
# Enable "Use webhook"

# 5. Test
# Send a bank slip photo to your bot on LINE
# Type "สรุปเดือนนี้" to see the summary
# Type "ช่วย" to see all available commands
```

See [SETUP.md](SETUP.md) for detailed step-by-step instructions with screenshots.

---

## Docker Services

| Service | Image | Ports | Description |
|---|---|---|---|
| `app` | Custom (Dockerfile) | 8009→8000 | FastAPI + EasyOCR + PyTorch CPU |
| `db` | pgvector/pgvector:pg16 | 5432 | PostgreSQL 16 with pgvector extension |
| `ngrok` | ngrok/ngrok:latest | 4040 (dashboard) | HTTPS tunnel for LINE webhooks |

**Data persistence:** PostgreSQL data stored in Docker volume `pgdata`. Survives container restarts. To reset all data: `docker-compose down -v`.

**First build:** Takes 5-10 minutes (downloads PyTorch CPU ~80MB, EasyOCR models ~100MB). Subsequent builds are cached and take seconds.

---

## Troubleshooting

| Problem | Cause | Solution |
|---|---|---|
| Bot doesn't respond | Webhook URL wrong or not verified | Check ngrok URL in LINE Console, click Verify |
| "ระบบ AI ไม่พร้อม" | Gemini API error (quota/key) | Check GEMINI_API_KEY in .env, check quota |
| "ไม่พบข้อความในรูป" | OCR couldn't read the image | Send a clearer, well-lit slip photo |
| Slow slip processing | EasyOCR on CPU in Docker | Normal (5-15s). Image resize helps |
| Duplicate expenses | LINE replaying old messages | Should be auto-handled by dedup. Check logs |
| ngrok URL changed | ngrok restarts = new URL | Update Webhook URL in LINE Console |
| Database errors | Schema mismatch | `docker-compose down -v && docker-compose up --build` |
| Bot shows wrong date | Buddhist Era / 2-digit year | Prompt includes date parsing rules, should auto-handle |

---

## Learning Resources

Topics covered in this project, with links for further study:

| Topic | Resource | What you'll learn |
|---|---|---|
| FastAPI | [fastapi.tiangolo.com](https://fastapi.tiangolo.com) | Async web framework, dependency injection |
| LINE Messaging API | [developers.line.biz](https://developers.line.biz) | Webhooks, push/reply, rich messages |
| EasyOCR | [github.com/JaidedAI/EasyOCR](https://github.com/JaidedAI/EasyOCR) | CRAFT + CRNN architecture, multilingual OCR |
| Gemini API | [ai.google.dev](https://ai.google.dev) | LLM, Vision, Embeddings, structured output |
| pgvector | [github.com/pgvector/pgvector](https://github.com/pgvector/pgvector) | Vector types, distance operators, indexing |
| RAG | [arxiv.org/abs/2005.11401](https://arxiv.org/abs/2005.11401) | The foundational RAG paper |
| Vector Embeddings | [platform.openai.com/docs/guides/embeddings](https://platform.openai.com/docs/guides/embeddings) | How embeddings work (concepts apply to any provider) |
| SQLAlchemy Async | [docs.sqlalchemy.org](https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html) | Async ORM patterns |
| Docker Compose | [docs.docker.com/compose](https://docs.docker.com/compose/) | Multi-container orchestration |
| asyncio | [docs.python.org/3/library/asyncio.html](https://docs.python.org/3/library/asyncio.html) | Python async/await, create_task, executors |

---

## License

MIT
