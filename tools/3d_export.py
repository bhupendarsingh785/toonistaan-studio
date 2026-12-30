"""3d_export — industry standard 3D export: glTF 2.0 (.glb) with PBR material.

Research (3D industry 2026): glTF/GLB game+web ka standard, PBR = albedo + normal +
roughness + metallic. Yahan numpy-only chhota GLB writer (koi dependency nahi).

    write_glb("out.glb", positions, indices, normals=None, uvs=None, material={...})
    read_glb_json("out.glb") -> dict   (jaanch ke liye)
"""
from __future__ import annotations

import json
import struct

MAGIC = 0x46546C67  # 'glTF'
JSON_CHUNK = 0x4E4F534A
BIN_CHUNK = 0x004E4942

# glTF componentType
FLOAT = 5126
UINT = 5125
USHORT = 5123

# PBR default (metallic-roughness)
PBR_DEFAULT = {
    "baseColorFactor": [0.8, 0.8, 0.8, 1.0],
    "metallicFactor": 0.0,
    "roughnessFactor": 0.6,
}


def _pad4(b: bytes, fill: bytes = b"\x00") -> bytes:
    r = len(b) % 4
    return b if r == 0 else b + fill * (4 - r)


def build_gltf(positions, indices, normals=None, uvs=None, material=None,
               name: str = "mesh") -> tuple[dict, bytes]:
    """positions (N,3) float, indices (M,) int -> (gltf_json, bin_chunk)."""
    import numpy as np

    pos = np.asarray(positions, np.float32).reshape(-1, 3)
    idx = np.asarray(indices).reshape(-1).astype(np.uint32)
    n = len(pos)
    if n == 0 or len(idx) == 0:
        raise ValueError("khali mesh: positions/indices chahiye")

    chunks = []
    views = []
    accessors = []

    def add_view(arr: np.ndarray, target=None):
        b = _pad4(arr.tobytes())
        off = sum(len(c) for c in chunks)
        chunks.append(b)
        v = {"buffer": 0, "byteOffset": off, "byteLength": len(arr.tobytes())}
        if target:
            v["target"] = target
        views.append(v)
        return len(views) - 1

    # POSITION (vec3 float, min/max zaroori)
    v = add_view(pos, 34962)
    accessors.append({"bufferView": v, "componentType": FLOAT, "count": n, "type": "VEC3",
                      "min": [float(x) for x in pos.min(0)], "max": [float(x) for x in pos.max(0)]})
    attrs = {"POSITION": len(accessors) - 1}

    if normals is not None:
        nn = np.asarray(normals, np.float32).reshape(-1, 3)
        v = add_view(nn, 34962)
        accessors.append({"bufferView": v, "componentType": FLOAT, "count": len(nn), "type": "VEC3"})
        attrs["NORMAL"] = len(accessors) - 1

    if uvs is not None:
        uu = np.asarray(uvs, np.float32).reshape(-1, 2)
        v = add_view(uu, 34962)
        accessors.append({"bufferView": v, "componentType": FLOAT, "count": len(uu), "type": "VEC2"})
        attrs["TEXCOORD_0"] = len(accessors) - 1

    v = add_view(idx, 34963)
    accessors.append({"bufferView": v, "componentType": UINT, "count": len(idx), "type": "SCALAR"})
    idx_acc = len(accessors) - 1

    mat = dict(PBR_DEFAULT)
    if material:
        mat.update(material)

    gltf = {
        "asset": {"version": "2.0", "generator": "seetal-3d-export"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": name}],
        "meshes": [{"name": name, "primitives": [
            {"attributes": attrs, "indices": idx_acc, "material": 0, "mode": 4}]}],
        "materials": [{"name": "pbr", "pbrMetallicRoughness": mat}],
        "accessors": accessors,
        "bufferViews": views,
        "buffers": [{"byteLength": sum(len(c) for c in chunks)}],
    }
    return gltf, b"".join(chunks)


def write_glb(path: str, positions, indices, normals=None, uvs=None,
              material=None, name: str = "mesh") -> str:
    """glTF 2.0 binary (.glb) likho. Return: path."""
    gltf, bin_chunk = build_gltf(positions, indices, normals, uvs, material, name)
    js = _pad4(json.dumps(gltf, separators=(",", ":")).encode("utf-8"), b" ")
    bin_p = _pad4(bin_chunk)
    total = 12 + 8 + len(js) + 8 + len(bin_p)
    with open(path, "wb") as f:
        f.write(struct.pack("<III", MAGIC, 2, total))
        f.write(struct.pack("<II", len(js), JSON_CHUNK))
        f.write(js)
        f.write(struct.pack("<II", len(bin_p), BIN_CHUNK))
        f.write(bin_p)
    return path


def read_glb_json(path: str) -> dict:
    """GLB ka JSON chunk wapas (jaanch / test ke liye)."""
    with open(path, "rb") as f:
        head = f.read(12)
        magic, ver, total = struct.unpack("<III", head)
        if magic != MAGIC:
            raise ValueError("ye GLB nahi hai (magic galat)")
        if ver != 2:
            raise ValueError(f"glTF version {ver} — 2 chahiye")
        ln, kind = struct.unpack("<II", f.read(8))
        if kind != JSON_CHUNK:
            raise ValueError("pehla chunk JSON hona chahiye")
        return json.loads(f.read(ln).decode("utf-8").rstrip(" \x00"))


def box_mesh(size: float = 1.0):
    """Chhota test mesh: cube (8 vertices, 12 triangles) + normals."""
    import numpy as np
    s = size / 2.0
    pos = np.array([[x, y, z] for x in (-s, s) for y in (-s, s) for z in (-s, s)], np.float32)
    idx = np.array([0, 1, 3, 0, 3, 2, 4, 6, 7, 4, 7, 5, 0, 4, 5, 0, 5, 1,
                    2, 3, 7, 2, 7, 6, 0, 2, 6, 0, 6, 4, 1, 5, 7, 1, 7, 3], np.uint32)
    nrm = pos / (np.linalg.norm(pos, axis=1, keepdims=True) + 1e-9)
    return pos, idx, nrm
