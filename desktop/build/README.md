# desktop/build

Build resources for electron-builder (`directories.buildResources` in `../electron-builder.yml`):
the app icon as `icon.ico` (the Windows installer and app), `icon.png` (Linux packages and the
window) and `icon.svg` (the vector source). All three are drawn from one geometry by
`../scripts/generate-icons.py` (`npm --prefix desktop run build:icons`), which also writes the
browser favicon in `frontend/public/`. electron-builder reads these by name; nothing else here
ships.

Do not edit the files by hand: change the script and run it.

[Up: desktop](../README.md) · [Icons](../../docs/DEVELOPMENT.md#icons)
