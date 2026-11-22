"""The API with a local model file instead of the registry, so make ci needs no MLflow server (Session 6, Stage 15)."""
import importlib
import time

import pytest
from fastapi.testclient import TestClient

from shop_model.model import save_model, train_model


@pytest.fixture
def api(tmp_path, monkeypatch, sample_df):
    path = tmp_path / "model.joblib"
    save_model(train_model(sample_df, seed=42), path)
    monkeypatch.setenv("MODEL_URI", str(path))
    monkeypatch.delenv("DATABASE_URL", raising=False)     # predictions are not stored
    import shop_model.api as module
    return importlib.reload(module)                        # MODEL_URI is read when the module is imported


@pytest.fixture
def client(api):
    with TestClient(api.app) as c:                         # runs the lifespan, which starts loading the model
        for _ in range(50):
            if api.state["model"] is not None:
                break
            time.sleep(0.1)
        yield c


def test_health_answers_without_a_model(api):
    with TestClient(api.app) as c:
        assert c.get("/health").json() == {"status": "ok"}


def test_ready_and_predict_report_the_model(client, api):
    ready = client.get("/ready")
    assert ready.status_code == 200
    assert ready.json()["model_version"] == api.state["model_version"]

    answer = client.post("/predict", json={"price": 20}).json()
    assert 0 <= answer["probability_sold"] <= 1
    assert answer["model_version"] == api.state["model_version"]


def test_not_ready_without_a_model(client, api):
    api.state["model"] = None
    assert client.get("/ready").status_code == 503
    assert client.post("/predict", json={"price": 20}).status_code == 503
