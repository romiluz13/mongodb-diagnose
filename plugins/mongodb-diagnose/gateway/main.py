#!/usr/bin/env python3
"""Diagnose's own MCP server. The assistant can ask only for what is listed in tools.py."""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.dont_write_bytecode = True
sys.path.insert(0, HERE)   # python3 -I leaves the script's own folder out

if __name__ == "__main__":
    if sys.version_info < (3, 9):
        sys.exit("MongoDB Diagnose needs Python 3.9 or newer.")
    from server import Server

    Server(sys.stdin.buffer, sys.stdout.buffer).serve()
