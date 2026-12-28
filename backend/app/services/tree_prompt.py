from xml.sax.saxutils import escape
from .context_compiler import read_guide, compile_style

TASKS = {
    "write": "依照本点情节创作一篇完整的独立故事。",
    "revise": "依照作者要求修改原稿，保留未要求改变的事实与段落。",
    "polish": "只润色原稿的措辞、节奏和细节，保留事件顺序、人物、视角与结局。",
}


def tag(k, v):
    return f"<{k}>{escape(str(v or ''))}</{k}>"


def story_prompt(book, outline, path, previous, mode, instruction, source):
    node = path[-1]
    rules = "".join(
        tag(k, book[k]) for k in ("title", "genre", "world_rules")
    ) + compile_style(read_guide(book["style_guide"]))
    ancestors = "".join(
        "<parent>" + tag("title", a["title"]) + tag("plot", a["plot"]) + "</parent>"
        for a in path[:-1]
    )
    plan = tag("logline", book["logline"]) + tag("outline", outline) + ancestors
    details = "".join(
        tag(k, node[k])
        for k in (
            "characters",
            "environment",
            "equipment",
            "skills",
            "cultivation",
            "notes",
        )
    )
    beats = "".join(
        tag(k, node[k]) for k in ("title", "kind", "plot", "target_words")
    ) + tag("instruction", instruction)
    if mode != "write":
        beats += tag("source", source)
    return "\n".join(
        [
            TASKS[mode],
            "只输出本点正文，不写解释或下一故事。全书大纲和上级情节用于定位，不提前揭示未来事件。遵守本书文风和世界规则。",
            f"<L0>{rules}</L0>",
            f"<L1>{plan}</L1>",
            f"<L2>{tag('previous_tail', previous)}</L2>",
            f"<L3>{details}</L3>",
            f"<L4>{beats}</L4>",
        ]
    )
