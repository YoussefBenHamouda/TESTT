"""Only used by the opt-in PostgreSQL run (EM_TEST_PG_DSN, see env.py): release the last test's checkpoint
connections and databases, so a full suite never exhausts the server's connections."""
from __future__ import annotations

import os

import pytest


@pytest.fixture(autouse=True)
def _postgres_cleanup():
    yield
    if os.environ.get("EM_TEST_PG_DSN"):
        import env
        env.release_pg()
