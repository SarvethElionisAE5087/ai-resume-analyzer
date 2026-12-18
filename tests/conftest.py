from pathlib import Path
from uuid import uuid4

import pytest


@pytest.fixture
def test_db_path():
    """Use a short-lived SQLite file in the already writable tests directory."""
    path = Path(__file__).parent / f".astra-test-{uuid4().hex}.sqlite3"
    yield path
    for suffix in ("", "-journal", "-wal", "-shm"):
        candidate = Path(f"{path}{suffix}")
        if candidate.exists():
            candidate.unlink()
