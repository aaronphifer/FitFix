# Changelog

## 0.4.2 — Finding holes and getting started

- The empty plate now explains how to load a part and includes **Reload parts**.
- The hole list keeps the editable count visible. Expand **Why were these skipped?** for grouped reasons and practical next steps.
- **Explore Pro** sits in the toolbar. **About FitFix · Core & Pro** has an optional comparison and a copyable link. Skipped openings, error messages and fitting instructions stay focused on the job.
- Returning users with a saved welcome from an older version can see one dismissible introduction after a successful scan with editable holes and no skipped openings. New installations get the free welcome only.
- Reloading a part clears the previous clearance report and comparison controls. After sending, check the plate for overlapping copies before slicing.
- FitFix for OrcaSlicer stays free and open source. Geometry, safety limits, saved fits and export formats are unchanged.

## 0.4.1 — Pherrite Labs links & FitFix Pro early access

- Updated repository and issue tracker links to `pherritelabs/FitFix`.
- Added subtle link to the standalone [FitFix Pro early-access roadmap](https://pherrite.com/fitfix) in the About/help sections and when openings are skipped (chamfers, countersinks, off-axis, or heavy meshes).
- No changes to core geometry math or free FitFix Core features.

## 0.4.0 — Redesign, more holes, fit tests in the flow

- **FitFix tab** next to Prepare and Preview, with its own icon, and a one-time "FitFix is ready" notification. File → Plugins still works.
- **Redesigned panel:** fixed 3D view with numbered hole badges, part picker with hole counts and sent status, and a short guided flow: hole → hardware → new size → send.
- **More holes found:** coarse polygon holes from 5 sides up (OpenSCAD defaults, low-resolution exports). 0.3.2 needed 16+ sides.
- **Measured where hardware fits:** sizes are across the flats. Fixes 16–32-sided holes coming out up to about 0.1 mm tight. Walls with 45+ facets count as round.
- **Nuts and screws:** M2–M6 nut presets (across flats, fit 6-sided pockets) and M2–M6 screw clearance holes (ISO 273 normal fit by default; screws keep the hole's depth). Suggestions follow the hole type.
- **Fit-test coupons in the main flow:** make, send and score a test from the hole you are fitting. Nut tests use hex pockets. The winning clearance updates planned holes immediately.
- **Fit profiles fill in from OrcaSlicer's selected printer, filament and nozzle,** and a matching saved profile loads automatically.
- **Several holes, different sizes, one copy,** listed under Changes in this copy; the check runs automatically. Matching pockets must now also share a depth.
- **Skipped openings are explained** (chamfered or countersunk edges, partial circles, messy rims).
- **Linux Send fixed for OrcaSlicer 2.5.x:** a built-in D-Bus client replaces `dbus-send`, whose per-file command lines could never stay approved under OrcaSlicer's plugin permissions. One socket approval now covers every send.
- Avoids stray permission prompts from numpy writing cache files on a background thread.

## 0.3.2 — Initial public beta

- Circular bore diameter and flat-bottom pocket diameter/depth editing.
- Local 3D picking and true-scale original/corrected mesh comparison.
- Matching-hole selection, individual dimensions and inclusion checkboxes.
- Ring floors around smaller through holes, with shared-rim edit checks.
- Material-clearance readouts measured over the corrected footprint and combined result.
- Send to OrcaSlicer directly from the review card on Windows and Linux; one click saves and requests import.
- Five-sample calibration coupons with raised-bar sample labels and their own Send button.
- Printer/material/nozzle fit profiles with separate magnet and insert clearances.
- Geometry-only 3MF/STL/report exports; original part preserved; no print commands.

Beta target: OrcaSlicer 2.5.0-alpha build `3880f2c5`. Other builds and macOS are not claimed as verified.
