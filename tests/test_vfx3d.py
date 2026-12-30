"""tests/test_vfx3d.py — 3D studio post-VFX (12 realism effects)."""
import numpy as np
import pytest

from tools.vfx3d import FX, apply_vfx

H, W = 48, 64
BASE = np.random.default_rng(0).random((H, W, 3)).astype(np.float32) * 0.4 + 0.3


@pytest.mark.parametrize("name", sorted(FX))
def test_effect_shape_finite_changes(name):
    out = FX[name](BASE, **({"t": 0.12} if name == "suspension_physics" else {}))
    assert out.shape == BASE.shape
    assert np.isfinite(out).all()
    assert float(np.abs(out - BASE).mean()) > 1e-5, f"{name} kuch nahi badalta"


def test_deterministic():
    a = apply_vfx(BASE, ["procedural_noise", "hdri_sky", "color_grade"])
    b = apply_vfx(BASE, ["procedural_noise", "hdri_sky", "color_grade"])
    assert np.allclose(a, b)


def test_unknown_name_raises():
    with pytest.raises(KeyError):
        apply_vfx(BASE, ["naya_jaadu"])


def test_values_in_range():
    out = apply_vfx(BASE, ["hdri_sky", "volumetric_light", "color_grade"])
    assert out.min() >= 0.0 and out.max() <= 1.0


def test_cinematic_preset():
    from tools.vfx3d import CINEMATIC
    out = apply_vfx(BASE, CINEMATIC)
    assert out.shape == BASE.shape
    assert np.isfinite(out).all()
    assert out.min() >= 0.0 and out.max() <= 1.0
    assert float(np.abs(out - BASE).mean()) > 1e-4


def test_all_names_unique_and_present():
    from tools.vfx3d import CINEMATIC
    for n in CINEMATIC:
        assert n in FX, n
