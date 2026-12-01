#!/usr/bin/env python3
"""IndicF5 — official tareeka (model ke saath aaya hua code, pip ka f5-tts nahi).

HF repo `ai4bharat/IndicF5` apne andar poora f5_tts package + INF5Model rakhta hai,
aur AutoModel se khulta hai. Isliye pip wale f5-tts ki version-vedna nahi aati.
"""
from __future__ import annotations
import sys
from pathlib import Path
import numpy as np
import soundfile as sf

_MODEL = [None]


def load():
    if _MODEL[0] is None:
        from transformers import AutoModel
        _MODEL[0] = AutoModel.from_pretrained("ai4bharat/IndicF5", trust_remote_code=True)
        _MODEL[0].eval()
    return _MODEL[0]


def say(text: str, ref_audio: str, ref_text: str, out: str) -> None:
    model = load()
    audio = model(text, ref_audio, ref_text)     # repo ka apna signature
    if isinstance(audio, tuple):
        audio = audio[0]
    audio = np.asarray(audio, dtype="float32").squeeze()
    if audio.size == 0:
        raise RuntimeError("khaali audio")
    sf.write(out, audio, 24000)


if __name__ == "__main__":
    if len(sys.argv) < 5:
        print("use: indicf5_official.py <text> <ref.wav> <ref.txt> <out.wav>", file=sys.stderr)
        raise SystemExit(2)
    say(sys.argv[1], sys.argv[2], Path(sys.argv[3]).read_text().strip(), sys.argv[4])
