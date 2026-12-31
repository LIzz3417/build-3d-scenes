# Build 3D Scenes

[简体中文](README.md) · English · [MIT](LICENSE)

**A Codex skill for building and repairing 3D environments.** Start with a short brief, reference photos, a floor plan, or an existing project. The skill guides Codex through sourcing, scale, blockout, materials and export, then checks the result from the camera or route that matters to the viewer.

A doorway can look right in a still and still block a player. For a walkthrough, the skill asks Codex to reproduce the blocked step, compare the opening with the floor, collider and camera, and walk through in both directions after the fix.

## Use with Codex

Clone the repository into your personal skills directory. The command works in PowerShell, Bash and Zsh with Git installed.

```sh
git clone https://github.com/LIzz3417/build-3d-scenes.git "$HOME/.agents/skills/build-3d-scenes"
```

Open Codex in your project and include `$build-3d-scenes` in your request. Restart Codex if the skill list has not refreshed. The [skill instructions](SKILL.md) and detailed guides are in Simplified Chinese. You can write the brief in English.

> $build-3d-scenes Build a secondhand bookshop from the floor plan and site photos in this project. Check the route from the entrance to the window seat first. Keep an editable Blender file, export a GLB and flag estimated dimensions.

A short brief is enough to start. Mention any fixed layout, file format, closest viewing distance or target device that affects the result. Modeling and rendering use the 3D tools available in your environment.

## Find the relevant guide

| What you see | Where to start |
| --- | --- |
| A few photos with no rear view or reliable dimensions | [Find references and check reuse rights](references/sourcing.md) |
| Two corners line up on a plan but a third is off | [Calibrate scale, axes and camera](references/blockout.md) |
| A convincing facade looks paper-thin from the side | [Model structure, materials and light](references/production.md) |
| An object disappears between Blender and export | [Compare source, evaluated mesh and GLB](references/inspection.md) |
| A route is blocked or frame times spike at a turn | [Replay the route and measure performance](references/runtime.md) |
| A tree changes shape up close or a reflection drifts | [Isolate the cause and retest](references/review.md) |

## Run the tools independently

Run these commands from the repository root with your own input paths. The first three scripts use only the Python 3.9+ standard library and print JSON to standard output.

```sh
python -B scripts/inventory.py "references-folder" --hash
python -B scripts/align_plan.py "anchors.json" --image-y-down
python -B scripts/inspect_glb.py --details --strict "scene.glb"
```

- [inventory.py](scripts/inventory.py) lists local assets by type. Add `--hash` to read complete files and identify byte-for-byte duplicates.
- [align_plan.py](scripts/align_plan.py) fits a uniform scale, rotation and translation from two or more point pairs. Reserve another landmark to check the result. See the [anchor JSON](references/blockout.md). Use `--image-y-down` only when the source vertical axis points down and the target axis points up.
- [inspect_glb.py](scripts/inspect_glb.py) reads the default scene in an ordinary uncompressed GLB. Compare `meshPrototypes` with `meshNodes` to see how much geometry is shared. With `--strict`, exit code 1 means the input could not be fully read. Code 2 flags degenerate triangles, non-unit normals or zero-area UV triangles on texture channels sampled by a material.

[inspect_blend.py](scripts/inspect_blend.py) runs in a fresh background Blender process. It reports source and evaluated geometry, world bounds and missing dependencies. Use trusted input files and a new report path.

```sh
blender --background --factory-startup --disable-autoexec --python-exit-code 7 --python scripts/inspect_blend.py -- --out "inspection.json" "scene.blend"
```

Open the exported file in the target application to check scale, materials and occlusion. Review reports before sharing them, as they may contain file names, object names and relative paths.

## License

The [MIT License](LICENSE) covers the guides and scripts in this repository. Photos, models and textures you bring to a project retain their own licenses.
