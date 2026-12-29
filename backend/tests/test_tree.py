import io
import json
import secrets
import zipfile

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


def new_book(client, title="渡口"):
    r = client.post(
        "/api/projects",
        json={
            "title": title,
            "style_guide": json.dumps({"sections": ["对话独立成段"] + [""] * 5}),
            "logline": "归乡",
            "outline": "寻找旧友",
            "world_rules": "北岸禁火",
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


class Tree:
    def __init__(self, client):
        self.client = client
        self.book = new_book(client)
        self.base = "/api/projects/" + self.book["id"]
        self.url = self.base + "/tree"
        self.rev = 0

    def call(self, suffix="", status=200, method="POST", **body):
        res = self.client.request(
            method, self.url + suffix, json={"revision": self.rev, **body}
        )
        assert res.status_code == status, res.text
        data = res.json()
        if status < 300 and "revision" in data:
            self.rev = data["revision"]
        return data

    def add(self, title, parent_id=None, before_id=None):
        return self.call(
            status=201,
            kind="daily" if before_id else "story" if parent_id else "arc",
            parent_id=parent_id,
            before_id=before_id,
            title=title,
        )["id"]

    def read(self, n=None):
        res = self.client.get(self.url, params={"focus": n} if n else {})
        assert res.status_code == 200, res.text
        return res.json()

    def save(self, n, status=200, **changes):
        old = self.read(n)["node"]
        form = {
            k: old[k]
            for k in [
                "title",
                "plot",
                "characters",
                "environment",
                "equipment",
                "skills",
                "cultivation",
                "notes",
                "target_words",
                "draft_text",
            ]
        }
        self.call("/" + n, status=status, method="PUT", **{**form, **changes})

    def action(self, n, action, status=200):
        return self.call("/" + n + "/action", status, action=action)


@pytest.fixture
def tree(tmp_path):
    (tmp_path / ".env").write_text(
        "LOCAL_ACCESS_PIN=123456\nJWT_SECRET="
        + secrets.token_hex(32)
        + "\nDEEPSEEK_API_KEY=test"
    )
    with TestClient(create_app(tmp_path)) as client:
        assert client.post("/api/auth/login", json={"pin": "123456"}).is_success
        yield Tree(client)


def test_branches(tree):
    a = tree.add("入城")
    b = tree.add("夜渡")
    c = tree.add("叩门", a)
    d = tree.add("问路", a)
    e = tree.add("问价", c)
    f = tree.add("饮茶", a, d)
    g = tree.add("看灯", None, b)

    def ids():
        return [x["id"] for x in tree.read()["nodes"]]

    assert ids() == [a, c, e, f, d, g, b]
    tree.action(d, "up")
    assert ids() == [a, c, e, d, f, g, b]
    tree.action(a, "lock")
    tree.save(e, status=423, plot="不能写")
    tree.action(e, "trash", 423)
    tree.action(a, "unlock")
    tree.action(a, "trash")
    assert ids() == [g, b]
    assert tree.client.get(tree.url, params={"focus": c}).status_code == 404
    tree.action(a, "restore")
    assert ids() == [a, c, e, d, f, g, b]


def test_independent_draft(tree):
    a = tree.add("入城")
    n = tree.add("叩门", a)
    tree.save(n, plot="敲三次", draft_text="门上有霜。", equipment="铜环")
    prompt = tree.call("/" + n + "/preview", mode="revise", instruction="改动作")
    for text in (
        "北岸禁火",
        "寻找旧友",
        "入城",
        "铜环",
        "敲三次",
        "门上有霜。",
        "改动作",
        "对话独立成段",
    ):
        assert text in prompt["prompt"]
    tree.save(n, draft_text="霜从门上掉下来。")
    record = tree.read(n)
    vid = record["versions"][0]["id"]
    assert (
        tree.client.get(f"{tree.url}/{n}/versions/{vid}").json()["draft_text"]
        == "门上有霜。"
    )
    assert not record["placements"]
    with zipfile.ZipFile(
        io.BytesIO(tree.client.get(tree.base + "/export").content)
    ) as z:
        assert "霜从门上掉下来。" in z.read("故事树.md").decode()


def test_prompt_scope_and_stale_approval(tree):
    parent = tree.add("主线")
    tree.save(parent, plot="出门", cultivation="青云诀", draft_text="父稿不发送")
    prev = tree.add("前点", parent)
    tree.save(prev, draft_text="不可见" + "甲" * 800)
    n = tree.add("本点", parent)
    tree.save(n, plot="断剑", notes="</notes> & 线索", draft_text="保存稿")
    tree.add("下一点的秘密", parent)
    url = "/" + n
    req = {"mode": "polish", "candidate": "第一版候选", "instruction": "留白"}
    preview = tree.call(url + "/preview", **req)
    text = preview["prompt"]
    assert all(
        value not in text for value in ["下一点的秘密", "甲", "保存稿", "父稿不发送"]
    )
    assert all(
        value in text for value in ["第一版候选", "&lt;/notes&gt; &amp;", "青云诀"]
    )
    extended = tree.call(url + "/preview", **req, include_previous=True)
    assert extended["prompt"].count("甲") == 800 and "不可见" not in extended["prompt"]
    body = dict(**req, preview_id=preview["preview_id"])
    tree.call(url + "/generate", 409, **{**body, "candidate": "另一版"})
    b = tree.book
    assert tree.client.patch(
        tree.base,
        json={
            "title": b["title"],
            "base_updated_at": b["updated_at"],
            "style_guide": b["style_guide"],
            "outline": "不同大纲",
        },
    ).is_success
    tree.call(url + "/generate", 409, **body)
    tree.action(n, "lock")
    tree.call(url + "/generate", 423, **body)
    tree.call(url + "/preview", 423, **req)


@pytest.mark.parametrize("finished", [True, False])
def test_candidate_stream_never_applies(tree, monkeypatch, finished):
    from app.services import story

    n = tree.add("夜渡")
    tree.save(n, plot="上岸", draft_text="人工原稿")
    preview = tree.call("/" + n + "/preview", mode="write")

    class Fake:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        def raise_for_status(self):
            pass

        async def aiter_lines(self):
            yield 'data: {"choices":[{"delta":{"content":"AI 候选稿"}}]}'
            if finished:
                yield "data: [DONE]"

    def send(*args, **kwargs):
        assert kwargs["json"]["messages"][0]["content"] == preview["prompt"]
        return Fake()

    monkeypatch.setattr(story.httpx.AsyncClient, "stream", send)
    res = tree.client.post(
        f"{tree.url}/{n}/generate",
        json={
            "revision": tree.rev,
            "mode": "write",
            "preview_id": preview["preview_id"],
        },
    )
    assert "AI 候选稿" in res.text
    assert ("event: done" in res.text) == finished
    assert ("event: error" in res.text) != finished
    assert tree.read(n)["node"]["draft_text"] == "人工原稿"


def create_chapter(tree, base):
    v = tree.client.post(base + "/volumes", json={"title": "卷一"}).json()
    return tree.client.post(
        base + "/chapters",
        json={"volume_id": v["id"], "title": "初见", "content": "原稿。"},
    ).json()


def test_placement_integrity_and_history(tree):
    c = create_chapter(tree, tree.base)
    chapter_url = "/api/chapters/" + c["id"]
    n = tree.add("相逢")
    put = "/" + n + "/place"
    draft = "　　从天而降。\n\n“谁？”\n"
    tree.save(n, draft_text=draft)

    def place(chapter, status):
        tree.call(
            put, status, chapter_id=chapter["id"], base_updated_at=chapter["updated_at"]
        )

    foreign = create_chapter(
        tree, "/api/projects/" + new_book(tree.client, "另一部")["id"]
    )
    place(foreign, 422)
    place(dict(c, updated_at="stale"), 409)
    tree.client.patch(chapter_url + "/lock", json={"is_locked": 1})
    place(c, 423)
    tree.client.patch(chapter_url + "/lock", json={"is_locked": 0})

    def read():
        return tree.client.get(chapter_url).json()

    assert read()["content"] == c["content"] and not tree.read(n)["placements"]
    place(read(), 200)
    expected = c["content"] + "\n\n" + draft
    assert read()["content"] == expected
    assert read()["word_count"] == len("".join(expected.split()))
    assert (
        tree.client.get(tree.base + "/search", params={"q": "从天而降"}).json()[0]["id"]
        == c["id"]
    )
    place(read(), 409)
    assert len(tree.read(n)["placements"]) == 1
    assert tree.read(n)["placements"][0]["current_version"] == 1
    tree.save(n, draft_text="改写后的独立稿")
    assert tree.read(n)["placements"][0]["current_version"] == 0
    tree.action(n, "trash")
    assert read()["content"] == expected
    tree.action(n, "restore")
    assert tree.read(n)["node"]["draft_text"] == "改写后的独立稿"
    assert read()["content"] == expected


def test_long_tree_projection(tree, tmp_path):
    import sqlite3
    from contextlib import closing

    with closing(sqlite3.connect(tmp_path / "data/novel.db")) as db, db:
        db.executemany(
            """INSERT INTO story_nodes(id,project_id,parent_id,kind,position,title,plot,draft_text,updated_at)
          VALUES(?,?,?,?,1,?,?,?,CURRENT_TIMESTAMP)""",
            (
                (
                    str(i),
                    tree.book["id"],
                    str(i - 1) if i else None,
                    "story" if i else "arc",
                    f"点{i}",
                    f"情节{i}",
                    "稿" * 1000,
                )
                for i in range(1100)
            ),
        )
    res = tree.read("1099")
    assert len(res["nodes"]) == 1100 and res["nodes"][-1]["depth"] == 1099
    assert all("draft_text" not in n and "plot" not in n for n in res["nodes"])
    text = tree.call("/1099/preview", mode="write")["prompt"]
    assert (
        len(text) < 6000
        and "情节1098" in text
        and "稿" * 100 not in text
        and "<omitted_ancestors>" in text
    )


def test_insertion_does_not_move_locked_nodes(tree):
    a = tree.add("首篇")
    b = tree.add("次篇")
    tree.action(b, "lock")
    old = tree.read(b)["node"]
    for i in range(12):
        tree.add("日常" + str(i), before_id=b)
    assert old == tree.read(b)["node"]
    tree.action(a, "trash")
    tree.action(a, "restore")


def test_recovery_scope_and_clock(tree, tmp_path):
    import sqlite3
    from contextlib import closing

    parent = tree.add("入山")
    child = tree.add("得剑", parent)
    other = Tree(tree.client)
    other.call(status=404, kind="story", parent_id=parent, title="不可跨书")
    tree.call(status=409, kind="arc", title="冲突", revision=0)
    tree.action(child, "trash")
    tree.action(parent, "trash")
    tree.action(child, "restore", 404)
    tree.action(parent, "restore")
    assert not tree.read()["nodes"][0]["parent_id"]
    assert [n["id"] for n in tree.read()["trash"]] == [child]
    with closing(sqlite3.connect(tmp_path / "data/novel.db")) as db, db:
        db.execute(
            "UPDATE story_nodes SET deleted_at=datetime('now','-31 days') WHERE id=?",
            (child,),
        )
    assert not tree.read()["trash"]
    tree.action(child, "restore", 409)


def test_legacy_dense_positions(tree, tmp_path):
    import sqlite3
    from contextlib import closing

    a = tree.add("甲")
    b = tree.add("乙")
    tree.action(b, "lock")
    with closing(sqlite3.connect(tmp_path / "data/novel.db")) as db, db:
        db.executemany("UPDATE story_nodes SET position=? WHERE id=?", [(1, a), (2, b)])
    f = tree.add("过渡", before_id=b)
    assert [x["id"] for x in tree.read()["nodes"]] == [a, f, b]
    assert tree.read(b)["node"]["position"] == 2
