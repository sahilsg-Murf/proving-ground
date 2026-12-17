"""The ``pg`` command line.

Key values are read only from a hidden prompt (or stdin with ``--stdin``) and are
never printed. Every line this CLI prints passes through the scrubber.
"""

from __future__ import annotations

import getpass
import json
import logging
import sys
from pathlib import Path

import click

from . import __version__
from .catalog import load_catalog
from .keys import KeyStore, KeyStoreError, looks_like_key
from .keys.probe import scope_test
from .redact import Secret, install_log_filter, scrub

log = logging.getLogger("proving_ground")


def say(text: str = "", err: bool = False) -> None:
    click.echo(scrub(text), err=err)


def fail(text: str, code: int = 1) -> None:
    say(f"error: {text}", err=True)
    sys.exit(code)


@click.group()
@click.version_option(__version__, prog_name="pg")
def main() -> None:
    """Proving Ground: test, compare and safely switch STT and TTS vendors."""
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    install_log_filter()


# -- keys ----------------------------------------------------------------------


@main.group()
def keys() -> None:
    """Enter, check and remove provider keys. Values are never shown."""


@keys.command("add")
@click.argument("provider")
@click.argument("extra", nargs=-1, required=False)
@click.option("--ref", "ref", help="Secrets-manager reference instead of a value: "
              "aws-sm://, gcp-sm://, vault:// or op://")
@click.option("--stdin", "from_stdin", is_flag=True, help="Read the value from stdin (CI).")
def keys_add(provider: str, extra: tuple[str, ...], ref: str | None, from_stdin: bool) -> None:
    """Store a key for PROVIDER in the OS keychain, or register a reference."""
    store = KeyStore()
    if extra:
        flagged = any(looks_like_key(e) for e in extra)
        fail("keys are never passed as arguments"
             + (" — that argument looks like a key. It was not stored; rotate it with the "
                "vendor, because it is now in your shell history." if flagged else ".")
             + " Run `pg keys add <provider>` and paste at the hidden prompt.")
    try:
        if ref:
            where = store.add_reference(provider, ref)
        else:
            store.validate_provider(provider)
            if from_stdin:
                raw = sys.stdin.readline().rstrip("\r\n")
            else:
                if not sys.stdin.isatty():
                    fail("no terminal for a hidden prompt; use --stdin or --ref")
                raw = getpass.getpass("Paste key (hidden): ")
            if not raw.strip():
                fail("empty key; nothing stored")
            where = store.add_value(provider, Secret(raw.strip()))
            del raw
    except KeyStoreError as exc:
        fail(str(exc))
    say(f"✓ stored in {where}")


@keys.command("check")
@click.argument("providers", nargs=-1)
@click.option("--scope-test", "do_scope", is_flag=True,
              help="Make one cheap authenticated request per provider.")
@click.option("--json", "as_json", is_flag=True)
def keys_check(providers: tuple[str, ...], do_scope: bool, as_json: bool) -> None:
    """Show set / missing (and scope-test results) for each provider."""
    store = KeyStore()
    catalog = load_catalog()
    names = list(providers) or store.providers()
    rows = []
    for name in names:
        st = store.status(name)
        row = {"provider": name, "key": st.state, "stored_in": st.stored_in}
        if st.detail:
            row["detail"] = st.detail
        if do_scope and st.state == "set":
            spec = (catalog.provider(name) or {}).get("scope_test")
            res = scope_test(name, spec, store.resolve(name))
            row["scope_test"] = res.state
            if res.detail:
                row["scope_detail"] = res.detail
        rows.append(row)
    if as_json:
        say(json.dumps(rows, indent=2))
        return
    if not rows:
        say("no keys registered; run `pg keys add <provider>`")
        return
    for row in rows:
        state = "ok" if row["key"] == "set" else row["key"]
        extra = ""
        if "scope_test" in row:
            extra = " · scope test " + row["scope_test"]
            if row.get("scope_detail"):
                extra += f" ({row['scope_detail']})"
        if row.get("detail"):
            extra += f" ({row['detail']})"
        where = f" · {row['stored_in']}" if row.get("stored_in") else ""
        say(f"{row['provider']} {state}{where}{extra}")
    if any(r["key"] != "set" for r in rows):
        sys.exit(2)


@keys.command("remove")
@click.argument("provider")
def keys_remove(provider: str) -> None:
    """Delete PROVIDER's key from the keychain, or forget its reference."""
    try:
        removed = KeyStore().remove(provider)
    except KeyStoreError as exc:
        fail(str(exc))
    say(f"✓ removed {provider}" if removed else f"{provider} was not registered")


# -- setup ---------------------------------------------------------------------


@main.group()
def setup() -> None:
    """Stage 0 inspection and Stage 1 setup checks."""


def _run(path, branch, plan, baseline, scope_tests, with_keys):
    from .setup.run import run_setup  # noqa: PLC0415

    base = None
    if baseline:
        base = json.loads(Path(baseline).read_text())["results"]
    return run_setup(
        Path(path), branch=branch, plan_path=Path(plan) if plan else None,
        store=KeyStore() if with_keys else None, run_scope_tests=scope_tests, baseline=base,
    )


@setup.command("inspect")
@click.argument("path", default=".", type=click.Path(exists=True, file_okay=False))
@click.option("--branch", help="The branch that is deployed.")
@click.option("--json", "as_json", is_flag=True)
def setup_inspect(path, branch, as_json):
    """Stage 0: read-only stack map and audit findings."""
    result = _run(path, branch, None, None, False, False)
    if as_json:
        say(json.dumps({k: result[k] for k in ("git", "entry_points", "profile", "services",
                                               "findings")}, indent=2, default=str))
        return
    from .report.text import stack_map  # noqa: PLC0415

    say(stack_map(result))


@setup.command("check")
@click.argument("path", default=".", type=click.Path(exists=True, file_okay=False))
@click.option("--branch", help="The branch that is deployed.")
@click.option("--plan", type=click.Path(exists=True, dir_okay=False),
              help="proving-ground.toml (default: <path>/proving-ground.toml)")
@click.option("--baseline", type=click.Path(exists=True, dir_okay=False),
              help="A previous setup.json; checks that failed there and pass now show as Fixed.")
@click.option("--scope-test", "scope_tests", is_flag=True, help="Run key scope tests too.")
@click.option("--no-keys", is_flag=True, help="Skip the key status table.")
@click.option("--out", type=click.Path(file_okay=False), default="pg-out",
              help="Folder for setup.json and SetupCheck.html")
@click.option("--json", "as_json", is_flag=True, help="Print the JSON result.")
def setup_check(path, branch, plan, baseline, scope_tests, no_keys, out, as_json):
    """Stage 1: run every setup check on every incumbent and candidate."""
    from .report.setup import render_setup  # noqa: PLC0415
    from .report.text import summary  # noqa: PLC0415

    result = _run(path, branch, plan, baseline, scope_tests, not no_keys)
    out_dir = Path(out)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "setup.json").write_text(json.dumps(result, indent=2, default=str))
    (out_dir / "SetupCheck.html").write_text(render_setup(result))
    if as_json:
        say(json.dumps(result, indent=2, default=str))
    else:
        say(summary(result))
        say(f"\nreport: {out_dir / 'SetupCheck.html'}")
    failing = [r for r in result["results"] if r["status"] == "fail"]
    sys.exit(1 if failing else 0)


if __name__ == "__main__":
    main()
