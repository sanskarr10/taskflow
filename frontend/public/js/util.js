// Small helpers shared by the app. User-supplied text is only ever written with textContent / text nodes.

export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

export function safeGet(key) {
  try { return localStorage.getItem(key); } catch { return null; }
}
export function safeSet(key, value) {
  try { value == null ? localStorage.removeItem(key) : localStorage.setItem(key, value); } catch { /* storage unavailable */ }
}

/** Tiny hyperscript helper: h("div", {class: "x", onclick: fn}, child, "text") */
export function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value == null || value === false) continue;
    if (key === "class") el.className = value;
    else if (key === "style") el.style.cssText = value; // CSSOM, so it is allowed by the Content Security Policy
    else if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else if (key in el && !key.includes("-")) el[key] = value;
    else el.setAttribute(key, value === true ? "" : value);
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid == null || kid === false) continue;
    el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

const SVG_NS = "http://www.w3.org/2000/svg";
export function s(tag, attrs = {}, ...kids) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attrs)) if (value != null) el.setAttribute(key, String(value));
  for (const kid of kids.flat(Infinity)) {
    if (kid == null || kid === false) continue;
    el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

export const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

// ---------------------------------------------------------------- dates
const pad = (n) => String(n).padStart(2, "0");
export const isoDate = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
export const todayStr = () => isoDate(new Date());
export const tomorrowStr = () => { const d = new Date(); d.setDate(d.getDate() + 1); return isoDate(d); };
export const parseDate = (str) => { const [y, m, d] = str.split("-").map(Number); return new Date(y, m - 1, d); };
export const shortDate = (str) => parseDate(str).toLocaleDateString(undefined, { day: "numeric", month: "short" });

/** "just now", "5 min ago", "3 h ago", "2 d ago", then a date. */
export function timeAgo(iso) {
  const seconds = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (seconds < 45) return "just now";
  if (seconds < 3600) return `${Math.round(seconds / 60)} min ago`;
  if (seconds < 86400) return `${Math.round(seconds / 3600)} h ago`;
  if (seconds < 7 * 86400) return `${Math.round(seconds / 86400)} d ago`;
  return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

/** Heading for a day in the activity feed. */
export function dayLabel(iso) {
  const d = new Date(iso);
  const key = isoDate(d);
  if (key === todayStr()) return "Today";
  if (key === isoDate(new Date(Date.now() - 86400000))) return "Yesterday";
  return d.toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "short" });
}

// ---------------------------------------------------------------- people
export const displayName = (p) => (p ? p.name || p.email : "Someone");

export function initials(p) {
  if (!p) return "?";
  const source = p.name && p.name.trim() ? p.name.trim() : p.email.split("@")[0];
  const words = source.split(/[\s._-]+/).filter(Boolean);
  const letters = words.length > 1 ? words[0][0] + words[1][0] : source.slice(0, 2);
  return letters.toUpperCase();
}

export function avatar(person, { size = "" } = {}) {
  return h("span", { class: `avatar ${size}`.trim(), title: person ? displayName(person) : "Unassigned", "aria-hidden": "true" }, initials(person));
}

// ---------------------------------------------------------------- toasts
export function toast(message, { error = false, action = null } = {}) {
  const el = h("div", { class: "toast" + (error ? " error" : "") }, message);
  if (action) {
    el.append(h("button", { type: "button", onclick: () => { el.remove(); action.run(); } }, action.label));
  }
  $("#toasts").append(el);
  setTimeout(() => el.remove(), action ? 7000 : 4000);
}
