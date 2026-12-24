import React from "react";
import Papa from "papaparse";
import { Download, FolderOpen } from "lucide-react";
export type Member = {
  id: string;
  name: string;
  owner: string;
  risk: number | null;
  status: string;
  asOf?: string;
  origin: string;
  visits: any[];
  history: any[];
  flag?: boolean;
  gap?: boolean;
  due?: string;
  drivers?: Record<string, number>;
  slope?: number;
  suggestion?: string;
};
export type Props = {
  d: any;
  ms: Member[];
  act: (x: any) => Promise<boolean>;
  go: (x: string, q?: string) => void;
  page: string;
};
export const today = () => new Date().toISOString().slice(0, 10);
export const pct = (v: number | null) =>
  v == null ? "Unscored" : (100 * v).toFixed(2) + "%";
export const stamp = (v: string) =>
  new Date(v).toLocaleString([], {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
export const owner = (d: any, n: string) =>
  n ? d.people.find((p: any) => p.nurse === n)?.name || n : "Unassigned";
export const open = (m: Member) => m.status !== "Closed";
export const category = (m: Member) =>
  m.gap ? "Screening gap" : m.risk == null ? "Awaiting pipeline" : "Scored";
export const rank = (a: Member, b: Member) =>
  Number(!!b.flag) - Number(!!a.flag) ||
  (b.risk ?? -1) - (a.risk ?? -1) ||
  a.id.localeCompare(b.id);
export function Brand() {
  return (
    <div className="brand">
      <svg width="32" height="34" viewBox="0 0 32 34">
        <path
          fill="currentColor"
          d="M1 2h19a10 10 0 0 1 0 20h-6l-7 9V15h13a3 3 0 0 0 0-6H8Z"
        />
        <path fill="#5bcde4" d="M16 25h9l-9 8Z" />
      </svg>
      PredictMed
    </div>
  );
}
export function Export({
  rows,
  label = "Export CSV",
}: {
  rows: any[];
  label?: string;
}) {
  return (
    <button
      disabled={!rows.length}
      onClick={() => {
        let a = document.createElement("a");
        a.href = URL.createObjectURL(
          new Blob([Papa.unparse(rows, { escapeFormulae: true })], {
            type: "text/csv",
          }),
        );
        a.download = "predictmed-" + today() + ".csv";
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 1000);
      }}
    >
      <Download />
      {label}
    </button>
  );
}
export function Empty({
  children = "No records in this view.",
}: {
  children?: React.ReactNode;
}) {
  return (
    <div className="empty">
      <FolderOpen />
      {children}
    </div>
  );
}
export function Stats({ items }: { items: any[][] }) {
  return (
    <div className="stats">
      {items.map(([n, label, fn]) => (
        <button key={label} disabled={!fn} onClick={fn}>
          <strong>{n}</strong>
          {label}
        </button>
      ))}
    </div>
  );
}
export function Log({ rows }: { rows: any[] }) {
  return (
    <section>
      <div className="row">
        <h2>Activity history</h2>
        <Export rows={rows} />
      </div>
      {!rows.length && <Empty />}
      {rows.map((r, i) => (
        <div className="item" key={i}>
          <div>
            <b>
              {r.action} {r.id}
            </b>
            <small>{r.actor}</small>
            {r.text && <p>{r.text}</p>}
          </div>
          <small>{stamp(r.at)}</small>
        </div>
      ))}
    </section>
  );
}
export function Tag({
  children,
  warn = false,
}: {
  children: any;
  warn?: boolean;
}) {
  return <span className={warn ? "tag warn" : "tag"}>{children}</span>;
}
