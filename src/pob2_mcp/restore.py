"""Opt-in local recovery of an explicitly installed bridge after a stock replacement."""

import threading
import time
import xml.etree.ElementTree as ET
from hashlib import sha1

from .files import sha
from .runtime import VERSION
from .updates import manifest, version_tuple

# Verified against the supported PoB2 distribution. Lua files are normalized to LF.
# No downloaded manifest can authorize a different loader, DLL or bridge interface.
CORE = {
    "lua51.dll": "b11ad41b03d7aabe379fc38c1a490cfc53d7ab7d4d99c5bfadbbb27c09883e29",
    "lua/dkjson.lua": "d6ea5c4d576e42f7ae87fe0339707e4c5b73222e3f9890eaa4edcd6f4b8783b6",
    "Launch.lua": "e0244408bdf6b3bb33f0e3c9e3822df48a3cd08a70c48966b22be3a759ad37cd",
    "Modules/Main.lua": "7ee33ef0aa97aedf5a953641ce29622abefe94f9329a4392c8b8d2e61cabe5e5",
    "Modules/Build.lua": "7497fa6b7f3b70319ba787cdb9c73424a28be0ba1290bad261763d4fd425c1e6",
    "Classes/ImportTab.lua": "3321519dbea45fce75b49ed208361a2993e70ec57176e411db0367d563cc3b7f",
    "Data/QuestRewards.lua": "66429f8ef76747aecf0a449dc898fc749a499f066711b08a4e5cd7a6690b35af",
}
TRADE = {
    "Classes/TradeQuery.lua": "9350024431c5460883f7c261cf587d778aeca41d37b3b642d411d02765a90281",
    "Classes/TradeQueryRequests.lua": "ccacb6c1d3d0c71a5e4b114d6619da48973a751688075c99170b729b7bfccd9f",
    "Classes/TradeQueryRateLimiter.lua": "ad7a3053821a503829f1349fa7398f0e21c2cb17a5a6ef9b65b8100be0cd5d51",
    "Classes/TradeQueryGenerator.lua": "563ca8f3c33697acb8a438594ccaefc929c486fbb94836b074216892858da764",
}


def verify_installation(runtime, trade):
    version, files = manifest((runtime.home / "manifest.xml").read_bytes())
    current, tested = version_tuple(version), version_tuple(VERSION)
    if current[:2] != tested[:2] or current < tested:
        raise ValueError(f"Unsupported PoB2 version {version}.")
    expected = "installed-trade" if trade else "installed"
    if runtime.receipt.read_text(encoding="ascii") != expected:
        raise ValueError("Live installation mode does not match the server flags.")
    state = runtime.state()
    if state not in ("original", expected):
        raise ValueError(f"Unexpected bridge state: {state}.")
    stock = runtime.backup.read_bytes()
    if state == "original" and runtime.main.read_bytes() != stock:
        raise ValueError("Stock module differs from the original backup.")
    for name, digest in (CORE | (TRADE if trade else {})).items():
        path = runtime.home / name
        if path.resolve() != path or not path.is_file():
            raise ValueError(f"Missing or linked module: {name}.")
        data = stock if path == runtime.main else path.read_bytes()
        hashes = {sha1(data).hexdigest()}
        if name.endswith(".lua"):
            data = data.replace(b"\r\n", b"\n")
            hashes.update((sha1(data).hexdigest(), sha1(data.replace(b"\n", b"\r\n")).hexdigest()))
        if files.get(name) not in hashes or sha(data) != digest:
            raise ValueError(f"Compatibility check failed for {name}.")
    return version, state


class Recovery:
    """Watch only while the opted-in stdio server runs. Never start, close or update PoB."""

    def __init__(self, runtime, trade):
        self.runtime = runtime
        self.trade = trade
        self.last = None
        self.paths = [
            runtime.home / name for name in ("manifest.xml", *CORE, *(TRADE if trade else {}))
        ] + [runtime.backup, runtime.receipt]

    def signature(self):
        def metadata(path):
            try:
                info = path.stat()
                return info.st_mtime_ns, info.st_size
            except FileNotFoundError:
                return None

        return tuple(metadata(p) for p in self.paths)

    def check(self):
        rt = self.runtime
        try:
            now = self.signature()
            if now == self.last:
                return
            self.last = now
            rt.compatible_version = None
            rt.recovery = {"state": "checking"}
            rt.version, _ = manifest((rt.home / "manifest.xml").read_bytes())
            if not rt.receipt.is_file():
                rt.recovery = {"state": "not_installed"}
                return
            version, state = verify_installation(rt, self.trade)
            rt.version = version
            rt.compatible_version = version
            if version != VERSION or state == "original":
                probe = rt.worker({"name": "Compatibility"})
                if not probe.get("hero") or not probe.get("stats", {}).get("Life"):
                    raise ValueError("Headless PoB smoke test failed.")
            if state == "original":
                # Require stable input files before loading native code and before committing.
                def stable():
                    if self.signature() != now or verify_installation(rt, self.trade) != (
                        version,
                        state,
                    ):
                        raise ValueError("Installation changed during recovery.")

                stable()
                rt.install(trade=self.trade, before_write=stable)
                self.last = self.signature()
                rt.recovery = {"state": "restored", "restartIfAlreadyRunning": True}
            else:
                rt.recovery = {"state": "verified"}
        except (OSError, ValueError, RuntimeError, AttributeError, KeyError, ET.ParseError) as exc:
            rt.compatible_version = None
            rt.recovery = {"state": "blocked", "reason": str(exc)}

    def start(self):
        self.check()

        def watch():
            while True:
                time.sleep(10)
                self.check()

        threading.Thread(target=watch, name="pob2-bridge-recovery", daemon=True).start()
