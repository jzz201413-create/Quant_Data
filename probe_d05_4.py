import akshare as ak

interfaces = {
    "SH_CURRENT": ak.stock_info_sh_name_code,
    "SZ_CURRENT": ak.stock_info_sz_name_code,
    "SH_DELIST": ak.stock_info_sh_delist,
    "SZ_DELIST": ak.stock_info_sz_delist,
}

for name, func in interfaces.items():
    print("\n" + "=" * 80)
    print(f"INTERFACE: {name}")
    print("=" * 80)

    try:
        df = func()

        print(f"\nRecords: {len(df)}")
        print(f"\nColumns:\n{df.columns.tolist()}")
        print(f"\nDtypes:\n{df.dtypes}")
        print(f"\nHead:\n{df.head(10).to_string(index=False)}")

    except Exception as e:
        print(f"ERROR: {type(e).__name__}: {e}")
