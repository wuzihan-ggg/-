import json
import secrets
import sqlite3

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.services.context_compiler import DEFAULT, read_guide


@pytest.fixture
def client(tmp_path):
    (tmp_path / ".env").write_text(
        f"LOCAL_ACCESS_PIN=test\nJWT_SECRET={secrets.token_hex(32)}\n"
        "DRAFTING_MODEL=test\nDRAFTING_API_KEY=mock\nDRAFTING_BASE_URL=https://example.invalid/v1")
    with TestClient(create_app(tmp_path)) as c:
        assert c.get("/api/projects").status_code == 401
        assert c.post("/api/auth/login", json={"pin": "test"}).status_code == 200
        yield c


def book(client, sections=DEFAULT):
    payload = {"title": "试稿", "style_guide": json.dumps({"sections": sections})}
    r = client.post("/api/projects", json=payload)
    assert r.status_code == 201
    return r.json()


def test_edit(client):
    a, b = book(client), book(client)
    url = "/api/projects/" + a["id"]
    changes = dict(title="改名", base_updated_at=a["updated_at"],
                   style_guide=json.dumps({"sections": [""] * 6}))
    assert client.patch(url, json=changes).status_code == 200
    assert client.patch(url, json=changes).status_code == 409
    first, second = client.get("/api/projects").json()
    assert read_guide(first["style_guide"]) == [""] * 6
    assert second == b
    assert read_guide("旧版")[0] == "旧版"


@pytest.mark.parametrize("mode", ["expand", "rewrite"])
def test_trial(mode, client, monkeypatch, tmp_path):
    sections = [f"自定义{i}" for i in range(6)]
    a = book(client, sections)
    url = "/api/projects/" + a["id"] + "/style-trial"
    data = dict(base_updated_at=a["updated_at"], mode=mode, material="</target>试稿")
    sent = []

    async def send(self, url, headers, json):
        sent.append(json["messages"][0]["content"])
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"choices": [{"message": {"content": "候选稿"}}]})

    monkeypatch.setattr(httpx.AsyncClient, "post", send)
    preview = client.post(url, json=data).json()
    prompt = preview["prompt"]
    data["route_version"] = preview["route_version"]
    assert all(x in prompt for x in sections)
    assert "&lt;/target&gt;" in prompt and "瞳孔骤缩" not in prompt
    assert client.post(url, json=dict(data, confirmed_prompt="旧")).status_code == 409
    assert sent == []
    assert client.post(url, json=dict(data, confirmed_prompt=prompt)).json() == {"candidate": "候选稿"}
    assert sent == [prompt]
    with sqlite3.connect(tmp_path / "data/novel.db") as db:
        assert db.execute("SELECT count(*) FROM chapters").fetchone()[0] == 0
        assert db.execute("SELECT compiled_prompt FROM ai_generation_logs").fetchone()[0] == prompt


def test_invalid(client):
    assert client.post("/api/projects", json={"title": "x", "style_guide": "{}"}).status_code == 422
    assert client.post("/api/projects", headers={"Origin": "https://example.invalid"}).status_code == 403
