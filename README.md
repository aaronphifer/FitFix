# FitFix — Hole, Insert, Magnet, Nut & Screw Fitting (Beta)

<img src="assets/fitfix-icon.png" alt="FitFix icon" width="128">

Make hardware fit on the first print. FitFix resizes round holes and flat-bottom pockets inside OrcaSlicer for magnets, heat-set inserts, nuts and screws, shows the real before/after mesh, and sends a separate corrected copy to your plate. Five-sample fit-test coupons find the clearance that works on your printer, filament and nozzle.

**Author:** Aaron Phifer ([Pherrite Labs](https://pherrite.com)). **Version:** 0.4.3 public beta. **Target:** OrcaSlicer 2.5.x with the Python plugin system (developed and tested on 2.5.2).

[Subscribe on the Orca Plugin Hub](https://cloud.orcaslicer.com/p/496ca816cf1f) · [FitFix Pro early-access waitlist](https://pherrite.com/fitfix) · [Download the beta](https://github.com/pherritelabs/FitFix/releases) · [Report a bug](https://github.com/pherritelabs/FitFix/issues)

![The FitFix 0.4.3 panel resizing a 13 mm cable opening in an enclosure, shown before and after](assets/fitfix-panel.png)

The FitFix 0.4.3 panel resizing a 13 mm cable opening from 13.00 to 14.00 mm. It was captured from the same panel code running in the local test harness, not an OrcaSlicer window, and no physical fit test was performed. See the [demonstration guide](docs/DEMO.md) for sample files, generated before/after geometry and a repeatable walkthrough.

## What it does

- Opens as a **FitFix tab** next to Prepare and Preview or from the Plugins menu.
- Lists every part on the plate; pick one and FitFix finds its holes, numbered on the 3D model.
- Finds through holes and flat-bottom pockets, including coarse 5-sided and up polygons from low-resolution or OpenSCAD exports. Sizes are measured **across the flats**: the largest round part that fits.
- Suggests the hardware from the hole: a pocket gets the nearest magnet, a through hole the nearest screw, a 6-sided pocket the nearest nut. Heat-set inserts and custom sizes are one click away.
- Presets for magnets, heat-set inserts, M2–M6 nuts (across flats) and M2–M6 screws (ISO 273 normal-fit clearance), each with its own saved clearance.
- One copy can change several holes, with the same size for matching holes or different sizes per hole.
- Shows the real corrected triangles beside the original, with the material left under the floor and beside the wall.
- **Send to plate** saves a geometry-only copy and imports it into the running OrcaSlicer. The original stays.
- **Fit-test coupons:** five pockets around your current clearance, marked with one to five raised bars. Print it, try your hardware, pick the one that fit best, and that clearance is saved for your printer, filament and nozzle.
- Explains openings it skips (chamfered or countersunk edges, partial circles, messy rims) instead of silently finding nothing.

No model is sent to an AI or cloud service. Geometry processing and viewing run locally. Orca may download NumPy when installing the plugin. FitFix does not send print commands.

## Compatibility

| Item | Support |
| --- | --- |
| OrcaSlicer | 2.5.x with Python plugins; developed and tested on 2.5.2. The FitFix tab needs plugin pages; older builds can use the Plugins menu |
| Python dependency | NumPy `>=1.26,<3`, declared in the plugin metadata |
| Windows | Corrected-copy and coupon handoff through the running Orca's file-open listener |
| Linux | Handoff over the desktop session D-Bus socket (no external tools). OrcaSlicer asks once to allow the connection |
| macOS | Not supported for Send in this beta; save the file and import it |

The `_any.py` filename means the file contains platform-neutral Python. Standalone-browser fixture checks do not prove that every embedded browser or graphics driver behaves identically.

## Install

Find **Plugins** in the main menu beside **File** on Linux 2.5.2, or under **File → Plugins** on builds with that layout.

### Plugin Hub

Subscribe through [FitFix's Hub listing](https://cloud.orcaslicer.com/p/496ca816cf1f) and use the same Orca Cloud account in OrcaSlicer. Open **Plugins**, click **Refresh**, and activate FitFix. A **FitFix** tab appears next to Prepare and Preview. If you previously installed a local copy, read the [settings migration guide](docs/UPDATING.md) before switching identities.

### Manual installation

1. Download `fitfix_any.py` from this repository's release assets.
2. Open **Plugins → Install local plugin** and select that file.
3. Activate FitFix. Open the **FitFix** tab, or expand its entry and run **FitFix — resize circular holes**.

Close an existing FitFix panel before updating. If Windows reports a locked plugin file, fully quit Orca before retrying. Keep your fit data and exports when replacing the code.

## Fit a hole

1. Open the **FitFix** tab. It lists the parts on the plate and finds the holes in the first supported one.
2. Click a numbered hole on the model or in the hole list.
3. Under **What goes in hole N?**, keep the suggestion or pick Magnet, Insert, Nut, Screw or Custom, then a size. Adjust the clearance with − and + if needed.
4. Press **Use this size** (any change also adds it). Matching holes are included unless you untick them. Pick other holes to give them their own sizes; they all appear under **Changes in this copy**.
5. FitFix checks the corrected mesh automatically and shows the before/after view with the material left.
6. Select the destination plate in OrcaSlicer, then press **Send to plate**. **Save file** writes a geometry-only 3MF, STL and JSON report for manual import instead. These copies do not carry supports, painting, material assignments or per-object settings.

Send requests import; it does not confirm that Orca has finished placing the copy. Check the plate before using **Send another copy**. The new copy may overlap the original. Move it clear or remove the original from the plate before slicing. A timeout never retries automatically.

## Find your fit with a test coupon

1. Choose the hardware and size for a hole, then open **Not sure about the clearance? Print a fit test** under the new size.
2. FitFix uses the printer, filament and nozzle selected in OrcaSlicer (editable in **Fit settings**) and makes five samples around your current clearance, 0.10 mm apart by default. Nut tests use hex pockets; screw tests run from close to loose fit.
3. **Send test to plate**, print it, and try your hardware. Count the raised bars to tell the samples apart.
4. Back in FitFix, pick the sample that fit best. Its clearance is saved for that printer, filament and nozzle, and every planned hole using it is resized.

An unfinished test is offered again the next time you pick the same hardware. Clearance is the total diameter allowance, not per side. Depth is held fixed, so a test calibrates diameter fit only. The printer offset in Fit settings is added once to preset sizes; custom sizes are exact.

## Geometry limits

FitFix handles complete straight bores and flat-bottom pockets aligned with the part's original X, Y or Z axes, with 5 or more wall facets. Sizes are measured across the flats: a coarse polygon's corners move by the same factor. Walls with 45 or more facets count as round, so a finely tessellated CAD hole keeps its nominal size. A ring floor around a smaller screw hole can move without changing the screw diameter; editing both shared-rim diameters in one copy is refused. Holes match when they have the same type, facet count and diameter (within 0.05 mm), and pockets also need the same depth.

A hole's wall may be tessellated irregularly: wall triangles that lean are accepted when every wall vertex lies on one cylinder. A chamfered, countersunk or rounded edge that is a surface of revolution around the hole moves out with the wall by the same amount, so it keeps its shape; the edge itself is not resized, and a pocket's depth counts from the outer face. A hole that comes out through a sloped or curved face keeps its rim on that face. A mesh with small defects (sliver triangles, an unstitched seam, a flipped face) is accepted when they touch under 2% of its triangles; a hole whose wall, edge or floor touches a defect is skipped.

One printable volume and one instance, up to 500,000 triangles. Threads, tapers, partial circles, holes at an angle to the part's axes, painted models, assemblies, modifiers and nonuniform scaling are outside this beta's scope. Every round opening FitFix leaves alone is listed with its reason.

There is no fixed diameter-change cap. FitFix rejects collapsed/reversed triangles, an expanded outside envelope, or less than **0.25 mm of sampled wall/floor clearance**. These are sampled checks, not a complete self-intersection or strength analysis. Inspect the result and slice before printing.

Coupon-specific input bounds are 1–30 mm nominal diameter, 0.25–20 mm nominal depth, and 0.01–0.5 mm sample steps. Clearances are -2 to 5 mm; the printer offset is ±2 mm.

## FitFix Core and FitFix Pro

This OrcaSlicer plugin stays free and open source under AGPL-3.0-only. All fitting, previews and calibration work locally.

[FitFix Pro](https://pherrite.com/fitfix) is an upcoming standalone, offline desktop app for adding and moving holes, editing stepped holes and chamfers, and checking hardware in 3D. Planned one-time pricing is $19 at launch and $29 at v1.0. **Explore Pro** opens the website only when selected. If your OrcaSlicer build blocks links, open **About FitFix · Core & Pro** and copy the address.

## Updates and saved data

See [Updating FitFix](docs/UPDATING.md). Hub subscribers update the same listing. Manual installations use a newly downloaded plugin file. FitFix uses Orca-managed plugin storage separately from the replaceable code folder. A local installation and a Hub subscription have different identities, so fit data does not automatically migrate between them.

Orca asks again for permissions after a plugin update, because updates reset them. On Linux, Send asks once to allow a connection to the desktop session bus socket; ordinary fitting and saving need no network connection.

## Development and verification

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python build.py
python -m unittest discover -s . -p 'test_*.py'
node test_viewer.js
python release.py
```

On Windows, use `.venv\\Scripts\\activate` to activate the environment. Build first. The host tests load `dist/fitfix_any.py`. The Python suite covers geometry, host callbacks, storage, the plugin tab, Windows message routing, and the Linux D-Bus client (against a fake bus, plus a read-only check against the real session bus when one is available); `test_viewer.js` covers the viewer geometry helpers. Browser fixture checks use generated geometry and a stubbed Send, never a print command.

For the fixture-only UI:

```sh
python dev_server.py --port 8771 --magnet --mock-send   # or --coarse, --hex, --chamfer, --sides, --two-holes
```

The displayed models are generated test fixtures. Native plugin activation, OS graphics behavior and physical fit still need real-world validation. Report bugs through this repository's Issues tab; see [Contributing](CONTRIBUTING.md).

## Attribution and license

Copyright © 2026 Aaron Phifer. FitFix's original code, documentation and artwork are licensed under **AGPL-3.0-only**. See [LICENSE](LICENSE), [NOTICE](NOTICE) and [ACKNOWLEDGMENTS.md](ACKNOWLEDGMENTS.md). Dependencies retain their own licenses.

You may use FitFix for commercial printing. Ordinary models and prints do not become AGPL simply because FitFix processes them. Redistributed covered versions must follow the license's source and notice requirements; modified versions that support remote network use must offer their corresponding source to those users. Contributions are accepted under the same AGPL-3.0-only license.
