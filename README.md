# Layerling Text Studio

A small self-hosted web app that opens a **Layerling design (`.lyl`)** and lets you:

- change the words of any text in the design (multi-line text is supported: press Enter);
- change the text on the back of a name tag (mirrored and sunk into the bottom layer, with its fill part if it has one);
- change the words on Gridfinity swappable labels (refitted into the label like Layerling does);
- switch the font (Layerling's built-in fonts, plus any custom fonts saved in the design);
- recolor every part, using a color picker, a hex code (`#22C55E`) or RGB values (`34 197 94`);
- recolor all parts that share a color at once (the "Colors in use" chips);
- export a multi-color **3MF** that OrcaSlicer, Bambu Studio and PrusaSlicer open with one filament slot per color.
  The file is named after the uploaded file plus every line of text, e.g.
  `Kids name tags - Christopher.3mf` (shown under the design's name before you export; at most 150 characters,
  symbols such as `/ & # !` left out). Export opens a dialog with this name filled in, so you can change it
  before saving; the name you choose is also written as the 3MF's title.

A 3D preview updates as you type.

## Numbered copies

Turn on **Make copies** to build the design many times with a number counting up, all in one 3MF:

1. Pick the **text to number** and click the **number to count up** (a text like `S-1-01` offers `1` and `01`).
2. Set **From**, **To** and **Step**. **Digits** sets the leading zeros (2 gives `01 … 99`); it starts at the
   number's own width.
3. The copies are laid out in a grid on the plate. **Columns** = 0 arranges them about as wide as deep; set it to
   fit your bed. **Gap** is the space between copies. The overall layout size is shown, with a warning above 250 mm.

Up to 200 copies; the preview shows the first 24, the export has all of them. Every part keeps its color, each
object is named after its copy (`S-1-07 - Layer 2`), and the export name becomes e.g. `Shelf tags - S-1-01 to S-1-20.3mf`.

## Design library

Every `.lyl` you upload is kept in a library on the server, so you can come back later and make a new 3MF from it.

- **Upload**: the header's *Upload .lyl…* saves the file and opens it; the library's *Upload .lyl files…* (or dropping
  several files on the page) adds many at once without opening them. The same file uploaded twice is stored once.
- **Open** any stored design to edit and export again. Opening records *last used* and a use count.
- **Rename** a design by clicking its name, and add a **note** under it. Both are searchable.
- **Replace…** uploads a newer version into the same entry (name and note stay), for when you've changed the design in Layerling.
- **Download** gives back the stored `.lyl`.
- **Delete** removes one design, or tick several (or *Select all* after a search) and use *Delete selected*.
  Deleting asks first and removes the file from disk.
- To find obsolete files, sort by **Longest unused first**. Designs unused for 90+ days get an "unused" badge, and
  ones never opened since upload are marked "never opened".

The library lives in `/data` inside the container (the `studio-data` volume in `docker-compose.yml`):
`/data/designs/*.lyl` plus `/data/library.db`. Back it up with
`docker run --rm -v layerling-text-studio_studio-data:/data -v "$PWD":/backup alpine tar czf /backup/studio-data.tgz -C /data .`
To use a folder on the host instead of a named volume, map e.g. `./data:/data`; the container sets its ownership to
`PUID:PGID` at start-up.

## Which Layerling file to use

Use the **`.lyl` design file** (Layerling's native "save/download design" file).
Layerling's STL, 3MF and STEP exports contain only finished geometry: the letters are already triangles,
so the words can't be changed. The `.lyl` keeps every text as text (its words, font, box, fill/"wider" layers,
key ring hole and color), and that's what this app rebuilds.

## Run it

**Unraid:** see [docs/UNRAID.md](docs/UNRAID.md) — a Compose Manager Plus stack ([`unraid/compose.yaml`](unraid/compose.yaml)) with its own IP on `br0`, the image built by GitHub Actions, updates via *Check Updates → Update Stack*.

**Prebuilt image:** `ghcr.io/homerjatmoes/layerling-text-studio:latest`, rebuilt on every push to `main`.

**Build it yourself:**

```bash
docker compose up -d --build
# then open http://<server>:8080
```

or, without compose:

```bash
docker build -t layerling-text-studio .
docker run -d -p 8080:8080 --name layerling-text-studio layerling-text-studio
```

Settings (environment variables): `PORT` (8080), `DATA_DIR` (/data), `PUID`/`PGID` (user the app runs as, 10001;
use 99/100 on Unraid), `MAX_UPLOAD_MB` (200), `SESSION_TTL_HOURS` (12), `MAX_SESSIONS` (20).
Only the design library is written to disk; your edits and exports are not stored.
The image needs no internet access at runtime: three.js and the fonts are bundled.

## "Keep letter size"

Layerling fits a text into its box. With **Keep letter size** on (the default), new words keep the
letter height they had and the part grows or shrinks around the same middle. For a name tag, all its
layers grow together and the key ring tab follows. Turn it off to squeeze the new words into the original box.

## What is rebuilt and what isn't

Rebuilt from the design's settings: straight and vertical text (spacing, kerning, stretch), the "Wider" /
outline / inside / centered fill modes, silhouette (no counters), key ring hole and ear (side or free),
layered name tags (one text box edits every layer), boxes, rounded boxes (vertical corners), cylinders,
ellipses, cones, tubes, polygons, spheres, half spheres, imported meshes (STL, OBJ, 3MF and STEP parts; STEP is
read with OpenCascade, the same CAD kernel Layerling uses), and groups (Layerling's saved
mesh is used; a group is rebuilt from its parts when a text inside it changes). Loose holes cut the parts
they overlap, as in Layerling's export.

Name-tag back text is refitted the way Layerling does it: it stays 1 mm inside the bottom layer's outline, is moved
up or down to fit, and is made smaller (down to 2.5 mm capitals) when it doesn't fit; the app says when that happens.

Gridfinity: the bins themselves are not rebuilt (Layerling's bin generator is far too large to port), so letters built
into a bin's shelves can't be changed here. Turn on **swappable labels** in Layerling: each label is then its own
part with real text, which this app finds, lets you edit and exports. Print the bin from Layerling's own export.

Listed under "Notes" in the app when present (not reproduced or left out): curved text, letter edges
(rounded/chamfered tops), logos on name tags, flush-layer tags, filleted/chamfered edges,
and library shapes other than the ones above (stars, gears, threads, ...). If you need one of those in the
print, group it with something in Layerling first: a group is saved as a finished mesh, which this app uses as-is.

## Layout

```
app/main.py        FastAPI server (library, preview, export)
app/library.py     design library (files + SQLite index in DATA_DIR)
app/series.py      numbered copies laid out in a grid
app/lyl.py         .lyl reader (ZIP + project.json, baked meshes)
app/typeface.py    three.js typeface fonts, laid out like Layerling (spacing, kerning, lines)
app/geometry.py    text outlines, fill modes, key rings, primitives, groups (manifold3d)
app/threemf.py     3MF writer (core basematerials + Materials-extension color groups)
app/static/        web UI (vanilla JS + three.js), icons
entrypoint.sh      fixes /data ownership, then runs the app as PUID:PGID
unraid/            Unraid container template
.github/workflows/ builds and publishes the image to ghcr.io
app/fonts/         the typeface files Layerling uses (licenses alongside)
tests/make_sample_lyl.py   writes a synthetic .lyl for testing
```

## License

Layerling Text Studio is free software under the **GNU General Public License v3.0 or later** (see `LICENSE`).

Some files are ported from [Layerling](https://github.com/henmedia/layerling) (Copyright Layerling contributors), which
is licensed AGPL-3.0-only: `app/typeface.py`, `app/geometry.py`, `app/threemf.py` and `app/lyl.py`. Those files stay under
the **GNU Affero General Public License v3.0** (see `LICENSES/AGPL-3.0.txt`), as GPLv3 section 13 allows when GPL and
AGPL code are combined. In practice this means that if you run a modified version as a service for other people,
the AGPL asks you to offer them its source code.

Bundled third-party files keep their own licenses: three.js (MIT, `app/static/vendor/LICENSE-three.txt`), the
typeface fonts (`app/fonts/LICENSE-typeface-fonts.txt`, `app/fonts/NOTICE-droid.txt`).
