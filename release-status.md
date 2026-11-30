# Dataset Studio — Release Status

_Version: 2.17.2 (from package.nix) — last updated: 2026-10-29_

## What it is

A desktop app (Python, Qt6, Wayland) for curating AI image datasets: edit captions and tags, scale/crop/mirror/rename images, browse and filter, rate content, find duplicates, compare images. Whole-dataset tools are on the toolbar, one-image tools beside the picture, caption tools beside Save, and one notification area at the bottom left. The strip of pictures and folders at the bottom can be hidden with one arrow button.

## What got done (since last version)

- Fixed: more image types now show up (.tif, .jfif, .jpe always; tga, avif, heic, jxl and more when Qt can read them).
- "Window background transparency" slider is now an on/off switch.
- Fixed: hiding the image strip now hides its header row too, and the show button moves to the bottom-right of the status bar.
- Kept from 2.17.1: optional rounded pictures. Kept from 2.17.0: Animation Manager, tile animations, checkbox fix.
- New option "Round pictures too" (Settings > Appearance): the strip thumbnails, Browse tiles and the main image get the theme's rounded corners. On by default.
- Kept from 2.17.0: checkbox fix in Browse, Animation Manager, tile animations, model-folder fix.
- Fixed Browse: clicking a tile's check box no longer drops the other selected images. It adds or removes only that one.
- New Animation Manager (Settings > General): switch each animation on or off, change its length and movement, play it, reset it.
- Browse tiles now fade in when their picture loads, show a soft sweeping light while loading, and fade when selected or cleared.
- Fixed: a failed model download left an empty folder that "Delete Model" listed as installed.
- The launch screen animations are now in the Animation Manager too (they apply at the next start).
- Similarity search no longer reads its big cache file twice. The two AI caption dialogs share one model list.

## What's left

- Check on your KDE session (from 2.17.0 to 2.17.2): the see-through switch on and off (and with blur); a .tif / .avif file in a dataset; the rounded pictures at 0, 4 and 10 px; click check boxes in Browse (add, remove, double click, Shift); tile fade-in and shimmer while scrolling a big dataset; the Animation Manager dialog in light and dark.
- Check on your KDE session (from this version): start a model download (content rating, AI caption, token counter) and watch the sizes in the bottom-left line and the pop-up; check the bar colours in light and dark; check the endless bar slides. Unplug the network to see the "so far" text.
- Check on your KDE session (from this version): Stop on a single AI caption (also during a model download); close the app while one runs; Stop on batch captions and on the content rating; hide and show the bottom strip (arrow button and Ctrl+Shift+H; restart while hidden; switch Images/Directories while hidden; Ctrl+Shift+E shows it); strip look on Breeze (rounded hover, spacing, long names) and the wheel glide; Tag Manager column drag; Font settings (match system, a style, custom, size, Reset) and changing the font in System Settings while the app runs.
- Not done: the fonts are not bundled. A style uses the first family installed on your computer (the list shows "not installed"). Say if you want fonts added to the Nix package.
- Stop for ZIP export and Export Project is still missing; no Stop for the Tag Statistics, duplicate and similarity notification rows beyond what exists.
- Not done: Hugging Face model downloads are not pinned to a revision; the face prototxt and upscaler files have no checksum (I cannot invent the values).
- Pre-Upload Check and Dataset Health still count images in rejected folders.
- Still unchecked from 2.14.21 and earlier: reject folders (Ctrl/Shift-click cards, export ZIP), rename with / refused, sub-menu arrow on Breeze, drop-downs, sliders, splash countdown, project list, Compare, light/dark switching with Settings open, downloads on a machine without the models, Final Flush on a COPY first, trace logging off (it wrote about 6,000 lines a minute).
- Your call: Experiments defaults are "as before" (all on). Other dialogs still have check boxes (Pre-Upload Check, Scale, Crop...): say if they should be switches too.
- Not done: common title style for dialogs. Run `tools/compare_tokenizers.py` once on your dataset. Try Pre-Upload Check (rate everything first). Old `.originals/` piles stay until you run the cleanup menu item.
- Previous/Next in View Large; merging folders in the undo tree.
- Backlog files: scale-upscale-blur-requests, settings-io-ux-goals, memory-audit.

---
_This file gets overwritten each version, not appended to. It shows where things stand now — not the full history._
