"""Nightly sales pipeline: store files -> one table of revenue per category, in euros."""
import csv
import json
import sqlite3
from pathlib import Path

CHECK_TOLERANCE = 0.01


def log(level: str, step: str, message: str) -> None:
    print(f"{level} {step}: {message}", flush=True)


def read_csv(path: Path) -> list[dict]:
    with open(path, newline="") as handle:
        return list(csv.DictReader(handle))


def parse_row(store: str, row: dict) -> dict | None:
    """Return a typed order, or None if the row breaks the rules."""
    try:
        quantity, price = int(row["quantity"]), float(row["unit_price"])
    except ValueError:
        return None
    if quantity < 1 or price <= 0:
        return None
    return {"store": store, "order_id": row["order_id"], "sold_on": row["sold_on"],
            "sku": row["sku"], "currency": row["currency"], "amount": quantity * price}


def remove_duplicates(orders: list[dict]) -> list[dict]:
    return list({(o["store"], o["order_id"]): o for o in orders}.values())


def clean_store(store: str, rows: list[dict], settings: dict) -> list[dict]:
    parsed = [parse_row(store, row) for row in rows]
    valid = [order for order in parsed if order is not None]
    rejected = len(rows) - len(valid)
    if rejected:
        first = next(row for row, order in zip(rows, parsed) if order is None)
        log("WARNING", "clean", f"{store}: {rejected} of {len(rows)} rows rejected, first was {first}")
    if rows and 100 * rejected / len(rows) > settings["max_reject_percent"]:
        raise RuntimeError(f"{store}: too many rejected rows, limit is {settings['max_reject_percent']}%")
    kept = [order for order in valid if order["sold_on"] == settings["run_date"]]
    days = sorted({order["sold_on"] for order in valid})
    log("INFO", "clean", f"{store}: kept {len(kept)} rows for {settings['run_date']}, dates in file: {days}")
    return kept


def add_category(orders: list[dict], products: list[dict]) -> list[dict]:
    return [{**o, "category": p["category"]} for o in orders for p in products if p["sku"] == o["sku"]]


def to_euros(amount: float, rate: float) -> float:
    return amount * rate


def convert(orders: list[dict], rates: dict[str, float]) -> list[dict]:
    return [{**o, "euros": to_euros(o["amount"], rates[o["currency"]])} for o in orders]


def total_by_category(orders: list[dict]) -> dict[str, float]:
    totals: dict[str, float] = {}
    for order in orders:
        totals[order["category"]] = totals.get(order["category"], 0.0) + order["euros"]
    return totals


def check(name: str, passed: bool, detail: str) -> None:
    if not passed:
        raise RuntimeError(f"check '{name}' failed: {detail}")
    log("INFO", "check", f"{name} passed: {detail}")


def publish(warehouse: Path, run_date: str, totals: dict[str, float]) -> None:
    connection = sqlite3.connect(warehouse, timeout=0.2)
    found = connection.execute("SELECT count(*) FROM daily_sales WHERE day = ?", (run_date,)).fetchone()[0]
    check("day not yet published", found == 0, f"daily_sales in the warehouse has {found} rows for {run_date}")
    with connection:
        connection.executemany("INSERT INTO daily_sales VALUES (?, ?, ?)",
                               [(run_date, category, euros) for category, euros in sorted(totals.items())])
    log("INFO", "publish", f"wrote {len(totals)} rows to daily_sales in the warehouse")


def main() -> None:
    settings = json.loads(Path("settings.json").read_text())
    log("INFO", "extract", f"run_date is {settings['run_date']}")
    products = read_csv(Path(settings["products_file"]))
    log("INFO", "extract", f"products.csv: {len(products)} rows, {len({p['sku'] for p in products})} different sku")
    rates = {row["currency"]: float(row["rate"]) for row in read_csv(Path(settings["rates_file"]))}
    log("INFO", "extract", f"rates.csv: {rates}")
    finance = float(read_csv(Path(settings["finance_file"]))[0]["total_eur"])
    log("INFO", "extract", f"finance.csv: total is {finance:.2f} EUR")
    files = {path.name: read_csv(path) for path in sorted(Path(settings["stores_folder"]).glob("store_*.csv"))}
    for store, rows in files.items():
        log("INFO", "extract", f"{store}: {len(rows)} rows")
    orders = [order for store, rows in files.items() for order in clean_store(store, rows, settings)]
    unique = remove_duplicates(orders)
    log("INFO", "clean", f"{len(orders)} rows in, {len(unique)} left after removing duplicates")
    joined = add_category(unique, products)
    log("INFO", "enrich", f"{len(unique)} rows in, {len(joined)} rows after joining products")
    converted = convert(joined, rates)
    for currency in sorted({o["currency"] for o in converted}):
        part = [o for o in converted if o["currency"] == currency]
        log("INFO", "enrich", f"{currency}: {sum(o['amount'] for o in part):.2f} became "
                              f"{sum(o['euros'] for o in part):.2f} EUR")
    totals = total_by_category(converted)
    for category, euros in sorted(totals.items()):
        log("INFO", "aggregate", f"{category}: {euros:.2f} EUR")
    stores, revenue = len({o["store"] for o in converted}), sum(totals.values())
    check("all stores present", stores == settings["stores_expected"],
          f"{stores} stores have sales, expected {settings['stores_expected']}")
    check("enough rows", len(converted) >= settings["min_rows"],
          f"{len(converted)} rows, minimum is {settings['min_rows']}")
    check("join kept every row", len(joined) == len(unique), f"{len(unique)} rows before, {len(joined)} after")
    check("matches finance", abs(revenue - finance) <= CHECK_TOLERANCE * finance,
          f"pipeline total {revenue:.2f} EUR, finance total {finance:.2f} EUR")
    publish(Path(settings["warehouse"]), settings["run_date"], totals)
    log("INFO", "publish", "run finished")


if __name__ == "__main__":
    main()
