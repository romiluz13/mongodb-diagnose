#!/usr/bin/env python3
"""Loopback-only CONNECT relay for the evaluation sandbox."""

import argparse
import asyncio
from datetime import datetime, timezone
import ipaddress
import json
from pathlib import Path
import re
import socket


HOST = "127.0.0.1"
ALLOWLIST = frozenset({
    "api.anthropic.com",
    "www.mongodb.com",
    "knowledge.mongodb.com",
    "raw.githubusercontent.com",
    "api.github.com",
    "registry.npmjs.org",
})
AUTHORITY = re.compile(r"([a-z0-9-]+(?:\.[a-z0-9-]+)+):([0-9]{1,5})", re.ASCII | re.IGNORECASE)
METHODS = {"CONNECT", "GET", "HEAD", "POST", "PUT", "DELETE", "OPTIONS", "PATCH", "TRACE"}
MAX_HEADER = 16384
HANDSHAKE_TIMEOUT = 10
ADDRESS_CONNECT_TIMEOUT = 2
TUNNEL_TIMEOUT = 90


def record(log, method, host, port, verdict):
    log.write(json.dumps({
        "time": datetime.now(timezone.utc).isoformat(),
        "method": method, "host": host, "port": port, "verdict": verdict,
    }, separators=(",", ":")) + "\n")
    log.flush()


def request(line):
    fields = line.decode("ascii", errors="replace").split()
    method = fields[0] if fields and fields[0] in METHODS else "OTHER"
    if len(fields) != 3 or fields[2] not in {"HTTP/1.0", "HTTP/1.1"} or method != "CONNECT":
        return method, None, None
    match = AUTHORITY.fullmatch(fields[1])
    if not match or len(match[1]) > 253 or not 1 <= int(match[2]) <= 65535:
        return method, None, None
    return method, match[1].lower(), int(match[2])


async def connect_public(host, port):
    loop = asyncio.get_running_loop()
    addresses = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    for family, _, _, _, address in addresses:
        ip = ipaddress.ip_address(address[0])
        if not ip.is_global or ip.is_multicast or ip.is_reserved:
            continue
        try:
            return await asyncio.wait_for(
                asyncio.open_connection(address[0], port, family=family, flags=socket.AI_NUMERICHOST),
                ADDRESS_CONNECT_TIMEOUT,
            )
        except (OSError, asyncio.TimeoutError):
            continue
    raise OSError("No approved upstream address was reachable")


async def send_response(writer, status):
    writer.write(f"HTTP/1.1 {status}\r\n\r\n".encode("ascii"))
    await writer.drain()


async def relay(reader, writer):
    while data := await asyncio.wait_for(reader.read(65536), TUNNEL_TIMEOUT):
        writer.write(data)
        await asyncio.wait_for(writer.drain(), TUNNEL_TIMEOUT)
    if writer.can_write_eof():
        writer.write_eof()


async def handle(client, downstream, log):
    upstream = None
    try:
        try:
            header = await asyncio.wait_for(client.readuntil(b"\r\n\r\n"), HANDSHAKE_TIMEOUT)
        except (asyncio.TimeoutError, asyncio.LimitOverrunError, asyncio.IncompleteReadError):
            record(log, "OTHER", None, None, "refused")
            return
        if len(header) > MAX_HEADER:
            record(log, "OTHER", None, None, "refused")
            return
        method, host, port = request(header.partition(b"\r\n")[0])
        if method != "CONNECT" or host not in ALLOWLIST or port != 443:
            record(log, method, host, port, "refused")
            await send_response(downstream, "403 Forbidden")
            return
        try:
            remote, upstream = await asyncio.wait_for(connect_public(host, port), HANDSHAKE_TIMEOUT)
        except (OSError, asyncio.TimeoutError):
            record(log, method, host, port, "upstream-error")
            await send_response(downstream, "502 Bad Gateway")
            return
        record(log, method, host, port, "allowed")
        await send_response(downstream, "200 Connection Established")
        pumps = [asyncio.create_task(relay(client, upstream)), asyncio.create_task(relay(remote, downstream))]
        try:
            await asyncio.gather(*pumps)
        finally:
            for pump in pumps:
                pump.cancel()
            await asyncio.gather(*pumps, return_exceptions=True)
    except (OSError, asyncio.TimeoutError):
        pass
    finally:
        downstream.close()
        if upstream is not None:
            upstream.close()


async def serve(port, log):
    server = await asyncio.start_server(lambda r, w: handle(r, w, log), HOST, port, limit=MAX_HEADER)
    async with server:
        print(json.dumps({"host": HOST, "port": server.sockets[0].getsockname()[1]}), flush=True)
        await server.serve_forever()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", type=Path, required=True)
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    if not 0 <= args.port <= 65535 or args.port == 27778:
        parser.error("use a distinct loopback proxy port or let the OS assign one")
    with args.log.open("x", encoding="utf-8") as log:
        asyncio.run(serve(args.port, log))


if __name__ == "__main__":
    main()
