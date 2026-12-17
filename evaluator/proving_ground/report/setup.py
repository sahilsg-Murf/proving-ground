"""Stage 1 report: SetupCheck.html, matching docs/report-mocks/SetupCheck.html."""

from __future__ import annotations

from .layout import chip, code_block, conclusion, e, page, section, table

ROLE_LABEL = {"primary": "incumbent", "fallback": "fallback", "candidate": "candidate"}


def _columns(result: dict, arm: str) -> list[dict]:
    cols = [s for s in result["services"] if s["arm"] == arm
            and s["role"] in {"primary", "fallback", "candidate"}]
    names = [c["display"] for c in cols]
    for c in cols:
        label = c["display"]
        if names.count(label) > 1:
            label += f" ({ROLE_LABEL[c['role']]})"
        c["_label"] = label
    return cols


def _matrix(result: dict, arm: str) -> str:
    cols = _columns(result, arm)
    if not cols:
        return ""
    by = {(r["service"], r["check"]): r for r in result["results"]}
    check_ids = [cid for cid in result["checks"] if cid.startswith(arm + ".")]
    first_w = 36 if arm == "tts" else 46
    other_w = round((100 - first_w) / len(cols))
    headers = [(f"{arm.upper()} check", f"{first_w}%")] + [(c["_label"], f"{other_w}%")
                                                           for c in cols]
    rows = []
    for cid in check_ids:
        row = [e(result["checks"][cid])]
        for c in cols:
            r = by.get((c["id"], cid))
            if r is None:
                row.append(chip("na"))
                continue
            note = r["was"] if r["status"] == "fixed" else r["note"]
            row.append(chip(r["status"], note if r["status"] != "pass" else ""))
        rows.append(row)
    return table(headers, rows)


def _fix_list(result: dict) -> str:
    names = {s["id"]: s["display"] + ("" if s["arm"] == "bvc" else f" {s['arm'].upper()}")
             for s in result["services"]}
    rows = []
    for r in result["results"]:
        if r["status"] in {"fail", "decide"}:
            rows.append([e(names.get(r["service"], r["service"])),
                         e(result["checks"].get(r["check"], r["check"])),
                         chip(r["status"], r["note"]), e(r["fix"])])
    if not rows:
        return ""
    return table([("Service", "18%"), ("Check", "26%"), ("Found", "30%"), ("Fix or decision",
                                                                           "26%")], rows)


def _key_table(result: dict) -> str:
    rows = []
    for k in result["keys"]:
        scope = chip(k["scope_test"]) if k.get("scope_test") else "—"
        rows.append([e(k["display"]), e(k["used_for"]), chip(k["key"]), scope,
                     e(k.get("stored_in") or "—")])
    return table([("Provider", "16%"), ("Used for", "30%"), ("Key", "12%"),
                  ("Scope test", "14%"), ("Stored in", "28%")], rows)


def _key_example(result: dict) -> str:
    missing = [k for k in result["keys"] if k["key"] == "missing"]
    have = [k for k in result["keys"] if k["key"] == "set"]
    example = (missing or result["keys"] or [{"provider": "<provider>"}])[0]["provider"]
    lines = [("comment", "# The engineer runs this; the coding agent never sees a value"),
             ("cmd", f"$ pg keys add {example}"),
             ("cmd", "Paste key (hidden): ••••••••"),
             ("ok", f"✓ stored in OS keychain as proving-ground/{example}"),
             ("cmd", "$ pg keys check")]
    if have:
        lines.append(("ok", " · ".join(f"{k['provider']} ok" for k in have)))
    for k in missing:
        lines.append(("bad", f"{k['provider']} missing ({k['used_for']})"))
    return code_block(lines)


def setup_conclusion(result: dict) -> str:
    services = [s for s in result["services"] if s["role"] in {"primary", "fallback", "candidate"}]
    vendors = sorted({(s["arm"], s["display"]) for s in services})
    by_service: dict[str, list[dict]] = {}
    for r in result["results"]:
        by_service.setdefault(r["service"], []).append(r)
    clean = sum(1 for s in services
                if all(r["status"] in {"pass", "fixed", "na"} for r in by_service.get(s["id"], [])))
    fails = [r for r in result["results"] if r["status"] == "fail"]
    fixed = [r for r in result["results"] if r["status"] == "fixed"]
    decide = [r for r in result["results"] if r["status"] == "decide"]
    line = result["profile"]["line_label"]
    parts = [f"{clean} of {len(services)} services across {len(vendors)} vendor arms pass every "
             f"setup check{' for ' + line + ' audio' if result['profile']['line'] else ''}."]
    if fails:
        parts.append(f"{len(fails)} check{'s' if len(fails) != 1 else ''} still fail; no offline "
                     "test starts until they are fixed or the team accepts them.")
    if fixed:
        parts.append(f"{len(fixed)} problem{'s were' if len(fixed) != 1 else ' was'} fixed since "
                     "the last run.")
    if decide:
        parts.append(f"{len(decide)} decision{'s are' if len(decide) != 1 else ' is'} open: "
                     + "; ".join(d["note"] for d in decide[:2]) + ".")
    missing = [k["provider"] for k in result["keys"] if k["key"] in {"missing", "error"}]
    if missing:
        parts.append("Keys missing: " + ", ".join(missing) + ".")
    return " ".join(parts)


def render_setup(result: dict, sample: bool = False) -> str:
    agent = result["agent"]
    git = result.get("git") or {}
    branch = git.get("deployed_branch") or git.get("head") or "?"
    ctx = " · ".join(x for x in [
        e(agent.get("customer")), e(agent.get("name")),
        f'branch <span class="num">{e(branch)} @ {e(git.get("commit") or "?")}</span>'
        if git.get("is_repo") else "", "Report v1"] if x)
    parts = [conclusion(setup_conclusion(result))]
    if result["keys"]:
        parts.append(section(
            "Provider keys", _key_table(result),
            "Keys stay out of the repo. The engineer enters each one through the CLI into the "
            "OS keychain or an existing secrets manager; the coding agent sees only whether a "
            "key is set and whether a test call worked."))
        parts.append(section("Entering a key", _key_example(result)))
    for arm, title in (("tts", "TTS setup"), ("stt", "STT setup"), ("bvc", "Noise filter setup")):
        m = _matrix(result, arm)
        if m:
            parts.append(section(title, m))
    fixes = _fix_list(result)
    if fixes:
        parts.append(section("Fixes and decisions", fixes,
                             "Each failing check with the change that fixes it. The coding agent "
                             "puts fixes in one draft pull request; decisions go to the team."))
    return page(
        title="Stage 1 setup", current="SetupCheck.html",
        h1="Stage 1 · Setup: keys and vendor checks before any test",
        lede="Runs first, because a vendor tested on wrong settings loses for the wrong reason. "
             "Every candidate gets the same checks; vendor-specific limits come from each "
             "vendor's published documentation, pinned per release.",
        context=ctx, body="".join(parts), sample=sample,
    )
