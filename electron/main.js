const { app, BrowserWindow, ipcMain, shell, screen } = require('electron');
const path = require('path');
const data = require('./data');
const speech = require('./speech');

let win = null;

// test runs get their own profile so they don't collide with a running copy (single-instance lock)
if (process.env.CHECKLIST_TEST) app.setPath('userData', path.join(require('os').tmpdir(), 'checklist-test'));

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (!win) return;
    if (win.isMinimized()) win.restore();
    win.show();
    win.focus();
  });
}

// geometry is stored as "WxH+X+Y" (format kept from the Python version)
function parseGeometry(g) {
  const m = /^(\d+)x(\d+)\+(-?\d+)\+(-?\d+)$/.exec(g || '');
  return m ? { width: +m[1], height: +m[2], x: +m[3], y: +m[4] } : null;
}
function visible(b) {
  return screen.getAllDisplays().some(({ workArea: a }) =>
    b.x + 40 >= a.x && b.x + 40 < a.x + a.width && b.y >= a.y && b.y < a.y + a.height - 20);
}

function createWindow() {
  const d = data.load();
  let b = parseGeometry(d.settings.geometry);
  if (!b || !visible(b)) b = { width: 420, height: 560 };

  win = new BrowserWindow({
    ...b,
    minWidth: 260,
    minHeight: 160,
    frame: false,
    maximizable: false,
    fullscreenable: false,
    backgroundColor: '#191919',
    title: 'Checklist',
    icon: path.join(__dirname, 'assets', 'icon.ico'),
    show: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });
  win.setMenu(null);
  win.once('ready-to-show', () => { win.show(); win.focus(); });
  win.loadFile('index.html');
  win.on('close', () => {
    const r = win.getBounds();
    data.setGeometry(`${r.width}x${r.height}+${r.x}+${r.y}`);
    speech.stop();
  });

  // Pin (always on top), copied from ScreenShotCanvas: a fullscreen app that gets activated can
  // push itself above other topmost windows, so while pinned we re-assert topmost on blur and
  // every couple of seconds. This never steals focus.
  let pinned = false, pinTimer = null;
  const raise = () => {
    if (!pinned || win.isDestroyed() || win.isMinimized()) return;
    win.setAlwaysOnTop(true, 'screen-saver');
    win.moveTop();
  };
  win.on('blur', () => { if (pinned) [0, 150, 600].forEach(ms => setTimeout(raise, ms)); });
  ipcMain.handle('win:set-top', (_e, on) => {
    pinned = !!on;
    win.setAlwaysOnTop(pinned, 'screen-saver');
    clearInterval(pinTimer);
    pinTimer = pinned ? setInterval(() => { if (!win.isFocused()) raise(); }, 2000) : null;
    return pinned;
  });

  if (process.env.CHECKLIST_TEST) {          // test hook: drive the window from a script
    win.webContents.once('did-finish-load', () => require(process.env.CHECKLIST_TEST)(win, app));
  }
}

const send = (ch, v) => { if (win && !win.isDestroyed()) win.webContents.send(ch, v); };

ipcMain.on('win:minimize', () => win.minimize());
ipcMain.on('win:close', () => win.close());
ipcMain.on('win:opacity', (_e, v) => win.setOpacity(Math.max(0.3, Math.min(1, v))));

ipcMain.handle('data:load', () => data.current || data.load());
ipcMain.on('data:save', (_e, d) => data.save(d));
ipcMain.handle('data:file', () => data.DATA_FILE);
ipcMain.on('data:open', () => shell.openPath(data.DATA_DIR));

ipcMain.on('speech:start', (_e, opts) => speech.start(opts, line => send('speech:line', line)));
ipcMain.on('speech:stop', () => speech.stop());
ipcMain.handle('whisper:status', () => speech.status());
ipcMain.on('whisper:install', () => speech.install(st => send('whisper:progress', st)));
ipcMain.handle('whisper:remove', () => speech.remove());
ipcMain.handle('whisper:mics', () => speech.mics());

app.whenReady().then(createWindow);
app.on('window-all-closed', () => { speech.stop(); app.quit(); });
