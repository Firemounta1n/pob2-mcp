# Changelog

This log follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Dates refer to [published builds of the fork](https://github.com/Firemounta1n/pob2-mcp/releases).
Development builds are grouped under the first release that shipped them.
See [Upgrading](docs/upgrading.md) for client and bridge changes.

## Unreleased

## [0.17.2](https://github.com/Firemounta1n/pob2-mcp/releases/tag/v0.17.2) - 2026-12-29

### Fixed

- [Equipment offer links](docs/trade.md) now add matching explicit rolls even when the last one appears after the sixth filter. A Gold Ring with 19% and 16% explicit rarity uses 35% for that filter and keeps its implicit rarity separate.
- Jewel links use the jewel-specific trade filter when available. This fixes mana recovery on kill for a Sapphire while keeping the ring filter unchanged. Both fixes come from [upstream](https://github.com/nazarovsa/pob2-mcp/commit/3aafae3952a190dc480ea86a33c6fdf97f13ed68).

[Compare with 0.17.1](https://github.com/Firemounta1n/pob2-mcp/compare/v0.17.1...v0.17.2)

## [0.17.1](https://github.com/Firemounta1n/pob2-mcp/releases/tag/v0.17.1) - 2026-12-28

### Changed

- Broad build reviews now [compare the same ascendancy on poe.ninja](skills/pob2-gear/references/build-analysis.md). The guide separates common builds, DPS leaders and affordable peers, then checks the full cost of switching on the player's own build. Offline reviews still work.
- Split installation, examples, tool permissions and upgrade instructions into a [documentation index](docs/README.md).
- Moved bundled Lua files to `pob2_mcp/lua/`. Existing Live and Trade installations need no bridge change for this move.

### Fixed

- Source archives now include the documentation and the Lua fixture required by the native test suite.
- The [tool reference](docs/tools.md) distinguishes default tools from optional commands, including trade rechecks and saving a copy.

[Compare with 0.17.0](https://github.com/Firemounta1n/pob2-mcp/compare/v0.17.0...v0.17.1)

## [0.17.0](https://github.com/Firemounta1n/pob2-mcp/releases/tag/v0.17.0) - 2026-12-27

### Added

- `pob_analyze_gear` reviews equipped items, affix tiers, free placements and potential searches locally.
- `pob_trade_items`, `pob_trade_items_search` and `pob_trade_items_review` price standalone items without a build. This includes the 0.16.0 development work.

### Changed

- Budget reports compare paid changes against the best feasible free placement and show gains per goal, missing coverage and search limits.
- Trade users coming from 0.15.0 need to [refresh the bridge](docs/upgrading.md#trade-bridge). The 0.16.0 Trade bridge is compatible.

[Compare with 0.15.0](https://github.com/Firemounta1n/pob2-mcp/compare/v0.15.0...v0.17.0) · [Upstream PR #6](https://github.com/nazarovsa/pob2-mcp/pull/6)

## [0.15.0](https://github.com/Firemounta1n/pob2-mcp/releases/tag/v0.15.0) - 2026-12-27

### Added

- `pob_guide` provides a budget workflow, one example per tool and a stateless progress review.
- `after_equipping` lets reports test a proposed loadout before saving. Budget results include the winning actions and the gain over free changes.

[Compare with 0.14.0](https://github.com/Firemounta1n/pob2-mcp/compare/v0.14.0...v0.15.0) · [Upstream PR #5](https://github.com/nazarovsa/pob2-mcp/pull/5)

## [0.14.0](https://github.com/Firemounta1n/pob2-mcp/releases/tag/v0.14.0) - 2026-12-26

### Changed

- **Breaking change for trade clients.** Pass the resolved `build` and `context_id` to both planners, then the matching `context_id` with `plan_id` when submitting. [Regenerate existing plans](docs/upgrading.md#trade-client-migration).

### Added

- `pob_context` identifies the selected build, skill, weapon set, combat configuration and constraints.
- Added comparisons for passive routes, supports, jewels, gear, rotations and mixed purchases across budget tiers. This release groups the 0.4.0 through 0.13.0 development builds.
- Added a local trade catalog, ranking of cached offers and rechecks for shortlisted items.

[Compare with 0.3.2](https://github.com/Firemounta1n/pob2-mcp/compare/v0.3.2...v0.14.0) · [Upstream PR #4](https://github.com/nazarovsa/pob2-mcp/pull/4)

## [0.3.2](https://github.com/Firemounta1n/pob2-mcp/releases/tag/v0.3.2) - 2026-12-25

### Added

- Added PoB2 0.28.1 support, verified bridge recovery, access levels per connection and the bundled gear review guide.

### Changed

- Equipment searches default to ten pages per slot. Set `pages` explicitly for a smaller search.

[Compare with 0.3.0](https://github.com/Firemounta1n/pob2-mcp/compare/v0.3.0...v0.3.2) · [Upstream PR #3](https://github.com/nazarovsa/pob2-mcp/pull/3)

## [0.3.0](https://github.com/Firemounta1n/pob2-mcp/releases/tag/v0.3.0) - 2026-12-21

### Added

- Added PoB2 0.27.0 support alongside 0.26.0. Character imports use native quest nodes where available.
- `pob_status` reports the MCP version. Saved calculations warn about legacy campaign settings with missing quest nodes.

[Upstream PR #2](https://github.com/nazarovsa/pob2-mcp/pull/2)
