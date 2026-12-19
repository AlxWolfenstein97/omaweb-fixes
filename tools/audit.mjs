#!/usr/bin/env node
// Audit how well each Catppuccin style themes its site, in the current theme.
//
// Opens every site's public front page in a throwaway headless Chromium (no
// cookies, no accounts), adds OmaWeb's compiled CSS the way the extension
// does, then measures what's on screen:
//
//   onPalette  share of the visible area painted in one of the theme's roles
//   bright     share of the area that is a bright surface (on a dark theme)
//   text       share of visible text in a theme role
//   off        the most common colors that aren't the theme's
//
// One site at a time with a pause between them, one page load each, so no
// site sees more than a single visit. Sites that answer with a bot check or a
// login wall are marked and left alone.
//
//   node tools/audit.mjs                 # every style
//   node tools/audit.mjs youtube github  # some
//   OMAWEB_INDEX=... AUDIT_DELAY=4000 node tools/audit.mjs
//
// Writes reports/<date>/<style>.png and reports/<date>/report.json; the
// history of reports is how breakage shows up over time.

import { execFileSync, spawn } from "node:child_process";
import { mkdirSync, readdirSync, readFileSync, writeFileSync, existsSync, rmSync } from "node:fs";
import { homedir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const INDEX = process.env.OMAWEB_INDEX || join(homedir(), ".local/share/omaweb/index.json");
const DELAY = Number(process.env.AUDIT_DELAY || 4000);
// AUDIT_HEADED: the user's real Google Chrome in visible windows (real GPU,
// fonts, the policy-installed OmaWeb), each run a fresh first-visit profile.
const HEADED = !!process.env.AUDIT_HEADED;
const BROWSER = process.env.AUDIT_BROWSER || (HEADED ? "/usr/bin/google-chrome-stable" : "/usr/bin/chromium");
// AUDIT_SCROLL=N: N more shots, a screen further down each, after the top.
const SCROLL = Number(process.env.AUDIT_SCROLL || 0);
const PAGES = JSON.parse(readFileSync(join(ROOT, "audit/pages.json"), "utf8"));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const index = JSON.parse(readFileSync(INDEX, "utf8"));
// A build from a theme switch compiles its styles only as pages ask (the
// native host does it); these views read the files directly.
if (existsSync(join(index.cssRoot || "", ".lazy"))) {
  console.error("audit: this build compiles styles as pages ask; run `omaweb apply --no-fetch` first");
  process.exit(2);
}
const roles = index.theme.roles;
const want = process.argv.slice(2);
// The roles as the host hands them to a fix, with each role's icon filter
// (OmaWeb 1.6.1 and later; an older index has none).
const chains = index.theme.filters || {};
const ROLES_CSS = ":root{" + Object.entries({ ...roles, accent: roles.mauve }).map(([k, v]) => `--omaweb-${k}:${v}`)
  .concat(Object.entries(chains.mauve ? { ...chains, accent: chains.mauve } : chains).map(([k, v]) => `--omaweb-${k}-filter:${v}`))
  .join(";") + "}";
const FIXES = readdirSync(join(ROOT, "fixes")).filter((f) => f.endsWith(".css")).map((f) => {
  const css = readFileSync(join(ROOT, "fixes", f), "utf8");
  const match = [...css.matchAll(/^@match (\S+) (\S+)$/gm)].map((m) => ({ type: m[1], value: m[2] }));
  return { id: f.slice(0, -4), css, match };
});
const date = new Date().toISOString().slice(0, 10);
// AUDIT_OUT: another folder for the report and shots (tools/compare.py).
const outDir = process.env.AUDIT_OUT || join(ROOT, "reports", date);
mkdirSync(outDir, { recursive: true });

function pageFor(style) {
  const entry = PAGES[style.id];
  if (entry && entry.skip) return { skip: entry.skip };
  if (entry && entry.url) return { url: entry.url };
  // The shortest public domain is usually the site itself (github.com, not
  // gist.github.com); a prefix rule is the next best.
  const all = style.blocks.flatMap((b) => b.matches);
  // A regexp that starts with a plain address names the main site (GitHub's does).
  for (const m of all) {
    const lead = m.type === "regexp" && m.value.match(/^\^?https?(?:\??|\[s\]\?)?:\/\/((?:[a-z0-9-]|\\?\.)+)/i);
    if (lead && !/[*+?(\[]/.test(lead[1])) return { url: `https://${lead[1].replace(/\\./g, ".")}/` };
  }
  const domains = all.filter((m) => m.type === "domain" && !/example\.|localhost|\.local$|^\d/.test(m.value))
    .map((m) => m.value.replace(/^\*\./, "")).sort((a, b) => a.length - b.length);
  if (domains.length) return { url: `https://${domains[0]}/` };
  const prefix = all.find((m) => m.type === "prefix" && m.value.startsWith("https://"));
  if (prefix) return { url: prefix.value };
  return { skip: "no public address to visit (self-hosted or pattern-only)" };
}

// ------------------------------------------------------------------ chromium + CDP

// On disk, not in /tmp: /tmp is RAM here, and a profile grows past 1 GB
// over a run, memory the browsers themselves need.
const profile = join(process.env.AUDIT_PROFILES || join(homedir(), ".cache", "omaweb-audit"), `profile-${process.pid}`);
mkdirSync(profile, { recursive: true });
// AUDIT_WEB runs the real OmaWeb extension and host, as installed on this
// machine, so a page gets whichever engine OmaWeb would pick for it.
const WEB = !!process.env.AUDIT_WEB;
// A browser with OmaWeb's ExtensionInstallForcelist policy (as on this box)
// installs the policy's copy under the same ID instead, whatever this names.
const EXT = join(process.env.XDG_DATA_HOME || join(homedir(), ".local/share"), "omaweb/webext/OmaWeb");
if (WEB) {
  mkdirSync(join(profile, "NativeMessagingHosts"), { recursive: true });
  const hostJson = join(homedir(), BROWSER.includes("chrome") ? ".config/google-chrome" : ".config/chromium", "NativeMessagingHosts/io.github.alxwolfenstein97.omaweb.json");
  // AUDIT_HOST: another omaweb-host (a working copy) in place of the installed one.
  const manifest = JSON.parse(readFileSync(hostJson, "utf8"));
  if (process.env.AUDIT_HOST) manifest.path = process.env.AUDIT_HOST;
  writeFileSync(join(profile, "NativeMessagingHosts", "io.github.alxwolfenstein97.omaweb.json"), JSON.stringify(manifest));
}
// The rule is a runtime one, gone whenever Hyprland reloads its config (a
// theme switch does), so it goes in again before every window.
if (HEADED) {
  try {
    execFileSync("hyprctl", ["eval", 'hl.window_rule({ name = "omaweb-audit", match = { class = "^omaweb-audit$" }, workspace = "9 silent", render_unfocused = true })'], { stdio: "ignore", timeout: 3000 });
  } catch {}
}
const chrome = spawn(BROWSER, [
  ...(HEADED ? ["--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding",
                "--disable-background-timer-throttling", "--new-window",
                // Its own window class, for a rule that keeps the windows on one
                // workspace: the omaweb-audit rule above, workspace 9 silent.
                "--class=omaweb-audit",
                // A visible Chrome's bubbles and prompts (translate, notifications,
                // permissions, popups, crash restore) wait for a person.
                "--disable-notifications", "--deny-permission-prompts", "--block-new-web-contents",
                "--disable-features=Translate,TranslateUI", "--hide-crash-restore-bubble",
                "--disable-session-crashed-bubble"] : ["--headless=new"]),
  "--remote-debugging-port=0", `--user-data-dir=${profile}`,
  "--no-first-run", "--no-default-browser-check",
  ...(WEB ? [`--load-extension=${EXT}`, "--disable-features=DisableLoadExtensionCommandLineSwitch"] : ["--disable-extensions"]),
  "--window-size=1280,900", "--hide-scrollbars", "--mute-audio", "about:blank",
], { stdio: ["ignore", "ignore", "pipe"], detached: true });
// The profile is ~1.3 GB of RAM-backed /tmp by the end of a run: remove it on
// every way out, not only the happy paths, or crashed runs pile up in memory.
// Chrome runs in its own process group so its helpers die with it; otherwise
// they keep writing cache files into the profile after it is removed.
process.on("exit", () => {
  try { process.kill(-chrome.pid, "SIGKILL"); } catch {}
  const until = Date.now() + 300; while (Date.now() < until) {} // let the kernel reap them
  rmSync(profile, { recursive: true, force: true });
});
for (const sig of ["SIGINT", "SIGTERM", "SIGHUP"]) process.on(sig, () => process.exit(130));
process.on("uncaughtException", (e) => { console.error(e); process.exit(1); });
process.on("unhandledRejection", (e) => { console.error(e); process.exit(1); });
const wsUrl = await new Promise((resolve, reject) => {
  let buf = "";
  chrome.stderr.on("data", (d) => {
    buf += d;
    const m = buf.match(/DevTools listening on (ws:\/\/\S+)/);
    if (m) resolve(m[1]);
  });
  setTimeout(() => reject(new Error("chromium did not start")), 20000);
});
const port = new URL(wsUrl).port;
const targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
const ws = new WebSocket(targets.find((t) => t.type === "page").webSocketDebuggerUrl);
await new Promise((r) => ws.addEventListener("open", r, { once: true }));
let nextId = 0;
const pending = new Map();
const listeners = new Set();
ws.addEventListener("message", (ev) => {
  const msg = JSON.parse(ev.data);
  if (msg.id && pending.has(msg.id)) {
    const { resolve, reject } = pending.get(msg.id);
    pending.delete(msg.id);
    msg.error ? reject(new Error(msg.error.message)) : resolve(msg.result);
  } else if (msg.method) for (const l of listeners) l(msg);
});
// Every call has a deadline: a page that never answers (a dialog, a hung
// renderer) fails its site instead of holding the whole run.
const send = (method, params = {}, ms = 30000) => new Promise((resolve, reject) => {
  const id = ++nextId;
  const timer = setTimeout(() => { pending.delete(id); reject(new Error(`${method} timed out`)); }, ms);
  pending.set(id, { resolve: (v) => { clearTimeout(timer); resolve(v); }, reject: (e) => { clearTimeout(timer); reject(e); } });
  ws.send(JSON.stringify({ id, method, params }));
});
const waitFor = (method, ms) => new Promise((resolve) => {
  const l = (msg) => { if (msg.method === method) { listeners.delete(l); resolve(true); } };
  listeners.add(l);
  setTimeout(() => { listeners.delete(l); resolve(false); }, ms);
});
// A hidden window draws only when asked: if a shot stalls, bring the tab
// forward and ask once more.
const capture = () => send("Page.captureScreenshot", { format: "png" }).catch(async () => {
  await send("Page.bringToFront").catch(() => {});
  await sleep(1000);
  return send("Page.captureScreenshot", { format: "png" });
});
const evaluate = async (expression) => {
  const r = await send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || "page script failed");
  return r.result.value;
};

await send("Page.enable");
// alert(), confirm() and "leave this page?" block the page, and every call
// after them: answer them.
listeners.add((msg) => {
  if (msg.method === "Page.javascriptDialogOpening") send("Page.handleJavaScriptDialog", { accept: true }).catch(() => {});
});
// Headless tabs report document.visibilityState "hidden", and Dark Reader's
// engine puts off its real work on hidden pages: it never processes the
// site's stylesheets and leaves its crude load-time fallback (every element
// on the page background) in place. A user's tab is visible; so is this one.
await send("Page.bringToFront");
// A headed window's size is the tiling's business: the page is 1280x900 all
// the same, as headless.
if (HEADED) await send("Emulation.setDeviceMetricsOverride", { width: 1280, height: 900, deviceScaleFactor: 1, mobile: false });
await send("Emulation.setFocusEmulationEnabled", { enabled: true });
// The extension adds CSS with chrome.scripting.insertCSS, which a page's
// Content-Security-Policy can't block; an inline <style> can be. Match it.
await send("Page.setBypassCSP", { enabled: true });
// AUDIT_SCHEME=light|dark: what the browser tells sites, when it shouldn't
// follow the theme (a site set to dark on a light theme, and the reverse).
const SCHEME = process.env.AUDIT_SCHEME || (index.theme.mode === "light" ? "light" : "dark");
await send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: SCHEME }] });
await send("Emulation.setDeviceMetricsOverride", { width: 1280, height: 900, deviceScaleFactor: 1, mobile: false });

// ------------------------------------------------------------------ the measurement (runs in the page)

const MEASURE = (rolesJson, dark) => {
  const roles = JSON.parse(rolesJson);
  // Any CSS color (rgb, oklab, oklch, color(), ...) through a canvas, which
  // hands back plain sRGB; the alpha is kept from the color's own text.
  const ctx = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
  const parse = (c) => {
    const m = c.match(/^rgba?\(([^)]+)\)$/);
    if (m) { const p = m[1].split(/[\s,\/]+/).filter(Boolean).map(Number); return { r: p[0], g: p[1], b: p[2], a: p[3] ?? 1 }; }
    if (!c || c === "transparent") return null;
    const alpha = Number((c.match(/\/\s*([\d.]+)\s*\)$/) || [])[1] ?? 1);
    ctx.clearRect(0, 0, 1, 1); ctx.fillStyle = "#000"; ctx.fillStyle = c; ctx.globalAlpha = 1;
    ctx.fillRect(0, 0, 1, 1);
    const [r, g, b, a8] = ctx.getImageData(0, 0, 1, 1).data;  // already un-premultiplied
    if (!a8) return null;
    return { r, g, b, a: alpha };
  };
  const hex = (h) => ({ r: parseInt(h.slice(1, 3), 16), g: parseInt(h.slice(3, 5), 16), b: parseInt(h.slice(5, 7), 16) });
  const palette = Object.values(roles).map(hex);
  const over = (c, under) => ({ r: c.r * c.a + under.r * (1 - c.a), g: c.g * c.a + under.g * (1 - c.a), b: c.b * c.a + under.b * (1 - c.a), a: 1 });
  const dist = (a, b) => Math.abs(a.r - b.r) + Math.abs(a.g - b.g) + Math.abs(a.b - b.b);
  // On palette: a theme role, or a blend the theme makes of them: two of its
  // gray steps, or a color over one of its surfaces (Catppuccin's tints and
  // fades). Any two roles would be too many: a plain light gray passed as
  // yellow mixed into text. Of the colors in the compiled styles, 92.2% are
  // on the palette this way and 92.5% with any two.
  const GRAYS = ["crust", "mantle", "base", "surface0", "surface1", "surface2", "overlay0", "overlay1", "overlay2", "subtext0", "subtext1", "text"];
  const blends = [];
  for (const a of Object.keys(roles)) for (const b of Object.keys(roles)) {
    const grayA = GRAYS.includes(a), b9 = GRAYS.indexOf(b);
    if (grayA ? b9 >= 0 : b9 >= 0 && b9 < 9) blends.push([hex(roles[a]), hex(roles[b])]);
  }
  const onPalette = (c) => palette.some((p) => dist(p, c) <= 36) || blends.some(([p, q]) => {
    for (let t = 0.1; t < 1; t += 0.1) if (dist({ r: p.r * t + q.r * (1 - t), g: p.g * t + q.g * (1 - t), b: p.b * t + q.b * (1 - t) }, c) <= 24) return true;
    return false;
  });
  const lum = (c) => (0.2126 * c.r + 0.7152 * c.g + 0.0722 * c.b) / 255;
  const key = (c) => "#" + [c.r, c.g, c.b].map((v) => Math.round(v).toString(16).padStart(2, "0")).join("");
  const W = innerWidth, H = innerHeight;
  const MEDIA = new Set(["IMG", "VIDEO", "CANVAS", "SVG", "PICTURE", "IFRAME", "OBJECT", "EMBED"]);
  const canvas = /dark/.test(getComputedStyle(document.documentElement).colorScheme) ? { r: 18, g: 18, b: 18, a: 1 } : { r: 255, g: 255, b: 255, a: 1 };
  // elementsFromPoint leaves out whatever takes no clicks (pointer-events:
  // none), and such a layer is painted all the same: Gmail's side-panel
  // toggle was a white tab the measurement never saw. Note which elements
  // those are, then let every element be hit for as long as this runs.
  const passive = new WeakSet();
  for (const el of document.querySelectorAll("*")) if (getComputedStyle(el).pointerEvents === "none") passive.add(el);
  const hit = document.createElement("style");
  hit.textContent = "*{pointer-events:auto!important}";
  document.documentElement.appendChild(hit);
  // Opacity fades a whole subtree: a menu hidden by opacity 0 on a parent
  // isn't painted, whatever its own boxes say.
  const fades = new WeakMap();
  const fade = (el) => {
    if (!el || el.nodeType !== 1) return 1;
    if (!fades.has(el)) fades.set(el, Number(getComputedStyle(el).opacity) * fade(el.parentElement));
    return fades.get(el);
  };
  // A linear gradient is paint too: Pinterest's near-white fade over a themed
  // section read as the section under it. This gives its color at a point,
  // for a gradient stretched over its box (a hero, a fade); tiled, radial and
  // conic ones are left out, as all gradients were before.
  const split = (text) => {
    const out = [];
    let depth = 0, start = 0;
    for (let i = 0; i < text.length; i++) {
      if (text[i] === "(") depth++;
      else if (text[i] === ")") depth--;
      else if (text[i] === "," && depth === 0) { out.push(text.slice(start, i).trim()); start = i + 1; }
    }
    out.push(text.slice(start).trim());
    return out;
  };
  const gradientAt = (el, st, x, y) => {
    const m = split(st.backgroundImage)[0].match(/^linear-gradient\((.*)\)$/s);
    const size = split(st.backgroundSize)[0];
    if (!m || !["auto", "100% 100%", "cover"].includes(size) || split(st.backgroundAttachment)[0] === "fixed") return null;
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) return null;
    const parts = split(m[1]);
    // The angle runs clockwise from straight up; a corner's depends on the box.
    let angle = Math.PI;
    const turn = parts[0].match(/^(-?[\d.]+)(deg|grad|rad|turn)$/);
    if (turn) {
      angle = Number(turn[1]) * { deg: Math.PI / 180, grad: Math.PI / 200, rad: 1, turn: 2 * Math.PI }[turn[2]];
      parts.shift();
    } else if (parts[0].startsWith("to ")) {
      const to = parts.shift().slice(3).split(" ");
      const up = to.includes("top"), down = to.includes("bottom"), left = to.includes("left"), right = to.includes("right");
      const corner = Math.atan2(r.height, r.width);
      angle = up && right ? corner : down && right ? Math.PI - corner : down && left ? Math.PI + corner : up && left ? -corner
        : up ? 0 : right ? Math.PI / 2 : left ? 1.5 * Math.PI : Math.PI;
    }
    const length = Math.abs(r.width * Math.sin(angle)) + Math.abs(r.height * Math.cos(angle));
    const stops = [];
    for (const part of parts) {
      const cut = part.lastIndexOf(")") + 1;
      const color = cut ? parse(part.slice(0, cut)) : null;
      const at = part.slice(cut).trim().split(/\s+/).filter(Boolean)
        .map((v) => v.endsWith("%") ? parseFloat(v) / 100 : v.endsWith("px") ? parseFloat(v) / length : NaN);
      if (!color || at.some(Number.isNaN)) return null;
      for (const v of at.length ? at : [null]) stops.push({ color, at: v });
    }
    if (stops.length < 2) return null;
    if (stops[0].at == null) stops[0].at = 0;
    if (stops[stops.length - 1].at == null) stops[stops.length - 1].at = 1;
    for (let i = 1; i < stops.length; i++) {
      if (stops[i].at == null) {
        let j = i;
        while (stops[j].at == null) j++;
        const from = stops[i - 1].at, step = (stops[j].at - from) / (j - i + 1);
        for (let k = i; k < j; k++) stops[k].at = from + step * (k - i + 1);
      }
      stops[i].at = Math.max(stops[i].at, stops[i - 1].at);
    }
    const t = ((x - r.left - r.width / 2) * Math.sin(angle) - (y - r.top - r.height / 2) * Math.cos(angle)) / length + 0.5;
    let i = 1;
    while (i < stops.length - 1 && stops[i].at < t) i++;
    const a = stops[i - 1], b = stops[i];
    const k = b.at === a.at ? (t < a.at ? 0 : 1) : Math.min(1, Math.max(0, (t - a.at) / (b.at - a.at)));
    // Mixed with each color weighed by its alpha, as CSS does.
    const alpha = a.color.a + (b.color.a - a.color.a) * k;
    if (alpha <= 0) return { r: 0, g: 0, b: 0, a: 0 };
    const mix = (ch) => (a.color[ch] * a.color.a * (1 - k) + b.color[ch] * b.color.a * k) / alpha;
    return { r: mix("r"), g: mix("g"), b: mix("b"), a: alpha };
  };
  const clipsText = (st) => /text/.test(st.webkitBackgroundClip || st.backgroundClip || "");
  // What the eye sees at a point: the stack of elements under it, painted
  // from the bottom up, skipping dialog backdrops. A picture on top means
  // the point is content, not theme, and doesn't count; a picture that takes
  // no clicks is decoration laid over the page (grain, a glow), looked through.
  // A background clipped to the text paints the letters, not the box.
  const seen = (x, y) => {
    const stack = document.elementsFromPoint(x, y);
    const layers = [];
    for (const el of stack) {
      if (MEDIA.has(el.tagName.toUpperCase())) { if (passive.has(el)) continue; if (!layers.length) return null; break; }
      const st = getComputedStyle(el);
      const r = el.getBoundingClientRect();
      const scrim = (c) => c.a < 0.9 && r.width * r.height > 0.5 * W * H && (st.position === "fixed" || st.position === "absolute");
      if (st.backgroundImage !== "none" && !clipsText(st)) {
        const fill = gradientAt(el, st, x, y);
        if (fill) fill.a *= fade(el);
        const solid = fill && fill.a >= 0.99;
        if (!solid && /url\(/.test(st.backgroundImage) && !layers.length) { if (passive.has(el)) continue; return null; }
        if (fill && fill.a > 0.02 && !scrim(fill)) layers.push(fill);
        if (solid) break;
      }
      const bg = parse(st.backgroundColor);
      if (bg) bg.a *= fade(el);
      if (!bg || bg.a <= 0.02) continue;
      if (scrim(bg)) continue;
      layers.push(bg);
      if (bg.a >= 0.99) break;
    }
    let c = canvas;
    for (const bg of layers.reverse()) c = over(bg, c);
    return c;
  };
  try {
  let n = 0, on = 0, bright = 0;
  const off = {};
  for (let gy = 0; gy < 30; gy++) for (let gx = 0; gx < 40; gx++) {
    const c = seen((gx + 0.5) * W / 40, (gy + 0.5) * H / 30);
    if (!c) continue;
    n++;
    // Bright surfaces only count when they're not the theme's own: an accent
    // banner is Catppuccin's choice, a white panel is a miss.
    if (onPalette(c)) on++; else { off[key(c)] = (off[key(c)] || 0) + 1; if (dark && lum(c) > 0.55) bright++; }
  }
  let textN = 0, textOn = 0;
  for (const el of document.querySelectorAll("body *")) {
    if (![...el.childNodes].some((x) => x.nodeType === 3 && x.textContent.trim())) continue;
    const r = el.getBoundingClientRect();
    if (r.bottom < 0 || r.top > H || r.right < 0 || r.left > W || r.width < 2) continue;
    const st = getComputedStyle(el);
    if (st.visibility === "hidden" || fade(el) < 0.05) continue;
    const px = Math.min(W - 1, Math.max(0, r.left + 2)), py = Math.min(H - 1, Math.max(0, r.top + r.height / 2));
    // What paints the letters: the fill color, which wins over color, and
    // where that is clear, a gradient clipped to the text (Microsoft 365's
    // headline was black that way, with its color long since the theme's).
    let fg = parse(st.webkitTextFillColor || st.color);
    if (fg && fg.a < 0.2) {
      let host = el;
      while (host && !clipsText(getComputedStyle(host))) host = host.parentElement;
      fg = host ? gradientAt(host, getComputedStyle(host), px, py) : null;
    }
    if (fg) fg.a *= fade(el);
    const under = seen(px, py);
    if (!fg || fg.a < 0.2 || !under) continue;
    textN++;
    const c = over(fg, under);
    if (onPalette(c)) textOn++; else off["text " + key(c)] = (off["text " + key(c)] || 0) + 1;
  }
  return {
    title: document.title.slice(0, 120), host: location.host,
    onPalette: n ? on / n : 1, bright: n ? bright / n : 0, sampled: n,
    text: textN ? textOn / textN : 1, textCount: textN,
    off: Object.entries(off).sort((a, b) => b[1] - a[1]).slice(0, 8)
      .map(([c, k]) => c.startsWith("text") ? `${c} x${k}` : `${c} ${Math.round((100 * k) / Math.max(1, n))}%`),
  };
  } finally { hit.remove(); }
};

// AUDIT_SELFTEST=1: the measurement against pages made for it, where the
// right answer is known. Run it after any change to MEASURE.
if (process.env.AUDIT_SELFTEST) {
  // Catppuccin Mocha, whole: the blends between roles are part of the test.
  const R = JSON.stringify({ rosewater: "#f5e0dc", flamingo: "#f2cdcd", pink: "#f5c2e7", mauve: "#cba6f7", red: "#f38ba8", maroon: "#eba0ac",
    peach: "#fab387", yellow: "#f9e2af", green: "#a6e3a1", teal: "#94e2d5", sky: "#89dceb", sapphire: "#74c7ec", blue: "#89b4fa", lavender: "#b4befe",
    text: "#cdd6f4", subtext1: "#bac2de", subtext0: "#a6adc8", overlay2: "#9399b2", overlay1: "#7f849c", overlay0: "#6c7086",
    surface2: "#585b70", surface1: "#45475a", surface0: "#313244", base: "#1e1e2e", mantle: "#181825", crust: "#11111b" });
  const box = (style, inner = "") => `<div style="position:fixed;left:0;top:0;width:50%;height:50%;${style}">${inner}</div>`;
  const gif = "url(data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw==)";
  const cases = [
    ["a plain page in the theme", "<p>x</p>", (m) => m.onPalette === 1 && m.sampled === 1200 && m.text === 1],
    ["a white box over a quarter of it", box("background:#fff"), (m) => m.onPalette === 0.75 && m.bright === 0.25],
    ["the same box taking no clicks", box("background:#fff;pointer-events:none"), (m) => m.onPalette === 0.75],
    ["a box in a role taking no clicks", box("background:#313244;pointer-events:none"), (m) => m.onPalette === 1],
    ["a picture over the whole page taking no clicks", `<div style="position:fixed;inset:0;pointer-events:none;background-image:${gif}"></div>`, (m) => m.onPalette === 1 && m.sampled === 1200],
    ["a picture that takes clicks is content", `<div style="position:fixed;inset:0;background-image:${gif}"></div>`, (m) => m.sampled === 0],
    ["a menu hidden by its parent's opacity", `<div style="opacity:0;pointer-events:none">${box("background:#fff")}</div>`, (m) => m.onPalette === 1],
    ["a box waiting to fade in", `<div style="opacity:0">${box("background:#fff", "<p>x</p>")}</div>`, (m) => m.onPalette === 1 && m.textCount === 0],
    ["white text", `<p style="color:#fff">x</p>`, (m) => m.text === 0 && m.textCount === 1],
    ["a plain light gray box", box("background:#d6d6d5"), (m) => m.onPalette === 0.75 && m.bright === 0.25],
    ["a green tint on a surface", box("background:#546760"), (m) => m.onPalette === 1],
    ["muted text, between two gray steps", `<p style="color:#8990a8">x</p>`, (m) => m.text === 1 && m.textCount === 1],
    ["a white fade down the top half", `<div style="position:fixed;inset:0 0 50% 0;background-image:linear-gradient(#ffffff, rgba(255,255,255,0))"></div>`, (m) => m.onPalette > 0.55 && m.onPalette < 0.95 && m.bright > 0.05],
    ["a fade between two roles", `<div style="position:fixed;inset:0;background-image:linear-gradient(#313244, #1e1e2e)"></div>`, (m) => m.onPalette === 1 && m.sampled === 1200],
    ["white on the left half, sideways", `<div style="position:fixed;inset:0;background-image:linear-gradient(to right, #ffffff 50%, #1e1e2e 50%)"></div>`, (m) => m.onPalette === 0.5 && m.bright === 0.5],
    ["white up to the diagonal", `<div style="position:fixed;inset:0;background-image:linear-gradient(to bottom right, #ffffff 50%, #1e1e2e 50%)"></div>`, (m) => m.onPalette === 0.5],
    ["white on the right, by angle and pixels", `<div style="position:fixed;left:0;top:0;width:400px;height:100%;background-image:linear-gradient(270deg, #ffffff 0px, #ffffff 100px, #1e1e2e 100px)"></div>`, (m) => m.sampled === 1200 && m.onPalette > 0.9 && m.onPalette < 0.95],
    ["a scrim over a picture is still a picture", `<div style="position:fixed;inset:0;background-image:linear-gradient(rgba(0,0,0,.5), rgba(0,0,0,.5)), ${gif}"></div>`, (m) => m.sampled === 0],
    ["white gradient text", `<p style="background-image:linear-gradient(#ffffff, #ffffff);background-clip:text;-webkit-background-clip:text;color:#cdd6f4;-webkit-text-fill-color:transparent">x</p>`, (m) => m.text === 0 && m.textCount === 1 && m.onPalette === 1],
    ["gradient text in the theme's colors", `<p style="background-image:linear-gradient(#cdd6f4, #cba6f7);background-clip:text;-webkit-background-clip:text;color:#000;-webkit-text-fill-color:transparent"><span>x</span></p>`, (m) => m.text === 1 && m.textCount === 1],
    ["nothing left behind on the page", box("background:#fff;pointer-events:none"), (m, after) => after === "none"],
  ];
  let failed = 0;
  for (const [label, body, right] of cases) {
    const html = `<!doctype html><html><head><style>html,body{margin:0;height:100%;background:#1e1e2e;color:#cdd6f4}</style></head><body>${body}</body></html>`;
    await send("Page.navigate", { url: "data:text/html;charset=utf-8," + encodeURIComponent(html) });
    await waitFor("Page.loadEventFired", 5000);
    await sleep(200);
    const m = await evaluate(`(${MEASURE.toString()})(${JSON.stringify(R)}, true)`);
    const after = await evaluate(`getComputedStyle(document.querySelector("div") || document.body).pointerEvents`);
    const ok = right(m, after);
    if (!ok) failed++;
    console.log(`  ${ok ? "ok  " : "FAIL"} ${label}${ok ? "" : "  " + JSON.stringify({ onPalette: m.onPalette, bright: m.bright, sampled: m.sampled, text: m.text, textCount: m.textCount, off: m.off, after })}`);
  }
  console.log(failed ? `measure selftest: ${failed} FAILED` : "measure selftest: ok");
  ws.close(); chrome.kill(); await sleep(500);
  rmSync(profile, { recursive: true, force: true });
  process.exit(failed ? 1 : 0);
}

// How much of the style still finds its targets: the share of its rules (in
// media queries that apply now) whose selector matches something on the page.
// A redesign shows up here first, as rules that match nothing.
// Inspect element, automated: find what on screen misses the theme (panels,
// text) and draft a fix for it, with each color given a Catppuccin role the
// way tools/remap.py does. Drafts are for review, never shipped as they are.
const SUGGEST = (rolesJson, dark) => {
  const roles = JSON.parse(rolesJson);
  const ctx = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
  const rgb = (c) => { if (!c || c === "transparent") return null; ctx.clearRect(0, 0, 1, 1); ctx.fillStyle = "#000"; ctx.fillStyle = c; ctx.fillRect(0, 0, 1, 1); const d = ctx.getImageData(0, 0, 1, 1).data; const a = Number((c.match(/(?:,|\/)\s*([\d.]+)\s*\)$/) || [])[1] ?? 1); return d[3] ? { r: d[0], g: d[1], b: d[2], a } : null; };
  const hex = (h) => ({ r: parseInt(h.slice(1, 3), 16), g: parseInt(h.slice(3, 5), 16), b: parseInt(h.slice(5, 7), 16) });
  const palette = Object.values(roles).map(hex);
  const dist = (a, b) => Math.abs(a.r - b.r) + Math.abs(a.g - b.g) + Math.abs(a.b - b.b);
  const on = (c) => palette.some((p) => dist(p, c) <= 36) || palette.some((p) => palette.some((q) => { for (let t = 0.1; t < 1; t += 0.1) if (dist({ r: p.r * t + q.r * (1 - t), g: p.g * t + q.g * (1 - t), b: p.b * t + q.b * (1 - t) }, c) <= 24) return true; return false; }));
  const hsl = ({ r, g, b }) => { r /= 255; g /= 255; b /= 255; const mx = Math.max(r, g, b), mn = Math.min(r, g, b), l = (mx + mn) / 2; if (mx === mn) return { h: 0, s: 0, l }; const d = mx - mn, s = l > 0.5 ? d / (2 - mx - mn) : d / (mx + mn); const h = mx === r ? (g - b) / d + (g < b ? 6 : 0) : mx === g ? (b - r) / d + 2 : (r - g) / d + 4; return { h: h * 60, s, l }; };
  const hueRole = (h) => h < 15 || h >= 345 ? "red" : h < 40 ? "peach" : h < 70 ? "yellow" : h < 165 ? "green" : h < 195 ? "teal" : h < 320 ? "accent" : "pink";
  const W = innerWidth, H = innerHeight;
  // A selector a redeploy won't scramble: ids and classes without long
  // digit runs or hash-looking tails, two levels at most.
  const stable = (c) => /^[a-zA-Z_-][\w-]{1,40}$/.test(c) && !/\d{3,}/.test(c) && !/^(x[a-z0-9]{5,8}|css-[a-z0-9]+|sc-[a-zA-Z]+|_[a-zA-Z0-9]{5,})$/.test(c) && !/[A-Z].*[0-9]|[0-9].*[A-Z]/.test(c);
  const part = (el) => {
    if (el.id && stable(el.id)) return `#${CSS.escape(el.id)}`;
    const cls = [...el.classList].filter(stable).slice(0, 2);
    const role = el.getAttribute("role");
    return el.tagName.toLowerCase() + cls.map((c) => "." + CSS.escape(c)).join("") + (!cls.length && role ? `[role="${role}"]` : "");
  };
  const selector = (el) => {
    let sel = part(el);
    if (sel.startsWith("#") || document.querySelectorAll(sel).length <= 8) return sel;
    const up = el.parentElement && el.parentElement !== document.body ? part(el.parentElement) : null;
    return up ? `${up} > ${sel}` : sel;
  };
  const bgs = new Map(), texts = new Map();
  for (const el of document.querySelectorAll("body, body *")) {
    if (el.closest("#omaweb-audit")) continue;
    const r = el.getBoundingClientRect();
    const w = Math.min(r.right, W) - Math.max(r.left, 0), h = Math.min(r.bottom, H) - Math.max(r.top, 0);
    if (w <= 2 || h <= 2) continue;
    const st = getComputedStyle(el);
    if (st.visibility === "hidden" || st.display === "none" || Number(st.opacity) === 0) continue;
    if (["IMG", "VIDEO", "CANVAS", "SVG", "PICTURE", "IFRAME"].includes(el.tagName.toUpperCase())) continue;
    const bg = rgb(st.backgroundColor);
    if (bg && bg.a > 0.3 && !on(bg) && w * h > 600) {
      const x = hsl(bg), big = w * h > 0.4 * W * H;
      const role = x.s >= 0.25 && x.l > 0.08 && x.l < 0.92
        ? (dark && x.l > 0.75 ? `color-mix(in srgb, var(--omaweb-${hueRole(x.h)}) 18%, var(--omaweb-base))` : `var(--omaweb-${hueRole(x.h)})`)
        : (dark ? (x.l > 0.5 ? (big ? "var(--omaweb-base)" : "var(--omaweb-surface0)") : (x.l < 0.08 ? "var(--omaweb-crust)" : "var(--omaweb-mantle)"))
                : (x.l < 0.5 ? (big ? "var(--omaweb-base)" : "var(--omaweb-surface0)") : "var(--omaweb-mantle)"));
      const sel = selector(el);
      const prev = bgs.get(sel);
      bgs.set(sel, { role, area: (prev?.area || 0) + w * h, from: `#${[bg.r, bg.g, bg.b].map((v) => v.toString(16).padStart(2, "0")).join("")}` });
    }
    if ([...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim())) {
      const fg = rgb(st.color);
      if (fg && fg.a > 0.3 && !on(fg)) {
        const x = hsl(fg);
        const role = x.s >= 0.25 && x.l > 0.15 && x.l < 0.9 ? `var(--omaweb-${hueRole(x.h)})`
          : (dark ? (x.l > 0.5 ? "var(--omaweb-text)" : "var(--omaweb-text)") : "var(--omaweb-text)");
        const sel = selector(el);
        const prev = texts.get(sel);
        texts.set(sel, { role, n: (prev?.n || 0) + 1, from: `#${[fg.r, fg.g, fg.b].map((v) => v.toString(16).padStart(2, "0")).join("")}` });
      }
    }
  }
  const lines = [];
  for (const [sel, v] of [...bgs].sort((a, b) => b[1].area - a[1].area).slice(0, 25))
    lines.push(`${sel} { background-color: ${v.role} !important; } /* was ${v.from}, ${Math.round(100 * v.area / (W * H))}% */`);
  for (const [sel, v] of [...texts].sort((a, b) => b[1].n - a[1].n).slice(0, 25))
    lines.push(`${sel} { color: ${v.role} !important; } /* was ${v.from}, x${v.n} */`);
  return lines.join("\n");
};

const HITS = () => {
  const sheet = document.getElementById("omaweb-audit")?.sheet;
  if (!sheet) return { hits: null };
  let total = 0, hit = 0;
  const gates = {};
  const walk = (rules) => {
    for (const r of rules) {
      if (r.media && !matchMedia(r.media.mediaText).matches) continue;
      if (r.cssRules && !r.selectorText) { walk(r.cssRules); continue; }
      if (!r.selectorText) continue;
      total++;
      let ok = false;
      try { ok = !!document.querySelector(r.selectorText.replace(/::?(before|after|placeholder|selection|-webkit-[a-z-]+|-moz-[a-z-]+)\b/g, "")); } catch { ok = false; }
      if (ok) hit++;
      // The first selector of a rule that styles the whole page often gates
      // everything (":root:not([data-theme])"): note the big ones that miss.
      else if (r.style && r.style.length > 20) gates[r.selectorText.slice(0, 90)] = r.style.length;
    }
  };
  walk(sheet.cssRules);
  return { hits: total ? hit / total : null, rules: total,
           gates: Object.entries(gates).sort((a, b) => b[1] - a[1]).slice(0, 3).map(([s]) => s) };
};

const BLOCKED = /just a moment|attention required|access denied|captcha|are you a robot|verify you are human|unusual traffic|403 forbidden|request blocked/i;

async function audit(style) {
  const target = pageFor(style);
  if (target.skip) return { id: style.id, status: "skipped", reason: target.skip };
  await send("Page.navigate", { url: target.url });
  await waitFor("Page.loadEventFired", 25000);
  await sleep(2500);
  const head = await evaluate(`({ title: document.title, text: (document.body?.innerText || "").slice(0, 2000), host: location.host })`).catch(() => null);
  if (!head) return { id: style.id, url: target.url, status: "error", reason: "page did not answer" };
  if (BLOCKED.test(head.title) || BLOCKED.test(head.text.slice(0, 600))) return { id: style.id, url: target.url, status: "blocked", reason: "bot check or block page" };
  // Add the style the way the extension does: one sheet after the page's own,
  // only the blocks whose rules match this address.
  const url = await evaluate("location.href");
  const host = new URL(url).hostname;
  const matching = style.blocks.filter((b) => b.matches.some((m) =>
    m.type === "domain" ? host === m.value.replace(/^\*\./, "") || host.endsWith("." + m.value.replace(/^\*\./, ""))
      : m.type === "prefix" ? url.startsWith(m.value)
      : m.type === "url" ? url === m.value
      : (() => { try { return new RegExp(`^(?:${m.value})$`).test(url); } catch { return false; } })()));
  if (!matching.length) return { id: style.id, url: target.url, landed: url.replace(/[?#].*/, ""), status: "nomatch", reason: "landed on an address the style doesn't cover" };
  // OmaWeb's own fixes for this address go after the style, with the roles.
  const fixCss = FIXES.filter((f) => f.match.some((m) =>
    m.type === "domain" ? host === m.value || host.endsWith("." + m.value)
      : m.type === "regexp" ? (() => { try { return new RegExp(`^(?:${m.value})$`).test(url); } catch { return false; } })()
      : m.type === "prefix" ? url.startsWith(m.value) : url === m.value))
    .map((f) => f.css);
  const sheet = matching.map((b) => readFileSync(join(index.cssRoot, b.file), "utf8"))
    .concat(fixCss.length && !process.env.AUDIT_NO_FIXES ? [ROLES_CSS, ...fixCss] : []).join("\n");
  await evaluate(`(() => { const s = document.createElement("style"); s.id = "omaweb-audit"; s.textContent = ${JSON.stringify(sheet)}; document.documentElement.appendChild(s); })()`);
  await sleep(800);
  const m = await evaluate(`(${MEASURE.toString()})(${JSON.stringify(JSON.stringify(roles))}, ${index.theme.mode !== "light"})`);
  Object.assign(m, await evaluate(`(${HITS.toString()})()`));
  if (process.env.AUDIT_SUGGEST && m.onPalette < 0.995 || process.env.AUDIT_SUGGEST && m.text < 0.98) {
    const draft = await evaluate(`(${SUGGEST.toString()})(${JSON.stringify(JSON.stringify(roles))}, ${index.theme.mode !== "light"})`);
    if (draft) {
      mkdirSync(join(outDir, "suggest"), { recursive: true });
      writeFileSync(join(outDir, "suggest", `${style.id}.css`), draft + "\n");
      m.suggested = draft.split("\n").length;
    }
  }
  // AUDIT_EVAL: an extra expression to run on each page, for digging in.
  if (process.env.AUDIT_EVAL) m.eval = await evaluate(process.env.AUDIT_EVAL).catch((e) => String(e));
  const shot = await capture();
  writeFileSync(join(outDir, `${style.id}.png`), Buffer.from(shot.data, "base64"));
  const verdict = m.onPalette >= 0.85 && m.bright < 0.08 && m.text >= 0.6 ? "themed"
    : m.onPalette >= 0.6 && m.bright < 0.25 ? "partial" : "broken";
  return { id: style.id, url: target.url, landed: url.replace(/[?#].*/, ""), status: verdict, ...m };
}

// ------------------------------------------------------------------ families
// AUDIT_FAMILY=tailwind node tools/audit.mjs site.com other.org ...
// Visits each site as it is (no Catppuccin style), checks the family's
// @detect against the root's variables, marks the page light or dark the
// way OmaWeb does, applies the family and measures.

const PAGE_MODE = () => {
  const ctx = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
  const lum = (c) => {
    ctx.clearRect(0, 0, 1, 1); ctx.fillStyle = "#000"; ctx.fillStyle = c; ctx.fillRect(0, 0, 1, 1);
    const [r, g, b, a] = ctx.getImageData(0, 0, 1, 1).data;
    return a < 128 ? null : (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255;
  };
  const votes = [];
  for (let y = 60; y < innerHeight; y += 120) for (let x = 40; x < innerWidth; x += 160) {
    for (let el = document.elementFromPoint(x, y); el; el = el.parentElement) {
      if (/^(IMG|VIDEO|CANVAS|SVG|PICTURE|IFRAME)$/i.test(el.tagName)) break;
      const l = lum(getComputedStyle(el).backgroundColor);
      if (l != null) { votes.push(l); break; }
    }
  }
  if (!votes.length) votes.push(lum(getComputedStyle(document.documentElement).backgroundColor) ?? 1);
  votes.sort((a, b) => a - b);
  return votes[Math.floor(votes.length / 2)] >= 0.5 ? "light" : "dark";
};

const DETECT = (pattern) => {
  const rx = new RegExp(pattern);
  const cs = getComputedStyle(document.documentElement);
  let n = 0;
  for (let i = 0; i < cs.length; i++) if (cs[i].startsWith("--") && rx.test(cs[i])) n++;
  return n;
};

// The live variables remap: every color variable on the root, read as the
// browser sees it, mapped the way tools/remap.py maps a site's sheet:
// grays by where they sit between the page and its text, colors by hue,
// colors close to the page as tints.
const VARS_REMAP = (pageMode) => {
  const ctx = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
  const rgba = (c) => {
    ctx.clearRect(0, 0, 1, 1); ctx.fillStyle = "#0000"; ctx.fillStyle = c;
    if (ctx.fillStyle === "rgba(0, 0, 0, 0)" && !/^(transparent|#0000(0000)?)$/.test(c.trim())) {
      ctx.fillStyle = "#010203"; ctx.fillStyle = c; if (ctx.fillStyle === "#010203") return null;
    }
    ctx.fillRect(0, 0, 1, 1);
    const [r, g, b, a] = ctx.getImageData(0, 0, 1, 1).data;
    return { r, g, b, a: a / 255 };
  };
  const hsl = ({ r, g, b }) => {
    r /= 255; g /= 255; b /= 255;
    const max = Math.max(r, g, b), min = Math.min(r, g, b), l = (max + min) / 2, d = max - min;
    if (!d) return { h: 0, s: 0, l };
    const s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
    const h = (max === r ? (g - b) / d + (g < b ? 6 : 0) : max === g ? (b - r) / d + 2 : (r - g) / d + 4) * 60;
    return { h, s, l };
  };
  const RAMP = [["crust", -0.06], ["mantle", -0.03], ["base", 0], ["surface0", 0.1], ["surface1", 0.17], ["surface2", 0.25],
    ["overlay0", 0.35], ["overlay1", 0.45], ["overlay2", 0.55], ["subtext0", 0.68], ["subtext1", 0.8], ["text", 1]];
  const hue = (h) => h < 15 || h >= 345 ? "red" : h < 40 ? "peach" : h < 70 ? "yellow" : h < 165 ? "green" : h < 195 ? "teal" : h < 320 ? "accent" : "pink";
  const bgL = pageMode === "light" ? 1 : 0.07, fgL = pageMode === "light" ? 0.1 : 0.93;
  const cs = getComputedStyle(document.documentElement);
  const out = [];
  for (let i = 0; i < cs.length; i++) {
    const name = cs[i];
    if (!name.startsWith("--") || name.startsWith("--omaweb-")) continue;
    const v = cs.getPropertyValue(name).trim();
    if (!v || v.length > 80 || /var\(|,.*,.*,.*,/.test(v) || !/^(#|rgb|hsl|oklch|oklab|lab|lch|color\(|[a-z]+$)/i.test(v)) continue;
    if (/^[a-z]+$/i.test(v) && !/^(white|black)$/i.test(v)) continue;
    const c = rgba(v);
    if (!c || c.a === 0) continue;
    const { h, s, l } = hsl(c);
    const t = (l - bgL) / (fgL - bgL);
    let val;
    if (s < 0.2 || l < 0.06 || l > 0.97) val = `var(--omaweb-${RAMP.reduce((a, b) => Math.abs(b[1] - t) < Math.abs(a[1] - t) ? b : a)[0]})`;
    else if (t < 0.3) val = `color-mix(in srgb, var(--omaweb-${hue(h)}) ${t < 0.12 ? 12 : 22}%, var(--omaweb-base))`;
    else val = `var(--omaweb-${hue(h)})`;
    if (c.a < 0.999) val = `rgb(from ${val} r g b / ${Math.round(c.a * 1000) / 1000})`;
    out.push(`${name}: ${val} !important`);
  }
  return { n: out.length, css: `:root { ${out.join("; ")} }` };
};

// A site is a host (https://host/), or a whole http(s) address for what runs
// on this machine (http://127.0.0.1:8384/, Syncthing); its files drop the scheme.
const URL_OF = (site) => (/^https?:\/\//.test(site) ? site : `https://${site}/`);
const FILE_OF = (site) => site.replace(/^https?:\/\//, "").replace(/\/+$/, "").replace(/\//g, "_");

// Which engine painted the page, from what each leaves behind.
const ENGINE = () => document.documentElement.hasAttribute("data-omaweb-page") ? "remap"
  : document.querySelector("style.darkreader, meta[name=darkreader]") ? "reader"
  : document.documentElement.hasAttribute("data-omaweb-styles") ? "styles" : "none";

if (WEB) {
  const sites = want;
  const out = [];
  await sleep(3000);  // the extension's worker and host start up
  // Policy-installed extensions in a fresh profile open pages of their own
  // (a sign-in tab), and a page can still open windows: close every page but
  // ours, now and after each site.
  const strays = async () => {
    try {
      for (const t of await (await fetch(`http://127.0.0.1:${port}/json`)).json()) {
        if (t.type === "page" && t.webSocketDebuggerUrl !== ws.url) await fetch(`http://127.0.0.1:${port}/json/close/${t.id}`).catch(() => {});
      }
    } catch {}
  };
  await strays();
  // AUDIT_COOKIES="name=value@.example.com;...": a site's own setting to
  // test under, like YouTube's dark appearance (PREF=f6=400@.youtube.com).
  for (const spec of (process.env.AUDIT_COOKIES || "").split(";").filter(Boolean)) {
    const [pair, domain] = spec.split("@");
    const at = pair.indexOf("=");
    await send("Network.setCookie", { name: pair.slice(0, at), value: pair.slice(at + 1), domain, path: "/", secure: true });
  }
  for (const [i, site] of sites.entries()) {
    const r = { site };
    let deadline;
    try {
      // A site gets two minutes, whatever it does.
      await Promise.race([new Promise((_, no) => { deadline = setTimeout(() => no(new Error("site took over 2 minutes")), 120000); }), (async () => {
      await send("Page.navigate", { url: URL_OF(site) });
      await waitFor("Page.loadEventFired", 25000);
      await sleep(3500);
      const head = await evaluate(`({ title: document.title, text: (document.body?.innerText || "").slice(0, 600), url: location.href })`);
      r.url = head.url;  // where the site landed: compare checks styles against it
      if (BLOCKED.test(head.title) || BLOCKED.test(head.text) || head.url.startsWith("chrome-error:")) r.status = "blocked";
      else {
        await sleep(2000);  // a style's own check runs after load
        r.engine = await evaluate(`(${ENGINE.toString()})()`);
        // AUDIT_EVAL: an expression to print per site, for debugging.
        if (process.env.AUDIT_EVAL) console.log(JSON.stringify(await evaluate(process.env.AUDIT_EVAL)));
        const m = await evaluate(`(${MEASURE.toString()})(${JSON.stringify(JSON.stringify(roles))}, ${index.theme.mode !== "light"})`);
        Object.assign(r, { onPalette: m.onPalette, bright: m.bright, text: m.text, off: (m.off || []).slice(0, 4) });
        r.status = m.onPalette >= 0.85 && m.bright < 0.08 && m.text >= 0.6 ? "themed"
          : m.onPalette >= 0.6 && m.bright < 0.25 ? "partial" : "broken";
        if (process.env.AUDIT_SHOTS) {
          mkdirSync(join(outDir, "web"), { recursive: true });
          const shot = await capture();
          writeFileSync(join(outDir, "web", `${FILE_OF(site)}.png`), Buffer.from(shot.data, "base64"));
          let k = 1, end = false;
          for (; k <= SCROLL; k++) {
            const moved = await evaluate(`(() => { const y = scrollY; scrollBy({ top: 800, behavior: "instant" }); return scrollY !== y; })()`);
            if (!moved) { end = true; break; }
            await sleep(1200);  // late content and sticky bars settle
            const more = await capture();
            writeFileSync(join(outDir, "web", `${FILE_OF(site)}.s${k}.png`), Buffer.from(more.data, "base64"));
          }
          // And the bottom, where footers keep their own colors (an endless
          // feed's bottom is wherever it has loaded to).
          if (SCROLL && !end && await evaluate(`(() => { const y = scrollY; scrollTo({ top: document.documentElement.scrollHeight, behavior: "instant" }); return scrollY > y + 400; })()`)) {
            await sleep(1500);
            const last = await capture();
            writeFileSync(join(outDir, "web", `${FILE_OF(site)}.s${k}.png`), Buffer.from(last.data, "base64"));
          }
        }
      }
      })()]);
    } catch (e) { r.status = "error"; r.reason = String(e.message || e).slice(0, 120); }
    clearTimeout(deadline);
    if (HEADED) await strays();
    out.push(r);
    const pct = (v) => (v == null ? "  -" : String(Math.round(v * 100)).padStart(3) + "%");
    console.log(`${String(i + 1).padStart(3)}/${sites.length} ${r.status.padEnd(8)} ${(r.engine || "").padEnd(7)} ${site.padEnd(26)} palette ${pct(r.onPalette)} bright ${pct(r.bright)} text ${pct(r.text)} ${(r.off || []).slice(0, 2).join(", ")}`);
    if (i < sites.length - 1) await sleep(DELAY);
  }
  writeFileSync(join(outDir, "web.json"), JSON.stringify({ date, theme: index.theme.name, omaweb: index.omaweb, results: out }, null, 1) + "\n");
  const counts = {};
  for (const r of out) counts[`${r.engine || "-"}:${r.status}`] = (counts[`${r.engine || "-"}:${r.status}`] || 0) + 1;
  console.log(JSON.stringify(counts));
  ws.close(); chrome.kill(); await sleep(500);
  rmSync(profile, { recursive: true, force: true });
  process.exit(0);
}

if (process.env.AUDIT_FAMILY) {
  const name = process.env.AUDIT_FAMILY;
  const live = name === "vars";
  const css = live ? "" : readFileSync(join(ROOT, "families", `${name}.css`), "utf8");
  const detect = live ? "^--" : css.match(/^@detect (\S+)$/m)[1];
  const famDir = join(outDir, `family-${name}`);
  mkdirSync(famDir, { recursive: true });
  const out = [];
  for (const [i, site] of want.entries()) {
    let r = { site };
    try {
      await send("Page.navigate", { url: URL_OF(site) });
      await waitFor("Page.loadEventFired", 25000);
      await sleep(2500);
      const head = await evaluate(`({ title: document.title, text: (document.body?.innerText || "").slice(0, 600) })`);
      if (BLOCKED.test(head.title) || BLOCKED.test(head.text)) r.status = "blocked";
      else {
        r.detected = await evaluate(`(${DETECT.toString()})(${JSON.stringify(detect)})`);
        r.page = await evaluate(`(${PAGE_MODE.toString()})()`);
        const before = await evaluate(`(${MEASURE.toString()})(${JSON.stringify(JSON.stringify(roles))}, ${index.theme.mode !== "light"})`);
        r.before = { onPalette: before.onPalette, text: before.text };
        if (!r.detected) r.status = "not-detected";
        else {
          let sheet = css;
          if (live) { const v = await evaluate(`(${VARS_REMAP.toString()})(${JSON.stringify(r.page)})`); sheet = v.css; r.remapped = v.n; }
          await evaluate(`(() => { document.documentElement.setAttribute("data-omaweb-page", ${JSON.stringify(r.page)});
            const s = document.createElement("style"); s.id = "omaweb-audit"; s.textContent = ${JSON.stringify(ROLES_CSS + "\n" + sheet)};
            document.documentElement.appendChild(s); })()`);
          await sleep(800);
          const m = await evaluate(`(${MEASURE.toString()})(${JSON.stringify(JSON.stringify(roles))}, ${index.theme.mode !== "light"})`);
          Object.assign(r, { onPalette: m.onPalette, bright: m.bright, text: m.text, off: m.off });
          r.status = m.onPalette >= 0.85 && m.bright < 0.08 && m.text >= 0.6 ? "themed"
            : m.onPalette >= 0.6 && m.bright < 0.25 ? "partial" : "broken";
          const shot = await capture();
          writeFileSync(join(famDir, `${FILE_OF(site)}.png`), Buffer.from(shot.data, "base64"));
        }
      }
    } catch (e) { r.status = "error"; r.reason = String(e.message || e).slice(0, 120); }
    out.push(r);
    const pct = (v) => (v == null ? "  -" : String(Math.round(v * 100)).padStart(3) + "%");
    console.log(`${String(i + 1).padStart(3)}/${want.length} ${r.status.padEnd(12)} ${site.padEnd(26)} ${(r.page || "").padEnd(5)} vars ${String(r.remapped ?? r.detected ?? "-").padStart(3)} before ${pct(r.before?.onPalette)} after ${pct(r.onPalette)} bright ${pct(r.bright)} text ${pct(r.text)} ${(r.off || []).slice(0, 3).join(", ")}`);
    if (i < want.length - 1) await sleep(DELAY);
  }
  writeFileSync(join(outDir, `family-${name}.json`), JSON.stringify({ date, theme: index.theme.name, family: name, results: out }, null, 1) + "\n");
  const counts = {};
  for (const r of out) counts[r.status] = (counts[r.status] || 0) + 1;
  console.log(JSON.stringify(counts));
  ws.close(); chrome.kill(); await sleep(500);
  rmSync(profile, { recursive: true, force: true });
  process.exit(0);
}

const styles = index.styles.filter((s) => !want.length || want.includes(s.id));
const results = [];
for (const [i, style] of styles.entries()) {
  let r;
  try { r = await audit(style); } catch (e) { r = { id: style.id, status: "error", reason: String(e.message || e).slice(0, 200) }; }
  results.push(r);
  const pct = (v) => (v == null ? "  -" : String(Math.round(v * 100)).padStart(3) + "%");
  console.log(`${String(i + 1).padStart(3)}/${styles.length} ${r.status.padEnd(8)} ${style.id.padEnd(28)} palette ${pct(r.onPalette)} bright ${pct(r.bright)} text ${pct(r.text)} hits ${pct(r.hits)} ${r.reason || (r.off || []).slice(0, 3).join(", ")}`);
  if (r.eval !== undefined) console.log("        eval:", JSON.stringify(r.eval));
  if (r.gates?.length && process.env.AUDIT_VERBOSE) console.log(`        missing: ${r.gates.join(" | ")}`);
  if (i < styles.length - 1) await sleep(DELAY);
}

const reportPath = join(outDir, "report.json");
const previous = existsSync(reportPath) ? JSON.parse(readFileSync(reportPath, "utf8")) : { results: [] };
const merged = new Map(previous.results.map((r) => [r.id, r]));
for (const r of results) merged.set(r.id, r);
writeFileSync(reportPath, JSON.stringify({
  date, theme: index.theme.name, mode: index.theme.mode, omaweb: index.omaweb, build: index.build,
  results: [...merged.values()].sort((a, b) => a.id.localeCompare(b.id)),
}, null, 2) + "\n");
const counts = {};
for (const r of merged.values()) counts[r.status] = (counts[r.status] || 0) + 1;
console.log(`\n${reportPath}\n${JSON.stringify(counts)}`);

ws.close();
chrome.kill();
await sleep(500);
rmSync(profile, { recursive: true, force: true });
process.exit(0);
