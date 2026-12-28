# Herdr Rectangle

[한국어](README.ko.md) · **In active development** · v0.1.0

Arrange existing terminal panes inside a [Herdr T3](https://github.com/JinJieBeWater/herdr-t3) tab. Right-click a pane to preview layouts, choose a preset or adjust a custom split. The terminals stay in the tab.

![Five sample panes and miniature layout previews](preview.png)

*Illustration with sample data, showing the Korean menu.*

## Install

Use macOS with Python 3.9+, Herdr App, and the `hc` CLI on your PATH. Install [Herdr T3](https://github.com/JinJieBeWater/herdr-t3/tree/c329f3aea8d8c501a9ac93b65fc1d84763ff0f43#install) first and select its layout. Tested with Herdr App 0.1.21, Core 0.1.23 and T3 at `c329f3a`. The installer checks for compatible T3 menu files.

```sh
git clone https://github.com/justn-hyeok/herdr-rectangle.git
cd herdr-rectangle && python3 install.py
```

Menus and messages are in English. For Korean, run `python3 install.py --language ko`. To switch later, uninstall first.

The installer uses `HERDR_APP_HOME` or `~/.config/herdr-app`. It adds a keyboard listener to the T3 layout, installs the menu changes, and skips conflicting shortcuts. It refuses to overwrite a manual Rectangle installation. Keep the backup in `.herdr-rectangle-backup` for removal.

## Try it

1. Open a local terminal tab. Press **⌘D** to split right or **⇧⌘D** to split down.
2. Right-click a pane and open **Arrange panes**. Use Shift + right-click if a program captures the mouse.
3. Pick one of six suggestions, or open **Custom**. Set the number of lead panes, edge and share, then click a preview row to apply. A single pane offers two split directions.
4. Choose **Undo layout** or **Redo layout** under **Layout history** or in the command palette to step through up to 20 changes per tab. Applying a different layout after undo clears redo.
5. **Restore layout** returns to the original layout even after 20 changes and clears both stacks.

With two lead panes, the second is the next pane in the layout tree, wrapping at the end. The pair can take 25–75% of the tab in 5% steps. The remaining panes can share rows or columns. With six panes, the custom controls produce 570 distinct geometries, ignoring pane identities.

| Shortcut | Action |
| --- | --- |
| ⌃⌥ ← / → / ↑ / ↓ | Give the selected pane half the tab |
| ⌃⌥ M | Give it the left two-thirds |
| ⌃⌥ E | Equal widths |
| ⌃⌥ G | Automatic grid |
| ⌃⌥ ⌫ | Restore |

## What changes

- Local terminal panes only. Exit pane zoom before arranging. Remote tabs and tabs containing mod panes are unsupported.
- The helper reads the local `herdr-app` layout document through `hc connect` and writes the new layout only if the version still matches. It depends on Herdr's tree format. Check compatibility after upgrades.
- Matching splits keep their pane order when possible. Other layouts favor staying in place and overlapping the old pane area. Longer moves cost more, especially beyond 45% of the long edge. Explicit placements take priority. Mixed pixel and relative sizes use estimated positions.
- When movable panes reverse horizontal or vertical order or jump over half the long edge, the helper compares alternative placements. It preserves stationary centers and accepts at most 2% extra total travel and an increase of 2% of the long edge in the longest move.
- Restore data under `data/rectangle` contains layout structure, pane IDs and sizing. Manual layout changes can invalidate restore. Terminal output is never part of the saved layout.

## Remove

From the checkout, run `python3 install.py --uninstall`. Uninstall before updating T3, then install again after checking compatibility.

## Test

```sh
python3 -B check.py
python3 -B check-install.py /path/to/herdr-t3
```

To reproduce the placement comparison, save the previous helper and run the deterministic simulation. It excludes explicitly pinned panes from the metrics.

```sh
baseline=$(mktemp -d)
git show 76891cf:mods/rectangle/rectangle.py > "$baseline/rectangle.py"
python3 -B compare.py "$baseline/rectangle.py" --seed 87193 --cases 10000
```

To check that the faster matching algorithm preserves every pane’s bounds, use the pre-optimization version as the baseline. Timing measures placement only, excluding CLI startup, slot creation and Herdr communication. Each number is the median of six batches of 100 placements, alternating the order of the two versions.

```sh
baseline=$(mktemp -d)
git show 4d84600:mods/rectangle/rectangle.py > "$baseline/rectangle.py"
python3 -B compare.py "$baseline/rectangle.py" --exact --timing --seed 87193 --cases 10000
```

The menu uses shared modules from T3. To test it without touching your running app, copy the pinned T3 menu to a temporary directory and overlay this repository's files. Use Node.js 22+.

```sh
tmp=$(mktemp -d)
cp -R /path/to/herdr-t3/mods/t3-menu "$tmp/t3-menu"
cp mods/t3-menu/*.* "$tmp/t3-menu/"
node "$tmp/t3-menu/check-menu.cjs"
```

## License

[Apache-2.0](LICENSE). Includes modified files from [Herdr T3](https://github.com/JinJieBeWater/herdr-t3) by JinJieBeWater and contributors. See [NOTICE](NOTICE).
