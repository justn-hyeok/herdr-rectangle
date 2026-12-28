// Pane selection for Rectangle. State is keyed by tab.
import { panes, shared, setShared } from "herdr";
// Herdr shared() reads the persisted cross-mod value and setShared() publishes the next value.
const KEY = "rectangle.selected-panes";
const REVISION = "rectangle.selected-revisions";
const state = () => ({ ...(shared(KEY) || {}) });
const revisions = () => ({ ...(shared(REVISION) || {}) });
export function rawSelected(tab) {
  const ids = state()[tab];
  return Array.isArray(ids) ? [...ids] : [];
}
export function selected(tab) {
  const ids = rawSelected(tab);
  const live = new Set(panes().filter(p => p.tab === tab && p.terminal).map(p => p.pane));
  return Array.isArray(ids) ? ids.filter(id => live.has(id)) : [];
}
export function toggle(tab, pane) {
  const next = selected(tab), at = next.indexOf(pane);
  if (at < 0) next.push(pane); else next.splice(at, 1);
  const all = state();
  if (next.length) all[tab] = next; else delete all[tab];
  setShared(KEY, all);
  const changed = revisions();
  changed[tab] = Number(changed[tab] || 0) + 1;
  setShared(REVISION, changed);
  return next;
}
export function clear(tab) {
  const all = state();
  if (all[tab] === undefined) return;
  delete all[tab];
  setShared(KEY, all);
  const changed = revisions();
  changed[tab] = Number(changed[tab] || 0) + 1;
  setShared(REVISION, changed);
}
export function clearAll() {
  setShared(KEY, {});
  setShared(REVISION, {});
}
