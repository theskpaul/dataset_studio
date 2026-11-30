# Dataset Studio 2.17.2 — Nix package

This directory contains the Nix-packaged release of Dataset Studio.

## Nixpkgs channel

The flake uses stable **NixOS/Nixpkgs 26.05 (Yarara)**, not nixpkgs-unstable.

## Install for the current user

From this directory:

```bash
nix profile install .
```

Then launch **Dataset Studio** from the KDE application menu.

You can also test/run it without installing:

```bash
nix run .
```

## Non-NixOS installation

The Nix package above is the native, reproducible packaging path. For any
other Linux/macOS/Windows setup, `requirements.txt` and `pyproject.toml` in
this directory describe the same runtime Python dependencies for standard
Python tooling.

With `uv` (recommended - matches `pyproject.toml` exactly):

```bash
uv sync
uv run main.py
```

With plain `pip`:

```bash
python -m pip install -r requirements.txt
python main.py
```

Requires Python 3.10+. `requirements.txt` installs everything needed for
every feature, including the AI-powered ones (Florence-2/WD14 captioning,
content rating, visual similarity search), which pull in PyTorch - a large
download - matching how the Nix package bundles the same full set
unconditionally rather than as optional extras.

## Wayland

Dataset Studio is packaged as a **pure Wayland Qt application**. The package
does not add X11/XCB runtime dependencies. Its launcher selects Qt Wayland and
exports the package's `share` directory through `XDG_DATA_DIRS` so KDE and
xdg-desktop-portal can discover `dataset-studio.desktop`.

## Install declaratively in NixOS

Add this repository as a flake input in your system flake:

```nix
inputs.dataset-studio.url = "path:/path/to/dataset-studio-2.12.0";
```

Import the module:

```nix
imports = [
  inputs.dataset-studio.nixosModules.default
];

programs.dataset-studio.enable = true;
```

Then rebuild:

```bash
sudo nixos-rebuild switch --flake /path/to/your/system#your-host
```

## Build/check

```bash
nix flake check
nix build
```

The executable is:

```text
result/bin/dataset-studio
```

## AI model storage

Nix store files are read-only. Dataset Studio therefore stores downloaded AI
models under the user's writable XDG data directory:

```text
~/.local/share/dataset-studio/models/
```

A custom location can be selected for development or another deployment with:

```bash
DATASET_STUDIO_DATA_DIR=/some/path nix run .
```

The model weights are intentionally not packaged into the Nix derivation.
They are downloaded on first use and then reused locally.

## CPU PyTorch

The flake explicitly sets:

```nix
config.cudaSupport = false;
```

so this package is intended to use the CPU PyTorch build rather than pulling
CUDA into the application package.

## Icon

The dedicated Dataset Studio SVG icon is installed as:

```text
share/icons/hicolor/512x512/apps/dataset-studio.png
```

The desktop entry uses `Icon=dataset-studio`, and the Qt application uses the
same desktop-file identity so KDE can associate the running window with its
launcher entry.


## Project layout

The application is split into focused Python modules:

- `main.py` — application entry point and desktop integration.
- `app/core.py` — shared configuration, paths, constants, and dataset pairs.
- `app/main_window.py` — main Dataset Studio window; composes the window mixins below.
- `app/persistence.py` — shared atomic-write helper for JSON/text state.
- `app/windows/mixins/` — window behavior split by concern: `navigation.py`, `workspace.py`, `appearance.py`, `marks.py` (tasks/reject/content-rating orchestration), `settings.py`, `file_ops.py` (directory load/scan, move, groups, export), `dataset.py`, `ai.py` (captioning/content-rating dialogs), `embeddings.py` (visual-similarity embeddings cache).
- `app/ui/gallery/` — the Browse gallery: `model.py` (thumbnail model), `delegate.py`, `view.py` (justified gallery view and mouse handling), `selection.py` (the single authoritative Browse selection state), `browse.py` (the Browse dialog, including its persistent selection toolbar).
- `app/ui/tagging/` — Tag Manager UI components (table model/delegate/view).
- `app/ui/settings_nav.py` — the category list on the left of the Settings window (drawn icons, accent row, rounded panel).
- `app/ui/popup_items.py` — the hover highlight for the drop-down list of every combo box.
- `app/download_progress.py` — shared progress text and bars for every download (model files, tokenizer, face detector).
- `app/icons.py` — desktop icon theme setup and `recolored(icon)`: one-colour icons follow the palette (light/dark).
- `app/dialogs.py` — application dialogs: AI captioning, batch rename/find-replace, tag statistics (`TagStatsPanel`, embedded in Tag Manager's Statistics tab), duplicate detection, visual similarity search, and preview windows.
- `app/tag_manager.py` — Tag Manager dialog (tag editing plus the Statistics tab), copy/paste, and ordering.
- `app/workers.py` — AI workers (captioning, content rating, embeddings) and the processing overlay.
- `app/content_rating.py` / `app/content_rating_process.py` — content-rating worker and its isolated inference subprocess.
- `app/ai_caption_process.py` — isolated AI-captioning inference subprocess (single-image and whole-batch modes).
- `app/image_embedding_process.py` — isolated CLIP-embedding inference subprocess for visual similarity search.

`main.py` remains the permanent entry-point filename; application versioning is carried by the release directory and `package.nix`.


## Version history

See [`CHANGELOG.md`](CHANGELOG.md) for the documented release history and the changes introduced in each version. The same changelog is installed with the package at `share/doc/dataset-studio/CHANGELOG.md`.
