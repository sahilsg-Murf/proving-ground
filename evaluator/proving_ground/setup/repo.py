"""Stage 0: read a repository without running it.

Finds the entry point the worker runs, the services it builds, and the audit
traps from the dry run on Murf's own agent: a stale default branch, look-alike
folders, code loaded at run time and metric labels that misreport the voice.
Never opens ``.env`` files.
"""

from __future__ import annotations

import re
import shlex
import shutil
import subprocess
import tarfile
import tempfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from ..catalog import Catalog
from .model import FieldValue, Finding, Location, ServiceConfig
from .pyscan import PER_TURN_FN, FileScan, commented_mock_imports, scan_source

SKIP_DIRS = {".git", ".venv", "venv", "env", "node_modules", "__pycache__", ".mypy_cache",
             ".pytest_cache", ".ruff_cache", "dist", "build", ".tox", "site-packages"}
LOOKALIKE = {"poc", "pocs", "proof_of_concept", "prototype", "prototypes", "example", "examples",
             "sample", "samples", "demo", "demos", "experiment", "experiments", "experimental",
             "sandbox", "old", "legacy", "archive", "scratch", "playground", "spikes", "spike"}
VENDORED = {"vendor", "vendored", "third_party", "thirdparty", "external", "subtrees", "_vendor"}
TESTS = {"tests", "test"}
AMD_HINT = re.compile(r"(^|[_/.])(amd|answering|voicemail)", re.I)
PROD_BRANCH = re.compile(r"(^|/)(prod|production|release|deploy|live)([-/_]|$)", re.I)
SSML_HINT = re.compile(r"<speak|<break|<prosody|<say-as|<phoneme|\[(laughs|sighs|whispers)\]", re.I)
AUDIO_EXT = {".wav", ".mp3", ".ulaw", ".mulaw", ".alaw", ".ogg", ".flac"}

# Framework facts (not vendor facts): what a telephony serializer puts on the line.
SERIALIZER_LINE = {
    "TwilioFrameSerializer": ("mulaw", 8000),
    "PlivoFrameSerializer": ("mulaw", 8000),
    "TelnyxFrameSerializer": ("mulaw", 8000),
    "ExotelFrameSerializer": ("pcm", 8000),
}


@dataclass
class FrameworkProfile:
    frameworks: set[str] = field(default_factory=set)
    line: tuple[str, int] | None = None
    line_source: str = ""
    pipeline_out_rate: int | None = None
    pipeline_in_rate: int | None = None
    preemptive_generation: bool = False
    sip: bool = False


@dataclass
class RepoScan:
    root: Path
    files: dict[str, FileScan]
    entry_points: list[str]
    entry_source: str
    reachable: set[str]
    services: list[ServiceConfig]
    findings: list[Finding]
    framework: FrameworkProfile
    prompt_texts: list[str]
    git: dict

    def primary_services(self) -> list[ServiceConfig]:
        return [s for s in self.services if s.role in {"primary", "fallback"}]


def _rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def _iter_files(root: Path):
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        if path.name.startswith(".env"):
            continue  # never read .env files
        if path.is_file():
            yield path


def _segment_kind(rel: str) -> str | None:
    parts = [p.lower() for p in PurePosixPath(rel).parts[:-1]]
    for p in parts:
        if p in VENDORED:
            return "vendored"
    for p in parts:
        if p in LOOKALIKE or p.startswith(("poc_", "poc-", "old_", "old-")):
            return "lookalike"
    for p in parts:
        if p in TESTS:
            return "tests"
    return None


# -- entry points ------------------------------------------------------------


def _entry_from_command(cmd: str) -> list[str]:
    try:
        tokens = shlex.split(cmd)
    except ValueError:
        tokens = cmd.split()
    out = []
    for i, tok in enumerate(tokens):
        tok = tok.strip('[],"\'')
        if tok.endswith(".py"):
            out.append(tok.lstrip("./"))
        if tok == "-m" and i + 1 < len(tokens):
            out.append(tokens[i + 1].strip('[],"\'').replace(".", "/") + ".py")
    return out


def _declared_entry_points(root: Path) -> list[str]:
    found: list[str] = []
    for path in _iter_files(root):
        rel = _rel(root, path)
        if _segment_kind(rel) in {"lookalike", "vendored", "tests"}:
            continue
        name = path.name
        if name == "Dockerfile" or name.startswith("Dockerfile.") or name == "Procfile":
            text = path.read_text(errors="replace")
            for line in text.splitlines():
                s = line.strip()
                if re.match(r"^(CMD|ENTRYPOINT)\b", s) or (name == "Procfile" and ":" in s):
                    cmd = re.sub(r"^(CMD|ENTRYPOINT)\s*", "", s)
                    if name == "Procfile":
                        cmd = s.split(":", 1)[1]
                    base = PurePosixPath(rel).parent
                    for e in _entry_from_command(cmd):
                        cand = (base / e).as_posix() if str(base) != "." else e
                        found.append(cand)
    return found


def _module_index(files: dict[str, FileScan]) -> dict[str, list[str]]:
    index: dict[str, list[str]] = {}
    for rel in files:
        parts = list(PurePosixPath(rel).with_suffix("").parts)
        if parts and parts[-1] == "__init__":
            parts = parts[:-1]
        for i in range(len(parts)):
            index.setdefault(".".join(parts[i:]), []).append(rel)
    return index


def _resolve_import(importer: str, module: str, index: dict[str, list[str]]) -> list[str]:
    if module.startswith("."):
        level = len(module) - len(module.lstrip("."))
        pkg = list(PurePosixPath(importer).parent.parts)
        if level > 1:
            pkg = pkg[: len(pkg) - (level - 1)]
        rest = module.lstrip(".")
        module = ".".join(pkg + ([rest] if rest else []))
    hits = index.get(module, [])
    if not hits:
        return []
    importer_dir = PurePosixPath(importer).parent.as_posix()
    hits = sorted(hits, key=lambda h: (not h.startswith(importer_dir), len(h)))
    return hits[:1]


def _reachable(entry_points: list[str], files: dict[str, FileScan]) -> set[str]:
    index = _module_index(files)
    seen: set[str] = set()
    stack = [e for e in entry_points if e in files]
    while stack:
        rel = stack.pop()
        if rel in seen:
            continue
        seen.add(rel)
        scan = files[rel]
        candidates = set(scan.imported_modules) | set(scan.imports.values())
        for mod in candidates:
            for hit in _resolve_import(rel, mod, index):
                if hit not in seen:
                    stack.append(hit)
            # also every package __init__ on the way
            parts = mod.lstrip(".").split(".")
            for i in range(1, len(parts)):
                for hit in _resolve_import(rel, ".".join(parts[:i]), index):
                    if hit not in seen:
                        stack.append(hit)
    return seen


# -- git ---------------------------------------------------------------------


def _git(root: Path, *args: str) -> str | None:
    try:
        proc = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                              timeout=20, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return proc.stdout.strip() if proc.returncode == 0 else None


def git_info(root: Path, deployed_branch: str | None, entry_points: list[str]) -> tuple[dict,
                                                                                         list[Finding]]:
    info: dict = {}
    findings: list[Finding] = []
    if _git(root, "rev-parse", "--is-inside-work-tree") != "true":
        return {"is_repo": False}, findings
    info["is_repo"] = True
    head = _git(root, "rev-parse", "--abbrev-ref", "HEAD")
    info["head"] = head
    info["commit"] = _git(root, "rev-parse", "--short", "HEAD")
    branches = (_git(root, "for-each-ref", "--format=%(refname:short)", "refs/heads",
                     "refs/remotes") or "").split()
    branches = [b for b in branches if not b.endswith("/HEAD")]
    info["branches"] = branches
    default = None
    origin_head = _git(root, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    if origin_head:
        default = origin_head
    else:
        for cand in ("main", "master", "develop"):
            if cand in branches:
                default = cand
                break
    info["default_branch"] = default

    if not deployed_branch:
        prodlike = [b for b in branches if PROD_BRANCH.search(b) and b != head]
        if prodlike:
            findings.append(Finding(
                code="deployed_branch_unknown",
                severity="decide",
                title="Which branch is deployed?",
                detail=f"Auditing {head}, but these branches look deployable: "
                       f"{', '.join(prodlike)}. The default branch may not be what runs.",
                fix="Confirm the deployed branch and rerun with --branch <name>.",
            ))
        return info, findings

    if deployed_branch not in branches:
        findings.append(Finding(
            code="deployed_branch_missing", severity="fail",
            title=f"Deployed branch {deployed_branch} not found",
            detail="Fetch it before the audit.", fix=f"git fetch origin {deployed_branch}"))
        return info, findings
    info["deployed_branch"] = deployed_branch
    if head != deployed_branch and _git(root, "rev-parse", "HEAD") != _git(
            root, "rev-parse", deployed_branch):
        findings.append(Finding(
            code="other_branch_checked_out", severity="info",
            title=f"Checked out {head}, but {deployed_branch} is deployed",
            detail=f"Audited {deployed_branch} from git; the checkout was left alone. Open pull "
                   f"requests against {deployed_branch}."))
    if default and default != deployed_branch:
        behind = _git(root, "rev-list", "--count", f"{default}..{deployed_branch}")
        ahead = _git(root, "rev-list", "--count", f"{deployed_branch}..{default}")
        info["default_behind"] = int(behind or 0)
        info["default_ahead"] = int(ahead or 0)
        if behind and int(behind) > 0:
            missing = [e for e in entry_points
                       if _git(root, "cat-file", "-e", f"{default}:{e}") is None]
            detail = (f"{default} is {behind} commits behind {deployed_branch}"
                      + (f" and lacks {', '.join(missing)}" if missing else "") + ".")
            findings.append(Finding(
                code="stale_default_branch", severity="warn",
                title="Default branch is behind the deployed branch",
                detail=detail + " An audit of the default branch would describe an agent that "
                                "does not run.",
                fix=f"Audit {deployed_branch}; open pull requests against it."))
    return info, findings


# -- assembly ----------------------------------------------------------------


def _fields_for(binding, call) -> dict[str, FieldValue]:
    out = {}
    for canonical, paths in binding.fields.items():
        for p in paths:
            if p in call.kwargs:
                out[canonical] = call.kwargs[p]
                break
    return out


def _export_branch(root: Path, branch: str) -> Path | None:
    """Copy a branch's tree out of git into a temp folder, without touching the checkout."""
    dest = Path(tempfile.mkdtemp(prefix="pg-branch-"))
    archive = dest / "tree.tar"
    try:
        proc = subprocess.run(["git", "-C", str(root), "archive", "--format=tar", "-o",
                               str(archive), branch], capture_output=True, timeout=120,
                              check=False)
        if proc.returncode != 0:
            shutil.rmtree(dest, ignore_errors=True)
            return None
        tree = dest / "tree"
        with tarfile.open(archive) as tar:
            tar.extractall(tree, filter="data")
        archive.unlink()
        return tree
    except (OSError, subprocess.TimeoutExpired, tarfile.TarError):
        shutil.rmtree(dest, ignore_errors=True)
        return None


def analyse_repo(root: Path, catalog: Catalog, deployed_branch: str | None = None,
                 entry_points: list[str] | None = None) -> RepoScan:
    """Analyse the deployed branch. If another branch is checked out, read the deployed
    branch's tree from git instead of the working copy, and leave the checkout alone."""
    root = root.resolve()
    if deployed_branch:
        head = _git(root, "rev-parse", "HEAD")
        target = _git(root, "rev-parse", "--verify", "--quiet", f"{deployed_branch}^{{commit}}")
        if head and target and head != target:
            tree = _export_branch(root, deployed_branch)
            if tree is not None:
                try:
                    scan = _analyse(tree, catalog, entry_points)
                finally:
                    shutil.rmtree(tree.parent, ignore_errors=True)
                scan.root = root
                git, git_findings = git_info(root, deployed_branch, scan.entry_points)
                git["audited_from"] = f"{deployed_branch} (read from git; checkout untouched)"
                scan.git = git
                scan.findings = git_findings + scan.findings
                return scan
    scan = _analyse(root, catalog, entry_points)
    git, git_findings = git_info(root, deployed_branch, scan.entry_points)
    scan.git = git
    scan.findings = git_findings + scan.findings
    return scan


def _analyse(root: Path, catalog: Catalog, entry_points: list[str] | None) -> RepoScan:
    files: dict[str, FileScan] = {}
    other_texts: list[str] = []
    audio_files: list[str] = []
    commented: list[tuple[str, Location]] = []
    for path in _iter_files(root):
        rel = _rel(root, path)
        if path.suffix == ".py":
            source = path.read_text(errors="replace")
            files[rel] = scan_source(rel, source)
            if _segment_kind(rel) not in {"vendored"}:
                commented.extend(commented_mock_imports(rel, source))
        elif path.suffix in {".txt", ".md", ".j2", ".jinja", ".prompt"} and "prompt" in rel.lower():
            other_texts.append(path.read_text(errors="replace"))
        elif path.suffix.lower() in AUDIO_EXT and _segment_kind(rel) is None:
            audio_files.append(rel)

    findings: list[Finding] = []

    # Entry points
    source = "given"
    if not entry_points:
        entry_points = [e for e in _declared_entry_points(root) if e in files]
        source = "Dockerfile/Procfile"
    if not entry_points:
        markers = []
        for rel, scan in files.items():
            if _segment_kind(rel):
                continue
            runs_worker = any(c.qualname.endswith("cli.run_app") for c in scan.calls)
            runs_pipeline = scan.has_main_guard and any(
                "PipelineRunner" in c.qualname or c.qualname.startswith("pipecat.runner")
                for c in scan.calls)
            if runs_worker or runs_pipeline:
                markers.append(rel)
        entry_points = markers
        source = "code markers"
    if not entry_points:
        findings.append(Finding(
            code="no_entry_point", severity="decide", title="Entry point not found",
            detail="No Dockerfile, Procfile or framework run call outside example folders.",
            fix="Ask the team which file the worker runs."))
    reachable = _reachable(entry_points, files)

    # Framework profile
    fw = FrameworkProfile()
    for rel, scan in files.items():
        if rel not in reachable:
            continue
        for call in scan.calls:
            name = call.qualname.rsplit(".", 1)[-1]
            if call.qualname.startswith("pipecat"):
                fw.frameworks.add("pipecat")
            if call.qualname.startswith("livekit"):
                fw.frameworks.add("livekit")
            if name in SERIALIZER_LINE and fw.line is None:
                fw.line = SERIALIZER_LINE[name]
                fw.line_source = f"{name} in {rel}"
            if name == "PipelineParams":
                for k, attr in (("audio_out_sample_rate", "pipeline_out_rate"),
                                ("audio_in_sample_rate", "pipeline_in_rate")):
                    fv = call.kwargs.get(k)
                    if fv and fv.resolved and isinstance(fv.value, int):
                        setattr(fw, attr, fv.value)
            if name == "AgentSession":
                fv = call.kwargs.get("preemptive_generation")
                if fv and fv.value is True:
                    fw.preemptive_generation = True
            if "sip" in call.qualname.lower() or "SIP" in name:
                fw.sip = True
        for mod in scan.imported_modules:
            if mod.startswith("pipecat"):
                fw.frameworks.add("pipecat")
            if mod.startswith("livekit"):
                fw.frameworks.add("livekit")

    # Services from framework bindings
    services: list[ServiceConfig] = []
    by_node: dict[int, ServiceConfig] = {}
    seq = 0
    for rel, scan in files.items():
        kind = _segment_kind(rel)
        for call in scan.calls:
            binding = catalog.match(call.qualname)
            if binding is None:
                continue
            seq += 1
            role = "primary"
            if kind == "tests":
                continue
            if rel not in reachable or kind in {"lookalike", "vendored"}:
                role = "unreachable"
            elif binding.arm == "stt" and (AMD_HINT.search(rel) or
                                           AMD_HINT.search(call.function or "")):
                role = "amd"
            svc = ServiceConfig(
                id=f"{binding.arm}:{binding.vendor}:{rel}:{call.location.line}",
                arm=binding.arm,
                vendor=binding.vendor,
                binding=binding.key,
                framework=binding.framework,
                transport=binding.transport,
                fields=_fields_for(binding, call),
                location=call.location,
                role=role,
                per_turn=call.in_loop or bool(call.function and PER_TURN_FN.search(call.function)),
                per_turn_in=call.function if (call.function and PER_TURN_FN.search(call.function))
                else ("a loop" if call.in_loop else None),
                variant=binding.variant,
            )
            services.append(svc)
            by_node[call.node_id] = svc

    # Wrappers: StreamAdapter and FallbackAdapter (framework facts)
    for scan in files.values():
        for call in scan.calls:
            name = call.qualname.rsplit(".", 1)[-1]
            if name == "StreamAdapter":
                for nid in call.positional:
                    if nid in by_node:
                        by_node[nid].wrapped_by = "StreamAdapter"
            if name == "FallbackAdapter":
                children = [by_node[n] for n in call.positional if n in by_node]
                for i, child in enumerate(children):
                    if child.role == "primary" and i > 0:
                        child.role = "fallback"
                    child.notes.append(f"in a FallbackAdapter, position {i + 1} of {len(children)}")

    # Hand-written clients found by endpoint URL
    for rel, scan in files.items():
        kind = _segment_kind(rel)
        if kind == "tests":
            continue
        used_in_bindings = {
            fv.value for s in services if s.location and s.location.file == rel
            for fv in s.fields.values() if isinstance(fv.value, str)
        }
        for url, loc in scan.endpoint_uses:
            hit = catalog.vendor_for_url(url)
            if not hit or url in used_in_bindings:
                continue
            spec, transport = hit
            fn_sends = [v for k, v in scan.dict_sends.items()]
            order = None
            co = spec.get("context_order")
            if co:
                for sends in fn_sends:
                    first_cfg = next((ln for ln, keys in sends if co["config_key"] in keys), None)
                    first_txt = next((ln for ln, keys in sends if co["text_key"] in keys
                                      and co["config_key"] not in keys), None)
                    if first_txt is not None and (first_cfg is None or first_txt < first_cfg):
                        order = "text_first"
                        break
                    if first_cfg is not None and first_txt is not None:
                        order = "config_first"
            per_turn_fn = next((c.function for c in scan.connects
                                if c.function and PER_TURN_FN.search(c.function)), None)
            role = "primary" if (rel in reachable and kind is None) else "unreachable"
            svc = ServiceConfig(
                id=f"{spec.arm}:{spec.vendor}:{rel}:{loc.line}",
                arm=spec.arm, vendor=spec.vendor, binding=f"endpoint:{url}",
                framework="custom", transport=transport,
                fields={"host": FieldValue(value=url, raw=repr(url))},
                location=loc, role=role, per_turn=per_turn_fn is not None,
                per_turn_in=per_turn_fn,
            )
            if order:
                svc.fields["context_order"] = FieldValue(value=order, raw="")
            services.append(svc)

    # Findings: look-alike folders with agent code
    lookalike_dirs: dict[str, list[ServiceConfig]] = {}
    for svc in services:
        if svc.role == "unreachable" and svc.location:
            top = PurePosixPath(svc.location.file).parts
            kind = _segment_kind(svc.location.file)
            key = "/".join(top[: next((i for i, p in enumerate(top)
                                       if p.lower() in LOOKALIKE | VENDORED), 0) + 1])
            lookalike_dirs.setdefault(f"{key} ({kind or 'not imported'})", []).append(svc)
    for d, svcs in sorted(lookalike_dirs.items()):
        findings.append(Finding(
            code="lookalike_folder", severity="warn",
            title=f"Look-alike agent code in {d}",
            detail="Builds " + ", ".join(sorted({f"{s.vendor} {s.arm.upper()}" for s in svcs}))
                   + ", but the entry point never imports it. Ignored by every check.",
            locations=[s.location for s in svcs if s.location]))

    for rel, scan in sorted(files.items()):
        if _segment_kind(rel) in {"vendored", "tests"}:
            continue
        for what, loc in scan.runtime_loads:
            findings.append(Finding(
                code="runtime_loaded", severity="decide",
                title="Code or prompts loaded at run time",
                detail=f"{what}. The repo cannot show what runs; ask the team for an export.",
                locations=[loc]))
        for name, loc in scan.secrets:
            findings.append(Finding(
                code="hardcoded_secret", severity="fail",
                title="Key hard-coded in source",
                detail=f"{name} is a literal (value not shown). Rotate it and load it from the "
                       f"environment or a secrets manager.",
                locations=[loc], fix="Rotate the key; replace the literal with os.environ[...]"))
        if scan.syntax_error:
            findings.append(Finding(code="syntax_error", severity="info",
                                    title=f"Could not parse {rel}", detail=scan.syntax_error))

    for what, loc in commented:
        findings.append(Finding(
            code="mock_by_comment", severity="warn",
            title="Tools switched between mock and live by commenting out an import",
            detail=f"`# {what}`. Simulation needs a mock flag first, in its own pull request.",
            locations=[loc], fix="Add a PG_MOCK_TOOLS flag (PR before simulation)."))

    # Metric labels that read a different config key than the service uses
    used_paths = {}
    for svc in services:
        if svc.role in {"primary", "fallback"}:
            for fname in ("voice", "model"):
                fv = svc.field(fname)
                if fv and fv.config_path:
                    used_paths.setdefault(fname, set()).add(fv.config_path)
    for rel, scan in files.items():
        if rel not in reachable:
            continue
        for label, fv, loc in scan.metric_labels:
            base = label.lower().removeprefix("tts_").removeprefix("stt_")
            base = "voice" if base == "voice_id" else base
            paths = used_paths.get(base)
            if fv.config_path and paths and fv.config_path not in paths:
                built = " or ".join(_fmt_path(p) for p in sorted(paths))
                findings.append(Finding(
                    code="metric_label_mismatch", severity="fail",
                    title=f"Metrics label '{label}' misreports the {base}",
                    detail=f"The label reads {_fmt_path(fv.config_path)}, but the service is "
                           f"built from {built}. Every comparison by {base} would be wrong.",
                    locations=[loc],
                    fix=f"Label from the value passed to the provider ({built})."))

    # Two plugins for the same vendor
    groups: dict[tuple[str, str], set[str]] = {}
    for svc in services:
        if svc.framework != "custom":
            groups.setdefault((svc.arm, svc.vendor), set()).add(svc.binding)
    for (arm, vendor), bindings in sorted(groups.items()):
        if len(bindings) > 1:
            prod = sorted({s.binding for s in services if s.arm == arm and s.vendor == vendor
                           and s.role in {"primary", "fallback"}})
            findings.append(Finding(
                code="two_plugins", severity="info",
                title=f"Two {vendor} {arm.upper()} integrations in the repo",
                detail=f"Found {', '.join(sorted(bindings))}. Production imports "
                       f"{', '.join(prod) or 'none of them'}."))

    for svc in services:
        if svc.role == "amd":
            findings.append(Finding(
                code="amd_stream", severity="info",
                title="Second STT stream for answering-machine detection",
                detail=f"{svc.vendor} STT in {svc.location}. Left alone; only the conversation "
                       "STT is tested.", locations=[svc.location] if svc.location else []))
        if svc.role == "fallback":
            findings.append(Finding(
                code="fallback_chain", severity="info",
                title=f"{svc.vendor} is a fallback {svc.arm.upper()}",
                detail="Keep the chain; place the candidate deliberately.",
                locations=[svc.location] if svc.location else []))

    prompt_texts = other_texts + [t for rel, s in files.items() if rel in reachable
                                  for t in s.prompt_texts]
    if any(SSML_HINT.search(t) for t in prompt_texts):
        findings.append(Finding(
            code="markup_in_prompt", severity="info",
            title="SSML or vendor markup in agent text",
            detail="Map or strip it per vendor; flag tags with no equivalent."))
    if audio_files:
        findings.append(Finding(
            code="prerendered_audio", severity="info",
            title=f"{len(audio_files)} pre-rendered audio file(s)",
            detail="Cached prompts are left alone: " + ", ".join(audio_files[:5])))
    if fw.preemptive_generation:
        findings.append(Finding(
            code="preemptive_generation", severity="info",
            title="Preemptive generation is on",
            detail="Expect up to twice the TTS calls in shadow; size concurrency for it."))

    return RepoScan(root=root, files=files, entry_points=entry_points, entry_source=source,
                    reachable=reachable, services=services, findings=findings, framework=fw,
                    prompt_texts=prompt_texts, git={})


def _fmt_path(path: tuple[str, ...]) -> str:
    return "config" + "".join(f"[{p!r}]" for p in path)
