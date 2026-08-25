"use strict";

// ---------------------------------------------------------------------------
// Minimal Markdown -> HTML (with HTML escaping to avoid XSS).
// ---------------------------------------------------------------------------
function escapeHtml(text) {
  return String(text)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function renderMarkdown(md) {
  const lines = escapeHtml(md).split("\n");
  let html = "";
  let inList = false;

  const closeList = () => {
    if (inList) {
      html += "</ul>";
      inList = false;
    }
  };

  for (const line of lines) {
    const trimmed = line.trim();

    if (/^###\s+/.test(trimmed)) {
      closeList();
      html += `<h3>${trimmed.replace(/^###\s+/, "")}</h3>`;
    } else if (/^##\s+/.test(trimmed)) {
      closeList();
      html += `<h2>${trimmed.replace(/^##\s+/, "")}</h2>`;
    } else if (/^#\s+/.test(trimmed)) {
      closeList();
      html += `<h1>${trimmed.replace(/^#\s+/, "")}</h1>`;
    } else if (/^[-*]\s+/.test(trimmed)) {
      if (!inList) {
        html += "<ul>";
        inList = true;
      }
      html += `<li>${trimmed.replace(/^[-*]\s+/, "")}</li>`;
    } else if (trimmed === "") {
      closeList();
    } else {
      closeList();
      const inline = trimmed.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
      html += `<p>${inline}</p>`;
    }
  }
  closeList();
  return html;
}

// ---------------------------------------------------------------------------
// DOM helpers
// ---------------------------------------------------------------------------
const chat = document.getElementById("chat");
const stepper = document.getElementById("stepper");
const progress = document.getElementById("progress");
const form = document.getElementById("composer-form");
const input = document.getElementById("message-input");
const sendButton = document.getElementById("send-button");
const fileInput = document.getElementById("file-input");
const uploadHint = document.getElementById("upload-hint");
const statusDot = document.getElementById("connection-status");

let stages = [];
let pendingToken = null;
let busy = false;
let ws = null;

function scrollToBottom() {
  chat.scrollTop = chat.scrollHeight;
}

function addMessage(kind, html, raw) {
  const div = document.createElement("div");
  div.className = `msg ${kind}`;
  if (kind === "md") {
    div.innerHTML = html;
  } else if (kind === "user") {
    div.textContent = raw;
  } else {
    div.textContent = raw != null ? raw : html;
  }
  chat.appendChild(div);
  scrollToBottom();
  return div;
}

function setStatus(text, cls) {
  statusDot.textContent = text;
  statusDot.className = "status-dot" + (cls ? " " + cls : "");
}

// ---------------------------------------------------------------------------
// Progress stepper
// ---------------------------------------------------------------------------
function buildStepper(stageList) {
  stages = stageList;
  stepper.innerHTML = "";
  stageList.forEach((stage) => {
    const el = document.createElement("span");
    el.className = "step";
    el.dataset.stage = stage;
    el.innerHTML = `<span class="dot"></span>${stage.replace(/_/g, " ")}`;
    stepper.appendChild(el);
  });
  progress.hidden = true;
}

function updateStepper(stage) {
  progress.hidden = false;
  const idx = stages.indexOf(stage);
  if (idx < 0) return;
  stages.forEach((s, i) => {
    const el = stepper.querySelector(`[data-stage="${s}"]`);
    if (!el) return;
    el.classList.toggle("done", i <= idx);
    el.classList.toggle("active", i === idx + 1);
  });
}

function finishStepper() {
  stepper.querySelectorAll(".step").forEach((el) => {
    el.classList.remove("active");
    el.classList.add("done");
  });
}

// ---------------------------------------------------------------------------
// Draft cards + decision handling
// ---------------------------------------------------------------------------
function renderDrafts(drafts) {
  const wrapper = document.createElement("div");
  wrapper.className = "drafts";

  const intro = document.createElement("div");
  intro.className = "msg bot";
  intro.textContent =
    "Here are the drafted InMail messages. Approve, edit, or reject them below.";
  wrapper.appendChild(intro);

  drafts.forEach((draft) => {
    const recruiter = draft.recruiter || {};
    const card = document.createElement("div");
    card.className = "draft-card";

    const title = document.createElement("h3");
    title.textContent = `${draft.job_title || "Job"} @ ${draft.company || "Company"}`;
    card.appendChild(title);

    const to = document.createElement("div");
    to.className = "to";
    to.textContent = `To: ${recruiter.name || "Unknown"} (${recruiter.email || ""})`;
    card.appendChild(to);

    const body = document.createElement("div");
    body.className = "body";
    body.textContent = draft.message || "";
    card.appendChild(body);

    const actions = document.createElement("div");
    actions.className = "actions";

    const note = document.createElement("input");
    note.className = "note-input";
    note.placeholder = "Revision note (optional, for Edit)…";
    actions.appendChild(note);

    const approve = document.createElement("button");
    approve.className = "btn-approve";
    approve.textContent = "Approve";
    approve.addEventListener("click", () => sendDecision("APPROVE", ""));
    actions.appendChild(approve);

    const edit = document.createElement("button");
    edit.className = "btn-edit";
    edit.textContent = "Edit";
    edit.addEventListener("click", () => sendDecision("EDIT", note.value));
    actions.appendChild(edit);

    const reject = document.createElement("button");
    reject.className = "btn-reject";
    reject.textContent = "Reject";
    reject.addEventListener("click", () => sendDecision("REJECT", ""));
    actions.appendChild(reject);

    card.appendChild(actions);
    wrapper.appendChild(card);
  });

  chat.appendChild(wrapper);
  scrollToBottom();
}

function sendDecision(decision, note) {
  if (ws && ws.readyState === WebSocket.OPEN) {
    busy = true;
    ws.send(JSON.stringify({ type: "decision", decision, note }));
    addMessage("system", null, `Decision sent: ${decision}${note ? ` (${note})` : ""}`);
  }
}

// ---------------------------------------------------------------------------
// WebSocket
// ---------------------------------------------------------------------------
function connect() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}/ws/chat`);

  ws.onopen = () => {
    setStatus("connected", "connected");
    sendButton.disabled = false;
  };

  ws.onclose = () => {
    setStatus("disconnected", "error");
    sendButton.disabled = true;
    setTimeout(connect, 2000);
  };

  ws.onerror = () => setStatus("error", "error");

  ws.onmessage = (event) => {
    const data = JSON.parse(event.data);
    handleEvent(data);
  };
}

function handleEvent(data) {
  switch (data.type) {
    case "hello":
      buildStepper(data.stages || []);
      break;
    case "info":
      addMessage("system", null, data.message);
      break;
    case "status":
      updateStepper(data.stage);
      addMessage("system", null, data.label);
      break;
    case "drafts":
      finishStepper();
      renderDrafts(data.drafts || []);
      busy = false;
      break;
    case "done":
      finishStepper();
      addMessage("md", renderMarkdown(data.final_output || "_No output produced._"), null);
      busy = false;
      break;
    case "error":
      finishStepper();
      addMessage("error", null, data.message);
      busy = false;
      break;
    default:
      break;
  }
}

// ---------------------------------------------------------------------------
// Composer + file upload
// ---------------------------------------------------------------------------
form.addEventListener("submit", (event) => {
  event.preventDefault();
  if (busy || !ws || ws.readyState !== WebSocket.OPEN) return;

  const text = input.value.trim();
  busy = true;
  sendButton.disabled = true;
  addMessage("user", null, text || "(sample profile)");

  const payload = { type: "start", input: text };
  if (pendingToken) {
    payload.token = pendingToken;
  }

  ws.send(JSON.stringify(payload));
  input.value = "";
  clearUpload();
});

fileInput.addEventListener("change", async () => {
  const file = fileInput.files && fileInput.files[0];
  if (!file) return;
  await uploadFile(file);
  fileInput.value = "";
});

async function uploadFile(file) {
  const fd = new FormData();
  fd.append("file", file);

  try {
    const res = await fetch("/api/upload", { method: "POST", body: fd });
    const data = await res.json();
    if (!res.ok) {
      addMessage("error", null, data.error || "Upload failed.");
      return;
    }
    pendingToken = data.token;
    showUploadHint(file.name);
  } catch (err) {
    addMessage("error", null, `Upload failed: ${err.message}`);
  }
}

function showUploadHint(name) {
  uploadHint.hidden = false;
  uploadHint.innerHTML =
    `<span class="chip">📎 ${escapeHtml(name)}</span> will be analysed when you press Send.`;
}

function clearUpload() {
  pendingToken = null;
  uploadHint.hidden = true;
  uploadHint.innerHTML = "";
}

connect();


