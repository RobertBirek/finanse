"""The new persisted decisions cannot be erased by an automatic downgrade."""

import importlib.util
from pathlib import Path

import pytest


@pytest.mark.parametrize(
    ("filename", "message", "table"),
    [
        ("f1a2b3c4d5e6_budget_versions.py", "budget history", "category_budget_versions"),
        (
            "f2a3b4c5d6e7_recurring_resolution.py",
            "occurrence resolutions",
            "recurring_occurrence_resolutions",
        ),
    ],
)
def test_downgrade_refuses_saved_decisions_before_ddl(monkeypatch, filename, message, table):
    path = Path(__file__).resolve().parents[2] / "migrations" / "versions" / filename
    spec = importlib.util.spec_from_file_location("audit_expansion_revision", path)
    assert spec and spec.loader
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    queries: list[str] = []
    ddl: list[str] = []

    class Connection:
        def execute(self, query):
            queries.append(str(query))

        def scalar(self, query):
            queries.append(str(query))
            return True

    class Operations:
        def get_bind(self):
            return Connection()

        def __getattr__(self, name):
            return lambda *args, **kwargs: ddl.append(name)

    monkeypatch.setattr(migration, "op", Operations())
    with pytest.raises(RuntimeError, match=message):
        migration.downgrade()
    assert "ACCESS EXCLUSIVE" in queries[0]
    assert table in queries[1]
    assert ddl == []
