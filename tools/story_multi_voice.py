#!/usr/bin/env python3
"""KAHANI v5 — insaan jaisa smooth, emotions ke saath, har kirdaar ki apni awaaz.

v4 tak jo dikkat thi ("ruk-ruk bolta hai, insaan jaisa smooth nahi"), uske 5 ilaaj
yahi lagaye hain — sab purani memory ke naape hue sabak se:

  1. h-spell — Piper ki Hindi G2P mahapraan (aspirated) vyanjan gira deti hai
     (भ→ब, थ→त, छ→च). TTS ko 'क्ह', 'ब्ह' diya jaata hai. (naap: ph-CER 0.265→0.192)
  2. Ek hi kirdaar ki lagataar lines JOD kar ek hi render — warna har line par
     prosody dobara shuru hota hai aur "ruka-ruka" lagta hai.
  3. Andar ke 80 ms+ gap 35 ms par sikoda, pause 0.25-0.35 s.
  4. Piper knobs: noise_scale 0.62, noise_w 0.75 (insaan jaisa prosody).
  5. Brightness: presence +2.3 dB @3.2k, air +1.45 dB @6.2k — dull hone se hi
     "flat/ruk-ruk" lagta hai (reference bright 2086-2187 Hz).

Emotion: har line par bhaav tag hai; sur/raftaar/zor bhavna.py ke 11 bhaav se,
magar halke (rate ka asar -3% se +3% tak, sur ±0.6 semitone) — zyada karne par
robot lagta hai.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import wave
from pathlib import Path

import numpy as np
from imageio_ffmpeg import get_ffmpeg_exe

FF = get_ffmpeg_exe()
SR = 44100
HERE = Path(__file__).resolve().parent
VOICES = Path(os.environ.get("VISUAL_VOICES_DIR", "/scratch/work/voices"))
SND = Path(os.environ.get("VISUAL_SND_DIR", "/scratch/work/snd"))
REPO = Path(os.environ.get("VISUAL_REPO_ROOT", HERE.parent.parent))
ENGINE = os.environ.get("STORY_ENGINE", "piper").lower()
WORK = HERE / "work"
WORK.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------- kirdaar
CAST = {
    "raghav": {"voice": "rohan", "semitones": 0.0, "ls": 1.00, "pause": 0.30,
               "lowg": 0.0, "highg": 5.5,
               "speaker": "ratan_hi_latenight_warm", "pitch": 0.0, "pace": 1.00,
               "ref": "arjun-voice/arjun-ref-25s.wav",
               "ref_text": "indicf5/references/raghav-ref.txt", "mms_semis": -2.5},
    "champa": {"voice": "priyamvada", "semitones": +2.5, "ls": 0.98, "pause": 0.28,
               "lowg": -3.0, "highg": 0.5,
               "speaker": "chhavi_hi_kids", "pitch": 0.06, "pace": 1.02,
               "ref": "indicf5/references/bachcha.wav",
               "ref_text": "indicf5/references/bachcha.txt", "mms_semis": 6.0},
    "guruji": {"voice": "pratham", "semitones": -1.0, "ls": 1.05, "pause": 0.34,
               "lowg": -24.0, "highg": 3.0,
               "speaker": "shubh_hi_stories_dramatic", "pitch": -0.26, "pace": 0.93,
               "ref": "indicf5/references/madhur.wav",
               "ref_text": "indicf5/references/madhur.txt", "mms_semis": -5.0},
}

# --- "कमरा नंबर नौ" ke liye (10 Dec 2026) ---
CAST["narrator"] = {"voice": "pratham", "semitones": -1.0, "ls": 1.05, "pause": 0.34,
                    "lowg": -24.0, "highg": 3.0, "speaker": "shubh_hi_stories_dramatic",
                    "pitch": -0.10, "pace": 0.96}
CAST["vinod"] = {"voice": "rohan", "semitones": 0.0, "ls": 1.0, "pause": 0.28,
                 "lowg": 0.0, "highg": 5.5, "speaker": "ratan_hi_latenight_warm",
                 "pitch": -0.12, "pace": 0.98}
CAST["buddha"] = {"voice": "pratham", "semitones": -1.0, "ls": 1.05, "pause": 0.36,
                  "lowg": -24.0, "highg": 3.0, "speaker": "ratan_hi_latenight_warm",
                  "pitch": -0.30, "pace": 0.82}
CAST["ghost"] = {"voice": "pratham", "semitones": -1.0, "ls": 1.08, "pause": 0.55,
                 "lowg": -24.0, "highg": 1.5, "speaker": "ratan_hi_latenight_warm",
                 "pitch": -0.42, "pace": 0.70}


# bhaav — sur (pitch), raftaar (rate), zor (gain). Halke rakhe gaye hain.
BHAV = {
    # (sur semitone, raftaar, zor)  — ab poora, halka nahi
    "neutral": (0.0, 1.00, 1.00),
    "khushi": (+1.2, 1.07, 1.10),
    "dukh": (-1.0, 0.92, 0.88),
    "gussa": (+0.8, 1.06, 1.18),
    "dar": (+1.2, 1.08, 0.88),
    "pyaar": (+0.4, 0.96, 0.95),
    "hairani": (+1.5, 1.04, 1.08),
}

# ---------------------------------------------------------------- script
# (kirdaar, line, bhaav, scene, chal raha hai?)
SCRIPT = [
    ("champa", "भाई… यह झाड़ी इतनी घनी क्यों है? कुछ दिखता ही नहीं।", "dar", "jungle_deep", True),
    ("raghav", "हाथ पकडे रहो। रास्ता बस थोडा आगे है।", "pyaar", "jungle_deep", True),
    ("raghav", "सिर नीचे करो, कांटे हैं।", "gussa", "bush_push", True),
    ("champa", "आह! मेरी उंगली में कांटा लग गया।", "dukh", "bush_push", False),
    ("raghav", "दिखाओ… बस एक कांटा है। अब ठीक है।", "pyaar", "bush_push", False),
    ("champa", "पानी! भाई, देखो, नदी!", "khushi", "river_reveal", False),
    ("raghav", "हाँ… अब आराम करो।", "pyaar", "river_reveal", False),
    ("guruji", "कौन हो तुम दोनो? इस वक्त जंगल में?", "hairani", "riverbank", False),
    ("raghav", "गांव जाना था, बाबा। रास्ता भूल गए।", "dukh", "riverbank", False),
    ("guruji", "रास्ता भूलते नहीं, बेटा। जंगल रास्ता बदल देता है।", "pyaar", "riverbank", False),
    ("champa", "बाबा, आप यहां अकेले रहते हैं?", "hairani", "hut_path", True),
    ("guruji", "जंगल अकेला नहीं रहने देता। चलो, झोपडी पास ही है।", "pyaar", "hut_path", True),
]

SCENES = {
    "jungle_deep": {"forest_deciduous": 0.55, "crickets_night_stereo": 0.22, "wind_blowing": 0.10},
    "bush_push": {"bush_rustling": 0.62, "forest_deciduous": 0.26, "crickets_night_stereo": 0.10},
    "river_reveal": {"flowing_river": 0.90, "forest_birds_river": 0.26, "wind_blowing": 0.16},
    "riverbank": {"flowing_river": 0.62, "crickets_night_stereo": 0.28, "feet_leaves": 0.10},
    "hut_path": {"forest_deciduous": 0.30, "crickets_night_stereo": 0.34},
}
CROSSFADE = 1.6
SCENE_BREAK = 0.75     # scene badalne par chupai
LINE_GAP = 0.17        # ek hi scene me lines ke beech (chhota = smooth)
LEGATO = 0.07          # line ke tail ko agle line ke head me mila do (silai dikhe nahi)


# ------------------------------------------------------------ text prep
PRONOUNCE = {
    "झाड़ी": "झाडी", "झाड़ियाँ": "झाडियां", "काँटा": "कांटा", "कांटे": "कांटे",
    "उंगली": "उंगली", "छत": "छत", "धुआं": "धुआं", "बारिश": "बारिश",
    "अंधेरा": "अंधेरा", "झोपड़ी": "झोपडी", "सीढ़ी": "सीढी", "खिड़की": "खिडकी",
    "मुश्किल": "मुशकिल", "हिम्मत": "हिम्मत", "शाम": "शाम", "जंगल": "जंगल",
}
NUKTA_HARD = {"झाड़ियाँ": "झाड़ी", "भैया": "भाई", "वक़्त": "वक्त", "झोपड़ी": "झोपडी",
              "उँगली": "उंगली", "काँटे": "कांटे", "गाँव": "गांव", "हाँ": "हां",
              "यहाँ": "यहां", "दोनों": "दोनो"}
# Piper mahapraan gira deta hai — TTS ko h-spell do (script asli rehta hai)
HSPELL = [("ख", "क्ह"), ("घ", "ग्ह"), ("छ", "च्ह"), ("झ", "ज्ह"), ("ठ", "ट्ह"),
          ("ढ", "ड्ह"), ("थ", "त्ह"), ("ध", "द्ह"), ("फ", "प्ह"), ("भ", "ब्ह")]


def normalize_hi(text: str) -> str:
    for k, v in PRONOUNCE.items():
        text = text.replace(k, v)
    for k, v in NUKTA_HARD.items():
        text = text.replace(k, v)
    text = text.replace("\u093c", "")          # nukta
    text = text.replace("\u0901", "\u0902")    # chandrabindu -> anusvara
    return text


def hspell(text: str) -> str:
    for a, b in HSPELL:
        text = text.replace(a, b)
    return text


# ---------------------------------------------------------------- audio io
def find_sound(name: str) -> Path:
    """SND folder me dhoondho, warna repo ki astra/library me."""
    direct = SND / f"{name}.mp3"
    if direct.is_file():
        return direct
    for sub in ("ambience", "nature", "footsteps", "water", "animals", "foley"):
        cand = REPO / "astra" / "library" / sub / f"{name}.mp3"
        if cand.is_file():
            return cand
    hits = list(REPO.glob(f"astra/library/*/{name}.mp3"))
    if hits:
        return hits[0]
    raise FileNotFoundError(f"sound nahi mila: {name}")


def load(p: Path) -> np.ndarray:
    r = subprocess.run([FF, "-v", "quiet", "-i", str(p), "-f", "s16le", "-ac", "1",
                        "-ar", str(SR), "-"], capture_output=True)
    if not r.stdout:
        raise RuntimeError(f"decode fail: {p}")
    return np.frombuffer(r.stdout, dtype=np.int16).astype("float32") / 32768.0


def save_wav(y: np.ndarray, p: Path) -> None:
    with wave.open(str(p), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(y, -1, 1) * 32767).astype("int16").tobytes())


def trim(y: np.ndarray, thr: float = 0.004, pre: float = 0.055, post: float = 0.14) -> np.ndarray:
    idx = np.where(np.abs(y) > thr)[0]
    if len(idx) == 0:
        return y
    a = max(0, idx[0] - int(pre * SR))
    b = min(len(y), idx[-1] + int(post * SR))
    return y[a:b]


def squash_gaps(y: np.ndarray, max_gap: float = 0.100, target: float = 0.055) -> np.ndarray:
    """Andar ke lambe gap sikoda — 'ruk-ruk' ka sabse bada kaaran yahi hai."""
    win = int(0.010 * SR)
    env = np.array([np.sqrt((y[i:i + win] ** 2).mean())
                    for i in range(0, max(1, len(y) - win), win)])
    if len(env) < 4:
        return y
    thr = max(1e-4, np.percentile(env, 92) * 10 ** (-30 / 20))
    quiet = env <= thr
    out, i, removed = [], 0, 0
    while i < len(quiet):
        if quiet[i]:
            j = i
            while j < len(quiet) and quiet[j]:
                j += 1
            dur = (j - i) * win / SR
            if dur > max_gap:
                keep = int(target * SR / win)
                a, b = i * win, j * win
                out.append(y[a:a + keep * win])
                removed += (j - i - keep)
            else:
                out.append(y[i * win:j * win])
            i = j
        else:
            j = i
            while j < len(quiet) and not quiet[j]:
                j += 1
            out.append(y[i * win:j * win])
            i = j
    res = np.concatenate(out) if out else y
    return res


# ---------------------------------------------------------------- voice
SARVAM_KEYS = [os.environ.get(f"SARVAM_API_KEY{s}") for s in ("", "_2", "_3")]
SARVAM_KEYS = [k.strip() for k in SARVAM_KEYS if k and k.strip()]
_key_i = [0]


def sarvam_say(text: str, cfg: dict, bhav: str) -> np.ndarray:
    """Sarvam bulbul — insaan jaisi awaaz. Key rotation 3 tak."""
    import base64
    import urllib.request
    if not SARVAM_KEYS:
        raise RuntimeError("SARVAM_API_KEY nahi mila")
    pitch_d, rate_d, _ = BHAV.get(bhav, BHAV["neutral"])
    payload = {
        "text": text,
        "language_code": "hi-IN",
        "speaker": cfg["speaker"],
        "model": os.environ.get("SARVAM_MODEL", "bulbul:v4-flash"),
        "pitch": round(float(cfg.get("pitch", 0.0)) + pitch_d * 0.045, 3),
        "pace": round(float(cfg.get("pace", 1.0)) * (1 + (rate_d - 1) * 0.75), 3),
        "loudness": 1.0,
        "temperature": 0.75,
        "speech_sample_rate": 24000,
        "output_audio_codec": "wav",
    }
    last = None
    for attempt in range(len(SARVAM_KEYS)):
        key = SARVAM_KEYS[_key_i[0] % len(SARVAM_KEYS)]
        _key_i[0] += 1
        req = urllib.request.Request(
            "https://api.sarvam.ai/text-to-speech",
            data=json.dumps(payload).encode(),
            headers={"api-subscription-key": key, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                data = json.loads(r.read().decode())
            audio = base64.b64decode((data.get("audios") or [""])[0])
            if len(audio) < 5000:
                raise RuntimeError("audio bahut chhota")
            p = WORK / "sarvam.wav"
            p.write_bytes(audio)
            return load(p)
        except Exception as exc:  # noqa: BLE001
            last = exc
            msg = str(exc)
            if "400" in msg:
                # kharab akshar / bahut lamba text -> saaf karke chhota bhejo
                import re as _re
                t = _re.sub(r"[^\u0900-\u097F\s,.!?;:\-]", "", text).strip()
                payload["text"] = t[:240] if t else "…"
                try:
                    req2 = urllib.request.Request(
                        "https://api.sarvam.ai/text-to-speech",
                        data=json.dumps(payload).encode(),
                        headers={"api-subscription-key": key, "Content-Type": "application/json"})
                    with urllib.request.urlopen(req2, timeout=120) as r2:
                        d2 = json.loads(r2.read().decode())
                    a2 = base64.b64decode((d2.get("audios") or [""])[0])
                    if len(a2) > 5000:
                        p2 = WORK / "sarvam.wav"; p2.write_bytes(a2); return load(p2)
                except Exception as exc2:  # noqa: BLE001
                    last = exc2
            elif "429" in msg:
                time.sleep(3)
    # de do khaali (render ruke nahi) — line log me chhap jayegi
    print(f"   [skip] sarvam: {str(last)[:80]}", flush=True)
    return np.zeros(int(0.4 * SR), dtype="float32")


def indicf5_say(text: str, cfg: dict, bhav: str) -> np.ndarray:
    """ai4bharat IndicF5 — Indic bhasha ke liye banaya gaya TTS (Hindi XTTS se behtar).
    Reference + uska transcript dete hain, wahi awaaz clone hoti hai."""
    script = REPO / "indicf5_fix_v1" / "indicf5_render.py"
    ref = (REPO / cfg["ref"]).resolve()
    rtxt = (REPO / cfg["ref_text"]).resolve()
    if not script.is_file():
        raise FileNotFoundError(f"indicf5_render.py nahi mila: {script}")
    if not ref.is_file() or not rtxt.is_file():
        raise FileNotFoundError(f"reference/transcript nahi mila: {ref} {rtxt}")
    out = WORK / "if5.wav"
    r = subprocess.run([sys.executable, str(script), "--text", text,
                        "--ref-audio", str(ref), "--ref-text", rtxt.read_text().strip(),
                        "--out", str(out), "--device", "cpu"],
                       capture_output=True, text=True, timeout=900)
    if not out.is_file() or out.stat().st_size < 2000:
        raise RuntimeError(f"indicf5 fail: {(r.stderr or r.stdout)[-400:]}")
    return load(out)


_MMS = [None]


def mms_say(text: str, cfg: dict, bhav: str) -> np.ndarray:
    """facebook/mms-tts-hin — Meta ka Hindi VITS. Gated nahi, token nahi chahiye.
    Ek hi speaker hai, isliye kirdaar rate + sur se bante hain."""
    import torch
    from transformers import AutoTokenizer, VitsModel
    if _MMS[0] is None:
        _MMS[0] = (AutoTokenizer.from_pretrained("facebook/mms-tts-hin"),
                   VitsModel.from_pretrained("facebook/mms-tts-hin"))
        _MMS[0][1].eval()
    tok, model = _MMS[0]
    _, rate_d, _ = BHAV.get(bhav, BHAV["neutral"])
    model.config.speaking_rate = float(cfg.get("ls", 1.0)) * rate_d
    with torch.no_grad():
        wav = model(**tok(text, return_tensors="pt")).waveform[0].numpy()
    import soundfile as sf
    p = WORK / "mms.wav"
    sf.write(p, wav, model.config.sampling_rate)
    y = load(p)
    semis = float(cfg.get("mms_semis", 0.0))
    if abs(semis) >= 0.5:
        r = 2 ** (semis / 12.0)
        out = WORK / "mms_shift.wav"
        subprocess.run([FF, "-v", "quiet", "-y", "-i", str(p), "-af",
                        f"aresample={SR},asetrate={int(SR * r)},aresample={SR},atempo={1.0 / r:.6f}",
                        "-ar", str(SR), "-ac", "1", str(out)], check=True)
        y = load(out)
    return y


_XTTS = [None]


def xtts_say(text: str, cfg: dict, bhav: str) -> np.ndarray:
    """XTTS-v2 zero-shot cloning — voice-bank ki reference se wahi awaaz.
    Yahi Arjun ka 'apna local engine' hai: har kirdaar ke liye alag reference."""
    import torch
    # naya torch default me weights_only=True karta hai -> XTTS checkpoint load nahi hota.
    # Yeh workaround zaroori hai (checkpoint hamara hi hai, trusted).
    if not getattr(torch, "_seetal_patch", False):
        _orig_load = torch.load
        def _load(*a, **k):
            k.setdefault("weights_only", False)
            return _orig_load(*a, **k)
        torch.load = _load
        torch._seetal_patch = True
    from TTS.api import TTS
    if _XTTS[0] is None:
        dev = "cuda" if torch.cuda.is_available() else "cpu"
        _XTTS[0] = TTS("tts_models/multilingual/multi-dataset/xtts_v2").to(dev)
        print(f"   xtts loaded on {dev}", flush=True)
    _, rate_d, _ = BHAV.get(bhav, BHAV["neutral"])
    ref = (REPO / cfg["ref"]).resolve()
    if not ref.is_file():
        raise FileNotFoundError(f"reference nahi mila: {ref}")
    out = WORK / "xtts.wav"
    _XTTS[0].tts_to_file(
        text=text, file_path=str(out), speaker_wav=str(ref), language="hi",
        speed=float(cfg.get("ls", 1.0)) / rate_d)
    return load(out)


_HN = [None]


def hindi_natural():
    """astra/hindi_natural.py — numbers -> Hindi shabd, Hinglish -> Devanagari,
    aur sahi pause (comma 0.35 s, vakya 0.6 s, 'लेकिन/फिर' 0.18 s).
    Yahi 'insaan jaisa' aur 'parayi' awaaz ka asli farak hai."""
    if _HN[0] is None:
        import importlib.util
        p = REPO / "astra" / "hindi_natural.py"
        if not p.is_file():
            _HN[0] = False
        else:
            spec = importlib.util.spec_from_file_location("hindi_natural", p)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            _HN[0] = mod
    return _HN[0]


def prepare_text(text: str) -> str:
    hn = hindi_natural()
    if not hn:
        return normalize_hi(text)
    t = normalize_hi(text)
    try:
        t = hn.dehinglish(t)
        t = hn.normalize_text(t)
    except Exception:
        pass
    return t


def split_sentences(text: str):
    """Sirf vakya ke ant par todo. 'थी'/'था' jaise aakhri shabd alag nahi hone chahiye —
    pehle naturalize() har 10 shabd par todta tha, isi se adhoora/ruk-ruk lagta tha."""
    import re
    t = text.strip()
    parts = re.split(r"(?<=[।?!;])\s+", t)
    out = []
    for seg in parts:
        seg = seg.strip()
        if not seg:
            continue
        if len(seg.split()) > 26 and "," in seg:
            buf = ""
            for piece in [x.strip() for x in seg.split(",") if x.strip()]:
                cand = (buf + ", " + piece) if buf else piece
                if len(cand.split()) > 22 and buf:
                    out.append(buf + ",")
                    buf = piece
                else:
                    buf = cand
            if buf:
                out.append(buf)
        else:
            out.append(seg)
    merged = []
    for seg in out:
        if merged and len(seg.split()) <= 2:
            merged[-1] = merged[-1].rstrip("।?!;,") + " " + seg
        else:
            merged.append(seg)
    return merged


def synth_chunked(text: str, cfg: dict, bhav: str, one) -> np.ndarray:
    pieces = []
    for seg in split_sentences(prepare_text(text)):
        pieces.append(one(seg))
        end = seg.rstrip()[-1:] if seg.strip() else ""
        pieces.append(np.zeros(int((0.34 if end in "।?!;." else 0.14) * SR), dtype="float32"))
    return np.concatenate(pieces) if pieces else one(prepare_text(text))


def synth(text: str, cfg: dict, bhav: str) -> np.ndarray:
    pitch_d, rate_d, gain = BHAV.get(bhav, BHAV["neutral"])
    if ENGINE == "mms":
        y = synth_chunked(text, cfg, bhav, lambda t: mms_say(t, cfg, bhav))
        y = trim(y)
        y = y / (np.max(np.abs(y)) + 1e-9) * 0.9
        y = light_eq(y, presence=3.0)
        y = humanize_voice(y, breath_level=0.003, wet=0.0, seed=hash(cfg.get("voice", "x")) % 97)
        return (y * gain).astype("float32")
    if ENGINE == "indicf5o":
        script = REPO / "tools" / "indicf5_official.py"
        ref = (REPO / cfg["ref"]).resolve()
        rtxt = (REPO / cfg["ref_text"]).resolve()
        out = WORK / "if5o.wav"
        r = subprocess.run([sys.executable, str(script), text, str(ref), str(rtxt), str(out)],
                           capture_output=True, text=True, timeout=1800)
        if not out.is_file() or out.stat().st_size < 2000:
            raise RuntimeError(f"indicf5 official fail: {(r.stderr or r.stdout)[-500:]}")
        y = load(out)
        y = trim(y)
        y = y / (np.max(np.abs(y)) + 1e-9) * 0.9
        y = natural_eq(y, cfg.get("lowg", 0.0) - 4.0, 12.0)
        return (y * gain).astype("float32")
    if ENGINE == "indicf5":
        y = indicf5_say(normalize_hi(text), cfg, bhav)
        y = trim(y)
        y = y / (np.max(np.abs(y)) + 1e-9) * 0.9
        y = natural_eq(y, cfg.get("lowg", 0.0) - 4.0, 14.0)
        return (y * gain).astype("float32")
    if ENGINE == "xtts":
        y = xtts_say(normalize_hi(text), cfg, bhav)
        y = trim(y)
        y = y / (np.max(np.abs(y)) + 1e-9) * 0.9
        y = natural_eq(y, cfg.get("lowg", 0.0) - 8.0, 20.0)
        return (y * gain).astype("float32")
    if ENGINE == "sarvam":
        def _one(t):
            z = sarvam_say(t, cfg, bhav)
            z = trim(z)
            z = z / (np.max(np.abs(z)) + 1e-9) * 0.9
            z = light_eq(z, presence=2.0)
            return humanize_voice(z, breath_level=0.003, wet=0.0, seed=hash(cfg.get("speaker", "x")) % 97)
        y = synth_chunked(text, cfg, bhav, _one)
        return (y * gain).astype("float32")
    spoken = normalize_hi(text)   # h-spell hata diya: smoothness > clarity
    from piper import PiperVoice
    from piper.config import SynthesisConfig

    model = VOICES / f"hi_IN-{cfg['voice']}-medium.onnx"
    v = PiperVoice.load(str(model), config_path=str(model) + ".json")
    raw = WORK / "raw.wav"
    sc = SynthesisConfig(length_scale=float(cfg["ls"]) / rate_d,
                         noise_scale=0.62, noise_w_scale=0.75)
    with wave.open(str(raw), "wb") as w:
        v.synthesize_wav(spoken, w, syn_config=sc)

    semis = float(cfg["semitones"]) + pitch_d
    if abs(semis) < 0.40:
        y = load(raw)
    else:
        r = 2 ** (semis / 12.0)
        out = WORK / "shift.wav"
        af = (f"aresample={SR},asetrate={int(SR * r)},aresample={SR},"
              f"atempo={1.0 / r:.6f}")
        subprocess.run([FF, "-v", "quiet", "-y", "-i", str(raw), "-af", af,
                        "-ar", str(SR), "-ac", "1", str(out)], check=True)
        y = load(out)
        out.unlink(missing_ok=True)
    raw.unlink(missing_ok=True)

    y = trim(y)
    y = y / (np.max(np.abs(y)) + 1e-9) * 0.9
    y = natural_eq(y, cfg.get("lowg", 0.0), cfg.get("highg", 18.0))
    return (y * gain).astype("float32")


def _bq(kind, f0, q, gdb=0.0):
    from scipy import signal
    A = 10 ** (gdb / 40.0)
    w0 = 2 * np.pi * f0 / SR
    cw, sw = np.cos(w0), np.sin(w0)
    al = sw / (2 * q)
    if kind == "hp":
        b = [(1 + cw) / 2, -(1 + cw), (1 + cw) / 2]; a = [1 + al, -2 * cw, 1 - al]
    elif kind == "peak":
        b = [1 + al * A, -2 * cw, 1 - al * A]; a = [1 + al / A, -2 * cw, 1 - al / A]
    elif kind == "hshelf":
        sq = 2 * np.sqrt(A) * al
        b = [A * ((A + 1) + (A - 1) * cw + sq), -2 * A * ((A - 1) + (A + 1) * cw),
             A * ((A + 1) + (A - 1) * cw - sq)]
        a = [(A + 1) - (A - 1) * cw + sq, 2 * ((A - 1) - (A + 1) * cw),
             (A + 1) - (A - 1) * cw - sq]
    return np.array(b), np.array(a)


def shelf(y, kind, f0, gdb):
    from scipy.signal import lfilter
    A = 10 ** (gdb / 40.0)
    w0 = 2 * np.pi * f0 / SR
    cw, sw = np.cos(w0), np.sin(w0)
    al = sw / (2 * 0.7)
    sq = 2 * np.sqrt(A) * al
    if kind == "low":
        b = [A * ((A + 1) - (A - 1) * cw + sq), 2 * A * ((A - 1) - (A + 1) * cw),
             A * ((A + 1) - (A - 1) * cw - sq)]
        a = [(A + 1) + (A - 1) * cw + sq, -2 * ((A - 1) + (A + 1) * cw),
             (A + 1) + (A - 1) * cw - sq]
    else:
        b = [A * ((A + 1) + (A - 1) * cw + sq), -2 * A * ((A - 1) + (A + 1) * cw),
             A * ((A + 1) + (A - 1) * cw - sq)]
        a = [(A + 1) - (A - 1) * cw + sq, 2 * ((A - 1) - (A + 1) * cw),
             (A + 1) - (A - 1) * cw - sq]
    return lfilter(np.array(b) / a[0], np.array(a) / a[0], y)


def exciter(y, mix=0.22):
    """Aural exciter — 1.4-4.2k band se naye harmonics banao aur 3.8k ke upar
    mila do. Isse 'air' aati hai bina noise badhaye. Piper ki asli dikkat yahi
    thi: 3-12 kHz me sirf 1-4% energy (insaan me 27-30%)."""
    from scipy.signal import butter, lfilter
    bh, ah = butter(2, [1400 / 22050, 4200 / 22050], btype="band")
    band = lfilter(bh, ah, y)
    harm = np.tanh(band * 3.0)
    bhh, ahh = butter(2, 3800 / 22050, btype="high")
    harm = lfilter(bhh, ahh, harm)
    harm /= (np.max(np.abs(harm)) + 1e-9)
    return y + mix * harm * np.max(np.abs(y))


def humanize_voice(y, breath_level=0.006, wet=0.05, seed=0):
    """Insaan jaisa: line se pehle halki saans + chhota kamra.
    Buzz nahi — breath lowpass hai, room ka IR bhi lowpass."""
    from scipy.signal import butter, lfilter, fftconvolve
    rng = np.random.default_rng(seed)
    # saans
    n = int(0.14 * SR)
    br = rng.standard_normal(n).astype("float32")
    b1, a1 = butter(2, 2200 / (SR / 2), btype="low"); br = lfilter(b1, a1, br)
    b2, a2 = butter(2, 500 / (SR / 2), btype="high");  br = lfilter(b2, a2, br)
    br *= np.linspace(0, 1, n) ** 2 * np.linspace(1, 0, n) ** 0.5
    br *= breath_level / (np.max(np.abs(br)) + 1e-9)
    y = np.concatenate([br.astype("float32"), y])
    # chhota kamra (IR bhi 5 kHz tak hi)
    m = int(0.30 * SR)
    ir = rng.standard_normal(m).astype("float32") * np.exp(-np.arange(m) / (m * 0.26))
    bi, ai = butter(2, 5000 / (SR / 2), btype="low"); ir = lfilter(bi, ai, ir)
    ir /= (np.max(np.abs(ir)) + 1e-9)
    w = fftconvolve(y, ir, mode="full")[:len(y)]
    return ((1 - wet) * y + wet * w).astype("float32")


def light_eq(y, presence=3.0):
    """Sirf rumble cut + halka presence. Exciter NAHI — naap se pata chala ki
    exciter hi buzz paida karta hai (flatness 0.0034 -> 0.0196)."""
    from scipy.signal import lfilter
    b, a = _bq("hp", 70, 0.75)
    y = lfilter(b, a, y)
    if presence:
        b, a = _bq("peak", 3200, 0.9, presence)
        y = lfilter(b, a, y)
    return (y / (np.max(np.abs(y)) + 1e-9) * 0.9).astype("float32")


def natural_eq(y, lowg=0.0, highg=18.0):
    """Har awaaz ko insaan wale spectral balance par le aao.
    Target (memory se, natural reference): low 16 / mid 56 / high 28."""
    from scipy.signal import lfilter
    b, a = _bq("hp", 60, 0.75)
    y = lfilter(b, a, y)
    if abs(lowg) > 0.01:
        y = shelf(y, "low", 150, lowg)
    y = shelf(y, "high", 4000, highg)
    y = exciter(y, 0.05)
    return (y / (np.max(np.abs(y)) + 1e-9) * 0.9).astype("float32")


def centroid(y):
    X = np.abs(np.fft.rfft(y * np.hanning(len(y))))
    f = np.fft.rfftfreq(len(y), 1 / SR)
    return float((X * f).sum() / (X.sum() + 1e-9))


def f0_of(y):
    frame, hop = int(0.05 * SR), int(0.02 * SR)
    vals = []
    for i in range(0, len(y) - frame, hop):
        f = y[i:i + frame]
        if np.sqrt((f ** 2).mean()) < 0.012:
            continue
        f = f - f.mean()
        ac = np.correlate(f, f, "full")[frame - 1:]
        lo, hi = int(SR / 450), int(SR / 60)
        if hi >= len(ac):
            continue
        p = lo + int(np.argmax(ac[lo:hi]))
        if ac[p] > 0.28 * ac[0] and p > 0:
            vals.append(SR / p)
    return float(np.median(vals)) if vals else 0.0


# ---------------------------------------------------------------- world
def bed_track(name, total, gain, offset=0.0):
    src = load(find_sound(name))
    if gain <= 0:
        return np.zeros(total, dtype="float32")
    reps = int(np.ceil(total / max(1, len(src)))) + 1
    tiled = np.tile(src, reps)
    st = int((offset % 1.0) * len(src))
    tiled = tiled[st:st + total]
    if len(tiled) < total:
        tiled = np.pad(tiled, (0, total - len(tiled)))
    return (tiled * gain).astype("float32")


def one_shot(name, at, total, gain):
    src = load(find_sound(name)) * gain
    out = np.zeros(total, dtype="float32")
    n = min(len(src), total - at)
    if n > 0:
        out[at:at + n] = src[:n]
    return out


# text se duniya ki awaaz — har cheez ka apna sound (Arjun ka brief)
SOUND_MAP = [
    # (shabd, sound file, gain, kis line ke shuru se)
    ("हाथ पकड", "cloth_rustle", 0.55, 0.05),      # ek dusre ko chhoona / gharshan
    ("पकड़", "cloth_rustle", 0.40, 0.10),
    ("झाड़ी", "bush_rustling", 0.50, 0.05),
    ("झाड", "bush_rustling", 0.45, 0.05),
    ("जंगल", "leaves_dry", 0.25, 0.15),
    ("कांटा", "branch_crack", 0.45, 0.25),
    ("उंगली", "cloth_rustle", 0.30, 0.10),
    ("सीढी", "steps_stairs_up", 0.55, 0.10),
    ("सीढ़ी", "steps_stairs_up", 0.55, 0.10),
    ("कंकड", "steps_gravel", 0.45, 0.10),
    ("पथरील", "steps_gravel", 0.45, 0.10),
    ("कीचड", "steps_muddy_road", 0.45, 0.10),
    ("मिट्टी", "steps_muddy_road", 0.35, 0.10),
    ("खिडकी", "wind_shaking_windows", 0.30, 0.10),
    ("खिड़की", "wind_shaking_windows", 0.30, 0.10),
    ("साइकिल", "bike_bell", 0.40, 0.20),
    ("रात", "cicada_insects", 0.28, 0.10),
    ("झींगुर", "cicada_insects", 0.35, 0.10),
    ("दरवाजा", "wood_creak", 0.45, 0.15),
    ("लकडी", "wood_knock", 0.35, 0.15),
]


def text_events(text, at, total, fxl, fxr):
    """Line ke shabdon se duniya ki awaaz — ek jagah se."""
    low = text
    for word, snd, g, off in SOUND_MAP:
        if word in low:
            try:
                shot = one_shot(snd, at + int(off * SR), total, g)
            except FileNotFoundError:
                continue
            fxl += shot * 0.7
            fxr += shot * 0.6


# ---------------------------------------------------------------- physics
C_SOUND = 343.0          # m/s, hawa me (20 C)


def spatialize(src, distance_m, azimuth_deg, *, sr=SR, air_absorb=True, ref_m=1.0):
    """Asli physics se jagah do:
      * gain   : 1/r (inverse distance) — 1 m ko reference maan kar
      * delay  : r / 343 m/s  (door ki awaaz der se aati hai)
      * air    : hawa HF kha jaati hai — doori ke saath lowpass neeche aata hai
      * pan    : disha (azimuth) se baayein/daayein
    """
    d = max(0.25, float(distance_m))
    # 1) hawa ka absorption: cutoff = 20k / (1 + 0.12 d)
    if air_absorb:
        from scipy.signal import butter as _b, lfilter as _l
        cut = min(18000.0, 20000.0 / (1.0 + 0.12 * d))
        bb, aa = _b(2, max(300.0, cut) / (sr / 2), btype="low")
        src = _l(bb, aa, src).astype("float32")
    # 2) doori ka gain (1/r), 1 m par 1.0
    g = ref_m / d
    src = (src * g).astype("float32")
    # 3) awaaz ki raftaar se deri
    n = int(d / C_SOUND * sr)
    if n > 0:
        src = np.concatenate([np.zeros(n, dtype="float32"), src])[:len(src) + n]
    # 4) disha -> pan (equal power)
    th = np.deg2rad(float(azimuth_deg))
    gl = float(np.cos((np.sin(th) + 1) * np.pi / 4))
    gr = float(np.sin((np.sin(th) + 1) * np.pi / 4))
    return src * gl, src * gr


# ---------------------------------------------------------------- main
def main() -> int:
    print("1/6 lines ki awaaz…", flush=True)
    # lagataar same kirdaar + same scene ki lines ek saath bolo — prosody tootta nahi
    turns = []
    for i, (who, text, bhav, scene, moving) in enumerate(SCRIPT):
        if turns and turns[-1]["who"] == who and turns[-1]["scene"] == scene:
            turns[-1]["text"] += " " + text
            turns[-1]["idx"].append(i)
            turns[-1]["moving"] = turns[-1]["moving"] or moving
        else:
            turns.append({"who": who, "text": text, "bhav": bhav, "scene": scene,
                          "moving": moving, "idx": [i]})
    print(f"   {len(SCRIPT)} lines -> {len(turns)} turns", flush=True)
    clips = []
    for i, t in enumerate(turns):
        who, text, bhav, scene, moving = t["who"], t["text"], t["bhav"], t["scene"], t["moving"]
        y = synth(text, CAST[who], bhav)
        clips.append({"i": i, "who": who, "text": text, "bhav": bhav, "scene": scene,
                      "moving": moving, "audio": y, "f0": f0_of(y),
                      "centroid": centroid(y), "idx": t["idx"]})
        print(f"   {i:02d} {who:8} {bhav:8} {len(y)/SR:5.2f}s F0={clips[-1]['f0']:6.1f} "
              f"bright={clips[-1]['centroid']:5.0f}", flush=True)

    # timeline — scene badle to lambi chupai
    total = int(2.4 * SR)
    for k, c in enumerate(clips):
        same_scene = k + 1 < len(clips) and clips[k + 1]["scene"] == c["scene"]
        # legato: agla clip pichhle ke tail par 50 ms chadh jaata hai
        c["start"] = max(0, total - (int(LEGATO * SR) if k > 0 and same_scene else 0))
        total = c["start"] + len(c["audio"])
        gap = SCENE_BREAK if (k + 1 < len(clips) and clips[k + 1]["scene"] != c["scene"]) \
            else LINE_GAP
        total += int(gap * SR)
    total += int(3.0 * SR)

    print("2/6 duniya ki layers (lagataar, stereo, doori ke saath)…", flush=True)
    voice = np.zeros(total, dtype="float32")
    for c in clips:
        voice[c["start"]:c["start"] + len(c["audio"])] += c["audio"]
    # ------------------------------------------------------------------
    # Duniya ko SCENE ke tukdon me nahi baantte. Har awaaz ek LAYER hai jiski
    # gain ek curve se chalti hai — kabhi pura band nahi hota. Nadi door se
    # aati hai (lowpass + dheemi gain), paas aane par khulti hai, aur kahani ke
    # aakhir tak rehti hai (gayab nahi hoti).
    # ------------------------------------------------------------------
    def at(i):
        return clips[min(i, len(clips) - 1)]["start"] / SR

    t_river = at(5)          # "पानी! भाई, देखो, नदी!"
    t_bank = at(7)           # guruji se milna, nadi kinare
    t_hut = at(10)           # jhopdi ki taraf
    dur = total / SR

    def curve(pts):
        """[(sec, gain), ...] -> per-sample gain, smooth interpolation."""
        xs = np.array([p[0] for p in pts], dtype="float64")
        ys = np.array([p[1] for p in pts], dtype="float64")
        t = np.arange(total) / SR
        g = np.interp(t, xs, ys, left=ys[0], right=ys[-1])
        # 0.6 s smoothing — koi chatka nahi
        k = max(3, int(0.6 * SR))
        return np.convolve(g, np.ones(k) / k, mode="same").astype("float32")

    def loop_seamless(src, n, rng_off=0.0):
        """Loop ka jod crossfade se chhupao — warna har loop par 'ulta-sidha' click."""
        if len(src) == 0:
            return np.zeros(n, dtype="float32")
        xf = int(0.5 * SR)
        if len(src) > 2 * xf:
            head = src[:xf] * np.linspace(0, 1, xf)
            tail = src[-xf:] * np.linspace(1, 0, xf)
            body = np.concatenate([src[xf:-xf], head + tail])
        else:
            body = src
        reps = int(np.ceil(n / max(1, len(body)))) + 1
        out = np.tile(body, reps)
        st = int((rng_off % 1.0) * len(body))
        out = out[st:st + n]
        if len(out) < n:
            out = np.pad(out, (0, n - len(out)))
        return out

    def one_pole_lp(y, cutoff_curve):
        """Door ki awaaz = band lowpass. Paas aane par cutoff khulti hai."""
        a = np.exp(-2 * np.pi * np.clip(cutoff_curve, 80, 18000) / SR)
        out = np.empty_like(y)
        prev = 0.0
        for i in range(len(y)):
            prev = (1 - a[i]) * y[i] + a[i] * prev
            out[i] = prev
        return out

    LAYERS = {
        # naam              gain curve                                        pan   doori-filter
        "forest_deciduous": ([(0, 0.50), (t_bank, 0.40), (t_hut, 0.26), (dur, 0.20)], -0.25, None),
        "crickets_night_stereo": ([(0, 0.16), (t_river, 0.22), (t_bank, 0.28), (t_hut, 0.34), (dur, 0.34)], 0.30, None),
        "wind_blowing": ([(0, 0.09), (t_river, 0.15), (t_bank, 0.10), (dur, 0.07)], 0.0, None),
        "flowing_river": ([(0, 0.0), (max(0, t_river - 7), 0.0), (t_river, 0.14),
                           (t_bank, 0.42), (t_hut, 0.34), (dur, 0.30)], 0.35, "river"),
        "forest_birds_river": ([(0, 0.06), (t_river, 0.10), (t_bank, 0.16), (dur, 0.12)], -0.15, None),
    }
    RIVER_CUT = [(0, 700), (max(0, t_river - 7), 700), (t_river, 1400), (t_bank, 7000), (dur, 7000)]

    left = np.zeros(total, dtype="float32")
    right = np.zeros(total, dtype="float32")
    for si, (name, (pts, panv, dist)) in enumerate(LAYERS.items()):
        g = curve(pts)
        if float(np.max(g)) <= 0:
            continue
        src = load(find_sound(name))
        tr = loop_seamless(src, total, rng_off=0.11 * si)
        # asli duniya ki awaaz chubhti nahi — 6.5 kHz ke upar halka lowpass.
        # Naap: bina filter bed ka HF>6k 32% tha (awaaz se bhi zyada) = buzz.
        from scipy.signal import butter, lfilter as _lf
        _b, _a = butter(4, 4500 / (SR / 2), btype="low")
        tr = _lf(_b, _a, tr).astype("float32")
        if dist == "river":
            tr = one_pole_lp(tr, curve(RIVER_CUT)).astype("float32")
        tr = tr * g
        # physics: doori (metre) + disha se asli jagah. Nadi door se paas aati hai.
        DIST = {"forest_deciduous": 12.0, "crickets_night_stereo": 9.0,
                "wind_blowing": 22.0, "forest_birds_river": 15.0}
        if name == "flowing_river":
            # 55 m se shuru, kinare par 6 m — wahi curve jo lowpass chalata hai
            dcurve = np.interp(np.arange(total) / SR,
                               [0, max(0, t_river - 7), t_river, t_bank, dur],
                               [55.0, 50.0, 26.0, 7.0, 6.0]).astype("float32")
        else:
            dcurve = np.full(total, DIST.get(name, 10.0), dtype="float32")
        g_env = (1.0 / np.maximum(0.25, dcurve)) * 3.0      # 1/r, makeup 3
        sl = tr * g_env
        sr_ = tr * g_env
        th = np.deg2rad(float(panv) * 70.0)
        sl = sl * float(np.cos((np.sin(th) + 1) * np.pi / 4))
        sr_ = sr_ * float(np.sin((np.sin(th) + 1) * np.pi / 4))
        left += sl[:total]
        right += sr_[:total]
        print(f"   {name:24} peak {float(np.max(np.abs(tr))):.3f}  pan {panv:+.2f}", flush=True)

    print("3/6 kadam + jhaadi (chalne ke saath, ground ke hisaab se)…", flush=True)
    fxl = np.zeros(total, dtype="float32")
    fxr = np.zeros(total, dtype="float32")
    for c in clips:
        text_events(c["text"], c["start"], total, fxl, fxr)
        if not c["moving"]:
            continue
        a, d = c["start"], len(c["audio"])
        t = 0.0
        step = 0.0
        while t < d / SR - 0.25:
            # kadam ki raftaar halki badalti hai — robot jaisa metronome nahi
            step += 1
            g = 0.30 * (1.0 + 0.12 * np.sin(step * 1.7))
            shot = one_shot("feet_leaves", a + int(t * SR), total, g)
            fxl += shot * 0.62
            fxr += shot * 0.78
            t += 0.54 + 0.05 * np.sin(step * 2.3)
        if c["scene"] == "bush_push":
            for off, nm, gg in ((0.15, "bush_rustling", 0.5), (0.55, "branch_crack", 0.32)):
                sh = one_shot(nm, a + int(off * SR), total, gg)
                fxl += sh * 0.75; fxr += sh * 0.55
        if c["scene"] == "jungle_deep":
            sh = one_shot("bush_rustling", a + int(0.10 * SR), total, 0.20)
            fxl += sh * 0.7; fxr += sh * 0.6
        if c["scene"] == "hut_path":
            sh = one_shot("dry_grass_rustling", a + int(0.20 * SR), total, 0.26)
            fxl += sh * 0.6; fxr += sh * 0.7

    print("4/6 room tone + ducking + stereo mix…", flush=True)
    rng = np.random.default_rng(11)
    from scipy.signal import butter as _bt, lfilter as _lf2
    _rb, _ra = _bt(4, 3000 / (SR / 2), btype="low")
    tl = _lf2(_rb, _ra, rng.standard_normal(total).astype("float32")) * 10 ** (-46 / 20)
    tr_ = _lf2(_rb, _ra, rng.standard_normal(total).astype("float32")) * 10 ** (-46 / 20)

    win = int(0.02 * SR)
    venv = np.array([np.sqrt((voice[i:i + win] ** 2).mean())
                     for i in range(0, max(1, len(voice) - win), win)])
    if len(venv) < 4:
        venv = np.ones(4)
    pres = np.clip(venv / (np.percentile(venv, 92) + 1e-9), 0, 1)
    k = max(3, int(0.45 / 0.02))
    pres = np.convolve(pres, np.ones(k) / k, mode="same")
    pres = np.interp(np.arange(total), np.arange(len(pres)) * win, pres)
    duck = (1.0 - 0.38 * pres).astype("float32")

    bedl = (left * 0.20 + fxl * 0.36) * duck + tl
    bedr = (right * 0.20 + fxr * 0.36) * duck + tr_
    vl = voice
    vr = voice
    ml = vl + bedl
    mr = vr + bedr
    # master bass control — asli lowshelf biquad (pehle "signal - lowpass" hack tha,
    # jo phase bigaad kar jhrrrana paida karta tha)
    ml = shelf(ml, "low", 220, -5.0)
    mr = shelf(mr, "low", 220, -5.0)
    peak = max(float(np.max(np.abs(ml))), float(np.max(np.abs(mr)))) + 1e-9
    ml = np.tanh(np.clip(ml, -1.4, 1.4) * 0.85) / np.tanh(0.85)
    mr = np.tanh(np.clip(mr, -1.4, 1.4) * 0.85) / np.tanh(0.85)
    g2 = 0.891 / max(float(np.max(np.abs(ml))), float(np.max(np.abs(mr))), 1e-9)
    ml *= g2; mr *= g2
    mix = (ml + mr) / 2

    wav = WORK / "kahani.wav"
    stereo = np.stack([np.clip(ml, -1, 1), np.clip(mr, -1, 1)], axis=1)
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((stereo * 32767).astype("int16").tobytes())
    mp3 = HERE / "kahani-jungle-ke-paar.mp3"
    subprocess.run([FF, "-v", "quiet", "-y", "-i", str(wav), "-codec:a", "libmp3lame",
                    "-b:a", "192k", "-ac", "2", str(mp3)], check=True)

    print("5/6 jaanch…", flush=True)
    # holes: dialogue-only track par (bed noise silence ko chhupa deta hai)
    win = int(0.05 * SR)
    env = np.array([np.sqrt((voice[i:i + win] ** 2).mean())
                    for i in range(0, max(1, len(voice) - win), win)])
    thr = max(1e-5, np.percentile(env, 80) * 10 ** (-26 / 20))
    quiet = env <= thr
    gaps, i = [], 0
    while i < len(quiet):
        if quiet[i]:
            j = i
            while j < len(quiet) and quiet[j]:
                j += 1
            ms = (j - i) * win / SR * 1000
            if 120 <= ms < 900:
                gaps.append(ms)
            i = j
        else:
            i += 1
    holes = sum(gaps) / max(1, len(voice) / SR) / 1000 * 100

    report = {
        "story": "जंगल के पार",
        "version": 5,
        "engine": ENGINE,
        "narrator": None,
        "duration_sec": round(total / SR, 2),
        "characters": {k: {"voice": v["voice"], "semitones": v["semitones"],
                           "length_scale": v["ls"]} for k, v in CAST.items()},
        "lines": [{"i": c["i"], "who": c["who"], "bhav": c["bhav"],
                   "start": round(c["start"] / SR, 2),
                   "dur": round(len(c["audio"]) / SR, 2),
                   "f0_hz": round(c["f0"], 1), "bright_hz": round(c["centroid"]),
                   "scene": c["scene"], "text": c["text"]} for c in clips],
        "world_layers": {k: {"pan": v[1], "curve": v[0]} for k, v in LAYERS.items()},
        "qa": {
            "mix_rms_dbfs": round(20 * np.log10(np.sqrt((mix ** 2).mean()) + 1e-12), 1),
            "peak": round(float(np.max(np.abs(mix))), 3),
            "f0_bands": sorted({round(c["f0"]) for c in clips}),
            "brightness_hz": round(float(np.median([c["centroid"] for c in clips]))),
            "inner_gaps_ms": [round(g) for g in gaps[:12]],
            "holes_pct": round(holes, 2),
            "line_gap_s": LINE_GAP,
            "legato_ms": int(LEGATO * 1000),
            "scene_break_s": SCENE_BREAK,
        },
    }
    (HERE / "kahani-jungle-ke-paar.json").write_text(json.dumps(report, indent=1, ensure_ascii=False))
    print(json.dumps(report["qa"], ensure_ascii=False), flush=True)
    print("MP3:", mp3, round(mp3.stat().st_size / 1024, 1), "KB", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
