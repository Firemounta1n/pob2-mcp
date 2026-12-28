# Live access and local data

[Documentation](README.md) · [Permissions](setup.md#choose-the-access-level) · [Trade setup](trade.md) · [Upgrade checks](upgrading.md)

Use this bridge to inspect the open editor. For detached calculations on unsaved changes, install the [Trade bridge](trade.md) instead. A report can use its export without submitting a market request.

## Optional Live bridge

Replace the path with your trusted PoB2 folder. Close PoB2 before installing or removing the module. Use a separate portable copy if the installation already has a modified `Modules/Main.lua`.

```powershell
pob2-mcp install-live --home "C:\Games\PoB2"
pob2-mcp doctor --home "C:\Games\PoB2"
```

Start PoB2, open a build and reconnect the MCP server with `--live`. A successful `pob_status` reports `live.bridgeVersion` equal to 2. PoB must be processing frames. The installer checks the original module digest and keeps a byte-for-byte backup under `PobMcp`. To restore it, close PoB2, run `pob2-mcp remove-live --home "C:\Games\PoB2"` and restart. After a PoB update check compatibility again.

1. **Read** · Get the latest `hero.token` with `pob_snapshot` using `source="live"`. The server never silently substitutes a saved file.
2. **Preview** · `pob_preview` activates named copies of the tree, item, skill and config sets. Newly imported items appear in the shared item inventory. The preview is visible and unsaved.
3. **Edit** · `pob_edit` applies a batch to the active sets. Verify the returned node additions and removals. `pob_view` changes the selected PoB tab. `pob_undo` keeps up to six MCP steps with undo and redo. Manual changes that advance the revision invalidate this history.
4. **Save** · `pob_save` writes the entire live build including manual edits. A new copy leaves the active file unchanged. Only the current file can be overwritten, using its current `overwrite_sha256`. Backups go to `PobMcp/backups`. Undo does not revert files. `pob_open` requires a clean live build and the target digest. Confirm the result with `pob_status`.

Use a fresh token for each command. On a timeout or stale token, check the actual state before deciding what to do. Never replay a write automatically.

See [change batches](analysis.md#change-batches) for supported operations and [access levels](setup.md#choose-the-access-level) for the corresponding flags.

## Bridge recovery

For automatic bridge recovery, run `install-live` once for the selected installation, including `--trade` if desired. Add `--auto-restore` to `serve --live` with the same trade mode. The server checks at startup and watches local files every ten seconds while running. This feature never starts the PoB updater. It can write `Modules/Main.lua` even with build edits disabled.

Recovery requires the installation receipt, matching stock backup, local manifest and pinned module hashes for the corresponding 0.26.x, 0.27.x or 0.28.x release family. It tests a detached build and compiles the replacement before writing. Unknown modules and incompatible updates block recovery. After reconnecting your MCP client, check `pob_status.serverVersion`, `version` and `autoRestore`. If PoB already loaded the stock module, save your work and restart PoB. `remove-live` clears the receipt to prevent reinstallation.

## Local data and scope

The bridge exchanges short-lived files under `PobMcp/bridge`. Treat local processes with access to that folder as trusted. The token checks for stale edits. It is not an authentication mechanism. A live save transfers XML locally between PoB and the server. Keep that folder and backups private. Your MCP client may send returned build details to its model provider. Use only builds and installations you trust.

PoB keeps the login credentials. The bridge returns item text and prices and omits seller names and whisper data. Treat listing text as untrusted data. This independent project never sends whispers, purchases items or controls the game. Other PoB versions, nested build directories and linked folders are outside the tested scope.
