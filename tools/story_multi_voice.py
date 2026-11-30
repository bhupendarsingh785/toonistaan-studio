#!/usr/bin/env python3
"""KAHANI — har kirdaar ki apni awaaz, aur asli duniya ki awaaz (local, Sarvam nahi).

Design rules (Arjun ne saaf kaha tha):
  1. Koi narrator nahi. Kahani kirdaaron ke dialogue se chalti hai.
  2. Har kirdaar ki apni awaaz — alag F0 band, alag raftaar. Ek hi awaaz sab nahi bolti.
  3. Background asli recording se aata hai (bush_rustling, feet_leaves, flowing_river,
     branch_crack, forest_deciduous, crickets, wind) — synth noise nahi.
  4. Scene ke hisaab se bed badalta hai, aur movement par kadam/ jhaadi ki awaaz
     usi waqt lagti hai.
"""
from __future__ import annotations

import json
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

from imageio_ffmpeg import get_ffmpeg_exe

FF = get_ffmpeg_exe()
SR = 44100
HERE = Path(__file__).resolve().parent
VOICES = Path("/scratch/work/voices")
SND = Path("/scratch/work/snd")
WORK = HERE / "work"
WORK.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------- kirdaar
# F0 bands alag-alag hain taaki kaan turant farak pakde.
#   guruji  ~ 95-105 Hz   (budha aadmi, dheema)
#   raghav  ~ 125-140 Hz  (jawan aadmi)
#   champa  ~ 270-300 Hz  (bachchi, tez)
CAST = {
    # Teen ASLI alag Piper speakers — isliye sur badalna kam padta hai,
    # aur kam shift = kam artifact = kam robotic.
    "raghav": {"voice": "rohan", "semitones": 0.0, "ls": 0.98, "pause": 0.42,
               "fx": {"warm": 1.0, "harsh": -2.8, "presence": 1.6, "wet": 0.05}},
    "champa": {"voice": "priyamvada", "semitones": +2.5, "ls": 0.94, "pause": 0.38,
               "fx": {"warm": 0.6, "harsh": -3.2, "presence": 1.8, "wet": 0.05}},
    "guruji": {"voice": "pratham", "semitones": -1.0, "ls": 1.18, "pause": 0.62,
               "fx": {"warm": 2.0, "harsh": -3.4, "presence": 0.8, "wet": 0.05}},
}

# ---------------------------------------------------------------- script
# (kirdaar, line, scene, movement?)  movement=True -> kadam ki awaaz chalegi
SCRIPT = [
    ("champa", "भाई… यह झाड़ी इतनी घनी क्यों है? कुछ दिखता ही नहीं।", "jungle_deep", True),
    ("raghav", "हाथ पकडे रहो। रास्ता बस थोडा आगे है।", "jungle_deep", True),
    ("raghav", "सिर नीचे करो, कांटे हैं।", "bush_push", True),
    ("champa", "आह! मेरी उंगली में कांटा लग गया।", "bush_push", False),
    ("raghav", "दिखाओ… बस एक कांटा है। अब ठीक है।", "bush_push", False),
    ("champa", "पानी! भाई, देखो, नदी!", "river_reveal", False),
    ("raghav", "हाँ… अब आराम करो।", "river_reveal", False),
    ("guruji", "कौन हो तुम दोनों? इस वक्त जंगल में?", "riverbank", False),
    ("raghav", "गांव जाना था, बाबा। रास्ता भूल गए।", "riverbank", False),
    ("guruji", "रास्ता भूलते नहीं, बेटा। जंगल रास्ता बदल देता है।", "riverbank", False),
    ("champa", "बाबा, आप यहां अकेले रहते हैं?", "hut_path", True),
    ("guruji", "जंगल अकेला नहीं रहने देता। चलो, झोपडी पास ही है।", "hut_path", True),
]

# ---------------------------------------------------------------- duniya
# Har scene ka apna bed — asli recording, gain ke saath.
SCENES = {
    "jungle_deep": {"forest_deciduous": 0.55, "crickets_night_stereo": 0.22, "wind_blowing": 0.10},
    "bush_push": {"bush_rustling": 0.62, "forest_deciduous": 0.26, "crickets_night_stereo": 0.10},
    "river_reveal": {"flowing_river": 0.90, "forest_birds_river": 0.26, "wind_blowing": 0.16},
    "riverbank": {"flowing_river": 0.62, "crickets_night_stereo": 0.28, "feet_leaves": 0.10},
    "hut_path": {"forest_deciduous": 0.30, "crickets_night_stereo": 0.34, "footsteps_walk": 0.0},
}
CROSSFADE = 1.6  # seconds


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


NUKTA = {"\u093c": ""}
HARD = {"झाड़ियाँ": "झाड़ी", "भैया": "भाई", "वक़्त": "वक्त", "झोपड़ी": "झोपडी",
        "उँगली": "उंगली", "काँटे": "कांटे", "गाँव": "गांव", "हाँ": "हां",
        "यहाँ": "यहां", "दोनों": "दोनो"}


def normalize_hi(text: str) -> str:
    """Piper chandrabindu aur nukta par girta hai (naap se pata: CER 0.409 -> 0.227).
    Isliye bolne se pehle hi saadha roop bana dete hain."""
    for k, v in HARD.items():
        text = text.replace(k, v)
    for ch in "\u093c\u0901":            # nukta, chandrabindu
        text = text.replace(ch, "" if ch == "\u093c" else "\u0902")
    for ch in "ख़ज़फ़क़ग़":
        text = text.replace(ch, ch[0])
    return text


def synth(text: str, cfg: dict) -> np.ndarray:
    """Piper se bolwao, phir sur badlo (asetrate+atempo se duration bacha rehta hai)."""
    from piper import PiperVoice
    from piper.config import SynthesisConfig

    text = normalize_hi(text)
    model = VOICES / f"hi_IN-{cfg['voice']}-medium.onnx"
    v = PiperVoice.load(str(model), config_path=str(model) + ".json")
    raw = WORK / "raw.wav"
    sc = SynthesisConfig(length_scale=float(cfg["ls"]), noise_scale=0.667, noise_w_scale=0.80)
    with wave.open(str(raw), "wb") as w:
        v.synthesize_wav(text, w, syn_config=sc)

    semis = float(cfg["semitones"])
    if abs(semis) < 0.01:
        y = load(raw)
    else:
        r = 2 ** (semis / 12.0)
        out = WORK / "shift.wav"
        # BUG tha: piper 22050 Hz me deta hai, par asetrate 44100 maan kar lagta tha
        # -> sur 2.18x upar chala jaata tha. Pehle 44100 par lao, phir sur badlo.
        af = (f"aresample={SR},asetrate={int(SR * r)},aresample={SR},"
              f"atempo={1.0 / r:.6f}")
        subprocess.run([FF, "-v", "quiet", "-y", "-i", str(raw), "-af", af,
                        "-ar", str(SR), "-ac", "1", str(out)], check=True)
        y = load(out)
        out.unlink(missing_ok=True)
    raw.unlink(missing_ok=True)

    # ---- CLARITY FIRST: bhaari chain (gate/de-ess/compress/room) CER badha rahi thi
    #      (naap: 0.176 -> 0.235). Isliye sirf rumble cut + halka clarity EQ.
    import vfx
    y = trim(y)
    y = y / (np.max(np.abs(y)) + 1e-9) * 0.9
    b, a = vfx._biquad("highpass", 72, 0.75)
    y = vfx._apply(y, b, a)
    fx = dict(cfg.get("fx") or {})
    y = vfx.clarity(y, presence_db=fx.get("presence", 1.2), hiss_db=-1.6)
    y = np.clip(y, -0.98, 0.98)
    return y


def trim(y: np.ndarray, thr: float = 0.006) -> np.ndarray:
    idx = np.where(np.abs(y) > thr)[0]
    if len(idx) == 0:
        return y
    a = max(0, idx[0] - int(0.02 * SR))
    b = min(len(y), idx[-1] + int(0.06 * SR))
    return y[a:b]


def bed_track(name: str, total: int, gain: float, offset: float = 0.0) -> np.ndarray:
    """Loop a real recording up to `total` samples, with a slow random offset so it
    does not sound like a repeating 2-second loop."""
    src = load(SND / f"{name}.mp3")
    if gain <= 0:
        return np.zeros(total, dtype="float32")
    reps = int(np.ceil(total / max(1, len(src)))) + 1
    tiled = np.tile(src, reps)
    start = int((offset % 1.0) * len(src))
    tiled = tiled[start:start + total]
    if len(tiled) < total:
        tiled = np.pad(tiled, (0, total - len(tiled)))
    return (tiled * gain).astype("float32")


def one_shot(name: str, at: int, total: int, gain: float) -> np.ndarray:
    src = load(SND / f"{name}.mp3") * gain
    out = np.zeros(total, dtype="float32")
    n = min(len(src), total - at)
    if n > 0:
        out[at:at + n] = src[:n]
    return out


def f0_of(y: np.ndarray) -> float:
    """Autocorrelation F0 with octave correction.

    A plain argmax picks the 2nd harmonic about half the time, which doubles the
    reading (a 116 Hz male voice reported as 221 Hz). We therefore also test the
    peak at 2x the lag and prefer it when it is nearly as strong, which is the
    standard guard against octave errors.
    """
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
        seg = ac[lo:hi]
        if len(seg) < 3:
            continue
        peak = lo + int(np.argmax(seg))
        if ac[peak] <= 0.28 * ac[0] or peak <= 0:
            continue
        # octave guard: if twice the lag is nearly as periodic, use the lower F0
        p2 = peak * 2
        if p2 < len(ac) and ac[p2] > 0.85 * ac[peak]:
            peak = p2
        vals.append(SR / peak)
    if not vals:
        return 0.0
    return float(np.median(vals))


def rms_db(y: np.ndarray) -> float:
    r = float(np.sqrt((y ** 2).mean())) + 1e-12
    return 20 * np.log10(r)


def main() -> int:
    print("1/5 awaaz ban rahi hai…", flush=True)
    clips = []
    for i, (who, text, scene, moving) in enumerate(SCRIPT):
        y = synth(text, CAST[who])
        clips.append({"i": i, "who": who, "text": text, "scene": scene,
                      "moving": moving, "audio": y, "f0": f0_of(y)})
        print(f"   {i:02d} {who:8} {len(y)/SR:5.2f}s  F0={clips[-1]['f0']:6.1f} Hz", flush=True)

    # timeline: line + pause
    total = int(2.4 * SR)  # pehle duniya sunai de, phir baat
    for c in clips:
        c["start"] = total
        total += len(c["audio"]) + int(CAST[c["who"]]["pause"] * SR)
    total += int(3.6 * SR)

    print("2/5 timeline + scene beds…", flush=True)
    voice = np.zeros(total, dtype="float32")
    for c in clips:
        voice[c["start"]:c["start"] + len(c["audio"])] += c["audio"]

    # scene ranges se bed banao, crossfade ke saath
    scenes = []
    for c in clips:
        if not scenes or scenes[-1]["name"] != c["scene"]:
            scenes.append({"name": c["scene"], "start": c["start"], "end": 0})
        scenes[-1]["end"] = c["start"] + len(c["audio"]) + int(CAST[c["who"]]["pause"] * SR)
    scenes[0]["start"] = 0          # shuruaat me bhi duniya sunai de
    scenes[-1]["end"] = total

    bed = np.zeros(total, dtype="float32")
    xf = int(CROSSFADE * SR)
    for si, sc in enumerate(scenes):
        a, b = sc["start"], min(total, sc["end"])
        seg_len = b - a
        if seg_len <= 0:
            continue
        ramp_in = np.ones(seg_len, dtype="float32")
        ramp_out = np.ones(seg_len, dtype="float32")
        if si > 0:
            k = min(xf, seg_len)
            ramp_in[:k] = np.linspace(0, 1, k)
        if si < len(scenes) - 1:
            k = min(xf, seg_len)
            ramp_out[-k:] = np.linspace(1, 0, k)
        env = ramp_in * ramp_out
        for name, g in SCENES[sc["name"]].items():
            if g <= 0:
                continue
            tr = bed_track(name, seg_len, g, offset=(si * 0.37) % 1.0)
            bed[a:b] += tr * env

    print("3/5 movement ki awaaz (kadam, jhaadi, twig)…", flush=True)
    fx = np.zeros(total, dtype="float32")
    for c in clips:
        if not c["moving"]:
            continue
        a = c["start"]
        dur = len(c["audio"])
        # chalte hue kadam: har 0.55 s par, line ke andar
        t = 0.0
        while t < dur / SR - 0.3:
            at = a + int(t * SR)
            fx += one_shot("feet_leaves", at, total, 0.30)
            t += 0.55
        # jhaadi ki awaaz scene ke hisaab se
        if c["scene"] == "bush_push":
            fx += one_shot("bush_rustling", a + int(0.15 * SR), total, 0.55)
            fx += one_shot("branch_crack", a + int(0.55 * SR), total, 0.35)
        if c["scene"] == "jungle_deep":
            fx += one_shot("bush_rustling", a + int(0.10 * SR), total, 0.22)
        if c["scene"] == "hut_path":
            fx += one_shot("dry_grass_rustling", a + int(0.20 * SR), total, 0.30)

    print("4/5 ducking + mix…", flush=True)
    duck = np.ones(total, dtype="float32")
    for c in clips:
        a = c["start"]
        b = a + len(c["audio"])
        n = int(0.18 * SR)
        s = max(0, a - n)
        duck[s:a] = np.minimum(duck[s:a], np.linspace(1.0, 0.30, a - s))
        duck[a:b] = np.minimum(duck[a:b], 0.30)
        e = min(total, b + n)
        if e > b:
            duck[b:e] = np.minimum(duck[b:e], np.linspace(0.30, 1.0, e - b))

    mix = voice * 1.00 + (bed * 0.40 + fx * 0.55) * duck
    # halka glue + soft clip
    mix = np.clip(mix * 1.05, -0.97, 0.97)
    # master to -16 LUFS ke aas-paas (RMS se)
    mix *= 10 ** ((-16.0 - rms_db(mix)) / 20.0)
    # soft limiter: -1 dBFS par pakdo, phir chhota safety normalize
    mix = np.clip(mix, -1.4, 1.4)
    mix = np.tanh(mix * 0.85) / np.tanh(0.85)   # halka knee, hard clip nahi
    peak = float(np.max(np.abs(mix))) + 1e-9
    mix *= 0.891 / peak                          # -1 dBFS

    wav = WORK / "kahani.wav"
    save_wav(mix, wav)
    mp3 = HERE / "kahani-jungle-ke-paar.mp3"
    subprocess.run([FF, "-v", "quiet", "-y", "-i", str(wav), "-codec:a", "libmp3lame",
                    "-b:a", "192k", str(mp3)], check=True)

    print("5/5 jaanch…", flush=True)
    # QA sach par: bed/voice ko mix se pehle hi naapo, baad me ghata kar nahi
    bed_rms = float(np.sqrt(((bed * 0.40 + fx * 0.55) ** 2).mean()))
    voice_rms = float(np.sqrt((voice ** 2).mean()))
    # khaamoshi ke gaps (sirf awaaz me)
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

    report = {
        "story": "जंगल के पार",
        "engine": "local piper (Sarvam nahi)",
        "narrator": None,
        "duration_sec": round(total / SR, 2),
        "characters": {k: {"voice": v["voice"], "semitones": v["semitones"],
                           "length_scale": v["ls"]} for k, v in CAST.items()},
        "lines": [{"i": c["i"], "who": c["who"], "start": round(c["start"] / SR, 2),
                   "dur": round(len(c["audio"]) / SR, 2), "f0_hz": round(c["f0"], 1),
                   "scene": c["scene"], "text": c["text"]} for c in clips],
        "scenes": [{"name": s["name"], "start": round(s["start"] / SR, 2),
                    "end": round(s["end"] / SR, 2)} for s in scenes],
        "qa": {
            "mix_rms_dbfs": round(rms_db(mix), 1),
            "peak": round(float(np.max(np.abs(mix))), 3),
            "distinct_voices": len({round(c["f0"], -1) for c in clips}),
            "f0_spread_hz": [round(min(c["f0"] for c in clips), 1),
                             round(max(c["f0"] for c in clips), 1)],
            "bed_present": bool(bed_rms > 0.004),
            "bed_rms": round(bed_rms, 4),
            "voice_rms": round(voice_rms, 4),
            "long_gaps_ms": [round(g) for g in gaps[:10]],
            "scene_bed_rms": {sc["name"]: round(float(np.sqrt(
                ((bed * 0.40 + fx * 0.55)[sc["start"]:sc["end"]] ** 2).mean())), 4)
                for sc in scenes},
        },
    }
    (HERE / "kahani-jungle-ke-paar.json").write_text(json.dumps(report, indent=1, ensure_ascii=False))
    print(json.dumps(report["qa"], ensure_ascii=False), flush=True)
    print("MP3:", mp3, round(mp3.stat().st_size / 1024, 1), "KB", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
