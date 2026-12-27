# Portable `.rt` dependency manifest

`tools/rt_scene_manifest.py` writes a deterministic JSON snapshot of the files a scene directly depends on. It follows nested `include` commands, resolves external assets from the directory of the line that references them, and records a relative path, sorted roles, file size, and SHA-256 for the root scene, included scenes, OBJ, MaterialX, PFM maps, and photometry inputs.

```powershell
python tools/rt_scene_manifest.py scenes/solids.rt
python tools/rt_scene_manifest.py scenes/solids.rt --output out/solids-inputs.json
python tools/rt_scene_manifest.py --verify out/solids-inputs.json
python tools/rt_scene_manifest.py --verify out/solids-inputs.json --root scenes
```

The default manifest is written beside the root scene as `<scene>.manifest.json`. Its paths are relative: `scene_root` locates the scene directory from the manifest directory, while each `files[].path` locates a dependency from the scene directory. External assets may therefore appear as `../...` paths. Moving the manifest, scene tree, and external files together while retaining their relative layout preserves verification. `--root` overrides the resolved scene directory when the bundle has been relocated differently.

The manifest lists only files referenced by the scene graph. It does not scan output directories or copy assets. Repeated references and path aliases resolve to one entry with a sorted role list. An include cycle, missing include, missing asset, or cross-volume path that cannot be represented relatively stops manifest creation before writing. `--verify` reports missing files and any size or content-hash drift; it does not modify the manifest or source files. Use `--overwrite` only when intentionally replacing a snapshot.

This complements [`check_rt_scene.py`](scene-check.md): that command reports syntax, unresolved names, and missing assets, while this one saves a content-addressed input snapshot that can be checked again before rendering or transferring a project.

`python tests/rt_scene_manifest_cli.py` checks nested includes, duplicate asset deduplication, relative path portability after moving a project tree, output exclusion, content drift, missing assets, and include cycles. The parser and dependency resolver are shared with [`tools/progressive.py`](progressive.md), so progressive resume retains its existing input fingerprint rules.
