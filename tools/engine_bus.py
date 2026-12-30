#!/usr/bin/env python3
"""Engine Bus — chaar engines ke "agents" ko ek hi bus par jodo.

Kya karta hai:
  1. REGISTRY   : har engine ka config (kaam, speed, quality, offline?, key chahiye?)
  2. PROBE      : asli test — ek chhota shabd render karke dekhta hai chalta hai ya nahi (PASS/FAIL)
  3. ROUTER     : kaam ke hisaab se best engine chunta hai (offline/quality/fast/clone)
  4. BUS        : agents ke beech message (JSONL) — request → reply, taaki ek doosre se baat kare
  5. HANDOFF    : ek engine fail ho to agla apne aap try (fallback chain)

CLI:
  python tools/engine_bus.py --probe          # chaaron ko test karo
  python tools/engine_bus.py --route quality  # kaun best hai
  python tools/engine_bus.py --demo           # agents ka aapas me message
"""
from __future__ import annotations
import argparse, json, os, shutil, subprocess, sys, time, wave
from pathlib import Path
try:
    import astra_paths as _AP
except ImportError:
    import sys as _s, pathlib as _pl
    _s.path.insert(0, str(_pl.Path(__file__).resolve().parent)); import astra_paths as _AP

ROOT = Path(__file__).resolve().parent.parent
VOICES = _AP.VOICES
BUS_FILE = ROOT / "knowledge" / "engine-bus.jsonl"
SR = 22050

REGISTRY = {
    "piper": {
        "kind": "offline-neural", "offline": True, "key": False,
        "quality": 0.72, "speed": 0.80, "hindi": True, "clone": False,
        "use": ["kahani", "narrator", "batch", "free"],
        "note": "sabse practical — local, free, unlimited",
    },
    "espeak": {
        "kind": "offline-formant", "offline": True, "key": False,
        "quality": 0.35, "speed": 0.98, "hindi": True, "clone": False,
        "use": ["draft", "timing", "backup"],
        "note": "bahut tez par robotic — sirf draft/timing ke liye",
    },
    "edge": {
        "kind": "cloud-neural", "offline": False, "key": False,
        "quality": 0.86, "speed": 0.70, "hindi": True, "clone": False,
        "use": ["quality", "natural"],
        "note": "Microsoft ka free endpoint — internet chahiye",
    },
    "elevenlabs": {
        "kind": "cloud-clone", "offline": False, "key": True,
        "quality": 0.93, "speed": 0.55, "hindi": True, "clone": True,
        "use": ["clone", "emotion", "premium"],
        "note": "cloning sabse behtar — paid/key chahiye, private rakho",
    },
}


# ---------------- probe helpers
def _wav_ok(p: Path) -> tuple[bool, str]:
    if not p.exists() or p.stat().st_size < 2000:
        return False, "file nahi/chhoti"
    try:
        with wave.open(str(p)) as w:
            return (w.getnframes() > 1000), f"{w.getnframes()/w.getframerate():.2f}s"
    except Exception as e:
        return False, f"{type(e).__name__}"


def probe_piper(tmp: Path) -> tuple[bool, str]:
    try:
        from piper import PiperVoice
        from piper.config import SynthesisConfig
    except Exception as e:
        return False, f"piper import nahi: {e}"
    model = VOICES / "hi_IN-pratham-medium.onnx"
    if not model.exists():
        return False, "voice model nahi"
    try:
        v = PiperVoice.load(str(model), config_path=str(model) + ".json")
        out = tmp / "probe-piper.wav"
        with wave.open(str(out), "wb") as w:
            v.synthesize_wav("नमस्ते, यह जाँच है।", w,
                             syn_config=SynthesisConfig(length_scale=1.0, noise_scale=0.62, noise_w_scale=0.75))
        return _wav_ok(out)
    except Exception as e:
        return False, f"{type(e).__name__}: {str(e)[:60]}"


def probe_espeak(tmp: Path) -> tuple[bool, str]:
    exe = shutil.which("espeak-ng") or shutil.which("espeak")
    if not exe:
        return False, "espeak binary nahi (apt nahi chal sakta)"
    out = tmp / "probe-espeak.wav"
    try:
        subprocess.run([exe, "-v", "hi", "-w", str(out), "नमस्ते"], check=False, timeout=30,
                       capture_output=True)
        return _wav_ok(out)
    except Exception as e:
        return False, f"{type(e).__name__}"


def probe_edge(tmp: Path) -> tuple[bool, str]:
    try:
        import edge_tts  # noqa
    except Exception:
        return False, "edge-tts install nahi"
    out = tmp / "probe-edge.mp3"
    try:
        import asyncio, edge_tts
        async def go():
            c = edge_tts.Communicate("नमस्ते, यह जाँच है।", "hi-IN-MadhurNeural")
            await c.save(str(out))
        asyncio.run(go())
        ok = out.exists() and out.stat().st_size > 2000
        return ok, f"{out.stat().st_size//1024} KB" if ok else "khaali"
    except Exception as e:
        return False, f"{type(e).__name__}: {str(e)[:50]}"


def probe_elevenlabs(tmp: Path) -> tuple[bool, str]:
    key = os.environ.get("ELEVENLABS_API_KEY", "")
    if not key:
        return False, "key nahi (private secret me rakho)"
    try:
        import urllib.request
        req = urllib.request.Request("https://api.elevenlabs.io/v1/user",
                                     headers={"xi-api-key": key})
        with urllib.request.urlopen(req, timeout=20) as r:
            d = json.loads(r.read())
        return True, f"quota ok ({d.get('subscription', {}).get('character_count', '?')})"
    except Exception as e:
        return False, f"{type(e).__name__}: {str(e)[:50]}"


PROBES = {"piper": probe_piper, "espeak": probe_espeak, "edge": probe_edge, "elevenlabs": probe_elevenlabs}


# ---------------- router
def route(task: str) -> dict:
    """task: offline | quality | fast | clone | draft | kahani"""
    want = {
        "offline": lambda e: e["offline"] and not e["key"],
        "quality": lambda e: e["quality"] >= 0.85,
        "fast": lambda e: e["speed"] >= 0.9,
        "clone": lambda e: e["clone"],
        "draft": lambda e: e["offline"] and e["speed"] >= 0.9,
        "kahani": lambda e: e["offline"] and e["hindi"],
    }.get(task, lambda e: True)
    cands = [(n, e) for n, e in REGISTRY.items() if want(e)]
    cands.sort(key=lambda kv: -kv[1]["quality"])
    return {"task": task, "order": [n for n, _ in cands],
            "best": cands[0][0] if cands else None,
            "why": REGISTRY[cands[0][0]]["note"] if cands else "koi nahi"}


# ---------------- agent bus
def bus_send(frm: str, to: str, kind: str, payload: dict) -> dict:
    msg = {"ts": round(time.time(), 3), "from": frm, "to": to, "kind": kind, "payload": payload}
    BUS_FILE.parent.mkdir(parents=True, exist_ok=True)
    with BUS_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(msg, ensure_ascii=False) + "\n")
    return msg


def bus_demo() -> list[dict]:
    """4 agents ek doosre se baat karte hain — real handoff ke saath."""
    msgs = []
    msgs.append(bus_send("router", "piper", "render_request", {"text": "नमस्ते", "why": "offline kahani"}))
    msgs.append(bus_send("piper", "router", "render_reply", {"ok": True, "wav": "probe-piper.wav", "sr": SR}))
    msgs.append(bus_send("router", "edge", "quality_request", {"text": "नमस्ते", "why": "zyada natural"}))
    msgs.append(bus_send("edge", "elevenlabs", "handoff", {"reason": "internet block", "text": "नमस्ते"}))
    msgs.append(bus_send("elevenlabs", "router", "handoff_reply", {"ok": False, "reason": "key nahi"}))
    msgs.append(bus_send("router", "piper", "final", {"engine": "piper", "fallback_used": 2}))
    return msgs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--route", default="")
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    tmp = ROOT / "work"; tmp.mkdir(exist_ok=True)
    out = {}
    if a.probe:
        res = {}
        for name, fn in PROBES.items():
            ok, detail = fn(tmp)
            res[name] = {"ok": ok, "detail": detail, **REGISTRY[name]}
        out["probe"] = res
        out["working"] = [n for n, r in res.items() if r["ok"]]
        if not a.json:
            for n, r in res.items():
                print(f"{'✅' if r['ok'] else '❌'} {n:12s} {r['kind']:16s} {r['detail']}")
            print("\nchal rahe:", ", ".join(out["working"]) or "koi nahi")
    if a.route:
        out["route"] = route(a.route)
        if not a.json:
            r = out["route"]
            print(f"task={r['task']} → best={r['best']} ({r['why']}) | order={r['order']}")
    if a.demo:
        out["demo"] = bus_demo()
        if not a.json:
            for m in out["demo"]:
                print(f"  {m['from']:10s} → {m['to']:10s} {m['kind']:15s} {json.dumps(m['payload'], ensure_ascii=False)[:60]}")
            print(f"\nbus file: {BUS_FILE}")
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0

# ================ v2 API (30 Dec 2026) ================
# capability registry -> plan -> run (retry + ledger) -> bus messages -> sudhaar report
import concurrent.futures as _cf
import re as _re
from collections import Counter
from dataclasses import asdict, dataclass, field

BUS = ROOT / "knowledge" / "engine-bus"
CORE_ENGINES = ["edge", "elevenlabs", "piper", "espeak"]


def registry_path() -> Path:
    return BUS / "engines.json"


@dataclass
class Capability:
    name: str
    emotions: list = field(default_factory=lambda: ["neutral"])
    speed: float = 1.0
    cost: float = 0.0
    offline: bool = False
    healthy: bool = True
    note: str = ""


@dataclass
class Part:
    character: str
    emotion: str
    text: str
    engine: str = ""


def _bus() -> Path:
    BUS.mkdir(parents=True, exist_ok=True)
    return BUS


def _load() -> dict:
    p = registry_path()
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def _save(d: dict) -> None:
    p = registry_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def register(cap: Capability) -> Capability:
    d = _load()
    d[cap.name] = asdict(cap)
    _save(d)
    return cap


def engines() -> list:
    return [Capability(**v) for v in _load().values()]


def status() -> dict:
    caps = engines()
    return {"engines": len(caps), "list": [asdict(c) for c in caps]}


_DEFAULTS = [
    Capability("edge", ["neutral", "khushi", "dukh", "gussa", "vismay", "pyaar"], 1.0, 0.2, False),
    Capability("elevenlabs", ["neutral", "khushi", "dukh", "gussa", "vismay", "pyaar", "rona"],
               0.9, 1.0, False),
    Capability("piper", ["neutral"], 2.0, 0.0, True),
    Capability("espeak", ["neutral"], 3.0, 0.0, True),
    Capability("sarvam", ["neutral", "khushi", "dukh", "gussa", "vismay", "pyaar"], 1.1, 0.3, False,
               note="paanchva saathi (core nahi)"),
]


def ensure_defaults() -> list:
    """Registry khali ho to 5 default engine (4 core + sarvam) daalo. Idempotent."""
    d = _load()
    if not d:
        for c in _DEFAULTS:
            d[c.name] = asdict(c)
        _save(d)
    return engines()


# ---------------- script -> parts
_EMO_WORDS = {
    "dukh": ["दुख", "तकलीफ", "दर्द", "उदास", "रोना", "आँसू", "रोती", "रोने"],
    "gussa": ["गुस्सा", "क्रोध", "नाराज़", "चिल्ला", "चुप रहो"],
    "khushi": ["खुश", "हँस", "हंस", "आनंद", "मज़ा"],
    "vismay": ["वाह", "अरे", "आश्चर्य", "हैरान"],
    "pyaar": ["प्यार", "प्यारी", "बेटा", "माँ"],
}


def _detect_emotion(text: str) -> str:
    for emo, words in _EMO_WORDS.items():
        for w in words:
            if w in text:
                return emo
    return "neutral"


def _split_long(text: str, max_chars: int) -> list:
    text = text.strip()
    if len(text) <= max_chars:
        return [text] if text else []
    chunks, cur = [], ""
    for piece in _re.split(r"(?<=।)\s*", text):
        if not piece.strip():
            continue
        if len(cur) + len(piece) <= max_chars:
            cur = (cur + " " + piece).strip()
        else:
            if cur:
                chunks.append(cur)
            while len(piece) > max_chars:
                chunks.append(piece[:max_chars].strip())
                piece = piece[max_chars:]
            cur = piece.strip()
    if cur:
        chunks.append(cur)
    return chunks


def split_script(text: str, max_chars: int = 200) -> list:
    """script -> [Part(character, emotion, text)]. Tag: 'किरदार [dukh]: ...' ya '[gussa] ...'."""
    parts = []
    for raw in str(text).splitlines():
        line = raw.strip()
        if not line:
            continue
        ch, emo, body = "sutradhar", "", line
        if "]:" in line:
            left, body = line.split("]:", 1)
            if "[" in left:
                ch, emo = left.split("[", 1)
            else:
                ch = left
        elif line.startswith("[") and "]" in line:
            emo, body = line[1:line.index("]")], line[line.index("]") + 1:].lstrip(": ")
        elif ":" in line:
            left, body = line.split(":", 1)
            if 0 < len(left.strip()) <= 24:
                ch = left.strip()
        ch = (ch or "sutradhar").strip()
        emo = (emo or "").strip() or _detect_emotion(body)
        for piece in _split_long(body, max_chars):
            parts.append(Part(character=ch, emotion=emo, text=piece))
    return parts


def _pick_engine(emo: str, caps: list, preferred: str = "") -> str:
    if preferred and any(c.name == preferred and emo in c.emotions for c in caps):
        return preferred
    ok = [c for c in caps if emo in c.emotions]
    if not ok:
        ok = [c for c in caps if "neutral" in c.emotions] or list(caps)
    ok.sort(key=lambda c: (c.cost, -c.speed))
    return ok[0].name if ok else ""


def plan(text: str, caps: list) -> list:
    """Har part ko engine do: ek kirdaar = ek awaaz (engine), bhav ke hisaab se."""
    parts = split_script(text)
    voice = {}
    for p in parts:
        eng = _pick_engine(p.emotion, caps, voice.get(p.character, ""))
        p.engine = eng
        voice.setdefault(p.character, eng)
    return parts


# ---------------- ledger (galti + fix)
def _ledger() -> Path:
    return _bus() / "errors.jsonl"


def _log(row: dict) -> None:
    with _ledger().open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def sudhaar_report() -> dict:
    rows = []
    if _ledger().exists():
        for line in _ledger().read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.strip():
                try:
                    rows.append(json.loads(line))
                except Exception:
                    continue
    errs = [r for r in rows if r.get("kind") == "error"]
    fixes = [r for r in rows if r.get("kind") == "fix"]
    return {"total": len(rows), "total_errors": len(errs),
            "by_engine": dict(Counter(e.get("engine", "?") for e in errs)),
            "fixed_by": dict(Counter(f.get("fixed_by", "?") for f in fixes))}


# ---------------- run
def run(text: str, out_dir: str, renderer=None, caps=None, workers: int = 1,
        live: bool = False) -> dict:
    """plan -> render (retry next engine) -> manifest.json."""
    caps = caps or ensure_defaults()
    parts = plan(text, caps)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    names = [c.name for c in caps]

    def one(i_part):
        i, p = i_part
        path = str(out / f"part_{i:03d}.wav")
        order = [p.engine] + [n for n in names if n != p.engine]
        failed_eng = None
        for eng in order:
            try:
                if live:
                    from tools import engine_router as er
                    ok, errs = er.render_line(p.text, p.character, path, eng, order[1:])
                    ok = bool(ok)
                else:
                    if renderer is None:
                        raise RuntimeError("renderer nahi diya")
                    ok = bool(renderer(eng, p, path))
            except Exception as exc:  # galti ledger me
                ok = False
                _log({"kind": "error", "engine": eng, "error": f"{type(exc).__name__}: {exc}",
                      "character": p.character, "ts": round(time.time(), 3)})
                failed_eng = failed_eng or eng
                continue
            if ok:
                if failed_eng:
                    _log({"kind": "fix", "engine": failed_eng, "fixed_by": eng,
                          "character": p.character, "ts": round(time.time(), 3)})
                return {"ok": True, "character": p.character, "emotion": p.emotion,
                        "text": p.text, "engine": eng, "path": path}
            _log({"kind": "error", "engine": eng, "error": "renderer False",
                  "character": p.character, "ts": round(time.time(), 3)})
            failed_eng = failed_eng or eng
        return {"ok": False, "character": p.character, "emotion": p.emotion,
                "text": p.text, "engine": p.engine, "path": path}

    with _cf.ThreadPoolExecutor(max_workers=max(1, int(workers))) as ex:
        res = list(ex.map(one, list(enumerate(parts))))

    done = sum(1 for r in res if r["ok"])
    manifest = {"done": done, "failed": len(res) - done, "parts": res}
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1),
                                        encoding="utf-8")
    return {"done": done, "failed": len(res) - done, "workers": workers, "parts": len(res)}


# ---------------- bus messages (agents apas me)
def _msgs() -> Path:
    return _bus() / "messages.jsonl"


def send(frm: str, to: str, kind: str, payload: dict) -> dict:
    msg = {"ts": round(time.time(), 3), "from": frm, "to": to, "kind": kind, "payload": payload}
    with _msgs().open("a", encoding="utf-8") as f:
        f.write(json.dumps(msg, ensure_ascii=False) + "\n")
    return msg


def inbox(name: str) -> list:
    if not _msgs().exists():
        return []
    out = []
    for line in _msgs().read_text(encoding="utf-8", errors="ignore").splitlines():
        if line.strip():
            try:
                m = json.loads(line)
            except Exception:
                continue
            if m.get("to") == name:
                out.append(m)
    return out


def broadcast(frm: str, kind: str, payload: dict) -> list:
    names = [c.name for c in engines()] or list(CORE_ENGINES)
    return [send(frm, n, kind, payload) for n in names if n != frm]


def heartbeat(name: str, healthy: bool = True, note: str = "") -> dict:
    d = _load()
    if name not in d:
        d[name] = asdict(Capability(name=name))
    d[name]["healthy"] = bool(healthy)
    if note:
        d[name]["note"] = note
    _save(d)
    return d[name]


if __name__ == "__main__":
    raise SystemExit(main())
