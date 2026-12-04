from fastapi.testclient import TestClient
from api import app, create_token

client = TestClient(app)


def test_kpi_tanpa_token_401():
    r = client.get("/kpi")
    assert r.status_code == 401


# TODO: test_kpi_operator_403  -> token role operator, harus 403
# TODO: test_kpi_manager_200  -> token role manager, harus 200