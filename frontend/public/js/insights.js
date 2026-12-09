import { ticks } from "./components.js";
import { PRIORITY_LABEL, ROLE_LABEL, STATUS_LABEL } from "./state.js";
import { avatar, displayName, h, plural, s, shortDate } from "./util.js";

/* ============================================================ insights */

const sum = (items, pick) => items.reduce((total, item) => total + pick(item), 0);

function panel(title, ...body) {
  return h("section", { class: "panel" }, h("h3", {}, title), ...body);
}

function throughputChart(days) {
  const W = 640, H = 190, L = 30, R = 8, T = 10, B = 28;
  const innerW = W - L - R;
  const innerH = H - T - B;
  const max = Math.max(1, ...days.flatMap((d) => [d.created, d.completed]));
  const step = innerW / days.length;
  const barW = Math.min(14, step * 0.34);
  const y = (v) => T + innerH - (v / max) * innerH;

  const parts = [];
  for (const v of new Set([0, max])) {
    parts.push(
      s("line", { class: "grid", x1: L, x2: W - R, y1: y(v), y2: y(v) }),
      s("text", { class: "axis", x: L - 6, y: y(v) + 4, "text-anchor": "end" }, v)
    );
  }
  days.forEach((d, i) => {
    const cx = L + step * i + step / 2;
    const label = shortDate(d.date);
    for (const [kind, value, dx] of [["created", d.created, -barW - 1], ["completed", d.completed, 1]]) {
      if (value > 0) {
        parts.push(
          s("rect", { class: `bar ${kind}`, x: cx + dx, y: y(value), width: barW, height: y(0) - y(value), rx: 2 },
            s("title", {}, `${label}: ${value} ${kind}`))
        );
      }
    }
    if (i % 3 === 0 || i === days.length - 1) {
      parts.push(s("text", { class: "axis", x: cx, y: H - 8, "text-anchor": "middle" }, label));
    }
  });

  const created = sum(days, (d) => d.created);
  const completed = sum(days, (d) => d.completed);
  return s("svg", {
    class: "chart", viewBox: `0 0 ${W} ${H}`, role: "img",
    "aria-label": `Last 14 days: ${plural(created, "task")} created and ${plural(completed, "task")} completed`,
  }, parts);
}

function workloadRows(rows) {
  const max = Math.max(1, ...rows.map((r) => r.open + r.done));
  return h(
    "div",
    { class: "workload" },
    rows.map((r) => {
      const person = r.user_id ? { name: r.name, email: r.email } : null;
      const open = h("span", { class: "fill open" });
      const done = h("span", { class: "fill done" });
      open.style.width = `${(r.open / max) * 100}%`;
      done.style.width = `${(r.done / max) * 100}%`;
      return h(
        "div",
        { class: "load-row" },
        h("span", { class: "load-name" }, avatar(person, { size: "sm" }), h("span", { class: person ? "" : "muted" }, person ? displayName(person) : "Unassigned")),
        h("span", { class: "track" }, open, done),
        h("span", { class: "load-count muted" }, `${r.open} open, ${r.done} done`)
      );
    })
  );
}

function priorityBars(open) {
  const max = Math.max(1, ...Object.values(open));
  return h(
    "div",
    { class: "workload" },
    ["high", "medium", "low"].map((p) => {
      const fill = h("span", { class: "fill ink" });
      fill.style.width = `${((open[p] || 0) / max) * 100}%`;
      return h(
        "div",
        { class: "load-row" },
        h("span", { class: "load-name" }, ticks(p), PRIORITY_LABEL[p]),
        h("span", { class: "track" }, fill),
        h("span", { class: "load-count muted" }, plural(open[p] || 0, "open task"))
      );
    })
  );
}

export function renderInsights(root, stats, { onShowOverdue, onShowUnassigned }) {
  if (!stats) return;
  if (stats.total === 0) {
    root.replaceChildren(h("p", { class: "empty-note" }, "Insights appear once this workspace has tasks."));
    return;
  }
  const created = sum(stats.throughput, (d) => d.created);
  const completed = sum(stats.throughput, (d) => d.completed);
  const cycle = stats.avg_cycle_days == null
    ? "No tasks finished in the last 30 days yet."
    : `Tasks finished in the last 30 days took ${stats.avg_cycle_days} ${stats.avg_cycle_days === 1 ? "day" : "days"} on average.`;

  root.replaceChildren(
    h(
      "div",
      { class: "insight-actions" },
      h("button", { type: "button", class: "chip", disabled: !stats.overdue, onclick: onShowOverdue }, `${stats.overdue} overdue`),
      h("button", { type: "button", class: "chip", disabled: !stats.unassigned_open, onclick: onShowUnassigned }, `${stats.unassigned_open} unassigned`),
      h("span", { class: "muted" }, `${stats.due_today} due today, ${stats.due_soon} due this week, ${stats.completion_rate}% complete`)
    ),
    panel(
      "Created and completed",
      h("p", { class: "muted" }, `In the last 14 days: ${plural(created, "task")} created and ${plural(completed, "task")} completed. ${cycle}`),
      h("div", { class: "chart-legend" }, h("span", {}, h("i", { class: "swatch created" }), "Created"), h("span", {}, h("i", { class: "swatch completed" }), "Completed")),
      throughputChart(stats.throughput)
    ),
    h(
      "div",
      { class: "two-col" },
      panel("Workload by person", h("p", { class: "muted" }, "Open and finished tasks per assignee."), workloadRows(stats.by_assignee)),
      panel("Open work by priority", h("p", { class: "muted" }, "Tasks that are not done yet."), priorityBars(stats.open_by_priority))
    )
  );
}

/* ============================================================= activity */

const FIELD_LABEL = {
  title: "title", description: "description", priority: "priority", due_date: "due date",
  tags: "tags", assignee: "assignee", status: "status",
};

function formatValue(field, value) {
  switch (field) {
    case "status": return STATUS_LABEL[value] || value;
    case "priority": return PRIORITY_LABEL[value] || value;
    case "due_date": return value ? shortDate(value) : "none";
    case "assignee": return value || "nobody";
    case "tags": return (value || []).join(", ") || "none";
    default: return String(value);
  }
}

const ref = (title) => h("span", { class: "ref" }, `“${title}”`);

function describeChanges(d) {
  const changes = d.changes || {};
  const fields = Object.keys(changes);
  if (fields.length === 1) {
    const [field] = fields;
    const [from, to] = changes[field];
    if (field === "status") return ["moved ", ref(d.title), ` from ${formatValue(field, from)} to ${formatValue(field, to)}`];
    if (field === "description") return ["edited the description of ", ref(d.title)];
    if (field === "title") return ["renamed ", ref(d.old_title), " to ", ref(d.title)];
    if (field === "assignee") return to ? ["assigned ", ref(d.title), ` to ${to}`] : ["removed the assignee from ", ref(d.title)];
    return [`changed the ${FIELD_LABEL[field]} of `, ref(d.title), ` from ${formatValue(field, from)} to ${formatValue(field, to)}`];
  }
  return ["updated ", ref(d.title), ` (${fields.map((f) => FIELD_LABEL[f] || f).join(", ")})`];
}

/** One sentence describing an audit entry, as DOM nodes. */
export function describeActivity(a) {
  const who = h("strong", {}, displayName(a.actor));
  const d = a.detail || {};
  switch (a.action) {
    case "task.created": return [who, " created ", ref(d.title)];
    case "task.deleted": return [who, " deleted ", ref(d.title)];
    case "comment.added": return [who, " commented on ", ref(d.title)];
    case "task.updated": return [who, " ", ...describeChanges(d)];
    case "member.added": return [who, ` added ${d.email} as ${ROLE_LABEL[d.role] || d.role}`];
    case "member.role_changed": return [who, ` changed ${d.email} from ${ROLE_LABEL[d.old] || d.old} to ${ROLE_LABEL[d.new] || d.new}`];
    case "member.removed": return [who, ` removed ${d.email}`];
    case "member.left": return [who, " left the workspace"];
    case "workspace.created": return [who, ` created the workspace “${d.name}”`];
    case "workspace.renamed": return [who, ` renamed the workspace from “${d.old}” to “${d.new}”`];
    case "tasks.cleared": return [who, ` deleted ${plural(d.count, "completed task")}`];
    default: return [who, ` did something (${a.action})`];
  }
}
