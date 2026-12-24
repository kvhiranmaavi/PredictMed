import React, { useState, useEffect } from "react";
import { createRoot } from "react-dom/client";
import {
  LayoutDashboard,
  Users,
  ChartColumn,
  Inbox,
  ClipboardList,
  Upload,
  LogOut,
  Search,
  RefreshCw,
  Menu,
  ShieldCheck,
  CalendarDays,
  History,
  FlaskConical,
  ArrowRight,
  Eye,
  EyeOff,
  TriangleAlert,
  Settings2,
  UserRoundCheck,
  Activity,
  BriefcaseMedical,
} from "lucide-react";
import "@fontsource-variable/inter";
import { Brand, Member, Log, rank } from "./common";
import { Admin } from "./Admin";
import { Clinical } from "./Clinical";
import { Supervisor } from "./Supervisor";
import { BackendApp } from "./BackendWorkspace";
import "./style.css";
declare const __PREDICTMED_BACKEND__: boolean;
const groups: any = {
  admin: [
    ["Overview", LayoutDashboard],
    ["Data imports", Upload],
    ["Corrections", TriangleAlert],
    ["Member coverage", Users],
    ["Analytics", ChartColumn],
    ["AI transparency", FlaskConical],
    ["Organization", Settings2],
  ],
  doctor: [
    ["Review inbox", Inbox],
    ["Members", Users],
    ["Sent reviews", UserRoundCheck],
  ],
  nurse: [
    ["My work", LayoutDashboard],
    ["Members", Users],
    ["Screening gaps", FlaskConical],
    ["Follow-ups", CalendarDays],
    ["Handoffs", BriefcaseMedical],
  ],
  supervisor: [
    ["Team overview", LayoutDashboard],
    ["Assignments", ClipboardList],
    ["Escalations", TriangleAlert],
    ["Handoffs", Users],
    ["Reports", ChartColumn],
  ],
};
async function api(route: string, data?: any) {
  const r = await fetch(
    "/api/" + route,
    data
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(data),
        }
      : { cache: "no-store" },
  );
  if (!r.headers.get("content-type")?.includes("application/json"))
    throw Error("Workspace API unavailable. Check the connection.");
  const body = await r.json();
  if (!r.ok)
    throw Object.assign(Error(body.error || body.detail || "Request failed"), {
      status: r.status,
    });
  return body;
}
function LocalApp() {
  const request = React.useRef(0);
  const [d, set] = useState<any>(),
    [menu, show] = useState(false),
    [page, nav] = useState(""),
    [q, search] = useState(""),
    [message, msg] = useState(""),
    [busy, wait] = useState(false),
    [visible, toggle] = useState(false);
  const group = d?.user?.nurse ? "nurse" : d?.user?.id;
  const pages = [...(groups[group] || []), ["Activity", History]];
  const current = page || pages[0][0];
  function go(p: string, s = "") {
    nav(p);
    search(s);
    show(false);
    window.scrollTo(0, 0);
  }
  async function load(route = "workspace", data?: any, quiet = false) {
    const seq = ++request.current;
    if (!quiet) {
      wait(true);
      msg("");
    }
    try {
      const next = await api(route, data);
      if (seq !== request.current) return false;
      if (route === "logout") {
        set(null);
        go("");
        return true;
      }
      if (quiet && next.user.email !== d.user.email) {
        location.reload();
        return false;
      }
      set(next);
      if (route === "action") msg("Changes saved");
      return true;
    } catch (e: any) {
      if (seq !== request.current) return false;
      if (e.status === 401 || !d) {
        set(null);
        go("");
      }
      if (!(e.status === 401 && route === "workspace")) msg(e.message);
      return false;
    } finally {
      if (!quiet && seq === request.current) wait(false);
    }
  }
  useEffect(() => {
    load();
  }, []);
  useEffect(() => {
    if (!d || busy) return;
    let t = setInterval(() => {
      if (!document.hidden) load("workspace", undefined, true);
    }, 15000);
    return () => clearInterval(t);
  }, [d, busy]);
  useEffect(() => {
    if (message === "Changes saved") {
      const t = setTimeout(() => msg(""), 3000);
      return () => clearTimeout(t);
    }
  }, [message]);
  if (d === undefined) return <p>Opening workspace…</p>;
  if (!d)
    return (
      <div className="login">
        <aside>
          <Brand />
          <div>Kidney care management</div>
          <footer>PredictMed &nbsp; / &nbsp; Clinical operations</footer>
        </aside>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            load("login", Object.fromEntries(new FormData(e.currentTarget)));
          }}
        >
          <div className="mobile">
            <Brand />
          </div>
          <div className="signicon">
            <ShieldCheck />
          </div>
          <h1>Sign in to PredictMed</h1>
          <p>Use your organization account to continue.</p>
          <label>
            Work email
            <input
              name="email"
              type="email"
              autoComplete="username"
              placeholder="name@organization.com"
              required
            />
          </label>
          <label>
            Password
            <div className="password">
              <input
                name="password"
                autoComplete="current-password"
                type={visible ? "text" : "password"}
                required
              />
              <button
                type="button"
                aria-label="Show or hide password"
                onClick={() => toggle(!visible)}
              >
                {visible ? <EyeOff /> : <Eye />}
              </button>
            </div>
          </label>
          {message && <p role="alert">{message}</p>}
          <button disabled={busy} className="primary">
            {busy ? "Signing in…" : "Sign in"}
            <ArrowRight />
          </button>
          <div className="foot">
            Need access? Contact your organization administrator.
          </div>
        </form>
      </div>
    );
  let ms: Member[] = d.members
    .filter((m: Member) =>
      [m.id, m.name, m.status]
        .join(" ")
        .toLowerCase()
        .includes(q.trim().toLowerCase()),
    )
    .sort(rank);
  const props = {
    d,
    ms,
    page: current,
    go,
    act: (a: any) => load("action", { version: d.version, ...a }),
  };
  let Role =
    group === "admin" ? Admin : group === "supervisor" ? Supervisor : Clinical;
  return (
    <div className="shell">
      {menu && (
        <button
          aria-label="Close navigation"
          className="shade"
          onClick={() => show(false)}
        />
      )}
      <aside className={menu ? "side active" : "side"}>
        <Brand />
        <small>{d.organization || "PredictMed Research"}</small>
        <nav>
          {pages.map(([name, Icon]) => (
            <button
              key={name}
              className={current === name ? "sel" : ""}
              onClick={() => go(name)}
            >
              <Icon />
              {name}
            </button>
          ))}
        </nav>
        <footer>
          <b>{d.user.name}</b>
          <small>{d.user.role}</small>
          <button onClick={() => load("logout", {})}>
            <LogOut />
            Sign out
          </button>
        </footer>
      </aside>
      <main>
        <header>
          <button
            className="mobile"
            aria-label="Open navigation"
            onClick={() => show(true)}
          >
            <Menu />
          </button>
          <b>{d.user.role}</b>
          <span className="mode">{d.mode}</span>
          {![
            "Activity",
            "AI transparency",
            "Data imports",
            "Corrections",
            "Organization",
          ].includes(current) && (
            <label className="search">
              <Search />
              <input
                type="search"
                value={q}
                onChange={(e) => search(e.target.value)}
                placeholder="Find member by name or ID"
              />
            </label>
          )}
          <button
            title="Refresh workspace"
            aria-label="Refresh workspace"
            onClick={() => load()}
          >
            <RefreshCw />
          </button>
        </header>
        {message && (
          <button className="notice" role="status" onClick={() => msg("")}>
            {message} ×
          </button>
        )}
        <article>
          <div className="row">
            <h1>{current}</h1>
            <span className="muted">
              {new Date().toLocaleDateString("en-GB", {
                weekday: "long",
                day: "numeric",
                month: "short",
                year: "numeric",
              })}
            </span>
          </div>
          <fieldset disabled={busy}>
            {current === "Activity" ? (
              <Log rows={d.audit} />
            ) : (
              <Role key={current} {...props} />
            )}
          </fieldset>
        </article>
      </main>
    </div>
  );
}

function App() {
  return __PREDICTMED_BACKEND__ ? <BackendApp /> : <LocalApp />;
}

createRoot(document.getElementById("root")!).render(<App />);
