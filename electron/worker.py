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
