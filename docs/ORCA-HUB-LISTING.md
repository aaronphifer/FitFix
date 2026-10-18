# Orca Plugin Hub listing draft

Published October 18, 2026: https://cloud.orcaslicer.com/p/496ca816cf1f

License: AGPL-3.0-only, copyright 2026 Aaron Phifer. Hub listing ID: `4887c1c7-4a8b-4028-92f1-ea03da093b63`. The public page shows version 0.3.2 and Script type. GitHub trusted publishing is prepared but not connected or enabled; future Hub uploads can be made manually on this same listing.

| Field | Value |
| --- | --- |
| Name | FitFix |
| Author | Aaron Phifer |
| Version | 0.3.2 |
| License | AGPL-3.0-only |
| Type | Script |
| Upload | `dist/fitfix_any.py` |
| Icon | `assets/fitfix-icon.png` |
| Source | https://github.com/aaronphifer/FitFix |
| Bug reports | https://github.com/aaronphifer/FitFix/issues |
| Target | OrcaSlicer 2.5.0-alpha build 3880f2c5; Windows and Linux |
| Suggested tags | utility, calibration, holes, pockets, magnets, fitting |

## Description

Resize circular holes and flat-bottom pockets without returning to CAD. Select an opening in FitFix's own 3D viewer, enter the diameter and pocket depth, then inspect the real corrected mesh beside the original. Change matching openings together or assign individual sizes.

Magnet and heat-set insert presets, printer/material/nozzle fit profiles, and a five-sample calibration coupon help tune hardware fit. Send a geometry-only corrected copy or coupon to your running OrcaSlicer instance. Choose the destination plate first; the original part stays.

Public beta for OrcaSlicer 2.5.0-alpha build 3880f2c5 on Windows and Linux. Supports one printable volume/instance with up to 150,000 triangles and complete straight circular holes aligned with the part's original axes. Threads, tapers, chamfers, partial circles, painted/multipart models and nonuniform scaling are outside this beta's scope. Sampled wall/floor checks keep at least 0.25 mm; they are not a complete strength or self-intersection analysis.

Processing runs locally. NumPy is the only declared Python dependency. FitFix never sends print commands. Free software under AGPL-3.0-only, by Aaron Phifer. Source, detailed limits and bug reports are available in the linked GitHub repository.

The demonstration images show actual generated fixture geometry, not native UI screenshots or physical-fit results.

## Initial changelog

First public beta: circular-hole and pocket resizing; local 3D picking and mesh comparison; matching and individual opening edits; hardware presets and saved fit profiles; five-sample calibration coupons; Send to OrcaSlicer for corrected models and coupons on Windows/Linux. Geometry-only copies preserve the original. Includes sampled 0.25 mm minimum wall/floor checks and explicit unsupported-geometry limits.

## Publication checklist

- Include the AGPL-3.0-only license and Aaron Phifer copyright notice.
- Build and test; create the release ZIP, plugin upload and checksum file.
- Publish the source and GitHub release; verify the source and issue links above.
- Sign into Orca Cloud, create the listing, add the plugin/icon/description and select public visibility.
- Verify the actual published listing, then test a Hub subscription separately from a local install.
- Connect GitHub trusted publishing only after the initial listing exists. Future releases must increase the version on this same listing.
