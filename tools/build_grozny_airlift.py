"""Rebuild the compatibility assets and queued event IDs for older Grozny saves.

Run with Python and NumPy. HOI4 loads the generated assets directly.
"""

import struct
from pathlib import Path

import numpy as np


ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / "gfx/models/units/atcm_il76"


def read_pdx(path):
    data = path.read_bytes()
    assert data.startswith(b"@@b@")
    root = {}
    stack = [root]
    offset = 4
    while offset < len(data):
        if data[offset] == ord("["):
            start = offset
            while data[offset] == ord("["):
                offset += 1
            depth = offset - start
            end = data.index(0, offset)
            name = data[offset:end].decode("ascii")
            stack = stack[:depth]
            child = {}
            stack[-1].setdefault(name, []).append(child)
            stack.append(child)
            offset = end + 1
            continue
        assert data[offset] == ord("!")
        length = data[offset + 1]
        name = data[offset + 2:offset + 2 + length].decode("ascii")
        offset += 2 + length
        kind = chr(data[offset])
        count, = struct.unpack_from("<I", data, offset + 1)
        offset += 5
        if kind == "s":
            assert count == 1
            length, = struct.unpack_from("<I", data, offset)
            offset += 4
            value = data[offset:offset + length - 1].decode("ascii")
            offset += length
        else:
            dtype = {"f": "<f4", "i": "<i4"}[kind]
            value = np.frombuffer(data, dtype, count, offset)
            offset += 4 * count
        stack[-1][name] = value
    return root


def property_bytes(name, kind, value):
    key = name.encode("ascii")
    header = b"!" + bytes([len(key)]) + key + kind.encode("ascii")
    if kind == "s":
        payload = value.encode("ascii") + b"\0"
        return header + struct.pack("<II", 1, len(payload)) + payload
    values = np.asarray(value, {"i": "<i4", "f": "<f4"}[kind])
    return header + struct.pack("<I", values.size) + values.tobytes()


def read_shape(name):
    objects, = read_pdx(MODELS / name)["object"]
    shape, = next(iter(objects.values()))
    return shape


def export_prop(shape, layer, bone, name):
    """Extract the original rigid triangles in bone-local space with their UVs."""
    mesh = shape["mesh"][layer]
    skeleton, = shape["skeleton"]
    joint, = skeleton[bone]
    skin, = mesh["skin"]
    indices = skin["ix"].reshape(-1, 4)[:, 0]
    triangles = mesh["tri"].reshape(-1, 3)
    chosen = triangles[np.all(indices[triangles] == joint["ix"][0], axis=1)]
    assert chosen.size and np.all(skin["w"].reshape(-1, 4)[chosen, 0] == 1)
    vertices, remapped = np.unique(chosen, return_inverse=True)
    inverse_bind = joint["tx"].reshape(4, 3)
    assert np.allclose(inverse_bind[:3], np.eye(3))
    positions = mesh["p"].reshape(-1, 3)[vertices] + inverse_bind[3]
    # These are rigid props. A renderer rebuilding one sees actual triangles
    # immediately, even before any entity animation has been evaluated.
    prefix = "ATCM_grozny_" + name
    data = bytearray(b"@@b@" + property_bytes("pdxasset", "i", [1, 0]))
    data += b"[object\0[[" + (prefix + "Shape").encode() + b"\0[[[mesh\0"
    data += property_bytes("p", "f", positions)
    for key, width in [("n", 3), ("ta", 4), ("u0", 2)]:
        data += property_bytes(key, "f", mesh[key].reshape(-1, width)[vertices])
    data += property_bytes("tri", "i", remapped)
    data += b"[[[[aabb\0" + property_bytes("min", "f", positions.min(0))
    data += property_bytes("max", "f", positions.max(0)) + b"[[[[material\0"
    material, = mesh["material"]
    for key in ("shader", "diff", "n", "spec"):
        data += property_bytes(key, "s", material[key])
    (MODELS / ("atcm_grozny_" + name + ".mesh")).write_bytes(data)


def pending_events(first, last, scene, entry):
    # Older saves can have any one of these events in the queue. Hand off
    # once, or just remove the old props if the sequence had already ended.
    flag = f"ATCM_grozny_{scene}_on_map"
    for event_id in range(first, last + 1):
        effect = f"country_event = {{ id = atcm_il76.{entry} }}"
        if event_id == last:
            effect = f"ATCM_clear_old_grozny_{scene} = yes"
        yield (
            f"country_event = {{\n\tid = atcm_grozny_airlift.{event_id}\n"
            f"\thidden = yes\n\tis_triggered_only = yes\n"
            f"\ttrigger = {{ has_global_flag = {flag} }}\n"
            f"\timmediate = {{ {effect} }}\n\toption = {{ name = OK }}\n}}"
        )


def main():
    drop = read_shape("atcm_il76_drop.mesh")
    transport = read_shape("atcm_il76.mesh")
    for shape, layer, bone, prop in [
        (drop, 0, "airframe", "airframe"), (drop, 1, "jumper_1", "jumper"),
        (drop, 1, "canopy_1", "canopy"), (transport, 0, "undercarriage", "gear"),
    ]:
        export_prop(shape, layer, bone, prop)

    blocks = [*pending_events(100, 155, "drop", 3), *pending_events(200, 225, "landing", 4)]
    header = "# Queued events in saves from the hourly animation.\nadd_namespace = atcm_grozny_airlift"
    (ROOT / "events/ATCM_grozny_airlift_frames.txt").write_text(
        "\n\n".join([header, *blocks]) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
