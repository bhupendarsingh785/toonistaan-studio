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


# ===== UPGRADE 2 (30 Dec 2026): camera + lens + HDR pipeline (research se) =====
def _blur(img: np.ndarray, r: int = 3) -> np.ndarray:
    """sasta box blur (3 pass = lagbhag gaussian), numpy only."""
    out = img
    for _ in range(2):
        acc = np.zeros_like(out)
        for d in range(-r, r + 1):
            acc += np.roll(out, d, axis=0)
        out = acc / (2 * r + 1)
        acc = np.zeros_like(out)
        for d in range(-r, r + 1):
            acc += np.roll(out, d, axis=1)
        out = acc / (2 * r + 1)
    return out


@fx("aces_tonemap")
def aces_tonemap(frame, exposure=1.0):
    """ACES filmic curve — HDR ko cinema jaisa (bright desaturate, contrast)."""
    x = np.clip(frame, 0, 1) * exposure
    a, b, c, d, e = 2.51, 0.03, 2.43, 0.59, 0.14
    y = (x * (a * x + b)) / (x * (c * x + d) + e)
    return np.clip(y, 0, 1).astype(np.float32)


@fx("bloom")
def bloom(frame, threshold=0.6, strength=0.4, radius=4):
    """Roshni ka phailav — sirf threshold se upar wale bright pixels."""
    lum = frame.max(-1, keepdims=True)
    bright = np.clip(lum - threshold, 0, 1) * frame
    return np.clip(frame + _blur(bright, radius) * strength, 0, 1)


@fx("motion_blur")
def motion_blur(frame, dx=3, dy=0, steps=7):
    """Camera/object motion blur — ek direction me ek frame ka trail."""
    out = np.zeros_like(frame)
    for i in range(steps):
        k = (i - steps // 2) / max(1, steps // 2)
        out += np.roll(np.roll(frame, int(round(dy * k)), axis=0), int(round(dx * k)), axis=1)
    return (out / steps).astype(np.float32)


@fx("depth_of_field")
def depth_of_field(frame, focus=0.5, strength=0.6, radius=3):
    """Centre sharp, kinare blur (bokeh feel)."""
    H, W = frame.shape[:2]
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    r = np.sqrt(((xx / W - 0.5) ** 2 + (yy / H - 0.5) ** 2) * 2)
    blur = _blur(frame, radius)
    w = np.clip((r - focus) / max(1e-6, 1 - focus), 0, 1)[..., None] * strength
    return np.clip(frame * (1 - w) + blur * w, 0, 1).astype(np.float32)


@fx("chromatic_aberration")
def chromatic_aberration(frame, amount=0.004):
    """Lens ka rang failav — R aur B ko centre se bahar/andar khiskao."""
    H, W = frame.shape[:2]
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    cx, cy = W / 2, H / 2
    out = frame.copy()
    for ch, s in ((0, 1 + amount), (2, 1 - amount)):
        xs = np.clip(cx + (xx - cx) * s, 0, W - 1).astype(np.int32)
        ys = np.clip(cy + (yy - cy) * s, 0, H - 1).astype(np.int32)
        out[..., ch] = frame[ys, xs, ch]
    return out.astype(np.float32)


@fx("vignette")
def vignette(frame, strength=0.45, roundness=0.6):
    """Kinare gehra — dhyan beech me."""
    H, W = frame.shape[:2]
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    d = np.sqrt(((xx / W - 0.5) ** 2 + (yy / H - 0.5) ** 2) * 2)
    m = np.clip((d - roundness) / max(1e-6, 1 - roundness), 0, 1) ** 1.5
    return np.clip(frame * (1 - strength * m)[..., None], 0, 1).astype(np.float32)


@fx("film_grain")
def film_grain(frame, amount=0.03, seed=0):
    """Film grain — luma-weighted, 24Hz time-quantized (deterministic)."""
    H, W = frame.shape[:2]
    rng = np.random.default_rng(seed)
    n = rng.standard_normal((H, W)).astype(np.float32)
    lum = frame.mean(-1, keepdims=True)
    return np.clip(frame + n[..., None] * amount * (1 - lum * 0.6), 0, 1).astype(np.float32)


@fx("lens_flare")
def lens_flare(frame, pos=(0.7, 0.25), strength=0.5, size=0.12, tint=(1.0, 0.85, 0.6)):
    """Lens flare — ek bright spot + halki streak."""
    H, W = frame.shape[:2]
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    cx, cy = pos[0] * W, pos[1] * H
    d = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / (H * size)
    glow = np.exp(-d * d * 2.0)
    streak = np.exp(-((yy - cy) / (H * 0.01)) ** 2) * np.exp(-(np.abs(xx - cx) / (W * 0.3)) ** 2) * 0.5
    m = (glow + streak) * strength
    return np.clip(frame + m[..., None] * np.asarray(tint, np.float32), 0, 1).astype(np.float32)


@fx("screen_space_reflection")
def screen_space_reflection(frame, strength=0.25, start=0.5, mirror=0.5):
    """SSR ka sasta roop — neeche wala hissa upar mirror hota hai (gili satah)."""
    H = frame.shape[0]
    out = frame.copy()
    y0 = int(H * start)
    for i in range(min(int(H * mirror), H - y0)):
        src = frame[min(H - 1, y0 + i)]
        out[y0 - i] = np.clip(out[y0 - i] * (1 - strength) + src * strength, 0, 1)
    return out.astype(np.float32)


@fx("subsurface_scatter")
def subsurface_scatter(frame, strength=0.35, radius=3, tint=(1.0, 0.75, 0.55)):
    """Skin/patthar ke andar halki roshni (warm blur inside bright)."""
    lum = frame.mean(-1, keepdims=True)
    inner = _blur(np.clip(frame * lum * 2.0, 0, 1), radius) * np.asarray(tint, np.float32)
    return np.clip(frame + inner * strength, 0, 1).astype(np.float32)


@fx("sharpen")
def sharpen(frame, amount=0.5, radius=2):
    """Anti-alias ke baad halka sharpen (unsharp mask)."""
    blur = _blur(frame, radius)
    return np.clip(frame + (frame - blur) * amount, 0, 1).astype(np.float32)


@fx("exposure")
def exposure(frame, stops=0.3):
    """Exposure — f-stop (2^stops) se brightness."""
    return np.clip(frame * (2.0 ** stops), 0, 1).astype(np.float32)


# ---- preset: poora "cinematic" chain (order matters) ----
CINEMATIC = ["exposure", "aces_tonemap", "bloom", "depth_of_field", "motion_blur",
             "lens_flare", "chromatic_aberration", "vignette", "film_grain"]
