"""Smart financial insights — auto-generated, zero tokens.

Analyzes spending patterns and generates actionable insights
using pure SQL + Python logic. No AI needed.
"""

from datetime import datetime
from calendar import monthrange
from sqlalchemy import select, func, extract
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import Expense


async def generate_insights(session: AsyncSession, user_id: str) -> str:
    """Generate smart financial insights for the user. Pure SQL, zero tokens."""
    now = datetime.now()
    y, m = now.year, now.month
    days_in_month = monthrange(y, m)[1]
    day_of_month = now.day

    # Current month expenses
    result = await session.execute(
        select(
            func.coalesce(func.sum(Expense.amount), 0),
            func.count(Expense.id),
        )
        .where(Expense.line_user_id == user_id)
        .where(Expense.type == "expense")
        .where(extract("year", Expense.created_at) == y)
        .where(extract("month", Expense.created_at) == m)
    )
    total, count = result.one()
    total = float(total)

    if count == 0:
        return ""

    # Previous month
    prev_m = (m - 2) % 12 + 1
    prev_y = y if m > 1 else y - 1
    result = await session.execute(
        select(func.coalesce(func.sum(Expense.amount), 0))
        .where(Expense.line_user_id == user_id)
        .where(Expense.type == "expense")
        .where(extract("year", Expense.created_at) == prev_y)
        .where(extract("month", Expense.created_at) == prev_m)
    )
    prev_total = float(result.scalar())

    # Top category this month
    result = await session.execute(
        select(Expense.category, func.sum(Expense.amount).label("cat_total"))
        .where(Expense.line_user_id == user_id)
        .where(Expense.type == "expense")
        .where(extract("year", Expense.created_at) == y)
        .where(extract("month", Expense.created_at) == m)
        .group_by(Expense.category)
        .order_by(func.sum(Expense.amount).desc())
        .limit(1)
    )
    top_cat = result.one_or_none()

    # Largest single expense
    result = await session.execute(
        select(Expense.amount, Expense.payee, Expense.category)
        .where(Expense.line_user_id == user_id)
        .where(Expense.type == "expense")
        .where(extract("year", Expense.created_at) == y)
        .where(extract("month", Expense.created_at) == m)
        .order_by(Expense.amount.desc())
        .limit(1)
    )
    biggest = result.one_or_none()

    # Today's spending
    result = await session.execute(
        select(func.coalesce(func.sum(Expense.amount), 0))
        .where(Expense.line_user_id == user_id)
        .where(Expense.type == "expense")
        .where(func.date(Expense.created_at) == now.date())
    )
    today_total = float(result.scalar())

    # Build insights
    insights = []

    # Daily average & pace
    daily_avg = total / day_of_month if day_of_month > 0 else 0
    projected = daily_avg * days_in_month

    insights.append("🧠 วิเคราะห์การเงินอัตโนมัติ")
    insights.append("━━━━━━━━━━━━━━━━━━")

    # Spending pace
    if prev_total > 0:
        pace_pct = (total / prev_total * 100)
        days_pct = (day_of_month / days_in_month * 100)
        if pace_pct > days_pct + 10:
            insights.append(f"🔴 ใช้จ่ายเร็วกว่าเดือนที่แล้ว (ใช้ไป {pace_pct:.0f}% ของเดือนก่อน ผ่านมาแค่ {days_pct:.0f}% ของเดือน)")
        elif pace_pct < days_pct - 10:
            insights.append(f"🟢 ใช้จ่ายน้อยกว่าเดือนที่แล้ว ดีมาก! ({pace_pct:.0f}% vs {days_pct:.0f}% ของเดือน)")
        else:
            insights.append(f"🟡 ใช้จ่ายใกล้เคียงเดือนที่แล้ว ({pace_pct:.0f}%)")

    # Projected spending
    insights.append(f"\n📈 คาดว่าเดือนนี้จะใช้: {projected:,.0f} บาท")
    insights.append(f"   (เฉลี่ย {daily_avg:,.0f} บาท/วัน)")

    # Top category
    if top_cat:
        cat_name, cat_total = top_cat
        cat_pct = (float(cat_total) / total * 100)
        insights.append(f"\n🏆 ใช้มากสุด: {cat_name or 'อื่นๆ'} ({float(cat_total):,.0f}฿ = {cat_pct:.0f}%)")

    # Biggest expense
    if biggest:
        insights.append(f"💎 รายการใหญ่สุด: {float(biggest.amount):,.0f}฿ ({biggest.payee or '-'}, {biggest.category or '-'})")

    # Today
    if today_total > 0:
        insights.append(f"\n📅 วันนี้ใช้ไป: {today_total:,.0f} บาท")
        if daily_avg > 0:
            if today_total > daily_avg * 1.5:
                insights.append(f"   ⚠️ มากกว่าค่าเฉลี่ย {((today_total/daily_avg - 1) * 100):.0f}%")
            elif today_total < daily_avg * 0.5:
                insights.append(f"   ✅ ประหยัดกว่าปกติ!")

    # Spending score (0-100)
    score = _calculate_score(total, prev_total, day_of_month, days_in_month)
    insights.append(f"\n{'━' * 18}")
    insights.append(f"💯 คะแนนการเงิน: {score}/100 {_score_emoji(score)}")
    insights.append(f"   {_score_message(score)}")

    return "\n".join(insights)


def _calculate_score(total: float, prev_total: float, day: int, days_in_month: int) -> int:
    """Calculate a financial health score 0-100."""
    if prev_total == 0:
        return 75  # no previous data, neutral

    # How much of last month's total have we spent so far?
    pace = total / prev_total if prev_total > 0 else 1
    # What fraction of the month has passed?
    month_progress = day / days_in_month

    # Ideal: pace should be <= month_progress
    ratio = pace / month_progress if month_progress > 0 else 1

    if ratio <= 0.7:
        score = 95
    elif ratio <= 0.9:
        score = 85
    elif ratio <= 1.0:
        score = 75
    elif ratio <= 1.1:
        score = 65
    elif ratio <= 1.3:
        score = 50
    else:
        score = 35

    return min(100, max(0, score))


def _score_emoji(score: int) -> str:
    if score >= 85:
        return "🌟"
    elif score >= 70:
        return "👍"
    elif score >= 50:
        return "😐"
    else:
        return "😰"


def _score_message(score: int) -> str:
    if score >= 85:
        return "ยอดเยี่ยม! การเงินดีมาก"
    elif score >= 70:
        return "ดี! ยังอยู่ในเกณฑ์ปกติ"
    elif score >= 50:
        return "ระวัง! ใช้จ่ายเริ่มเยอะ"
    else:
        return "อันตราย! ต้องลดค่าใช้จ่ายด่วน"


async def get_streak(session: AsyncSession, user_id: str) -> dict:
    """Calculate recording streak — consecutive days with at least 1 record."""
    result = await session.execute(
        select(func.date(Expense.created_at).label("day"))
        .where(Expense.line_user_id == user_id)
        .group_by(func.date(Expense.created_at))
        .order_by(func.date(Expense.created_at).desc())
    )
    days = [r.day for r in result.all()]

    if not days:
        return {"streak": 0, "total_days": 0}

    streak = 0
    today = datetime.now().date()
    for i, day in enumerate(days):
        expected = today if i == 0 else days[i - 1]
        diff = (expected - day).days if i == 0 else (days[i - 1] - day).days
        if diff <= 1:
            streak += 1
        else:
            break

    return {"streak": streak, "total_days": len(days)}
