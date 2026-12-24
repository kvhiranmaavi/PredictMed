import React, { useState } from "react";
import Papa from "papaparse";
import { PieChart, Pie, Tooltip, Cell, ResponsiveContainer } from "recharts";
import { Upload, Plus, ArrowRight, Database } from "lucide-react";
import {
  Props,
  Member,
  Stats,
  category,
  owner,
  pct,
  stamp,
  Empty,
  Tag,
  Export,
  open,
} from "./common";
const colors = ["#165dea", "#139889", "#ed9b2c"];
export function Admin(p: Props) {
  const { page, d, act, ms, go } = p;
  const [filter, set] = useState(""),
    [repair, fix] = useState<any>(),
    [cost, price] = useState(25),
    [hours, save] = useState(5);
  let groups = ["Scored", "Screening gap", "Awaiting pipeline"].map(
    (name, i) => ({
      name,
      value: ms.filter((m) => category(m) === name).length,
      color: colors[i],
    }),
  );
  const free = ms.filter((m) => open(m) && !m.owner);
  const visible = ms.filter((m) =>
    filter === "Unassigned"
      ? free.includes(m)
      : !filter || category(m) === filter,
  );
  const chart = (
    <section>
      <div className="row">
        <h2>Member coverage</h2>
        <button className="text" onClick={() => set("")}>
          Show all
        </button>
      </div>
      <div className="chart">
        <div className="ring">
          <ResponsiveContainer width="100%" height={190}>
            <PieChart>
              <Pie
                isAnimationActive={false}
                data={groups}
                dataKey="value"
                innerRadius={62}
                outerRadius={84}
                paddingAngle={2}
                onClick={(r) => set(r.name)}
              >
                {groups.map((r) => (
                  <Cell cursor="pointer" key={r.name} fill={r.color} />
                ))}
              </Pie>
              <Tooltip />
            </PieChart>
          </ResponsiveContainer>
          <b>
            {ms.length}
            <small>members</small>
          </b>
        </div>
        <div>
          {groups.map((g) => (
            <button
              key={g.name}
              className={"legend " + (filter === g.name ? "selected" : "")}
              onClick={() => set(g.name)}
            >
              <i style={{ background: g.color }} />
              {g.name}
              <b>{g.value}</b>
            </button>
          ))}
        </div>
      </div>
    </section>
  );
  if (page === "Data imports")
    return (
      <>
        <Import {...p} />
        <section>
          <h2>Import history</h2>
          {!d.imports.length && <Empty>No uploads yet</Empty>}
          {d.imports.map((x: any) => (
            <div key={x.at} className="item">
              <b>{x.file}</b>
              {x.count - x.held} accepted · {x.held} held
              <small>{stamp(x.at)}</small>
            </div>
          ))}
        </section>
      </>
    );
  if (page === "Corrections")
    return (
      <>
        {repair && (
          <Import
            {...p}
            key={repair.key}
            repair={repair}
            done={() => fix(null)}
          />
        )}
        <section>
          <div className="row">
            <h2>Rows on hold</h2>
            <Export
              rows={d.issues.map((r: any) => ({ ...r.row, reason: r.error }))}
            />
          </div>
          {!d.issues.length && <Empty>No unresolved import issues</Empty>}
          {d.issues.map((r: any) => (
            <div className="item" key={r.key}>
              <b>{r.row.id || "Missing ID"}</b>
              {r.error}
              <button onClick={() => fix(r)}>Review row</button>
            </div>
          ))}
        </section>
      </>
    );
  if (page === "Organization")
    return (
      <>
        <section>
          <h2>Staff and access</h2>
          {d.people.map((p: any) => (
            <div className="item" key={p.name}>
              {p.name}
              <Tag>{p.role}</Tag>
            </div>
          ))}
          <p>Account provisioning is managed by the identity service.</p>
        </section>
        <section>
          <h2>Data sources</h2>
          <div className="item">
            Local file imports
            <button onClick={() => go("Data imports")}>Open</button>
          </div>
          {d.connections?.map((c: any) => (
            <div className="item" key={c.name}>
              {c.name} · {c.status}
              <small>{c.lastSync}</small>
            </div>
          )) || <p>Hospital, claim and pharmacy feeds are not connected.</p>}
        </section>
      </>
    );
  if (page === "AI transparency")
    return (
      <section>
        <h2>12-month progression · reference study</h2>
        <p>
          Internal nested cross-validation on 747 eligible CKD-ROUTE records, 78
          events. Figures supplied by the project team. Lower Brier scores
          indicate smaller probability errors.
        </p>
        <div className="scroll">
          <table>
            <thead>
              <tr>
                {[
                  "Model",
                  "Brier",
                  "ROC-AUC",
                  "Sensitivity",
                  "Calibration slope",
                ].map((h) => (
                  <th key={h}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {[
                [
                  "Random Survival Forest",
                  "0.04748",
                  "0.9557",
                  "83.21%",
                  "1.0260",
                ],
                ["Elastic Net Cox", "0.04381", "0.9640", "88.42%", "1.3111"],
                ["Gradient boosting", "0.05190", "0.9374", "70.23%", "1.7116"],
                ["Kaplan–Meier", "0.09737", "—", "—", "—"],
              ].map((row) => (
                <tr key={row[0]}>
                  {row.map((c) => (
                    <td key={c + row.indexOf(c)}>{c}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <details open>
          <summary>Interpretation</summary>
          <p>
            Cox had the lowest estimated error. The paired RSF–Cox Brier
            interval included zero. The RSF calibration slope was closest to
            one. The 20% threshold was illustrative. External validation remains
            outstanding.
          </p>
        </details>
        <details>
          <summary>Exploratory feature importance</summary>
          {[
            ["eGFR percentage change", 8.03],
            ["Month 12 eGFR", 3.32],
            ["Baseline UPCR", 1.67],
            ["Minimum eGFR", 1.3],
            ["Maximum eGFR decline", 1.23],
          ].map(([k, v]) => (
            <div key={k} className="item">
              {k}
              <progress value={Number(v)} max="9" />
              {v} pp
            </div>
          ))}
          <p>
            Mean absolute SHAP contributions in 50 sampled cases. Correlated
            features can share credit.
          </p>
        </details>
        <details>
          <summary>Subgroup findings</summary>
          <p>
            Specificity was 86.92% for female and 92.57% for male patients.
            Brier scores were 0.0772 with diabetes and 0.0319 without diabetes.
            Only three progression events occurred without hypertension. These
            descriptive results cannot establish fairness.
          </p>
        </details>
      </section>
    );
  return (
    <>
      {page === "Overview" && (
        <>
          <div className="row">
            <p>Review imported members and identify gaps in coverage.</p>
            <button className="primary" onClick={() => go("Data imports")}>
              <Upload />
              Import records
            </button>
          </div>
          <Stats
            items={[
              [ms.length, "Total members", () => set("")],
              [groups[0].value, "Risk scored", () => set("Scored")],
              [free.length, "Unassigned", () => set("Unassigned")],
              [d.issues.length, "Rows on hold", () => go("Corrections")],
            ]}
          />
        </>
      )}
      {page !== "Member coverage" && (
        <div className="two">
          {chart}
          <section>
            <h2>Care operations</h2>
            {["Open", "Clinical review", "Returned", "Follow-up", "Closed"].map(
              (s) => (
                <button
                  key={s}
                  className="legend"
                  onClick={() => go("Member coverage", s)}
                >
                  {s}
                  <b>{ms.filter((m) => m.status === s).length}</b>
                  <ArrowRight />
                </button>
              ),
            )}
          </section>
        </div>
      )}
      {page === "Analytics" && (
        <section>
          <h2>Workload cost scenario</h2>
          <p>
            Estimate review labour for the current selection. These are editable
            assumptions.
          </p>
          <div className="row">
            <label>
              Hourly cost ($){" "}
              <input
                type="number"
                min={0}
                value={cost}
                onChange={(e) => price(Math.max(0, +e.target.value))}
              />
            </label>
            <label>
              Minutes saved per case{" "}
              <input
                type="number"
                max={d.minutes}
                min={0}
                value={hours}
                onChange={(e) =>
                  save(Math.max(0, Math.min(d.minutes, +e.target.value)))
                }
              />
            </label>
            <b>
              Potential reduction $
              {((visible.length * cost * hours) / 60).toFixed(2)}
            </b>
          </div>
        </section>
      )}
      <section>
        <div className="row">
          <h2>
            {filter || "All members"} · {visible.length}
          </h2>
          <select
            aria-label="Filter members"
            value={filter}
            onChange={(e) => set(e.target.value)}
          >
            <option value="">All members</option>
            {[...groups.map((g) => g.name), "Unassigned"].map((g) => (
              <option key={g}>{g}</option>
            ))}
          </select>
          <Export
            rows={visible.map((m) => ({
              id: m.id,
              status: m.status,
              category: category(m),
              owner: owner(d, m.owner),
            }))}
          />
        </div>
        <div className="scroll">
          <table>
            <thead>
              <tr>
                {[
                  "Member ID",
                  "Coverage",
                  "Status",
                  "Assigned nurse",
                  "Source",
                ].map((k) => (
                  <th key={k}>{k}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {visible.map((m) => (
                <tr key={m.id}>
                  <td>{m.id}</td>
                  <td>
                    <Tag warn={m.risk == null}>{category(m)}</Tag>
                  </td>
                  <td>{m.status}</td>
                  <td>{owner(d, m.owner)}</td>
                  <td>{m.origin}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {!visible.length && <Empty />}
      </section>
    </>
  );
}
const fields = ["id", "name", "date", "egfr", "unit", "equation", "source"];
function Import({
  act,
  go,
  repair,
  done,
}: Props & { repair?: any; done?: () => void }) {
  const [rows, put] = useState<string[][]>([]),
    [file, title] = useState("Manual entry"),
    [map, link] = useState<number[]>([]),
    [error, warn] = useState(""),
    [manual, show] = useState(!!repair),
    [form, change] = useState<any>(
      repair?.row || { unit: "mL/min/1.73m2", equation: "JSN2009" },
    );
  async function parse(f?: File) {
    if (!f) return;
    warn("");
    put([]);
    show(false);
    try {
      if (f.size > 2e6) throw Error("Use a file smaller than 2 MB.");
      const excel = f.name.toLowerCase().endsWith(".xlsx");
      const parsed = excel
        ? null
        : Papa.parse<string[]>(await f.text(), { skipEmptyLines: "greedy" });
      if (parsed?.errors.length) throw Error(parsed.errors[0].message);
      const data = parsed
        ? parsed.data
        : (await (await import("read-excel-file")).default(f)).map((r) =>
            r.map((x) =>
              x instanceof Date
                ? x.toISOString().slice(0, 10)
                : String(x ?? ""),
            ),
          );
      if (data.length < 2 || data.length > 5001)
        throw Error("Include a header and 1 to 5,000 rows.");
      title(f.name);
      put(data);
      link(
        fields.map((k) =>
          data[0].findIndex((x) =>
            [k, k === "id" ? "member_key" : k].includes(x.trim().toLowerCase()),
          ),
        ),
      );
    } catch (e: any) {
      warn(e.message);
    }
  }
  const payload = manual
    ? [form]
    : rows
        .slice(1)
        .map((r) =>
          Object.fromEntries(fields.map((k, i) => [k, r[map[i]] ?? ""])),
        );
  return (
    <section>
      <h2>
        {repair ? "Correct held result" : "Import kidney laboratory records"}
      </h2>
      <p>
        Use fictional data only in the local workspace. Each row adds one dated
        measurement. New data requires pipeline reassessment.
      </p>
      {!repair && (
        <>
          <label
            className="drop"
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              parse(e.dataTransfer.files[0]);
            }}
          >
            <Upload />
            <b>Drop CSV or XLSX here or browse</b>
            <small>First worksheet · up to 5,000 rows</small>
            <input
              type="file"
              accept=".csv,.xlsx"
              onChange={(e) => parse(e.target.files?.[0])}
            />
          </label>
          <div className="row">
            <a download href="/labs.csv">
              Download CSV template
            </a>
            <button onClick={() => show(!manual)}>
              <Plus />
              {manual ? "Back to file" : "Add single result"}
            </button>
          </div>
        </>
      )}
      {error && <p role="alert">{error}</p>}
      {manual ? (
        <div className="three">
          {fields.map((k) => (
            <label key={k}>
              {k === "id" ? "Member ID" : k}
              <input
                type={k === "date" ? "date" : "text"}
                value={form[k] || ""}
                onChange={(e) => change({ ...form, [k]: e.target.value })}
              />
            </label>
          ))}
        </div>
      ) : (
        rows.length > 0 && (
          <>
            <h3>Confirm column mapping · {file}</h3>
            <div className="three">
              {fields.map((k, i) => (
                <label key={k}>
                  {k}
                  <select
                    value={map[i]}
                    onChange={(e) =>
                      link(map.map((v, j) => (i === j ? +e.target.value : v)))
                    }
                  >
                    <option value={-1}>Choose field</option>
                    {rows[0].map((x, j) => (
                      <option key={j} value={j}>
                        {x}
                      </option>
                    ))}
                  </select>
                </label>
              ))}
            </div>
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    {fields.map((k) => (
                      <th key={k}>{k}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {payload.slice(0, 5).map((r, i) => (
                    <tr key={i}>
                      {fields.map((k) => (
                        <td key={k}>{r[k]}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )
      )}
      {payload.length > 0 && (
        <div className="row">
          <small>Invalid rows will be held for correction.</small>
          <button
            className="primary"
            disabled={
              !manual &&
              (map.includes(-1) || new Set(map).size !== fields.length)
            }
            onClick={async () => {
              if (
                await act({
                  type: "import",
                  file: manual ? "Manual entry" : file,
                  rows: payload,
                  repair: repair?.key,
                })
              ) {
                done?.();
                go("Corrections");
              }
            }}
          >
            Validate &amp; import {payload.length}
          </button>
        </div>
      )}
    </section>
  );
}
