<p align="center">
  <img src="resources/icon.svg" width="88" height="88" alt="">
</p>

<h1 align="center">Blackstar Router for KiCad</h1>

<p align="center">Route the board you have open, without leaving KiCad.</p>

<p align="center">
  <img src="docs/in-kicad.png" width="840" alt="KiCad's PCB editor with a six-layer board the plugin routed: 1,790 tracks and 404 vias laid, nothing left unrouted. The plugin's button is marked on the toolbar, and its window says Applied">
</p>

One button in KiCad's PCB editor: **Route this board**. The open board goes to
[router.blackstar.inc](https://router.blackstar.inc), Blackstar's hosted PCB router. It is routed there and checked with
KiCad's own rule check, the window shows the route as it goes, and **Apply** lays the routed copper in your board as a
change that KiCad's Undo takes back.

The button sits at the end of the PCB editor's top toolbar:

<p align="center">
  <img src="docs/toolbar-button.png" width="620" alt="The end of KiCad's top toolbar, with the plugin's button marked Route this board">
</p>

## How it goes

**1. Press the button.** The window shows your board, the net classes and rules it was read with, and its stackup. Nothing leaves
your computer until you press **Route this board**.

<p align="center">
  <img src="docs/notice.png" width="720" alt="The window before a board is sent: the board with nothing routed yet, its net classes with their track, clearance and via sizes, its stackup, and its differential pairs with an impedance to pick for each">
</p>

| 2. Read the result | 3. Apply |
|:---:|:---:|
| <img src="docs/result.png" width="400" alt="The window with a route's result: the routed board drawn, 559 connections made, none left open, and 0 rule errors added"> | <img src="docs/applied.png" width="400" alt="The window after Apply: 1,790 tracks and 404 vias laid"> |
| Connections made and any left open, rule errors added by the routing, and what Apply will do to this board. | The copper is laid as one change, and the window says how many Undos take it back. |

The pictures are one run in KiCad 10.0.9: a six-layer board of 559 connections, every one of them routed, in about half a
minute. In the picture at the top the view is set so the tracks show: the board's zones, its footprints' texts and its mask,
paste, courtyard, fabrication and back silkscreen layers are hidden.

- **Before you send it**, the first window lists every net class with its nets, track, clearance and via, and the custom rules, as
  read from your project. If one is wrong, fix it in Board Setup and save the board, which is when KiCad writes it: the
  project is read again before anything is sent.
- **Copper that stays** is drawn in the preview, so you see which routes the router will leave alone.
- **While it routes**, **Watch it live** opens the route's own page in your browser.
- **Boards a day.** Without a key you get a visitor's free boards. When the day's are used up, the window links to signing up for
  more, and to the page your key is on.

## Install

The plugin is not in KiCad's own plugin repository yet. It installs from its package zip:

1. Download `blackstar-router-kicad-<version>.zip` from this repository's [latest release](../../releases/latest).
   (Or build it yourself: `python package.py` writes it to `dist/`.)
2. In KiCad's project window: **Plugin and Content Manager → Install from File…**, and pick the zip.
3. Open a board in the PCB editor. The button shows on its toolbar once KiCad has made the plugin's Python environment (the
   first time only, a minute or so).

By hand instead: copy `plugins/` into KiCad's plugin folder as a folder named `inc.blackstar.router`.

| System | KiCad's plugin folder |
|---|---|
| Linux | `~/.local/share/kicad/10.0/plugins/` |
| macOS | `~/Documents/KiCad/10.0/plugins/` |
| Windows | `Documents\KiCad\10.0\plugins\` |

## What it needs

- **KiCad 10, from 10.0.1.** The plugin uses KiCad's IPC API (kicad-python), which KiCad 10 runs plugins with. KiCad 11,
  now a release candidate, is not supported yet: the router reads boards up to KiCad 10's format.
- **The KiCad API switched on.** Preferences → **Plugins** (the Plugins near the end of the list, not the one under PCB
  Editor) → *Enable KiCad API*, then close and reopen the PCB editor. With the API off, KiCad doesn't load the plugin at
  all, and says nothing.

  <img src="docs/enable-kicad-api.png" width="640" alt="KiCad's Preferences, the Plugins page near the end of the list, with Enable KiCad API ticked">

- **On Linux, Python's `venv` module.** KiCad makes the plugin its own Python environment the first time it runs. On
  Ubuntu and Debian that module is a package of its own: `sudo apt install python3-venv`. Without it the button never
  appears.
- **On macOS behind a network that re-signs HTTPS** (a company proxy): KiCad's macOS Python has no certificates of its
  own, so the plugin checks against certifi's or the system's bundle file, which don't hold your company's. Set
  `SSL_CERT_FILE` to its certificate bundle for KiCad. On Windows and Linux the system's store is used.

## If the button isn't there

KiCad says nothing when it leaves a plugin out, so:

- **The API is off, or on Linux `venv` is missing.** Both are above.
- **The first time, KiCad fetches kicad-python** into the plugin's environment, from the network. The button shows when that
  is done.
- **On Linux, some starts of KiCad lose it.** KiCad sets the plugin up again at every start and now and then loses track of
  that step; that session then has no button. In our runs of KiCad 10.0.9 on Ubuntu it was 3 starts in 20. Quit KiCad, every
  window of it, and start it again.

## What it sends, and to whom

Everything goes to router.blackstar.inc and nowhere else: the address is the code's own (only `BLACKSTAR_ROUTER_HOST`,
for testing, changes it), every address is built by the plugin itself, and a redirect is never followed.

- **The board as it is open in KiCad**, unsaved edits included, with the project's `.kicad_pro` and `.kicad_dru` from the
  board's folder when they are there, so the route and its check keep the board's own rules.
- **The plugin's name and version**, on every call (`BlackstarRouter-KiCad/<version>`). The router records it on the boards
  it starts, to count plugin versions.
- **The date of the router's [Terms](https://router.blackstar.inc/terms) you accepted** in the plugin, before any byte of
  the board.
- **Who you are to the router.** Without a key: the visitor token the router gave this plugin at its first board, so your
  boards count under one visitor's daily limit, as the web page's do. With a key from
  [router.blackstar.inc/key](https://router.blackstar.inc/key), pasted into the plugin: the key, and the board is your
  account's.

The key is kept in a plain JSON file, `settings.json`, in the folder KiCad gives this plugin for its data. On macOS and
Linux it is readable by you only from the moment it is made. On Windows it is as private as your profile folder. A key is
sent only to the router it was pasted for.

## The stackup, and impedance

The first window draws the board's stackup and lists its differential pairs and impedance-controlled signals. An impedance
picked there sets those signals' track width and gap for that route: they are worked out from the stackup and sent as custom
rules in the copy the router gets. Your project's files don't change.

- **The stackup is the one in KiCad's Board Setup → Board Stackup → Physical Stackup**, unsaved changes included. The link under
  the drawing opens Board Setup, and the window takes the new values when you close it.
- **A board that sets no stackup** gets a common one of its layer count and thickness, and the window says it is assumed.

### For agents

`stackup.py`, in the plugin's folder, prints a board's stackup as JSON and sets it from JSON of the same shape. Python 3.9
or later runs it:

```sh
python3 stackup.py board.kicad_pcb > stackup.json   # print it
python3 stackup.py board.kicad_pcb --set stackup.json   # set it
```

```json
{"layers": [
  {"copper": "F.Cu", "mm": 0.035},
  {"dielectric": "prepreg", "mm": 0.2104, "er": 4.4, "material": "7628"},
  {"copper": "In1.Cu", "mm": 0.0152},
  {"dielectric": "core", "mm": 1.065, "er": 4.6},
  {"copper": "In2.Cu", "mm": 0.0152},
  {"dielectric": "prepreg", "mm": 0.2104, "er": 4.4, "material": "7628"},
  {"copper": "B.Cu", "mm": 0.035}
]}
```

- **It changes the board's own stackup**, so KiCad, the plugin's window and the copy the router gets all hold it.
- **A board open in KiCad** is saved there, changed and loaded again. That empties KiCad's undo list, and needs its API switched
  on, as the plugin does.
- **A stackup that doesn't fit the board** is refused with what to change, and nothing is written.

## Apply, and Undo

- **A board that already has tracks or vias is asked one thing before it is sent:** keep them, and the router lays only
  what is still open; or route everything afresh. A board with nothing routed is not asked.

  <img src="docs/keep-or-afresh.png" width="412" alt="The first window's drawing of a board with routes of its own, 1,303 tracks and 350 vias in colour as they stay, and two options under it: Keep the board's routes, or Route everything afresh">

- **Kept, Apply adds the router's tracks and vias** and leaves the board's own as they are. **Afresh, Apply replaces every
  track, arc and via on the board** with the routed board's, locked ones too. Either is one change.
- **Where the board has zones or teardrops**, KiCad refills and redraws them afterwards as a step of its own. Two Undos
  take Apply back there (KiCad's refill, then the copper); one where the board has neither. The window says which.
- **A board edited since it was sent is left alone.** The plugin reads the board again right before it applies; if a
  footprint, a pad's net, the outline or the copper changed, nothing is applied and the window says what changed.
- **What KiCad holds afterwards is read back**, once its refill is done, and compared with the routed board, track for
  track and via for via. A difference is said with its counts, and a via that ended on another net with where it is.
- **On a KiCad before 10.0.5**, a via laid into another net's zone fill takes that net. For those versions Apply first
  clears the zones' old fills, inside the same change, and KiCad's refill fills them again.

## The code

Everything KiCad installs is under `plugins/`. The package is `plugins/blackstar_router/`:

| File | What it holds |
|---|---|
| `app.py` | One press of the button: its state, its thread, and a method for each step. `main()`. |
| `window.py` | The one window (wxPython): a heading, a few lines, a bar and buttons. The only module that lays it out. |
| `opening.py` `sending.py` `following.py` `result.py` `failures.py` | The steps of a run, in order, each a few functions that take the run. |
| `client.py` | The router's HTTP contract, version 1. Standard library only. |
| `board.py` | A `.kicad_pcb`'s copper read from its text, and what the router changed. No KiCad needed. |
| `apply.py` | That change made in the open board through KiCad's API, as one commit. |
| `words.py` | The window's sentences that are built from a route's numbers and state. No toolkit, so each is tested. |
| `rules.py` `controlled.py` | The project's net classes and rules, and its pairs and impedance-controlled signals. |
| `stackup.py` `impedance.py` | The board's stackup, and a track's impedance in it. |
| `restack.py` | The stackup printed and set from a command (`plugins/stackup.py`). |
| `preview.py` `drawn.py` | The board and its stackup as the window draws them, and its cards and mark. |
| `settings.py` `project.py` | The settings file, and the project's rules files. |

Beside it: `plugins/route.py` is what KiCad runs when the button is pressed, `plugins/stackup.py` is the
command above, `make_icons.py` draws the toolbar icons from `resources/icon.svg`, and `package.py` builds the package.

## Developing

```sh
uv sync --group dev
uv run ruff check .
uv run python -m unittest discover -s tests -t .
uv run python make_icons.py --check
uv run python package.py
```

- The tests need no KiCad and no router: the client runs against a stand-in router on this computer, and Apply against a
  stand-in for KiCad's board API.
- `BLACKSTAR_ROUTER_HOST` points the plugin at another router for testing: https, or http on this computer alone.
- `python package.py` builds the package for the Plugin and Content Manager into `dist/` from this folder's files alone.
  The same files make the same bytes. Beside the zip it writes the metadata a plugin repository lists, with the zip's
  size and SHA-256 (`--url` adds the address it is served from).

Apply has been run in real KiCad 10.0.2, 10.0.4, 10.0.6, 10.0.7 and 10.0.9 on Linux, and an earlier build in 10.0.3 on
macOS. In 10.0.9 on Ubuntu the whole of it was run as a person meets it: the zip installed through the Plugin and Content
Manager, the toolbar button, a route, Apply. The same was run in 10.0.9 on Windows, with Undo and Redo after it; there the
window is also drawn in each of its states in CI, with the wxPython KiCad 10 carries on Windows.

## License

MIT ([LICENSE](LICENSE)). The router the plugin talks to is Blackstar's hosted service, under its
[Terms](https://router.blackstar.inc/terms). The plugin shows them before a board is sent.

The board in the pictures is the expansion board of [Pilot Kit Box](https://github.com/naizhao/Pilot-Kit-Box-ESP32-P4)
(© 2026 Pilot Kit, MIT licence), its tracks and vias removed and routed again by the router.
