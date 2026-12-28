from contextlib import closing
from pathlib import Path
from uuid import uuid4
import sqlite3

TABLES = {"story_trees", "story_nodes", "story_placements", "story_versions"}


def backup(db, path: Path, prefix=""):
    folder = path.parent / "backups"
    folder.mkdir(exist_ok=True)
    dest = folder / f"{prefix}{uuid4()}.db"
    db.execute("VACUUM INTO ?", (str(dest),))
    with closing(sqlite3.connect(dest)) as copy:
        if (
            copy.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
            or copy.execute("PRAGMA foreign_key_check").fetchone()
        ):
            raise RuntimeError("书库备份检查失败，已停止操作")
    return dest


def install(db, path: Path, existing: set[str]):
    if TABLES <= existing:
        return
    if TABLES & existing:
        raise RuntimeError("故事树存储不完整，请检查迁移前备份")
    if existing:
        backup(db, path, "before-story-tree-")
    ddl = Path(__file__).with_name("story_tree.sql").read_text("utf8")
    with db:
        db.executescript("BEGIN IMMEDIATE;\n" + ddl)
        db.execute("INSERT INTO story_trees(project_id) SELECT id FROM projects")
