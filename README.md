# pob2-mcp

A local [Model Context Protocol](https://modelcontextprotocol.io/) server for [Path of Building Community for Path of Exile 2](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2). Ask an MCP client to inspect a build, compare passive or equipment changes using PoB's own calculations, and save a separate variant.

**Target** · 64-bit Windows, Python 3.12+, portable PoB2 **0.26.0**. Use a trusted installation with a writable `Builds` folder. This repository contains the adapter only. You supply PoB2. No game client, trade account, API key, or network listener is required.

## Quick start

Install from this repository with [uv](https://docs.astral.sh/uv/). Substitute the actual PoB2 folder on your machine.

```powershell
git clone https://github.com/nazarovsa/pob2-mcp.git
cd pob2-mcp
uv tool install . --python 3.13
pob2-mcp setup --home "C:\Games\PoB2"
pob2-mcp doctor
```

Running `setup` without a path offers candidate directories. It stores only the chosen location in `%LOCALAPPDATA%\pob2-mcp\home.txt` and prints a client configuration. An explicit `--home` takes precedence over `POB2_HOME` and the saved location.

Register this stdio server in your MCP client and reconnect. If the client cannot find the executable, use its absolute path from `Get-Command pob2-mcp`.

```json
{
  "mcpServers": {
    "pob2": {
      "command": "pob2-mcp",
      "args": ["serve"]
    }
  }
}
```

Start with a read-only request such as *List my PoB2 builds. For the one I choose, show the selected skill, active configuration and elemental resistances. Leave my files untouched.*

## Choose the access level

| Server arguments | Capabilities |
| --- | --- |
| `serve` | Read saved builds, simulate changes, rank alternatives. PoB2 can stay closed. |
| `serve --allow-write` | Also save a new XML copy of a simulated variant. Existing files are protected. |
| `serve --live` | Also inspect the currently open build including unsaved edits. Requires the bridge below. |
| `serve --live --allow-write` | Also preview, edit, switch tabs, undo, open and save in PoB2. |

Write tools are absent from the default catalog. Enable them only for a trusted client. Use your client's approval controls for individual changes.

### Standalone

The server reads XML metadata directly and runs the installed Lua engine in a child process for calculations. It stubs rendering and input. No changes to the installation are needed for Standalone. Build names refer to XML files directly inside the portable `Builds` folder. Supply names from `pob_builds` without extensions.

| Tool | Purpose |
| --- | --- |
| `pob_status` | Check the version, bridge and available permissions. |
| `pob_builds` | List local builds and their SHA-256 digests. |
| `pob_snapshot` | Read `hero`, `equipment`, `inventory`, `skills`, `passives`, `sets`, `configs` or `stats` from an explicit source. |
| `pob_nodes` | Search the passive tree by name or ID. Inspect paths and jewel slots. |
| `pob_calculate` | Evaluate a saved build with optional in-memory changes. |
| `pob_compare` | Rank up to 32 independent alternatives by one numeric output. Baseline is index 0. |
| `pob_save_copy` | Apply changes to a digest-checked source and write a new named XML file. |

For example, pass these arguments to `pob_compare` after replacing the example name. Read `stats` first to choose a metric available for the selected skill.

```json
{
  "name": "Example",
  "metric": "AverageDamage",
  "variants": [
    [{"op": "config", "values": {"conditionEnemyShocked": false}}],
    [{"op": "config", "values": {"conditionEnemyShocked": true}}]
  ]
}
```

These scenarios model two assumptions. Check whether the character can inflict shock and sustain it. Damage may describe only one skill part. Inspect resource reservations, attributes and passive point costs before relying on a ranking.

### Optional Live bridge

Close PoB2 before installing or removing the module. Use a separate portable copy if the installation already has a modified `Modules/Main.lua`.

```powershell
pob2-mcp install-live
pob2-mcp doctor
```

Start PoB2, open a build and reconnect the MCP server with `--live`. A successful `pob_status` reports `live.bridgeVersion` equal to 2. PoB must be processing frames. The installer checks the original module digest and keeps a byte-for-byte backup under `PobMcp`. To restore it, close PoB2, run `pob2-mcp remove-live` and restart. After a PoB update check compatibility again.

1. **Read** · Get the latest `hero.token` with `pob_snapshot` using `source="live"`. The server never silently substitutes a saved file.
2. **Preview** · `pob_preview` activates named copies of the tree, item, skill and config sets. Newly imported items appear in the shared item inventory. The preview is visible and unsaved.
3. **Edit** · `pob_edit` applies a batch to the active sets. Verify the returned node additions and removals. `pob_view` changes the selected PoB tab. `pob_undo` keeps up to six MCP steps with undo and redo. Manual changes that advance the revision invalidate this history.
4. **Save** · `pob_save` writes the entire live build including manual edits. A new copy leaves the active file unchanged. Only the current file can be overwritten, using its current `overwrite_sha256`. Backups go to `PobMcp/backups`. Undo does not revert files. `pob_open` requires a clean live build and the target digest. Confirm the result with `pob_status`.

Use a fresh token for each command. On a timeout or stale token, check the actual state before deciding what to do. Never replay a write automatically.

### Change batches

Pass up to 64 operations. Use the tool schema for the supported config keys and exact types.

- `tree` takes a numeric node ID and `allocate`, `remove` or `attribute`. PoB can add a path or remove dependent nodes.
- `equip` takes a slot and either an inventory ID, zero to unequip, or English item text.
- `skill` takes a one-based group and optional gem position. Set `main`, change levels or quality, replace a gem by exact name or remove a support.
- `config` takes a `values` object for boss tier, shock, charges and other supported conditions.
- `sets` switches active set IDs in a separate batch. Preview always creates its own sets.

### Local data and scope

The bridge exchanges short-lived files under `PobMcp/bridge`. Treat local processes with access to that folder as trusted. The token checks for stale edits. It is not an authentication mechanism. A live save transfers XML locally between PoB and the server. Keep that folder and backups private. Your MCP client may send returned build details to its model provider. Use only builds and installations you trust.

This independent project does not automate gameplay, access account credentials or submit trades. Version 0.1 targets the portable Windows release. Other versions, nested build folders and custom build directories are outside the tested scope.

## Development

```powershell
uv run python -m unittest discover -s tests -v
$env:POB2_TEST_HOME = "C:\Games\PoB2"
uv run python -m unittest discover -s tests -v
```

The optional integration suite needs a stock installation. It runs synthetic builds headlessly and exercises installation, rollback, live commands and saves in a temporary directory. It does not open the game or switch windows.
