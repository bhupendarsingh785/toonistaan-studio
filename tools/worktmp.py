#!/usr/bin/env python3
"""Work Tmp — /tmp (chhota, 64 MB) ki jagah /scratch ka bada temp.

Kyun: sandbox ka /tmp sirf 64 MB ka hai — lambi audio files bhar deti hain
(`OSError: [Errno 28] No space left on device`). Yahan /scratch par 262 GB hai.
"""
from __future__ import annotations
import os, shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _pick_base() -> Path:
    """Bada disk chuno — /tmp kabhi nahi (wo chhota hai, 64 MB sandbox me).

    30 Dec fix: repo khud /tmp ke andar ho (jaise sandbox /tmp/ts) to ROOT/tmp bhi
    /tmp hi rehta hai -> test fail + disk chhoti. Ab candidates me se sabse zyada
    khaali jagah wala chunte hain, jo /tmp ke bahar ho.
    """
    env = os.environ.get("ASTRA_TMP")
    if env:
        return Path(env)
    cands = [ROOT / "tmp", Path("/scratch/astra-tmp"), Path.home() / ".astra-tmp",
             Path("/var/tmp/astra-tmp")]
    best, best_free = None, -1
    for c in cands:
        if str(c).startswith("/tmp"):
            continue
        try:
            c.mkdir(parents=True, exist_ok=True)
            f = shutil.disk_usage(str(c)).free
        except Exception:
            continue
        if f > best_free:
            best, best_free = c, f
    if best is None:                      # kuch nahi mila — purana behaviour
        best = ROOT / "tmp"
        best.mkdir(parents=True, exist_ok=True)
    return best


BASE = _pick_base()


def work_tmp(name: str = "work") -> Path:
    """Bada temp folder (ban jata hai agar na ho)."""
    p = BASE / name
    p.mkdir(parents=True, exist_ok=True)
    return p


def clean(name: str = "") -> None:
    """Temp saaf karo (disk bharne se bachne ke liye)."""
    target = BASE / name if name else BASE
    if target.exists():
        shutil.rmtree(target, ignore_errors=True)


def free_mb(path: Path | None = None) -> int:
    """Kitni jagah bachi hai (MB)."""
    t = shutil.disk_usage(str(path or BASE))
    return t.free // (1024 * 1024)
