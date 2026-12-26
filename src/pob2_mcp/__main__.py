"""CLI for local installation selection and explicit Live bridge management."""

import argparse
import json
import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from . import Access
from .files import atomic
from .runtime import SUPPORTED_VERSIONS, VERSION, Runtime


def discover():
    # Only setup may suggest a location. Never execute a DLL from the client's working directory.
    roots = [Path.home() / "Downloads", Path.home() / "Documents"]
    roots.extend(
        Path(os.environ[k]) for k in ("ProgramFiles", "LOCALAPPDATA", "APPDATA") if k in os.environ
    )
    return [
        p.resolve()
        for r in roots
        for pattern in ("Path*Building*", "PoB2*")
        for p in r.glob(pattern)
        if (p / "Modules/Main.lua").is_file() and (p / "lua51.dll").is_file()
    ]


def main():
    parser = argparse.ArgumentParser(prog="pob2-mcp")
    parser.add_argument(
        "command",
        nargs="?",
        choices=("serve", "setup", "doctor", "install-live", "remove-live"),
        default="serve",
    )
    parser.add_argument("--home", type=Path, help="Trusted PoB2 installation directory")
    parser.add_argument(
        "--builds", type=Path, help="Explicit XML directory, including redirected Documents"
    )
    parser.add_argument("--character", action="store_true", help="Allow local character cache access")
    parser.add_argument(
        "--planner", type=Path, help="Allow reading .build files in this absolute folder"
    )
    parser.add_argument(
        "--check-updates", action="store_true", help="Offer manual GitHub version checks"
    )
    parser.add_argument("--live", action="store_true", help="Allow an already installed local bridge")
    parser.add_argument(
        "--auto-restore",
        action="store_true",
        help="Restore a previously installed Live bridge after verified PoB updates",
    )
    parser.add_argument("--trade", action="store_true", help="Opt into PoB-native item searches")
    parser.add_argument("--profiles", action="store_true", help="Analyze and compare combat profiles")
    parser.add_argument("--profile-copies", action="store_true", help="Allow new profile XML copies")
    permissions = parser.add_mutually_exclusive_group()
    permissions.add_argument(
        "--access",
        choices=list(Access),
        type=Access,
        help="Build permissions: read-only (default), edit (in memory, requires --live), all (save too)",
    )
    permissions.add_argument(
        "--allow-write",
        dest="access",
        action="store_const",
        const=Access.ALL,
        help="Compatibility alias for --access all",
    )
    args = parser.parse_args()
    if args.planner and args.command != "serve":
        parser.error("--planner applies to serve only.")
    if args.access and args.command != "serve":
        parser.error("--access applies to serve only.")
    if args.profile_copies and not args.profiles:
        parser.error("--profile-copies requires --profiles.")
    if args.auto_restore and (args.command != "serve" or not args.live):
        parser.error("--auto-restore requires serve --live.")
    settings = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "pob2-mcp" / "home.txt"
    try:
        home = args.home or os.environ.get("POB2_HOME")
        if not home and args.command == "setup":
            options = discover()
            for idx, candidate in enumerate(options, 1):
                print(f"{idx}. {candidate}")
            if not sys.stdin.isatty():
                parser.error("Pass --home with a trusted installation.")
            answer = input("Trusted installation path or number: ").strip().strip('"')
            home = (
                options[int(answer) - 1]
                if answer.isdigit() and 1 <= int(answer) <= len(options)
                else answer
            )
        if not home and settings.exists():
            home = settings.read_text(encoding="utf-8").strip()
        if not home:
            parser.error("Run setup --home PATH or configure POB2_HOME.")
        runtime = Runtime(home, args.builds)
        if not all(
            (runtime.home / p).exists() for p in ("Modules/Main.lua", "lua51.dll", "Launch.lua")
        ):
            parser.error("Expected a Windows PoB2 installation.")
        if args.command in ("serve", "setup") and not runtime.builds.is_dir():
            parser.error(
                "Missing build directory. Use --builds with the folder containing your XML files."
            )
        if args.command == "serve":
            from .server import create

            if args.trade and not args.live:
                parser.error("--trade requires --live when serving.")
            server = create(
                runtime,
                access=args.access,
                live=args.live,
                trade=args.trade,
                character=args.character,
                updates=args.check_updates,
                profiles=args.profiles,
                profile_copies=args.profile_copies,
                planner=args.planner,
            )
            if args.auto_restore:
                from .restore import Recovery

                Recovery(runtime, args.trade).start()
            server.run(transport="stdio")
            return
        if args.command == "setup":
            atomic(settings, str(runtime.home).encode())
            print(
                json.dumps(
                    {
                        "mcpServers": {
                            "pob2": {
                                "command": "pob2-mcp",
                                "args": [
                                    "serve",
                                    "--home",
                                    str(runtime.home),
                                    "--builds",
                                    str(runtime.builds),
                                ],
                            }
                        }
                    },
                    indent=2,
                )
            )
        elif args.command in ("install-live", "remove-live"):
            print(runtime.install(remove=args.command == "remove-live", trade=args.trade))
            print("Restart PoB2 to load the changed module.")
        else:
            print(
                json.dumps(
                    {
                        "version": runtime.version,
                        "builds": str(runtime.builds),
                        "buildsAvailable": runtime.builds.is_dir(),
                        "testedVersion": VERSION,
                        "testedVersions": SUPPORTED_VERSIONS,
                        "bridge": runtime.state(),
                        "nativePlatform": os.name == "nt" and sys.maxsize > 2**32,
                    }
                )
            )
    except (OSError, ValueError, RuntimeError, ET.ParseError, AttributeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
