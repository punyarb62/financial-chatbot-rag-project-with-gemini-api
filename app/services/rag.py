"""RAG engine — retrieval + context compression for token efficiency."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import Expense
from app.services.gemini import embed_text, chat_with_context
from app.config import get_settings

settings = get_settings()


async def retrieve_expenses(
    session: AsyncSession, user_id: str, query_embedding: list[float], top_k: int = None
) -> list[Expense]:
    """Retrieve top-k most relevant transactions using cosine similarity."""
    k = top_k or settings.rag_top_k

    result = await session.execute(
        select(Expense)
        .where(Expense.line_user_id == user_id)
        .where(Expense.embedding.isnot(None))
        .order_by(Expense.embedding.cosine_distance(query_embedding))
        .limit(k)
    )
    return list(result.scalars().all())


def compress_context(expenses: list[Expense]) -> str:
    """Compress records into minimal context string."""
    if not expenses:
        return "ไม่พบข้อมูลค่าใช้จ่าย"

    lines = ["ประเภท|วันที่|จำนวน|ร้าน|หมวด|หมายเหตุ"]
    for e in expenses:
        tx_type = "รายรับ" if e.type == "income" else "รายจ่าย"
        lines.append(
            f"{tx_type}|{e.date or '-'}|{e.amount:.0f}|{e.payee or '-'}|{e.category or '-'}|{e.note or '-'}"
        )
    return "\n".join(lines)


async def answer_query(session: AsyncSession, user_id: str, query: str) -> str:
    """Full RAG pipeline: embed query -> retrieve -> compress -> generate answer."""
    query_embedding = await embed_text(query)
    expenses = await retrieve_expenses(session, user_id, query_embedding)
    context = compress_context(expenses)
    return await chat_with_context(query, context)
