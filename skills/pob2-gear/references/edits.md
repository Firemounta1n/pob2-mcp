# Optional changes to the editor and files

An upgrade question grants no editor or file access. Use detached analysis and the [trade workflow](trade.md) for requested purchases. Check `pob_status` access, actual registered tools and the requested action first. Review the proposed changes, costs, missing data and warnings before a player decides to edit. Use `pob_guide(tool="pob_…")` to look up a single example. Never run examples as a batch.

- `pob_save_copy` writes an unused name from a verified saved digest. `pob_config_apply` creates a new file with scenario profiles when copy permission is enabled. Confirm the new digest and the selected scenario. Existing files are separate.
- `pob_preview` changes the open build in memory by creating sets. `pob_edit` edits active sets. `pob_view` changes the visible tab. Only perform the requested action with a fresh token. Check the returned state after each action. `pob_undo` applies to recent MCP batches only. It cannot undo a disk save.
- `pob_open` requires a clean live build and the target digest. Confirm the result via status. `pob_save` includes all manual changes. Default to an unused copy name when a copy was requested. Overwriting the current file requires explicit approval and the current overwrite digest.
- A timeout leaves the outcome unknown. Inspect status and the affected file before any further action. Never retry a write blindly. Preserve unsaved work. Never change capabilities to bypass a disabled command.
