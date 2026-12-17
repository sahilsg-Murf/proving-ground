"""Per-call routing hook for the canary (PR 5). Copy into the agent repo; no dependencies.

At call start, before the session is built, ask the router which vendor serves the call:

    router = Router("pg_routing.json")
    vendor = router.choose(call_id, call_metadata)   # the incumbent or the candidate
    tts = build_tts(vendor)                           # the team's own factory

The config file (or the PG_ROUTING environment variable, as JSON) holds:

    {"key": "pg_tts", "incumbent": "<incumbent>", "candidate": "<candidate>",
     "share": 0.25, "salt": "collections-v42"}

- A call's share bucket comes from a hash of the call ID, so the split is stable and
  needs no shared state.
- Each call keeps one vendor: the choice is written into the call's metadata under
  ``key`` and reused if the call is resumed or transferred inside the agent.
- To revert, set ``"share": 0`` or ``"force": "<incumbent>"``. The router rereads its
  config at most every ``reload_s`` seconds (default 30), so every new call is on the
  incumbent within a minute; calls already running keep their vendor until they end.
- A config that fails to parse keeps the last good one, so a typo never flips traffic.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from pathlib import Path

log = logging.getLogger("pg.routing")
DEFAULTS = {"key": "pg_tts", "incumbent": None, "candidate": None, "share": 0.0,
            "salt": "pg", "force": None}


class Router:
    def __init__(self, config_path: str | None = None, env: str = "PG_ROUTING",
                 reload_s: float = 30.0, clock=time.monotonic):
        self.path = Path(config_path) if config_path else None
        self.env, self.reload_s, self.clock = env, reload_s, clock
        self._cfg = dict(DEFAULTS)
        self._loaded_at = None
        self._stamp = None

    def _read(self) -> dict | None:
        raw = os.getenv(self.env)
        if raw is None and self.path is not None and self.path.exists():
            raw = self.path.read_text(encoding="utf-8")
        if raw is None:
            return None
        cfg = {**DEFAULTS, **json.loads(raw)}
        share = float(cfg["share"])
        if not 0.0 <= share <= 1.0:
            raise ValueError(f"share must be between 0 and 1, not {share}")
        cfg["share"] = share
        if cfg["share"] > 0 and not (cfg["incumbent"] and cfg["candidate"]):
            raise ValueError("incumbent and candidate are required when share > 0")
        return cfg

    def config(self) -> dict:
        now = self.clock()
        if self._loaded_at is None or now - self._loaded_at >= self.reload_s:
            self._loaded_at = now
            try:
                cfg = self._read()
                if cfg is not None:
                    if cfg != self._cfg:
                        log.info("routing config: %s", {k: cfg[k] for k in
                                                        ("key", "share", "force")})
                    self._cfg = cfg
            except (ValueError, OSError) as exc:
                log.error("routing config ignored, keeping the last good one: %s", exc)
        return self._cfg

    def bucket(self, call_id: str) -> float:
        """A stable number in [0, 1) for this call."""
        digest = hashlib.sha256(f"{self._cfg['salt']}:{call_id}".encode()).hexdigest()
        return int(digest[:15], 16) / 16 ** 15

    def choose(self, call_id: str, metadata: dict | None = None) -> str | None:
        cfg = self.config()
        key = cfg["key"]
        if metadata is not None and metadata.get(key):
            return metadata[key]  # one vendor per call
        if cfg["force"]:
            vendor = cfg["force"]
        elif cfg["share"] > 0 and self.bucket(call_id) < cfg["share"]:
            vendor = cfg["candidate"]
        else:
            vendor = cfg["incumbent"]
        if metadata is not None and vendor:
            metadata[key] = vendor
        return vendor
