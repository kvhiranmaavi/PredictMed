import { defineConfig } from "vite";
import { people, view, seed, apply } from "./server/core.mjs";
import { randomBytes } from "node:crypto";
import { readFileSync, writeFileSync, existsSync, renameSync } from "node:fs";
import { join } from "node:path";
import { homedir } from "node:os";
import { fileURLToPath } from "node:url";
import { resolve } from "node:path";
export default defineConfig(({ mode }) => {
const remote = process.env.PREDICTMED_API?.trim() || (mode === "local-demo" ? "" : "http://127.0.0.1:8001");
const frontendRoot = fileURLToPath(new URL(".", import.meta.url));
const assistantRoot = resolve(frontendRoot, "../../backend/app/predictmed-ai-assistant");
function install(server) {
  if (remote) return;
  const file = join(homedir(), ".predictmed-local-v1.json");
  const id = () => randomBytes(24).toString("hex");
  const pass = randomBytes(9).toString("base64url");
  console.log(
    "\nLOCAL ONLY — fictional inputs only. Password for this session: " +
      pass +
      "\n" +
      people.map((p) => p.email + "  " + p.role).join("\n") +
      "\n",
  );
  const sessions = new Map();
  let data = existsSync(file) ? JSON.parse(readFileSync(file, "utf8")) : seed();
  server.middlewares.use("/api", async (req, res) => {
    res.setHeader("Content-Type", "application/json");
    res.setHeader("Cache-Control", "no-store");
    const send = (code, x) => {
      res.statusCode = code;
      res.end(JSON.stringify(x));
    };
    try {
      if (
        !/^(localhost|127\.0\.0\.1)(:\d+)?$/.test(req.headers.host) ||
        (req.headers.origin &&
          req.headers.origin !== "http://" + req.headers.host)
      )
        return send(403, { error: "Loopback only" });
      let token = (req.headers.cookie || "").match(
        /(?:^|; )pm=([\da-f]+)/,
      )?.[1];
      let user = sessions.get(token);
      if (req.method === "POST") {
        if (req.headers["content-type"] !== "application/json")
          return send(400, { error: "JSON required" });
        let raw = "";
        req.setEncoding("utf8");
        for await (const part of req) {
          raw += part;
          if (raw.length > 3000000) throw Error("File too large");
        }
        let a = JSON.parse(raw);
        if (req.url === "/login") {
          user = people.find((p) => p.email === a.email && a.password === pass);
          if (!user)
            return send(401, {
              error: "Check your email and session password.",
            });
          sessions.delete(token);
          token = id();
          sessions.set(token, user);
          res.setHeader(
            "Set-Cookie",
            "pm=" + token + "; HttpOnly; Path=/; SameSite=Strict",
          );
        } else if (req.url === "/logout") {
          sessions.delete(token);
          return send(200, {});
        } else if (user && req.url === "/action") {
          const next = apply(structuredClone(data), user, a);
          writeFileSync(file + ".tmp", JSON.stringify(next), { mode: 0o600 });
          renameSync(file + ".tmp", file);
          data = next;
        } else return send(401, { error: "Sign in again" });
      } else if (req.url !== "/workspace")
        return send(404, { error: "Unknown route" });
      send(
        user ? 200 : 401,
        user ? view(data, user) : { error: "Please sign in" },
      );
    } catch (e) {
      send(400, { error: e.message });
    }
  });
}
const settings = {
  host: "127.0.0.1",
  proxy: remote ? { "/api": { target: remote, changeOrigin: true } } : undefined,
  fs: { allow: [frontendRoot, assistantRoot] },
};
return {
  define: { __PREDICTMED_BACKEND__: JSON.stringify(Boolean(remote)) },
  resolve: {
    alias: {
      react: resolve(frontendRoot, "node_modules/react"),
      "react-dom": resolve(frontendRoot, "node_modules/react-dom"),
    },
    dedupe: ["react", "react-dom"],
  },
  server: settings,
  preview: settings,
  plugins: [
    {
      name: "local-workspace",
      configureServer: install,
      configurePreviewServer: install,
    },
  ],
};
});
