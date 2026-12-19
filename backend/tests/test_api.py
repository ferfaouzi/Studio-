from tests.conftest import register


def test_health_reports_real_dependencies(client):
    r = client.get("/api/v1/admin/health")
    assert r.status_code == 200, r.json()
    body = r.json()
    assert body["checks"]["database"]["dialect"] == "postgresql"
    assert body["checks"]["redis"]["status"] == "ok"


def test_guest_registration_without_account(client):
    d = register(client)
    assert d["guest"] is True
    assert "désinstallez" in d["notice"]
    me = client.get("/api/v1/devices/me", headers=d["headers"]).json()
    assert me["is_guest"] is True and me["locale"] == "fr"


def test_installation_id_cannot_be_taken_over(client):
    body = {"installation_id": "a" * 32, "platform": "android"}
    assert client.post("/api/v1/devices/register", json=body).status_code == 201
    assert client.post("/api/v1/devices/register", json=body).status_code == 409


def test_token_refresh_requires_secret(client):
    d = register(client)
    ok = client.post(
        "/api/v1/devices/token",
        json={"device_id": d["device_id"], "device_secret": d["device_secret"]},
    )
    assert ok.status_code == 200
    bad = client.post(
        "/api/v1/devices/token", json={"device_id": d["device_id"], "device_secret": "wrong"}
    )
    assert bad.status_code == 401


def test_unauthenticated_and_forged_tokens_rejected(client):
    assert client.get("/api/v1/projects").status_code == 401
    h = {"Authorization": "Bearer not-a-jwt"}
    assert client.get("/api/v1/projects", headers=h).status_code == 401


def test_project_crud_and_ownership_isolation(client):
    a, b = register(client), register(client, platform="windows")
    r = client.post(
        "/api/v1/projects", json={"name": "Mon app", "kind": "android_app"}, headers=a["headers"]
    )
    assert r.status_code == 201
    pid = r.json()["id"]

    assert client.get(f"/api/v1/projects/{pid}", headers=b["headers"]).status_code == 404
    assert client.get("/api/v1/projects", headers=b["headers"]).json()["total"] == 0
    assert (
        client.delete(f"/api/v1/projects/{pid}?confirm=true", headers=b["headers"]).status_code
        == 404
    )

    lst = client.get("/api/v1/projects", headers=a["headers"]).json()
    assert lst["total"] == 1 and lst["items"][0]["name"] == "Mon app"

    r = client.patch(f"/api/v1/projects/{pid}", json={"name": "Renommé"}, headers=a["headers"])
    assert r.json()["name"] == "Renommé"

    assert client.delete(f"/api/v1/projects/{pid}", headers=a["headers"]).status_code == 428
    assert (
        client.delete(f"/api/v1/projects/{pid}?confirm=true", headers=a["headers"]).status_code
        == 204
    )
    assert client.get(f"/api/v1/projects/{pid}", headers=a["headers"]).status_code == 404


def test_validation_and_pagination(client):
    d = register(client)
    assert (
        client.post("/api/v1/projects", json={"name": ""}, headers=d["headers"]).status_code == 422
    )
    for i in range(3):
        client.post("/api/v1/projects", json={"name": f"p{i}"}, headers=d["headers"])
    page = client.get("/api/v1/projects?limit=2&offset=0", headers=d["headers"]).json()
    assert page["total"] == 3 and len(page["items"]) == 2


def test_openapi_is_served(client):
    spec = client.get("/api/v1/openapi.json").json()
    assert "/api/v1/devices/register" in spec["paths"]
