#!/usr/bin/env python3
r"""
Affinity (.af) -> Blender (.blend) + FBX + OBJ Converter
--------------------------------------------------------
Extracts 3D models from Affinity project files and uses Blender in headless
mode to produce:
  - .blend (self-contained with all PBR textures packed)
  - .fbx   (binary FBX with embedded textures)
  - .obj   (+ .mtl + extracted PBR texture files)
  - .glb   (optional, if requested via --formats)

Usage:
  python af_to_blender.py D:\projects\Affinity3D\knife.af
  python af_to_blender.py knife.af -o D:\exports\knife --formats blend fbx obj glb --open
"""

from __future__ import annotations

import argparse
import glob
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))


def find_blender(explicit: str | None = None) -> Path | None:
    """Locate blender.exe from explicit path, PATH, common folders, or Windows registry."""
    if explicit:
        p = Path(explicit)
        if p.is_file():
            return p
        raise FileNotFoundError(f"Blender executable not found: {explicit}")

    env_blender = os.environ.get("BLENDER_EXE")
    if env_blender and Path(env_blender).is_file():
        return Path(env_blender)

    on_path = shutil.which("blender")
    if on_path:
        return Path(on_path)

    patterns = [
        r"D:\Blender\*\blender.exe",
        r"D:\Blender\blender.exe",
        r"C:\Program Files\Blender Foundation\*\blender.exe",
        r"D:\Program Files\Blender Foundation\*\blender.exe",
        r"C:\Program Files (x86)\Steam\steamapps\common\Blender\blender.exe",
        r"D:\SteamLibrary\steamapps\common\Blender\blender.exe",
        str(Path.home() / r"AppData\Local\Programs\Blender*\blender.exe"),
        str(Path.home() / r"scoop\apps\blender\current\blender.exe"),
    ]
    found: list[Path] = []
    for pat in patterns:
        for match in glob.glob(pat):
            if os.path.isfile(match):
                found.append(Path(match))
    if found:
        # Prefer newest version alphabetically (e.g. 4.5 > 4.2)
        found.sort(key=lambda p: str(p).lower(), reverse=True)
        return found[0]

    return None


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Convert Affinity (.af) 3D models straight to Blender (.blend), FBX, and OBJ."
    )
    parser.add_argument(
        "inputs",
        nargs="+",
        help="One or more Affinity files (.af, .afdesign, .afphoto, .afpub)",
    )
    parser.add_argument(
        "-o",
        "--output",
        help="Output directory (default: <input_dir>/<input_stem>_3d for each file)",
    )
    parser.add_argument(
        "--formats",
        nargs="+",
        choices=["blend", "fbx", "obj", "glb"],
        default=["blend", "fbx", "obj"],
        help="Output formats to generate (default: blend fbx obj)",
    )
    parser.add_argument(
        "--blender",
        help="Explicit path to blender.exe (auto-detected if omitted)",
    )
    parser.add_argument(
        "--open",
        action="store_true",
        help="Open the resulting .blend file in Blender after conversion",
    )
    return parser.parse_args(argv)


def _run_inside_blender(args: argparse.Namespace) -> int:
    import bpy  # type: ignore
    from af_parser import extract_glbs_from_af

    formats = set(args.formats)
    created_blends: list[Path] = []

    for inp in args.inputs:
        af_path = Path(inp).resolve()
        if not af_path.is_file():
            print(f"[ERROR] File not found: {af_path}", file=sys.stderr)
            continue

        out_dir = (
            Path(args.output).resolve()
            if args.output
            else af_path.parent / f"{af_path.stem}_export"
        )
        out_dir.mkdir(parents=True, exist_ok=True)

        print(f"\n=== Converting: {af_path} ===")
        models = extract_glbs_from_af(af_path)
        if not models:
            print(f"[WARN] No embedded 3D models found in {af_path}", file=sys.stderr)
            continue

        print(f"Found {len(models)} embedded 3D model(s).")

        # Start from a completely clean empty scene
        bpy.ops.wm.read_factory_settings(use_empty=True)

        with tempfile.TemporaryDirectory(prefix="af3d_") as tmp:
            tmp_dir = Path(tmp)
            for idx, (stream_name, glb_bytes) in enumerate(models, start=1):
                model_stem = af_path.stem if len(models) == 1 else f"{af_path.stem}_{idx}"
                if "glb" in formats:
                    glb_path = out_dir / f"{model_stem}.glb"
                else:
                    glb_path = tmp_dir / f"{model_stem}.glb"
                glb_path.write_bytes(glb_bytes)
                print(f"  Importing '{stream_name}' ({len(glb_bytes):,} bytes)...")

                before = set(bpy.data.objects)
                bpy.ops.import_scene.gltf(filepath=str(glb_path))
                after = set(bpy.data.objects)
                new_objs = sorted(after - before, key=lambda o: o.name)

                # Rename imported mesh object(s) cleanly after the .af file stem
                mesh_objs = [o for o in new_objs if o.type == "MESH"]
                for m_i, obj in enumerate(mesh_objs):
                    clean_name = (
                        model_stem if len(mesh_objs) == 1 else f"{model_stem}_{m_i + 1}"
                    )
                    obj.name = clean_name
                    if obj.data:
                        obj.data.name = clean_name

        # Save textures cleanly to disk for OBJ/MTL and external use if exporting OBJ
        if "obj" in formats:
            tex_dir = out_dir / "textures"
            tex_dir.mkdir(parents=True, exist_ok=True)
            for img in bpy.data.images:
                if img.name == "Render Result" or img.size[0] == 0:
                    continue
                ext = ".png" if img.file_format == "PNG" else ".jpg"
                safe_name = img.name
                low = safe_name.lower()
                if "color" in low:
                    fname = f"{af_path.stem}_Color{ext}"
                elif "normal" in low:
                    fname = f"{af_path.stem}_Normal{ext}"
                elif "orm" in low:
                    fname = f"{af_path.stem}_ORM{ext}"
                else:
                    stem_clean = Path(safe_name).stem.replace(" ", "_")
                    fname = f"{stem_clean}{ext}"
                target = tex_dir / fname
                img.filepath_raw = str(target)
                img.save()
                if img.packed_file is not None:
                    img.unpack(method="REMOVE")
                img.filepath = str(target)

            obj_path = out_dir / f"{af_path.stem}.obj"
            bpy.ops.wm.obj_export(
                filepath=str(obj_path),
                export_materials=True,
                export_uv=True,
                export_normals=True,
                path_mode="RELATIVE",
            )
            print(f"  -> Wrote OBJ:   {obj_path} (+ {af_path.stem}.mtl)")

        # Pack all images so .blend and .fbx are self-contained
        bpy.ops.file.pack_all()

        if "fbx" in formats:
            fbx_path = out_dir / f"{af_path.stem}.fbx"
            bpy.ops.export_scene.fbx(
                filepath=str(fbx_path),
                path_mode="COPY",
                embed_textures=True,
                use_mesh_modifiers=True,
                mesh_smooth_type="FACE",
                apply_unit_scale=True,
            )
            print(f"  -> Wrote FBX:   {fbx_path}")

        if "blend" in formats:
            blend_path = out_dir / f"{af_path.stem}.blend"
            bpy.ops.wm.save_as_mainfile(filepath=str(blend_path), compress=True)
            created_blends.append(blend_path)
            print(f"  -> Wrote BLEND: {blend_path}")

        if "glb" in formats:
            print(f"  -> Wrote GLB:   {out_dir / f'{af_path.stem}.glb'}")

        print(f"Done: {out_dir}")

    return 0


def _run_from_system_python(args: argparse.Namespace) -> int:
    blender = find_blender(args.blender)
    if blender is None:
        print(
            "[ERROR] Could not find blender.exe. Pass --blender \"C:\\path\\to\\blender.exe\" "
            "or set BLENDER_EXE.",
            file=sys.stderr,
        )
        return 1

    print(f"Using Blender: {blender}")
    cmd = [
        str(blender),
        "--background",
        "--factory-startup",
        "--python",
        str(Path(__file__).resolve()),
        "--",
        *sys.argv[1:],
    ]
    result = subprocess.run(cmd)
    if result.returncode != 0:
        return result.returncode

    if args.open and "blend" in args.formats:
        for inp in args.inputs:
            af_path = Path(inp).resolve()
            out_dir = (
                Path(args.output).resolve()
                if args.output
                else af_path.parent / f"{af_path.stem}_export"
            )
            blend_path = out_dir / f"{af_path.stem}.blend"
            if blend_path.is_file():
                subprocess.Popen([str(blender), str(blend_path)])

    return 0


def main() -> int:
    # Detect whether we are running inside Blender's Python or regular Python
    try:
        import bpy  # noqa: F401
        in_blender = True
    except ImportError:
        in_blender = False

    if in_blender:
        argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
        args = _parse_args(argv)
        return _run_inside_blender(args)
    else:
        args = _parse_args(sys.argv[1:])
        return _run_from_system_python(args)


if __name__ == "__main__":
    raise SystemExit(main())
