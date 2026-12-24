import { readFileSync } from "node:fs";
export const people = [
  ["admin", "Leah Morgan", "Administrator", ""],
  ["nurse", "Ananya Rao", "Care manager", "N1"],
  ["doctor", "Lina Shah", "Clinical reviewer", ""],
  ["supervisor", "Jordan Lee", "Care supervisor", ""],
  ["ben", "Ben Cole", "Care manager", "N2"],
  ["sara", "Sara Ali", "Care manager", "N3"],
].map(([id, name, role, nurse]) => ({
  id,
  name,
  role,
  nurse,
  email: id + "@predictmed.test",
}));
export const date = () => new Date().toISOString().slice(0, 10);
const validDate = (d) =>
  typeof d === "string" &&
  /^\d{4}-\d\d-\d\d$/.test(d) &&
  Number.isFinite(Date.parse(d)) &&
  new Date(d).toISOString().slice(0, 10) === d;
export function seed() {
  let members = JSON.parse(
    readFileSync(new URL("./replay.json", import.meta.url), "utf8"),
  ).map((m, i) => ({
    ...m,
    owner: ["N1", "N1", "N1", "N1", "N1", "N2", "N2", "N3", "N3", "", "", ""][
      i
    ],
    flag: [0, 9].includes(i),
    status: i === 2 ? "Clinical review" : i === 1 ? "Follow-up" : "Open",
    due: i === 1 ? date() : "",
    history:
      i === 2
        ? [
            {
              actor: "Ananya Rao",
              text: "Please review the latest kidney function results.",
              at: new Date().toISOString(),
              action: "Refer",
            },
          ]
        : [],
    origin: "Saved RSF replay",
  }));
  members.push({
    id: "S100",
    name: "Alex Chen",
    owner: "N1",
    status: "Open",
    risk: null,
    visits: [],
    history: [],
    gap: true,
    origin: "Fictional screening example",
  });
  return {
    version: 1,
    members,
    minutes: 20,
    capacity: { N1: 140, N2: 100, N3: 60 },
    audit: [],
    imports: [],
    issues: [],
  };
}
const clinical = (u, m) =>
  u.nurse
    ? u.nurse === m.owner
    : u.id === "doctor" &&
      (m.status === "Clinical review" ||
        m.history.some((x) => x.actor === u.name));
export function view(s, u) {
  let full = u.id === "admin" || u.id === "supervisor";
  return {
    version: s.version,
    user: u,
    mode: "Local · Synthetic records",
    people: people.map(({ name, role, nurse }) => ({ name, role, nurse })),
    minutes: s.minutes,
    capacity: s.capacity,
    members: s.members
      .filter((m) => full || clinical(u, m))
      .map((m) =>
        full
          ? {
              id: m.id,
              name: m.name,
              status: m.status,
              owner: m.owner,
              flag: m.flag,
              gap: m.gap,
              risk: m.risk,
              origin: m.origin,
              due: m.due,
              visits: [],
              history: [],
            }
          : m,
      ),
    audit: s.audit.filter((x) => full || x.actor === u.name),
    imports: u.id === "admin" ? s.imports : [],
    issues: u.id === "admin" ? s.issues : [],
  };
}
const requireValue = (x, msg) => {
  if (!x) throw Error(msg);
};
export function issue(r, s) {
  if (!/^[a-zA-Z0-9_-]{1,50}$/.test(r.id || "")) return "Check member ID";
  if (!r.name?.trim()) return "Missing name";
  if (!validDate(r.date) || r.date > date()) return "Invalid or future date";
  if (!Number.isFinite(Number(r.egfr)) || Number(r.egfr) <= 0)
    return "Check eGFR";
  if (r.unit !== "mL/min/1.73m2") return "Check unit";
  if (r.equation !== "JSN2009") return "Check equation";
  let m = s.members.find((m) => m.id === r.id);
  if (m && m.name !== r.name) return "Member name conflict";
  if (m?.visits.some((v) => v.date === r.date)) return "Duplicate date";
  return "";
}
export function apply(s, u, a) {
  requireValue(
    a.version === s.version,
    "Workspace changed. Refresh and review again.",
  );
  const at = new Date().toISOString(),
    actor = u.name;
  const log = (action, id = "") => s.audit.unshift({ at, actor, action, id });
  const check = (x) =>
    requireValue(x, "Action unavailable for this account or case");
  if (a.type === "import") {
    check(
      u.id === "admin" &&
        Array.isArray(a.rows) &&
        a.rows.length > 0 &&
        a.rows.length <= 5000,
    );
    if (a.repair) {
      check(a.rows.length === 1 && s.issues.some((x) => x.key === a.repair));
      s.issues = s.issues.filter((x) => x.key !== a.repair);
    }
    let held = 0;
    for (let i = 0; i < a.rows.length; i++) {
      let row = Object.fromEntries(
        ["id", "name", "date", "egfr", "unit", "equation", "source"].map(
          (k) => [
            k,
            String(a.rows[i][k] ?? "")
              .trim()
              .slice(0, 120),
          ],
        ),
      );
      let error = issue(row, s);
      if (error) {
        if (a.repair) throw Error(error);
        s.issues.push({ key: s.version + "-" + i, row, error });
        held++;
        continue;
      }
      let m = s.members.find((m) => m.id === row.id);
      if (!m) {
        m = {
          id: row.id,
          name: row.name,
          owner: "",
          history: [],
          visits: [],
          status: "Open",
        };
        s.members.push(m);
      }
      m.visits.push({
        date: row.date,
        egfr: Number(row.egfr),
        source: row.source,
      });
      m.visits.sort((x, y) => x.date.localeCompare(y.date));
      if (m.risk != null)
        m.history.unshift({
          actor,
          at,
          action: "Prior assessment",
          text: m.asOf + " · " + (100 * m.risk).toFixed(2) + "%",
        });
      m.risk = null;
      delete m.asOf;
      delete m.drivers;
      delete m.slope;
      delete m.suggestion;
      m.origin = "Awaiting pipeline";
      if (m.status === "Closed") m.status = "Open";
      m.history.unshift({
        actor,
        at,
        action: "Lab received",
        text: row.date + " · " + row.source,
      });
    }
    s.imports.unshift({
      at,
      file: String(a.file || "Manual entry").slice(0, 100),
      count: a.rows.length,
      held,
    });
    log("Imported " + (a.rows.length - held) + " rows, held " + held);
  } else if (a.type === "assign") {
    check(u.id === "supervisor");
    for (let n in s.capacity) {
      let v = a.capacity[n];
      check(Number.isInteger(v) && v >= 0 && v <= 1440);
    }
    check(Number.isInteger(a.minutes) && a.minutes > 0 && a.minutes <= 480);
    const counts = {};
    for (let m of s.members) {
      if (m.status === "Closed") continue;
      let next = a.owners[m.id];
      check(next === "" || Object.hasOwn(s.capacity, next));
      if (next) counts[next] = (counts[next] || 0) + 1;
      if (next !== m.owner) {
        requireValue(next || !m.flag, "Flagged cases must retain cover");
        log(
          "Reassigned " +
            (m.owner || "unassigned") +
            " → " +
            (next || "unassigned"),
          m.id,
        );
        m.owner = next;
      }
    }
    for (let n in s.capacity)
      requireValue(
        (counts[n] || 0) * a.minutes <= a.capacity[n],
        "Assignment exceeds " + n + " capacity",
      );
    s.capacity = Object.fromEntries(
      Object.keys(s.capacity).map((n) => [n, a.capacity[n]]),
    );
    s.minutes = a.minutes;
    log("Confirmed workload");
  } else {
    let m = s.members.find((x) => x.id === a.id);
    check(m && clinical(u, m));
    let text = String(a.text ?? "")
      .trim()
      .slice(0, 1500);
    requireValue(text, "Enter a note");
    if (u.id === "doctor") {
      check(
        m.status === "Clinical review" &&
          ["Reply", "Request information", "Disagree"].includes(a.type),
      );
      m.status = "Returned";
    } else {
      check(u.nurse && m.status !== "Closed" && m.status !== "Clinical review");
      if (a.type === "Refer") m.status = "Clinical review";
      else if (["Approve", "Modify", "Defer"].includes(a.type)) {
        requireValue(
          validDate(a.due) && a.due >= date(),
          "Choose a current or future date",
        );
        m.status = "Follow-up";
        m.due = a.due;
      } else if (a.type === "Complete" || a.type === "Reject") {
        check(a.type !== "Complete" || m.status === "Follow-up");
        requireValue(
          !m.flag ||
            m.history.some((h) =>
              ["Reply", "Request information", "Disagree"].includes(h.action),
            ),
          "Refer the flagged case first",
        );
        m.status = "Closed";
        m.due = "";
      } else check(a.type === "Note");
    }
    m.history.unshift({ actor, at, text, action: a.type });
    log(a.type, m.id);
  }
  s.version++;
  return s;
}
