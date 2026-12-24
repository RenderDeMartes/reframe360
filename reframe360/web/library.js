// The first page: a folder of clips, what was made of them, and everything that can be done with several at once.
import { api, button, clock, dialog, el, icon, later, link, many, menu, on, say, size, when } from "./core.js";
import { askDialog, autoDialog, playDialog } from "./panels.js";

// Pictures of clips are made one after the other, the ones in sight first.
const waiting = []; let running = 0;
const sight = new IntersectionObserver(list => { for (const x of list) if (x.isIntersecting) { sight.unobserve(x.target); waiting.push(x.target); next(); } }, { rootMargin: "300px" });
async function next() {
  while (running < 3 && waiting.length) {
    const pane = waiting.shift(); if (!pane.isConnected) continue;
    running++;
    api("thumb", { path: pane.path }).then(d => { pane.style.backgroundImage = `url(${link("thumb/" + d.id + ".jpg")})`; pane.classList.add("has"); pane.done(d); }, () => { pane.classList.add("lost"); }).finally(() => { running--; next(); });
  }
}
function pane(path, done, ...inside) { const p = el("div.pane", ...inside); p.path = path; p.done = done; sight.observe(p); return p; }

export class Library {
  constructor(app) {
    this.app = app; this.chosen = new Set(); this.filter = "all"; this.root = el("main.lib"); this.cards = new Map();
    this.off = [on("job", e => this.job(e.job))]; this.again = later(() => this.load(this.folder), 400);
  }
  close() { this.off.forEach(f => f()); sight.disconnect(); }
  async load(folder) {
    const d = await api("library", folder ? { folder } : {});
    this.folder = d.folder; this.data = d; for (const p of this.chosen) if (!d.clips.some(c => c.path === p)) this.chosen.delete(p);
    this.render(); return d;
  }
  render() {
    const { clips, folders, folder, recent, up } = this.data, made = clips.filter(c => c.videos.length), rest = clips.filter(c => !c.videos.length), shown = { all: clips, todo: rest, done: made }[this.filter], days = new Map();
    for (const c of shown) { const { day } = when(c.when, c.name); days.has(day) || days.set(day, []); days.get(day).push(c); }
    const at = this.root.scrollTop, films = clips.flatMap(c => c.videos.map(v => [c, v])).reverse(); this.cards.clear();
    const tabs = el("div.pick", { role: "group", "aria-label": "Which clips" }, [["all", "All", clips.length], ["todo", "To do", rest.length], ["done", "With videos", made.length]].map(([v, t, n]) => { const b = button(t, () => { this.filter = v; this.render(); }); b.append(el("span.num", n)); b.setAttribute("aria-pressed", v === this.filter); return b; }));
    this.root.replaceChildren(el("div.wrap" + (this.chosen.size ? ".choosing" : ""),
      el("header.head", el("div", el("h1", folder.split(/[\\/]/).filter(Boolean).slice(-2).join(" / ")), el("p", clips.length ? `${many(clips.length, "clip")}, ${size(clips.reduce((a, c) => a + c.mb, 0))}` : "No 360 clips in this folder")),
        el("div", { style: { display: "flex", gap: "8px", "align-items": "center", "flex-wrap": "wrap" } }, clips.length > 0 && tabs, button("Open folder", async () => { const d = await api("pick"); if (d.folder) this.load(d.folder); }, { icon: "folder", cls: clips.length + folders.length ? "" : "go" }), button("", e => menu(e.currentTarget, [...recent.filter(r => r !== folder).map(r => [r, () => this.load(r), "folder"]), recent.length > 1 && null, ["The folder above", () => this.load(up), "back"], ["Paste a path", () => this.paste(), "words"]].filter(x => x !== false)), { icon: "more", title: "Other folders" }))),
      folders.length > 0 && el("nav.places", { "aria-label": "Folders" }, folders.map(f => button(f.name, () => this.load(f.path), { icon: "folder" })).map((b, i) => { if (folders[i].clips) b.append(el("span.num", folders[i].clips)); return b; })),
      films.length > 0 && this.filter !== "todo" && el("section", el("div.day", el("h2", "Finished videos"), el("span", films.length)), el("div.shelf", films.slice(0, 40).map(([c, v]) => { const len = el("span.len", { hidden: true }), p = pane(v, d => { len.textContent = clock(d.seconds); len.hidden = !d.seconds; }, len); p.classList.add("still"); return el("button", { type: "button", onclick: () => playDialog([...c.others.filter(x => !/\.srt$/.test(x)), ...c.videos.filter(x => x !== v), v], when(c.when, c.name).both) }, p, el("p", when(c.when, c.name).both)); }))),
      ...[...days].map(([day, list]) => el("section", el("div.day", el("h2", day), el("span", many(list.length, "clip")), button("Select all", () => { const all = list.every(c => this.chosen.has(c.path)); for (const c of list) all ? this.chosen.delete(c.path) : this.chosen.add(c.path); this.render(); }, { cls: "quiet" })), el("div.grid", list.map(c => this.card(c))))),
      !shown.length && !folders.length && el("div.none", el("h2", clips.length ? "Nothing here" : "No 360 clips here"), el("p", clips.length ? "Choose another filter above." : "Open the folder where your .insv files are."))));
    this.root.scrollTop = at; this.bar();
    for (const j of this.app.jobs.values()) this.job(j, true);
  }
  card(c) {
    const w = when(c.when, c.name), len = el("span.len", { hidden: true }), state = el("span.state", { hidden: true }), way = el("div.way", el("i")), bar = el("div.bar", { hidden: true }, el("i"));
    const p = pane(c.path, d => {                       // the picture goes all the way round: moving the mouse looks around
      len.textContent = c.photo ? "Photo" : clock(d.seconds); len.hidden = false;
      const rest = d.yaw ?? 0, turn = yaw => { const h = p.clientHeight, all = h * 5; p.style.backgroundPositionX = p.clientWidth / 2 - (yaw + 180) / 360 * all + "px"; way.firstChild.style.left = ((yaw + 180) / 360 % 1 + 1) % 1 * 100 + "%"; };
      p.turn = () => turn(rest); turn(rest);
      p.addEventListener("pointermove", e => { const r = p.getBoundingClientRect(); turn(rest + ((e.clientX - r.left) / r.width - .5) * 360); }); p.addEventListener("pointerleave", () => turn(rest));
    }, len, state, way, bar);
    const tick = el("input.tick", { type: "checkbox", checked: this.chosen.has(c.path), "aria-label": "Select " + w.both, onclick: e => { const all = [...this.cards.keys()], i = all.indexOf(c.path), j = all.indexOf(this.last), on = tick.checked; for (const k of e.shiftKey && j >= 0 ? all.slice(Math.min(i, j), Math.max(i, j) + 1) : [c.path]) { on ? this.chosen.add(k) : this.chosen.delete(k); this.cards.get(k).tick.checked = on; } this.last = c.path; this.bar(); } });
    const face = el("button.face", { type: "button", onclick: () => this.chosen.size ? tick.click() : this.app.go(c.path), title: c.name }, p, el("div.info", el("b", w.time), el("span", `${c.name.split("_").at(-1)}, ${size(c.mb)}`)));
    const root = el("article.clip", { oncontextmenu: e => { e.preventDefault(); menu({ x: e.clientX, y: e.clientY }, [["Open", () => this.app.go(c.path), "film"], ["Auto edit", () => autoDialog([c.path]), "wand"], ["Let Claude edit it", () => askDialog([c.path]), "spark"], c.plan && ["Export the edit", () => api("export", { path: c.path }), "export"], c.videos.length > 0 && ["Play the video", () => playDialog(c.videos, w.both), "play"]].filter(Boolean)); } }, tick, face);
    this.cards.set(c.path, { tick, state, bar, c, root }); this.mark(c.path); return root;
  }
  mark(path) {                                          // the small label on a card
    const k = this.cards.get(path); if (!k) return;
    const live = [...this.app.jobs.values()].filter(j => j.path === path && ["working", "queued"].includes(j.state) && j.kind !== "prepare").at(-1), { state, bar, c } = k;
    state.className = "state" + (live ? " live" : c.videos.length ? " done" : ""); state.hidden = !live && !c.videos.length && !c.plan;
    state.textContent = live ? (live.state === "queued" ? "Waiting" : live.title) : c.videos.length ? (c.videos.length > 1 ? `${c.videos.length} videos` : "Video ready") : "Edited";
    bar.hidden = !live || live.state !== "working"; if (live) bar.firstChild.style.setProperty("--p", live.progress * 100 + "%");
  }
  job(j, quiet) { this.mark(j.path); if (!quiet && j.ended && j.state === "done" && ["export", "auto", "claude"].includes(j.kind)) this.again(); }
  bar() {
    this.root.querySelector(".chosen")?.remove(); const list = [...this.chosen], n = list.length; this.root.firstChild?.classList.toggle("choosing", n > 0); if (!n) return;
    const done = () => { this.chosen.clear(); this.render(); }, edited = list.filter(p => this.cards.get(p)?.c.plan);
    this.root.append(el("div.chosen", el("b", many(n, "clip") + " selected"), button("Auto edit", () => { autoDialog(list); done(); }, { icon: "wand", cls: "go" }), button("Ask Claude", () => { askDialog(list); done(); }, { icon: "spark" }), edited.length > 0 && button(`Export ${edited.length < n ? edited.length + " edited" : ""}`.trim(), async () => { for (const path of edited) await api("export", { path }); say(`${many(edited.length, "video")} in the queue`); done(); }, { icon: "export" }), button("", done, { icon: "close", cls: "quiet", title: "Select nothing" })));
  }
  paste() {
    const box = el("input", { type: "text", value: this.folder, "aria-label": "Folder", spellcheck: false });
    const d = dialog("Folder with your clips", el("form.body", { onsubmit: async e => { e.preventDefault(); try { await this.load(box.value); d.close(); } catch (x) { say(x.message, "bad"); } } }, box, el("div.foot", button("Open", null, { cls: "go", type: "submit" })))); box.select();
  }
}
