from contextlib import closing, contextmanager
from datetime import datetime, timezone
from uuid import uuid4, UUID
import json, sqlite3, io, zipfile
from fastapi import HTTPException, Response, Request
from ..services.story import snapshot, check, register_ai

fields = {
    "volumes": "title outline status",
    "chapters": "title status outline_goal content",
    "scenes": "title location_id plotline_id pov_character_id story_time_label mood_tone beat_sheet target_words draft_text",
    "characters": "name aliases_json role_tier core_persona speech_style appearance faction",
    "locations": "name parent_id atmosphere spatial_layout local_rules",
    "plotlines": "name plot_type description color_hex status",
    "foreshadowings": "plotline_id title description expected_payoff status planted_chapter_id last_touched_chapter_id resolved_chapter_id target_resolve_hint",
    "sparks": "content tags_json source status client_device_id client_updated_at",
    "character_state_logs": "character_id chapter_id life_status power_level location_id affiliation condition_note inventory_delta_json secrets_delta_json change_reason",
    "relationship_events": "source_char_id target_char_id chapter_id is_bidirectional surface_relation true_stance trust_score trigger_event",
}
refs = {
    **dict.fromkeys(
        ["character_id", "pov_character_id", "source_char_id", "target_char_id"],
        "characters",
    ),
    **dict.fromkeys(
        [
            "chapter_id",
            "planted_chapter_id",
            "last_touched_chapter_id",
            "resolved_chapter_id",
        ],
        "chapters",
    ),
    "parent_id": "locations",
    "location_id": "locations",
    "plotline_id": "plotlines",
    "volume_id": "volumes",
    "foreshadowing_id": "foreshadowings",
}
order = {
    "volumes": "volume_order",
    "chapters": "chapter_order",
    "scenes": "scene_order",
}
soft = {
    "projects",
    "volumes",
    "chapters",
    "characters",
    "locations",
    "foreshadowings",
    "plotlines",
    "sparks",
}


def now():
    return datetime.now(timezone.utc).isoformat()


def require(ok, msg="数据无效", code=422):
    if not ok:
        raise HTTPException(code, msg)


def rows(db, sql, args=()):
    return [dict(r) for r in db.execute(sql, args)]


def one(db, t, i, deleted=False):
    require(t in fields or t == "projects", code=404)
    r = db.execute(f"SELECT * FROM {t} WHERE id=?", (i,)).fetchone()
    require(r, "记录不存在", 404)
    a = dict(r)
    require(deleted or not a.get("deleted_at"), "已删除", 404)
    if t == "chapters":
        one(db, "volumes", a["volume_id"])
    if (
        t in ("scenes", "relationship_events", "character_state_logs")
        and a["chapter_id"]
    ):
        one(db, "chapters", a["chapter_id"])
    if a.get("project_id"):
        one(db, "projects", a["project_id"])
    return a


def writable(a):
    require(not a.get("is_locked"), "已锁定", 423)


def scoped(db, t, i, p):
    a = one(db, t, i)
    require(a.get("project_id") == p, "引用不属于本书")
    return a


def guard(db, t, a):
    writable(a)
    if t == "scenes":
        writable(one(db, "chapters", a["chapter_id"]))


def clean(db, t, p, data, i=None):
    d = {k: data[k] for k in fields[t].split() if k in data}
    for k, v in d.items():
        if k in refs and v is not None:
            a = scoped(db, refs[k], v, p)
            if t in ("character_state_logs", "relationship_events"):
                writable(a)
            if k == "parent_id":
                seen = {i}
                while True:
                    require(a["id"] not in seen, "地点不能循环引用")
                    seen.add(a["id"])
                    if not a["parent_id"]:
                        break
                    a = scoped(db, "locations", a["parent_id"], p)
        if k in ("title", "name", "content") and t != "chapters":
            require(isinstance(v, str) and v.strip(), "请填写内容")
        if k.endswith("_json"):
            obj = json.loads(v)
            if "delta" in k:
                keys = (
                    ("add", "remove")
                    if k.startswith("inventory")
                    else ("learned", "exposed")
                )
                require(
                    isinstance(obj, dict)
                    and set(obj) <= set(keys)
                    and all(
                        isinstance(l, list) and all(isinstance(x, str) for x in l)
                        for l in obj.values()
                    )
                )
            else:
                require(isinstance(obj, list) and all(isinstance(x, str) for x in obj))
    if t == "chapters" and "content" in d:
        require(isinstance(d["content"], str))
        d["word_count"] = len("".join(d["content"].split()))
    if t == "sparks":
        require(d.get("status") != "promoted")
    return d


def update(db, t, i, d):
    if t != "plotlines":
        d["updated_at"] = now()
    require(d)
    db.execute(
        f"UPDATE {t} SET " + ",".join(k + "=?" for k in d) + " WHERE id=?",
        (*d.values(), i),
    )


def create(db, t, p, data, ident=None):
    require(t in fields, "未知类型", 404)
    if p:
        one(db, "projects", p)
    d = clean(db, t, p, data)
    d["id"] = ident or str(uuid4())
    owner = "project_id"
    parent = p
    if t == "scenes":
        owner = "chapter_id"
        parent = data["chapter_id"]
        writable(scoped(db, "chapters", parent, p))
    if t == "chapters":
        d["volume_id"] = scoped(db, "volumes", data["volume_id"], p)["id"]
    d[owner] = parent
    if t in order:
        n = db.execute(
            f"SELECT coalesce(max({order[t]}),0)+1 FROM {t} WHERE {owner}=?", (parent,)
        ).fetchone()[0]
        if t == "scenes":
            require(n <= 4, "每章最多四场")
        d[order[t]] = n
    if t in soft - {"plotlines"} or t == "scenes":
        d["updated_at"] = now()
    db.execute(
        f"INSERT INTO {t} ({','.join(d)}) VALUES ({','.join('?' for _ in d)})",
        tuple(d.values()),
    )
    return one(db, t, d["id"])


def register(api, connect, path, env):
    @contextmanager
    def tx(write=False):
        with closing(connect()) as db, db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            try:
                yield db
            except (
                ValueError,
                KeyError,
                TypeError,
                sqlite3.IntegrityError,
                sqlite3.ProgrammingError,
            ) as exc:
                raise HTTPException(422, "字段或关联无效") from exc

    with closing(connect()) as db:
        db.executescript("""
  CREATE VIRTUAL TABLE IF NOT EXISTS chapter_search USING fts5(content,tokenize='trigram');
  CREATE TRIGGER IF NOT EXISTS search_add AFTER INSERT ON chapters BEGIN
  INSERT INTO chapter_search(rowid,content) VALUES(new.rowid,new.content); END;
  CREATE TRIGGER IF NOT EXISTS search_change AFTER UPDATE OF content ON chapters BEGIN
  DELETE FROM chapter_search WHERE rowid=old.rowid;
  INSERT INTO chapter_search(rowid,content) VALUES(new.rowid,new.content); END;
  INSERT INTO chapter_search(rowid,content) SELECT rowid,content FROM chapters WHERE rowid NOT IN (SELECT rowid FROM chapter_search);
  """)

    @api.get("/auth/session")
    def session():
        return {"authenticated": True}

    @api.post("/auth/logout")
    def logout(response: Response):
        response.delete_cookie("session")
        return {}

    @api.get("/projects/{p}/lanes")
    def lanes(p: str):
        with tx() as db:
            one(db, "projects", p)
            return rows(
                db,
                """SELECT l.name,l.id line_id,l.color_hex,c.chapter_order,c.title chapter,s.title scene,s.chapter_id FROM scenes s JOIN chapters c ON c.id=s.chapter_id JOIN volumes v ON v.id=c.volume_id LEFT JOIN plotlines l ON l.id=s.plotline_id AND l.deleted_at IS NULL AND l.project_id=c.project_id WHERE c.project_id=? AND c.deleted_at IS NULL AND v.deleted_at IS NULL ORDER BY c.chapter_order,s.scene_order""",
                (p,),
            )

    @api.post("/chapters/{cid}/append")
    def append(cid: str, data: dict):
        with tx(True) as db:
            c = one(db, "chapters", cid)
            writable(c)
            s = one(db, "scenes", data["scene_id"])
            require(s["chapter_id"] == cid)
            require(
                data["base_updated_at"] == c["updated_at"]
                and data["scene_version"] == s["updated_at"],
                "原稿或场景已变化",
                409,
            )
            raw = data["draft_text"]
            require(isinstance(raw, str) and raw.strip())
            body = c["content"] + ("\n\n" if c["content"] else "") + raw
            update(db, "scenes", s["id"], {"draft_text": raw})
            update(
                db,
                "chapters",
                cid,
                clean(db, "chapters", c["project_id"], {"content": body}),
            )
            return one(db, "chapters", cid)

    @api.get("/projects/{p}/search")
    def search(p: str, q: str):
        with tx() as db:
            one(db, "projects", p)
            require(q.strip())
            sql = """SELECT c.id,c.title,substr(c.content,max(1,instr(c.content,?)-25),80) snippet FROM chapters c JOIN volumes v ON v.id=c.volume_id WHERE c.project_id=? AND v.deleted_at IS NULL AND c.deleted_at IS NULL AND instr(c.content,?)"""
            args = [q, p, q]
            if len(q) >= 3:
                sql += " AND c.rowid IN (SELECT rowid FROM chapter_search WHERE chapter_search MATCH ?)"
                args.append('"' + q.replace('"', '""') + '"')
            return rows(db, sql + " ORDER BY chapter_order", args)

    @api.post("/projects/{p}/reorder")
    def reorder(p: str, data: dict):
        with tx(True) as db:
            t = data["resource"]
            k = order[t]
            ids = data["ordered_ids"]
            parent = p
            col = "project_id"
            flt = " AND deleted_at IS NULL"
            one(db, "projects", p)
            if t == "scenes":
                parent = data["chapter_id"]
                col = "chapter_id"
                flt = ""
                writable(scoped(db, "chapters", parent, p))
            if t == "chapters":
                flt += " AND volume_id IN (SELECT id FROM volumes WHERE deleted_at IS NULL)"
            # Permute only live slots. Deleted rows keep their positions for restoration.
            old = rows(
                db,
                f"SELECT id,{k} FROM {t} WHERE {col}=?" + flt + f" ORDER BY {k}",
                (parent,),
            )
            current = [x["id"] for x in old]
            require(
                isinstance(ids, list)
                and len(ids) == len(old)
                and set(ids) == set(current),
                "目录已变，请刷新",
                409,
            )
            require(data.get("base_ids", current) == current, "顺序已变，请刷新", 409)
            targets = {i: r[k] for i, r in zip(ids, old)}
            for r in old:
                n = targets[r["id"]]
                if n != r[k]:
                    if t == "volumes":
                        require(
                            not db.execute(
                                "SELECT 1 FROM chapters WHERE volume_id=? AND is_locked=1",
                                (r["id"],),
                            ).fetchone(),
                            "包含锁定章节",
                            423,
                        )
                    guard(db, t, one(db, t, r["id"]))
                    update(db, t, r["id"], {k: n})
            return ids

    @api.get("/chapters/{cid}/scenes")
    def scenes(cid: str):
        with tx() as db:
            one(db, "chapters", cid)
            return [
                scene(db, r["id"])
                for r in db.execute(
                    "SELECT id FROM scenes WHERE chapter_id=? ORDER BY scene_order",
                    (cid,),
                )
            ]

    @api.post("/chapters/{cid}/scenes", status_code=201)
    def add_scene(cid: str, data: dict):
        with tx(True) as db:
            return create(
                db,
                "scenes",
                one(db, "chapters", cid)["project_id"],
                dict(data, chapter_id=cid),
            )

    def scene(db, sid):
        s = one(db, "scenes", sid)
        for key, kind in [
            ("characters", "character"),
            ("foreshadowings", "foreshadowing"),
        ]:
            s[key] = rows(
                db, f"SELECT * FROM scene_{kind}_bindings WHERE scene_id=?", (sid,)
            )
        return s

    @api.put("/scenes/{sid}/bindings")
    def bind(sid: str, data: dict):
        with tx(True) as db:
            s = scene(db, sid)
            guard(db, "scenes", s)
            require(
                data.get("base_updated_at", s["updated_at"]) == s["updated_at"],
                "版本冲突",
                409,
            )
            c = one(db, "chapters", s["chapter_id"])
            for key, kind, idkey, keys in [
                (
                    "characters",
                    "character",
                    "character_id",
                    ["presence_type", "scene_goal"],
                ),
                (
                    "foreshadowings",
                    "foreshadowing",
                    "foreshadowing_id",
                    ["action_type", "note"],
                ),
            ]:
                seen = set()
                for item in data[key]:
                    i = item[idkey]
                    require(i not in seen)
                    seen.add(i)
                    scoped(db, key, i, c["project_id"])
                    db.execute(
                        f"""INSERT INTO scene_{kind}_bindings VALUES(?,?,?,?) ON CONFLICT(scene_id,{idkey}) DO UPDATE SET {keys[0]}=excluded.{keys[0]}, {keys[1]}=excluded.{keys[1]}""",
                        (sid, i, item[keys[0]], item.get(keys[1])),
                    )
                require(
                    all(x[idkey] in seen for x in s[key]),
                    "绑定尚无软删除字段，暂不支持移除",
                )
            update(db, "scenes", sid, clean(db, "scenes", c["project_id"], data))
            out = scene(db, sid)
            out["warnings"] = check(db, c, out, data)
            return out

    @api.get("/chapters/{cid}/snapshot")
    def snap(cid: str):
        with tx() as db:
            c = one(db, "chapters", cid)
            return snapshot(db, c["project_id"], c["chapter_order"])

    @api.get("/projects/{p}/offline-bundle")
    def bundle(p: str):
        with tx() as db:
            one(db, "projects", p)
            return dict(
                snapshot(db, p, 2**60),
                project_id=p,
                generated_at=now(),
                locations=listing(db, p, "locations"),
                foreshadowings=listing(db, p, "foreshadowings"),
                summaries=rows(
                    db,
                    "SELECT id,title,summary FROM chapters WHERE project_id=? AND deleted_at IS NULL AND volume_id IN (SELECT id FROM volumes WHERE deleted_at IS NULL) ORDER BY chapter_order DESC LIMIT 10",
                    (p,),
                ),
            )

    @api.get("/sparks")
    def sparks(project_id: str | None = None):
        with tx() as db:
            if project_id:
                one(db, "projects", project_id)
            return rows(
                db,
                "SELECT * FROM sparks WHERE project_id IS ? AND deleted_at IS NULL ORDER BY created_at DESC",
                (project_id,),
            )

    @api.post("/sparks", status_code=201)
    def spark(data: dict):
        with tx(True) as db:
            return create(db, "sparks", data.get("project_id"), data)

    @api.post("/sparks/{i}/promote")
    def promote(i: str, data: dict):
        with tx(True) as db:
            a = one(db, "sparks", i)
            p = a["project_id"]
            one(db, "projects", p)
            if a["promoted_entity_id"]:
                return a
            t = data["promoted_entity_type"]
            require(t in ("chapters", "characters", "locations", "foreshadowings"))
            if t == "chapters":
                target = scoped(db, t, data["promoted_entity_id"], p)
                writable(target)
            else:
                target = create(db, t, p, data)
            update(
                db,
                "sparks",
                i,
                dict(
                    status="promoted",
                    promoted_entity_type=t,
                    promoted_entity_id=target["id"],
                ),
            )
            return one(db, "sparks", i)

    @api.post("/sync/push")
    def push(data: dict):
        out = dict(acked=[], conflicts=[], errors=[])
        for key in ("sparks", "drafts"):
            for item in data.get(key, []):
                spark = key == "sparks"
                if not isinstance(item, dict):
                    out["errors"].append(dict(status=422, detail="缺少记录"))
                    continue
                i = item.get("id" if spark else "scene_id")
                ref = {"id" if spark else "scene_id": i}
                try:
                    with tx(True) as db:
                        if spark:
                            require(isinstance(i, str))
                            UUID(i)
                            p = item.get("project_id")
                            d = clean(
                                db,
                                "sparks",
                                p,
                                {
                                    k: item[k]
                                    for k in (
                                        "content",
                                        "client_updated_at",
                                        "client_device_id",
                                        "tags_json",
                                        "source",
                                    )
                                    if k in item
                                },
                            )
                            dt = datetime.fromisoformat(d["client_updated_at"])
                            require(dt.tzinfo and d["content"])
                            if db.execute(
                                "SELECT id FROM sparks WHERE id=?", (i,)
                            ).fetchone():
                                a = scoped(db, "sparks", i, p)
                                old = datetime.fromisoformat(a["client_updated_at"])
                                if not old.tzinfo:
                                    old = old.replace(tzinfo=timezone.utc)
                                if dt < old or (
                                    dt == old and any(a[k] != v for k, v in d.items())
                                ):
                                    out["conflicts"].append(a)
                                    continue
                                if dt > old:
                                    require(
                                        not a["promoted_entity_id"],
                                        "已升格，请另存",
                                        409,
                                    )
                                    update(db, "sparks", i, d)
                            else:
                                create(db, "sparks", p, d, i)
                            ref["client_updated_at"] = d["client_updated_at"]
                        else:
                            a = one(db, "scenes", i)
                            guard(db, "scenes", a)
                            if item.get("project_id"):
                                scoped(
                                    db, "chapters", a["chapter_id"], item["project_id"]
                                )
                            if a["beat_sheet"] != item["beat_sheet"]:
                                if a["updated_at"] != item["base_updated_at"]:
                                    out["conflicts"].append(
                                        dict(
                                            ref,
                                            beat_sheet=a["beat_sheet"],
                                            updated_at=a["updated_at"],
                                        )
                                    )
                                    continue
                                update(
                                    db, "scenes", i, {"beat_sheet": item["beat_sheet"]}
                                )
                            ref["updated_at"] = one(db, "scenes", i)["updated_at"]
                    out["acked"].append(ref)
                except HTTPException as e:
                    out["errors"].append(
                        dict(ref, status=e.status_code, detail=e.detail)
                    )
        return out

    @api.get("/projects/{p}/trash")
    def trash(p: str):
        with tx() as db:
            one(db, "projects", p)
            return [
                dict(a, resource=t)
                for t in sorted(soft - {"projects"})
                for a in rows(
                    db,
                    f"SELECT id,deleted_at,{'name' if t in ('characters', 'locations', 'plotlines') else 'content' if t == 'sparks' else 'title'} FROM {t} WHERE project_id=? AND deleted_at IS NOT NULL AND julianday('now')-julianday(deleted_at)<=30",
                    (p,),
                )
            ]

    @api.post("/backups")
    def backup():
        folder = path.parent / "backups"
        folder.mkdir(exist_ok=True)
        dest = folder / (str(uuid4()) + ".db")
        with closing(connect()) as db:
            db.execute("VACUUM INTO ?", (str(dest),))
        with closing(sqlite3.connect(dest)) as db:
            require(
                db.execute("pragma integrity_check").fetchone()[0] == "ok"
                and not db.execute("pragma foreign_key_check").fetchall(),
                "备份校验失败",
                500,
            )
        return {"filename": dest.name}

    @api.get("/projects/{p}/export")
    def export(p: str):
        buf = io.BytesIO()
        with tx() as db, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            book = one(db, "projects", p)
            z.writestr(
                "作品.md",
                "# "
                + book["title"]
                + "\n"
                + (book["world_rules"] or "")
                + "\n"
                + (book["style_guide"] or ""),
            )
            for v in listing(db, p, "volumes"):
                folder = f"卷{v['volume_order']:04}"
                z.writestr(
                    folder + "/卷纲.md", "# " + v["title"] + "\n" + (v["outline"] or "")
                )
                for c in rows(
                    db,
                    "SELECT * FROM chapters WHERE volume_id=? AND deleted_at IS NULL ORDER BY chapter_order",
                    (v["id"],),
                ):
                    z.writestr(
                        folder + f"/{c['chapter_order']:06}.md",
                        "# " + c["title"] + "\n\n" + c["content"],
                    )
            for t in [
                "characters",
                "locations",
                "foreshadowings",
                "plotlines",
                "character_state_logs",
                "relationship_events",
            ]:
                z.writestr(
                    "设定/" + t + ".md",
                    "\n\n".join(
                        "## "
                        + a.get("name", a.get("title", a["id"]))
                        + "\n\n"
                        + "\n".join(
                            f"- {k}：{v}" for k, v in a.items() if v is not None
                        )
                        for a in listing(db, p, t)
                    ),
                )
        return Response(
            buf.getvalue(),
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="book.zip"'},
        )

    register_ai(api, tx, env, one, scene, create, update, writable, scoped)

    def listing(db, p, t):
        one(db, "projects", p)
        require(t in fields and t != "scenes", code=404)
        cols = (
            "id,volume_id,chapter_order,title,status,word_count,is_locked,updated_at"
            if t == "chapters"
            else "*"
        )
        flt = (
            " AND deleted_at IS NULL"
            if t in soft
            else " AND (chapter_id IS NULL OR chapter_id IN (SELECT id FROM chapters WHERE deleted_at IS NULL AND volume_id IN (SELECT id FROM volumes WHERE deleted_at IS NULL)))"
        )
        if t == "chapters":
            flt += " AND volume_id IN (SELECT id FROM volumes WHERE deleted_at IS NULL)"
        return rows(
            db,
            f"SELECT {cols} FROM {t} WHERE project_id=?"
            + flt
            + " ORDER BY "
            + order.get(t, "rowid"),
            (p,),
        )

    @api.get("/projects/{p}/{t}")
    def listing_api(p: str, t: str):
        with tx() as db:
            return listing(db, p, t)

    @api.post("/projects/{p}/{t}", status_code=201)
    def add(p: str, t: str, data: dict):
        require(t not in ("scenes", "sparks"))
        with tx(True) as db:
            return create(db, t, p, data)

    @api.get("/{t}/{i}")
    def detail(t: str, i: str):
        with tx() as db:
            return one(db, t, i)

    @api.patch("/{t}/{i}")
    def edit(t: str, i: str, data: dict):
        require(t in soft - {"projects"} or t == "scenes")
        with tx(True) as db:
            a = one(db, t, i)
            guard(db, t, a)
            if "updated_at" in a:
                require(
                    data.get("base_updated_at") == a["updated_at"],
                    "版本冲突，请保留原稿再刷新",
                    409,
                )
            pid = (
                one(db, "chapters", a["chapter_id"])["project_id"]
                if t == "scenes"
                else a.get("project_id")
            )
            d = clean(db, t, pid, data, i)
            if t == "sparks":
                d["client_updated_at"] = now()
                require(not a["promoted_entity_id"])
            require(d)
            update(db, t, i, d)
            return one(db, t, i)

    @api.patch("/{t}/{i}/lock")
    def lock(t: str, i: str, data: dict):
        with tx(True) as db:
            a = one(db, t, i)
            require("is_locked" in a and data["is_locked"] in (0, 1))
            update(db, t, i, {"is_locked": data["is_locked"]})
            return one(db, t, i)

    def remove(t, i, restore):
        require(t in soft)
        with tx(True) as db:
            a = one(db, t, i, restore)
            guard(db, t, a)
            if restore:
                require(
                    db.execute(
                        "SELECT julianday('now')-julianday(?)<=30", (a["deleted_at"],)
                    ).fetchone()[0],
                    "无法还原",
                )
            if t in ("volumes", "projects"):
                for table, col in (
                    [("chapters", "volume_id")]
                    if t == "volumes"
                    else [
                        (x, "project_id")
                        for x in ["chapters", "characters", "locations"]
                    ]
                ):
                    require(
                        not db.execute(
                            f"SELECT 1 FROM {table} WHERE {col}=? AND is_locked=1", (i,)
                        ).fetchone(),
                        "包含锁定项",
                        423,
                    )
            update(db, t, i, {"deleted_at": None if restore else now()})
            return one(db, t, i) if restore else Response(status_code=204)

    @api.delete("/{t}/{i}")
    def delete(t: str, i: str):
        return remove(t, i, False)

    @api.post("/{t}/{i}/restore")
    def restore(t: str, i: str):
        return remove(t, i, True)
