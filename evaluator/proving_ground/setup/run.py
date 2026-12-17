"""Run Stage 0 and Stage 1 on a repository and return one JSON-able result."""

from __future__ import annotations

from pathlib import Path

from ..catalog import Catalog, load_catalog
from ..keys import KeyStore
from ..keys.probe import scope_test
from . import engine
from .plan import Plan, candidate_services, load_plan
from .repo import analyse_repo


def key_rows(services, plan: Plan, catalog: Catalog, store: KeyStore | None,
             run_scope_tests: bool = False) -> list[dict]:
    """One row per provider the test needs. Holds no values."""
    needed: dict[str, list[str]] = {}
    for svc in services:
        if svc.role not in {"primary", "fallback", "candidate"}:
            continue
        spec = catalog.spec(svc.arm, svc.vendor)
        if spec is None:
            continue
        what = {"primary": "incumbent", "fallback": "fallback", "candidate": "candidate"}[svc.role]
        needed.setdefault(spec.provider, []).append(f"{svc.arm.upper()} {what}")
    for p in plan.agent.get("reference_providers") or []:
        needed.setdefault(p, []).append("reference transcripts (not a candidate)")
    rows = []
    for provider, uses in sorted(needed.items()):
        meta = catalog.provider(provider) or {}
        row = {
            "provider": provider,
            "display": meta.get("display", provider),
            "used_for": ", ".join(dict.fromkeys(uses)),
            "env": meta.get("env"),
            "key": "unchecked",
            "scope_test": None,
            "stored_in": None,
        }
        if store is not None:
            st = store.status(provider)
            row["key"], row["stored_in"] = st.state, st.stored_in
            if st.detail and st.state == "error":
                row["detail"] = st.detail
            if run_scope_tests and st.state == "set":
                res = scope_test(provider, meta.get("scope_test"), store.resolve(provider))
                row["scope_test"] = res.state
                if res.detail:
                    row["scope_detail"] = res.detail
        rows.append(row)
    return rows


def run_setup(root: Path, branch: str | None = None, plan_path: Path | None = None,
              catalog: Catalog | None = None, store: KeyStore | None = None,
              run_scope_tests: bool = False, baseline: list[dict] | None = None,
              entry_points: list[str] | None = None) -> dict:
    catalog = catalog or load_catalog()
    plan = load_plan(root, plan_path)
    branch = branch or plan.agent.get("deployed_branch")
    scan = analyse_repo(root, catalog, deployed_branch=branch,
                        entry_points=entry_points or plan.agent.get("entry_points"))
    candidates = candidate_services(plan, catalog)
    for svc in scan.services:
        spec = catalog.spec(svc.arm, svc.vendor)
        if spec and svc.account_concurrency is None:
            svc.account_concurrency = (plan.accounts.get(spec.provider) or {}).get("concurrency")
    services = scan.services + candidates
    profile = engine.build_profile(scan, plan)
    results = engine.run_checks(services, catalog, profile)
    if baseline:
        engine.mark_fixed(results, baseline)
    vendor_names = {(s.arm, s.vendor): catalog.spec(s.arm, s.vendor).display
                    for s in services if catalog.spec(s.arm, s.vendor)}
    return {
        "schema": "proving-ground/setup@1",
        "repo": str(scan.root),
        "agent": {
            "name": plan.agent.get("name") or scan.root.name,
            "customer": plan.agent.get("customer"),
        },
        "git": scan.git,
        "entry_points": scan.entry_points,
        "entry_source": scan.entry_source,
        "profile": {
            "line": list(profile.line) if profile.line else None,
            "line_label": profile.line_label,
            "line_source": profile.line_source,
            "languages": sorted(profile.languages),
            "language_source": profile.language_source,
            "scripts": {k: sorted(v) for k, v in profile.scripts.items()},
            "regions": profile.regions,
            "peak_concurrent_calls": profile.peak,
            "preemptive_generation": profile.preemptive,
            "frameworks": sorted(profile.framework),
        },
        "services": [s.to_dict() | {"display": vendor_names.get((s.arm, s.vendor), s.vendor)}
                     for s in services],
        "findings": [f.to_dict() for f in scan.findings],
        "checks": engine.check_titles(profile),
        "results": [r.to_dict() for r in results],
        "keys": key_rows(services, plan, catalog, store, run_scope_tests),
    }
