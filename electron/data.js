// Load/save %APPDATA%\ChecklistTool\data.json (same file and shape as the old Python app).
const fs = require('fs');
const os = require('os');
const path = require('path');

const DATA_DIR = path.join(process.env.APPDATA || os.homedir(), 'ChecklistTool');
const DATA_FILE = path.join(DATA_DIR, 'data.json');
const DEFAULTS = JSON.parse(fs.readFileSync(path.join(__dirname, 'defaults.json'), 'utf8'));

let current = null;

// Built-in lists are added once (tracked in data.seeded), so deleting one sticks.
// A string value is an alias of another list ("Turo CA - Annual" -> "Turo US - Annual").
function seedDefaults(d) {
  for (const [name, val] of Object.entries(DEFAULTS.lists)) {
    if (d.seeded.includes(name)) continue;
    d.seeded.push(name);
    const items = typeof val === 'string' ? DEFAULTS.lists[val] : val;
    if (!d.tabs.some(t => t.name === name)) {
      d.tabs.push({ name, items: items.map(text => ({ text, done: false })) });
    }
  }
}

function load() {
  const d = { settings: { ...DEFAULTS.settings }, active_tab: 0, seeded: [],
              tabs: [{ name: 'Tab 1', items: [] }] };
  if (fs.existsSync(DATA_FILE)) {
    try {
      const l = JSON.parse(fs.readFileSync(DATA_FILE, 'utf8'));
      Object.assign(d.settings, l.settings || {});
      if (Array.isArray(l.tabs) && l.tabs.length) d.tabs = l.tabs;
      d.active_tab = l.active_tab | 0;
      d.seeded = Array.isArray(l.seeded) ? l.seeded : [];
    } catch {
      try { fs.renameSync(DATA_FILE, DATA_FILE + '.corrupt'); } catch {}
    }
  }
  seedDefaults(d);
  current = d;
  return d;
}

function save(d) {
  current = d;
  fs.mkdirSync(DATA_DIR, { recursive: true });
  const tmp = DATA_FILE + '.tmp';
  fs.writeFileSync(tmp, JSON.stringify(d, null, 2), 'utf8');
  fs.renameSync(tmp, DATA_FILE);
}

function setGeometry(g) {
  if (!current) return;
  current.settings.geometry = g;
  save(current);
}

module.exports = { DATA_DIR, DATA_FILE, load, save, setGeometry, get current() { return current; } };
