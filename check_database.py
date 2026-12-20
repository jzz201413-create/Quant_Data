import duckdb
import config

db_path = config.DATABASE_PATH

print("=" * 60)
print("Quant_Data Database Inspection")
print("=" * 60)

print(f"\n数据库路径: {db_path}")
print(f"文件存在: {db_path.exists()}")

if not db_path.exists():
    raise FileNotFoundError(db_path)

conn = duckdb.connect(str(db_path), read_only=True)

tables = conn.execute("SHOW TABLES").fetchall()

print("\n数据库表:")
for table in tables:
    print(f"  - {table[0]}")

print("\n详细结构:")

for (table_name,) in tables:
    print(f"\n{'=' * 50}")
    print(f"表名: {table_name}")

    schema = conn.execute(
        f'PRAGMA table_info("{table_name}")'
    ).fetchdf()

    print(schema.to_string(index=False))

    count = conn.execute(
        f'SELECT COUNT(*) FROM "{table_name}"'
    ).fetchone()[0]

    print(f"记录数量: {count}")

conn.close()

print("\n数据库检查完成。")
