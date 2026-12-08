"""Checklist — a small Windows checklist app with tabs, always-on-top and settings.

Visual style is copied from the sibling "ScreenShotCanvas Tool" (frameless, compact dark UI,
tabs in a 22px title bar, #191919 / #212121 / #2a2a2a / #303030 palette, #4f8cff accent).

Run:  pythonw checklist.pyw   (or double-click the file)
Data: %APPDATA%\\ChecklistTool\\data.json
"""
import base64
import ctypes
import difflib
import json
import os
import queue
import re
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import ttk, font as tkfont

APP_NAME = "Checklist"
DATA_DIR = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "ChecklistTool")
DATA_FILE = os.path.join(DATA_DIR, "data.json")
IS_WIN = sys.platform == "win32"

DEFAULT_SETTINGS = {
    "always_on_top": False,
    "theme": "dark",
    "font_size": 10,
    "opacity": 100,
    "strike_completed": True,
    "completed_to_bottom": False,
    "confirm_delete": True,
    "column_width": 240,
    "missing_size": 14,
    "speech_engine": "windows",     # "windows" (built-in) | "whisper" (optional download)
    "mic_name": "",                 # Whisper only; "" = Windows default input
    "geometry": "",
}

# Tokens mirror ScreenShotCanvas Tool's :root CSS variables.
THEMES = {
    "dark": dict(bg="#191919", panel="#212121", panel2="#2a2a2a", border="#303030",
                 border2="#4a4a4a", text="#e6e6e6", muted="#8a8a8a", accent="#4f8cff",
                 on_accent="#0b1220", ok="#4ade80", warn="#fbbf24", err="#f87171",
                 close="#c42b1c"),
    "light": dict(bg="#f3f3f3", panel="#ffffff", panel2="#ececec", border="#dcdcdc",
                  border2="#b5b5b5", text="#1f1f1f", muted="#6e6e6e", accent="#2f6fec",
                  on_accent="#ffffff", ok="#16a34a", warn="#d97706", err="#dc2626",
                  close="#c42b1c"),
}


# Built-in lists. Each is added once (tracked in data["seeded"]), so deleting one sticks.
DEFAULT_LISTS = {
    "Lyft Annual - Nevada": [
        "Foot brakes", "Emergency brake (parking brake)", "Steering mechanism", "Windshield",
        "Windshield large crack", "Windshield small crack", "Rear window and other glass",
        "Windshield wipers", "Headlights", "Tail lights", "Turn indicator lights", "Stop lights",
        "Front seat adjustment", "Doors (open, close, lock)", "Horn", "Speedometer", "Bumpers",
        "Muffler and exhaust system", "Tires, incl. tread depth",
        "Interior and exterior rear view mirrors", "Safety belts for driver and passenger(s)",
        "Interior cleanliness", "Exterior cleanliness", "AC / Heat", "Body damage",
    ],
    "Turo US - Annual": [
        "Brakes — shoes & pads (≥3mm thick)", "Emergency brake (parking brake)",
        "Steering mechanism", 'Windshield (Smaller than 1" = Pass)',
        "Rear window and other glass", "Windshield wipers", "Headlights and tail lights",
        "Turn indicator lights", "Brake lights", "Front seat adjustment",
        "Doors (open, close, lock)", "Horn",
        "Speedometer functional, and no active warning lights", "Bumpers",
        "Muffler and exhaust system", "Is the manufacture date for the tires less than 6 years old?",
        'All 4 tires in good condition with more than 4/32" tread depth',
        "Interior and exterior rear view mirrors", "Seat belts for driver and passenger(s)",
        "Is the battery less than 5 years old?",
        "If the battery is more than 5 years old, is the voltage greater than 12.1V "
        "using a multimeter?",
    ],
    "Turo CA - Annual": "Turo US - Annual",   # same 21 questions
    "Wingz": [
        "Headlights", "Tail lights", "Turn indicator lights", "Stop lights",
        "Foot brakes (pads/shoe thickness)", "Emergency brake (parking brake)",
        "Steering mechanism", "Windshield", "Safety belts for driver and passenger(s)",
        "Rear window and other glass", "Windshield wipers", "Front seat adjustment",
        "Doors (open, close, lock)", "Horn", "Speedometer", "Bumpers",
        "Muffler and exhaust system", "Tires, incl. tread depth",
        "Interior and exterior rear view mirrors",
    ],
}


# ---------------------------------------------------------------- persistence
def default_data():
    return {"settings": dict(DEFAULT_SETTINGS), "active_tab": 0, "seeded": [],
            "tabs": [{"name": "Tab 1", "items": []}]}


def seed_defaults(data):
    seeded = data.setdefault("seeded", [])
    for name, items in DEFAULT_LISTS.items():
        if name in seeded:
            continue
        if isinstance(items, str):              # alias of another default list
            items = DEFAULT_LISTS[items]
        seeded.append(name)
        if not any(t["name"] == name for t in data["tabs"]):
            data["tabs"].append({"name": name,
                                 "items": [{"text": t, "done": False} for t in items]})


def load_data():
    data = default_data()
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, encoding="utf-8") as f:
                loaded = json.load(f)
            data["settings"].update(loaded.get("settings", {}))
            if loaded.get("tabs"):
                data["tabs"] = loaded["tabs"]
            data["active_tab"] = loaded.get("active_tab", 0)
            data["seeded"] = loaded.get("seeded", [])
        except (OSError, ValueError):
            try:  # keep the broken file for recovery and start fresh
                os.replace(DATA_FILE, DATA_FILE + ".corrupt")
            except OSError:
                pass
    seed_defaults(data)
    return data


def save_data(data):
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = DATA_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, DATA_FILE)


# ---------------------------------------------------------------- win32 helpers
if IS_WIN:
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    user32.GetParent.argtypes = [wintypes.HWND]
    user32.GetParent.restype = wintypes.HWND
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_int, ctypes.c_uint]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]


def blend(fg, bg, t):
    """Colour `fg` at opacity `t` over `bg` (Tk has no alpha)."""
    a = [int(fg[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(bg[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(y + (x - y) * t):02x}" for x, y in zip(a, b))


def round_rect(cv, x1, y1, x2, y2, r, **kw):
    pts = [x1 + r, y1, x1 + r, y1, x2 - r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y1 + r,
           x2, y2 - r, x2, y2 - r, x2, y2, x2 - r, y2, x2 - r, y2, x1 + r, y2, x1 + r, y2,
           x1, y2, x1, y2 - r, x1, y2 - r, x1, y1 + r, x1, y1 + r, x1, y1]
    return cv.create_polygon(pts, smooth=True, **kw)


def hex_to_colorref(h):
    r, g, b = int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)
    return b << 16 | g << 8 | r


# ---------------------------------------------------------------- speech ("Start Inspection")
# Offline recognition via Windows' built-in System.Speech engine, run in a hidden PowerShell
# child. It loads a grammar of the tab's item phrases plus free dictation and prints one line per
# recognised utterance; Python fuzzy-matches each line to an item. Uses the Windows default mic.
PS_LISTEN = r"""
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [Text.Encoding]::UTF8
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
function Say($s) { [Console]::Out.WriteLine($s); [Console]::Out.Flush() }
try {
  Add-Type -AssemblyName System.Speech
  $phrases = @([Console]::In.ReadLine() -split "`t" | Where-Object { $_ })
  $ci = New-Object System.Globalization.CultureInfo('en-US')
  $eng = New-Object System.Speech.Recognition.SpeechRecognitionEngine($ci)
  $wav = $env:CHECKLIST_SPEECH_WAV
  if ($wav) { $eng.SetInputToWaveFile($wav) } else { $eng.SetInputToDefaultAudioDevice() }
  $gb = New-Object System.Speech.Recognition.GrammarBuilder
  $gb.Culture = $ci
  $gb.Append((New-Object System.Speech.Recognition.Choices -ArgumentList (,[string[]]$phrases)))
  $g = New-Object System.Speech.Recognition.Grammar($gb)
  $g.Name = 'items'; $g.Priority = 10
  $eng.LoadGrammar($g)
  $d = New-Object System.Speech.Recognition.DictationGrammar
  $d.Name = 'dict'
  $eng.LoadGrammar($d)
  Say 'READY'
  $misses = 0
  while ($true) {
    try { $r = $eng.Recognize([TimeSpan]::FromSeconds(4)) } catch { if ($wav) { break } else { throw } }
    if ($r) { $misses = 0; Say ('HEARD|{0}|{1}|{2}' -f $r.Grammar.Name, [int]($r.Confidence * 100), $r.Text) }
    elseif ($wav) { $misses++; if ($misses -ge 2) { break } }
  }
  Say 'END'
} catch { Say ('ERR|' + $_.Exception.Message) }
"""

_ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen "
         "fourteen fifteen sixteen seventeen eighteen nineteen").split()
_TENS = {2: "twenty", 3: "thirty", 4: "forty", 5: "fifty", 6: "sixty", 7: "seventy",
         8: "eighty", 9: "ninety"}
_STOP = {"the", "is", "a", "an", "and", "of", "for", "to", "with", "than", "are", "on", "in",
         "incl", "using", "be", "it", "its"}


def _num_words(n):
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + ("" if n % 10 == 0 else " " + _ONES[n % 10])
    return " ".join(_ONES[int(d)] for d in str(n))


def speech_norm(text):
    """Lowercase words only; digits spelled out so grammar phrases are speakable."""
    t = text.lower().replace("&", " and ")
    t = re.sub(r"(\d+)\.(\d+)", lambda m: f"{m[1]} point {' '.join(m[2])}", t)
    t = re.sub(r"\d+", lambda m: " " + _num_words(int(m[0])) + " ", t)
    t = re.sub(r"[^a-z ]+", " ", t)
    return " ".join(t.split())


def speech_aliases(text):
    """Full text plus shorter ways of saying it (before '(' / ',' / ' — ', and the '(...)' part)."""
    parts = [text]
    if "(" in text:
        parts.append(text.split("(")[0])
        parts.append(text.split("(", 1)[1].split(")")[0])
    for sep in (",", " — ", " - ", " incl"):
        if sep in text:
            parts.append(text.split(sep)[0])
    if " and " in text and "(" not in text:      # "Headlights and tail lights" -> each half
        parts.extend(text.split(" and "))
    out = []
    for a in parts:
        n = speech_norm(a)
        if n and n not in out:
            out.append(n)
    return out


def _covered(toks, heard):
    """Alias words that were heard, allowing near-misses ("horned" ~ "horn")."""
    return {t for t in toks if t in heard or difflib.get_close_matches(t, heard, 1, .8)}


def _tokens(s):
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in s.split()} - _STOP


def match_items(heard, aliases, conf=100):
    """aliases: {key: [alias, ...]} -> keys of the items the heard words refer to.

    1. Every item with an alias whose words were all heard (so "horn and bumpers" marks both,
       and filler like "that he and his game now its emergency brake" still matches). An item
       is dropped if its matched words are a subset of another match ("windshield" inside
       "windshield large crack"). Confidence is ignored here: a full phrase match is strong
       evidence even when the dictation engine is unsure about the filler words.
    2. Else the best alias with >= 75% of its words heard.
    3. Else (only if the engine was reasonably confident) a short phrase that just one item
       contains ("speedometer", "seat belts")."""
    words = speech_norm(heard).split()
    h = _tokens(" ".join(words))
    if not h:
        return []
    plain = set(h)
    h |= _tokens(" ".join(a + b for a, b in zip(words, words[1:])))   # "head lights"
    full, best = {}, (0.0, 0, None)
    for key, al in aliases.items():
        for a in al:
            toks = _tokens(a)
            if not toks:
                continue
            hit = len(_covered(toks, h))
            if hit == len(toks) and len(toks) > len(full.get(key, ())):
                full[key] = toks
            score = hit / len(toks)
            if score >= .75 and (score, hit) > best[:2]:
                best = (score, hit, key)
    if full:
        return [k for k, t in full.items()
                if not any(t < t2 for k2, t2 in full.items() if k2 != k)]
    if best[2] is not None:
        return [best[2]]
    if conf < 20:
        return []
    owners = [k for k, al in aliases.items()
              if len(_covered(plain, set().union(*(_tokens(a) for a in al)))) == len(plain)]
    return owners if len(owners) == 1 else []


class SpeechListener:
    def __init__(self, phrases):
        self.q = queue.Queue()
        enc = base64.b64encode(PS_LISTEN.encode("utf-16-le")).decode()
        self.proc = subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
             "-EncodedCommand", enc],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=0x08000000 if IS_WIN else 0,                   # CREATE_NO_WINDOW
            text=True, encoding="utf-8", errors="replace")
        self.proc.stdin.write("\t".join(phrases) + "\n")
        self.proc.stdin.close()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.proc.stdout:
            self.q.put(line.strip().lstrip("\ufeff"))
        self.q.put("EXIT")

    def stop(self):
        try:
            self.proc.kill()
        except OSError:
            pass


# ---------------------------------------------------------------- Whisper (optional download)
# A private Python 3.12 (embeddable) + faster-whisper + CUDA libs installed under
# %APPDATA%\ChecklistTool\whisper. The app talks to worker.py over stdout with the same
# READY / HEARD|engine|conf|text protocol as the Windows engine.
WHISPER_DIR = os.path.join(DATA_DIR, "whisper")
WHISPER_PY = os.path.join(WHISPER_DIR, "py", "python.exe")
WHISPER_WORKER = os.path.join(WHISPER_DIR, "worker.py")
WHISPER_OK = os.path.join(WHISPER_DIR, "installed.ok")
WHISPER_LOG = os.path.join(WHISPER_DIR, "log.txt")
WHISPER_MODEL = "small.en"
PY_EMBED_URL = "https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip"
GET_PIP_URL = "https://bootstrap.pypa.io/get-pip.py"
WHISPER_PACKAGES = ["faster-whisper", "sounddevice", "numpy",
                    "nvidia-cublas-cu12", "nvidia-cudnn-cu12==9.*"]

WORKER_SRC = r"""
import glob, json, math, os, queue, sys, wave
BASE = os.path.dirname(os.path.abspath(__file__))
MODELS = os.path.join(BASE, "models")
MODEL = sys.argv[2] if len(sys.argv) > 2 else "small.en"
for d in glob.glob(os.path.join(BASE, "py", "Lib", "site-packages", "nvidia", "*", "bin")):
    os.add_dll_directory(d)
    os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")


def say(s):
    sys.stdout.write(s + "\n")
    sys.stdout.flush()


def input_devices():
    import sounddevice as sd
    apis = sd.query_hostapis()
    wasapi = next((i for i, a in enumerate(apis) if "WASAPI" in a["name"]), None)
    return [(i, d["name"]) for i, d in enumerate(sd.query_devices())
            if d["max_input_channels"] > 0 and (wasapi is None or d["hostapi"] == wasapi)]


def load_model():
    import numpy as np
    from faster_whisper import WhisperModel
    try:
        m = WhisperModel(MODEL, device="cuda", compute_type="int8_float16", download_root=MODELS)
        list(m.transcribe(np.zeros(16000, dtype=np.float32), language="en")[0])
        return m, "GPU"
    except Exception as ex:
        say("INFO|GPU unavailable (" + str(ex)[:60] + "), using CPU")
        return WhisperModel(MODEL, device="cpu", compute_type="int8", download_root=MODELS), "CPU"


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "listen"
    if cmd == "devices":
        say(json.dumps([n for _, n in input_devices()]))
        return
    if cmd == "prefetch":
        from faster_whisper import WhisperModel
        WhisperModel(MODEL, device="cpu", compute_type="int8", download_root=MODELS)
        say("OK")
        return
    cfg = json.loads(sys.stdin.readline() or "{}")
    import numpy as np
    say("INFO|Loading Whisper…")
    model, where = load_model()
    q = queue.Queue()
    wav = os.environ.get("CHECKLIST_SPEECH_WAV")
    if wav:                                     # test mode: feed a WAV file instead of the mic
        with wave.open(wav) as w:
            sr = w.getframerate()
            pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
            pcm = pcm.reshape(-1, w.getnchannels())[:, 0].astype(np.float32) / 32768
        step = int(sr * .03)
        for i in range(0, len(pcm), step):
            q.put(pcm[i:i + step])
        q.put(np.zeros(int(sr), dtype=np.float32))
        q.put(None)
    else:
        import sounddevice as sd
        dev = None
        if cfg.get("mic"):
            dev = next((i for i, n in input_devices() if n == cfg["mic"]), None)
        sr = int(sd.query_devices(dev, "input")["default_samplerate"])
        stream = sd.InputStream(device=dev, channels=1, samplerate=sr, dtype="float32",
                                blocksize=int(sr * .03),
                                callback=lambda d, f, t, st: q.put(d[:, 0].copy()))
        stream.start()
    say("READY|" + where)
    prompt = cfg.get("prompt", "")
    floor, buf, pre, speaking, silence = .003, [], [], False, 0.0
    while True:
        frame = q.get()
        if frame is None:
            say("END")
            return
        rms = float(np.sqrt(np.mean(frame ** 2))) + 1e-9
        if not speaking:
            floor = .95 * floor + .05 * min(rms, floor * 3)
            pre = (pre + [frame])[-10:]                     # 300 ms pre-roll
            if rms > max(floor * 3, .008):
                speaking, buf, silence = True, list(pre), 0.0
            continue
        buf.append(frame)
        silence = silence + len(frame) / sr if rms < max(floor * 2, .005) else 0.0
        dur = sum(len(b) for b in buf) / sr
        if silence < .7 and dur < 12:
            continue
        speaking = False
        if dur - silence < .25:
            continue
        audio = np.concatenate(buf)
        a16 = np.interp(np.arange(0, len(audio), sr / 16000), np.arange(len(audio)),
                        audio).astype(np.float32)
        segs, _ = model.transcribe(a16, language="en", beam_size=5, initial_prompt=prompt,
                                   condition_on_previous_text=False, vad_filter=True,
                                   without_timestamps=True)
        segs = [x for x in segs if x.no_speech_prob < .6]
        text = " ".join(x.text.strip() for x in segs).strip()
        if text:
            lp = sum(x.avg_logprob for x in segs) / len(segs)
            say("HEARD|whisper|%d|%s" % (int(math.exp(lp) * 100), text))


try:
    main()
except Exception as ex:
    say("ERR|" + str(ex)[:200])
"""


def whisper_installed():
    return os.path.exists(WHISPER_OK) and os.path.exists(WHISPER_PY)


def write_worker():
    with open(WHISPER_WORKER, "w", encoding="utf-8") as f:
        f.write(WORKER_SRC)


def _run_logged(args):
    with open(WHISPER_LOG, "a", encoding="utf-8") as log:
        log.write("\n$ " + " ".join(args) + "\n")
        log.flush()
        r = subprocess.run(args, stdout=log, stderr=log, stdin=subprocess.DEVNULL,
                           creationflags=0x08000000 if IS_WIN else 0)
    if r.returncode:
        raise RuntimeError(f"step failed (see {WHISPER_LOG})")


class WhisperInstaller(threading.Thread):
    """Background download/installation; `status` is polled by the settings page."""

    def __init__(self):
        super().__init__(daemon=True)
        self.status, self.done, self.error = "Starting…", False, None

    def run(self):
        import urllib.request
        import zipfile
        try:
            os.makedirs(WHISPER_DIR, exist_ok=True)
            pydir = os.path.dirname(WHISPER_PY)
            if not os.path.exists(WHISPER_PY):
                self.status = "Downloading Python runtime…"
                z = os.path.join(WHISPER_DIR, "py.zip")
                urllib.request.urlretrieve(PY_EMBED_URL, z)
                with zipfile.ZipFile(z) as zf:
                    zf.extractall(pydir)
                os.remove(z)
                for pth in os.listdir(pydir):           # enable site-packages
                    if pth.endswith("._pth"):
                        with open(os.path.join(pydir, pth), "w") as f:
                            f.write("python312.zip\n.\nLib\\site-packages\nimport site\n")
            if not os.path.exists(os.path.join(pydir, "Lib", "site-packages", "pip")):
                self.status = "Installing pip…"
                gp = os.path.join(WHISPER_DIR, "get-pip.py")
                urllib.request.urlretrieve(GET_PIP_URL, gp)
                _run_logged([WHISPER_PY, gp, "--no-warn-script-location"])
                os.remove(gp)
            self.status = "Downloading Whisper + GPU libraries (~2 GB, a few minutes)…"
            _run_logged([WHISPER_PY, "-m", "pip", "install", "--no-warn-script-location",
                         "--disable-pip-version-check", *WHISPER_PACKAGES])
            self.status = "Downloading speech model…"
            write_worker()
            _run_logged([WHISPER_PY, "-u", WHISPER_WORKER, "prefetch", WHISPER_MODEL])
            open(WHISPER_OK, "w").close()
            self.status = "Installed"
        except Exception as ex:                       # network, disk, pip…
            self.error = str(ex)[:120]
        self.done = True


def list_mics():
    """Input device names as seen by the Whisper worker (WASAPI)."""
    write_worker()
    r = subprocess.run([WHISPER_PY, "-u", WHISPER_WORKER, "devices"], capture_output=True,
                       env={**os.environ, "PYTHONIOENCODING": "utf-8"}, encoding="utf-8",
                       text=True, creationflags=0x08000000 if IS_WIN else 0, timeout=30)
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return []


class WhisperListener:
    def __init__(self, prompt, mic):
        self.q = queue.Queue()
        write_worker()
        self.log = open(WHISPER_LOG, "a", encoding="utf-8")
        self.proc = subprocess.Popen(
            [WHISPER_PY, "-u", WHISPER_WORKER, "listen", WHISPER_MODEL],
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log,
            creationflags=0x08000000 if IS_WIN else 0,
            text=True, encoding="utf-8", errors="replace")
        self.proc.stdin.write(json.dumps({"prompt": prompt, "mic": mic}) + "\n")
        self.proc.stdin.close()
        threading.Thread(target=self._read, daemon=True).start()

    _read = SpeechListener._read
    stop = SpeechListener.stop


# ---------------------------------------------------------------- one tab's list
class TabView:
    def __init__(self, app, td):
        self.app, self.data = app, td
        c, P = app.c, app.px
        self.frame = tk.Frame(app.card, bg=c["panel"])

        mid = tk.Frame(self.frame, bg=c["panel"])
        mid.pack(fill="both", expand=True, padx=(P(5), P(2)), pady=(P(5), 0))
        self.canvas = tk.Canvas(mid, bg=c["panel"], highlightthickness=0, bd=0, width=1, height=1)
        self.sb = ttk.Scrollbar(mid, orient="vertical", style="Thin.Vertical.TScrollbar",
                                command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self._sb_set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=c["panel"])
        self.win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>",
                        lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", self._on_resize)
        self._sb_shown = False

        foot = tk.Frame(self.frame, bg=c["panel"])
        foot.pack(fill="x", padx=P(6), pady=(P(2), P(4)))
        self.missing = tk.Label(foot, bg=c["panel"], fg=c["muted"], font=app.f_missing)
        self.missing.pack(side="left")
        app.button(foot, "Add", self.add_item, kind="accent").pack(side="right")
        self.start_btn = app.button(foot, "Start Inspection", self.toggle_inspection)
        self.stop_btn = app.button(foot, "Stop Inspection", self.toggle_inspection,
                                   kind="primary")
        self.start_btn.pack(side="right", padx=(0, P(6)))
        self.clear_btn = app.button(foot, "Clear", self.clear_checks)
        self.clear_btn.pack(side="right", padx=(0, P(6)))
        self.status = tk.Label(foot, bg=c["panel"], fg=c["muted"], font=app.f_small)
        self.status.pack(side="right", padx=(0, P(8)))

        self.listener = None
        self.labels = {}
        self._ncol = 0
        self.render()

    def _sb_set(self, lo, hi):
        need = not (float(lo) <= 0 and float(hi) >= 1)
        if need != self._sb_shown:
            self._sb_shown = need
            if need:
                self.sb.pack(side="right", fill="y", before=self.canvas, padx=self.app.px(2))
            else:
                self.sb.pack_forget()
        self.sb.set(lo, hi)

    def _on_resize(self, e):
        self.canvas.itemconfigure(self.win, width=e.width)
        ncol, colw = self._layout(len(self.data["items"]))
        if (ncol, colw) != self._ncol:
            self.render()

    def _layout(self, n):
        """Columns that fit the canvas at the configured column width -> (count, width px)."""
        avail = max(self.canvas.winfo_width(), 1)
        ncol, colw, _gap = self.app.column_fit(avail)
        ncol = min(ncol, max(n, 1))
        return ncol, (min(colw, avail) if ncol == 1 else colw)

    # ---- actions
    def add_item(self):
        """Append a blank item and open it for inline editing (empty = discarded)."""
        item = {"text": "", "done": False}
        self.data["items"].append(item)
        self.render()
        self.canvas.update_idletasks()
        self.canvas.yview_moveto(1.0)
        self.edit_inline(item, new=True)

    def toggle(self, item, value):
        item["done"] = value
        self.changed()

    # ---- drag to reorder
    def _press(self, e, rec):
        self._drag = {"rec": rec, "x": e.x_root, "y": e.y_root, "on": False, "w": e.widget,
                      "target": None}

    def _motion(self, e, rec):
        d, P = getattr(self, "_drag", None), self.app.px
        if not d:
            return
        if not d["on"]:
            if abs(e.x_root - d["x"]) + abs(e.y_root - d["y"]) < P(6):
                return
            d["on"] = True
            self._cancel_click()
            rec["drag"] = True
            self._paint(rec)
            d["w"].configure(cursor="fleur")
            self._ind = tk.Frame(self.inner, bg=self.app.c["accent"], height=P(2))
        cy = e.y_root - self.canvas.winfo_rooty()           # auto-scroll near the edges
        if cy < P(24):
            self.canvas.yview_scroll(-1, "units")
        elif cy > self.canvas.winfo_height() - P(24):
            self.canvas.yview_scroll(1, "units")
        d["target"] = self._drop_target(e.x_root, e.y_root)
        if d["target"]:
            tr, after = d["target"]
            hld = tr["content"].master
            y = hld.winfo_rooty() - self.inner.winfo_rooty()
            y = y + hld.winfo_height() + P(1) if after else y - P(3)
            self._ind.place(x=hld.winfo_rootx() - self.inner.winfo_rootx(), y=y,
                            width=hld.winfo_width(), height=P(2))
            self._ind.lift()

    def _drop_target(self, x, y):
        """Nearest item in the column under the pointer -> (rec, insert_after)."""
        best = None
        for r in self.recs.values():
            hld = r["content"].master
            col = hld.master
            cx, cw = col.winfo_rootx(), col.winfo_width()
            dx = 0 if cx <= x < cx + cw else min(abs(x - cx), abs(x - cx - cw))
            mid = hld.winfo_rooty() + hld.winfo_height() / 2
            key = (dx, abs(y - mid))
            if best is None or key < best[0]:
                best = (key, r, y >= mid)
        return (best[1], best[2]) if best else None

    def _release(self, e, rec):
        d, self._drag = getattr(self, "_drag", None), None
        if not d:
            return
        if not d["on"]:
            self._click_later(rec["item"])
            return
        rec["drag"] = False
        try:
            d["w"].configure(cursor="hand2")
            self._ind.destroy()
        except tk.TclError:
            pass
        tgt = d["target"]
        if not tgt or tgt[0] is rec:
            self._paint(rec)
            return
        items, it = self.data["items"], rec["item"]
        del items[self._index(it)]
        items.insert(self._index(tgt[0]["item"]) + (1 if tgt[1] else 0), it)
        self.changed()

    def _click_later(self, item):
        self._cancel_click()
        self._pending = self.app.root.after(
            220, lambda: (setattr(self, "_pending", None), self.toggle(item, not item["done"])))

    def _cancel_click(self):
        if getattr(self, "_pending", None):
            self.app.root.after_cancel(self._pending)
            self._pending = None

    def _edit_now(self, item):
        self._cancel_click()
        self.edit_inline(item)

    def delete_item(self, item):
        if self.app.s["confirm_delete"] and not self.app.confirm(
                f"Delete \"{item['text']}\"?", "Delete"):
            return
        items = self.data["items"]
        del items[self._index(item)]
        self.changed()

    def _index(self, item):
        """Position by identity (two items can have the same text)."""
        return next(i for i, x in enumerate(self.data["items"]) if x is item)

    def move_item(self, item, delta):
        items = self.data["items"]
        i = self._index(item)
        j = i + delta
        if 0 <= j < len(items):
            items[i], items[j] = items[j], items[i]
            self.changed()

    def clear_completed(self):
        done = [i for i in self.data["items"] if i["done"]]
        if not done:
            return
        if self.app.s["confirm_delete"] and not self.app.confirm(
                f"Remove {len(done)} completed item(s)?", "Remove"):
            return
        self.data["items"] = [i for i in self.data["items"] if not i["done"]]
        self.changed()

    def changed(self):
        self.app.save()
        self.render()

    # ---- voice inspection: heard items get a coloured border
    def toggle_inspection(self):
        if self.listener:                       # Stop Inspection also resets the checklist
            self.stop_inspection()
            self.clear_checks()
        else:
            self.start_inspection()

    def clear_checks(self):
        """Reset every item on this tab: untick the box and drop the green 'heard' mark."""
        for it in self.data["items"]:
            it["done"] = False
            it.pop("heard", None)
        self.changed()

    def start_inspection(self):
        items = self.data["items"]
        if not items:
            self.status.configure(text="No items to inspect")
            return
        self._aliases = {i: speech_aliases(it["text"]) for i, it in enumerate(items)}
        phrases = sorted({a for al in self._aliases.values() for a in al})
        for it in items:
            it.pop("heard", None)
        self.changed()
        use_whisper = self.app.s["speech_engine"] == "whisper" and whisper_installed()
        try:
            if use_whisper:
                prompt = "Vehicle inspection checklist: " + ", ".join(
                    it["text"] for it in items)
                self.listener = WhisperListener(prompt[:800], self.app.s["mic_name"])
            else:
                self.listener = SpeechListener(phrases)
        except OSError as ex:
            self.status.configure(text=f"Can't start speech: {ex}")
            return
        self.start_btn.pack_forget()
        self.stop_btn.pack(side="right", padx=(0, self.app.px(6)), before=self.clear_btn)
        self.status.configure(text="Starting mic…", fg=self.app.c["muted"])
        self._poll()

    def stop_inspection(self, msg=""):
        if self.listener:
            self.listener.stop()
            self.listener = None
        try:
            self.stop_btn.pack_forget()
            self.start_btn.pack(side="right", padx=(0, self.app.px(6)), before=self.clear_btn)
            self.status.configure(text=msg)
        except tk.TclError:
            pass

    def _poll(self):
        lst = self.listener
        if not lst:
            return
        c = self.app.c
        while True:
            try:
                line = lst.q.get_nowait()
            except queue.Empty:
                break
            if line.startswith("READY"):
                where = line.split("|")[1] if "|" in line else ""
                self.status.configure(text=f"Listening… {where}".strip(), fg=c["accent"])
            elif line.startswith("INFO|"):
                self.status.configure(text=line[5:][:90], fg=c["muted"])
            elif line.startswith("HEARD|"):
                _, _gram, conf, text = (line.split("|", 3) + ["", "", ""])[:4]
                items = self.data["items"]
                keys = [k for k in match_items(text, self._aliases, int(conf or 0))
                        if k < len(items)]
                if keys:
                    for k in keys:
                        items[k]["heard"] = True
                    self.changed()
                    names = ", ".join(items[k]["text"] for k in keys)
                    self.status.configure(text=f"✓ {names}"[:90], fg=c["ok"])
                else:
                    self.status.configure(text=f"? {text} ({conf}%)"[:90], fg=c["muted"])
            elif line.startswith("ERR|"):
                self.stop_inspection("Mic error: " + line[4:][:80])
                return
            elif line in ("END", "EXIT"):
                self.stop_inspection("Stopped")
                return
        self.app.root.after(100, self._poll)

    # ---- drawing
    def render(self):
        """Repaint in place when only states changed (no flicker); otherwise rebuild the rows
        off-screen in a fresh frame and swap it in with one redraw."""
        if getattr(self, "_building", False):  # Tk fires <Configure> synchronously while we
            self._rerender = True               # lay out; re-run once the build is done
            return
        app = self.app
        items = list(self.data["items"])
        if app.s["completed_to_bottom"]:
            items.sort(key=lambda i: i["done"])
        ncol, colw = self._layout(len(items))
        sig = (tuple((id(i), i["text"]) for i in items), ncol, colw,
               int(app.s["font_size"]))
        if items and sig == getattr(self, "_sig", None):
            for rec in self.recs.values():
                self._paint(rec)
            self._update_missing()
            return
        self._sig = sig
        self._building, self._rerender = True, False
        try:
            self._rebuild(items, ncol, colw)
        finally:
            self._building = False
        if self._rerender:
            self._rerender = False
            self.app.root.after_idle(self.render)

    def _update_missing(self):
        n = len(self.data["items"])
        d = sum(1 for i in self.data["items"] if i["done"])
        self.missing.configure(text=f"{n - d} missing" if n else "")

    def _paint(self, rec):
        c, app, item = self.app.c, self.app, rec["item"]
        done, hot = item["done"], rec["hot"]
        bgc = c["panel2"] if hot else c["panel"]
        if item.get("heard"):                   # border only: green at ~10% opacity
            edge = blend(c["ok"], c["border2"] if hot else c["border"], .15)
        else:
            edge = c["border2"] if hot else c["border"]
        for k in ("content", "cb", "lbl", "x"):
            rec[k].configure(bg=bgc)
        if rec.get("drag"):
            edge = c["accent"]
        rec["row"].itemconfigure("box", fill=bgc, outline=edge)
        if rec["cb"].value != bool(done):
            rec["cb"].set(done)
        rec["lbl"].configure(
            font=app.f_item_strike if (done and app.s["strike_completed"]) else app.f_item,
            fg=c["muted"] if done else c["text"])
        rec["x"].configure(fg=c["muted"] if hot else bgc)

    def _rebuild(self, items, ncol, colw):
        app, c, P = self.app, self.app.c, self.app.px
        y = self.canvas.yview()[0]
        old = self.inner
        inner = tk.Frame(self.canvas, bg=c["panel"])
        inner.bind("<Configure>",
                   lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.labels, self.recs = {}, {}
        self._ncol = (ncol, colw)

        if not items:
            tk.Label(inner, text="No items yet", bg=c["panel"], fg=c["muted"],
                     font=app.f_small).grid(row=1, column=0, columnspan=99, pady=P(30))
        rows_per_col = -(-len(items) // ncol) if items else 1
        cols = []
        for k in range(ncol):
            if k:  # 1px divider between columns (like the gutters in ScreenShotCanvas)
                tk.Frame(inner, bg=c["border"], width=1).grid(
                    row=0, column=2 * k - 1, sticky="ns", padx=P(6))
            col = tk.Frame(inner, bg=c["panel"])
            col.grid(row=0, column=2 * k, sticky="nw")
            tk.Frame(col, bg=c["panel"], width=colw, height=0).pack()
            cols.append(col)
        wrap = max(colw - P(56), 40)
        # vertically centre the checkbox / ✕ on the first text line's visual centre
        # (Segoe UI glyphs sit at ~72% of the ascent, lower than linespace/2)
        lbl_inset = 2 + 1                      # tk.Label default borderwidth + pady
        text_mid = P(1) + lbl_inset + round(app.f_item.metrics("ascent") * .72)
        cb_top = max(text_mid - P(14) // 2, 0)
        x_top = max(text_mid - lbl_inset - round(app.f_tiny.metrics("ascent") * .72), 0)
        inset, radius = P(3), P(7)
        for idx, item in enumerate(items):
            # rounded box: a canvas placed behind the content draws the outline/fill
            holder = tk.Frame(cols[idx // rows_per_col], bg=c["panel"])
            holder.pack(fill="x", pady=(0, P(4)))
            row = tk.Canvas(holder, bg=c["panel"], highlightthickness=0, bd=0, cursor="hand2")
            row.place(x=0, y=0, relwidth=1, relheight=1)
            content = tk.Frame(holder, bg=c["panel"], cursor="hand2")
            content.pack(fill="x", padx=inset, pady=inset)
            cb = app.checkbox(content, item["done"], lambda v, it=item: self.toggle(it, v),
                              bg=c["panel"])
            cb.pack(side="left", anchor="n", padx=(P(3), P(7)), pady=(cb_top, P(1)))
            lbl = tk.Label(content, text=item["text"], bg=c["panel"], font=app.f_item,
                           anchor="w", justify="left", wraplength=wrap, cursor="hand2")
            lbl.pack(side="left", fill="x", expand=True, pady=P(1))
            x = tk.Label(content, text="✕", bg=c["panel"], font=app.f_tiny, cursor="hand2",
                         padx=P(6))
            x.pack(side="right", anchor="n", pady=(x_top, P(1)))
            content.x = x
            rec = {"item": item, "row": row, "content": content, "cb": cb, "lbl": lbl,
                   "x": x, "hot": False}

            def box(w, h, row=row, rec=rec):
                row.delete("box")
                round_rect(row, 0, 0, w - 1, h - 1, radius, tags="box", width=1)
                self._paint(rec)

            rec["box"] = box
            row.bind("<Configure>", lambda e, b=box: b(e.width, e.height))
            self.labels[id(item)] = lbl
            self.recs[id(item)] = rec

            def hover(on, rec=rec):
                rec["hot"] = on
                self._paint(rec)

            for w in (row, content, cb, lbl, x):
                w.bind("<Enter>", lambda e, h=hover: h(True), add="+")
                w.bind("<Leave>", lambda e, h=hover: h(False), add="+")
                w.bind("<Button-3>", lambda e, it=item: self.item_menu(e, it), add="+")
            x.bind("<Enter>", lambda e, x=x: x.configure(fg=c["err"]), add="+")
            x.bind("<Button-1>", lambda e, it=item: self.delete_item(it))
            # click anywhere on the item toggles it; delayed so a double-click can edit instead
            # press+release = toggle (delayed for double-click = edit); press+move = drag
            for w in (row, content, lbl):
                w.bind("<ButtonPress-1>", lambda e, r=rec: self._press(e, r))
                w.bind("<B1-Motion>", lambda e, r=rec: self._motion(e, r))
                w.bind("<ButtonRelease-1>", lambda e, r=rec: self._release(e, r))
                w.bind("<Double-Button-1>", lambda e, it=item: self._edit_now(it))

        self._update_missing()
        inner.update_idletasks()
        for rec in self.recs.values():          # draw boxes before the swap (no flash)
            rec["box"](colw, rec["content"].winfo_reqheight() + 2 * inset)
        inner.update_idletasks()
        self.inner = inner
        self.canvas.itemconfigure(self.win, window=inner)
        old.destroy()
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        self.canvas.yview_moveto(y)

    def edit_inline(self, item, new=False):
        lbl = self.labels.get(id(item))
        if lbl is None:
            return
        app = self.app
        wrap, ent = app.entry(lbl.master, app.f_item)
        ent.insert(0, item["text"])
        lbl.pack_forget()
        wrap.pack(side="left", fill="x", expand=True, pady=app.px(1), before=lbl.master.x)
        ent.focus_force()
        ent.select_range(0, "end")
        state = {"done": False}

        def commit(save):
            if state["done"]:
                return
            state["done"] = True
            self._sig = None                    # the row was swapped for an entry: rebuild
            text = ent.get().strip()
            if save and text:
                item["text"] = text
                self.changed()
            elif new:
                self.data["items"].remove(item)
                self.changed()
            else:
                self.render()

        ent.bind("<Return>", lambda e: commit(True))
        ent.bind("<FocusOut>", lambda e: commit(True))
        ent.bind("<Escape>", lambda e: commit(False))

    def item_menu(self, e, item):
        m = self.app.menu()
        m.add_command(label="Edit", command=lambda: self.edit_inline(item))
        m.add_command(label="Move up", command=lambda: self.move_item(item, -1))
        m.add_command(label="Move down", command=lambda: self.move_item(item, 1))
        m.add_separator()
        m.add_command(label="Delete", command=lambda: self.delete_item(item))
        m.tk_popup(e.x_root, e.y_root)


# ---------------------------------------------------------------- app
class App:
    def __init__(self, root):
        self.root = root
        self.data = load_data()
        self.s = self.data["settings"]
        self.page = "list"
        self.hwnd = None
        self._drag = None
        self._move = None
        self._resize = None

        root.withdraw()
        root.title(APP_NAME)
        root.overrideredirect(True)
        self.S = root.winfo_fpixels("1i") / 96.0

        fam = "Segoe UI" if "Segoe UI" in tkfont.families() else \
            tkfont.nametofont("TkDefaultFont").actual("family")
        P = self.px
        self.f_ui = tkfont.Font(family=fam, size=-P(12))
        self.f_bold = tkfont.Font(family=fam, size=-P(12), weight="bold")
        self.f_small = tkfont.Font(family=fam, size=-P(11))
        self.f_tiny = tkfont.Font(family=fam, size=-P(10))
        self.f_label = tkfont.Font(family=fam, size=-P(10), weight="bold")
        self.f_plus = tkfont.Font(family=fam, size=-P(14), weight="bold")
        self.f_item = tkfont.Font(family=fam)
        self.f_item_strike = tkfont.Font(family=fam, overstrike=1)
        self.f_missing = tkfont.Font(family=fam, weight="bold")
        self.apply_font_size()

        self.style = ttk.Style()
        self.style.theme_use("clam")

        self.build()
        self.restore_geometry()

        root.bind("<Control-t>", lambda e: self.new_tab())
        root.bind("<Control-n>", lambda e: self.add_item())
        root.bind_class("Entry", "<Control-t>", lambda e: (self.new_tab(), "break")[1])
        root.bind("<F2>", lambda e: self.rename_tab(self.active_index()))
        root.bind("<Control-p>", lambda e: self.toggle_on_top())
        root.bind("<Control-comma>", lambda e: self.toggle_settings())
        root.bind("<Control-Tab>", lambda e: self.cycle_tab(1))
        root.bind("<Control-Shift-Tab>", lambda e: self.cycle_tab(-1))
        root.bind_all("<MouseWheel>", self.on_wheel)
        root.bind("<FocusOut>", lambda e: root.after(50, self._check_focus_lost))
        root.after(0, self.win_setup)
        root.after(2000, self._pin_tick)

    # ---- helpers
    def px(self, n):
        return max(1, round(n * self.S))

    @property
    def c(self):
        return THEMES.get(self.s["theme"], THEMES["dark"])

    def apply_font_size(self):
        n = int(self.s["font_size"])
        self.f_item.configure(size=n)
        self.f_item_strike.configure(size=n)
        self.f_missing.configure(size=int(self.s["missing_size"]))

    def column_fit(self, avail):
        """How many columns of `column_width` fit in `avail` px -> (count, col px, gap px)."""
        colw, gap = self.px(int(self.s["column_width"])), self.px(13)
        return max(1, (avail + gap) // (colw + gap)), colw, gap

    def active_index(self):
        return min(max(int(self.data.get("active_tab", 0)), 0), len(self.data["tabs"]) - 1)

    # ---- small widget factory (styles from ScreenShotCanvas Tool)
    def tb_button(self, parent, text, cmd, font=None, close=False):
        """`.tb` — transparent title-bar button, muted text, panel-2 on hover, accent when on."""
        c = self.c
        b = tk.Label(parent, text=text, bg=c["bg"], fg=c["muted"], font=font or self.f_small,
                     padx=self.px(6), pady=0, cursor="hand2")
        b.on = False

        def enter(_e):
            b.configure(bg=c["close"] if close else c["panel2"],
                        fg="#ffffff" if close else c["text"])

        def leave(_e=None):
            b.configure(bg=c["bg"], fg=c["accent"] if b.on else c["muted"])

        b.bind("<Enter>", enter)
        b.bind("<Leave>", leave)
        b.bind("<Button-1>", lambda e: cmd())
        b.refresh = leave
        return b

    def set_on(self, b, on):
        b.on = on
        b.refresh()

    def button(self, parent, text, cmd, kind="normal"):
        """Card button: panel-2 fill + 1px border; 'accent' = accent bold text; 'primary' = filled."""
        c, P = self.c, self.px
        if kind == "primary":
            bg, fg, bd, font = c["accent"], c["on_accent"], c["accent"], self.f_label
        elif kind == "accent":
            bg, fg, bd, font = c["panel2"], c["accent"], c["border"], self.f_label
        else:
            bg, fg, bd, font = c["panel2"], c["muted"], c["border"], self.f_small
        b = tk.Label(parent, text=text, bg=bg, fg=fg, font=font, padx=P(8), pady=P(3),
                     highlightthickness=1, highlightbackground=bd, highlightcolor=bd,
                     cursor="hand2")
        hover_bd = c["accent"] if kind in ("accent", "primary") else c["muted"]
        hover_fg = fg if kind != "normal" else c["text"]
        b.bind("<Enter>", lambda e: b.configure(highlightbackground=hover_bd, fg=hover_fg))
        b.bind("<Leave>", lambda e: b.configure(highlightbackground=bd, fg=fg))
        b.bind("<Button-1>", lambda e: cmd())
        return b

    def link(self, parent, text, cmd):
        c = self.c
        bg = parent.cget("bg")
        b = tk.Label(parent, text=text, bg=bg, fg=c["muted"], font=self.f_small, cursor="hand2")
        b.bind("<Enter>", lambda e: b.configure(fg=c["text"]))
        b.bind("<Leave>", lambda e: b.configure(fg=c["muted"]))
        b.bind("<Button-1>", lambda e: cmd())
        return b

    def entry(self, parent, font, placeholder=None):
        """24px input: panel-2 fill, 1px border that turns accent on focus."""
        c, P = self.c, self.px
        wrap = tk.Frame(parent, bg=c["panel2"], highlightthickness=1,
                        highlightbackground=c["border"], highlightcolor=c["border"])
        e = tk.Entry(wrap, bg=c["panel2"], fg=c["text"], insertbackground=c["text"],
                     relief="flat", bd=0, highlightthickness=0, font=font,
                     selectbackground=c["accent"], selectforeground=c["on_accent"])
        e.pack(fill="x", padx=P(6), pady=P(3))
        e.placeholder = placeholder
        e.ph_on = False

        def ph_show(_e=None):
            if placeholder and not e.get():
                e.ph_on = True
                e.insert(0, placeholder)
                e.configure(fg=c["muted"])

        def focus_in(_e):
            wrap.configure(highlightbackground=c["accent"])
            if e.ph_on:
                e.delete(0, "end")
                e.configure(fg=c["text"])
                e.ph_on = False

        def focus_out(_e):
            wrap.configure(highlightbackground=c["border"])
            ph_show()

        e.bind("<FocusIn>", focus_in, add="+")
        e.bind("<FocusOut>", focus_out, add="+")
        wrap.bind("<Button-1>", lambda ev: e.focus_set())
        ph_show()
        return wrap, e

    def checkbox(self, parent, value, on_change, bg):
        c, s = self.c, self.px(14)
        cv = tk.Canvas(parent, width=s, height=s, bg=bg, highlightthickness=0, bd=0,
                       cursor="hand2")
        cv.value, cv.hot = bool(value), False

        def draw():
            cv.delete("all")
            if cv.value:
                cv.create_rectangle(0, 0, s - 1, s - 1, fill=c["accent"], outline=c["accent"])
                cv.create_line(s * .24, s * .52, s * .43, s * .71, s * .78, s * .3,
                               fill=c["on_accent"], width=max(2, self.px(2)),
                               capstyle="round", joinstyle="round")
            else:
                cv.create_rectangle(0, 0, s - 1, s - 1, fill=c["panel2"],
                                    outline=c["accent"] if cv.hot else c["border2"])

        def click(_e):
            cv.value = not cv.value
            draw()
            on_change(cv.value)

        def hot(on):
            cv.hot = on
            draw()

        def set_value(v):
            cv.value = bool(v)
            draw()

        cv.set = set_value
        cv.bind("<Button-1>", click)
        cv.bind("<Enter>", lambda e: hot(True), add="+")
        cv.bind("<Leave>", lambda e: hot(False), add="+")
        draw()
        return cv

    def slider(self, parent, lo, hi, value, on_change, on_release):
        """Thin 3px track with a 10px accent thumb (like the rotation slider)."""
        c, P = self.c, self.px
        h = P(14)
        cv = tk.Canvas(parent, height=h, width=P(120), bg=parent.cget("bg"),
                       highlightthickness=0, bd=0, cursor="hand2")
        state = {"v": value}

        def draw(_e=None):
            cv.delete("all")
            w = cv.winfo_width()
            r = P(5)
            x0, x1 = r, max(w - r, r + 1)
            cv.create_line(x0, h / 2, x1, h / 2, fill=c["border2"], width=P(3), capstyle="round")
            x = x0 + (state["v"] - lo) / (hi - lo) * (x1 - x0)
            cv.create_line(x0, h / 2, x, h / 2, fill=c["accent"], width=P(3), capstyle="round")
            cv.create_oval(x - r, h / 2 - r, x + r, h / 2 + r, fill=c["accent"], outline="")

        def set_from(e):
            r = P(5)
            w = max(cv.winfo_width() - 2 * r, 1)
            v = lo + (min(max(e.x - r, 0), w) / w) * (hi - lo)
            state["v"] = round(v)
            draw()
            on_change(state["v"])

        cv.bind("<Configure>", draw)
        cv.bind("<Button-1>", set_from)
        cv.bind("<B1-Motion>", set_from)
        cv.bind("<ButtonRelease-1>", lambda e: on_release())
        return cv

    def menu(self):
        c = self.c
        return tk.Menu(self.root, tearoff=0, bg=c["panel"], fg=c["text"],
                       activebackground=c["panel2"], activeforeground=c["text"],
                       font=self.f_small, bd=0, relief="flat")

    def confirm(self, msg, ok_text="OK"):
        """In-window modal: panel fill with accent border, primary + cancel buttons."""
        c, P = self.c, self.px
        res = tk.IntVar(value=-1)
        ov = tk.Frame(self.root, bg=c["panel"], highlightthickness=1,
                      highlightbackground=c["accent"], highlightcolor=c["accent"])
        tk.Label(ov, text=msg, bg=c["panel"], fg=c["text"], font=self.f_ui, justify="left",
                 wraplength=P(240)).pack(anchor="w", padx=P(12), pady=(P(10), P(8)))
        row = tk.Frame(ov, bg=c["panel"])
        row.pack(fill="x", padx=P(12), pady=(0, P(10)))
        self.button(row, "Cancel", lambda: res.set(0)).pack(side="right")
        self.button(row, ok_text, lambda: res.set(1), kind="primary").pack(
            side="right", padx=(0, P(6)))
        ov.place(relx=.5, rely=.45, anchor="center")
        ov.lift()
        ov.bind("<Return>", lambda e: res.set(1))
        ov.bind("<Escape>", lambda e: res.set(0))
        ov.focus_set()
        ov.grab_set()
        self.root.wait_variable(res)
        ov.grab_release()
        ov.destroy()
        return res.get() == 1

    # ---- build
    def stop_listeners(self, keep=None):
        for v in getattr(self, "views", []):
            if v.listener and v is not keep:
                v.stop_inspection()

    def build(self):
        c, P, root = self.c, self.px, self.root
        self.stop_listeners()
        self.grips = []
        for w in root.winfo_children():
            w.destroy()
        root.configure(bg=c["bg"])
        self.style_ttk()

        tb = self.titlebar = tk.Frame(root, bg=c["bg"], height=P(22))
        tb.pack(fill="x")
        tb.pack_propagate(False)
        self.tabs_fr = tk.Frame(tb, bg=c["bg"])
        self.tabs_fr.pack(side="left", fill="y", padx=(P(6), 0))
        self.tb_button(tb, "+", self.new_tab, font=self.f_plus).pack(side="left", fill="y",
                                                                     pady=P(2))
        self.tb_button(tb, "✕", self.on_close, close=True).pack(side="right", fill="y",
                                                                pady=P(2), padx=(0, P(4)))
        self.tb_button(tb, "—", self.minimize).pack(side="right", fill="y", pady=P(2))
        self.set_btn = self.tb_button(tb, "⚙", self.toggle_settings)
        self.set_btn.pack(side="right", fill="y", pady=P(2))
        self.pin_btn = self.tb_button(tb, "📌", self.toggle_on_top)
        self.pin_btn.pack(side="right", fill="y", pady=P(2))
        spacer = tk.Frame(tb, bg=c["bg"])
        spacer.pack(side="left", fill="both", expand=True)
        for w in (tb, spacer):
            w.bind("<ButtonPress-1>", self._move_start)
            w.bind("<B1-Motion>", self._move_drag)

        body = tk.Frame(root, bg=c["bg"])
        body.pack(fill="both", expand=True, padx=P(6), pady=(0, P(6)))
        self.card = tk.Frame(body, bg=c["panel"], highlightthickness=1,
                             highlightbackground=c["border"], highlightcolor=c["border"])
        self.card.pack(fill="both", expand=True)

        self.views = [TabView(self, td) for td in self.data["tabs"]]
        self.settings_page = self.build_settings()
        self.render_tabs()
        self.show()
        self.add_grips()
        self.set_on(self.pin_btn, self.s["always_on_top"])

    def style_ttk(self):
        c, st, P = self.c, self.style, self.px
        st.layout("Thin.Vertical.TScrollbar", [
            ("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
                ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
        st.configure("Thin.Vertical.TScrollbar", troughcolor=c["panel"], background=c["border2"],
                     bordercolor=c["panel"], lightcolor=c["border2"], darkcolor=c["border2"],
                     gripcount=0, arrowsize=P(5), width=P(5))
        st.map("Thin.Vertical.TScrollbar", background=[("active", c["muted"])],
               lightcolor=[("active", c["muted"])], darkcolor=[("active", c["muted"])])

    def show(self):
        for v in self.views:
            v.frame.pack_forget()
        self.settings_page.pack_forget()
        if self.page == "settings":
            self.settings_page.pack(fill="both", expand=True)
        else:
            self.views[self.active_index()].frame.pack(fill="both", expand=True)
        self.set_on(self.set_btn, self.page == "settings")
        for g in getattr(self, "grips", []):
            g.lift()

    # ---- title-bar tabs (`.tab` style: pill, panel-2 + 2px accent underline when active)
    def render_tabs(self):
        c, P = self.c, self.px
        for w in self.tabs_fr.winfo_children():
            w.destroy()
        self.tab_parts = []
        for i, td in enumerate(self.data["tabs"]):
            fr = tk.Frame(self.tabs_fr, bg=c["bg"], cursor="hand2")
            fr.pack(side="left", fill="y", pady=P(2), padx=(0, P(2)))
            ul = tk.Frame(fr, height=P(2), bg=c["bg"])
            ul.pack(side="bottom", fill="x")
            name = td["name"] if len(td["name"]) <= 22 else td["name"][:21] + "…"
            lbl = tk.Label(fr, text=name, bg=c["bg"], fg=c["muted"], font=self.f_small,
                           padx=0, pady=0, cursor="hand2")
            lbl.pack(side="left", padx=(P(8), P(3)))
            x = tk.Label(fr, text="✕", bg=c["bg"], fg=c["bg"], font=self.f_tiny, padx=P(3),
                         pady=0, cursor="hand2")
            x.pack(side="left", padx=(0, P(3)))
            parts = {"fr": fr, "ul": ul, "lbl": lbl, "x": x, "hot": False}
            self.tab_parts.append(parts)
            for w in (fr, ul, lbl):
                w.bind("<ButtonPress-1>", lambda e, i=i: self._tab_press(i))
                w.bind("<ButtonRelease-1>", self._tab_release)
                w.bind("<Double-Button-1>", lambda e, i=i: self.rename_tab(i))
                w.bind("<Button-3>", lambda e, i=i: self.tab_menu(e, i))
            for w in (fr, ul, lbl, x):
                w.bind("<Enter>", lambda e, p=parts: self._tab_hot(p, True), add="+")
                w.bind("<Leave>", lambda e, p=parts: self._tab_hot(p, False), add="+")
            x.bind("<Enter>", lambda e, x=x: x.configure(bg=c["border"], fg=c["text"]), add="+")
            x.bind("<Button-1>", lambda e, i=i: self.delete_tab(i))
        self.restyle_tabs()

    def _tab_hot(self, parts, on):
        parts["hot"] = on
        self.restyle_tabs()

    def restyle_tabs(self):
        c, a = self.c, self.active_index()
        for i, p in enumerate(self.tab_parts):
            active = i == a
            bgc = c["panel2"] if (active or p["hot"]) else c["bg"]
            for k in ("fr", "lbl", "x"):
                p[k].configure(bg=bgc)
            p["ul"].configure(bg=c["accent"] if active else bgc)
            p["lbl"].configure(fg=c["text"] if (active or p["hot"]) else c["muted"])
            p["x"].configure(fg=c["muted"] if (active or p["hot"]) else bgc)

    def _tab_press(self, i):
        self._drag = i
        self.select_tab(i)

    def _tab_release(self, e):
        src, self._drag = self._drag, None
        if src is None:
            return
        w = self.root.winfo_containing(e.x_root, e.y_root)
        for j, p in enumerate(self.tab_parts):
            if w in (p["fr"], p["ul"], p["lbl"], p["x"]) and j != src:
                self.move_tab(src, j)
                return

    def select_tab(self, i):
        self.stop_listeners(keep=self.views[i])
        self.data["active_tab"] = i
        self.page = "list"
        self.show()
        self.restyle_tabs()

    def cycle_tab(self, d):
        self.select_tab((self.active_index() + d) % len(self.data["tabs"]))
        return "break"

    def tab_menu(self, e, i):
        self.select_tab(i)
        m = self.menu()
        m.add_command(label="Rename", command=lambda: self.rename_tab(i))
        m.add_command(label="Move left", command=lambda: self.move_tab(i, i - 1))
        m.add_command(label="Move right", command=lambda: self.move_tab(i, i + 1))
        m.add_separator()
        m.add_command(label="Clear completed", command=lambda: self.views[i].clear_completed())
        m.add_command(label="New tab", command=self.new_tab)
        m.add_command(label="Delete tab", command=lambda: self.delete_tab(i))
        m.tk_popup(e.x_root, e.y_root)

    def new_tab(self):
        names = {t["name"] for t in self.data["tabs"]}
        n = len(self.data["tabs"]) + 1
        while f"Tab {n}" in names:
            n += 1
        td = {"name": f"Tab {n}", "items": []}
        self.data["tabs"].append(td)
        self.views.append(TabView(self, td))
        self.data["active_tab"] = len(self.data["tabs"]) - 1
        self.page = "list"
        self.render_tabs()
        self.show()
        self.save()
        self.rename_tab(self.active_index())
        return "break"

    def rename_tab(self, i):
        """Inline rename inside the title-bar tab."""
        c, P = self.c, self.px
        p = self.tab_parts[i]
        td = self.data["tabs"][i]
        ent = tk.Entry(p["fr"], bg=c["panel2"], fg=c["text"], insertbackground=c["text"],
                       relief="flat", bd=0, highlightthickness=1,
                       highlightbackground=c["accent"], highlightcolor=c["accent"],
                       font=self.f_small, width=max(len(td["name"]), 8),
                       selectbackground=c["accent"], selectforeground=c["on_accent"])
        ent.insert(0, td["name"])
        p["lbl"].pack_forget()
        ent.pack(side="left", padx=(P(4), P(3)), before=p["x"])
        self.root.focus_force()
        ent.focus_set()
        ent.select_range(0, "end")
        state = {"done": False}

        def commit(save):
            if state["done"]:
                return
            state["done"] = True
            name = ent.get().strip()
            if save and name:
                td["name"] = name
                self.save()
            self.render_tabs()

        ent.bind("<Return>", lambda e: commit(True))
        ent.bind("<FocusOut>", lambda e: commit(True))
        ent.bind("<Escape>", lambda e: commit(False))

    def move_tab(self, i, j):
        tabs = self.data["tabs"]
        if not (0 <= j < len(tabs)) or i == j:
            return
        tabs.insert(j, tabs.pop(i))
        self.views.insert(j, self.views.pop(i))
        self.data["active_tab"] = j
        self.render_tabs()
        self.show()
        self.save()

    def delete_tab(self, i):
        td = self.data["tabs"][i]
        if self.s["confirm_delete"] and not self.confirm(
                f"Delete \"{td['name']}\" and its {len(td['items'])} item(s)?", "Delete"):
            return
        self.data["tabs"].pop(i)
        v = self.views.pop(i)
        v.stop_inspection()
        v.frame.destroy()
        if not self.data["tabs"]:
            td = {"name": "Tab 1", "items": []}
            self.data["tabs"].append(td)
            self.views.append(TabView(self, td))
        a = self.data.get("active_tab", 0)
        if a > i or a >= len(self.data["tabs"]):
            self.data["active_tab"] = max(a - 1, 0)
        self.render_tabs()
        self.show()
        self.save()

    # ---- settings page (inside the card)
    def build_settings(self):
        c, P = self.c, self.px
        outer = tk.Frame(self.card, bg=c["panel"])
        self.set_canvas = tk.Canvas(outer, bg=c["panel"], highlightthickness=0, bd=0,
                                    width=1, height=1)
        sb = ttk.Scrollbar(outer, orient="vertical", style="Thin.Vertical.TScrollbar",
                           command=self.set_canvas.yview)
        self.set_canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y", padx=P(2), pady=P(2))
        self.set_canvas.pack(side="left", fill="both", expand=True)
        page = tk.Frame(self.set_canvas, bg=c["panel"])
        win = self.set_canvas.create_window((0, 0), window=page, anchor="nw")
        page.bind("<Configure>", lambda e: self.set_canvas.configure(
            scrollregion=self.set_canvas.bbox("all")))
        self.set_canvas.bind("<Configure>",
                             lambda e: self.set_canvas.itemconfigure(win, width=e.width))
        pad = dict(padx=P(10))

        head = tk.Frame(page, bg=c["panel"])
        head.pack(fill="x", pady=(P(8), P(2)), **pad)
        tk.Label(head, text="Settings", bg=c["panel"], fg=c["text"],
                 font=self.f_bold).pack(side="left")
        self.button(head, "Back", self.toggle_settings).pack(side="right")

        def section(text):
            tk.Label(page, text=text.upper(), bg=c["panel"], fg=c["muted"],
                     font=self.f_label).pack(anchor="w", pady=(P(10), P(3)), **pad)

        def check(text, key, after=None):
            row = tk.Frame(page, bg=c["panel"])
            row.pack(fill="x", pady=P(2), **pad)

            def cmd(v):
                self.s[key] = v
                (after or self.refresh_lists)()
                self.save()
            cb = self.checkbox(row, self.s[key], cmd, bg=c["panel"])
            cb.pack(side="left", padx=(0, P(7)))
            lbl = tk.Label(row, text=text, bg=c["panel"], fg=c["text"], font=self.f_ui,
                           cursor="hand2")
            lbl.pack(side="left")
            lbl.bind("<Button-1>", lambda e: cb.event_generate("<Button-1>"))
            return cb

        def labeled_row(text):
            row = tk.Frame(page, bg=c["panel"])
            row.pack(fill="x", pady=P(3), **pad)
            tk.Label(row, text=text, bg=c["panel"], fg=c["text"], font=self.f_ui,
                     width=12, anchor="w").pack(side="left")
            return row

        section("Window")
        self.on_top_cb = check("Always on top", "always_on_top", self.apply_window)
        row = labeled_row("Opacity")
        op_lbl = tk.Label(row, text=f"{self.s['opacity']}%", bg=c["panel"], fg=c["muted"],
                          font=self.f_small, width=5, anchor="e")
        op_lbl.pack(side="right")

        def on_op(v):
            self.s["opacity"] = v
            op_lbl.configure(text=f"{v}%")
            self.apply_window()
        self.slider(row, 30, 100, int(self.s["opacity"]), on_op, self.save).pack(
            side="left", fill="x", expand=True, padx=(0, P(6)))

        section("Appearance")
        row = labeled_row("Theme")
        for val, label in (("dark", "Dark"), ("light", "Light")):
            self.button(row, label, lambda v=val: self.set_theme(v),
                        kind="accent" if self.s["theme"] == val else "normal").pack(
                side="left", padx=(0, P(4)))
        def stepper(text, key, lo, hi):
            row = labeled_row(text)
            val = tk.Label(row, text=str(self.s[key]), bg=c["panel"], fg=c["text"],
                           font=self.f_ui, width=3)

            def bump(d):
                n = min(max(int(self.s[key]) + d, lo), hi)
                self.s[key] = n
                val.configure(text=str(n))
                self.apply_font_size()
                self.refresh_lists()
                self.save()
            self.button(row, "−", lambda: bump(-1)).pack(side="left")
            val.pack(side="left")
            self.button(row, "+", lambda: bump(1)).pack(side="left")

        stepper("Text size", "font_size", 8, 20)
        stepper("Missing size", "missing_size", 8, 40)

        section("Checklist")
        check("Strike through completed items", "strike_completed")
        check("Move completed items to the bottom", "completed_to_bottom")
        check("Confirm before deleting", "confirm_delete", lambda: None)
        row = labeled_row("Column width")
        cw_lbl = tk.Label(row, text=f"{self.s['column_width']}px", bg=c["panel"],
                          fg=c["muted"], font=self.f_small, width=6, anchor="e")
        cw_lbl.pack(side="right")

        def on_cw(v):
            v = int(round(v / 10) * 10)
            if v != self.s["column_width"]:
                self.s["column_width"] = v
                cw_lbl.configure(text=f"{v}px")
                self.refresh_lists()
                draw_preview()
        self.slider(row, 120, 600, int(self.s["column_width"]), on_cw, self.save).pack(
            side="left", fill="x", expand=True, padx=(0, P(6)))

        # live preview: scaled-down list area showing how many columns fit right now
        preview = tk.Canvas(page, height=P(64), bg=c["panel"], highlightthickness=0, bd=0,
                            width=1)
        preview.pack(fill="x", pady=(P(4), P(2)), **pad)
        cap = tk.Label(page, bg=c["panel"], fg=c["muted"], font=self.f_tiny)
        cap.pack(anchor="w", **pad)

        def draw_preview(_e=None):
            pv = preview
            pv.delete("all")
            pw, ph = pv.winfo_width(), pv.winfo_height()
            if pw < 10:
                return
            avail = max(self.card.winfo_width() - 2 - P(7), 1)
            ncol, colw, gap = self.column_fit(avail)
            colw = min(colw, avail)
            k = (pw - 2) / avail
            pv.create_rectangle(0, 0, pw - 1, ph - 1, outline=c["border"], fill=c["bg"])
            box_h, box_gap, top = max(P(11), 6), max(P(4), 2), P(5)
            for i in range(ncol):
                x0 = 1 + P(3) + i * (colw + gap) * k
                x1 = x0 + colw * k - P(3)
                if i:
                    dx = x0 - gap * k / 2 - P(1)
                    pv.create_line(dx, top, dx, ph - top, fill=c["border"])
                y = top
                while y + box_h <= ph - top:
                    pv.create_rectangle(x0, y, x1, y + box_h, outline=c["border2"],
                                        fill=c["panel"])
                    cb = box_h - P(6)
                    pv.create_rectangle(x0 + P(3), y + P(3), x0 + P(3) + cb, y + P(3) + cb,
                                        outline=c["muted"])
                    tx = x0 + P(6) + cb
                    pv.create_line(tx, y + box_h / 2, max(tx, x1 - (x1 - tx) * .35),
                                   y + box_h / 2, fill=c["muted"], width=P(2))
                    y += box_h + box_gap
            cap.configure(text=f"{ncol} column{'s fit' if ncol != 1 else ' fits'} at the current "
                               f"window width ({avail}px)")

        preview.bind("<Configure>", draw_preview)
        self.card.bind("<Configure>", draw_preview, add="+")

        section("Voice inspection")
        self.voice_fr = tk.Frame(page, bg=c["panel"])
        self.voice_fr.pack(fill="x")
        self.render_voice()

        section("Data")
        tk.Label(page, text=DATA_FILE, bg=c["panel"], fg=c["muted"], font=self.f_tiny,
                 justify="left", wraplength=P(300)).pack(anchor="w", **pad)
        self.button(page, "Open folder", lambda: (os.makedirs(DATA_DIR, exist_ok=True),
                                                  os.startfile(DATA_DIR))).pack(
            anchor="w", pady=(P(5), 0), **pad)

        section("Shortcuts")
        tk.Label(page, bg=c["panel"], fg=c["muted"], font=self.f_small, justify="left", text=(
            "Ctrl+N add item · Ctrl+T new tab · F2 rename tab\n"
            "Ctrl+Tab next tab\n"
            "Ctrl+P always on top · Ctrl+, settings\n"
            "Double-click tab: rename · drag tab: reorder\n"
            "Double-click item: edit · right-click: more")).pack(
            anchor="w", pady=(0, P(12)), **pad)
        return outer

    def render_voice(self):
        """Engine choice, Whisper download state and mic picker (rebuilt when they change)."""
        c, P = self.c, self.px
        fr = self.voice_fr
        for w in fr.winfo_children():
            w.destroy()
        pad = dict(padx=P(10))

        def row_with(text):
            r = tk.Frame(fr, bg=c["panel"])
            r.pack(fill="x", pady=P(3), **pad)
            tk.Label(r, text=text, bg=c["panel"], fg=c["text"], font=self.f_ui, width=12,
                     anchor="w").pack(side="left")
            return r

        installed = whisper_installed()
        inst = getattr(self, "installer", None)
        engine = self.s["speech_engine"] if installed else "windows"
        r = row_with("Engine")
        for val, label in (("windows", "Windows"), ("whisper", "Whisper (GPU)")):
            kind = "accent" if engine == val else "normal"
            b = self.button(r, label, lambda v=val: self.set_engine(v), kind=kind)
            b.pack(side="left", padx=(0, P(4)))

        r = row_with("Whisper")
        if inst and not inst.done:
            tk.Label(r, text=inst.status, bg=c["panel"], fg=c["accent"], font=self.f_small,
                     wraplength=P(260), justify="left").pack(side="left")
            if not getattr(self, "_watching", False):
                self._watching = True
                self.root.after(500, self._watch_install)
        elif installed:
            tk.Label(r, text="Installed ✓", bg=c["panel"], fg=c["ok"],
                     font=self.f_small).pack(side="left", padx=(0, P(8)))
            self.button(r, "Remove", self.remove_whisper).pack(side="left")
        else:
            self.button(r, "Download (~2 GB)", self.install_whisper, kind="accent").pack(
                side="left", padx=(0, P(8)))
            msg = f"Failed: {inst.error}" if inst and inst.error else "Not installed"
            tk.Label(r, text=msg, bg=c["panel"], fg=c["err"] if inst and inst.error
                     else c["muted"], font=self.f_small, wraplength=P(220),
                     justify="left").pack(side="left")

        if installed:
            r = row_with("Microphone")
            name = self.s["mic_name"] or "Windows default"
            mb = self.button(r, (name[:38] + "…") if len(name) > 39 else name, lambda: None)
            mb.pack(side="left")
            mb.bind("<Button-1>", lambda e: self.pick_mic(mb))
        tk.Label(fr, bg=c["panel"], fg=c["muted"], font=self.f_tiny, justify="left",
                 wraplength=P(320), text=(
                     "Windows: built-in, uses the Windows default mic.\n"
                     "Whisper: more accurate, runs on the NVIDIA GPU (CPU fallback), "
                     "~0.5 s delay, lets you pick the mic.")).pack(anchor="w", pady=(P(2), 0),
                                                                   **pad)

    def set_engine(self, val):
        if val == "whisper" and not whisper_installed():
            return
        self.s["speech_engine"] = val
        self.save()
        self.render_voice()

    def install_whisper(self):
        if getattr(self, "installer", None) and not self.installer.done:
            return
        self.installer = WhisperInstaller()
        self.installer.start()
        self.render_voice()

    def _watch_install(self):
        self._watching = False
        inst = getattr(self, "installer", None)
        if not inst:
            return
        if inst.done:
            if inst.error is None:
                self.s["speech_engine"] = "whisper"
                self.save()
            try:
                self.render_voice()
            except tk.TclError:
                pass
            return
        try:
            self.render_voice()
        except tk.TclError:
            pass

    def remove_whisper(self):
        if not self.confirm("Remove Whisper and its downloaded files (~2 GB)?", "Remove"):
            return
        self.stop_listeners()
        import shutil
        shutil.rmtree(WHISPER_DIR, ignore_errors=True)
        self.s["speech_engine"] = "windows"
        self.save()
        self.render_voice()

    def pick_mic(self, btn):
        btn.configure(text="Loading…")

        def show(names):
            m = self.menu()
            for n in ["Windows default"] + names:
                m.add_command(label=n, command=lambda n=n: self.set_mic(
                    "" if n == "Windows default" else n))
            try:
                btn.configure(text=self.s["mic_name"] or "Windows default")
                m.tk_popup(btn.winfo_rootx(), btn.winfo_rooty() + btn.winfo_height())
            except tk.TclError:
                pass

        threading.Thread(target=lambda: (lambda n: self.root.after(0, lambda: show(n)))(
            list_mics()), daemon=True).start()

    def set_mic(self, name):
        self.s["mic_name"] = name
        self.save()
        self.render_voice()

    def set_theme(self, theme):
        if theme == self.s["theme"]:
            return
        self.s["theme"] = theme
        self.save()
        self.build()
        self.win_style()

    def refresh_lists(self):
        for v in self.views:
            v.render()

    def add_item(self):
        self.page = "list"
        self.show()
        self.views[self.active_index()].add_item()
        return "break"

    def toggle_settings(self):
        self.page = "list" if self.page == "settings" else "settings"
        self.show()
        return "break"

    # ---- window: frameless move / resize / minimize / pin
    def _move_start(self, e):
        self._move = (e.x_root - self.root.winfo_x(), e.y_root - self.root.winfo_y())

    def _move_drag(self, e):
        if self._move:
            dx, dy = self._move
            self.root.geometry(f"+{e.x_root - dx}+{e.y_root - dy}")

    def add_grips(self):
        c, g, t = self.c, self.px(5), self.px(22)
        specs = [
            ("r", dict(relx=1, x=-g, y=t, width=g, relheight=1, height=-t - g), "size_we"),
            ("l", dict(x=0, y=t, width=g, relheight=1, height=-t - g), "size_we"),
            ("b", dict(x=g, rely=1, y=-g, relwidth=1, width=-2 * g, height=g), "size_ns"),
            ("rb", dict(relx=1, rely=1, x=-g, y=-g, width=g, height=g), "size_nw_se"),
            ("lb", dict(x=0, rely=1, y=-g, width=g, height=g), "size_ne_sw"),
        ]
        self.grips = []
        for edge, place, cursor in specs:
            f = tk.Frame(self.root, bg=c["bg"], cursor=cursor)
            f.place(**place)
            f.bind("<ButtonPress-1>", lambda e, ed=edge: self._resize_start(e, ed))
            f.bind("<B1-Motion>", self._resize_drag)
            self.grips.append(f)

    def _resize_start(self, e, edge):
        r = self.root
        self._resize = (e.x_root, e.y_root, r.winfo_x(), r.winfo_y(),
                        r.winfo_width(), r.winfo_height(), edge)

    def _resize_drag(self, e):
        if not self._resize:
            return
        sx, sy, x, y, w, h, edge = self._resize
        dx, dy = e.x_root - sx, e.y_root - sy
        minw, minh = self.px(260), self.px(160)
        if "r" in edge:
            w = max(minw, w + dx)
        if "l" in edge:
            nw = max(minw, w - dx)
            x, w = x + (w - nw), nw
        if "b" in edge:
            h = max(minh, h + dy)
        self.root.geometry(f"{w}x{h}+{x}+{y}")

    def restore_geometry(self):
        g = self.s.get("geometry") or ""
        try:
            size, x, y = g.split("+")[0], int(g.split("+")[1]), int(g.split("+")[2])
            w, h = (int(v) for v in size.split("x"))
            if IS_WIN:
                gsm = user32.GetSystemMetrics
                vx, vy, vw, vh = gsm(76), gsm(77), gsm(78), gsm(79)
                if not (vx <= x + 40 < vx + vw and vy <= y < vy + vh - 20):
                    raise ValueError
            self.root.geometry(f"{w}x{h}+{x}+{y}")
        except (ValueError, IndexError):
            self.root.geometry(f"{self.px(340)}x{self.px(440)}+{self.px(120)}+{self.px(120)}")

    def win_setup(self):
        """Give the frameless window a taskbar button, rounded corners and a 1px border."""
        if IS_WIN:
            try:
                self.hwnd = user32.GetParent(self.root.winfo_id())
                ex = user32.GetWindowLongW(self.hwnd, -20)           # GWL_EXSTYLE
                user32.SetWindowLongW(self.hwnd, -20, (ex & ~0x80) | 0x40000)  # APPWINDOW
                self.win_style()
            except (AttributeError, OSError):
                self.hwnd = None
        self.root.deiconify()
        self.apply_window()
        self.root.focus_force()

    def win_style(self):
        if not (IS_WIN and self.hwnd):
            return
        try:
            dwm = ctypes.windll.dwmapi
            corner = ctypes.c_int(2)                                   # DWMWCP_ROUND
            dwm.DwmSetWindowAttribute(wintypes.HWND(self.hwnd), 33, ctypes.byref(corner), 4)
            border = ctypes.c_uint(hex_to_colorref(self.c["border"]))
            dwm.DwmSetWindowAttribute(wintypes.HWND(self.hwnd), 34, ctypes.byref(border), 4)
        except (AttributeError, OSError):
            pass

    def minimize(self):
        if IS_WIN and self.hwnd:
            user32.ShowWindow(self.hwnd, 6)                            # SW_MINIMIZE
        else:
            self.root.iconify()

    def apply_window(self):
        self.root.attributes("-topmost", bool(self.s["always_on_top"]))
        self.root.attributes("-alpha", max(30, int(self.s["opacity"])) / 100)
        self.set_on(self.pin_btn, self.s["always_on_top"])
        if self.s["always_on_top"]:
            self.raise_top()

    def toggle_on_top(self):
        self.s["always_on_top"] = not self.s["always_on_top"]
        self.on_top_cb.set(self.s["always_on_top"])
        self.apply_window()
        self.save()
        return "break"

    def raise_top(self):
        """Re-assert topmost without stealing focus (fullscreen apps can push above it)."""
        if not (IS_WIN and self.hwnd and self.s["always_on_top"]):
            return
        if user32.IsIconic(self.hwnd):
            return
        user32.SetWindowPos(self.hwnd, wintypes.HWND(-1), 0, 0, 0, 0,
                            0x0001 | 0x0002 | 0x0010)                  # NOSIZE|NOMOVE|NOACTIVATE

    def _has_focus(self):
        try:
            return self.root.focus_get() is not None
        except (KeyError, tk.TclError):
            return True

    def _check_focus_lost(self):
        if self.s["always_on_top"] and not self._has_focus():
            for ms in (0, 150, 600):
                self.root.after(ms, self.raise_top)

    def _pin_tick(self):
        if self.s["always_on_top"] and not self._has_focus():
            self.raise_top()
        self.root.after(2000, self._pin_tick)

    # ---- misc
    def on_wheel(self, e):
        if self.page == "settings":
            cv = self.set_canvas
        else:
            cv = self.views[self.active_index()].canvas
        top, bottom = cv.yview()
        if top <= 0 and bottom >= 1:
            return
        cv.yview_scroll(int(-e.delta / 120) or (-1 if e.delta > 0 else 1), "units")

    def save(self):
        try:
            save_data(self.data)
        except OSError:
            pass

    def on_close(self):
        self.stop_listeners()
        r = self.root
        self.s["geometry"] = f"{r.winfo_width()}x{r.winfo_height()}+{r.winfo_x()}+{r.winfo_y()}"
        self.save()
        r.destroy()


def main():
    if IS_WIN:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ChecklistTool")
        except (AttributeError, OSError):
            pass
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
