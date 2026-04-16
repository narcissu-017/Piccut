[[English](README.md) | [简体中文](README.zh-CN.md)]

# Piccut

Piccut is a desktop sprite-sheet and image slicing tool for game-art workflows.

Current version: `v0.7`

It is designed for tasks such as:

- slicing multiple elements from a packed image
- exporting frame sequences for animation
- removing simple background colors and saving transparent PNG files
- reviewing and manually adjusting detected slice regions before export

## Features

- Automatic slicing for packed images and sprite sheets
- Manual add / move / resize / delete slice regions
- Preview panel for sliced results
- Magnifier for pixel-level inspection
- Custom file name prefix such as `ab1`, `ab2`, `ab3`
- Export formats: `PNG`, `JPG`, `BMP`, `WEBP`
- Background removal modes for common solid-color backgrounds
- Batch processing for a whole folder
- Drag and drop image loading on Windows
- Dark and light themes
- DPI-aware window behavior on Windows

## Download and Use

A ready-to-run build is included in this repository:

- `dist/Piccut.exe`

Usage notes:

- Python installation is not required for the EXE build.
- The app is intended for Windows desktop use.
- Export output is created in the local `output` folder by default.

## Run from Source

Recommended environment:

- Windows 10 / 11
- Python 3.12 or a nearby version

Install dependencies:

```powershell
python -m pip install pillow opencv-python numpy tkinterdnd2 pyinstaller
```

Run:

```powershell
python app.py
```

## Basic Workflow

1. Open an image or drag it into the window.
2. Choose a background handling mode if needed.
3. Click auto slice to detect regions.
4. Review the result in the preview panel.
5. Adjust slice boxes manually if necessary.
6. Set export prefix, format, and output folder.
7. Export all slices.

## Project Structure

```text
Piccut_clean/
├─ app.py
├─ README.md
├─ README.zh-CN.md
├─ requirements.txt
├─ start_piccut.bat
├─ dist/
│  └─ Piccut.exe
└─ piccut/
   ├─ core/
   ├─ i18n/
   └─ ui/
```

## License

Released under the MIT License.
