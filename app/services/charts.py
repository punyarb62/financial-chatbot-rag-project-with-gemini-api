"""Chart generation — matplotlib, zero tokens."""

import io
import logging

import matplotlib
matplotlib.use("Agg")  # headless
import matplotlib.pyplot as plt
import matplotlib.font_manager as fm

logger = logging.getLogger(__name__)

# Try to use Thai font
THAI_FONTS = [
    "/usr/share/fonts/truetype/tlwg/Loma.ttf",
    "/usr/share/fonts/truetype/thai/Loma.ttf",
]

_font_prop = None
for f in THAI_FONTS:
    try:
        _font_prop = fm.FontProperties(fname=f)
        logger.info(f"Using Thai font: {f}")
        break
    except Exception:
        continue

if _font_prop is None:
    logger.warning("Thai font not found, charts may not display Thai text correctly")


def _apply_font(ax):
    """Apply Thai font to axis labels if available."""
    if _font_prop:
        for label in ax.get_xticklabels() + ax.get_yticklabels():
            label.set_fontproperties(_font_prop)


def generate_pie_chart(categories: list[dict]) -> bytes:
    """Generate category breakdown pie chart. Returns PNG bytes."""
    if not categories:
        return b""

    labels = [c["category"] for c in categories]
    sizes = [c["total"] for c in categories]
    colors = plt.cm.Set3.colors[:len(labels)]

    fig, ax = plt.subplots(figsize=(6, 6))
    wedges, texts, autotexts = ax.pie(
        sizes, labels=None, autopct="%1.0f%%", colors=colors, startangle=90
    )

    # Legend with Thai font
    if _font_prop:
        legend_labels = [f"{l}: {s:,.0f}฿" for l, s in zip(labels, sizes)]
        ax.legend(wedges, legend_labels, loc="lower center", bbox_to_anchor=(0.5, -0.15),
                  ncol=2, prop=_font_prop, fontsize=10)
        ax.set_title("แยกตามหมวดหมู่", fontproperties=_font_prop, fontsize=14, fontweight="bold")
    else:
        legend_labels = [f"{l}: {s:,.0f}" for l, s in zip(labels, sizes)]
        ax.legend(wedges, legend_labels, loc="lower center", bbox_to_anchor=(0.5, -0.15), ncol=2)
        ax.set_title("Category Breakdown", fontsize=14, fontweight="bold")

    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=120, bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


def generate_daily_bar_chart(daily_data: list[dict], month: int, year: int) -> bytes:
    """Generate daily spending bar chart. Returns PNG bytes."""
    if not daily_data:
        return b""

    days = [d["day"].split("-")[-1] for d in daily_data]  # extract day number
    amounts = [d["total"] for d in daily_data]

    fig, ax = plt.subplots(figsize=(10, 5))
    bars = ax.bar(days, amounts, color="#4CAF50", edgecolor="white")

    # Add value labels on bars
    for bar, amount in zip(bars, amounts):
        if amount > 0:
            ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 50,
                    f"{amount:,.0f}", ha="center", va="bottom", fontsize=7)

    ax.set_xlabel("Day" if not _font_prop else "วันที่", fontproperties=_font_prop)
    ax.set_ylabel("Amount (THB)" if not _font_prop else "จำนวน (บาท)", fontproperties=_font_prop)

    title = f"รายจ่ายรายวัน {month}/{year}" if _font_prop else f"Daily Spending {month}/{year}"
    ax.set_title(title, fontproperties=_font_prop, fontsize=14, fontweight="bold")

    _apply_font(ax)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=120, bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


def generate_income_expense_chart(income: float, expense: float, month: int, year: int) -> bytes:
    """Generate income vs expense comparison bar chart. Returns PNG bytes."""
    fig, ax = plt.subplots(figsize=(6, 5))

    labels = ["รายรับ", "รายจ่าย"] if _font_prop else ["Income", "Expense"]
    values = [income, expense]
    colors = ["#4CAF50", "#F44336"]

    bars = ax.bar(labels, values, color=colors, width=0.5, edgecolor="white")

    for bar, val in zip(bars, values):
        ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 100,
                f"{val:,.0f}฿", ha="center", va="bottom", fontsize=12,
                fontproperties=_font_prop)

    net = income - expense
    net_text = f"คงเหลือ: {'+' if net >= 0 else ''}{net:,.0f}฿" if _font_prop else f"Net: {net:,.0f}"
    ax.text(0.5, 0.95, net_text, transform=ax.transAxes, ha="center", fontsize=13,
            fontproperties=_font_prop, fontweight="bold",
            color="#4CAF50" if net >= 0 else "#F44336")

    title = f"รายรับ vs รายจ่าย {month}/{year}" if _font_prop else f"Income vs Expense {month}/{year}"
    ax.set_title(title, fontproperties=_font_prop, fontsize=14, fontweight="bold")

    for label in ax.get_xticklabels():
        if _font_prop:
            label.set_fontproperties(_font_prop)
        label.set_fontsize(12)

    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.set_ylabel("")

    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=120, bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()
