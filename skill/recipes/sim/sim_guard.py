"""Fail any simulated call that reaches a live outside system.

Copy into the agent repo with the mock-flag pull request (PR 3) and call
``install_from_env()`` first thing in the bot when ``PG_MOCK_TOOLS=1``::

    import os
    if os.getenv("PG_MOCK_TOOLS") == "1":
        import sim_guard
        sim_guard.install_from_env()

``PG_SIM_ALLOW`` lists the hosts a copy may reach, comma separated, ``*`` wildcards
allowed: the STT, TTS and LLM endpoints (``pg sim allow-hosts`` prints them from the
plan). Loopback and Unix sockets are always allowed. Any other connection raises
``LiveSystemEscape`` and is appended to ``PG_SIM_ESCAPES`` (JSONL), which ``pg sim compare``
reads: one escape fails the run.

The guard sits on name resolution and on ``socket.connect``, so it covers every client
built on the standard library sockets (asyncio, aiohttp, httpx, requests, websockets).
Behind an HTTP proxy it sees only the proxy, so run simulations without one.
"""

from __future__ import annotations

import fnmatch
import ipaddress
import json
import os
import socket
import threading
import time
import traceback

_ORIG: dict = {}
_LOCK = threading.Lock()
_STATE = {"allow": [], "ips": set(), "log": None}


class LiveSystemEscape(ConnectionRefusedError):
    """A simulated call tried to reach a host outside the allow-list."""


def _allowed_name(host: str) -> bool:
    h = host.lower().rstrip(".")
    return h in ("localhost",) or any(fnmatch.fnmatch(h, p) for p in _STATE["allow"])


def _loopback(ip: str) -> bool:
    try:
        return ipaddress.ip_address(ip.split("%")[0]).is_loopback
    except ValueError:
        return False


def _escape(host, port) -> None:
    where = next((f"{f.filename}:{f.lineno}" for f in reversed(traceback.extract_stack()[:-2])
                  if "sim_guard" not in f.filename and "/socket.py" not in f.filename), "?")
    row = {"host": str(host), "port": port, "at": round(time.time(), 3), "where": where}
    if _STATE["log"]:
        with _LOCK, open(_STATE["log"], "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")
    raise LiveSystemEscape(f"simulation blocked a connection to {host}:{port} "
                           "(not in PG_SIM_ALLOW); mock the tool that made it")


def _getaddrinfo(host, port, *args, **kwargs):
    name = host.decode() if isinstance(host, bytes) else host
    if name is None or _loopback(str(name)):
        return _ORIG["getaddrinfo"](host, port, *args, **kwargs)
    try:
        ipaddress.ip_address(str(name))
        literal = True
    except ValueError:
        literal = False
    if not literal and not _allowed_name(str(name)):
        _escape(name, port)
    infos = _ORIG["getaddrinfo"](host, port, *args, **kwargs)
    if not literal:
        _STATE["ips"].update(i[4][0] for i in infos)
    return infos


def _check(address) -> None:
    if not isinstance(address, tuple):
        return  # AF_UNIX path
    ip, port = address[0], address[1]
    if _loopback(ip) or ip in _STATE["ips"]:
        return
    _escape(ip, port)


def _connect(self, address):
    _check(address)
    return _ORIG["connect"](self, address)


def _connect_ex(self, address):
    _check(address)
    return _ORIG["connect_ex"](self, address)


def install(allow: list[str], escapes_path: str | None = None) -> None:
    if _ORIG:
        uninstall()
    _STATE.update(allow=[a.strip().lower() for a in allow if a.strip()], ips=set(),
                  log=escapes_path)
    _ORIG.update(getaddrinfo=socket.getaddrinfo, connect=socket.socket.connect,
                 connect_ex=socket.socket.connect_ex)
    socket.getaddrinfo = _getaddrinfo
    socket.socket.connect = _connect
    socket.socket.connect_ex = _connect_ex


def uninstall() -> None:
    if not _ORIG:
        return
    socket.getaddrinfo = _ORIG["getaddrinfo"]
    socket.socket.connect = _ORIG["connect"]
    socket.socket.connect_ex = _ORIG["connect_ex"]
    _ORIG.clear()


def install_from_env() -> None:
    install(os.getenv("PG_SIM_ALLOW", "").split(","), os.getenv("PG_SIM_ESCAPES"))
