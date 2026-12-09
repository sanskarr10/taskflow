import { safeGet } from "./util.js";

export const STATUSES = [
  { id: "todo", label: "To do", empty: "Nothing waiting. Add a task to get started." },
  { id: "in_progress", label: "In progress", empty: "Nothing in progress. Drag a task here to start it." },
  { id: "done", label: "Done", empty: "Nothing finished yet." },
];
export const STATUS_LABEL = Object.fromEntries(STATUSES.map((s) => [s.id, s.label]));
export const PRIORITY_RANK = { low: 1, medium: 2, high: 3 };
export const PRIORITY_LABEL = { low: "Low", medium: "Medium", high: "High" };
export const ROLE_RANK = { viewer: 1, member: 2, admin: 3, owner: 4 };
export const ROLE_LABEL = { viewer: "Viewer", member: "Member", admin: "Admin", owner: "Owner" };
export const TASK_LIMIT = 200;
export const VIEWS = ["board", "list", "insights", "activity"];

export const defaultFilters = (sort = "created_desc") => ({
  q: "", priority: "", assignee: "", sort, overdue: false, tag: "", status: "",
});

export const state = {
  me: null,
  workspaces: [],
  ws: null, // the workspace being viewed: {id, name, role, member_count}
  members: [],
  tasks: [],
  stats: null,
  tags: [],
  view: VIEWS.includes(safeGet("view")) ? safeGet("view") : "board",
  filters: defaultFilters(),
  editing: null,
  dialogTags: [],
  firstRender: true,
  authMode: "login",
  activity: { items: [], done: false, loading: false },
};

export const role = () => (state.ws ? state.ws.role : "viewer");
export const canEdit = () => ROLE_RANK[role()] >= ROLE_RANK.member;
export const isAdmin = () => ROLE_RANK[role()] >= ROLE_RANK.admin;
export const isOwner = () => role() === "owner";
export const canDeleteTask = (task) =>
  isAdmin() || (canEdit() && !!task.created_by && task.created_by.id === state.me.id);
export const filtersActive = () => {
  const f = state.filters;
  return Boolean(f.q || f.priority || f.assignee || f.overdue || f.tag || f.status);
};
