bl_info = {
    "name": "Affinity 3D Model Importer (.af)",
    "author": "Affinity3D",
    "version": (1, 0, 0),
    "blender": (4, 2, 0),
    "location": "File > Import > Affinity 3D (.af) / Drag-and-Drop into Viewport",
    "description": "Import 3D models (including AI-generated 3D layers) directly from Affinity .af files",
    "category": "Import-Export",
}

import io
import struct
import tempfile
import zlib
from pathlib import Path

import bpy
from bpy.props import BoolProperty, StringProperty
from bpy_extras.io_utils import ImportHelper


def _decompress_stream(blob: bytes) -> bytes:
    if blob.startswith(b"#Fil"):
        blob = blob[4:]
    if blob.startswith(b"\x28\xb5\x2f\xfd"):
        import zstandard as zstd

        dctx = zstd.ZstdDecompressor()
        with dctx.stream_reader(io.BytesIO(blob)) as reader:
            return reader.read()
    if len(blob) >= 2 and blob[0] == 0x78 and blob[1] in (0x01, 0x5E, 0x9C, 0xDA):
        try:
            return zlib.decompress(blob)
        except zlib.error:
            pass
    return blob


def _parse_ft4_entries(data: bytes):
    if len(data) < 24 or data[:4] != b"\x00\xffKA":
        raise ValueError("Not a valid Affinity project file.")
    ft_off = struct.unpack_from("<Q", data, 16)[0]
    if ft_off + 60 > len(data) or data[ft_off : ft_off + 4] != b"#FT4":
        return []
    entry_count = struct.unpack_from("<Q", data, ft_off + 44)[0]
    pos = ft_off + 59
    entries = []
    for _ in range(entry_count):
        if pos + 5 > len(data):
            break
        eid, flag = struct.unpack_from("<IB", data, pos)
        if flag != 0 or pos + 44 > len(data):
            break
        offset, usize, csize, crc1, f2, comp, crc2, nlen = struct.unpack_from(
            "<QQQIBIIH", data, pos + 5
        )
        name = data[pos + 44 : pos + 44 + nlen].decode("utf-8", errors="replace")
        entries.append((name, offset, csize))
        pos += 44 + nlen
    return entries


def _extract_glbs(af_path: Path):
    data = af_path.read_bytes()
    models = []
    for name, off, csize in _parse_ft4_entries(data):
        if not name.startswith("mdl/"):
            continue
        decompressed = _decompress_stream(data[off : off + 4 + csize])
        glb_pos = decompressed.find(b"glTF\x02\x00\x00\x00")
        if glb_pos == -1:
            continue
        _, glb_len = struct.unpack_from("<II", decompressed, glb_pos + 4)
        glb_bytes = decompressed[glb_pos : glb_pos + glb_len]
        if len(glb_bytes) == glb_len:
            models.append((name, glb_bytes))

    if not models:
        import zstandard as zstd

        idx = 0
        count = 0
        while True:
            pos = data.find(b"#Fil\x28\xb5\x2f\xfd", idx)
            if pos == -1:
                break
            idx = pos + 4
            try:
                dctx = zstd.ZstdDecompressor()
                with dctx.stream_reader(io.BytesIO(data[pos + 4 :])) as reader:
                    head = reader.read(256)
                    if b"glTF\x02\x00\x00\x00" in head:
                        full = head + reader.read()
                        gpos = full.find(b"glTF\x02\x00\x00\x00")
                        _, glb_len = struct.unpack_from("<II", full, gpos + 4)
                        glb_bytes = full[gpos : gpos + glb_len]
                        if len(glb_bytes) == glb_len:
                            count += 1
                            models.append((f"mdl/{count}", glb_bytes))
            except Exception:
                continue
    return models


class IMPORT_SCENE_OT_affinity_3d(bpy.types.Operator, ImportHelper):
    """Import 3D models embedded inside an Affinity (.af) file"""

    bl_idname = "import_scene.affinity_3d"
    bl_label = "Import Affinity 3D (.af)"
    bl_options = {"REGISTER", "UNDO"}

    filename_ext = ".af"
    filter_glob: StringProperty(
        default="*.af;*.afdesign;*.afphoto;*.afpub",
        options={"HIDDEN"},
    )
    rename_from_file: BoolProperty(
        name="Rename Mesh From File",
        description="Rename imported mesh objects after the .af filename",
        default=True,
    )

    def execute(self, context):
        af_path = Path(self.filepath)
        try:
            models = _extract_glbs(af_path)
        except Exception as exc:
            self.report({"ERROR"}, f"Failed to read {af_path.name}: {exc}")
            return {"CANCELLED"}

        if not models:
            self.report({"WARNING"}, f"No embedded 3D models found in {af_path.name}.")
            return {"CANCELLED"}

        with tempfile.TemporaryDirectory(prefix="af3d_") as tmp:
            tmp_dir = Path(tmp)
            for idx, (_, glb_bytes) in enumerate(models, start=1):
                stem = af_path.stem if len(models) == 1 else f"{af_path.stem}_{idx}"
                glb_path = tmp_dir / f"{stem}.glb"
                glb_path.write_bytes(glb_bytes)

                before = set(bpy.data.objects)
                bpy.ops.import_scene.gltf(filepath=str(glb_path))
                after = set(bpy.data.objects)

                if self.rename_from_file:
                    mesh_objs = [o for o in sorted(after - before, key=lambda o: o.name) if o.type == "MESH"]
                    for m_i, obj in enumerate(mesh_objs):
                        clean = stem if len(mesh_objs) == 1 else f"{stem}_{m_i + 1}"
                        obj.name = clean
                        if obj.data:
                            obj.data.name = clean

        self.report({"INFO"}, f"Imported {len(models)} 3D model(s) from {af_path.name}")
        return {"FINISHED"}


class IO_FH_affinity_3d(bpy.types.FileHandler):
    bl_idname = "IO_FH_affinity_3d"
    bl_label = "Affinity 3D"
    bl_import_operator = "import_scene.affinity_3d"
    bl_file_extensions = ".af;.afdesign;.afphoto;.afpub"

    @classmethod
    def poll_drop(cls, context):
        return context.area and context.area.type == "VIEW_3D"


def _menu_func_import(self, context):
    self.layout.operator(IMPORT_SCENE_OT_affinity_3d.bl_idname, text="Affinity 3D (.af)")


classes = (IMPORT_SCENE_OT_affinity_3d, IO_FH_affinity_3d)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.TOPBAR_MT_file_import.append(_menu_func_import)


def unregister():
    bpy.types.TOPBAR_MT_file_import.remove(_menu_func_import)
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()
