# Project context

Folder name says "Ride share Tool", but the contents are a **Windows desktop checklist app** used for ride-share / rental vehicle inspections (Lyft, Turo, Wingz lists).

**The current app is the Electron app in `electron/`.** The root `checklist.pyw` (Python/tkinter) is the legacy version it was ported from; it still works and reads the same data, but new work goes into `electron/`.

## Repo
- Public GitHub repo: https://github.com/DanielLeon2143/ride-share-checklist (branch `main`). Releases: zip `electron/dist/Checklist-win32-x64` as `Checklist-v<version>-win-x64.zip` and `gh release create v<version>` (version from `electron/package.json`). v2.0.0 released. Build output, `node_modules`, `__pycache__` are git-ignored. Commit/push only when asked.

## Run / build (`electron/`)
- Dev: `npm start` (or double-click `Start.vbs`, no console).
- Build: `npm run dist` â†’ `electron\dist\Checklist-win32-x64\Checklist.exe` (portable folder, @electron/packager, asar). Close a running `Checklist.exe` first.
- Same stack/conventions as `..\ScreenShotCanvas Tool` (Electron 33, packager, Start.vbs, preload + contextIsolation).

## Files (`electron/`)
- `main.js` â€” frameless BrowserWindow, single instance, window geometry restore, pin logic, IPC.
- `preload.js` â€” `window.api` bridge (data, window, speech, whisper).
- `data.js` â€” load/save `%APPDATA%\ChecklistTool\data.json`, seeds built-in lists from `defaults.json`.
- `defaults.json` â€” default settings + built-in lists (`lists`; a string value is an alias of another list).
- `speech.js` â€” voice engines (Windows PowerShell listener, Whisper worker), Whisper installer/remover, mic list.
- `listen.ps1` â€” System.Speech listener (run via `-EncodedCommand`). `worker.py` â€” Whisper worker (copied to the whisper folder at runtime because Python can't read inside app.asar).
- `index.html`, `styles.css`, `renderer.js` (all UI), `match.js` (speech â†’ item matching).
- `assets/icon.ico` (multi-size; ≤40px frames are a simplified blue check, ≥48px a dark rounded square with 3 checklist rows) + `assets/icon.png` — used by packager (`build.js icon`) and `BrowserWindow.icon`.
- `build.js`, `Start.vbs`, `.gitignore`.

## Features
- Title bar (30px, drag region; tabs 24px tall, 12.5px text): tabs Â· `+` Â· spacer Â· pin (SVG) Â· gear (SVG) Â· â€” Â· âœ•. Tabs: click select, double-click / F2 inline rename, drag to reorder, hover âœ• / right-click delete; right-click menu also has Move left/right, Clear completed, New tab. Ctrl+Tab cycles.
- Items: rounded boxes (radius 7px) flowing top-to-bottom into CSS columns (count = how many `column_width` columns fit; 1px column rule). Click toggles (delayed 220ms so double-click = inline edit), checkbox click = instant, press+move â‰¥6px = drag to reorder (accent outline + 2px drop line, auto-scroll; drops before/after the nearest item in the column under the pointer). Right-click: Edit / Move up / Move down / Delete. Hover âœ• deletes (confirm if "Confirm before deleting").
- Footer: "N missing" (bold, `missing_size` pt; the number is red `--err` while any item is unticked, muted at 0) Â· status Â· `Clear` Â· `Start Inspection` / `Stop Inspection` Â· `Add` (appends a blank item in edit mode; empty/Escape discards). Ctrl+N adds.
- `Clear` and pressing `Stop Inspection` both untick every item and drop `heard` (`clearChecks()`); auto-stops/errors keep state. "Checkpoints" = the user's word for checklist items.
- Voice inspection: Start clears `heard`, then listens. Engines (Settings â†’ Voice inspection):
  - **Windows** (default): System.Speech in hidden PowerShell (grammar of item phrases + dictation), Windows default mic only. Less accurate.
  - **Whisper (GPU)**: optional ~2.7 GB download into `%APPDATA%\ChecklistTool\whisper\` (embeddable Python 3.12 in `py\`, pip: faster-whisper, sounddevice, numpy, nvidia-cublas-cu12, nvidia-cudnn-cu12==9.*; model `small.en` in `models\`; marker `installed.ok`; log `log.txt`). Worker loads CUDA int8_float16 (CPU fallback), energy-based endpointing (0.7 s silence), `initial_prompt` = the tab's item names, VAD filter. Mic picker (`mic_name`, WASAPI names via `worker.py devices`). Remove deletes the folder. Already installed on this PC.
  - Protocol (stdout lines): `READY[|GPU|CPU]`, `INFO|â€¦`, `HEARD|engine|conf%|text`, `ERR|â€¦`, `END`.
  - `matchItems()` (match.js): every item whose alias words were all heard (per-word fuzzy via Ratcliff/Obershelp â‰¥0.8 so "horned"â‰ˆ"horn"; adjacent words joined so "head lights"â‰ˆ"headlights"; confidence ignored; several per utterance; subset matches dropped) â†’ else best â‰¥75% alias â†’ else unique-item fallback if conf â‰¥ 20. `speechAliases()`: full text, before `(`/`,`/` â€” `, the `(â€¦)` part, halves of "X and Y"; digits spelled out; aliases < 3 chars dropped. Aliases are keyed by item object (safe while reordering).
  - Heard item = border only, faint green tint (`color-mix(ok 15%, border)`); fill unchanged â€” user wants it very subtle.
  - Only the active tab listens; switching/deleting that tab or closing stops it.
- Pin / always on top (copied from ScreenShotCanvas `main.js`): `setAlwaysOnTop(true,'screen-saver')`, re-raise on blur (0/150/600 ms) and every 2 s while unfocused. Ctrl+P.
- Settings page (gear / Ctrl+,) inside the card: always on top, opacity (`win.setOpacity`), dark/light theme, text size, missing size, strike-through completed, completed to bottom, confirm deletes, column width slider (120â€“600) with live column preview, voice engine / Whisper download / mic, data path + Open folder, shortcuts.

## Design style (copied from `..\ScreenShotCanvas Tool\index.html`)
- CSS vars: bg `#191919`, panel `#212121`, panel-2 `#2a2a2a`, border `#303030`, border-2 `#4a4a4a`, text `#e6e6e6`, muted `#8a8a8a`, accent `#4f8cff`, on-accent `#0b1220`, ok `#4ade80`; close hover `#c42b1c`. `body.light` overrides (our own light variant).
- 12px system-ui/Segoe UI; `.tb` title buttons; tabs = pill, active panel-2 + inset 2px accent underline; card = panel + 1px border + 6px radius; `.btn` (normal / `.accent` / `.primary`); modal = dim backdrop + accent-bordered form; thin 6px scrollbars; range slider = 3px track + 10px accent thumb.
- New UI must use these tokens/components; no native dialogs.

## Data
- `%APPDATA%\ChecklistTool\data.json`, saved on every change (atomic `.tmp` + rename). Corrupt file â†’ `.corrupt`.
- Shape: `{settings: {...}, active_tab, seeded: [names], tabs: [{name, items: [{text, done, heard?}]}]}`. `settings.geometry` = `"WxH+X+Y"` (kept from the Python version; written on close).
- Built-in lists in `defaults.json`: "Lyft Annual - Nevada" (25), "Turo US - Annual" (21), "Turo CA - Annual" (alias â†’ Turo US), "Wingz" (19). Each is added once and recorded in `seeded`, so a deleted default doesn't come back. New settings need a default in `defaults.json`.

## Legacy Python app (root)
- `checklist.pyw` (tkinter, frameless via `overrideredirect`), `build.bat` â†’ `dist\Checklist.exe`. Same data file and Whisper install. Hard-won tkinter lessons are why it was ported (no alpha, jagged rounded corners, synchronous `<Configure>` re-entrancy, nested canvas windows not mapping).

## Testing
- Isolate data: run with env `APPDATA=<temp dir>` (data.js and the whisper path follow it). To use the real Whisper install from a temp APPDATA, make a **junction** `<temp>\ChecklistTool\whisper` â†’ real folder, and remove it with `rmdir` (never `rm -rf`, which would delete the real files).
- Env `CHECKLIST_TEST=<script.js>`: main.js switches `userData` to a temp profile (Electron ignores the `APPDATA` env for its own profile, so without this the single-instance lock collides with a running copy and the test instance silently quits), then `require`s it with `(win, app)` after load â€” drive the UI via `win.webContents.executeJavaScript` (renderer exposes `window.__app`), real input via `sendInputEvent`, screenshots via `capturePage()`, then `app.exit(0)`. Log to a file (stdout is lost if the process is killed).
- Env `CHECKLIST_SPEECH_WAV=<file.wav>`: both engines read that WAV instead of the mic (make one with System.Speech.Synthesis). Last run: Whisper 6/6 test phrases; Windows engine 4â€“6/6 (varies).
- Don't kill all `electron.exe` processes: the user's ScreenShotCanvas Tool runs as `electron.exe` too.

## Working rules
- No preamble. Be direct and brief: what changed + how to run.
- At the end of every task, state whether this CLAUDE.md was updated (yes/no + one line).
- Update this file when features, files, data shape, design, or conventions change.
