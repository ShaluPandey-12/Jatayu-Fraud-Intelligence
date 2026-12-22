import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp(prefix="jatayu-test-"))
(TMP / "models").mkdir()
# env must be set before the app is imported
os.environ["DATA_DIR"] = str(TMP / "data")
os.environ["MODELS_DIR"] = str(TMP / "models")
os.environ["OTP_DEMO_MODE"] = "true"
os.environ["ANTHROPIC_API_KEY"] = ""
os.environ["IDLE_MINUTES"] = "15"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import make_replica_models  # noqa: E402

make_replica_models.build(TMP / "models")
subprocess.run([sys.executable, str(ROOT / "scripts" / "train_paysim.py"), "--demo", "--out", str(TMP / "models" / "paysim_model.pkl")],
               check=True, capture_output=True)


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as c:
        yield c


def login(client, phone):
    r = client.post("/api/auth/request-otp", json={"phone": phone})
    assert r.status_code == 200, r.text
    t = client.post("/api/auth/verify-otp", json={"phone": phone, "otp": r.json()["demo_otp"]})
    assert t.status_code == 200, t.text
    return {"Authorization": "Bearer " + t.json()["token"]}


@pytest.fixture(scope="session")
def mgr(client):
    return login(client, "9000000001")


@pytest.fixture(scope="session")
def emp(client):
    return login(client, "9000000002")
