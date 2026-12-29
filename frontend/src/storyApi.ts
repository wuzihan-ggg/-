export const kinds = { arc: "大故事", story: "小故事", daily: "日常" };
export type Kind = keyof typeof kinds;
export type Point = {
  id: string;
  parent_id: string | null;
  kind: Kind;
  title: string;
  depth: number;
  is_locked: number;
  ancestor_locked: boolean;
  has_draft: boolean;
};
export const attributes = {
  characters: "人物",
  environment: "环境",
  equipment: "装备",
  skills: "技能",
  cultivation: "功法",
  notes: "特殊事物与备注",
};
export type StoryForm = Record<keyof typeof attributes, string> & {
  title: string;
  plot: string;
  target_words: number;
  draft_text: string;
};
export type Snapshot = {
  revision: number;
  nodes: Point[];
  trash: Point[];
  node?: StoryForm & { id: string };
  versions: { id: number; size: number; saved_at: string }[];
  placements: {
    chapter_id: string;
    current_version: number;
    chapter_order: number;
    title: string;
    placed_at: string;
  }[];
};
export function manuscript(n: StoryForm): StoryForm {
  const {
    title,
    plot,
    characters,
    environment,
    equipment,
    skills,
    cultivation,
    notes,
    target_words,
    draft_text,
  } = n;
  return {
    title,
    plot,
    characters,
    environment,
    equipment,
    skills,
    cultivation,
    notes,
    target_words,
    draft_text,
  };
}
export async function generate(
  path: string,
  payload: unknown,
  signal: AbortSignal,
  show: (text: string) => void,
) {
  const response = await fetch("/api/" + path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  });
  if (!response.ok) {
    const message = await response.json().catch(() => null);
    throw Error(
      typeof message?.detail === "string"
        ? message.detail
        : "生成失败，请检查输入和本机连接",
    );
  }
  if (!response.body) throw Error("未收到生成内容");
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "",
    text = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) throw Error("生成中断，原稿未变");
    buffer += value;
    const events = buffer.split("\n\n");
    buffer = events.pop()!;
    for (const event of events) {
      const line = event.split("\n").find((x) => x.startsWith("data: "));
      if (!line) continue;
      const data = JSON.parse(line.slice(6));
      if (data.detail) throw Error(data.detail);
      if (data.text) {
        text += data.text;
        show(text);
      }
      if (data.generation_id && text.trim()) return text;
    }
  }
}
