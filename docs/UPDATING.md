# Updating FitFix

## Using the Plugin Hub

1. Subscribe to the same FitFix listing with the Orca Cloud account used in OrcaSlicer.
2. Close the FitFix panel and save your project before an update.
3. Choose **Plugins** from the main menu beside **File**, or **File → Plugins** on some builds. Click **Refresh**. When the listing shows **Update available**, use its Update action.
4. Reopen FitFix and check the version shown in its panel.

The creator publishes a higher three-part version, such as 0.4.2, on the existing listing with release notes. Subscribers keep the same subscription. FitFix does not download or execute its own updates. Orca handles installation and may ask for plugin permissions again after an update.

## Manual installation

Download the new `fitfix_any.py`, close FitFix's panel, and use **Install local plugin** to replace the existing code. Local installations are not automatically attached to a Hub subscription. If Windows locks the old code, quit Orca before replacing it.

## Saved settings and migration

Orca stores plugin data separately from the install folder. FitFix's `fitfix-printer.json` contains printer offsets, per-kind clearances, named fit profiles and coupon records. `fitfix_exports/` contains geometry and reports. Normal updates of the same plugin identity retain that data location.

A manual installation and a Hub subscription have different identities and data folders. To migrate fit settings, keep a backup of the old JSON and use `tools/migrate_fit_settings.py` with explicit source and destination paths. It copies only fit settings/profile keys. It does not migrate coupon history because those records contain absolute export paths tied to the old data folder. Old coupon files remain available for manual import, or create a fresh coupon under the Hub installation.

The general layout is under Orca's data directory:

- Manual: `orca_plugins/plugin_data/fitfix_any/`
- Hub: `orca_plugins/plugin_data/_subscribed/<account-id>/<plugin-id>/`

The exact parent directory depends on your OS, installation and `--datadir` choice. Close FitFix before migrating. Run the script first with `--dry-run`; it reports which keys would be merged without printing settings values.

```sh
python tools/migrate_fit_settings.py /path/to/old/fitfix-printer.json /path/to/new/fitfix-printer.json --dry-run
python tools/migrate_fit_settings.py /path/to/old/fitfix-printer.json /path/to/new/fitfix-printer.json
```

Existing destination settings are backed up before replacement. The source is never modified. Unrelated destination keys and destination coupon history are retained.

## What appears after updating to 0.4.2

If the same installation saved a welcome before 0.4.2, FitFix can show one small introduction to the upcoming standalone app. It appears after a scan finds editable holes without skipping any openings. You can close it immediately. New installations get only the free welcome. The toolbar link and optional comparison in About remain available.

FitFix records the decision in `fitfix-pro-introduction.json` in the plugin data folder, separately from your printer and coupon data. Each installation has its own record. Keep it in place during normal updates. A missing welcome, invalid history or unavailable storage suppresses the introduction. Opening FitFix and scanning parts make no marketing requests. The website opens only if you follow a link.

## Publishing an update

See [Maintainer releases](RELEASING.md). Use a higher version for code changes. Describe behavior changes, platform support and migrations honestly. Keep the plugin's cloud identity stable so subscribers receive the next version through the existing listing.

Sources: [Orca Cloud publishing](https://cloud.orcaslicer.com/wiki/#publish-from-github), [Plugin management](https://github.com/OrcaSlicer/OrcaSlicer/wiki/plugins_management), and the target build's `PluginManager::get_storage_dir` / `update_cloud_plugin` implementations.
