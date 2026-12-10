#!/usr/bin/env python3
"""Render a caustic-lens OBJ with the CPUPathTracing path tracer.

The stock scene (renderer/Scenes/caustics-lens.json) is tuned for a lens with
roughly 1.0 world-unit aperture, centered on the optical axis. This script
normalizes any input OBJ to that aperture, centers it, generates a scene, builds
the headless CLI when needed, renders, and converts the PPM outputs to PNG.

Typical use:
    python render_caustic.py ../../CPUPathTracing/kushiro_output66666.obj \
        --out-dir ../../CPUPathTracing/build/caustic_render

Run from the repository root, from CPUPathTracing/, or pass --project.
"""

import argparse
import copy
import json
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path

# Translation units required by debug_gui_core.hpp / AppState. Keep in sync with
# CPUPathTracing/build.sh (the GUI build lists the same set).
SOURCE_FILES = [
    "src/image_stub.cpp",
    "src/renderer/path_tracing_renderer.cpp",
    "src/renderer/normal_renderer.cpp",
    "src/camera/camera.cpp",
    "src/camera/film.cpp",
    "src/camera/ray.cpp",
    "src/shape/sphere.cpp",
    "src/shape/plane.cpp",
    "src/shape/scene.cpp",
    "src/shape/triangle.cpp",
    "src/accelerate/scene_bvh.cpp",
    "src/accelerate/bounds.cpp",
    "src/accelerate/bvh.cpp",
    "src/material/diffuse_material.cpp",
    "src/material/specular_material.cpp",
    "src/material/ground_material.cpp",
    "src/material/dielectric_material.cpp",
    "src/material/microfacet_theory.cpp",
    "src/light/area_light.cpp",
    "src/light/light_sampler.cpp",
    "src/light/uniform_infinite_light.cpp",
    "src/sample/alias_table.cpp",
    "src/thread/thread_pool.cpp",
    "src/util/frame.cpp",
]


def log(message):
    print(f"[caustic] {message}", flush=True)


def run(cmd, **kwargs):
    parts = [str(part) for part in cmd]
    if len(parts) > 10:
        log(" ".join(parts[:4]) + f" ... ({len(parts)} args)")
    else:
        log(" ".join(parts))
    return subprocess.run(parts, check=True, **kwargs)


def find_renderer_root(explicit):
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    candidates.append(Path.cwd())
    candidates.extend(Path(__file__).resolve().parents)

    seen = set()
    for candidate in candidates:
        for probe in (candidate, candidate / "CPUPathTracing"):
            try:
                probe = probe.resolve()
            except OSError:
                continue
            if probe in seen:
                continue
            seen.add(probe)
            if (probe / "src/debug_gui_core.hpp").is_file():
                return probe
    raise SystemExit(
        "找不到 CPUPathTracing 项目。请在仓库根目录运行，或用 --project 指向 "
        "GeometryLab/CPUPathTracing。"
    )


def find_deps(renderer_root, explicit):
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    candidates.extend([
        renderer_root.parent / "cpp/deps",
        renderer_root.parent.parent / "lixiongguo.github.io/cpp/deps",
        renderer_root.parent / "lixiongguo.github.io/cpp/deps",
        renderer_root / "deps",
    ])
    for candidate in candidates:
        if (candidate / "glm/glm.hpp").is_file():
            return candidate.resolve()
    raise SystemExit(
        "找不到 glm/eigen 依赖。用 --deps 指向包含 glm/ 与 eigen-*/ 的目录，"
        "例如 MyDoc/lixiongguo.github.io/cpp/deps。"
    )


def find_msvc():
    if os.name != "nt":
        return None, None

    env = os.environ.copy()
    cl = shutil.which("cl")
    if cl and env.get("INCLUDE"):
        return cl, env

    program_files_x86 = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
    vswhere = program_files_x86 / "Microsoft Visual Studio/Installer/vswhere.exe"
    if vswhere.is_file():
        try:
            output = subprocess.check_output(
                [
                    str(vswhere),
                    "-latest",
                    "-products",
                    "*",
                    "-requires",
                    "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                    "-property",
                    "installationPath",
                ],
                text=True,
            ).strip()
        except subprocess.CalledProcessError:
            output = ""
        if output:
            vs_root = Path(output)
            msvc_root = vs_root / "VC/Tools/MSVC"
            if msvc_root.is_dir():
                versions = sorted(
                    [path for path in msvc_root.iterdir() if path.is_dir()],
                    key=lambda path: path.name,
                    reverse=True,
                )
                if versions:
                    msvc = versions[0]
                    cl = msvc / "bin/Hostx64/x64/cl.exe"
                    kits = program_files_x86 / "Windows Kits/10"
                    include_roots = []
                    lib_roots = []
                    if (kits / "Include").is_dir():
                        include_roots = sorted(
                            [path for path in (kits / "Include").iterdir() if path.is_dir()],
                            key=lambda path: path.name,
                            reverse=True,
                        )
                    if (kits / "Lib").is_dir():
                        lib_roots = sorted(
                            [path for path in (kits / "Lib").iterdir() if path.is_dir()],
                            key=lambda path: path.name,
                            reverse=True,
                        )
                    if cl.is_file() and include_roots and lib_roots:
                        include_root = include_roots[0]
                        lib_root = lib_roots[0]
                        env["INCLUDE"] = ";".join(str(path) for path in [
                            msvc / "include",
                            include_root / "ucrt",
                            include_root / "shared",
                            include_root / "um",
                        ])
                        env["LIB"] = ";".join(str(path) for path in [
                            msvc / "lib/x64",
                            lib_root / "ucrt/x64",
                            lib_root / "um/x64",
                        ])
                        env["PATH"] = str(msvc / "bin/Hostx64/x64") + os.pathsep + env.get("PATH", "")
                        return str(cl), env

    if cl:
        return cl, env
    return None, env


def build_cli(renderer_root, deps, force=False):
    build_dir = renderer_root / "build/headless"
    build_dir.mkdir(parents=True, exist_ok=True)
    exe_name = "caustic_cli.exe" if os.name == "nt" else "caustic_cli"
    exe = build_dir / exe_name
    cli_source = Path(__file__).resolve().parent / "caustic_cli.cpp"

    sources = [cli_source] + [renderer_root / relative for relative in SOURCE_FILES]
    missing = [str(path) for path in sources if not path.is_file()]
    if missing:
        raise SystemExit("渲染器源码缺失:\n  " + "\n  ".join(missing))

    if exe.is_file() and not force:
        newest_source = max(path.stat().st_mtime for path in sources)
        if exe.stat().st_mtime >= newest_source:
            log(f"复用已有渲染器: {exe}")
            return exe

    includes = [renderer_root / "include", renderer_root / "src", deps]
    includes.extend(sorted(
        [path for path in deps.glob("eigen-*") if (path / "Eigen").is_dir()],
        key=lambda path: path.name,
        reverse=True,
    ))

    if os.name == "nt":
        cl, env = find_msvc()
        if not cl:
            raise SystemExit(
                "Windows 下找不到 MSVC cl.exe。请安装 Visual Studio Build Tools，"
                "或在 Developer Command Prompt 中运行。"
            )
        cmd = [
            cl, "/nologo", "/std:c++17", "/utf-8", "/O2", "/EHsc", "/DNOMINMAX",
            f"/Fo{build_dir}{os.sep}", f"/Fe{exe}",
        ]
        cmd.extend(f"/I{path}" for path in includes)
        cmd.extend(str(path) for path in sources)
        run(cmd, cwd=build_dir, env=env)
    else:
        cxx = os.environ.get("CXX") or shutil.which("g++") or shutil.which("clang++")
        if not cxx:
            raise SystemExit("找不到 C++ 编译器（g++ / clang++）。")
        cmd = [cxx, "-std=c++17", "-O3"]
        cmd.extend(f"-I{path}" for path in includes)
        cmd.extend(["-o", str(exe)])
        cmd.extend(str(path) for path in sources)
        run(cmd, cwd=build_dir)

    log(f"渲染器: {exe}")
    return exe


def obj_bounds(path):
    lower = [float("inf")] * 3
    upper = [-float("inf")] * 3
    count = 0
    with open(path, "r", errors="ignore") as handle:
        for line in handle:
            if not line.startswith("v "):
                continue
            parts = line.split()
            if len(parts) < 4:
                continue
            try:
                vertex = [float(parts[1]), float(parts[2]), float(parts[3])]
            except ValueError:
                continue
            count += 1
            for axis in range(3):
                lower[axis] = min(lower[axis], vertex[axis])
                upper[axis] = max(upper[axis], vertex[axis])
    if count == 0:
        raise SystemExit(f"OBJ 没有顶点: {path}")
    return lower, upper, count


def mat_mul(a, b):
    return [[sum(a[row][k] * b[k][col] for k in range(3)) for col in range(3)] for row in range(3)]


def mat_vec(matrix, vector):
    return [sum(matrix[row][k] * vector[k] for k in range(3)) for row in range(3)]


def euler_matrix(degrees):
    """Match Scene::addShape: world = Rz * Ry * Rx."""
    rx, ry, rz = [math.radians(float(value)) for value in degrees]
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)
    rot_x = [[1, 0, 0], [0, cx, -sx], [0, sx, cx]]
    rot_y = [[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]]
    rot_z = [[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]]
    return mat_mul(rot_z, mat_mul(rot_y, rot_x))


def make_scene(template, model_path, scale, translate, rotate, aperture,
               receiver_z, rays, bins, map_half, eta, note):
    scene = copy.deepcopy(template)
    meshes = scene.get("meshes") or []
    if not meshes:
        raise SystemExit("模板场景没有 meshes。")

    mesh = meshes[0]
    mesh["path"] = model_path.as_posix()
    mesh["triMax"] = 0
    material = mesh.setdefault("material", {})
    material["type"] = "dielectric"
    material["albedo"] = material.get("albedo", [0.98, 0.98, 0.98])
    material["rough"] = material.get("rough", 0.0)
    material["eta"] = eta
    mesh["transform"] = {
        "scale": [scale, scale, scale],
        "rotateDeg": [float(value) for value in rotate],
        "translate": [float(value) for value in translate],
    }
    scene["meshes"] = [mesh]

    defaults = scene.setdefault("defaults", {})
    default_material = defaults.setdefault("material", {})
    default_material["type"] = "dielectric"
    default_material["eta"] = eta

    beam = scene.setdefault("beam", {})
    half_extent = beam.get("halfExtent", [0.49, 0.49])
    beam["halfExtent"] = [float(half_extent[0]) * aperture, float(half_extent[1]) * aperture]
    beam["rays"] = int(rays)
    origin = list(beam.get("origin", [0.0, 0.0, 0.35]))
    origin[2] = float(origin[2]) * aperture
    beam["origin"] = origin
    marker = beam.get("marker")
    if marker:
        marker_point = list(marker.get("point", [0.0, 0.0, 0.55]))
        marker_point[2] = float(marker_point[2]) * aperture
        marker["point"] = marker_point
        marker["radius"] = float(marker.get("radius", 0.52)) * aperture

    receiver = scene.setdefault("receiver", {})
    receiver_point = list(receiver.get("point", [0.0, 0.0, -3.0]))
    receiver_point[2] = float(receiver_z)
    receiver["point"] = receiver_point
    receiver["radius"] = float(receiver.get("radius", 2.2)) * aperture
    receiver["mapHalf"] = float(map_half)
    receiver["bins"] = int(bins)

    camera = scene.setdefault("camera", {})
    eye = [float(value) for value in camera.get("eye", [0.0, 0.0, -1.3])]
    target = [float(value) for value in camera.get("target", [0.0, 0.0, -3.0])]
    relative = [eye[axis] - target[axis] for axis in range(3)]
    new_target = [target[0] * aperture, target[1] * aperture, float(receiver_z)]
    camera["target"] = new_target
    camera["eye"] = [
        new_target[0] + relative[0] * aperture,
        new_target[1] + relative[1] * aperture,
        float(receiver_z) + relative[2] * aperture,
    ]

    scene["note"] = note
    return scene


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def render(exe, scene_path, width, height, view_ppm, map_ppm, work_dir):
    run([exe, scene_path, width, height, view_ppm, map_ppm], cwd=work_dir)


def pillow():
    try:
        from PIL import Image
        return Image
    except ImportError:
        return None


def ppm_to_png(ppm_path, png_path):
    Image = pillow()
    if Image is None:
        return None
    Image.open(ppm_path).save(png_path)
    return png_path


def make_clean_map(map_ppm, out_png, mirror=False, blur=1.6):
    Image = pillow()
    if Image is None:
        return None
    from PIL import ImageEnhance, ImageFilter, ImageOps

    image = Image.open(map_ppm).convert("RGB")
    try:
        import numpy as np
        array = np.asarray(image).astype("float32") / 255.0
        density = array[:, :, 0] ** 2.2
        threshold = max(float(density.max()) * 0.01, 1e-6)
        ys, xs = np.nonzero(density > threshold)
        if len(xs):
            margin = int(max(4, 0.02 * max(image.size)))
            image = image.crop((
                max(0, int(xs.min()) - margin),
                max(0, int(ys.min()) - margin),
                min(image.width, int(xs.max()) + margin + 1),
                min(image.height, int(ys.max()) + margin + 1),
            ))
    except Exception:
        pass

    if mirror:
        image = ImageOps.mirror(image)
    if max(image.size) > 900:
        factor = 900 / max(image.size)
        image = image.resize(
            (max(1, int(image.width * factor)), max(1, int(image.height * factor))),
            Image.LANCZOS,
        )
    image = image.filter(ImageFilter.GaussianBlur(blur))
    image = ImageEnhance.Contrast(image).enhance(1.25)
    image.save(out_png)
    return out_png


def make_compare(target_path, caustic_path, out_png):
    Image = pillow()
    if Image is None:
        return None
    from PIL import ImageDraw

    target = Image.open(target_path).convert("RGB")
    caustic = Image.open(caustic_path).convert("RGB")
    target.thumbnail((560, 560), Image.LANCZOS)
    caustic.thumbnail((720, 720), Image.LANCZOS)

    width = target.width + caustic.width + 60
    height = max(target.height, caustic.height) + 80
    sheet = Image.new("RGB", (width, height), (18, 18, 18))
    sheet.paste(target, (20, (height - target.height) // 2))
    sheet.paste(caustic, (target.width + 40, (height - caustic.height) // 2))
    draw = ImageDraw.Draw(sheet)
    draw.text((20, 20), "target image", fill=(235, 235, 235))
    draw.text((target.width + 40, 20), "caustic render", fill=(235, 235, 235))
    sheet.save(out_png)
    return out_png


def sharpness(ppm_path):
    Image = pillow()
    if Image is None:
        return 0.0
    try:
        import numpy as np
        image = np.asarray(Image.open(ppm_path).convert("L")).astype("float32")
        gx = np.diff(image, axis=1)
        gy = np.diff(image, axis=0)
        return float((gx * gx).mean() + (gy * gy).mean()) / (float(image.mean()) ** 2 + 1e-6)
    except Exception:
        return 0.0


def make_contact_sheet(items, out_png):
    Image = pillow()
    if Image is None:
        return None
    from PIL import ImageDraw

    tiles = []
    for label, path in items:
        image = Image.open(path).convert("RGB")
        image.thumbnail((300, 300), Image.LANCZOS)
        tiles.append((label, image))
    if not tiles:
        return None
    width = 300 * len(tiles)
    height = 340
    sheet = Image.new("RGB", (width, height), (18, 18, 18))
    draw = ImageDraw.Draw(sheet)
    for index, (label, image) in enumerate(tiles):
        x = index * 300
        sheet.paste(image, (x, 0))
        draw.text((x + 8, 305), label, fill=(235, 235, 235))
    sheet.save(out_png)
    return out_png


def main():
    parser = argparse.ArgumentParser(
        description="Render a caustic-lens OBJ with the CPUPathTracing headless path tracer."
    )
    parser.add_argument("model", type=Path, help="焦散透镜 OBJ 路径")
    parser.add_argument("--project", type=Path, help="CPUPathTracing 项目根目录")
    parser.add_argument("--deps", type=Path, help="包含 glm/ 与 eigen-*/ 的依赖目录")
    parser.add_argument("--scene", type=Path, help="场景模板，默认 renderer/Scenes/caustics-lens.json")
    parser.add_argument("--out-dir", type=Path, help="输出目录，默认 build/caustic_render")
    parser.add_argument("--width", type=int, default=1600)
    parser.add_argument("--height", type=int, default=1200)
    parser.add_argument("--rays", type=int, default=4096, help="平行光网格边长，总光线数 = rays^2")
    parser.add_argument("--bins", type=int, default=1024, help="焦散网格分辨率")
    parser.add_argument("--aperture", type=float, default=1.0, help="归一化后的透镜口径（世界单位）")
    parser.add_argument("--receiver-z", type=float, help="接收墙 z，默认沿用模板（通常 -3）")
    parser.add_argument("--eta", type=float, default=1.55, help="透镜折射率")
    parser.add_argument("--rotate", type=float, nargs=3, help="模型欧拉角，默认沿用模板 [180,0,0]")
    parser.add_argument("--sweep", action="store_true", help="先粗扫接收距离，挑最清晰焦平面")
    parser.add_argument("--sweep-rays", type=int, default=512)
    parser.add_argument("--sweep-bins", type=int, default=512)
    parser.add_argument("--sweep-offsets", type=float, nargs="+", default=[-1.0, -0.5, 0.0, 0.5, 1.0])
    parser.add_argument("--mirror", action="store_true", help="输出图水平镜像，便于和目标图对比")
    parser.add_argument("--target-image", type=Path, help="可选目标图，生成左右对比图")
    parser.add_argument("--rebuild", action="store_true", help="强制重新编译无界面渲染器")
    args = parser.parse_args()

    model_path = args.model.resolve()
    if not model_path.is_file():
        raise SystemExit(f"模型不存在: {model_path}")

    renderer_root = find_renderer_root(args.project)
    deps = find_deps(renderer_root, args.deps)
    scene_path = (args.scene or renderer_root / "renderer/Scenes/caustics-lens.json").resolve()
    if not scene_path.is_file():
        raise SystemExit(f"场景模板不存在: {scene_path}")
    template = json.loads(scene_path.read_text(encoding="utf-8"))

    out_dir = (args.out_dir or renderer_root / "build/caustic_render").resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    lower, upper, vertex_count = obj_bounds(model_path)
    center = [(lower[axis] + upper[axis]) * 0.5 for axis in range(3)]
    size = [upper[axis] - lower[axis] for axis in range(3)]
    span = max(size[0], size[1], 1e-9)
    scale = args.aperture / span

    mesh_template = (template.get("meshes") or [{}])[0]
    rotate = args.rotate if args.rotate is not None else mesh_template.get("transform", {}).get("rotateDeg", [180.0, 0.0, 0.0])
    rotation = euler_matrix(rotate)
    rotated_center = mat_vec(rotation, [value * scale for value in center])
    translate = [-rotated_center[axis] for axis in range(3)]

    receiver_z = args.receiver_z
    if receiver_z is None:
        receiver_z = float(template.get("receiver", {}).get("point", [0.0, 0.0, -3.0])[2])
    template_map_half = float(template.get("receiver", {}).get("mapHalf", 1.6))
    map_half = template_map_half * args.aperture

    log(f"模型: {model_path}")
    log(f"顶点 {vertex_count}，包围盒 {size[0]:.4f} x {size[1]:.4f} x {size[2]:.4f}")
    log(f"归一化 scale={scale:.4f}，居中 translate=({translate[0]:.4f}, {translate[1]:.4f}, {translate[2]:.4f})")

    exe = build_cli(renderer_root, deps, force=args.rebuild)

    if args.sweep:
        sweep_dir = out_dir / "sweep"
        sweep_dir.mkdir(parents=True, exist_ok=True)
        results = []
        contact_items = []
        for offset in args.sweep_offsets:
            z = receiver_z + offset * args.aperture
            sweep_scene = make_scene(
                template, model_path, scale, translate, rotate, args.aperture,
                z, args.sweep_rays, args.sweep_bins, 1.0 * args.aperture,
                args.eta, f"focus sweep z={z:.3f}",
            )
            scene_file = sweep_dir / f"scene_z{z:+.3f}.json"
            view_ppm = sweep_dir / f"view_z{z:+.3f}.ppm"
            map_ppm = sweep_dir / f"map_z{z:+.3f}.ppm"
            write_json(scene_file, sweep_scene)
            render(exe, scene_file, 512, 512, view_ppm, map_ppm, sweep_dir)
            score = sharpness(map_ppm)
            results.append((z, score))
            png = sweep_dir / f"map_z{z:+.3f}.png"
            ppm_to_png(map_ppm, png)
            contact_items.append((f"z={z:.2f}", png))
            log(f"z={z:+.3f} sharpness={score:.4f}")

        best_z, best_score = max(results, key=lambda item: item[1])
        log(f"评分最高 z={best_z:+.3f} (score={best_score:.4f})；仅作参考，"
            "最终仍用当前 --receiver-z/模板 z。需要切换请显式传 --receiver-z。")
        make_contact_sheet(contact_items, out_dir / "focus_sweep.png")
        write_json(out_dir / "focus_sweep.json", {
            "requested_z": receiver_z,
            "highest_score_z": best_z,
            "scores": [{"z": z, "score": score} for z, score in results],
        })

    final_scene = make_scene(
        template, model_path, scale, translate, rotate, args.aperture,
        receiver_z, args.rays, args.bins, map_half, args.eta,
        f"caustic lens render: {model_path.name}",
    )
    scene_file = out_dir / "scene.json"
    write_json(scene_file, final_scene)

    view_ppm = out_dir / "caustic_view.ppm"
    map_ppm = out_dir / "caustic_map.ppm"
    log(f"渲染 {args.width}x{args.height}, rays={args.rays}, bins={args.bins}, z={receiver_z:.3f}")
    render(exe, scene_file, args.width, args.height, view_ppm, map_ppm, out_dir)

    view_png = ppm_to_png(view_ppm, out_dir / "caustic_view.png")
    map_png = ppm_to_png(map_ppm, out_dir / "caustic_map.png")
    clean_png = make_clean_map(map_ppm, out_dir / "caustic_map_clean.png", mirror=args.mirror)

    compare_png = None
    if args.target_image and clean_png:
        compare_png = make_compare(args.target_image.resolve(), clean_png, out_dir / "caustic_compare.png")

    log("输出:")
    for path in [view_png, map_png, clean_png, compare_png]:
        if path:
            log(f"  {path}")
    if args.sweep:
        log(f"  {out_dir / 'focus_sweep.png'}")


if __name__ == "__main__":
    main()
