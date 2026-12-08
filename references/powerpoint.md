# Editable PowerPoint export

Use Python with `python-pptx` and `Pillow`. This workflow creates a new PPTX on a single slide and does not need an open PowerPoint session or Illustrator.

1. Identify panels, inputs and outputs, formulas, and connector directions. Verify scientific labels against the manuscript when available. Mark illustrative data as schematic. For a multi-panel figure, create `text-manifest.json` with expected labels and symbols before drawing.
2. Author `master.svg` with an explicit `viewBox`, meaningful IDs, solid colors, explicit arrowheads, and live text. Use simple paths for filled objects and explicit stroke segments for dashes. Keep PNG references outside the artwork. Set a font family available for editing in PowerPoint and explicitly position styled runs that need independent offsets.
3. Run these commands from the task output directory. Replace `SKILL_DIR` with the installed skill path.

```text
python "SKILL_DIR/scripts/svg_qa.py" master.svg --strict --playback
python "SKILL_DIR/scripts/text_manifest_qa.py" text-manifest.json master.svg
python "SKILL_DIR/scripts/prepare_geometry_cache.py" master.svg --cache-dir cache --batch-size 30
python "SKILL_DIR/scripts/cache_qa.py" cache --master-svg master.svg --strict
python "SKILL_DIR/scripts/render_pptx.py" master.svg cache figure.pptx
```

Run text QA whenever a manifest exists. Rebuild the verified cache after revising the SVG. Set `--width-in` only when the slide has a required physical width. Use one slide for a standalone figure. For edits to an existing deck, preserve its other slides.

The renderer keeps cache paint order and checks editable paths and live text in the written PPTX. It measures text with installed font files. On systems with Fontconfig, Arial and Times New Roman can use installed metric-compatible fonts for measurement while the PPTX retains the specified family. Inspect the finished deck with a compatible renderer at working and paper sizes, checking arrow endpoints, math baselines, and font substitutions. Export PDF or PNG when requested. Describe any preview limitation separately from structural verification.
