"""Load vendor data from ``skill/checks`` and ``limits``.

This module only reads files. All vendor facts come from those two folders, so the
check engine and analyser stay vendor-neutral.
"""

from __future__ import annotations

import fnmatch
import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml


def _data_root() -> tuple[Path, Path]:
    env = os.environ.get("PG_DATA_DIR")
    if env:
        root = Path(env)
        return root / "checks", root / "limits"
    here = Path(__file__).resolve().parent
    packaged = here / "_data"
    if (packaged / "checks").is_dir():
        return packaged / "checks", packaged / "limits"
    repo = here.parent.parent  # evaluator/proving_ground -> repo root
    return repo / "skill" / "checks", repo / "limits"


def as_list(value) -> list:
    if value is None:
        return []
    return list(value) if isinstance(value, list | tuple) else [value]


@dataclass(frozen=True)
class Binding:
    vendor: str
    arm: str
    framework: str
    module: str
    name: str
    transport: str
    fields: dict
    defaults: dict
    variant: str | None = None
    nested: dict = field(default_factory=dict)  # dotted-arg head -> class, for the runner

    @property
    def key(self) -> str:
        return f"{self.module}.{self.name}"

    def matches(self, qualname: str) -> bool:
        """True if an imported, fully-qualified name refers to this binding's class."""
        if not qualname:
            return False
        mod, _, name = qualname.rpartition(".")
        return name == self.name and (mod == self.module or mod.startswith(self.module + "."))


@dataclass
class VendorSpec:
    vendor: str
    arm: str
    display: str
    provider: str
    raw: dict
    bindings: list[Binding] = field(default_factory=list)
    limits: dict = field(default_factory=dict)

    def get(self, key, default=None):
        return self.raw.get(key, default)

    def endpoint_transport(self, url: str) -> str | None:
        for transport, patterns in (self.raw.get("endpoints") or {}).items():
            for pattern in patterns:
                if fnmatch.fnmatch(url, pattern) or fnmatch.fnmatch(url.rstrip("/"), pattern):
                    return transport
        return None

    def hosts(self) -> list[dict]:
        return list((self.limits.get("hosts") or {}).get(self.arm, []))

    def default_host(self) -> str | None:
        return (self.limits.get("default_host") or {}).get(self.arm)


@dataclass
class Catalog:
    vendors: dict[tuple[str, str], VendorSpec]
    providers: dict[str, dict]

    def spec(self, arm: str, vendor: str) -> VendorSpec | None:
        return self.vendors.get((arm, vendor))

    def by_arm(self, arm: str) -> list[VendorSpec]:
        return [v for (a, _), v in sorted(self.vendors.items()) if a == arm]

    def bindings(self) -> list[Binding]:
        return [b for spec in self.vendors.values() for b in spec.bindings]

    def match(self, qualname: str) -> Binding | None:
        for binding in self.bindings():
            if binding.matches(qualname):
                return binding
        return None

    def provider(self, name: str) -> dict | None:
        return self.providers.get(name)

    def vendor_for_url(self, url: str) -> tuple[VendorSpec, str] | None:
        for spec in self.vendors.values():
            transport = spec.endpoint_transport(url)
            if transport:
                return spec, transport
        return None


def _load_yaml(path: Path) -> dict:
    with path.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


@lru_cache(maxsize=4)
def load_catalog(checks_dir: str | None = None, limits_dir: str | None = None) -> Catalog:
    default_checks, default_limits = _data_root()
    checks = Path(checks_dir) if checks_dir else default_checks
    limits_root = Path(limits_dir) if limits_dir else default_limits

    limits = {}
    if limits_root.is_dir():
        for path in sorted(limits_root.glob("*.yaml")):
            limits[path.stem] = _load_yaml(path)

    vendors: dict[tuple[str, str], VendorSpec] = {}
    for arm in ("tts", "stt", "bvc"):
        for path in sorted((checks / arm).glob("*.yaml")):
            raw = _load_yaml(path)
            spec = VendorSpec(
                vendor=raw["vendor"],
                arm=raw["arm"],
                display=raw.get("display", raw["vendor"]),
                provider=raw.get("provider", raw["vendor"]),
                raw=raw,
                limits=limits.get(raw.get("limits", raw["vendor"]), {}),
            )
            for b in raw.get("bindings") or []:
                spec.bindings.append(
                    Binding(
                        vendor=spec.vendor,
                        arm=spec.arm,
                        framework=b["framework"],
                        module=b["module"],
                        name=b["name"],
                        transport=b.get("transport", "websocket"),
                        fields={k: as_list(v) for k, v in (b.get("fields") or {}).items()},
                        defaults=dict(b.get("defaults") or {}),
                        variant=b.get("variant"),
                        nested=dict(b.get("nested_classes") or {}),
                    )
                )
            vendors[(spec.arm, spec.vendor)] = spec

    providers = {}
    for path in sorted((checks / "providers").glob("*.yaml")):
        raw = _load_yaml(path)
        providers[raw["provider"]] = raw
    return Catalog(vendors=vendors, providers=providers)
