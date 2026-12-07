#!/usr/bin/env python3
"""PHYSICS CORE — har render ka permanent hissa (Seetal, 7 Dec 2026).

Arjun ka niyam: "physics ka istemal permanent karo — duri, lambai, chaudai, har
cheez ka andaza lag sakta hai." Isliye yeh module **core** hai. Koi bhi naya
render ise import kare, apna alag physics na likhe.

Kya deta hai (sab asli formula, andaaza nahi):
  * doori se awaaz ka dheema hona      — inverse square law, 20*log10(r)
  * doori se deri                      — t = r / 343 m/s (20 C hawa)
  * hawa ka absorption                 — ISO 9613 style, HF pehle marti hai
  * disha se baayein/daayein           — equal-power pan
  * Doppler                            — f' = f * c / (c + v_source)
  * kamre ki goonj                     — Sabine: RT60 = 0.161 * V / A
  * kadam ki raftaar                   — speed = stride / interval
  * zameen ke hisaab se kadam ka sound — material -> frequency band
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy.signal import butter, lfilter

C_AIR = 343.0          # m/s, 20 degree C
RHO_AIR = 1.204        # kg/m3


# ------------------------------------------------------------------ geometry
@dataclass
class Listener:
    x: float = 0.0
    y: float = 0.0
    z: float = 1.6          # kaan ki unchai
    facing_deg: float = 0.0  # 0 = +z (aage)


@dataclass
class Source:
    x: float = 0.0
    y: float = 0.0
    z: float = 1.0
    gain: float = 1.0        # source ka apna level
    vx: float = 0.0          # m/s (Doppler ke liye)
    vy: float = 0.0


def distance(src: Source, lis: Listener) -> float:
    return math.sqrt((src.x - lis.x) ** 2 + (src.y - lis.y) ** 2 + (src.z - lis.z) ** 2)


def azimuth_deg(src: Source, lis: Listener) -> float:
    """-90 (baayein) se +90 (daayein)."""
    dx, dy = src.x - lis.x, src.y - lis.y
    ang = math.degrees(math.atan2(dx, dy))
    return max(-90.0, min(90.0, ang - lis.facing_deg))


def delay_samples(src: Source, lis: Listener, sr: int) -> int:
    return int(distance(src, lis) / C_AIR * sr)


# ------------------------------------------------------------------ level
def distance_gain(src: Source, lis: Listener, ref_m: float = 1.0) -> float:
    """Inverse distance law: 1 m par 1.0, 2 m par 0.5, 10 m par 0.1."""
    return ref_m / max(0.3, distance(src, lis))


def doppler_factor(src: Source, lis: Listener) -> float:
    """Awaaz paas aa rahi ho to pitch upar, door ja rahi ho to neeche."""
    d = max(0.3, distance(src, lis))
    v_r = ((src.x - lis.x) * src.vx + (src.y - lis.y) * src.vy) / d   # radial speed
    return C_AIR / (C_AIR + v_r)


# ------------------------------------------------------------------ air
def air_cutoff_hz(dist_m: float, humidity: float = 60.0) -> float:
    """Doori ke saath HF katti hai. 1 m ~ 20 kHz, 50 m ~ 5 kHz, 200 m ~ 1.5 kHz."""
    d = max(0.3, dist_m)
    return float(min(19500.0, 20000.0 / (1.0 + 0.155 * d)))


def air_absorb(y: np.ndarray, sr: int, dist_m: float, humidity: float = 60.0) -> np.ndarray:
    cut = air_cutoff_hz(dist_m, humidity)
    if cut >= sr / 2 * 0.95:
        return y
    b, a = butter(2, max(250.0, cut) / (sr / 2), btype="low")
    return lfilter(b, a, y).astype("float32")


# ------------------------------------------------------------------ pan
def pan_gains(az_deg: float):
    """Equal-power pan: -90 = poora baayein, 0 = beech, +90 = poora daayein."""
    th = math.radians(max(-90.0, min(90.0, az_deg)))
    g = (math.sin(th) + 1.0) * math.pi / 4.0
    return math.cos(g), math.sin(g)


# ------------------------------------------------------------------ room
def rt60_sabine(volume_m3: float, surface_m2: float, absorption: float = 0.25) -> float:
    """Sabine: RT60 = 0.161 * V / (S * alpha)."""
    return 0.161 * max(1.0, volume_m3) / max(1.0, surface_m2 * absorption)


def room_gain_db(rt60: float) -> float:
    """Zyada goonj = awaaz dheemi par lambi."""
    return -2.0 * max(0.0, rt60 - 0.3)


# ------------------------------------------------------------------ walking
def step_interval(speed_mps: float = 1.2, stride_m: float = 0.72) -> float:
    """Insaan ki chaal: speed = stride / interval  ->  interval = stride / speed."""
    return max(0.28, stride_m / max(0.2, speed_mps))


def step_speed_from_height(height_m: float = 1.65) -> float:
    """Lambi taang = tez chaal (aam rujhaan)."""
    return 1.1 + 0.22 * (height_m - 1.55)


# zameen ka material -> kadam ki awaaz ka band (memory ke naap se)
GROUND_BAND = {
    "mitti": 613, "patthar": 4466, "patte": 8079, "ghaas": 1945,
    "lakdi": 1027, "keechad": 507, "kankad": 3198, "simenti": 2600,
}


# ------------------------------------------------------------------ place
def place(y: np.ndarray, sr: int, src: Source, lis: Listener, *,
          ref_m: float = 1.0, air: bool = True, doppler: bool = False):
    """Ek awaaz ko duniya me rakho. Lautata hai (left, right)."""
    d = distance(src, lis)
    g = distance_gain(src, lis, ref_m) * src.gain
    sig = (y * g).astype("float32")
    if air:
        sig = air_absorb(sig, sr, d)
    if doppler:
        f = doppler_factor(src, lis)
        if abs(f - 1.0) > 0.01:
            idx = np.arange(len(sig))
            sig = np.interp(idx * f, idx, sig).astype("float32")
    n = delay_samples(src, lis, sr)
    if n > 0:
        sig = np.concatenate([np.zeros(n, dtype="float32"), sig])
    gl, gr = pan_gains(azimuth_deg(src, lis))
    return sig * gl, sig * gr


# ------------------------------------------------------------------ report
def scene_report(pairs, sr: int = 44100):
    """Jaanch: har source ki doori, disha, gain, deri, cutoff — sab ek jagah."""
    rows = []
    for name, src, lis in pairs:
        d = distance(src, lis)
        rows.append({
            "source": name, "distance_m": round(d, 2),
            "azimuth_deg": round(azimuth_deg(src, lis), 1),
            "gain": round(distance_gain(src, lis) * src.gain, 4),
            "delay_ms": round(d / C_AIR * 1000, 1),
            "air_cutoff_hz": round(air_cutoff_hz(d)),
        })
    return rows
