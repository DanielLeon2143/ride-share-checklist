// Voice inspection engines. Both print one line per event on stdout:
//   READY[|GPU/CPU]  INFO|msg  HEARD|engine|confidence%|text  ERR|msg  END
// - Windows: built-in System.Speech in a hidden PowerShell child (listen.ps1), default mic only.
// - Whisper: optional download into %APPDATA%\ChecklistTool\whisper (private Python 3.12 +
//   faster-whisper + CUDA libs), worker.py; lets you pick the mic.
const { spawn, execFile } = require('child_process');
const fs = require('fs');
const path = require('path');
const { DATA_DIR } = require('./data');

const PS_LISTEN = fs.readFileSync(path.join(__dirname, 'listen.ps1'), 'utf8');
const WORKER_SRC = fs.readFileSync(path.join(__dirname, 'worker.py'), 'utf8');

const WHISPER_DIR = path.join(DATA_DIR, 'whisper');
const PY = path.join(WHISPER_DIR, 'py', 'python.exe');
const WORKER = path.join(WHISPER_DIR, 'worker.py');
const OK = path.join(WHISPER_DIR, 'installed.ok');
const LOG = path.join(WHISPER_DIR, 'log.txt');
const MODEL = 'small.en';
const PY_EMBED_URL = 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip';
const GET_PIP_URL = 'https://bootstrap.pypa.io/get-pip.py';
const PACKAGES = ['faster-whisper', 'sounddevice', 'numpy', 'nvidia-cublas-cu12', 'nvidia-cudnn-cu12==9.*'];
const UTF8_ENV = { ...process.env, PYTHONIOENCODING: 'utf-8' };

let proc = null;

const installed = () => fs.existsSync(OK) && fs.existsSync(PY);

function writeWorker() {
  fs.mkdirSync(WHISPER_DIR, { recursive: true });
  fs.writeFileSync(WORKER, WORKER_SRC);   // worker.py ships inside app.asar; Python needs a real file
}

// ---- listening
function start(opts, onLine) {
  stop();
  let p;
  if (opts.engine === 'whisper' && installed()) {
    writeWorker();
    const log = fs.openSync(LOG, 'a');
    p = spawn(PY, ['-u', WORKER, 'listen', MODEL],
              { env: UTF8_ENV, stdio: ['pipe', 'pipe', log], windowsHide: true });
    p.stdin.end(JSON.stringify({ prompt: opts.prompt, mic: opts.mic }) + '\n');
  } else {
    const enc = Buffer.from(PS_LISTEN, 'utf16le').toString('base64');
    p = spawn('powershell.exe', ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                                 '-EncodedCommand', enc],
              { stdio: ['pipe', 'pipe', 'ignore'], windowsHide: true });
    p.stdin.end(opts.phrases.join('\t') + '\n');
  }
  proc = p;
  let buf = '';
  p.stdout.setEncoding('utf8');
  p.stdout.on('data', chunk => {
    buf += chunk;
    let i;
    while ((i = buf.indexOf('\n')) >= 0) {
      const line = buf.slice(0, i).replace(/^﻿/, '').trim();
      buf = buf.slice(i + 1);
      if (line) onLine(line);
    }
  });
  p.on('error', e => onLine('ERR|' + e.message));
  p.on('exit', () => { if (proc === p) { proc = null; onLine('EXIT'); } });
}

function stop() {
  if (!proc) return;
  const p = proc;
  proc = null;          // so its exit isn't reported as an unexpected stop
  try { p.kill(); } catch {}
}

// ---- Whisper download / removal
let inst = null;        // { status, done, error }

function run(cmd, args) {
  return new Promise((resolve, reject) => {
    const log = fs.openSync(LOG, 'a');
    fs.writeSync(log, `\n$ ${cmd} ${args.join(' ')}\n`);
    const p = spawn(cmd, args, { stdio: ['ignore', log, log], windowsHide: true, env: UTF8_ENV });
    p.on('error', e => { fs.closeSync(log); reject(e); });
    p.on('exit', code => {
      fs.closeSync(log);
      code ? reject(new Error(`step failed (see ${LOG})`)) : resolve();
    });
  });
}

async function download(url, dest) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`HTTP ${r.status} for ${url}`);
  fs.writeFileSync(dest, Buffer.from(await r.arrayBuffer()));
}

async function install(onProgress) {
  if (inst && !inst.done) return;
  inst = { status: 'Starting…', done: false, error: null };
  const step = s => { inst.status = s; onProgress({ ...inst }); };
  try {
    fs.mkdirSync(WHISPER_DIR, { recursive: true });
    const pydir = path.dirname(PY);
    if (!fs.existsSync(PY)) {
      step('Downloading Python runtime…');
      const zip = path.join(WHISPER_DIR, 'py.zip');
      await download(PY_EMBED_URL, zip);
      await run('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command',
        `Expand-Archive -LiteralPath '${zip}' -DestinationPath '${pydir}' -Force`]);
      fs.unlinkSync(zip);
      for (const f of fs.readdirSync(pydir)) {           // enable site-packages
        if (f.endsWith('._pth')) {
          fs.writeFileSync(path.join(pydir, f), 'python312.zip\n.\nLib\\site-packages\nimport site\n');
        }
      }
    }
    if (!fs.existsSync(path.join(pydir, 'Lib', 'site-packages', 'pip'))) {
      step('Installing pip…');
      const gp = path.join(WHISPER_DIR, 'get-pip.py');
      await download(GET_PIP_URL, gp);
      await run(PY, [gp, '--no-warn-script-location']);
      fs.unlinkSync(gp);
    }
    step('Downloading Whisper + GPU libraries (~2 GB, a few minutes)…');
    await run(PY, ['-m', 'pip', 'install', '--no-warn-script-location',
                   '--disable-pip-version-check', ...PACKAGES]);
    step('Downloading speech model…');
    writeWorker();
    await run(PY, ['-u', WORKER, 'prefetch', MODEL]);
    fs.writeFileSync(OK, '');
    inst.status = 'Installed';
  } catch (e) {
    inst.error = String(e.message || e).slice(0, 140);
  }
  inst.done = true;
  onProgress({ ...inst });
}

function remove() {
  stop();
  fs.rmSync(WHISPER_DIR, { recursive: true, force: true });
  inst = null;
}

function mics() {
  return new Promise(resolve => {
    if (!installed()) return resolve([]);
    writeWorker();
    execFile(PY, ['-u', WORKER, 'devices'], { env: UTF8_ENV, windowsHide: true, timeout: 30000 },
      (_err, out) => {
        try { resolve(JSON.parse(String(out).trim().split(/\r?\n/).pop())); } catch { resolve([]); }
      });
  });
}

const status = () => ({ installed: installed(), inst });

module.exports = { start, stop, install, remove, mics, status };
