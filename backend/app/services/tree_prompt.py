from xml.sax.saxutils import escape

from .context_compiler import compile_style, read_guide

TASKS = {
    "write": "依照本点情节创作一篇完整的独立故事。",
    "revise": "依照作者要求修改原稿，保留未要求改变的事实与段落。",
    "polish": "只润色原稿的措辞、节奏和细节，保留事件顺序、人物、视角与结局。",
}


def tag(k, v):
    return f"<{k}>{escape(str(v or ''))}</{k}>"


SETTING_FIELDS = (
    "characters",
    "environment",
    "equipment",
    "skills",
    "cultivation",
    "notes",
)


def inherited(path):
    # Keep whole blocks, nearest parent first. Never include another point's manuscript.
    budget = 1400
    blocks = []
    for ancestor in reversed(path[:-1]):
        body = "".join(
            tag(k, ancestor[k])
            for k in ("title", "plot", *SETTING_FIELDS)
            if ancestor[k]
        )
        block = f"<parent>{body}</parent>"
        if len(block) > budget and blocks:
            break
        blocks.append(block)
        budget -= len(block)
    skipped = len(path) - 1 - len(blocks)
    return (tag("omitted_ancestors", skipped) if skipped else "") + "".join(
        reversed(blocks)
    )


def story_prompt(book, outline, path, previous, mode, instruction, source):
    node = path[-1]
    rules = "".join(
        tag(k, book[k]) for k in ("title", "genre", "world_rules")
    ) + compile_style(read_guide(book["style_guide"]))
    plan = tag("logline", book["logline"]) + tag("outline", outline) + inherited(path)
    details = "".join(tag(k, node[k]) for k in SETTING_FIELDS)
    beats = "".join(
        tag(k, node[k]) for k in ("title", "kind", "plot", "target_words")
    ) + tag("instruction", instruction)
    if mode != "write":
        beats += tag("source", source)
    return "\n".join(
        [
            TASKS[mode],
            "只输出本点正文，不写解释或下一故事。上级设定仅供参考，冲突时以本点明确设定为准。全书大纲和上级情节用于定位，不提前揭示未来事件。遵守本书文风和世界规则。",
            f"<L0>{rules}</L0>",
            f"<L1>{plan}</L1>",
            f"<L2>{tag('previous_tail', previous)}</L2>",
            f"<L3>{details}</L3>",
            f"<L4>{beats}</L4>",
        ]
    )
