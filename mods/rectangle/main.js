import {View, div} from "gpui-kit";
import {appHome, exec, focused, nextCommand, notify, panes, props, setShared, spaces, shared} from "herdr";

const selected = (tab, mode, pane) => {
  const pending = shared("rectangle.command-selection");
  if (pending?.tab === tab && pending.pane === pane && pending.mode === mode) {
    setShared("rectangle.command-selection", null);
    const revision = shared("rectangle.selected-revisions")?.[tab];
    if (pending.revision !== undefined && pending.revision !== revision)
      return ["__rectangle_selection_changed__"];
    return Array.isArray(pending.selected) ? [...pending.selected] : [];
  }
  const all = shared("rectangle.selected-panes") || {};
  return Array.isArray(all[tab]) ? [...all[tab]] : [];
};

export default class Rectangle extends View {
  init(_props, cx) {
    if (props()?.part !== "keys") return;
    cx.spawn(async () => {
      for (;;) {
        const command = await nextCommand();
        const split = command.indexOf(":");
        const mode = split < 0 ? command : command.slice(0, split);
        const here = focused();
        const pane = split < 0 ? here?.pane : command.slice(split + 1);
        const space = spaces().find(s => s.id === here?.space);
        let error;
        if (!here?.pane || here.shown || space?.machine !== null ||
            !panes().some(p => p.tab === here.tab && p.pane === pane && p.terminal)) {
          error = "Select a terminal in a tab on this Mac.";
        } else if (space.tabs.find(t => t.id === here.tab)?.zoomed) {
          error = "Press ⌘⇧Enter to exit zoom first.";
        } else {
          try {
            if (mode === "clear") {
              const all = {...(shared("rectangle.selected-panes") || {})};
              delete all[here.tab];
              setShared("rectangle.selected-panes", all);
              const revisions = {...(shared("rectangle.selected-revisions") || {})};
              revisions[here.tab] = (revisions[here.tab] ?? 0) + 1;
              setShared("rectangle.selected-revisions", revisions);
              continue;
            }
            const viewport = globalThis.window?.viewport_size?.();
            const aspect = viewport?.width > 0 && viewport.height > 0 ? viewport.width / viewport.height : 16 / 9;
            const result = await exec("python3", [
              appHome() + "/mods/rectangle/rectangle.py", mode, here.tab, pane, String(aspect), JSON.stringify(selected(here.tab, mode, pane)),
            ], {timeout: 10000});
            if (result.code !== 0) error = result.stdout.trim() || "Couldn't apply the layout.";
          } catch {
            error = "Rectangle couldn't run. Check that python3 and hc are installed.";
          }
        }
        if (error) notify({title: "Rectangle", body: error, level: "warning"});
      }
    });
  }

  render() { return div(); }
}
