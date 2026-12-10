"use strict";
/* Cut editor: waveform timeline of a whole mix. Click = listen, double-click / C = cut,
   drag a marker to move it, Delete removes it. Uses $, esc, fmt, api from app.js. */
(() => {
  const ed = {
    album: null, duration: 0, peaks: [], gaps: [], cuts: [], sugs: [],
    view: { start: 0, span: 300 }, sel: -1, drag: null, dupTimer: null,
  };
  const audioEl = $("#c-audio"), detail = $("#c-detail"), overview = $("#c-overview");
  const SNAP = 5, MIN_GAP = 1;
  const fmt1 = (t) => { const m = Math.floor(t / 60), s = t - m * 60; return `${m}:${s.toFixed(1).padStart(4, "0")}`; };
  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

  window.openCutter = async (album) => {
    if (!album) return;
    const sec = $("#cutter");
    sec.hidden = false; $("#cut-title").textContent = album.name;
    $("#c-status").textContent = "Reading the waveform… (first time takes a few seconds)";
    $("#c-log").hidden = true;
    sec.scrollIntoView({ behavior: "smooth", block: "start" });
    ed.album = album.name; ed.sel = -1;
    ed.cuts = album.tracks.length
      ? album.tracks.map((t) => ({ start: t.start, title: t.title, include: t.include, dup: t.duplicate_of }))
      : [{ start: 0, title: album.name, include: true, dup: null }];
    audioEl.src = `/api/mix?album=${encodeURIComponent(album.name)}`;
    const a = await api(`/api/analysis?album=${encodeURIComponent(album.name)}`);
    ed.duration = a.duration; ed.peaks = a.peaks; ed.gaps = a.gaps.map(([s, e]) => (s + e) / 2);
    ed.sugs = a.suggestions || [];
    const sl = $("#c-sug"); sl.max = ed.sugs.length;
    // about one suggestion per three minutes; fewer if the tracklist already set the cuts
    sl.value = Math.min(ed.sugs.length, Math.round(a.duration / (ed.cuts.length > 1 ? 600 : 180)));
    $("#c-sug-n").textContent = sl.value;
    ed.view = { start: 0, span: Math.min(a.duration, 300) };
    $("#c-status").textContent = `${fmt(a.duration)} · ${ed.gaps.length} quiet gaps · ${ed.sugs.length} possible song changes`
      + (a.loop ? ` · the mix starts over at ${fmt(a.loop)}` : "");
    renderTable(); draw();
  };

  /* ---------- geometry ---------- */
  const W = (c) => c.clientWidth;
  const xOf = (t) => ((t - ed.view.start) / ed.view.span) * W(detail);
  const tOf = (x) => Math.max(0, Math.min(ed.duration, ed.view.start + (x / W(detail)) * ed.view.span));
  const clampView = () => {
    ed.view.span = Math.max(5, Math.min(ed.duration || 1, ed.view.span));
    ed.view.start = Math.max(0, Math.min(ed.duration - ed.view.span, ed.view.start));
  };
  const markerAt = (x) => {
    let best = -1, bd = 7;
    ed.cuts.forEach((c, i) => { const d = Math.abs(xOf(c.start) - x); if (i > 0 && d < bd) { bd = d; best = i; } });
    return best;
  };
  const snap = (t) => {
    if (!$("#c-snap").checked) return t;
    let best = t, bd = SNAP;
    ed.gaps.forEach((g) => { const d = Math.abs(g - t); if (d < bd) { bd = d; best = g; } });
    return best;
  };
  const shownSugs = () => ed.sugs.slice(0, +$("#c-sug").value)
    .filter((s) => !ed.cuts.some((c) => Math.abs(c.start - s.t) < 4)).sort((a, b) => a.t - b.t);
  const sugAt = (x) => {
    let best = null, bd = 6;
    shownSugs().forEach((s) => { const d = Math.abs(xOf(s.t) - x); if (d < bd) { bd = d; best = s; } });
    return best;
  };
  const segEnd = (i) => (i + 1 < ed.cuts.length ? ed.cuts[i + 1].start : ed.duration);

  /* ---------- drawing ---------- */
  function setup(c) {
    const dpr = window.devicePixelRatio || 1;
    const h = +(c.dataset.h ||= c.getAttribute("height"));     // CSS height; the attribute becomes bitmap pixels
    if (c.width !== Math.round(c.clientWidth * dpr)) { c.width = Math.round(c.clientWidth * dpr); c.height = h * dpr; c.style.height = h + "px"; }
    const g = c.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, c.clientWidth, h);
    return [g, c.clientWidth, h];
  }
  function wave(g, w, h, from, span, color) {
    const n = ed.peaks.length; if (!n || !ed.duration) return;
    g.fillStyle = color;
    for (let x = 0; x < w; x++) {
      const a = Math.floor(((from + (x / w) * span) / ed.duration) * n);
      const b = Math.max(a + 1, Math.floor(((from + ((x + 1) / w) * span) / ed.duration) * n));
      let p = 0; for (let i = a; i < b && i < n; i++) p = Math.max(p, ed.peaks[i]);
      const bh = Math.max(1, (p / 100) * (h - 18));
      g.fillRect(x, (h + 10 - bh) / 2, 1, bh);
    }
  }
  function draw() {
    if ($("#cutter").hidden || !ed.duration) return;
    const ink = css("--ink"), muted = css("--muted"), line = css("--line"), warn = css("--warn");
    // overview
    let [g, w, h] = setup(overview);
    wave(g, w, h, 0, ed.duration, muted);
    ed.cuts.forEach((c, i) => {
      const x = (c.start / ed.duration) * w;
      if (!c.include) { g.fillStyle = line; g.globalAlpha = .7; g.fillRect(x, 0, ((segEnd(i) - c.start) / ed.duration) * w, h); g.globalAlpha = 1; }
      if (i) { g.fillStyle = ink; g.fillRect(x, 0, 1, h); }
    });
    g.fillStyle = css("--ok");
    shownSugs().forEach((s) => g.fillRect((s.t / ed.duration) * w, h - 7, 1.5, 7));
    g.strokeStyle = ink; g.lineWidth = 1.5;
    g.strokeRect((ed.view.start / ed.duration) * w, 1, Math.max(3, (ed.view.span / ed.duration) * w), h - 2);
    g.fillStyle = warn; g.fillRect((audioEl.currentTime / ed.duration) * w, 0, 2, h);
    // detail
    [g, w, h] = setup(detail);
    ed.cuts.forEach((c, i) => {      // left-out songs are shaded
      if (c.include) return;
      const a = xOf(c.start), b = xOf(segEnd(i));
      g.fillStyle = line; g.fillRect(a, 0, b - a, h);
    });
    wave(g, w, h, ed.view.start, ed.view.span, muted);
    g.fillStyle = css("--ok"); g.globalAlpha = .35;     // quiet gaps
    ed.gaps.forEach((t) => { const x = xOf(t); if (x >= 0 && x <= w) g.fillRect(x - 1, h - 6, 3, 6); });
    g.globalAlpha = 1;
    // suggestions: dashed, with a "+" tab at the bottom
    g.strokeStyle = css("--ok"); g.fillStyle = css("--ok"); g.lineWidth = 1.5; g.setLineDash([4, 4]);
    shownSugs().forEach((s) => {
      const x = xOf(s.t); if (x < 0 || x > w) return;
      g.globalAlpha = 0.35 + 0.65 * s.score;
      g.beginPath(); g.moveTo(x, 16); g.lineTo(x, h - 14); g.stroke();
      g.fillRect(x - 7, h - 14, 14, 14);
    });
    g.setLineDash([]); g.globalAlpha = 1;
    g.fillStyle = css("--paper"); g.font = "bold 12px Arial"; g.textAlign = "center"; g.textBaseline = "middle";
    shownSugs().forEach((s) => { const x = xOf(s.t); if (x >= 0 && x <= w) g.fillText("+", x, h - 7); });
    g.textAlign = "left";
    g.font = "11px ui-monospace, Menlo, monospace"; g.textBaseline = "top";
    ed.cuts.forEach((c, i) => {
      const x = xOf(c.start); if (x < -40 || x > w + 2) return;
      g.fillStyle = i === ed.sel ? warn : ink;
      g.fillRect(Math.round(x) - (i === ed.sel ? 1 : 0), 0, i === ed.sel ? 3 : 1.5, h);
      const label = `${i + 1} ${c.title}`.slice(0, 28);
      const tw = g.measureText(label).width + 8;
      g.fillRect(x, 0, tw, 15);
      g.fillStyle = css("--paper"); g.fillText(label, x + 4, 2);
    });
    const px = xOf(audioEl.currentTime);
    if (px >= 0 && px <= w) { g.fillStyle = warn; g.fillRect(px - 1, 0, 2, h); }
    $("#c-from").textContent = fmt1(ed.view.start);
    $("#c-span").textContent = `showing ${fmt(ed.view.span)}`;
    $("#c-to").textContent = fmt1(ed.view.start + ed.view.span);
    $("#c-time").textContent = fmt1(audioEl.currentTime || 0);
  }

  /* ---------- the song list ---------- */
  function renderTable() {
    $("#c-table tbody").innerHTML = ed.cuts.map((c, i) => `
      <tr data-i="${i}" class="${c.include ? "" : "off"} ${i === ed.sel ? "sel" : ""}">
        <td><input type="checkbox" data-k="include" ${c.include ? "checked" : ""} aria-label="Keep song ${i + 1}"></td>
        <td class="num">${i + 1}</td>
        <td class="time" title="Show in the timeline">${fmt1(c.start)}</td>
        <td class="time">${fmt(segEnd(i) - c.start)}</td>
        <td><input type="text" data-k="title" value="${esc(c.title)}" aria-label="Title of song ${i + 1}">
          ${c.dup ? `<span class="tag dup">Duplicate of ${esc(c.dup)}</span>` : ""}</td>
        <td><button class="play" type="button" data-play="${i}" aria-label="Play song ${i + 1}">▶</button></td>
      </tr>`).join("");
    $("#c-del").disabled = ed.sel < 1;
    const kept = ed.cuts.filter((c) => c.include).length;
    $("#c-save").textContent = `Save & cut ${kept} song${kept === 1 ? "" : "s"}`;
  }
  const refresh = () => { renderTable(); draw(); };

  function checkDupes() {
    clearTimeout(ed.dupTimer);
    ed.dupTimer = setTimeout(async () => {
      const d = await api("/api/dupes", { album: ed.album, titles: ed.cuts.map((c) => c.title) }).catch(() => null);
      if (!d) return;
      d.forEach((dup, i) => { if (ed.cuts[i]) ed.cuts[i].dup = dup; });
      document.querySelectorAll("#c-table tbody tr").forEach((tr, i) => {
        let tag = tr.querySelector(".tag.dup");
        if (d[i] && !tag) { tag = document.createElement("span"); tag.className = "tag dup"; tr.children[4].append(tag); }
        if (tag) { if (d[i]) tag.textContent = `Duplicate of ${d[i]}`; else tag.remove(); }
      });
    }, 400);
  }

  $("#c-table").addEventListener("input", (e) => {
    const tr = e.target.closest("tr"); if (!tr) return;
    const c = ed.cuts[tr.dataset.i];
    if (e.target.dataset.k === "title") { c.title = e.target.value; checkDupes(); draw(); }
    if (e.target.dataset.k === "include") { c.include = e.target.checked; tr.classList.toggle("off", !c.include); renderTable(); draw(); }
  });
  $("#c-table").addEventListener("click", (e) => {
    const tr = e.target.closest("tr"); if (!tr) return;
    const i = +tr.dataset.i;
    if (e.target.dataset.play !== undefined) { seek(ed.cuts[i].start, true); return; }
    if (e.target.classList.contains("time")) {
      ed.sel = i; ed.view.start = ed.cuts[i].start - ed.view.span / 4; clampView(); seek(ed.cuts[i].start, false); refresh();
    }
  });

  /* ---------- editing ---------- */
  function addCut(t, exact = false) {
    if (!exact) t = snap(t);
    if (ed.cuts.some((c) => Math.abs(c.start - t) < MIN_GAP) || t <= 0 || t >= ed.duration) return;
    const i = ed.cuts.findIndex((c) => c.start > t);
    const at = i === -1 ? ed.cuts.length : i;
    const prev = ed.cuts[at - 1];
    ed.cuts.splice(at, 0, { start: Math.round(t * 10) / 10, title: `Song ${at + 1}`, include: prev ? prev.include : true, dup: null });
    ed.sel = at; refresh(); checkDupes();
    const input = document.querySelector(`#c-table tr[data-i="${at}"] input[type=text]`);
    input?.focus(); input?.select();
  }
  function removeCut(i) {
    if (i < 1) return;
    ed.cuts.splice(i, 1); ed.sel = -1; refresh(); checkDupes();
  }
  function seek(t, play) {
    audioEl.currentTime = t;
    if (play) audioEl.play();
    if (t < ed.view.start || t > ed.view.start + ed.view.span) { ed.view.start = t - ed.view.span / 4; clampView(); }
    draw();
  }
  function zoom(factor, atX) {
    const t = atX === undefined ? ed.view.start + ed.view.span / 2 : tOf(atX);
    const rel = (t - ed.view.start) / ed.view.span;
    ed.view.span *= factor; clampView();
    ed.view.start = t - rel * ed.view.span; clampView(); draw();
  }

  detail.addEventListener("pointerdown", (e) => {
    document.activeElement?.blur?.();          // so Delete / C act on the timeline, not a title field
    const x = e.offsetX, i = markerAt(x);
    ed.drag = { i, x0: x, moved: false };
    if (i > 0) { ed.sel = i; detail.setPointerCapture(e.pointerId); renderTable(); draw(); }
  });
  detail.addEventListener("pointermove", (e) => {
    if (!ed.drag) { detail.style.cursor = markerAt(e.offsetX) > 0 ? "ew-resize" : sugAt(e.offsetX) ? "copy" : "crosshair"; return; }
    if (ed.drag.i < 1 || Math.abs(e.offsetX - ed.drag.x0) < 3) return;
    ed.drag.moved = true;
    const i = ed.drag.i, lo = ed.cuts[i - 1].start + MIN_GAP, hi = segEnd(i) - MIN_GAP;
    ed.cuts[i].start = Math.round(Math.max(lo, Math.min(hi, tOf(e.offsetX))) * 10) / 10;
    draw();
  });
  detail.addEventListener("pointerup", (e) => {
    const d = ed.drag; ed.drag = null;
    if (!d) return;
    if (d.moved) { renderTable(); return; }
    if (d.i < 1) {
      const s = sugAt(e.offsetX);
      if (s) { addCut(s.t, true); return; }
      ed.sel = -1; renderTable(); seek(tOf(e.offsetX), true);
    }
  });
  detail.addEventListener("dblclick", (e) => { if (markerAt(e.offsetX) < 1) addCut(tOf(e.offsetX)); });
  detail.addEventListener("wheel", (e) => {
    e.preventDefault();
    if (e.shiftKey || Math.abs(e.deltaX) > Math.abs(e.deltaY)) {
      ed.view.start += ((e.deltaX || e.deltaY) / W(detail)) * ed.view.span; clampView(); draw();
    } else zoom(e.deltaY > 0 ? 1.25 : 0.8, e.offsetX);
  }, { passive: false });
  overview.addEventListener("click", (e) => {
    const t = (e.offsetX / W(overview)) * ed.duration;
    ed.view.start = t - ed.view.span / 2; clampView(); seek(t, !audioEl.paused);
  });

  $("#c-sug").addEventListener("input", (e) => { $("#c-sug-n").textContent = e.target.value; draw(); });
  function nextSug() {
    const now = audioEl.currentTime + 3, s = shownSugs().find((x) => x.t > now) || shownSugs()[0];
    if (s) seek(Math.max(0, s.t - 4), true);      // start a little before, to hear the change
  }
  $("#c-sug-next").addEventListener("click", nextSug);
  $("#c-sug-all").addEventListener("click", () => {
    const list = shownSugs(); if (!list.length) return;
    list.forEach((s) => {
      const i = ed.cuts.findIndex((c) => c.start > s.t), at = i === -1 ? ed.cuts.length : i;
      ed.cuts.splice(at, 0, { start: s.t, title: `Song ${at + 1}`, include: true, dup: null });
    });
    ed.sel = -1; refresh(); checkDupes();
    $("#c-status").textContent = `Added ${list.length} cuts: listen through them and name the songs`;
  });
  $("#c-play").addEventListener("click", () => (audioEl.paused ? audioEl.play() : audioEl.pause()));
  $("#c-zoom-in").addEventListener("click", () => zoom(0.5));
  $("#c-zoom-out").addEventListener("click", () => zoom(2));
  $("#c-add").addEventListener("click", () => addCut(audioEl.currentTime));
  $("#c-del").addEventListener("click", () => removeCut(ed.sel));
  $("#c-close").addEventListener("click", () => { audioEl.pause(); $("#cutter").hidden = true; });
  audioEl.addEventListener("play", () => { $("#c-play").textContent = "❚❚ Pause"; tick(); });
  audioEl.addEventListener("pause", () => { $("#c-play").textContent = "▶ Play"; draw(); });
  function tick() {
    if (audioEl.paused) return;
    const t = audioEl.currentTime;
    if (!ed.drag && (t > ed.view.start + ed.view.span * 0.95 || t < ed.view.start)) { ed.view.start = t - ed.view.span * 0.1; clampView(); }
    draw(); requestAnimationFrame(tick);
  }

  document.addEventListener("keydown", (e) => {
    if ($("#cutter").hidden || e.target.closest?.("input:not([type=checkbox]), textarea, select")) return;
    if (e.key === " " && e.target.closest?.("button, input")) return;     // let Space press the focused button
    if (e.key === " ") { e.preventDefault(); audioEl.paused ? audioEl.play() : audioEl.pause(); }
    else if (e.key === "c" || e.key === "C") addCut(audioEl.currentTime);
    else if (e.key === "n" || e.key === "N") nextSug();
    else if ((e.key === "Delete" || e.key === "Backspace") && ed.sel > 0) { e.preventDefault(); removeCut(ed.sel); }
    else if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      e.preventDefault();
      const step = (e.shiftKey ? 30 : 5) * (e.key === "ArrowLeft" ? -1 : 1);
      if (ed.sel > 0 && e.altKey) {           // Alt+arrows nudge the selected cut by 0.1 s
        ed.cuts[ed.sel].start = Math.round((ed.cuts[ed.sel].start + Math.sign(step) * 0.1) * 10) / 10; refresh();
      } else seek(Math.max(0, Math.min(ed.duration, audioEl.currentTime + step)), !audioEl.paused);
    }
  });
  window.addEventListener("resize", draw);

  $("#c-save").addEventListener("click", async () => {
    const btn = $("#c-save"); btn.disabled = true; $("#c-status").textContent = "Cutting…";
    try {
      const r = await api("/api/cuts", { album: ed.album, cuts: ed.cuts.map(({ start, title, include }) => ({ start, title, include })) });
      $("#c-log").hidden = false; $("#c-log").textContent = r.log.join("\n");
      $("#c-status").textContent = `Saved: ${r.album.tracks.filter((t) => t.include).length} songs in Songs/${ed.album}/`;
      ed.cuts = r.album.tracks.map((t) => ({ start: t.start, title: t.title, include: t.include, dup: t.duplicate_of }));
      refresh(); window.loadLibrary();
    } catch (err) { $("#c-status").textContent = err.message; }
    finally { btn.disabled = false; }
  });
})();
