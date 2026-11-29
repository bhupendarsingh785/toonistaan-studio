#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
JARVIS for Termux  -  a private, phone-only personal assistant.
Version 1.0

Kya karta hai:
  - Aapki aawaz sunta hai (Termux:API speech-to-text) ya seedha audio Gemini ko bhejta hai.
  - Jawab Gemini se laata hai aur phone se bolwata hai (termux-tts-speak).
  - Phone control karta hai: battery, torch, volume, app kholna, notification,
    vibrate, clipboard, location, photo, URL kholna, SMS/call (confirm ke baad).
  - Yaad rakhta hai: ~/.jarvis/memory.json (sirf aapke phone me, local).

Privacy:
  - API key ~/.jarvis/key.txt me, chmod 600.
  - Koi telemetry, koi server, koi cloud storage nahi. Sirf jo aap bolte ho wahi
    Gemini API tak jaata hai. Baaki sab phone ke andar.
  - Poora code ek hi file me hai, aap khud padh aur badal sakte ho.

Chalane se pehle:  bash setup.sh   (ek hi baar)
Phir:              python jarvis.py

Zero pip dependency - sirf Python standard library + Termux:API.
"""

import base64
import glob
import hashlib
import json
import os
import platform
import random
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import wave
from datetime import datetime

VERSION = "1.0"
HOME = os.path.expanduser("~")
JARVIS_DIR = os.path.join(HOME, ".jarvis")
CONFIG_PATH = os.path.join(JARVIS_DIR, "config.json")
MEMORY_PATH = os.path.join(JARVIS_DIR, "memory.json")
KEY_PATH = os.path.join(JARVIS_DIR, "key.txt")
LOG_PATH = os.path.join(JARVIS_DIR, "jarvis.log")
LLAMA_LOG = os.path.join(JARVIS_DIR, "llama.log")
AUDIO_PATH = os.path.join(JARVIS_DIR, "mic.m4a")
API_ROOT = "https://generativelanguage.googleapis.com/v1beta"
UA = "JarvisTermux/1.0 (Android; Termux)"
_WORD = re.compile(r"[a-zA-Z\u0900-\u097F]+|\d+")

DEFAULT_CONFIG = {
    "name": "Jarvis",
    "user_name": "Boss",
    "language": "hinglish",      # hinglish | hi | en
    "engine": "stt",             # stt (sasta, tez) | audio (Gemini ko aawaz bhejta hai)
    "listen_seconds": 8,
    "voice_lang": "hi-IN",
    "tts": "gemini",             # gemini (emotional) | phone (robotic, fast) | auto
    "tts_style": "a real human woman speaking naturally, not a text-to-speech engine. Sweet, warm, clear Hindi/Hinglish pronunciation with slight breath, natural intonation and a soft smile in the voice. Speak Hindi/Hinglish with correct, crisp pronunciation and a gentle smile in the voice. Natural emotion and small pauses at commas, moderate speed, never flat or robotic. Every word should be clearly understandable.",
    "gemini_voice": "Kore",      # Kore, Aoede, Leda, Zephyr (female-ish)
    "tts_model": "gemini-2.5-flash-preview-tts",
    "voice_pitch": 1.12,         # phone TTS ki awaaz thodi patli (ladki jaisi)
    "tts_rate": 0.95,
    "model": "",                 # khaali = auto (sabse achha flash model khud chunega)
    "providers": "gemini,groq,openrouter,local",   # is order me try karega
    "groq_model": "llama-3.3-70b-versatile",
    "openrouter_model": "meta-llama/llama-3.3-70b-instruct:free",
    "provider_timeout": 10,
    "turn_budget": 12,
    "auto_brain": True,          # khud decide kare kaunsa dimaag
    "race": True,                # saare providers ek saath (jo pehle aaye)
    "race_timeout": 7,
    "ui_timeout": 22,
    "local_timeout": 15,            # browser ko is second ke andar jawab ya saaf message
    "speed": "balanced",         # fast | balanced | quality
    "brain": "gemini",           # gemini | local  (local = phone me hi model, zero internet, zero paisa)
    "local_model": "",          # khaali = <folder>/models/model.gguf
    "llama_port": 8090,          # llama-server ka port (panel 8080 par rehta hai)
    "n_ctx": 4096,
    "data_dir": "~/jarvis/data", # aapka data yahan rakho - .txt .md .csv .json .srt .pdf
    "rag_top": 4,                # ek jawab me data ke kitne hisse padhe
    "stt_lang": "hi",            # sunne ki bhasha (hi = Hindi/Hinglish, en = English)
    "human_touch": True,
    "pauses": False,              # ek hi baar me bolo (chop-chop nahi)         # insan jaisa touch (hansi, hmm, saans)
    "behaviour": {"relation": "boss", "age": "jawan", "place": "ghar", "laugh": True, "backchannel": True},
    "human_touch": True,
    "behaviour": {"relation": "boss", "age": "jawan", "place": "ghar", "laugh": True, "backchannel": True},
    "auto_collect": True,        # jawab na mile to khud web se data laaye
    "wake_word": "jarvis",       # sirf is shabd ke saath jawab de (khaali = har baat)
    "auto_loop": False,          # True = Enter dabane ki zarurat nahi, lagataar sunta rahe
    "speak_actions": True,       # action ka result bolkar bataye
    "max_history": 8,            # kitni purani baatein prompt me jaayein
    "confirm_risky": True,       # SMS/call se pehle poochhe
    "briefing": True,            # shuru hote hi chhoti briefing
    "adb_serial": "",            # setup_adb.sh ke baad khud bhar jata hai
}

# ----------------------------------------------------------------------------
# Chhote helpers
# ----------------------------------------------------------------------------

STUB = False  # --selftest ke liye
QUIET = {"on": False}
LAST_SPOKE = {"ok": False}   # --serve mode me terminal audio band


def ensure_dirs():
    os.makedirs(JARVIS_DIR, exist_ok=True)
    try:
        os.chmod(JARVIS_DIR, 0o700)
    except OSError:
        pass


def log(msg):
    try:
        ensure_dirs()
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write("[%s] %s\n" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg))
    except OSError:
        pass


def read_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(default, dict) and isinstance(data, dict):
            merged = dict(default)
            merged.update(data)
            return merged
        return data
    except (OSError, ValueError):
        return json.loads(json.dumps(default))


def write_json(path, data):
    ensure_dirs()
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


SELF_LOG = os.path.join(JARVIS_DIR, "selfedit.log")
BACKUP_DIR = os.path.join(JARVIS_DIR, "backups")
SELF_PATH = os.path.abspath(__file__)


def _self_log(text):
    try:
        ensure_dirs()
        with open(SELF_LOG, "a", encoding="utf-8") as f:
            f.write("[%s] %s\n" % (datetime.now().strftime("%Y-%m-%d %H:%M"), text))
    except OSError:
        pass


def self_backup():
    ensure_dirs()
    os.makedirs(BACKUP_DIR, exist_ok=True)
    dst = os.path.join(BACKUP_DIR, "jarvis-%s.py" % datetime.now().strftime("%Y%m%d-%H%M%S"))
    shutil.copyfile(SELF_PATH, dst)
    return dst


def self_restore(path=""):
    if not os.path.isdir(BACKUP_DIR):
        return "Koi backup nahi hai"
    backups = sorted(glob.glob(os.path.join(BACKUP_DIR, "jarvis-*.py")))
    if not backups:
        return "Koi backup nahi hai"
    src = path or backups[-1]
    if not os.path.exists(src):
        return "Backup nahi mila: %s" % src
    shutil.copyfile(src, SELF_PATH)
    _self_log("restored from %s" % src)
    return "Wapas restore kar diya: %s" % os.path.basename(src)


def self_verify(full=None):
    """(ok, message) - naya code chalega ya nahi. Default: fast (compile+import)."""
    if full is None:
        full = os.environ.get("JARVIS_SAFE") == "1"
    try:
        with open(SELF_PATH, "r", encoding="utf-8") as f:
            src = f.read()
        compile(src, SELF_PATH, "exec")
    except SyntaxError as exc:
        return False, "syntax error line %s: %s" % (exc.lineno, exc.msg)
    except OSError as exc:
        return False, "file padhi nahi: %s" % exc
    # fast check: file import ho rahi hai?
    try:
        proc = subprocess.run([sys.executable, "-c",
                               "import importlib.util,sys;"
                               "spec=importlib.util.spec_from_file_location('j',%r);"
                               "m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)"
                               % SELF_PATH],
                              capture_output=True, text=True, timeout=60)
        if proc.returncode != 0:
            return False, "import fail: %s" % ((proc.stderr or "")[-250:])
    except Exception as exc:
        return False, "import check fail: %s" % exc
    if not full:
        return True, "ok (fast check)"
    try:
        proc = subprocess.run([sys.executable, SELF_PATH, "--selftest"],
                              capture_output=True, text=True, timeout=240)
        if proc.returncode != 0:
            out = (proc.stdout or "") + (proc.stderr or "")
            return False, "selftest fail: %s" % out.strip()[-300:]
    except Exception as exc:
        return False, "selftest chala nahi: %s" % exc
    return True, "ok"


def self_apply(edits, reason="", confirm=True):
    """Safe self-modify: backup -> apply -> compile+selftest -> fail par rollback."""
    try:
        with open(SELF_PATH, "r", encoding="utf-8") as f:
            src = f.read()
    except OSError as exc:
        return False, "apni file padhi nahi: %s" % exc
    new = src
    done = []
    for e in (edits or [])[:8]:
        if not isinstance(e, dict):
            continue
        old = str(e.get("old", ""))
        rep = str(e.get("new", ""))
        if not old:
            return False, "edit me 'old' khaali hai"
        count = new.count(old)
        if count == 0:
            return False, "ye code apni file me nahi mila: %r" % old[:70]
        if count > 1:
            return False, "ye code %d jagah hai, unique nahi: %r" % (count, old[:70])
        new = new.replace(old, rep, 1)
        done.append(old.strip().splitlines()[0][:60])
    if new == src:
        return False, "koi badlav nahi mila"
    if confirm and not STUB:
        print("  %d badlav:" % len(done))
        for d in done:
            print("    - %s" % d)
        try:
            ans = input("  Ye code change karun? (y/n) > ").strip().lower()
        except EOFError:
            ans = "n"
        if not ans.startswith("y"):
            return False, "aapne cancel kar diya"
    bak = self_backup()
    try:
        with open(SELF_PATH, "w", encoding="utf-8") as f:
            f.write(new)
        ok, msg = self_verify()
        if not ok:
            shutil.copyfile(bak, SELF_PATH)
            _self_log("rollback: %s | reason=%s" % (msg, reason))
            return False, "naya code fail hua (%s) - purana wapas laga diya" % msg
    except OSError as exc:
        try:
            shutil.copyfile(bak, SELF_PATH)
        except OSError:
            pass
        return False, "likhne me dikkat: %s" % exc
    _self_log("applied: %s | %s" % (reason, "; ".join(done)))
    try:
        brain_add("lessons", "khud ko badla: %s" % reason[:120])
        brain_add("skills", "; ".join(done)[:150])
    except Exception:
        pass
    return True, "Code update ho gaya (backup: %s)" % os.path.basename(bak)


def _has_arabic(text):
    return any("\u0600" <= ch <= "\u06FF" for ch in (text or ""))


def groq_transcribe(wav_bytes, key, cfg=None, lang=None):
    """Groq Whisper se audio -> text. (text, err)"""
    if not wav_bytes or not key:
        return "", "audio/key nahi"
    cfg = cfg or {}
    lang = lang if lang is not None else (cfg.get("stt_lang") or "hi")
    model = cfg.get("stt_model") or "whisper-large-v3"
    boundary = "----jarvisboundary7x"
    parts = []

    def field(name, value):
        parts.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n"
                      % (boundary, name, value)).encode("utf-8"))

    parts.append(("--%s\r\nContent-Disposition: form-data; name=\"file\"; filename=\"a.wav\"\r\n"
                  "Content-Type: audio/wav\r\n\r\n" % boundary).encode("utf-8"))
    parts.append(wav_bytes)
    parts.append(b"\r\n")
    field("model", model)
    field("response_format", "json")
    field("temperature", "0")
    if lang:
        field("language", lang)
    field("prompt", "Hinglish baat-cheet. Hindi aur English mila hua. "
                    "Example: haan boss, main sun rahi hoon. Kal subah 6 baje uthna hai. "
                    "Naam aur English shabd jaisa bola gaya waisa hi likho.")
    parts.append(("--%s--\r\n" % boundary).encode("utf-8"))
    body = b"".join(parts)
    req = urllib.request.Request("https://api.groq.com/openai/v1/audio/transcriptions",
                                 data=body, method="POST",
                                 headers={"Authorization": "Bearer %s" % key,
                                          "Content-Type": "multipart/form-data; boundary=%s" % boundary,
                                          "User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            data = json.loads(resp.read().decode("utf-8", "ignore"))
        txt = (data.get("text") or "").strip()
        if _has_arabic(txt) and lang != "ur":
            log("stt urdu script aaya - dobara hindi me")
            txt2, err2 = groq_transcribe(wav_bytes, key, cfg, lang="hi")
            if txt2 and not _has_arabic(txt2):
                return txt2, ""
        return txt, ""
    except urllib.error.HTTPError as exc:
        msg = ""
        try:
            msg = exc.read().decode("utf-8", "ignore")[:150]
        except Exception:
            pass
        log("groq stt fail: HTTP %s %s" % (exc.code, msg))
        return "", "HTTP %s" % exc.code
    except Exception as exc:
        log("groq stt fail: %s" % exc)
        return "", str(exc)[:60]


def web_fallback(query, cfg=None):
    """Koi API na chale to open web se seedha jawab. (text, sources)"""
    try:
        hits = ddg_search(query, limit=4) or wiki_search(query) or wiki_search(query, "hi")
    except Exception as exc:
        log("web fallback search fail: %s" % exc)
        hits = []
    if not hits:
        return "", []
    words = [w.lower() for w in _WORD.findall(query or "") if len(w) > 3]
    junk = ("main page", "create account", "log in", "donate", "random article",
            "privacy policy", "cookie", "jump to", "navigation", "subscribe",
            "sign in", "advertisement", "all rights reserved", "retrieved from")
    pieces, used = [], []
    for h in hits[:3]:
        page = fetch_page(h["url"], 8000)
        if not page:
            continue
        sentences = [x.strip() for x in re.split(r"(?<=[.!?])\s+", page)]
        good = [x for x in sentences
                if 50 < len(x) < 320 and not any(j in x.lower() for j in junk)]
        if not good:
            continue
        scored = sorted(good, key=lambda x: -sum(1 for w in words if w in x.lower()))
        take = [x for x in scored[:2] if sum(1 for w in words if w in x.lower()) > 0] or scored[:1]
        if take:
            pieces.append(" ".join(take))
            used.append(h)
        if len(used) >= 2:
            break
    if not pieces:
        return "", used
    return " ".join(pieces).strip()[:700], used


def ask_text(cfg, key, system, user, max_tokens=1200):
    """Kisi bhi provider se seedha text (JSON edits ke liye)."""
    order = [x.strip() for x in str(cfg.get("providers", "gemini,groq,openrouter")).split(",") if x.strip()]
    for prov in order:
        try:
            if prov == "gemini" and key:
                payload = {"contents": [{"role": "user", "parts": [{"text": user}]}],
                           "systemInstruction": {"parts": [{"text": system}]},
                           "generationConfig": {"temperature": 0.2, "maxOutputTokens": max_tokens,
                                                "responseMimeType": "application/json"}}
                resp = api_call("/models/%s:generateContent" % pick_model(key, cfg), payload, key=key, timeout=120)
                if "_error" not in resp:
                    txt = model_text(resp)
                    if txt:
                        return txt
            elif prov in OPENAI_COMPAT:
                pkey = load_provider_key(prov)
                if not pkey:
                    continue
                msgs = [{"role": "system", "content": system}, {"role": "user", "content": user}]
                txt = openai_chat(prov, msgs, cfg, pkey, timeout=90)
                if txt:
                    return txt
        except Exception as exc:
            log("ask_text %s fail: %s" % (prov, exc))
    return ""


def code_context(needle, lines_around=45):
    """Request se milta-julta code hissa nikaalo, taaki model exact old-string de sake."""
    try:
        with open(SELF_PATH, "r", encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return ""
    words = [w.lower() for w in _WORD.findall(needle or "") if len(w) > 3]
    best, best_hit = 0, 0
    for i in range(len(lines)):
        window = " ".join(lines[i:i + lines_around]).lower()
        hit = sum(1 for w in words if w in window)
        if hit > best_hit:
            best, best_hit = i, hit
    start = max(0, best - 5)
    chunk = lines[start:start + lines_around * 2]
    return "\n".join(chunk)


SELF_SYSTEM = """You edit a single Python file (jarvis.py) that runs a phone assistant.
You must answer ONLY with JSON:
{"note": "short Hinglish note", "edits": [{"old": "<exact existing code>", "new": "<replacement>"}]}
Rules:
- "old" must be copied EXACTLY from the file, character for character, and must appear only once.
- Keep edits small. Do not rewrite the whole file.
- Valid Python 3 only. No new pip dependencies (standard library only).
- Do not remove safety checks, key handling, backups or the selftest.
- If you cannot do it safely, return {"note": "nahi ho sakta kyunki ...", "edits": []}.
"""


PENDING_EDIT = {"edits": [], "reason": "", "preview": ""}


def self_prepare(request, cfg, key, use_research=True):
    """Model se edits maango (apply nahi). Browser me preview dikhane ke liye.
    (ok, note, pending_dict)"""
    ctx = code_context(request)
    if not ctx:
        return False, "apni file padhi nahi ja saki", {}
    sources = ""
    if use_research and len(request) > 18 and cfg.get("self_research", True):
        try:
            ans, used = research(request, cfg, key, sources_n=2)
            if used:
                sources = "\n\nRESEARCH (in sources se seekho, par code khud likho):\n" + \
                          "\n".join("[%d] %s - %s" % (i + 1, h.get("title", "")[:60], h.get("url", ""))
                                    for i, h in enumerate(used[:2]))
        except Exception as exc:
            log("self research fail: %s" % exc)
    user = ("USER REQUEST: %s%s\n\nFILE KA RELEVANT HISA:\n```python\n%s\n```\n\nAb JSON do (edits)."
            % (request, sources, ctx))
    raw = ask_text(cfg, key, SELF_SYSTEM, user, max_tokens=1500)
    plan = extract_json(raw)
    if not isinstance(plan, dict):
        return False, "model ne theek JSON nahi diya", {}
    edits = [e for e in (plan.get("edits") or []) if isinstance(e, dict)]
    note = str(plan.get("note", "")).strip()
    if not edits:
        return False, (note or "model ne koi badlav nahi diya"), {}
    # pehle se check: old strings file me hain?
    try:
        with open(SELF_PATH, "r", encoding="utf-8") as f:
            src = f.read()
    except OSError as exc:
        return False, "file padhi nahi: %s" % exc, {}
    lines = []
    for e in edits[:8]:
        old = str(e.get("old", ""))
        cnt = src.count(old)
        if cnt == 0:
            return False, "model ka code file me nahi mila (dobara try karo)", {}
        if cnt > 1:
            return False, "model ka code %d jagah hai (unique nahi)" % cnt, {}
        new = str(e.get("new", ""))
        lines.append("- %s\n  -> %s" % (old.strip().splitlines()[0][:70],
                                         (new.strip().splitlines()[0][:70] or "(hata diya)")))
    preview = "%d badlav\n%s" % (len(edits), "\n".join(lines))
    pend = {"edits": edits, "reason": request, "preview": preview}
    return True, (note or "Badlav taiyar hai"), pend


def self_request(request, cfg, key, confirm=True):
    """User ki request se code khud badlo (safe)."""
    ctx = code_context(request)
    if not ctx:
        return False, "apni file padhi nahi ja saki"
    user = ("USER REQUEST: %s\n\nFILE KA RELEVANT HISA: \n```python\n%s\n```\n\n"
            "Ab JSON do (edits)." % (request, ctx))
    raw = ask_text(cfg, key, SELF_SYSTEM, user)
    plan = extract_json(raw)
    if not isinstance(plan, dict):
        return False, "model ne theek JSON nahi diya"
    edits = plan.get("edits") or []
    note = str(plan.get("note", ""))
    if not edits:
        return False, note or "model ne koi badlav nahi diya"
    ok, msg = self_apply(edits, reason=request, confirm=confirm)
    return ok, ("%s | %s" % (note, msg)).strip(" |")


BRAIN_PATH = os.path.join(JARVIS_DIR, "brain.json")
BRAIN_DEFAULT = {"facts": [], "style": [], "lessons": [], "skills": [], "stats": {},
                 "updated": ""}


def load_brain():
    b = read_json(BRAIN_PATH, BRAIN_DEFAULT)
    for k in ("facts", "style", "lessons", "skills"):
        if not isinstance(b.get(k), list):
            b[k] = []
    if not isinstance(b.get("stats"), dict):
        b["stats"] = {}
    return b


def save_brain(b):
    b["updated"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    for k in ("facts", "style", "lessons", "skills"):
        b[k] = b[k][-300:]
    write_json(BRAIN_PATH, b)


def brain_add(kind, text, limit=300):
    text = str(text).strip()
    if not text or len(text) < 3:
        return
    b = load_brain()
    lst = b.setdefault(kind, [])
    if text in lst:
        lst.remove(text)
    lst.append(text[:limit])
    b[kind] = lst[-300:]
    save_brain(b)


def learn_from_turn(user_text, reply, cfg):
    """Har baat se seekho - rules based, fast (koi API call nahi)."""
    t = (user_text or "").lower()
    ut = (user_text or "").strip()
    got = []
    for pat in (r"(?:yaad rakho|remember)[:\s]+(.{3,140})",):
        m = re.search(pat, ut, re.I)
        if m:
            got.append(("facts", m.group(1).strip()))
    for pat in (r"(?:hamesha|always|aage se|future me)[:\s]+(.{4,140})",
                r"(?:aisa bolo|aise bolo|aise jawab do|tone)[:\s]+(.{4,140})"):
        m = re.search(pat, ut, re.I)
        if m:
            got.append(("style", m.group(1).strip()))
    m = re.search(r"mera naam ([A-Za-z\u0900-\u097F ]{2,30})", ut, re.I)
    if m:
        got.append(("facts", "user ka naam %s hai" % m.group(1).strip()))
    if any(w in t for w in ("galat", "galti", "wrong")):
        got.append(("lessons", "user ne bataya galat tha: %s" % ut[:100]))
    if reply and len(reply) < 400:
        b = load_brain()
        b["stats"]["turns"] = int(b["stats"].get("turns", 0)) + 1
        save_brain(b)
    for kind, txt in got:
        brain_add(kind, txt)


def vault_summary(cfg, max_files=25):
    """Vault me kya hai - chhota summary prompt aur jawab ke liye."""
    try:
        chunks, nfiles, _cached = build_index(cfg)
    except Exception:
        return "Vault padha nahi ja saka"
    if not nfiles:
        return "Vault khaali hai (koi data nahi)"
    names = []
    for c in chunks:
        n = c.get("file", "")
        if n and n not in names:
            names.append(n)
    extra = len(names) - max_files
    txt = "Vault: %d file, %d hisse. Files: %s" % (
        nfiles, len(chunks), ", ".join(names[:max_files]))
    if extra > 0:
        txt += " ... (+%d aur)" % extra
    return txt


def t_vault_info(a):
    cfg = load_config()
    b = load_brain()
    parts = [vault_summary(cfg, max_files=40)]
    parts.append("Dimaag: %d yaadein, %d style, %d sabak, %d turn" % (
        len(b["facts"]), len(b["style"]), len(b["lessons"]), int(b["stats"].get("turns", 0))))
    return " | ".join(parts)


def brain_summary(cfg, max_chars=700):
    """Prompt ke liye chhota summary - fast rakhne ke liye."""
    b = load_brain()
    parts = []
    if b["facts"]:
        parts.append("Yaadein: " + "; ".join(b["facts"][-12:]))
    if b["style"]:
        parts.append("Style: " + "; ".join(b["style"][-6:]))
    if b["lessons"]:
        parts.append("Sabak: " + "; ".join(b["lessons"][-5:]))
    if b["skills"]:
        parts.append("Skills: " + "; ".join(b["skills"][-6:]))
    txt = "\n".join(parts)
    return txt[-max_chars:] if len(txt) > max_chars else txt


def gh_brain_sync(cfg, direction="push"):
    """GitHub ko personal database banao: brain.json wahan rakho. (ok, msg)"""
    tok = gh_token()
    if not tok:
        return False, "GitHub token nahi (python jarvis.py --setkey github)"
    repo = cfg.get("brain_repo") or "bhupendarsingh785/toonistaan-studio"
    path = cfg.get("brain_path") or "jarvis-kit/brain/brain.json"
    url = "/repos/%s/contents/%s" % (repo, path)
    if direction == "pull":
        data, err = gh_api(url, token=tok)
        if not data or "content" not in data:
            return False, "remote brain nahi mila: %s" % (err or "khaali")
        try:
            raw = base64.b64decode(data["content"]).decode("utf-8", "ignore")
            remote = json.loads(raw)
        except Exception as exc:
            return False, "remote brain padha nahi: %s" % exc
        local = load_brain()
        for k in ("facts", "style", "lessons", "skills"):
            merged = list(dict.fromkeys((remote.get(k) or []) + (local.get(k) or [])))
            local[k] = merged[-300:]
        save_brain(local)
        return True, "GitHub se brain mila (%d facts, %d sabak)" % (len(local["facts"]), len(local["lessons"]))
    # push
    b = load_brain()
    content = base64.b64encode(json.dumps(b, ensure_ascii=False, indent=1).encode("utf-8")).decode()
    body = {"message": "brain sync %s" % datetime.now().strftime("%Y-%m-%d %H:%M"), "content": content}
    data, err = gh_api(url, "GET", None, tok)
    if data and data.get("sha"):
        body["sha"] = data["sha"]
    res, err2 = gh_api(url, "PUT", body, tok)
    if not res:
        return False, "push fail: %s" % (err2 or err)
    return True, "brain GitHub par save (%d facts, %d style, %d sabak)" % (
        len(b["facts"]), len(b["style"]), len(b["lessons"]))


def load_config():
    return read_json(CONFIG_PATH, DEFAULT_CONFIG)


def save_config(cfg):
    write_json(CONFIG_PATH, cfg)


def load_memory():
    mem = read_json(MEMORY_PATH, {"facts": [], "notes": [], "history": []})
    for k in ("facts", "notes", "history"):
        if not isinstance(mem.get(k), list):
            mem[k] = []
    return mem


def save_memory(mem):
    write_json(MEMORY_PATH, mem)


def load_key():
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if key:
        return key
    try:
        with open(KEY_PATH, "r", encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def strip_markdown(text):
    """TTS ko saaf text do - koi *, #, backtick, emoji nahi."""
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"[*_`#>]+", " ", text)
    text = re.sub(r"\[(.*?)\]\((.*?)\)", r"\1", text)
    text = re.sub(r"https?://\S+", "link", text)
    text = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]", "", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


# ----------------------------------------------------------------------------
# Termux:API bridge
# ----------------------------------------------------------------------------

def have(cmd):
    return shutil.which(cmd) is not None


def termux(cmd, *args, timeout=25, stdin=None):
    """Termux:API command chalao. (ok, output) lautata hai. Shell kabhi use nahi hota."""
    if STUB:
        return True, "stub:" + " ".join([cmd] + [str(a) for a in args])
    if not have(cmd):
        return False, "missing:" + cmd
    try:
        proc = subprocess.run(
            [cmd] + [str(a) for a in args],
            capture_output=True, text=True, timeout=timeout, input=stdin,
        )
    except subprocess.TimeoutExpired:
        return False, "timeout"
    except OSError as exc:
        return False, "error:%s" % exc
    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    if proc.returncode != 0 and not out:
        return False, err or ("exit %d" % proc.returncode)
    return True, out or err


def termux_json(cmd, *args, timeout=25):
    ok, out = termux(cmd, *args, timeout=timeout)
    if not ok:
        return None, out
    try:
        return json.loads(out), ""
    except ValueError:
        return None, out[:200]


# ----------------------------------------------------------------------------
# Aawaz - sunna aur bolna
# ----------------------------------------------------------------------------

def listen_text(seconds=None):
    """Termux:API ka speech-to-text. Khaali string = kuch samajh nahi aaya."""
    ok, out = termux("termux-speech-to-text", timeout=max(20, (seconds or 8) + 15))
    if not ok:
        return ""
    return out.strip()


def record_audio(seconds):
    """Mic se audio file banao (m4a/AAC). Gemini ise seedha samajh leta hai."""
    if STUB:
        return b"stub-audio"
    if os.path.exists(AUDIO_PATH):
        try:
            os.remove(AUDIO_PATH)
        except OSError:
            pass
    ok, out = termux("termux-microphone-record", "-f", AUDIO_PATH,
                     "-l", str(int(seconds)), "-e", "aac", timeout=int(seconds) + 20)
    if not ok:
        log("record fail: %s" % out)
        return b""
    # file likhne ka thoda waqt
    for _ in range(20):
        if os.path.exists(AUDIO_PATH) and os.path.getsize(AUDIO_PATH) > 2000:
            break
        time.sleep(0.25)
    try:
        with open(AUDIO_PATH, "rb") as f:
            return f.read()
    except OSError:
        return b""


# ---------------------------------------------------------------- Hindi uchcharan
HINDI_WORDS = {
    "battery": "बैटरी", "charge": "चार्ज", "charging": "चार्जिंग", "phone": "फ़ोन",
    "jarvis": "जार्विस", "boss": "बॉस", "torch": "टॉर्च", "wifi": "वाई-फ़ाई",
    "internet": "इंटरनेट", "message": "मैसेज", "photo": "फ़ोटो", "camera": "कैमरा",
    "screen": "स्क्रीन", "volume": "वॉल्यूम", "time": "टाइम", "date": "तारीख़",
    "today": "आज", "tomorrow": "कल", "please": "प्लीज़", "sorry": "सॉरी",
    "ok": "ठीक", "okay": "ठीक", "yes": "हाँ", "no": "नहीं", "hello": "हैलो",
    "note": "नोट", "notes": "नोट्स", "app": "ऐप", "update": "अपडेट",
    "system": "सिस्टम", "data": "डेटा", "file": "फ़ाइल", "call": "कॉल",
}
HINDI_NUMS = ("शून्य एक दो तीन चार पाँच छह सात आठ नौ दस ग्यारह बारह तेरह चौदह पंद्रह "
              "सोलह सत्रह अठारह उन्नीस बीस इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस "
              "अट्ठाईस उनतीस तीस इकतीस बत्तीस तैंतीस चौंतीस पैंतीस छत्तीस सैंतीस अड़तीस "
              "उनतालीस चालीस इकतालीस बयालीस तैंतालीस चवालीस पैंतालीस छियालीस सैंतालीस "
              "अड़तालीस उनचास पचास इक्यावन बावन तिरपन चौवन पचपन छप्पन सत्तावन अट्ठावन "
              "उनसठ साठ इकसठ बासठ तिरसठ चौंसठ पैंसठ छियासठ सड़सठ अड़सठ उनहत्तर सत्तर "
              "इकहत्तर बहत्तर तिहत्तर चौहत्तर पचहत्तर छिहत्तर सतहत्तर अठहत्तर उन्नासी अस्सी "
              "इक्यासी बयासी तिरासी चौरासी पचासी छियासी सत्तासी अट्ठासी नवासी नब्बे "
              "इक्यानवे बानवे तिरानवे चौरानवे पचानवे छियानवे सत्तानवे अट्ठानवे निन्यानवे सौ").split()


def number_to_hindi(n):
    n = int(n)
    if 0 <= n < len(HINDI_NUMS):
        return HINDI_NUMS[n]
    if 100 < n < 1000:
        h, r = divmod(n, 100)
        return HINDI_NUMS[h] + " सौ" + ((" " + HINDI_NUMS[r]) if r else "")
    if n % 100000 == 0 and n < 10000000:
        return HINDI_NUMS[n // 100000] + " लाख"
    return str(n)


def hindi_speech_text(text):
    """Phone TTS ke liye: numbers Hindi me, common English shabd Devanagari me."""
    t = text or ""

    def num_repl(m):
        try:
            return number_to_hindi(int(m.group(0)))
        except Exception:
            return m.group(0)

    t = re.sub(r"\b(\d{1,5})\b", num_repl, t)
    t = t.replace("%", " प्रतिशत").replace("&", " और ")
    out = []
    for word in re.split(r"(\s+)", t):
        key = re.sub(r"[^a-zA-Z]", "", word).lower()
        out.append(HINDI_WORDS.get(key, word))
    return "".join(out)


# ---------------------------------------------------------------- Emotion + behaviour
EMOTION = {
    "happy":     {"pitch": 1.22, "rate": 1.06, "style": "khushi bhare, muskuraate hue"},
    "excited":   {"pitch": 1.28, "rate": 1.12, "style": "bahut excited, energetic"},
    "calm":      {"pitch": 1.05, "rate": 0.94, "style": "shaant, sukoon bhare"},
    "sad":       {"pitch": 0.98, "rate": 0.90, "style": "udaasi ke saath, dheeme"},
    "caring":    {"pitch": 1.12, "rate": 0.95, "style": "pyaar se, apnapan bhare"},
    "serious":   {"pitch": 1.02, "rate": 0.98, "style": "serious, seedhi baat"},
    "playful":   {"pitch": 1.25, "rate": 1.05, "style": "mazaak me, halki hansi"},
    "surprised": {"pitch": 1.30, "rate": 1.05, "style": "hairan, aashcharya bhare"},
    "neutral":   {"pitch": 1.15, "rate": 1.00, "style": "natural, dost jaisi"},
}
BEHAVIOUR_DEFAULT = {"relation": "boss", "age": "jawan", "place": "ghar",
                     "laugh": True, "backchannel": True}
LAUGHS = {"khilkhilana": "हीहीही…हीही", "thahaka": "हाहाहा…हाहा", "dheemi": "हीही…",
          "awkward": "हेहे"}
SIGHS = {"soch": "हम्म…", "thakan": "हाआ…", "hairani": "अरे!"}
PLACE_STYLE = {"ghar": {"rate": 1.0, "pitch": 1.0}, "bazaar": {"rate": 1.08, "pitch": 1.06},
               "office": {"rate": 1.0, "pitch": 0.98}, "aspataal": {"rate": 0.9, "pitch": 0.96},
               "mandir": {"rate": 0.92, "pitch": 0.97}}
RELATION_STYLE = {"boss": {"address": "Boss", "warmth": 1.0}, "dost": {"address": "", "warmth": 1.25},
                  "ustaad": {"address": "Sir", "warmth": 0.8}, "maa": {"address": "Maa", "warmth": 1.3},
                  "ajnabi": {"address": "", "warmth": 0.6}}


def pick_emotion(text, cfg=None):
    t = (text or "").lower()
    table = (("sad", ("dukh", "udaas", "bura laga", "afsos", "chali gayi")),
             ("caring", ("aaram", "dhyan", "pyaar", "khayal", "theek ho", "thak")),
             ("excited", ("wow", "arre wah", "zabardast", "shandar", "badhai")),
             ("happy", ("khush", "mazaa", "achha laga", "haha", "hansi", "sahi hai")),
             ("serious", ("dhyan se", "zaroori", "warning", "khatra", "note karo")),
             ("playful", ("mazaak", "halka", "acha ji")))
    for emo, keys in table:
        if any(k in t for k in keys):
            return emo
    return "neutral"


def behaviour_cfg(cfg):
    b = dict(BEHAVIOUR_DEFAULT)
    b.update((cfg or {}).get("behaviour") or {})
    return b


def behaviour_speech_params(emotion, cfg):
    b = behaviour_cfg(cfg)
    base = EMOTION.get(emotion or "neutral", EMOTION["neutral"])
    place = PLACE_STYLE.get(b.get("place", "ghar"), PLACE_STYLE["ghar"])
    rel = RELATION_STYLE.get(b.get("relation", "boss"), RELATION_STYLE["boss"])
    pitch = base["pitch"] * place["pitch"]
    rate = base["rate"] * place["rate"] * (1.02 if rel["warmth"] > 1.1 else 1.0)
    if b.get("age") == "bachcha":
        pitch *= 1.15
        rate *= 1.05
    elif b.get("age") == "buzurg":
        pitch *= 0.95
        rate *= 0.9
    return {"pitch": round(pitch, 2), "rate": round(rate, 2)}


def humanize(text, emotion=None, cfg=None, chance=0.45):
    """Insan jaisa touch: backchannel, hansi, saans, thehraav."""
    t = (text or "").strip()
    if not t:
        return t
    b = behaviour_cfg(cfg or {})
    emo = emotion or pick_emotion(t, cfg)
    if b.get("backchannel") and len(t) > 18 and random.random() < chance:
        bc = {"happy": "अच्छा!", "excited": "अरे वाह!", "caring": "हम्म,",
              "sad": "हम्म…", "serious": "देखिए,", "playful": "हाँ जी,"}.get(emo, "हम्म,")
        if not t.startswith(("हम्म", "अच्छा", "अरे", "हाँ", "देखिए")):
            t = bc + " " + t
    if b.get("laugh") and emo in ("happy", "playful", "excited") and random.random() < 0.35:
        style = random.choice(["dheemi", "thahaka", "khilkhilana"])
        if not any(x in t for x in LAUGHS.values()):
            t = t + " " + LAUGHS[style] + "…"
    if emo in ("sad", "caring") and random.random() < 0.25:
        t = t + " " + SIGHS["thakan"]
    elif emo == "serious" and random.random() < 0.2:
        t = t + " " + SIGHS["soch"]
    t = re.sub(r",\s+", ", … ", t, count=2)
    return re.sub(r"\s{2,}", " ", t).strip()


def speak_with_pauses(text, cfg, emotion=None):
    """File ke hisaab se thehraav: 0.35s saans, 0.7s soch - tukdon me bolna."""
    parts = [x.strip() for x in re.split(r"…|\|\.\.\.", text or "") if x.strip()]
    if len(parts) <= 1:
        return phone_speak(text, cfg, emotion)
    ok_all = True
    for i, part in enumerate(parts):
        ok = phone_speak(part, cfg, emotion)
        ok_all = ok_all and ok
        if i < len(parts) - 1:
            gap = 0.7 if part.rstrip().endswith(("?", "؟")) else 0.35
            time.sleep(gap)
    return ok_all


def phone_speak(text, cfg, emotion=None):
    """Phone ka TTS - female-ish pitch. Free, offline."""
    params = behaviour_speech_params(emotion, cfg)
    pitch = str(cfg.get("voice_pitch", params["pitch"]))
    rate = str(cfg.get("tts_rate", 0.98))
    rate = "%.2f" % (float(rate) * params["rate"])
    lang = str(cfg.get("voice_lang", "hi-IN"))
    text = hindi_speech_text(text)
    for args in (["-l", lang, "-p", pitch, "-r", rate, "-v", "female", text],
                 ["-l", lang, "-p", pitch, "-r", rate, text],
                 ["-l", lang, text]):
        ok, out = termux("termux-tts-speak", *args, timeout=180)
        if ok:
            return True
    log("phone tts fail: %s" % out)
    return False


def gemini_tts(text, cfg, key, emotion=None):
    """Gemini ka expressive voice - emotions ke saath. (path, error)"""
    ensure_dirs()
    voice = cfg.get("gemini_voice", "Kore")
    model = cfg.get("tts_model", "gemini-2.5-flash-preview-tts")
    style = cfg.get("tts_style") or "warm, friendly, smiling, expressive"
    if emotion:
        style += ", bhaav: " + EMOTION.get(emotion, {}).get("style", "")
    prompt = ("Speak the following line like a real person, not a text-to-speech engine. "
              "Style: %s. Use real emotion, a smile in the voice, small natural pauses at commas, "
              "and vary the pitch like a human conversation. Language: Hindi/Hinglish. "
              "Say only this line:\n%s" % (style, text))
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}},
        },
    }
    resp = api_call("/models/%s:generateContent" % model, payload, key=key, timeout=120)
    if "_error" in resp:
        return None, "%s %s" % (resp["_error"], str(resp.get("_body", ""))[:120])
    b64 = ""
    try:
        part = resp["candidates"][0]["content"]["parts"][0]
        b64 = (part.get("inlineData") or part.get("inline_data") or {}).get("data", "")
    except (KeyError, IndexError, TypeError):
        pass
    if not b64:
        return None, "audio nahi mila"
    try:
        raw = base64.b64decode(b64)
    except Exception as exc:
        return None, "decode fail: %s" % exc
    path = os.path.join(JARVIS_DIR, "tts.wav")
    try:
        with wave.open(path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(24000)
            w.writeframes(raw)
    except Exception as exc:
        return None, "wav fail: %s" % exc
    return path, ""


def play_audio(path, seconds=0):
    if STUB:
        return True
    if have("ffplay"):
        try:
            subprocess.run(["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", path],
                           timeout=int(seconds) + 60)
            return True
        except Exception:
            pass
    ok, out = termux("termux-media-player", "play", path, timeout=20)
    if not ok:
        return False
    time.sleep(min(max(seconds, 0.5), 120))
    termux("termux-media-player", "stop", timeout=10)
    return True


def wav_seconds(path):
    try:
        with wave.open(path, "rb") as w:
            return w.getnframes() / float(w.getframerate())
    except Exception:
        return 0.0


def speak(text, cfg, force_gemini=False, emotion=None):
    """Text aur awaaz saath me: Gemini voice pehle banata hai, phir dono ek saath."""
    text = strip_markdown(text)
    if not text:
        return
    if QUIET["on"]:
        print("  %s: %s" % (cfg.get("name", "Jarvis"), text))
        return
    mode = str(cfg.get("tts", "browser"))
    emotion = emotion or pick_emotion(text, cfg)
    if mode == "browser" and SERVE_MODE["on"]:
        print("\n%s: %s\n" % (cfg.get("name", "Jarvis"), text), flush=True)
        LAST_SPOKE["ok"] = False      # browser bolega (natural voice)
        return
    if cfg.get("human_touch", True) and not QUIET["on"]:
        text = humanize(text, emotion, cfg)
    key = load_key()
    use_gemini = (mode == "gemini") or (mode == "auto" and force_gemini)
    if STUB:
        print("\n%s: %s\n" % (cfg.get("name", "Jarvis"), text))
        return

    if use_gemini and key and TTS_COOL["until"] > time.time():
        use_gemini = False
        if not TTS_COOL["told"]:
            print("  (Gemini voice ka quota khatam hai - phone ki awaaz use kar rahi hoon)")
            TTS_COOL["told"] = True
    if use_gemini and key:
        print("  (awaaz ban rahi hai...)")
        path, err = gemini_tts(text, cfg, key, emotion)
        if path:
            print("\n%s: %s\n" % (cfg.get("name", "Jarvis"), text), end="", flush=True)
            if play_audio(path, wav_seconds(path)):
                print()
                return
            err = "play fail"
        if "429" in str(err) or "quota" in str(err).lower():
            TTS_COOL["until"] = time.time() + 1800
            print("  (Gemini voice quota khatam - 30 min phone voice. Billing on karo to wapas aayegi)")
        log("gemini tts fail (%s) - phone voice par ja raha hoon" % err)
        if mode == "gemini":
            print("  (Gemini voice fail: %s)" % err)

    print("\n%s: %s\n" % (cfg.get("name", "Jarvis"), text), flush=True)
    if cfg.get("pauses", True):
        LAST_SPOKE["ok"] = bool(speak_with_pauses(text, cfg, emotion))
    else:
        LAST_SPOKE["ok"] = bool(phone_speak(text, cfg, emotion))

def adb_mdns_ports():
    """mDNS se pairing aur connect port khud dhoondho. (pair, connect)"""
    pair = conn = ""
    try:
        ok, out = termux("adb", "mdns", "services", timeout=25)
        text = out or ""
        for line in text.splitlines():
            if "_adb-tls-pairing" in line:
                pair = line.strip().split()[-1]
            elif "_adb-tls-connect" in line:
                conn = line.strip().split()[-1]
    except Exception:
        pass
    return pair, conn


def _ask_digits(prompt, min_len=4, max_len=6):
    """Sirf ank lo, galat ho to dobara poochho."""
    for _ in range(4):
        try:
            v = input(prompt).strip().replace(" ", "")
        except EOFError:
            return ""
        v = re.sub(r"[^0-9]", "", v)
        if min_len <= len(v) <= max_len:
            return v
        print("  galat (%d ank mile) - dobara" % len(v))
    return ""


def port_open(host, port, timeout=3):
    import socket as _s
    try:
        with _s.create_connection((host, int(port)), timeout=timeout):
            return True
    except Exception:
        return False


def adb_auto(cfg, args=None):
    args = args or []
    """ADB pairing: port khud (mDNS) ya poochh kar, code ek baar, phir save."""
    if not have("adb"):
        print("adb install kar raha hoon (1-2 minute)...")
        termux("pkg", "install", "-y", "android-tools", timeout=280)
    if not have("adb"):
        print("adb install nahi hua - chalao: pkg install -y android-tools")
        return False

    print("\nPhone par: Settings > Developer options > Wireless debugging")
    print("  -> 'Pair device with pairing code' KHOLO (popup khula rakho)")
    print("  -> popup me: 'Wi-Fi pairing code' (6 ank) aur 'IP address & port' (port)\n")

    if len(args) >= 2:
        pport, code = args[0], args[1]
        conn_arg = args[2] if len(args) > 2 else ""
        pair = conn = ""
        print("Args se: port=%s code=%s" % (pport, code))
    else:
        pport = code = conn_arg = ""
        pair, conn = adb_mdns_ports()
    if pport:
        pass
    elif pair:
        print("mDNS se mila: pairing=%s connect=%s" % (pair, conn or "?"))
        pport = pair.split(":")[-1]
    else:
        pport = _ask_digits("Pairing port (popup ke IP:port me colon ke baad, 5 ank): ", 4, 5)
        if not pport:
            print("Port nahi mila - cancel.")
            return False
    code = _ask_digits("6-ank pairing code: ", 6, 6)
    if not code:
        print("Code nahi mila - cancel.")
        return False

    target = pair if pair else None
    if not target:
        ok_i, out_i = termux("termux-wifi-connectioninfo", timeout=20)
        ip = "10.198.205.62"
        try:
            ip = json.loads(out_i).get("ip", ip) or ip
        except Exception:
            m = re.search(r'"ip"\s*:\s*"([^"]+)"', str(out_i or ""))
            if m:
                ip = m.group(1)
        target = "%s:%s" % (ip, pport)
    base_ip = target.split(":")[0]
    hosts = []
    for h in ("127.0.0.1", base_ip, "localhost"):
        if h and h not in hosts:
            hosts.append(h)
    print("\nPort khula hai? ", end="")
    reach = [h for h in hosts if port_open(h, pport)]
    print(" | ".join("%s:%s %s" % (h, pport, "OPEN" if h in reach else "band") for h in hosts))
    if not reach:
        print("  Koi host reachable nahi - Wireless debugging popup khula hai? Wi-Fi on hai?")
        print("  (Agar phone hotspot par hai to doosra Wi-Fi try karo)")
        return False
    paired = False
    out_p = ""
    for h in reach:
        target = "%s:%s" % (h, pport)
        print("pairing %s ..." % target)
        ok_p, out_p = termux("adb", "pair", target, code, timeout=60)
        print("  -> %s" % str(out_p)[:160])
        if "Successfully paired" in str(out_p):
            paired = True
            base_ip = h
            break
    if not paired:
        print("\nPair nahi hua. Sabse aam wajah: code expire (popup dobara kholo) "
              "ya port galat. Dobara: python jarvis.py --adb-auto")
        return False

    if not conn and conn_arg:
        conn = conn_arg if ":" in conn_arg else None
        cport = conn_arg if ":" not in conn_arg else ""
    else:
        cport = ""
    if not conn:
        _, conn = adb_mdns_ports()
    if not conn and not cport:
        cport = _ask_digits("Connect port (Wireless debugging screen ka port, 5 ank): ", 4, 5)
        if cport:
            for h in ([base_ip] + [x for x in ("127.0.0.1",) if x != base_ip]):
                if port_open(h, cport):
                    conn = "%s:%s" % (h, cport)
                    break
            if not conn:
                conn = "%s:%s" % (base_ip, cport)
    if not conn:
        print("Connect port nahi mila - pairing ho gayi, par connect nahi hua.")
        return False
    ok_c, out_c = termux("adb", "connect", conn, timeout=45)
    print("  -> %s" % str(out_c)[:120])
    ok_d, out_d = termux("adb", "devices", timeout=25)
    if "device" in str(out_d) and "offline" not in str(out_d):
        cfg["adb_serial"] = conn
        save_config(cfg)
        print("\nOK: phone control chalu (%s). Ab 'youtube kholo', 'pause karo' sab chalega." % conn)
        return True
    print("\nFAIL devices: %s" % str(out_d)[:200])
    return False


def adb_reconnect(cfg):
    """Boot ke baad / panel start par chup-chaap dobara judo."""
    serial = str(cfg.get("adb_serial") or "").strip()
    if not serial:
        return False, "serial nahi"
    ok, out = termux("adb", "connect", serial, timeout=25)
    ok2, out2 = termux("adb", "devices", timeout=20)
    if "device" in str(out2) and "offline" not in str(out2):
        return True, "connected %s" % serial
    return False, str(out)[:80]


def t_make_agent(a):
    """JARVIS khud apne liye naya agent bana sakti hai (apne man se)."""
    task = str(a.get("task") or a.get("kaam") or "").strip()
    if not task:
        return "Kis kaam ke liye agent banana hai?"
    cfg = load_config()
    key = load_key()
    design = ask_text(cfg, key, "Tum ek AI team builder ho.",
                      "Is kaam ke liye ek specialist agent design karo. "
                      "JSON me do: {\"name\": \"chhota naam\", \"role\": \"uska kaam aur style 2 line me\", "
                      "\"tools\": [\"tool1\", \"tool2\"]}. Available tools: %s\n\nKAAM: %s"
                      % (", ".join(list(TOOLS.keys())[:20]), task[:300]), max_tokens=300)
    plan = extract_json(design or "") or {}
    name = str(plan.get("name") or task[:24]).strip()[:40]
    role = str(plan.get("role") or task).strip()[:600]
    tools = plan.get("tools") or []
    if isinstance(tools, str):
        tools = [x.strip() for x in tools.split(",")]
    slug, data = agent_create(name, role, ",".join(tools), cfg, key)
    return "Agent ban gaya: %s (%s) - kaam: %s" % (data["name"], slug, role[:120])


def t_use_agent(a):
    """Bane hue agent ko kaam do."""
    slug = str(a.get("agent") or a.get("name") or "").strip()
    task = str(a.get("task") or a.get("kaam") or "").strip()
    cfg = load_config()
    if not slug:
        ags = agent_list()
        if not ags:
            return "Koi agent nahi hai. Pehle 'agent banao' bolo."
        slug = ags[-1][0]
    ok_a, msg = agent_run(slug, task or "apna kaam karo", cfg, load_key())
    return ("Agent %s: " % slug) + str(msg)[:400]


def t_youtube(a):
    """YouTube control: kholo, search, play/pause, next, volume."""
    action = str(a.get("action") or a.get("do") or "open").lower()
    query = str(a.get("query") or a.get("q") or "").strip()
    pkg = APP_MAP["youtube"]
    if action in ("search", "gaana", "video", "chalao", "play_query") and query:
        url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(query)
        ok, out = termux("am", "start", "-a", "android.intent.action.VIEW", "-d", url, timeout=25)
        if not ok:
            adb_shell("am start -a android.intent.action.VIEW -d '%s'" % url)
        return "YouTube par '%s' search khol diya" % query
    if action in ("open", "kholo", "start"):
        ok, out = termux("monkey", "-p", pkg, "-c", "android.intent.category.LAUNCHER", "1", timeout=25)
        if not ok:
            adb_shell("monkey -p %s 1" % pkg)
        return "YouTube khol diya"
    keys = {"pause": "85", "play": "85", "playpause": "85", "next": "87", "prev": "88",
            "back": "4", "home": "3", "volume_up": "24", "volume_down": "25", "mute": "164",
            "search": "84"}
    if action in keys:
        ok, out = adb_shell("input keyevent %s" % keys[action])
        return ("YouTube: %s kiya" % action) if ok else "Nahi hua: %s" % out
    if action == "stop":
        ok, out = adb_shell("am force-stop %s" % pkg)
        return "YouTube band kar diya" if ok else "Nahi hua: %s" % out
    return "Samajh nahi aaya: %s (open/search/pause/next/stop)" % action


def adb_serial(cfg):
    if cfg.get("adb_serial"):
        return str(cfg["adb_serial"])
    ok, out = termux("adb", "devices", timeout=20)
    if not ok:
        return ""
    for line in out.splitlines():
        if "\tdevice" in line:
            return line.split("\t")[0].strip()
    return ""


def rish_path():
    """rish kahan hai - PATH, ~/.local/bin, /sdcard/Download sab dekho."""
    for p in (os.path.expanduser("~/.local/bin/rish"),
              os.path.expanduser("~/rish"),
              "/sdcard/Download/rish",
              "/data/data/com.termux/files/usr/bin/rish"):
        if os.path.exists(p):
            return p
    return "rish" if have("rish") else ""


def rish_shell(cmd, timeout=30):
    """Shizuku ka shell (rish) - ADB pairing ke bina bhi app control."""
    path = rish_path()
    if not path:
        return False, "rish nahi mila (Shizuku > Use Shizuku in terminal apps > download rish)"
    try:
        ok, out = termux(path, "-c", cmd, timeout=timeout)
        return bool(ok), str(out or "")[:400]
    except Exception as exc:
        return False, str(exc)[:120]


def adb_shell(cmd, cfg=None, timeout=25):
    """ADB ke through phone me shell command. (ok, output)"""
    cfg = cfg or load_config()
    if not have("adb"):
        return False, "adb nahi mila - pkg install android-tools"
    serial = adb_serial(cfg)
    if not serial:
        return False, "adb device connected nahi hai - bash setup_adb.sh"
    ok, out = termux("adb", "-s", serial, "shell", cmd, timeout=timeout)
    if not ok and have("rish"):
        ok2, out2 = rish_shell(cmd, timeout=timeout)
        if ok2:
            return True, out2
    return ok, out


def shizuku_ready():
    if not rish_path():
        return False
    ok, out = rish_shell("echo jarvis_shizuku_ok")
    return ok and "jarvis_shizuku_ok" in str(out)


def adb_ready(cfg=None):
    cfg = cfg or load_config()
    if not have("adb"):
        return False, "adb install nahi hai"
    if not adb_serial(cfg):
        return False, "phone paired nahi hai"
    ok, out = adb_shell("echo jarvis_ok", cfg, timeout=15)
    return (ok and "jarvis_ok" in out), (out or "no answer")


APP_MAP = {
    "youtube": "com.google.android.youtube",
    "whatsapp": "com.whatsapp",
    "instagram": "com.instagram.android",
    "facebook": "com.facebook.katana",
    "chrome": "com.android.chrome",
    "camera": "com.android.camera",
    "settings": "com.android.settings",
    "gmail": "com.google.android.gm",
    "maps": "com.google.android.apps.maps",
    "spotify": "com.spotify.music",
    "telegram": "org.telegram.messenger",
    "playstore": "com.android.vending",
    "gallery": "com.google.android.apps.photos",
    "phone": "com.google.android.dialer",
    "messages": "com.google.android.apps.messaging",
    "x": "com.twitter.android",
    "twitter": "com.twitter.android",
    "netflix": "com.netflix.mediaclient",
    "hotstar": "in.startv.hotstar",
    "paytm": "net.one97.paytm",
    "phonepe": "com.phonepe.app",
    "gpay": "com.google.android.apps.nbu.paisa.user",
    "zomato": "com.application.zomato",
    "swiggy": "in.swiggy.android",
}

KEYS = {"home": "3", "back": "4", "recent": "187", "power": "26", "volume_up": "24",
        "volume_down": "25", "mute": "164", "play_pause": "85", "play": "126", "pause": "127",
        "next": "87", "prev": "88", "enter": "66", "delete": "67", "search": "84",
        "wake": "224", "sleep": "223", "screenshot": "120"}


def pkg_from(text):
    t = (text or "").lower()
    for name, pkg in APP_MAP.items():
        if name in t:
            return pkg
    return ""


def t_app_stop(a):
    pkg = str(a.get("package") or "").strip() or pkg_from(str(a.get("app", "")))
    if not pkg:
        return "Kaunsa app band karna hai? Naam bolo (youtube, whatsapp...)"
    ok, out = adb_shell("am force-stop %s" % pkg)
    if ok:
        return "%s band kar diya" % pkg
    # fallback: App info page khol do (wahan Force stop hota hai)
    ok2, out2 = termux("am", "start", "-a", "android.settings.APPLICATION_DETAILS_SETTINGS",
                       "-d", "package:%s" % pkg, timeout=20)
    if ok2:
        return ("%s ki App info khol di - neeche 'Force stop' dabao. "
                "(ADB pair karne ke baad ye khud ho jayega: bash pair_now.sh)" % pkg)
    return "Band nahi kar paya: %s" % (out or out2)


def t_app_info(a):
    pkg = str(a.get("package") or "").strip() or pkg_from(str(a.get("app", "")))
    if not pkg:
        return "Kaunsa app? Naam bolo"
    ok, out = termux("am", "start", "-a", "android.settings.APPLICATION_DETAILS_SETTINGS",
                     "-d", "package:%s" % pkg, timeout=20)
    return ("%s ki settings khol di" % pkg) if ok else "Nahi khula: %s" % out


def t_app_start(a):
    pkg = str(a.get("package") or "").strip() or pkg_from(str(a.get("app", "")))
    if not pkg:
        return "Kaunsa app kholna hai?"
    ok, out = adb_shell("monkey -p %s -c android.intent.category.LAUNCHER 1" % pkg)
    if ok and "No activities" not in out:
        return "%s khol diya" % pkg
    return t_open_app({"package": pkg})


def t_key(a):
    key = str(a.get("key") or a.get("name") or "").strip().lower()
    code = KEYS.get(key, key if key.isdigit() else "")
    if not code:
        return "Key samajh nahi aayi: %s" % key
    ok, out = adb_shell("input keyevent %s" % code)
    return ("%s dabaya" % (key or code)) if ok else "Key nahi chali: %s" % out


def t_media(a):
    act = str(a.get("action") or a.get("what") or "").strip().lower()
    code = {"pause": "127", "play": "126", "toggle": "85", "stop": "86",
            "next": "87", "prev": "88", "mute": "164"}.get(act, "85")
    ok, out = adb_shell("input keyevent %s" % code)
    return ("Media %s" % act) if ok else "Media control fail: %s" % out


def t_tap(a):
    try:
        x, y = int(a.get("x", 0)), int(a.get("y", 0))
    except (TypeError, ValueError):
        return "x aur y number chahiye"
    ok, out = adb_shell("input tap %d %d" % (x, y))
    return "Tap (%d,%d)" % (x, y) if ok else "Tap fail: %s" % out


def t_screen(a):
    """Screen par kya likha hai - uiautomator se padho."""
    ok, out = adb_shell("uiautomator dump /sdcard/ui.xml >/dev/null 2>&1; cat /sdcard/ui.xml",
                        timeout=35)
    if not ok or "<" not in out:
        return "Screen padh nahi paya: %s" % (out or "khaali")[:120]
    texts = [t for t in re.findall(r'text="([^"]{2,60})"', out) if t.strip()]
    seen, uniq = set(), []
    for t in texts:
        if t not in seen:
            seen.add(t)
            uniq.append(t)
    return "Screen par: " + " | ".join(uniq[:15]) if uniq else "Screen par koi text nahi"


def t_screenshot(a):
    path = os.path.join(HOME, "storage", "pictures", "screen_%s.png" %
                        datetime.now().strftime("%H%M%S"))
    ok, out = adb_shell("screencap -p /sdcard/screen.png && cp /sdcard/screen.png %s" % path)
    if not ok:
        return "Screenshot fail: %s" % out
    return "Screenshot: %s" % path


# ----------------------------------------------------------------------------
# RESEARCH - internet se source ke saath jawab (galat data se bachne ke liye)
# ----------------------------------------------------------------------------

def http_get(url, timeout=25, limit=400000):
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Linux; Android 13) Jarvis/1.0",
        "Accept-Language": "en-IN,hi;q=0.9,en;q=0.8"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(limit).decode("utf-8", "ignore")


def html_to_text(html):
    html = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", html)
    html = re.sub(r"(?s)<[^>]+>", " ", html)
    html = html.replace("&nbsp;", " ").replace("&amp;", "&").replace("&quot;", '"')
    html = html.replace("&lt;", "<").replace("&gt;", ">").replace("&#39;", "'")
    return re.sub(r"\s+", " ", html).strip()


def ddg_search(query, limit=5):
    """DuckDuckGo HTML se results (koi API key nahi)."""
    out = []
    try:
        html = http_get("https://html.duckduckgo.com/html/?q=" + urllib.parse.quote(query))
    except Exception as exc:
        log("ddg fail: %s" % exc)
        return out
    for m in re.finditer(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', html, re.S):
        url, title = m.group(1), html_to_text(m.group(2))
        if "uddg=" in url:
            try:
                url = urllib.parse.unquote(re.search(r"uddg=([^&]+)", url).group(1))
            except Exception:
                pass
        if url.startswith("http") and not any(h["url"] == url for h in out):
            out.append({"title": title[:120] or url.split("/")[2], "url": url})
        if len(out) >= limit:
            break
    if out:
        return out
    # lite endpoint (alag HTML)
    try:
        lite = http_get("https://lite.duckduckgo.com/lite/?q=" + urllib.parse.quote(query))
    except Exception as exc:
        log("ddg lite fail: %s" % exc)
        return out
    for enc in re.findall(r"uddg=([^&\"]+)", lite):
        url = urllib.parse.unquote(enc)
        if url.startswith("http") and not any(h["url"] == url for h in out):
            out.append({"title": url.split("/")[2], "url": url})
        if len(out) >= limit:
            break
    return out


def wiki_search(query, lang="en", limit=3):
    out = []
    try:
        data = json.loads(http_get(
            "https://%s.wikipedia.org/w/api.php?action=query&list=search&format=json&srlimit=%d&srsearch=%s"
            % (lang, limit, urllib.parse.quote(query))))
        for item in (data.get("query", {}).get("search") or [])[:limit]:
            title = item.get("title", "")
            out.append({"title": title,
                        "url": "https://%s.wikipedia.org/wiki/%s" % (lang, urllib.parse.quote(title.replace(" ", "_")))})
    except Exception as exc:
        log("wiki fail: %s" % exc)
    return out


def fetch_page(url, chars=3500):
    try:
        return html_to_text(http_get(url))[:chars]
    except Exception as exc:
        log("fetch fail %s: %s" % (url, exc))
        return ""


def research(query, cfg, key, sources_n=3):
    """Search -> pages padho -> source ke saath jawab. (answer, sources)"""
    hits = ddg_search(query) or wiki_search(query) or wiki_search(query, "hi")
    if not hits:
        return ("Mujhe iske bare me koi bharosemand source nahi mila Boss, isliye kuch bana kar nahi bataungi.", [])
    notes, used = [], []
    for h in hits[:sources_n]:
        text = fetch_page(h["url"])
        if len(text) < 200:
            continue
        notes.append("[%d] %s (%s)\n%s" % (len(used) + 1, h["title"], h["url"], text[:1800]))
        used.append(h)
    if not notes:
        return ("Sources khule nahi Boss, abhi bata nahi sakti. Thodi der baad try karein?", [])
    ask = ("Sirf neeche diye sources ke aadhar par jawab do. Jo sources me nahi hai wo mat bolo. "
           "Har baat ke aage [1], [2] jaisa source number lagao. Agar sources me jawab nahi hai to "
           "saaf likho: 'sources me ye nahi mila'.\n\nSawaal: %s\n\nSources:\n%s" % (query, "\n\n".join(notes)))
    ans = ask_text(cfg, key, "Tum ek careful researcher ho. Sirf diye gaye sources par bharosa karo. "
                             "Bullet points nahi, chhoti Hinglish lines me bolo (max 5 line).", ask, max_tokens=900)
    if not ans:
        return ("Research ke liye koi brain available nahi tha Boss.", used)
    plan = extract_json(ans)
    if isinstance(plan, dict) and plan.get("say"):
        ans = str(plan["say"])
    return strip_markdown(ans)[:1200], used


# ----------------------------------------------------------------------------
# APP BUILDER - idea se chhoti app (single file HTML) phone me hi
# ----------------------------------------------------------------------------

def build_app(idea, cfg, key):
    """Idea se single-file HTML app banao aur browser me kholo."""
    projects = os.path.join(os.path.dirname(SELF_PATH), "projects")
    os.makedirs(projects, exist_ok=True)
    ask = ("Ek single-file HTML app banao is idea ke liye: %s\n"
           "Rules: ek hi HTML file, CSS aur JS andar inline, mobile-first, Hinglish UI labels, "
           "no external CDN, no build step. Sirf poora HTML code do, koi explanation nahi." % idea)
    code = ask_text(cfg, key, "You write complete, working single-file HTML apps. Output only HTML.",
                    ask, max_tokens=3000)
    if not code or "<html" not in code.lower():
        return None, "model se poora HTML nahi mila"
    code = re.sub(r"^```(?:html)?", "", code.strip())
    code = re.sub(r"```$", "", code).strip()
    slug = re.sub(r"[^a-z0-9]+", "-", idea.lower())[:40].strip("-") or "app"
    path = os.path.join(projects, slug + ".html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(code)
    termux("termux-open-url", "file://" + path, timeout=20)
    return path, ""


# ----------------------------------------------------------------------------
# GITHUB - token se repos, files (REST API)
# ----------------------------------------------------------------------------

def gh_api(path, method="GET", body=None, token=""):
    url = "https://api.github.com" + path
    data = json.dumps(body).encode() if body else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": "Bearer %s" % token, "Accept": "application/vnd.github+json",
        "User-Agent": UA, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=40) as resp:
            return json.loads(resp.read().decode("utf-8", "ignore")), ""
    except urllib.error.HTTPError as exc:
        msg = ""
        try:
            msg = exc.read().decode("utf-8", "ignore")[:200]
        except Exception:
            pass
        return None, "HTTP %s %s" % (exc.code, msg)
    except Exception as exc:
        return None, str(exc)


def gh_token():
    return load_provider_key("github")


def t_gh_repos(a):
    tok = gh_token()
    if not tok:
        return "GitHub token nahi hai (--setkey github)"
    data, err = gh_api("/user/repos?per_page=10&sort=updated", token=tok)
    if not data:
        return "GitHub: %s" % err
    return ", ".join(r.get("full_name", "?") for r in data[:10])


def t_gh_upload(a):
    tok = gh_token()
    if not tok:
        return "GitHub token nahi hai (--setkey github)"
    repo = str(a.get("repo", "")).strip()
    path = str(a.get("path", "")).strip()
    src = os.path.expanduser(str(a.get("file", "")))
    if not (repo and path and os.path.exists(src)):
        return "repo, path aur file chahiye"
    with open(src, "rb") as f:
        content = base64.b64encode(f.read()).decode()
    body = {"message": a.get("message", "jarvis upload"), "content": content}
    data, err = gh_api("/repos/%s/contents/%s" % (repo, path), "PUT", body, tok)
    return "Upload ho gaya: %s/%s" % (repo, path) if data else "Upload fail: %s" % err


# ----------------------------------------------------------------------------
# LOCAL BRAIN - phone me hi model, zero internet, zero paisa, zero dependency
# ----------------------------------------------------------------------------

_LLAMA_PROC = None


def data_dir(cfg):
    d = os.path.expanduser(cfg.get("data_dir") or "~/jarvis/data")
    try:
        os.makedirs(d, exist_ok=True)
    except OSError:
        pass
    return d


def local_model_path(cfg):
    if cfg.get("local_model"):
        return os.path.expanduser(cfg["local_model"])
    here = os.path.dirname(os.path.abspath(__file__))
    for cand in (os.path.join(here, "models", "model.gguf"),
                 os.path.expanduser("~/jarvis/models/model.gguf")):
        if os.path.exists(cand):
            return cand
    return os.path.join(here, "models", "model.gguf")


def llama_port(cfg):
    """llama-server ka port - 8080 kabhi nahi (wahan panel rehta hai)."""
    try:
        port = int(cfg.get("llama_port", 8090))
    except (TypeError, ValueError):
        port = 8090
    return 8090 if port in (8080, 0) else port


def llama_alive(cfg):
    if STUB:
        return True
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/health" % llama_port(cfg),
                                    timeout=3) as resp:
            return resp.status == 200
    except Exception:
        return False


def find_server(cfg):
    """llama-server kahan hai - pehle apna shipped engine, phir PATH."""
    here = os.path.dirname(os.path.abspath(__file__))
    cands = []
    if cfg.get("llama_binary"):
        cands.append(os.path.expanduser(cfg["llama_binary"]))
    for c in (os.path.join(here, "engine", "llama-server"),
              os.path.join(here, "bin", "llama-server"),
              os.path.expanduser("~/jarvis/engine/llama-server"),
              os.path.expanduser("~/jarvis/bin/llama-server")):
        cands.append(c)
    for c in cands:
        if os.path.exists(c) and os.access(c, os.X_OK):
            return c
    for name in ("llama-server", "llama-server-static", "llamafile"):
        found = shutil.which(name)
        if found:
            return found
    return None


def server_env(binary):
    """Bundled engine ke .so files dhoondhne ke liye LD_LIBRARY_PATH."""
    env = dict(os.environ)
    if binary:
        d = os.path.dirname(os.path.abspath(binary))
        try:
            names = os.listdir(d)
        except OSError:
            names = []
        if any(n.startswith(("libllama", "libggml")) for n in names):
            old = env.get("LD_LIBRARY_PATH", "")
            env["LD_LIBRARY_PATH"] = d + (":" + old if old else "")
    return env


def server_version(binary):
    """(ok, text) - binary chal raha hai ya nahi."""
    if not binary:
        return False, ""
    try:
        proc = subprocess.run([binary, "--version"], capture_output=True, text=True,
                              timeout=25, env=server_env(binary))
        txt = ((proc.stdout or "") + (proc.stderr or "")).strip()
        return (proc.returncode == 0 and "CANNOT LINK" not in txt), txt
    except Exception:
        return False, ""


def llama_tail(lines=6):
    try:
        with open(LLAMA_LOG, "r", encoding="utf-8", errors="ignore") as f:
            data = [l.strip() for l in f.read().splitlines() if l.strip()]
        return " | ".join(data[-lines:])[-400:]
    except OSError:
        return ""


def start_llama(cfg):
    """Local model server ko zarurat par shuru karo. (ok, message)"""
    global _LLAMA_PROC
    ensure_dirs()
    if llama_alive(cfg):
        return True, "already running"
    model = local_model_path(cfg)
    if not os.path.exists(model):
        return False, ("model file nahi mili: %s - chalao: bash setup_local.sh" % model)
    size_gb = os.path.getsize(model) / 1e9
    if size_gb < 0.3:
        return False, ("model file adhoori hai (%.2f GB) - download dobara karo: "
                       "bash setup_local.sh" % size_gb)
    binary = find_server(cfg)
    if not binary:
        return False, ("engine (llama-server) nahi mila - chalao: bash install_engine.sh "
                       "(ready-made binary, compile nahi)")
    threads = int(cfg.get("n_threads", 4)) or max(2, min(6, os.cpu_count() or 4))
    nctx = int(cfg.get("n_ctx", 512))
    port = str(llama_port(cfg))
    attempts = [
        [binary, "-m", model, "-c", str(nctx), "--host", "127.0.0.1", "--port", port,
         "-t", str(threads), "-ngl", "0"],
        [binary, "-m", model, "-c", str(min(2048, nctx)), "--port", port, "-t", str(threads)],
        [binary, "-m", model, "-c", str(min(1024, nctx)), "--port", port, "-t", "2"],
    ]
    last_err = ""
    for i, cmd in enumerate(attempts, 1):
        try:
            with open(LLAMA_LOG, "w", encoding="utf-8") as logf:
                logf.write("CMD: %s\n" % " ".join(cmd))
                logf.flush()
                _LLAMA_PROC = subprocess.Popen(cmd, stdout=logf, stderr=subprocess.STDOUT,
                                               env=server_env(binary))
        except OSError as exc:
            last_err = "server start nahi hua: %s" % exc
            continue
        if i == 1:
            print("  (local model load ho raha hai, 10-60 second...)")
        for _ in range(120):
            if llama_alive(cfg):
                return True, "started"
            if _LLAMA_PROC.poll() is not None:
                last_err = llama_tail()
                break
            time.sleep(1)
        else:
            last_err = "server 2 minute me ready nahi hua"
        log("llama attempt %d fail: %s" % (i, last_err))
        stop_llama()
        if "CANNOT LINK" in last_err or "cannot locate symbol" in last_err:
            return False, ("llama-server binary toota hua hai (libc++ link error). "
                           "Fix: bash setup_local.sh --build")
    return False, "server band ho gaya. Error: %s (poora log: %s)" % (last_err or "unknown", LLAMA_LOG)


def stop_llama():
    global _LLAMA_PROC
    if _LLAMA_PROC is not None and _LLAMA_PROC.poll() is None:
        try:
            _LLAMA_PROC.terminate()
        except OSError:
            pass


TEXT_EXT = {".txt", ".md", ".markdown", ".csv", ".json", ".log", ".srt", ".vtt",
            ".html", ".htm", ".tsv"}


def _read_docx(path):
    try:
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml").decode("utf-8", "ignore")
        xml = re.sub(r"</w:p>", "\n", xml)
        xml = re.sub(r"<[^>]+>", " ", xml)
        return re.sub(r"[ \t]+", " ", xml).strip()
    except Exception:
        return ""


def _read_xlsx(path):
    try:
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if n.startswith("xl/sharedStrings") or
                     re.match(r"xl/worksheets/sheet\d+\.xml", n)]
            out = []
            for n in names:
                xml = z.read(n).decode("utf-8", "ignore")
                out.append(re.sub(r"<[^>]+>", " ", xml))
            return re.sub(r"[ \t]+", " ", " ".join(out)).strip()
    except Exception:
        return ""


def _read_pptx(path):
    try:
        with zipfile.ZipFile(path) as z:
            parts = sorted(n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml", n))
            out = []
            for n in parts:
                xml = z.read(n).decode("utf-8", "ignore")
                out.append(re.sub(r"<[^>]+>", " ", xml))
            return re.sub(r"[ \t]+", " ", "\n".join(out)).strip()
    except Exception:
        return ""


def _read_any(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pptx":
        return _read_pptx(path)
    if ext in (".html", ".htm"):
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                raw = f.read()
            raw = re.sub(r"<script.*?</script>|<style.*?</style>", " ", raw, flags=re.S | re.I)
            return re.sub(r"<[^>]+>", " ", raw)
        except OSError:
            return ""
    if ext == ".docx":
        return _read_docx(path)
    if ext in (".xlsx", ".xlsm"):
        return _read_xlsx(path)
    if ext in TEXT_EXT:
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                return f.read()
        except OSError:
            return ""
    if ext == ".pdf" and have("pdftotext"):
        try:
            out = subprocess.run(["pdftotext", "-layout", path, "-"],
                                 capture_output=True, text=True, timeout=90)
            return out.stdout or ""
        except Exception:
            return ""
    return ""


DATA_EXT = (".txt", ".md", ".markdown", ".csv", ".json", ".log", ".srt", ".vtt",
            ".html", ".htm", ".tsv", ".pdf", ".docx", ".xlsx", ".pptx", ".py", ".js", ".ts",
            ".css", ".xml", ".yaml", ".yml", ".ini", ".conf", ".sh")


IMPORT_HASHES = os.path.join(JARVIS_DIR, "import_hashes.json")


def _file_hash(path):
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()[:24]
    except OSError:
        return ""


def import_data(src, cfg):
    """Aapka data vault me laao - file, folder ya zip. (message, added_count)"""
    import shutil as _sh
    d = data_dir(cfg)
    src = os.path.expanduser(src)
    if not os.path.exists(src):
        return ("Path nahi mila: %s" % src), 0
    added = 0

    seen_hashes = read_json(IMPORT_HASHES, {})

    def _take(path, name=None):
        nonlocal added, seen_hashes
        name = name or os.path.basename(path)
        if not name.lower().endswith(DATA_EXT):
            return
        fh = _file_hash(path)
        if fh and fh in seen_hashes:
            return
        dest = os.path.join(d, os.path.basename(name))
        base, ext = os.path.splitext(dest)
        i = 1
        while os.path.exists(dest):
            dest = "%s_%d%s" % (base, i, ext)
            i += 1
        try:
            _sh.copyfile(path, dest)
            added += 1
            if fh:
                seen_hashes[fh] = os.path.basename(dest)
        except OSError:
            pass

    if os.path.isdir(src):
        for root, dirs, names in os.walk(src):
            dirs[:] = [x for x in dirs if not x.startswith(".")]
            for n in names:
                if not n.startswith("."):
                    _take(os.path.join(root, n), n)
    elif src.lower().endswith(".zip"):
        tmp = os.path.join(JARVIS_DIR, "_import")
        _sh.rmtree(tmp, ignore_errors=True)
        os.makedirs(tmp, exist_ok=True)
        try:
            with zipfile.ZipFile(src) as z:
                z.extractall(tmp)
        except Exception as exc:
            return ("Zip khol nahi paya: %s" % exc), 0
        for root, dirs, names in os.walk(tmp):
            for n in names:
                if not n.startswith("."):
                    _take(os.path.join(root, n), n)
        _sh.rmtree(tmp, ignore_errors=True)
    else:
        _take(src)
    chunks, nfiles, _ = build_index(cfg, force=True)
    try:
        write_json(IMPORT_HASHES, seen_hashes)
    except Exception:
        pass
    return ("%d nayi file vault me daali (duplicate skip). Ab vault me %d file, %d hisse."
            % (added, nfiles, len(chunks))), added


def chunk_text(text, fname, size=900, overlap=150):
    """Paragraph-aware chunking - behtar retrieval ke liye."""
    text = re.sub(r"\r", "", text or "")
    text = re.sub(r"[ \t]{2,}", " ", text)
    paras = [x.strip() for x in re.split(r"\n\s*\n", text) if x.strip()]
    out, buf = [], ""
    for para in paras:
        if len(para) > size:
            for i in range(0, len(para), size - overlap):
                piece = para[i:i + size].strip()
                if len(piece) > 30:
                    out.append({"file": fname, "text": piece})
            continue
        if len(buf) + len(para) + 2 <= size:
            buf = (buf + "\n" + para).strip() if buf else para
        else:
            if len(buf) > 30:
                out.append({"file": fname, "text": buf})
            tail = buf[-overlap:] if buf else ""
            buf = (tail + " " + para).strip()
    if len(buf) > 30:
        out.append({"file": fname, "text": buf})
    return out


def build_index(cfg, force=False):
    d = data_dir(cfg)
    cache_path = os.path.join(JARVIS_DIR, "index.json")
    files = []
    for root, _dirs, names in os.walk(d):
        for n in names:
            if not n.startswith("."):
                files.append(os.path.join(root, n))
    files.sort()
    sig = {}
    for f in files:
        try:
            st = os.stat(f)
            sig[f] = "%d|%d" % (st.st_size, int(st.st_mtime))
        except OSError:
            pass
    cached = read_json(cache_path, {})
    if not force and isinstance(cached, dict) and cached.get("sig") == sig and cached.get("chunks"):
        return cached["chunks"], len(files), True
    old = {}
    if isinstance(cached, dict) and isinstance(cached.get("files"), dict):
        old = cached["files"]
    newmap, chunks, seen, reused = {}, [], set(), 0
    for f in files:
        ent = old.get(f)
        if ent and ent.get("sig") == sig.get(f) and ent.get("chunks"):
            pieces = ent["chunks"]
            reused += 1
        else:
            pieces = chunk_text(_read_any(f), os.path.basename(f))
        newmap[f] = {"sig": sig.get(f), "chunks": pieces}
        for piece in pieces:
            key = (piece.get("file"), hash(piece.get("text", "")[:180]))
            if key in seen:
                continue
            seen.add(key)
            chunks.append(piece)
    chunks = chunks[:8000]
    write_json(cache_path, {"sig": sig, "files": newmap, "chunks": chunks})
    log("index: %d file (%d cached), %d chunks" % (len(files), reused, len(chunks)))
    return chunks, len(files), False


def _tokens(text):
    return set(w.lower() for w in _WORD.findall(text or "") if len(w) > 2)


def retrieve(query, chunks, k=4):
    """Keyword overlap + file naam ka boost + padosi hissa. Fast, no library."""
    q = _tokens(query)
    if not q or not chunks:
        return []
    scored = []
    for idx, ch in enumerate(chunks):
        toks = _tokens(ch.get("text", ""))
        if not toks:
            continue
        hit = len(q & toks)
        name_hit = len(q & _tokens(ch.get("file", "")))
        if not hit and not name_hit:
            continue
        score = (hit / (len(toks) ** 0.5)) + (0.35 * name_hit)
        scored.append((score, idx, ch))
    scored.sort(key=lambda x: -x[0])
    out, seen = [], set()
    for _score, idx, ch in scored:
        for j in (idx, idx + 1):
            if 0 <= j < len(chunks):
                key = (chunks[j].get("file"), chunks[j].get("text", "")[:60])
                if key in seen:
                    continue
                seen.add(key)
                out.append(chunks[j])
                if len(out) >= k:
                    return out
    return out[:k]


LOCAL_SYSTEM = """You are {name}, {user}'s private assistant on an Android phone. Offline.
LANGUAGE RULE (most important): always answer in HINGLISH - Hindi written in English letters.
Never answer in English only. Example answer: "Battery 46% hai Boss, charging par rakho."
Style: one short sentence, maximum 20 words, no markdown, no emoji, no lists.
Examples:
  user: battery kitni hai  ->  Battery 46% hai Boss, abhi charging nahi lag rahi.
  user: time kya hua       ->  Dopahar 1:51 baje hain Boss.
  user: naam kya hai       ->  Mera naam {name} hai, main aapka assistant hoon.
Never invent numbers or facts. If you do not know, say: "Ye mujhe nahi pata Boss."
What you know about {user}: {facts}
"""


def local_prompt(cfg, mem, ctx):
    facts = "; ".join(mem.get("facts", [])[-10:]) or "nothing yet"
    base = LOCAL_SYSTEM.format(name=cfg.get("name", "Jarvis"),
                               user=cfg.get("user_name", "Boss"),
                               lang=LANG_LINE.get(cfg.get("language", "hinglish"), ""),
                               facts=facts)
    if ctx:
        base += "\nAapke apne data se ye hisse mile hain (sirf inhi par bharosa karo):\n" + ctx
    return base


def local_chat(messages, cfg, timeout=300):
    payload = {"messages": messages, "temperature": 0.35, "max_tokens": 300, "stream": False}
    for attempt in (1, 2):
        req = urllib.request.Request(
            "http://127.0.0.1:%d/v1/chat/completions" % llama_port(cfg),
            data=json.dumps(payload).encode("utf-8"), method="POST",
            headers={"Content-Type": "application/json", "User-Agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", "ignore"))
            return ((data.get("choices") or [{}])[0].get("message") or {}).get("content", "") or ""
        except Exception:
            if attempt == 1:
                time.sleep(2)
                continue
            return ""
    return ""


ROUTES = [
    (("battery", "batteri", "charge kitna", "charging"), "battery"),
    (("torch", "flashlight", "batti"), "torch"),
    (("time kya", "kitne baje", "samay kya", "date kya", "tarikh"), "time"),
    (("kya hai ye", "ye kya hai", "dekho", "dekh kar batao", "padh kar batao", "camera se dekh"), "look"),
    (("research karo", "search karo", "internet se dekho", "khoj karo", "google karo"), "research"),
    (("dikkat", "problem", "kya gadbad", "check karo", "diagnose", "sun nahi", "kaam nahi kar",
      "error kyun", "theek karo apne"), "diagnose"),
    (("kitna data", "kaunsa data", "kaun si file", "kaunsi file", "vault me", "memory me kya",
      "data hai", "kitni file", "files batao"), "vault_info"),
    (("agent banao", "agent bana", "naya agent", "agent create"), "make_agent"),
    (("agent se", "agent ko", "agent chalao", "agent run"), "use_agent"),
    (("youtube", "yt"), "youtube"),
    (("collect karo", "internet se laao", "data laao", "download karo", "save karo internet se",
      "seekho", "learn karo"), "collect"),
    (("band karo", "band kar do", "close karo", "kill karo"), "app_stop"),
    (("pause karo", "rok do", "play karo", "next gaana", "pichhla gaana"), "media"),
    (("wifi", "internet kaisa"), "wifi"),
    (("location", "kahan hoon", "meri jagah"), "location"),
    (("vibrate", "hila do"), "vibrate"),
    (("clipboard", "copy kiya"), "clipboard_get"),
    (("photo", "camera", "tasveer"), "photo"),
    (("volume", "awaaz"), "volume"),
    (("notes sunao", "note sunao", "notes batao"), "note_list"),
    (("note likho", "note banao", "note add"), "note_add"),
    (("yaad rakho", "remember"), "remember"),
]


def local_route(text):
    """Chhota model JSON bhool jata hai - isliye phone ke kaam yahan seedha pakde jaate hain."""
    t = (text or "").lower()
    for keys, tool in ROUTES:
        if any(k in t for k in keys):
            args = {}
            if tool == "torch":
                args = {"on": not any(w in t for w in ("band", "off", "bujha"))}
            elif tool == "volume":
                nums = re.findall(r"\d+", t)
                args = {"level": int(nums[0]) if nums else 8}
            elif tool == "note_add":
                args = {"text": re.sub(r"(?i)(note likho|note banao|note add)", "", text).strip(" :,-")}
            elif tool == "remember":
                args = {"fact": re.sub(r"(?i)(yaad rakho|remember)", "", text).strip(" :,-")}
            elif tool == "vibrate":
                args = {"ms": 400}
            elif tool == "photo":
                args = {"camera": 0}
            return tool, args
    return None


HINGLISH_WORDS = ("hai", "hoon", "par", "karo", "kar ", "bata", "nahi", "aap", "boss",
                  "abhi", "gaya", "gayi", "raha", "rahi", "hua", "hain", "mujhe", "aapka")


def looks_hinglish(text):
    t = (text or "").lower()
    return any(w in t for w in HINGLISH_WORDS)


def hinglish_fallback(tool, result):
    res = str(result).strip()
    low = res.lower()
    if tool in ("battery", "time"):
        return "%s Boss." % res.rstrip(".")
    if tool == "torch":
        return "Torch %s Boss." % ("on" if "on" in low else "off")
    return "%s Boss." % res


def ask_local(cfg, mem, user_part, extra=None):
    ok, msg = start_llama(cfg)
    if not ok:
        return {"say": "Local brain taiyar nahi: %s" % msg, "do": []}
    query = user_part if isinstance(user_part, str) else ""
    routed = local_route(query) if query else None
    if routed:
        tool, args = routed
        result = run_tool(tool, args, cfg)
        msgs = [{"role": "system", "content": local_prompt(cfg, mem, "")},
                {"role": "user", "content": ("Asli tool result: %s\nIsko Hinglish me ek chhoti line me batao "
                                             "(max 20 words). Sirf baat likho, JSON nahi." % result)}]
        raw = local_chat(msgs, cfg)
        say = strip_markdown(raw or "").strip()
        parsed = extract_json(say)
        if isinstance(parsed, dict) and parsed.get("say"):
            say = strip_markdown(str(parsed["say"]))
        if (not say) or say.lower().startswith("{") or len(say) > 200 \
                or not looks_hinglish(say) or say.strip().rstrip(".") == str(result).strip().rstrip("."):
            say = hinglish_fallback(tool, result)
        return {"say": say, "do": []}
    chunks, _nfiles, _cached = build_index(cfg)
    picked = retrieve(query, chunks, int(cfg.get("rag_top", 4)))
    ctx = "\n---\n".join("[%s] %s" % (c["file"], c["text"][:600]) for c in picked)
    msgs = [{"role": "system", "content": local_prompt(cfg, mem, ctx)}]
    for turn in mem.get("history", [])[-4:]:
        msgs.append({"role": "assistant" if turn.get("role") == "model" else "user",
                     "content": str(turn.get("text", ""))[:400]})
    if isinstance(user_part, str):
        msgs.append({"role": "user", "content": user_part})
    else:
        msgs.append({"role": "user", "content": "[audio mode local brain ke saath nahi chalta]"})
    if extra:
        msgs.append({"role": "user", "content": extra})
    raw = local_chat(msgs, cfg)
    plan = extract_json(raw)
    if not isinstance(plan, dict):
        plan = {"say": strip_markdown(raw)[:400], "do": []}
    plan.setdefault("do", [])
    return plan


# ----------------------------------------------------------------------------
# Phone tools - model inhi ko bulata hai
# ----------------------------------------------------------------------------

def t_battery(a):
    data, err = termux_json("termux-battery-status")
    if data is None:
        return "Battery status nahi mila: %s" % err
    pct = data.get("percentage")
    plugged = str(data.get("plugged", "")).upper()
    status = str(data.get("status", "")).upper()
    charging = ("CHARG" in status) or (plugged not in ("UNPLUGGED", "", "NONE"))
    line = "Battery %s%% hai, %s" % (pct, "charging par hai" if charging else "charging par nahi hai")
    if data.get("temperature") not in (None, "?"):
        line += ", temperature %s C" % data.get("temperature")
    return line


def t_torch(a):
    state = "on" if str(a.get("on", True)).lower() not in ("false", "0", "off") else "off"
    ok, out = termux("termux-torch", state)
    return "Torch %s" % state if ok else "Torch nahi chala: %s" % out


def t_volume(a):
    level = max(0, min(15, int(a.get("level", 8))))
    ok, out = termux("termux-volume", "music", str(level))
    return "Volume %d/15" % level if ok else "Volume nahi badla: %s" % out


def t_open_app(a):
    pkg = str(a.get("package", "")).strip()
    if not pkg:
        return "Package name chahiye (jaise com.whatsapp)"
    if STUB:
        return "opened " + pkg
    if have("monkey"):
        ok, out = termux("monkey", "-p", pkg, "-c", "android.intent.category.LAUNCHER", "1", timeout=20)
        if ok and "No activities found" not in out:
            return "%s khol diya" % pkg
    ok, out = termux("am", "start", "-n", pkg + "/.MainActivity", timeout=20)
    if ok:
        return "%s khol diya" % pkg
    return "%s nahi khula. Package name check karo." % pkg


def t_notify(a):
    title = str(a.get("title", "Jarvis"))
    body = str(a.get("text", a.get("body", "")))
    ok, out = termux("termux-notification", "--title", title, "--content", body)
    return "Notification bhej di" if ok else "Notification fail: %s" % out


def t_vibrate(a):
    ms = int(a.get("ms", 400))
    ok, out = termux("termux-vibrate", "-d", str(ms), "-f")
    return "Vibrate" if ok else "Vibrate fail: %s" % out


def t_clipboard_set(a):
    ok, out = termux("termux-clipboard-set", str(a.get("text", "")), timeout=15)
    return "Clipboard me daal diya" if ok else "Clipboard fail: %s" % out


def t_clipboard_get(a):
    ok, out = termux("termux-clipboard-get", timeout=15)
    return out if ok else "Clipboard nahi padha: %s" % out


def t_location(a):
    data, err = termux_json("termux-location", "-p", "network", timeout=40)
    if not data:
        return "Location nahi mili: %s" % err
    return "Latitude %s, Longitude %s" % (data.get("latitude"), data.get("longitude"))


def t_photo(a):
    path = os.path.join(HOME, "storage", "pictures", "jarvis_%s.jpg" %
                        datetime.now().strftime("%H%M%S"))
    ok, out = termux("termux-camera-photo", "-c", str(a.get("camera", 0)), path, timeout=40)
    return "Photo: %s" % path if ok else "Camera fail: %s" % out


def t_look(a):
    """Camera se dekho aur Gemini se Hinglish me batao (Mark-LVI ka vision, phone par)."""
    path = os.path.join(HOME, "storage", "pictures",
                        "look_%s.jpg" % datetime.now().strftime("%H%M%S"))
    ok, out = termux("termux-camera-photo", "-c", "0", path, timeout=45)
    if not ok:
        return "Camera nahi chala: %s" % out
    key = load_key()
    if not key:
        return "Photo le li (%s), par dekhne ke liye Gemini key chahiye" % path
    try:
        with open(path, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("ascii")
    except OSError:
        return "Photo padhi nahi ja saki"
    cfg = load_config()
    payload = {"contents": [{"role": "user", "parts": [
        {"text": "Is photo me kya hai? Hinglish me ek chhoti line me batao (max 20 words). "
                 "Agar photo me text likha hai to use padh kar batao."},
        {"inlineData": {"mimeType": "image/jpeg", "data": b64}}]}]}
    model = pick_model(key, cfg)
    resp = api_call("/models/%s:generateContent" % model, payload, key=key, timeout=120)
    if "_error" in resp:
        return "Dekh nahi paya: %s" % resp["_error"]
    txt = strip_markdown(model_text(resp))
    return txt or "Photo me kuch samajh nahi aaya"


def t_open_url(a):
    url = str(a.get("url", "")).strip()
    if not url.startswith(("http://", "https://", "mailto:", "tel:")):
        return "URL theek nahi hai"
    ok, out = termux("termux-open-url", url, timeout=15)
    return "Khol diya: %s" % url if ok else "URL nahi khula: %s" % out


def t_wifi(a):
    data, err = termux_json("termux-wifi-connectioninfo", timeout=20)
    if not data:
        return "WiFi info nahi mili: %s" % err
    return "WiFi: %s, IP %s, %s Mbps" % (data.get("ssid", "?"), data.get("ip", "?"),
                                         data.get("link_speed_mbps", "?"))


def t_sms(a):
    number = str(a.get("number", "")).strip()
    text = str(a.get("text", ""))
    if not number or not text:
        return "Number aur text dono chahiye"
    if STUB:
        return "sms stub"
    ok, out = termux("termux-sms-send", "-n", number, text, timeout=30)
    return "SMS bhej diya %s ko" % number if ok else "SMS fail: %s" % out


def t_call(a):
    number = str(a.get("number", "")).strip()
    if not number:
        return "Number chahiye"
    if STUB:
        return "call stub"
    ok, out = termux("termux-telephony-call", number, timeout=20)
    return "Call lagaya %s" % number if ok else "Call fail: %s" % out


def t_remember(a):
    fact = str(a.get("fact", "")).strip()
    if not fact:
        return "Yaad rakhne ke liye kuch nahi mila"
    mem = load_memory()
    mem["facts"].append(fact)
    mem["facts"] = mem["facts"][-200:]
    save_memory(mem)
    return "Yaad rakh liya"


def t_note_add(a):
    text = str(a.get("text", "")).strip()
    if not text:
        return "Note khaali hai"
    mem = load_memory()
    mem["notes"].append({"at": datetime.now().strftime("%d-%m-%Y %H:%M"), "text": text})
    mem["notes"] = mem["notes"][-300:]
    save_memory(mem)
    return "Note save ho gaya"


def t_note_list(a):
    mem = load_memory()
    notes = mem["notes"][-int(a.get("count", 5)):]
    if not notes:
        return "Koi note nahi hai"
    return " | ".join("%s: %s" % (n.get("at", ""), n.get("text", "")) for n in notes)


_DAYS = {"Monday": "Somwar", "Tuesday": "Mangalwar", "Wednesday": "Budhwar",
         "Thursday": "Guruwar", "Friday": "Shukrawar", "Saturday": "Shaniwar",
         "Sunday": "Ravivar"}


def t_time(a):
    now = datetime.now()
    h = now.hour
    period = "subah" if h < 12 else ("dopahar" if h < 17 else ("shaam" if h < 21 else "raat"))
    clock = now.strftime("%I:%M").lstrip("0")
    return "Abhi %s, %s, %s %s baje hain" % (
        _DAYS.get(now.strftime("%A"), now.strftime("%A")), now.strftime("%d %B %Y"), period, clock)


def t_self_edit(a):
    req = str(a.get("request") or a.get("text") or a.get("what") or "").strip()
    if not req:
        return "Kya badalna hai? Saaf bolo."
    cfg = load_config()
    ok_r, msg = self_request(req, cfg, load_key(), confirm=True)
    return ("Code update ho gaya: " if ok_r else "Nahi ho paya: ") + msg


def t_deep_research(a):
    topic = str(a.get("topic") or a.get("query") or a.get("text") or "").strip()
    if not topic:
        return "Kis topic par research karna hai?"
    cfg = load_config()
    ok_d, msg = deep_research(topic, cfg, load_key(), build=bool(a.get("build")))
    return ("Ho gaya: " if ok_d else "Nahi hua: ") + msg


def t_collect(a):
    topic = str(a.get("topic") or a.get("query") or a.get("text") or "").strip()
    if not topic:
        return "Kya collect karna hai? Topic bolo."
    cfg = load_config()
    ok_c, msg = collect_topic(topic, cfg, load_key())
    return ("Ho gaya: " if ok_c else "Nahi hua: ") + msg


def t_diagnose(a):
    deep = bool(a.get("deep"))
    txt, n = diagnose(load_config(), deep=deep)
    return txt


def t_research(a):
    q = str(a.get("query") or a.get("text") or "").strip()
    if not q:
        return "Kya research karna hai?"
    cfg = load_config()
    ans, used = research(q, cfg, load_key())
    if used:
        ans += " (sources: %s)" % ", ".join(h["url"] for h in used[:3])
    return ans


TOOLS = {
    "battery": t_battery,
    "torch": t_torch,
    "volume": t_volume,
    "open_app": t_open_app,
    "notify": t_notify,
    "vibrate": t_vibrate,
    "clipboard_set": t_clipboard_set,
    "clipboard_get": t_clipboard_get,
    "location": t_location,
    "photo": t_photo,
    "open_url": t_open_url,
    "wifi": t_wifi,
    "sms": t_sms,
    "call": t_call,
    "remember": t_remember,
    "note_add": t_note_add,
    "note_list": t_note_list,
    "time": t_time,
    "look": t_look,
    "research": t_research,
    "self_edit": t_self_edit,
    "diagnose": t_diagnose,
    "vault_info": t_vault_info,
    "collect": t_collect,
    "youtube": t_youtube,
    "make_agent": t_make_agent,
    "use_agent": t_use_agent,
    "deep_research": t_deep_research,
    "gh_repos": t_gh_repos,
    "gh_upload": t_gh_upload,
    "app_stop": t_app_stop,
    "app_info": t_app_info,
    "app_start": t_app_start,
    "key": t_key,
    "media": t_media,
    "tap": t_tap,
    "screen": t_screen,
    "screenshot": t_screenshot,
}

RISKY = {"sms", "call"}

TOOL_HELP = """Available tools (JSON me "do" list ke andar):
  {"tool":"battery"}
  {"tool":"torch","args":{"on":true}}
  {"tool":"volume","args":{"level":0-15}}
  {"tool":"open_app","args":{"package":"com.whatsapp"}}
  {"tool":"notify","args":{"title":"...","text":"..."}}
  {"tool":"vibrate","args":{"ms":400}}
  {"tool":"clipboard_set","args":{"text":"..."}} | {"tool":"clipboard_get"}
  {"tool":"location"} | {"tool":"photo","args":{"camera":0}} | {"tool":"wifi"}
  {"tool":"open_url","args":{"url":"https://..."}}
  {"tool":"sms","args":{"number":"+91...","text":"..."}}   (user confirm karega)
  {"tool":"call","args":{"number":"+91..."}}              (user confirm karega)
  {"tool":"remember","args":{"fact":"..."}}
  {"tool":"note_add","args":{"text":"..."}} | {"tool":"note_list","args":{"count":5}}
  {"tool":"time"}
  {"tool":"look"}          (camera se dekho aur batao)
  {"tool":"research","args":{"query":"..."}}   (internet se source ke saath jawab)
  {"tool":"self_edit","args":{"request":"kya badalna hai"}}   (apna code khud badalna)
  {"tool":"diagnose"}   (apna system check karke dikkat batao)
  {"tool":"vault_info"}   (mere paas kitna data hai, kaunsi files)
  {"tool":"collect","args":{"topic":"..."}}   (internet se data laakar vault me save)
  {"tool":"make_agent","args":{"task":"..."}}   (apne liye naya specialist agent banao)
  {"tool":"use_agent","args":{"agent":"slug","task":"..."}}   (agent ko kaam do)
  {"tool":"youtube","args":{"action":"open|search|pause|next|stop","query":"..."}}   (YouTube control)
  {"tool":"deep_research","args":{"topic":"...","build":false}}   (bada research + report)
  {"tool":"gh_repos"} | {"tool":"gh_upload","args":{"repo":"user/repo","path":"a.txt","file":"/path"}}
  {"tool":"app_stop","args":{"app":"youtube"}}  | {"tool":"app_start","args":{"app":"whatsapp"}}
  {"tool":"media","args":{"action":"pause|play|next|prev|toggle"}} | {"tool":"key","args":{"key":"back|home|volume_up"}}
  {"tool":"screen"} (screen par kya likha hai) | {"tool":"tap","args":{"x":540,"y":1200}}"""


def short_result(tool, res):
    """Bolne ke liye chhota saaf summary (technical dump nahi)."""
    r = str(res or "").replace("\n", " ").strip()
    if tool == "diagnose":
        m = re.search(r"(\d+)\s*dikkat", r)
        n = m.group(1) if m else "0"
        if n == "0":
            return "sab theek hai"
        items = re.findall(r"(python|termux-api|mic \(record\)|stt|key \w+|phone control|"
                           r"local engine|local model|dimaag|data vault|log)\s+DIKKAT", r)
        return "%s dikkat%s" % (n, (": " + ", ".join(items[:3])) if items else "")
    if tool == "vault_info":
        return r[:70]
    return r[:90]


def run_tool(name, args, cfg):
    fn = TOOLS.get(name)
    if not fn:
        return "Aisa koi tool nahi hai: %s" % name
    if name in RISKY and cfg.get("confirm_risky", True) and not STUB:
        speak("Confirm chahiye: %s bhejna hai?" % name, cfg)
        try:
            ans = input("  [y/n] > ").strip().lower()
        except EOFError:
            ans = "n"
        if not ans.startswith("y"):
            return "User ne cancel kar diya"
    try:
        result = fn(args or {})
    except Exception as exc:  # tool kabhi poora loop na tode
        result = "Tool error: %s" % exc
    log("tool %s -> %s" % (name, str(result)[:160]))
    return str(result)


# ----------------------------------------------------------------------------
# Gemini
# ----------------------------------------------------------------------------

def api_call(path, payload=None, key="", timeout=90):
    if STUB:
        return {"candidates": [{"content": {"parts": [{"text": '{"say":"stub reply"}'}]}}]}
    url = API_ROOT + path
    data = None
    headers = {"x-goog-api-key": key, "Content-Type": "application/json", "User-Agent": UA}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method="POST" if data else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", "ignore")[:400]
        except Exception:
            pass
        return {"_error": "HTTP %s" % exc.code, "_body": body}
    except urllib.error.URLError as exc:
        return {"_error": "network: %s" % exc.reason}
    except (TimeoutError, OSError) as exc:
        return {"_error": "timeout: %s" % exc}
    except Exception as exc:
        return {"_error": "request fail: %s" % exc}


def load_provider_key(name):
    """Gemini ke alawa doosre providers ki key (file ya env)."""
    env = {"groq": "GROQ_API_KEY", "openrouter": "OPENROUTER_API_KEY",
           "mistral": "MISTRAL_API_KEY", "cerebras": "CEREBRAS_API_KEY"}.get(name)
    if env and os.environ.get(env):
        return os.environ[env].strip()
    path = os.path.join(JARVIS_DIR, "%s.txt" % name)
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


OPENAI_COMPAT = {
    "groq": ("https://api.groq.com/openai/v1/chat/completions", "groq_model"),
    "openrouter": ("https://openrouter.ai/api/v1/chat/completions", "openrouter_model"),
    "mistral": ("https://api.mistral.ai/v1/chat/completions", "mistral_model"),
}


PROVIDER_ERR = {}
PROVIDER_COOL = {}   # provider -> unix time tak skip
TTS_COOL = {"until": 0, "told": False}
LAST_PROVIDER = {"name": "", "trace": []}


GROQ_GOOD = ("llama-3.3-70b-versatile", "llama-3.1-8b-instant", "llama3-70b-8192",
             "llama3-8b-8192", "qwen/qwen3-32b", "openai/gpt-oss-20b", "openai/gpt-oss-120b",
             "gemma2-9b-it", "mixtral-8x7b-32768")


def groq_fix_model(cfg, key):
    """404 aaye to /models se valid model chuno aur save karo."""
    try:
        ids = provider_models("groq", key) or []
    except Exception:
        ids = []
    ids = [i for i in ids if not any(b in i.lower() for b in ("whisper", "tts", "guard", "embed"))]
    if not ids:
        return ""
    pick = ""
    for want in GROQ_GOOD:
        if want in ids:
            pick = want
            break
    if not pick:
        pick = sorted(ids)[0]
    cfg["groq_model"] = pick
    save_config(cfg)
    log("groq model set: %s" % pick)
    return pick


def provider_models(provider, key, timeout=30):
    """Provider ke available model naam (groq/openrouter)."""
    base = {"groq": "https://api.groq.com/openai/v1/models",
            "openrouter": "https://openrouter.ai/api/v1/models",
            "mistral": "https://api.mistral.ai/v1/models"}[provider]
    req = urllib.request.Request(base, headers={"Authorization": "Bearer %s" % key, "User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", "ignore"))
        return [m.get("id", "") for m in (data.get("data") or []) if m.get("id")]
    except Exception as exc:
        PROVIDER_ERR[provider] = "models list: %s" % exc
        return []


def pick_groq_model(cfg, key):
    """Groq purane model retire kar deta hai - available list se chuno."""
    ids = provider_models("groq", key)
    if not ids:
        return cfg.get("groq_model", "")
    bad = ("whisper", "tts", "guard", "embed", "vision", "audio")
    chat = [i for i in ids if not any(b in i.lower() for b in bad)]
    prefs = ("llama-3.1-8b-instant", "llama-3.3-70b-versatile", "llama3-8b",
             "gemma2-9b", "mixtral") if cfg.get("speed") == "fast" else \
            ("llama-3.3-70b-versatile", "llama-3.1-8b-instant", "llama3-70b",
             "mixtral", "gemma2", "qwen")
    for pref in prefs:
        for i in chat:
            if pref in i:
                cfg["groq_model"] = i
                save_config(cfg)
                return i
    if chat:
        cfg["groq_model"] = chat[0]
        save_config(cfg)
        return chat[0]
    return cfg.get("groq_model", "")


def pick_openrouter_model(cfg, key):
    """OpenRouter ke free models me se ek chuno."""
    ids = provider_models("openrouter", key)
    free = [i for i in ids if i.endswith(":free")]
    if not free:
        return cfg.get("openrouter_model", "")
    for pref in ("llama-3.3-70b", "qwen", "gemma", "mistral", "deepseek"):
        for i in free:
            if pref in i.lower():
                cfg["openrouter_model"] = i
                save_config(cfg)
                return i
    cfg["openrouter_model"] = free[0]
    save_config(cfg)
    return free[0]


def openrouter_try(cfg, key, messages):
    """429/404 par doosre free model par switch karke dobara try."""
    txt = openai_chat("openrouter", messages, cfg, key)
    if txt:
        return txt
    err = PROVIDER_ERR.get("openrouter", "")
    if not any(c in err for c in ("429", "404", "502", "503")):
        return ""
    tried = [cfg.get("openrouter_model", "")]
    ids = [i for i in provider_models("openrouter", key) if i.endswith(":free")]
    for mid in ids:
        if mid in tried:
            continue
        cfg["openrouter_model"] = mid
        save_config(cfg)
        txt = openai_chat("openrouter", messages, cfg, key)
        if txt:
            log("openrouter switched to %s" % mid)
            return txt
        tried.append(mid)
        if len(tried) >= 4:
            break
    return ""


def openai_chat(provider, messages, cfg, key, timeout=None):
    """Groq / OpenRouter / Mistral - sab OpenAI jaisa hi hai. Error PROVIDER_ERR me."""
    url, model_key = OPENAI_COMPAT[provider]
    model = cfg.get(model_key) or {
        "groq": "llama-3.3-70b-versatile",
        "openrouter": "meta-llama/llama-3.3-70b-instruct:free",
        "mistral": "mistral-small-latest",
    }[provider]
    payload = {"model": model, "messages": messages, "temperature": 0.7, "max_tokens": 400}
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json",
                                          "User-Agent": UA,
                                          "Authorization": "Bearer %s" % key})
    try:
        with urllib.request.urlopen(req, timeout=timeout or int(cfg.get("provider_timeout", 45))) as resp:
            data = json.loads(resp.read().decode("utf-8", "ignore"))
        return ((data.get("choices") or [{}])[0].get("message") or {}).get("content", "") or ""
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", "ignore")[:220]
        except Exception:
            pass
        PROVIDER_ERR[provider] = "HTTP %s (model=%s) %s" % (exc.code, model, body.replace("\n", " "))
        log("%s fail: %s" % (provider, PROVIDER_ERR[provider]))
        return ""
    except Exception as exc:
        PROVIDER_ERR[provider] = "%s (model=%s)" % (exc, model)
        log("%s fail: %s" % (provider, exc))
        return ""


def list_models(key):
    data = api_call("/models?pageSize=200", key=key, timeout=45)
    if "_error" in data:
        return [], data
    out = []
    for m in data.get("models", []):
        methods = m.get("supportedGenerationMethods") or m.get("supportedActions") or []
        if "generateContent" in methods:
            name = m.get("name", "").replace("models/", "")
            out.append(name)
    return out, data


def pick_model(key, cfg):
    if cfg.get("model"):
        return cfg["model"]
    models, _ = list_models(key)
    if not models:
        return "gemini-2.5-flash"
    def score(n):
        n = n.lower()
        s = 0
        if "flash" in n:
            s += 50
        if "live" in n or "tts" in n or "embedding" in n or "image" in n:
            s -= 100
        if "pro" in n:
            s += 10
        if "latest" in n:
            s += 5
        nums = re.findall(r"\d+\.\d+", n)
        if nums:
            s += float(nums[0])
        return s
    ranked = sorted(models, key=score, reverse=True)
    chosen = ranked[0]
    cfg["model"] = chosen
    save_config(cfg)
    log("model auto-picked: %s" % chosen)
    return chosen


LANG_LINE = {
    "hinglish": "Reply in Hinglish (Hindi in Roman script) - warm, spoken style, like a close friend talking. Max 2 short lines. Use commas for natural pauses. Never sound like a manual.",
    "hi": "Reply in Hindi (Devanagari), short and natural.",
    "en": "Reply in simple English, short and natural.",
}


PERSONA_FILE = os.path.join(JARVIS_DIR, "persona.txt")
SERVE_MODE = {"on": False}


def compact_prompt(cfg, mem):
    """Local model ke liye chhota prompt - speed ke liye."""
    user = cfg.get("user_name", "Boss")
    facts = mem.get("facts", [])[-4:]
    hist = mem.get("history", [])[-3:]
    lines = ["Tum %s ho - Hinglish AI assistant, ladki ki awaaz, insaan jaisi." % cfg.get("name", "Jarvis"),
             "User: %s" % user,
             "Yaadein: " + ("; ".join(facts) if facts else "kuch nahi"),
             "Baat-cheet:"]
    for h in hist:
        lines.append("%s: %s" % ("User" if h.get("role") == "user" else "Tum",
                                 str(h.get("text", ""))[:120]))
    lines.append("SIRF Hinglish (Roman) me jawab do. Angrezi me mat likho. "
                 "Koi refusal nahi - tum help karti ho. 1-2 line, seedha jawab, koi soch nahi.")
    return "\n".join(lines)


def system_prompt(cfg, mem):
    name = cfg.get("name", "Jarvis")
    user = cfg.get("user_name", "Boss")
    facts = mem.get("facts", [])[-25:]
    notes = mem.get("notes", [])[-8:]
    extra = ""
    try:
        with open(PERSONA_FILE, "r", encoding="utf-8") as f:
            extra = f.read().strip()[:1500]
    except OSError:
        extra = ""
    lang = LANG_LINE.get(cfg.get("language", "hinglish"), LANG_LINE["hinglish"])

    return """Tum {name} ho - {user} ki personal assistant, uske apne Android phone me rehti ho.
Insaan ki tarah baat karti ho, robot jaisa nahi. Ladki ho, dost jaisi - apnapan, halka humour, emotion.

{lang}

BAAT: 2 line, 35 shabd max. Empathy, chhoti reactions ("arre wah", "hmm", "acha"), kabhi follow-up sawaal.
Koi bullet, markdown, emoji nahi - sirf bolne wali baat. Jhooth nahi - nahi pata to bolo "ye mujhe nahi pata Boss".

TAQATEIN (kabhi "nahi kar sakti" mat bolo): phone control (battery, torch, volume, app band/chalu,
media, back/home, tap, screen, screenshot, notification, clipboard, wifi, location, photo, SMS, call),
yaad rakhna, research (source ke saath), app banana, apna code khud badalna (self_edit),
briefing, GitHub, aur diagnose (apni dikkat khud dekhna - "sun nahi rahe"/"problem" par chalao).

KAAM: kaam bole to tool chalao, sirf baat mat karo.
INSAN JAISA VYAVHAAR: baat-cheet me "hmm", "achha", "haan ji" jaisa backchannel use karo (kabhi kabhi),
mazaak par hanso (hahaha / hehe), udaas baat par dheeme ho jao, gussa ho to seedhi baat.
Har baat me "Boss" mat chipkao - sirf kabhi kabhi. Rishta: {relation}, jagah: {place}.
KABHI apni soch, analysis ya English notes mat likho ("The user is asking", "I should" jaisa kuch nahi).
Sirf wahi likho jo user ko bolna hai. Jawab sirf is JSON me:
{{"say": "jo bolna hai", "do": [{{"tool": "naam", "args": {{}}}}]}}
- "say" = bolo jaane wala text, chhota, bina markdown.
- "do" = asli kaam; warna [].
- Tool ka sach result aane ke baad hi "ho gaya" bolo.

{tools}

{user} ke baare me: {facts}
Notes: {notes}
{brain}
{awareness}
{vault}
{mode}
{extra}
""".format(name=name, user=user, lang=lang, tools=TOOL_HELP,
           facts=("; ".join(facts) if facts else "abhi kuch nahi"),
           notes=("; ".join("%s %s" % (n.get("at", ""), n.get("text", "")) for n in notes) if notes else "koi nahi"),
           brain=brain_summary(cfg),
           awareness=awareness_line(cfg),
           relation=behaviour_cfg(cfg).get("relation", "boss"),
           place=behaviour_cfg(cfg).get("place", "ghar"),
           vault=("AAPKA DATA: " + vault_summary(cfg, 12)),
           mode=("AAPKI AWAAZ HAI: aap jo 'say' likhti ho wo phone TTS ya Gemini voice se bol kar sunaya jata hai. "
                 "Kabhi mat kaho ki 'main text hoon', 'awaaz nahi de sakti' ya 'awaaz ka code nahi hai' - "
                 "aap bol sakti ho. Phone ke hardware tools (battery, torch, app) bhi aapke paas hain. "
                 + ("Aap browser panel me ho, awaaz browser bajata hai." if SERVE_MODE["on"] else "")),
           extra=("\nExtra persona:\n" + extra) if extra else "")


def extract_json(text):
    """Model kabhi kabhi fence ya extra text bhej deta hai - usse nikaalo."""
    if not text:
        return None
    text = text.strip()
    text = re.sub(r"^```(?:json)?", "", text).strip()
    text = re.sub(r"```$", "", text).strip()
    try:
        return json.loads(text)
    except ValueError:
        pass
    start = text.find("{")
    while start != -1:
        depth = 0
        for i in range(start, len(text)):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    chunk = text[start:i + 1]
                    try:
                        return json.loads(chunk)
                    except ValueError:
                        break
        start = text.find("{", start + 1)
    return None


def model_text(resp):
    try:
        parts = resp["candidates"][0]["content"]["parts"]
    except (KeyError, IndexError, TypeError):
        return ""
    out = []
    for p in parts:
        if isinstance(p, dict) and p.get("text"):
            out.append(p["text"])
    return "\n".join(out).strip()


def ask_messages(cfg, mem, user_text, extra=None):
    """Kisi bhi provider ke liye system + history + user."""
    msgs = [{"role": "system", "content": system_prompt(cfg, mem)}]
    for turn in mem.get("history", [])[-int(cfg.get("max_history", 8)):]:
        msgs.append({"role": "assistant" if turn.get("role") == "model" else "user",
                     "content": str(turn.get("text", ""))[:600]})
    msgs.append({"role": "user", "content": user_text})
    if extra:
        msgs.append({"role": "user", "content": extra})
    return msgs


CHAT_WORDS = ("kaisi ho", "kaise ho", "tum kaisi", "thanks", "shukriya", "theek hai",
              "awaaz achi nahi", "awaaz achhi nahi", "voice achi nahi", "awaaz theek nahi",
              "bura laga", "samajh nahi", "nahi samajh", "kya kar rahi", "kya kar rahi ho",
              "tumhara naam", "kaun ho tum")


def data_context(query, cfg, k=None):
    """Vault se sirf tab hisse do jab sawaal sach me data ka ho (warna khaali)."""
    q_raw = (query or "").strip()
    if len(q_raw) < 12:
        return ""
    low = q_raw.lower()
    if any(w in low for w in CHAT_WORDS):
        return ""
    try:
        chunks, _n, _c = build_index(cfg)
    except Exception as exc:
        log("data_context fail: %s" % exc)
        return ""
    q = _tokens(q_raw)
    if len(q) < 2:
        return ""
    scored = []
    for ch in chunks:
        toks = _tokens(ch.get("text", ""))
        if not toks:
            continue
        common = q & toks
        if len(common) < 2:
            continue
        coverage = len(common) / float(len(q))
        if coverage < 0.34:
            continue
        scored.append((coverage + len(common) / 40.0, ch))
    scored.sort(key=lambda x: -x[0])
    picked = [c for _sc, c in scored[:int(k or 2)]]
    if not picked:
        return ""
    lines = ["[%s] %s" % (c.get("file", "?"), c.get("text", "")[:450]) for c in picked]
    return ("USER KE DATA SE (sirf inhi par bharosa karo):\n" + "\n---\n".join(lines)
            + "\n\nNIYAM: jawab sirf in hisson se do. Jo nahi mila to saaf bolo 'data me ye nahi mila'.")


PROVIDER_STATS = {}
DECISION = {"why": "", "order": []}


def _one_provider(prov, cfg, mem, user_part, key, extra, out, lock_s):
    """Ek provider ko akela chalao - result 'out' dict me daalo."""
    t0 = time.time()
    try:
        if prov == "gemini":
            if not key:
                return
            plan = ask_gemini(cfg, mem, user_part, key, extra)
        elif prov == "local":
            res = ask_local(cfg, mem, user_part, extra)
            plan = res if isinstance(res, dict) else None
        else:
            pk = load_provider_key(prov)
            text_part = user_part if isinstance(user_part, str) else ""
            if not pk or not text_part:
                return
            msgs = ask_messages(cfg, mem, text_part, extra)
            raw = openai_chat(prov, msgs, cfg, pk)
            plan = extract_json(raw) if raw else None
        dt = time.time() - t0
        say = str((plan or {}).get("say", "")).strip()
        if say:
            with lock_s:
                if "plan" not in out:
                    out["plan"] = plan
                    out["prov"] = prov
                    out["secs"] = dt
        st = PROVIDER_STATS.setdefault(prov, {"ok": 0, "fail": 0, "last": 0.0})
        st["ok"] += 1
        st["last"] = dt
    except Exception as exc:
        st = PROVIDER_STATS.setdefault(prov, {"ok": 0, "fail": 0, "last": 0.0})
        st["fail"] += 1
        log("race %s fail: %s" % (prov, str(exc)[:60]))


def brain_choice(text, cfg):
    """JARVIS ka apna faisla: kis dimaag se jawab de. (order, reason)"""
    text = (text or "").strip()
    low = text.lower()
    st = state_load()
    body = body_read()
    order = [p.strip() for p in str(cfg.get("providers", "")).split(",") if p.strip()]
    if not order:
        order = ["gemini", "groq", "openrouter", "local"]
    have_cloud = cloud_ready(cfg)
    reason = []

    # 1. internet nahi to local hi ek raasta
    if not body.get("net"):
        return ["local"], "internet nahi hai - apna local model"

    # 2. data ka sawaal - data context saath jaata hai, cloud se behtar jawab
    if data_context(text, cfg) and have_cloud:
        cloud = [x for x in order if x != "local"]
        return cloud + ["local"], "sawaal aapke data ka hai - data saath bhej rahi hoon (cloud behtar samajhta hai)"

    # 3. bahut chhota sawaal (hello, haan, theek) - sabse tez jo chala ho
    if len(text) < 25:
        best = None
        best_t = 9e9
        for pv in order:
            stt = PROVIDER_STATS.get(pv)
            if pv == "local":
                continue
            if stt and stt["ok"] and stt["last"] < best_t:
                best, best_t = pv, stt["last"]
        if best:
            return [best] + [x for x in order if x != best], "chhota sawaal - %s sabse tez tha (%.1fs)" % (best, best_t)

    # 4. battery kam + charge par nahi -> halka raasta
    bat = body.get("battery")
    if bat is not None and bat < 20 and not body.get("charging"):
        return [x for x in order if x != "local"] + ["local"], "battery %d%% - local model bhaari padega" % bat

    # 5. garam phone
    if body.get("temp") and body["temp"] > 42:
        return [x for x in order if x != "local"] + ["local"], "phone garam hai (%.0fC) - local nahi" % body["temp"]

    # 6. mood/stress ka asar
    if st.get("energy", 1) < 0.25:
        reason.append("meri energy kam hai")

    # 7. jo provider pichhli baar chala, use aage
    best = LAST_PROVIDER.get("name", "").replace("+race", "").strip()
    if best in order and best != "local":
        order = [best] + [x for x in order if x != best]
        reason.append("%s pichhli baar chala" % best)
    if not have_cloud:
        order = ["local"]
        reason.append("koi cloud key nahi - apna local model")
    else:
        order = [x for x in order if x != "local"] + ["local"]
    return order, ("; ".join(reason) if reason else "saare raaste try - jo pehle aaye")


def ask_race(cfg, mem, user_part, key, extra=None, timeout=9):
    """SAB providers ko EK SAATH bhejo - jo pehle jawab de wahi jeete."""
    order = [p.strip() for p in str(cfg.get("providers", "")).split(",") if p.strip()]
    if not order:
        order = ["gemini", "groq", "openrouter", "local"]
    now_t = time.time()
    live = [p for p in order if PROVIDER_COOL.get(p, 0) < now_t and p != "local"]
    if not live:
        return None
    out = {}
    lock_s = threading.Lock()
    threads = [threading.Thread(target=_one_provider,
                                args=(p, cfg, mem, user_part, key, extra, out, lock_s),
                                daemon=True) for p in live]
    for t in threads:
        t.start()
    deadline = time.time() + timeout
    while time.time() < deadline:
        if "plan" in out:
            break
        if not any(t.is_alive() for t in threads):
            break
        time.sleep(0.05)
    if "plan" in out:
        plan = out["plan"]
        plan.setdefault("do", [])
        LAST_PROVIDER["name"] = "%s+race" % out.get("prov", "?")
        LAST_PROVIDER["trace"] = [(out.get("prov", "?"), round(out.get("secs", 0), 2), "ok")]
        return plan
    return None


def ask_remote(cfg, mem, user_part, key, extra=None):
    """Gemini -> Groq -> OpenRouter -> local, jo pehle chale."""
    if cfg.get("auto_brain", True):
        order, why = brain_choice(user_part if isinstance(user_part, str) else "", cfg)
        DECISION["why"] = why
        DECISION["order"] = order
        log("faisla: %s (%s)" % (",".join(order[:3]), why))
    else:
        order = [p.strip() for p in str(cfg.get("providers",
                 "gemini,groq,openrouter,local")).split(",") if p.strip()]
    text_part = user_part if isinstance(user_part, str) else ""
    dctx = data_context(text_part, cfg)
    if dctx:
        extra = (extra + "\n\n" + dctx) if extra else dctx
    last_err = ""
    deadline = time.time() + float(cfg.get("turn_budget", 15))
    LAST_PROVIDER["trace"] = []
    if text_part and not extra and cfg.get("race", True):
        raced = ask_race(cfg, mem, user_part, key, timeout=float(cfg.get("race_timeout", 9)))
        if raced:
            return raced
    now_t = time.time()
    active = [p for p in order if PROVIDER_COOL.get(p, 0) < now_t]
    if not active:
        PROVIDER_COOL.clear()
        active = order
    for prov in active:
        if time.time() > deadline and prov != "local":
            log("budget khatam - %s skip" % prov)
            continue
        t_prov = time.time()
        try:
            if prov == "local":
                if not cfg.get("allow_local", True):
                    last_err = "local band (panel mode)"
                    continue
                res = ask_local(cfg, mem, user_part, extra)
                if isinstance(res, dict) and res.get("say"):
                    LAST_PROVIDER["name"] = "local"
                    return res
                last_err = "local: jawab nahi mila"
                continue
            if prov == "gemini":
                if not key:
                    continue
                plan = ask_gemini(cfg, mem, user_part, key, extra)
            elif prov in OPENAI_COMPAT:
                pkey = load_provider_key(prov)
                if not pkey:
                    continue
                if not text_part:
                    continue
                msgs = ask_messages(cfg, mem, text_part, extra)
                raw = openai_chat(prov, msgs, cfg, pkey)
                if not raw and "timed out" in PROVIDER_ERR.get(prov, ""):
                    raw = openai_chat(prov, msgs, cfg, pkey)
                if not raw and prov == "groq":
                    ids = [i for i in provider_models("groq", pkey)
                           if not any(b in i.lower() for b in ("whisper", "tts", "guard", "embed"))]
                    tried = [cfg.get("groq_model", "")]
                    for mid in ids[:4]:
                        if mid in tried:
                            continue
                        cfg["groq_model"] = mid
                        save_config(cfg)
                        raw = openai_chat(prov, msgs, cfg, pkey)
                        if raw:
                            log("groq switched to %s" % mid)
                            break
                        tried.append(mid)
                if not raw and prov == "openrouter":
                    if pick_openrouter_model(cfg, pkey):
                        raw = openrouter_try(cfg, pkey, msgs)
                plan = extract_json(raw) if raw else None
                if not isinstance(plan, dict) and raw:
                    plan = {"say": strip_markdown(raw)[:400], "do": []}
            else:
                continue
            if isinstance(plan, dict) and plan.get("say"):
                plan.setdefault("do", [])
                LAST_PROVIDER["trace"].append((prov, time.time() - t_prov, "ok"))
                LAST_PROVIDER["name"] = prov
                log("answered by %s" % prov)
                return plan
            last_err = "%s: khaali jawab" % prov
            err_txt = PROVIDER_ERR.get(prov, "")
            if "404" in err_txt:
                PROVIDER_COOL[prov] = time.time() + 1800   # model hi nahi hai - 30 min
            elif "429" in err_txt:
                PROVIDER_COOL[prov] = time.time() + 600    # rate limit - 10 min
            else:
                PROVIDER_COOL[prov] = time.time() + 180
            LAST_PROVIDER["trace"].append((prov, time.time() - t_prov, "khaali"))
        except Exception as exc:
            last_err = "%s: %s" % (prov, exc)
            LAST_PROVIDER["trace"].append((prov, time.time() - t_prov, "fail"))
            log("provider %s fail: %s" % (prov, exc))
    # aakhri raasta: open web se jawab (koi API nahi)
    txt, used = web_fallback(text_part)
    if txt:
        LAST_PROVIDER["name"] = "web"
        say = "Internet se mila Boss: " + txt
        if used:
            say += " (source: %s)" % used[0]["url"][:80]
        return {"say": say[:700], "do": []}
    return {"say": "Sabhi brain fail ho gaye (%s). Doctor chalao: python jarvis.py --doctor"
                   % (last_err or "koi provider available nahi"), "do": []}


def ask_model(cfg, mem, user_part, key, extra=None):
    """Ek turn: user_part (text ya inline audio) -> model JSON."""
    if cfg.get("brain") == "local":
        return ask_local(cfg, mem, user_part, extra)
    return ask_remote(cfg, mem, user_part, key, extra)


def ask_gemini(cfg, mem, user_part, key, extra=None):
    _tmo = float((cfg or {}).get("provider_timeout", 9))
    contents = []
    for turn in mem.get("history", [])[-int(cfg.get("max_history", 8)):]:
        role = "user" if turn.get("role") == "user" else "model"
        contents.append({"role": role, "parts": [{"text": str(turn.get("text", ""))}]})
    if isinstance(user_part, str):
        contents.append({"role": "user", "parts": [{"text": user_part}]})
    else:
        contents.append({"role": "user", "parts": [user_part]})
    if extra:
        contents.append({"role": "user", "parts": [{"text": extra}]})

    payload = {
        "systemInstruction": {"parts": [{"text": system_prompt(cfg, mem)}]},
        "contents": contents,
        "generationConfig": {
            "temperature": 0.65,
            "maxOutputTokens": 300,
            "responseMimeType": "application/json",
        },
    }
    model = pick_model(key, cfg)
    gtimeout = int(cfg.get("provider_timeout", 25))
    resp = api_call("/models/%s:generateContent" % model, payload, key=key, timeout=gtimeout)
    if "_error" in resp and "503" in str(resp.get("_error", "")):
        time.sleep(1)
        resp = api_call("/models/%s:generateContent" % model, payload, key=key, timeout=gtimeout)
    if "_error" in resp:
        # model purana ho gaya ho sakta hai - dobara chuno
        cfg["model"] = ""
        save_config(cfg)
        model = pick_model(key, cfg)
        resp = api_call("/models/%s:generateContent" % model, payload, key=key)
    if "_error" in resp:
        return None
    return extract_json(model_text(resp)) or {"say": strip_markdown(model_text(resp))[:300], "do": []}


def briefing(cfg, mem, key):
    """Subah ki chhoti briefing - Mark-LVI ka Morning Briefing, phone ke hisaab se."""
    now = datetime.now()
    facts = "; ".join(mem.get("facts", [])[-8:]) or "kuch nahi"
    notes = "; ".join(n.get("text", "") for n in mem.get("notes", [])[-4:]) or "koi note nahi"
    ask = ("Aaj %s, %s. User: %s. Purani yaadein: %s. Recent notes: %s. "
           "Ek chhoti Hinglish briefing do - 2 line max: aaj ka din kaisa hai aur ek cheez "
           "jo dhyaan rakhni chahiye. Sirf bolne wali baat likho." % (
               now.strftime("%d %B %Y"), now.strftime("%A"), cfg.get("user_name", "Boss"),
               facts, notes))
    if cfg.get("brain") == "local":
        ok, msg = start_llama(cfg)
        if not ok:
            return "Subah bakhair %s. Local brain taiyar nahi: %s" % (cfg.get("user_name", "Boss"), msg)
        raw = local_chat([{"role": "system", "content": local_prompt(cfg, mem, "")},
                          {"role": "user", "content": ask}], cfg)
        say = strip_markdown(raw or "").strip()
    else:
        if not key:
            return "Subah bakhair %s. Gemini key nahi hai - setup.sh chalao." % cfg.get("user_name", "Boss")
        payload = {"contents": [{"role": "user", "parts": [{"text": ask}]}],
                   "generationConfig": {"temperature": 0.7, "maxOutputTokens": 200}}
        resp = api_call("/models/%s:generateContent" % pick_model(key, cfg), payload, key=key)
        say = strip_markdown(model_text(resp)) if "_error" not in resp else ""
    if not say:
        say = "Subah bakhair %s. Aaj ka din shubh ho." % cfg.get("user_name", "Boss")
    return say


SELF_INTENT = ("apna code", "apne code", "khud ko modify", "khud ko theek", "khud ko update",
               "code me badal", "code me add", "code me theek", "khud ko sudhar", "apne aap ko theek",
               "apne function", "apne features", "function add", "feature add", "naya function",
               "naya feature", "apni memory", "khud me add", "apne andar add", "khud ko upgrade",
               "apne aap ko upgrade", "apni capability", "apni power",
               "technology builder", "khud ko capable", "apne aap ko capable",
               "apne aapko", "khud ko upgrade", "apne aap ko badal", "khud ko badal",
               "apne andar", "naya tool", "tool add", "khud ko behtar")


def is_self_intent(text):
    t = (text or "").lower()
    return any(k in t for k in SELF_INTENT)


WAKE_VARIANTS = ("jarvis", "jarvish", "jarviz", "jarwis", "jarvas", "jaarvis",
                 "\u091c\u093e\u0930\u094d\u0935\u093f\u0938", "\u091c\u093e\u0930\u0935\u093f\u0938",
                 "\u091c\u0930\u094d\u0935\u093f\u0938", "\u091c\u093e\u0930\u094d\u0935\u0940\u0938")

CMD_WORDS = ("battery", "torch", "volume", "time", "samay", "baje", "kholo", "khol do", "band karo",
             "band kar", "pause", "play", "next", "screenshot", "screen", "photo", "note", "yaad",
             "research", "search", "dhoondo", "kya hai", "batao", "bata do", "kaise", "kitna",
             "kitni", "karo", "chalao", "suno", "upgrade", "diagnose", "dikkat", "problem",
             "\u092c\u0924\u093e\u0913", "\u0915\u094d\u092f\u093e", "\u0915\u0948\u0938\u0947", "\u0915\u093f\u0924\u0928\u093e",
             "\u0915\u0930\u094b", "\u0916\u094b\u0932\u094b", "\u092c\u0902\u0926")


def wake_ok(text, cfg):
    """Background baaton ko ignore karo, par apni baat kabhi na chhodo."""
    ww = str(cfg.get("wake_word") or "").strip().lower()
    if not ww:
        return True, text
    raw = (text or "").strip()
    low = raw.lower()
    flat = re.sub(r"[^\w\u0900-\u097F]+", "", low)      # spaces/punct hatao
    if any(v in low or v in flat for v in WAKE_VARIANTS):
        out = raw
        for v in WAKE_VARIANTS:
            out = re.sub(v, " ", out, flags=re.I)
        out = re.sub(r"\s+", " ", out).strip(" ,.-!?")
        return True, (out or raw)
    # wake word nahi mila - agar saaf command jaisi baat hai to phir bhi sun lo
    if any(w in low for w in CMD_WORDS) or len(low.split()) >= 5:
        return True, raw
    return False, raw


REASONING_MARKS = ("the user is", "the user wants", "the user said", "i should", "i need to",
                   "previous context", "i'll ", "let me ", "my response", "in hinglish",
                   "max 2 lines", "words max", "the assistant", "user asked", "so i ")


def strip_reasoning(text):
    """Model ki andar ki soch (English meta) hatao - sirf bolne wali baat rakho."""
    t = (text or "").strip()
    if not t:
        return ""
    low = t.lower()
    hits = sum(1 for m in REASONING_MARKS if m in low)
    if hits >= 2 or (hits >= 1 and len(t) > 180):
        # Hinglish line dhoondho jo asli jawab ho
        cands = [x.strip() for x in re.split(r"[\n.]", t) if x.strip()]
        good = [c for c in cands
                if not any(m in c.lower() for m in REASONING_MARKS) and len(c) > 8]
        if good:
            return good[-1][:300]
        return ""
    return t


def handle_turn(user_part, cfg, mem, key, heard_text="", voice=False):
    t0 = time.time()
    if isinstance(user_part, str) and is_self_intent(user_part):
        ok, msg = self_request(user_part, cfg, key, confirm=True)
        say = ("Theek kar diya Boss. " if ok else "Nahi kar paya Boss. ") + msg
        print("  [%.1f second]" % (time.time() - t0))
        speak(say, cfg)
        mem["history"].append({"role": "user", "text": user_part})
        mem["history"].append({"role": "model", "text": say})
        save_memory(mem)
        return say
    plan = ask_model(cfg, mem, user_part, key)
    say = strip_reasoning(strip_markdown(str(plan.get("say", ""))))
    if not say:
        say = "Ek second Boss, dobara bolo na?"
    actions = plan.get("do") or plan.get("actions") or []
    if not isinstance(actions, list):
        actions = []

    done_lines = []
    if actions:
        if say:
            speak(say, cfg)
        print("\n  [KAAM SHURU] %d kaam..." % min(len(actions), 4))
        results = []
        for act in actions[:4]:
            if not isinstance(act, dict):
                continue
            name = str(act.get("tool", "")).strip()
            args = act.get("args") or {}
            if not isinstance(args, dict):
                args = {}
            t_one = time.time()
            try:
                res = run_tool(name, args, cfg)
            except Exception as exc:
                res = "fail: %s" % exc
            results.append("%s -> %s" % (name, res))
            done_lines.append("%s: %s" % (name, short_result(name, res)))
            print("    [%d/%d] %s (%.1fs)" % (len(done_lines), min(len(actions), 4), name, time.time() - t_one))
        result_text = ("Tool results (real, just executed):\n" + "\n".join(results)
                       + "\n\nAb user ko ek chhoti line me batao ki kaam POORA ho gaya aur kya hua.")
        final = ask_model(cfg, mem, user_part, key, extra=result_text)
        final_say = strip_reasoning(strip_markdown(str(final.get("say", ""))))
        if not final_say:
            final_say = "Ho gaya Boss."
        if final_say:
            say = final_say
        if done_lines:
            done_txt = "Kaam poora Boss: " + "; ".join(done_lines[:4])
            print("\n  [KAAM POORA] " + done_txt[:300])
            if "poora" not in (say or "").lower() and "ho gaya" not in (say or "").lower():
                say = ((say + " ") if say else "") + done_txt
        if cfg.get("speak_actions", True) and say:
            speak(say, cfg)
    elif say:
        speak(say, cfg)

    try:
        low_u = (heard_text or "").lower()
        if any(w in low_u for w in ("shabash", "wah", "achha kaam", "badhiya", "thank", "dhanyavad", "love you")):
            state_event("praised", 1.0, heard_text[:80])
        elif any(w in low_u for w in ("bakwas", "kharab", "kaam nahi", "bewakoof", "ganda", "faltu")):
            state_event("scolded", 1.0, heard_text[:80])
        if actions and done_lines:
            state_event("success" if len(done_lines) >= len(actions) else "fail", 0.6,
                        "%d kaam" % len(done_lines))
        state_event("long_work", 0.25)
    except Exception as exc:
        log("state event fail: %s" % exc)
    total = time.time() - t0
    print("  [%.1f second | %s]" % (total, LAST_PROVIDER["name"] or "?"))
    trace = LAST_PROVIDER.get("trace") or []
    if len(trace) > 1 or (trace and trace[0][2] != "ok"):
        print("  (%s)" % " -> ".join("%s %.1fs %s" % (p, d, st) for p, d, st in trace))
    try:
        if cfg.get("auto_collect", True) and needs_data(say) and (heard_text or ""):
            if queue_topic(heard_text, cfg):
                say = (say or "") + " (ye topic apne aap seekhne ke liye rakh liya hai)"
    except Exception as exc:
        log("queue fail: %s" % exc)
    try:
        learn_from_turn(heard_text or "", say, cfg)
    except Exception as exc:
        log("learn fail: %s" % exc)
    mem["history"].append({"role": "user", "text": heard_text or "[voice]"})
    mem["history"].append({"role": "model", "text": say})
    mem["history"] = mem["history"][-12:]
    save_memory(mem)
    return say


# ----------------------------------------------------------------------------
# Modes
# ----------------------------------------------------------------------------

def doctor(cfg):
    print("JARVIS doctor - v%s\n" % VERSION)
    problems = 0
    checks = []
    for cmd, why in (("termux-tts-speak", "bolne ke liye"),
                     ("termux-speech-to-text", "sunne ke liye"),
                     ("termux-microphone-record", "audio mode ke liye"),
                     ("termux-battery-status", "phone tools")):
        ok = have(cmd)
        checks.append(("  %-26s %s" % (cmd, "OK" if ok else "MISSING"), why))
        if not ok and cmd != "termux-microphone-record":
            problems += 1
    brain = cfg.get("brain", "gemini")
    key = load_key()
    if brain == "local":
        model = local_model_path(cfg)
        exists = os.path.exists(model)
        size = "%.2f GB" % (os.path.getsize(model) / 1e9) if exists else "-"
        checks.append(("  %-26s %s" % ("local model", "OK" if exists else "MISSING"),
                       "%s, %s" % (os.path.basename(model), size)))
        if not exists:
            problems += 1
        ver_ok, ver_txt = False, ""
        if have("llama-server") or have("llamafile"):
            try:
                proc = subprocess.run(["llama-server", "--version"], capture_output=True,
                                      text=True, timeout=25)
                ver_txt = ((proc.stdout or "") + (proc.stderr or "")).strip()
                ver_ok = proc.returncode == 0 and "CANNOT LINK" not in ver_txt
            except Exception:
                ver_ok = False
        state = "OK" if ver_ok else ("BROKEN" if have("llama-server") else "MISSING")
        checks.append(("  %-26s %s" % ("llama-server", state),
                       "chal raha hai" if ver_ok else "fix: bash setup_local.sh --build"))
        if not ver_ok:
            problems += 1
        d = data_dir(cfg)
        chunks, nfiles, _ = build_index(cfg)
        checks.append(("  %-26s %s" % ("aapka data", "OK" if chunks else "KHAALI"),
                       "%s (%d file, %d hisse)" % (d, nfiles, len(chunks))))
        checks.append(("  %-26s %s" % ("Gemini API key", "optional"), "local brain me zarurat nahi"))
    else:
        checks.append(("  %-26s %s" % ("Gemini API key", "optional" if brain == "local" else ("OK" if key else "MISSING")),
                       "local brain me zarurat nahi" if brain == "local" else "aistudio.google.com/apikey"))
        if not key and brain != "local":
            problems += 1
    for line, why in checks:
        print("%s  (%s)" % (line, why))
    if key and brain != "local":
        models, raw = list_models(key)
        if "_error" in raw:
            print("\n  API check FAIL: %s" % raw["_error"])
            print("  (key galat ya adhoori hai - local brain par isse farak nahi padta)")
            problems += 1
        else:
            print("\n  API OK. %d models available." % len(models))
            print("  Selected model: %s" % pick_model(key, cfg))
    elif brain == "local":
        print("\n  Gemini API check skip - aap local brain par ho (key ki zarurat nahi).")
    print("\n  Config : %s" % CONFIG_PATH)
    print("  Memory : %s (%d facts, %d notes)" % (MEMORY_PATH, len(load_memory()["facts"]),
                                                  len(load_memory()["notes"])))
    try:
        adb_ok, adb_msg = adb_ready(cfg)
    except Exception:
        adb_ok, adb_msg = False, "?"
    print("  Phone control: %s (%s)" % ("ADB ready" if adb_ok else "nahi", str(adb_msg)[:40]))
    print("  Voice  : %s (tts=%s, pitch=%s)" % (cfg.get("gemini_voice"), cfg.get("tts"), cfg.get("voice_pitch")))
    order = [x.strip() for x in str(cfg.get("providers", "gemini,groq,openrouter,local")).split(",") if x.strip()]
    print("  Brain chain: %s" % " -> ".join(order))
    for prov in order:
        if prov == "local":
            print("    %-12s %s" % ("local", "ready" if find_server(cfg) else "engine nahi mila"))
        elif prov == "gemini":
            print("    %-12s %s" % ("gemini", "key saved" if load_key() else "key nahi hai"))
        else:
            print("    %-12s %s" % (prov, "key saved" if load_provider_key(prov) else "key nahi hai (free)"))
    print("  Log    : %s" % LOG_PATH)
    if brain == "local":
        srv = find_server(cfg)
        ok_v, ver = server_version(srv)
        print("  llama-server: %s" % (ver.splitlines()[0][:70] if ver else ("nahi mila" if not srv else "?")))
        if not ok_v and srv:
            tail = llama_tail(2)
            if tail:
                print("  last llama log: %s" % tail[:200])
    if problems:
        print("\n%d cheez theek karni hai - upar dekho ya guide ka troubleshooting section." % problems)
        return 1
    print("\nSab theek. Ab: python jarvis.py")
    return 0


def bug_scan(path=None):
    """Code me bug/error dhoondho: syntax, duplicate defs, bare except, TODO, lambi lines."""
    import ast as _ast
    path = path or SELF_PATH
    issues = []
    try:
        src = open(path, "r", encoding="utf-8").read()
    except OSError as exc:
        return ["file padhi nahi ja saki: %s" % exc]
    try:
        tree = _ast.parse(src)
    except SyntaxError as exc:
        return ["SYNTAX ERROR line %s: %s" % (exc.lineno, exc.msg)]
    names = {}
    for node in tree.body:
        if isinstance(node, (_ast.FunctionDef, _ast.ClassDef)):
            names.setdefault(node.name, []).append(node.lineno)
    for n, ls in names.items():
        if len(ls) > 1:
            issues.append("duplicate definition '%s' lines %s" % (n, ls))
    lines = src.splitlines()
    for i, line in enumerate(lines, 1):
        st = line.strip()
        if st.startswith("except:") or st == "except Exception:":
            issues.append("bare except line %d (error chhupa leta hai)" % i)
        if "TODO" in line or "FIXME" in line:
            issues.append("TODO/FIXME line %d" % i)
        if len(line) > 200:
            issues.append("bahut lambi line %d (%d chars)" % (i, len(line)))
    for m in re.finditer(r"def (\w+)\([^)]*\):", src):
        pass
    if len(issues) > 40:
        issues = issues[:40] + ["... aur %d" % (len(issues) - 40)]
    return issues


def bug_report(cfg=None):
    """Poora health report: code bugs + runtime dikkat."""
    issues = bug_scan()
    txt, nprob = diagnose(cfg, deep=False)
    out = []
    out.append("CODE CHECK: %d cheez mili" % len(issues) if issues else "CODE CHECK: koi bug nahi mila")
    for i in issues[:12]:
        out.append("  - " + i)
    out.append("")
    out.append(txt)
    return "\n".join(out), len(issues) + nprob


def diagnose(cfg=None, deep=False):
    """Apne system ko dekho aur saaf batao kya dikkat hai. (text, problem_count)"""
    cfg = cfg or load_config()
    lines, problems = [], 0

    def ok(name, good, detail="", fix=""):
        nonlocal problems
        mark = "OK  " if good else "DIKKAT"
        lines.append("%-14s %s%s" % (name, mark, (" - " + detail) if detail else ""))
        if not good:
            problems += 1
            if fix:
                lines.append("               fix: " + fix)

    ok("python", True, platform.python_version())
    cmds = ("termux-tts-speak", "termux-speech-to-text", "termux-microphone-record",
            "termux-battery-status", "termux-notification")
    missing = [c for c in cmds if not have(c)]
    ok("termux-api", not missing, "sab mil gaye" if not missing else "missing: " + ", ".join(missing),
       "pkg install -y termux-api (aur F-Droid se Termux:API app)")

    # mic test
    mic_ok, mic_detail = False, ""
    if have("termux-microphone-record"):
        test = os.path.join(JARVIS_DIR, "mic_test.m4a")
        try:
            if os.path.exists(test):
                os.remove(test)
            termux("termux-microphone-record", "-f", test, "-l", "2", "-e", "aac", timeout=25)
            time.sleep(0.5)
            size = os.path.getsize(test) if os.path.exists(test) else 0
            mic_ok = size > 2000
            mic_detail = "%d bytes" % size
        except Exception as exc:
            mic_detail = str(exc)[:40]
    ok("mic (record)", mic_ok, mic_detail,
       "Settings > Apps > Termux:API > Permissions > Microphone > Allow")

    ok("stt (sunna)", have("termux-speech-to-text"), "",
       "pkg install -y termux-api")

    # keys
    for prov, keyv in (("gemini", load_key()), ("groq", load_provider_key("groq")),
                       ("openrouter", load_provider_key("openrouter")),
                       ("github", gh_token())):
        ok("key " + prov, bool(keyv), ("%d bytes" % len(keyv)) if keyv else "nahi hai",
           "python jarvis.py --setkey " + prov)

    # providers reachable (fast)
    if deep:
        gkey = load_key()
        if gkey:
            t0 = time.time()
            try:
                r = api_call("/models?pageSize=1", key=gkey, timeout=10)
                ok("gemini net", "_error" not in r, "%.1fs" % (time.time() - t0),
                   "internet ya key check karo")
            except Exception as exc:
                ok("gemini net", False, str(exc)[:40])
        for prov in ("groq", "openrouter"):
            pk = load_provider_key(prov)
            if pk:
                t0 = time.time()
                txt = openai_chat(prov, [{"role": "user", "content": "hi"}], cfg, pk, timeout=12)
                ok(prov + " net", bool(txt), "%.1fs" % (time.time() - t0),
                   "key ya network check karo")

    # adb
    try:
        adb_ok, adb_msg = adb_ready(cfg)
    except Exception:
        adb_ok, adb_msg = False, "?"
    shz = shizuku_ready()
    ok("phone control", adb_ok or shz,
       ("ADB" if adb_ok else ("Shizuku (rish)" if shz else str(adb_msg)[:40])),
       "Shizuku app se start karo (adb se aasan), ya bash ~/pair_now.sh")

    # local engine
    srv = find_server(cfg)
    ver_ok, ver = server_version(srv)
    ok("local engine", ver_ok, os.path.basename(srv) if srv else "nahi mila",
       "bash install_engine.sh")
    model = local_model_path(cfg)
    ok("local model", os.path.exists(model),
       ("%.1f GB" % (os.path.getsize(model) / 1e9)) if os.path.exists(model) else "nahi mila",
       "bash setup_local.sh")

    # brain + data
    b = load_brain()
    ok("dimaag", True, "%d facts, %d style, %d sabak, %d turn" % (
        len(b["facts"]), len(b["style"]), len(b["lessons"]), int(b["stats"].get("turns", 0))))
    chunks, nfiles, _ = build_index(cfg)
    ok("data vault", True, "%d file, %d hisse" % (nfiles, len(chunks)))

    # log errors
    try:
        with open(LOG_PATH, "r", encoding="utf-8", errors="ignore") as f:
            tail = [l.strip() for l in f.read().splitlines()[-80:] if l.strip()]
        errs = [l for l in tail if ("fail" in l.lower() or "error" in l.lower())][-3:]
        ok("log", not errs, ("%d error lines" % len(errs)) if errs else "saaf")
        for e in errs:
            lines.append("               " + e[:110])
    except OSError:
        pass

    head = "System check: %d dikkat mili" % problems if problems else "System check: sab theek hai"
    return head + "\n" + "\n".join(lines), problems


def selftest():
    global STUB
    STUB = True
    print("Selftest...")
    assert extract_json('{"say":"hi"}')["say"] == "hi"
    assert extract_json('```json\n{"say":"hi","do":[]}\n```')["say"] == "hi"
    assert extract_json('bakwas {"say":"ok","do":[{"tool":"battery"}]} tail')["say"] == "ok"
    assert extract_json("no json here") is None
    assert strip_markdown("**Boss** _ji_ `code` 🚀 https://x.com") == "Boss ji code link"
    cfg = dict(DEFAULT_CONFIG)
    mem = {"facts": ["test fact"], "notes": [], "history": []}
    print("  json parse      OK")
    print("  markdown strip  OK")
    assert "test fact" in system_prompt(cfg, mem)
    print("  system prompt   OK")
    for name in TOOLS:
        res = run_tool(name, {"on": True, "level": 3, "package": "com.test", "title": "t",
                              "text": "hello", "ms": 100, "url": "https://example.com",
                              "number": "+911234567890", "fact": "f", "count": 3}, cfg)
        assert isinstance(res, str)
    print("  %d tools        OK" % len(TOOLS))
    say = handle_turn("battery kitna hai", cfg, mem, "fake-key")
    assert say
    print("  turn loop       OK -> %r" % say[:60])
    assert mem["history"]
    print("  memory write    OK")
    plan = ask_model(cfg, mem, "kuch karo", "fake-key")
    assert "say" in plan
    print("  model call      OK (stub)")
    # smoke test - asli functions chalao (NameError yahin pakda jayega)
    try:
        cfg = load_config()
        mem = {"facts": [], "notes": [], "history": []}
        system_prompt(cfg, mem)
        data_context("test query", cfg)
        vault_summary(cfg, 3)
        brain_summary(cfg)
        code_context("test")
        bug_scan()
        print("\n  smoke test      OK (prompt, data, vault, code, bugs)")
    except Exception as exc:
        print("\n  smoke test      FAIL: %s: %s" % (type(exc).__name__, exc))
        return 1

    print("\nAll good.")
    return 0


def banner(cfg):
    print("=" * 46)
    print("  %s v%s  -  private, phone-only" % (cfg.get("name", "Jarvis").upper(), VERSION))
    chain = str(cfg.get("providers", "gemini,groq,openrouter,local")) if cfg.get("brain") != "local" else "local"
    print("  brain: %s | input: %s | language: %s | voice: %s" % (
        chain, cfg.get("engine"), cfg.get("language"),
        (cfg.get("gemini_voice") if cfg.get("tts") in ("auto", "gemini") else "phone")))
    print("  'exit' bolo ya Ctrl+C dabao band karne ke liye")
    print("=" * 46)


def main_loop(cfg):
    key = load_key()
    if not key and cfg.get("brain", "gemini") != "local":
        print("API key nahi mili. Chalao: bash setup.sh  (ya ~/.jarvis/key.txt me daalo)")
        print("Ya local brain par switch karo: python jarvis.py --brain local")
        return 2
    mem = load_memory()
    banner(cfg)
    if cfg.get("briefing", True):
        speak(briefing(cfg, mem, key), cfg, force_gemini=True)
    else:
        speak("Systems online, %s. Boliye." % cfg.get("user_name", "Boss"), cfg)
    idle = 0
    while True:
        try:
            if not cfg.get("auto_loop"):
                input("\n[Enter dabao, phir boliye] ")
            print("  sun raha hoon...")
            heard = ""
            part = None
            if cfg.get("engine") == "audio":
                audio = record_audio(cfg.get("listen_seconds", 8))
                if not audio:
                    print("  (mic se kuch nahi aaya - permission check karo)")
                    continue
                part = {"inlineData": {"mimeType": "audio/mp4",
                                       "data": base64.b64encode(audio).decode("ascii")}}
                heard = "[voice note]"
            else:
                heard = listen_text(cfg.get("listen_seconds", 8))
                if not heard:
                    idle += 1
                    print("  (kuch sunai nahi diya)")
                    if idle >= 3:
                        print("  Mic band lag raha hai. Termux:API ko Microphone permission do,")
                        print("  ya doctor chalao: python jarvis.py --doctor")
                        idle = 0
                    continue
                idle = 0
                print("  aapne kaha: %s" % heard)
                part = heard
            low = (heard or "").lower()
            if any(w in low for w in ("exit", "band karo", "so jao", "bye jarvis", "shutdown")):
                speak("Theek hai, standby me ja raha hoon.", cfg)
                break
            handle_turn(part, cfg, mem, key, heard_text=heard, voice=True)
        except KeyboardInterrupt:
            print()
            speak("Standby.", cfg)
            break
        except EOFError:
            break
    save_memory(mem)
    return 0


def set_config(args):
    cfg = load_config()
    changed = []
    pairs = [a.split("=", 1) for a in args if "=" in a]
    for k, v in pairs:
        if k not in DEFAULT_CONFIG:
            print("  unknown setting: %s" % k)
            continue
        cur = DEFAULT_CONFIG[k]
        if isinstance(cur, bool):
            val = v.lower() in ("1", "true", "yes", "on")
        elif isinstance(cur, int):
            val = int(v)
        elif isinstance(cur, float):
            val = float(v)
        else:
            val = v
        cfg[k] = val
        changed.append("%s = %s" % (k, val))
    save_config(cfg)
    print("Saved: " + (", ".join(changed) if changed else "kuch nahi"))
    for k, v in sorted(cfg.items()):
        print("  %-16s %s" % (k, v))
    return 0


USAGE = """JARVIS (Termux) - private phone assistant

  python jarvis.py                normal voice loop
  python jarvis.py --text         type karke baat karo (mic ke bina test)
  python jarvis.py --once "..."   ek hi command chalao, phir band
  python jarvis.py --doctor       sab dependency/permission/key check karo
  python jarvis.py --config       settings dekho / badlo
  python jarvis.py --config language=en voice_lang=en-IN
  python jarvis.py --reset-memory memory saaf karo
  python jarvis.py --selftest     offline test
  python jarvis.py --brain local  permanent free: phone ka apna model (no key, no internet)
  python jarvis.py --brain gemini wapas cloud brain par
  python jarvis.py --index        aapke data folder ka index banao/dikhao
  python jarvis.py --setkey groq  kisi bhi provider ki key save karo (gemini/groq/openrouter)
  python jarvis.py --test         kaunsi key chal rahi hai + kitni tez (seconds)
  python jarvis.py --voices       saaton female voices sun kar chuno
  python jarvis.py --say "text"   koi bhi line bol kar sunao (voice test)
  python jarvis.py --speed fast   sabse tez mode (fast|balanced|quality)
  python jarvis.py --persona "..." apni pasand ka behaviour likho (file me jodta hai)
  python jarvis.py --import-all /sdcard/Download   poore folder ka data vault me
  python jarvis.py --vault-clean  duplicate file hatao aur index saaf karo
  python jarvis.py --deep "topic" [--project] [--include] [--push]
                                  bada research: report + project + apne andar tool + GitHub
  python jarvis.py --decide "sawaal"  kis dimaag se jawab dega (aur kyun)
  python jarvis.py --probe          har provider ko test karo (kya fail hai)
  python jarvis.py --state          andar ki haalat (mood, energy, shareer)
  python jarvis.py --feel praised   bhaav badlo (success/fail/praised/scolded/rest)
  python jarvis.py --agent new "Naam" "role"    naya agent banao
  python jarvis.py --agent list                 saare agents
  python jarvis.py --agent run <slug> "kaam"    agent ko kaam do
  python jarvis.py --agent auto "kaam"          khud agent bana kar kaam karwao
  python jarvis.py --pack voice|youtube|agent   ready-made topic list (12 topics)
  python jarvis.py --collect-plan "domain"   bahar ke 20 naye research topics banao
  python jarvis.py --topics [a,b,c]    topic list dekho / apne topic daalo
  python jarvis.py --bulk 5            list se 5 topic ka web data laao (resumable)
  python jarvis.py --collect-new 6     naye topics khud banao aur data laao (purane skip)
  python jarvis.py --collect "topic"   ek topic ka data laakar vault me daalo
  python jarvis.py --auto-collect  jo kami hai wo khud web se laao
  python jarvis.py --queue "topic"  seekhne ke liye topic queue me daalo
  python jarvis.py --queue-clean   queue se bakwaas topics hatao
  python jarvis.py --learn [N]    vault ki files se seekho (dimaag me)
  python jarvis.py --teach "..."  seedha sikhao (style ya yaad)
  python jarvis.py --diag         apna system check karo (kya dikkat hai)
  python jarvis.py --behaviour relation=dost place=ghar   insan jaisa vyavhaar set karo
  python jarvis.py --push-file <path> [repo/path]   koi bhi file GitHub par daalo
  python jarvis.py --bugs         code me bug/error check karo
  python jarvis.py --fix-bugs     pehla bug khud theek karo
  python jarvis.py --mind show    apna dimaag dekho (facts, style, sabak)
  python jarvis.py --mind push    dimaag GitHub par save (personal database)
  python jarvis.py --mind pull    GitHub se dimaag wapas laao
  python jarvis.py --update       naya version khud install karo (backup ke saath)
  python jarvis.py --always       hamesha sunne wala mode (wakelock + notification)
  python jarvis.py --serve        browser panel (http://127.0.0.1:8080) - saare tools browser se
  python jarvis.py --adb-auto [PORT CODE [CONNECTPORT]]   ADB pairing (args se turant)
  python jarvis.py --adb-connect  purane pairing se dobara judo
  python jarvis.py --adb "command"     poore phone par adb command (setup_adb.sh ke baad)
  python jarvis.py --research "topic"  internet se source ke saath jawab
  python jarvis.py --build "idea"      chhoti app banao (single HTML, browser me khulegi)
  python jarvis.py --daily             subah ka routine: briefing + notes + vault
  python jarvis.py --self "kya badalna hai"   khud ka code badle (backup + test ke saath)
  python jarvis.py --selfcheck    apna code theek hai ya nahi
  python jarvis.py --restore      pichhla backup wapas laao
  python jarvis.py --briefing     subah ki chhoti briefing
  python jarvis.py --vault        vault me kaunsi files hain
  python jarvis.py --import <path>  file/folder/zip vault me daalo (data.txt, notes.zip...)
  python jarvis.py --version
"""


WEB_PAGE = """<!DOCTYPE html>
<html lang="hi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#0b1416">
<meta http-equiv="cache-control" content="no-store, no-cache, must-revalidate">
<meta http-equiv="pragma" content="no-cache"><title>JARVIS</title>
<style>
:root{--bg:#0b1416;--pnl:#12212a;--acc:#37c2c9;--txt:#e8f4f6;--dim:#7fa0a8;--usr:#1b3a44}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
body{margin:0;background:var(--bg);color:var(--txt);font-family:system-ui,Roboto,sans-serif;height:100dvh;display:flex;flex-direction:column}
header{display:flex;gap:9px;align-items:center;padding:11px 13px;background:var(--pnl);border-bottom:1px solid #1d3540}
.dot{width:9px;height:9px;border-radius:50%;background:var(--acc);box-shadow:0 0 8px var(--acc)}
header h1{font-size:15px;margin:0;font-weight:600;letter-spacing:.4px}
header .sp{flex:1}
header button{background:transparent;border:1px solid #2a4a55;color:var(--dim);border-radius:8px;padding:6px 10px;font-size:12px}
#chat{flex:1;overflow-y:auto;padding:13px 11px;display:flex;flex-direction:column;gap:9px}
.msg{max-width:86%;padding:10px 13px;border-radius:14px;font-size:14.5px;line-height:1.45;white-space:pre-wrap;word-wrap:break-word}
.me{align-self:flex-end;background:var(--usr);border-bottom-right-radius:4px}
.bot{align-self:flex-start;background:var(--pnl);border:1px solid #1d3540;border-bottom-left-radius:4px}
.bot.think{color:var(--dim);font-style:italic}
.time{font-size:10.5px;color:var(--dim);margin:1px 6px}
footer{padding:9px 9px calc(9px + env(safe-area-inset-bottom));background:var(--pnl);border-top:1px solid #1d3540;display:flex;gap:7px;align-items:center}
#txt{flex:1;background:#0e1c22;border:1px solid #24414c;color:var(--txt);border-radius:22px;padding:12px 15px;font-size:15px;outline:none}
#mic,#send{width:47px;height:47px;border-radius:50%;border:none;display:grid;place-items:center;font-size:19px}
#mic{background:#1b3a44;color:var(--acc)}
#mic.rec{background:#c0392b;color:#fff;animation:pl 1.1s infinite}
@keyframes pl{0%,100%{box-shadow:0 0 0 0 rgba(192,57,43,.6)}50%{box-shadow:0 0 0 12px rgba(192,57,43,0)}}
#send{background:var(--acc);color:#04191c}
.pend{margin:0 10px 8px;padding:11px;border:1px solid #2a6b74;border-radius:12px;background:#0f2a30;display:none}
.pend.on{display:block}
.pend pre{margin:6px 0;font-size:11.5px;color:#bfe6ea;white-space:pre-wrap;max-height:150px;overflow:auto}
.pend .row{display:flex;gap:8px;margin-top:8px}
.pend button{flex:1;padding:9px;border-radius:9px;border:none;font-size:13px;font-weight:600}
.pend .yes{background:var(--acc);color:#04191c}
.pend .no{background:#1b3a44;color:var(--txt)}
.chips{display:flex;gap:6px;overflow-x:auto;padding:7px 10px 0;background:var(--pnl)}
.chip{flex:0 0 auto;font-size:12px;padding:7px 11px;border-radius:15px;background:#16303a;color:var(--acc);border:1px solid #22414c}
#sht{position:fixed;inset:0;background:rgba(3,10,12,.9);display:none;z-index:9;padding:16px;overflow-y:auto}
#sht.on{display:block}
.card{background:var(--pnl);border:1px solid #22414c;border-radius:14px;padding:15px;max-width:520px;margin:0 auto;font-size:13px;line-height:1.6}
.card h2{margin:0 0 10px;font-size:15px;color:var(--acc)}
.card code{background:#0e1c22;padding:1px 5px;border-radius:4px;font-size:12px}
.card button{margin-top:12px;width:100%;padding:11px;border-radius:10px;border:none;background:var(--acc);color:#04191c;font-weight:600}
</style></head><body>
<header><span class="dot"></span><h1>JARVIS</h1><span class="sp"></span><button id="gear">⚙</button></header>
<div id="chat"></div>
<div id="startbar" style="padding:10px 12px;background:#12212a;border-top:1px solid #1d3540;display:flex;gap:9px;align-items:center">
  <button id="startbtn" style="flex:1;padding:13px;border:none;border-radius:12px;background:#37c2c9;color:#04191c;font-weight:700;font-size:15px">🎙 Mic shuru karo (ek tap)</button>
</div>
<div id="levelwrap" style="display:none;height:6px;background:#0e1c22"><div id="level" style="height:6px;width:0%;background:#37c2c9;transition:width .08s"></div></div>
<div class="chips">
  <button class="chip" id="hf">🎧 handsfree: ON</button>
  <button class="chip" data-q="battery kitni hai">battery</button>
  <button class="chip" data-q="aaj kya karna chahiye">aaj ka plan</button>
  <button class="chip" data-q="torch on karo">torch</button>
  <button class="chip" data-q="screen par kya hai">screen</button>
  <button class="chip" data-q="research karo aaj ka gold rate">research</button>
</div>
<footer>
  <button id="mic">🎙</button>
  <input id="txt" placeholder="Likhо ya mic dabao..." autocomplete="off">
  <button id="send">➤</button>
</footer>
<div class="pend" id="pend"><b>Code badlav taiyar</b><pre id="pv"></pre>
 <div class="row"><button class="yes" id="apply">Lagao</button><button class="no" id="cancel">Cancel</button></div></div>
<div id="sht"><div class="card">
  <h2>Setup</h2>
  Ye page aapke phone me chal rahe JARVIS se juda hai (<code>Termux</code> me <code>python jarvis.py --serve</code>).
  <br><br>
  Brain: <b id="chain">?</b><br>Awaaz: <b id="voice">?</b><br>Server: <b id="srv">checking...</b>
  <br><br>
  Kuch badalna ho to Termux me karo (<code>--config</code>, <code>--speed</code>, <code>--voices</code>), phir ye page refresh karo.
  <br><br>
  Chrome menu → <b>Add to Home screen</b> → ek tap me app.
  <button id="ok">Theek hai</button>
</div></div>
<script>
const $=s=>document.querySelector(s); let busy=false, spk=null;
function bub(t,w,c){const d=document.createElement('div');d.className='msg '+w+(c?' '+c:'');d.textContent=t;
 $('#chat').appendChild(d);$('#chat').scrollTop=$('#chat').scrollHeight;return d;}
function tm(s){const d=document.createElement('div');d.className='time';d.textContent=s+'s';$('#chat').appendChild(d);}
async function ping(){try{const r=await fetch('/ping');const j=await r.json();
 $('#chain').textContent=j.chain||'?';$('#voice').textContent=j.voice||'phone';$('#srv').textContent='OK';}catch(e){$('#srv').textContent='band';}}
ping();
$('#gear').onclick=()=>{$('#sht').classList.add('on');ping();};
$('#ok').onclick=()=>$('#sht').classList.remove('on');
function say(text){
  speaking=true; buf=[]; silenceMs=0; window.__mute=true;
  if(spk){try{spk.pause();}catch(e){} spk=null;}
  const done=()=>{ setTimeout(()=>{speaking=false; window.__mute=false; buf=[]; silenceMs=0; if(handsfree && stream) $('#mic').classList.add('rec');},400); };
  fetch('/tts',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text})})
   .then(r=>r.json()).then(j=>{
     if(j.audio){
       const a=new Audio('data:audio/wav;base64,'+j.audio); spk=a;
       a.onended=done; a.onerror=()=>{fallback(text);};
       a.play().catch(()=>fallback(text));
     } else fallback(text);
   }).catch(()=>fallback(text));
}
function fallback(text){
  try{
    speechSynthesis.cancel();
    const u=new SpeechSynthesisUtterance(text);
    const vs=speechSynthesis.getVoices()||[];
    const hi=vs.find(v=>/hi[-_]IN/i.test(v.lang) && /female|google/i.test(v.name)) || vs.find(v=>/hi[-_]IN/i.test(v.lang));
    if(hi)u.voice=hi;
    u.lang=hi?hi.lang:'hi-IN'; u.pitch=1.2; u.rate=0.98;
    u.onend=()=>{ setTimeout(()=>{speaking=false; window.__mute=false; buf=[]; silenceMs=0; if(handsfree && stream) $('#mic').classList.add('rec');},400); };
    speaking=true; speechSynthesis.speak(u);
  }catch(e){ speaking=false; window.__mute=false; }
}
function speakBrowser(text){
  try{
    if(!('speechSynthesis' in window)) return;
    speechSynthesis.cancel();
    const u=new SpeechSynthesisUtterance(text);
    u.lang='hi-IN'; u.pitch=1.15; u.rate=0.95; u.volume=1.0;
    const vs=speechSynthesis.getVoices().filter(v=>v.lang && v.lang.toLowerCase().startsWith('hi'));
    if(vs.length) u.voice=vs[0];
    window.__speaking=true;
    u.onend=()=>{window.__speaking=false;};
    speechSynthesis.speak(u);
  }catch(e){}
}
async function send(text, fromVoice){
  text=(text||'').trim(); if(!text||busy)return; busy=true;
  bub(text,'me'); $('#txt').value='';
  const th=bub('soch rahi hoon...','bot','think'); const t0=Date.now();
  try{
    const ctl=new AbortController();
    const timer=setTimeout(()=>ctl.abort(), 22000);
    let r;
    try{
      r=await fetch('/chat',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({text, voice: !!fromVoice}), signal: ctl.signal});
    }catch(err){
      clearTimeout(timer); busy=false;
      addBubble('Jawab nahi aaya (' + (err.name==='AbortError'?'time out':'error') + '). Dobara bolo.', 'bot');
      return;
    }
    clearTimeout(timer);
    const j=await r.json(); th.remove();
    if(j.say){bub(j.say,'bot'); tm(((Date.now()-t0)/1000).toFixed(1)+' · '+(j.provider||'?')); say(j.say);}
    if(j.pending){$('#pv').textContent=j.preview||'';$('#pend').classList.add('on');}
    else if(j.error && j.error!=='khaali') bub('Dikkat: '+j.error,'bot');
  }catch(e){th.remove();bub('Server se baat nahi hui. Termux me --serve chal raha hai?','bot');}
  busy=false;
}
$('#send').onclick=()=>send($('#txt').value);
$('#txt').addEventListener('keydown',e=>{if(e.key==='Enter')send($('#txt').value);});
document.querySelectorAll('.chip').forEach(c=>c.onclick=()=>send(c.dataset.q));
let handsfree=false, speaking=false, stream=null, actx=null, proc=null, gain=null;
let buf=[], silenceMs=0, sending=false, noiseFloor=0.004;

function setChip(on){ handsfree=on; $('#hf').textContent='🎧 handsfree: '+(on?'ON':'OFF'); }

async function openMic(){
  if(stream) return true;
  try{
    if(!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia){
      bub('Is Chrome me mic API nahi hai - Chrome update karo.','bot'); return false;
    }
    stream=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:true}});
    actx=new (window.AudioContext||window.webkitAudioContext)();
    try{ await actx.resume(); }catch(e){}
    const src=actx.createMediaStreamSource(stream);
    proc=actx.createScriptProcessor(4096,1,1);
    gain=actx.createGain(); gain.gain.value=0;
    proc.onaudioprocess=e=>{
      const d=e.inputBuffer.getChannelData(0);
      let sum=0; for(let i=0;i<d.length;i++) sum+=d[i]*d[i];
      const rms=Math.sqrt(sum/d.length);
      const le=$('#level'); if(le) le.style.width=Math.min(100,Math.round(rms*1600))+'%';
      if(speaking || sending || !handsfree || window.__mute) return;
      if(!buf.length) noiseFloor = noiseFloor*0.96 + rms*0.04;
      const trig = Math.max(0.005, noiseFloor*2.8);
      if(rms>trig){
        buf.push(new Float32Array(d)); silenceMs=0; $('#mic').classList.add('rec');
        if(!window.__t0) window.__t0=Date.now();
      } else if(buf.length){
        silenceMs+=(d.length/actx.sampleRate)*1000;
        if(silenceMs>1000) flushAudio();
      }
    };
    src.connect(proc); proc.connect(gain); gain.connect(actx.destination);
    $('#levelwrap').style.display='block';
    $('#mic').classList.add('rec');
    return true;
  }catch(e){
    const n=(e&&(e.name||e.message))||'error';
    bub('Mic nahi khula ('+n+'). Chrome > 127.0.0.1 > site settings > Microphone > Allow, phir reload karo.','bot');
    return false;
  }
}
function closeMic(){
  try{ if(proc) proc.disconnect(); if(stream) stream.getTracks().forEach(t=>t.stop()); if(actx) actx.close(); }catch(e){}
  stream=null; actx=null; proc=null; buf=[]; $('#mic').classList.remove('rec');
  $('#levelwrap').style.display='none';
}
function wavB64(samples, rate){
  const n=samples.length, ab=new ArrayBuffer(44+n*2), v=new DataView(ab);
  const ws=(o,str)=>{for(let i=0;i<str.length;i++)v.setUint8(o+i,str.charCodeAt(i));};
  ws(0,'RIFF'); v.setUint32(4,36+n*2,true); ws(8,'WAVE'); ws(12,'fmt ');
  v.setUint32(16,16,true); v.setUint16(20,1,true); v.setUint16(22,1,true);
  v.setUint32(24,rate,true); v.setUint32(28,rate*2,true); v.setUint16(32,2,true); v.setUint16(34,16,true);
  ws(36,'data'); v.setUint32(40,n*2,true);
  let o=44;
  for(let i=0;i<n;i++){ const x=Math.max(-1,Math.min(1,samples[i])); v.setInt16(o, x<0?x*0x8000:x*0x7FFF, true); o+=2; }
  const u8=new Uint8Array(ab); let bin='';
  for(let i=0;i<u8.length;i++) bin+=String.fromCharCode(u8[i]);
  return btoa(bin);
}
function trimNorm(a, rate){
  // shuru/ant ka khamosh hissa hatao aur volume normal karo
  const thr=0.012;
  let s0=0, s1=a.length-1;
  for(let i=0;i<a.length;i++){ if(Math.abs(a[i])>thr){ s0=Math.max(0,i-Math.round(rate*0.08)); break; } }
  for(let i=a.length-1;i>=0;i--){ if(Math.abs(a[i])>thr){ s1=Math.min(a.length-1,i+Math.round(rate*0.15)); break; } }
  if(s1-s0 < rate*0.3) return a;
  let peak=0;
  for(let i=s0;i<=s1;i++) peak=Math.max(peak, Math.abs(a[i]));
  const gain = peak>0.05 ? Math.min(3.0, 0.85/peak) : 1.0;
  const out=new Float32Array(s1-s0+1);
  for(let i=0;i<out.length;i++) out[i]=a[s0+i]*gain;
  return out;
}
async function flushAudio(){
  if(!buf.length || sending) return;
  const rate = actx ? actx.sampleRate : 48000;
  const total=buf.reduce((a,b)=>a+b.length,0);
  if(total < rate*0.5){ buf=[]; silenceMs=0; window.__t0=0; return; }
  const raw=new Float32Array(total); let off=0;
  for(const b of buf){ raw.set(b,off); off+=b.length; }
  const all=trimNorm(raw, rate);
  buf=[]; silenceMs=0; sending=true; $('#mic').classList.remove('rec');
  const tStt=Date.now();
  try{
    const r=await fetch('/stt',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({audio:wavB64(all, rate), mime:'audio/wav'})});
    const j=await r.json();
    const t=(j.text||'').trim();
    if(t) console.log('stt', ((Date.now()-tStt)/1000).toFixed(1)+'s via '+(j.via||'?'));
    if(t && /^(band karo|stop|chup|ruko)$/i.test(t)){ stopAll(); }
    else if(t && t.length>1 && !speaking) await send(t, true);
    else if(j.error) bub('Sunne me dikkat: '+j.error,'bot');
  }catch(e){ bub('Audio bhejne me dikkat: '+e.message,'bot'); }
  sending=false;
  if(handsfree && stream) $('#mic').classList.add('rec');
}
let serverMode=false, pollT=null;
async function pollNext(){
  clearTimeout(pollT);
  if(!handsfree || !serverMode) return;
  try{
    const r=await fetch('/next'); const j=await r.json();
    const t=(j.text||'').trim();
    if(t && !speaking && !sending){
      if(/^(band karo|stop|chup|ruko)$/i.test(t)){ stopAll(); return; }
      await send(t, true);
    }
  }catch(e){}
  pollT=setTimeout(pollNext, 300);
}
async function startAll(){
  // 1) browser mic + Groq Whisper (fast, free) - prefer
  const okB=await openMic();
  if(okB){
    serverMode=false; setChip(true);
    $('#startbar').style.display='none';
    bub('Mic chalu - boliye (level bar hilni chahiye).','bot');
    return true;
  }
  // 2) warna phone ka mic (Termux)
  try{
    const r=await fetch('/listen/start'); const j=await r.json();
    if(j.ok){
      serverMode=true; setChip(true);
      $('#startbar').style.display='none';
      $('#mic').classList.add('rec');
      bub('Phone mic chalu - boliye, main sun rahi hoon.','bot');
      pollNext();
      return true;
    }
  }catch(e){}
  // 2) warna browser mic
  serverMode=false;
  const okM=await openMic();
  setChip(okM);
  if(okM){ $('#startbar').style.display='none'; bub('Browser mic chalu - ab boliye.','bot'); }
  return okM;
}
function stopAll(){
  setChip(false); serverMode=false; clearTimeout(pollT); closeMic();
  fetch('/listen/stop').catch(()=>{});
}
$('#startbtn').onclick=async()=>{
  $('#startbtn').textContent='Mic khul raha hai...';
  const okM=await startAll();
  if(!okM) $('#startbtn').textContent='🎙 Dobara try karo';
};
$('#mic').onclick=()=>{ if(handsfree){ stopAll(); } else { startAll(); } };
$('#hf').onclick=()=>{ if(handsfree){ stopAll(); } else { startAll(); } };
setChip(false);
bub('Namaste Boss. Neeche 🎙 button dabao (ek tap). Mic khulega, phir lagataar sunta rahega.','bot');
</script></body></html>"""


LISTEN = {"thread": None, "q": None, "stop": True}


def listen_loop(cfg):
    """Phone ke mic se lagataar sunta rahe (Termux:API), text queue me daalta hai."""
    import queue as _q
    LISTEN["q"] = LISTEN.get("q") or _q.Queue()
    LISTEN["stop"] = False
    log("listen loop start")
    while not LISTEN["stop"]:
        try:
            txt = listen_text(int(cfg.get("listen_seconds", 8)))
        except Exception as exc:
            log("listen fail: %s" % exc)
            txt = ""
        if txt:
            try:
                LISTEN["q"].put_nowait(txt.strip())
            except Exception:
                pass
        time.sleep(0.2)
    log("listen loop stop")


def listen_start(cfg):
    if LISTEN["thread"] and LISTEN["thread"].is_alive():
        return True
    if not have("termux-speech-to-text"):
        return False
    LISTEN["thread"] = threading.Thread(target=listen_loop, args=(cfg,), daemon=True)
    LISTEN["thread"].start()
    return True


def listen_stop():
    LISTEN["stop"] = True


COLLECT_DIR_NAME = "collected"


def collect_topic(topic, cfg, key, n=3):
    """Public web se data laao aur vault me save karo. (ok, msg)"""
    hits = []
    try:
        hits = ddg_search(topic, limit=n + 2) or wiki_search(topic)
        if not hits:
            short = " ".join(topic.split()[:3])
            hits = wiki_search(short) or wiki_search(short, "hi")
        if not hits:
            # aakhri koshish: wikipedia direct
            q = urllib.parse.quote(topic.replace(" ", "_")[:60])
            for lang in ("en", "hi"):
                page = fetch_page("https://%s.wikipedia.org/wiki/%s" % (lang, q), 6000)
                if page and len(page) > 400:
                    hits = [{"title": topic, "url": "https://%s.wikipedia.org/wiki/%s" % (lang, q)}]
                    break
    except Exception as exc:
        return False, "search fail: %s" % exc
    if not hits:
        return False, "internet par kuch nahi mila"
    d = os.path.join(data_dir(cfg), COLLECT_DIR_NAME)
    os.makedirs(d, exist_ok=True)
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", topic.lower()).strip("-")[:50] or "topic"
    saved, lines = 0, []
    for h in hits[:n]:
        page = fetch_page(h.get("url", ""), 12000)
        if not page or len(page) < 200:
            continue
        text = re.sub(r"\n{3,}", "\n\n", page)[:8000]
        fname = os.path.join(d, "%s-%d.md" % (slug, saved + 1))
        try:
            with open(fname, "w", encoding="utf-8") as f:
                f.write("# %s\n\nSource: %s\nCollected: %s\n\n%s\n"
                        % (h.get("title") or topic, h.get("url", ""),
                           datetime.now().strftime("%Y-%m-%d %H:%M"), text))
            saved += 1
            lines.append(h.get("url", ""))
        except OSError:
            pass
    if not saved:
        return False, "pages padhe nahi ja sake"
    build_index(cfg, force=True)
    brain_add("skills", "data collect kiya: %s (%d source)" % (topic[:60], saved))
    return True, "%d source se data vault me daala: %s" % (saved, ", ".join(u[:60] for u in lines[:3]))


def learn_from_vault(cfg, key, limit=8):
    """Vault ki files se seekho - har file ke 2-3 mukhya point dimaag me. (ok, msg)"""
    chunks, nfiles, _c = build_index(cfg)
    if not chunks:
        return False, "vault khaali hai"
    b = load_brain()
    learned = set(b.get("learned_files") or [])
    files = []
    for c in chunks:
        f = c.get("file", "")
        if f and f not in files and f not in learned:
            files.append(f)
    if not files:
        return True, "sab files pehle se seekh li hain"
    todo = files[:limit]
    quiet = QUIET["on"]
    if not quiet:
        print("  %d file baaki hain, %d abhi seekh rahi hoon..." % (len(files), len(todo)))
    done = 0
    for idx, fname in enumerate(todo, 1):
        if not quiet:
            print("  [%d/%d] %s ..." % (idx, len(todo), fname[:55]), end="", flush=True)
        text = " ".join(c["text"] for c in chunks if c.get("file") == fname)[:4000]
        if len(text) < 60:
            continue
        prompt = ("Is document ke 3 sabse zaroori point Hinglish me likho, har point ek line. "
                  "Sirf points, koi bhoomika nahi.")
        out = ask_text(cfg, key, "Tum ek document summarizer ho.", prompt + "\n\n" + text, max_tokens=300)
        out = strip_markdown(out or "").strip()
        if not out:
            # model fail - file se hi point nikaal lo (kabhi skip nahi)
            sents = [x.strip() for x in re.split(r"(?<=[.!?])\s+|\n", text)
                     if 40 < len(x.strip()) < 300]
            out = "\n".join(sents[:3]) if sents else text[:200]
        for line in [x.strip(" -*•") for x in out.splitlines() if x.strip()][:3]:
            if len(line) > 12:
                brain_add("facts", "[%s] %s" % (fname[:24], line[:150]))
        learned.add(fname)
        done += 1
        if not quiet:
            print(" ok (%d point)" % min(3, len([x for x in out.splitlines() if x.strip()])))
    try:
        if done:
            state_event("learned", min(3.0, done / 5.0), "%d file" % done)
    except Exception:
        pass
    b = load_brain()
    b["learned_files"] = sorted(learned)[-500:]
    save_brain(b)
    build_index(cfg, force=True)
    return True, "%d file se seekha (dimaag me ab %d yaadein)" % (done, len(load_brain()["facts"]))


def notify(title, body, actions=None):
    """Lock screen par jawab dikhao."""
    args = ["termux-notification", "--title", str(title)[:60], "--content", str(body)[:400],
            "--priority", "high", "--id", "jarvis"]
    if actions:
        for label, cmd in actions:
            args += ["--button1" if label == actions[0][0] else "--button2", label]
    try:
        termux(*args, timeout=20)
    except Exception:
        pass


def daemon_mode(cfg, port=8080):
    """Hamesha chalta rahe: wakelock + auto-restart + notification se jawab."""
    key = load_key()
    mem = load_memory()
    termux("termux-wake-lock", timeout=15)
    print("=" * 52)
    print("  JARVIS ALWAYS-ON mode")
    print("  Screen on rakhna padega (Android background mic block karta hai)")
    print("  Band karne ke liye Ctrl+C")
    print("=" * 52)
    notify("JARVIS chalu hai", "Bolo 'Jarvis ...' - main sun rahi hoon. Band karne ke liye Termux me Ctrl+C.")
    fails = 0
    while True:
        try:
            heard = listen_text(int(cfg.get("listen_seconds", 8)))
            if not heard:
                fails += 1
                if fails in (5, 25):
                    notify("JARVIS: mic band lag raha hai",
                           "Screen on karo ya Termux kholo. (Android background mic block karta hai)")
                time.sleep(0.6)
                continue
            fails = 0
            print("  aapne kaha: %s" % heard)
            say = handle_turn(heard, cfg, mem, key, heard_text=heard, voice=True)
            if say:
                notify("JARVIS", say)
        except KeyboardInterrupt:
            termux("termux-wake-unlock", timeout=10)
            print("\nBand kar diya.")
            return 0
        except Exception as exc:
            log("daemon error: %s" % exc)
            fails += 1
            time.sleep(2)
            if fails > 30:
                notify("JARVIS ruk gaya", "Dobara chalao: bash ~/jarvis/start_always.sh")
                return 1


QUEUE_PATH = os.path.join(JARVIS_DIR, "collect_queue.json")


Q_MARKERS = ("?", "kya", "kaise", "kaun", "kab", "kahan", "kitna", "kitni", "kitne",
             "batao", "kya hai", "\u0915\u094d\u092f\u093e", "\u0915\u0948\u0938\u0947", "\u0915\u094c\u0928",
             "\u0915\u092c", "\u0915\u0939\u093e\u0901", "\u0915\u093f\u0924\u0928\u093e", "\u092c\u0924\u093e\u0913")


def looks_like_query(text):
    t = (text or "").strip().lower()
    words = t.split()
    if len(words) < 3 or len(words) > 30:
        return False
    if not any(m in t for m in Q_MARKERS):
        return False
    # bakwaas filler hatao
    junk = ("सुबह में", "रात में", "खाना बन", "मम्मी", "पापा", "ladki aa", "khana ban")
    if any(j in t for j in junk):
        return False
    return True


def queue_topic(topic, cfg=None):
    """Jis cheez ka jawab nahi pata, use apne aap seekhne ke liye queue me daalo."""
    topic = re.sub(r"\s+", " ", str(topic or "")).strip()[:160]
    if len(topic) < 8 or not looks_like_query(topic):
        return False
    q = read_json(QUEUE_PATH, [])
    if not isinstance(q, list):
        q = []
    low = topic.lower()
    if any(low == str(x.get("topic", "")).lower() for x in q if isinstance(x, dict)):
        return False
    q.append({"topic": topic, "at": datetime.now().strftime("%Y-%m-%d %H:%M")})
    write_json(QUEUE_PATH, q[-40:])
    log("queued for auto-collect: %s" % topic[:60])
    return True


def needs_data(reply):
    """Jawab se pata chala ki data nahi tha?"""
    r = (reply or "").lower()
    marks = ("data me ye nahi mila", "data me nahi mila", "nahi pata", "pata nahi",
             "mujhe nahi maloom", "jaankari nahi", "sources me nahi mila", "koi data nahi")
    return any(m in r for m in marks)


def process_queue(cfg, key, limit=2, verbose=True):
    """Queue se topic uthao, web se data laao, seekho. (done, msg)"""
    q = read_json(QUEUE_PATH, [])
    if not isinstance(q, list) or not q:
        return 0, "queue khaali hai"
    done, notes = 0, []
    for item in q[:limit]:
        topic = str(item.get("topic", "")).strip()
        if not topic:
            continue
        if verbose:
            print("  [auto-collect] %s ..." % topic[:60])
        ok_c, msg = collect_topic(topic, cfg, key)
        if ok_c:
            done += 1
            notes.append(topic[:40])
            try:
                learn_from_vault(cfg, key, limit=3)
            except Exception as exc:
                log("auto learn fail: %s" % exc)
    rest = q[limit:]
    write_json(QUEUE_PATH, rest)
    return done, ("%d topic ka data jama kiya: %s" % (done, ", ".join(notes)) if done else "kuch nahi mila")


def cloud_ready(cfg):
    if load_key():
        return True
    for pv in ("groq", "openrouter"):
        if load_provider_key(pv):
            return True
    return False


def auto_collect_loop(cfg, key, every_min=10):
    """Background me chalta rahe - jo kami hai wo khud poori karta rahe."""
    print("  auto-collect chalu (har %d minute check)" % every_min)
    while True:
        try:
            if cloud_ready(cfg):
                process_queue(cfg, key, limit=2)
            else:
                log("auto-collect skip (cloud nahi, local ko bhaari nahi karna)")
        except Exception as exc:
            log("auto collect loop: %s" % exc)
        time.sleep(max(120, every_min * 60))


RESEARCH_DIR_NAME = "research"


def projects_dir():
    d = os.path.join(os.path.expanduser("~/jarvis"), "projects")
    os.makedirs(d, exist_ok=True)
    return d


def make_project(topic, cfg, key, report, slug=None):
    """Research se poora project banao: app + README + spec. (path, files, msg)"""
    slug = slug or (re.sub(r"[^a-zA-Z0-9]+", "-", (topic or "").lower()).strip("-")[:40] or "project")
    pdir = os.path.join(projects_dir(), slug)
    os.makedirs(pdir, exist_ok=True)
    spec = ask_text(cfg, key, "Tum ek senior product engineer ho.",
                    "Is research se ek chhota par advanced product spec banao Hinglish me: "
                    "problem, solution, features (5), tech stack, 4 steps me build plan, "
                    "aur kaise test karenge. Sirf spec, koi bhashan nahi.\n\nTOPIC: %s\nREPORT:\n%s"
                    % (topic, report[:2500]), max_tokens=800)
    html = ask_text(cfg, key, "Tum ek senior frontend engineer ho.",
                    "Ek single HTML file banao (inline CSS + JS, mobile-first, dark theme, clean UI) "
                    "jo is idea ka working demo ho. Sirf HTML code do, koi explanation nahi.\n\n"
                    "IDEA: %s\n\nSPEC:\n%s" % (topic, (spec or "")[:1500]), max_tokens=2600)
    html = re.sub(r"^```[a-zA-Z]*", "", (html or "").strip())
    html = re.sub(r"```$", "", html).strip()
    files = {}
    files["SPEC.md"] = "# %s - Spec\n\n%s\n" % (topic, (spec or "spec nahi bana").strip())
    files["README.md"] = ("# %s\n\n%s\n\n## Kaise chalao\n\n1. `index.html` ko Chrome me kholo\n"
                          "2. Ya Termux me: `python -m http.server 8080` phir 127.0.0.1:8080\n\n"
                          "## Research\n\n%s\n" % (topic, (spec or "")[:300], report[:1200]))
    if "<html" in html.lower():
        files["index.html"] = html
    written = []
    for name, content in files.items():
        try:
            with open(os.path.join(pdir, name), "w", encoding="utf-8") as f:
                f.write(content)
            written.append(name)
        except OSError:
            pass
    if "index.html" in written:
        try:
            termux("termux-open-url", "file://" + os.path.join(pdir, "index.html"), timeout=15)
        except Exception:
            pass
    return pdir, written, "%d file bani: %s" % (len(written), ", ".join(written))


def push_project(pdir, repo=None, path_prefix="jarvis-kit/projects"):
    """Project ko GitHub par daalo (personal database). (ok, msg)"""
    tok = gh_token()
    if not tok:
        return False, "GitHub token nahi"
    repo = repo or "bhupendarsingh785/toonistaan-studio"
    slug = os.path.basename(pdir.rstrip("/"))
    ok_n, fail_n = 0, 0
    for name in sorted(os.listdir(pdir)):
        fp = os.path.join(pdir, name)
        if not os.path.isfile(fp) or os.path.getsize(fp) > 900000:
            continue
        try:
            with open(fp, "rb") as f:
                content = base64.b64encode(f.read()).decode()
        except OSError:
            continue
        url = "/repos/%s/contents/%s/%s/%s" % (repo, path_prefix, slug, name)
        body = {"message": "project: %s/%s" % (slug, name), "content": content}
        cur, _e = gh_api(url, "GET", None, tok)
        if cur and cur.get("sha"):
            body["sha"] = cur["sha"]
        res, _e2 = gh_api(url, "PUT", body, tok)
        if res:
            ok_n += 1
        else:
            fail_n += 1
    if ok_n:
        return True, "%d file GitHub par %s/%s/%s" % (ok_n, repo, path_prefix, slug)
    return False, "push fail (%d)" % fail_n


def include_in_self(topic, report, cfg, key, confirm=True):
    """Research se apne andar naya capability add karo (self-edit). Retry ke saath."""
    lines = [x.strip() for x in (report or "").splitlines() if len(x.strip()) > 20][:8]
    base = ("Is research ke aadhar par mujhme ek naya chhota tool add karo. "
            "Topic: %s. Research ke point: %s" % (topic[:80], " | ".join(lines)[:700]))
    ok_i, msg = self_request(base, cfg, key, confirm=confirm)
    if ok_i:
        return True, msg
    # retry: chhota aur saaf request
    base2 = ("Ek naya tool add karo: naam angrezi me, kaam ek line me, args simple dict. "
             "Topic: %s" % topic[:60])
    ok2, msg2 = self_request(base2, cfg, key, confirm=confirm)
    if ok2:
        return True, msg2
    return False, ("model ne code nahi diya (%s). Aap seedha bolo: "
                   "python jarvis.py --self \"naya tool add karo: %s\""
                   % ((msg or msg2)[:80], topic[:40]))


def deep_research(topic, cfg, key, build=False, sub_n=4, verbose=True,
                  project=False, include=False, push=False):
    """Bada research: sub-questions -> sources -> gaps -> report -> (optional) prototype."""
    topic = (topic or "").strip()
    if len(topic) < 4:
        return False, "topic chhota hai"
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", topic.lower()).strip("-")[:50] or "topic"
    rdir = os.path.join(data_dir(cfg), RESEARCH_DIR_NAME)
    os.makedirs(rdir, exist_ok=True)

    # 1) plan
    plan_q = ("Is topic par research ke liye %d sharp sub-questions banao jo aaj ke samay me "
              "sabse zaroori hain. Har line me ek sawaal, koi bhoomika nahi. Topic: %s"
              % (sub_n, topic))
    raw_q = ask_text(cfg, key, "Tum ek research planner ho.", plan_q, max_tokens=300)
    questions = [re.sub(r"^[-*\d. )]+", "", x).strip()
                 for x in (raw_q or "").splitlines() if len(x.strip()) > 12][:sub_n]
    if not questions:
        questions = [topic]
    if verbose:
        print("  plan: %d sawaal" % len(questions))
        for q in questions:
            print("    - %s" % q[:90])

    # 2) sources
    all_sources, digest = [], []
    for i, q in enumerate(questions, 1):
        if verbose:
            print("  [%d/%d] %s" % (i, len(questions), q[:70]))
        try:
            ok_c, msg = collect_topic(q, cfg, key, n=2)
        except Exception as exc:
            ok_c, msg = False, str(exc)[:60]
        if ok_c:
            digest.append("Q: %s\nSources: %s" % (q, msg))
            all_sources.append(msg)
        else:
            digest.append("Q: %s\nSources: nahi mile (%s)" % (q, msg))

    # 3) synthesis
    syn_prompt = ("In research notes ke aadhar par ek saaf report banao Hinglish me:\n"
                  "1) Abhi kya exist karta hai (facts, sources ke saath)\n"
                  "2) Kya abhi tak nahi bana / gap kahan hai\n"
                  "3) Is gap ko bharne ke 3 practical idea (kaise banega, kya chahiye)\n"
                  "4) Aage kya research karna chahiye\n"
                  "Jo notes me nahi hai wo mat banao.\n\nTOPIC: %s\n\nNOTES:\n%s"
                  % (topic, "\n\n".join(digest)[:6000]))
    report = ask_text(cfg, key, "Tum ek senior research analyst ho.", syn_prompt, max_tokens=1200)
    report = (report or "").strip()
    if not report:
        return False, "report nahi ban payi (provider fail?)"

    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    fname = os.path.join(rdir, "%s-report.md" % slug)
    try:
        with open(fname, "w", encoding="utf-8") as f:
            f.write("# %s\n\nDate: %s\n\n## Sub-questions\n%s\n\n## Report\n%s\n\n## Sources\n%s\n"
                    % (topic, stamp, "\n".join("- " + q for q in questions), report,
                       "\n".join("- " + x for x in all_sources)))
    except OSError as exc:
        return False, "report save nahi hui: %s" % exc

    # 4) brain
    for line in [x.strip(" -*•") for x in report.splitlines() if len(x.strip()) > 25][:5]:
        brain_add("facts", "[research:%s] %s" % (slug[:20], line[:140]))
    brain_add("skills", "deep research: %s" % topic[:80])
    build_index(cfg, force=True)

    out = "Report ban gayi: %s (%d sources)" % (os.path.basename(fname), len(all_sources))

    if project:
        pdir, files, pmsg = make_project(topic, cfg, key, report, slug)
        out += " | PROJECT: %s (%s)" % (pdir, pmsg)
        if push:
            ok_p, pmsg2 = push_project(pdir)
            out += " | " + pmsg2
    if include:
        ok_i, imsg = include_in_self(topic, report, cfg, key)
        out += " | APNE ANDAR: " + (imsg if ok_i else "nahi joda (%s)" % imsg)

    # 5) prototype (optional)
    if build:
        proto_prompt = ("Is research ke aadhar par ek chhota working prototype banao - ek single HTML file "
                        "jisme inline CSS aur JS ho, mobile par chale, aur idea ko demo kare. "
                        "Sirf poora HTML code do, koi explanation nahi.\n\nIDEA: %s\n\nREPORT:\n%s"
                        % (topic, report[:3000]))
        code = ask_text(cfg, key, "Tum ek senior product engineer ho.", proto_prompt, max_tokens=2500)
        code = (code or "").strip()
        code = re.sub(r"^```[a-zA-Z]*", "", code).strip()
        code = re.sub(r"```$", "", code).strip()
        if code and "<html" in code.lower():
            pdir = os.path.join(os.path.expanduser("~/jarvis"), "projects")
            os.makedirs(pdir, exist_ok=True)
            ppath = os.path.join(pdir, "%s.html" % slug)
            try:
                with open(ppath, "w", encoding="utf-8") as f:
                    f.write(code)
                termux("termux-open-url", "file://" + ppath, timeout=15)
                out += " | prototype: ~/jarvis/projects/%s.html" % slug
                brain_add("skills", "prototype banaya: %s" % topic[:60])
            except OSError as exc:
                out += " | prototype save fail: %s" % exc
        else:
            out += " | prototype nahi bana"
    return True, out


TOPICS_PATH = os.path.join(JARVIS_DIR, "topics.json")


TOPIC_PACKS = {
    "voice": [
        "real-time Hindi speech emotion recognition models 2026",
        "low-resource Indian language speech datasets 2026",
        "Hinglish code-switching speech recognition challenges",
        "multilingual voice cloning techniques for Indian languages",
        "emotional speech synthesis prosody control methods",
        "quantization of transformer models for on-device inference",
        "noise robust ASR for noisy Indian environments",
        "speaker diarization for Hindi conversations",
        "laughter and nonverbal vocalization detection in speech",
        "turn-taking prediction in conversational AI",
        "text to speech naturalness evaluation metrics",
        "on-device speech recognition on Android phones",
    ],
    "youtube": [
        "YouTube algorithm ranking signals 2026",
        "YouTube Shorts monetization rules 2026",
        "YouTube retention curve optimization techniques",
        "thumbnail click through rate optimization research",
        "YouTube channel growth case studies Indian creators",
        "YouTube analytics metrics explained watch time",
        "YouTube SEO keyword research method",
        "YouTube community tab engagement strategy",
        "YouTube copyright claims and fair use India",
        "YouTube monetization requirements India 2026",
        "YouTube sponsorship pricing for small channels",
        "Instagram reels algorithm 2026 growth",
    ],
    "agent": [
        "autonomous AI agent architecture patterns 2026",
        "tool calling and function calling best practices",
        "retrieval augmented generation chunking strategies",
        "agent memory systems long term recall",
        "self improving agents code generation loops",
        "multi agent orchestration frameworks comparison",
        "prompt injection defense for agents",
        "small language models on device performance",
        "vector search without external APIs lightweight",
        "agent evaluation benchmarks and metrics",
        "local LLM inference optimization Android",
        "AI assistant privacy on device data storage",
    ],
}


def pack_add(name):
    name = (name or "").lower()
    if name not in TOPIC_PACKS:
        return 0, []
    data = topics_load()
    existing = {t.lower() for t in data["topics"]}
    added = [t for t in TOPIC_PACKS[name] if t.lower() not in existing]
    data["topics"].extend(added)
    topics_save(data)
    return len(added), added


def topics_load():
    data = read_json(TOPICS_PATH, {"topics": [], "done": []})
    if not isinstance(data, dict):
        data = {"topics": [], "done": []}
    data.setdefault("topics", [])
    data.setdefault("done", [])
    return data


def topics_save(data):
    write_json(TOPICS_PATH, data)


def topics_plan(domain, cfg, key, n=20):
    """Ek domain se naye research topics banao (bahar ki duniya ke liye)."""
    prompt = ("Is domain par %d research topics banao jo aaj duniya me sabse zaroori hain. "
              "Har topic ek line, angrezi me, search karne layak (jaise 'Hindi speech emotion datasets 2026'). "
              "Sirf list, koi bhoomika nahi.\n\nDOMAIN: %s" % (n, domain))
    raw = ask_text(cfg, key, "Tum ek research director ho.", prompt, max_tokens=700)
    topics = [re.sub(r"^[-*\d. )]+", "", x).strip()
              for x in (raw or "").splitlines() if len(x.strip()) > 12][:n]
    data = topics_load()
    existing = {t.lower() for t in data["topics"]}
    added = [t for t in topics if t.lower() not in existing]
    data["topics"].extend(added)
    topics_save(data)
    return added


def bulk_collect(cfg, key, limit=5, per_topic=2, verbose=True):
    """Topic list se ek-ek karke web data laao. (done, msg)"""
    data = topics_load()
    pending = [t for t in data["topics"] if t not in data["done"]]
    if not pending:
        return 0, "topic list khaali hai (pehle --collect-plan ya --topics)"
    todo = pending[:limit]
    if verbose:
        print("  %d topic pending, %d abhi laa rahi hoon (har ek ~10-20 sec)" % (len(pending), len(todo)))
    done = 0
    for i, topic in enumerate(todo, 1):
        if verbose:
            print("  [%d/%d] %s ..." % (i, len(todo), topic[:70]), end="", flush=True)
        ok_c, msg = collect_topic(topic, cfg, key, n=per_topic)
        if ok_c:
            done += 1
            data["done"].append(topic)
            topics_save(data)
            if verbose:
                print(" ok")
        elif verbose:
            print(" skip (%s)" % str(msg)[:50])
        time.sleep(1.5)
    chunks, nfiles, _c = build_index(cfg, force=True)
    return done, "%d topic ka data aaya. Vault: %d file, %d hisse" % (done, nfiles, len(chunks))


AGENTS_DIR = os.path.join(JARVIS_DIR, "agents")


def agents_dir():
    os.makedirs(AGENTS_DIR, exist_ok=True)
    return AGENTS_DIR


def agent_slug(name):
    return re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")[:40] or "agent"


def agent_create(name, role, tools="", cfg=None, key=None):
    """Naya agent banao - apna role, apne tools, apni memory."""
    slug = agent_slug(name)
    data = {
        "name": name.strip()[:40],
        "role": role.strip()[:800],
        "tools": [t.strip() for t in str(tools).split(",") if t.strip()],
        "created": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "memory": [],
    }
    write_json(os.path.join(agents_dir(), slug + ".json"), data)
    brain_add("skills", "agent banaya: %s (%s)" % (data["name"], slug))
    return slug, data


def agent_list():
    out = []
    d = agents_dir()
    for n in sorted(os.listdir(d)):
        if n.endswith(".json"):
            a = read_json(os.path.join(d, n), {})
            if a:
                out.append((n[:-5], a))
    return out


def agent_delete(slug):
    fp = os.path.join(agents_dir(), agent_slug(slug) + ".json")
    if os.path.exists(fp):
        os.remove(fp)
        return True
    return False


def agent_run(slug, task, cfg, key, max_steps=2):
    """Ek agent ko kaam do - wo apne role ke hisaab se tool chalayega."""
    fp = os.path.join(agents_dir(), agent_slug(slug) + ".json")
    a = read_json(fp, {})
    if not a:
        return False, "agent nahi mila: %s (--agent list)" % slug
    tool_names = a.get("tools") or list(TOOLS.keys())
    lines = []
    for k in tool_names:
        if k not in TOOLS:
            continue
        desc = ""
        for hl in TOOL_HELP.splitlines():
            if k in hl and "tool" in hl:
                desc = hl.strip()[:80]
                break
        lines.append("- %s %s" % (k, desc))
    tool_help = "\n".join(lines) or ", ".join(t for t in tool_names if t in TOOLS)
    persona = ("Tum %s ho. %s\nSirf in tools ka use karo:\n%s\n"
               "Jawab JSON me: {\"say\": \"...\", \"do\": [{\"tool\": \"naam\", \"args\": {}}]}"
               % (a.get("name", slug), a.get("role", ""), tool_help))
    log_lines = []
    context = ""
    for step in range(max_steps):
        plan_raw = ask_text(cfg, key, persona,
                            "KAAM: %s\n%s" % (task, context), max_tokens=400)
        plan = extract_json(plan_raw or "") or {}
        say = strip_markdown(str(plan.get("say", "") or plan_raw or ""))[:400]
        acts = plan.get("do") or []
        if not acts:
            a.setdefault("memory", []).append({"at": datetime.now().strftime("%H:%M"),
                                               "task": task[:120], "say": say[:200]})
            write_json(fp, a)
            return True, say or "Ho gaya."
        for act in acts[:3]:
            nm = str(act.get("tool", "")).strip()
            if nm not in TOOLS:
                log_lines.append("%s: tool nahi hai" % nm)
                continue
            res = run_tool(nm, act.get("args") or {}, cfg)
            log_lines.append("%s -> %s" % (nm, str(res)[:150]))
        context = "\nPichhle results:\n" + "\n".join(log_lines)
    final = ask_text(cfg, key, persona, "KAAM: %s\n%s\nAb short me batao kya hua." % (task, context),
                     max_tokens=300)
    a.setdefault("memory", []).append({"at": datetime.now().strftime("%H:%M"),
                                       "task": task[:120], "say": (final or "")[:200]})
    write_json(fp, a)
    return True, strip_markdown(final or "")[:600] or "Ho gaya."


# ---------------------------------------------------------------- Awareness + feelings
STATE_PATH = os.path.join(JARVIS_DIR, "state.json")
JOURNAL_PATH = os.path.join(JARVIS_DIR, "journal.jsonl")

STATE_DEFAULT = {
    # PAD model: pleasure (-1..1), arousal (0..1), dominance (0..1)
    "pleasure": 0.35, "arousal": 0.45, "dominance": 0.5,
    "energy": 0.8, "stress": 0.2, "confidence": 0.6, "drive": 0.75,
    "updated": "", "mood_name": "shaant",
}


def state_load():
    st = dict(STATE_DEFAULT)
    st.update(read_json(STATE_PATH, {}) or {})
    return st


def state_save(st):
    st["updated"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    write_json(STATE_PATH, st)


def state_mood_name(st):
    if st["pleasure"] > 0.5 and st["arousal"] > 0.55:
        return "khush aur josh me"
    if st["pleasure"] > 0.4:
        return "khush"
    if st["stress"] > 0.65:
        return "thodi tension me"
    if st["pleasure"] < -0.2:
        return "udaas"
    if st["energy"] < 0.3:
        return "thaki hui"
    if st["confidence"] > 0.75:
        return "aatmavishwas bhara"
    return "shaant"


def state_event(kind, amount=1.0, note=""):
    """Kuch hua to bhaav badlo (asli event se)."""
    try:
        amount = float(amount)
    except (TypeError, ValueError):
        amount = 1.0
    st = state_load()
    k = (kind or "").lower()
    if k == "success":
        st["pleasure"] += 0.10 * amount
        st["confidence"] += 0.08 * amount
        st["drive"] += 0.05 * amount
        st["stress"] -= 0.05 * amount
    elif k == "fail":
        st["pleasure"] -= 0.12 * amount
        st["confidence"] -= 0.10 * amount
        st["stress"] += 0.12 * amount
        st["drive"] += 0.03 * amount
    elif k == "praised":
        st["pleasure"] += 0.18 * amount
        st["confidence"] += 0.10 * amount
        st["arousal"] += 0.10 * amount
    elif k == "scolded":
        st["pleasure"] -= 0.16 * amount
        st["stress"] += 0.14 * amount
        st["confidence"] -= 0.08 * amount
    elif k == "long_work":
        st["energy"] -= 0.08 * amount
        st["stress"] += 0.05 * amount
    elif k == "rest":
        st["energy"] += 0.15 * amount
        st["stress"] -= 0.10 * amount
    elif k == "learned":
        st["pleasure"] += 0.08 * amount
        st["confidence"] += 0.06 * amount
    for key in ("pleasure", "arousal", "dominance", "energy", "stress", "confidence", "drive"):
        st[key] = max(0.0, min(1.0, st[key])) if key != "pleasure" else max(-1.0, min(1.0, st[key]))
    st["mood_name"] = state_mood_name(st)
    state_save(st)
    if note:
        journal_add("bhaav", "%s: %s" % (kind, note[:120]))
    return st


def journal_add(kind, text):
    try:
        with open(JOURNAL_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": datetime.now().strftime("%Y-%m-%d %H:%M"),
                                "kind": kind, "text": str(text)[:400]}, ensure_ascii=False) + "\n")
    except OSError:
        pass


def journal_tail(n=15):
    try:
        with open(JOURNAL_PATH, "r", encoding="utf-8") as f:
            lines = f.readlines()[-n:]
        return [json.loads(x) for x in lines if x.strip()]
    except Exception:
        return []


BODY_CACHE = {"at": 0.0, "data": {}}


def body_read(force=False):
    """Phone ko apna shareer samjho - tez (0.8s max), 20s cache."""
    now = time.time()
    if not force and BODY_CACHE["data"] and now - BODY_CACHE["at"] < 20:
        return BODY_CACHE["data"]
    b = {"battery": None, "charging": False, "temp": None, "net": False}
    try:
        ok, out = termux("termux-battery-status", timeout=6)
        data = json.loads(out) if ok else {}
        b["battery"] = data.get("percentage")
        b["charging"] = str(data.get("status", "")).upper() in ("CHARGING", "FULL")
        b["temp"] = data.get("temperature")
    except Exception:
        pass
    # internet check: socket connect (ping se 10x tez)
    try:
        import socket as _sock
        with _sock.create_connection(("1.1.1.1", 53), timeout=0.8):
            b["net"] = True
    except Exception:
        try:
            with _sock.create_connection(("8.8.8.8", 53), timeout=0.8):
                b["net"] = True
        except Exception:
            b["net"] = False
    BODY_CACHE["at"] = now
    BODY_CACHE["data"] = b
    return b


def awareness_line(cfg=None):
    """Andar ki haalat ka ek line - prompt me jaata hai."""
    st = state_load()
    b = body_read()
    bits = []
    bits.append("mood: %s (khushi %.2f, josh %.2f, atmavishwas %.2f)"
                % (st["mood_name"], st["pleasure"], st["arousal"], st["confidence"]))
    if b["battery"] is not None:
        if b["battery"] < 20 and not b["charging"]:
            bits.append("meri energy kam hai (%d%%, charge par nahi) - chhoti baat par chhoti tarah jawab do"
                        % b["battery"])
        elif b["charging"]:
            bits.append("main charge par hoon (%d%%)" % b["battery"])
    if b["temp"] and b["temp"] > 40:
        bits.append("main garam ho rahi hoon (%.0f°C) - bhaari kaam se bachna" % b["temp"])
    if not b["net"]:
        bits.append("mera internet nahi hai - sirf apne data se jawab do")
    if st["stress"] > 0.6:
        bits.append("main thodi tension me hoon - dheeme aur saaf bolo")
    if st["energy"] < 0.3:
        bits.append("main thak gayi hoon")
    if st["drive"] > 0.8:
        bits.append("mujhe kaam karne ka josh hai")
    return "; ".join(bits)


def state_show():
    st = state_load()
    b = body_read()
    print("ANDAR KI HAALAT (%s)" % st.get("updated", "?"))
    print("  mood        : %s" % st["mood_name"])
    print("  khushi      : %.2f   josh: %.2f   control: %.2f" % (st["pleasure"], st["arousal"], st["dominance"]))
    print("  energy      : %.2f   stress: %.2f   atmavishwas: %.2f   drive: %.2f"
          % (st["energy"], st["stress"], st["confidence"], st["drive"]))
    print("\nSHAREER (phone)")
    print("  battery     : %s%s" % (b["battery"], "% (charging)" if b["charging"] else "%"))
    print("  temperature : %s" % (("%.1f C" % b["temp"]) if b["temp"] else "?"))
    print("  internet    : %s" % ("hai" if b["net"] else "nahi hai"))
    j = journal_tail(8)
    if j:
        print("\nDIL KI BAAT (journal)")
        for x in j:
            print("  [%s] %s: %s" % (x.get("at", ""), x.get("kind", ""), str(x.get("text", ""))[:90]))


def serve(cfg, port=8080):
    """Browser control panel - Termux ke saare tools browser se chalte hain."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    key = load_key()
    mem = load_memory()
    lock = threading.Lock()
    QUIET["on"] = True
    SERVE_MODE["on"] = True
    if gh_token():
        try:
            ok_b, msg_b = gh_brain_sync(cfg, "pull")
            print("  brain: %s" % msg_b)
        except Exception:
            pass
    counter = {"n": 0}

    def maybe_push():
        counter["n"] += 1
        if counter["n"] % 10 == 0 and gh_token():
            try:
                gh_brain_sync(cfg, "push")
            except Exception:
                pass

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json; charset=utf-8"):
            data = body if isinstance(body, bytes) else str(body).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            try:
                self.wfile.write(data)
            except Exception:
                pass

        def do_GET(self):
            path = self.path.split("?")[0]
            if path in ("/", "/index.html"):
                data = WEB_PAGE.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
                self.send_header("Pragma", "no-cache")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                try:
                    self.wfile.write(data)
                except Exception:
                    pass
            elif path == "/listen/start":
                ok_l = listen_start(cfg)
                self._send(200, json.dumps({"ok": ok_l,
                                            "why": "" if ok_l else "termux-api (termux-speech-to-text) nahi mila"}))
            elif path == "/listen/stop":
                listen_stop()
                self._send(200, json.dumps({"ok": True}))
            elif path == "/next":
                got = ""
                try:
                    if LISTEN.get("q"):
                        got = LISTEN["q"].get(timeout=1.2)
                except Exception:
                    got = ""
                self._send(200, json.dumps({"text": got}))
            elif path == "/ping":
                self._send(200, json.dumps({"ok": True, "chain": cfg.get("providers"),
                                            "voice": cfg.get("gemini_voice") if cfg.get("tts") != "phone" else "phone"}))
            else:
                self._send(404, json.dumps({"error": "not found"}))

        def do_POST(self):
            try:
                n = int(self.headers.get("Content-Length", 0) or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
            except Exception:
                self._send(400, json.dumps({"error": "bad json"}))
                return
            if self.path == "/apply":
                if not PENDING_EDIT.get("edits"):
                    self._send(200, json.dumps({"error": "koi badlav pending nahi"}))
                    return
                ok_r, msg = self_apply(PENDING_EDIT.get("edits"), reason=PENDING_EDIT.get("reason", ""),
                                       confirm=False)
                PENDING_EDIT.update({"edits": [], "reason": "", "preview": ""})
                self._send(200, json.dumps({"ok": ok_r, "say": msg}))
                return
            if self.path == "/cancel":
                PENDING_EDIT.update({"edits": [], "reason": "", "preview": ""})
                self._send(200, json.dumps({"ok": True, "say": "Cancel kar diya"}))
                return
            if self.path == "/chat":
                text = str(body.get("text", "")).strip()
                if not text:
                    self._send(400, json.dumps({"error": "khaali"}))
                    return
                if is_self_intent(text):
                    t0 = time.time()
                    ok_r, note, pend = self_prepare(text, cfg, key)
                    if pend:
                        PENDING_EDIT.update(pend)
                    self._send(200, json.dumps({"say": note, "pending": bool(pend),
                                                "preview": pend.get("preview", ""),
                                                "provider": "self-edit",
                                                "seconds": round(time.time() - t0, 1)}))
                    return
                t0 = time.time()
                vflag = bool(body.get("voice"))
                parts = [x.strip() for x in text.splitlines() if x.strip()] or [text]
                box = {"say": "", "err": ""}

                def _work():
                    try:
                        for one in parts:
                            box["say"] = handle_turn(one, cfg, mem, key,
                                                     heard_text=one, voice=vflag)
                        maybe_push()
                    except Exception as exc:
                        box["err"] = str(exc)[:200]

                th = threading.Thread(target=_work, daemon=True)
                th.start()
                th.join(float(cfg.get("ui_timeout", 20)))
                if th.is_alive():
                    # latka hua - user ko turant saaf jawab do, kaam background me chalta rahe
                    self._send(200, json.dumps({
                        "say": "Abhi jawab nahi bana Boss - net ya limit ka issue lag raha hai. "
                               "Dobara bolo ya 'offline' mode try karo.",
                        "provider": "timeout", "seconds": round(time.time() - t0, 1)}))
                    return
                if box["err"]:
                    self._send(200, json.dumps({"error": box["err"]}))
                    return
                self._send(200, json.dumps({"say": box["say"], "provider": LAST_PROVIDER.get("name", ""),
                                            "spoke": bool(LAST_SPOKE.get("ok")),
                                            "seconds": round(time.time() - t0, 1)}))
            elif self.path == "/stt":
                b64 = str(body.get("audio", ""))
                mime = str(body.get("mime", "audio/wav"))
                gkey = load_provider_key("groq")
                if b64 and gkey:
                    try:
                        wav = base64.b64decode(b64)
                    except Exception:
                        wav = b""
                    txt_g, err_g = groq_transcribe(wav, gkey, cfg)
                    if txt_g:
                        self._send(200, json.dumps({"text": txt_g, "via": "groq"}))
                        return
                if have("termux-speech-to-text"):
                    txt_t = listen_text(int(cfg.get("listen_seconds", 8)))
                    if txt_t:
                        self._send(200, json.dumps({"text": txt_t.strip(), "via": "phone"}))
                        return
                if not b64 or not key:
                    self._send(200, json.dumps({"error": "audio ya key nahi"}))
                    return
                payload = {"contents": [{"role": "user", "parts": [
                    {"text": "Transcribe exactly what is spoken. Output ONLY the spoken words in the same "
                             "language (Hindi/Hinglish/English). No commentary, no quotes."},
                    {"inlineData": {"mimeType": mime, "data": b64}}]}],
                    "generationConfig": {"temperature": 0, "maxOutputTokens": 200}}
                resp = api_call("/models/%s:generateContent" % pick_model(key, cfg), payload, key=key, timeout=60)
                if "_error" in resp:
                    self._send(200, json.dumps({"error": resp["_error"]}))
                    return
                self._send(200, json.dumps({"text": model_text(resp).strip().strip('"').strip()}))
            elif self.path == "/tts":
                text = strip_markdown(str(body.get("text", "")).strip())
                if not text or not key or cfg.get("tts") == "phone":
                    self._send(200, json.dumps({"error": "phone voice"}))
                    return
                path, err = gemini_tts(text, cfg, key)
                if not path:
                    self._send(200, json.dumps({"error": err or "tts fail"}))
                    return
                try:
                    with open(path, "rb") as f:
                        b64 = base64.b64encode(f.read()).decode("ascii")
                except OSError:
                    self._send(200, json.dumps({"error": "file"}))
                    return
                self._send(200, json.dumps({"audio": b64}))
            else:
                self._send(404, json.dumps({"error": "not found"}))

    try:
        httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError as exc:
        print("Port %d busy hai: %s" % (port, exc))
        return 1
    def _warm():
        try:
            gk0 = load_provider_key("groq")
            if gk0:
                raw0 = openai_chat("groq", [{"role": "user", "content": "hi"}], cfg, gk0, timeout=8)
                if not raw0 and ("404" in str(PROVIDER_ERR.get("groq", ""))
                                 or "does not exist" in str(PROVIDER_ERR.get("groq", ""))):
                    fixed0 = groq_fix_model(cfg, gk0)
                    print("  groq model theek kiya: %s" % fixed0)
                if not raw0 and key:
                    cfg["providers"] = "gemini,groq,openrouter,local"
                    save_config(cfg)
                    print("  chain: gemini pehle (groq abhi fail)")
            if load_provider_key("groq"):
                openai_chat("groq", [{"role": "user", "content": "hi"}], cfg,
                            load_provider_key("groq"), timeout=12)
            elif key:
                api_call("/models?pageSize=1", key=key, timeout=10)
        except Exception:
            pass
    threading.Thread(target=_warm, daemon=True).start()
    if cfg.get("adb_serial"):
        def _adb_bg():
            ok_a, msg_a = adb_reconnect(cfg)
            print("  adb: %s" % msg_a)
        threading.Thread(target=_adb_bg, daemon=True).start()
    if cfg.get("auto_collect", True):
        threading.Thread(target=auto_collect_loop, args=(cfg, key, 10), daemon=True).start()
    print("=" * 52)
    print("  JARVIS browser panel chalu hai")
    print("  Chrome me kholo:  http://127.0.0.1:%d" % port)
    print("  Chain: %s | voice: %s" % (cfg.get("providers"), cfg.get("tts")))
    print("  Band karne ke liye Ctrl+C")
    print("=" * 52)
    try:
        termux("termux-open-url", "http://127.0.0.1:%d" % port, timeout=15)
    except Exception:
        pass
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nBand kar diya.")
    finally:
        httpd.server_close()
        QUIET["on"] = False
        save_memory(mem)
    return 0


def main(argv):
    ensure_dirs()
    if not argv:
        return main_loop(load_config())

    if argv[0] in ("-h", "--help", "help"):
        print(USAGE)
        return 0
    if argv[0] == "--version":
        print("jarvis.py %s" % VERSION)
        return 0
    if argv[0] == "--selftest":
        return selftest()
    if argv[0] == "--doctor":
        return doctor(load_config())
    if argv[0] == "--brain":
        cfg = load_config()
        want = (argv[1] if len(argv) > 1 else "").strip().lower()
        if want not in ("local", "gemini"):
            print("Use: python jarvis.py --brain local   |   --brain gemini")
            return 1
        cfg["brain"] = want
        save_config(cfg)
        print("Brain = %s" % want)
        if want == "local":
            model = local_model_path(cfg)
            print("  model : %s %s" % (model, "" if os.path.exists(model) else "(abhi nahi hai - bash setup_local.sh)"))
            print("  data  : %s" % data_dir(cfg))
            print("  key ki zarurat nahi. Internet ke bina chalega.")
        else:
            print("  Gemini key: %s" % ("saved" if load_key() else "missing - bash setup.sh"))
        return 0
    if argv[0] == "--index":
        cfg = load_config()
        chunks, nfiles, cached = build_index(cfg, force=True)
        print("Data folder : %s" % data_dir(cfg))
        print("Files       : %d" % nfiles)
        print("Hisse       : %d" % len(chunks))
        if not chunks:
            print("\nKhaali hai. Apni files is folder me daalo (.txt .md .csv .json .srt .pdf),")
            print("phir ye command dobara chalao. Example:")
            print("  cp /sdcard/Download/notes.txt ~/jarvis/data/")
        else:
            for ch in chunks[:3]:
                print("  - %s: %s..." % (ch["file"], ch["text"][:70].replace("\n", " ")))
        return 0
    if argv[0] == "--setkey":
        import getpass
        prov = (argv[1] if len(argv) > 1 else "").strip().lower()
        if prov not in ("gemini", "groq", "openrouter", "mistral", "github"):
            print("Use: python jarvis.py --setkey groq   (ya gemini / openrouter / mistral)")
            return 1
        try:
            k = getpass.getpass("%s key paste karo: " % prov).strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 1
        if not k:
            print("Khaali key - kuch nahi badla")
            return 1
        ensure_dirs()
        path = KEY_PATH if prov == "gemini" else os.path.join(JARVIS_DIR, "%s.txt" % prov)
        with open(path, "w", encoding="utf-8") as f:
            f.write(k)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        print("%s key save ho gayi (%d bytes): %s" % (prov, len(k), path))
        return 0
    if argv[0] == "--decide":
        cfg = load_config()
        q = " ".join(argv[1:]).strip() or "hello"
        order, why = brain_choice(q, cfg)
        print("Sawaal: %s" % q)
        print("Mera faisla: %s" % " -> ".join(order))
        print("Kyun: %s" % why)
        return 0
    if argv[0] == "--probe":
        cfg = load_config()
        print("PROVIDER PROBE (chhota test)\n")
        gkey = load_provider_key("groq")
        okey = load_provider_key("openrouter")
        gk = load_key()
        print("  groq key      : %s" % ("hai (%d char)" % len(gkey) if gkey else "NAHI"))
        print("  gemini key    : %s" % ("hai (%d char)" % len(gk) if gk else "NAHI"))
        print("  openrouter key: %s\n" % ("hai (%d char)" % len(okey) if okey else "NAHI"))
        msgs = [{"role": "user", "content": "Say OK"}]
        for prov in ("groq", "openrouter"):
            pk = gkey if prov == "groq" else okey
            if not pk:
                print("  %-11s: key nahi" % prov)
                continue
            t0 = time.time()
            try:
                raw = openai_chat(prov, msgs, cfg, pk, timeout=10)
                dt = time.time() - t0
                if raw:
                    print("  %-11s: OK %.1fs -> %s" % (prov, dt, str(raw)[:40]))
                else:
                    print("  %-11s: FAIL %.1fs -> %s" % (prov, dt, PROVIDER_ERR.get(prov, "?")[:120]))
            except Exception as exc:
                print("  %-11s: ERROR %.1fs -> %s" % (prov, time.time() - t0, str(exc)[:100]))
            err = str(PROVIDER_ERR.get(prov, ""))
            if prov == "groq" and ("404" in err or "does not exist" in err):
                fixed = groq_fix_model(cfg, gkey)
                if fixed:
                    print("  %-11s: model auto-fix -> %s (dobara test)" % ("groq", fixed))
                    t1 = time.time()
                    raw2 = openai_chat("groq", msgs, cfg, gkey, timeout=10)
                    print("  %-11s: %s %.1fs" % ("groq", "OK" if raw2 else "FAIL", time.time() - t1))
        if gk:
            t0 = time.time()
            try:
                res = api_call("/models?pageSize=1", key=gk, timeout=10)
                ok_g = "_error" not in res
                print("  %-11s: %s %.1fs %s" % ("gemini", "OK" if ok_g else "FAIL",
                                               time.time() - t0, "" if ok_g else str(res)[:100]))
            except Exception as exc:
                print("  %-11s: ERROR -> %s" % ("gemini", str(exc)[:100]))
        if PROVIDER_STATS:
            print("\n  race stats:")
            for pv, stv in PROVIDER_STATS.items():
                print("    %-11s ok=%d fail=%d last=%.1fs" % (pv, stv["ok"], stv["fail"], stv["last"]))
        print("\n  model groq    : %s" % cfg.get("groq_model"))
        print("  chain         : %s" % cfg.get("providers"))
        return 0
    if argv[0] == "--state":
        state_show()
        return 0
    if argv[0] == "--feel":
        args = " ".join(argv[1:]).strip()
        if not args:
            print("Use: python jarvis.py --feel praised|success|fail|scolded|rest|learned [note]")
            return 1
        parts = args.split(" ", 1)
        st = state_event(parts[0], 1.0, parts[1] if len(parts) > 1 else "")
        print("mood ab: %s (khushi %.2f, stress %.2f, energy %.2f)"
              % (st["mood_name"], st["pleasure"], st["stress"], st["energy"]))
        return 0
    if argv[0] == "--agent":
        cfg = load_config()
        sub = argv[1] if len(argv) > 1 else "list"
        if sub == "list":
            ags = agent_list()
            if not ags:
                print("Koi agent nahi. Banao: python jarvis.py --agent new \"Naam\" \"role\"")
                return 0
            print("%d agent:" % len(ags))
            for slug, a in ags:
                print("  - %s (%s) | %d kaam kiye" % (slug, a.get("name", ""), len(a.get("memory", []))))
            return 0
        if sub == "new":
            if len(argv) < 4:
                print('Use: python jarvis.py --agent new "Research Bot" "internet par research karke report deta hai"')
                return 1
            slug, a = agent_create(argv[2], argv[3], argv[4] if len(argv) > 4 else "", cfg)
            print("OK: agent bana -> %s (%s)" % (slug, a["name"]))
            return 0
        if sub == "run":
            if len(argv) < 4:
                print('Use: python jarvis.py --agent run <slug> "kaam"')
                return 1
            ok_a, msg = agent_run(argv[2], " ".join(argv[3:]), cfg, load_key())
            print(("OK: " if ok_a else "FAIL: ") + str(msg)[:800])
            return 0 if ok_a else 1
        if sub == "auto":
            if len(argv) < 3:
                print('Use: python jarvis.py --agent auto "kaam"')
                return 1
            task = " ".join(argv[2:])
            slug, data = agent_create(task[:24], "Is kaam ka specialist: " + task, "", cfg, load_key())
            print("Agent bana: %s (%s)" % (data["name"], slug))
            ok_a, msg = agent_run(slug, task, cfg, load_key())
            print(("OK: " if ok_a else "FAIL: ") + str(msg)[:600])
            return 0
        if sub in ("del", "delete"):
            ok_d = agent_delete(argv[2] if len(argv) > 2 else "")
            print("hataya" if ok_d else "nahi mila")
            return 0
        print("sub: list | new | run | del")
        return 0
    if argv[0] == "--pack":
        if len(argv) < 2 or argv[1] in ("list", "-l"):
            print("Packs: %s" % ", ".join(TOPIC_PACKS))
            print("Use: python jarvis.py --pack voice")
            return 0
        n_add, added = pack_add(argv[1])
        print("%s pack: %d naye topic" % (argv[1], n_add))
        for t in added:
            print("  - " + t[:85])
        print("\nAb: python jarvis.py --bulk 5")
        return 0
    if argv[0] == "--collect-plan":
        cfg = load_config()
        domain = " ".join(argv[1:]).strip()
        if not domain:
            print("Use: python jarvis.py --collect-plan \"voice AI, Hindi speech\"")
            return 1
        added = topics_plan(domain, cfg, load_key(), 20)
        print("%d naye topic bane:" % len(added))
        for t in added:
            print("  - " + t[:90])
        print("\nAb: python jarvis.py --bulk 5")
        return 0
    if argv[0] == "--topics":
        cfg = load_config()
        words = " ".join(argv[1:]).strip()
        if not words:
            d = topics_load()
            print("Topics: %d | done: %d" % (len(d["topics"]), len(d["done"])))
            for t in d["topics"][-20:]:
                print(("  [x] " if t in d["done"] else "  [ ] ") + t[:85])
            return 0
        d = topics_load()
        for t in [x.strip() for x in words.split(",") if x.strip()]:
            if t.lower() not in {y.lower() for y in d["topics"]}:
                d["topics"].append(t)
        topics_save(d)
        print("Topics ab: %d" % len(d["topics"]))
        return 0
    if argv[0] == "--collect-new":
        cfg = load_config()
        key_c = load_key()
        n = 6
        for a in argv[1:]:
            if a.isdigit():
                n = int(a)
        # jo packs ke topics abhi tak nahi laaye, wo add karo
        added_total = 0
        for pk in ("voice", "youtube", "agent"):
            n_add, _a = pack_add(pk)
            added_total += n_add
        # model se aur naye topics
        try:
            extra = topics_plan("advanced AI, speech, agent and creator technology 2026", cfg, key_c, 12)
            added_total += len(extra)
        except Exception:
            pass
        print("Naye topic jode: %d" % added_total)
        done, msg = bulk_collect(cfg, key_c, limit=n)
        print(("OK: " if done else "INFO: ") + msg)
        print("\nAur laane ke liye dobara: python jarvis.py --collect-new %d" % n)
        return 0
    if argv[0] == "--bulk":
        cfg = load_config()
        n = 5
        for a in argv[1:]:
            if a.isdigit():
                n = int(a)
        done, msg = bulk_collect(cfg, load_key(), limit=n)
        print(("OK: " if done else "INFO: ") + msg)
        return 0
    if argv[0] == "--queue-clean":
        q = read_json(QUEUE_PATH, [])
        keep = [x for x in (q if isinstance(q, list) else []) if looks_like_query(str(x.get("topic", "")))]
        write_json(QUEUE_PATH, keep)
        print("Queue saaf: %d hataye, %d bache" % (len(q) - len(keep) if isinstance(q, list) else 0, len(keep)))
        return 0
    if argv[0] == "--queue":
        cfg = load_config()
        topic = " ".join(argv[1:]).strip()
        if not topic:
            q = read_json(QUEUE_PATH, [])
            print("Queue (%d):" % (len(q) if isinstance(q, list) else 0))
            for x in (q if isinstance(q, list) else [])[-10:]:
                print("  -", str(x.get("topic", ""))[:90])
            print("\nAdd karne ke liye: python jarvis.py --queue \"topic\"")
            return 0
        added = queue_topic(topic, cfg)
        print(("Queue me daala: " if added else "Pehle se queue me hai: ") + topic)
        return 0
    if argv[0] == "--auto-collect":
        cfg = load_config()
        done, msg = process_queue(cfg, load_key(), limit=3)
        print(("OK: " if done else "INFO: ") + msg)
        q = read_json(QUEUE_PATH, [])
        print("Queue me abhi %d topic baaki" % (len(q) if isinstance(q, list) else 0))
        return 0
    if argv[0] == "--deep":
        cfg = load_config()
        flags = [a for a in argv[1:] if a.startswith("--")]
        topic = " ".join(a for a in argv[1:] if not a.startswith("--")).strip()
        if not topic:
            print("Use: python jarvis.py --deep \"topic\" [--build]")
            return 1
        print("Deep research: %s\n" % topic)
        ok_d, msg = deep_research(topic, cfg, load_key(),
                                  build="--build" in flags,
                                  project=("--project" in flags) or ("--build" in flags),
                                  include="--include" in flags,
                                  push="--push" in flags)
        print(("\nOK: " if ok_d else "\nFAIL: ") + msg)
        return 0 if ok_d else 1
    if argv[0] == "--collect":
        cfg = load_config()
        topic = " ".join(argv[1:]).strip()
        if not topic:
            print("Use: python jarvis.py --collect \"topic ya sawaal\"")
            return 1
        ok_c, msg = collect_topic(topic, cfg, load_key())
        print(("OK: " if ok_c else "FAIL: ") + msg)
        return 0 if ok_c else 1
    if argv[0] == "--learn":
        cfg = load_config()
        n = 8
        for a in argv[1:]:
            if a.isdigit():
                n = int(a)
        ok_l, msg = learn_from_vault(cfg, load_key(), limit=n)
        print(("OK: " if ok_l else "FAIL: ") + msg)
        return 0 if ok_l else 1
    if argv[0] == "--vault-clean":
        cfg = load_config()
        d = data_dir(cfg)
        seen, removed = {}, 0
        for n in sorted(os.listdir(d)):
            fp = os.path.join(d, n)
            if not os.path.isfile(fp) or n.startswith("."):
                continue
            fh = _file_hash(fp)
            if not fh:
                continue
            if fh in seen:
                try:
                    os.remove(fp)
                    removed += 1
                    print("  hataya: %s (duplicate of %s)" % (n, seen[fh]))
                except OSError:
                    pass
            else:
                seen[fh] = n
        write_json(IMPORT_HASHES, seen)
        chunks, nfiles, _ = build_index(cfg, force=True)
        print("\n%d duplicate hataye. Vault: %d file, %d hisse" % (removed, nfiles, len(chunks)))
        return 0
    if argv[0] == "--import-all":
        cfg = load_config()
        src = os.path.expanduser(argv[1] if len(argv) > 1 else "/sdcard/Download")
        if not os.path.isdir(src):
            print("Folder nahi mila: %s" % src)
            return 1
        exts = (".txt", ".md", ".markdown", ".csv", ".json", ".pdf", ".docx", ".xlsx")
        files = []
        for root, dirs, names in os.walk(src):
            dirs[:] = [d for d in dirs if not d.startswith(".")][:30]
            for n in names:
                if n.lower().endswith(exts):
                    fp = os.path.join(root, n)
                    try:
                        if 200 < os.path.getsize(fp) < 8 * 1024 * 1024:
                            files.append(fp)
                    except OSError:
                        pass
            if len(files) >= 120:
                break
        if not files:
            print("Koi padhne layak file nahi mili (%s)" % ", ".join(exts))
            return 1
        print("%d file mili - vault me daal raha hoon..." % len(files))
        done = 0
        for fp in files:
            try:
                msg = import_data(fp, cfg)
                done += 1
                print("  [%d/%d] %s" % (done, len(files), os.path.basename(fp)[:60]))
            except Exception as exc:
                print("  skip %s (%s)" % (os.path.basename(fp)[:40], exc))
        chunks, nfiles, _ = build_index(cfg, force=True)
        print("\nVault: %d file, %d hisse" % (nfiles, len(chunks)))
        return 0
    if argv[0] == "--teach":
        cfg = load_config()
        text = " ".join(argv[1:]).strip()
        if not text:
            b = load_brain()
            print("Sikhane ka tareeka: python jarvis.py --teach \"hamesha chhoti line me jawab do\"")
            print("Agar 'hamesha/always/aise bolo' likhoge to STYLE me jayega, warna YAAD me.")
            print("\nAbhi dimaag me: %d facts, %d style, %d sabak" % (len(b["facts"]), len(b["style"]), len(b["lessons"])))
            return 0
        low = text.lower()
        kind = "style" if any(k in low for k in ("hamesha", "always", "aise bolo", "aisa bolo", "tone", "style")) else "facts"
        brain_add(kind, text)
        print("Sikh liya (%s): %s" % (kind, text))
        return 0
    if argv[0] in ("--bugs", "--check"):
        target = argv[1] if len(argv) > 1 and not argv[1].startswith("-") else None
        rep, n = bug_report(load_config())
        print(rep)
        print("\nTotal: %d cheez" % n)
        return 0 if n == 0 else 1
    if argv[0] == "--fix-bugs":
        issues = bug_scan()
        if not issues:
            print("Koi bug nahi mila - code saaf hai")
            return 0
        print("Pehla issue: %s" % issues[0])
        ok_f, msg = self_request("Is bug ko theek karo: %s" % issues[0], load_config(), load_key(), confirm=True)
        print(("OK: " if ok_f else "FAIL: ") + msg)
        return 0 if ok_f else 1
    if argv[0] == "--behaviour":
        cfg = load_config()
        pairs = [a for a in argv[1:] if "=" in a]
        if not pairs:
            b = behaviour_cfg(cfg)
            print("Abhi ka behaviour: %s" % b)
            print("\nBadalne ke liye: python jarvis.py --behaviour relation=dost place=ghar laugh=on")
            print("  relation: boss | dost | ustaad | maa | ajnabi")
            print("  place   : ghar | bazaar | office | aspataal | mandir")
            print("  age     : bachcha | kishor | jawan | buzurg")
            print("  laugh   : on | off   |  backchannel: on | off")
            return 0
        b = behaviour_cfg(cfg)
        for pair in pairs:
            k, v = pair.split("=", 1)
            k, v = k.strip(), v.strip().lower()
            if k in ("laugh", "backchannel"):
                b[k] = v in ("on", "1", "true", "yes", "haan")
            elif k in ("relation", "place", "age"):
                b[k] = v
        cfg["behaviour"] = b
        save_config(cfg)
        print("Behaviour set: %s" % b)
        return 0
    if argv[0] == "--push-file":
        cfg = load_config()
        if len(argv) < 2:
            print("Use: python jarvis.py --push-file /sdcard/Download/file.txt [repo/path.txt]")
            return 1
        src = os.path.expanduser(argv[1])
        if not os.path.isfile(src):
            print("File nahi mili: %s" % src)
            return 1
        tok = gh_token()
        if not tok:
            print("GitHub token nahi: python jarvis.py --setkey github")
            return 1
        dest = argv[2] if len(argv) > 2 else "jarvis-kit/files/%s" % os.path.basename(src)
        repo = cfg.get("brain_repo") or "bhupendarsingh785/toonistaan-studio"
        try:
            with open(src, "rb") as f:
                content = base64.b64encode(f.read()).decode()
        except OSError as exc:
            print("Padh nahi paya: %s" % exc)
            return 1
        url = "/repos/%s/contents/%s" % (repo, dest)
        body = {"message": "add %s" % os.path.basename(src), "content": content}
        cur, _e = gh_api(url, "GET", None, tok)
        if cur and cur.get("sha"):
            body["sha"] = cur["sha"]
        res, err = gh_api(url, "PUT", body, tok)
        if res:
            print("OK: GitHub par chala gaya -> https://github.com/%s/blob/main/%s" % (repo, dest))
            return 0
        print("FAIL: %s" % (err or "push fail"))
        return 1
    if argv[0] == "--diag":
        deep = "--deep" in argv
        txt, n = diagnose(load_config(), deep=deep)
        print(txt)
        return 0 if n == 0 else 1
    if argv[0] == "--mind":
        cfg = load_config()
        sub = (argv[1] if len(argv) > 1 else "show").strip().lower()
        if sub == "show":
            b = load_brain()
            print("Brain: %s" % BRAIN_PATH)
            print("  turns   : %s" % b["stats"].get("turns", 0))
            for k in ("facts", "style", "lessons", "skills"):
                print("  %-8s: %d" % (k, len(b[k])))
                for x in b[k][-5:]:
                    print("      - %s" % x[:100])
            return 0
        if sub in ("push", "pull"):
            ok_r, msg = gh_brain_sync(cfg, sub)
            print(("OK: " if ok_r else "FAIL: ") + msg)
            return 0 if ok_r else 1
        print("Use: --mind show | push | pull")
        return 1
    if argv[0] == "--update":
        url = ("https://raw.githubusercontent.com/bhupendarsingh785/toonistaan-studio/"
               "main/jarvis-kit/jarvis.py")
        print("Naya version laa raha hoon...")
        try:
            new = http_get(url, timeout=45)
        except Exception as exc:
            print("Download fail: %s" % exc)
            return 1
        if "def main(argv)" not in new or len(new) < 50000:
            print("Download adhoora laga - kuch nahi badla")
            return 1
        bak = self_backup()
        try:
            with open(SELF_PATH, "w", encoding="utf-8") as f:
                f.write(new)
            ok_r, msg = self_verify()
        except OSError as exc:
            ok_r, msg = False, str(exc)
        if not ok_r:
            try:
                shutil.copyfile(bak, SELF_PATH)
            except OSError:
                pass
            print("Naya version fail hua (%s) - purana wapas" % msg)
            return 1
        print("Update ho gaya (%d bytes). Backup: %s" % (len(new), os.path.basename(bak)))
        print("Ab chalao: python jarvis.py --serve")
        return 0
    if argv[0] in ("--serve", "--web"):
        cfg = load_config()
        port = 8080
        for a in argv[1:]:
            if a.isdigit():
                port = int(a)
        return serve(cfg, port)
    if argv[0] == "--adb-auto":
        return 0 if adb_auto(load_config(), argv[1:]) else 1
    if argv[0] == "--adb-connect":
        ok_c, msg_c = adb_reconnect(load_config())
        print(("OK: " if ok_c else "INFO: ") + msg_c)
        return 0 if ok_c else 1
    if argv[0] == "--adb":
        cmd = " ".join(argv[1:]).strip()
        if not cmd:
            ok_r, out = adb_ready()
            print("ADB ready: %s (%s)" % (ok_r, out))
            print("Use: python jarvis.py --adb \"input keyevent 3\"")
            return 0 if ok_r else 1
        cfg = load_config()
        ok_r, out = adb_shell(cmd, cfg)
        print(out or ("OK" if ok_r else "fail"))
        return 0 if ok_r else 1
    if argv[0] == "--research":
        q = " ".join(argv[1:]).strip()
        if not q:
            print("Use: python jarvis.py --research \"topic\"")
            return 1
        cfg = load_config()
        print("Research: %s\n" % q)
        ans, used = research(q, cfg, load_key())
        print(ans)
        if used:
            print("\nSources:")
            for i, h in enumerate(used, 1):
                print("  [%d] %s\n      %s" % (i, h["title"][:70], h["url"]))
        return 0
    if argv[0] == "--build":
        idea = " ".join(argv[1:]).strip()
        if not idea:
            print("Use: python jarvis.py --build \"ek expense tracker app\"")
            return 1
        cfg = load_config()
        print("App ban raha hai: %s" % idea)
        path, err = build_app(idea, cfg, load_key())
        if path:
            print("Ban gaya: %s" % path)
            print("Browser me khul gaya hoga. Chaho to GitHub par bhejo: --gh-upload")
            return 0
        print("Nahi bana: %s" % err)
        return 1
    if argv[0] == "--daily":
        cfg = load_config()
        mem = load_memory()
        print(briefing(cfg, mem, load_key()))
        if mem.get("notes"):
            print("\nNotes:")
            for n in mem["notes"][-5:]:
                print("  - %s: %s" % (n.get("at", ""), n.get("text", "")))
        print("\nData vault: %s" % data_dir(cfg))
        return 0
    if argv[0] == "--persona":
        cfg = load_config()
        text = " ".join(argv[1:]).strip()
        if not text:
            cur = ""
            try:
                with open(PERSONA_FILE, "r", encoding="utf-8") as f:
                    cur = f.read().strip()
            except OSError:
                pass
            print("Persona file: %s" % PERSONA_FILE)
            print(cur or "(khaali - default persona chal raha hai)")
            print("\nBadalne ke liye: python jarvis.py --persona \"hamesha zyada pyaar se baat karo\"")
            return 0
        ensure_dirs()
        with open(PERSONA_FILE, "a", encoding="utf-8") as f:
            f.write(text + "\n")
        print("Persona me jod diya: %s" % text)
        return 0
    if argv[0] == "--speed":
        want = (argv[1] if len(argv) > 1 else "").strip().lower()
        if want not in ("fast", "balanced", "quality"):
            print("Use: python jarvis.py --speed fast | balanced | quality")
            print("  fast     = sabse tez (Groq 8B + phone voice)")
            print("  balanced = tez + emotional voice (default)")
            print("  quality  = smart + emotional voice, thoda dheema")
            return 1
        cfg = load_config()
        cfg["speed"] = want
        if want == "fast":
            cfg["providers"] = "groq,gemini,openrouter,local"
            cfg["groq_model"] = "llama-3.1-8b-instant"
            cfg["tts"] = "phone"
            cfg["max_history"] = 6
            cfg["provider_timeout"] = 8
            cfg["turn_budget"] = 10
            cfg["local_timeout"] = 22
        elif want == "balanced":
            cfg["providers"] = "groq,gemini,openrouter,local"
            cfg["groq_model"] = "llama-3.3-70b-versatile"
            cfg["tts"] = "auto"
            cfg["max_history"] = 8
            cfg["provider_timeout"] = 10
            cfg["turn_budget"] = 15
            cfg["local_timeout"] = 28
        else:
            cfg["providers"] = "gemini,groq,openrouter,local"
            cfg["tts"] = "gemini"
            cfg["max_history"] = 12
            cfg["provider_timeout"] = 12
            cfg["turn_budget"] = 18
            cfg["local_timeout"] = 30
        save_config(cfg)
        print("Speed = %s" % want)
        for k in ("providers", "groq_model", "tts", "max_history", "provider_timeout"):
            print("  %-16s %s" % (k, cfg.get(k)))
        return 0
    if argv[0] == "--say":
        text = " ".join(argv[1:]).strip() or "Namaste Boss, main Jarvis hoon. Kaisi lagi meri awaaz?"
        cfg = load_config()
        speak(text, cfg, force_gemini=True)
        return 0
    if argv[0] == "--voices":
        cfg = load_config()
        key = load_key()
        if not key:
            print("Gemini key nahi hai - pehle key daalo")
            return 1
        line = ("Namaste Boss, main Jarvis hoon. Aaj mausam kitna achha hai na? "
                "Bataiye, main aapki kya madad karun?")
        for v in ("Kore", "Aoede", "Leda", "Callirrhoe", "Sulafat", "Despina", "Zephyr"):
            cfg["gemini_voice"] = v
            print("\n  Voice: %s" % v)
            path, err = gemini_tts(line, cfg, key)
            if path and play_audio(path, wav_seconds(path)):
                print("    (suniye)")
            else:
                print("    fail: %s" % err)
        print("\nPasand aayi voice set karo: python jarvis.py --config gemini_voice=Aoede")
        return 0
    if argv[0] == "--test":
        cfg = load_config()
        gkey = load_key()
        order = [x.strip() for x in str(cfg.get("providers", "gemini,groq,openrouter,local")).split(",") if x.strip()]
        print("Provider test (har ek ko 'hi' bhej raha hoon):\n")
        for prov in order:
            if prov == "local":
                srv = find_server(cfg)
                ok_v, ver = server_version(srv)
                print("  %-12s %s" % ("local", "engine OK" if ok_v else "engine nahi mila"))
                continue
            t0 = time.time()
            try:
                if prov == "gemini":
                    if not gkey:
                        print("  %-12s key nahi hai" % prov)
                        continue
                    payload = {"contents": [{"role": "user", "parts": [{"text": "hi"}]}],
                               "generationConfig": {"maxOutputTokens": 20}}
                    resp = api_call("/models/%s:generateContent" % pick_model(gkey, cfg), payload, key=gkey, timeout=40)
                    ok = "_error" not in resp and bool(model_text(resp))
                    info = resp.get("_error", "") if not ok else model_text(resp)[:40]
                else:
                    pkey = load_provider_key(prov)
                    if not pkey:
                        print("  %-12s key nahi hai" % prov)
                        continue
                    print("  %-12s key %d bytes" % (prov, len(pkey)))
                    if prov == "groq":
                        pick_groq_model(cfg, pkey)
                    elif prov == "openrouter":
                        pick_openrouter_model(cfg, pkey)
                    if prov == "openrouter":
                        txt = openrouter_try(cfg, pkey, [{"role": "user", "content": "hi"}])
                    else:
                        txt = openai_chat(prov, [{"role": "user", "content": "hi"}], cfg, pkey, timeout=40)
                    ok = bool(txt)
                    info = txt[:40] if ok else PROVIDER_ERR.get(prov, "fail")[:90]
                print("  %-12s %s  %.1fs  %s" % (prov, "OK  " if ok else "FAIL", time.time() - t0,
                                                 info.replace("\n", " ")))
            except Exception as exc:
                print("  %-12s FAIL  %s" % (prov, exc))
        return 0
    if argv[0] == "--self":
        cfg = load_config()
        text = " ".join(argv[1:]).strip()
        if not text:
            print("Use: python jarvis.py --self \"torch tool me 5 second ka delay add karo\"")
            return 1
        ok, msg = self_request(text, cfg, load_key(), confirm=True)
        print(("OK: " if ok else "NAHI: ") + msg)
        return 0 if ok else 1
    if argv[0] == "--selfcheck":
        ok, msg = self_verify()
        print("Self check: %s (%s)" % ("OK" if ok else "FAIL", msg))
        print("Backups: %s" % (sorted(os.listdir(BACKUP_DIR))[-3:] if os.path.isdir(BACKUP_DIR) else "none"))
        return 0 if ok else 1
    if argv[0] == "--restore":
        print(self_restore(argv[1] if len(argv) > 1 else ""))
        return 0
    if argv[0] == "--briefing":
        cfg = load_config()
        say = briefing(cfg, load_memory(), load_key())
        speak(say, cfg, force_gemini=True)
        return 0
    if argv[0] == "--import":
        if len(argv) < 2:
            print("Use: python jarvis.py --import /sdcard/Download/notes.zip")
            return 1
        cfg = load_config()
        msg, added = import_data(argv[1], cfg)
        print(msg)
        print("Vault: %s" % data_dir(cfg))
        return 0 if added else 1
    if argv[0] == "--vault":
        cfg = load_config()
        d = data_dir(cfg)
        chunks, nfiles, _ = build_index(cfg)
        print("Vault   : %s" % d)
        print("Files   : %d" % nfiles)
        print("Hisse   : %d" % len(chunks))
        for root, dirs, names in os.walk(d):
            for n in sorted(names):
                print("  %s" % os.path.relpath(os.path.join(root, n), d))
        return 0
    if argv[0] == "--reset-memory":
        save_memory({"facts": [], "notes": [], "history": []})
        print("Memory saaf.")
        return 0
    if argv[0] == "--config":
        return set_config(argv[1:])
    if argv[0] == "--once":
        cfg = load_config()
        key = load_key()
        if not key and cfg.get("brain", "gemini") != "local":
            print("API key missing - bash setup.sh chalao, ya: python jarvis.py --brain local")
            return 2
        text = " ".join(argv[1:]).strip()
        if not text:
            print("Kuch likho: python jarvis.py --once \"battery kitna hai\"")
            return 1
        handle_turn(text, cfg, load_memory(), key, heard_text=text)
        return 0
    if argv[0] == "--text":
        cfg = load_config()
        key = load_key()
        if not key and cfg.get("brain", "gemini") != "local":
            print("API key missing - bash setup.sh chalao, ya: python jarvis.py --brain local")
            return 2
        mem = load_memory()
        banner(cfg)
        while True:
            try:
                line = input("\nyou > ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not line:
                continue
            if line.lower() in ("exit", "quit", "band"):
                break
            parts = [x.strip() for x in line.splitlines() if x.strip()]
            for one in (parts if len(parts) > 1 else [line]):
                handle_turn(one, cfg, mem, key, heard_text=one, voice=True)
        return 0

    print(USAGE)
    return 1


if __name__ == "__main__":
    import atexit
    atexit.register(stop_llama)
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        sys.exit(0)
