# Orca Plugin Hub listing

Published October 18, 2026: https://cloud.orcaslicer.com/p/496ca816cf1f

License: AGPL-3.0-only, copyright 2026 Aaron Phifer. Hub listing ID: `4887c1c7-4a8b-4028-92f1-ea03da093b63`. Listing name, icon, description and tags were refreshed on November 22, 2026 (still version 0.3.2 then). GitHub trusted publishing is prepared but not connected or enabled; Hub uploads are made manually on this same listing.

| Field | Value |
| --- | --- |
| Name | FitFix: Insert & Magnet Hole Fitter |
| Author | Aaron Phifer |
| Version | 0.4.2 (local draft) |
| License | AGPL-3.0-only |
| Type | Script |
| Upload | `dist/fitfix_any.py` |
| Icon | `assets/fitfix-icon.png` |
| Source | https://github.com/pherritelabs/FitFix |
| Bug reports | https://github.com/pherritelabs/FitFix/issues |
| Target | OrcaSlicer 2.5.x (tested on 2.5.2); Send on Windows and Linux |
| Tags | heat-set inserts, magnets, holes, tolerance, fit, calibration, pockets, utility, nuts, screws |

## Description (0.4.2 draft)

Heat-set inserts too loose? Magnets that won’t press in? FitFix resizes holes and flat-bottom pockets for inserts, magnets, nuts and screws inside OrcaSlicer. Preview the change and send a separate copy to your plate. **FitFix for OrcaSlicer stays free and open source.**

### Looking for more control?

**FitFix Pro** is an upcoming standalone desktop app for adding and moving holes, editing chamfers and stepped holes, and previewing hardware fit in 3D. Work offline and bring your corrected model into OrcaSlicer, Bambu Studio, PrusaSlicer or Cura. Pay once, $19 at launch or $29 at v1.0.

[Explore FitFix Pro and join the early-access waitlist](https://pherrite.com/fitfix)

### How to fit a hole

1. Activate FitFix in **Plugins**. Look in the main menu beside **File**, or under **File → Plugins** on some builds.
2. Add a part to your plate. Open the **FitFix** tab near Prepare and Preview. If needed, expand FitFix in Plugins and run **FitFix — resize circular holes**.
3. Pick a numbered hole. Choose a suggested preset or enter a custom size, then click **Use this size**.
4. Compare the original and corrected models. Choose **Send to plate** to import a copy. Your original stays in place.

### Dial in your fit once

- Print five test pockets with different clearances. Count the raised bars and choose the best fit to save it for your printer, filament and nozzle.
- Choose magnets, heat-set inserts, M2–M6 nuts or M2–M6 screws. Change several holes in the same copy.
- Measure coarse holes with five or more sides across the flats. Expand **Why were these skipped?** for openings FitFix left alone.

### Good to know

- Tested with OrcaSlicer 2.5.2. Send to plate supports Windows and Linux. On macOS, save the file and import it manually.
- Use one printable part with one volume and one instance, up to 150,000 triangles. Choose straight holes or flat-bottom pockets aligned with the part’s axes.
- Threads, chamfers, countersinks, tapers, partial circles, painted or multipart models and nonuniform scaling are outside this beta’s scope.
- FitFix checks for at least 0.25 mm of wall and floor at sampled points. Inspect the result and slice before printing. These checks cannot predict strength.
- Processing runs locally. NumPy is the only dependency. FitFix never sends print commands.

[Source and instructions](https://github.com/pherritelabs/FitFix) · [Releases](https://github.com/pherritelabs/FitFix/releases) · [Settings and updates](https://github.com/pherritelabs/FitFix/blob/main/docs/UPDATING.md) · [Report a bug](https://github.com/pherritelabs/FitFix/issues)

**Aaron Phifer · [Pherrite Labs](https://pherrite.com) · AGPL-3.0-only**

## Changelog text for 0.4.2

Get started from an empty plate, see how many holes you can edit and expand skipped openings for practical advice. Explore Pro now has a dedicated toolbar link and an optional comparison in About. Upgrading users may see a one-time introduction after a successful scan. FitFix for OrcaSlicer remains free and open source. All geometry and safety checks are unchanged.

## Publication checklist

- Build and run the Python/JavaScript tests, then `python release.py`.
- Test the build side-loaded in OrcaSlicer 2.5.2, including Send to plate, before any upload.
- Publish the GitHub release; verify the source and issue links above.
- Upload the new `fitfix_any.py` to this same listing with the changelog text above and update the description and tags.
- Verify the published listing, then test a Hub subscription separately from a local install.
