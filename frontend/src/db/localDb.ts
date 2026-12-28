import Dexie, { type Table } from "dexie";
export type Row = Record<string, any>;
class Cache extends Dexie {
  queue!: Table<Row, string>;
  books!: Table<Row, string>;
  constructor() {
    super("novel-studio");
    this.version(1).stores({ queue: "id,project_id", books: "id" });
  }
}
export const local = new Cache();
export async function api(
  path: string,
  data?: unknown,
  method = data ? "POST" : "GET",
) {
  const r = await fetch("/api/" + path, {
    method,
    body: data ? JSON.stringify(data) : undefined,
    headers: { "Content-Type": "application/json" },
    signal: AbortSignal.timeout(120000),
  });
  const v = r.status === 204 ? null : await r.json().catch(() => null);
  if (!r.ok)
    throw Error(
      typeof v?.detail === "string" ? v.detail : "请求失败 " + r.status,
    );
  return v;
}
export function spark(
  pid: string,
  content: string,
  tags: string[],
  id = crypto.randomUUID() as string,
) {
  const device = (localStorage.deviceId ||= crypto.randomUUID());
  return {
    id,
    project_id: pid,
    content,
    tags_json: JSON.stringify(tags),
    client_device_id: device,
    client_updated_at: new Date().toISOString(),
    source: "text",
    revision: crypto.randomUUID(),
  };
}
export async function sync(pid: string) {
  const list = await local.queue.where("project_id").equals(pid).toArray();
  if (!list.length) return [];
  const sentById = new Map(list.map((x) => [x.id, x]));
  const result = await api("sync/push", {
    sparks: list.filter((x) => !x.scene_id),
    drafts: list.filter((x) => x.scene_id),
  });
  await local.transaction("rw", local.queue, async () => {
    for (const a of result.acked) {
      const id = a.scene_id || a.id,
        current = await local.queue.get(id),
        sent = sentById.get(id);
      if (
        current &&
        sent &&
        current.client_updated_at === sent.client_updated_at &&
        current.revision === sent.revision
      )
        await local.queue.delete(id);
    }
  });
  return [...result.conflicts, ...result.errors].map((x) => ({
    ...x,
    local: sentById.get(x.scene_id || x.id),
  }));
}
