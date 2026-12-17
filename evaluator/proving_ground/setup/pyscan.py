"""Scan one Python file with ``ast``. Nothing is imported or executed.

The scanner is vendor-neutral: it records every call whose fully-qualified name
the catalogue recognises, plus framework-level signals (entry points, pipeline
sample rates, wrappers) and repo hygiene signals (hard-coded secrets, run-time
loading, metric labels). It never records the value of a hard-coded secret.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field

from .model import FieldValue, Location

PER_TURN_FN = re.compile(
    r"(turn|utterance|speak|say|synthes|on_user|on_agent|on_message|process_frame|"
    r"handle_text|tts_node|llm_node|on_transcript|respond|reply)",
    re.I,
)
METRIC_FN = re.compile(
    r"(metric|label|gauge|counter|histogram|observe|set_attribute|set_tag|track|emit|record)",
    re.I,
)
LABEL_KEYS = re.compile(r"^(tts_|stt_)?(voice|voice_id|vendor|provider|model)$", re.I)
SECRET_KW = re.compile(r"^(api_?key|token|secret|password|auth_token|access_key)$", re.I)
SECRET_NAME = re.compile(r"(API_?KEY|_KEY|_TOKEN|_SECRET|PASSWORD)$")
PROMPT_NAME = re.compile(r"(PROMPT|INSTRUCTION|SYSTEM_MESSAGE)", re.I)
RUNTIME_LOAD_ATTRS = {
    "get_object": "S3 get_object",
    "download_file": "S3 download_file",
    "download_fileobj": "S3 download_fileobj",
    "download_as_text": "GCS download_as_text",
    "download_as_bytes": "GCS download_as_bytes",
}
URL_RE = re.compile(r"^(wss?|https?)://", re.I)


@dataclass
class RawCall:
    qualname: str
    kwargs: dict[str, FieldValue]
    nested: dict[str, str]  # kwarg path -> qualname of a nested call
    location: Location
    in_loop: bool
    function: str | None
    node_id: int
    positional: list = field(default_factory=list)  # ids of positional Call args


@dataclass
class FileScan:
    path: str
    imports: dict[str, str] = field(default_factory=dict)  # alias -> qualname
    imported_modules: list[str] = field(default_factory=list)  # absolute or relative
    calls: list[RawCall] = field(default_factory=list)
    endpoint_uses: list[tuple[str, Location]] = field(default_factory=list)
    dict_sends: dict[str, list[tuple[int, frozenset]]] = field(default_factory=dict)
    connects: list[Location] = field(default_factory=list)
    runtime_loads: list[tuple[str, Location]] = field(default_factory=list)
    secrets: list[tuple[str, Location]] = field(default_factory=list)
    metric_labels: list[tuple[str, FieldValue, Location]] = field(default_factory=list)
    prompt_texts: list[str] = field(default_factory=list)
    has_main_guard: bool = False
    syntax_error: str | None = None


def _const(node):
    if isinstance(node, ast.Constant):
        return True, node.value
    if isinstance(node, ast.List | ast.Tuple):
        out = []
        for elt in node.elts:
            ok, v = _const(elt)
            if not ok:
                return False, None
            out.append(v)
        return True, out
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        ok, v = _const(node.operand)
        if ok and isinstance(v, int | float):
            return True, -v
    return False, None


def _dotted(node) -> str | None:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


class _Scanner(ast.NodeVisitor):
    def __init__(self, scan: FileScan, source: str) -> None:
        self.scan = scan
        self.source = source
        self.module_assigns: dict[str, ast.AST] = {}
        self.fn_stack: list[tuple[str, dict[str, ast.AST]]] = []
        self.loop_depth = 0

    # -- name resolution ---------------------------------------------------

    def qualname(self, func: ast.AST) -> str | None:
        dotted = _dotted(func)
        if not dotted:
            return None
        head, _, rest = dotted.partition(".")
        base = self.scan.imports.get(head)
        if base is None:
            return dotted
        return f"{base}.{rest}" if rest else base

    def lookup(self, name: str) -> ast.AST | None:
        for _, scope in reversed(self.fn_stack):
            if name in scope:
                return scope[name]
        return self.module_assigns.get(name)

    def config_path(self, node) -> tuple[str, ...] | None:
        keys: list[str] = []
        while True:
            if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant):
                keys.append(str(node.slice.value))
                node = node.value
            elif (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "get"
                and node.args
                and isinstance(node.args[0], ast.Constant)
            ):
                keys.append(str(node.args[0].value))
                node = node.func.value
            else:
                break
        if keys and isinstance(node, ast.Name | ast.Attribute):
            return tuple(reversed(keys))
        return None

    def resolve(self, node, depth: int = 0) -> FieldValue:
        raw = ast.get_source_segment(self.source, node) or ""
        ok, value = _const(node)
        if ok:
            return FieldValue(value=value, raw=raw)
        if depth > 5:
            return FieldValue(raw=raw, resolved=False)
        if isinstance(node, ast.Name):
            target = self.lookup(node.id)
            if target is not None:
                fv = self.resolve(target, depth + 1)
                fv.raw = raw
                return fv
            return FieldValue(raw=raw, resolved=False)
        if isinstance(node, ast.Attribute):
            dotted = _dotted(node) or ""
            head = dotted.split(".")[0]
            if head.endswith("Language") or dotted.startswith("Language."):
                return FieldValue(value=f"Language.{node.attr}", raw=raw)
            return FieldValue(raw=raw, resolved=False)
        if isinstance(node, ast.Call):
            q = self.qualname(node.func) or ""
            if q in {"os.getenv", "os.environ.get"} and node.args:
                ok, var = _const(node.args[0])
                default = FieldValue(value=None)
                if len(node.args) > 1:
                    default = self.resolve(node.args[1], depth + 1)
                return FieldValue(
                    value=default.value,
                    raw=raw,
                    resolved=default.value is not None,
                    env=str(var) if ok else None,
                )
            path = self.config_path(node)
            if path:
                return FieldValue(raw=raw, resolved=False, config_path=path)
            return FieldValue(raw=raw, resolved=False)
        if isinstance(node, ast.Subscript):
            if _dotted(node.value) == "os.environ" and isinstance(node.slice, ast.Constant):
                return FieldValue(raw=raw, resolved=False, env=str(node.slice.value))
            path = self.config_path(node)
            return FieldValue(raw=raw, resolved=False, config_path=path)
        return FieldValue(raw=raw, resolved=False)

    def location(self, node) -> Location:
        fn = self.fn_stack[-1][0] if self.fn_stack else None
        return Location(self.scan.path, getattr(node, "lineno", 0), fn)

    # -- imports -----------------------------------------------------------

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.scan.imports[alias.asname or alias.name.split(".")[0]] = (
                alias.name if alias.asname else alias.name.split(".")[0]
            )
            self.scan.imported_modules.append(alias.name)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        module = "." * node.level + (node.module or "")
        self.scan.imported_modules.append(module)
        for alias in node.names:
            if alias.name == "*":
                continue
            base = module.lstrip(".") if node.level == 0 else module
            self.scan.imports[alias.asname or alias.name] = f"{base}.{alias.name}".lstrip(".")
            if node.level or not node.module:
                self.scan.imported_modules.append(f"{module}.{alias.name}" if node.module
                                                  else module + alias.name)

    # -- scopes ------------------------------------------------------------

    def _visit_fn(self, node) -> None:
        self.fn_stack.append((node.name, {}))
        saved = self.loop_depth
        self.loop_depth = 0
        self._dict_keys_in_fn(node)
        self.generic_visit(node)
        self.loop_depth = saved
        self.fn_stack.pop()

    visit_FunctionDef = _visit_fn
    visit_AsyncFunctionDef = _visit_fn

    def _loop(self, node) -> None:
        self.loop_depth += 1
        self.generic_visit(node)
        self.loop_depth -= 1

    visit_For = _loop
    visit_AsyncFor = _loop
    visit_While = _loop

    def visit_Assign(self, node: ast.Assign) -> None:
        for target in node.targets:
            if isinstance(target, ast.Name):
                scope = self.fn_stack[-1][1] if self.fn_stack else self.module_assigns
                scope[target.id] = node.value
                self._check_secret_name(target.id, node.value)
                self._check_prompt(target.id, node.value)
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if isinstance(node.target, ast.Name) and node.value is not None:
            scope = self.fn_stack[-1][1] if self.fn_stack else self.module_assigns
            scope[node.target.id] = node.value
            self._check_secret_name(node.target.id, node.value)
            self._check_prompt(node.target.id, node.value)
        self.generic_visit(node)

    def visit_If(self, node: ast.If) -> None:
        test = node.test
        if (
            isinstance(test, ast.Compare)
            and isinstance(test.left, ast.Name)
            and test.left.id == "__name__"
            and test.comparators
            and isinstance(test.comparators[0], ast.Constant)
            and test.comparators[0].value == "__main__"
        ):
            self.scan.has_main_guard = True
        self.generic_visit(node)

    # -- signals -----------------------------------------------------------

    def _check_secret_name(self, name: str, value) -> None:
        if (SECRET_NAME.search(name) and isinstance(value, ast.Constant)
                and isinstance(value.value, str) and len(value.value) >= 8):
            self.scan.secrets.append((name, self.location(value)))

    def _check_prompt(self, name: str, value) -> None:
        if PROMPT_NAME.search(name):
            ok, text = _const(value)
            if ok and isinstance(text, str):
                self.scan.prompt_texts.append(text)
            elif isinstance(value, ast.JoinedStr):
                parts = [v.value for v in value.values if isinstance(v, ast.Constant)]
                self.scan.prompt_texts.append("".join(map(str, parts)))

    def _dict_keys_in_fn(self, fn) -> None:
        sends = []
        for sub in ast.walk(fn):
            if isinstance(sub, ast.Dict):
                keys = frozenset(
                    k.value for k in sub.keys if isinstance(k, ast.Constant) and isinstance(
                        k.value, str)
                )
                if keys:
                    sends.append((sub.lineno, keys))
        if sends:
            self.scan.dict_sends[f"{fn.name}@{fn.lineno}"] = sorted(sends, key=lambda s: s[0])

    def visit_Constant(self, node: ast.Constant) -> None:
        if isinstance(node.value, str) and URL_RE.match(node.value):
            self.scan.endpoint_uses.append((node.value, self.location(node)))

    def visit_JoinedStr(self, node: ast.JoinedStr) -> None:
        # f"wss://host/path?model={m}" -> keep the literal prefix for endpoint matching
        head = "".join(
            v.value for v in node.values if isinstance(v, ast.Constant) and isinstance(v.value, str)
        )
        if URL_RE.match(head):
            first = node.values[0]
            prefix = first.value if isinstance(first, ast.Constant) else head
            self.scan.endpoint_uses.append((str(prefix).split("?")[0], self.location(node)))
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        q = self.qualname(node.func) or ""
        last = q.rsplit(".", 1)[-1]
        loc = self.location(node)

        if isinstance(node.func, ast.Attribute) and node.func.attr in RUNTIME_LOAD_ATTRS:
            what = RUNTIME_LOAD_ATTRS[node.func.attr]
            detail = []
            for kw in node.keywords:
                if kw.arg in {"Bucket", "Key"}:
                    fv = self.resolve(kw.value)
                    detail.append(f"{kw.arg}={fv.value if fv.resolved else fv.raw}")
            self.scan.runtime_loads.append((f"{what} {' '.join(detail)}".strip(), loc))
        if q in {"exec", "eval"} or (q == "importlib.import_module" and node.args and not
                                      isinstance(node.args[0], ast.Constant)):
            self.scan.runtime_loads.append((f"{q}() on a value built at run time", loc))
        if last in {"connect", "ws_connect"} and ("websocket" in q.lower() or "aiohttp" in q or
                                                  last == "ws_connect"):
            self.scan.connects.append(loc)

        for kw in node.keywords:
            if (kw.arg and SECRET_KW.match(kw.arg) and isinstance(kw.value, ast.Constant)
                    and isinstance(kw.value.value, str) and kw.value.value):
                self.scan.secrets.append((kw.arg, loc))
            if kw.arg in {"instructions", "system_prompt", "system_instruction"}:
                ok, text = _const(kw.value)
                if not ok and isinstance(kw.value, ast.Name):
                    target = self.lookup(kw.value.id)
                    ok, text = _const(target) if target is not None else (False, None)
                if ok and isinstance(text, str):
                    self.scan.prompt_texts.append(text)

        if METRIC_FN.search(last or ""):
            for kw in node.keywords:
                if kw.arg and LABEL_KEYS.match(kw.arg):
                    self.scan.metric_labels.append((kw.arg, self.resolve(kw.value), loc))
            for arg in node.args:
                if isinstance(arg, ast.Dict):
                    for k, v in zip(arg.keys, arg.values, strict=False):
                        if isinstance(k, ast.Constant) and LABEL_KEYS.match(str(k.value)):
                            self.scan.metric_labels.append((str(k.value), self.resolve(v), loc))

        kwargs, nested = self._kwargs(node, "")
        self.scan.calls.append(
            RawCall(
                qualname=q,
                kwargs=kwargs,
                nested=nested,
                location=loc,
                in_loop=self.loop_depth > 0,
                function=loc.function,
                node_id=id(node),
                positional=[id(a) for a in node.args if isinstance(a, ast.Call)]
                + [id(e) for a in node.args if isinstance(a, ast.List | ast.Tuple)
                   for e in a.elts if isinstance(e, ast.Call)]
                + [id(kw.value) for kw in node.keywords if isinstance(kw.value, ast.Call)]
                + [id(e) for kw in node.keywords if isinstance(kw.value, ast.List | ast.Tuple)
                   for e in kw.value.elts if isinstance(e, ast.Call)],
            )
        )
        self.generic_visit(node)

    def _kwargs(self, node: ast.Call, prefix: str) -> tuple[dict, dict]:
        out: dict[str, FieldValue] = {}
        nested: dict[str, str] = {}
        for kw in node.keywords:
            if kw.arg is None:
                continue
            key = f"{prefix}{kw.arg}"
            value = kw.value
            if isinstance(value, ast.Name):
                target = self.lookup(value.id)
                if isinstance(target, ast.Call) and not self.config_path(target):
                    value = target
            if isinstance(value, ast.Call) and not self.config_path(value) and (
                self.qualname(value.func) not in {"os.getenv", "os.environ.get"}
            ):
                nested[key] = self.qualname(value.func) or ""
                sub, subnested = self._kwargs(value, key + ".")
                out.update(sub)
                nested.update(subnested)
            else:
                out[key] = self.resolve(value)
        return out, nested


def scan_source(path: str, source: str) -> FileScan:
    scan = FileScan(path=path)
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        scan.syntax_error = f"line {exc.lineno}: {exc.msg}"
        return scan
    _Scanner(scan, source).visit(tree)
    return scan


COMMENTED_IMPORT = re.compile(r"^\s*#\s*(from\s+\S+\s+import\s+.+|import\s+\S+)\s*$")
MOCKISH = re.compile(r"(mock|fake|stub|dummy|sandbox|live|real|prod)", re.I)


def commented_mock_imports(path: str, source: str) -> list[tuple[str, Location]]:
    """Imports switched by commenting a line out, e.g. ``# from tools.live import pay``."""
    out = []
    lines = source.splitlines()
    for i, line in enumerate(lines, start=1):
        m = COMMENTED_IMPORT.match(line)
        if m and MOCKISH.search(m.group(1)):
            window = lines[max(0, i - 4) : i + 3]
            active = [w for w in window if re.match(r"^\s*(from|import)\s", w)]
            if any(MOCKISH.search(a) for a in active):
                out.append((m.group(1).strip(), Location(path, i)))
    return out
