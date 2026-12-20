from collections import Counter
from datetime import date

from providers import create_provider

provider = create_provider("metadata")
records = provider.get_stock_metadata()

print("=" * 65)
print("D05.4 METADATA QUALITY VALIDATION")
print("=" * 65)

symbols = [x.symbol for x in records]

# 1. Duplicate check
duplicates = [
    symbol
    for symbol, count in Counter(symbols).items()
    if count > 1
]

print("\n[1] Duplicate symbols:", len(duplicates))

# 2. Invalid symbols
invalid_symbols = [
    x.symbol for x in records
    if len(x.symbol) != 6 or not x.symbol.isdigit()
]

print("[2] Invalid symbols:", len(invalid_symbols))

# 3. Invalid dates
invalid_dates = [
    x.symbol for x in records
    if (
        x.list_date is not None
        and x.delist_date is not None
        and x.list_date > x.delist_date
    )
]

print("[3] Invalid date sequences:", len(invalid_dates))

# 4. Exchange distribution
print("[4] Exchange distribution:")
print(Counter(x.exchange for x in records))

# 5. Delisted distribution
print("[5] Confirmed delisted:")
print(
    sum(x.delist_date is not None for x in records)
)

# 6. Missing listing dates
print("[6] Missing listing dates:")
print(
    sum(x.list_date is None for x in records)
)

# 7. Date types
print("[7] Date type validation:")

print(
    all(
        x.list_date is None or isinstance(x.list_date, date)
        for x in records
    )
)

# 8. Exchange consistency
print("[8] Exchange consistency:")

exchange_consistency = all(
    (
        x.exchange == "SH" and x.symbol.startswith(("5", "6", "9"))
    ) or (
        x.exchange == "SZ" and x.symbol.startswith(("0", "1", "2", "3"))
    )
    for x in records
)

print(exchange_consistency)

print("\nTotal records:", len(records))
print("\nValidation completed.")
print("\n[9] Exchange mismatch details:")

mismatches = [
    x for x in records
    if not (
        (x.exchange == "SH" and x.symbol.startswith("6"))
        or
        (x.exchange == "SZ" and x.symbol.startswith(("0", "3")))
    )
]

print("Mismatch count:", len(mismatches))

for x in mismatches[:100]:
    print(
        f"symbol={x.symbol}, "
        f"name={x.name}, "
        f"exchange={x.exchange}, "
        f"list_date={x.list_date}, "
        f"delist_date={x.delist_date}"
    )
