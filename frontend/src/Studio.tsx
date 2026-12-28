import { Lanes, Relationships } from "./Views";
import { useState, useEffect, useRef } from "react";
import { create } from "zustand";
import { api, local, spark, sync, Row } from "./db/localDb";
import { Notes } from "./Notes";
import { ModelSettings } from "./ModelSettings";
import { Feather, Lock, Unlock, Plus, Search } from "lucide-react";
import "./studio.css";

const tabs = ["灵感", "细纲", "审稿", "设定"];
const useView = create<{ tab: string; pick: (tab: string) => void }>((set) => ({
  tab: "细纲",
  pick: (tab) => set({ tab }),
}));
const labels: Record<string, string> = {
  characters: "人物",
  locations: "地点",
  foreshadowings: "伏笔",
  plotlines: "情节线",
  volumes: "卷",
  chapters: "章",
  scenes: "场景",
};
const forms: Record<string, string> = {
  characters:
    "name 姓名 core_persona 性格 speech_style 口癖 appearance 外观 faction 阵营 aliases_json 别名数组 role_tier 角色层级",
  locations:
    "name 地名 parent_id 上级地点 atmosphere 氛围 spatial_layout 地形 local_rules 规则",
  plotlines: "name 线名 plot_type 类型 description 说明 color_hex 颜色",
  foreshadowings:
    "title 伏笔 description 描述 expected_payoff 预期回收 target_resolve_hint 回收提示 plotline_id 情节线",
  volumes: "title 卷名 outline 卷纲 status 状态",
  chapters: "title 章名 outline_goal 章节目标 status 状态",
  projects: "genre 类型 logline 一句话简介 world_rules 世界规则",
  character_state_logs:
    "character_id 人物 life_status 生死 power_level 境界 location_id 地点 affiliation 归属 condition_note 状况 inventory_delta_json 物品增减 secrets_delta_json 秘密变化 change_reason 原因",
  relationship_events:
    "source_char_id 发起 target_char_id 对方 surface_relation 表面关系 true_stance 真实立场 trust_score 信任 is_bidirectional 双向 trigger_event 触发事件",
};
const options: Record<string, string[]> = {
  role_tier: ["protagonist", "main", "supporting", "minor"],
  plot_type: ["main", "sub", "hidden", "character_arc"],
  life_status: ["", "alive", "injured", "missing", "dead", "sealed"],
  is_bidirectional: ["0", "1"],
};
const types: Record<string, string> = {
  character_id: "characters",
  source_char_id: "characters",
  target_char_id: "characters",
  location_id: "locations",
  parent_id: "locations",
  plotline_id: "plotlines",
  pov_character_id: "characters",
};
const proposalLabels: Record<string, string> = {
  consistency_warning: "冲突",
  chapter_summary: "章节摘要",
  char_state: "人物变化",
  relationship: "关系变化",
  foreshadowing_update: "伏笔变化",
  new_entity: "新实体",
};
const name = (a: Row) => a.name || a.title;
export function Studio({ book, close }: { book: Row; close: () => void }) {
  const p = book.id,
    base = "projects/" + p + "/";
  const { tab, pick } = useView();
  const [pool, poolSet] = useState<Row[]>([]);
  const [keyword, setKeyword] = useState("");
  const [all, B] = useState<Record<string, Row[]>>({}),
    [c, C] = useState<Row>(),
    [s, S] = useState<Row>(),
    [scenes, F] = useState<Row[]>([]),
    [snap, H] = useState<Row>({}),
    [view, V] = useState<Row>(),
    [proposals, P] = useState<Row[]>([]);
  const [msg, M] = useState(""),
    [busy, W] = useState(false),
    [online, O] = useState(true),
    [count, N] = useState(0),
    [conflicts, K] = useState<Row[]>([]),
    [quick, Q] = useState(false);
  const [form, J] = useState<Row>(),
    [dirty, U] = useState(false),
    [preview, X] = useState<Row>(),
    [draft, D] = useState(""),
    [done, E] = useState(false),
    [selection, R] = useState<Row>(),
    [chat, A] = useState(""),
    [flash, G] = useState<string[]>([]),
    [chosen, Y] = useState<string[]>([]),
    [threshold, Z] = useState(20),
    [hits, L] = useState<Row[]>([]),
    [collapse, T] = useState(false);
  const controller = useRef<AbortController | null>(null),
    editor = useRef<HTMLTextAreaElement>(null),
    working = useRef(false);
  const list = (k: string) => all[k] || [];
  const locked = !!c?.is_locked;
  const safe = () => !dirty || confirm("放弃未保存的修改？");
  function reset() {
    X(undefined);
    R(undefined);
    D("");
    E(false);
    G([]);
  }
  async function run(fn: () => Promise<unknown>) {
    if (working.current) return;
    working.current = true;
    W(true);
    M("");
    try {
      await fn();
    } catch (e) {
      M((e as Error).message);
    } finally {
      working.current = false;
      W(false);
    }
  }
  async function load(id?: string, sid?: string) {
    const tables = [
      "volumes",
      "chapters",
      "characters",
      "locations",
      "foreshadowings",
      "plotlines",
      "trash",
    ];
    const result = Object.fromEntries(
      await Promise.all(tables.map(async (k) => [k, await api(base + k)])),
    );
    const i =
      id && result.chapters.some((x: Row) => x.id === id)
        ? id
        : result.chapters[0]?.id;
    const [chapter, parts, state, props] = i
      ? await Promise.all(
          ["", "/scenes", "/snapshot", "/proposals"].map((k) =>
            api("chapters/" + i + k),
          ),
        )
      : [undefined, [], {}, []];
    poolSet(
      (await api("sparks?project_id=" + p)).filter(
        (x: Row) =>
          x.promoted_entity_id === i && x.promoted_entity_type === "chapters",
      ),
    );
    B(result);
    C(chapter);
    F(parts);
    H(state);
    P(props);
    Y([]);
    S(parts.find((x: Row) => x.id === sid) || parts[0]);
    reset();
    U(false);
    if (localStorage["cache" + p]) await cache(parts);
  }
  async function cache(parts: Row[]) {
    const bundle = await api(base + "offline-bundle");
    await local.books.put({
      id: p,
      title: book.title,
      bundle,
      scenes: parts.map(({ id, title, beat_sheet, updated_at }) => ({
        id,
        title,
        beat_sheet,
        updated_at,
      })),
      notes: await api("sparks?project_id=" + p),
    });
  }
  const syncing = useRef(false);
  async function ping() {
    if (syncing.current) return;
    syncing.current = true;
    try {
      await refreshQueue();
    } finally {
      syncing.current = false;
    }
  }
  async function refreshQueue() {
    const n = await local.queue.where("project_id").equals(p).count();
    N(n);
    try {
      await api("auth/session");
      O(true);
      if (n) {
        const issues = await sync(p);
        K(issues);
        window.dispatchEvent(new Event("notesSynced"));
        if (localStorage["cache" + p])
          await local.books.update(p, {
            notes: await api("sparks?project_id=" + p),
          });
        N(await local.queue.where("project_id").equals(p).count());
      }
    } catch (e) {
      O(false);
      if ((e as Error).message.includes("登录"))
        M("会话已过期，请保留输入后刷新登录");
    }
  }
  useEffect(() => {
    void run(() => load());
    void ping();
    const t = setInterval(ping, 8000);
    window.addEventListener("online", ping);
    return () => {
      clearInterval(t);
      window.removeEventListener("online", ping);
    };
  }, []);
  useEffect(() => {
    if (!dirty) return;
    const guard = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", guard);
    return () => window.removeEventListener("beforeunload", guard);
  }, [dirty]);
  async function resolve(x: Row, mode: number) {
    const a = await local.queue.get(x.scene_id || x.id);
    if (!a) return;
    if (!mode && !confirm("丢弃手机稿？")) return;
    await local.transaction("rw", local.queue, async () => {
      const current = await local.queue.get(a.id);
      if (!current || current.revision !== x.local?.revision)
        throw Error("本地版本已改动，请重新同步");
      if (mode === 2)
        await local.queue.put(spark(p, a.beat_sheet ?? a.content, ["另存"]));
      if (mode === 1)
        await local.queue.put({
          ...a,
          base_updated_at: x.updated_at,
          revision: crypto.randomUUID(),
        });
      else await local.queue.delete(a.id);
    });
    K([]);
    await ping();
  }
  function go(id: string) {
    if (safe()) void run(() => load(id));
  }
  function edit(t: string, a: Row = {}, extra: Row = {}) {
    if (!safe()) return;
    J({ t, a, extra });
  }
  async function submit(data: FormData) {
    const { t, a, extra } = form!;
    const body: Row = {
      ...extra,
      ...Object.fromEntries(data),
      base_updated_at: a.updated_at,
    };
    for (const k of Object.keys(types)) if (body[k] === "") body[k] = null;
    if (t === "character_state_logs") {
      for (const k of [
        "life_status",
        "power_level",
        "condition_note",
        "affiliation",
        "location_id",
      ])
        if (!body[k]) delete body[k];
    }
    if (t === "projects") {
      body.title = book.title;
      body.style_guide = book.style_guide;
    }
    const path = a.id
      ? t + "/" + a.id
      : t === "scenes"
        ? "chapters/" + c!.id + "/scenes"
        : base + t;
    const out = await api(path, body, a.id ? "PATCH" : "POST");
    J(undefined);
    if (t === "projects") {
      location.reload();
      return;
    }
    await load(
      t === "chapters" ? out.id : c?.id,
      t === "scenes" ? out.id : s?.id,
    );
  }
  async function op(t: string, a: Row, action: string) {
    if (!safe()) return;
    if (
      !action &&
      !confirm(
        "将「" + name(a) + "」移入回收站？关联内容将隐藏，30 天内可还原。",
      )
    )
      return;
    await api(
      t + "/" + a.id + action,
      action === "/lock" ? { is_locked: Number(!a.is_locked) } : {},
      action === "/lock" ? "PATCH" : action ? "POST" : "DELETE",
    );
    await load(c?.id, s?.id);
  }
  function tools(t: string, a: Row) {
    return (
      <div className="row">
        <button disabled={!!a.is_locked} onClick={() => edit(t, a)}>
          编辑
        </button>
        {"is_locked" in a && (
          <button onClick={() => run(() => op(t, a, "/lock"))}>
            {a.is_locked ? <Unlock size={15} /> : <Lock size={15} />}{" "}
            {a.is_locked ? "解锁" : "锁定"}
          </button>
        )}
        <button
          disabled={!!a.is_locked}
          onClick={() => run(() => op(t, a, ""))}
        >
          移除
        </button>
      </div>
    );
  }
  async function move(t: string, from: number, to: number) {
    if (!safe()) return;
    const ids = (t === "scenes" ? scenes : list(t)).map((x) => x.id);
    if (from < 0 || to < 0 || to >= ids.length) return;
    const base_ids = [...ids];
    ids.splice(to, 0, ids.splice(from, 1)[0]);
    await api(base + "reorder", {
      resource: t,
      ordered_ids: ids,
      base_ids,
      chapter_id: c?.id,
    });
    await load(c?.id, s?.id);
  }
  const volumeChapters = new Map<string, Array<[Row, number]>>();
  list("chapters").forEach((a, i) => {
    if (!volumeChapters.has(a.volume_id)) volumeChapters.set(a.volume_id, []);
    volumeChapters.get(a.volume_id)!.push([a, i]);
  });
  const tree = (
    <>
      <div className="row">
        <h2>卷章目录</h2>
        <button onClick={() => edit("volumes")}>＋ 卷</button>
      </div>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          const q = new FormData(e.currentTarget).get("q");
          run(async () =>
            L(await api(base + "search?q=" + encodeURIComponent(String(q)))),
          );
        }}
      >
        <div className="row">
          <input name="q" placeholder="搜索正文" required />
          <button>
            <Search size={16} />
          </button>
        </div>
      </form>
      {hits.map((x) => (
        <button key={x.id} onClick={() => go(x.id)}>
          {x.title} · {x.snippet}
        </button>
      ))}
      {list("volumes").map((v, j) => (
        <details key={v.id} open>
          <summary>{v.title}</summary>
          <p>{v.outline}</p>
          {tools("volumes", v)}
          <div className="row">
            <button onClick={() => run(() => move("volumes", j, j - 1))}>
              ↑
            </button>
            <button onClick={() => run(() => move("volumes", j, j + 1))}>
              ↓
            </button>
            <button onClick={() => edit("chapters", {}, { volume_id: v.id })}>
              ＋ 章
            </button>
          </div>
          {volumeChapters.get(v.id)?.map(([a, i]) => (
            <div
              key={a.id}
              className="row"
              style={{ contentVisibility: "auto" }}
              draggable
              onDragStart={(e) => e.dataTransfer.setData("chapter", String(i))}
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => {
                const v = e.dataTransfer.getData("chapter");
                if (v) run(() => move("chapters", Number(v), i));
              }}
            >
              <button aria-pressed={a.id === c?.id} onClick={() => go(a.id)}>
                {a.is_locked ? "🔒" : "·"} {a.chapter_order} {a.title}　
                {a.word_count} 字
              </button>
              <button onClick={() => run(() => move("chapters", i, i - 1))}>
                ↑
              </button>
              <button onClick={() => run(() => move("chapters", i, i + 1))}>
                ↓
              </button>
            </div>
          ))}
        </details>
      ))}
    </>
  );
  function change(k: string, v: any) {
    S({ ...s, [k]: v });
    U(true);
    X(undefined);
  }
  async function saveScene() {
    if (!s) return;
    if (!online) {
      const old = await local.queue.get(s.id);
      await local.queue.put({
        id: s.id,
        scene_id: s.id,
        revision: crypto.randomUUID(),
        project_id: p,
        beat_sheet: s.beat_sheet,
        base_updated_at: old?.base_updated_at || s.updated_at,
      });
      M("仅细纲已保存到本机");
      return;
    }
    const out = await api(
      "scenes/" + s.id + "/bindings",
      {
        ...s,
        flashback_character_ids: flash,
        base_updated_at: s.updated_at,
      },
      "PUT",
    );
    await load(c?.id, s.id);
    G(flash);
    M("场景已保存 " + out.warnings.join(" "));
  }
  function dropdown(k: string, value: string, change: (i: string) => void) {
    return (
      <select value={value || ""} onChange={(e) => change(e.target.value)}>
        <option value="">未指定</option>
        {list(types[k]).map((x) => (
          <option key={x.id} value={x.id}>
            {name(x)}
          </option>
        ))}
      </select>
    );
  }
  const assembly = c && (
    <>
      <div className="row">
        {scenes.map((a, i) => (
          <button
            key={a.id}
            aria-pressed={a.id === s?.id}
            onClick={() => {
              if (safe()) {
                S(a);
                U(false);
                reset();
              }
            }}
          >
            {i + 1} · {a.title}
          </button>
        ))}
        <button
          disabled={locked || scenes.length >= 4}
          onClick={() => edit("scenes")}
        >
          ＋ 场景
        </button>
      </div>
      {s && (
        <fieldset
          disabled={locked}
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault();
            change(
              "beat_sheet",
              s.beat_sheet + "\n" + e.dataTransfer.getData("text/plain"),
            );
          }}
        >
          <details open>
            <summary>场景装配 · {s.title}</summary>
            <div className="row">
              <button
                onClick={() =>
                  run(() =>
                    move("scenes", s.scene_order - 1, s.scene_order - 2),
                  )
                }
              >
                前移
              </button>
              <button
                onClick={() =>
                  run(() => move("scenes", s.scene_order - 1, s.scene_order))
                }
              >
                后移
              </button>
            </div>
            <div className="grid grid-cols-2 gap-3">
              {Object.entries({
                title: "标题",
                pov_character_id: "视角",
                location_id: "地点",
                plotline_id: "情节线",
                story_time_label: "故事时间",
                mood_tone: "情绪",
                target_words: "目标字数",
              }).map(([k, l]) => (
                <label key={k}>
                  {l}
                  {types[k] ? (
                    dropdown(k, s[k], (i) => change(k, i || null))
                  ) : (
                    <input
                      value={s[k] ?? ""}
                      onChange={(e) => change(k, e.target.value)}
                    />
                  )}
                </label>
              ))}
            </div>
            {["characters", "foreshadowings"].map((t) => (
              <div key={t}>
                <h3>{labels[t]}</h3>
                {list(t).map((a) => {
                  const person = t === "characters",
                    key = person ? "character_id" : "foreshadowing_id",
                    field = person ? "presence_type" : "action_type",
                    note = person ? "scene_goal" : "note";
                  const values = s[t] as Row[],
                    b = values.find((x) => x[key] === a.id);
                  const replace = (x: Row) =>
                    change(t, [...values.filter((y) => y !== b), x]);
                  return (
                    <div className="row" key={a.id}>
                      <label>
                        <input
                          type="checkbox"
                          checked={!!b}
                          onChange={() =>
                            b
                              ? change(
                                  t,
                                  values.filter((y) => y !== b),
                                )
                              : replace({
                                  [key]: a.id,
                                  [field]: person ? "present" : "plant",
                                })
                          }
                        />
                        {name(a)}
                      </label>
                      {b && (
                        <>
                          <select
                            value={b[field]}
                            onChange={(e) =>
                              replace({ ...b, [field]: e.target.value })
                            }
                          >
                            {(person
                              ? ["present", "mentioned_only"]
                              : ["plant", "advance", "resolve"]
                            ).map((x) => (
                              <option key={x} value={x}>
                                {x || "维持原状态"}
                              </option>
                            ))}
                          </select>
                          <input
                            placeholder={person ? "本场目标" : "动作备注"}
                            value={b[note] || ""}
                            onChange={(e) =>
                              replace({ ...b, [note]: e.target.value })
                            }
                          />
                          {person && (
                            <>
                              <button
                                onClick={() =>
                                  V(
                                    snap.characters.find(
                                      (x: Row) => x.id === a.id,
                                    ),
                                  )
                                }
                              >
                                快照
                              </button>
                              <label>
                                <input
                                  type="checkbox"
                                  checked={flash.includes(a.id)}
                                  onChange={() =>
                                    G(
                                      flash.includes(a.id)
                                        ? flash.filter((i) => i !== a.id)
                                        : [...flash, a.id],
                                    )
                                  }
                                />
                                回忆
                              </label>
                            </>
                          )}
                        </>
                      )}
                    </div>
                  );
                })}
              </div>
            ))}
          </details>
          {s.characters.length >= 2 && (
            <details>
              <summary>本场两两关系简报</summary>
              <Relationships
                people={list("characters")}
                rows={snap.relationships.filter((x: Row) =>
                  [x.source_char_id, x.target_char_id].every((id) =>
                    s.characters.some(
                      (b: Row) =>
                        b.character_id === id && b.presence_type === "present",
                    ),
                  ),
                )}
              />
            </details>
          )}
          <details>
            <summary>本章灵感备选 · {pool.length}</summary>
            <button
              onClick={() =>
                run(async () =>
                  poolSet(
                    (await api("sparks?project_id=" + p)).filter(
                      (x: Row) =>
                        x.promoted_entity_id === c.id &&
                        x.promoted_entity_type === "chapters",
                    ),
                  ),
                )
              }
            >
              刷新备选
            </button>
            {pool.map((n) => (
              <button
                key={n.id}
                draggable
                onDragStart={(e) =>
                  e.dataTransfer.setData("text/plain", n.content)
                }
                onClick={() =>
                  change("beat_sheet", s.beat_sheet + "\n" + n.content)
                }
              >
                插入 · {n.content}
              </button>
            ))}
          </details>
          <h3>场景细纲</h3>
          <textarea
            placeholder="从矛盾开始，写下最后一个节拍…"
            value={s.beat_sheet}
            onChange={(e) => change("beat_sheet", e.target.value)}
          />
          <div className="row">
            <button className="primary" onClick={() => run(saveScene)}>
              {online ? "保存场景" : "保存离线细纲"}
            </button>
            <button
              disabled={dirty || !online}
              onClick={() => run(() => previewScene())}
            >
              预览扩写
            </button>
          </div>
        </fieldset>
      )}
    </>
  );
  async function previewScene(enabled_blocks?: string[]) {
    X(
      await api("scenes/" + s!.id + "/context", {
        enabled_blocks,
        flashback_character_ids: flash,
        threshold,
      }),
    );
  }
  async function generate(sel?: Row) {
    const ab = new AbortController();
    controller.current = ab;
    D("");
    E(false);
    R(sel);
    const r = await fetch(
      "/api/scenes/" + s!.id + (sel ? "/rewrite" : "/expand"),
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: ab.signal,
        body: JSON.stringify({
          flashback_character_ids: flash,
          ...(sel
            ? { ...sel, base_updated_at: c!.updated_at }
            : {
                preview_id: preview?.preview_id,
                enabled_blocks: preview?.blocks
                  .filter((x: Row) => x.enabled)
                  .map((x: Row) => x.id),
              }),
        }),
      },
    );
    if (!r.ok) throw Error((await r.json()).detail);
    const reader = r.body!.pipeThrough(new TextDecoderStream()).getReader();
    let buf = "";
    while (true) {
      const x = await reader.read();
      if (x.done) break;
      buf += x.value;
      const events = buf.split("\n\n");
      buf = events.pop()!;
      for (const item of events) {
        const data = JSON.parse(item.split("data: ")[1]);
        if (data.detail) throw Error(data.detail);
        if (data.text) D((t) => t + data.text);
        if (data.generation_id) E(true);
      }
    }
  }
  function modify(content: string) {
    C({ ...c, content });
    U(true);
    reset();
  }
  async function saveText(text: string) {
    await api(
      "chapters/" + c!.id,
      { content: text, base_updated_at: c!.updated_at },
      "PATCH",
    );
    await load(c!.id, s?.id);
    M("正文已保存");
  }
  function rewrite(start: number, end: number) {
    if (start === end) {
      M("请先选中一段正文");
      return;
    }
    const instruction = prompt("修改要求");
    if (!instruction) return;
    const text = c!.content;
    run(() =>
      generate({
        start,
        end,
        instruction,
        target: text.slice(start, end),
        before: Array.from(text.slice(0, start)).slice(-400).join(""),
        after: Array.from(text.slice(end)).slice(0, 400).join(""),
      }),
    );
  }
  const reader = c && (
    <>
      <textarea
        ref={editor}
        className="manuscript"
        placeholder="在这里写下第一段正文…"
        readOnly={locked}
        value={c.content}
        onChange={(e) => modify(e.target.value)}
      />
      <div className="row">
        <button
          className="primary"
          disabled={!online || locked || !dirty}
          onClick={() => run(() => saveText(c.content))}
        >
          保存正文
        </button>
        <button
          disabled={dirty || locked || !s || !online}
          onClick={() =>
            rewrite(
              editor.current!.selectionStart,
              editor.current!.selectionEnd,
            )
          }
        >
          划词重写
        </button>
        <button
          disabled={dirty || locked || !online || !c.content}
          onClick={() =>
            confirm("发送本章和章前设定进行模型审计？") &&
            run(async () => {
              P(await api("chapters/" + c.id + "/audit", {}));
              Y([]);
            })
          }
        >
          完稿审计
        </button>
      </div>
      <details>
        <summary>阅读与逐段精修</summary>
        {c.content
          .split("\n")
          .map((text: string, i: number, lines: string[]) => {
            const start = lines.slice(0, i).join("\n").length + (i ? 1 : 0);
            return (
              <details key={i}>
                <summary className="para">{text || "　"}</summary>
                <div className="row">
                  {["手改", "插段", "删段", "AI 重写"].map((x, j) => (
                    <button
                      key={x}
                      disabled={locked || (j === 3 && (dirty || !s || !online))}
                      onClick={() => {
                        if (j === 3) return rewrite(start, start + text.length);
                        const copy = [...lines];
                        if (j === 2) {
                          if (!confirm("确定删除这一段？")) return;
                          copy.splice(i, 1);
                        } else {
                          const v = prompt(x, j ? "" : text);
                          if (v === null) return;
                          copy.splice(i + j, 1 - j, v);
                        }
                        modify(copy.join("\n"));
                      }}
                    >
                      {x}
                    </button>
                  ))}
                </div>
              </details>
            );
          })}
      </details>
    </>
  );
  const review = (
    <>
      {preview && (
        <article>
          <h2>上下文透视镜</h2>
          <p>
            {preview.model} · {preview.gateway}
          </p>
          {preview.warnings.map((x: string) => (
            <p key={x}>{x}</p>
          ))}
          {preview.blocks.map((a: Row) => (
            <details key={a.id}>
              <summary>
                <input
                  type="checkbox"
                  checked={a.enabled}
                  onChange={() =>
                    run(() =>
                      previewScene(
                        preview.blocks
                          .filter((x: Row) =>
                            x.id === a.id ? !a.enabled : a.enabled,
                          )
                          .map((x: Row) => x.id),
                      ),
                    )
                  }
                />
                {a.id} · 约 {a.estimated_tokens} tokens
              </summary>
              <pre>{a.xml}</pre>
            </details>
          ))}
          <p>
            估计{" "}
            {preview.blocks.reduce(
              (n: number, x: Row) => n + (x.enabled ? x.estimated_tokens : 0),
              0,
            )}{" "}
            tokens，按字符粗估
          </p>
          <button
            className="primary"
            disabled={!online || dirty}
            onClick={() => run(() => generate())}
          >
            确认发送并扩写
          </button>
        </article>
      )}
      {draft && (
        <article>
          <h2>候选稿</h2>
          {selection && <del>{selection.target}</del>}
          <pre className="candidate">{draft}</pre>
          <div className="row">
            <button
              disabled={!done || dirty || !online}
              onClick={() =>
                run(async () => {
                  if (selection)
                    await saveText(
                      c!.content.slice(0, selection.start) +
                        draft +
                        c!.content.slice(selection.end),
                    );
                  else if (
                    confirm(
                      "将此稿保存到场景并在正文末尾追加？已有正文将保留。",
                    )
                  ) {
                    await api("chapters/" + c!.id + "/append", {
                      scene_id: s!.id,
                      draft_text: draft,
                      scene_version: s!.updated_at,
                      base_updated_at: c!.updated_at,
                    });
                    await load(c!.id, s!.id);
                  }
                })
              }
            >
              {selection ? "采纳" : "采纳并追加"}
            </button>
            <button onClick={() => run(() => generate(selection))}>
              换一版
            </button>
            <button onClick={() => D("")}>放弃</button>
          </div>
        </article>
      )}
      {!!proposals.length && (
        <>
          <h2>审核变化</h2>
          {[...proposals]
            .sort(
              (a, b) =>
                Object.keys(proposalLabels).indexOf(a.proposal_type) -
                Object.keys(proposalLabels).indexOf(b.proposal_type),
            )
            .map((a) => (
              <article key={a.id} className={a.proposal_type}>
                <label>
                  <input
                    type="checkbox"
                    checked={chosen.includes(a.id)}
                    onChange={() =>
                      Y(
                        chosen.includes(a.id)
                          ? chosen.filter((x) => x !== a.id)
                          : [...chosen, a.id],
                      )
                    }
                  />
                  {proposalLabels[a.proposal_type]}
                </label>
                <pre>
                  {JSON.stringify(JSON.parse(a.payload_json).value, null, 2)}
                </pre>
                <button
                  onClick={() => {
                    const pos = c!.content.indexOf(a.evidence_quote);
                    if (pos !== c!.content.lastIndexOf(a.evidence_quote)) {
                      M("原文存在多处相同证据，请人工定位");
                      return;
                    }
                    if (pos >= 0 && editor.current) {
                      editor.current.focus();
                      editor.current.setSelectionRange(
                        pos,
                        pos + a.evidence_quote.length,
                      );
                    }
                  }}
                >
                  {a.evidence_quote}
                </button>
                <button
                  onClick={() => {
                    const v = prompt(
                      "修改提案 JSON",
                      JSON.stringify(JSON.parse(a.payload_json).value),
                    );
                    if (v)
                      run(async () => {
                        P(
                          await api(
                            "proposals/" + a.id,
                            {
                              previous: a.payload_json,
                              payload_json: JSON.stringify({
                                value: JSON.parse(v),
                              }),
                            },
                            "PATCH",
                          ),
                        );
                        Y([]);
                      });
                  }}
                >
                  编辑提案
                </button>
              </article>
            ))}
          <div className="row">
            {["批准入库", "拒绝"].map((x, j) => (
              <button
                key={x}
                disabled={!chosen.length || dirty || locked || !online}
                onClick={() =>
                  run(async () => {
                    await api("chapters/" + c!.id + "/proposals/commit", {
                      base_updated_at: c!.updated_at,
                      reviewed: Object.fromEntries(
                        proposals.map((a) => [a.id, a.payload_json]),
                      ),
                      approved_ids: j ? [] : chosen,
                      rejected_ids: j ? chosen : [],
                    });
                    if (!j && confirm("已入库，是否上锁？"))
                      await api(
                        "chapters/" + c!.id + "/lock",
                        { is_locked: 1 },
                        "PATCH",
                      );
                    await load(c!.id, s?.id);
                  })
                }
              >
                {x} ({chosen.length})
              </button>
            ))}
          </div>
        </>
      )}
    </>
  );
  const lore = (
    <>
      <div className="row">
        <button onClick={() => edit("projects", book)}>世界规则与简介</button>
        {["character_state_logs", "relationship_events"].map((t, i) => (
          <button
            key={t}
            onClick={() =>
              edit(
                t,
                {},
                {
                  chapter_id:
                    c && confirm("挂到当前章？取消则记录为开书设定")
                      ? c.id
                      : null,
                },
              )
            }
          >
            {i ? "新增关系" : "追加状态"}
          </button>
        ))}
      </div>
      <input
        placeholder="查找设定或别名"
        value={keyword}
        onChange={(e) => setKeyword(e.target.value)}
      />
      {["characters", "locations", "foreshadowings", "plotlines"].map((t) => (
        <section key={t}>
          <div className="row">
            <h2>{labels[t]}</h2>
            <button onClick={() => edit(t)}>＋ 新增{labels[t]}</button>
          </div>
          {list(t)
            .filter((a) => !keyword || JSON.stringify(a).includes(keyword))
            .map((a) => (
              <details key={a.id}>
                <summary>
                  {name(a)} {a.is_locked ? "· 锁定" : ""}
                </summary>
                {tools(t, a)}
                <pre>{JSON.stringify(a, null, 2)}</pre>
              </details>
            ))}
        </section>
      ))}
      <details>
        <summary>30 天回收站</summary>
        {list("trash").map((a) => (
          <button
            key={a.id}
            onClick={() => run(() => op(a.resource, a, "/restore"))}
          >
            恢复 {name(a) || a.content} · {a.deleted_at}
          </button>
        ))}
      </details>
      <div className="row">
        <button
          onClick={() =>
            run(async () =>
              M("备份完成 " + (await api("backups", {})).filename),
            )
          }
        >
          热备份
        </button>
        <a href={"/api/" + base + "export"}>导出 Markdown ZIP</a>
      </div>
    </>
  );
  return (
    <div className="studio">
      <header>
        <strong>
          <Feather />
          {book.title}
        </strong>
        <button onClick={() => safe() && close()}>作品与文风</button>
        <ModelSettings api={api} onSave={reset} />
        <button className={online ? "on" : "off"} onClick={ping}>
          {online ? "● 已连本机" : "● 离线模式"} · 待同步 ({count})
        </button>
        <button
          onClick={() =>
            run(async () => {
              if (
                confirm("仅限个人设备。离线副本可在本机免登录读取，确认缓存？")
              ) {
                await cache(scenes);
                localStorage["cache" + p] = "1";
                M("已缓存最近打开的章节细纲和设定");
              }
            })
          }
        >
          缓存到手机
        </button>
        <button
          onClick={() =>
            run(async () => {
              if (safe()) {
                if (
                  !confirm(
                    "退出将清除本设备的离线阅读副本，未同步队列保留。确认退出？",
                  )
                )
                  return;
                await api("auth/logout", {});
                await local.books.clear();
                for (const key of Object.keys(localStorage))
                  if (key.startsWith("cache")) localStorage.removeItem(key);
                location.reload();
              }
            })
          }
        >
          退出
        </button>
      </header>
      <div className="notice" role="status">
        {busy ? "处理中…" : msg || (dirty ? "修改尚未保存" : "")}{" "}
        {busy && (
          <button onClick={() => controller.current?.abort()}>停止生成</button>
        )}
      </div>
      {conflicts.map((x) => (
        <article key={x.id || x.scene_id}>
          <h3>{x.detail || "两端版本分叉"}</h3>
          <div className="grid grid-cols-2 gap-3">
            <section>
              电脑端 · {x.updated_at}
              <pre>{x.beat_sheet ?? x.content}</pre>
            </section>
            <section>
              手机稿 · {x.local?.base_updated_at || x.local?.client_updated_at}
              <pre>{x.local?.beat_sheet ?? x.local?.content}</pre>
            </section>
          </div>
          <div className="row">
            <button onClick={() => run(() => resolve(x, 0))}>保留电脑端</button>
            {x.scene_id && !x.status && (
              <button onClick={() => run(() => resolve(x, 1))}>
                以手机覆盖
              </button>
            )}
            <button onClick={() => run(() => resolve(x, 2))}>另存为灵感</button>
            <button onClick={() => K([])}>稍后处理</button>
          </div>
        </article>
      ))}
      <fieldset
        disabled={busy}
        className={collapse ? "workspace small" : "workspace"}
      >
        <aside>
          <button onClick={() => T(!collapse)}>
            {collapse ? "展开" : "收起目录"}
          </button>
          {!collapse && tree}
          {!collapse && (
            <details>
              <summary>多线泳道</summary>
              <button
                onClick={() =>
                  run(async () => V({ 泳道: await api(base + "lanes") }))
                }
              >
                查看全书
              </button>
            </details>
          )}
          {!collapse && (
            <details>
              <summary>伏笔雷达</summary>
              <input
                type="number"
                value={threshold}
                onChange={(e) => Z(+e.target.value)}
              />
              {list("foreshadowings").map((x) => {
                const last = list("chapters").find(
                  (a) =>
                    a.id ===
                    (x.last_touched_chapter_id || x.planted_chapter_id),
                );
                return (
                  <button
                    key={x.id}
                    style={{
                      color:
                        last &&
                        c &&
                        c.chapter_order - last.chapter_order > threshold &&
                        ["planted", "advanced"].includes(x.status)
                          ? "red"
                          : "",
                    }}
                    onClick={() => last && go(last.id)}
                  >
                    {x.title} {x.status}
                  </button>
                );
              })}
            </details>
          )}
        </aside>
        <main>
          <div className="row tabs">
            {tabs.map((t) => (
              <button
                key={t}
                aria-pressed={tab === t}
                onClick={() => {
                  if (t !== tab && safe()) {
                    if (dirty) run(() => load(c?.id, s?.id));
                    pick(t);
                  }
                }}
              >
                {t}
              </button>
            ))}
          </div>
          {c && (
            <>
              <div className="row">
                <h2>
                  {c.chapter_order} / {c.title}
                </h2>
                {tools("chapters", c)}
              </div>
              <p>
                {c.outline_goal} · {c.status} · {c.word_count} 字{" "}
                {locked ? " · 已锁定" : ""}
              </p>
            </>
          )}
          {tab === "灵感" ? (
            <Notes book={book} connected={online} chapter={c} />
          ) : tab === "设定" ? (
            lore
          ) : !c ? (
            <p>从卷章目录新建一卷，再添加章节。</p>
          ) : tab === "细纲" ? (
            assembly
          ) : (
            reader
          )}
        </main>
        <aside>
          {review}
          <details>
            <summary>关系时间轴</summary>
            <input
              type="range"
              min={0}
              max={Math.max(0, list("chapters").length - 1)}
              defaultValue={0}
              onChange={(e) => {
                const a = list("chapters")[+e.target.value];
                if (a)
                  run(async () =>
                    V({
                      章节: a.title,
                      关系: (await api("chapters/" + a.id + "/snapshot"))
                        .relationships,
                    }),
                  );
              }}
            />
            <button onClick={() => V(snap)}>查看本章快照</button>
          </details>
          <details>
            <summary>全书与分卷摘要草案</summary>
            <p>仅使用截至当前章的已确认摘要。结果供核对，不自动入库。</p>
            {c &&
              ["本卷", "全书"].map((scope, i) => (
                <button
                  key={scope}
                  disabled={!online}
                  onClick={() =>
                    run(async () => {
                      if (
                        confirm(
                          "将范围内已确认摘要分组发送至摘要模型，可能产生多次调用费用。确认？",
                        )
                      ) {
                        const r = await api(base + "digest/" + c.id, {
                          scope: i ? "book" : "volume",
                        });
                        V({ 建议: r.text });
                      }
                    })
                  }
                >
                  整理{scope}摘要
                </button>
              ))}
          </details>
          <details>
            <summary>AI 副驾驶</summary>
            <textarea
              placeholder="输入构思或待摘要材料"
              value={chat}
              onChange={(e) => A(e.target.value)}
            />
            {["chat", "summarizing"].map((slot, i) => (
              <button
                key={slot}
                disabled={!online || !chat}
                onClick={() =>
                  run(async () =>
                    V({
                      建议: (
                        await api(base + "assist/" + slot, {
                          text: (i ? "请摘要以下内容并给出标签：" : "") + chat,
                        })
                      ).text,
                    }),
                  )
                }
              >
                {i ? "生成摘要及标签" : "发送构思"}
              </button>
            ))}
          </details>
        </aside>
      </fieldset>
      {tab !== "审稿" && (
        <button
          className="primary fab"
          aria-label="速记"
          onClick={() => Q(true)}
        >
          <Plus />
        </button>
      )}
      {(form || view || quick) && (
        <div className="shade">
          <article>
            <button
              disabled={busy}
              onClick={() => {
                J(undefined);
                V(undefined);
                Q(false);
              }}
            >
              关闭 ×
            </button>
            {quick && (
              <Notes
                book={book}
                connected={online}
                quick
                close={() => {
                  Q(false);
                  ping();
                }}
              />
            )}
            {view &&
              (view.泳道 ? (
                <Lanes
                  rows={view.泳道}
                  go={(id) => {
                    V(undefined);
                    go(id);
                  }}
                />
              ) : view.关系 ? (
                <>
                  <h2>{view.章节} · 开场</h2>
                  <Relationships rows={view.关系} people={list("characters")} />
                </>
              ) : view.建议 ? (
                <>
                  <pre>{view.建议}</pre>
                  <button
                    onClick={() =>
                      run(async () => {
                        await local.queue.put(spark(p, view.建议, ["构思"]));
                        V(undefined);
                        await ping();
                      })
                    }
                  >
                    另存为灵感
                  </button>
                </>
              ) : (
                <pre>{JSON.stringify(view, null, 2)}</pre>
              ))}
            {form && (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  const data = new FormData(e.currentTarget);
                  run(() => submit(data));
                }}
              >
                <h2>
                  {form.a.id ? "编辑" : "新增"}
                  {labels[form.t]}
                  {form.t === "character_state_logs"
                    ? "人物变化"
                    : form.t === "relationship_events"
                      ? "关系事件"
                      : ""}
                </h2>
                {form.t === "character_state_logs" && (
                  <p>
                    只填写有变化的内容。物品格式为{" "}
                    {'{"add":["剑"],"remove":[]}'}，秘密使用 learned 和
                    exposed。
                  </p>
                )}
                {(forms[form.t] || "title 场景名")
                  .split(" ")
                  .map((k, i, keys) => {
                    if (i % 2) return null;
                    const opts =
                      k === "status"
                        ? form.t === "volumes"
                          ? ["planning", "writing", "completed"]
                          : [
                              "idea",
                              "outlined",
                              "drafting",
                              "polished",
                              "published",
                            ]
                        : options[k];
                    return (
                      <label key={k}>
                        {keys[i + 1]}
                        {opts ? (
                          <select
                            name={k}
                            defaultValue={
                              form.a[k] ??
                              (k === "role_tier" ? "supporting" : undefined)
                            }
                          >
                            {opts.map((x: string) => (
                              <option key={x} value={x}>
                                {x || "维持原状态"}
                              </option>
                            ))}
                          </select>
                        ) : types[k] ? (
                          <select name={k} defaultValue={form.a[k] || ""}>
                            <option value="">未指定</option>
                            {list(types[k]).map((a) => (
                              <option key={a.id} value={a.id}>
                                {name(a)}
                              </option>
                            ))}
                          </select>
                        ) : (
                          <textarea
                            name={k}
                            required={[
                              "title",
                              "name",
                              "description",
                              "change_reason",
                              "surface_relation",
                              "trigger_event",
                            ].includes(k)}
                            defaultValue={
                              form.a[k] ??
                              (k === "aliases_json"
                                ? "[]"
                                : k.includes("delta")
                                  ? "{}"
                                  : k === "trust_score"
                                    ? "0"
                                    : "")
                            }
                          />
                        )}
                      </label>
                    );
                  })}
                <p>{msg}</p>
                <button disabled={busy} className="primary">
                  保存
                </button>
              </form>
            )}
          </article>
        </div>
      )}
    </div>
  );
}
