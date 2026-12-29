# Setup and permissions

[Documentation](README.md) · [Tool reference](tools.md) · [Upgrade an existing installation](upgrading.md)

Use a trusted 64-bit Windows installation of PoB2 and Python 3.12 or newer. [Check compatibility](../README.md#quick-start) before enabling native calculations.

## Set up with AI

Paste this into a local AI assistant that can run PowerShell and configure MCP, such as Codex. Replace the example folder with the one containing `Path of Building-PoE2.exe`. If your assistant only supports chat, ask it to walk you through [Quick start](#quick-start) one step at a time.

```text
Set up https://github.com/nazarovsa/pob2-mcp for this MCP client on Windows.
My portable PoB2 folder is C:\Games\PoB2. I only want to read saved builds
and simulate changes. Leave PoB2 and my builds untouched.

1. Check the folder, Git and uv. Follow the repository's Quick start to
   install the server, run setup --home with my folder and run doctor.
   If I give a custom XML folder, pass --builds to setup, doctor and serve.
   Stop if the version is missing from testedVersions or nativePlatform is not true.
2. Register pob2 as a stdio server in this client's configuration format.
   Use the full path to pob2-mcp.exe and the argument list printed by setup.
   Preserve other entries.
   Do not run install-live or enable live access, trade or writing.
3. Tell me how to reconnect. If the tools are available, call pob_status
   first. Check onboarding, call pob_guide with topic "start", then pob_builds.
   Report the PoB version, serverVersion, access level, issues and build count.
```

After reconnecting, try *Check my [connection](#check-the-connection) and list my saved builds without changing anything.*

**Optional [Live and Trade](trade.md).** Close PoB2 first. This step modifies `Modules/Main.lua` and keeps a backup.

> Enable Live and Trade for the same PoB2 folder following docs/trade.md. Keep build writes disabled. Walk me through restarting PoB2, signing in there, opening an imported build and reconnecting MCP. Verify readiness with `pob_status` without submitting a search.

## Quick start

Install from the [upstream repository](https://github.com/nazarovsa/pob2-mcp) with [uv](https://docs.astral.sh/uv/reference/cli/#uv-tool-install).

```powershell
git clone https://github.com/nazarovsa/pob2-mcp.git
Set-Location pob2-mcp
uv tool install . --python 3.13
```

If you already have a trusted wheel, skip the clone and [verify its checksum](upgrading.md#update-the-server). The [fork releases](https://github.com/Firemounta1n/pob2-mcp/releases) include versioned Windows builds. Use the actual path and filename of the wheel you chose.

```powershell
uv tool install "C:\Downloads\pob2_mcp-0.18.0-py3-none-any.whl" --python 3.13
```

Choose the directory containing the PoB2 executable. For a portable copy the default XML folder is `Builds` beside the executable. If `installed.cfg` exists the default is `Documents\Path of Building (PoE2)\Builds` under your home directory.

```powershell
pob2-mcp setup --home "C:\Games\PoB2"
pob2-mcp doctor --home "C:\Games\PoB2"
```

An explicit `--home` takes precedence over `POB2_HOME` and the location saved in `%LOCALAPPDATA%\pob2-mcp\home.txt`. Interactive `setup` offers candidate directories when neither `--home` nor `POB2_HOME` is set.

For redirected Documents or a custom XML folder, use the following commands instead. `setup` includes `--builds` in the printed arguments but saves only the PoB2 location. Keep both paths in your client configuration, including when you add optional flags later. Live open also checks the directory configured in PoB.

```powershell
pob2-mcp setup --home "C:\Games\PoB2" --builds "D:\My Builds"
pob2-mcp doctor --home "C:\Games\PoB2" --builds "D:\My Builds"
```

Check that `doctor` reports your XML folder in `builds`, `buildsAvailable=true`, `nativePlatform=true` and a PoB `version` listed in `testedVersions`. Register the printed stdio configuration in your MCP client and reconnect. The following example uses the custom folder. If the client cannot find the executable, use its absolute path from `Get-Command pob2-mcp`.

```json
{
  "mcpServers": {
    "pob2": {
      "command": "pob2-mcp",
      "args": ["serve", "--home", "C:\\Games\\PoB2", "--builds", "D:\\My Builds"]
    }
  }
}
```

## Check the connection

1. Call `pob_status` first. Compare `version` (PoB) and `serverVersion` (pob2-mcp) with the installations you chose. With the default connection, expect `access="read-only"` and `liveEnabled`, `tradeEnabled` and `writable` all `false`.
2. Read `onboarding.capabilities` and `onboarding.availableTools` for this connection. Check `onboarding.issues` and `onboarding.nextSteps` if a feature is unavailable. For detached calculations, check `reports.sources`. A live snapshot needs the Live bridge and `--live`. Live reports need the Trade bridge and `--live --trade`. Reading the guide and calculating reports never submit a market search.
3. Call `pob_guide` with `{"topic":"start"}` to read the [guide](#planning-a-build-transition) and see its topics. Clients with resource support can also read `pob2://guides/gear`. `onboarding.guide` provides the URI, topics and SHA-256 digest of the starting page.
4. Call `pob_builds`. If the list is empty, check for valid PoB2 XML files directly in the folder reported by `doctor`.

Only enable optional features on request. For example, try *For the saved build I choose, show the selected skill, active configuration and elemental resistances. Leave my files untouched.*

## Choose the access level

Set `--access` in the MCP connection's `args`. Each connection gets its own tool catalog. For example, with the [Live bridge](live.md) installed, this Codex entry allows editing the current build in memory.

```toml
[mcp_servers.pob2_portable]
command = 'C:\Tools\pob2-mcp.exe'
args = ['serve', '--home', 'C:\Games\PoB2', '--live', '--access', 'edit']
```

| Build access | Tools available with `--live` |
| --- | --- |
| `read-only` (default) | Inspect saved and open builds, simulate changes and compare variants. |
| `edit` | Also use `pob_preview`, `pob_edit`, `pob_view` and `pob_undo`. Changes stay in PoB until you save them yourself. Requires `--live`. |
| `all` | Also use `pob_open`, `pob_save` and `pob_save_copy`. With `--profiles`, also use `pob_config_apply`. |

Reconnect the MCP client after changing the arguments. Check `pob_status.access`, `liveEditable` and `saveEnabled` and confirm the bridge responds under `live`. Changing access alone requires no bridge reinstall or PoB restart. The client cannot change access through a tool call.

`--allow-write` remains an alias for `--access all`. Use only one. The legacy `--profile-copies` permission works without an explicit mode and reports `access="profile-copies"`. It conflicts with explicit `read-only` and `edit`. Build access leaves optional features such as trade searches, character cache refresh and bridge recovery under their own flags.

| Server arguments | Capabilities |
| --- | --- |
| `serve` | Read saved builds, simulate changes, rank alternatives. PoB2 can stay closed. |
| `serve --access all` | Also save a new XML copy of a simulated variant. Existing files are protected. |
| `serve --live` | Also inspect the currently open build including unsaved edits. Requires the [Live bridge](live.md). |
| `serve --live --trade --access all` | Edit and save builds in PoB2 with trade search enabled. |
| `serve --live --trade` | [Price individual items](trade.md#price-items-without-a-build) or search and simulate equipment upgrades through PoB. Build edits stay disabled. |
| `serve --character` | Inspect and simulate the last character cached by PoB. No account request. |
| `serve --profiles` | Inspect, suggest and compare combat configurations in an isolated worker. |
| `serve --planner "C:\Games\BuildPlanner"` | Allow read-only comparisons against local game planner files in one absolute directory. |
| `serve --profiles --profile-copies` | Also save verified profiles to a new XML. Existing builds and the editor remain untouched. |
| `serve --live --trade --character` | Also refresh that character through PoB and use the cache as a trade baseline. |
| `serve --check-updates` | Enable a manual version check against the official GitHub release and master manifest. |

Write tools are absent from the default catalog. Enable them only for a trusted client. Use your client's approval controls for individual changes.

## Planning a build transition

The [gear review skill](../skills/pob2-gear/SKILL.md) is bundled in the wheel. Read it with `pob_guide` even with Live and Trade disabled. Choose a topic from `pob_status.onboarding.guide.topics` and pass it as `topic` or read `pob2://guides/gear/{topic}` in a client that supports MCP resources.

Local skill installation is optional. Copy the entire [pob2-gear directory](../skills/pob2-gear), including `references`, into your client's skills folder. If you have only the installed wheel, copy the contents of `pob2_mcp/gear_guide` into a folder named `pob2-gear` there. Review local changes before updating a copy. The server never installs or overwrites client skills.

The guide starts with the target build and its required mechanics. It compares the target tree on the player's equipment with the current character, then tests complete, playable stages. Each stage includes the cost of dependencies, remaining budget, trade-offs and what to save for. A market search still requires a player request. A suggested workflow does not change MCP permissions.
