import json, hashlib, httpx, jsonschema

from pathlib import Path
from uuid import uuid4
from xml.sax.saxutils import escape
from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict
from .context_compiler import compile_style, read_guide
from .llm_router import complete, check_destination


def dump(o):
    return json.dumps(o, ensure_ascii=False, sort_keys=True)


def digest(o):
    return hashlib.sha256(dump(o).encode()).hexdigest()


def query(db, q, *a):
    return [dict(r) for r in db.execute(q, a)]


def ensure(b, m="数据无效", code=422):
    if not b:
        raise HTTPException(code, m)


def cards(db, t, p):
    return {
        a["id"]: a
        for a in query(
            db, f"SELECT * FROM {t} WHERE project_id=? AND deleted_at IS NULL", p
        )
    }


def snapshot(db, p, n):
    people = cards(db, "characters", p)
    edges = {}

    def events(t):
        return query(
            db,
            f"""SELECT e.* FROM {t} e LEFT JOIN chapters c ON c.id=e.chapter_id LEFT JOIN volumes v ON v.id=c.volume_id
  WHERE e.project_id=? AND (e.chapter_id IS NULL OR (c.project_id=? AND c.deleted_at IS NULL AND v.deleted_at IS NULL))
  AND coalesce(c.chapter_order,0)<? ORDER BY coalesce(c.chapter_order,0),e.created_at,e.id""",
            p,
            p,
            n,
        )

    for person in people.values():
        person.update(inventory=[], secrets=[])
    for a in events("character_state_logs"):
        b = people.get(a["character_id"])
        if not b:
            continue
        for k in [
            "life_status",
            "location_id",
            "power_level",
            "affiliation",
            "condition_note",
        ]:
            if a[k] is not None:
                b[k] = a[k]
        for field, add, rem in [
            ("inventory", "add", "remove"),
            ("secrets", "learned", "exposed"),
        ]:
            delta = json.loads(a[field + "_delta_json"] or "{}")
            b[field] = sorted(
                (set(b[field]) | set(delta.get(add, []))) - set(delta.get(rem, []))
            )
    for a in events("relationship_events"):
        i, j = a["source_char_id"], a["target_char_id"]
        if i in people and j in people:
            edges[i, j] = a
            if a["is_bidirectional"]:
                edges[j, i] = dict(a, source_char_id=j, target_char_id=i)
    return dict(characters=list(people.values()), relationships=list(edges.values()))


def history(db, c):
    p = c["project_id"]
    n = c["chapter_order"]
    chapters = query(
        db,
        """SELECT c.id,c.title,c.chapter_order,c.summary,c.updated_at FROM chapters c JOIN volumes v ON v.id=c.volume_id WHERE c.project_id=? AND c.deleted_at IS NULL AND v.deleted_at IS NULL AND chapter_order<? ORDER BY chapter_order DESC""",
        p,
        n,
    )
    idx = {x["id"]: x["chapter_order"] for x in chapters}
    fs = cards(db, "foreshadowings", p)
    # Reconstruct approved actions in their current chapter order.
    actions = query(
        db,
        """SELECT a.payload_json,a.chapter_id FROM state_change_proposals a
         JOIN chapters c ON c.id=a.chapter_id JOIN volumes v ON v.id=c.volume_id
         WHERE a.project_id=? AND a.proposal_type='foreshadowing_update' AND a.status='approved'
         AND c.deleted_at IS NULL AND v.deleted_at IS NULL AND c.chapter_order<?
         ORDER BY c.chapter_order,a.reviewed_at,a.rowid""",
        p,
        n,
    )
    latest = {}
    for action in actions:
        body = json.loads(action["payload_json"])
        value = body.get("value", body)
        latest[value["foreshadowing_id"]] = (value["new_status"], action["chapter_id"])
    for f in fs.values():
        for key, status in [
            ("resolved_chapter_id", "advanced"),
            ("last_touched_chapter_id", "planted"),
            ("planted_chapter_id", "planned"),
        ]:
            if f[key] and f[key] not in idx:
                f[key] = None
                f["status"] = status
        if (
            f["status"] == "advanced"
            and f["last_touched_chapter_id"] == f["planted_chapter_id"]
        ):
            f["status"] = "planted"
        if f["id"] in latest:
            f["status"], f["last_touched_chapter_id"] = latest[f["id"]]
    return chapters, idx, fs


def check(db, c, s, d):
    p = c["project_id"]
    loc = cards(db, "locations", p)
    snap = snapshot(db, p, c["chapter_order"])
    people = {x["id"]: x for x in snap["characters"]}
    chapters, idx, fs = history(db, c)
    warnings = []
    if s["location_id"]:
        ensure(s["location_id"] in loc, "地点已失效")
    for b in s["characters"]:
        i = b["character_id"]
        ensure(i in people, "人物已失效")
        if b["presence_type"] != "present":
            continue
        a = people[i]
        ensure(
            a.get("life_status") not in ["dead", "sealed", "missing"]
            or i in d.get("flashback_character_ids", []),
            "R1 " + a["name"] + " 无法在场，请确认回忆或幻境",
        )
        x, y = loc.get(a.get("location_id")), loc.get(s["location_id"])
        if (
            x
            and y
            and x["parent_id"] != y["parent_id"]
            and not any(t in s["beat_sheet"] for t in ["赶路", "传送"])
        ):
            warnings.append(
                "R2 " + a["name"] + " 跨区移动 " + x["name"] + " → " + y["name"]
            )
    for b in s["foreshadowings"]:
        f = fs.get(b["foreshadowing_id"])
        ensure(f, "伏笔已失效")
        ensure(
            f["status"] not in ("resolved", "abandoned")
            and not (f["status"] == "planned" and b["action_type"] == "resolve"),
            "R3 伏笔动作冲突 " + f["title"],
        )
    for f in fs.values():
        last = idx.get(f["last_touched_chapter_id"] or f["planted_chapter_id"])
        if (
            last
            and f["status"] in ("planted", "advanced")
            and c["chapter_order"] - last > int(d.get("threshold", 20))
        ):
            warnings.append("R4 逾期 " + f["title"])
    return warnings + [
        "R6 缺摘要 " + x["title"] for x in chapters[:3] if not x["summary"]
    ]


def context(db, c, s, d):
    p = c["project_id"]
    book = dict(db.execute("select * from projects where id=?", (p,)).fetchone())
    snap = snapshot(db, p, c["chapter_order"])
    chapters, idx, fs = history(db, c)
    loc = cards(db, "locations", p)
    path = []
    i = s["location_id"]
    while i:
        ensure(i in loc and loc[i] not in path, "地点路径失效")
        path.insert(0, loc[i])
        i = loc[i]["parent_id"]
    cast = {x["character_id"]: x for x in s["characters"]}
    present = {i for i, x in cast.items() if x["presence_type"] == "present"}
    ensure(
        not s["pov_character_id"] or s["pov_character_id"] in present, "请绑定在场 POV"
    )
    people = [dict(x, **cast[x["id"]]) for x in snap["characters"] if x["id"] in cast]
    rel = [
        x
        for x in snap["relationships"]
        if {x["source_char_id"], x["target_char_id"]} <= present
    ]
    clues = [dict(fs[x["foreshadowing_id"]], **x) for x in s["foreshadowings"]]
    prev = db.execute(
        "select substr(draft_text,-800) from scenes where chapter_id=? and scene_order<? order by scene_order desc limit 1",
        (c["id"], s["scene_order"]),
    ).fetchone()
    tail = (
        prev[0]
        if prev
        else db.execute(
            "select substr(content,-800) from chapters where id=?", (chapters[0]["id"],)
        ).fetchone()[0]
        if chapters
        else ""
    )
    outline = (
        db.execute(
            "select outline from volumes where id=?", (c["volume_id"],)
        ).fetchone()[0]
        or ""
    )
    sums = [x["summary"] for x in chapters[:10] if x["summary"]][::-1]
    while sums and len(outline) + len(dump(sums)) > 1400:
        sums.pop(0)
    style = compile_style(read_guide(book["style_guide"]))
    layers = [
        escape(book["world_rules"] or "") + style,
        escape(outline + dump(sums)),
        escape(tail or ""),
        escape(dump(dict(location=path, cast=people, relations=rel, clues=clues))),
        escape(
            dump(
                {
                    k: s[k]
                    for k in [
                        "pov_character_id",
                        "story_time_label",
                        "mood_tone",
                        "beat_sheet",
                        "target_words",
                    ]
                }
            )
        ),
    ]
    enabled = d.get("enabled_blocks", ["L0", "L1", "L2", "L3", "L4"])
    ensure(
        enabled and set(enabled) <= set(["L0", "L1", "L2", "L3", "L4"]),
        "至少选择一个有效模块",
    )

    def over():
        return (
            sum(len(x) + 9 for i, x in enumerate(layers) if f"L{i}" in enabled) - 5900
        )

    while "L1" in enabled and sums and over() > 0:
        sums.pop(0)
        layers[1] = escape(outline + dump(sums))
    if "L2" in enabled and over() > 0:
        layers[2] = escape((tail or "")[over() :])
    blocks = []
    for n, text in enumerate(layers):
        key = f"L{n}"
        xml = f"<{key}>{text}</{key}>"
        blocks.append(
            dict(
                id=key,
                xml=xml,
                estimated_tokens=len(xml),
                enabled=key in enabled,
            )
        )
    return blocks, style, people


def route(db, slot):
    return dict(
        db.execute("SELECT * FROM model_routes WHERE slot=?", (slot,)).fetchone()
    )


def event(name, **data):
    return "event: " + name + "\ndata: " + dump(data) + "\n\n"


async def stream(r, env, prompt, p, sid, tx):
    check_destination(r, env)
    key = env.get(r["api_key_env"])
    ensure(key, "未配置模型密钥", 503)

    async def chunks():
        text = ""
        usage = {}
        done = False
        gid = str(uuid4())
        try:
            async with httpx.AsyncClient(timeout=90) as client:
                async with client.stream(
                    "POST",
                    r["base_url"].rstrip("/") + "/chat/completions",
                    headers={"Authorization": "Bearer " + key},
                    json=dict(
                        model=r["model_name"],
                        temperature=r["temperature"],
                        max_tokens=r["max_tokens"],
                        stream=True,
                        messages=[dict(role="user", content=prompt)],
                    ),
                ) as resp:
                    resp.raise_for_status()
                    async for line in resp.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        msg = line[5:].strip()
                        if msg == "[DONE]":
                            done = True
                            break
                        a = json.loads(msg)
                        usage = a.get("usage") or usage
                        for choice in a.get("choices", []):
                            if choice.get("finish_reason") in [
                                "length",
                                "content_filter",
                            ]:
                                raise ValueError
                            delta = choice.get("delta", {}).get("content")
                            if delta:
                                text += delta
                                yield event("delta", text=delta)
            if not done or not text:
                raise ValueError
            with tx(True) as db:
                db.execute(
                    "insert into ai_generation_logs(id,project_id,scene_id,slot,model_name,compiled_prompt,output_text,prompt_tokens,completion_tokens) values(?,?,?,?,?,?,?,?,?)",
                    (
                        gid,
                        p,
                        sid,
                        "drafting",
                        r["model_name"],
                        prompt,
                        text,
                        usage.get("prompt_tokens", 0),
                        usage.get("completion_tokens", 0),
                    ),
                )
            yield event("done", generation_id=gid)
        except Exception:
            yield event("error", detail="生成中断，未写入正文")

    return StreamingResponse(chunks(), media_type="text/event-stream")


class Audit(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    chapter_summary: str
    consistency_warnings: list[dict]
    char_state_changes: list[dict]
    relationship_changes: list[dict]
    foreshadowing_updates: list[dict]
    new_entities: list[dict]


spec = (Path(__file__).resolve().parents[3] / "PROMPT_SPEC.md").read_text("utf8")
schema = json.loads(spec.split("```json")[1].split("```")[0])
kinds = dict(
    zip(
        Audit.model_fields,
        [
            "chapter_summary",
            "consistency_warning",
            "char_state",
            "relationship",
            "foreshadowing_update",
            "new_entity",
        ],
    )
)


def basis(c, text):
    # Accepting the summary must not invalidate other pending cards.
    return digest([c["id"], c["chapter_order"], c["content"], text])


def validate(kind, x, c):
    key = next(k for k, v in kinds.items() if v == kind)
    fmt = schema["properties"][key]
    jsonschema.validate(x, fmt.get("items", fmt))

    def content(value):
        if isinstance(value, str) and not value.strip():
            raise ValueError("不允许空白字段")
        if isinstance(value, dict):
            for item in value.values():
                content(item)
        if isinstance(value, list):
            for item in value:
                content(item)

    content(x)
    if isinstance(x, dict):
        if not x["evidence_quote"].strip() or x["evidence_quote"] not in c["content"]:
            raise ValueError("证据不在原文")
        if kind == "relationship" and x["source_char_id"] == x["target_char_id"]:
            raise ValueError("关系自指")
        for k in ["inventory_delta_json", "secrets_delta_json"]:
            if k in x.get("delta", {}):
                a, b = x["delta"][k].values()
                if set(a) & set(b) or not (a or b):
                    raise ValueError("无效增量")


def facts(db, c):
    p = c["project_id"]
    snap = snapshot(db, p, c["chapter_order"])
    fs = history(db, c)[2]
    loc = cards(db, "locations", p)
    ids = {
        "character_id": {a["id"] for a in snap["characters"]},
        "location_id": set(loc),
        "foreshadowing_id": set(fs),
    }
    ids["source_char_id"] = ids["target_char_id"] = ids["character_id"]
    text = "\n".join(
        f"[{tag}={x['id']}]" + dump(x)
        for tag, group in [
            ("char_id", snap["characters"]),
            ("loc_id", loc.values()),
            ("fs_id", fs.values()),
        ]
        for x in group
    )
    return ids, text + dump(snap["relationships"]) + str(
        db.execute("select world_rules from projects where id=?", (p,)).fetchone()[0]
    )


def known(x, ids):
    if not isinstance(x, dict):
        return True
    return all(v in ids[k] for k, v in {**x, **x.get("delta", {})}.items() if k in ids)


def unique(pairs):
    if len(pairs) != len(dict(pairs)):
        raise ValueError("重复键")
    return dict(pairs)


def register_ai(api, tx, env, one, scene, create, update, writable, scoped):
    @api.post("/scenes/{sid}/{action}")
    async def generate(sid: str, action: str, d: dict):
        ensure(action in ["expand", "rewrite", "context"], code=404)
        with tx() as db:
            s = scene(db, sid)
            c = one(db, "chapters", s["chapter_id"])
            writable(c)
            warnings = check(db, c, s, d)
            blocks, style, people = context(db, c, s, d)
            r = route(db, "drafting")
            prompt = (
                "遵守本书文风，只写本场最后一个节拍为止，遵守 POV 与知识边界，仅返回正文。"
                + "".join(b["xml"] for b in blocks if b["enabled"])
            )
            version = digest([s, c, blocks, r, d.get("flashback_character_ids", [])])
            if len(prompt) > 6000:
                warnings.append("输入估算超过 6000，请精简内容或调整模块")
                ensure(action != "expand", warnings[-1])

            if action == "context":
                return dict(
                    blocks=blocks,
                    warnings=warnings,
                    preview_id=version,
                    model=r["model_name"],
                    gateway=r["base_url"],
                )
            if action == "expand":
                ensure(d.get("preview_id") == version, "请重新预览", 409)
                ensure(s["beat_sheet"].strip(), "请先填写场景细纲")
            else:
                ensure(
                    d["target"]
                    and d["target"] in c["content"]
                    and d.get("base_updated_at") == c["updated_at"],
                    "原稿已变",
                    409,
                )
                prompt = (
                    "只重写目标段并保持事实。"
                    + style
                    + escape(
                        dump(
                            [
                                {
                                    k: x.get(k)
                                    for k in (
                                        "name",
                                        "speech_style",
                                        "life_status",
                                        "condition_note",
                                    )
                                }
                                for x in people
                            ]
                        )
                    )
                    + escape(
                        dump(
                            dict(
                                before=d["before"][-400:],
                                target=d["target"],
                                after=d["after"][:400],
                                instruction=d["instruction"],
                            )
                        )
                    )
                )
        return await stream(r, env, prompt, c["project_id"], sid, tx)

    @api.post("/projects/{p}/digest/{cid}")
    async def digest_draft(p: str, cid: str, d: dict):
        ensure(d.get("scope") in ("volume", "book"))
        with tx() as db:
            chapter = scoped(db, "chapters", cid, p)
            r = route(db, "summarizing")
            summaries = query(
                db,
                """SELECT c.volume_id,c.title,c.summary FROM chapters c JOIN volumes v ON v.id=c.volume_id
            WHERE c.project_id=? AND c.chapter_order<=? AND c.deleted_at IS NULL AND v.deleted_at IS NULL
            AND trim(c.summary)<>'' ORDER BY c.chapter_order""",
                p,
                chapter["chapter_order"],
            )
        volumes = {}
        for row in summaries:
            if d["scope"] == "book" or row["volume_id"] == chapter["volume_id"]:
                volumes.setdefault(row["volume_id"], []).append(
                    row["title"] + " " + row["summary"]
                )
        ensure(volumes, "当前范围没有已确认的章节摘要")

        async def reduce_notes(notes, scope):
            while True:
                out = []
                for i in range(0, len(notes), 10):
                    out.append(
                        await complete(
                            r,
                            env,
                            "仅根据以下材料，按顺序整理"
                            + scope
                            + "摘要草案，不补写情节。"
                            + dump(notes[i : i + 10]),
                        )
                    )
                if len(out) == 1:
                    return out[0]
                notes = out

        drafts = [await reduce_notes(notes, "分卷") for notes in volumes.values()]
        return {
            "text": await reduce_notes(drafts, "全书阶段")
            if d["scope"] == "book"
            else drafts[0]
        }

    @api.post("/projects/{p}/assist/{slot}")
    async def assist(p: str, slot: str, d: dict):
        ensure(slot in ("chat", "summarizing"))
        with tx() as db:
            one(db, "projects", p)
            r = route(db, slot)
        return {"text": await complete(r, env, d["text"])}

    def pending(db, cid):
        return query(
            db,
            "select * from state_change_proposals where chapter_id=? and status='pending'",
            cid,
        )

    @api.get("/chapters/{cid}/proposals")
    def proposals(cid: str, status: str = "pending"):
        with tx() as db:
            one(db, "chapters", cid)
            return query(
                db,
                "select * from state_change_proposals where chapter_id=? and status=?",
                cid,
                status,
            )

    @api.post("/chapters/{cid}/audit")
    async def audit(cid: str):
        with tx() as db:
            c = one(db, "chapters", cid)
            writable(c)
            ensure(c["content"].strip(), "请先保存正文")
            ids, text = facts(db, c)
            r = route(db, "auditing")
            old = pending(db, cid)
        prompt = (
            "审计本章一致性，输出严格 JSON，原样复制锚点 ID，证据逐字摘录，200–350 字摘要，仅报告变化。"
            + dump(schema)
            + text
            + "\n本章正文："
            + c["content"]
        )
        for attempt in range(3):
            raw = await complete(
                r if attempt == 0 else dict(r, temperature=0.0), env, prompt
            )
            try:
                obj = json.loads(raw, object_pairs_hook=unique)
                jsonschema.validate(obj, schema)
                parsed = Audit.model_validate(obj)
                items = []
                for key, value in parsed.model_dump().items():
                    for x in value if isinstance(value, list) else [value]:
                        kind = kinds[key]
                        validate(kind, x, c)
                        items.append((kind if known(x, ids) else "new_entity", x))
                break
            except ValueError as e:
                err = str(e)[:300]
            except jsonschema.ValidationError as e:
                err = e.json_path + " " + e.validator
            prompt = "修复 JSON，保留原文事实，只返回 JSON。" + err + dump(schema) + raw
        else:
            raise HTTPException(422, "审计三次未通过，保留旧提案")
        with tx(True) as db:
            curr = one(db, "chapters", cid)
            writable(curr)
            ensure(
                c == curr and facts(db, c)[1] == text and pending(db, cid) == old,
                "依据已变化",
                409,
            )
            db.execute(
                "update state_change_proposals set status='rejected',reviewed_at=CURRENT_TIMESTAMP where chapter_id=? and status='pending'",
                (cid,),
            )
            approved = {
                (a["proposal_type"], dump(json.loads(a["payload_json"]).get("value")))
                for a in query(
                    db,
                    "select proposal_type,payload_json from state_change_proposals where chapter_id=? and status='approved'",
                    cid,
                )
            }
            for kind, x in items:
                identity = (kind, dump(x))
                if identity in approved:
                    continue
                approved.add(identity)
                db.execute(
                    "insert into state_change_proposals(id,project_id,chapter_id,proposal_type,summary_text,payload_json,evidence_quote) values(?,?,?,?,?,?,?)",
                    (
                        str(uuid4()),
                        c["project_id"],
                        cid,
                        kind,
                        x if isinstance(x, str) else x.get("change_reason", kind),
                        dump(dict(value=x, basis=basis(c, text))),
                        x.get("evidence_quote") if isinstance(x, dict) else None,
                    ),
                )
            return pending(db, cid)

    @api.patch("/proposals/{i}")
    def patch(i: str, d: dict):
        with tx(True) as db:
            result = query(
                db,
                "select * from state_change_proposals where id=? and status='pending'",
                i,
            )
            ensure(result)
            a = result[0]
            c = one(db, "chapters", a["chapter_id"])
            writable(c)
            payload = json.loads(a["payload_json"])
            x = json.loads(d.get("payload_json", a["payload_json"]))["value"]
            try:
                validate(a["proposal_type"], x, c)
            except jsonschema.ValidationError:
                raise HTTPException(422, "提案格式错误")
            ensure(known(x, facts(db, c)[0]))
            ensure(
                d.get("previous", a["payload_json"]) == a["payload_json"],
                "提案已被修改",
                409,
            )
            if isinstance(x, dict):
                db.execute(
                    "update state_change_proposals set evidence_quote=? where id=?",
                    (x["evidence_quote"], i),
                )
            payload["value"] = x
            db.execute(
                "update state_change_proposals set payload_json=?,summary_text=? where id=?",
                (dump(payload), d.get("summary_text", a["summary_text"]), i),
            )
            return pending(db, c["id"])

    @api.post("/chapters/{cid}/proposals/commit")
    def commit(cid: str, d: dict):
        with tx(True) as db:
            c = one(db, "chapters", cid)
            p = c["project_id"]
            writable(c)
            ensure(c["updated_at"] == d["base_updated_at"], "版本冲突", 409)
            ids, text = facts(db, c)
            valid = {a["id"]: a for a in pending(db, cid)}
            chosen = d["approved_ids"]
            allids = chosen + d["rejected_ids"]
            ensure(
                len(set(allids)) == len(allids) and set(allids) <= valid.keys(),
                "审核状态已变",
                409,
            )
            # A protected target takes priority over an outdated summary in the same batch.
            for i in chosen:
                x = json.loads(valid[i]["payload_json"])["value"]
                if isinstance(x, dict):
                    for k in ("character_id", "source_char_id", "target_char_id"):
                        if x.get(k) in ids[k]:
                            writable(scoped(db, "characters", x[k], p))
            for i in allids:
                a = valid[i]
                kind = a["proposal_type"]
                payload = json.loads(a["payload_json"])
                x = payload["value"]
                if "reviewed" in d:
                    ensure(
                        d["reviewed"].get(i) == a["payload_json"],
                        "提案已变化，请刷新复核",
                        409,
                    )
                if i in chosen:
                    ensure(payload["basis"] == basis(c, text), "依据已变，请重审", 409)
                    ensure(known(x, ids), "请补全实体映射")
                    if kind == "chapter_summary":
                        update(db, "chapters", cid, dict(summary=x))
                    elif kind == "char_state":
                        create(
                            db,
                            "character_state_logs",
                            p,
                            dict(
                                character_id=x["character_id"],
                                chapter_id=cid,
                                change_reason=x["change_reason"],
                                **{
                                    k: dump(v) if isinstance(v, dict) else v
                                    for k, v in x["delta"].items()
                                },
                            ),
                        )
                    elif kind == "relationship":
                        create(db, "relationship_events", p, dict(x, chapter_id=cid))
                    elif kind == "foreshadowing_update":
                        changes = dict(
                            status=x["new_status"], last_touched_chapter_id=cid
                        )
                        if x["new_status"] == "planted":
                            changes["planted_chapter_id"] = cid
                        if x["new_status"] == "resolved":
                            changes["resolved_chapter_id"] = cid
                        update(db, "foreshadowings", x["foreshadowing_id"], changes)
                    elif kind == "new_entity":
                        ensure(
                            x.get("entity_type") in ("character", "location"),
                            "请先编辑新实体",
                        )
                        create(
                            db,
                            x["entity_type"] + "s",
                            p,
                            dict(
                                name=x["name"],
                                core_persona=x["description"],
                                atmosphere=x["description"],
                            ),
                        )
                db.execute(
                    "update state_change_proposals set status=?,reviewed_at=CURRENT_TIMESTAMP where id=?",
                    ("approved" if i in chosen else "rejected", i),
                )
            return allids
