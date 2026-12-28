import hmac
import sqlite3
import time
from collections import deque
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from uuid import uuid4

import jwt
from dotenv import dotenv_values
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .api import studio
from .db import story_store
from .services import llm_router
from .services.context_compiler import (
    DEFAULT,
    SECTIONS,
    Guide,
    read_guide,
    trial_prompt,
)

ROOT = Path(__file__).resolve().parents[2]


class Login(BaseModel):
    pin: str


class Book(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    style_guide: str
    genre: str | None = None
    logline: str | None = None
    world_rules: str | None = None
    outline: str | None = None


class Edit(Book):
    base_updated_at: str


class Trial(BaseModel):
    base_updated_at: str
    mode: Literal["expand", "rewrite"]
    material: str = Field(min_length=1, max_length=6000)
    route_version: str | None = None
    confirmed_prompt: str | None = None


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def create_app(root=ROOT):
    env = dotenv_values(root / ".env", interpolate=False)
    secret, pin = env.get("JWT_SECRET"), env.get("LOCAL_ACCESS_PIN")
    if not pin or not secret or len(secret) < 32:
        raise RuntimeError(
            "请在 .env 设置 LOCAL_ACCESS_PIN 与至少 32 字符的 JWT_SECRET"
        )
    path = root / "data/novel.db"
    path.parent.mkdir(exist_ok=True)

    def connect():
        db = sqlite3.connect(path)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        if db.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
            raise RuntimeError("无法启用 WAL")
        return db

    with closing(connect()) as db:
        schema=Path(__file__).with_name("db").joinpath("schema.sql").read_text("utf8")
        expected={line.split()[2] for line in schema.splitlines() if line.startswith("CREATE TABLE ")}
        existing={r[0] for r in db.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%'")}
        if not existing:
            db.executescript(schema.replace("CREATE TABLE projects", "BEGIN IMMEDIATE;\nCREATE TABLE projects",1)+"\nCOMMIT;")
        elif expected-existing:
            raise RuntimeError("书库缺少核心表，请先从备份恢复："+", ".join(sorted(expected-existing)))
        db.execute("CREATE VIRTUAL TABLE temp.probe USING fts5(body)")
        story_store.install(db,path,existing)
        llm_router.initialize(db, env)

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    failures = deque()

    @app.middleware("http")
    async def origin(request: Request, call_next):
        if request.method != "GET" and request.headers.get("origin"):
            if request.headers["origin"] != str(request.base_url).rstrip("/"):
                return Response(status_code=403)
        return await call_next(request)

    @app.post("/api/auth/login")
    async def login(data: Login, response: Response, request: Request):
        t = time.monotonic()
        while failures and failures[0] < t - 60:
            failures.popleft()
        if len(failures) >= 5:
            raise HTTPException(429, "请稍后再试")
        if not hmac.compare_digest(data.pin.encode(), pin.encode()):
            failures.append(t)
            raise HTTPException(401, "口令不正确")
        failures.clear()
        token = jwt.encode({"exp": int(time.time()) + 43200}, secret, algorithm="HS256")
        response.set_cookie(
            "session",
            token,
            httponly=True,
            samesite="strict",
            secure=request.url.scheme == "https",
        )
        return {"ok": True}

    def auth(request: Request):
        try:
            jwt.decode(request.cookies.get("session", ""), secret, algorithms=["HS256"])
        except jwt.InvalidTokenError:
            raise HTTPException(401, "请重新登录")

    api = APIRouter(prefix="/api", dependencies=[Depends(auth)])

    llm_router.register(api, connect, env)

    def find(db, pid):
        row = db.execute(
            "SELECT p.*,t.outline FROM projects p JOIN story_trees t ON t.project_id=p.id WHERE p.id=? AND p.deleted_at IS NULL", (pid,)
        ).fetchone()
        if not row:
            raise HTTPException(404, "作品不存在")
        return dict(row)

    @api.get("/projects")
    def projects():
        with closing(connect()) as db:
            books = [
                dict(r)
                for r in db.execute(
                    "SELECT p.*,t.outline FROM projects p JOIN story_trees t ON t.project_id=p.id WHERE p.deleted_at IS NULL ORDER BY p.updated_at DESC"
                )
            ]
            for book in books:
                book["style_guide"] = Guide(
                    sections=read_guide(book["style_guide"])
                ).model_dump_json()
            return books

    @api.get("/style-template")
    def template():
        return {"names": SECTIONS, "sections": DEFAULT}

    def validate(book):
        try:
            guide = Guide.model_validate_json(book.style_guide)
        except ValueError:
            raise HTTPException(422, "文风需包含六段文本")
        if not book.title.strip():
            raise HTTPException(422, "请填写书名")
        return guide.model_dump_json()

    @api.post("/projects", status_code=201)
    def create(book: Book):
        pid = str(uuid4())
        with closing(connect()) as db, db:
            db.execute(
                "INSERT INTO projects(id,title,style_guide,updated_at,genre,logline,world_rules) VALUES(?,?,?,?,?,?,?)",
                (
                    pid,
                    book.title.strip(),
                    validate(book),
                    now(),
                    book.genre,
                    book.logline,
                    book.world_rules,
                ),
            )
            db.execute("INSERT INTO story_trees(project_id,outline) VALUES(?,?)",(pid,book.outline or ""))
            return find(db, pid)

    @api.patch("/projects/{pid}")
    def update(pid: str, book: Edit):
        with closing(connect()) as db, db:
            changed = db.execute(
                """UPDATE projects SET title=?, style_guide=?, updated_at=?,genre=coalesce(?,genre),logline=coalesce(?,logline),world_rules=coalesce(?,world_rules)
                WHERE id=? AND updated_at=? AND deleted_at IS NULL""",
                (
                    book.title.strip(),
                    validate(book),
                    now(),
                    book.genre,
                    book.logline,
                    book.world_rules,
                    pid,
                    book.base_updated_at,
                ),
            )
            if not changed.rowcount:
                raise HTTPException(409, "作品已变更，请复制修改后刷新核对")
            if book.outline is not None:
                db.execute("UPDATE story_trees SET outline=? WHERE project_id=?",(book.outline,pid))
            return find(db, pid)

    @api.post("/projects/{pid}/style-trial")
    async def trial(pid: str, data: Trial):
        with closing(connect()) as db:
            book = find(db, pid)
            route = db.execute(
                "SELECT * FROM model_routes WHERE slot='drafting'"
            ).fetchone()
        prompt = trial_prompt(read_guide(book["style_guide"]), data.mode, data.material)
        if book["updated_at"] != data.base_updated_at or data.confirmed_prompt not in (
            None,
            prompt,
        ):
            raise HTTPException(409, "文风或素材已变更，请重新预览")
        if data.confirmed_prompt is None:
            return {
                "prompt": prompt,
                "model": route["model_name"],
                "gateway": route["base_url"],
                "route_version": route["updated_at"],
            }
        if data.route_version != route["updated_at"]:
            raise HTTPException(409, "模型配置已变更，请重新预览")
        output = await llm_router.complete(route, env, prompt)
        with closing(connect()) as db, db:
            db.execute(
                """INSERT INTO ai_generation_logs
                (id,project_id,slot,model_name,compiled_prompt,output_text)
                VALUES(?,?,'drafting',?,?,?)""",
                (str(uuid4()), pid, route["model_name"], prompt, output),
            )
        return {"candidate": output}

    @app.get("/api/health", status_code=204)
    def health():
        return Response(status_code=204)

    studio.register(api, connect, path, env)
    app.include_router(api)

    @app.middleware("http")
    async def fallback(request: Request, call_next):
        if request.url.path.startswith("/api/") and request.method == "GET":
            return await call_next(request)
        if (
            request.method == "GET"
            and "text/html" in request.headers.get("accept", "")
            and "." not in request.url.path
            and not request.url.path.startswith("/api")
        ):
            request.scope["path"] = "/"
        return await call_next(request)

    app.mount(
        "/", StaticFiles(directory=root / "frontend/dist", html=True, check_dir=False)
    )
    return app
