# Maintainer releases

`core.py` contains the one release version. `build.py` uses it for the single-file metadata and panel tag. Keep the name FitFix and upload filename `fitfix_any.py` stable.

## First public release

1. Choose the license and complete the public README, listing and assets.
2. Build and run the Python/JavaScript tests, then `python release.py`.
3. Create the GitHub Release `v0.3.2` with `dist/fitfix_any.py`, the release ZIP and `SHA256SUMS` attached.
4. Create the Orca Cloud listing with `fitfix_any.py`, its beta description, icon and compatible version. Use the same version as the file.
5. Test subscribing and activating it in a clean plugin-enabled Orca profile. Keep local and cloud installs distinct during migration.

## Future updates

Bump `VERSION`, add release notes, build and test. Edit the same Orca Cloud listing to upload the newer file and changelog. Do not create a separate listing for every update.

For automatic publishing, connect `pherritelabs/FitFix` in **Edit plugin → GitHub publishing**. Then set the repository Actions variable `ORCACLOUD_PUBLISH_ENABLED` to `true`. Only enable it after the initial Hub listing exists and is connected. The supplied release workflow is inactive until that switch is set.

Publishing a later GitHub Release such as `v0.3.3` runs the checks and uploads the built plugin. The tag must match `core.py` and be newer than the Hub version. The workflow obtains a short-lived GitHub identity token; no long-lived publishing secret is stored. Release notes become the Hub changelog. Fix validation failures before publishing; a failed upload does not mean the Hub updated.

The initial 0.3.2 GitHub Release can precede the Hub listing because the publishing switch starts off. Re-publishing the same version after the initial manual Hub upload is unnecessary and may be refused as an already-published version.

Subscribers use **Plugins → Refresh → Update** from the main menu or File menu. Updates can reset remembered permissions. Normal same-identity updates retain Orca-managed plugin storage; see [UPDATING.md](UPDATING.md) for the separate local-to-Hub migration.

Official flow: https://cloud.orcaslicer.com/wiki/#publish-from-github
