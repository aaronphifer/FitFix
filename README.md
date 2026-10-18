# FitFix — Hole & Pocket Fitting (Beta)

<img src="assets/fitfix-icon.png" alt="FitFix icon" width="128">

Resize straight circular holes and flat-bottom pockets inside OrcaSlicer, inspect the real before/after mesh, and import a separate corrected copy. FitFix also generates five-sample calibration coupons and saves fit profiles for your printer, filament and nozzle.

**Author:** Aaron Phifer. **Release:** 0.3.2 public beta. **Target:** OrcaSlicer 2.5.0-alpha, build `3880f2c5`, with the Python plugin system.

[Subscribe on the Orca Plugin Hub](https://cloud.orcaslicer.com/p/496ca816cf1f) · [Download the beta](https://github.com/aaronphifer/FitFix/releases/tag/v0.3.2) · [Report a bug](https://github.com/aaronphifer/FitFix/issues)

![Actual test-fixture geometry before and after a pocket resize](assets/fitfix-comparison.png)

These illustrations show generated test geometry, not OrcaSlicer screenshots or a physical fit test. See the [demonstration guide](docs/DEMO.md) for sample files and a repeatable walkthrough.

## What it does

- Click a detected opening in FitFix's local 3D view, or select it from a keyboard-accessible list.
- Resize a bore's diameter or a flat-bottom pocket's diameter and depth.
- Use magnet and heat-set insert presets with separate diameter/depth clearances and a printer offset.
- Apply one size to selected matching holes, or give individual openings their own dimensions.
- Inspect real corrected triangles beside the original. Frame changed holes together and switch sides when they open on different faces.
- Press **Send to OrcaSlicer** directly in the review card. FitFix saves a geometry-only copy and requests import into the running slicer. The original stays.
- Generate a five-pocket fit coupon. One to five raised bars identify the samples. Save the winning diameter allowance in a printer/material/nozzle fit profile.

No model is sent to an AI or cloud service. Geometry processing and viewing run locally. Orca may download NumPy when installing the plugin. FitFix does not send print commands.

## Compatibility

| Item | Support |
| --- | --- |
| OrcaSlicer | Targeted at 2.5.0-alpha build `3880f2c5`; other plugin-enabled builds need verification |
| Python dependency | NumPy `>=1.26,<3`, declared in the plugin metadata |
| Windows | Corrected-copy and coupon handoff through the running Orca's file-open listener |
| Linux | Session D-Bus handoff using `dbus-send`; intended for a normal desktop session |
| macOS | Not claimed as tested or supported by this beta |

The `_any.py` filename means the file contains platform-neutral Python. The tested/implemented handoff platforms for this beta are Windows and Linux. Standalone-browser fixture checks do not prove that every embedded browser or graphics driver behaves identically.

## Install

### Plugin Hub

Subscribe through [FitFix's Hub listing](https://cloud.orcaslicer.com/p/496ca816cf1f) and use the same Orca Cloud account in OrcaSlicer. Open **File → Plugins**, click **Refresh**, and activate FitFix. If you previously installed a local copy, read the [settings migration guide](docs/UPDATING.md) before switching identities.

### Manual installation

1. Download `fitfix_any.py` from this repository's release assets.
2. Open **File → Plugins → Install local plugin** and select that file.
3. Activate FitFix, expand its entry, and run **FitFix — resize circular holes**.

Close an existing FitFix panel before updating. If Windows reports a locked plugin file, fully quit Orca before retrying. Keep your fit data and exports when replacing the code.

## Change an opening

1. Save your project. Choose a single printable part and click **Find holes**.
2. Click the opening in FitFix's view, or use **All openings · keyboard selection**.
3. Enter a diameter and, for a pocket, depth. You can also choose a hardware preset.
4. To change matching holes, enable **Choose matching openings** and uncheck any to leave unchanged. Matching means the same kind and diameter within 0.05 mm, across any supported axis. Matched pockets receive the same absolute depth.
5. Click **Inspect corrected model** and review the real mesh and remaining material.
6. Select the destination plate in Orca, then press **Send to OrcaSlicer** in the review card. For a new plate, create and select it in Orca first.

**Save corrected copy** remains available separately. It writes a geometry-only 3MF, STL, and JSON report with unique names. Copy the model path for manual import. These files do not preserve supports, painting, material assignments or per-object print settings.

Send requests import; it does not confirm that Orca has finished placing the copy. Check the plate before using **Send another copy**. A timeout never retries automatically.

## Calibrate fit

1. Open **Calibration & printer/material fit profiles** and enter your setup names and nozzle size.
2. Expand **Make a five-sample fit coupon**. Choose a hardware size or enter it, the centre diameter clearance, a fixed depth clearance, and a diameter step.
3. Create the coupon files. Select the destination plate and use **Send coupon to OrcaSlicer**, or import the 3MF manually.
4. Slice and print the coupon yourself. Count the raised bars to identify each sample, and try your hardware.
5. Return to FitFix, choose the saved coupon and best-fitting sample, and press **Use sample & save profile**.

A default 6×3 mm magnet coupon has pockets Ø6.00–6.40 mm, 3.20 mm deep, at zero printer offset. Diameter clearance is the total diameter allowance, not an allowance per side. Depth is held fixed: choosing a winner calibrates diameter fit only. The offset and clearance remain separate, so the offset is applied once.

A magnet preset starts from the magnet's own dimensions. Insert presets start from typical installation-hole dimensions; check your insert maker's specification. The latest ten coupon records remain available after reopening FitFix.

## Geometry limits

FitFix handles complete straight circular bores and flat-bottom cylindrical pockets aligned with the part's original X, Y or Z axes. It supports rotation, mirroring and uniform plate scaling. A ring floor around a smaller screw hole can move without changing the screw diameter; editing both shared-rim diameters in one operation is refused.

One printable volume and one instance, up to 150,000 triangles. Threads, tapers, chamfers, partial circles, elliptical bores, painted models, assemblies, modifiers and nonuniform scaling are outside this beta's scope.

There is no fixed diameter-change cap. FitFix rejects collapsed/reversed triangles, an expanded outside envelope, or less than **0.25 mm of sampled wall/floor clearance**. Enlarged pockets are sampled over the resulting footprint, and batch results are remeasured against the accepted combined mesh. These are sampled checks, not a complete self-intersection or strength analysis. Existing coarse facets remain coarse after enlargement.

Coupon-specific input bounds are 1–30 mm nominal diameter, 0.25–20 mm nominal depth, and 0.01–0.5 mm diameter steps. They do not cap edits to a loaded model. Clearances are -2 to 5 mm; the preset-only printer offset is ±2 mm. Typed mesh dimensions ignore that offset.

## Updates and saved data

See [Updating FitFix](docs/UPDATING.md). Hub subscribers update the same listing. Manual installations use a newly downloaded plugin file. FitFix uses Orca-managed plugin storage separately from the replaceable code folder. A local installation and a Hub subscription have different identities, so fit data does not automatically migrate between them.

Orca may ask again for permissions after a plugin update. Linux Send may request permission to run `dbus-send`; ordinary exporting and fitting need no network connection.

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

On Windows, use `.venv\\Scripts\\activate` to activate the environment. Build before running host tests: those load `dist/fitfix_any.py`. The test suite has 81 Python tests (78 plugin tests and three settings-migration tests) and 15 JavaScript tests, covering geometry, host callbacks, storage, Windows message routing and Linux D-Bus process selection. Platform routing tests use doubles. Browser fixture checks use generated geometry and a stubbed Send, never a print command.

For the fixture-only UI:

```sh
python dev_server.py --port 8771 --magnet --mock-send
```

The displayed models are generated test fixtures. Native plugin activation, OS graphics behavior and physical fit still need real-world validation. Report bugs through this repository's Issues tab; see [Contributing](CONTRIBUTING.md).

## Attribution and license

Copyright © 2026 Aaron Phifer. FitFix's original code, documentation and artwork are licensed under **AGPL-3.0-only**. See [LICENSE](LICENSE), [NOTICE](NOTICE) and [ACKNOWLEDGMENTS.md](ACKNOWLEDGMENTS.md). Dependencies retain their own licenses.

You may use FitFix for commercial printing. Ordinary models and prints do not become AGPL simply because FitFix processes them. Redistributed covered versions must follow the license's source and notice requirements; modified versions that support remote network use must offer their corresponding source to those users. Contributions are accepted under the same AGPL-3.0-only license.
