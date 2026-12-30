"""vfx3d — 3D render ko asli jaisa dikhane wale post-VFX (numpy only).

3D studio (toonistaan) ke frames par lagta hai — 12 realism badlaav (video se seekhe, 30 Dec 2026):
  procedural_noise, normal_map, roughness_map, ambient_occlusion, soft_shadow,
  hdri_sky, terrain_deform, suspension_physics, volumetric_light, color_grade
Frame: float32 (H, W, 3) 0..1.

    from tools.vfx3d import apply_vfx
    out = apply_vfx(frame, ["hdri_sky", "ambient_occlusion", "color_grade"])
"""
from __future__ import annotations

import numpy as np

FX = {}


def fx(name):
    def deco(fn):
        FX[name] = fn
        return fn
    return deco


def _fbm(h, w, scale=48, seed=0, t=0.0):
    """sasta value-noise fbm (koi dependency nahi)."""
    rng = np.random.default_rng(seed)
    out = np.zeros((h, w), np.float32)
    amp, sc = 1.0, float(scale)
    for _ in range(4):
        gh, gw = max(2, int(h / sc) + 2), max(2, int(w / sc) + 2)
        g = rng.random((gh, gw)).astype(np.float32)
        ys = np.linspace(0, gh - 1.001, h)
        xs = np.linspace(0, gw - 1.001, w)
        y0 = ys.astype(int); x0 = xs.astype(int)
        fy = (ys - y0)[:, None]; fx_ = (xs - x0)[None, :]
        a = g[y0][:, x0]; b = g[y0][:, x0 + 1]
        c = g[y0 + 1][:, x0]; d = g[y0 + 1][:, x0 + 1]
        n = (a * (1 - fx_) + b * fx_) * (1 - fy) + (c * (1 - fx_) + d * fx_) * fy
        out += amp * n
        amp *= 0.5; sc *= 0.5
    out = (out - out.min()) / (out.max() - out.min() + 1e-6)
    return out


@fx("procedural_noise")
def procedural_noise(frame, amount=0.35, scale=48, seed=0):
    H, W = frame.shape[:2]
    n = _fbm(H, W, scale, seed)
    return np.clip(frame * (1 + amount * (n - 0.5) * 2)[..., None], 0, 1)


@fx("normal_map")
def normal_map(frame, strength=0.5, scale=24, seed=0):
    H, W = frame.shape[:2]
    h = _fbm(H, W, scale, seed)
    gy, gx = np.gradient(h)
    shade = np.clip(1 + strength * (gx * 0.5 - gy * 0.5) * 20, 0.4, 1.8)
    return np.clip(frame * shade[..., None], 0, 1)


@fx("roughness_map")
def roughness_map(frame, amount=0.5, scale=32, seed=0):
    H, W = frame.shape[:2]
    n = _fbm(H, W, scale, seed)
    lum = frame.mean(-1, keepdims=True)
    spec = np.clip(lum - 0.45, 0, 1) * n[..., None]
    return np.clip(frame + spec * amount, 0, 1)


@fx("ambient_occlusion")
def ambient_occlusion(frame, amount=0.35, bottom=0.45, seed=0):
    H, W = frame.shape[:2]
    yy = np.linspace(0, 1, H, dtype=np.float32)[:, None]
    mask = np.clip((yy - (1 - bottom)) / max(1e-6, bottom), 0, 1)
    n = _fbm(H, W, 40, seed) * 0.3 + 0.7
    return np.clip(frame * (1 - amount * mask * n)[..., None], 0, 1)


@fx("soft_shadow")
def soft_shadow(frame, pos=(0.5, 0.85), size=(0.25, 0.06), strength=0.5):
    H, W = frame.shape[:2]
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    d = ((xx - pos[0] * W) / max(1e-6, size[0] * W)) ** 2 + ((yy - pos[1] * H) / max(1e-6, size[1] * H)) ** 2
    m = np.exp(-d * 2.0)
    return np.clip(frame * (1 - strength * m)[..., None], 0, 1)


@fx("hdri_sky")
def hdri_sky(frame, top=(0.17, 0.23, 0.42), bottom=(0.95, 0.63, 0.29), height=0.45, sun=(0.7, 0.2)):
    H, W = frame.shape[:2]
    yy = np.linspace(0, 1, H, dtype=np.float32)
    k = np.clip(yy / max(1e-6, height), 0, 1)[:, None, None]
    sky = np.asarray(top, np.float32) * (1 - k) + np.asarray(bottom, np.float32) * k
    mask = np.clip(1 - yy / max(1e-6, height), 0, 1)[:, None, None]
    out = frame * (1 - mask) + sky * mask
    sx, sy = sun[0] * W, sun[1] * H
    yy2, xx2 = np.mgrid[0:H, 0:W].astype(np.float32)
    d = np.sqrt((xx2 - sx) ** 2 + (yy2 - sy) ** 2)
    glow = np.clip(1 - d / (H * 0.2), 0, 1) ** 2
    out = out + glow[..., None] * np.asarray((1.0, 0.82, 0.54), np.float32) * 0.6
    return np.clip(out, 0, 1)


@fx("terrain_deform")
def terrain_deform(frame, a=(0.35, 1.0), b=(0.55, 0.6), width=6.0, strength=0.35):
    H, W = frame.shape[:2]
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    x0, y0 = a[0] * W, a[1] * H
    x1, y1 = b[0] * W, b[1] * H
    dx, dy = x1 - x0, y1 - y0
    L2 = dx * dx + dy * dy + 1e-9
    t = np.clip(((xx - x0) * dx + (yy - y0) * dy) / L2, 0, 1)
    d = np.sqrt((xx - (x0 + t * dx)) ** 2 + (yy - (y0 + t * dy)) ** 2)
    line = np.exp(-(d / max(1e-6, width)) ** 2)
    return np.clip(frame * (1 - strength * line)[..., None], 0, 1)


@fx("suspension_physics")
def suspension_physics(frame, amp=0.02, freq=2.5, t=0.0):
    H = frame.shape[0]
    shift = int(round(amp * np.sin(2 * np.pi * freq * t) * H))
    return np.roll(frame, shift, axis=0)


@fx("volumetric_light")
def volumetric_light(frame, pos=(0.5, 0.0), spread=0.35, strength=0.5,
                     color=(1.0, 0.89, 0.69)):
    H, W = frame.shape[:2]
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    cx, cy = pos[0] * W, pos[1] * H
    ang = np.arctan2(yy - cy, xx - cx)
    beam = np.exp(-(ang / max(1e-6, spread)) ** 2)
    fall = np.exp(-(((yy - cy) / max(1.0, H)) ** 2) * 3.0)
    m = beam * fall
    return np.clip(frame + m[..., None] * np.asarray(color, np.float32) * strength, 0, 1)


@fx("color_grade")
def color_grade(frame, contrast=1.12, warmth=0.06, lift=0.02):
    """cinematic grade: contrast + warmth + halka lift."""
    out = (frame - 0.5) * contrast + 0.5
    out = out + np.asarray((warmth, warmth * 0.4, -warmth * 0.6), np.float32)
    return np.clip(out + lift, 0, 1)


def apply_vfx(frame: np.ndarray, names: list[str], **kw) -> np.ndarray:
    """preset list lagao. Har name FX me hona chahiye (warna saaf error)."""
    out = np.asarray(frame, np.float32).copy()
    for n in names:
        if n not in FX:
            raise KeyError(f"anjaan vfx '{n}'. Chalne wale: {sorted(FX)}")
        params = kw.get(n, {})
        out = FX[n](out, **params)
    return out
