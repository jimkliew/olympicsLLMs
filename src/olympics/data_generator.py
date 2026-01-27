"""Generate test financial CSV data for the competition."""
import csv
import random
from datetime import datetime, timedelta
from pathlib import Path


SECTORS = [
    "Technology", "Healthcare", "Finance", "Energy", "Consumer Goods",
    "Industrial", "Materials", "Utilities", "Real Estate", "Communications"
]

COMPANIES = [
    ("AAPL", "Apple Inc"),
    ("MSFT", "Microsoft Corporation"),
    ("GOOGL", "Alphabet Inc"),
    ("AMZN", "Amazon.com Inc"),
    ("NVDA", "NVIDIA Corporation"),
    ("META", "Meta Platforms Inc"),
    ("TSLA", "Tesla Inc"),
    ("JPM", "JPMorgan Chase & Co"),
    ("JNJ", "Johnson & Johnson"),
    ("V", "Visa Inc"),
    ("PG", "Procter & Gamble Co"),
    ("UNH", "UnitedHealth Group Inc"),
    ("HD", "Home Depot Inc"),
    ("MA", "Mastercard Inc"),
    ("DIS", "Walt Disney Co"),
    ("PYPL", "PayPal Holdings Inc"),
    ("NFLX", "Netflix Inc"),
    ("ADBE", "Adobe Inc"),
    ("CRM", "Salesforce Inc"),
    ("INTC", "Intel Corporation"),
]


def generate_financial_csv(output_path: Path, num_rows: int = 100, seed: int = 42) -> Path:
    """Generate a financial CSV with realistic-looking data.

    Args:
        output_path: Path where the CSV will be saved
        num_rows: Number of data rows to generate
        seed: Random seed for reproducibility

    Returns:
        Path to the generated CSV file
    """
    random.seed(seed)

    # Generate dates starting from a fixed date
    start_date = datetime(2024, 1, 1)

    rows = []
    for i in range(num_rows):
        # Pick a company
        ticker, company_name = random.choice(COMPANIES)

        # Generate date (spread across the year)
        date = start_date + timedelta(days=random.randint(0, 364))

        # Generate financial data
        base_price = random.uniform(50.0, 500.0)
        price = round(base_price, 2)
        volume = random.randint(100000, 50000000)
        sector = random.choice(SECTORS)
        change_percent = round(random.uniform(-10.0, 10.0), 2)

        rows.append({
            "date": date.strftime("%Y-%m-%d"),
            "ticker": ticker,
            "company_name": company_name,
            "price": price,
            "volume": volume,
            "sector": sector,
            "change_percent": change_percent,
        })

    # Sort by date for realism
    rows.sort(key=lambda x: x["date"])

    # Write CSV
    output_path.parent.mkdir(parents=True, exist_ok=True)

    fieldnames = ["date", "ticker", "company_name", "price", "volume", "sector", "change_percent"]

    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    return output_path


if __name__ == "__main__":
    # Test the generator
    test_path = Path("test_financial_data.csv")
    generate_financial_csv(test_path, num_rows=10)
    print(f"Generated test CSV at: {test_path}")

    # Print first few rows
    with open(test_path) as f:
        for i, line in enumerate(f):
            print(line.strip())
            if i >= 5:
                break
