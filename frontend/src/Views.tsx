import { useState } from "react";
import { Row } from "./db/localDb";

export function Lanes({ rows, go }: { rows: Row[]; go: (id: string) => void }) {
  const [filter, F] = useState("");
  const lines = new Map<string, Row>();
  const columns = new Map<string, Row>();
  const grid = new Map<string, Row[]>();
  for (const a of rows) {
    const line = a.line_id || "none";
    lines.set(line, a);
    columns.set(a.chapter_id, a);
    const key = line + ":" + a.chapter_id;
    grid.set(key, [...(grid.get(key) || []), a]);
  }
  if (!rows.length) return <p>添加场景后即可查看情节线。</p>;
  return (
    <>
      <h2>多线叙事泳道</h2>
      <select value={filter} onChange={(e) => F(e.target.value)}>
        <option value="">全部情节线</option>
        {Array.from(lines, ([key, x]) => (
          <option key={key} value={key}>
            {x.name || "未绑定"}
          </option>
        ))}
      </select>
      <div className="laneScroll">
        <table>
          <thead>
            <tr>
              <th>情节线</th>
              {Array.from(columns, ([id, x]) => (
                <th key={id}>
                  {x.chapter_order} · {x.chapter}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {Array.from(
              lines,
              ([key, line]) =>
                (!filter || filter === key) && (
                  <tr key={key}>
                    <th>{line.name || "未绑定"}</th>
                    {Array.from(columns.keys(), (id) => (
                      <td key={id}>
                        {grid.get(key + ":" + id)?.map((x, i) => (
                          <button
                            key={i}
                            style={{
                              borderLeft:
                                "4px solid " + (line.color_hex || "#bea684"),
                            }}
                            onClick={() => go(id)}
                          >
                            {x.scene}
                          </button>
                        ))}
                      </td>
                    ))}
                  </tr>
                ),
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}
export function Relationships({
  rows,
  people,
}: {
  rows: Row[];
  people: Row[];
}) {
  const names = new Map(people.map((x) => [x.id, x.name]));
  if (!rows.length) return <p>暂无已确认的关系</p>;
  return (
    <>
      {rows.map((x) => (
        <article key={x.source_char_id + x.target_char_id}>
          <b>
            {names.get(x.source_char_id)} → {names.get(x.target_char_id)}
          </b>
          <p>
            表面 · {x.surface_relation}　真实 · {x.true_stance || "未知"}
          </p>
          <p>
            信任 {x.trust_score}　{x.trigger_event}
          </p>
        </article>
      ))}
    </>
  );
}
