# Documentation

[Project home](../README.md) · [Changes by release](../CHANGELOG.md) · [Contributing](../CONTRIBUTING.md)

## Connect a client

1. [Install the server](setup.md#quick-start) or use the [assistant setup prompt](setup.md#set-up-with-ai). [Upgrading](upgrading.md) covers existing installations.
2. [Verify the connection](setup.md#check-the-connection) and choose [permissions](setup.md#choose-the-access-level). Saved builds work with the default command.
3. For an open character, choose [Live](live.md) for a snapshot or [Live and Trade](trade.md#enable-trade) for detached reports. Start with `pob_status`.

## Find a workflow

| Question | Where to start |
| --- | --- |
| What should I upgrade on a budget? | [Plan upgrades](optimization.md), then [compare free and paid options](budget.md). |
| How does my build differ from another one? | [Compare two builds](analysis.md#detached-reports) or [check a game plan](analysis.md#single-slot-reports-and-planner-comparisons). |
| Which skill, supports or passive paths work together? | [Gem and passive examples](optimization.md#compare-gems-passives-and-priced-options) and [full equipment replay](../skills/pob2-gear/references/second-pass.md). |
| Where does a bonus come from? | [Inspect modifier sources](modifiers.md), [combat settings](combat.md#combat-configurations) and [rotations](combat.md#rotation-simulator). |
| Should I move a jewel or spend points on a socket? | [Existing sockets](jewels.md) and [new paths versus passive branches](socket_paths.md). |
| What is this item worth? | [Standalone pricing](trade.md#price-items-without-a-build) with an explicit league. |
| Can I buy a better weapon or gear? | [Review equipped items](../skills/pob2-gear/references/equipment.md), [compare listings](trade.md#search-for-equipment-upgrades) and [recheck finalists](recheck.md). |
| Can I save a variation safely? | [Editing and saving](live.md#optional-live-bridge) and [change batches](analysis.md#change-batches). |

## Look up details

- [Tools and required flags](tools.md) covers every registered command. Use `pob_guide` for an example in the connected client.
- [Bundled guide](../skills/pob2-gear/SKILL.md) contains the same chapters available through MCP. [Troubleshooting](../skills/pob2-gear/references/troubleshooting.md) covers partial results and stale sources.
- [Engine coverage](engine-coverage.md) explains what PoB calculates and which inputs must come from the player.
- [Architecture](architecture.md) follows the data through Python, Lua and PoB. [Local data and scope](live.md#local-data-and-scope) covers privacy and permissions.
