# Orca Plugin Hub listing

Published October 18, 2026: https://cloud.orcaslicer.com/p/496ca816cf1f

License: AGPL-3.0-only, copyright 2026 Aaron Phifer. Hub listing ID: `4887c1c7-4a8b-4028-92f1-ea03da093b63`. Listing name, icon, description and tags were refreshed on November 22, 2026 (still version 0.3.2 then). GitHub trusted publishing is prepared but not connected or enabled; Hub uploads are made manually on this same listing.

| Field | Value |
| --- | --- |
| Name | FitFix: Insert & Magnet Hole Fitter |
| Author | Aaron Phifer |
| Version | 0.4.0 (pending upload) |
| License | AGPL-3.0-only |
| Type | Script |
| Upload | `dist/fitfix_any.py` |
| Icon | `assets/fitfix-icon.png` |
| Source | https://github.com/aaronphifer/FitFix |
| Bug reports | https://github.com/aaronphifer/FitFix/issues |
| Target | OrcaSlicer 2.5.x (tested on 2.5.2); Send on Windows and Linux |
| Tags | heat-set inserts, magnets, holes, tolerance, fit, calibration, pockets, utility (add for 0.4.0: nuts, screws) |

## Description (0.4.0 draft)

Heat-set inserts too loose? Magnets that won't press in? Nuts or screws that bind? FitFix resizes holes and pockets to fit your hardware, right inside OrcaSlicer. No trip back to CAD.

## How it works

1. Open the **FitFix** tab next to Prepare and Preview.
2. Click a numbered hole. FitFix suggests a magnet, insert, nut or screw size, or type your own.
3. Check the corrected mesh beside the original, then **Send to plate**. Your original part is never changed.

## Dial in your fit once

- **Print a fit test:** five samples around your clearance, marked with raised bars. Pick the one that fit best and FitFix saves it for your printer, filament and nozzle.
- **Presets** for magnets, heat-set inserts, M2–M6 nuts and M2–M6 screws, each with its own clearance.
- **Several holes in one copy,** same size for matching holes or different sizes per hole.
- **Works on coarse holes** from low-resolution or OpenSCAD exports, measured across the flats where hardware actually fits.

## Good to know (public beta)

- **Platforms:** Send to plate works on Windows and Linux. On macOS, save the file and import it.
- **Tested with** OrcaSlicer 2.5.2.
- **Works on** one printable part (one volume and instance, up to 150,000 triangles) with straight holes or flat-bottom pockets aligned with the part's axes.
- **Not supported yet:** threads, chamfered or countersunk edges, tapers, partial circles, painted or multipart models, and non-uniform scaling.
- **Safety margin:** sampled checks keep at least **0.25 mm** of wall and floor, but they are not a full strength analysis. Inspect the result and slice before printing.
- **Private and local:** processing runs on your computer. NumPy is the only dependency. FitFix never sends print commands.

**Aaron Phifer · AGPL-3.0-only**

## Changelog text for 0.4.0

New FitFix tab and redesigned panel. Finds coarse 5-sided and up holes and measures them across the flats. Nut and screw presets. Fit-test coupons built into the main flow, with profiles filled in from your selected printer and filament. Several holes in one copy. Explains skipped holes. Fixes Send to plate on Linux under OrcaSlicer 2.5.x permissions.

## Publication checklist

- Build and run the Python/JavaScript tests, then `python release.py`.
- Test the build side-loaded in OrcaSlicer 2.5.2, including Send to plate, before any upload.
- Publish the GitHub release; verify the source and issue links above.
- Upload the new `fitfix_any.py` to this same listing with the changelog text above and update the description and tags.
- Verify the published listing, then test a Hub subscription separately from a local install.
