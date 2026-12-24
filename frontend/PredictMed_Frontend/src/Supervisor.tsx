import React, { useState } from "react";
import {
  BarChart,
  Bar,
  ResponsiveContainer,
  XAxis,
  YAxis,
  Tooltip,
  Cell,
} from "recharts";
import {
  Props,
  Member,
  Stats,
  owner,
  open,
  rank,
  pct,
  Export,
  Tag,
  Empty,
} from "./common";
export function Supervisor({ d, ms, act, page, go }: Props) {
  const [draft, save] = useState<any>(null),
    [filter, choose] = useState(""),
    [drag, setDrag] = useState("");
  const all: Member[] = d.members.filter(open).sort(rank),
    nurses = Object.keys(d.capacity);
  const original = Object.fromEntries(all.map((m) => [m.id, m.owner]));
  const state = draft || {
    owners: original,
    capacity: d.capacity,
    minutes: d.minutes,
    version: d.version,
  };
  const { owners, capacity, minutes } = state;
  const free = (m: Member) => !owners[m.id];
  const remaining = all.filter(free);
  const rows = nurses.map((n) => ({
    n,
    name: owner(d, n),
    assigned: all.filter((m) => owners[m.id] === n).length,
    slots: Math.floor(capacity[n] / Math.max(minutes, 1)),
  }));
  function move(id: string, n: string) {
    save({ ...state, owners: { ...owners, [id]: n } });
  }
  function fill() {
    const next = { ...owners },
      pool = rows.map((r) => ({ ...r }));
    for (let m of remaining) {
      const r = pool.sort(
        (a, b) => b.slots - b.assigned - (a.slots - a.assigned),
      )[0];
      if (!r || r.slots <= r.assigned) break;
      next[m.id] = r.n;
      r.assigned++;
    }
    save({ ...state, owners: next });
  }
  let shown = ms.filter(
    (m) =>
      open(m) &&
      (page !== "Escalations" || m.flag) &&
      (page !== "Handoffs" ||
        m.status === "Clinical review" ||
        m.status === "Returned") &&
      (!filter || (filter === "none" ? free(m) : owners[m.id] === filter)),
  );
  if (page === "Reports")
    return (
      <section>
        <div className="row">
          <h2>Team workload</h2>
          <Export rows={rows} />
        </div>
        <ResponsiveContainer width="100%" height={300}>
          <BarChart
            data={rows}
            onClick={(a) => {
              if (a?.activeLabel)
                choose(rows.find((r) => r.name === a.activeLabel)?.n || "");
            }}
          >
            <XAxis dataKey="name" />
            <YAxis allowDecimals={false} />
            <Tooltip />
            <Bar dataKey="assigned" fill="#145ce0" />
            <Bar dataKey="slots" fill="#109985" />
          </BarChart>
        </ResponsiveContainer>
        <p>
          Blue · assigned cases &nbsp; Green · available capacity. Select a bar
          to inspect.
        </p>
        <button onClick={() => choose("")}>All nurses</button>
        {shown.map((m) => (
          <div className="item" key={m.id}>
            {m.name}
            <b>{owner(d, m.owner)}</b>
          </div>
        ))}
      </section>
    );
  return (
    <>
      <Stats
        items={[
          [all.length, "Active cases", () => choose("")],
          [all.length - remaining.length, "Assigned"],
          [remaining.length, "Unassigned", () => choose("none")],
          [
            remaining.filter((m) => m.flag).length,
            "Flags without cover",
            () => go("Escalations"),
          ],
        ]}
      />
      <section>
        <div className="row">
          <h2>Shift coverage</h2>
          <label>
            Minutes per review{" "}
            <input
              type="number"
              min={1}
              max={480}
              value={minutes}
              onChange={(e) => save({ ...state, minutes: +e.target.value })}
            />
          </label>
        </div>
        <div className="three">
          {rows.map((r) => (
            <div
              className={"bucket " + (drag ? "drop" : "")}
              key={r.n}
              onDragOver={(e) => e.preventDefault()}
              onDrop={() => {
                if (drag) move(drag, r.n);
              }}
            >
              <button className="text" onClick={() => choose(r.n)}>
                {r.name}
              </button>
              <div className="row">
                <label>
                  Available min{" "}
                  <input
                    aria-label={r.name + " available minutes"}
                    type="number"
                    min="0"
                    value={capacity[r.n]}
                    onChange={(e) =>
                      save({
                        ...state,
                        capacity: { ...capacity, [r.n]: +e.target.value },
                      })
                    }
                  />
                </label>
                <Tag warn={r.assigned > r.slots}>
                  {r.assigned} / {r.slots}
                </Tag>
              </div>
              <progress value={r.assigned} max={r.slots || 1} />
            </div>
          ))}
        </div>
        <div className="row">
          <button
            onClick={fill}
            disabled={
              !remaining.length || !rows.some((r) => r.assigned < r.slots)
            }
          >
            Preview available slots
          </button>
          {draft && (
            <>
              <small>
                Unsaved · {all.filter((m) => !m.owner).length} →{" "}
                {remaining.length} unassigned
              </small>
              <button onClick={() => save(null)}>Reset</button>
              <button
                className="primary"
                disabled={
                  rows.some((r) => r.assigned > r.slots) ||
                  !minutes ||
                  d.version !== draft.version
                }
                onClick={async () => {
                  if (await act({ ...state, type: "assign" })) save(null);
                }}
              >
                Confirm assignments
              </button>
            </>
          )}
        </div>
        {draft && d.version !== draft.version && (
          <p role="alert">
            Another user updated this workspace. Reset your preview.
          </p>
        )}
      </section>
      <section>
        <div className="row">
          <h2>Cases · {shown.length}</h2>
          <select
            value={filter}
            aria-label="Filter assignment"
            onChange={(e) => choose(e.target.value)}
          >
            <option value="">All cases</option>
            <option value="none">Unassigned</option>
            {rows.map((r) => (
              <option key={r.n} value={r.n}>
                {r.name}
              </option>
            ))}
          </select>
        </div>
        <small>
          Drag a case to a nurse or choose an assignment below. Flagged cases
          appear first.
        </small>
        {!shown.length && <Empty />}
        {shown.map((m) => (
          <div
            className="item"
            draggable
            onDragStart={() => setDrag(m.id)}
            onDragEnd={() => setDrag("")}
            key={m.id}
          >
            <span>
              <b>{m.name}</b>
              <small>
                {m.id} · {m.status}
              </small>
            </span>
            {m.flag && <Tag warn>Flagged</Tag>}
            <span>{pct(m.risk)}</span>
            <select
              aria-label={m.name + " assignment"}
              value={owners[m.id]}
              onChange={(e) => move(m.id, e.target.value)}
            >
              <option value="">Unassigned</option>
              {rows.map((r) => (
                <option key={r.n} value={r.n}>
                  {r.name}
                </option>
              ))}
            </select>
          </div>
        ))}
      </section>
    </>
  );
}
