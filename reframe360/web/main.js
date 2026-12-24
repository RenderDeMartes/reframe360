// Puts the pages together: first start, library, studio. Keeps the list of running work and the line to the app.
import { api, base, button, clock, el, icon, listen, on, say, when } from "./core.js";
import { connectDialog, playDialog, settingsDialog } from "./panels.js";
import { Hello } from "./hello.js";
import { Library } from "./library.js";
import { Studio } from "./studio.js";

class App {
  constructor() {
    this.root = document.getElementById("app"); this.jobs = new Map(); this.bar = el("header.top"); this.busy = el("button.quiet.busy", { type: "button", title: "What is running", onclick: () => this.work() }); this.busy.hidden = true;
    this.root.append(this.bar);
    on("job", ({ job }) => { job.gone ? this.jobs.delete(job.id) : this.jobs.set(job.id, job); this.working(job); });
    on("show", ({ path, t, note }) => { if (this.page?.path === path) this.page.seek(t ?? this.page.t); else { this.at = t; this.go(path); } if (note) say(note); });
    on("link", ok => { if (!ok) { this.offline ||= setTimeout(() => { this.gone ||= document.body.appendChild(el("div.off", { role: "alert" }, "360 Reframer is not running any more. Start it again and this window goes on.")); }, 1500); } else { clearTimeout(this.offline); this.offline = null; if (this.gone) location.reload(); this.catchUp(); } });
    addEventListener("hashchange", () => this.route());
    addEventListener("dragover", e => e.preventDefault()); addEventListener("drop", e => e.preventDefault());
    listen(); this.route();
  }
  async catchUp() { for (const j of (await api("work")).jobs) this.jobs.set(j.id, j); this.working(); }
  go(path) { location.hash = path ? "clip=" + encodeURIComponent(path) : ""; }
  trouble(e) { console.error(e); say(e.message, "bad"); }

  async route() {
    const path = new URLSearchParams(location.hash.slice(1)).get("clip"), t = this.at; this.at = null;
    try {
      if (path) { const s = new Studio(this, path); this.show(s, "studio"); this.top([el("div.title", el("h1", base(path)))]); await s.open(t); }
      else { this.lib = new Library(this); const d = await this.lib.load().catch(e => { say(e.message, "bad"); return { folder: "" }; }); if (d.folder) this.show(this.lib, "library"); else this.show(new Hello(this), "hello"); this.home(); }
    } catch (e) { this.trouble(e); if (path && !this.page?.info) this.go(""); }
  }
  async folder(path) { const l = new Library(this); await l.load(path); this.lib = l; this.show(l, "library"); this.home(); document.querySelectorAll(".toast.bad").forEach(x => x.remove()); }
  show(page, name) { this.page?.close(); this.page?.root.remove(); this.page = page; this.name = name; this.root.append(page.root); document.querySelectorAll("dialog, .menu").forEach(x => x.remove()); }
  home() { this.top([], [], [button("Connect Claude", () => connectDialog(), { icon: "link", cls: "quiet" }), button("", () => settingsDialog(), { icon: "gear", cls: "quiet", title: "Settings" })]); document.title = "360 Reframer"; }
  top(left = [], middle = [], right = []) {
    const logo = el("button.logo", { type: "button", title: this.name === "studio" ? "Back to your clips" : "360 Reframer", onclick: () => this.go("") }, this.name === "studio" && icon("back"), el("picture", this.name === "studio" && el("source", { media: "(max-width: 1240px)", srcset: "/web/symbol.svg" }), el("img", { src: "/web/logo-line.svg", alt: "360 Reframer" })));
    this.bar.replaceChildren(logo, ...left, el("div.gap"), ...middle, el("div.gap"), this.busy, ...right);
  }

  // --- running work ---
  get live() { return [...this.jobs.values()].filter(j => ["working", "queued"].includes(j.state)); }
  working(j) {
    const live = this.live, now = live.filter(x => x.state === "working"), p = now.length ? now.reduce((a, x) => a + x.progress, 0) / now.length : 0;
    this.busy.hidden = !this.jobs.size;
    this.busy.title = live.length ? "What is running" : "Everything is finished"; this.busy.classList.toggle("square", !live.length);
    this.busy.replaceChildren(...(live.length ? [el("i.ring", { style: { "--p": p * 100 + "%" } }), el("span", `${live.length} running`)] : [icon("check")]));
    if (j?.ended && j.kind === "export" && !this.told?.has(j.id)) { (this.told ||= new Set()).add(j.id); if (j.state === "done") say(`Finished ${base(j.result.out)}`, "", ["Play", () => playDialog([j.result.out], this.nameOf(j.path))]); else if (j.state === "failed" && this.name !== "studio") say("The video could not be made: " + j.error, "bad"); }
    if (this.list?.isConnected) this.fill();
  }
  nameOf(path) { const n = base(path).replace(/\.\w+$/, ""), m = n.match(/_(\d{4})(\d\d)(\d\d)_(\d\d)(\d\d)(\d\d)_/); return m ? when(`${m[1]}-${m[2]}-${m[3]}T${m[4]}:${m[5]}:${m[6]}`, n).both : n; }
  work() {
    if (this.list?.isConnected) return this.list.remove();
    this.list = el("div.menu.work"); document.body.append(this.list); this.fill();
    const r = this.busy.getBoundingClientRect(); this.list.style.top = r.bottom + 6 + "px"; this.list.style.left = Math.max(8, Math.min(r.right - 380, innerWidth - 392)) + "px";
    const off = e => { if (!this.list.contains(e.target) && !this.busy.contains(e.target)) { this.list.remove(); removeEventListener("pointerdown", off, true); } }; addEventListener("pointerdown", off, true);
  }
  fill() {
    const rank = { working: 0, queued: 1 }, all = [...this.jobs.values()].filter(j => j.kind !== "prepare" || !j.ended).sort((a, b) => (rank[a.state] ?? 2) - (rank[b.state] ?? 2) || b.id - a.id).slice(0, 30);
    const left = j => { const s = Date.now() / 1000 - j.made; return j.state === "working" && j.progress > .08 && s > 4 ? `, about ${clock(s / j.progress * (1 - j.progress))} left` : ""; };
    this.list.replaceChildren(el("ul", all.length ? all.map(j => el("li", el("div.line", el("b", `${j.title}, ${this.nameOf(j.path)}`), j.state === "done" && j.result?.out && button("Play", () => { this.list.remove(); playDialog([j.result.out], this.nameOf(j.path)); }), j.state === "done" && j.result?.out && button("Show file", () => api("reveal", { path: j.result.out })), !j.ended && button("Stop", () => api("stop", { id: j.id }))),
      j.state === "working" && el("div.bar", el("i", { style: { "--p": j.progress * 100 + "%" } })), el("small" + (j.state === "failed" ? ".bad" : ""), j.state === "working" ? (j.note || Math.round(j.progress * 100) + "%") + left(j) : { queued: "Waiting", done: "Done", stopped: "Stopped", failed: j.error }[j.state]))) : el("li", el("small", "Nothing is running."))),
      ...(all.some(j => j.ended) ? [el("button", { type: "button", onclick: async () => { await api("clear"); for (const [k, j] of this.jobs) if (j.ended) this.jobs.delete(k); this.list.remove(); this.working(); } }, "Clear finished")] : []));
  }
}
globalThis.reframe = new App();
