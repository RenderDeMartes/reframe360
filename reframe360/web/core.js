// Small helpers everything else builds on: talking to the app, making elements, icons, formats.
export const KEY = document.querySelector('meta[name="key"]').content;

export class Trouble extends Error {}

export async function api(name, args = {}, raw = false) {
  let r;
  try {
    r = await fetch("/api/" + name, { method: "POST", headers: { "X-Token": KEY, "Content-Type": "application/json" }, body: JSON.stringify(args) });
  } catch { throw new Trouble("360 Reframer is not running any more. Start it again, then reload this window."); }
  if (r.status === 403) throw new Trouble("360 Reframer was restarted. Reload this window.");
  if (raw && r.ok) return r;
  const d = await r.json();
  if (!r.ok) throw new Trouble(d.error);
  return d;
}

export const link = (what, args = {}) => `/${what}?` + new URLSearchParams({ k: KEY, ...args });

export async function numbers(what, args, Type = Float32Array) {
  const r = await fetch(link(what, args));
  if (!r.ok) throw new Trouble((await r.json()).error);
  return new Type(await r.arrayBuffer());
}

// --- events from the app: on("job", fn), on("clip", fn), on("show", fn), on("link", fn) with true or false
const heard = new Map();
export const on = (kind, fn) => { heard.has(kind) || heard.set(kind, new Set()); heard.get(kind).add(fn); return () => heard.get(kind).delete(fn); };
export const emit = (kind, data) => heard.get(kind)?.forEach(fn => fn(data));
export function listen() {
  const s = new EventSource(link("events"));
  for (const kind of ["job", "clip", "show"]) s.addEventListener(kind, e => emit(kind, JSON.parse(e.data)));
  s.onopen = () => emit("link", true);
  s.onerror = () => emit("link", false);
}

// --- the brand, for what is drawn by hand: colours and typefaces come from app.css ---
const styles = {};
export const style = name => styles[name] ||= getComputedStyle(document.documentElement).getPropertyValue("--" + name).trim();
export const VALUES = () => "600 12px " + style("mono");
export const lettering = document.fonts.load('600 12px "Red Hat Mono"').catch(() => {});      // a canvas does not wait for its typeface by itself

// --- elements ---
// el("button.primary", {onclick, title}, "text", otherElement)
export function el(what, props, ...inside) {
  const [tag, ...classes] = what.split(".");
  const svg = tag.startsWith("svg:");
  const e = svg ? document.createElementNS("http://www.w3.org/2000/svg", tag.slice(4)) : document.createElement(tag || "div");
  if (classes.length) e.setAttribute("class", classes.join(" "));
  if (props && (typeof props !== "object" || props instanceof Node || Array.isArray(props))) { inside.unshift(props); props = null; }
  for (const [k, v] of Object.entries(props || {})) {
    if (k.startsWith("aria-")) { v != null && e.setAttribute(k, v); continue; }      // these say "true" or "false" in words
    if (v == null || v === false) continue;
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k === "style" && typeof v === "object") for (const [a, b] of Object.entries(v)) e.style.setProperty(a, b);
    else if (k === "data") Object.assign(e.dataset, v);
    else if (!svg && k in e && k !== "list" && k !== "form") e[k] = v;
    else e.setAttribute(k, v === true ? "" : v);
  }
  e.append(...inside.flat().filter(x => x != null && x !== false));
  return e;
}

const PATHS = {
  play: '<path d="M6.5 4.2v11.6l9-5.8z" fill="currentColor"/>', pause: '<path d="M6 4.5h2.6v11H6zM11.4 4.5H14v11h-2.6z" fill="currentColor" stroke="none"/>',
  back: '<path d="M12 4.5L6.5 10l5.5 5.5"/>', close: '<path d="M5 5l10 10M15 5L5 15"/>', more: '<path d="M4.5 10h.01M10 10h.01M15.5 10h.01" stroke-width="2.6"/>',
  undo: '<path d="M7 5L3.5 8.5 7 12M4 8.5h7.5a4.5 4.5 0 010 9H8"/>', redo: '<path d="M13 5l3.5 3.5L13 12M16 8.5H8.500a4.5 4.5 0 000 9H12"/>',
  split: '<path d="M10 3v14M7 6L4 10l3 4M13 6l3 4-3 4"/>', bin: '<path d="M4 6h12M8 6V4h4v2M5.500 6l.8 10h7.400l.8-10M8.500 9v4.500M11.500 9v4.500"/>',
  key: '<path d="M10 4l6 6-6 6-6-6z"/>', plus: '<path d="M10 4.500v11M4.500 10h11"/>', check: '<path d="M4.500 10.500l3.600 3.600L15.500 6"/>',
  folder: '<path d="M2.500 5.500h5l2 2h8v8h-15z"/>', film: '<path d="M3 4.500h14v11H3zM6.500 4.500v11M13.500 4.500v11M3 8.200h3.500M3 11.800h3.500M13.500 8.200H17M13.500 11.800H17"/>',
  export: '<path d="M10 3v9M6.500 6L10 2.800 13.500 6M4 11v5.500h12V11"/>', person: '<path d="M10 10a3.200 3.200 0 100-6.400A3.200 3.200 0 0010 10zM4 17c.4-3.300 2.800-5 6-5s5.600 1.700 6 5"/>',
  pin: '<path d="M10 17.500s5.200-4.800 5.200-9a5.200 5.200 0 10-10.400 0c0 4.200 5.200 9 5.200 9z"/><circle cx="10" cy="8.500" r="1.800"/>',
  target: '<circle cx="10" cy="10" r="5.500"/><path d="M10 2v4M10 14v4M2 10h4M14 10h4"/>', words: '<path d="M4 5.500h12M4 9h9M4 12.500h12M4 16h6"/>',
  spark: '<path d="M10 2.500l1.700 5.800 5.800 1.700-5.800 1.700L10 17.500l-1.700-5.800L2.500 10l5.800-1.700z"/>', wand: '<path d="M4 16L13 7M11.500 5.500l3 3M15.500 2.500v3M14 4h3M6 3.500v2.500M4.800 4.700h2.500M16 11v2.500M14.800 12.200h2.500"/>',
  sun: '<circle cx="10" cy="10" r="3.200"/><path d="M10 2.500v2M10 15.500v2M2.500 10h2M15.500 10h2M4.700 4.700l1.400 1.400M13.900 13.900l1.400 1.400M15.300 4.700l-1.400 1.400M6.100 13.900l-1.400 1.400"/>',
  sound: '<path d="M4 8v4h2.500L10 15V5L6.500 8zM12.800 7.500a3.500 3.500 0 010 5M15 5.500a6.500 6.500 0 010 9"/>', mute: '<path d="M4 8v4h2.500L10 15V5L6.500 8zM13 8l4 4M17 8l-4 4"/>',
  map: '<path d="M2.500 6.500c5-2 10-2 15 0v7c-5 2-10 2-15 0zM10 5v10M6 5.400v9.200M14 5.400v9.200"/>', camera: '<path d="M3 6.500h3l1.300-2h5.400l1.300 2h3v9H3z"/><circle cx="10" cy="11" r="2.800"/>',
  captions: '<path d="M3 4.500h14v11H3zM6 9.500h3.500M11 9.500h3M6 12.200h2M9.500 12.200H14"/>', stop: '<path d="M5.500 5.500h9v9h-9z"/>', gear: '<circle cx="10" cy="10" r="2.500"/><path d="M10 3v2M10 15v2M3 10h2M15 10h2M5 5l1.500 1.500M13.500 13.500L15 15M15 5l-1.500 1.500M6.500 13.500L5 15"/>',
  link: '<path d="M8.500 11.500a3 3 0 004.300 0l2.700-2.700a3 3 0 00-4.300-4.300l-1 1M11.500 8.500a3 3 0 00-4.300 0l-2.700 2.700a3 3 0 004.300 4.300l1-1"/>', keyboard: '<path d="M2.500 5.500h15v9h-15zM5.500 8.500h.01M8.500 8.500h.01M11.500 8.500h.01M14.500 8.500h.01M6.500 11.500h7"/>',
  fit: '<path d="M3 7V4h3M17 7V4h-3M3 13v3h3M17 13v3h-3M6.500 10h7"/>', cut: '<circle cx="5.500" cy="14.500" r="2"/><circle cx="14.500" cy="14.500" r="2"/><path d="M6.800 13L14 3.500M13.200 13L6 3.500"/>', speed: '<path d="M4 14.500a7 7 0 1112 0M10 11.500l3-4"/>',
  photo: '<path d="M3 4.500h14v11H3zM3 13l4-4 3.500 3.500 2.500-2.500 4 4"/>', send: '<path d="M3.500 10L16.500 4l-4 12.500-3-5z"/>', copy: '<path d="M7 7V3.500h9.500V13H13M3.500 7H13v9.500H3.500z"/>', eye: '<path d="M2 10s3-5 8-5 8 5 8 5-3 5-8 5-8-5-8-5z"/><circle cx="10" cy="10" r="2.200"/>',
};
export const icon = name => { const s = el("svg:svg.i", { viewBox: "0 0 20 20", "aria-hidden": "true" }); s.innerHTML = PATHS[name] || ""; return s; };

// button("Label", fn, {icon, cls, title}); without a label the title is read out instead
export function button(label, fn, { icon: i, cls = "", title, ...more } = {}) {
  return el("button" + (cls ? "." + cls.split(" ").join(".") : "") + (label ? "" : ".square"), { type: "button", title: title || null, "aria-label": label ? null : title, ...more,
    onclick: async e => { try { await fn(e); } catch (x) { say(x.message, "bad"); } } }, i && icon(i), label && el("span", label));
}

// --- short messages at the bottom ---
let shelf;
export function say(text, kind = "", action) {
  text = text[0].toUpperCase() + text.slice(1);
  shelf ||= document.body.appendChild(el("div.toasts", { role: "status", "aria-live": "polite" }));
  const t = el("div.toast" + (kind ? "." + kind : ""), el("span", text), action && button(action[0], () => { t.remove(); return action[1](); }, { cls: "quiet" }), button("", () => t.remove(), { icon: "close", title: "Close", cls: "quiet" }));
  shelf.append(t);
  while (shelf.children.length > 4) shelf.firstChild.remove();
  setTimeout(() => t.remove(), kind === "bad" ? 12000 : action ? 9000 : 4500);
  return t;
}

export function dialog(title, ...inside) {
  const d = el("dialog", { "aria-label": title }, el("header", el("h2", title), button("", () => d.close(), { icon: "close", title: "Close", cls: "quiet" })), ...inside);
  d.addEventListener("close", () => d.remove());
  d.addEventListener("pointerdown", e => { if (e.target === d) d.close(); });
  document.body.append(d);
  d.showModal();
  return d;
}

// a menu next to a button or at a point; items: [label, fn, icon, hint] or null for a line
export function menu(at, items) {
  document.querySelector(".menu")?.remove();
  const m = el("div.menu", { role: "menu" }, items.filter(x => x !== undefined && x !== false).map(x => x ? el("button", { type: "button", role: "menuitem", disabled: !x[1], onclick: async () => { m.remove(); try { await x[1](); } catch (e) { say(e.message, "bad"); } } }, x[2] && icon(x[2]), el("span", x[0]), x[3] && el("kbd", x[3])) : el("hr")));
  document.body.append(m);
  const r = at instanceof Element ? at.getBoundingClientRect() : { left: at.x, right: at.x, bottom: at.y, top: at.y }, w = m.offsetWidth, h = m.offsetHeight;
  m.style.left = Math.max(8, Math.min(r.left, innerWidth - w - 8)) + "px";
  m.style.top = (r.bottom + 6 + h > innerHeight ? Math.max(8, r.top - h - 6) : r.bottom + 6) + "px";
  m.querySelector("button:not(:disabled)")?.focus();
  const off = e => {                                    // a click beside the menu only closes it
    const open = m.isConnected; if (open && (e.type === "keydown" ? e.key !== "Escape" : m.contains(e.target))) return;
    m.remove(); removeEventListener("pointerdown", off, true); removeEventListener("keydown", off, true); if (open) e.stopPropagation();
  };
  addEventListener("pointerdown", off, true);
  addEventListener("keydown", off, true);
  m.addEventListener("keydown", e => { const b = [...m.querySelectorAll("button:not(:disabled)")], i = b.indexOf(document.activeElement), d = { ArrowDown: 1, ArrowUp: -1 }[e.key]; if (d) { e.preventDefault(); b[(i + d + b.length) % b.length].focus(); } });
  return m;
}

// --- numbers and names ---
export const clamp = (x, a, b) => Math.min(Math.max(x, a), b);
export const wrap = a => ((a + 180) % 360 + 360) % 360 - 180;
export const clock = (s, fine) => { const m = Math.floor(s / 60), r = s - m * 60; return `${m}:${fine ? r.toFixed(fine === true ? 1 : fine).padStart((fine === true ? 1 : fine) + 3, "0") : String(Math.floor(r)).padStart(2, "0")}`; };
export const size = mb => mb >= 1000 ? (mb / 1000).toFixed(1) + " GB" : mb + " MB";
export const many = (n, one, more = one + "s") => `${n} ${n === 1 ? one : more}`;
export const base = p => p.split(/[\\/]/).pop();
export function when(iso, name = "") {
  if (!iso) return { day: "Other clips", time: name, both: name };
  const d = new Date(iso), day = d.toLocaleDateString("en", { weekday: "long", month: "long", day: "numeric", year: "numeric" }), time = d.toLocaleTimeString("en", { hour: "numeric", minute: "2-digit" });
  return { day, time, both: d.toLocaleDateString("en", { month: "long", day: "numeric" }) + ", " + time };
}
export const latest = fn => { let busy = false, next = null; return async (...a) => { next = a; if (busy) return; busy = true; try { while (next) { const now = next; next = null; await fn(...now); } } finally { busy = false; } }; };
export const later = (fn, ms) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };
