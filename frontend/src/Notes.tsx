import { useEffect, useState } from "react";
import { api, local, Row, spark, sync } from "./db/localDb";
export function Notes({
  book,
  connected,
  quick,
  close,
  chapter,
}: {
  book: Row;
  connected: boolean;
  quick?: boolean;
  close?: () => void;
  chapter?: Row;
}) {
  const pid = book.id;
  const [source, sourceSet] = useState("text");
  const [notes, N] = useState<Row[]>([]),
    [text, T] = useState(""),
    [tags, G] = useState<string[]>([]),
    [id, I] = useState(""),
    [msg, M] = useState("");
  async function reload() {
    const queued = (
      await local.queue.where("project_id").equals(pid).toArray()
    ).filter((x) => !x.scene_id);
    N(queued);
    const remote = connected
      ? await api("sparks?project_id=" + pid)
      : (await local.books.get(pid))?.notes || [];
    if (connected) await local.books.update(pid, { notes: remote });
    N([
      ...queued,
      ...remote.filter((x: Row) => !queued.some((y) => x.id === y.id)),
    ]);
  }
  useEffect(() => {
    reload().catch((e) => M(e.message));
    const refresh = () => reload().catch((e) => M(e.message));
    window.addEventListener("notesSynced", refresh);
    return () => window.removeEventListener("notesSynced", refresh);
  }, [connected, pid]);
  async function save() {
    const row = spark(pid, text, tags, id || undefined);
    row.source = source;
    await local.queue.put(row);
    T("");
    I("");
    G([]);
    M("已保存到本机");
    if (quick) {
      close?.();
      return;
    }
    await reload();
  }
  async function promote(n: Row, t: string) {
    const name = prompt("名称或标题", n.content.slice(0, 12));
    if (!name) return;
    await api("sparks/" + n.id + "/promote", {
      promoted_entity_type: t,
      promoted_entity_id: chapter?.id,
      name,
      title: name,
      description: n.content,
      core_persona: n.content,
      atmosphere: n.content,
    });
    await reload();
  }
  return (
    <section>
      <h2>灵感收件箱</h2>
      <textarea
        autoFocus
        placeholder="记下刚想到的画面…"
        value={text}
        onChange={(e) => T(e.target.value)}
      />
      <div className="row">
        <button
          aria-pressed={source === "voice"}
          onClick={() => sourceSet(source === "voice" ? "text" : "voice")}
        >
          语音转写
        </button>
        {["人物", "场景", "伏笔", "对白"].map((x) => (
          <button
            key={x}
            aria-pressed={tags.includes(x)}
            onClick={() =>
              G(tags.includes(x) ? tags.filter((y) => y !== x) : [...tags, x])
            }
          >
            #{x}
          </button>
        ))}
        <button
          className="primary"
          disabled={!text.trim()}
          onClick={() => save().catch(() => M("保存失败，请复制输入"))}
        >
          保存灵感
        </button>
      </div>
      <p>{msg}</p>
      {!quick &&
        notes.map((n) => (
          <article
            draggable
            onDragStart={(e) => e.dataTransfer.setData("text/plain", n.content)}
            key={n.id}
          >
            {n.content}
            <p>
              {JSON.parse(n.tags_json).join(" · ")} ·{" "}
              {n.promoted_entity_id
                ? "已升格"
                : n.updated_at
                  ? "已同步"
                  : "待同步"}
            </p>
            {connected && n.updated_at && (
              <div className="row">
                {n.status !== "promoted" && (
                  <button
                    onClick={async () => {
                      try {
                        await api(
                          "sparks/" + n.id,
                          {
                            status:
                              n.status === "archived" ? "inbox" : "archived",
                            base_updated_at: n.updated_at,
                          },
                          "PATCH",
                        );
                        await reload();
                      } catch (e) {
                        M((e as Error).message);
                      }
                    }}
                  >
                    {n.status === "archived" ? "返回收件箱" : "归档"}
                  </button>
                )}
                <button
                  onClick={async () => {
                    if (confirm("移至回收站，30 天内可还原？"))
                      try {
                        await api("sparks/" + n.id, undefined, "DELETE");
                        await reload();
                      } catch (e) {
                        M((e as Error).message);
                      }
                  }}
                >
                  删除灵感
                </button>
              </div>
            )}
            {!n.promoted_entity_id && (
              <div className="row">
                <button
                  onClick={() => {
                    T(n.content);
                    I(n.id);
                    sourceSet(n.source);
                    G(JSON.parse(n.tags_json));
                  }}
                >
                  编辑
                </button>
                {connected &&
                  n.updated_at &&
                  Object.entries({
                    characters: "转人物",
                    locations: "转地点",
                    foreshadowings: "转伏笔",
                    ...(chapter ? { chapters: "章节备选" } : {}),
                  }).map(([t, label]) => (
                    <button
                      key={t}
                      onClick={() => promote(n, t).catch((e) => M(e.message))}
                    >
                      {label}
                    </button>
                  ))}
              </div>
            )}
          </article>
        ))}
    </section>
  );
}
export function Offline() {
  const [books, B] = useState<Row[]>([]),
    [id, I] = useState(""),
    [text, T] = useState(""),
    [sid, S] = useState(""),
    [msg, M] = useState("");
  useEffect(() => {
    local.books.toArray().then(B);
    async function reconnect() {
      try {
        await api("auth/session");
        for (const book of await local.books.toArray()) {
          const problems = await sync(book.id);
          if (problems.length) M("存在待处理冲突，请重新连接并打开对应作品");
        }
        window.dispatchEvent(new Event("notesSynced"));
      } catch {
        /* retain offline edits */
      }
    }
    window.addEventListener("online", reconnect);
    const timer = setInterval(reconnect, 15000);
    return () => {
      clearInterval(timer);
      window.removeEventListener("online", reconnect);
    };
  }, []);
  const b = books.find((x) => x.id === id) || books[0];
  if (!b)
    return (
      <main className="desk">
        没有可用的离线副本
        <button onClick={() => location.reload()}>返回登录</button>
      </main>
    );
  const scenes: Row[] = b.scenes || [];
  async function save() {
    const old = await local.queue.get(sid);
    await local.queue.put({
      id: sid,
      scene_id: sid,
      project_id: b.id,
      revision: crypto.randomUUID(),
      base_updated_at:
        old?.base_updated_at || scenes.find((x) => x.id === sid)?.updated_at,
      beat_sheet: text,
    });
    M("已存草稿，重连后在写作台同步");
  }
  return (
    <main className="desk studio">
      <h1>离线模式 · 缓存可用</h1>
      <select
        value={b.id}
        onChange={(e) => {
          I(e.target.value);
          S("");
          T("");
        }}
      >
        {books.map((x) => (
          <option key={x.id} value={x.id}>
            {x.title}
          </option>
        ))}
      </select>
      <button onClick={() => location.reload()}>重新连接</button>
      <Notes key={b.id} book={b} connected={false} />
      <h2>最近打开的章节 · 细纲</h2>
      <select
        value={sid}
        onChange={async (e) => {
          const i = e.target.value;
          S(i);
          T(
            (await local.queue.get(i))?.beat_sheet ??
              scenes.find((x) => x.id === i)?.beat_sheet ??
              "",
          );
        }}
      >
        <option value="">选场景</option>
        {scenes.map((x) => (
          <option key={x.id} value={x.id}>
            {x.title}
          </option>
        ))}
      </select>
      {sid && (
        <>
          <textarea value={text} onChange={(e) => T(e.target.value)} />
          <button onClick={() => save().catch(() => M("保存失败"))}>
            保存离线细纲
          </button>
        </>
      )}
      <p>{msg}</p>
      <h2>只读设定 · 最新进度</h2>
      <p>{b.bundle?.generated_at} · AI 与定稿需连本机</p>
      {Object.entries({
        characters: "人物",
        relationships: "关系",
        locations: "地点",
        foreshadowings: "伏笔",
        summaries: "摘要",
      }).map(([k, label]) => (
        <details key={k}>
          <summary>{label}</summary>
          <pre>{JSON.stringify(b.bundle?.[k], null, 2)}</pre>
        </details>
      ))}
    </main>
  );
}
