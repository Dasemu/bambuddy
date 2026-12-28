# 3D editor and slicing on the server

Prepare and slice a print from Bambuddy, without opening Bambu Studio.

## Slicing (`backend/app/local_slicer/`)

Upstream slices through a "sidecar": a Linux Docker container with an HTTP API.
The shop's server is Windows, so the fork answers that same API inside
Bambuddy and runs the Bambu Studio installed on the server from its command
line, without a window. Everything upstream builds on slicing (the Slice
dialog, pipelines, presets, progress) works unchanged.

- **Bambu Studio must stay installed on the server.** Its program does the
  slicing and its folder holds the presets. Nobody has to open it.
- On the first start with a slicer found, slicing in Bambuddy
  (`use_slicer_api`) is turned on once; turning it off again is respected.
- A sidecar address in Settings wins over the installed slicer.
- One slice at a time, at low priority.
- "Automatic" plate means the printer's usual one (Textured PEI on a P1S),
  unless the project or the process preset names another. The bare command line
  would slice for the Cool Plate.
- Preset lists are cached in `<data>/local-slicer/` until the slicer's version
  changes.

| Variable | Meaning |
| --- | --- |
| `LOCAL_BAMBU_STUDIO_PATH` | Program to use, if it is not in the usual folder |
| `LOCAL_ORCASLICER_PATH` | The same for OrcaSlicer |
| `LOCAL_SLICER_ENABLED` | `false` turns the installed slicers off |

On Windows the slicer reports no percentage, so the progress shows none.

## Editor (`frontend/src/editor/`)

`/editor`, or "Edit in 3D" on a file. Opens 3MF, STL and STEP; moves, rotates,
scales, mirrors, lays on a face, cuts by a plane, duplicates, arranges and
combines models. All of it runs in the browser.

Saving always makes a new 3MF in the library; the original is not touched.
Project settings, parts, settings per object and painted colours, supports and
seams of a Bambu Studio 3MF are kept.

On a plate with several colours, "Use for purging" marks a model as Bambu
Studio's "Flush into this object": colour changes are purged into it, and its
colours come out mixed. It needs the prime tower. The option of the same name
in the Slice dialog applies to every model on the plate and spoils their
colours.

Limits:

- Only the plate being edited is saved, not the project's other plates.
- Settings by height range and G-code per layer are dropped, as they would no
  longer match an edited model.
- Triangles crossed by a cut keep one paint state each, so fine painted detail
  right at the cut gets coarser.
- A plate with no project settings is marked `Bambuddy Editor`; the slicer on
  this server then leaves the models where they are. An external sidecar
  rearranges them.
