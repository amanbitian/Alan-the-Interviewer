"""The tests must never open the real database (data/alan.db)."""
from buddy.config import PROJECT_ROOT


def test_the_tests_use_a_throwaway_database():
    from buddy.db import engine

    assert str((PROJECT_ROOT / "data").resolve()).lower() not in str(engine.url.database).replace("/", "\\").lower()
    assert "test" in str(engine.url.database) or "smoke" in str(engine.url.database) or "tmp" in str(engine.url.database).lower()
