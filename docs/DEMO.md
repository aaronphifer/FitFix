# Try FitFix

The release ZIP includes generated sample models under `demos`. Import one into a saved, empty Orca project and select it before opening FitFix.

## Pocket fitting

1. Import `FitFix-demo-pocket.3mf` and run **Find holes**.
2. Select the pocket in the FitFix viewer. The fixture is 6.00 mm across and 4.00 mm deep.
3. Enter 6.40 mm diameter and 4.50 mm depth.
4. Click **Inspect corrected model**. Compare the original and corrected mesh, including the floor and remaining material.
5. Choose a destination plate in Orca. Click **Send to OrcaSlicer** on the review card and check that a separate copy appears. The original remains.

![Generated pocket fixture comparison](../assets/fitfix-comparison.png)

![Rotating comparison of the actual fixture meshes](../assets/fitfix-demo.gif)

The images and animation are generated geometry illustrations, not recordings of OrcaSlicer's interface. They do not establish native import success or physical fit.

## Calibration coupon

Open **Calibration & printer/material fit profiles**, then **Make a five-sample fit coupon**. A 6×3 mm magnet with centre diameter clearance 0.20 mm, depth clearance 0.20 mm, diameter step 0.10 mm and zero printer offset produces five pockets from Ø6.00 to Ø6.40 mm, all 3.20 mm deep.

One to five raised bars identify the samples. Use **Send coupon to OrcaSlicer**, inspect the destination plate, and slice/print it yourself. Try the actual magnet and save the winning sample in your fit profile. This calibrates diameter clearance; the fixed depth is not calibrated by selecting a winner.

![Generated five-pocket coupon geometry](../assets/fitfix-calibration.png)

`FitFix-demo-magnet-pockets.3mf` also includes pockets at different depths and a through hole for trying individual and matching-opening edits. Keep the original fixture and exported copies separate when comparing results.
