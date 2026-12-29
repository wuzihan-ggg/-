import { createPortal } from "react-dom";
import { useEffect, useRef, useState } from "react";
import { BookPlus, Check, History, PenLine, Sparkles } from "lucide-react";
import { api } from "./db/localDb";
import {
  attributes,
  generate,
  manuscript,
  type Snapshot,
  type StoryForm,
} from "./storyApi";

const modes = { write: "起稿", revise: "修改", polish: "润色" };
type Mode = keyof typeof modes;
type Request = {
  mode: Mode;
  instruction: string;
  revision: number;
  include_previous: boolean;
  candidate?: string;
};
type Preview = {
  model: string;
  gateway: string;
  preview_id: string;
  prompt: string;
  estimated_tokens: number;
  max_tokens: number;
  request: Request;
};
type Chapter = {
  id: string;
  title: string;
  chapter_order: number;
  word_count: number;
  updated_at: string;
  is_locked: number;
};

export function Writing({
  base,
  data,
  locked,
  mark,
  run,
  reload,
}: {
  base: string;
  data: Snapshot;
  locked: boolean;
  mark: (v: boolean) => void;
  run: (task: () => Promise<void>) => Promise<void>;
  reload: (msg: string) => Promise<void>;
}) {
  const node = data.node!;
  const initial = manuscript(node);
  const path = base + "/" + node.id;
  const { revision } = data;
  const [form, set] = useState(initial);
  const [instruction, ask] = useState(""),
    [previous, include] = useState(false);
  const [preview, see] = useState<Preview>();
  const [candidate, offer] = useState(""),
    [streaming, stream] = useState<string>();
  const ctrl = useRef<AbortController | null>(null);
  const [versions, history] = useState("");
  const [targets, list] = useState<Chapter[]>(),
    [chapter, choose] = useState("");
  const target = targets?.find((c) => c.id === chapter);
  const dirty = JSON.stringify(initial) !== JSON.stringify(form);
  const valid =
    !!form.title.trim() &&
    Number.isInteger(form.target_words) &&
    form.target_words > 0 &&
    form.target_words <= 50000;
  const frozen = locked || !!candidate || streaming !== undefined;
  useEffect(
    () => mark(dirty || !!candidate || !!instruction),
    [mark, dirty, candidate, instruction],
  );
  // Keep the author's instruction and context choice while refreshing the saved version.
  useEffect(() => {
    set(manuscript(node));
    see(undefined);
    offer("");
    history("");
    list(undefined);
    choose("");
  }, [node]);
  function edit(patch: Partial<StoryForm>) {
    see(undefined);
    list(undefined);
    choose("");
    set({ ...form, ...patch });
  }
  function save(draft_text = form.draft_text) {
    void run(async () => {
      await api(path, { ...form, draft_text, revision }, "PUT");
      await reload("故事点已保存，章节未改动");
    });
  }
  function prepare(mode: Mode) {
    const request = {
      mode,
      instruction,
      revision,
      include_previous: previous,
      candidate: mode === "write" ? undefined : candidate || undefined,
    };
    void run(async () => {
      const response = await api(path + "/preview", request);
      see({ ...response, request });
    });
  }
  function send(preview: Preview) {
    void run(async () => {
      const ab = new AbortController();
      ctrl.current = ab;
      stream("");
      try {
        const text = await generate(
          path + "/generate",
          { ...preview.request, preview_id: preview.preview_id },
          ab.signal,
          stream,
        );
        ab.signal.throwIfAborted();
        offer(text);
        see(undefined);
      } catch (e) {
        if (!ab.signal.aborted) throw e;
      } finally {
        ctrl.current = null;
        stream(undefined);
      }
    });
  }
  const placed = new Set(
    data.placements.filter((c) => c.current_version).map((c) => c.chapter_id),
  );
  function chapters() {
    void run(async () => {
      const rows = await api(base.replace(/tree$/, "chapters"));
      list(rows);
      choose("");
    });
  }
  function place(c: Chapter) {
    if (
      !confirm(
        "将已保存的独立稿追加到第 " +
          c.chapter_order +
          " 章「" +
          c.title +
          "」末尾？章节原文和故事稿都会保留。",
      )
    )
      return;
    void run(async () => {
      await api(path + "/place", {
        revision,
        chapter_id: c.id,
        base_updated_at: c.updated_at,
      });
      await reload("已放入第 " + c.chapter_order + " 章「" + c.title + "」");
    });
  }
  return (
    <div className="writing">
      <fieldset disabled={frozen}>
        <div className="pointFields">
          <label>
            故事点名称
            <input
              maxLength={200}
              value={form.title}
              onChange={(e) => edit({ title: e.target.value })}
            />
          </label>
          <label>
            目标字数
            <input
              type="number"
              min="1"
              max="50000"
              value={form.target_words || ""}
              onChange={(e) => edit({ target_words: +e.target.value })}
            />
          </label>
        </div>
        <label>
          大概情节
          <textarea
            className="plot"
            value={form.plot}
            onChange={(e) => edit({ plot: e.target.value })}
            placeholder="从谁的视角开始？写下冲突、转折与最后一个节拍。"
          />
        </label>
        <div className="settingGrid">
          {(Object.keys(attributes) as (keyof typeof attributes)[]).map((k) => (
            <label key={k}>
              {attributes[k]}
              <textarea
                value={form[k]}
                onChange={(e) => edit({ [k]: e.target.value })}
              />
            </label>
          ))}
        </div>
        <label className="scriptLabel">
          <PenLine size={16} /> 独立稿{" "}
          <small>{Array.from(form.draft_text).length} 字</small>
          <textarea
            className="storyText"
            aria-label="独立稿"
            value={form.draft_text}
            onChange={(e) => edit({ draft_text: e.target.value })}
            placeholder="在这里自由写作，或先保存情节，再让 AI 起稿。"
          />
        </label>
      </fieldset>
      {dirty && (
        <div className="treeRow savePoint">
          <small>
            {valid ? "修改尚未保存" : "请填写名称与 1–50000 的整数目标字数"}
          </small>
          <button
            disabled={!valid || frozen}
            className="primary"
            onClick={() => save()}
          >
            <Check size={16} />
            保存故事点
          </button>
        </div>
      )}
      {data.versions.length > 0 && (
        <details>
          <summary>
            <History size={15} /> 历史稿 · {data.versions.length}
          </summary>
          {data.versions.map((v) => (
            <button
              key={v.id}
              onClick={() =>
                run(async () =>
                  history((await api(path + "/versions/" + v.id)).draft_text),
                )
              }
            >
              {new Date(v.saved_at).toLocaleString()} · {v.size} 字
            </button>
          ))}
          {versions && (
            <>
              <pre>{versions}</pre>
              <button
                disabled={frozen}
                onClick={() => {
                  if (
                    !dirty ||
                    confirm("用历史稿替换编辑框内容？保存后才生效。")
                  ) {
                    edit({ draft_text: versions });
                    history("");
                  }
                }}
              >
                载入编辑框
              </button>
            </>
          )}
        </details>
      )}
      {!locked && (
        <section className="assist">
          <h3>
            <Sparkles size={17} /> AI 创作
          </h3>
          <p>
            {dirty
              ? "先保存本点，再预览模型将收到的内容。"
              : candidate
                ? "修改与润色会沿用下方候选稿。重新起稿从情节开始。"
                : "使用本书大纲、世界观、文风、上级情节与设定、本点说明。先预览，再发送。"}
          </p>
          <label className="prevToggle">
            <input
              type="checkbox"
              checked={previous}
              onChange={(e) => {
                include(e.target.checked);
                see(undefined);
              }}
            />
            接续同级上一故事的末尾（最多 800 字）
          </label>
          <textarea
            aria-label="创作要求"
            maxLength={4000}
            placeholder="补充创作要求，例如，删去解释，把冲突藏进对话。"
            value={instruction}
            onChange={(e) => {
              ask(e.target.value);
              see(undefined);
            }}
          />
          <div className="treeRow aiModes">
            {(Object.keys(modes) as Mode[]).map((mode) => (
              <button
                key={mode}
                disabled={
                  dirty ||
                  !form.plot.trim() ||
                  (mode !== "write" && !(candidate || form.draft_text.trim()))
                }
                onClick={() => prepare(mode)}
              >
                {mode === "write" && candidate ? "重新起稿" : modes[mode]}
              </button>
            ))}
          </div>
          {!form.plot.trim() && <small>请填写并保存大概情节。</small>}
          {preview && streaming === undefined && (
            <div className="promptReview">
              <h3>{modes[preview.request.mode]}预览</h3>
              <p>
                {preview.model} · {preview.gateway}
              </p>
              <p>
                输入约 {preview.estimated_tokens} Token · 输出上限{" "}
                {preview.max_tokens} Token
              </p>
              {preview.estimated_tokens > 6000 && (
                <p className="danger">输入较长，确认前请检查模型容量与费用。</p>
              )}
              {preview.prompt.includes("<omitted_ancestors>") && (
                <p className="danger">
                  较远的上级信息已省略，请核对本点所需设定。
                </p>
              )}
              <pre>{preview.prompt}</pre>
              <p>
                将把上述全文发给已配置的模型，可能产生费用。
                {candidate && "生成成功将替换当前候选稿。"}原稿保持不变。
              </p>
              <div className="treeRow">
                <button onClick={() => see(undefined)}>取消</button>
                <button className="primary" onClick={() => send(preview)}>
                  确认生成
                </button>
              </div>
            </div>
          )}
          {streaming !== undefined && (
            <>
              {createPortal(
                <button
                  className="primary stopStory"
                  onClick={() => ctrl.current?.abort()}
                >
                  停止生成
                </button>,
                document.body,
              )}
              <pre className="candidate">{streaming || "正在生成…"}</pre>
            </>
          )}
          {candidate && streaming === undefined && (
            <div className="compare">
              {form.draft_text && (
                <>
                  <h3>已保存原稿</h3>
                  <del>{form.draft_text}</del>
                </>
              )}
              <h3>候选稿</h3>
              <pre className="candidate">{candidate}</pre>
              <div className="treeRow">
                <button
                  onClick={() => {
                    offer("");
                    see(undefined);
                  }}
                >
                  放弃
                </button>
                <button className="primary" onClick={() => save(candidate)}>
                  采纳为独立稿
                </button>
              </div>
            </div>
          )}
        </section>
      )}
      <section className="placement">
        <h3>
          <BookPlus size={17} /> 放入章节
        </h3>
        <p>仅追加已保存的独立稿。需要新建章节时，请到「进入创作」先建卷章。</p>
        {data.placements.map((c) => (
          <p key={c.placed_at}>
            {c.current_version ? "当前稿" : "历史稿"}已放入第 {c.chapter_order}{" "}
            章 · {c.title} · {new Date(c.placed_at).toLocaleString()}
          </p>
        ))}
        <button
          disabled={dirty || frozen || !form.draft_text.trim()}
          onClick={chapters}
        >
          {targets ? "刷新章节" : "选择目标章"}
        </button>
        {targets &&
          (targets.length ? (
            <div className="treeRow">
              <select
                aria-label="目标章"
                value={chapter}
                onChange={(e) => choose(e.target.value)}
              >
                <option value="">请选择章节</option>
                {targets.map((c) => (
                  <option
                    key={c.id}
                    value={c.id}
                    disabled={!!c.is_locked || placed.has(c.id)}
                  >
                    第 {c.chapter_order} 章 · {c.title}（
                    {placed.has(c.id)
                      ? "当前稿已追加"
                      : c.is_locked
                        ? "已锁定"
                        : c.word_count + " 字"}
                    ）
                  </option>
                ))}
              </select>
              <button
                className="primary"
                disabled={!target || dirty || frozen}
                onClick={() => target && place(target)}
              >
                追加到章末
              </button>
            </div>
          ) : (
            <small>本书暂无章节</small>
          ))}
      </section>
    </div>
  );
}
