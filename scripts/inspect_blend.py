"""Read trusted .blend inputs in a fresh Blender background job. Never saves a scene."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

import bpy
import numpy as np


def fingerprint(file):
    hasher = hashlib.sha256()
    with file.open("rb") as stream:
        for block in iter(lambda: stream.read(1048576), b""):
            hasher.update(block)
    return hasher.hexdigest()


def field(items, key, width, dtype):
    values = np.empty((len(items), width), dtype=dtype)
    items.foreach_get(key, values.ravel())
    return values


def measure(mesh):
    mesh.calc_loop_triangles()
    points = field(mesh.vertices, "co", 3, "f")
    tris = field(mesh.loop_triangles, "vertices", 3, "i")
    # Cast first so float32 rounding in a cross product does not hide small faces.
    p = points[tris].astype("d")
    normal = np.cross(p[:, 1]-p[:, 0], p[:, 2]-p[:, 0])
    zero = ~np.any(normal, axis=1)
    slots = field(mesh.loop_triangles, "material_index", 1, "i").ravel()
    names = [m.name if m else "(empty)" for m in mesh.materials]
    bad = Counter(names[m] if 0 <= m < len(names) else "(default)" for m in slots[zero])

    # Original polygon borders, not the virtual diagonals used for triangulation.
    loops = field(mesh.loops, "vertex_index", 1, "i").ravel()
    edges = field(mesh.loops, "edge_index", 1, "i").ravel()
    starts = field(mesh.polygons, "loop_start", 1, "i").ravel()
    nxt = np.roll(loops, -1)
    if len(starts):
        nxt[np.roll(starts, -1)-1] = loops[starts]
    counts = np.bincount(edges, minlength=len(mesh.edges))
    direction = np.bincount(edges, weights=np.where(loops < nxt, 1., -1.),
                            minlength=len(mesh.edges))
    return {
        "vertices": len(points), "triangles": len(tris), "uvSets": len(mesh.uv_layers),
        "localBounds": [points.min(axis=0).tolist(), points.max(axis=0).tolist()]
                       if len(points) and np.isfinite(points).all() else None,
        "nonFiniteVertices": int((~np.isfinite(points).all(axis=1)).sum()),
        "zeroAreaTriangles": int(zero.sum()), "zeroByMaterial": dict(bad),
        "verticesOutsideFaces": len(points)-len(np.unique(loops)),
        "wireEdges": int((counts == 0).sum()), "boundaryEdges": int((counts == 1).sum()),
        "overTwoFaces": int((counts > 2).sum()),
        "sameDirectionPairs": int(((counts == 2) & (direction != 0)).sum()),
        "zeroAreaTriangleExamples": [int(i) for i in np.flatnonzero(zero)[:8]],
    }


def inspect(path):
    before = fingerprint(path)
    ok = bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False)
    if "FINISHED" not in ok:
        raise RuntimeError("cannot open "+path.name)
    bpy.context.view_layer.update()
    graph = bpy.context.evaluated_depsgraph_get()
    scene = bpy.context.scene
    originals, rows, world_min, world_max = {}, [], [], []
    for obj in sorted(bpy.context.view_layer.objects, key=lambda o: o.name):
        if obj.type != "MESH":
            continue
        if obj.data not in originals:
            originals[obj.data] = measure(obj.data)
        source = originals[obj.data]
        current = obj.evaluated_get(graph)
        evaluated = current.to_mesh()
        if evaluated is None:
            raise ValueError("no evaluated mesh: "+obj.name)
        try:
            result = measure(evaluated)
            if result["localBounds"]:
                # Report bounds from transformed vertices, not the corners of a rotated local box.
                mat = np.asarray(current.matrix_world, dtype="d")
                verts = field(evaluated.vertices, "co", 3, "f") @ mat[:3,:3].T + mat[:3,3]
                if np.isfinite(verts).all():
                    world_min.append(verts.min(axis=0))
                    world_max.append(verts.max(axis=0))
        finally:
            current.to_mesh_clear()
        rows.append({
            "object":obj.name, "mesh":obj.data.name, "renderHidden":bool(obj.hide_render),
            "mirrored":bool(current.matrix_world.to_3x3().determinant() < 0),
            "modifiers":[[m.type, bool(m.show_viewport), bool(m.show_render)] for m in obj.modifiers],
            "source":source, "evaluated":result,
        })
    missing, unresolved = [], []
    for image in bpy.data.images:
        if image.source in ("TILED", "SEQUENCE", "MOVIE"):
            unresolved.append(image.name)
        elif image.source == "FILE" and not image.packed_file:
            target = Path(bpy.path.abspath(image.filepath, library=image.library))
            if not target.is_file():
                missing.append(image.name)
    missing_libs = []
    for lib in bpy.data.libraries:
        if getattr(lib, "packed_file", None):
            continue
        real = bpy.path.abspath(lib.filepath, library=lib.parent)
        if not Path(real).is_file():
            missing_libs.append(lib.name)
    if before != fingerprint(path):
        raise RuntimeError("file changed during inspection: "+path.name)
    return {
        "file":path.name, "sha256":before, "scene":scene.name,
        "viewLayer":bpy.context.view_layer.name, "frame":scene.frame_current,
        "unitSystem":scene.unit_settings.system, "scaleLength":scene.unit_settings.scale_length,
        "evaluatedWorldBounds": [np.min(world_min,axis=0).tolist(),np.max(world_max,axis=0).tolist()]
                                if world_min else None,
        "linkedLibraries":len(bpy.data.libraries), "missingLibraries":sorted(missing_libs),
        "meshObjects":len(rows), "sourceMeshes":len(originals),
        "sourceTriangles":sum(r["triangles"] for r in originals.values()),
        "evaluatedTrianglesWithCopies":sum(r["evaluated"]["triangles"] for r in rows),
        "missingFileImages":sorted(missing), "imageSetsToReview":sorted(unresolved),
        "objects":rows,
    }


def main():
    if not bpy.app.background or bpy.data.filepath or "--factory-startup" not in sys.argv:
        raise RuntimeError("start in a fresh background process with --factory-startup")
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True, help="new local JSON file")
    parser.add_argument("files", type=Path, nargs="+")
    args = parser.parse_args(sys.argv[sys.argv.index("--")+1:])
    if args.out.exists() or args.out.suffix.lower() != ".json":
        parser.error("supply a new .json path")
    if not all(f.is_file() and f.suffix.lower() == ".blend" for f in args.files):
        parser.error("expected existing .blend files")
    report = {"version":bpy.app.version_string, "files":[inspect(f.resolve()) for f in args.files]}
    with args.out.open("x", encoding="utf-8") as output:
        json.dump(report, output, indent=2, ensure_ascii=False, allow_nan=False)


if __name__ == "__main__":
    main()
