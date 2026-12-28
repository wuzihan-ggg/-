import secrets

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import create_app


def login(root):
    c = TestClient(create_app(root))
    assert c.get("/api/model-routes").status_code == 401
    assert c.post("/api/auth/login", json={"pin": "test"}).is_success
    return c


@pytest.fixture
def client(tmp_path):
    (tmp_path / ".env").write_text(
        f"JWT_SECRET={secrets.token_hex(32)}\nLOCAL_ACCESS_PIN=test\n"
        "DEEPSEEK_API_KEY=fake-secret\nOPENROUTER_API_KEY=mock-openrouter\n")
    return login(tmp_path)


def change(row):
    return {k: row[k] for k in [*row["default"], "updated_at"]}


def test_defaults_and_restart(client, tmp_path):
    rows = client.get("/api/model-routes").json()
    assert [(r["slot"], r["model_name"], r["temperature"], r["max_tokens"]) for r in rows] == [
        ("drafting", "deepseek-v4-pro", .8, 3200),
        ("auditing", "deepseek-v4-pro", .15, 2500),
        ("summarizing", "deepseek-flash", .2, 600),
        ("chat", "deepseek-flash", .7, 2048)]
    assert all(r["base_url"] == "https://api.deepseek.com/v1" and
               r["api_key_env"] == "DEEPSEEK_API_KEY" and r["provider_name"] == "deepseek"
               for r in rows)
    assert "fake-secret" not in str(rows)
    body = dict(change(rows[0]), provider_name="openrouter", model_name="anthropic/claude-sonnet-5.5",
                base_url="https://openrouter.ai/api/v1", api_key_env="OPENROUTER_API_KEY")
    url = "/api/model-routes/drafting"
    updated = client.put(url, json=body)
    assert updated.status_code == 200
    assert client.put(url, json=body).status_code == 409
    assert login(tmp_path).get("/api/model-routes").json() == [updated.json(), *rows[1:]]


@pytest.mark.parametrize("changes", [
    {"api_key_env": "JWT_SECRET"}, {"base_url": "https://example.invalid/v1"},
    {"base_url": "http://api.deepseek.com/v1"}, {"temperature": 3}, {"max_tokens": 0},
])
def test_reject(client, changes):
    body = change(client.get("/api/model-routes").json()[0])
    assert client.put("/api/model-routes/drafting", json={**body, **changes}).status_code == 422


def test_calls(client, monkeypatch):
    requests = []

    async def send(self, url, headers, json):
        requests.append((url, headers, json))
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"choices": [{"message": {"content": "OK"}}]})

    monkeypatch.setattr(httpx.AsyncClient, "post", send)
    rows = client.get("/api/model-routes").json()
    for row in rows:
        assert client.post(f"/api/model-routes/{row['slot']}/test",
                           params={"updated_at": row["updated_at"]}).is_success
        url, headers, payload = requests[-1]
        assert url == "https://api.deepseek.com/v1/chat/completions"
        assert payload["model"] == row["model_name"] and payload["max_tokens"] == 64

    book = client.post("/api/projects", json={"title": "测试", "style_guide":
                       '{"sections":["","","","","",""]}'}).json()
    url = f"/api/projects/{book['id']}/style-trial"
    data = dict(base_updated_at=book["updated_at"], mode="expand", material="测试")
    preview = client.post(url, json=data).json()
    edited = dict(change(rows[0]), provider_name="openrouter", model_name="example",
                  base_url="https://openrouter.ai/api/v1", api_key_env="OPENROUTER_API_KEY",
                  temperature=.5, max_tokens=700)
    assert client.put("/api/model-routes/drafting", json=edited).is_success
    assert client.post(url, json=dict(data, confirmed_prompt=preview["prompt"],
                       route_version=preview["route_version"])).status_code == 409
    assert len(requests) == 4
    new = client.post(url, json=data).json()
    assert client.post(url, json=dict(data, confirmed_prompt=new["prompt"],
                       route_version=new["route_version"])).is_success
    endpoint, headers, payload = requests[-1]
    assert endpoint == edited["base_url"] + "/chat/completions"
    assert headers["Authorization"] == "Bearer mock-openrouter"
    assert payload["temperature"] == .5 and payload["max_tokens"] == 700
    assert payload["model"] == "example"
