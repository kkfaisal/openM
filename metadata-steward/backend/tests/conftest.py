import os
import sys
import tempfile
from pathlib import Path

import pytest

_DB = Path(tempfile.mkdtemp()) / "test.db"
os.environ["DATABASE_URL"] = f"sqlite:///{_DB}"
os.environ.setdefault("BOOTSTRAP_DEMO_DATA", "true")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture()
def client():
    from fastapi.testclient import TestClient

    from app import models  # noqa: F401
    from app.db import Base, SessionLocal, engine
    from app.main import app
    from app.seed import _seed_ontology

    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        _seed_ontology(db)
    # No `with` block: skip the app lifespan (it bootstraps OpenMetadata).
    return TestClient(app)
