"""Opt-in live AKShare metadata integration check.

Run explicitly with: python tests/test_metadata_integration.py
It is intentionally not collected as an ordinary pytest test.
"""
from collections import Counter


def main():
    from providers import create_provider

    provider = create_provider("metadata")
    records = provider.get_stock_metadata()
    print("Total records:", len(records))
    print("Exchange distribution:", Counter(item.exchange for item in records))
    print("Delisted records:", sum(item.delist_date is not None for item in records))
    print("Sample records:")
    for record in records[:10]:
        print(record)
    print("Symbol filtering:")
    for record in provider.get_stock_metadata(symbols=["600000", "000001", "000003"]):
        print(record)


if __name__ == "__main__":
    main()
