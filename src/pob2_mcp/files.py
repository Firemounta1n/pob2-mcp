"""File boundary for one user-selected build directory."""

import hashlib
import os
import re
import secrets
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path


def sha(body):
    return hashlib.sha256(body).hexdigest()


def atomic(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        stream.write(body)
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def build_path(name, folder):
    if (
        not isinstance(name, str)
        or not re.fullmatch(r"[\w ()+.,\-]{1,100}", name)
        or name.strip(" .") != name
        or name.lower().endswith(".xml")
        or re.match(r"^(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]) *(?:\.|$)", name, re.IGNORECASE)
    ):
        raise ValueError("Use a plain build name without a path or extension.")
    path = folder / (name + ".xml")
    if (
        folder.is_symlink()
        or folder.is_junction()
        or path.is_symlink()
        or path.resolve().parent != folder.resolve()
    ):
        raise ValueError("Linked build folders and files are unsupported.")
    return path


def verify(xml):
    if len(xml) > 16 * 1024 * 1024 or b"<!DOCTYPE" in xml.upper() or b"\x00" in xml:
        raise ValueError("Expected plain UTF-8 build XML under 16 MiB.")
    try:
        root = ET.fromstring(xml.decode("utf-8-sig"))
    except (UnicodeError, ET.ParseError) as exc:
        raise ValueError("Malformed build XML.") from exc
    if root.tag != "PathOfBuilding2" or root.find("Build") is None:
        raise ValueError("Expected a PoB2 build.")

    return root


def builds(folder):
    result = []
    for path in sorted(folder.glob("*.xml")):
        try:
            body = build_path(path.stem, folder).read_bytes()
            node = verify(body).find("Build")
            result.append(
                {
                    "name": path.stem,
                    "sha256": sha(body),
                    "level": node.get("level"),
                    "characterClass": node.get("className"),
                    "ascendancy": node.get("ascendClassName"),
                }
            )
        except (ValueError, OSError):
            continue
    return {"builds": result}


def publish(path, xml, expected=None, backups=None):
    verify(xml)
    result = {"name": path.stem, "sha256": sha(xml), "overwritten": False}
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        stream.write(xml)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        if expected is None:
            # Never replace an existing build, even if another writer raced us.
            try:
                if os.name == "nt":
                    tmp.rename(path)
                else:
                    os.link(tmp, path)
            except FileExistsError as exc:
                raise ValueError("Choose an unused name.") from exc
        else:
            before = path.read_bytes()
            if sha(before) != expected:
                raise ValueError("The file changed. Refresh pob_builds and compare versions.")
            verify(before)
            backup = (backups or path.parent / ".pob-mcp-backups") / (secrets.token_hex(16) + ".xml")
            atomic(backup, before)
            if backup.read_bytes() != before or path.read_bytes() != before:
                raise ValueError("Source or backup changed. Save cancelled.")
            tmp.replace(path)
            result.update(backup=backup.name, overwritten=True)
        if path.read_bytes() != xml:
            raise RuntimeError("Save unconfirmed. Verify the file and backup.")
        return result
    finally:
        tmp.unlink(missing_ok=True)
