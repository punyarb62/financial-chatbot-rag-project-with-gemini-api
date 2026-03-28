from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy import Column, Integer, String, Float, DateTime, Text, func, text, UniqueConstraint
from pgvector.sqlalchemy import Vector

from app.config import get_settings

settings = get_settings()

engine = create_async_engine(settings.database_url, pool_size=5, max_overflow=5)
async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class LineUser(Base):
    __tablename__ = "line_users"

    line_user_id = Column(String(64), primary_key=True)
    display_name = Column(String(256), nullable=False)
    picture_url = Column(Text, nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class ProcessedMessage(Base):
    """Track processed LINE message IDs to prevent duplicate processing."""
    __tablename__ = "processed_messages"

    message_id = Column(String(64), primary_key=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class Expense(Base):
    __tablename__ = "expenses"

    id = Column(Integer, primary_key=True, autoincrement=True)
    line_user_id = Column(String(64), nullable=False, index=True)
    line_message_id = Column(String(64), nullable=True, unique=True)
    type = Column(String(16), nullable=False, default="expense")  # 'expense' | 'income'
    amount = Column(Float, nullable=False)
    payee = Column(String(256), nullable=True)
    date = Column(String(32), nullable=True)
    category = Column(String(64), nullable=True)
    note = Column(Text, nullable=True)
    raw_text = Column(Text, nullable=True)
    embedding = Column(Vector(3072), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class Budget(Base):
    __tablename__ = "budgets"

    id = Column(Integer, primary_key=True, autoincrement=True)
    line_user_id = Column(String(64), nullable=False)
    category = Column(String(64), nullable=False)  # category name or '_total' for overall
    monthly_limit = Column(Float, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("line_user_id", "category", name="uq_user_category"),
    )


async def init_db():
    async with engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.run_sync(Base.metadata.create_all)


async def get_session() -> AsyncSession:
    async with async_session() as session:
        yield session
