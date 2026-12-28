import json, io, zipfile, sqlite3, secrets
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from app.main import create_app
from app.services import story


@pytest.fixture
def studio(tmp_path):
    (tmp_path / ".env").write_text(
        "LOCAL_ACCESS_PIN=123456\nJWT_SECRET="
        + secrets.token_hex(32)
        + "\nDEEPSEEK_API_KEY=test"
    )
    with TestClient(create_app(tmp_path)) as client:

        def req(path, data=None, method=None, status=None):
            r = client.request(
                method or ("POST" if data != None else "GET"), "/api/" + path, json=data
            )
            assert r.status_code == status if status else r.is_success, (
                path,
                r.text[:300],
            )
            return r.json() if r.content and "json" in r.headers["content-type"] else r

        req("auth/login", {"pin": "123456"})
        p = req(
            "projects",
            dict(title="渡口", style_guide=json.dumps({"sections": [""] * 6})),
        )["id"]
        base = f"projects/{p}/"
        v = req(base + "volumes", dict(title="卷一"))
        chapters = [
            req(
                base + "chapters",
                dict(
                    title="章" + str(i), volume_id=v["id"], content="陈砚收起铜钥匙。"
                ),
            )
            for i in range(3)
        ]
        s = req("chapters/" + chapters[1]["id"] + "/scenes", dict(title="渡口"))
        yield req, base, v, chapters, s


def test_data(studio, tmp_path):
    r, b, v, c, s = studio
    path = "chapters/" + c[1]["id"]
    assert len(r(b + "search?q=陈砚")) == len(r(b + "search?q=铜钥匙")) == 3
    r(path, dict(content="测试文字", base_updated_at="old"), "PATCH", 409)
    r(
        path + "/append",
        dict(
            scene_id=s["id"],
            draft_text="新版",
            scene_version=s["updated_at"],
            base_updated_at="old",
        ),
        status=409,
    )
    assert not r("scenes/" + s["id"])["draft_text"]
    r(path + "/lock", dict(is_locked=1), "PATCH")
    r("volumes/" + v["id"], method="DELETE", status=423)
    r(path, dict(content="坏"), "PATCH", 423)
    r(path + "/lock", dict(is_locked=0), "PATCH")
    r(path, method="DELETE")
    assert len(r(b + "search?q=铜钥匙")) == 2
    assert r(b + "trash")[0]["id"] == c[1]["id"]
    r(path + "/restore", {})
    assert len(r(b + "search?q=铜钥匙")) == 3
    filename = r("backups", {})["filename"]
    with sqlite3.connect(tmp_path / "data/backups" / filename) as db:
        assert db.execute("select count(*) from chapters").fetchone()[0] == 3
    assert len(zipfile.ZipFile(io.BytesIO(r(b + "export").content)).namelist()) >= 5
    assert r("health").status_code == 204
    r("auth/logout", {})
    r("auth/session", status=401)


def test_timeline(studio):
    r, b, v, c, s = studio
    a, z = [r(b + "characters", dict(name=x))["id"] for x in ["甲", "乙"]]
    r(
        b + "character_state_logs",
        dict(
            character_id=a,
            chapter_id=c[0]["id"],
            change_reason="负伤",
            life_status="injured",
            inventory_delta_json='{"add":["剑"]}',
        ),
    )
    r(
        b + "character_state_logs",
        dict(
            character_id=a,
            chapter_id=c[1]["id"],
            change_reason="失踪",
            life_status="missing",
        ),
    )
    r(
        b + "relationship_events",
        dict(
            source_char_id=a,
            target_char_id=z,
            is_bidirectional=1,
            surface_relation="师徒",
            trust_score=10,
            trigger_event="初识",
        ),
    )
    r(
        b + "relationship_events",
        dict(
            source_char_id=a,
            target_char_id=z,
            chapter_id=c[0]["id"],
            surface_relation="师徒",
            trust_score=-20,
            trigger_event="背叛",
        ),
    )
    snap = "chapters/" + c[1]["id"] + "/snapshot"
    assert r(snap)["characters"][0]["inventory"] == ["剑"]
    assert sorted(x["trust_score"] for x in r(snap)["relationships"]) == [-20, 10]
    sc = "scenes/" + s["id"]
    r(
        sc + "/bindings",
        dict(
            characters=[dict(character_id=a, presence_type="present")],
            foreshadowings=[],
        ),
        "PUT",
    )
    preview = r(sc + "/context", {})
    assert (
        len(preview["blocks"]) == 5
        and "injured" in preview["blocks"][3]["xml"]
        and "missing" not in str(preview)
    )
    r(
        b + "reorder",
        dict(resource="chapters", ordered_ids=[c[1]["id"], c[0]["id"], c[2]["id"]]),
    )
    assert not r(snap)["characters"][0]["inventory"]
    r(sc + "/expand", dict(preview_id=preview["preview_id"]), status=409)


def test_sync(studio):
    r, b, v, c, s = studio
    i = str(uuid4())
    spark = dict(
        id=i,
        project_id=c[0]["project_id"],
        content="灵感",
        client_updated_at="2026-01-01T00:00:00Z",
    )
    for _ in range(3):
        assert r("sync/push", dict(sparks=[spark]))["acked"]
    assert len(r("sparks?project_id=" + spark["project_id"])) == 1
    assert r("sync/push", dict(sparks=[dict(spark, content="异文")]))["conflicts"]
    draft = dict(scene_id=s["id"], beat_sheet="手机", base_updated_at=s["updated_at"])
    assert r("sync/push", dict(drafts=[draft]))["acked"]
    assert r("sync/push", dict(drafts=[dict(draft, beat_sheet="覆盖")]))["conflicts"]
    assert r(b + "offline-bundle")["summaries"]


def test_audit(studio, monkeypatch):
    r, b, v, c, s = studio
    a = r(b + "characters", dict(name="陈砚"))
    path = "chapters/" + c[0]["id"]
    obj = {k: [] for k in story.kinds}
    obj["chapter_summary"] = "字" * 200
    obj["char_state_changes"] = [
        dict(
            character_id=a["id"],
            delta={"power_level": "二重"},
            change_reason="晋升",
            evidence_quote="陈砚",
        )
    ]
    calls = []

    async def answer(*args):
        calls.append(1)
        return "bad" if len(calls) < 3 else json.dumps(obj, ensure_ascii=False)

    monkeypatch.setattr(story, "complete", answer)
    props = r(path + "/audit", {})
    assert len(calls) == 3 and len(props) == 2 and not r(path)["summary"]
    data = dict(
        approved_ids=[x["id"] for x in props],
        rejected_ids=[],
        base_updated_at=c[0]["updated_at"],
    )
    r("characters/" + a["id"] + "/lock", dict(is_locked=1), "PATCH")
    r(path + "/proposals/commit", data, status=423)
    assert not r(path)["summary"] and len(r(path + "/proposals")) == 2
    r("characters/" + a["id"] + "/lock", dict(is_locked=0), "PATCH")
    data["approved_ids"] = [x["id"] for x in r(path + "/audit", {})]
    r(path + "/proposals/commit", data)
    assert r(path)["summary"] == obj["chapter_summary"]
    assert len(r(b + "character_state_logs")) == 1
    r(path + "/proposals/commit", data, status=409)


def test_restore_after_reorder(studio):
    r, b, v, c, s = studio
    ids = [x["id"] for x in c]
    r("chapters/" + ids[1], method="DELETE")
    r(b + "reorder", dict(resource="chapters", ordered_ids=ids[::-2]))
    r("chapters/" + ids[1] + "/restore", {})
    chapters = r(b + "chapters")
    assert [x["chapter_order"] for x in chapters] == [1, 2, 3]
    assert [x["id"] for x in chapters] == ids[::-1]
    r(
        b + "reorder",
        dict(resource="chapters", base_ids=ids, ordered_ids=ids),
        status=409,
    )


def test_large_book(studio, tmp_path):
    r, b, v, c, s = studio
    path = tmp_path / "data/novel.db"
    p = c[0]["project_id"]
    content = "渡口的水声渐远。" * 125
    with sqlite3.connect(path) as db:
        db.executemany(
            "insert into chapters(id,project_id,volume_id,chapter_order,title,content,word_count) values(?,?,?,?,?,?,?)",
            [
                (str(i), p, v["id"], i, "第" + str(i) + "章", content, len(content))
                for i in range(4, 1004)
            ],
        )
        db.executemany(
            "insert into scenes(id,chapter_id,scene_order,title) values(?,?,?,?)",
            [
                (str(i) + "-" + str(j), str(i), j, "场")
                for i in range(4, 1004)
                for j in range(1, 4)
            ],
        )
        db.execute(
            "insert into characters(id,project_id,name) values('hero',?,'主角')", (p,)
        )
        db.executemany(
            "insert into character_state_logs(id,project_id,character_id,chapter_id,power_level,change_reason) values(?,?,'hero',?,?,'晋升')",
            [(str(i), p, str(i), str(i)) for i in range(4, 1004)],
        )
    chapters = r(b + "chapters")
    assert len(chapters) == 1003 and all("content" not in x for x in chapters)
    assert len(r(b + "search?q=水声渐远")) == 1000
    assert r("chapters/500/snapshot")["characters"][0]["power_level"] == "499"
    assert (
        r("scenes/500-1/context", {})["blocks"][2]["xml"]
        == "<L2>" + content[-800:] + "</L2>"
    )
    backup = path.parent / "backups" / r("backups", {})["filename"]
    with sqlite3.connect(backup) as db:
        assert (
            db.execute("select sum(length(content)) from chapters").fetchone()[0]
            >= 1000000
        )
        assert db.execute("select count(*) from scenes").fetchone()[0] == 3001
    z = zipfile.ZipFile(io.BytesIO(r(b + "export").content))
    assert z.read("卷0001/001003.md").decode().endswith(content)


def test_review_and_repair(studio, monkeypatch):
    r, b, v, c, s = studio
    target = "chapters/" + c[0]["id"]
    a = r(b + "characters", dict(name="陈砚"))
    obj = {k: [] for k in story.kinds}
    obj.update(
        chapter_summary="字" * 201,
        char_state_changes=[
            dict(
                character_id=a["id"],
                delta={"power_level": "二重"},
                change_reason="晋升",
                evidence_quote="陈砚",
            )
        ],
    )
    calls = []

    async def fake(route, env, prompt):
        calls.append(route["temperature"])
        return json.dumps(obj)

    monkeypatch.setattr(story, "complete", fake)
    cards = r(target + "/audit", {})
    ids = {x["proposal_type"]: x["id"] for x in cards}
    obj["extra"] = "bad"
    r(target + "/audit", {}, status=422)
    assert calls == [0.15, 0.15, 0, 0] and r(target + "/proposals") == cards
    obj.pop("extra")

    def commit(kind):
        r(
            target + "/proposals/commit",
            dict(
                approved_ids=[ids[kind]],
                rejected_ids=[],
                base_updated_at=r(target)["updated_at"],
            ),
        )

    commit("chapter_summary")
    commit("char_state")
    assert not r(target + "/audit", {})
    assert len(r(b + "character_state_logs")) == 1


def test_preflight_and_stream(studio, monkeypatch):
    r, b, v, c, s = studio
    a = r(b + "characters", dict(name="甲"))
    r(
        b + "character_state_logs",
        dict(character_id=a["id"], life_status="dead", change_reason="死"),
    )
    sc = "scenes/" + s["id"]
    body = dict(
        characters=[dict(character_id=a["id"], presence_type="present")],
        foreshadowings=[],
        beat_sheet="回忆",
    )
    r(sc + "/bindings", body, "PUT", 422)
    assert r(sc)["beat_sheet"] == ""
    flash = dict(flashback_character_ids=[a["id"]])
    r(sc + "/bindings", dict(body, **flash), "PUT")
    preview = r(sc + "/context", flash)

    class Mock:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        def raise_for_status(self):
            pass

        async def aiter_lines(self):
            yield "data: " + json.dumps({"choices": [{"delta": {"content": "好"}}]})
            yield "data: [DONE]"

    monkeypatch.setattr(
        story.httpx.AsyncClient, "stream", lambda *args, **kwargs: Mock()
    )
    stream = r(sc + "/expand", dict(flash, preview_id=preview["preview_id"]))
    assert "event: done" in stream.text and "好" in stream.text
    assert r("chapters/" + c[1]["id"])["content"] == c[1]["content"]


def test_partial_sync(studio):
    r, b, v, c, s = studio
    note = dict(
        id=str(uuid4()),
        project_id=c[0]["project_id"],
        content="风声",
        client_updated_at="2026-01-01T00:00:00Z",
    )
    r("chapters/" + c[1]["id"] + "/lock", dict(is_locked=1), "PATCH")
    response = r(
        "sync/push",
        dict(
            sparks=[note, {}],
            drafts=[
                dict(
                    scene_id=s["id"],
                    beat_sheet="不应写入",
                    base_updated_at=s["updated_at"],
                )
            ],
        ),
    )
    assert len(response["acked"]) == 1
    assert [x["status"] for x in response["errors"]] == [422, 423]
    r(
        "sparks/" + note["id"] + "/promote",
        dict(promoted_entity_type="characters", name="风"),
    )
    assert r(
        "sync/push",
        dict(
            sparks=[
                dict(note, content="旧稿", client_updated_at="2027-01-01T00:00:00Z")
            ]
        ),
    )["errors"]
    assert r("sparks/" + note["id"])["content"] == "风声"
    r("sparks/" + note["id"], method="DELETE")
    assert r("sync/push", dict(sparks=[note]))["errors"][0]["status"] == 404


def test_digest_is_a_draft(studio, tmp_path, monkeypatch):
    r, b, v, c, s = studio
    with sqlite3.connect(tmp_path / "data/novel.db") as db:
        for a, t in zip(c, ["旧事", "当下", "未来密令"]):
            db.execute("update chapters set summary=? where id=?", (t, a["id"]))
    sent = []

    async def fake(route, env, prompt):
        sent.append(prompt)
        assert route["slot"] == "summarizing"
        return "草案"

    monkeypatch.setattr(story, "complete", fake)
    assert r(b + "digest/" + c[1]["id"], dict(scope="book"))["text"] == "草案"
    assert len(sent) == 2 and "旧事" in sent[0] and "未来密令" not in str(sent)
    assert r("chapters/" + c[1]["id"])["summary"] == "当下"


def test_cross_project_and_invalid_install(studio, tmp_path):
    r, b, v, c, s = studio
    other = r(
        "projects", dict(title="乙书", style_guide=json.dumps({"sections": [""] * 6}))
    )
    r(
        "projects/" + other["id"] + "/chapters",
        dict(title="错卷", volume_id=v["id"]),
        status=422,
    )
    assert not r("projects/" + other["id"] + "/search?q=铜钥匙")
    root = tmp_path / "invalid"
    (root / "data").mkdir(parents=True)
    (root / ".env").write_text(
        "LOCAL_ACCESS_PIN=123456\nJWT_SECRET=" + secrets.token_hex(32)
    )
    with sqlite3.connect(root / "data/novel.db") as db:
        db.execute("create table projects(id text)")
    with pytest.raises(RuntimeError, match="缺少核心表"):
        create_app(root)
