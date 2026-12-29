import { useEffect, useState } from "react";
import {
  ArrowDown,
  ArrowLeft,
  ArrowUp,
  ChevronDown,
  ChevronRight,
  Feather,
  GitBranch,
  LockKeyhole,
  LockKeyholeOpen,
  Network,
  Plus,
  RefreshCw,
  RotateCcw,
  Sprout,
  Trash2,
} from "lucide-react";
import { api } from "./db/localDb";
import type { Book, Guard } from "./Outline";
import { kinds, type Kind, type Point, type Snapshot } from "./storyApi";
import { Writing } from "./Writing";

type Creation = { kind: Kind; parent_id: string | null; before_id?: string };
type Screen = "choose" | "create" | "write" | "trash";

function BranchMap({
  nodes,
  selected,
  open,
  add,
  folded,
  toggle,
}: {
  nodes: Point[];
  selected?: string;
  open: (n: Point) => void;
  add: (d: Creation) => void;
  folded: Set<string>;
  toggle: (id: string) => void;
}) {
  const visible: Point[] = [];
  let hidden = Infinity;
  for (const node of nodes) {
    if (node.depth > hidden) continue;
    visible.push(node);
    hidden = folded.has(node.id) ? node.depth : Infinity;
  }
  const parents = new Set(nodes.map((n) => n.parent_id));
  const seen = new Set<string | null>();
  return (
    <div className="branchMap">
      {visible.map((n) => {
        const insert = n.parent_id !== null || seen.has(null);
        seen.add(n.parent_id);
        const Icon = { arc: Network, story: GitBranch, daily: Sprout }[n.kind];
        return (
          <div
            className={"branch " + n.kind}
            key={n.id}
            style={{ marginInlineStart: Math.min(n.depth, 5) * 16 }}
          >
            {insert && (
              <button
                className="interlude"
                aria-label={"在" + n.title + "前插入日常"}
                disabled={n.ancestor_locked}
                onClick={() =>
                  add({
                    kind: "daily",
                    parent_id: n.parent_id,
                    before_id: n.id,
                  })
                }
              >
                <Plus size={13} />
                日常
              </button>
            )}
            <div className="nodeLine" data-current={n.id === selected}>
              <button className="nodeText" onClick={() => open(n)}>
                <Icon size={17} />
                <span>
                  {n.depth > 5 && <small>第 {n.depth + 1} 层 · </small>}
                  {n.title}
                </span>
                {n.is_locked || n.ancestor_locked ? (
                  <LockKeyhole size={14} />
                ) : n.has_draft ? (
                  <Feather size={14} />
                ) : null}
              </button>
              {parents.has(n.id) && (
                <button
                  aria-label={(folded.has(n.id) ? "展开" : "收起") + n.title}
                  aria-expanded={!folded.has(n.id)}
                  onClick={() => toggle(n.id)}
                >
                  {folded.has(n.id) ? (
                    <ChevronRight size={17} />
                  ) : (
                    <ChevronDown size={17} />
                  )}
                </button>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}

export function StoryTree({ book, guard }: { book: Book; guard: Guard }) {
  const base = "projects/" + book.id + "/tree";
  const [snap, set] = useState<Snapshot>({
    revision: 0,
    nodes: [],
    trash: [],
    versions: [],
    placements: [],
  });
  const [screen, view] = useState<Screen>("choose");
  const [creating, create] = useState<Creation>();
  const [title, name] = useState("");
  const [folded, fold] = useState(new Set<string>());
  const [busy, wait] = useState(false),
    [dirty, mark] = useState(false),
    [message, tell] = useState("");
  const [mobile, show] = useState(false);
  const [ready, loaded] = useState(false);
  const { nodes, trash, node, revision } = snap;
  const focus = nodes.find((n) => n.id === node?.id);
  const locked = !!(focus?.is_locked || focus?.ancestor_locked);
  const siblings = nodes.filter((n) => n.parent_id === focus?.parent_id);
  const path: Point[] = [];
  const index = new Map(nodes.map((n) => [n.id, n]));
  for (
    let cur = focus;
    cur;
    cur = cur.parent_id ? index.get(cur.parent_id) : undefined
  )
    path.push(cur);
  path.reverse();
  useEffect(() => guard(dirty || !!title, busy), [guard, dirty, title, busy]);
  useEffect(() => {
    void run(() => load());
  }, [base]);
  async function run(task: () => Promise<void>) {
    tell("");
    wait(true);
    try {
      await task();
    } catch (e) {
      tell((e as Error).message);
    } finally {
      wait(false);
    }
  }
  function leave() {
    if (
      busy ||
      ((dirty || title) && !confirm("放弃本页未保存的修改或候选稿？"))
    )
      return false;
    return true;
  }
  function change(next: Screen, mobile = true) {
    name("");
    mark(false);
    tell("");
    show(mobile);
    view(next);
    if (window.innerWidth < 900) window.scrollTo(0, 0);
  }
  async function load(id?: string, next: Screen = "choose", notice = "") {
    const fresh = await api(
      base + (id ? "?focus=" + encodeURIComponent(id) : ""),
    );
    set(fresh);
    loaded(true);
    if (next !== "write" || screen !== "write" || node?.id !== id)
      change(next, !!id || next === "trash");
    tell(notice);
  }
  function add(d: Creation) {
    if (!leave()) return;
    create(d);
    change("create");
  }
  async function submit() {
    const result = await api(base, { ...creating, title, revision });
    const expanded = new Set(folded);
    if (creating?.parent_id) expanded.delete(creating.parent_id);
    fold(expanded);
    await load(result.id);
  }
  function action(n: Point, action: string) {
    if (
      action === "trash" &&
      !confirm(
        "将「" +
          n.title +
          "」及其分支移入回收站？30 天内可还原，已放入的章节保持不变。",
      )
    )
      return;
    void run(async () => {
      await api(base + "/" + n.id + "/action", { revision, action });
      await load(action === "trash" ? undefined : n.id);
    });
  }
  function toggle(id: string) {
    const next = new Set(folded);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    fold(next);
  }
  const back = () => {
    if (leave()) change("choose", false);
  };
  const newArc = () => add({ kind: "arc", parent_id: null });
  const count = nodes.filter((n) => n.kind === "arc").length;
  return (
    <main className="treeDesk desk">
      <fieldset
        disabled={busy}
        className={"treeGrid " + (mobile ? "showWork" : "")}
      >
        <section className="mapPane">
          <div className="eyebrow">
            <Network size={16} />
            故事树{" "}
            <button
              aria-label="重新载入故事树"
              onClick={() => leave() && run(() => load())}
            >
              <RefreshCw size={15} />
            </button>
          </div>
          <h1>{book.title}</h1>
          <div className="treeRow">
            <p>
              {count} 个大故事 · {nodes.length} 个故事点
            </p>
            <button onClick={() => leave() && change("trash")}>
              <Trash2 size={15} /> 回收站 {trash.length || ""}
            </button>
          </div>
          <BranchMap
            nodes={nodes}
            selected={focus?.id}
            folded={folded}
            toggle={toggle}
            add={add}
            open={(n) => leave() && run(() => load(n.id))}
          />
          {ready && !nodes.length && (
            <p className="emptyMap">
              从第一个大故事开始，沿主线拆出小故事。点连线上的「＋
              日常」插入过渡情节。
            </p>
          )}
          <button className="addArc" disabled={!ready} onClick={newArc}>
            <Plus size={17} />
            新建大故事
          </button>
        </section>
        <section className="workPane">
          <button className="treeBack" onClick={back}>
            <ArrowLeft size={16} />
            返回故事树
          </button>
          {screen === "create" && creating ? (
            <article className="choicePane">
              <div className="eyebrow">
                <GitBranch size={16} />
                {creating.before_id
                  ? "插在「" + index.get(creating.before_id)?.title + "」之前"
                  : creating.parent_id
                    ? "上级 · " + index.get(creating.parent_id)?.title
                    : "主干"}
              </div>
              <h2>
                {creating.kind === "daily"
                  ? "插入日常"
                  : "新建" + kinds[creating.kind]}
              </h2>
              <label>
                故事点名称
                <input
                  aria-label="故事点名称"
                  autoFocus
                  maxLength={200}
                  value={title}
                  onChange={(e) => name(e.target.value)}
                  onKeyDown={(e) => {
                    if (
                      e.key === "Enter" &&
                      !e.nativeEvent.isComposing &&
                      title.trim()
                    )
                      void run(submit);
                  }}
                  placeholder="用一句短语记住这段情节"
                />
              </label>
              <div className="treeRow">
                <button onClick={back}>取消</button>
                <button
                  className="primary"
                  disabled={!title.trim()}
                  onClick={() => run(submit)}
                >
                  确认创建
                </button>
              </div>
            </article>
          ) : screen === "trash" ? (
            <article className="choicePane">
              <h2>故事回收站</h2>
              <p>30 天内可还原整个分支。已单独删除的子点需先还原上级。</p>
              {trash.map((n) => (
                <div className="treeRow" key={n.id}>
                  <span>
                    {kinds[n.kind]} · {n.title}
                  </span>
                  <button
                    disabled={n.ancestor_locked}
                    onClick={() => action(n, "restore")}
                  >
                    <RotateCcw size={15} />
                    {n.ancestor_locked ? "上级已锁" : "还原"}
                  </button>
                </div>
              ))}
              {!trash.length && <p>暂无可还原的故事点。</p>}
            </article>
          ) : focus && node ? (
            <article className="pointPane">
              <div className="eyebrow">
                <GitBranch size={16} />
                {path.slice(0, -1).map((n) => n.title + " / ")}
                {kinds[focus.kind]}
              </div>
              <div className="treeRow">
                <h2>{node.title}</h2>
                {screen === "write" ? (
                  <button onClick={() => leave() && change("choose")}>
                    <ArrowLeft size={15} />
                    故事点
                  </button>
                ) : (
                  <button
                    disabled={focus.ancestor_locked}
                    onClick={() =>
                      action(focus, focus.is_locked ? "unlock" : "lock")
                    }
                  >
                    {locked ? (
                      <LockKeyhole size={15} />
                    ) : (
                      <LockKeyholeOpen size={15} />
                    )}
                    {focus.ancestor_locked
                      ? "上级已锁"
                      : locked
                        ? "解锁"
                        : "锁定"}
                  </button>
                )}
              </div>
              {screen === "write" ? (
                <Writing
                  key={node.id}
                  base={base}
                  data={snap}
                  locked={locked}
                  mark={mark}
                  run={run}
                  reload={(notice) => load(node.id, "write", notice)}
                />
              ) : (
                <>
                  <p className="synopsis">
                    {node.plot ||
                      "尚未填写情节。可以从这里再拆出一个小故事，也可以直接开始创作。"}
                  </p>
                  <div className="choiceGrid">
                    <button
                      disabled={locked}
                      onClick={() =>
                        add({ kind: "story", parent_id: focus.id })
                      }
                    >
                      <GitBranch />
                      创建分支<small>添加下一级小故事</small>
                    </button>
                    <button onClick={() => change("write")}>
                      <Feather />
                      {locked ? "查看稿件" : "进行创作"}
                      <small>{node.draft_text.length} 字 · 独立稿</small>
                    </button>
                  </div>
                  <div className="treeRow pointTools">
                    <button
                      disabled={locked || focus === siblings[0]}
                      onClick={() => action(focus, "up")}
                    >
                      <ArrowUp size={15} />
                      上移
                    </button>
                    <button
                      disabled={locked || focus === siblings.at(-1)}
                      onClick={() => action(focus, "down")}
                    >
                      <ArrowDown size={15} />
                      下移
                    </button>
                    <button
                      disabled={locked}
                      className="danger"
                      onClick={() => action(focus, "trash")}
                    >
                      <Trash2 size={15} />
                      删除分支
                    </button>
                  </div>
                </>
              )}
            </article>
          ) : (
            <article className="treeIntro">
              <div className="treeDrawing" aria-hidden="true">
                <Network size={64} strokeWidth={1.1} />
                <Sprout size={29} />
              </div>
              <h2>从大故事，到一场日常</h2>
              <p>
                选择左侧故事点，创建分支或进行创作。
                <br />
                独立稿可以反复修改，等你满意后再放入章节。
              </p>
            </article>
          )}
        </section>
      </fieldset>
      {message && (
        <div className="treeNotice" role="status">
          <span>{message}</span>
          <button onClick={() => tell("")}>知道了</button>
        </div>
      )}
    </main>
  );
}
