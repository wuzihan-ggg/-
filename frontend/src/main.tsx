import { Studio } from "./Studio";
import { Offline } from "./Notes";
import { ModelSettings } from "./ModelSettings";
import { useEffect, useState, useCallback } from "react";
import { createRoot } from "react-dom/client";
import {
  BookOpen,
  Network,
  Settings2,
  Feather,
  Plus,
  RotateCcw,
  Check,
  Eye,
  ArrowRight,
  PenLine,
} from "lucide-react";
import "./style.css";

import { Outline, type Book } from "./Outline";
import { StoryTree } from "./StoryTree";
import "./tree.css";
type Page = "style" | "outline" | "tree" | "models";
type Template = { names: string[]; sections: string[] };
const hints = [
  "视角、节奏与移动端排版",
  "可增删禁用词或整段清空",
  "口癖、信息差与对话节奏",
  "最后一个节拍与留白",
  "请按本书设定替换示例",
  "可替换示例，建议使用自己满意的 200–300 字",
];
async function api(
  path: string,
  data?: unknown,
  method = data ? "POST" : "GET",
) {
  const r = await fetch("/api/" + path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  const v = await r.json();
  if (!r.ok)
    throw new Error(typeof v.detail === "string" ? v.detail : "请检查输入内容");
  return v;
}
function Logo() {
  return (
    <strong className="flex items-center gap-2">
      <Feather size={25} /> NovelStudio
    </strong>
  );
}
function App() {
  const [page, go] = useState<Page>("style");
  const [editing, setEditing] = useState(false),
    [working, setWorking] = useState(false);
  const guard = useCallback((dirty: boolean, busy: boolean) => {
    setEditing(dirty);
    setWorking(busy);
  }, []);
  const [studio, show] = useState(false),
    [offline, setOffline] = useState(false);
  const [route, setRoute] = useState({
    model: "",
    gateway: "",
    route_version: "",
  });
  const [tpl, T] = useState<Template>(),
    [books, B] = useState<Book[]>([]),
    [book, S] = useState<Book>();
  const [title, H] = useState(""),
    [parts, P] = useState<string[]>([]),
    [tab, A] = useState(0);
  const [msg, M] = useState(""),
    [busy, W] = useState(false),
    [pin, K] = useState("");
  const [mode, D] = useState("expand"),
    [material, I] = useState(""),
    [prompt, Q] = useState(""),
    [candidate, C] = useState("");
  const [auth, L] = useState(false);
  const dirty = book
    ? title !== book.title ||
      JSON.stringify({ sections: parts }) !== book.style_guide
    : !!title || JSON.stringify(parts) !== JSON.stringify(tpl?.sections);
  function reset() {
    Q("");
    C("");
    M("");
  }
  function select(b: Book | undefined, t = tpl!) {
    S(b);
    H(b?.title || "");
    P(b ? JSON.parse(b.style_guide).sections : t.sections);
    A(0);
    I("");
    reset();
  }
  async function run(fn: () => Promise<void>) {
    W(true);
    M("");
    try {
      await fn();
    } catch (e) {
      const m = (e as Error).message;
      M(m);
      if (m === "请重新登录") L(false);
    } finally {
      W(false);
    }
  }
  async function load(login = false) {
    if (login) {
      await api("auth/login", { pin });
      K("");
    }
    if (!tpl) {
      const t = await api("style-template"),
        list = await api("projects");
      T(t);
      B(list);
      select(list[0], t);
      if (list.length) go("tree");
    }
    L(true);
  }
  useEffect(() => {
    void run(() => load());
  }, []);
  useEffect(() => {
    if (!auth || !(dirty || editing || working)) return;
    function leave(e: BeforeUnloadEvent) {
      e.preventDefault();
      e.returnValue = true;
    }
    window.addEventListener("beforeunload", leave);
    return () => window.removeEventListener("beforeunload", leave);
  }, [auth, dirty, editing, working]);
  if (offline) return <Offline />;
  if (studio && book)
    return <Studio key={book.id} book={book} close={() => show(false)} />;
  if (!auth || !tpl)
    return (
      <main className="login">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void run(() => load(true));
          }}
        >
          <Logo />
          <h1>打开写作台</h1>
          <button type="button" onClick={() => setOffline(true)}>
            打开个人设备离线副本
          </button>
          <p>输入本机访问口令，管理作品与文风。</p>
          <input
            type="password"
            required
            placeholder="本机访问口令"
            autoComplete="current-password"
            value={pin}
            onChange={(e) => K(e.target.value)}
          />
          <button className="primary" disabled={busy}>
            进入工作台 <ArrowRight size={17} />
          </button>
          <p role="status">{msg}</p>
        </form>
      </main>
    );
  function change(v: string) {
    P(parts.map((x, i) => (i === tab ? v : x)));
    reset();
  }
  function switchBook(b?: Book) {
    if (!leave()) return;
    select(b);
    go(b ? "tree" : "style");
  }
  function leave() {
    if (working || busy) return false;
    if ((dirty || editing) && !confirm("放弃未保存的修改或候选稿？"))
      return false;
    guard(false, false);
    if (dirty) select(book);
    return true;
  }
  function changePage(next: Page) {
    if (page !== next && leave()) go(next);
  }
  function savedOutline(b: Book) {
    B([b, ...books.filter((x) => x.id !== b.id)]);
    select(b);
  }
  async function save() {
    const b = await api(
      book ? "projects/" + book.id : "projects",
      {
        title,
        style_guide: JSON.stringify({ sections: parts }),
        base_updated_at: book?.updated_at,
      },
      book ? "PATCH" : "POST",
    );
    B([b, ...books.filter((x) => x.id !== b.id)]);
    S(b);
    H(b.title);
    reset();
    M("已保存，仅对本书生效");
  }
  async function trial(send = false) {
    const r = await api("projects/" + book!.id + "/style-trial", {
      mode,
      material,
      base_updated_at: book!.updated_at,
      route_version: send ? route.route_version : undefined,
      confirmed_prompt: send ? prompt : undefined,
    });
    if (send) C(r.candidate);
    else {
      setRoute(r);
      Q(r.prompt);
    }
  }
  return (
    <fieldset disabled={busy}>
      <header className="bookBar">
        <Logo />
        <nav aria-label="作品工作台">
          <button
            aria-pressed={page === "outline"}
            disabled={!book || working}
            onClick={() => changePage("outline")}
          >
            <BookOpen size={17} />
            大纲
          </button>
          <button
            aria-pressed={page === "tree"}
            disabled={!book || working}
            onClick={() => changePage("tree")}
          >
            <Network size={17} />
            故事树
          </button>
          <button
            aria-pressed={page === "style"}
            disabled={working}
            onClick={() => changePage("style")}
          >
            <PenLine size={17} />
            文风
          </button>
          <button
            aria-pressed={page === "models"}
            disabled={working}
            onClick={() => changePage("models")}
          >
            <Settings2 size={17} />
            模型设置
          </button>
        </nav>
        {book && (
          <button
            className="primary chaptersLink"
            disabled={working}
            title="卷章与场景工作台"
            onClick={() => {
              if (leave()) {
                go("style");
                show(true);
              }
            }}
          >
            进入创作
            <ArrowRight size={15} />
          </button>
        )}
        <div className="flex gap-3 items-center">
          <select
            aria-label="选择作品"
            disabled={working}
            value={book?.id || ""}
            onChange={(e) =>
              switchBook(books.find((x) => x.id === e.target.value))
            }
          >
            {!book && <option value="">新作品</option>}
            {books.map((b) => (
              <option key={b.id} value={b.id}>
                {b.title}
              </option>
            ))}
          </select>
          <button disabled={working} onClick={() => switchBook()}>
            <Plus size={16} />
            建书
          </button>
        </div>
      </header>
      {page === "models" ? (
        <ModelSettings guard={guard} api={api} onSave={reset} />
      ) : book && page === "outline" ? (
        <Outline
          key={book.id}
          book={book}
          guard={guard}
          onSave={savedOutline}
          openTree={() => changePage("tree")}
        />
      ) : book && page === "tree" ? (
        <StoryTree key={book.id} book={book} guard={guard} />
      ) : (
        <main className="desk">
          <div className="flex items-center gap-2 text-sm text-teal-800">
            <BookOpen size={17} /> 作品设定　/　文风
          </div>
          <h1>文风设定</h1>
          <p>
            为每本书单独设定写作规则。保存后，扩写与重写试稿将使用最新文风。
          </p>
          <label className="title">
            书名
            <input
              value={title}
              maxLength={200}
              placeholder="输入作品名称"
              onChange={(e) => {
                H(e.target.value);
                reset();
              }}
            />
          </label>
          <div className="layout">
            <nav>
              {tpl.names.map((name, i) => (
                <button
                  key={name}
                  aria-pressed={tab === i}
                  onClick={() => A(i)}
                >
                  <span>0{i + 1}</span>
                  {name}
                  {parts[i] !== tpl.sections[i] && <PenLine size={13} />}
                </button>
              ))}
            </nav>
            <article>
              <div className="flex justify-between gap-2 items-start">
                <div>
                  <h2>{tpl.names[tab]}</h2>
                  <p>{hints[tab]}</p>
                </div>
                <button
                  className="restore"
                  disabled={parts[tab] === tpl.sections[tab]}
                  onClick={() =>
                    confirm("将本段恢复为初始模板？保存后生效。") &&
                    change(tpl.sections[tab])
                  }
                >
                  <RotateCcw size={14} />
                  恢复本段
                </button>
              </div>
              <textarea
                key={tab}
                aria-label={tpl.names[tab]}
                value={parts[tab]}
                onChange={(e) => change(e.target.value)}
              />
              <footer>
                <small>{Array.from(parts[tab]).length} 字 · 留空即停用</small>
                <button onClick={() => A((tab + 1) % 6)}>
                  {tab === 5 ? "回到首段" : "下一段"}
                  <ArrowRight size={15} />
                </button>
              </footer>
            </article>
          </div>
          <details>
            <summary>文风试写　·　预览模型输入</summary>
            {dirty || !book ? (
              <p>请先保存本书文风。</p>
            ) : (
              <>
                <select
                  value={mode}
                  onChange={(e) => {
                    D(e.target.value);
                    reset();
                  }}
                >
                  <option value="expand">场景扩写</option>
                  <option value="rewrite">段落重写</option>
                </select>
                <textarea
                  className="material"
                  maxLength={6000}
                  value={material}
                  onChange={(e) => {
                    I(e.target.value);
                    reset();
                  }}
                  placeholder={
                    mode === "expand"
                      ? "输入试写细纲，可注明视角、口癖和最后一个节拍"
                      : "粘贴待重写的自然段"
                  }
                />
                <button
                  disabled={!material.trim()}
                  onClick={() => run(() => trial())}
                >
                  <Eye size={16} />
                  预览提示词
                </button>
                {prompt && (
                  <>
                    <p>
                      正文模型 · {route.model} · {route.gateway}
                    </p>
                    <pre>{prompt}</pre>
                    <p>
                      确认后将向已配置的模型发送以上全文，可能产生费用。试稿不会写入正文。
                    </p>
                    <button
                      className="primary"
                      onClick={() => run(() => trial(true))}
                    >
                      {candidate ? "换一版" : "确认试写"}
                    </button>
                  </>
                )}
                {candidate && (
                  <>
                    <h2>候选稿</h2>
                    {mode === "rewrite" && <del>{material}</del>}
                    <pre className="candidate">{candidate}</pre>
                    <button onClick={() => C("")}>放弃</button>
                  </>
                )}
              </>
            )}
          </details>
          <footer className="save">
            <span role="status">
              {busy
                ? "处理中…"
                : msg ||
                  (dirty ? "有未保存的修改" : book ? "已保存" : "新书模板")}
            </span>
            <button
              disabled={!title.trim() || (!dirty && !!book)}
              className="primary"
              onClick={() => run(save)}
            >
              <Check size={17} />
              {book ? "保存文风" : "创建作品"}
            </button>
          </footer>
        </main>
      )}
    </fieldset>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
