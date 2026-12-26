"""Local TradeSiteStats lookup. Read data as text, never load or regenerate Lua."""

import asyncio
import re
from collections import Counter, defaultdict
from hashlib import sha1
from typing import Annotated, Any

from pydantic import Field

from .analysis import Limit, Offset
from .files import sha
from .runtime import SUPPORTED_VERSIONS
from .updates import manifest

STATS = "Data/TradeSiteStats.lua"
HELPERS = "Classes/TradeHelpers.lua"
MODS = "Data/QueryMods.lua"
# getTradeCategory is executable code. Only extract literals from this reviewed revision.
HELPERS_SHA256 = "d41c2d43c81a4ff20326c8b1191792f32ac9a5f7f59554c312e7d61eef588d22"
IDENTIFIER = r"[a-z_]{1,32}\.[a-zA-Z0-9_.]{1,100}(?:\|[0-9]{1,16})?"
ENTRY = re.compile(
    r'\t\t\t\{\n\t{4}\["id"\] = "(' + IDENTIFIER + r')",\n'
    r'\t{4}\["text"\] = "([^"\\\x00-\x1f]{1,512})",\n'
    r'\t{4}\["type"\] = "([a-z_]{1,32})",\n\t\t\t\},\n'
)
GROUP = re.compile(
    r'\t\{\n\t\t\["entries"\] = \{\n\t\t\},\n'
    r'\t\t\["id"\] = "[a-z_]+",\n\t\t\["label"\] = "[\w ]+",\n\t\},\n'
)


def _read(home, name):
    path = home / name
    if path.resolve() != path or not path.is_file():
        raise ValueError(f"Missing or linked PoB file: {name}.")
    with path.open("rb") as stream:
        body = stream.read(8_000_001)
    if len(body) > 8_000_000:
        raise ValueError(f"Oversized PoB file: {name}.")
    return body


def _verified(home, files, name):
    data = _read(home, name).replace(b"\r\n", b"\n")
    if files.get(name) not in (sha1(data).hexdigest(), sha1(data.replace(b"\n", b"\r\n")).hexdigest()):
        raise ValueError(f"PoB manifest mismatch: {name}.")
    return data


def _table(data):
    header, _, body = data.decode("utf-8-sig").partition("return {\n")
    unexpected = any(line and not line.startswith("--") for line in header.splitlines())
    if unexpected or not body.endswith("}\n"):
        raise ValueError("Unrecognised PoB trade data format.")
    return body[:-2]


def _entries(data):
    body = _table(data)
    entries = ENTRY.findall(body)
    skeleton = ENTRY.sub("", body)
    if not entries or not GROUP.match(skeleton) or GROUP.sub("", skeleton):
        raise ValueError("Unrecognised TradeSiteStats format. Cannot provide reliable trade IDs.")
    return entries


def _categories(helpers):
    if sha(helpers) != HELPERS_SHA256:
        raise ValueError("Unverified TradeHelpers revision. Category hints unavailable.")
    body = helpers.decode().split("function M.getTradeCategory(slotName, item)", 1)[1].split("\nend")[0]
    labels = defaultdict(set)
    pair = r'then return "([a-z0-9_.]+)"(?:, "(\w+)")?(?: end)?$'
    for key, label in re.findall(pair, body, re.MULTILINE):
        # The Charm branch returns only the broad "flask" category.
        if label or key == "flask":
            labels[key].add(label or "Charm")
    return {key: sorted(tags) for key, tags in sorted(labels.items())}


def _hints(data, categories):
    """Join by full tradeMod.id, never by its numeric suffix or a mod name."""
    names = {label: key for key, labels in categories.items() for label in labels}
    names.update(dict.fromkeys(("AnyJewel", "BaseJewel", "RadiusJewel"), "jewel"))
    result = defaultdict(set)
    body = _table(data)
    blocks = body.split("\n\t\t},\n")[:-1]
    if not blocks or len(blocks) != body.count('\t\t\t["tradeMod"] = {\n'):
        raise ValueError("Unrecognised QueryMods format.")
    for block in blocks:
        labels, _, mod = block.partition('\t\t\t["tradeMod"] = {\n')
        match = re.match(r'\t{4}\["id"\] = "(' + IDENTIFIER + r')",\n', mod)
        if not match:
            raise ValueError("Unrecognised QueryMods trade ID.")
        for key in re.findall(r'^\t{3}\["(\w+)"\] = \{', labels, re.MULTILINE):
            if key in names:
                result[match[1]].add(names[key])
    return result


def _load(runtime):
    home = runtime.home
    version, files = manifest(_read(home, "manifest.xml"))
    if version != runtime.version or version not in SUPPORTED_VERSIONS:
        raise ValueError("Unrecognised or changed PoB version. Check pob_status.")
    data = _verified(home, files, STATS)
    entries = _entries(data)
    categories, hints, warnings = {}, {}, []
    try:
        categories = _categories(_verified(home, files, HELPERS))
        hints = _hints(_verified(home, files, MODS), categories)
    except (ValueError, OSError):
        warnings.append("Local QueryMods or TradeHelpers unavailable or unverified. No category hints.")
    return (
        entries,
        categories,
        hints,
        {
            "version": version,
            "source": STATS,
            "sha256": sha(data),
            "warnings": warnings,
        },
    )


def catalog(runtime, query=None, prefix=None, category=None, limit=10, offset=0):
    entries, categories, hints, info = _load(runtime)
    prefixes = sorted({key.split(".", 1)[0] for key, _, _ in entries})
    if prefix is not None and prefix not in prefixes:
        raise ValueError("Unknown ID prefix. Call pob_trade_catalog() for available prefixes.")
    if category is not None and category not in categories:
        raise ValueError("Unknown or unverified category. Call pob_trade_catalog() for categories.")
    info.update(
        entries=len(entries),
        prefixes=prefixes,
        categories=categories,
        note=(
            "Local snapshot only. QueryMods category matches are hints. Missing matches are unknown. "
            "numericFilter marks single numeric placeholders. Verify actual rolls on trade."
        ),
    )
    if query is None:
        return info
    needle = " ".join(query.casefold().split())
    if not needle:
        raise ValueError("Provide English text or a complete trade stat ID.")
    exact_id = re.fullmatch(IDENTIFIER, needle)
    words = needle.split()
    ids = Counter()
    texts = defaultdict(set)
    matches = []
    for key, text, kind in entries:
        source = key.split(".", 1)[0]
        if prefix and source != prefix:
            continue
        ids[key] += 1
        folded = text.casefold()
        texts[source, folded].add(key)
        if exact_id:
            if key.casefold() != needle:
                continue
        elif not all(word in folded for word in words):
            continue
        matched = category in hints.get(key, ())
        rank = (needle != folded, not matched, needle not in folded, len(text), key)
        matches.append((rank, key, text, kind, source))
    matches.sort()
    rows = []
    for _, key, text, kind, source in matches[offset : offset + limit]:
        supported = hints.get(key, ())
        warnings = []
        if "|" in key:
            warnings.append("Option ID unsupported by pob_trade_filters. Keep the full suffix.")
        elif len(key) > 100:
            warnings.append("ID too long for pob_trade_filters.")
        if text.count("#") != 1:
            warnings.append("No single numeric placeholder. Check value semantics manually.")
        if ids[key] > 1:
            warnings.append("This ID has multiple labels.")
        if len(texts[source, text.casefold()]) > 1:
            warnings.append("Multiple IDs share this prefix and text. Check the category.")
        rows.append(
            {
                "id": key,
                "text": text,
                "prefix": source,
                "type": kind,
                "categories": sorted(supported),
                "categoryMatch": True if category in supported else None,
                "numericFilter": "|" not in key and len(key) <= 100 and text.count("#") == 1,
                "warnings": warnings,
            }
        )
    total = len(matches)
    return dict(info, rows=rows, total=total, offset=offset, truncated=offset + limit < total)


def register_trade_catalog(server, runtime, read):
    @server.tool(annotations=read)
    async def pob_trade_catalog(
        query: Annotated[str, Field(min_length=1, max_length=512)] | None = None,
        prefix: Annotated[str, Field(pattern=r"^[a-z_]{1,32}$")] | None = None,
        category: Annotated[str, Field(pattern=r"^[a-z0-9_.]{1,60}$")] | None = None,
        limit: Limit = 10,
        offset: Offset = 0,
    ) -> dict[str, Any]:
        """List local PoB categories and ID prefixes, or find trade stats by English words or full ID.
        Use prefix such as explicit. Category prioritizes QueryMods matches without hiding unknowns.
        Check numericFilter, ambiguity and warnings before using IDs in pob_trade_filters.
        No Live, account, market request or Lua execution.
        """
        return await asyncio.to_thread(catalog, runtime, query, prefix, category, limit, offset)
