# 07 — Fork and share a preset

**Goal:** move a motif between machines as a reviewable JSON file.

![The Compose panel: fork, edit slots and stock, save, export or import](../../shots/compose.png)

## Where presets live

```text
presets/
├── .gitkeep
└── my_motif.json          # one file per user preset, created by Save
```

Each file is a small, diffable object:

```json
{
  "schema": 1,
  "key": "my_motif",
  "spec": { "title": "My motif", "triad": { "wazn": "form_8", "holons": { "…": {} } } }
}
```

Because it is plain JSON in a versioned directory, a motif is shareable the same
way code is:

```bash
git add presets/my_motif.json
git commit -m "add my_motif scenario"
```

## Export and import

* **Export** in the Compose panel downloads `{title, triad}` as JSON.
* **Import JSON** posts that file straight back to `/api/glyph/presets`.
* The export is also the request body for `POST /api/glyph/presets` — the UI is
  a thin wrapper over the API, not a separate path:

```bash
curl -s -X POST http://127.0.0.1:8765/api/glyph/presets \
  -H 'Content-Type: application/json' \
  --data-binary @my_motif.json
```

## Built-ins never move

The four shipped scenarios stay read-only. They back the test suite and
`experiments/ablate.py`, and an editable benchmark is not a benchmark. **Fork**
copies one to a new key; **Delete** only ever removes user presets:

```text
DELETE /api/glyph/presets/my_motif    -> 200
DELETE /api/glyph/presets/neighborhood -> 403
```

## Tests never touch your motifs

The store reads `URP_PRESET_DIR`, and the suite points it at a temporary
directory (`tests/test_store.py` asserts the repository directory stays
untouched). So `python -m unittest discover -s tests` will never dirty
`presets/` — including while you have unpublished work in it.

## Using a motif in the demo

`?demo=1` runs the built-in `cognitive_watershed_collapse`. To trace *your*
motif without prose chrome, deep-link the API instead:

```bash
curl -s -X POST http://127.0.0.1:8765/api/glyph/trace \
  -H 'Content-Type: application/json' -d '{"preset": "my_motif"}'
```

Back to the [tutorial index](../index.md).
