"""Version-gated local runtime, headless subprocess and optional file bridge."""

import errno
import json
import os
import secrets
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from .files import atomic, build_path, publish, sha, verify
from .rewards import legacy_quest_config, native_quests
from .worker import LUA_DIR

PACKAGE = Path(__file__).parent
VERSION = "0.28.1"
SUPPORTED_VERSIONS = ("0.26.0", "0.27.0", VERSION)
# These releases ship the same Main.lua in portable (CRLF) and updater (LF) form.
ORIGINALS = {
    "1d1cd5dcb767bd2fef78dfdb908183a787ec80a98fe732b344fccf2ecfc514af",
    "7ee33ef0aa97aedf5a953641ce29622abefe94f9329a4392c8b8d2e61cabe5e5",
}
PREVIOUS = {
    # 0.15.0 before build-independent item searches, both line endings.
    "866cb2a725dfcd2ce5a923a32fa53067e174664fe2b1a54ba1289240c5624f91",
    "785834ed6b4b4aee0ecbeaab6b808b5ffc5177a26fd8c5d69e8d4ce536b6097f",
    "bddb638699c4ef523e616341ca5011ad89717e247564ac060329890072611801",
    "72f4b87d782ddec09b93dd20884a4b38a0eb4ac291f3cb94d551d03f5accaa0f",
    # Character refresh bridge before configurable fetch pages.
    "df0de948534e0bfc8876153e5d795e99de9582c1679009be50cbd033b08d1968",
    "7cfc4b5d55ce3d2f70a257799c53f5f07acf012d7979467a345444ba9fd16863",
    "f456714479b82155b4290a34e77193e89ebf36a90f85e8ba6c250c7d69913371",
    "2a37ad24025903b5e70572a6673e001c6c1349c21421c16a3b7b87c9035cb615",
    # 0.2.1, with and without Trade, for both stock line endings.
    "be95ae8addebe53f994a5c7ae1f263ccca2e286919ff082d1fba74f754a6f27f",
    "f319694d5f05ab02cde04136f694820745ec274a3be501b5354d1b922c9a807b",
    "e388fec6f892e7739126b738d70995907245ec8531b5b5ff56cb5b0dc0608870",
    "8a2cc07a875f40db4e26e2ee7df099d6ba19e6cddcc69f76093180b7935840ed",
    "d8670f370195b0db212656cd076dc4b907c2361b370354dcf4bfe53cd1db61e8",
    # 0.2.0 without / with Trader, for both stock line endings.
    "8e92a8a28754e13904163e1f9e522a7b5dc6f1d5611e428795f02fb9cd3308e9",
    "ece4b83ed599e8e9cfcac7e1084b335d57681c9cde058d7b63996ef2abb5227e",
    "b9377f1bf05a24f36a3a3785fdd0b7f7c5ef59dc2950099665b9700c7b79a9f2",
    "4584bcccc707fb3afeab0d6c7a2312fd66835667ae96922870db803934fc7990",
}


def patch(source, trade=False):
    frame = b"function main:OnFrame()"
    call = b'self:CallMode("OnFrame", self.inputEvents, self.viewPort)'
    if sha(source) not in ORIGINALS or source.count(frame) != 1 or source.count(call) != 1:
        raise ValueError("Unrecognized Main.lua. Refusing to modify it.")
    extra = (LUA_DIR / "market.lua").read_bytes() if trade else b"local market=nil"
    code = b"\n".join(
        [(LUA_DIR / "snapshot.lua").read_bytes(), extra, (LUA_DIR / "control.lua").read_bytes()]
    )
    code += b"\n"
    hook = b"\n\tif heroNative then pcall(heroPoll, self) end"
    return source.replace(frame, code + frame).replace(call, call + hook)


class Runtime:
    def __init__(self, home, builds=None):
        self.home = Path(home).resolve()
        if builds is None and (self.home / "installed.cfg").is_file():
            builds = Path.home() / "Documents" / "Path of Building (PoE2)" / "Builds"
        self.builds = Path(builds).absolute() if builds is not None else self.home / "Builds"
        if self.builds.is_symlink() or self.builds.is_junction():
            raise ValueError("Linked build directories are unsupported.")
        self.main = self.home / "Modules/Main.lua"
        self.root = self.home / "PobMcp"
        self.bridge = self.root / "bridge"
        self.backup = self.root / "Main.original.lua"
        self.receipt = self.root / "installed-mode"
        self.recovery = None
        self.compatible_version = None
        self.version = ET.parse(self.home / "manifest.xml").find("Version").attrib["number"]

    def state(self):
        current = self.main.read_bytes()
        if sha(current) in ORIGINALS:
            return "original"
        if self.backup.is_file():
            original = self.backup.read_bytes()
            if sha(original) in ORIGINALS:
                if sha(current) in PREVIOUS:
                    return "previous"
                if patch(original) == current:
                    return "installed"
                if patch(original, True) == current:
                    return "installed-trade"
        return "modified"

    def install(self, remove=False, trade=False, *, before_write=None):
        for p in (self.main, self.main.parent, self.root, self.bridge, self.backup, self.receipt):
            if p.is_symlink() or p.is_junction():
                raise ValueError("Linked installation files are unsupported.")
        current = self.main.read_bytes()
        state = self.state()
        if state == "modified":
            raise ValueError("Main.lua differs from both stock and our patch. No changes made.")
        if remove:
            self.receipt.unlink(missing_ok=True)
            if state == "original":
                return state
            new = self.backup.read_bytes()
            if sha(new) not in ORIGINALS:
                raise ValueError("Cannot verify the original.")
        else:
            if state == ("installed-trade" if trade else "installed"):
                if not before_write:
                    atomic(self.receipt, state.encode("ascii"))
                return state
            stock = current if state == "original" else self.backup.read_bytes()
            new = patch(stock, trade)
            self.worker({"compile": new.decode()})
            if not self.backup.exists():
                atomic(self.backup, stock)
            if self.backup.read_bytes() != stock:
                raise ValueError("Existing backup differs from stock Main.lua.")
            self.bridge.mkdir(parents=True, exist_ok=True)
        if before_write:
            before_write()
        if self.main.read_bytes() != current:
            raise ValueError("Main.lua changed during setup.")
        atomic(self.main, new)
        if self.main.read_bytes() != new:
            raise RuntimeError("Could not verify the installed file.")
        installed = self.state()
        if not remove and not before_write:
            atomic(self.receipt, installed.encode("ascii"))
        return installed

    def supported(self):
        if self.recovery is not None and self.recovery["state"] != "not_installed":
            return self.compatible_version == self.version
        return self.version in SUPPORTED_VERSIONS

    def worker(self, payload, *, timeout=100):
        if not self.supported() or os.name != "nt" or sys.maxsize < 2**32:
            versions = " or ".join(SUPPORTED_VERSIONS)
            raise RuntimeError(f"Native calculations require 64-bit Windows and PoB2 {versions}.")
        try:
            proc = subprocess.run(
                [sys.executable, "-I", "-X", "utf8", str(PACKAGE / "worker.py")],
                cwd=self.home,
                input=json.dumps(payload, allow_nan=False).encode(),
                capture_output=True,
                check=False,
                creationflags=subprocess.CREATE_NO_WINDOW,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired as exc:
            raise TimeoutError(f"Calculation exceeded {timeout:g} seconds.") from exc
        if proc.returncode:
            raise ValueError("PoB rejected the calculation. Check the build and runtime version.")
        return json.loads(proc.stdout)

    def evaluate(self, name, expected=None, **params):
        body = build_path(name, self.builds).read_bytes()
        root = verify(body)
        digest = sha(body)
        if expected is not None and digest != expected:
            raise ValueError("Source changed. Refresh pob_builds.")
        result = self.worker(dict(name=name, xml=body.decode("utf-8-sig"), **params))
        if "error" in result:
            raise ValueError(result["error"])
        if native_quests(self.version) and legacy_quest_config(root):
            result["questWarning"] = (
                "Legacy quest settings found without quest nodes on the active tree. "
                "Check campaign rewards in PoB before relying on these totals."
            )
        return dict(result, source="saved", sha256=digest)

    def live(self, command=None, timeout=None):
        if not self.supported() or self.state() not in ("installed", "installed-trade"):
            raise ValueError("Live bridge unavailable. Check pob_status and restart PoB after setup.")
        import msvcrt

        timeout = timeout or (8 if command else 3)
        with (self.bridge / "lock").open("a+b") as lock:
            # A concurrent snapshot can own the mailbox for one or two frames.
            # Wait before publishing a ticket, never replay a submitted command.
            lock_deadline = time.monotonic() + min(timeout, 2.0)
            while True:
                try:
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError as exc:
                    if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                        raise
                    if time.monotonic() >= lock_deadline:
                        raise RuntimeError("Another client is using the bridge.") from exc
                    time.sleep(0.04)
            nonce = secrets.token_hex(16)
            request, response = self.bridge / "read", self.bridge / (nonce + ".json")
            ticket = f"{nonce}:{int(time.time() + timeout)}".encode()
            if command is not None:
                ticket += json.dumps(command, allow_nan=False, ensure_ascii=False).encode()
            if len(ticket) > 131072:
                raise ValueError("Command too large. Split the changes.")
            try:
                atomic(request, ticket)
                deadline = time.monotonic() + timeout
                while time.monotonic() < deadline:
                    if response.exists():
                        data = json.loads(response.read_bytes())
                        if "error" in data:
                            raise ValueError(f"{data['error']}. Check live state before continuing.")
                        return data
                    time.sleep(0.04)
                raise TimeoutError("No confirmation from PoB. Check live state. Do not retry writes.")
            finally:
                request.unlink(missing_ok=True)
                response.unlink(missing_ok=True)

    def save_live(self, token, name, overwrite_sha256=None):
        path = build_path(name, self.builds)
        if overwrite_sha256 is None and path.exists():
            raise ValueError("Choose an unused copy name.")
        export = self.live({"mode": "save", "token": token})
        if overwrite_sha256 is not None and (
            not export.get("file") or (self.home / export["file"]).resolve() != path.resolve()
        ):
            raise ValueError("Only the current live file can be overwritten.")
        result = publish(path, export["xml"].encode(), overwrite_sha256, self.root / "backups")
        result["liveMarkedSaved"] = False
        if overwrite_sha256:
            try:
                ack = self.live({"mode": "saved", "token": token, "ticket": export["ticket"]})
                result["liveMarkedSaved"] = not ack["hero"]["unsaved"]
            except (ValueError, KeyError, RuntimeError, OSError):
                result["warning"] = "File saved. Check live state before further commands."
        return result
