#!/usr/bin/env python3
"""KATHA — poori kahani ko audio me badalna (kirdaar + bhaav + duniya + physics).

story_multi_voice.py ke tools reuse karta hai, par timeline apna banata hai
(271 line, 8 kirdaar, 9 adhyay).
"""
from __future__ import annotations
import json, os, sys, subprocess
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import story_multi_voice as K
import physics_core as PH

SR = K.SR
REPO = K.REPO

# kirdaar -> Sarvam awaaz (naap ke hisaab se chuni gayi)
K.CAST.update({
    "narrator": {"voice": "rohan", "ls": 0.98, "lowg": 0, "highg": 6, "speaker": "shubh_hi_stories_dramatic", "pitch": -0.10, "pace": 0.96},
    "naina":    {"voice": "priyamvada", "ls": 0.98, "lowg": -3, "highg": 0, "speaker": "aparna_hi_customer", "pitch": -0.02, "pace": 0.99},
    "dadi":     {"voice": "priyamvada", "ls": 1.06, "lowg": -8, "highg": 0, "speaker": "simran_hi_narration", "pitch": -0.30, "pace": 0.92},
    "aryan":    {"voice": "rohan", "ls": 0.98, "lowg": -6, "highg": 0, "speaker": "ratan_hi_latenight_warm", "pitch": -0.12, "pace": 0.94},
    "virendra": {"voice": "pratham", "ls": 1.00, "lowg": -10, "highg": 0, "speaker": "ratan_hi_latenight_warm", "pitch": -0.28, "pace": 1.02},
    "master":   {"voice": "pratham", "ls": 1.00, "lowg": -6, "highg": 0, "speaker": "shubh_hi_stories_dramatic", "pitch": 0.02, "pace": 1.00},
    "police":   {"voice": "pratham", "ls": 1.00, "lowg": -8, "highg": 0, "speaker": "shubh_hi_stories_dramatic", "pitch": -0.08, "pace": 0.98},
    # --- "aakhiri sawaari" ---
    "ramesh":   {"voice": "rohan", "ls": 0.98, "lowg": -4, "highg": 0, "speaker": "ratan_hi_latenight_warm", "pitch": -0.15, "pace": 0.94},
    "aurat":    {"voice": "priyamvada", "ls": 1.02, "lowg": -6, "highg": 0, "speaker": "simran_hi_narration", "pitch": -0.05, "pace": 0.84},
    "aadmi":    {"voice": "rohan", "ls": 0.98, "lowg": -5, "highg": 0, "speaker": "ratan_hi_latenight_warm", "pitch": -0.20, "pace": 0.90},
    "beti":     {"voice": "priyamvada", "ls": 1.04, "lowg": -2, "highg": 0, "speaker": "chhavi_hi_kids", "pitch": 0.05, "pace": 1.02},
    "chacha":   {"voice": "pratham", "ls": 1.00, "lowg": -8, "highg": 0, "speaker": "ratan_hi_latenight_warm", "pitch": -0.25, "pace": 0.96},
})

# duniya — gaon, raat, jungle
WORLD = {"crickets_night_stereo": 0.30, "wind_blowing": 0.14}
SFX_FILE = {
    "हूऊऊऊ... आऽऽऽ...": ("wolf", 0.55),
    "टक... टक... टक...": ("wood_knock", 0.55),
    "खर्रर्र... खर्रर्र...": ("stone_block_drag_wood", 0.40),
    "टनन्न्न...": ("temple_bell", 0.50),
}


def loop_seamless(src, n, rng_off=0.0):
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
    return np.pad(out, (0, max(0, n - len(out))))[:n]


def main():
    script = json.load(open(os.environ["KATHA_SCRIPT"], encoding="utf-8"))
    out_name = os.environ.get("KATHA_OUT", "katha")
    print(f"lines: {len(script)}", flush=True)

    clips = []
    for i, ln in enumerate(script):
        who = ln["who"]
        if who == "sfx":
            clips.append({"i": i, "who": "sfx", "text": ln["text"], "bhav": "neutral",
                          "audio": None, "f0": 0.0, "centroid": 0.0})
            continue
        cfg = K.CAST.get(who) or K.CAST["narrator"]
        y = K.synth(ln["text"], cfg, ln.get("bhav") or "neutral")
        clips.append({"i": i, "who": who, "text": ln["text"], "bhav": ln.get("bhav") or "neutral",
                      "audio": y, "f0": K.f0_of(y), "centroid": K.centroid(y)})
        if i % 20 == 0:
            print(f"  {i}/{len(script)} {who} {len(y)/SR:.1f}s", flush=True)

    # timeline
    total = int(2.5 * SR)
    for c in clips:
        c["start"] = total
        dur = len(c["audio"]) if c["audio"] is not None else int(0.9 * SR)
        total += dur + int((0.30 if c["who"] != "sfx" else 0.55) * SR)
    total += int(2.5 * SR)

    voice = np.zeros(total, dtype="float32")
    for c in clips:
        if c["audio"] is not None:
            voice[c["start"]:c["start"] + len(c["audio"])] += c["audio"]

    # duniya — PERMANENT PHYSICS CORE se (doori, disha, hawa, deri)
    LIS = PH.Listener(x=0.0, y=0.0, z=1.6, facing_deg=0.0)
    WORLD_POS = {                    # (x, y, z) metre me — asli jagah
        "forest_deciduous":      PH.Source(x=-14.0, y=16.0, z=6.0, gain=1.0),
        "crickets_night_stereo": PH.Source(x=7.0, y=9.0, z=0.4, gain=1.1),
        "wind_blowing":          PH.Source(x=2.0, y=30.0, z=9.0, gain=0.9),
    }
    left = np.zeros(total, dtype="float32"); right = np.zeros(total, dtype="float32")
    report = []
    for si, (name, g) in enumerate(WORLD.items()):
        src = K.load(K.find_sound(name))
        tr = loop_seamless(src, total, rng_off=0.13 * si)
        from scipy.signal import butter, lfilter
        b, a = butter(4, 4500 / (SR / 2), btype="low"); tr = lfilter(b, a, tr).astype("float32")
        tr *= g
        S_ = WORLD_POS[name]
        sl, sr_ = PH.place(tr, SR, S_, LIS)
        # 1/r se level gira — makeup se wapas (ratio same rehta hai)
        sl = sl * 8.0; sr_ = sr_ * 8.0
        pad = total - len(sl)
        if pad > 0: sl = np.pad(sl, (0, pad)); sr_ = np.pad(sr_, (0, pad))
        left += sl[:total]; right += sr_[:total]
        report.append((name, S_, LIS))

    # sfx
    fxl = np.zeros(total, dtype="float32"); fxr = np.zeros(total, dtype="float32")
    for c in clips:
        if c["who"] != "sfx":
            continue
        nm, g = SFX_FILE.get(c["text"], ("wood_knock", 0.4))
        try:
            shot = K.one_shot(nm, c["start"], total, g)
        except FileNotFoundError:
            continue
        fxl += shot * 0.75; fxr += shot * 0.65

    # ducking
    win = int(0.02 * SR)
    env = np.array([np.sqrt((voice[i:i + win] ** 2).mean()) for i in range(0, max(1, len(voice) - win), win)])
    pres = np.clip(env / (np.percentile(env, 92) + 1e-9), 0, 1)
    k = max(3, int(0.45 / 0.02)); pres = np.convolve(pres, np.ones(k) / k, mode="same")
    duck = (1.0 - 0.40 * np.interp(np.arange(total), np.arange(len(pres)) * win, pres)).astype("float32")

    ml = voice + (left * 0.22 + fxl * 0.40) * duck
    mr = voice + (right * 0.22 + fxr * 0.40) * duck
    ml = K.shelf(ml, "low", 220, -5.0); mr = K.shelf(mr, "low", 220, -5.0)
    pk = max(float(np.max(np.abs(ml))), float(np.max(np.abs(mr))), 1e-9)
    ml *= 0.891 / pk; mr *= 0.891 / pk

    wav = Path("/tmp/katha.wav")
    st = np.stack([np.clip(ml, -1, 1), np.clip(mr, -1, 1)], axis=1)
    import wave
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((st * 32767).astype("int16").tobytes())
    mp3 = REPO / "tools" / f"{out_name}.mp3"
    subprocess.run([K.FF, "-v", "quiet", "-y", "-i", str(wav), "-codec:a", "libmp3lame",
                    "-b:a", "192k", "-ac", "2", str(mp3)], check=True)
    # per-line timeline — video ko line-by-line sync karne ke liye
    timeline = []
    for c in clips:
        dur = (len(c["audio"]) if c["audio"] is not None else int(0.9 * SR)) / SR
        timeline.append({
            "i": c["i"], "who": c["who"], "text": c["text"],
            "start": round(c["start"] / SR, 3),
            "end": round((c["start"] / SR) + dur, 3),
            "dur": round(dur, 3),
        })
    json.dump({"lines": len(clips), "duration": round(total / SR, 1),
               "timeline": timeline,
               "physics": PH.scene_report(report),
               "f0": [(c["who"], round(c["f0"])) for c in clips if c["audio"] is not None][:40]},
              open(REPO / "tools" / f"{out_name}.json", "w"), ensure_ascii=False, indent=1)
    print("done:", mp3, round(mp3.stat().st_size / 1024), "KB", round(total / SR, 1), "s", flush=True)


if __name__ == "__main__":
    main()
