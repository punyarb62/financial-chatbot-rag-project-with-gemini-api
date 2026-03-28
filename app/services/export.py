"""CSV export service — pure SQL, zero tokens."""

import csv
import io


def generate_csv(transactions: list[dict]) -> str:
    """Generate CSV string from transaction list."""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Date", "Type", "Amount", "Payee", "Category", "Note"])
    for t in transactions:
        writer.writerow([t["date"], t["type"], t["amount"], t["payee"], t["category"], t["note"]])
    return output.getvalue()
