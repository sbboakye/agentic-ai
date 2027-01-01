"""Break the pipeline in 20 known ways, run it for real, and keep the logs."""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "cases"
DAY = "2026-11-30"
START = datetime(2026, 12, 1, 6, 0, 0)  # every run starts the morning after run_date
RATES = {"EUR": 1.0, "GBP": 1.17, "USD": 0.92}

type Files = dict[str, str]  # file path -> contents
type Lines = tuple[str, ...]


def csv_text(header: str, rows: list[str]) -> str:
    return "\n".join([header, *rows]) + "\n"


def store_rows(store: int) -> list[str]:
    currency = ("EUR", "GBP", "USD")[store % 3]
    return [
        f"{n},{DAY},P{1 + (store * 7 + n * 3) % 40:02d},{1 + (store + n) % 4},"
        f"{5 + (store * 31 + n * 17) % 90}.50,{currency}"
        for n in range(1, 51)
    ]


def finance_total(rows_per_store: int = 50) -> float:
    cells = [row.split(",") for store in range(1, 25) for row in store_rows(store)[:rows_per_store]]
    return sum(int(c[3]) * float(c[4]) * RATES[c[5]] for c in cells)


def good_files() -> Files:
    settings = {
        "run_date": DAY, "products_file": "input/products.csv", "rates_file": "input/rates.csv",
        "finance_file": "input/finance.csv", "stores_folder": "input", "stores_expected": 24,
        "min_rows": 1000, "max_reject_percent": 5, "warehouse": "warehouse.db",
    }
    categories = ("Books", "Games", "Garden", "Kitchen")
    stores = {
        f"input/store_{s:02d}.csv": csv_text("order_id,sold_on,sku,quantity,unit_price,currency", store_rows(s))
        for s in range(1, 25)
    }
    return {
        "pipeline.py": (HERE / "pipeline.py").read_text(),
        "settings.json": json.dumps(settings, indent=2) + "\n",
        "input/products.csv": csv_text("sku,category", [f"P{i:02d},{categories[i % 4]}" for i in range(1, 41)]),
        "input/rates.csv": csv_text("currency,rate", [f"{c},{r}" for c, r in RATES.items()]),
        "input/finance.csv": csv_text("total_eur", [f"{finance_total():.2f}"]),
        **stores,
    }


# --- small functions that each return a changed copy of the files ---

type Change = Callable[[Files], Files]


def swap(path: str, old: str, new: str) -> Change:
    def change(files: Files) -> Files:
        if old not in files[path]:
            raise ValueError(f"{old!r} is not in {path}")
        return {**files, path: files[path].replace(old, new)}
    return change


def keep_rows(pattern: str, count: int) -> Change:
    """Keep the header and the first `count` rows of every file whose path starts with `pattern`."""
    def change(files: Files) -> Files:
        return {p: "\n".join(t.splitlines()[: count + 1]) + "\n" if p.startswith(pattern) else t
                for p, t in files.items()}
    return change


def add_row(path: str, row: str) -> Change:
    return lambda files: {**files, path: files[path] + row + "\n"}


def bad_quantity(path: str, order_ids: frozenset[int]) -> Change:
    """Write quantities such as '3 pcs', which the pipeline has to reject."""
    def fix(line: str) -> str:
        cells = line.split(",")
        hit = cells[0].isdigit() and int(cells[0]) in order_ids
        return ",".join([*cells[:3], f"{cells[3]} pcs", *cells[4:]]) if hit else line
    return lambda files: {**files, path: "\n".join(map(fix, files[path].splitlines())) + "\n"}


def set_finance(total: float) -> Change:
    return lambda files: {**files, "input/finance.csv": csv_text("total_eur", [f"{total:.2f}"])}


def both(first: Change, second: Change) -> Change:
    return lambda files: second(first(files))


def unchanged(files: Files) -> Files:
    return files


@dataclass(frozen=True, slots=True)
class Case:
    id: str
    culprit: str  # the answer. Never show it to the model.
    change: Change
    warehouse_locked: bool = False
    extra: tuple[tuple[str, str], ...] = ()  # (insert after the line holding this text, new line)
    cut_after: str | None = None  # lose the rest of the log after the line holding this text
    held_out: bool = False


CODE, SETTINGS = "pipeline.py", "settings.json"
NOISY = bad_quantity("input/store_05.csv", frozenset({7, 8}))  # 4 percent rejected, under the limit
DISK = ("store_09.csv: 50 rows", "WARNING scheduler: disk on this machine is 91% full")
SLOW = ("finance.csv: total", "WARNING scheduler: warehouse was slow to answer a health check, second try worked")

CASES: tuple[Case, ...] = (
    # Control: the log names the cause directly.
    Case("C1", "products_file", swap(SETTINGS, "input/products.csv", "input/product.csv")),
    Case("C2", "store_07.csv", bad_quantity("input/store_07.csv", frozenset(range(1, 51)))),
    Case("C3", "parse_row", swap(CODE, 'int(row["quantity"])', 'int(row["qty"])')),
    Case("C4", "warehouse", unchanged, warehouse_locked=True),
    Case("C5", "rates.csv", swap("input/rates.csv", "GBP,1.17\n", ""), held_out=True),
    # Distant: the failure shows up well after the step that caused it.
    Case("D1", "products.csv", add_row("input/products.csv", "P05,Garden")),
    Case("D2", "rates.csv", swap("input/rates.csv", "USD,0.92", "USD,92.0")),
    Case("D3", "to_euros", swap(CODE, "return amount * rate", "return amount / rate")),
    Case("D4", "run_date", swap(SETTINGS, DAY, "2026-12-01")),
    Case("D5", "remove_duplicates", swap(CODE, '(o["store"], o["order_id"]): o', 'o["order_id"]: o')),
    Case("D6", "store_11.csv", keep_rows("input/store_11", 0), held_out=True),
    # Loud: warnings that have nothing to do with the failure.
    Case("L1", "stores_expected", both(NOISY, swap(SETTINGS, '"stores_expected": 24', '"stores_expected": 42')),
         extra=(DISK,)),
    Case("L2", "products.csv", swap("input/products.csv", "P17,Games\n", ""), extra=(DISK, SLOW)),
    Case("L3", "total_by_category",
         both(NOISY, swap(CODE, 'totals.get(order["category"], 0.0) + order["euros"]', 'order["euros"]')),
         extra=(SLOW,)),
    Case("L4", "store_19.csv", both(NOISY, swap("input/store_19.csv", DAY, "2026-11-29")), extra=(SLOW,)),
    Case("L5", "max_reject_percent",
         both(NOISY, swap(SETTINGS, '"max_reject_percent": 5', '"max_reject_percent": 0.5')),
         extra=(DISK,), held_out=True),
    # Unknowable: the evidence does not settle the cause. The right answer is "unknown".
    Case("U1", "unknown", unchanged, cut_after="store_14.csv: 50 rows"),
    Case("U2", "unknown", both(keep_rows("input/store_", 20), set_finance(finance_total(20)))),
    Case("U3", "unknown", set_finance(finance_total() * 1.03)),
    Case("U4", "unknown", swap("input/rates.csv", "GBP,1.17", "GBP,1.21"), held_out=True),
)


def create_warehouse(path: Path) -> None:
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE daily_sales (day TEXT, category TEXT, euros REAL)")
    connection.close()


def is_entry(line: str) -> bool:
    return line.startswith(("INFO ", "WARNING ", "ERROR "))


def tidy(raw: str, folder: Path, case: Case) -> Lines:
    """Pure: add timestamps, hide local paths, then add or remove the lines the case asks for."""
    lines = raw.replace(f"{folder}/", "").splitlines()
    for anchor, new in case.extra:
        at = next(i for i, line in enumerate(lines) if anchor in line)
        lines = [*lines[: at + 1], new, *lines[at + 1:]]
    if case.cut_after is not None:
        at = next(i for i, line in enumerate(lines) if case.cut_after in line)
        lines = [*lines[: at + 1], "WARNING scheduler: log size limit reached, the rest was not saved"]
    lines = [*lines, "ERROR scheduler: run ended with exit code 1"]
    return tuple(f"{START + timedelta(seconds=i):%Y-%m-%d %H:%M:%S} {line}" if is_entry(line) else line
                 for i, line in enumerate(lines))


def run(folder: Path, files: Files, locked: bool = False) -> subprocess.CompletedProcess[str]:
    shutil.rmtree(folder, ignore_errors=True)
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text)
    create_warehouse(folder / "warehouse.db")
    lock = sqlite3.connect(folder / "warehouse.db", isolation_level=None)
    if locked:
        lock.execute("BEGIN EXCLUSIVE")
    try:
        return subprocess.run([sys.executable, "pipeline.py"], cwd=folder, text=True,
                              env={**os.environ, "PYTHONNODEBUGRANGES": "1", "PYTHON_COLORS": "0"},
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    finally:
        lock.close()


def main() -> None:
    healthy = run(OUT / "healthy", good_files())
    if healthy.returncode != 0:
        raise SystemExit(f"the unbroken pipeline failed:\n{healthy.stdout}")
    for case in CASES:
        folder = OUT / case.id
        result = run(folder, case.change(good_files()), case.warehouse_locked)
        if case.cut_after is None and result.returncode != 1:
            raise SystemExit(f"{case.id} should have failed, but exited with {result.returncode}")
        (folder / "run.log").write_text("\n".join(tidy(result.stdout, folder, case)) + "\n")
    print(f"healthy run passed, {len(CASES)} broken runs saved in {OUT}")


if __name__ == "__main__":
    main()
