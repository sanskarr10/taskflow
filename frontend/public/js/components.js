import { PRIORITY_LABEL, PRIORITY_RANK } from "./state.js";
import { h, shortDate, todayStr, tomorrowStr } from "./util.js";

/** Priority as one, two or three rising bars. */
export function ticks(priority) {
  const n = PRIORITY_RANK[priority] || 2;
  const label = `${PRIORITY_LABEL[priority]} priority`;
  return h(
    "span",
    { class: "ticks", role: "img", "aria-label": label, title: label },
    [1, 2, 3].map((i) => h("i", { class: i <= n ? "on" : "" }))
  );
}

/** How to show a due date: text plus a style hook for overdue and due-today. */
export function dueInfo(task) {
  if (!task.due_date) return null;
  if (task.status === "done") return { text: shortDate(task.due_date), cls: "" };
  const today = todayStr();
  if (task.due_date < today) return { text: `Overdue ${shortDate(task.due_date)}`, cls: "overdue" };
  if (task.due_date === today) return { text: "Due today", cls: "today" };
  if (task.due_date === tomorrowStr()) return { text: "Due tomorrow", cls: "" };
  return { text: `Due ${shortDate(task.due_date)}`, cls: "" };
}
