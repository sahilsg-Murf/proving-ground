"""Plain-text output for the terminal and for PG_PLAN.md."""

from __future__ import annotations

SEV = {"fail": "✗", "decide": "?", "warn": "!", "info": "·"}


def _loc(locs) -> str:
    return ", ".join(f"{loc['file']}:{loc['line']}" for loc in locs[:3])


def stack_map(result: dict) -> str:
    p = result["profile"]
    git = result.get("git") or {}
    out = ["## Stack map", ""]
    if git.get("is_repo") and git.get("commit"):
        out.append(f"- Branch audited: {git.get('head')} @ {git.get('commit')}"
                   + (f" (deployed: {git['deployed_branch']})" if git.get("deployed_branch")
                      else " (deployed branch not confirmed)"))
        if git.get("audited_from"):
            out.append(f"- Code read from: {git['audited_from']}")
    out.append(f"- Entry point: {', '.join(result['entry_points']) or 'not found'} "
               f"(from {result['entry_source']})")
    out.append(f"- Framework: {', '.join(p['frameworks']) or 'unknown'}")
    out.append(f"- Line: {p['line_label']}"
               + (f" (from {p['line_source']})" if p["line"] else " (unknown)"))
    langs = ", ".join(p["languages"]) or "unknown"
    scripts = "; ".join(f"{k}: {', '.join(v)}" for k, v in p["scripts"].items())
    out.append(f"- Languages: {langs} (from {p['language_source']})"
               + (f"; scripts {scripts}" if scripts else ""))
    out.append("")
    out.append("| Arm | Vendor | Role | Class or endpoint | Where |")
    out.append("|---|---|---|---|---|")
    for s in result["services"]:
        if s["source"] != "code":
            continue
        loc = s["location"]
        where = f"{loc['file']}:{loc['line']}" if loc else ""
        out.append(f"| {s['arm'].upper()} | {s['display']} | {s['role']} | `{s['binding']}` | "
                   f"{where} |")
    out.append("")
    out.append("## Findings")
    out.append("")
    if not result["findings"]:
        out.append("None.")
    for f in result["findings"]:
        loc = f" ({_loc(f['locations'])})" if f["locations"] else ""
        out.append(f"- {SEV.get(f['severity'], '-')} **{f['title']}**{loc}. {f['detail']}"
                   + (f" Fix: {f['fix']}" if f["fix"] else ""))
    return "\n".join(out)


def summary(result: dict) -> str:
    names = {s["id"]: s["display"] + ("" if s["arm"] == "bvc" else f" {s['arm'].upper()}")
             + (" (plan)" if s["source"] == "plan" else "") for s in result["services"]}
    lines = [stack_map(result), "", "## Setup checks", ""]
    counts: dict[str, int] = {}
    for r in result["results"]:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    lines.append(" · ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    for r in result["results"]:
        if r["status"] in {"fail", "decide"}:
            lines.append(f"- {SEV[r['status']]} {names.get(r['service'], r['service'])} · "
                         f"{result['checks'][r['check']]}: {r['note']}"
                         + (f" → {r['fix']}" if r["fix"] else ""))
    keys = result.get("keys") or []
    if keys:
        lines += ["", "## Keys", ""]
        for k in keys:
            lines.append(f"- {k['provider']}: {k['key']}"
                         + (f", scope test {k['scope_test']}" if k.get("scope_test") else ""))
    return "\n".join(lines)
