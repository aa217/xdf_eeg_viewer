# XDF Viewer

A lightweight desktop viewer for **XDF** (Extensible Data Format) recordings produced by
[Lab Streaming Layer](https://labstreaminglayer.org/). Open a file, scroll through the traces,
and inspect every piece of metadata the recording carries — no MATLAB, no notebooks, no setup.

Built with PyQt6 + pyqtgraph, so it stays responsive on multi-channel, multi-minute recordings.

---

## Download

Grab the latest Windows build from the [**Releases**](../../releases/latest) page:

| Asset | Notes |
| --- | --- |
| `XDF-Viewer-windows-x64.exe` | Standalone, no Python required. Just download and run. |

The executable is unsigned, so Windows SmartScreen may show a "Windows protected your PC"
warning on first launch. Click **More info → Run anyway**, or build it yourself from source
(see [Building the executable](#building-the-executable)).

## Features

- **Open anything XDF** — file dialog, drag-and-drop onto the window, or a path on the command line.
- **Stacked traces** with a configurable number of channels per screen, plus vertical and
  horizontal scrollbars for recordings that don't fit on one page.
- **Real units on the amplitude axis** — per-trace ticks in the stream's own unit (µV, etc.),
  read straight from the channel metadata rather than assumed.
- **Marker streams** drawn as annotated vertical lines over the signal.
- **DC removal** toggle, manual spacing control, and one-click auto-scale.
- **Multi-stream files**: pick any numeric stream from the dropdown; non-numeric streams are
  treated as markers.
- **Metadata panel** with three tabs:
  - *Summary* — file header, stream identity, nominal vs. effective sampling rate, duration,
    sample gaps, value range, clock-offset count, contiguous segments.
  - *Channels* — label / unit / type / location table.
  - *All metadata* — the complete header and footer tree for every stream, nothing hidden.
- **Tolerant loader** — works around writers that emit a float `<sample_count>` in the footer,
  which stock `pyxdf` refuses to parse.

## Controls

| Input | Action |
| --- | --- |
| `Ctrl+O` | Open a file |
| `←` / `→` | Scroll time by half a window |
| `Page Up` / `Page Down` | Move through channels |
| `↑` / `↓` | Increase / decrease amplitude |
| `+` / `-` | Lengthen / shorten the time window |
| Drag & drop | Load a dropped `.xdf` file |

Toolbar: stream selector, channels per screen, window length in seconds, amplitude spacing,
**Auto scale**, and a **Remove DC** checkbox.

## Running from source

Requires Python 3.10+.

```powershell
git clone https://github.com/<your-user>/xdf-viewer.git
cd xdf-viewer
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

python xdf_viewer.py                  # start empty
python xdf_viewer.py path\to\file.xdf # open a file directly
```

On Linux/macOS the same commands work with `source .venv/bin/activate`; the app itself is
cross-platform, only the build script and released binary are Windows-specific.

## Building the executable

```powershell
# Single file: dist\XDF Viewer.exe
powershell -ExecutionPolicy Bypass -File scripts\build.ps1 -OneFile

# Folder bundle (faster startup): dist\XDF Viewer\XDF Viewer.exe
powershell -ExecutionPolicy Bypass -File scripts\build.ps1
```

The script picks up `python` from `PATH`; override it with `-Python C:\path\to\python.exe`
or the `XDF_VIEWER_PYTHON` environment variable. Under the hood it runs PyInstaller against
[xdf_viewer.spec](xdf_viewer.spec), which honours the `XDF_VIEWER_ONEFILE` environment variable.

## Publishing a release

[.github/workflows/release.yml](.github/workflows/release.yml) builds the single-file
executable on `windows-latest` and attaches it to a GitHub Release. Push a tag to trigger it:

```powershell
git tag v1.0.0
git push origin v1.0.0
```

The workflow also runs on **Actions → Release → Run workflow**, which uploads the build as a
workflow artefact without creating a release.

## Project structure

```
xdf_viewer.py                  the entire application
xdf_viewer.spec                PyInstaller build recipe
requirements.txt               runtime + build dependencies
scripts/build.ps1              one-command Windows build
scripts/probe_xdf.py           CLI dump of a file's streams and metadata
.github/workflows/release.yml  tag -> build -> GitHub Release
data/                          local recordings (git-ignored)
```

`scripts/probe_xdf.py` is a debugging aid for inspecting a recording without the GUI:

```powershell
python scripts\probe_xdf.py path\to\file.xdf
```

## License

[MIT](LICENSE)
