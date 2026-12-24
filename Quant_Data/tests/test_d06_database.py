from datetime import date

import duckdb
import pytest

import database
from providers.models import StockMetadata


class MockMetadataProvider:
    def __init__(self, records=None, error=None):
        self.records = records or []
        self.error = error
        self.calls = 0

    def get_stock_metadata(self, symbols=None):
        self.calls += 1

        if self.error:
            raise self.error

        return self.records


@pytest.fixture
def test_database(tmp_path, monkeypatch):
    db_path = tmp_path / "test.duckdb"

    def mock_connection(read_only=False):
        return duckdb.connect(
            str(db_path),
            read_only=read_only,
        )

    monkeypatch.setattr(
        database,
        "get_connection",
        mock_connection,
    )

    monkeypatch.setattr(
        database,
        "_metadata_provider",
        None,
    )

    database.initialize_database()

    return db_path


def test_update_stock_basic_insert_and_exchange_mapping(
    test_database,
    monkeypatch,
):
    provider = MockMetadataProvider([
        StockMetadata(
            symbol="600519",
            name="贵州茅台",
            list_date=date(2001, 8, 27),
            exchange="SH",
        ),
        StockMetadata(
            symbol="000001",
            name="平安银行",
            list_date=date(1991, 4, 3),
            exchange="SZ",
        ),
    ])

    monkeypatch.setattr(
        database,
        "_metadata_provider",
        provider,
    )

    database.update_stock_basic()

    df = database.get_stock_basic()

    assert len(df) == 2

    sh = df[df["symbol"] == "600519"].iloc[0]
    sz = df[df["symbol"] == "000001"].iloc[0]

    assert sh["exchange"] == "SSE"
    assert sz["exchange"] == "SZSE"

    assert sh["list_date"].date() == date(2001, 8, 27)
    assert sz["list_date"].date() == date(1991, 4, 3)

    assert provider.calls == 1


def test_update_preserves_existing_metadata(
    test_database,
    monkeypatch,
):
    con = duckdb.connect(str(test_database))

    con.execute("""
        INSERT INTO stock_basic (
            symbol,
            name,
            exchange,
            industry,
            list_date,
            delist_date
        )
        VALUES (
            '600519',
            '旧名称',
            'SSE',
            '食品饮料',
            '2001-08-27',
            '2026-01-01'
        )
    """)

    con.close()

    provider = MockMetadataProvider([
        StockMetadata(
            symbol="600519",
            name="贵州茅台",
            list_date=None,
            delist_date=None,
            exchange="SH",
        )
    ])

    monkeypatch.setattr(
        database,
        "_metadata_provider",
        provider,
    )

    database.update_stock_basic()

    df = database.get_stock_basic("600519")
    row = df.iloc[0]

    assert row["name"] == "贵州茅台"
    assert row["industry"] == "食品饮料"
    assert row["list_date"].date() == date(2001, 8, 27)
    assert row["delist_date"].date() == date(2026, 1, 1)
    assert row["list_date"].date() == date(2001, 8, 27)
    assert row["delist_date"].date() == date(2026, 1, 1)


def test_update_empty_metadata(
    test_database,
    monkeypatch,
):
    provider = MockMetadataProvider([])

    monkeypatch.setattr(
        database,
        "_metadata_provider",
        provider,
    )

    with pytest.raises(RuntimeError):
        database.update_stock_basic()

    assert database.get_stock_count() == 0


def test_update_provider_error(
    test_database,
    monkeypatch,
):
    provider = MockMetadataProvider(
        error=ConnectionError("模拟 Provider 请求失败")
    )

    monkeypatch.setattr(
        database,
        "_metadata_provider",
        provider,
    )

    with pytest.raises(ConnectionError):
        database.update_stock_basic()

    assert database.get_stock_count() == 0


def test_update_unsupported_exchange(
    test_database,
    monkeypatch,
):
    provider = MockMetadataProvider([
        StockMetadata(
            symbol="430001",
            name="测试证券",
            exchange="BJ",
        )
    ])

    monkeypatch.setattr(
        database,
        "_metadata_provider",
        provider,
    )

    with pytest.raises(ValueError, match="不支持的交易所"):
        database.update_stock_basic()

    assert database.get_stock_count() == 0
