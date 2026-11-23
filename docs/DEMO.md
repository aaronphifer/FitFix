# Try FitFix

The release ZIP includes generated sample models under `demos`. Import one into an Orca project, then open the **FitFix** tab.

## Pocket fitting

1. Import `FitFix-demo-pocket.3mf` and open the FitFix tab. It finds the pocket automatically: 6.00 mm across and 4.00 mm deep.
2. Click the pocket's number on the model. Choose **Custom** and enter 6.40 mm diameter and 4.50 mm depth (or pick a magnet size).
3. FitFix checks the change and shows the original and corrected mesh side by side, with the material left under the floor and beside the wall.
4. Choose a destination plate in Orca, then press **Send to plate** and check that a separate copy appears. The original remains.

![Generated pocket fixture comparison](../assets/fitfix-comparison.png)

![Rotating comparison of the actual fixture meshes](../assets/fitfix-demo.gif)

The images and animation are generated geometry illustrations, not recordings of OrcaSlicer's interface. They do not establish native import success or physical fit.

## Fit-test coupon

Select a pocket, choose **Magnet** and **6×3 mm magnet**, then open **Not sure about the clearance? Print a fit test**. With the default 0.20 mm clearance, a 0.10 mm step and zero printer offset, the test has five pockets from Ø6.00 to Ø6.40 mm, all 3.20 mm deep.

One to five raised bars identify the samples. Press **Send test to plate**, slice and print it yourself, try the actual magnet, and pick the sample that fit best. That clearance is saved for the printer, filament and nozzle shown in Fit settings. This calibrates diameter clearance; the fixed depth is not calibrated by picking a sample.

![Generated five-pocket coupon geometry](../assets/fitfix-calibration.png)

`FitFix-demo-magnet-pockets.3mf` also includes pockets at different depths and a through hole for trying matching holes, different sizes in one copy, and screw clearance holes. Keep the original fixture and exported copies separate when comparing results.
