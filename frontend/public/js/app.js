import { api, ApiError, session, setToken } from "./api.js";
import { dueInfo, ticks } from "./components.js";
import { describeActivity, renderInsights } from "./insights.js";
import {
  ROLE_LABEL, ROLE_RANK, STATUSES, TASK_LIMIT, VIEWS,
  canDeleteTask, canEdit, defaultFilters, filtersActive, isAdmin, isOwner, role, state,
} from "./state.js";
import {
  $, $$, avatar, dayLabel, displayName, h, plural, safeGet, safeSet, timeAgo, toast, todayStr,
} from "./util.js";

/* =====================================================================
   TaskFlow front end. No build step, no framework.
   ===================================================================== */

const base = () => `/workspaces/${state.ws.id}`;

/* ------------------------------------------------------------ auth view */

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
  $("#name-field").classList.toggle("hidden", !register);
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
      const name = $("#reg-name").value.trim();
      await api("/auth/register", { method: "POST", json: { email, password, name: name || null } });
    }
    const data = await api("/auth/login", { method: "POST", form: { username: email, password } });
    setToken(data.access_token);
    $("#password").value = "";
    await enterApp();
  } catch (ex) {
    error.textContent = ex.message;
  } finally {
    button.disabled = false;
  }
});

function signOut(expired = false) {
  setToken(null);
  Object.assign(state, {
    me: null, workspaces: [], ws: null, members: [], tasks: [], stats: null, tags: [],
    filters: defaultFilters(), activity: { items: [], done: false, loading: false },
  });
  $$("dialog[open]").forEach((d) => d.close());
  showAuth();
  if (expired) toast("Your session expired. Log in again.", { error: true });
}
session.onExpired = () => signOut(true);

async function enterApp() {
  state.me = await api("/auth/me");
  $("#auth-view").classList.add("hidden");
  $("#app-view").classList.remove("hidden");
  await loadWorkspaces();
}

/* ------------------------------------------------------------ workspaces */

async function loadWorkspaces(preferId) {
  let list = await api("/workspaces");
  if (!list.length) {
    await api("/workspaces", { method: "POST", json: { name: "My workspace" } });
    list = await api("/workspaces");
  }
  state.workspaces = list;
  const wanted = preferId ?? (state.ws ? state.ws.id : Number(safeGet("workspace")));
  const pick = list.find((w) => w.id === wanted) || list[0];
  if (state.ws && state.ws.id === pick.id) {
    state.ws = pick; // same workspace: just pick up a new name or role
    renderWorkspaceSelect();
    applyPermissions();
    render();
  } else {
    await selectWorkspace(pick.id);
  }
}

async function selectWorkspace(id) {
  state.ws = state.workspaces.find((w) => w.id === id);
  safeSet("workspace", String(id));
  state.filters = defaultFilters(state.filters.sort);
  state.tasks = []; state.stats = null; state.tags = []; state.members = [];
  state.activity = { items: [], done: false, loading: false };
  state.firstRender = true;
  $("#search").value = "";
  renderWorkspaceSelect();
  applyPermissions();
  setView(state.view, { load: false });
  await Promise.all([loadMembers(), refresh()]);
}

function renderWorkspaceSelect() {
  $("#workspace").replaceChildren(
    ...state.workspaces.map((w) => h("option", { value: String(w.id), selected: w.id === state.ws.id }, w.name)),
    h("option", { value: "__new__" }, "New workspace…")
  );
  $("#workspace").value = String(state.ws.id);
}

function applyPermissions() {
  $("#role-badge").textContent = ROLE_LABEL[role()];
  $("#new-task").classList.toggle("hidden", !canEdit());
}

async function loadMembers() {
  try {
    state.members = await api(`${base()}/members`);
  } catch (ex) {
    toast(ex.message, { error: true });
  }
  renderAssigneeFilter();
}

$("#workspace").addEventListener("change", (e) => {
  if (e.target.value === "__new__") {
    $("#new-ws-name").value = "";
    $("#workspace-error").textContent = "";
    $("#workspace-dialog").showModal();
    $("#new-ws-name").focus();
  } else {
    selectWorkspace(Number(e.target.value));
  }
});

// Closing the "new workspace" dialog without creating one puts the picker back.
$("#workspace-dialog").addEventListener("close", () => {
  if (state.ws) $("#workspace").value = String(state.ws.id);
});

$("#workspace-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const name = $("#new-ws-name").value.trim();
  if (!name) { $("#workspace-error").textContent = "Enter a name for the workspace."; return; }
  try {
    const created = await api("/workspaces", { method: "POST", json: { name } });
    $("#workspace-dialog").close();
    toast("Workspace created");
    await loadWorkspaces(created.id);
  } catch (ex) {
    $("#workspace-error").textContent = ex.message;
  }
});

/* ------------------------------------------------------------------- data */

let refreshSeq = 0;

async function refresh() {
  if (!session.token || !state.ws) return;
  const seq = ++refreshSeq;
  const wsId = state.ws.id;
  const f = state.filters;
  const params = new URLSearchParams({ limit: String(TASK_LIMIT), sort: f.sort, today: todayStr() });
  if (f.q) params.set("q", f.q);
  if (f.priority) params.set("priority", f.priority);
  if (f.assignee) params.set("assignee", f.assignee);
  if (f.overdue) params.set("overdue", "true");
  try {
    const [tasks, stats, tags] = await Promise.all([
      api(`${base()}/tasks?${params}`),
      api(`${base()}/tasks/stats?today=${todayStr()}`),
      api(`${base()}/tasks/tags`),
    ]);
    if (seq !== refreshSeq || !state.ws || state.ws.id !== wsId) return; // a newer request replaced this one
    state.tasks = tasks;
    state.stats = stats;
    state.tags = tags;
    if (f.tag && !tags.some((t) => t.tag === f.tag)) f.tag = "";
    render();
    if (state.view === "activity") loadActivity(true);
  } catch (ex) {
    if (!session.token) return;
    if (ex instanceof ApiError && ex.status === 404) {
      // The workspace was deleted, or this person was removed from it.
      toast("You no longer have access to that workspace.", { error: true });
      state.ws = null;
      await loadWorkspaces();
      return;
    }
    toast(ex.message, { error: true });
  }
}

const visibleTasks = () => state.tasks.filter((t) => !state.filters.tag || (t.tags || []).includes(state.filters.tag));

async function moveTask(id, status) {
  const task = state.tasks.find((t) => t.id === id);
  if (!task || task.status === status || !canEdit()) return;
  const previous = task.status;
  task.status = status; // optimistic: update the screen first
  render();
  try {
    await api(`${base()}/tasks/${id}`, { method: "PATCH", json: { status } });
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
  if (!window.confirm(`Delete ${plural(done, "completed task")}? This can't be undone.`)) return;
  try {
    const result = await api(`${base()}/tasks/completed`, { method: "DELETE" });
    toast(`Deleted ${plural(result.deleted, "completed task")}`);
    await refresh();
  } catch (ex) {
    toast(ex.message, { error: true });
  }
}

async function restoreTask(task) {
  try {
    await api(`${base()}/tasks`, {
      method: "POST",
      json: {
        title: task.title,
        description: task.description,
        status: task.status,
        priority: task.priority,
        due_date: task.due_date,
        tags: task.tags,
        assignee_id: task.assignee ? task.assignee.id : null,
      },
    });
    toast("Task restored");
    await refresh();
  } catch (ex) {
    toast(ex.message, { error: true });
  }
}

/* -------------------------------------------------------------- rendering */

function render() {
  if (state.view === "board" || state.view === "list") {
    renderPipeline();
    renderFilters();
    if (state.view === "board") renderBoard(); else renderList();
    state.firstRender = false;
  } else if (state.view === "insights") {
    renderInsightsView();
  } else {
    renderActivityView();
  }
}

function renderPipeline() {
  const s = state.stats;
  if (!s) return;
  const strip = $("#strip");
  const counts = [["todo", s.by_status.todo], ["progress", s.by_status.in_progress], ["done", s.by_status.done]];
  strip.classList.toggle("enter", state.firstRender);
  strip.classList.toggle("empty", s.total === 0);
  strip.setAttribute("aria-label", `${s.by_status.todo} to do, ${s.by_status.in_progress} in progress, ${s.by_status.done} done`);
  strip.replaceChildren(
    ...counts.map(([cls, n]) => {
      const seg = h("span", { class: `seg ${cls}${n === 0 ? " none" : ""}` });
      seg.style.flexGrow = String(n);
      return seg;
    })
  );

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
  $("#pipeline-summary").replaceChildren(...parts.flatMap((p, i) => (i ? [", ", p] : [p])));

  $("#legend").replaceChildren(
    ...STATUSES.map((st) =>
      h(
        "button",
        {
          type: "button",
          "aria-pressed": String(state.filters.status === st.id),
          title: state.filters.status === st.id ? "Show all stages" : `Show only ${st.label.toLowerCase()}`,
          onclick: () => { state.filters.status = state.filters.status === st.id ? "" : st.id; render(); },
        },
        h("span", { class: `dot ${st.id}` }),
        st.label,
        h("b", {}, String(s.by_status[st.id]))
      )
    )
  );
}

function renderAssigneeFilter() {
  const select = $("#f-assignee");
  select.replaceChildren(
    h("option", { value: "" }, "Anyone"),
    h("option", { value: "me" }, "Me"),
    h("option", { value: "unassigned" }, "Unassigned"),
    ...state.members
      .filter((m) => !state.me || m.user_id !== state.me.id)
      .map((m) => h("option", { value: String(m.user_id) }, displayName(m)))
  );
  select.value = state.filters.assignee;
}

function renderFilters() {
  const f = state.filters;
  $("#f-assignee").value = f.assignee;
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
          title: plural(count, "task"),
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
  if (!canEdit()) return "There are no tasks in this workspace yet.";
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
      draggable: canEdit(),
      tabindex: "0",
      "aria-label": `${canEdit() ? "Edit" : "View"} task: ${task.title}`,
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
      tags.length > 3 ? h("span", { class: "muted" }, `+${tags.length - 3}`) : null,
      h("span", { class: "spacer" }),
      task.comment_count ? h("span", { class: "muted", title: plural(task.comment_count, "comment") }, plural(task.comment_count, "comment")) : null,
      task.assignee ? avatar(task.assignee) : null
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
      const dropTarget = canEdit()
        ? {
            ondragover: (e) => { e.preventDefault(); e.dataTransfer.dropEffect = "move"; e.currentTarget.classList.add("drop"); },
            ondragleave: (e) => { if (!e.currentTarget.contains(e.relatedTarget)) e.currentTarget.classList.remove("drop"); },
            ondrop: (e) => {
              e.preventDefault();
              e.currentTarget.classList.remove("drop");
              moveTask(Number(e.dataTransfer.getData("text/plain")), col.id);
            },
          }
        : {};
      let action = null;
      if (col.id === "done" && items.length && isAdmin()) {
        action = h("button", { type: "button", class: "link", onclick: clearCompleted }, "Clear all");
      } else if (canEdit() && col.id !== "done") {
        action = h("button", { type: "button", class: "icon-btn", "aria-label": `Add a task to ${col.label}`, onclick: () => openDialog(null, col.id) }, "Add");
      }
      return h(
        "section",
        { class: "column", "aria-label": col.label, ...dropTarget },
        h(
          "header",
          { class: "column-head" },
          h("span", { class: `dot ${col.id}` }),
          h("h3", {}, col.label),
          h("span", { class: "count" }, String(items.length)),
          h("span", { class: "spacer" }),
          action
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
      h("span", { class: "who-cell" }, "Assignee"),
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
          disabled: !canEdit(),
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
        h("span", { class: "who-cell" }, task.assignee ? [avatar(task.assignee), h("span", {}, displayName(task.assignee))] : h("span", { class: "muted" }, "Unassigned")),
        h("span", { class: "prio" }, ticks(task.priority), { low: "Low", medium: "Medium", high: "High" }[task.priority]),
        h("span", { class: `due-cell due ${due ? due.cls : ""}` }, due ? due.text : ""),
        h(
          "select",
          {
            "aria-label": `Status of ${task.title}`,
            disabled: !canEdit(),
            onclick: (e) => e.stopPropagation(),
            onchange: (e) => moveTask(task.id, e.target.value),
          },
          STATUSES.map((s) => h("option", { value: s.id, selected: s.id === task.status }, s.label))
        )
      );
    })
  );
}

function renderInsightsView() {
  renderInsights($("#insights"), state.stats, {
    onShowOverdue: () => { state.filters.overdue = true; setView("list"); },
    onShowUnassigned: () => { state.filters.assignee = "unassigned"; setView("list"); },
  });
}

function renderActivityView() {
  const feed = state.activity;
  const root = $("#activity");
  if (!feed.items.length) {
    root.replaceChildren(h("p", { class: "empty-note" }, feed.loading ? "Loading activity…" : "No activity yet."));
    return;
  }
  const groups = [];
  for (const item of feed.items) {
    const label = dayLabel(item.created_at);
    if (!groups.length || groups[groups.length - 1].label !== label) groups.push({ label, items: [] });
    groups[groups.length - 1].items.push(item);
  }
  root.replaceChildren(
    ...groups.map((g) =>
      h(
        "section",
        { class: "day" },
        h("h3", {}, g.label),
        h(
          "ul",
          { class: "feed" },
          g.items.map((a) =>
            h(
              "li",
              {},
              avatar(a.actor, { size: "sm" }),
              h("span", { class: "feed-text" }, describeActivity(a)),
              h("time", { class: "muted", datetime: a.created_at, title: new Date(a.created_at).toLocaleString() }, timeAgo(a.created_at))
            )
          )
        )
      )
    ),
    feed.done ? null : h("button", { type: "button", class: "btn btn-quiet", disabled: feed.loading, onclick: () => loadActivity(false) }, feed.loading ? "Loading…" : "Load older activity")
  );
}

async function loadActivity(reset) {
  const feed = state.activity;
  if (feed.loading || !state.ws) return;
  const wsId = state.ws.id;
  feed.loading = true;
  if (reset) { feed.items = []; feed.done = false; }
  if (state.view === "activity") renderActivityView();
  try {
    const rows = await api(`${base()}/activity?limit=50&offset=${feed.items.length}`);
    if (!state.ws || state.ws.id !== wsId) return;
    feed.items.push(...rows);
    feed.done = rows.length < 50;
  } catch (ex) {
    toast(ex.message, { error: true });
  } finally {
    feed.loading = false;
  }
  if (state.view === "activity") renderActivityView();
}

function setView(view, { load = true } = {}) {
  state.view = view;
  safeSet("view", view);
  for (const v of VIEWS) $(`#view-${v}`).setAttribute("aria-pressed", String(v === view));
  const work = view === "board" || view === "list";
  $("#work-views").classList.toggle("hidden", !work);
  $("#board").classList.toggle("hidden", view !== "board");
  $("#list").classList.toggle("hidden", view !== "list");
  $("#insights").classList.toggle("hidden", view !== "insights");
  $("#activity").classList.toggle("hidden", view !== "activity");
  if (!load || !state.ws) return;
  if (view === "activity") loadActivity(true);
  else if (view === "board" || view === "list") refresh(); // filters can change when jumping in from Insights
  else render();
}

/* ------------------------------------------------------------ task dialog */

const taskDialog = $("#task-dialog");
const TASK_FIELDS = ["#t-title", "#t-desc", "#t-status", "#t-priority", "#t-due", "#t-assignee", "#t-tag-input"];

function renderDialogTags() {
  const box = $("#t-tags");
  $$(".tag", box).forEach((el) => el.remove());
  const input = $("#t-tag-input");
  const editable = canEdit();
  state.dialogTags.forEach((tag) => {
    box.insertBefore(
      h(
        "span",
        { class: "tag" },
        tag,
        editable
          ? h("button", {
              type: "button",
              "aria-label": `Remove tag ${tag}`,
              onclick: () => { state.dialogTags = state.dialogTags.filter((t) => t !== tag); renderDialogTags(); },
            }, "×")
          : null
      ),
      input
    );
  });
}

/** Returns true if the tag was accepted (or the input was empty). */
function addTag(raw) {
  const tag = raw.replace(/,/g, "").trim().toLowerCase();
  const error = $("#task-error");
  if (!tag || state.dialogTags.includes(tag)) return true;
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

function fillAssigneeSelect(selectedId) {
  const select = $("#t-assignee");
  select.replaceChildren(
    h("option", { value: "" }, "Unassigned"),
    ...state.members.map((m) => h("option", { value: String(m.user_id) }, displayName(m) + (m.user_id === state.me.id ? " (you)" : "")))
  );
  select.value = selectedId ? String(selectedId) : "";
}

function openDialog(task = null, status = "todo") {
  const editable = canEdit();
  if (!task && !editable) return;
  state.editing = task;
  $("#task-dialog-title").textContent = !editable ? "Task" : task ? "Edit task" : "New task";
  $("#t-save").textContent = task ? "Save changes" : "Add task";
  $("#t-save").classList.toggle("hidden", !editable);
  $("#t-title").value = task ? task.title : "";
  $("#t-desc").value = task && task.description ? task.description : "";
  $("#t-status").value = task ? task.status : status;
  $("#t-priority").value = task ? task.priority : "medium";
  $("#t-due").value = task && task.due_date ? task.due_date : "";
  fillAssigneeSelect(task && task.assignee ? task.assignee.id : null);
  state.dialogTags = [...(task ? task.tags || [] : [])];
  $("#t-tag-input").value = "";
  TASK_FIELDS.forEach((sel) => { $(sel).disabled = !editable; });
  renderDialogTags();
  $("#task-error").textContent = "";
  $("#t-reload").classList.add("hidden");
  resetDeleteButton();
  $("#t-delete").classList.toggle("hidden", !task || !canDeleteTask(task));

  const showComments = !!task;
  $("#comments").classList.toggle("hidden", !showComments);
  $("#comment-composer").classList.toggle("hidden", !editable);
  $("#comment-body").value = "";
  if (showComments) { $("#comments-list").replaceChildren(); loadComments(); }

  if (!taskDialog.open) taskDialog.showModal();
  if (editable) $("#t-title").focus();
}

$("#task-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!canEdit()) return;
  const error = $("#task-error");
  error.textContent = "";
  $("#t-reload").classList.add("hidden");
  if (!addTag($("#t-tag-input").value)) return;
  $("#t-tag-input").value = "";

  const title = $("#t-title").value.trim();
  if (!title) { error.textContent = "Enter a title for the task."; $("#t-title").focus(); return; }

  const editing = state.editing;
  const payload = {
    title,
    description: $("#t-desc").value.trim() || null,
    status: $("#t-status").value,
    priority: $("#t-priority").value,
    due_date: $("#t-due").value || null,
    tags: state.dialogTags,
    assignee_id: $("#t-assignee").value ? Number($("#t-assignee").value) : null,
  };
  if (editing) payload.expected_version = editing.version; // detect edits made by someone else meanwhile
  const button = $("#t-save");
  button.disabled = true;
  try {
    if (editing) await api(`${base()}/tasks/${editing.id}`, { method: "PATCH", json: payload });
    else await api(`${base()}/tasks`, { method: "POST", json: payload });
    taskDialog.close();
    toast(editing ? "Changes saved" : "Task added");
    await refresh();
  } catch (ex) {
    error.textContent = ex.message;
    if (ex instanceof ApiError && ex.status === 409) {
      $("#t-reload").classList.remove("hidden");
      refresh();
    }
  } finally {
    button.disabled = false;
  }
});

// After a conflict: discard what's on screen and show the version saved by the other person.
$("#t-reload").addEventListener("click", async () => {
  try {
    const latest = await api(`${base()}/tasks/${state.editing.id}`);
    openDialog(latest);
  } catch (ex) {
    $("#task-error").textContent = ex.message;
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
    await api(`${base()}/tasks/${task.id}`, { method: "DELETE" });
    taskDialog.close();
    toast("Task deleted", { action: { label: "Undo", run: () => restoreTask(task) } });
    await refresh();
  } catch (ex) {
    $("#task-error").textContent = ex.message;
  }
});

/* ---------------------------------------------------------------- comments */

const canDeleteComment = (c) => isAdmin() || (canEdit() && c.author && c.author.id === state.me.id);

function renderComments(list) {
  $("#comments-title").textContent = list.length ? `Comments (${list.length})` : "Comments";
  $("#comments-list").replaceChildren(
    ...(list.length
      ? list.map((c) =>
          h(
            "div",
            { class: "comment" },
            avatar(c.author, { size: "sm" }),
            h(
              "div",
              { class: "comment-main" },
              h(
                "div",
                { class: "comment-head" },
                h("strong", {}, displayName(c.author)),
                h("span", { class: "muted", title: new Date(c.created_at).toLocaleString() }, timeAgo(c.created_at)),
                canDeleteComment(c) ? h("button", { type: "button", class: "link small", onclick: () => deleteComment(c) }, "Delete") : null
              ),
              h("p", {}, c.body)
            )
          )
        )
      : [h("p", { class: "empty-note" }, "No comments yet.")])
  );
}

async function loadComments() {
  const task = state.editing;
  if (!task) return;
  try {
    const list = await api(`${base()}/tasks/${task.id}/comments`);
    if (state.editing && state.editing.id === task.id) renderComments(list);
  } catch (ex) {
    $("#comments-list").textContent = ex.message;
  }
}

async function addComment() {
  const body = $("#comment-body").value.trim();
  if (!body || !state.editing) return;
  const button = $("#comment-add");
  button.disabled = true;
  try {
    await api(`${base()}/tasks/${state.editing.id}/comments`, { method: "POST", json: { body } });
    $("#comment-body").value = "";
    await loadComments();
    refresh(); // updates the comment count on the card
  } catch (ex) {
    $("#task-error").textContent = ex.message;
  } finally {
    button.disabled = false;
  }
}

async function deleteComment(comment) {
  try {
    await api(`${base()}/tasks/${state.editing.id}/comments/${comment.id}`, { method: "DELETE" });
    await loadComments();
    refresh();
  } catch (ex) {
    $("#task-error").textContent = ex.message;
  }
}

$("#comment-add").addEventListener("click", addComment);
$("#comment-body").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); addComment(); }
});

/* ------------------------------------------------------------- team dialog */

const teamDialog = $("#team-dialog");
const rolesUpTo = (mine) => Object.keys(ROLE_RANK).filter((r) => ROLE_RANK[r] <= ROLE_RANK[mine]);

function renderMembers() {
  const mine = role();
  $("#members").replaceChildren(
    ...state.members.map((m) => {
      const isMe = m.user_id === state.me.id;
      const person = { name: m.name, email: m.email };
      const editable = isAdmin() && ROLE_RANK[m.role] <= ROLE_RANK[mine];
      return h(
        "div",
        { class: "member" },
        avatar(person),
        h("div", { class: "who" }, h("strong", {}, displayName(person) + (isMe ? " (you)" : "")), h("span", { class: "muted" }, m.email)),
        editable
          ? h("select", { "aria-label": `Role for ${displayName(person)}`, onchange: (e) => changeRole(m, e.target.value) },
              rolesUpTo(mine).map((r) => h("option", { value: r, selected: r === m.role }, ROLE_LABEL[r])))
          : h("span", { class: "badge" }, ROLE_LABEL[m.role]),
        editable && !isMe ? h("button", { type: "button", class: "link small danger", onclick: () => removeMember(m) }, "Remove") : null
      );
    })
  );
}

function renderTeamControls() {
  const admin = isAdmin();
  $("#ws-name").value = state.ws.name;
  $("#ws-rename-form").classList.toggle("hidden", !admin);
  $("#member-add-form").classList.toggle("hidden", !admin);
  $("#member-hint").classList.toggle("hidden", !admin);
  $("#data-section").classList.toggle("hidden", !admin);
  $("#delete-ws").classList.toggle("hidden", !isOwner());
  $("#m-role").replaceChildren(...rolesUpTo(role()).map((r) => h("option", { value: r, selected: r === "member" }, ROLE_LABEL[r])));
  $("#m-role").value = "member";
  $("#team-title").textContent = `Team: ${state.ws.name}`;
  renderMembers();
}

async function reloadWorkspaceList() {
  state.workspaces = await api("/workspaces");
  state.ws = state.workspaces.find((w) => w.id === state.ws.id) || state.ws;
  renderWorkspaceSelect();
}

$("#team").addEventListener("click", async () => {
  $("#team-error").textContent = "";
  $("#m-email").value = "";
  await loadMembers();
  renderTeamControls();
  teamDialog.showModal();
});

$("#ws-rename-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const error = $("#team-error");
  error.textContent = "";
  const name = $("#ws-name").value.trim();
  if (!name) { error.textContent = "Enter a name for the workspace."; return; }
  try {
    await api(base(), { method: "PATCH", json: { name } });
    await reloadWorkspaceList();
    renderTeamControls();
    toast("Workspace renamed");
  } catch (ex) {
    error.textContent = ex.message;
  }
});

$("#member-add-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const error = $("#team-error");
  error.textContent = "";
  const email = $("#m-email").value.trim();
  if (!email) { error.textContent = "Enter the email address of the person to add."; return; }
  try {
    await api(`${base()}/members`, { method: "POST", json: { email, role: $("#m-role").value } });
    $("#m-email").value = "";
    await Promise.all([loadMembers(), reloadWorkspaceList()]);
    renderMembers();
    toast("Member added");
  } catch (ex) {
    error.textContent = ex.message;
  }
});

async function changeRole(member, newRole) {
  const error = $("#team-error");
  error.textContent = "";
  try {
    await api(`${base()}/members/${member.user_id}`, { method: "PATCH", json: { role: newRole } });
    await loadMembers();
    toast("Role updated");
  } catch (ex) {
    error.textContent = ex.message;
  }
  renderMembers(); // also resets the dropdown if the change was refused
}

async function removeMember(member) {
  if (!window.confirm(`Remove ${displayName(member)} from this workspace? Their tasks become unassigned.`)) return;
  try {
    await api(`${base()}/members/${member.user_id}`, { method: "DELETE" });
    await Promise.all([loadMembers(), reloadWorkspaceList(), refresh()]);
    renderMembers();
    toast("Member removed");
  } catch (ex) {
    $("#team-error").textContent = ex.message;
  }
}

async function leaveWorkspaceFlow(message, request) {
  try {
    await request();
  } catch (ex) {
    $("#team-error").textContent = ex.message;
    return;
  }
  teamDialog.close();
  toast(message);
  state.ws = null;
  await loadWorkspaces();
}

$("#leave-ws").addEventListener("click", () => {
  if (!window.confirm(`Leave "${state.ws.name}"? You will lose access to its tasks.`)) return;
  leaveWorkspaceFlow("You left the workspace", () => api(`${base()}/members/${state.me.id}`, { method: "DELETE" }));
});

$("#delete-ws").addEventListener("click", () => {
  const typed = window.prompt(`This permanently deletes "${state.ws.name}" with all its tasks, comments and history.\n\nType the workspace name to confirm.`);
  if (typed === null) return;
  if (typed.trim() !== state.ws.name) { $("#team-error").textContent = "The name you typed doesn't match, so nothing was deleted."; return; }
  leaveWorkspaceFlow("Workspace deleted", () => api(base(), { method: "DELETE" }));
});

$("#export").addEventListener("click", async () => {
  try {
    const res = await api(`${base()}/tasks/export.csv`, { raw: true });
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
  teamDialog.close();
  await clearCompleted();
});

/* ---------------------------------------------------------- account dialog */

const accountDialog = $("#account-dialog");

$("#account").addEventListener("click", () => {
  $("#account-email").textContent = `Signed in as ${state.me.email}`;
  $("#acc-name").value = state.me.name || "";
  $("#password-form").reset();
  $("#password-error").textContent = "";
  accountDialog.showModal();
});

$("#name-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    state.me = await api("/auth/me", { method: "PATCH", json: { name: $("#acc-name").value.trim() || null } });
    toast("Name saved");
    loadMembers();
  } catch (ex) {
    toast(ex.message, { error: true });
  }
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
    const result = await api("/auth/password", { method: "PUT", json: { current_password, new_password } });
    setToken(result.access_token); // this device stays signed in; others are signed out
    $("#password-form").reset();
    toast("Password updated. Other devices were signed out.");
  } catch (ex) {
    error.textContent = ex.message;
  }
});

$("#logout-all").addEventListener("click", async () => {
  if (!window.confirm("Log out of every device, including this one?")) return;
  try {
    await api("/auth/logout-all", { method: "POST" });
    signOut();
    toast("Logged out of all devices");
  } catch (ex) {
    toast(ex.message, { error: true });
  }
});

$("#logout").addEventListener("click", () => signOut());

/* --------------------------------------------------------- dialogs (shared) */

$$("[data-close]").forEach((button) => button.addEventListener("click", () => button.closest("dialog").close()));

// Clicking the dimmed backdrop closes a dialog; clicks on its own padding do not.
$$("dialog").forEach((dialog) =>
  dialog.addEventListener("mousedown", (e) => {
    if (e.target !== dialog) return;
    const r = dialog.getBoundingClientRect();
    if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) dialog.close();
  })
);

/* ------------------------------------------------------------ toolbar, theme */

$("#new-task").addEventListener("click", () => openDialog());
for (const v of VIEWS) $(`#view-${v}`).addEventListener("click", () => setView(v));

let searchTimer;
$("#search").addEventListener("input", (e) => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    state.filters.q = e.target.value.trim();
    if (state.view !== "board" && state.view !== "list") setView("board", { load: false });
    refresh();
  }, 250);
});

$("#f-assignee").addEventListener("change", (e) => { state.filters.assignee = e.target.value; refresh(); });
$("#f-priority").addEventListener("change", (e) => { state.filters.priority = e.target.value; refresh(); });
$("#f-sort").addEventListener("change", (e) => { state.filters.sort = e.target.value; refresh(); });
$("#f-overdue").addEventListener("click", () => { state.filters.overdue = !state.filters.overdue; refresh(); });
$("#f-clear").addEventListener("click", () => {
  state.filters = defaultFilters(state.filters.sort);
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
  if (!session.token || !state.ws || e.metaKey || e.ctrlKey || e.altKey) return;
  if ($("dialog[open]")) return;
  const el = e.target;
  const typing = ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName) || el.isContentEditable;
  if (typing) {
    if (e.key === "Escape" && el.id === "search") el.blur();
    return;
  }
  if (e.key === "/") { e.preventDefault(); $("#search").focus(); }
  else if (e.key === "n" && canEdit()) { e.preventDefault(); openDialog(); }
});

/* -------------------------------------------------------------------- start */

(async function boot() {
  updateThemeButton();
  setView(state.view, { load: false });
  setAuthMode("login");
  if (!session.token) { showAuth(); return; }
  try {
    await enterApp();
  } catch {
    setToken(null);
    showAuth();
  }
})();
