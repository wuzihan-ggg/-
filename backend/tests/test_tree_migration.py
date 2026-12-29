import secrets
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.db import story_store
from app.main import create_app


@pytest.fixture
def legacy(tmp_path):
    (tmp_path / ".env").write_text(
        "LOCAL_ACCESS_PIN=123456\nJWT_SECRET=" + secrets.token_hex(32)
    )
    path = tmp_path / "data/novel.db"
    path.parent.mkdir()
    schema = Path(story_store.__file__).with_name("schema.sql").read_text("utf8")
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript(schema)
        db.execute(
            "INSERT INTO projects(id,title,style_guide) VALUES ('old','旧书','旧文风')"
        )
        db.execute(
            "INSERT INTO volumes(id,project_id,title,volume_order) VALUES ('v','old','旧卷',1)"
        )
        db.execute(
            "INSERT INTO chapters(id,project_id,volume_id,title,chapter_order,content) VALUES ('c','old','v','旧章',1,'旧正文')"
        )
    return path


def test_vacuum_before_upgrade_and_restart(legacy, tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        client.post("/api/auth/login", json={"pin": "123456"})
        book = client.get("/api/projects").json()[0]
        assert book["outline"] == "" and "旧文风" in book["style_guide"]
        assert client.get("/api/chapters/c").json()["content"] == "旧正文"
        update = {
            "title": "旧书",
            "style_guide": book["style_guide"],
            "outline": "新大纲",
            "base_updated_at": book["updated_at"],
        }
        assert client.patch("/api/projects/old", json=update).is_success
        assert client.patch("/api/projects/old", json=update).status_code == 409
    backups = legacy.parent / "backups"
    [snapshot] = list(backups.glob("before-story-tree-*.db"))
    with closing(sqlite3.connect(snapshot)) as db:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert db.execute("SELECT content FROM chapters").fetchone() == ("旧正文",)
        assert (
            len(
                db.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            )
            == 16
        )
    # A book created by a previous client between runs must also be visible.
    with closing(sqlite3.connect(legacy)) as db, db:
        db.execute("INSERT INTO projects(id,title) VALUES ('later','后来')")
    with TestClient(create_app(tmp_path)) as client:
        client.post("/api/auth/login", json={"pin": "123456"})
        books = {b["id"]: b["outline"] for b in client.get("/api/projects").json()}
        assert books == {"old": "新大纲", "later": ""}
        assert client.get("/api/projects/later/tree").json()["nodes"] == []
    assert list(backups.glob("*.db")) == [snapshot]


def test_backup_failure_keeps_original_schema(legacy, tmp_path, monkeypatch):
    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr(story_store, "backup", fail)
    with pytest.raises(OSError, match="disk full"):
        create_app(tmp_path)
    with closing(sqlite3.connect(legacy)) as db:
        assert not db.execute(
            "SELECT name FROM sqlite_master WHERE name LIKE 'story_%'"
        ).fetchall()
        assert db.execute("SELECT content FROM chapters").fetchone() == ("旧正文",)


def test_reject_partial_install(legacy, tmp_path):
    with closing(sqlite3.connect(legacy)) as db, db:
        db.execute("CREATE TABLE story_nodes(id TEXT)")
    with pytest.raises(RuntimeError, match="故事树存储不完整"):
        create_app(tmp_path)
