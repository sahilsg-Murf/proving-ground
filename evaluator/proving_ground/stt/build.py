"""Build a streaming STT adapter for a plan arm: live through Pipecat, or replayed."""

from __future__ import annotations

from pathlib import Path

from ..catalog import Catalog
from ..keys import KeyStore


class BuildError(Exception):
    pass


def make_adapter(arm, catalog: Catalog, store: KeyStore | None = None,
                 replay_script: Path | None = None, label: str | None = None):
    from .adapters.pipecat import PipecatAdapter, build_kwargs, import_object
    from .adapters.replay import ReplayAdapter

    label = label or arm.label
    if replay_script is not None:
        if not Path(replay_script).exists():
            raise BuildError(f"no replay script for {label}: {replay_script}")
        return ReplayAdapter(replay_script, label, arm.vendor)
    binding = catalog.match(arm.service or "")
    if binding is None or binding.framework != "pipecat":
        raise BuildError(f"{label}: only Pipecat services run offline so far "
                         f"({arm.service or 'no service named in the plan'})")
    if binding.transport != "websocket":
        raise BuildError(f"{label}: {binding.key} is a {binding.transport} service; candidates "
                         "are tested over streaming endpoints only")
    key = (store or KeyStore()).resolve(arm.provider)
    if key is None:
        raise BuildError(f"{label}: key missing. Run `pg keys add {arm.provider}`.")
    try:
        cls = import_object(arm.service)
        kwargs = build_kwargs(arm.args, arm.nested, cls)
    except (ImportError, AttributeError, ValueError, TypeError) as exc:
        raise BuildError(f"{label}: cannot build {arm.service}: {type(exc).__name__}: "
                         f"{exc}") from None
    return PipecatAdapter(cls, kwargs, label, arm.vendor, api_key=key)
