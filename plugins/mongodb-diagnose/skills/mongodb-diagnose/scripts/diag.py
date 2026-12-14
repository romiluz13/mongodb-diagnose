#!/usr/bin/env python3
"""Isolated launcher for the source and installed diagnostic packets."""
import hashlib
import sys
import types
from pathlib import Path

PACKET_SHA256 = "f1365e4f181eda8ba52027a52d503f9c252be2251417aa1fe382971116769221"


def main():
    sys.dont_write_bytecode = True
    directory = Path(__file__).absolute().parent
    loader = (directory / "skill/scripts" if directory.name == "tools" else directory) / "packet.py"
    if loader.resolve() != loader or not loader.is_file() or loader.stat().st_nlink != 1:
        raise ValueError("Invalid packet loader")
    data = loader.read_bytes()
    if hashlib.sha256(data).hexdigest() != PACKET_SHA256:
        raise ValueError("Packet loader does not match the reviewed build")
    packet = types.ModuleType("packet")
    sys.modules["packet"] = packet
    exec(compile(data, str(loader), "exec"), vars(packet))
    root, digest = packet.bootstrap(__file__)
    if sys.argv[1:] == ["install"] and root is None:
        import journal
        run = packet.install()
        journal.init(run, digest)
        print(run)
    elif root is None:
        raise ValueError("Use install, then the run's tools/diag.py")
    else:
        from workflow import command
        print(command(root, digest, sys.argv[1:]))


if __name__ == "__main__":
    try:
        main()
    except ValueError as error:
        print("Held:", error, file=sys.stderr)
        sys.exit(1)
    except Exception:
        print("Helper failed. Preserve the packet and hold deployment work.", file=sys.stderr)
        sys.exit(2)
