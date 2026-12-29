"""A project's story tree has an independent timeline until manual placement."""

from collections import defaultdict
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from ..services.story import digest, route, stream
from ..services.tree_prompt import story_prompt
from .studio import clean, now, one, require, rows, scoped, update, writable


class Version(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    revision: int = Field(ge=0)


class Branch(Version):
    title: str = Field(min_length=1, max_length=200)
    kind: Literal["arc", "story", "daily"]
    parent_id: str | None = None
    before_id: str | None = None


class Manuscript(Version):
    title: str = Field(min_length=1, max_length=200)
    plot: str
    characters: str
    environment: str
    equipment: str
    skills: str
    cultivation: str
    notes: str
    target_words: int = Field(ge=1, le=50000)
    draft_text: str


class Action(Version):
    action: Literal["up", "down", "trash", "restore", "lock", "unlock"]


class Placement(Version):
    chapter_id: str
    base_updated_at: str


class Compose(Version):
    mode: Literal["write", "revise", "polish"]
    instruction: str = Field(default="", max_length=4000)
    include_previous: bool = False
    candidate: str | None = None


class Send(Compose):
    preview_id: str


def tree_info(db, p, request=None):
    one(db, "projects", p)
    info = dict(
        db.execute("SELECT * FROM story_trees WHERE project_id=?", (p,)).fetchone()
    )
    if request:
        require(
            info["revision"] == request.revision,
            "故事树已在其他页面更新，请复制修改后重新载入",
            409,
        )
    return info


def advance(db, p, n):
    db.execute("UPDATE story_trees SET revision=revision+1 WHERE project_id=?", (p,))
    return {"id": n, "revision": tree_info(db, p)["revision"]}


def path_to(db, p, n, *, write=False, restore=False, unlock=False):
    """Walk to the root so a hidden or locked branch cannot be bypassed by ID."""
    if n is None:
        return []
    # One indexed walk for arbitrary depth. Read manuscript text only for the focused point.
    chain = rows(
        db,
        """
      WITH RECURSIVE lineage(id) AS (
        SELECT ? UNION
        SELECT parent_id FROM story_nodes s JOIN lineage l ON l.id=s.id
        WHERE s.project_id=? AND parent_id IS NOT NULL
      )
      SELECT s.id,s.project_id,s.parent_id,s.position,s.title,s.kind,s.is_locked,
             s.plot,s.characters,s.environment,s.equipment,s.skills,s.cultivation,
             s.notes,s.target_words,s.updated_at,s.deleted_at,
             CASE WHEN s.id=? THEN s.draft_text END AS draft_text,
             julianday('now')-julianday(s.deleted_at)<=30 AS recoverable
      FROM lineage l JOIN story_nodes s ON s.id=l.id WHERE s.project_id=?
    """,
        (n, p, n, p),
    )
    index = {row["id"]: row for row in chain}
    trail = []
    while n is not None:
        row = index.pop(n, None)
        require(row, "故事点不存在", 404)
        node = row
        if restore and not trail:
            require(node["recoverable"], "故事点不在可还原期限内", 409)
        else:
            require(not node["deleted_at"], "故事点或其上级已删除", 404)
        if write and (trail or not unlock):
            writable(node)
        trail.append(node)
        n = node["parent_id"]
    return trail[::-1]


def outline(db, p, *, full=False):
    cols = (
        "*"
        if full
        else "id,parent_id,kind,title,position,is_locked,deleted_at,draft_text<>'' AS has_draft"
    )
    groups = defaultdict(list)
    for node in rows(
        db,
        f"SELECT {cols}, julianday('now')-julianday(deleted_at)<=30 AS recoverable FROM story_nodes WHERE project_id=? ORDER BY parent_id,position",
        (p,),
    ):
        groups[node["parent_id"]].append(node)
    visible, trash = [], []
    stack = [(item, 0, False) for item in reversed(groups[None])]
    while stack:
        item, depth, locked = stack.pop()
        item.update(depth=depth, ancestor_locked=locked)
        if item["deleted_at"]:
            if item["recoverable"]:
                trash.append(item)
            continue
        visible.append(item)
        stack.extend(
            (child, depth + 1, locked or bool(item["is_locked"]))
            for child in reversed(groups[item["id"]])
        )
    return visible, trash


def unlocked_branch(db, p, n):
    locked = db.execute(
        """WITH RECURSIVE branch(id,is_locked) AS (
      SELECT id,is_locked FROM story_nodes WHERE id=? AND project_id=?
      UNION ALL SELECT s.id,s.is_locked FROM branch b JOIN story_nodes s ON s.parent_id=b.id
      WHERE s.project_id=? AND s.deleted_at IS NULL)
      SELECT 1 FROM branch WHERE is_locked LIMIT 1""",
        (n, p, p),
    ).fetchone()
    require(not locked, "分支内有锁定的故事点", 423)


# Leave room for daily interludes so a single insert rarely rewrites a sibling.
POSITION_STEP = 1 << 20


def before_position(db, project, parent, position):
    group = (project, parent)
    preceding = db.execute(
        "SELECT max(position) FROM story_nodes WHERE project_id=? AND parent_id IS ? AND position<?",
        (*group, position),
    ).fetchone()[0]
    if preceding is None:
        return position - POSITION_STEP
    if position - preceding > 1:
        return (position + preceding) // 2

    # Dense ranges include legacy sequential positions. Shift only an unlocked side.
    for condition, delta in ((">=", POSITION_STEP), ("<", -POSITION_STEP)):
        where = f"project_id=? AND parent_id IS ? AND position{condition}?"
        args = (*group, position)
        if not db.execute(
            f"SELECT 1 FROM story_nodes WHERE {where} AND is_locked=1 LIMIT 1", args
        ).fetchone():
            db.execute(
                f"UPDATE story_nodes SET position=position+? WHERE {where}",
                (delta, *args),
            )
            return position + delta // 2
    require(False, "插入位置两侧已锁定，请先解锁一侧", 423)


def export_tree(db, p, z):
    tree = tree_info(db, p)
    nodes, _ = outline(db, p, full=True)
    labels = {
        "plot": "情节",
        "characters": "人物",
        "environment": "环境",
        "equipment": "装备",
        "skills": "技能",
        "cultivation": "功法",
        "notes": "备注",
        "target_words": "目标字数",
        "draft_text": "独立稿",
    }
    contents = ["# 全书大纲", tree["outline"], "# 故事树"]
    path = []
    for item in nodes:
        path[item["depth"] :] = [item["title"]]
        kind = {"arc": "大故事", "story": "小故事", "daily": "日常"}[item["kind"]]
        contents.append(f"## {kind} · " + " / ".join(path))
        contents.extend(
            f"### {label}\n\n{item[k]}" for k, label in labels.items() if item[k]
        )
    z.writestr("故事树.md", "\n\n".join(contents))


def register(api, tx, env):
    router = APIRouter(prefix="/projects/{p}/tree")

    @router.get("")
    def read(p: str, focus: str | None = None):
        with tx() as db:
            info = tree_info(db, p)
            nodes, trash = outline(db, p)
            result = {"revision": info["revision"], "nodes": nodes, "trash": trash}
            if focus:
                result["node"] = path_to(db, p, focus)[-1]
                result["versions"] = rows(
                    db,
                    "SELECT id,saved_at,length(draft_text) size FROM story_versions WHERE node_id=? ORDER BY id DESC",
                    (focus,),
                )
                result["placements"] = rows(
                    db,
                    """SELECT c.id AS chapter_id,c.title,c.chapter_order,a.placed_at,
                  a.draft_digest=? AS current_version FROM story_placements a
                  JOIN chapters c ON a.chapter_id=c.id JOIN volumes v ON c.volume_id=v.id
                  WHERE a.node_id=? AND c.deleted_at IS NULL AND v.deleted_at IS NULL ORDER BY a.placed_at DESC""",
                    (digest(result["node"]["draft_text"].strip()), focus),
                )
            return result

    @router.get("/{n}/versions/{vid}")
    def history(p: str, n: str, vid: int):
        with tx() as db:
            tree_info(db, p)
            path_to(db, p, n)
            row = db.execute(
                "SELECT draft_text FROM story_versions WHERE node_id=? AND id=?",
                (n, vid),
            ).fetchone()
            require(row, "历史稿不存在", 404)
            return dict(row)

    @router.post("", status_code=201)
    def add(p: str, d: Branch):
        with tx(True) as db:
            tree_info(db, p, d)
            path_to(db, p, d.parent_id, write=True)
            require(d.title.strip(), "请填写故事点名称")
            if d.kind == "daily":
                require(d.before_id, "请选择插入位置")
                target = path_to(db, p, d.before_id)[-1]
                require(target["parent_id"] == d.parent_id, "插入位置不属于同一分支")
                pos = before_position(db, p, d.parent_id, target["position"])
            else:
                require(
                    d.before_id is None and (d.kind == "arc") == (d.parent_id is None),
                    "大故事位于主干，小故事需指定上级",
                )
                pos = db.execute(
                    "SELECT coalesce(max(position),0)+? FROM story_nodes WHERE project_id=? AND parent_id IS ?",
                    (POSITION_STEP, p, d.parent_id),
                ).fetchone()[0]
            n = str(uuid4())
            db.execute(
                "INSERT INTO story_nodes(id,project_id,parent_id,title,kind,position,updated_at) VALUES(?,?,?,?,?,?,?)",
                (n, p, d.parent_id, d.title.strip(), d.kind, pos, now()),
            )
            return advance(db, p, n)

    @router.put("/{n}")
    def save(p: str, n: str, d: Manuscript):
        with tx(True) as db:
            tree_info(db, p, d)
            item = path_to(db, p, n, write=True)[-1]
            require(d.title.strip(), "请填写故事点名称")
            if item["draft_text"] and item["draft_text"] != d.draft_text:
                db.execute(
                    "INSERT INTO story_versions(node_id,draft_text,saved_at) VALUES(?,?,?)",
                    (n, item["draft_text"], now()),
                )
            values = d.model_dump(exclude={"revision"})
            values["title"] = d.title.strip()
            update(db, "story_nodes", n, values)
            return advance(db, p, n)

    @router.post("/{n}/action")
    def action(p: str, n: str, d: Action):
        with tx(True) as db:
            tree_info(db, p, d)
            op = d.action
            item = path_to(
                db, p, n, write=True, restore=op == "restore", unlock=op == "unlock"
            )[-1]
            if op in ("lock", "unlock"):
                values = {"is_locked": int(op == "lock")}
            elif op in ("trash", "restore"):
                if op == "trash":
                    unlocked_branch(db, p, n)
                values = {"deleted_at": now() if op == "trash" else None}
            else:
                cond = (
                    "< ? ORDER BY position DESC"
                    if op == "up"
                    else "> ? ORDER BY position"
                )
                neighbor = db.execute(
                    f"SELECT id,position FROM story_nodes WHERE project_id=? AND parent_id IS ? AND deleted_at IS NULL AND position {cond} LIMIT 1",
                    (p, item["parent_id"], item["position"]),
                ).fetchone()
                require(neighbor, "已到分支边界")
                unlocked_branch(db, p, n)
                unlocked_branch(db, p, neighbor["id"])
                update(
                    db, "story_nodes", neighbor["id"], {"position": item["position"]}
                )
                values = {"position": neighbor["position"]}
            update(db, "story_nodes", n, values)
            return advance(db, p, n)

    @router.post("/{n}/place")
    def place(p: str, n: str, d: Placement):
        with tx(True) as db:
            tree_info(db, p, d)
            item = path_to(db, p, n, write=True)[-1]
            chapter = scoped(db, "chapters", d.chapter_id, p)
            writable(chapter)
            require(
                chapter["updated_at"] == d.base_updated_at,
                "目标章已变化，请重新选择",
                409,
            )
            text = item["draft_text"]
            require(text.strip(), "请先保存独立稿")
            added = db.execute(
                "INSERT OR IGNORE INTO story_placements VALUES(?,?,?,?)",
                (n, d.chapter_id, digest(text.strip()), now()),
            )
            require(added.rowcount, "这一版已放入目标章", 409)
            original = chapter["content"] or ""
            body = original + ("\n\n" if original else "") + text
            update(
                db,
                "chapters",
                d.chapter_id,
                clean(db, "chapters", p, {"content": body}),
            )
            return advance(db, p, n)

    def prepare(db, p, n, d):
        info = tree_info(db, p, d)
        path = path_to(db, p, n, write=True)
        current = path[-1]
        previous = ""
        if d.include_previous:
            row = db.execute(
                """SELECT substr(draft_text,-800) FROM story_nodes WHERE project_id=? AND parent_id IS ?
              AND position<? AND deleted_at IS NULL ORDER BY position DESC LIMIT 1""",
                (p, current["parent_id"], current["position"]),
            ).fetchone()
            previous = row[0] if row else ""
        book = one(db, "projects", p)
        source = d.candidate if d.candidate is not None else current["draft_text"]
        require(current["plot"].strip(), "请先保存大概情节")
        require(d.mode == "write" or source.strip(), "请先准备要修改或润色的稿件")
        prompt = story_prompt(
            book, info["outline"], path, previous, d.mode, d.instruction, source
        )
        model = route(db, "drafting")
        return (
            model,
            prompt,
            digest([p, n, d.revision, book["updated_at"], model, prompt]),
        )

    @router.post("/{n}/preview")
    def preview(p: str, n: str, d: Compose):
        with tx() as db:
            model, prompt, key = prepare(db, p, n, d)
            return {
                "prompt": prompt,
                "estimated_tokens": len(prompt),
                "max_tokens": model["max_tokens"],
                "preview_id": key,
                "model": model["model_name"],
                "gateway": model["base_url"],
            }

    @router.post("/{n}/generate")
    async def generate(p: str, n: str, d: Send):
        with tx() as db:
            model, prompt, key = prepare(db, p, n, d)
            require(key == d.preview_id, "大纲、文风或模型已变化，请重新预览", 409)
        return await stream(model, env, prompt, p, None, tx)

    api.include_router(router)
