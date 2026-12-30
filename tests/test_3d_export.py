"""tests/test_3d_export.py — glTF 2.0 (GLB) export + PBR material."""
import importlib

import pytest

m = importlib.import_module("tools.3d_export")


def test_write_and_read_glb(tmp_path):
    pos, idx, nrm = m.box_mesh()
    p = tmp_path / "box.glb"
    m.write_glb(str(p), pos, idx, normals=nrm)
    assert p.exists() and p.stat().st_size > 100
    j = m.read_glb_json(str(p))
    assert j["asset"]["version"] == "2.0"
    assert j["meshes"][0]["primitives"][0]["attributes"]["POSITION"] == 0
    assert j["accessors"][0]["count"] == 8
    assert j["accessors"][0]["type"] == "VEC3"


def test_pbr_material_defaults_and_override(tmp_path):
    pos, idx, _ = m.box_mesh()
    p = tmp_path / "a.glb"
    m.write_glb(str(p), pos, idx)
    j = m.read_glb_json(str(p))
    mat = j["materials"][0]["pbrMetallicRoughness"]
    assert "baseColorFactor" in mat and "roughnessFactor" in mat
    p2 = tmp_path / "b.glb"
    m.write_glb(str(p2), pos, idx, material={"roughnessFactor": 0.2, "metallicFactor": 0.9})
    j2 = m.read_glb_json(str(p2))
    assert j2["materials"][0]["pbrMetallicRoughness"]["roughnessFactor"] == 0.2


def test_empty_mesh_raises():
    with pytest.raises(ValueError):
        m.build_gltf([], [])


def test_read_rejects_non_glb(tmp_path):
    p = tmp_path / "x.bin"
    p.write_bytes(b"not a glb file at all")
    with pytest.raises(ValueError):
        m.read_glb_json(str(p))


def test_indices_accessor_present(tmp_path):
    pos, idx, _ = m.box_mesh()
    p = tmp_path / "c.glb"
    m.write_glb(str(p), pos, idx)
    j = m.read_glb_json(str(p))
    prim = j["meshes"][0]["primitives"][0]
    acc = j["accessors"][prim["indices"]]
    assert acc["count"] == len(idx) and acc["type"] == "SCALAR"
