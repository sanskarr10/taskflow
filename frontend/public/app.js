"use strict";

/* ============================================================================
   TaskFlow front end. No build step, no framework.
   User-supplied text is only ever written with textContent / text nodes.
============================================================================ */

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

const STATUSES = [
  { id: "todo", label: "To do", empty: "Nothing waiting. Add a task to get started." },
  { id: "in_progress", label: "In progress", empty: "Nothing in progress. Drag a task here to start it." },
  { id: "done", label: "Done", empty: "Nothing finished yet." },
];
const STATUS_LABEL = Object.fromEntries(STATUSES.map((s) => [s.id, s.label]));
const PRIORITY_RANK = { low: 1, medium: 2, high: 3 };
const PRIORITY_LABEL = { low: "Low", medium: "Medium", high: "High" };
const TASK_LIMIT = 200;

function safeGet(key) {
  try { return localStorage.getItem(key); } catch { return null; }
}
function safeSet(key, value) {
  try { value == null ? localStorage.removeItem(key) : localStorage.setItem(key, value); } catch { /* storage unavailable */ }
}

const state = {
  token: safeGet("token"),
  email: "",
  tasks: [],
  stats: null,
  tags: [],
  view: safeGet("view") === "list" ? "list" : "board",
  filters: { q: "", priority: "", sort: "created_desc", overdue: false, tag: "", status: "" },
  editing: null,
  dialogTags: [],
  firstRender: true,
  authMode: "login",
};

/* ------------------------------------------------------------------ helpers */

/** Tiny hyperscript helper: h("div", {class: "x", onclick: fn}, child, "text") */
function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value == null || value === false) continue;
    if (key === "class") el.className = value;
    else if (key === "dataset") Object.assign(el.dataset, value);
    else if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else if (key === "style") el.setAttribute("style", value);
    else if (key in el && !key.includes("-")) el[key] = value;
    else el.setAttribute(key, value === true ? "" : value);
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid == null || kid === false) continue;
    el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

const pad = (n) => String(n).padStart(2, "0");
const isoDate = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const todayStr = () => isoDate(new Date());
const tomorrowStr = () => { const d = new Date(); d.setDate(d.getDate() + 1); return isoDate(d); };
const parseDate = (s) => { const [y, m, d] = s.split("-").map(Number); return new Date(y, m - 1, d); };
const shortDate = (s) => parseDate(s).toLocaleDateString(undefined, { day: "numeric", month: "short" });

function dueInfo(task) {
  if (!task.due_date) return null;
  if (task.status === "done") return { text: shortDate(task.due_date), cls: "" };
  const today = todayStr();
  if (task.due_date < today) return { text: `Overdue ${shortDate(task.due_date)}`, cls: "overdue" };
  if (task.due_date === today) return { text: "Due today", cls: "today" };
  if (task.due_date === tomorrowStr()) return { text: "Due tomorrow", cls: "" };
  return { text: `Due ${shortDate(task.due_date)}`, cls: "" };
}

function ticks(priority) {
  const n = PRIORITY_RANK[priority] || 2;
  return h(
    "span",
    { class: "ticks", role: "img", "aria-label": `${PRIORITY_LABEL[priority]} priority`, title: `${PRIORITY_LABEL[priority]} priority` },
    [1, 2, 3].map((i) => h("i", { class: i <= n ? "on" : "" }))
  );
}

function toast(message, { error = false, action = null } = {}) {
  const el = h("div", { class: "toast" + (error ? " error" : "") }, message);
  if (action) {
    el.append(h("button", { type: "button", onclick: () => { el.remove(); action.run(); } }, action.label));
  }
  $("#toasts").append(el);
  setTimeout(() => el.remove(), action ? 7000 : 3500);
}

async function api(path, { method = "GET", json, form, raw = false } = {}) {
  const headers = {};
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  let body;
  if (json !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(json);
  } else if (form) {
    body = new URLSearchParams(form);
  }
  const res = await fetch(`/api${path}`, { method, headers, body });
  if (res.status === 401 && state.token) {
    signOut(true);
    throw new Error("Your session expired. Log in again.");
  }
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    const detail = Array.isArray(data.detail)
      ? data.detail.map((d) => (d.msg || "").replace(/^Value error, /, "")).join(". ")
      : data.detail;
    throw new Error(detail || `Something went wrong (error ${res.status}).`);
  }
  if (raw) return res;
  return res.status === 204 ? null : res.json();
}

/* --------------------------------------------------------------- auth view */

function showAuth() {
  $("#app-view").classList.add("hidden");
  $("#auth-view").classList.remove("hidden");
  $("#email").focus();
}

function setAuthMode(mode) {
  state.authMode = mode;
  const register = mode === "register";
  $("#tab-login").setAttribute("aria-selected", String(!register));
  $("#tab-register").setAttribute("aria-selected", String(register));
  $("#auth-submit").textContent = register ? "Create account" : "Log in";
  $("#password").autocomplete = register ? "new-password" : "current-password";
  $("#password-hint").hidden = !register;
  $("#auth-error").textContent = "";
}

$("#tab-login").addEventListener("click", () => setAuthMode("login"));
$("#tab-register").addEventListener("click", () => setAuthMode("register"));

$("#auth-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const error = $("#auth-error");
  error.textContent = "";
  const email = $("#email").value.trim();
  const password = $("#password").value;
  if (!email || !password) { error.textContent = "Enter your email and password."; return; }
  if (state.authMode === "register" && password.length < 8) {
    error.textContent = "Use a password with at least 8 characters.";
    return;
  }
  const button = $("#auth-submit");
  button.disabled = true;
  try {
    if (state.authMode === "register") {
      await api("/auth/register", { method: "POST", json: { email, password } });
    }
    const data = await api("/auth/login", { method: "POST", form: { username: email, password } });
    state.token = data.access_token;
    safeSet("token", state.token);
    $("#password").value = "";
    await enterApp();
  } catch (ex) {
    error.textContent = ex.message;
  } finally {
    button.disabled = false;
  }
});

function signOut(expired = false) {
  state.token = null;
  state.tasks = [];
  state.stats = null;
  safeSet("token", null);
  $$("dialog[open]").forEach((d) => d.close());
  showAuth();
  if (expired) toast("Your session expired. Log in again.", { error: true });
}

async function enterApp() {
  const me = await api("/auth/me");
  state.email = me.email;
  state.firstRender = true;
  $("#auth-view").classList.add("hidden");
  $("#app-view").classList.remove("hidden");
  await refresh();
}

/* ------------------------------------------------------------------- data */

let refreshSeq = 0;

async function refresh() {
  if (!state.token) return;
  const seq = ++refreshSeq;
  const f = state.filters;
  const params = new URLSearchParams({ limit: String(TASK_LIMIT), sort: f.sort, today: todayStr() });
  if (f.q) params.set("q", f.q);
  if (f.priority) params.set("priority", f.priority);
  if (f.overdue) params.set("overdue", "true");
  try {
    const [tasks, stats, tags] = await Promise.all([
      api(`/tasks?${params}`),
      api(`/tasks/stats?today=${todayStr()}`),
      api("/tasks/tags"),
    ]);
    if (seq !== refreshSeq) return; // a newer request replaced this one
    state.tasks = tasks;
    state.stats = stats;
    state.tags = tags;
    if (f.tag && !tags.some((t) => t.tag === f.tag)) f.tag = "";
    render();
  } catch (ex) {
    if (state.token) toast(ex.message, { error: true });
  }
}

const visibleTasks = () =>
  state.tasks.filter((t) => !state.filters.tag || (t.tags || []).includes(state.filters.tag));

const filtersActive = () => {
  const f = state.filters;
  return Boolean(f.q || f.priority || f.overdue || f.tag || f.status);
};

async function moveTask(id, status) {
  const task = state.tasks.find((t) => t.id === id);
  if (!task || task.status === status) return;
  const previous = task.status;
  task.status = status; // optimistic: update the screen first
  render();
  try {
    await api(`/tasks/${id}`, { method: "PATCH", json: { status } });
    await refresh();
  } catch (ex) {
    task.status = previous;
    toast(ex.message, { error: true });
    refresh();
  }
}

async function clearCompleted() {
  const done = state.stats ? state.stats.by_status.done : 0;
  if (!done) { toast("There are no completed tasks to delete."); return; }
  if (!window.confirm(`Delete ${done} completed ${done === 1 ? "task" : "tasks"}? This can't be undone.`)) return;
  try {
    const result = await api("/tasks/completed", { method: "DELETE" });
    toast(`Deleted ${result.deleted} completed ${result.deleted === 1 ? "task" : "tasks"}`);
    await refresh();
  } catch (ex) {
    toast(ex.message, { error: true });
  }
}

async function restoreTask(task) {
  try {
    await api("/tasks", {
      method: "POST",
      json: {
        title: task.title,
        description: task.description,
        status: task.status,
        priority: task.priority,
        due_date: task.due_date,
        tags: task.tags,
      },
    });
    toast("Task restored");
    await refresh();
  } catch (ex) {
    toast(ex.message, { error: true });
  }
}

/* --------------------------------------------------------------- rendering */

function render() {
  renderPipeline();
  renderFilters();
  if (state.view === "board") renderBoard();
  else renderList();
  state.firstRender = false;
}

function renderPipeline() {
  const s = state.stats;
  if (!s) return;
  const strip = $("#strip");
  const counts = [
    ["todo", s.by_status.todo],
    ["progress", s.by_status.in_progress],
    ["done", s.by_status.done],
  ];
  strip.classList.toggle("enter", state.firstRender);
  strip.classList.toggle("empty", s.total === 0);
  strip.setAttribute(
    "aria-label",
    `${s.by_status.todo} to do, ${s.by_status.in_progress} in progress, ${s.by_status.done} done`
  );
  strip.replaceChildren(
    ...counts.map(([cls, n]) => h("span", { class: `seg ${cls}${n === 0 ? " none" : ""}`, style: `flex-grow:${n}` }))
  );

  const summary = $("#pipeline-summary");
  const parts = [];
  if (s.total === 0) {
    parts.push("No tasks yet. Add your first task to start the pipeline.");
  } else {
    parts.push(`${s.by_status.done} of ${s.total} done (${s.completion_rate}%)`);
    if (s.overdue) parts.push(h("span", { class: "alert" }, `${s.overdue} overdue`));
    if (s.due_today) parts.push(`${s.due_today} due today`);
    if (s.due_soon) parts.push(`${s.due_soon} due this week`);
  }
  if (state.tasks.length >= TASK_LIMIT) parts.push(`showing the first ${TASK_LIMIT} matches`);
  summary.replaceChildren(...parts.flatMap((p, i) => (i ? [", ", p] : [p])));

  $("#legend").replaceChildren(
    ...STATUSES.map((st) =>
      h(
        "button",
        {
          type: "button",
          "aria-pressed": String(state.filters.status === st.id),
          title: state.filters.status === st.id ? "Show all stages" : `Show only ${st.label.toLowerCase()}`,
          onclick: () => {
            state.filters.status = state.filters.status === st.id ? "" : st.id;
            render();
          },
        },
        h("span", { class: `dot ${st.id}` }),
        st.label,
        h("b", {}, String(s.by_status[st.id]))
      )
    )
  );
}

function renderFilters() {
  const f = state.filters;
  $("#f-priority").value = f.priority;
  $("#f-sort").value = f.sort;
  $("#f-overdue").setAttribute("aria-pressed", String(f.overdue));
  $("#f-clear").classList.toggle("hidden", !filtersActive());
  $("#f-tags").replaceChildren(
    ...state.tags.slice(0, 12).map(({ tag, count }) =>
      h(
        "button",
        {
          type: "button",
          class: "tag",
          title: `${count} ${count === 1 ? "task" : "tasks"}`,
          "aria-pressed": String(f.tag === tag),
          onclick: () => { state.filters.tag = f.tag === tag ? "" : tag; render(); },
        },
        tag
      )
    )
  );
}

function emptyText(column) {
  if (filtersActive()) return "No tasks match these filters.";
  return column ? column.empty : "You have no tasks yet. Add one to get started.";
}

function taskCard(task) {
  const due = dueInfo(task);
  const tags = task.tags || [];
  const open = () => openDialog(task);
  return h(
    "article",
    {
      class: "card" + (task.status === "done" ? " done" : ""),
      draggable: true,
      tabindex: "0",
      "aria-label": `Edit task: ${task.title}`,
      onclick: open,
      onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(); } },
      ondragstart: (e) => {
        e.dataTransfer.setData("text/plain", String(task.id));
        e.dataTransfer.effectAllowed = "move";
        e.currentTarget.classList.add("dragging");
      },
      ondragend: (e) => e.currentTarget.classList.remove("dragging"),
    },
    h("div", { class: "card-top" }, h("h4", {}, task.title), h("span", { class: "task-id" }, `#${task.id}`)),
    task.description ? h("p", { class: "desc" }, task.description) : null,
    h(
      "div",
      { class: "card-meta" },
      ticks(task.priority),
      due ? h("span", { class: `due ${due.cls}` }, due.text) : null,
      tags.slice(0, 3).map((t) => h("span", { class: "tag" }, t)),
      tags.length > 3 ? h("span", { class: "muted" }, `+${tags.length - 3}`) : null
    )
  );
}

function renderBoard() {
  const board = $("#board");
  const columns = state.filters.status ? STATUSES.filter((s) => s.id === state.filters.status) : STATUSES;
  const tasks = visibleTasks();
  board.classList.toggle("single", columns.length === 1);

  board.replaceChildren(
    ...columns.map((col) => {
      const items = tasks.filter((t) => t.status === col.id);
      return h(
        "section",
        {
          class: "column",
          "aria-label": col.label,
          ondragover: (e) => { e.preventDefault(); e.dataTransfer.dropEffect = "move"; e.currentTarget.classList.add("drop"); },
          ondragleave: (e) => { if (!e.currentTarget.contains(e.relatedTarget)) e.currentTarget.classList.remove("drop"); },
          ondrop: (e) => {
            e.preventDefault();
            e.currentTarget.classList.remove("drop");
            moveTask(Number(e.dataTransfer.getData("text/plain")), col.id);
          },
        },
        h(
          "header",
          { class: "column-head" },
          h("span", { class: `dot ${col.id}` }),
          h("h3", {}, col.label),
          h("span", { class: "count" }, String(items.length)),
          h("span", { class: "spacer" }),
          col.id === "done" && items.length
            ? h("button", { type: "button", class: "link", onclick: clearCompleted }, "Clear all")
            : h("button", { type: "button", class: "icon-btn", "aria-label": `Add a task to ${col.label}`, onclick: () => openDialog(null, col.id) }, "Add")
        ),
        h("div", { class: "column-body" }, items.length ? items.map(taskCard) : h("p", { class: "empty-note" }, emptyText(col)))
      );
    })
  );
}

function renderList() {
  const list = $("#list");
  let tasks = visibleTasks();
  if (state.filters.status) tasks = tasks.filter((t) => t.status === state.filters.status);
  if (!tasks.length) {
    list.replaceChildren(h("p", { class: "empty-note" }, emptyText()));
    return;
  }
  list.replaceChildren(
    h(
      "div",
      { class: "row head" },
      h("span"),
      h("span", {}, "Task"),
      h("span", { class: "prio" }, "Priority"),
      h("span", { class: "due-cell" }, "Due"),
      h("span", {}, "Status")
    ),
    ...tasks.map((task) => {
      const due = dueInfo(task);
      const open = () => openDialog(task);
      return h(
        "div",
        {
          class: "row" + (task.status === "done" ? " done" : ""),
          tabindex: "0",
          onclick: open,
          onkeydown: (e) => { if (e.key === "Enter" && e.target === e.currentTarget) open(); },
        },
        h("input", {
          type: "checkbox",
          checked: task.status === "done",
          "aria-label": `Mark "${task.title}" as done`,
          onclick: (e) => e.stopPropagation(),
          onchange: (e) => moveTask(task.id, e.target.checked ? "done" : "todo"),
        }),
        h(
          "div",
          { class: "title" },
          h("strong", {}, task.title),
          (task.tags || []).length ? h("div", { class: "tags" }, task.tags.map((t) => h("span", { class: "tag" }, t))) : null
        ),
        h("span", { class: "prio" }, ticks(task.priority), PRIORITY_LABEL[task.priority]),
        h("span", { class: `due-cell due ${due ? due.cls : ""}` }, due ? due.text : ""),
        h(
          "select",
          {
            "aria-label": `Status of ${task.title}`,
            onclick: (e) => e.stopPropagation(),
            onchange: (e) => moveTask(task.id, e.target.value),
          },
          STATUSES.map((s) => h("option", { value: s.id, selected: s.id === task.status }, s.label))
        )
      );
    })
  );
}

function setView(view) {
  state.view = view;
  safeSet("view", view);
  $("#view-board").setAttribute("aria-pressed", String(view === "board"));
  $("#view-list").setAttribute("aria-pressed", String(view === "list"));
  $("#board").classList.toggle("hidden", view !== "board");
  $("#list").classList.toggle("hidden", view !== "list");
  if (state.stats) render();
}

/* ------------------------------------------------------------- task dialog */

const taskDialog = $("#task-dialog");

function renderDialogTags() {
  const box = $("#t-tags");
  $$(".tag", box).forEach((el) => el.remove());
  const input = $("#t-tag-input");
  state.dialogTags.forEach((tag) => {
    box.insertBefore(
      h(
        "span",
        { class: "tag" },
        tag,
        h(
          "button",
          {
            type: "button",
            "aria-label": `Remove tag ${tag}`,
            onclick: () => { state.dialogTags = state.dialogTags.filter((t) => t !== tag); renderDialogTags(); },
          },
          "×"
        )
      ),
      input
    );
  });
}

/** Returns true if the tag was accepted (or the input was empty). */
function addTag(raw) {
  const tag = raw.replace(/,/g, "").trim().toLowerCase();
  const error = $("#task-error");
  if (!tag) return true;
  if (state.dialogTags.includes(tag)) return true;
  if (tag.length > 24) { error.textContent = "Each tag can be at most 24 characters."; return false; }
  if (state.dialogTags.length >= 8) { error.textContent = "Use at most 8 tags per task."; return false; }
  error.textContent = "";
  state.dialogTags.push(tag);
  renderDialogTags();
  return true;
}

$("#t-tag-input").addEventListener("keydown", (e) => {
  const input = e.target;
  if (e.key === "Enter" || e.key === ",") {
    e.preventDefault();
    if (addTag(input.value)) input.value = "";
  } else if (e.key === "Backspace" && !input.value && state.dialogTags.length) {
    state.dialogTags.pop();
    renderDialogTags();
  }
});

function resetDeleteButton() {
  const button = $("#t-delete");
  button.dataset.confirm = "";
  button.textContent = "Delete task";
}

function openDialog(task = null, status = "todo") {
  state.editing = task;
  $("#task-dialog-title").textContent = task ? "Edit task" : "New task";
  $("#t-save").textContent = task ? "Save changes" : "Add task";
  $("#t-title").value = task ? task.title : "";
  $("#t-desc").value = task && task.description ? task.description : "";
  $("#t-status").value = task ? task.status : status;
  $("#t-priority").value = task ? task.priority : "medium";
  $("#t-due").value = task && task.due_date ? task.due_date : "";
  state.dialogTags = [...(task ? task.tags || [] : [])];
  $("#t-tag-input").value = "";
  renderDialogTags();
  $("#task-error").textContent = "";
  resetDeleteButton();
  $("#t-delete").classList.toggle("hidden", !task);
  taskDialog.showModal();
  $("#t-title").focus();
}

$("#task-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const error = $("#task-error");
  error.textContent = "";
  if (!addTag($("#t-tag-input").value)) return;
  $("#t-tag-input").value = "";

  const title = $("#t-title").value.trim();
  if (!title) { error.textContent = "Enter a title for the task."; $("#t-title").focus(); return; }

  const payload = {
    title,
    description: $("#t-desc").value.trim() || null,
    status: $("#t-status").value,
    priority: $("#t-priority").value,
    due_date: $("#t-due").value || null,
    tags: state.dialogTags,
  };
  const button = $("#t-save");
  button.disabled = true;
  try {
    const editing = state.editing;
    if (editing) await api(`/tasks/${editing.id}`, { method: "PATCH", json: payload });
    else await api("/tasks", { method: "POST", json: payload });
    taskDialog.close();
    toast(editing ? "Changes saved" : "Task added");
    await refresh();
  } catch (ex) {
    error.textContent = ex.message;
  } finally {
    button.disabled = false;
  }
});

$("#t-delete").addEventListener("click", async () => {
  const button = $("#t-delete");
  if (button.dataset.confirm !== "1") {
    button.dataset.confirm = "1";
    button.textContent = "Confirm delete";
    return;
  }
  const task = state.editing;
  try {
    await api(`/tasks/${task.id}`, { method: "DELETE" });
    taskDialog.close();
    toast("Task deleted", { action: { label: "Undo", run: () => restoreTask(task) } });
    await refresh();
  } catch (ex) {
    $("#task-error").textContent = ex.message;
  }
});

/* ---------------------------------------------------------- account dialog */

const accountDialog = $("#account-dialog");

$("#account").addEventListener("click", () => {
  $("#account-email").textContent = `Signed in as ${state.email}`;
  $("#password-form").reset();
  $("#password-error").textContent = "";
  accountDialog.showModal();
});

$("#password-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const error = $("#password-error");
  error.textContent = "";
  const current_password = $("#p-current").value;
  const new_password = $("#p-new").value;
  if (!current_password) { error.textContent = "Enter your current password."; return; }
  if (new_password.length < 8) { error.textContent = "Use a new password with at least 8 characters."; return; }
  try {
    await api("/auth/password", { method: "PUT", json: { current_password, new_password } });
    $("#password-form").reset();
    toast("Password updated");
  } catch (ex) {
    error.textContent = ex.message;
  }
});

$("#export").addEventListener("click", async () => {
  try {
    const res = await api("/tasks/export.csv", { raw: true });
    const url = URL.createObjectURL(await res.blob());
    const link = h("a", { href: url, download: "taskflow-tasks.csv" });
    document.body.append(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
    toast("Tasks downloaded");
  } catch (ex) {
    toast(ex.message, { error: true });
  }
});

$("#clear-done").addEventListener("click", async () => {
  accountDialog.close();
  await clearCompleted();
});

$("#logout").addEventListener("click", () => signOut());

/* --------------------------------------------------------- dialogs (shared) */

$$("[data-close]").forEach((button) => button.addEventListener("click", () => button.closest("dialog").close()));

// Clicking the dimmed backdrop closes a dialog; clicks on its own padding do not.
$$("dialog").forEach((dialog) =>
  dialog.addEventListener("mousedown", (e) => {
    if (e.target !== dialog) return;
    const r = dialog.getBoundingClientRect();
    const outside = e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    if (outside) dialog.close();
  })
);

/* ------------------------------------------------------------ toolbar, theme */

$("#new-task").addEventListener("click", () => openDialog());
$("#view-board").addEventListener("click", () => setView("board"));
$("#view-list").addEventListener("click", () => setView("list"));

let searchTimer;
$("#search").addEventListener("input", (e) => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => { state.filters.q = e.target.value.trim(); refresh(); }, 250);
});

$("#f-priority").addEventListener("change", (e) => { state.filters.priority = e.target.value; refresh(); });
$("#f-sort").addEventListener("change", (e) => { state.filters.sort = e.target.value; refresh(); });
$("#f-overdue").addEventListener("click", () => { state.filters.overdue = !state.filters.overdue; refresh(); });
$("#f-clear").addEventListener("click", () => {
  Object.assign(state.filters, { q: "", priority: "", overdue: false, tag: "", status: "" });
  $("#search").value = "";
  refresh();
});

const prefersDark = window.matchMedia("(prefers-color-scheme: dark)");
const currentTheme = () => document.documentElement.dataset.theme || (prefersDark.matches ? "dark" : "light");
function updateThemeButton() {
  $("#theme").textContent = currentTheme() === "dark" ? "Light" : "Dark";
}
$("#theme").addEventListener("click", () => {
  const next = currentTheme() === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  safeSet("theme", next);
  updateThemeButton();
});
prefersDark.addEventListener("change", updateThemeButton);

// Keyboard shortcuts: "/" focuses search, "n" starts a new task.
document.addEventListener("keydown", (e) => {
  if (!state.token || e.metaKey || e.ctrlKey || e.altKey) return;
  if ($("dialog[open]")) return;
  const el = e.target;
  const typing = ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName) || el.isContentEditable;
  if (typing) {
    if (e.key === "Escape" && el.id === "search") el.blur();
    return;
  }
  if (e.key === "/") { e.preventDefault(); $("#search").focus(); }
  else if (e.key === "n") { e.preventDefault(); openDialog(); }
});

/* -------------------------------------------------------------------- start */

(async function boot() {
  updateThemeButton();
  setView(state.view);
  setAuthMode("login");
  if (!state.token) { showAuth(); return; }
  try {
    await enterApp();
  } catch {
    state.token = null;
    safeSet("token", null);
    showAuth();
  }
})();
