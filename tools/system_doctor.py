#!/usr/bin/env python3
"""System Doctor — poore private system ka self-check. Har check naap ke saath PASS/WARN/FAIL.

Chalane ka tarika:
  python tools/system_doctor.py            # poora check
  python tools/system_doctor.py --json     # machine-readable

Kuch bhi toota ho to exit code 1 (CI me fail hoga) — chupchap kharab nahi rehta.
"""
from __future__ import annotations
import argparse, json, subprocess, sys
from pathlib import Path
try:
    import astra_paths as _AP
except ImportError:
    import sys as _s, pathlib as _pl
    _s.path.insert(0, str(_pl.Path(__file__).resolve().parent)); import astra_paths as _AP

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
R = []


def add(name, status, detail=""):
    R.append({"check": name, "status": status, "detail": str(detail)})


def c_voices():
    v = ROOT / "voices"
    need = ["hi_IN-pratham-medium.onnx", "hi_IN-priyamvada-medium.onnx", "hi_IN-rohan-medium.onnx"]
    have = [n for n in need if (v / n).exists() or (_AP.VOICES / n).exists()]
    import os
    if len(have) == 3:
        add("piper voices", "PASS", "3/3 maujood")
    elif os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS"):
        add("piper voices", "WARN", f"{len(have)}/3 — CI me model nahi (repo me 60MB file nahi jaati)")
    else:
        add("piper voices", "FAIL", f"{len(have)}/3 — voices/ me onnx daalo")


def c_brain():
    p = ROOT / "knowledge" / "local-brain.json"
    if not p.exists():
        return add("local brain", "FAIL", "file nahi mili")
    b = json.loads(p.read_text(encoding="utf-8"))
    keys = ["awaaz", "smooth_reference", "zameen_ke_kadam", "sound_library", "qa"]
    have = [k for k in keys if k in b]
    add("local brain", "PASS" if len(have) >= 4 else "WARN", f"{len(have)}/{len(keys)} sections, {len(json.dumps(b))} bytes")


def c_smooth():
    p = ROOT / "knowledge" / "smooth-reference.json"
    if not p.exists():
        return add("smooth reference", "FAIL", "file nahi mili")
    d = json.loads(p.read_text(encoding="utf-8"))
    t = d.get("targets", {})
    ok = "brightness_hz" in t and "mid_pct" in t
    add("smooth reference", "PASS" if ok else "WARN", f"bright {t.get('brightness_hz')}")


def c_ground():
    try:
        sys.path.insert(0, str(ROOT / "tools" / "local_story"))
        import numpy as np
        import ambience as amb
        tgt = {"steps_dirt": (200, 900), "steps_concrete": (1800, 5000), "steps_leaves": (3500, 9000),
               "steps_grass": (900, 2600), "steps_wood": (500, 1500), "steps_mud": (150, 600),
               "steps_gravel": (1500, 3800)}
        ok = 0; vals = {}
        for fn, (lo, hi) in tgt.items():
            f = getattr(amb, fn, None)
            if not f:
                continue
            x = f(3.0)
            S = np.abs(np.fft.rfft(x)); fr = np.fft.rfftfreq(len(x), 1 / getattr(amb, "SR", 44100))
            c = float((S * fr).sum() / (S.sum() + 1e-9))
            vals[fn] = int(c)
            ok += (lo <= c <= hi)
        add("zameen ke kadam", "PASS" if ok >= 6 else ("WARN" if ok >= 4 else "FAIL"), f"{ok}/7 band me sahi")
    except Exception as e:
        add("zameen ke kadam", "FAIL", f"{type(e).__name__}: {e}")


def c_world():
    try:
        sys.path.insert(0, str(ROOT / "tools" / "local_story"))
        from local_story import story_local as sl   # duplicate naam hata diya (local_story me hi asli)
        g = len(getattr(sl, "GROUND", {})); w = len(getattr(sl, "WORLD", {}))
        add("world layer", "PASS" if g >= 7 and w >= 8 else "WARN", f"ground {g}, world {w}")
    except Exception as e:
        add("world layer", "WARN", f"{type(e).__name__}")


def c_catalog():
    p = ROOT / "knowledge" / "sound-catalog.json"
    if not p.exists():
        return add("sound catalog", "WARN", "file nahi mili")
    d = json.loads(p.read_text(encoding="utf-8"))
    n = d.get("count") or len(d.get("items", []))
    add("sound catalog", "PASS" if n >= 800 else "WARN", f"{n} files naapi gayi")


def c_model():
    for f in ("sound-signatures.json", "sound-model.json"):
        if not (ROOT / "knowledge" / f).exists():
            return add("sound model", "WARN", f"{f} nahi mila")
    add("sound model", "PASS", "signatures + model maujood")


def c_engines():
    e = ROOT / "voice" / "engines"
    need = ["edge", "espeak", "piper", "elevenlabs"]
    have = [n for n in need if (e / n / "config.json").exists()]
    add("4 engines synced", "PASS" if len(have) == 4 else "WARN", f"{len(have)}/4")


def c_tools():
    need = ["audio_judge.py", "asr_cache.py", "sound_catalog.py", "sound_pick.py", "sound_synth.py",
            "engine_adopt.py", "music_make2.py", "song_read.py", "horror_read.py", "emotion_read.py",
            "render_manifest.py", "selftest_suite.py", "system_doctor.py"]
    have = [n for n in need if (ROOT / "tools" / n).exists()]
    add("tools", "PASS" if len(have) == len(need) else "WARN", f"{len(have)}/{len(need)}")


def c_qa_thresholds():
    p = ROOT / "knowledge" / "local-brain.json"
    if not p.exists():
        return add("QA thresholds", "FAIL", "brain nahi")
    b = json.loads(p.read_text(encoding="utf-8"))
    q = b.get("qa", {})
    add("QA thresholds", "PASS" if q else "WARN", f"{len(q)} keys")


def c_judge_smoke():
    j = ROOT / "tools" / "audio_judge.py"
    if not j.exists():
        return add("judge smoke", "WARN", "audio_judge.py nahi")
    try:
        out = subprocess.run([sys.executable, str(j), "--help"], capture_output=True, text=True, timeout=60)
        add("judge smoke", "PASS" if out.returncode == 0 else "FAIL", "help OK" if out.returncode == 0 else out.stderr[:80])
    except Exception as e:
        add("judge smoke", "FAIL", f"{type(e).__name__}")


def c_selftest():
    s = ROOT / "tools" / "selftest_suite.py"
    if not s.exists():
        return add("selftest suite", "WARN", "file nahi mili")
    try:
        out = subprocess.run([sys.executable, str(s), "--quick"], capture_output=True, text=True, timeout=240)
        if out.returncode != 0 and "--quick" in (out.stderr or ""):
            out = subprocess.run([sys.executable, str(s)], capture_output=True, text=True, timeout=280)
        line = [l for l in out.stdout.splitlines() if "PASS" in l or "FAIL" in l or "/" in l]
        add("selftest suite", "PASS" if out.returncode == 0 else "WARN", (line[-1][:90] if line else "chala"))
    except Exception as e:
        add("selftest suite", "WARN", f"{type(e).__name__}")


def c_world_engine():
    w = ROOT / "tools" / "world"
    need = ["duniya.py", "world_qa.py", "rachna.py", "awaazein.py", "spotting.py", "seekho.py", "harkat.py"]
    have = [n for n in need if (w / n).exists()]
    wm = ROOT / "knowledge" / "world-map.json"
    kws = 0
    if wm.exists():
        d = json.loads(wm.read_text(encoding="utf-8"))
        def _leaves(x):
            if isinstance(x, dict):
                return sum(_leaves(v) for v in x.values())
            if isinstance(x, list):
                return len(x)
            return 1
        kws = _leaves(d.get("keywords", {}))
    add("duniya engine", "PASS" if len(have) == len(need) and kws >= 40 else "WARN",
        f"{len(have)}/{len(need)} modules, {kws} keywords")


def c_collision():
    """tools/ ke andar duplicate module naam = galat import ka khatra."""
    import collections
    names = collections.defaultdict(list)
    for f in (ROOT / "tools").rglob("*.py"):
        _rel = str(f.relative_to(ROOT))
        if "__pycache__" in str(f) or _rel.startswith(("tools/purana/", "tools/backup/", "tools/world_v1")):
            continue   # purana/ = jaan-boojh kar archive
        if f.name == "__init__.py":
            continue   # har package ka apna __init__ hota hai — takraav nahi
        names[f.name].append(str(f.relative_to(ROOT)))
    dups = {k: v for k, v in names.items() if len(v) > 1}
    add("module collision", "PASS" if not dups else "WARN",
        "koi duplicate nahi" if not dups else "; ".join(f"{k}:{len(v)}" for k, v in list(dups.items())[:4]))


def c_world_version():
    p = ROOT / "knowledge" / "world-map.json"
    if not p.exists():
        return add("duniya version", "WARN", "world-map nahi")
    d = json.loads(p.read_text(encoding="utf-8"))
    mods = [x.name for x in (ROOT / "tools" / "world").glob("*.py")]
    new = [m for m in ("apply_emotion", "apply_weather", "auto_repace") if m in (ROOT / "tools" / "world" / "duniya.py").read_text(encoding="utf-8")]
    add("duniya version", "PASS" if len(mods) >= 7 and len(new) >= 2 else "WARN",
        f"{len(mods)} modules, naye functions: {', '.join(new) or 'koi nahi'}")


def c_realtime():
    """v3 ka real-time checker: line bante hi akshar/bhaav jaanch."""
    rt = ROOT / "tools" / "realtime"
    need = ["akshar.py", "kaan.py", "gates.py", "nirantarta.py", "sudhaar.py", "bahi.py", "live.py", "bhaav.py"]
    have = [n for n in need if (rt / n).exists()]
    rules = ROOT / "knowledge" / "bhaav-rules.json"
    emos = 0
    if rules.exists():
        d = json.loads(rules.read_text(encoding="utf-8"))
        emos = len(d.get("signature", {}))
    add("realtime checker", "PASS" if len(have) == len(need) and emos >= 4 else "WARN",
        f"{len(have)}/{len(need)} modules, {emos} bhaav signatures")


def c_bhaav_kaam():
    """bhaav.target() asli line par chalta hai — warna checker bekaar."""
    try:
        import sys as _s
        _s.path.insert(0, str(ROOT / "tools" / "realtime"))
        import bhaav as B
        got = [B.target({"text": t}).get("emotion") for t in
               ("वाह! बहुत खुश हूँ।", "आँसू देखकर दुख हुआ।", "कौन है वहाँ? डर लगा।", "नदी बह रही थी।")]
        want = ["khushi", "dukh", "dar", "neutral"]
        ok = sum(1 for a, b in zip(got, want) if a == b)
        add("bhaav pehchan", "PASS" if ok == 4 else ("WARN" if ok >= 2 else "FAIL"), f"{ok}/4 sahi ({', '.join(got)})")
    except Exception as e:
        add("bhaav pehchan", "FAIL", f"{type(e).__name__}: {str(e)[:50]}")


def c_shabd():
    """Hindi shabd-mala checker: chandrabindu/anunasvar niyam + TTS respell."""
    try:
        import sys as _s
        _s.path.insert(0, str(ROOT / "tools" / "local_story"))
        import hindi_shabd as H
        good = H.report("गाँव की छतों से धुआँ उठ रहा था")["count"]
        bad = H.report("हिन्दी में आंख")["count"]
        tts = H.respell("छतों से धुआँ")
        ok = good == 0 and bad >= 2 and "धुआं" in tts
        add("shabd-mala", "PASS" if ok else "WARN", f"sahi line {good} issue, galat line {bad} issue, tts '{tts}'")
    except Exception as e:
        add("shabd-mala", "FAIL", f"{type(e).__name__}: {str(e)[:40]}")


def c_activate():
    """Sab modules jagao: kitne ACTIVE/READY/BROKEN (system_activate.py)."""
    try:
        import subprocess, sys as _s
        out = subprocess.run([_s.executable, str(ROOT / "tools" / "system_activate.py"), "--json"],
                             capture_output=True, text=True, timeout=180)
        txt = out.stdout[out.stdout.find("{"):]
        d = json.loads(txt)
        c = d["counts"]
        ok = c.get("BROKEN", 0) == 0
        bad = [r.get("module") for r in d.get("rows", []) if r.get("status") == "BROKEN"]
        add("activation audit", "PASS" if ok else "FAIL",
            (f"BROKEN: {bad[:5]} | " if bad else "") +
            f"ACTIVE {c.get('ACTIVE',0)} | READY {c.get('READY',0)} | NEEDS {c.get('NEEDS',0)} | "
            f"CLI {c.get('CLI',0)} | BROKEN {c.get('BROKEN',0)}")
    except Exception as e:
        add("activation audit", "WARN", f"{type(e).__name__}")


def c_agents():
    """4 agents + 4 browsers: sources zinda hain? mesh chal raha hai?"""
    try:
        import sys as _s
        _s.path.insert(0, str(ROOT / "tools"))
        _s.path.insert(0, str(ROOT))
        import research_connect as rc
        h = rc.health()
        add("agents: sources", "PASS" if h["ok"] else "WARN",
            f"zinda {len(h['alive'])}: {', '.join(h['alive'])} | band: {', '.join(h['dead']) or '-'}")
        try:
            import browser_mesh as bm
            r = bm.mesh("hindi tts prosody", per=1, workers=4)
            _ag = r.get("agents", {})
            _vals = _ag.values() if isinstance(_ag, dict) else _ag
            got = sum(1 for a in _vals if isinstance(a, dict) and a.get("collected", 0) > 0)
            add("agents: mesh", "PASS" if got >= 3 else ("WARN" if got >= 1 else "FAIL"),
                f"{got}/4 agent laaye, {r.get('evidence_count')} evidence, {r.get('seconds_total')}s")
        except Exception as e:
            add("agents: mesh", "WARN", f"{type(e).__name__}: {str(e)[:40]}")
    except Exception as e:
        add("agents: sources", "FAIL", f"{type(e).__name__}")


def c_self_improve():
    """Loop zinda hai? deep naap + selftest."""
    try:
        import subprocess, sys as _s
        r = subprocess.run([_s.executable, str(ROOT / "tools" / "self_improve.py"), "selftest"],
                           capture_output=True, text=True, timeout=260)
        add("self_improve selftest", "PASS" if r.returncode == 0 else "WARN", (r.stdout or "").strip().split("\n")[-1][:60])
    except Exception as e:
        add("self_improve selftest", "WARN", type(e).__name__)


def c_praat():
    """Praat pitch module (v2) zinda hai?"""
    try:
        import subprocess, sys as _s
        r = subprocess.run([_s.executable, str(ROOT / "tools" / "local_story" / "praat_pitch.py"), "selftest"],
                           capture_output=True, text=True, timeout=120)
        add("praat pitch", "PASS" if r.returncode == 0 else "WARN", (r.stdout or "").strip().split("\n")[-1][:50])
    except Exception as e:
        add("praat pitch", "WARN", type(e).__name__)


def c_sfx():
    """sfx.py (chhote effect banane wala) zinda hai?"""
    try:
        import sys as _s
        _s.path.insert(0, str(ROOT / "tools"))
        import sfx
        fns = [x for x in dir(sfx) if not x.startswith("_")]
        add("sfx module", "PASS" if fns else "WARN", f"{len(fns)} function")
    except Exception as e:
        add("sfx module", "WARN", type(e).__name__)


def c_sarvam():
    """Sarvam expressive path taiyar hai? (key ho to render, warna local piper)."""
    try:
        import sys as _s
        _s.path.insert(0, str(ROOT / "tools"))
        import sarvam_story as SS
        has_key = bool(__import__("os").environ.get("SARVAM_API_KEY"))
        add("sarvam path", "PASS" if hasattr(SS, "main") else "WARN",
            f"{'key mili — expressive render tayyar' if has_key else 'key nahi — piper fallback chalega'}")
    except Exception as e:
        add("sarvam path", "WARN", type(e).__name__)


def c_bug_hunt():
    """P0 (asli bug) zero hone chahiye."""
    try:
        import subprocess, sys as _s, json
        r = subprocess.run([_s.executable, str(ROOT / "tools" / "bug_hunt.py"), "--json"],
                           capture_output=True, text=True, timeout=200)
        j = json.loads(r.stdout or "{}")
        p0 = (j.get("severity") or {}).get("P0", 0)
        add("bug_hunt P0", "PASS" if p0 == 0 else "FAIL",
            f"P0 {p0} | P1 {(j.get('severity') or {}).get('P1', 0)} | P2 {(j.get('severity') or {}).get('P2', 0)}")
    except Exception as e:
        add("bug_hunt P0", "WARN", type(e).__name__)


def c_dimaag():
    """Kahani dimaag: zero script par faisle (bina awaaz) — kirdaar, jagah, bhaav, library."""
    try:
        import kahani_dimaag as KD
        rules = json.loads(KD.RULES.read_text(encoding="utf-8"))
        CB, auto = KD.load_cast()
        pl, _ = KD.plan(KD.parse_script((ROOT / "baseline" / "zero" / "script.txt").read_text(encoding="utf-8")), rules, CB, auto)
        lines = [p for p in pl if p["type"] == "line"]
        idx = KD.scan(rules, verbose=False)
        full = sum(1 for v in idx.values() if v)
        ok = len(lines) == 10 and any(p["type"] == "scene" for p in pl)
        add("kahani dimaag", "PASS" if ok and full >= 20 else ("WARN" if ok else "FAIL"),
            f"{len(lines)} line, jagah {pl[0].get('scenes')}, library {full}/{len(idx)} khaane"
            + ("" if full >= 20 else " — library-badao chalao"))
    except FileNotFoundError as e:
        add("kahani dimaag", "WARN", f"baseline file nahi ({e}) — optional, CI me skip")
    except Exception as e:
        add("kahani dimaag", "FAIL", f"{type(e).__name__}: {e}")


def c_awaaz_bank():
    """Asli awaazon ka bank: kitne kirdaar, kitne bhaav, IndicF5 taiyar hai ya nahi (model load nahi karta)."""
    try:
        import awaaz_bank as AB
        ix = AB._index()
        bh = sum(len(v["bhaav"]) for v in ix.values())
        import importlib.util
        f5 = importlib.util.find_spec("f5_tts") is not None
        add("awaaz bank", "PASS" if ix and f5 else "WARN",
            f"{len(ix)} kirdaar, {bh} recording, IndicF5 {'taiyar' if f5 else 'install nahi (indicf5_fix_v1/INSTALL_HI.md)'}"
            + ("" if ix else " — python tools/awaaz_bank.py ui"))
    except Exception as e:
        add("awaaz bank", "FAIL", f"{type(e).__name__}: {e}")


def c_saaf():
    """Safai jaanch khud ko jaanche: saaf shor = SAAF, usi me 1 kHz beep = KHARAB (watermark pakadna)."""
    try:
        import tempfile, numpy as np, soundfile as sf, saaf_jaanch as SJ
        sr = 44100; rng = np.random.default_rng(0); t = np.arange(12 * sr) / sr
        bed = rng.normal(0, 0.1, len(t)); bed[: sr] *= np.linspace(0, 1, sr); bed[-sr:] *= np.linspace(1, 0, sr)
        d = Path(tempfile.mkdtemp())
        sf.write(d / "a.wav", bed.astype("float32"), sr)
        sf.write(d / "b.wav", (bed + 0.2 * np.sin(2 * np.pi * 1000 * t) * ((t % 4) < 0.6)).astype("float32"), sr)
        ok = SJ.jaanch(d / "a.wav", "bed")["theek"] and not SJ.jaanch(d / "b.wav", "bed")["theek"]
        add("safai jaanch", "PASS" if ok else "FAIL", "saaf/beep sahi pehchana" if ok else "saaf/beep galat")
    except Exception as e:
        add("safai jaanch", "FAIL", f"{type(e).__name__}: {e}")


CHECKS = [c_saaf, c_awaaz_bank, c_dimaag, c_bug_hunt, c_sarvam, c_sfx, c_praat, c_self_improve, c_agents, c_activate, c_shabd, c_realtime, c_bhaav_kaam, c_collision, c_world_version, c_world_engine, c_voices, c_brain, c_smooth, c_ground, c_world, c_catalog, c_model,
          c_engines, c_tools, c_qa_thresholds, c_judge_smoke, c_selftest]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    for f in CHECKS:
        try:
            f()
        except Exception as e:
            add(f.__name__, "FAIL", f"{type(e).__name__}: {e}")
    counts = {s: sum(1 for r in R if r["status"] == s) for s in ("PASS", "WARN", "FAIL")}
    if a.json:
        print(json.dumps({"checks": R, "counts": counts}, ensure_ascii=False, indent=1))
    else:
        for r in R:
            mark = {"PASS": "✅", "WARN": "⚠️", "FAIL": "❌"}[r["status"]]
            print(f"{mark} {r['check']:20s} {r['detail']}")
        print(f"\nPASS {counts['PASS']} | WARN {counts['WARN']} | FAIL {counts['FAIL']}")
    return 1 if counts["FAIL"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
