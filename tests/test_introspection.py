from secure_database.database.introspection import describe_table, get_relationships, list_tables


class _FakeRow:
    def __init__(self, values: tuple, mapping: dict | None = None):
        self._values = values
        self._mapping = mapping or {}

    def __getitem__(self, index: int):
        return self._values[index]


class _FakeResult:
    def __init__(self, rows: list[_FakeRow]):
        self._rows = rows

    def fetchall(self):
        return self._rows

    def __iter__(self):
        return iter(self._rows)


class _FakeConnection:
    def __init__(self, responses: list[_FakeResult]):
        self.statements: list[str] = []
        self._responses = list(responses)

    def execute(self, statement, _params=None):
        sql = str(statement)
        self.statements.append(sql)
        if "SET TRANSACTION READ ONLY" in sql:
            return None
        return self._responses.pop(0)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class _FakeEngine:
    def __init__(self, connection: _FakeConnection):
        self._connection = connection

    def begin(self):
        return self._connection


def test_list_tables_uses_read_only_transaction():
    conn = _FakeConnection([_FakeResult([_FakeRow(("orders",)), _FakeRow(("users",))])])
    tables = list_tables(_FakeEngine(conn))

    assert tables == ["orders", "users"]
    assert any("SET TRANSACTION READ ONLY" in s for s in conn.statements)


def test_describe_table_returns_columns_and_foreign_keys():
    col_row = _FakeRow(
        (),
        mapping={
            "column_name": "customer_id",
            "data_type": "integer",
            "is_nullable": "NO",
            "is_primary_key": False,
        },
    )
    fk_row = _FakeRow(
        (),
        mapping={
            "column_name": "customer_id",
            "foreign_table": "customers",
            "foreign_column": "id",
        },
    )
    conn = _FakeConnection([_FakeResult([col_row]), _FakeResult([fk_row])])

    result = describe_table(_FakeEngine(conn), "orders")

    assert result["table_name"] == "orders"
    assert result["columns"][0]["column_name"] == "customer_id"
    assert result["foreign_keys"][0]["foreign_table"] == "customers"
    assert conn.statements.count("SET TRANSACTION READ ONLY") == 1


def test_get_relationships_returns_fk_edges():
    fk_row = _FakeRow(
        (),
        mapping={
            "source_table": "orders",
            "source_column": "customer_id",
            "target_table": "customers",
            "target_column": "id",
        },
    )
    conn = _FakeConnection([_FakeResult([fk_row])])

    relationships = get_relationships(_FakeEngine(conn))

    assert relationships == [
        {
            "source_table": "orders",
            "source_column": "customer_id",
            "target_table": "customers",
            "target_column": "id",
        }
    ]
