import React, { useState } from "react";
import {
  AreaChart,
  Area,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  Props,
  Member,
  Tag,
  Stats,
  pct,
  open,
  today,
  Log,
  Empty,
} from "./common";
export function Clinical(p: Props) {
  const { ms, d, page, go } = p,
    doc = !d.user.nurse;
  const [flags, only] = useState(false),
    [id, select] = useState(""),
    [sort, order] = useState("Priority");
  const all = ms.filter(open);
  const list = ms
    .filter((m) => !flags || m.flag)
    .filter(
      (m) =>
        page === "Members" ||
        (page === "Review inbox"
          ? m.status === "Clinical review"
          : page === "Sent reviews"
            ? m.history.some((h) => h.actor === d.user.name)
            : page === "Handoffs"
              ? ["Clinical review", "Returned"].includes(m.status)
              : page === "Follow-ups"
                ? m.status === "Follow-up"
                : page === "Screening gaps"
                  ? m.gap && open(m)
                  : open(m)),
    );
  if (sort === "Name") list.sort((a, b) => a.name.localeCompare(b.name));
  if (sort === "Due date")
    list.sort((a, b) => (a.due || "z").localeCompare(b.due || "z"));
  const m = list.find((m) => m.id === id) || list[0];
  return (
    <>
      {!doc && page === "My work" && (
        <Stats
          items={[
            [all.length, "Active cases", () => go("Members")],
            [
              all.filter((m) => m.flag).length,
              flags ? "Show all cases" : "Review flags",
              () => only(!flags),
            ],
            [
              all.filter((m) => m.status === "Follow-up").length,
              "Follow-ups",
              () => go("Follow-ups"),
            ],
            [
              all.filter((m) => m.status === "Clinical review").length,
              "Awaiting clinician",
              () => go("Handoffs"),
            ],
          ]}
        />
      )}
      <div className="split">
        <section className="queue">
          <div className="row">
            <h2>Cases · {list.length}</h2>
            <select
              aria-label="Sort"
              value={sort}
              onChange={(e) => order(e.target.value)}
            >
              <option>Priority</option>
              <option>Due date</option>
              <option>Name</option>
            </select>
          </div>
          {list.map((x) => (
            <button
              key={x.id}
              onClick={() => select(x.id)}
              className={m.id === x.id ? "case on" : "case"}
            >
              <span className="avatar">
                {x.name
                  .split(" ")
                  .map((s) => s[0])
                  .join("")
                  .slice(0, 2)}
              </span>
              <span>
                <b>{x.name}</b>
                <small>
                  {x.flag ? "Flagged · " : ""}
                  {x.gap ? "Screening gap" : x.status} {x.due}
                </small>
              </span>
              <strong>{pct(x.risk)}</strong>
            </button>
          ))}
          {!m && <Empty />}
        </section>
        {m && <Detail key={m.id + "-" + m.history.length} {...p} m={m} />}
      </div>
    </>
  );
}
function Detail({ m, d, act }: Props & { m: Member }) {
  const doc = !d.user.nurse,
    v = m.visits,
    latest = v.at(-1),
    previous = v.at(-2);
  const [index, pick] = useState(v.length - 1),
    [type, set] = useState(
      doc
        ? "Reply"
        : m.status === "Follow-up"
          ? "Complete"
          : m.flag
            ? "Refer"
            : m.suggestion
              ? "Approve"
              : "Note",
    ),
    [note, edit] = useState(""),
    [due, when] = useState(today());
  const point = v[index],
    target = ["Approve", "Modify", "Defer"].includes(type),
    locked = !open(m) || (m.status === "Clinical review") !== doc;
  const actions = doc
    ? ["Reply", "Request information", "Disagree"]
    : [
        "Note",
        "Refer",
        "Approve",
        "Modify",
        "Reject",
        "Defer",
        ...(m.status === "Follow-up" ? ["Complete"] : []),
      ];
  return (
    <div>
      <section>
        <div className="row">
          <div>
            <h2>{m.name}</h2>
            <small>
              {m.id} · {m.origin}
            </small>
          </div>
          <Tag warn={m.flag}>{m.status}</Tag>
        </div>
        {m.history[0] && (
          <div className="info">
            <b>
              {m.history[0].actor} · {m.history[0].action}
            </b>
            <p>{m.history[0].text}</p>
          </div>
        )}
        {previous && (
          <p>
            <b>Latest change</b> &nbsp; eGFR moved from{" "}
            {previous.egfr.toFixed(1)} to {latest.egfr.toFixed(1)}.{" "}
            {m.slope != null &&
              "Fitted slope " + m.slope.toFixed(2) + " per year."}
          </p>
        )}
        <div className="evidence">
          <div>
            <h3>Kidney function</h3>
            <small>eGFR · mL/min/1.73 m²</small>
            {latest ? (
              <>
                <ResponsiveContainer width="100%" height={170}>
                  <AreaChart
                    data={v}
                    margin={{ left: -22, right: 20, top: 18 }}
                    onClick={(a) => {
                      if (a?.activeTooltipIndex != null)
                        pick(+a.activeTooltipIndex);
                    }}
                  >
                    <CartesianGrid vertical={false} stroke="#e3ebf4" />
                    <XAxis
                      tickFormatter={(s) => s.slice(2, 7)}
                      dataKey="date"
                    />
                    <YAxis domain={["auto", "auto"]} />
                    <Tooltip
                      formatter={(n: number) => [n.toFixed(2), "eGFR"]}
                    />
                    <Area
                      isAnimationActive={false}
                      dataKey="egfr"
                      stroke="#185ad9"
                      fill="#e0ebff"
                      strokeWidth={3}
                      dot={{ r: 4, fill: "white" }}
                    />
                  </AreaChart>
                </ResponsiveContainer>
                <select
                  aria-label="Lab date"
                  value={index}
                  onChange={(e) => pick(+e.target.value)}
                >
                  {v.map((x, i) => (
                    <option key={x.date} value={i}>
                      {x.date}
                    </option>
                  ))}
                </select>
                <b>
                  {" "}
                  {point.egfr.toFixed(1)} {point.g} {point.a}
                </b>
                <small>
                  {point.source}{" "}
                  {point.uacr != null ? " · UACR " + point.uacr + " mg/g" : ""}
                </small>
              </>
            ) : (
              <Empty>No kidney results received</Empty>
            )}
          </div>
          <div>
            <h3>12-month progression risk</h3>
            <strong className="risk">{pct(m.risk)}</strong>
            <small>
              {m.asOf ? "As of " + m.asOf : "No eligible score available"}
            </small>
            <details>
              <summary>Why this score?</summary>
              {m.drivers ? (
                Object.entries(m.drivers).map(([k, val]) => (
                  <p key={k}>
                    {k} {val > 0 ? "+" : ""}
                    {val.toFixed(2)} pp
                  </p>
                ))
              ) : (
                <p>
                  No matching SHAP explanation supplied. Lab changes alone
                  cannot explain a score.
                </p>
              )}
            </details>
          </div>
        </div>
        {m.suggestion && <div className="info">{m.suggestion}</div>}
      </section>
      {!locked && (
        <section>
          <h2>{doc ? "Reply to care manager" : "Review decision"}</h2>
          <div className="choices">
            {actions.map((a) => (
              <button
                key={a}
                className={a === type ? "selected" : ""}
                onClick={() => set(a)}
              >
                {a}
              </button>
            ))}
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              act({ type, text: note, due, id: m.id });
            }}
          >
            <textarea
              required
              maxLength={1500}
              aria-label="Review note"
              placeholder={
                type === "Refer"
                  ? "What would you like the reviewer to assess?"
                  : "Document your action or reason…"
              }
              value={note}
              onChange={(e) => edit(e.target.value)}
            />
            <div className="row">
              {target ? (
                <label>
                  Follow-up due{" "}
                  <input
                    required
                    type="date"
                    min={today()}
                    value={due}
                    onChange={(e) => when(e.target.value)}
                  />
                </label>
              ) : (
                <small>Saved to case history</small>
              )}
              <button className="primary" disabled={!note.trim()}>
                {doc
                  ? "Send review"
                  : type === "Refer"
                    ? "Send to clinician"
                    : type === "Complete"
                      ? "Complete follow-up"
                      : "Save " + type.toLowerCase()}
              </button>
            </div>
          </form>
        </section>
      )}
      <Log rows={m.history} />
    </div>
  );
}
