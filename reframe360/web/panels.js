// The left side (people, words, Claude) and the dialogs.
import { api, base, button, clock, dialog, el, icon, link, many, menu, say } from "./core.js";
import { choice, slider, toggle } from "./inspector.js";

const IDEAS = ["Edit this clip", "Show the things I talk about", "Make it calmer, with fewer moves", "The best 30 seconds, for a Short"];

export class Panels {
  constructor(studio) {
    this.s = studio; this.tab = "people";
    this.tabs = choice([["people", "People"], ["words", "Words"], ["claude", "Claude"]], () => this.tab, v => { this.tab = v; this.render(); this.in.scrollTop = 0; }, "Side panel");
    this.in = el("div.in"); this.root = el("aside.side.left", { "aria-label": "People, words and Claude" }, this.tabs, this.in);
  }
  render() {
    if (!this.s.info) return;
    this.lines = null; this.steps = null;
    if (this.tab === "claude") { if (!this.talk) this.makeTalk(); this.in.hidden = true; if (!this.talk.isConnected) this.root.append(this.talk); this.chat(); return; }
    this.talk?.remove(); this.in.hidden = false;
    this.in.replaceChildren(...(this.tab === "people" ? this.people() : this.words()).filter(Boolean));
    this.moved(this.s.t);
  }

  // --- people and things ---
  people() {
    const S = this.s, pic = p => p ? el("img", { src: "data:image/jpeg;base64," + p, alt: "" }) : el("img", { alt: "" }), known = new Map((S.people || []).map(p => [p.id, p]));
    const seen = t => (t.last_s - t.first_s > S.info.seconds * .95 ? "whole clip" : `${clock(t.first_s)} to ${clock(t.last_s)}`) + (t.seen < .9 ? ", lost at times" : ""), rest = (S.people || []).filter(p => !S.tracks.some(t => t.id === p.id));
    if (S.people && !this.kinds) api("seen", { path: S.path }).then(d => { this.kinds = d; if (this.tab === "people") this.render(); });
    const things = Object.entries(this.kinds || {}).filter(([n]) => n !== "person").slice(0, 12), look = (yaw, pitch, fov) => S.view.look({ ...S.view.solved(), ...(Math.abs(S.view.solved().pitch) > 70 && { distance: .8, straight: .5 }), yaw, pitch: Math.max(-60, Math.min(60, pitch)), fov: Math.min(100, Math.max(50, fov)), roll: 0 });
    if (S.info.photo) return [
      el("div.sec", el("h3", "People in this photo"), !S.people ? el("p.note", "Still looking") : S.people.length ? el("ul.folk", S.people.map(p => el("li", pic(p.picture), el("div", el("b", p.name)), button("Look", () => { const [, yaw, pitch, , h] = p.seeds[0]; look(yaw, pitch, h * 1.7); }, { title: "Turns the picture to them" })))) : el("p.note", "Nobody was seen in this photo.")),
      things.length > 0 && el("div.sec", el("h3", "Things"), el("div.chips", things.map(([name, o]) => button(name[0].toUpperCase() + name.slice(1), () => look(o.yaw, o.pitch, o.size * 2.4)))))];
    return [
      el("div.sec", el("h3", "Followed"),
        S.tracks.length ? el("ul.folk", S.tracks.map(t => el("li.mine", pic(t.picture || known.get(t.id)?.picture), el("div", el("b", t.name), el("small", seen(t))), el("div.ends2", button("Use", () => S.aimAt(t.id), { title: "The shot under the playhead follows " + t.name }), button("", e => this.trackMenu(e.currentTarget, t), { icon: "more", cls: "quiet", title: "More" })))))
          : el("p.note", S.people ? "Nobody yet. Choose somebody below, or click on anything in the picture." : "The person holding the camera appears here in a moment.")),
      el("div.sec", el("h3", "People in this clip"),
        !S.people ? el("p.note", "Still looking") : rest.length ? el("ul.folk", rest.map(p => el("li", pic(p.picture), el("div", el("b", p.name), el("small", `${clock(p.first_s)} to ${clock(p.last_s)}`)), button("Follow", () => S.follow({ person: p.id, name: p.name }), { title: "Follow through the whole clip" })))) : el("p.note", S.tracks.length ? "Everybody is followed already." : "Nobody was seen in this clip.")),
      things.length > 0 && el("div.sec", el("h3", "Things"), el("div.chips", things.map(([name, o]) => button(name[0].toUpperCase() + name.slice(1), async () => { S.seek(o.best_s); await S.needThings(); look(o.yaw, o.pitch, o.size * 2.4); S.view.picking = true; S.view.dirty(); S.looked(); }, { title: `Seen for ${Math.round(o.seconds)} seconds. Shows the clearest view.` })))),
      button("Follow something else", () => S.view.pick(true), { icon: "target", title: "Click on it in the picture (F)" })];
  }
  trackMenu(at, t) {
    const S = this.s;
    menu(at, [["Follow in every shot", () => S.change({ ...S.plan, shots: S.plan.shots.map(s => { const { fill, keys, to, ...x } = s; return { ...x, aim: "track", track: t.id, yaw: 0, pitch: 0 }; }) }), "target"],
      ["Rename", () => { const box = el("input", { type: "text", value: t.name, maxLength: 40, "aria-label": "Name" }), d = dialog("Rename", el("form.body", { onsubmit: async e => { e.preventDefault(); d.close(); if (box.value.trim()) { await api("rename", { path: S.path, id: t.id, name: box.value.trim() }); S.refresh(); } } }, box, el("div.foot", button("Rename", null, { cls: "go", type: "submit" })))); box.select(); }, "words"],
      ["Stop following", async () => { S.view.steady = true; await S.edit("forget", { id: t.id }); S.refresh(); }, "bin"]]);
  }

  // --- words ---
  words() {
    const S = this.s, all = S.transcript;
    if (!S.info.audio) return [el("p.note", "This clip has no sound.")];
    if (!all) return [el("p.note", "What is said in the clip appears here, with its times."), button("Listen now", () => api("transcript", { path: S.path }), { icon: "words" })];
    if (!all.length) return [el("p.note", "Nobody speaks in this clip.")];
    this.lines = all;
    this.list = el("ul.say", all.map((s, i) => el("li", { onclick: e => { if (!e.target.closest("button")) S.seek(s.start); } }, el("span.num", clock(s.start)), el("p", s.text), button("Leave out", () => S.edit("skip", { a: this.from(i), b: this.to(i), out: !this.out(s) }), { cls: "quiet" }))));
    return [el("div.sec", el("div.ends", button("Cut pauses", () => this.pauses(), { icon: "cut", title: "Leaves out every pause longer than a second and a half" }), button("Subtitles", async () => { const d = await api("captions", { path: S.path }); say(`Saved ${base(d.out)}`, "", ["Show file", () => api("reveal", { path: d.out })]); }, { icon: "captions", title: "Saves an .srt file that fits the finished video" }))), this.list];
  }
  from(i) { const a = this.lines[i], b = this.lines[i - 1]; return Math.max(0, b ? Math.max(b.end, a.start - .15) : a.start - .15); }
  to(i) { const a = this.lines[i], b = this.lines[i + 1]; return Math.min(this.s.info.seconds, b ? Math.min(b.start - .1, a.end + .15) : a.end + .15); }
  out(s) { return !!this.s.plan.shots[this.s.at((s.start + s.end) / 2)].skip; }
  async pauses() {
    const S = this.s, talk = S.transcript, gaps = [[0, talk[0].start], ...talk.map((s, i) => [s.end, talk[i + 1]?.start ?? S.info.seconds])].map(([a, b], i, all) => [i ? a + .35 : a, i < all.length - 1 ? b - .25 : b]).filter(([a, b]) => b - a > 1);
    if (!gaps.length) return say("There are no long pauses.");
    let plan = S.plan; for (const [a, b] of gaps) ({ plan } = await api("skip", { path: S.path, plan, a, b }));
    S.change(plan); say(`${many(gaps.length, "pause")} left out`, "", ["Undo", () => S.undo()]);
  }
  moved(t) {
    if (!this.lines || !this.list?.isConnected) return;
    const at = this.lines.findIndex(s => s.start <= t + .05 && t < s.end + .1);
    [...this.list.children].forEach((li, i) => { const out = this.out(this.lines[i]); li.classList.toggle("out", out); li.lastChild.lastChild.textContent = out ? "Take back" : "Leave out"; if (li.classList.toggle("now", i === at) && at !== this.line) { this.line = at; if (this.s.view.reel.playing) li.scrollIntoView({ block: "nearest" }); } });
  }

  // --- Claude ---
  makeTalk() {
    const box = el("textarea", { placeholder: "Tell Claude how to edit this clip", rows: 3, "aria-label": "Message to Claude", onkeydown: e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); form.requestSubmit(); } } });
    const form = el("form", { onsubmit: e => { e.preventDefault(); this.ask(box.value); box.value = ""; } }, box, el("div.foot", el("span", "Uses your own Claude plan"), this.send = button("Send", null, { type: "submit", icon: "send", title: "Send to Claude (Enter)" })));
    this.log = el("ul"); this.talk = el("div.talk", this.log, form);
    api("claude").then(d => { this.claude = d; this.chat(); });
  }
  async ask(text) { try { await api("ask", { path: this.s.path, text }); } catch (e) { say(e.message, "bad"); } }
  job(j) { if (j.kind === "claude" && this.tab === "claude") this.chat(); if (j.kind === "people" || j.kind === "prepare") this.kinds ??= null; }
  chat() {
    const S = this.s, now = [...S.app.jobs.values()].filter(j => j.kind === "claude" && j.path === S.path), live = now.find(j => ["working", "queued"].includes(j.state)), last = now.at(-1);
    const down = this.log.scrollHeight - this.log.scrollTop - this.log.clientHeight < 60;
    this.log.replaceChildren(...S.chat.map(m => el("li." + (m.who === "you" ? "you" : "it"), m.text)),
      ...(live ? [el("li.doing", live.state === "queued" ? "Waiting for another clip to finish" : live.note || "Starting", el("div.bar", el("i", { style: { "--p": live.progress * 100 + "%" } })))] : last?.state === "failed" ? [el("li.bad", last.error)] : []),
      ...(!S.chat.length && !live ? [this.claude && !this.claude.installed ? el("li", "Claude Code is not installed on this computer, so Claude cannot edit from here yet. The button below shows how to connect Claude to 360 Reframer.") : el("li.dim", "Claude reads what is said, looks at the footage, and edits the clip while you watch. You can change everything afterwards, or ask for something else."),
        el("li", el("div.chips", this.claude && !this.claude.installed ? button("How to connect Claude", () => connectDialog(), { icon: "link" }) : IDEAS.map(x => button(x, () => this.ask(x)))))] : []),
      ...(S.chat.length && !live ? [el("li", button("New conversation", async () => { await api("forget_chat", { path: S.path }); S.refresh(); }, { cls: "quiet", icon: "plus" }))] : []));
    this.send.disabled = !!live;
    if (down) this.log.scrollTop = this.log.scrollHeight;
  }
}

// --- dialogs ---
const row = (label, control, note) => el("div.sec", el("h3", label), control, note && el("p.note", note));

export function autoDialog(paths, info) {
  const o = { style: "vlog", seconds: 45, planet: false, cut: false, colour: false, aspect: info?.plan?.aspect || "16:9", export: paths.length > 1 };
  const how = { vlog: "Stays with you while you talk, turns to what you look at, and looks around when it is quiet.", calm: "Long shots and slow, wide moves. Good for walks and landscapes.", highlights: "Only the liveliest parts, about as long as you say." };
  const note = el("p.note", how.vlog), long = slider("Length", { min: 10, max: 180, step: 5, unit: " s", value: () => o.seconds, input: v => { o.seconds = v; } }); long.hidden = true;
  const d = dialog(paths.length > 1 ? `Edit ${paths.length} clips` : "Auto edit", el("div.body",
    row("Style", choice([["vlog", "Vlog"], ["calm", "Calm"], ["highlights", "Highlights"]], () => o.style, v => { o.style = v; note.textContent = how[v]; long.hidden = v !== "highlights"; }, "Style")), note, long,
    row("Shape", choice([["16:9", "Wide 16:9"], ["9:16", "Tall 9:16"], ["1:1", "Square"], ["4:5", "4:5"]], () => o.aspect, v => { o.aspect = v; }, "Shape")),
    el("div", toggle("Open with a tiny planet", () => o.planet, v => { o.planet = v; }), toggle("Leave out long pauses", () => o.cut, v => { o.cut = v; }), toggle("Balance the colours", () => o.colour, v => { o.colour = v; }), toggle("Make the video right after", () => o.export, v => { o.export = v; })),
    el("div.foot", el("span.note", { style: { flex: 1 } }, "Works on this computer, without Claude. The edit you have now is kept under Earlier edits."), button(paths.length > 1 ? `Edit ${paths.length} clips` : "Edit", async () => { d.close(); for (const path of paths) await api("auto", { path, ...o, seconds: o.style === "highlights" ? o.seconds : null }); if (paths.length > 1) say(`${paths.length} clips are being edited`); }, { cls: "go big", icon: "wand" }))));
}

export function askDialog(paths) {
  const box = el("textarea", { rows: 4, placeholder: "Anything Claude should know, for example: keep the camera on me, show the train when it arrives" }), o = { export: true }, lang = el("select", { "aria-label": "Language" }, [["", "Find out by itself"], ["es", "Spanish"], ["en", "English"], ["fr", "French"], ["pt", "Portuguese"], ["de", "German"], ["it", "Italian"], ["ja", "Japanese"]].map(([v, t]) => el("option", { value: v }, t)));
  const d = dialog(paths.length > 1 ? `Let Claude edit ${paths.length} clips` : "Let Claude edit this clip", el("div.body", row("Notes", box), row("Language spoken", lang), toggle("Make the videos right after", () => o.export, v => { o.export = v; }),
    el("div.foot", el("span.note", { style: { flex: 1 } }, "One clip after the other, with your own Claude plan."), button("Start", async () => { d.close(); for (const path of paths) await api("ask", { path, text: box.value, language: lang.value || null, export: o.export, fresh: true }); say(`Claude edits ${many(paths.length, "clip")}`); }, { cls: "go big", icon: "spark" }))));
}

export function exportDialog(S) {
  const o = { kind: "video", height: 1080, codec: "h264", fps: "" }, info = S.info, rate = Math.round(info.fps * 100) / 100;
  const out = S.plan.shots.reduce((sum, s, i) => sum + (s.skip ? 0 : (S.end(i) - s.start) / (s.speed ?? 1)), 0), body = el("div.body");
  const wide = h => { const [a, b] = S.plan.aspect === "21:9" ? [64, 27] : (S.plan.aspect || "16:9").split(":").map(Number); const [w, x] = a >= b ? [h * a / b, h] : [h, h * b / a]; return `${Math.round(w / 4) * 4} × ${Math.round(x / 4) * 4}`; };
  const go = async () => {
    if (S.unsaved) await S.saving();
    if (o.kind === "still") { const v = S.view, r = await api("still", { path: info.path, t: S.t, pose: v.pose, height: o.height }); d.close(); say(`Saved ${base(r.out)}`, "", ["Show file", () => api("reveal", { path: r.out })]); return; }
    await api("export", { path: info.path, kind: o.kind, height: o.kind === "360" ? { 1080: 1920, 1440: 1920, 2160: 2880 }[o.height] : o.height, codec: o.codec, fps: o.fps ? +o.fps : null }); d.close(); say("The video is being made. You can keep working.");
  };
  const show = () => body.replaceChildren(
    row("What", choice([["video", "Video", "The edit, as you see it"], ["360", "360 video", "The whole panorama, stitched and level, for YouTube and other programs"], ["still", "Picture", "What is on the screen now, in full quality"]], () => o.kind, v => { o.kind = v; show(); }, "What to make")),
    el("p.note", { video: `${clock(out)} long, ${wide(o.height)}${o.fps ? "" : `, ${rate} pictures a second`}.`, 360: `${clock(info.seconds)} long, ${o.height === 2160 ? "5760 × 2880" : "3840 × 1920"}. YouTube recognises it as a 360 video.`, still: `The moment at ${clock(S.t, 1)}, ${wide(o.height)}.` }[o.kind]),
    row("Quality", o.kind === "360" ? choice([[1080, "4K"], [2160, "6K"]], () => o.height === 2160 ? 2160 : 1080, v => { o.height = v; show(); }) : choice([[720, "720p"], [1080, "1080p"], [1440, "1440p"], [2160, "4K"]], () => o.height, v => { o.height = v; show(); }), o.kind === "video" && o.height > 1080 ? "The camera records about 1440p worth of detail for a normal view. Larger is softer, not sharper, but YouTube compresses it less." : ""),
    ...(o.kind === "still" ? [] : [row("Format", choice([["h264", "H.264", "Plays everywhere"], ["hevc", "HEVC", "Smaller files, for newer devices"]], () => o.codec, v => { o.codec = v; })), o.kind === "video" && row("Pictures a second", choice([["", `Same (${rate})`], ["24", "24"], ["25", "25"], ["30", "30"], ["60", "60"]], () => o.fps, v => { o.fps = v; show(); }))].filter(Boolean)),
    el("div.foot", el("span.note", { style: { flex: 1 } }, "Saved in the folder “reframe360” next to the clip."), button(o.kind === "still" ? "Save picture" : "Export", go, { cls: "go big", icon: "export" })));
  const d = dialog("Export", body); show();
}

export function playDialog(files, title) {                // finished videos of a clip, newest last
  let now = files.at(-1); const video = el("video", { controls: true, autoplay: true }), note = el("span.note", { style: { flex: 1 } });
  const show = f => { now = f; note.textContent = base(f); const pic = /\.(jpg|png)$/i.test(f); video.hidden = pic; d.querySelector("img")?.remove(); if (pic) { video.pause(); video.before(el("img", { src: link("media", { path: f }), style: { display: "block", "max-width": "100%", "max-height": "calc(100vh - 220px)", margin: "0 auto" }, alt: "" })); } else video.src = link("media", { path: f }); };
  const d = dialog(title, video, el("div.body", files.length > 1 && choice(files.map((f, i) => [f, /_360/.test(f) ? "360" : /still/.test(f) ? "Picture" : "Version " + (i + 1)]), () => now, show), el("div.foot", note, button("Show file", () => api("reveal", { path: now }), { icon: "folder" }))));
  d.classList.add("wide"); d.addEventListener("close", () => { video.pause(); video.removeAttribute("src"); video.load(); }); show(now);
}

export function keysDialog() {
  const keys = [["Space", "Play or pause"], ["← →", "One frame, with Shift one second"], ["↑ ↓", "Previous or next cut"], ["J L", "Five seconds back or on"], ["S", "Split: start a new shot"], ["Delete", "Remove the shot, the one before goes on"], ["X", "Leave the shot out"], ["Enter", "Use the view you looked at"], ["N", "New shot with this view"], ["K", "Add a keyframe, like a right-click"], ["F", "Follow: click on somebody"], ["M", "Everything around the camera"], ["G", "Lines for composing"], ["E", "Export"], ["Ctrl Z", "Undo, with Shift redo"], ["Esc", "Back to the edit"]];
  dialog("Keyboard", el("div.body", { style: { "grid-template-columns": "1fr 1fr", gap: "9px 28px" } }, keys.map(([k, t]) => el("div", { style: { display: "flex", gap: "12px", "align-items": "center" } }, el("span", { style: { flex: "0 0 78px", display: "flex", gap: "4px" } }, k.split(" ").map(x => el("kbd", x))), el("span", t)))));
}

export async function connectDialog() {
  const body = el("div.body"), copy = text => button("Copy", async () => { await navigator.clipboard.writeText(text); say("Copied"); }, { icon: "copy" });
  const set = async (e, on) => { const b = e.currentTarget; b.disabled = true; b.lastChild.textContent = on ? "Connecting" : "Disconnecting"; try { show(await api("connect", { on })); say(on ? "Claude knows 360 Reframer now" : "Disconnected"); } catch (x) { show(await api("claude")); throw x; } };
  const show = c => {
    const [code, ...others] = c.connect.map(([title, note, text]) => el("div.sec", el("h3", title), note && el("p.note", note), el("pre", text), el("div", copy(text))));
    body.replaceChildren(el("p", "Claude can open your clips, look at the footage, follow people, edit and export, while you watch it happen here."),
      ...(c.installed ? [el("div.sec", el("h3", "Claude Code"), el("p.note", c.connected ? "Connected. Start a new conversation, in a terminal or in the Code tab of the Claude app, and say what you want." : "One click, and Claude knows 360 Reframer in every new conversation, in a terminal and in the Code tab of the Claude app."),
        el("div", c.connected ? button("Disconnect", e => set(e, false), { icon: "close" }) : button("Connect", e => set(e, true), { icon: "link", cls: "go" })))] : [code]),
      el("details", el("summary", "Other ways to connect"), el("div", ...(c.installed ? [code] : []), ...others)),
      el("p.note", c.installed ? "The Claude tab next to every clip works without connecting anything." : "Claude Code is not installed on this computer. Install it to use the Claude tab next to every clip."));
  };
  show(await api("claude")); dialog("Connect Claude", body);
}

export async function settingsDialog() {
  const s = await api("setup"), lang = el("select", { "aria-label": "Language", onchange: () => api("setup", { language: lang.value }) }, [["", "Find out by itself"], ["es", "Spanish"], ["en", "English"], ["fr", "French"], ["pt", "Portuguese"], ["de", "German"], ["it", "Italian"], ["ja", "Japanese"]].map(([v, t]) => el("option", { value: v, selected: v === s.language }, t)));
  dialog("Settings", el("div.body", row("Language spoken in your clips", lang), toggle("Write down what is said", () => s.listen, v => { s.listen = v; api("setup", { listen: v }); }, "Happens on this computer when you open a clip")));
}
