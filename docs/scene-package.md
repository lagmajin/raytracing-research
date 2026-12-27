# Portable scene package

`tools/package_rt_scene.py` copies a scene and the files named by an existing dependency manifest into a self-contained directory. It reuses the manifest resolver and hash schema, so include and asset parsing have one implementation.

```powershell
python tools/rt_scene_manifest.py scenes/solids.rt --output out/solids-inputs.json
python tools/package_rt_scene.py out/solids-inputs.json out/solids-package
python tools/package_rt_scene.py --verify out/solids-package
```

The package contains `inputs/` and `scene-dependencies.json`. Files are placed under `inputs/` using their paths from the smallest common source directory, preserving the relative layout between the root scene, nested includes, and external assets. The copied manifest retains the original per-scene relative paths and SHA-256 values; only `scene_root` is adjusted to locate the scene inside `inputs/`. The package can therefore be moved as a directory and rendered from the scene path recorded in the manifest.

Packaging verifies the source manifest before copying and verifies the copied files afterward. It refuses an existing destination, path escapes from the package input tree, and case-insensitive file or file/directory collisions. A source change after manifest creation must be captured in a new manifest before packaging. Verification reports missing or changed content and does not repair it.

`python tests/rt_scene_package_cli.py <path-to-rt_render>` creates a project with a nested include and an external PFM asset, packages it, verifies the same dependency hashes after relocation, renders both scene locations on CPU, and compares their PFM bytes. It also checks destination overwrite rejection and detection of package content drift.
