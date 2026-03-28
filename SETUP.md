# Setup Guide - BankBothBaby LINE Bot

ทำตามทีละขั้นตอนเลยนะ ง่ายมาก!

---

## ขั้นตอนที่ 1: สมัครบัญชีที่ต้องใช้

### 1.1 สมัคร LINE Developers

- [ ] เข้าไปที่ https://developers.line.biz/
- [ ] กด **Log in** ด้วย LINE account ของเรา
- [ ] กด **Create a new provider** ตั้งชื่ออะไรก็ได้ เช่น `MyBot`
- [ ] กด **Create a Messaging API channel**
  - Channel name: `BankBothBaby` (หรือชื่ออะไรก็ได้)
  - Channel description: อะไรก็ได้
  - Category: เลือกอะไรก็ได้
  - กด **Create**
- [ ] เข้าไปที่แท็บ **Messaging API**
  - เลื่อนลงล่าง กด **Issue** ที่ Channel access token → **คัดลอกเก็บไว้**
- [ ] เข้าไปที่แท็บ **Basic settings**
  - คัดลอก **Channel secret** → **คัดลอกเก็บไว้**

> **สำคัญ:** Bot จะดึงชื่อและรูปโปรไฟล์ LINE ของผู้ใช้แต่ละคนมาเก็บในฐานข้อมูลอัตโนมัติ ข้อมูลของแต่ละคนจะแยกกันเรียบร้อย ไม่ต้องตั้งค่าอะไรเพิ่ม

### 1.2 สมัคร Gemini API Key

- [ ] เข้าไปที่ https://aistudio.google.com/apikey
- [ ] Log in ด้วย Google account
- [ ] กด **Create API Key**
- [ ] **คัดลอก API Key เก็บไว้**

### 1.3 สมัคร ngrok

- [ ] เข้าไปที่ https://ngrok.com/
- [ ] กด **Sign up** สมัครฟรี
- [ ] เข้า Dashboard → เมนูซ้าย **Your Authtoken**
- [ ] **คัดลอก Authtoken เก็บไว้**

---

## ขั้นตอนที่ 2: ตั้งค่าไฟล์ .env

- [ ] เปิด Terminal แล้วเข้าไปที่โฟลเดอร์โปรเจกต์

```bash
cd /Users/poonsmac/ppoonzn/hobby/bankbothbaby
```

- [ ] คัดลอกไฟล์ตัวอย่าง

```bash
cp .env.example .env
```

- [ ] เปิดไฟล์ `.env` แล้วใส่ค่าที่คัดลอกมา

```env
LINE_CHANNEL_SECRET=ใส่_channel_secret_ตรงนี้
LINE_CHANNEL_ACCESS_TOKEN=ใส่_access_token_ตรงนี้

GEMINI_API_KEY=ใส่_gemini_api_key_ตรงนี้

DATABASE_URL=postgresql+asyncpg://bankbot:bankbot@db:5432/bankbot
POSTGRES_USER=bankbot
POSTGRES_PASSWORD=bankbot
POSTGRES_DB=bankbot

NGROK_AUTHTOKEN=ใส่_ngrok_authtoken_ตรงนี้
```

> **หมายเหตุ:** ค่า `DATABASE_URL`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` ใช้ค่า default ได้เลย ไม่ต้องเปลี่ยนอะไร เปลี่ยนเฉพาะเมื่อต้องการตั้งรหัสผ่านเอง

- [ ] บันทึกไฟล์

---

## ขั้นตอนที่ 3: ติดตั้ง Docker

> ถ้ามี Docker อยู่แล้ว ข้ามไปขั้นตอนที่ 4 ได้เลย

- [ ] เข้าไปที่ https://www.docker.com/products/docker-desktop/
- [ ] ดาวน์โหลด Docker Desktop สำหรับ Mac
- [ ] ติดตั้งและเปิดโปรแกรม Docker Desktop
- [ ] รอจนไอคอน Docker ด้านบนจอเป็นสีเขียว (แปลว่าพร้อมใช้งาน)

---

## ขั้นตอนที่ 4: รัน!

- [ ] เปิด Terminal แล้วรันคำสั่งนี้

```bash
cd /Users/poonsmac/ppoonzn/hobby/bankbothbaby
docker-compose up --build
```

- [ ] รอจนเห็นข้อความประมาณว่า `Uvicorn running on http://0.0.0.0:8000`
- [ ] เปิดเบราว์เซอร์ไปที่ http://localhost:8000/health → ต้องเห็น `{"status":"ok"}`

> **ระบบจะสร้างฐานข้อมูลอัตโนมัติ** ตอนรันครั้งแรก ทั้งตาราง `line_users` (เก็บข้อมูลผู้ใช้) และ `expenses` (เก็บค่าใช้จ่าย) พร้อม pgvector extension

---

## ขั้นตอนที่ 5: เอา URL ไปใส่ LINE

- [ ] เปิดเบราว์เซอร์ไปที่ http://localhost:4040
- [ ] จะเห็น URL หน้าตาแบบนี้ `https://xxxx-xxxx.ngrok-free.app` → **คัดลอกไว้**
- [ ] กลับไปที่ LINE Developers Console https://developers.line.biz/
- [ ] เข้า channel ของเรา → แท็บ **Messaging API**
- [ ] เลื่อนหา **Webhook URL** → กด **Edit**
- [ ] ใส่ URL: `https://xxxx-xxxx.ngrok-free.app/webhook` (เอา URL จาก ngrok มาต่อด้วย `/webhook`)
- [ ] กด **Update**
- [ ] กด **Verify** → ต้องเห็น **Success**
- [ ] เปิด **Use webhook** ให้เป็นสีเขียว

---

## ขั้นตอนที่ 6: ทดสอบ

- [ ] เปิด LINE บนมือถือ
- [ ] แอด Bot เป็นเพื่อน (สแกน QR Code ในหน้า Messaging API)
- [ ] **ส่งรูปสลิปโอนเงิน** → Bot จะตอบกลับพร้อมชื่อของเรา เช่น `คุณสมชาย บันทึกยอด 500 บาท ให้ร้าน ...`
- [ ] **พิมพ์ถามเป็นข้อความ** เช่น `เดือนนี้ใช้ไปเท่าไหร่` → Bot จะตอบจากข้อมูลที่บันทึกไว้ (เฉพาะของเราเท่านั้น)
- [ ] **ลองให้เพื่อนแอด Bot ด้วย** → ข้อมูลจะแยกกันคนละชุด ไม่ปนกัน

---

## ระบบแยกผู้ใช้ทำงานยังไง?

Bot จัดการผู้ใช้แต่ละคนแยกกันอัตโนมัติ:

1. **ทุกครั้งที่มีข้อความเข้า** → Bot ดึงโปรไฟล์ LINE (ชื่อ + รูป) มาเก็บ/อัปเดตในตาราง `line_users`
2. **ค่าใช้จ่ายทุกรายการ** → ผูกกับ `line_user_id` ของผู้ส่ง
3. **ถาม-ตอบ RAG** → ค้นหาเฉพาะข้อมูลของผู้ใช้คนนั้น ไม่เห็นข้อมูลคนอื่น
4. **เปลี่ยนชื่อ LINE** → Bot อัปเดตชื่อใหม่อัตโนมัติในครั้งถัดไปที่ส่งข้อความ

| ข้อมูลที่เก็บต่อผู้ใช้ | ตัวอย่าง |
|---|---|
| LINE User ID | `U1234567890abcdef...` |
| ชื่อที่แสดง | `สมชาย` |
| รูปโปรไฟล์ | URL รูปจาก LINE |
| ค่าใช้จ่ายทั้งหมด | แยกตาม user ID |

---

## วิธีปิด

```bash
# กด Ctrl+C ใน Terminal ที่รัน docker-compose
# หรือรันคำสั่งนี้
docker-compose down
```

> **ข้อมูลไม่หาย** — ฐานข้อมูลเก็บใน Docker volume ปิดแล้วเปิดใหม่ข้อมูลยังอยู่ครบ

---

## รีเซ็ตข้อมูลทั้งหมด

ถ้าอยากเริ่มใหม่จากศูนย์ ลบ volume ทิ้ง:

```bash
docker-compose down -v
docker-compose up --build
```

> **คำเตือน:** คำสั่งนี้จะลบข้อมูลผู้ใช้และค่าใช้จ่ายทั้งหมดถาวร

---

## มีปัญหา?

| ปัญหา | วิธีแก้ |
|---|---|
| `docker-compose up` แล้ว error | ตรวจสอบว่า Docker Desktop เปิดอยู่ |
| Bot ไม่ตอบ | ตรวจสอบว่า Webhook URL ถูกต้อง และ Verify ผ่าน |
| อ่านสลิปไม่ได้ | ลองส่งรูปที่ชัดกว่านี้ หรือตรวจสอบ GEMINI_API_KEY |
| ngrok URL เปลี่ยน | ทุกครั้งที่ restart จะได้ URL ใหม่ ต้องไปอัปเดตใน LINE Console |
| Database error | ลอง `docker-compose down -v` แล้ว `docker-compose up --build` ใหม่ |
| Bot ตอบชื่อผิด/ไม่มีชื่อ | ตรวจสอบว่า Channel access token มีสิทธิ์ดึง profile (ปกติมีอยู่แล้ว) |
| ข้อมูลปนกันระหว่างผู้ใช้ | ไม่ควรเกิด — ตรวจสอบ log ว่า `line_user_id` ถูกต้อง |
