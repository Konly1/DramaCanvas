# DramaCanvas（剧情画布）

DramaCanvas is a local-first, vendor-neutral four-stage production workbench for AI video and comic-drama creators: storyboard, image generation, video iteration, and delivery. This directory is a public portable source export. It contains no private project library, environment files, databases, QA records, caches, or logs.

The storyboard and image-generation stages are the matured, manually validated parts. Video review and delivery remain partial/prototype capabilities rather than a completed production loop.

## Requirements

- Windows 10/11 for the desktop launcher (it uses an installed Edge or Chrome in `--app` mode).
- Python 3.10+ (standard library only; no third-party runtime dependencies).
- Node.js is optional and only needed for the front-end syntax and Markdown regression checks.
- No downloads, model API keys, cloud services, or build step are required to start.

## Start

Create a local library directory, then start with an explicit library and an explicit startup mode:

```bash
mkdir local-library
python launch_app.py --library ./local-library --new MyProject
python launch_app.py --library ./local-library --open ./local-library/MyProject
```

Optional demo project:

```bash
python launch_app.py --library ./local-library --demo
```

Notes:

- `--library` is required. `--new`, `--open`, and `--demo` are mutually exclusive; exactly one must be supplied.
- `--port` is optional. The default `0` asks the operating system for a free loopback port; an occupied port is never reused.
- The server binds only to `127.0.0.1`. The launcher starts its own server and browser child process, and it does not reuse an existing background process.
- The launcher rejects the reserved default library path `.drama_canvas/library` and any path overlapping it, so private or accidental default libraries are never opened by the launcher.
- If Edge or Chrome is not installed, the launcher stops and prints a manual `msedge.exe --app=...` hint. It never downloads or installs a browser.

The direct server entry point works the same way:

```bash
python app.py --library ./local-library --new MyProject
python app.py --library ./local-library --open ./local-library/MyProject
```

## Tests

Python tests:

```bash
python3 -B -m unittest discover -s tests -q
python3 -B -m unittest tests.test_launch_app -q
```

Front-end checks:

```bash
node --check web/app.js
node --check web/image-workspace.js
node tests/test_script_markdown.js
```

The frozen `v1-wo10.1` baseline reported 235 Python tests passed (2 skipped), plus the front-end checks. For this public export, treat the actual output of the commands above in your environment as the baseline rather than assuming that historical count.

## Architecture

```text
app.py                        local loopback HTTP server and API routes
canvas_project.py             project library, episode isolation, SQLite index
canvas_shots.py               shot CRUD, ordering, soft delete, take/version logic
canvas_storyboard_formats.py  XLSX/CSV storyboard import/export; PDF via browser print
canvas_import.py              batch import dry-run validation and commit
canvas_assets.py              public assets (characters/scenes/props) and image metadata
canvas_generation.py          vendor-neutral image task handoff and provider abstraction
canvas_archive.py             structured asset archive and inbox triage
canvas_seams.py               adjacent-shot seam frame checks and bindings
canvas_delivery.py            delivery gap checks, snapshots, DaVinci package skeleton
mcp_canvas.py                 MCP protocol server interface
launch_app.py                 Edge/Chrome --app desktop launcher, loopback only
web/                          zero-build HTML/CSS/JS front end
tests/                        Python and JavaScript regression tests
demo/                         small synthetic demo assets
docs/                         project vision and staged-results report
```

Each project keeps its own `.canvas/index.sqlite3` metadata index and structured media directories (`镜头图片/<EP>/<shot>/`, `镜头视频/<EP>/<shot>/`, inbox staging). Files remain readable by Explorer and DaVinci Resolve. The front end is plain HTML/CSS/JS with no bundler. Data access stays local; the MCP interface exposes the same project data to external agents.

## Collaboration

Collaboration is welcome on professional front-end interaction design, AI image/video pipelines, ComfyUI or provider adapters, DaVinci Resolve interchange (XML/EDL), and desktop packaging. See the staged-results report for the current status and roadmap: [DramaCanvas 项目构想与阶段性成果报告书](docs/DramaCanvas-项目构想与阶段性成果报告书.md).

This repository does not include private project data. The reserved `.drama_canvas` path is only a safety sentinel; always pass your own writable `--library` directory.
