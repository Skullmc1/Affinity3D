# Affinity3D — `.af` to Blender, FBX & OBJ Converter

Extract embedded 3D models (including Canva AI **Layer → Convert → To 3D Model** layers) from Affinity files (`.af`, `.afdesign`, `.afphoto`, `.afpub`) and convert them straight into:

- **`.blend`** — self-contained Blender scene with all PBR textures packed
- **`.fbx`** — Binary FBX with embedded textures
- **`.obj`** + **`.mtl`** + **`textures/`** — Wavefront OBJ with Color, ORM, and Normal maps
- **`.glb`** — optional lossless original glTF 2.0 binary (`--formats blend fbx obj glb`)

Includes both a **CLI / drag-and-drop batch converter** and a **native Blender add-on** supporting `File → Import → Affinity 3D (.af)` and 3D Viewport drag-and-drop.

## Requirements

- **Blender 4.2+** (tested on Blender 4.5 LTS; `zstandard` is already bundled inside Blender's Python)
- **Python 3.10+** (only needed if running `af_to_blender.py` / `convert_af.bat` outside Blender)

## Quick Start (Windows Drag & Drop)

Drag and drop one or more `.af` files onto **`convert_af.bat`**.  
Outputs are saved to `<filename>_export/` next to each `.af` file.

## Command-Line Usage

```bash
# Convert to .blend, .fbx, and .obj (default)
python af_to_blender.py path/to/model.af

# Convert and immediately open the .blend file in Blender
python af_to_blender.py path/to/model.af --open

# Choose specific formats, custom output folder, or explicit Blender path
python af_to_blender.py model.af -o ./exports/model --formats blend fbx obj glb
python af_to_blender.py model.af --blender "C:\Program Files\Blender Foundation\Blender 4.5\blender.exe"
```

You can also invoke Blender directly without a system Python install:

```bash
blender --background --factory-startup --python af_to_blender.py -- path/to/model.af
```

## Install Directly Inside Blender (Add-on)

Import `.af` files directly inside Blender (including drag-and-drop into the 3D Viewport):

1. Open Blender → **Edit → Preferences → Add-ons**
2. Click the top-right dropdown (`▾`) → **Install from Disk...**
3. Select **`affinity_3d_importer.py`** and enable **Import-Export: Affinity 3D Model Importer (.af)**
4. Use **File → Import → Affinity 3D (.af)** or drag any `.af` file straight into the 3D Viewport.

## How It Works

Affinity stores 3D model layers inside its `#FT4` container under `mdl/*` streams as Zstandard-compressed payloads wrapping standard binary glTF 2.0 (`.glb`) meshes and PBR textures. `af_parser.py` extracts the raw `.glb` stream and passes it to Blender's built-in glTF importer and native `.blend` / `.fbx` / `.obj` exporters.
