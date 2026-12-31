"""Read-only triage of ordinary, uncompressed glTF 2.0 binary meshes. Python 3.9+."""
import argparse
from collections import Counter
import hashlib
import json
from math import isfinite
from pathlib import Path
import struct
import sys


def require(test, reason):
    if not test:
        raise ValueError(reason)


def index(seq, key):
    require(type(key) is int and 0 <= key < len(seq), "index out of bounds")
    return seq[key]


def parse(data):
    magic, version, length, size, kind = struct.unpack_from("<4s4I", data)
    require((magic, version, length, kind) == (b"glTF", 2, len(data), 0x4e4f534a), "bad GLB header")
    require(size % 4 == 0 and 28 + size <= length, "bad JSON chunk length")
    doc = json.loads(data[20:20+size])
    require(doc["asset"]["version"] == "2.0", "expected glTF 2.0")
    size_bin, kind = struct.unpack_from("<II", data, 20+size)
    require(kind == 0x004e4942 and size_bin % 4 == 0 and 28+size+size_bin == length,
            "expected exactly JSON and BIN chunks")
    require(len(doc["buffers"]) == 1 and "uri" not in doc["buffers"][0], "expected one embedded buffer")
    length = doc["buffers"][0]["byteLength"]
    require(0 <= size_bin-length <= 3, "bad buffer length")
    require(not doc.get("extensionsRequired"), "required extensions unsupported")
    for view in doc["bufferViews"]:
        start, n = view.get("byteOffset", 0), view["byteLength"]
        require(view["buffer"] == 0 and start >= 0 and n > 0 and start+n <= length, "bad buffer view")
        require("EXT_meshopt_compression" not in view.get("extensions", {}), "meshopt unsupported")
    return doc, memoryview(data)[28+size:28+size+length]


def attributes(doc, binary, key, kind):
    a = index(doc["accessors"], key)
    require(a["type"] == kind and "sparse" not in a, "unexpected type or sparse accessor")
    view = index(doc["bufferViews"], a["bufferView"])
    comp, n = a["componentType"], a["count"]
    form = {5121:"B", 5123:"H", 5125:"I", 5126:"f"}.get(comp)
    require(form and n > 0, "bad component type or count")
    if kind == "SCALAR":
        require(form != "f" and not a.get("normalized"), "bad triangle indices")
    elif kind == "VEC3":
        require(form == "f" and not a.get("normalized"), "non-float or normalized positions or normals unsupported")
    else:
        require((form == "f" and not a.get("normalized")) or (form in ("B", "H") and a.get("normalized")),
                "unsupported UV component type")
    record = struct.Struct("<"+form*{"SCALAR":1, "VEC3":3, "VEC2":2}[kind])
    offset = a.get("byteOffset", 0)
    step = view.get("byteStride", record.size)
    start = view.get("byteOffset", 0)+offset
    require(offset >= 0 and step >= record.size and start % struct.calcsize("<"+form) == 0
            and offset % struct.calcsize("<"+form) == 0
            and offset+(n-1)*step+record.size <= view["byteLength"], "accessor outside view or misaligned")
    if "byteStride" in view:
        require(kind != "SCALAR", "strided triangle indices unsupported")
        require(4 <= step <= 252 and step % 4 == 0, "invalid stride")
    values = [record.unpack_from(binary, start+j*step) for j in range(n)]
    if form == "f":
        require(all(isfinite(x) for row in values for x in row), "non-finite vertex data")
    if kind == "SCALAR":
        return [v[0] for v in values]
    if form in ("B", "H"):
        f = 255 if form == "B" else 65535
        return [(u/f, v/f) for u, v in values]
    return values


def usage(doc):
    nodes = doc["nodes"]
    scene = index(doc["scenes"], doc.get("scene", 0))
    pending = list(scene["nodes"])
    seen, uses, stats = set(), Counter(), Counter()
    while pending:
        i = pending.pop()
        node = index(nodes, i)
        require(i not in seen, "node repeated or cyclic in active scene")
        require("EXT_mesh_gpu_instancing" not in node.get("extensions", {}), "GPU instancing unsupported")
        seen.add(i)
        pending.extend(node.get("children", []))
        if "mesh" in node:
            index(doc["meshes"], node["mesh"])
            uses[node["mesh"]] += 1
        for key, count in (("matrix",16),("translation",3),("rotation",4),("scale",3)):
            if key in node:
                require(len(node[key]) == count and all(isfinite(x) for x in node[key]), "bad transform")
        require("matrix" not in node or not {"translation","rotation","scale"}.intersection(node), "mixed matrix and TRS")
        if "rotation" in node:
            require(abs(sum(x*x for x in node["rotation"])-1) < .002, "invalid rotation quaternion")
        if any(k in node for k in ("matrix", "rotation", "scale")):
            stats["nodesWithMatrixRotationOrScale"] += 1
        if any(x < 0 for x in node.get("scale", [])):
            stats["negativeScaleNodes"] += 1
        if any(x == 0 for x in node.get("scale", [])):
            stats["zeroScaleNodes"] += 1
        if "skin" in node:
            stats["skinnedNodes"] += 1
    require(bool(uses), "no visible mesh references in active scene")
    return uses, stats


def primitive(doc, binary, part):
    require(part.get("mode", 4) == 4, "only TRIANGLES supported")
    require("KHR_draco_mesh_compression" not in part.get("extensions", {}), "Draco unsupported")
    attrs = part["attributes"]
    pos = attributes(doc, binary, attrs["POSITION"], "VEC3")
    total = len(pos)
    ids = attributes(doc, binary, part["indices"], "SCALAR") if "indices" in part else range(total)
    require(len(ids) and len(ids)%3 == 0 and max(ids) < total, "bad triangle index array")
    result = Counter(vertices=total, triangles=len(ids)//3)
    if "NORMAL" in attrs:
        normals = attributes(doc, binary, attrs["NORMAL"], "VEC3")
        require(len(normals) == total, "normal count mismatch")
        result["nonUnitNormals"] = sum(abs(x*x+y*y+z*z-1) > .002 for x,y,z in normals)
    else:
        result["verticesWithoutNormals"] = total
    uv = None
    if "TEXCOORD_0" in attrs:
        uv = attributes(doc, binary, attrs["TEXCOORD_0"], "VEC2")
        require(len(uv) == total, "UV count mismatch")
        result["uvOutsideUnitSquare"] = sum(not (0 <= x <= 1 and 0 <= y <= 1) for x,y in uv)
    else:
        result["trianglesWithoutUV0"] = len(ids)//3

    material = index(doc["materials"], part["material"]) if "material" in part else {}
    pbr = material.get("pbrMetallicRoughness", {})
    sampled = set()
    for owner, name in [(pbr, "baseColorTexture"), (pbr, "metallicRoughnessTexture"),
                        (material, "normalTexture"), (material, "emissiveTexture"),
                        (material, "occlusionTexture")]:
        if name not in owner:
            continue
        ref = owner[name]
        tex = index(doc["textures"], ref["index"])
        index(doc["images"], tex["source"])
        channel = ref.get("extensions", {}).get("KHR_texture_transform", {}).get("texCoord", ref.get("texCoord", 0))
        require(type(channel) is int and channel >= 0, "invalid UV channel")
        require("TEXCOORD_"+str(channel) in attrs, "material references missing UV channel")
        sampled.add(channel)
    # Multiple texture slots can use the same coordinates. Count each triangle just once per channel.
    extra = {}
    for channel in sorted(sampled):
        result["usesUV"+str(channel)] = 1
        if channel:
            coords = attributes(doc, binary, attrs["TEXCOORD_"+str(channel)], "VEC2")
            require(len(coords) == total, "UV count mismatch")
            extra[channel] = coords
    for k in range(0, len(ids), 3):
        a,b,c = ids[k:k+3]
        x,y,z = pos[a]
        X,Y,Z = pos[b]
        u,v,w = pos[c]
        X,Y,Z = X-x,Y-y,Z-z
        u,v,w = u-x,v-y,w-z
        if Y*w == Z*v and Z*u == X*w and X*v == Y*u:
            result["zeroAreaTriangles"] += 1
        if uv:
            x,y = uv[a]
            X,Y = uv[b]
            u,v = uv[c]
            if (X-x)*(v-y) == (Y-y)*(u-x):
                result["zeroAreaUV0"] += 1
                if 0 in sampled:
                    result["zeroAreaOnTexturedUV0"] += 1
        for channel, coords in extra.items():
            x,y = coords[a]
            X,Y = coords[b]
            u,v = coords[c]
            if (X-x)*(v-y) == (Y-y)*(u-x):
                result["zeroAreaOnTexturedUV"+str(channel)] += 1
    bounds = [[min(row[i] for row in pos) for i in range(3)],
              [max(row[i] for row in pos) for i in range(3)]]
    return dict(material=material.get("name", "(unnamed)"), localBounds=bounds, **result)


def inspect(file, details=False):
    data = file.read_bytes()
    doc, binary = parse(data)
    uses, transforms = usage(doc)
    images = doc.get("images", [])
    for image in images:
        if "bufferView" in image:
            index(doc["bufferViews"], image["bufferView"])
        else:
            require(image.get("uri"), "image has no source")
    total, rows = Counter(), []
    expanded = 0
    for i, copies in sorted(uses.items()):
        mesh = doc["meshes"][i]
        require(bool(mesh["primitives"]), "empty mesh")
        for j, part in enumerate(mesh["primitives"]):
            row = primitive(doc, binary, part)
            total.update({k:v for k,v in row.items() if type(v) is int})
            expanded += copies*row["triangles"]
            if details:
                rows.append(dict(mesh=i, name=mesh.get("name", ""), primitive=j, copies=copies, **row))
    result = dict(file=file.name, sha256=hashlib.sha256(data).hexdigest(), bytes=len(data),
                  meshNodes=sum(uses.values()), meshPrototypes=len(uses),
                  unusedMeshPrototypes=len(doc["meshes"])-len(uses),
                  additionalInstances=sum(uses.values())-len(uses), expandedTriangles=expanded,
                  images=len(images), externalImages=sum("uri" in im and not im["uri"].startswith("data:")
                                                         for im in images),
                  transforms=dict(transforms), prototypeTotals=dict(total))
    if details:
        result["parts"] = rows
    return result


def main():
    parser = argparse.ArgumentParser(description="只读检查未压缩 GLB 主场景的三角网格。计数供复核，不能替代实渲。")
    parser.add_argument("files", type=Path, nargs="+")
    parser.add_argument("--details", action="store_true", help="按网格、图元和材质列出计数")
    parser.add_argument("--strict", action="store_true", help="出现退化面、法线长度错误或被采样的退化 UV 时返回 2")
    args = parser.parse_args()
    rows, failed = [], False
    for file in args.files:
        try:
            rows.append(inspect(file, args.details))
        except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError, struct.error) as error:
            reason = type(error).__name__ if isinstance(error, OSError) else str(error)
            rows.append({"file":file.name, "error":reason})
            failed = True
    sys.stdout.buffer.write((json.dumps(rows, indent=2, ensure_ascii=False)+"\n").encode("utf-8"))
    if failed:
        return 1
    if args.strict and any(value for r in rows for k,value in r["prototypeTotals"].items()
                           if k in ("zeroAreaTriangles","nonUnitNormals") or k.startswith("zeroAreaOnTexturedUV")):
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
