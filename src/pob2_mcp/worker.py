"""Short-lived process hosting the installed Windows Lua library. No MCP transport here."""

import ctypes as ct
import json
import os
import sys
from pathlib import Path


def run(program, data):
    ptr, size, string, integer = ct.c_void_p, ct.c_size_t, ct.c_char_p, ct.c_int
    lib = ct.CDLL(str(Path.cwd() / "lua51.dll"))

    def bind(name, result, *args):
        method = getattr(lib, name)
        method.argtypes, method.restype = args, result
        return method

    state = bind("luaL_newstate", ptr)()
    if not state:
        raise MemoryError()
    try:
        bind("luaL_openlibs", None, ptr)(state)
        bind("lua_pushlstring", None, ptr, string, size)(state, data, len(data))
        bind("lua_setfield", None, ptr, integer, string)(state, -10002, b"INPUT_JSON")
        load = bind("luaL_loadbuffer", integer, ptr, string, size, string)
        call = bind("lua_pcall", integer, ptr, integer, integer, integer)
        if load(state, program, len(program), b"@pob2-mcp") or call(state, 0, 1, 0):
            raise RuntimeError("PoB could not evaluate this request.")
        length = size()
        value = bind("lua_tolstring", ptr, ptr, integer, ct.POINTER(size))(state, -1, ct.byref(length))
        if not value:
            raise RuntimeError("No result from PoB.")
        return ct.string_at(value, length.value)
    finally:
        bind("lua_close", None, ptr)(state)


if __name__ == "__main__":
    root = Path(__file__).parent
    request = json.load(sys.stdin)
    if request.get("compile"):
        code = b'package.path="lua/?.lua;"..package.path;assert(loadstring(require("dkjson").decode(INPUT_JSON).compile));return "true"'
    else:
        code = b"\n".join(
            (root / (part + ".lua")).read_bytes()
            for part in (
                "boot",
                "snapshot",
                "control",
                "mechanics",
                "measure_mechanics",
                "profiles",
                "market_eval",
                "weapon_points",
                "weapon_apply",
                "power",
                "weapon_scan",
                "compare_builds",
                "anoints",
                "planner",
                "links",
                "supports",
                "runes",
                "contributions",
                "uniques",
                "plan_check",
                "mod_sources",
                "analysis",
                "trade_setup",
                "jewels",
                "budget",
                "offline",
            )
        )
    with os.add_dll_directory(str(Path.cwd())):
        sys.stdout.buffer.write(run(code, json.dumps(request, ensure_ascii=False).encode()))
