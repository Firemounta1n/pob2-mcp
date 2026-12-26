"""Opt-in local recovery of an explicitly installed bridge after a stock replacement."""

import threading
import time
import xml.etree.ElementTree as ET
from hashlib import sha1

from .files import sha
from .runtime import SUPPORTED_VERSIONS
from .updates import manifest, version_tuple

# Verified against the supported PoB2 distribution. Lua files are normalized to LF.
# No downloaded manifest can authorize a different loader, DLL or bridge interface.
COMMON = {
    "lua51.dll": "b11ad41b03d7aabe379fc38c1a490cfc53d7ab7d4d99c5bfadbbb27c09883e29",
    "lua/dkjson.lua": "d6ea5c4d576e42f7ae87fe0339707e4c5b73222e3f9890eaa4edcd6f4b8783b6",
    "Launch.lua": "e0244408bdf6b3bb33f0e3c9e3822df48a3cd08a70c48966b22be3a759ad37cd",
    "Modules/Main.lua": "7ee33ef0aa97aedf5a953641ce29622abefe94f9329a4392c8b8d2e61cabe5e5",
}
CORE_026 = COMMON | {
    "Modules/Build.lua": "7497fa6b7f3b70319ba787cdb9c73424a28be0ba1290bad261763d4fd425c1e6",
    "Classes/ImportTab.lua": "3321519dbea45fce75b49ed208361a2993e70ec57176e411db0367d563cc3b7f",
    "Data/QuestRewards.lua": "66429f8ef76747aecf0a449dc898fc749a499f066711b08a4e5cd7a6690b35af",
}
CORE_027 = COMMON | {
    "Modules/Build.lua": "f8e52f4b1528f84e144ce3fd49200319c7ea147ebf43b3e866de11b51afc63fa",
    "Classes/ImportTab.lua": "e75462200ced8d9995f4025677b1f7d6041d8476e3d83feceafe223184d39b60",
    "TreeData/1_0/tree.lua": "3fa51abb7bd023dfe6575b714bdd5fa0fbb215ed89b4597a571cbe214d8411b0",
}
CORE_028 = COMMON | {
    "Modules/Build.lua": "fe6dc66a5c12c27933db158d15b1efaff4b467fb13754e1838ea930bb0795919",
    "Classes/ImportTab.lua": "989b561dfc7374dba16c49eac3de04d16d90e082060597a84d63bd91f27779e2",
    "TreeData/1_0/tree.lua": "c03a9d305b8113aec2664d7072e75185a91288abf1f72e0dadb0c561f1f9066e",
}
TRADE_COMMON = {
    "Classes/TradeQueryRequests.lua": "ccacb6c1d3d0c71a5e4b114d6619da48973a751688075c99170b729b7bfccd9f",
    "Classes/TradeQueryRateLimiter.lua": "ad7a3053821a503829f1349fa7398f0e21c2cb17a5a6ef9b65b8100be0cd5d51",
}
TRADE_026 = TRADE_COMMON | {
    "Classes/TradeQuery.lua": "9350024431c5460883f7c261cf587d778aeca41d37b3b642d411d02765a90281",
    "Classes/TradeQueryGenerator.lua": "563ca8f3c33697acb8a438594ccaefc929c486fbb94836b074216892858da764",
}
TRADE_027 = TRADE_COMMON | {
    "Classes/TradeQuery.lua": "85d230075cc6d7f9342086c71d29504bec3a863beab4f641b04c2a3a0ce5d44d",
    "Classes/TradeQueryGenerator.lua": "cd2e7ce9670abc9593bc700e9925cbb28e248e8157c361f5c6f3529e857d6056",
}
TRADE_028 = TRADE_COMMON | {
    "Classes/TradeQuery.lua": "b75b610e6a615a831e35d2a8628d2496455927d770e9b81345c6084584696443",
    "Classes/TradeQueryGenerator.lua": "ebebed49ccf23ca2acef1d3d58f7ddfe9bbc067c3d5bdce70150362500669640",
}
PINS = {
    (0, 26): (CORE_026, TRADE_026),
    (0, 27): (CORE_027, TRADE_027),
    (0, 28): (CORE_028, TRADE_028),
}


def pinned_files(version, trade):
    pair = PINS.get(version_tuple(version)[:2])
    if pair is None:
        raise ValueError(f"Unsupported PoB2 version {version}.")
    core, market = pair
    return core | market if trade else core


def verify_installation(runtime, trade):
    version, files = manifest((runtime.home / "manifest.xml").read_bytes())
    pins = pinned_files(version, trade)
    expected = "installed-trade" if trade else "installed"
    if runtime.receipt.read_text(encoding="ascii") != expected:
        raise ValueError("Live installation mode does not match the server flags.")
    state = runtime.state()
    if state not in ("original", expected):
        raise ValueError(f"Unexpected bridge state: {state}.")
    stock = runtime.backup.read_bytes()
    if state == "original" and runtime.main.read_bytes() != stock:
        raise ValueError("Stock module differs from the original backup.")
    for name, digest in pins.items():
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
        # A running watcher can see the updater switch between supported releases.
        names = {name for v in SUPPORTED_VERSIONS for name in pinned_files(v, trade)}
        self.paths = [runtime.home / name for name in ("manifest.xml", *sorted(names))]
        self.paths.extend((runtime.backup, runtime.receipt))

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
            if version not in SUPPORTED_VERSIONS or state == "original":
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
