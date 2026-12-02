"""
Affinity (.af) 3D model stream extractor.

Parses Affinity project files (.af, .afdesign, .afphoto, .afpub) and extracts
any embedded glTF 2.0 binary (.glb) models stored inside mdl/* streams.
"""

from __future__ import annotations

import io
import struct
import zlib
from pathlib import Path
from typing import Any

import zstandard as zstd


def _decompress_stream(blob: bytes) -> bytes:
    """Decompress a single Affinity #Fil stream payload (zstd, zlib, or raw)."""
    if blob.startswith(b"#Fil"):
        blob = blob[4:]
    if blob.startswith(b"\x28\xb5\x2f\xfd"):
        dctx = zstd.ZstdDecompressor()
        with dctx.stream_reader(io.BytesIO(blob)) as reader:
            return reader.read()
    if len(blob) >= 2 and blob[0] == 0x78 and blob[1] in (0x01, 0x5E, 0x9C, 0xDA):
        try:
            return zlib.decompress(blob)
        except zlib.error:
            pass
    return blob


def _parse_ft4_entries(data: bytes) -> list[dict[str, Any]]:
    """Parse Affinity #FT4 file allocation table entries."""
    if len(data) < 24 or data[:4] != b"\x00\xffKA":
        raise ValueError("Not a valid Affinity project file (missing KA header).")

    ft_off = struct.unpack_from("<Q", data, 16)[0]
    if ft_off + 60 > len(data) or data[ft_off : ft_off + 4] != b"#FT4":
        return []

    entry_count = struct.unpack_from("<Q", data, ft_off + 44)[0]
    pos = ft_off + 59
    entries: list[dict[str, Any]] = []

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
        entries.append(
            {
                "id": eid,
                "name": name,
                "offset": offset,
                "usize": usize,
                "csize": csize,
                "flags": f2,
                "comp": comp,
            }
        )
        pos += 44 + nlen

    return entries


def extract_glbs_from_af(af_path: Path | str) -> list[tuple[str, bytes]]:
    """Return a list of (stream_name, glb_bytes) for all embedded 3D models in an .af file."""
    path = Path(af_path)
    data = path.read_bytes()
    models: list[tuple[str, bytes]] = []

    # Primary path: read mdl/* entries from the #FT4 allocation table
    for entry in _parse_ft4_entries(data):
        if not entry["name"].startswith("mdl/"):
            continue
        off = entry["offset"]
        csize = entry["csize"]
        raw_chunk = data[off : off + 4 + csize]
        decompressed = _decompress_stream(raw_chunk)
        glb_pos = decompressed.find(b"glTF\x02\x00\x00\x00")
        if glb_pos == -1:
            continue
        _, glb_len = struct.unpack_from("<II", decompressed, glb_pos + 4)
        glb_bytes = decompressed[glb_pos : glb_pos + glb_len]
        if len(glb_bytes) == glb_len:
            models.append((entry["name"], glb_bytes))

    # Fallback: scan for zstd #Fil chunks containing a glTF 2.0 header
    if not models:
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
