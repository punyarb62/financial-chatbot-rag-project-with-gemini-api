"""SQL-based analytics — fast, no tokens needed.

Uses created_at for monthly queries. Filters by type (expense/income).
"""

from datetime import datetime
from calendar import monthrange
from sqlalchemy import select, func, extract, delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import Expense, Budget


def _month_filter(query, user_id: str, year: int = None, month: int = None, tx_type: str = None):
    """Apply user + month/year + optional type filter based on created_at."""
    now = datetime.now()
    y = year or now.year
    m = month or now.month

    query = (
        query
        .where(Expense.line_user_id == user_id)
        .where(extract("year", Expense.created_at) == y)
        .where(extract("month", Expense.created_at) == m)
    )
    if tx_type:
        query = query.where(Expense.type == tx_type)
    return query, m, y


# --- Monthly Summaries ---

async def get_monthly_summary(session: AsyncSession, user_id: str, year: int = None, month: int = None) -> dict:
    """Get total spending (expenses only) for a given month."""
    query = select(
        func.coalesce(func.sum(Expense.amount), 0).label("total"),
        func.count(Expense.id).label("count"),
    )
    query, m, y = _month_filter(query, user_id, year, month, tx_type="expense")
    result = await session.execute(query)
    row = result.one()
    return {"total": float(row.total), "count": int(row.count), "month": m, "year": y}


async def get_monthly_income(session: AsyncSession, user_id: str, year: int = None, month: int = None) -> dict:
    """Get total income for a given month."""
    query = select(
        func.coalesce(func.sum(Expense.amount), 0).label("total"),
        func.count(Expense.id).label("count"),
    )
    query, m, y = _month_filter(query, user_id, year, month, tx_type="income")
    result = await session.execute(query)
    row = result.one()
    return {"total": float(row.total), "count": int(row.count), "month": m, "year": y}


async def get_balance(session: AsyncSession, user_id: str, year: int = None, month: int = None) -> dict:
    """Get income - expense balance for a month."""
    income = await get_monthly_income(session, user_id, year, month)
    expense = await get_monthly_summary(session, user_id, year, month)
    return {
        "income_total": income["total"],
        "income_count": income["count"],
        "expense_total": expense["total"],
        "expense_count": expense["count"],
        "net": income["total"] - expense["total"],
        "month": income["month"],
        "year": income["year"],
    }


async def get_category_breakdown(session: AsyncSession, user_id: str, year: int = None, month: int = None) -> list[dict]:
    """Get spending breakdown by category (expenses only)."""
    query = (
        select(
            Expense.category,
            func.sum(Expense.amount).label("total"),
            func.count(Expense.id).label("count"),
        )
        .group_by(Expense.category)
        .order_by(func.sum(Expense.amount).desc())
    )
    query, m, y = _month_filter(query, user_id, year, month, tx_type="expense")
    result = await session.execute(query)
    return [{"category": r.category or "อื่นๆ", "total": float(r.total), "count": int(r.count)} for r in result.all()]


async def get_top_payees(session: AsyncSession, user_id: str, limit: int = 5, year: int = None, month: int = None) -> list[dict]:
    """Get top payees by total amount (expenses only)."""
    query = (
        select(
            Expense.payee,
            func.sum(Expense.amount).label("total"),
            func.count(Expense.id).label("count"),
        )
        .group_by(Expense.payee)
        .order_by(func.sum(Expense.amount).desc())
        .limit(limit)
    )
    query, m, y = _month_filter(query, user_id, year, month, tx_type="expense")
    result = await session.execute(query)
    return [{"payee": r.payee or "ไม่ระบุ", "total": float(r.total), "count": int(r.count)} for r in result.all()]


async def get_recent_expenses(session: AsyncSession, user_id: str, limit: int = 10) -> list[dict]:
    """Get most recent transactions (both expense and income)."""
    result = await session.execute(
        select(Expense)
        .where(Expense.line_user_id == user_id)
        .order_by(Expense.created_at.desc())
        .limit(limit)
    )
    return [
        {
            "id": e.id,
            "type": e.type,
            "amount": e.amount,
            "payee": e.payee or "ไม่ระบุ",
            "date": e.date or "-",
            "category": e.category or "อื่นๆ",
        }
        for e in result.scalars().all()
    ]


async def get_total_all_time(session: AsyncSession, user_id: str) -> dict:
    """Get all-time totals for both income and expenses."""
    exp_result = await session.execute(
        select(
            func.coalesce(func.sum(Expense.amount), 0).label("total"),
            func.count(Expense.id).label("count"),
        )
        .where(Expense.line_user_id == user_id)
        .where(Expense.type == "expense")
    )
    exp = exp_result.one()

    inc_result = await session.execute(
        select(
            func.coalesce(func.sum(Expense.amount), 0).label("total"),
            func.count(Expense.id).label("count"),
        )
        .where(Expense.line_user_id == user_id)
        .where(Expense.type == "income")
    )
    inc = inc_result.one()

    return {
        "expense_total": float(exp.total),
        "expense_count": int(exp.count),
        "income_total": float(inc.total),
        "income_count": int(inc.count),
        "net": float(inc.total) - float(exp.total),
    }


async def delete_last_expense(session: AsyncSession, user_id: str) -> dict | None:
    """Delete the most recent transaction."""
    result = await session.execute(
        select(Expense)
        .where(Expense.line_user_id == user_id)
        .order_by(Expense.created_at.desc())
        .limit(1)
    )
    expense = result.scalar_one_or_none()
    if not expense:
        return None

    data = {"type": expense.type, "amount": expense.amount, "payee": expense.payee, "date": expense.date}
    await session.delete(expense)
    await session.commit()
    return data


# --- Budget ---

async def set_budget(session: AsyncSession, user_id: str, category: str, amount: float):
    """Set or update monthly budget for a category. Use '_total' for overall."""
    existing = await session.execute(
        select(Budget)
        .where(Budget.line_user_id == user_id)
        .where(Budget.category == category)
    )
    budget = existing.scalar_one_or_none()
    if budget:
        budget.monthly_limit = amount
    else:
        session.add(Budget(line_user_id=user_id, category=category, monthly_limit=amount))
    await session.commit()


async def get_budget_status(session: AsyncSession, user_id: str) -> dict:
    """Get all budgets with current spending."""
    now = datetime.now()
    days_in_month = monthrange(now.year, now.month)[1]
    days_remaining = days_in_month - now.day + 1

    # Get all budgets for user
    result = await session.execute(
        select(Budget).where(Budget.line_user_id == user_id)
    )
    budgets = result.scalars().all()

    if not budgets:
        return {"has_budgets": False}

    # Get current month expense total
    expense_summary = await get_monthly_summary(session, user_id)
    categories = await get_category_breakdown(session, user_id)
    cat_map = {c["category"]: c["total"] for c in categories}

    items = []
    for b in budgets:
        if b.category == "_total":
            spent = expense_summary["total"]
        else:
            spent = cat_map.get(b.category, 0)

        pct = (spent / b.monthly_limit * 100) if b.monthly_limit > 0 else 0
        remaining = b.monthly_limit - spent
        daily_recommended = remaining / days_remaining if days_remaining > 0 else 0

        items.append({
            "category": b.category,
            "limit": b.monthly_limit,
            "spent": spent,
            "remaining": remaining,
            "pct": pct,
            "daily_recommended": max(0, daily_recommended),
        })

    return {
        "has_budgets": True,
        "items": items,
        "days_remaining": days_remaining,
        "month": now.month,
        "year": now.year,
    }


async def check_budget_alert(session: AsyncSession, user_id: str) -> str | None:
    """Check if any budget is over 80% or 100%. Returns alert text or None."""
    status = await get_budget_status(session, user_id)
    if not status["has_budgets"]:
        return None

    alerts = []
    for item in status["items"]:
        name = "งบรวม" if item["category"] == "_total" else f"งบ{item['category']}"
        if item["pct"] >= 100:
            alerts.append(f"🚨 {name} เกินงบแล้ว! ({item['spent']:,.0f}/{item['limit']:,.0f})")
        elif item["pct"] >= 80:
            alerts.append(f"⚠️ {name} ใช้ไป {item['pct']:.0f}% แล้ว ({item['spent']:,.0f}/{item['limit']:,.0f})")

    return "\n".join(alerts) if alerts else None


# --- Chart Data ---

async def get_daily_spending(session: AsyncSession, user_id: str, year: int = None, month: int = None) -> list[dict]:
    """Get daily spending totals for chart generation."""
    now = datetime.now()
    y = year or now.year
    m = month or now.month

    result = await session.execute(
        select(
            func.date(Expense.created_at).label("day"),
            func.sum(Expense.amount).label("total"),
        )
        .where(Expense.line_user_id == user_id)
        .where(Expense.type == "expense")
        .where(extract("year", Expense.created_at) == y)
        .where(extract("month", Expense.created_at) == m)
        .group_by(func.date(Expense.created_at))
        .order_by(func.date(Expense.created_at))
    )
    return [{"day": str(r.day), "total": float(r.total)} for r in result.all()]


async def get_all_transactions(session: AsyncSession, user_id: str, year: int = None, month: int = None) -> list[dict]:
    """Get all transactions for CSV export."""
    now = datetime.now()
    y = year or now.year
    m = month or now.month

    result = await session.execute(
        select(Expense)
        .where(Expense.line_user_id == user_id)
        .where(extract("year", Expense.created_at) == y)
        .where(extract("month", Expense.created_at) == m)
        .order_by(Expense.created_at.asc())
    )
    return [
        {
            "date": e.date or "-",
            "type": e.type,
            "amount": e.amount,
            "payee": e.payee or "-",
            "category": e.category or "-",
            "note": e.note or "-",
        }
        for e in result.scalars().all()
    ]


# --- Formatters ---

def format_monthly_summary(summary: dict, categories: list[dict], top_payees: list[dict], prev_summary: dict = None) -> str:
    lines = []
    lines.append(f"📊 สรุปเดือน {summary['month']}/{summary['year']}")
    lines.append(f"💰 ใช้ไปทั้งหมด {summary['total']:,.0f} บาท ({summary['count']} รายการ)")

    if prev_summary and prev_summary["total"] > 0:
        diff = summary["total"] - prev_summary["total"]
        pct = (diff / prev_summary["total"] * 100)
        arrow = "📈" if diff > 0 else "📉"
        lines.append(f"{arrow} เทียบเดือนก่อน: {'+' if diff > 0 else ''}{diff:,.0f} บาท ({pct:+.0f}%)")

    if categories:
        lines.append("")
        lines.append("📂 แยกตามหมวด:")
        for c in categories:
            pct = (c['total'] / summary['total'] * 100) if summary['total'] > 0 else 0
            bar = "█" * max(1, int(pct / 10))
            lines.append(f"  {c['category']}: {c['total']:,.0f}฿ ({c['count']}รายการ) {bar} {pct:.0f}%")

    if top_payees:
        lines.append("")
        lines.append("🏪 จ่ายให้ใครมากสุด:")
        for i, p in enumerate(top_payees[:3], 1):
            lines.append(f"  {i}. {p['payee']}: {p['total']:,.0f}฿ ({p['count']}ครั้ง)")

    return "\n".join(lines)


def format_recent_expenses(expenses: list[dict]) -> str:
    if not expenses:
        return "ยังไม่มีรายการ"

    lines = ["📋 รายการล่าสุด:"]
    for e in expenses:
        icon = "📈" if e["type"] == "income" else "📉"
        lines.append(f"  {icon} {e['date']} | {e['amount']:,.0f}฿ | {e['payee']} [{e['category']}]")
    return "\n".join(lines)


def format_balance(balance: dict) -> str:
    lines = [
        f"💰 รายรับ-รายจ่าย เดือน {balance['month']}/{balance['year']}",
        "━━━━━━━━━━━━━━━━━━",
        f"📈 รายรับ: {balance['income_total']:,.0f} บาท ({balance['income_count']} รายการ)",
        f"📉 รายจ่าย: {balance['expense_total']:,.0f} บาท ({balance['expense_count']} รายการ)",
        "━━━━━━━━━━━━━━━━━━",
    ]
    net = balance["net"]
    if net >= 0:
        lines.append(f"💵 คงเหลือ: +{net:,.0f} บาท")
    else:
        lines.append(f"💸 ขาดดุล: {net:,.0f} บาท")
    return "\n".join(lines)


def format_budget_status(status: dict) -> str:
    if not status["has_budgets"]:
        return "ยังไม่ได้ตั้งงบ\nพิมพ์ 'ตั้งงบ 20000' เพื่อตั้งงบรายเดือน"

    lines = [
        f"📊 สถานะงบเดือน {status['month']}/{status['year']}",
        f"(เหลืออีก {status['days_remaining']} วัน)",
        "━━━━━━━━━━━━━━━━━━",
    ]

    for item in status["items"]:
        name = "งบรวม" if item["category"] == "_total" else f"งบ{item['category']}"
        pct = min(item["pct"], 100)
        filled = int(pct / 5)
        bar = "█" * filled + "░" * (20 - filled)

        if item["pct"] >= 100:
            emoji = "🚨"
        elif item["pct"] >= 80:
            emoji = "⚠️"
        else:
            emoji = "✅"

        lines.append(f"\n{emoji} {name}: {item['limit']:,.0f} บาท")
        lines.append(f"  ใช้แล้ว: {item['spent']:,.0f} บาท ({item['pct']:.0f}%)")
        lines.append(f"  {bar}")
        if item["remaining"] > 0:
            lines.append(f"  เหลือ: {item['remaining']:,.0f} บาท (แนะนำ {item['daily_recommended']:,.0f}/วัน)")
        else:
            lines.append(f"  เกินงบ: {abs(item['remaining']):,.0f} บาท")

    return "\n".join(lines)
