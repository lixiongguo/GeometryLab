# Caustic Lens Rendering Notes

## Why the scene must be regenerated

`CPUPathTracing/renderer/Scenes/caustics-lens.json` is authored for a specific
lens:

- aperture about 1.0 world unit,
- centered on the optical axis,
- optical axis along Z,
- flat side toward -Z and curved side toward +Z,
- receiver wall at `z = -3`,
- beam half extent `0.49`.

A new OBJ usually has a different bounding box and offset. For example
`kushiro_output66666.obj` spans only about `0.15 x 0.15 x 0.03` and is centered
near `(0.075, 0.075, 0.005)`. Copying its path into the stock scene leaves the
lens off-axis and tiny relative to the 0.98-wide beam, so the caustic almost
disappears.

`render_caustic.py` fixes this by:

1. Parsing the `v` lines to get the bounding box.
2. Computing `scale = aperture / max(size.x, size.y, size.z)`.
3. Applying the template rotation (`Rz * Ry * Rx`, matching
   `Scene::addShape`) to the scaled center and using the negative result as the
   translation, so the lens center lands at the origin.
4. Scaling the beam, receiver radius, camera distance, and caustic map with the
   same aperture.

## Coordinate and transform details

`Scene::addShape` builds:

```
world = T * Rz * Ry * Rx * S
```

The generated scene therefore stores:

```json
"transform": {
  "scale": [s, s, s],
  "rotateDeg": [180, 0, 0],
  "translate": [-R(s * center)]
}
```

With the stock `[180, 0, 0]` rotation, `R(x, y, z) = (x, -y, -z)`, so a model
centered at `(0.0753, 0.0753, 0.0049)` and scaled by `6.6667` gets
`translate ≈ (-0.502, +0.502, +0.033)`.

If a model uses a different optical axis or a different flat/curved side, pass
`--rotate`; do not assume the stock orientation.

## Build details

The headless CLI is `scripts/caustic_cli.cpp`. It includes
`src/debug_gui_core.hpp` and reuses `AppState`, `loadSceneDesc`,
`loadObjTriangles`, `buildCaustic`, and `writePPM`, but skips the GLFW window.

The translation-unit list in `render_caustic.py` mirrors the GUI build in
`CPUPathTracing/build.sh`. If the renderer gains a new `.cpp` dependency, add it
to `SOURCE_FILES` in the script.

### Windows / MSVC

- Discover `cl.exe` through `vswhere.exe`.
- Set `INCLUDE` and `LIB` from the newest MSVC and Windows SDK installations.
- Compile with `/std:c++17 /utf-8 /O2 /EHsc /DNOMINMAX`.
- `/utf-8` is required: `debug_gui_core.hpp` contains Chinese comments, and
  MSVC's default code page (936 on this machine) otherwise reports
  `C2001: 常量中有换行符`.

### macOS / Linux

- Use `$CXX`, `g++`, or `clang++`.
- Compile with `-std=c++17 -O3`.
- Add `-I <project>/include`, `-I <deps>`, and `-I <deps>/eigen-*`.

### Dependency discovery

The script probes, in order:

```
<CPUPathTracing>/../cpp/deps
<CPUPathTracing>/../../lixiongguo.github.io/cpp/deps
<CPUPathTracing>/../lixiongguo.github.io/cpp/deps
<CPUPathTracing>/deps
```

A candidate must contain `glm/glm.hpp`. Eigen directories are added from
`eigen-*` folders that contain an `Eigen/` subdirectory. Pass `--deps` when the
layout is different.

## Caustic grid and output

`buildCaustic()` traces a square parallel beam of `rays * rays` samples through
the lens (up to six refractions), intersects the exit rays with the receiver
plane, and accumulates counts in a `bins * bins` grid. The grid is normalized
by its peak bin.

- `caustic_view.png`: camera view. The wall shading is
  `albedo * (0.16 + 5 * density)`, so the background stays gray.
- `caustic_map.png`: raw density grid, gamma 1/2.2, warm yellow.
- `caustic_map_clean.png`: cropped to the 1% density bounding box, resized,
  Gaussian-blurred, and contrast-boosted.

## Focus sweep

`--sweep` renders five low-cost maps at
`receiver_z + offset * aperture` with offsets
`[-1.0, -0.5, 0.0, 0.5, 1.0]`. It scores each map by normalized gradient
energy:

```
score = (mean(gx^2) + mean(gy^2)) / mean(pixel)^2
```

The score is a hint only. The script writes `focus_sweep.png` and
`focus_sweep.json`, but keeps the requested/template receiver `z` for the final
render. A very small, very bright spot can score high even when the intended
image is not readable, so inspect the contact sheet and pass `--receiver-z`
explicitly to choose a plane.

## Known artifacts

- **Triangular mosaic**: the lens mesh is faceted. Each triangle refracts
  slightly differently, so the caustic contains triangular cells. More rays or
  bins only reduce graininess; a denser/smoother mesh is required to remove the
  cells.
- **Horizontal mirror**: the image projected on the wall is mirrored relative to
  the design target when viewed from the receiver side. Use `--mirror` for
  comparison. Do not flip the raw physical map unless the user asks.
- **Clipping**: if the caustic extends beyond `mapHalf`, rays outside the grid
  are dropped. The script scales `mapHalf` with the aperture; for unusually
  wide patterns, raise `--aperture` or edit the generated `scene.json`.
- **Wrong orientation**: if the result is a ring or a shapeless blob, check the
  optical axis and the flat/curved side first. Try `--rotate 0 0 0` or another
  Euler angle before changing the optical parameters.
