---
name: caustic-lens-render
description: Render caustic patterns from a caustic-lens OBJ with the CPU path tracer in GeometryLab/CPUPathTracing. Use when the user swaps or provides a lens model (焦散透镜模型, for example kushiro_output*.obj), asks to render the caustic pattern (焦散图案), rerun the caustic lens render, compare focus planes, or produce a caustic PNG. The skill normalizes the model to the stock scene aperture, centers it, builds the headless renderer when needed, renders, and converts the output to PNG.
---

# Caustic Lens Render

## Overview

Render a caustic-lens OBJ with the project's existing CPU path tracer without opening the GLFW/ImGui window. The stock scene at `CPUPathTracing/renderer/Scenes/caustics-lens.json` is tuned for a lens with roughly 1.0 world-unit aperture centered on the optical axis; this skill rescales and centers an arbitrary lens OBJ to that setup, then writes a camera view, a caustic density map, and an optional target comparison.

## Quick Start

Run from the repository root (`GeometryLab`):

```bash
py -3 .workbuddy/skills/caustic-lens-render/scripts/render_caustic.py \
  CPUPathTracing/kushiro_output66666.obj \
  --out-dir CPUPathTracing/build/caustic_render
```

On macOS/Linux use `python3` instead of `py -3`. The first run compiles `build/headless/caustic_cli`; later runs reuse it unless a source file is newer.

Typical outputs:

- `caustic_view.png` — receiver wall from the stock camera.
- `caustic_map.png` — raw caustic density grid.
- `caustic_map_clean.png` — cropped, slightly smoothed density map (best for reading the pattern).
- `scene.json` — generated scene, useful for reproducing or editing parameters.

## Workflow

1. Identify the lens OBJ. If the user says "换这个模型", use the provided path directly.
2. Run the script. It parses the OBJ bounding box, scales the larger XY dimension to `--aperture` (default 1.0), centers the model, generates the scene, and renders.
3. Inspect `caustic_map_clean.png`. If a target image is known, rerun with `--target-image <path>` and optionally `--mirror` to produce `caustic_compare.png`.
4. If the pattern looks out of focus, rerun with `--sweep` to generate `focus_sweep.png`, inspect the planes, then rerun with `--receiver-z <z>` to use the chosen plane. The sweep score is only a hint and is not applied automatically.
5. Report the output paths and the key values printed by the script: `scale`, `translate`, receiver `z`, `rays`, `bins`.

Common variants:

```bash
# Generate a focus-sweep contact sheet, then compare with the target image
py -3 .workbuddy/skills/caustic-lens-render/scripts/render_caustic.py \
  CPUPathTracing/kushiro_output66666.obj \
  --out-dir CPUPathTracing/build/caustic_render \
  --sweep --target-image ../lixiongguo.github.io/assets/image/kushiro2.png --mirror

# Pick a plane seen in focus_sweep.png
py -3 .workbuddy/skills/caustic-lens-render/scripts/render_caustic.py \
  CPUPathTracing/kushiro_output66666.obj --receiver-z -3.0 --target-image ../lixiongguo.github.io/assets/image/kushiro2.png --mirror

# Quick preview
py -3 .workbuddy/skills/caustic-lens-render/scripts/render_caustic.py \
  CPUPathTracing/kushiro_output66666.obj --width 800 --height 600 --rays 1024 --bins 512

# Force a rebuild after changing renderer sources
py -3 .workbuddy/skills/caustic-lens-render/scripts/render_caustic.py \
  CPUPathTracing/kushiro_output66666.obj --rebuild
```

## Parameters

- `--aperture` — normalized lens diameter in world units (default `1.0`). The beam, receiver, camera distance, and caustic map are scaled with it.
- `--receiver-z` — receiver wall plane; default is the template value (`-3.0`).
- `--rays` — square beam grid edge; total rays = `rays * rays`. Default `4096`.
- `--bins` — caustic grid resolution. Default `1024`.
- `--eta` — lens refractive index. Default `1.55`.
- `--rotate X Y Z` — model Euler angles; default is the template `[180, 0, 0]`.
- `--sweep` — render a focus-sweep contact sheet for inspection; it does not auto-change the final plane.
- `--mirror` — horizontally flip the clean map to match the target image orientation.
- `--target-image` — optional reference image for a side-by-side comparison.
- `--project` / `--deps` — override project or dependency discovery.

## Important Notes

- Do not merely replace the `path` in `caustics-lens.json`. A new OBJ is often a different scale and offset; the stock scene expects a ~1.0 aperture lens centered near the origin. Always let the script rescale and recenter, or the beam misses most of the lens.
- The default `--rotate 180 0 0` assumes the Kushiro convention: optical axis along Z, flat side toward -Z, curved side toward +Z. For a model with a different axis, pass `--rotate`.
- The projected caustic is horizontally mirrored when viewed from the receiver side. Use `--mirror` for target comparison; the raw `caustic_map.png` remains the physical orientation.
- The triangular mosaic in the pattern comes from the faceted lens mesh (for example 21,766 triangles), not from ray sampling. Raising `--rays` or `--bins` reduces graininess but does not remove the facets; a denser mesh is required for that.
- The stock `z=-3` is near the best plane for Kushiro-style lenses, but other lenses may focus elsewhere. Use `--sweep` to inspect planes; the printed "highest score" is a heuristic and should not replace visual inspection, because a small bright spot can outscore a readable image.
- On Windows the script discovers MSVC through `vswhere` and compiles with `/utf-8`; without that flag the Chinese comments in `debug_gui_core.hpp` break the build. Dependencies are discovered from `../cpp/deps`, `../../lixiongguo.github.io/cpp/deps`, and similar locations; pass `--deps` if they live elsewhere.

## Resources

- `scripts/render_caustic.py` — end-to-end build, scene generation, rendering, and image conversion.
- `scripts/caustic_cli.cpp` — headless CLI that reuses `src/debug_gui_core.hpp`.
- `references/rendering-notes.md` — scene math, build details, and troubleshooting.
