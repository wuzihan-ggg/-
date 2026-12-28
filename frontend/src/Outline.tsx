import { useState, useEffect } from "react";
import { Check, Network, BookOpen, Globe2 } from "lucide-react";
import { api } from "./db/localDb";

export type Book = {
  id: string;
  title: string;
  updated_at: string;
  style_guide: string;
  outline: string;
  genre: string | null;
  logline: string | null;
  world_rules: string | null;
};

export type Guard = (dirty: boolean, busy: boolean) => void;

function fields(book: Book) {
  return {
    title: book.title,
    outline: book.outline ?? "",
    genre: book.genre ?? "",
    logline: book.logline ?? "",
    world_rules: book.world_rules ?? "",
  };
}

export function Outline({
  book,
  onSave,
  guard,
  openTree,
}: {
  book: Book;
  onSave: (book: Book) => void;
  guard: Guard;
  openTree: () => void;
}) {
  const [form, setForm] = useState(() => fields(book));
  const [busy, setBusy] = useState(false);
  const [message, notify] = useState("");
  const dirty = JSON.stringify(form) !== JSON.stringify(fields(book));
  useEffect(() => guard(dirty, busy), [guard, dirty, busy]);
  function field(key: keyof typeof form) {
    return {
      value: form[key],
      onChange: (
        e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>,
      ) => {
        setForm({ ...form, [key]: e.target.value });
        notify("");
      },
    };
  }
  async function save() {
    setBusy(true);
    try {
      const saved = await api(
        "projects/" + book.id,
        {
          ...form,
          style_guide: book.style_guide,
          base_updated_at: book.updated_at,
        },
        "PATCH",
      );
      onSave(saved);
      setForm(fields(saved));
      notify("大纲已保存");
    } catch (e) {
      notify((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <main className="desk outlineDesk">
      <div className="sectionHead">
        <span className="eyebrow">
          <BookOpen size={16} /> 作品蓝图
        </span>
        <h1>全书大纲</h1>
        <p>在这里写下贯穿全书的设定。每个故事点都能引用这份大纲。</p>
      </div>
      <fieldset disabled={busy}>
        <div className="outlineGrid">
          <article>
            <h2>故事核心</h2>
            <label>
              书名
              <input {...field("title")} maxLength={200} />
            </label>
            <label>
              题材
              <input
                {...field("genre")}
                placeholder="例如，东方玄幻、江湖悬疑"
              />
            </label>
            <label>
              一句话简介
              <input {...field("logline")} placeholder="故事的核心冲突" />
            </label>
            <label>
              主线与全书走向
              <textarea
                {...field("outline")}
                placeholder="谁想要什么？他因何受阻？这本书最终要写到哪里？"
              />
            </label>
          </article>
          <article>
            <h2>
              <Globe2 size={20} /> 世界观与各项设定
            </h2>
            <p>
              可按背景、势力、力量体系、装备和功法分段。只写全书通用的规则，具体遭遇留在故事点。
            </p>
            <textarea
              aria-label="世界观与各项设定"
              {...field("world_rules")}
              placeholder={
                "时代与地域\n\n阵营与人物\n\n装备、技能与功法\n\n限制与代价"
              }
            />
            <small>{Array.from(form.world_rules).length} 字</small>
          </article>
        </div>
        <footer className="save">
          <span role="status">
            {busy
              ? "正在保存…"
              : message || (dirty ? "大纲待保存" : "已与本书同步")}
          </span>
          <button disabled={dirty} onClick={openTree}>
            <Network size={16} />
            故事树
          </button>
          <button
            className="primary"
            disabled={!dirty || !form.title.trim()}
            onClick={save}
          >
            <Check size={16} />
            保存大纲
          </button>
        </footer>
      </fieldset>
    </main>
  );
}
