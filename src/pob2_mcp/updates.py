"""Compare public PoB2 releases and inspect local update plans. Never run the updater."""

import re
from hashlib import sha1
from pathlib import Path
from xml.etree import ElementTree as ET

import httpx

REPO = "PathOfBuildingCommunity/PathOfBuilding-PoE2"
RELEASES = f"https://api.github.com/repos/{REPO}/releases/latest"
MANIFEST = f"https://raw.githubusercontent.com/{REPO}/master/manifest.xml"
WATCH = ("Classes/TradeQuery.lua", "Modules/Main.lua")


def version_tuple(text):
    if not re.fullmatch(r"\d+\.\d+\.\d+(?:\.\d+)?", text):
        raise ValueError("Unrecognised PoB2 version")
    return tuple(map(int, text.split("."))) + (0,) * (3 - text.count("."))


def manifest(raw):
    if len(raw) > 8_000_000 or b"<!DOCTYPE" in raw.upper():
        raise ValueError("Invalid manifest")
    root = ET.fromstring(raw)
    if root.tag != "PoBVersion":
        raise ValueError("Unexpected manifest root")
    number = root.find("Version").attrib["number"]
    version_tuple(number)
    return number, {f.get("name"): f.get("sha1") for f in root.findall("File")}


def matches(file, expected):
    if not expected or not file.is_file():
        return None
    content = file.read_bytes().replace(b"\r\n", b"\n")
    return expected in (sha1(content).hexdigest(), sha1(content.replace(b"\n", b"\r\n")).hexdigest())


def planned_files(home):
    paths = []
    unknown = 0
    for filename in ("opFile.txt", "opFileRuntime.txt"):
        ops = home / "Update" / filename
        if not ops.is_file():
            continue
        if ops.stat().st_size > 4_000_000:
            raise ValueError("Update plan too large")
        for line in ops.read_text(encoding="utf-8-sig").splitlines():
            if not line.strip() or line.startswith("start "):
                continue
            match = re.fullmatch(r'(?:move "[^"]+"|delete) "([^"]+)"', line)
            if not match:
                unknown += 1
                continue
            dest = Path(match.group(1))
            if not dest.is_relative_to(home) or ".." in dest.parts:
                unknown += 1
                continue
            paths.append(dest.relative_to(home).as_posix())
    return paths, unknown


def inspect_local(home):
    installed, files = manifest((home / "manifest.xml").read_bytes())
    pending, unknown = planned_files(home)
    incoming = home / "Update/manifest.xml"
    staged, targets = manifest(incoming.read_bytes()) if incoming.is_file() else (None, {})
    changed = [p for p in WATCH if matches(home / p, files.get(p)) is False]
    at_risk = [p for p in changed if p.casefold() in {v.casefold() for v in pending}]
    only_repair = bool(
        at_risk
        and installed == staged
        and not unknown
        and set(pending) <= {*at_risk, "manifest.xml"}
        and files == targets
        and all(matches(home / "Update" / p.replace("/", "{slash}"), files[p]) for p in at_risk)
    )
    return {
        "installed": installed,
        "stagedVersion": staged,
        "locallyChanged": changed,
        "pendingTargets": pending[:30],
        "pendingCount": len(pending),
        "unrecognizedOperations": unknown,
        "overwrittenExtensions": at_risk,
        "sameVersionRepair": only_repair,
        "applied": False,
    }


def check(home):
    data = inspect_local(home)
    data.update(latestRelease=None, manifestVersion=None, newerRelease=None, warnings=[])
    with httpx.Client(timeout=8.0, headers={"User-Agent": "pob2-mcp"}) as client:
        try:
            tag = client.get(RELEASES).raise_for_status().json()["tag_name"]
            latest = tag.removeprefix("v")
            data["newerRelease"] = version_tuple(latest) > version_tuple(data["installed"])
            data.update(
                latestRelease=latest, releaseUrl=f"https://github.com/{REPO}/releases/tag/{tag}"
            )
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
            data["warnings"].append("GitHub release could not be verified.")
        try:
            num, _ = manifest(client.get(MANIFEST).raise_for_status().content)
            data["manifestVersion"] = num
            if num != data["latestRelease"]:
                data["warnings"].append("Check release and manifest separately.")
        except (httpx.HTTPError, ValueError, KeyError, AttributeError, ET.ParseError):
            data["warnings"].append("Official master manifest could not be verified.")
    if data["overwrittenExtensions"]:
        data["warnings"].append("Applying the staged files would replace a modified module.")
    return data
