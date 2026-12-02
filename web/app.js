// ASH PWA: active (tap-to-talk) client for iPhone and any browser.

const $ = (s) => document.querySelector(s);
const feed = $("#feed");
const store = {
  get url() { return localStorage.getItem("ash.url") || location.origin; },
  set url(v) { localStorage.setItem("ash.url", v.replace(/\/+$/, "")); },
  get token() { return localStorage.getItem("ash.token") || ""; },
  set token(v) { localStorage.setItem("ash.token", v); },
  get session() {
    let s = localStorage.getItem("ash.session");
    if (!s) { s = "pwa-" + Math.random().toString(36).slice(2, 10); localStorage.setItem("ash.session", s); }
    return s;
  },
  get lastNote() { return Number(localStorage.getItem("ash.lastNote") || 0); },
  set lastNote(v) { localStorage.setItem("ash.lastNote", String(v)); },
};

// ------------------------------------------------------------------ API
async function api(path, opts = {}) {
  const headers = { Authorization: `Bearer ${store.token}`, ...(opts.headers || {}) };
  if (opts.json !== undefined) {
    headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(opts.json);
  }
  const res = await fetch(store.url + path, { ...opts, headers });
  if (res.status === 401) { openSettings("The token was rejected."); throw new Error("unauthorized"); }
  if (!res.ok) throw new Error((await res.text()) || res.statusText);
  const type = res.headers.get("content-type") || "";
  return type.includes("json") ? res.json() : res;
}

// ------------------------------------------------------------------ feed
function card(cls, text, meta) {
  const el = document.createElement("div");
  el.className = `card ${cls}`;
  el.textContent = text;
  if (meta) {
    const m = document.createElement("div");
    m.className = "meta";
    m.textContent = meta;
    el.appendChild(m);
  }
  feed.appendChild(el);
  feed.scrollTop = feed.scrollHeight;
  return el;
}

function noteCard(n) {
  const el = card("note", "");
  const t = document.createElement("div");
  t.className = "title";
  t.textContent = n.title;
  el.append(t, document.createTextNode(n.body));
  if (n.ref && n.ref.startsWith("record:")) {
    const rid = n.ref.slice(7);
    const row = document.createElement("div");
    row.className = "row";
    const done = button("Done", () => api(`/commitments/${rid}/status/done`, { method: "POST" }).then(() => el.remove()));
    const snooze = button("Snooze 1h", () => api(`/commitments/${rid}/snooze?hours=1`, { method: "POST" }).then(() => el.remove()));
    row.append(snooze, done);
    el.appendChild(row);
  }
}

function button(label, onclick, cls = "") {
  const b = document.createElement("button");
  b.textContent = label;
  b.className = cls;
  b.addEventListener("click", (e) => { e.preventDefault(); onclick(); });
  return b;
}

function showReply(reply) {
  const meta = reply.interim_cloud ? "interim cloud" : "";
  card("ash", reply.text, meta);
  if ($("#speakReplies").checked) speak(reply.text);
  for (const a of reply.actions || []) handleAction(a);
}

function speak(text) {
  if (!("speechSynthesis" in window)) return;
  speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text);
  const voices = speechSynthesis.getVoices();
  u.voice = voices.find((v) => v.lang === "en-GB") || voices.find((v) => v.lang.startsWith("en")) || null;
  u.rate = 1.02;
  speechSynthesis.speak(u);
}

// ------------------------------------------------------------------ typing
$("#typeForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const input = $("#typeInput");
  const text = input.value.trim();
  if (!text) return;
  input.value = "";
  card("me", text);
  try {
    showReply(await api("/chat", { method: "POST", json: { text, session_id: store.session, speak: false } }));
  } catch (err) {
    card("sys", `Couldn't reach ASH: ${err.message}`);
  }
});

// ------------------------------------------------------------------ talking
let recorder = null;
let chunks = [];
let stopTimer = null;
const talk = $("#talk");

function pickMime() {
  const options = ["audio/mp4", "audio/webm;codecs=opus", "audio/webm", "audio/ogg"];
  return options.find((t) => window.MediaRecorder && MediaRecorder.isTypeSupported(t)) || "";
}

async function startRecording() {
  if (!window.MediaRecorder) { card("sys", "This browser can't record audio."); return; }
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
  } catch {
    card("sys", "Microphone blocked. The page must be on HTTPS (Tailscale serve) and mic access allowed.");
    return;
  }
  const mimeType = pickMime();
  recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
  chunks = [];
  recorder.ondataavailable = (e) => e.data.size && chunks.push(e.data);
  recorder.onstop = () => {
    stream.getTracks().forEach((t) => t.stop());
    upload(new Blob(chunks, { type: recorder.mimeType }), recorder.mimeType);
  };
  recorder.start();
  talk.classList.add("recording");
  talk.querySelector(".label").textContent = "Tap to send";
  stopTimer = setTimeout(stopRecording, 30000);
}

function stopRecording() {
  clearTimeout(stopTimer);
  if (recorder && recorder.state === "recording") recorder.stop();
  talk.classList.remove("recording");
  talk.querySelector(".label").textContent = "Tap to talk";
}

async function upload(blob, mime) {
  if (blob.size < 1200) { card("sys", "Too short. Tap, speak, tap again."); return; }
  const ext = mime.includes("mp4") ? "m4a" : mime.includes("ogg") ? "ogg" : "webm";
  const form = new FormData();
  form.append("file", blob, `speech.${ext}`);
  form.append("mode", "active");
  form.append("session_id", store.session);
  talk.classList.add("busy");
  try {
    const out = await api("/audio", { method: "POST", body: form });
    if (out.heard) card("me", out.heard, "voice");
    if (out.reply) showReply(out.reply);
  } catch (err) {
    card("sys", `Voice failed: ${err.message}`);
  } finally {
    talk.classList.remove("busy");
  }
}

talk.addEventListener("click", () => {
  if (recorder && recorder.state === "recording") stopRecording();
  else startRecording();
});

// ------------------------------------------------------------------ confirm sheet
const shown = new Set();

function handleAction(a) {
  if (a.kind === "vault_unlock") {
    if (a.status === "pending" && !shown.has(a.id)) {
      shown.add(a.id);
      card("sys", "That's in the vault. Unlock it from the Android app with your fingerprint.");
    }
    return;
  }
  if (a.status === "pending") return showConfirm(a);
  if (a.status === "confirmed" && a.session === store.session) return runDeviceAction(a);
  if (["done", "failed", "cancelled"].includes(a.status)) {
    document.querySelector(`[data-action="${a.id}"]`)?.remove();
    if (a.status === "failed") card("sys", `Not sent: ${a.result || "failed"}`);
    if (a.status === "done" && a.kind === "send_email") card("sys", "Email sent.");
  }
}

function showConfirm(a) {
  if (shown.has(a.id)) return;
  shown.add(a.id);
  const p = a.payload;
  const node = $("#confirmTpl").content.firstElementChild.cloneNode(true);
  node.dataset.action = a.id;
  node.querySelector(".kind").textContent =
    { send_sms: "Send SMS?", send_email: "Send email?", whatsapp: "WhatsApp draft" }[a.kind] || a.kind;
  node.querySelector(".to").value = `${p.to_name}${p.number ? " · " + p.number : ""}${p.email && p.email !== p.to_name ? " · " + p.email : ""}`;
  const subj = node.querySelector(".subject");
  if (a.kind === "send_email") subj.value = p.subject || "";
  else node.querySelector(".subjectRow").remove();
  const body = node.querySelector(".body");
  body.value = p.body || "";
  body.readOnly = true;
  if (a.kind === "whatsapp") node.querySelector(".ok").textContent = "Open WhatsApp";
  node.querySelector(".edit").onclick = () => { body.readOnly = false; subj.readOnly = false; body.focus(); };
  node.querySelector(".cancel").onclick = async () => {
    await api(`/actions/${a.id}/cancel`, { method: "POST" }).catch(() => {});
    node.remove();
  };
  node.querySelector(".ok").onclick = async () => {
    const edits = { body: body.value };
    if (a.kind === "send_email") edits.subject = subj.value;
    try {
      const res = await api(`/actions/${a.id}/confirm`, { method: "POST", json: { edits } });
      node.remove();
      handleAction(res);
    } catch (err) {
      card("sys", `Couldn't confirm: ${err.message}`);
    }
  };
  const pending = $("#pending");
  pending.hidden = false;
  pending.appendChild(node);
}

async function runDeviceAction(a) {
  if (shown.has("run:" + a.id)) return;
  shown.add("run:" + a.id);
  const p = a.payload;
  if (a.kind === "whatsapp") {
    window.location.href = p.url;
    await api(`/actions/${a.id}/report`, { method: "POST", json: { ok: true, detail: "opened WhatsApp" } });
  } else if (a.kind === "send_sms") {
    // iPhone can't send SMS silently: open Messages pre-filled, Meji taps send.
    window.location.href = `sms:${p.number}&body=${encodeURIComponent(p.body)}`;
    await api(`/actions/${a.id}/report`, { method: "POST", json: { ok: true, detail: "opened Messages" } });
  }
}

// ------------------------------------------------------------------ live events
let ws = null;
let retry = 1000;

function connect() {
  if (!store.token) return;
  const url = store.url.replace(/^http/, "ws") + `/ws?token=${encodeURIComponent(store.token)}`;
  ws = new WebSocket(url);
  ws.onopen = () => { $("#conn").className = "dot on"; retry = 1000; catchUp(); };
  ws.onclose = () => {
    $("#conn").className = "dot off";
    setTimeout(connect, retry);
    retry = Math.min(retry * 2, 30000);
  };
  ws.onmessage = (m) => {
    const ev = JSON.parse(m.data);
    if (ev.type === "notification") onNotification(ev.notification);
    else if (ev.type === "action" || ev.type === "device_action") handleAction(ev.action);
  };
}

function onNotification(n) {
  if (n.id && n.id <= store.lastNote) return;
  if (n.id) store.lastNote = n.id;
  noteCard(n);
  if (document.hidden && "serviceWorker" in navigator && Notification.permission === "granted") {
    navigator.serviceWorker.ready.then((reg) => reg.showNotification(n.title, { body: n.body, tag: String(n.id) }));
  }
}

async function catchUp() {
  try {
    const notes = await api(`/notifications?after=${store.lastNote}`);
    notes.forEach(onNotification);
    (await api("/actions/pending")).forEach(handleAction);
  } catch { /* offline */ }
}

// ------------------------------------------------------------------ settings
function openSettings(msg) {
  $("#serverUrl").value = store.url;
  $("#apiToken").value = store.token;
  if (msg) card("sys", msg);
  $("#settings").showModal();
}

$("#openSettings").onclick = () => openSettings();
$("#saveSettings").onclick = () => {
  store.url = $("#serverUrl").value.trim() || location.origin;
  store.token = $("#apiToken").value.trim();
  if (ws) ws.close();
  connect();
  if ("Notification" in window && Notification.permission === "default") Notification.requestPermission();
};
$("#showCommitments").onclick = async () => {
  $("#settings").close();
  try {
    const list = await api("/memory/commitment?status=open");
    if (!list.length) return card("sys", "No open promises.");
    list.forEach((r) => noteCard({ title: "Open", body: r.text, ref: `record:${r.id}` }));
  } catch (err) { card("sys", err.message); }
};
$("#showStatus").onclick = async () => {
  $("#settings").close();
  try {
    const s = await api("/status");
    const b = s.backends;
    card("sys", `Groq: ${b.groq ? (b.groq.available ? "up" : "down") : "off"} · Ollama: ${b.ollama ? "on" : "off"}` +
      ` · interim cloud: ${b.interim_cloud}\nMemory: ${Object.entries(s.memory).map(([k, v]) => `${k} ${v}`).join(", ")}`);
  } catch (err) { card("sys", err.message); }
};

// ------------------------------------------------------------------ start
if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(() => {});
if (!store.token) openSettings();
else { connect(); card("sys", "Ready. Tap to talk, or type."); }
