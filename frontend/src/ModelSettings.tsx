import { useEffect, useState } from "react";
import { Settings2, X } from "lucide-react";

const labels = {
  drafting: "正文与重写",
  auditing: "完稿审计",
  summarizing: "摘要与打标",
  chat: "构思对话",
};
type Slot = keyof typeof labels;
type Config = {
  provider_name: string;
  base_url: string;
  model_name: string;
  api_key_env: string;
  temperature: number;
  max_tokens: number;
};
type Row = Config & {
  slot: Slot;
  configured: boolean;
  updated_at: string;
  default: Config;
};
const alternatives = [
  {
    provider_name: "dashscope",
    base_url: "https://dashscope.aliyuncs.com/compatible-mode/v1",
    api_key_env: "DASHSCOPE_API_KEY",
    model_name: "qwen4-max",
  },
  {
    provider_name: "openrouter",
    base_url: "https://openrouter.ai/api/v1",
    api_key_env: "OPENROUTER_API_KEY",
    model_name: "anthropic/claude-sonnet-5.5",
  },
];
const fields = {
  provider_name: "服务商",
  model_name: "模型 ID",
  base_url: "网关地址（HTTPS）",
  api_key_env: "密钥变量名",
  temperature: "温度",
  max_tokens: "最大输出 Token",
};
type Props = {
  api: (path: string, data?: unknown, method?: string) => Promise<any>;
  onSave: () => void;
  guard?: import("./Outline").Guard;
};
export function ModelSettings({ api, onSave, guard }: Props) {
  const [rows, setRows] = useState<Row[]>([]);
  const [index, setIndex] = useState(0);
  const [draft, setDraft] = useState<Row>();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const row = rows[index];
  const dirty = !!draft && JSON.stringify(row) !== JSON.stringify(draft);
  useEffect(() => {
    if (guard) void run(open);
  }, [guard]);
  useEffect(() => {
    guard?.(dirty, busy);
  }, [guard, dirty, busy]);
  function select(i: number, r?: Row) {
    if (dirty && !confirm("放弃本槽位未保存的修改？")) return;
    setIndex(i);
    setDraft(r);
    setMessage("");
  }
  async function run(fn: () => Promise<void>) {
    setBusy(true);
    setMessage("");
    try {
      await fn();
    } catch (e) {
      const error = (e as Error).message;
      if (!draft && !guard) alert(error);
      else setMessage(error);
    } finally {
      setBusy(false);
    }
  }
  function edit(values: Partial<Config>) {
    setMessage("");
    setDraft({ ...draft!, ...values });
  }
  async function open() {
    const result: Row[] = await api("model-routes");
    setRows(result);
    setIndex(0);
    setDraft(result[0]);
  }
  async function save() {
    const { slot, configured, default: defaults, ...body } = draft!;
    const saved: Row = await api("model-routes/" + slot, body, "PUT");
    setRows(rows.map((r) => (r.slot === slot ? saved : r)));
    setDraft(saved);
    if (slot === "drafting") onSave();
    setMessage("已保存，下次调用生效");
  }
  async function test() {
    if (
      !confirm("将向 " + row.base_url + " 发送简短测试，可能产生费用。继续？")
    )
      return;
    await api(
      "model-routes/" +
        row.slot +
        "/test?updated_at=" +
        encodeURIComponent(row.updated_at),
      {},
    );
    setMessage("连接成功，已收到有效回复");
  }
  if (!draft && guard)
    return (
      <main className="desk">
        <p role="status">{message || "读取模型配置…"}</p>
        {message && <button onClick={() => run(open)}>重试</button>}
      </main>
    );
  if (!draft)
    return (
      <button disabled={busy} onClick={() => run(open)}>
        <Settings2 size={17} />
        模型设置
      </button>
    );
  const panel = (
    <fieldset disabled={busy}>
      <div className="flex justify-between items-center">
        <h2>{guard ? "调用配置" : "模型设置"}</h2>
        {!guard && (
          <button aria-label="关闭模型设置" onClick={() => select(0)}>
            <X size={19} />
          </button>
        )}
      </div>
      <p>所有作品共用。每次只修改当前槽位。</p>
      <div className="slots">
        {rows.map((r, i) => (
          <button
            key={r.slot}
            aria-pressed={index === i}
            onClick={() => i !== index && select(i, r)}
          >
            {labels[r.slot]}
            <small>{r.slot}</small>
          </button>
        ))}
      </div>
      <div className="flex flex-wrap">
        <button onClick={() => edit(row.default)}>方案 A · DeepSeek</button>
        {alternatives.map((a) => (
          <button key={a.provider_name} onClick={() => edit(a)}>
            {a.provider_name === "dashscope"
              ? "百炼 · Qwen4-Max"
              : "OpenRouter · Sonnet 5.5"}
          </button>
        ))}
      </div>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void run(save);
        }}
      >
        {(Object.keys(fields) as (keyof Config)[]).map((k) => {
          const num = k === "temperature" || k === "max_tokens";
          return (
            <label key={k}>
              {fields[k]}
              <input
                required
                type={num ? "number" : k === "base_url" ? "url" : "text"}
                min={k === "temperature" ? 0 : 1}
                max={k === "temperature" ? 2 : undefined}
                step={k === "temperature" ? "any" : 1}
                pattern={
                  k === "api_key_env" ? "[A-Z][A-Z0-9_]*_API_KEY" : undefined
                }
                value={Number.isNaN(draft[k]) ? "" : draft[k]}
                onChange={(e) =>
                  edit({ [k]: num ? e.target.valueAsNumber : e.target.value })
                }
              />
            </label>
          );
        })}
        <p>
          {draft.api_key_env === row.api_key_env
            ? row.configured
              ? "密钥已配置"
              : "密钥未配置"
            : "保存后检查密钥"}{" "}
          · 只填变量名，密钥值在本机 .env 设置。自定义网关使用同前缀的 API_KEY
          和 BASE_URL。
        </p>
        <p role="status">
          {busy
            ? "处理中…"
            : message ||
              (dirty ? "有未保存的修改" : "预设模型的可用性以服务商回复为准。")}
        </p>
        <footer>
          <button
            type="button"
            disabled={dirty || !row.configured}
            onClick={() => run(test)}
          >
            测试连接
          </button>
          <button className="primary" disabled={!dirty}>
            保存当前槽位
          </button>
        </footer>
      </form>
    </fieldset>
  );
  if (guard)
    return (
      <main className="desk modelsPage">
        <div className="sectionHead">
          <span className="eyebrow">
            <Settings2 size={16} /> 全局配置
          </span>
          <h1>AI 模型</h1>
          <p>
            故事起稿、修改、润色均使用「正文与重写」。修改该槽位不会改变其他任务的模型。
          </p>
        </div>
        <article className="models">{panel}</article>
      </main>
    );
  return (
    <dialog
      className="models"
      ref={(el) => {
        if (el && !el.open) el.showModal();
      }}
      onCancel={(e) => {
        e.preventDefault();
        if (!busy) select(0);
      }}
    >
      {panel}
    </dialog>
  );
}
