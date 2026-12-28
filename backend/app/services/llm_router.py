from contextlib import closing
from datetime import datetime, timezone
from typing import Literal

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

Slot = Literal["drafting", "auditing", "summarizing", "chat"]
GATEWAYS = {
    "DEEPSEEK_API_KEY": "https://api.deepseek.com/v1",
    "DASHSCOPE_API_KEY": "https://dashscope.aliyuncs.com/compatible-mode/v1",
    "OPENROUTER_API_KEY": "https://openrouter.ai/api/v1",
    "OPENAI_API_KEY": "https://api.openai.com/v1",
}
DEFAULTS = {
    "drafting": ("deepseek-v4-pro", .80, 3200),
    "auditing": ("deepseek-v4-pro", .15, 2500),
    "summarizing": ("deepseek-flash", .20, 600),
    "chat": ("deepseek-flash", .70, 2048),
}


class Route(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    provider_name: str = Field(min_length=1, max_length=100)
    base_url: str = Field(pattern=r"^https://[a-zA-Z0-9.-]+(:[0-9]+)?(/[a-zA-Z0-9._~-]+)*/?$")
    model_name: str = Field(min_length=1, max_length=200)
    api_key_env: str = Field(pattern=r"^[A-Z][A-Z0-9_]*_API_KEY$")
    temperature: float = Field(ge=0, le=2)
    max_tokens: int = Field(strict=True, gt=0)
    updated_at: str


def defaults(slot):
    model, temp, limit = DEFAULTS[slot]
    return dict(provider_name="deepseek", base_url=GATEWAYS["DEEPSEEK_API_KEY"],
                model_name=model, api_key_env="DEEPSEEK_API_KEY",
                temperature=temp, max_tokens=limit)


def initialize(db, env):
    with db:
        for slot in DEFAULTS:
            values = defaults(slot)
            if slot == "drafting" and env.get("DRAFTING_BASE_URL") and env.get("DRAFTING_MODEL"):
                values.update(provider_name="OpenAI-Compatible", base_url=env["DRAFTING_BASE_URL"],
                              model_name=env["DRAFTING_MODEL"], api_key_env="DRAFTING_API_KEY")
            db.execute("""INSERT INTO model_routes
                (slot,provider_name,base_url,model_name,api_key_env,temperature,max_tokens)
                VALUES (:slot,:provider_name,:base_url,:model_name,:api_key_env,:temperature,:max_tokens)
                ON CONFLICT(slot) DO NOTHING""", dict(slot=slot, **values))


def check_destination(route, env):
    key = route["api_key_env"]
    allowed = GATEWAYS.get(key) or env.get(key.removesuffix("_API_KEY") + "_BASE_URL")
    if not (key.endswith("_API_KEY") and allowed and allowed.startswith("https://")
            and route["base_url"].rstrip("/") == allowed.rstrip("/")):
        raise HTTPException(422, "密钥变量与网关不匹配。自定义网关需在 .env 绑定同前缀的 BASE_URL。")


async def complete(route, env, prompt, *, probe=False):
    check_destination(route, env)
    token = env.get(route["api_key_env"])
    if not token:
        raise HTTPException(503, "请在本机 .env 配置 " + route["api_key_env"] + " 并重启")
    try:
        async with httpx.AsyncClient(timeout=90, follow_redirects=False) as client:
            result = await client.post(
                route["base_url"].rstrip("/") + "/chat/completions",
                headers={"Authorization": "Bearer " + token},
                json={"model": route["model_name"], "temperature": route["temperature"],
                      "max_tokens": min(64, route["max_tokens"]) if probe else route["max_tokens"],
                      "messages": [{"role": "user", "content": prompt}]})
            result.raise_for_status()
            output = result.json()["choices"][0]["message"]["content"]
            if not isinstance(output, str) or not output.strip():
                raise ValueError
            return output
    except httpx.HTTPStatusError as exc:
        raise HTTPException(502, f"模型接口返回 {exc.response.status_code}，请检查模型 ID、权限和额度")
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
        raise HTTPException(502, "模型无有效回复，请核对接口地址和参数")


def register(api, connect, env):
    def read(slot):
        with closing(connect()) as db:
            row = dict(db.execute("SELECT * FROM model_routes WHERE slot=?", (slot,)).fetchone())
        return {**row, "configured": bool(env.get(row["api_key_env"])), "default": defaults(slot)}

    @api.get("/model-routes")
    def routes():
        return [read(slot) for slot in DEFAULTS]

    @api.put("/model-routes/{slot}")
    def update(slot: Slot, data: Route):
        values = data.model_dump()
        check_destination(values, env)
        with closing(connect()) as db, db:
            result = db.execute("""UPDATE model_routes SET provider_name=:provider_name,
                base_url=:base_url, model_name=:model_name, api_key_env=:api_key_env,
                temperature=:temperature, max_tokens=:max_tokens, updated_at=:now
                WHERE slot=:slot AND updated_at=:updated_at""",
                                dict(values, slot=slot, now=datetime.now(timezone.utc).isoformat()))
            if not result.rowcount:
                raise HTTPException(409, "配置已更新，请重新打开模型设置")
        return read(slot)

    @api.post("/model-routes/{slot}/test")
    async def test(slot: Slot, updated_at: str):
        route = read(slot)
        if route["updated_at"] != updated_at:
            raise HTTPException(409, "配置已更新，请重新打开模型设置")
        await complete(route, env, "Reply only OK", probe=True)
        return {"ok": True}
