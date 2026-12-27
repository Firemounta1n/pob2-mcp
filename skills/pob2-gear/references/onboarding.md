# First connection

Use `pob_status` before calling optional tools. Inspect `onboarding.issues`, `nextSteps`, `capabilities`, `reports.sources`, permissions and the actual tool list. The server ships its guide as `pob2://guides/gear`. Read the index with `pob_guide()` or any chapter with the file stem. A fresh client may only have saved builds. Do not edit the player's configuration as a side effect of a build review.

| Source | How to locate it | What identifies the revision |
|---|---|---|
| Saved XML | `pob_builds` then `pob_snapshot` with source saved and its exact name | name and sha256 |
| Open editor | inspect `live` in status, then `pob_snapshot` with source live | current live.token |
| Local character cache | `pob_character` with --character | returned sha256 and selected group |
| Reference export | `pob_compare_builds` target.code | complete PoB clipboard code, usable as target |
| Game planner | `pob_planners` and `pob_compare_planner` with --planner | file name and digest, limited to supported sections |

The live snapshot requires --live and an installed bridge. Detached live calculations also need --trade and the trade-enabled bridge. A ready connection does not authorize an external request. Campaign imports, XML and unsaved skill edits can differ. If the wrong hero is open, keep the requested saved review offline.

A raw TXT export is a comparison target. To use it as the primary source in 0.15, work on an authorized isolated XML copy in an explicit --builds folder, or use a corresponding saved XML supplied by the player. Never overwrite a build. A copied XML still cannot anchor native trade. If the client cannot set up a temporary source, report what is missing.

- Distinguish a saved XML, the open editor and the local character cache. Never silently switch sources. Use `pob_builds` and `pob_snapshot` for saved builds, or `pob_snapshot` with source `live` for unsaved changes.
- For an imported character, start with `pob_character` and inspect the timestamp, league, level and skills. Select an enabled group by number if a name is ambiguous. Use the same hash for changes. Only request `pob_character_refresh` when the player wants a fresh account import. Confirm completion in `pob_status` before reading the cache again.
- Inspect `questRewards` on character imports. Check unresolved choices before trusting resource or resistance totals. On 0.27.0 and 0.28.1 inspect the native quest nodes and heed `questWarning` for older saved builds. Never duplicate tree rewards with custom modifiers. PoB2 0.26.0 still labels two Act 5 rewards as Interludes.

For a refresh, verify the open editor is bound to the intended character. Call once with its latest token. Match the request ID and completed state before rereading the cache. Keep the editor's manual changes separate. Stop on failure or a mismatched character.

The first response from `pob_status` also points to `pob_guide(topic="optimize")` and the per-tool lookup. The server ships these in the wheel. `pob_guide(tool="pob_test_changes")` returns the shape of one request and the result fields to inspect. `registered` only indicates that the connection exposes the command. Do not enable extra access just to run an example. See the [editor chapter](edits.md) for actions requiring approval.

## Example

Saved character, read only. Select the actual file returned by the listing.

Replace all example identifiers, groups, names, conditions and costs. These arguments never authorize a request. Each entry pairs a tool name with its arguments.

```json
[
  {"tool":"pob_status","arguments":{}},
  {"tool":"pob_builds","arguments":{}},
  {"tool":"pob_snapshot","arguments":{"source":"saved","name":"Example","section":"skills"}}
]
```
