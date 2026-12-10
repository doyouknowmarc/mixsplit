"use strict";
const $ = (s, el = document) => el.querySelector(s);
const state = { meta: null, overrides: {}, library: [], playing: null };

const fmt = (sec) => {
  const s = Math.round(sec), h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = s % 60;
  return h ? `${h}:${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}` : `${m}:${String(r).padStart(2, "0")}`;
};
const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

async function api(path, body) {
  const r = await fetch(path, body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
  return data;
}

/* ---------- 1. inspect a video ---------- */
$("#inspect-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const status = $("#inspect-status"), btn = $("#inspect-btn");
  status.className = "status"; status.textContent = "Reading the video and its top comments…";
  btn.disabled = true;
  try {
    const m = await api("/api/inspect", { url: $("#url").value.trim() });
    state.meta = m; state.overrides = {};
    $("#v-thumb").src = m.thumbnail || "";
    $("#v-title").textContent = m.title;
    $("#v-meta").textContent = `${(m.uploader || "").toUpperCase()} · ${fmt(m.duration || 0)}`;
    $("#v-source").textContent = m.source
      ? `Tracklist found in the ${m.source}. Check it, then download.`
      : "No tracklist found. Paste one (from the description or a comment) into the box below.";
    $("#album").value = m.album;
    $("#tracklist").value = m.tracklist;
    $("#editor").hidden = false; $("#add-job").hidden = true;
    status.textContent = "";
    preview();
  } catch (err) {
    status.className = "status error"; status.textContent = err.message;
  } finally { btn.disabled = false; }
});

let previewTimer;
const schedulePreview = () => { clearTimeout(previewTimer); previewTimer = setTimeout(preview, 250); };
$("#tracklist").addEventListener("input", () => { state.overrides = {}; schedulePreview(); });
$("#album").addEventListener("input", schedulePreview);

async function preview() {
  if (!state.meta) return;
  const p = await api("/api/preview", {
    tracklist: $("#tracklist").value, album: $("#album").value,
    duration: state.meta.duration, overrides: state.overrides,
  }).catch((e) => ({ error: e.message, tracks: [] }));
  const tbody = $("#preview tbody");
  tbody.innerHTML = p.tracks.map((t) => `
    <tr class="${t.include ? "" : "off"}">
      <td><input type="checkbox" data-n="${t.n}" ${t.include ? "checked" : ""} aria-label="Keep ${esc(t.title)}"></td>
      <td class="num">${t.n}</td><td class="time">${fmt(t.start)}</td><td class="time">${fmt(t.end - t.start)}</td>
      <td class="title">${esc(t.title)}
        ${t.duplicate_of ? `<br><span class="tag dup">Duplicate of ${esc(t.duplicate_of)}</span>` : ""}
        ${t.notes.map((n) => `<br><span class="tag note">${esc(n)}</span>`).join("")}</td>
    </tr>`).join("") || `<tr><td colspan="5" class="empty">No lines that start with a time yet.</td></tr>`;
  const kept = p.tracks.filter((t) => t.include).length, dups = p.tracks.filter((t) => t.duplicate_of && !t.include).length;
  const bits = [`${kept} songs`];
  if (dups) bits.push(`${dups} duplicate${dups > 1 ? "s" : ""} left out`);
  if (p.beyond_end?.length) bits.push(`<span class="summary-bad">${p.beyond_end.length} after the end of the video</span>`);
  $("#summary").innerHTML = "— " + bits.join(" · ");
  $("#album-hint").textContent = p.exists ? "An album with this name exists and will be replaced." : "";
  $("#album-hint").className = p.exists ? "hint warn" : "hint";
  const none = p.tracks.length === 0;
  $("#add-btn").textContent = none ? "Download only (cut later)" : "Download & split";
  $("#add-btn").disabled = !none && kept === 0;
}

$("#preview").addEventListener("change", (e) => {
  if (e.target.dataset.n) { state.overrides[e.target.dataset.n] = e.target.checked; preview(); }
});

/* ---------- jobs ---------- */
function watchJob(id, box, onDone) {
  box.hidden = false; box.classList.remove("error");
  const log = $(".log", box), bar = $(".bar span", box);
  const tick = async () => {
    const j = await api(`/api/jobs/${id}`).catch(() => null);
    if (!j) return setTimeout(tick, 1000);
    bar.style.width = `${Math.round(j.progress * 100)}%`;
    const order = ["download", "convert", "analyse", "split"], cur = order.indexOf(j.step);
    box.querySelectorAll(".steps li").forEach((li, i) => {
      li.className = j.state === "done" || i < cur ? "done" : i === cur ? "active" : "";
    });
    log.textContent = j.log.join("\n"); log.scrollTop = log.scrollHeight;
    if (j.state === "running") return setTimeout(tick, 700);
    if (j.state === "error") { box.classList.add("error"); log.textContent += `\n\nError: ${j.error}`; }
    onDone?.(j);
  };
  tick();
}

$("#add-btn").addEventListener("click", async () => {
  const btn = $("#add-btn"); btn.disabled = true;
  try {
    const { job } = await api("/api/add", {
      url: $("#url").value.trim(), album: $("#album").value, tracklist: $("#tracklist").value,
      keep_video: $("#keep-video").checked, overrides: state.overrides,
    });
    watchJob(job, $("#add-job"), async (j) => {
      btn.disabled = false; await loadLibrary();
      const a = state.library.find((x) => x.name === j.result);
      if (a && !a.tracks.length) window.openCutter(a);       // nothing split yet: cut it by hand
    });
  } catch (err) { btn.disabled = false; alert(err.message); }
});

/* ---------- 2. library ---------- */
window.loadLibrary = loadLibrary;
async function loadLibrary() {
  const lib = await api("/api/library");
  state.library = lib.albums;
  $("#lib-root").innerHTML = `Saved in <code>${esc(lib.root)}</code>:<br>Video/ · Audio/ · Songs/`;
  const box = $("#albums");
  box.innerHTML = lib.albums.length ? lib.albums.map((a) => {
    const kept = a.tracks.filter((t) => t.include), skipped = a.tracks.filter((t) => !t.include && t.duplicate_of).length;
    let i = 0;
    return `<article class="album">
      <div class="album-head">
        <div><h3>${esc(a.name)}</h3>
          <p class="album-meta">${a.tracks.length ? `${kept.length} songs` : "whole mix, not cut yet"}${skipped ? ` · ${skipped} duplicates left out` : ""} · added ${esc(a.added)} ·
            <a href="${esc(a.url)}" target="_blank" rel="noopener">source ↗</a></p></div>
        <div class="album-actions"><button class="button small" data-edit="${esc(a.name)}">Edit cuts</button>
          <button class="button outline small" data-remove="${esc(a.name)}">Remove</button></div>
      </div>
      <details><summary>Show songs +</summary><ol class="tracks">${a.tracks.map((t) => {
        if (t.include) i++;
        return `<li class="${t.include ? "" : "skipped"}">${t.include && t.file
          ? `<button class="play" data-album="${esc(a.name)}" data-file="${esc(t.file)}" aria-label="Play ${esc(t.title)}">▶</button>`
          : `<span class="play" aria-hidden="true" style="border-color:transparent"></span>`}
          <span class="t">${t.include ? String(i).padStart(2, "0") : "—"} ${fmt(t.end - t.start)}</span>
          <span>${esc(t.title)}${t.include ? "" : ` <span class="tag dup">= ${esc(t.duplicate_of || "left out")}</span>`}</span></li>`;
      }).join("")}</ol></details></article>`;
  }).join("") : `<p class="empty">Nothing here yet. Add a mix above.</p>`;
  renderUsbAlbums();
}

$("#albums").addEventListener("click", async (e) => {
  const play = e.target.closest("button.play"), rm = e.target.closest("[data-remove]");
  const edit = e.target.closest("[data-edit]");
  if (edit) { window.openCutter(state.library.find((a) => a.name === edit.dataset.edit)); return; }
  if (play) {
    const player = $("#player");
    const src = `/api/song?album=${encodeURIComponent(play.dataset.album)}&file=${encodeURIComponent(play.dataset.file)}`;
    document.querySelectorAll("button.play.on").forEach((b) => { b.classList.remove("on"); b.textContent = "▶"; });
    if (state.playing === src && !player.paused) { player.pause(); return; }
    player.src = src; player.play(); state.playing = src;
    play.classList.add("on"); play.textContent = "❚❚";
  }
  if (rm && confirm(`Remove “${rm.dataset.remove}” and its files (video, MP3, songs) from this computer?\nCopies on a USB stick are not touched.`)) {
    await api("/api/remove", { album: rm.dataset.remove });
    loadLibrary();
  }
});
$("#player").addEventListener("ended", () => document.querySelectorAll("button.play.on").forEach((b) => { b.classList.remove("on"); b.textContent = "▶"; }));

/* ---------- 3. USB ---------- */
async function loadVolumes() {
  const vols = await api("/api/usb").catch(() => []);
  const box = $("#volumes");
  box.innerHTML = vols.length ? vols.map((v, i) => `
    <label class="vol"><input type="radio" name="vol" value="${esc(v.mount)}" ${i === 0 && v.windows_ok ? "checked" : ""}>
      <span><strong>${esc(v.name)}</strong>
        <span class="badge ${v.windows_ok ? "ok" : "bad"}">${v.windows_ok ? "WINDOWS OK" : "MAC ONLY"}</span><br>
        <span class="muted">${esc(v.filesystem)} · ${(v.free / 1e9).toFixed(1)} of ${(v.size / 1e9).toFixed(1)} GB free</span>
        ${v.windows_ok ? "" : `<span class="fixit">Windows can't read ${esc(v.filesystem)}. To reformat it as FAT32 (this <strong>erases the stick</strong>), run in Terminal:
          <code>diskutil eraseDisk FAT32 MUSIC MBRFormat /dev/${esc(v.device.replace(/s\d+$/, ""))}</code></span>`}
      </span></label>`).join("") : `<p class="empty">No USB stick found. Plug one in and press Refresh.</p>`;
  updateUsbButton();
}
function renderUsbAlbums() {
  $("#usb-albums").innerHTML = state.library.map((a) =>
    `<label class="check"><input type="checkbox" value="${esc(a.name)}" checked> ${esc(a.name)}
      <span class="muted">(${a.tracks.filter((t) => t.include).length})</span></label>`).join("")
    || `<p class="empty">The library is empty.</p>`;
  updateUsbButton();
}
function updateUsbButton() {
  $("#usb-btn").disabled = !$("input[name=vol]:checked") || !$("#usb-albums input:checked");
}
$("#usb").addEventListener("change", updateUsbButton);
$("#usb-refresh").addEventListener("click", loadVolumes);
$("#usb-btn").addEventListener("click", async () => {
  const btn = $("#usb-btn"); btn.disabled = true;
  try {
    const { job } = await api("/api/usb/copy", {
      mount: $("input[name=vol]:checked").value,
      albums: [...document.querySelectorAll("#usb-albums input:checked")].map((i) => i.value),
    });
    watchJob(job, $("#usb-job"), () => { btn.disabled = false; loadVolumes(); });
  } catch (err) { btn.disabled = false; alert(err.message); }
});

loadLibrary();
loadVolumes();

// http://127.0.0.1:8765/#url=<YouTube link> fills in the link and looks it up
const fromHash = new URLSearchParams(location.hash.slice(1)).get("url");
if (fromHash) { $("#url").value = fromHash; $("#inspect-form").requestSubmit(); }
