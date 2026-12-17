"""Mock coverage: every tool the agent can call is switched to a mock by the
``PG_MOCK_TOOLS`` flag, or approved as having no side effects.

Tools are found where the frameworks register them: Pipecat's
``llm.register_function("name", handler)`` and LiveKit's ``@function_tool`` methods. A tool
counts as mocked when its handler (Pipecat) or a function its body calls (LiveKit) is bound
inside an ``if`` on ``PG_MOCK_TOOLS``, in the same module or in the module it is imported
from, or when the tool's own body tests the flag. Switching by commenting out an import is
not a flag and does not count.
"""

from __future__ import annotations

import ast
from dataclasses import asdict, dataclass
from pathlib import Path

FLAG = "PG_MOCK_TOOLS"
SKIP_DIRS = {".venv", "venv", "node_modules", ".git", "tests", "test", "__pycache__"}


@dataclass
class Tool:
    name: str
    file: str
    line: int
    mocked: bool
    how: str

    def to_json(self) -> dict:
        return asdict(self)


def _module_name(rel: Path) -> str:
    parts = list(rel.with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _mentions_flag(node: ast.AST) -> bool:
    return any(isinstance(n, ast.Constant) and n.value == FLAG for n in ast.walk(node))


def _bound(stmts: list[ast.stmt]) -> set[str]:
    out = set()
    for st in stmts:
        for n in ast.walk(st):
            if isinstance(n, ast.ImportFrom | ast.Import):
                out |= {a.asname or a.name.split(".")[0] for a in n.names}
            elif isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                out.add(n.name)
            elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                out.add(n.id)
    return out


class _File:
    def __init__(self, path: Path, rel: Path, tree: ast.Module):
        self.path, self.rel, self.tree = path, rel, tree
        self.module = _module_name(rel)
        self.flagged: set[str] = set()
        self.imports: dict[str, tuple[str, str]] = {}
        for n in ast.walk(tree):
            if isinstance(n, ast.If) and _mentions_flag(n.test) and n.orelse:
                self.flagged |= _bound(n.body) & _bound(n.orelse)
            if isinstance(n, ast.ImportFrom) and n.module:
                for a in n.names:
                    self.imports[a.asname or a.name] = (n.module, a.name)


def _is_function_tool(dec: ast.expr) -> bool:
    target = dec.func if isinstance(dec, ast.Call) else dec
    name = target.attr if isinstance(target, ast.Attribute) else getattr(target, "id", "")
    return name == "function_tool"


def scan(repo: Path, pure: set[str] | None = None) -> list[Tool]:
    repo = Path(repo)
    files: dict[str, _File] = {}
    for path in sorted(repo.rglob("*.py")):
        rel = path.relative_to(repo)
        if SKIP_DIRS & set(rel.parts):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        f = _File(path, rel, tree)
        files[f.module] = f

    def flagged(f: _File, name: str) -> bool:
        if name in f.flagged:
            return True
        src = f.imports.get(name)
        if src and src[0] in files:
            return flagged(files[src[0]], src[1]) if files[src[0]] is not f else False
        return False

    tools = []
    for f in files.values():
        for n in ast.walk(f.tree):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) \
                    and n.func.attr == "register_function" and len(n.args) >= 2 \
                    and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str):
                handler = n.args[1]
                hname = handler.id if isinstance(handler, ast.Name) else None
                ok = bool(hname and flagged(f, hname))
                tools.append(Tool(n.args[0].value, str(f.rel), n.lineno, ok,
                                  f"{hname} switched by {FLAG}" if ok else
                                  f"{hname or 'handler'} is not switched by {FLAG}"))
            elif isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef) \
                    and any(_is_function_tool(d) for d in n.decorator_list):
                called = {c.func.id for c in ast.walk(n) if isinstance(c, ast.Call)
                          and isinstance(c.func, ast.Name)}
                hit = sorted(c for c in called if flagged(f, c))
                own = any(isinstance(x, ast.If) and _mentions_flag(x.test) for x in ast.walk(n))
                ok = bool(hit) or own
                how = (f"{', '.join(hit)} switched by {FLAG}" if hit else
                       f"tests {FLAG} itself" if own else
                       f"calls nothing switched by {FLAG}")
                tools.append(Tool(n.name, str(f.rel), n.lineno, ok, how))
    for t in tools:
        if not t.mocked and t.name in (pure or set()):
            t.mocked, t.how = True, "approved as having no side effects"
    return sorted(tools, key=lambda t: (t.file, t.line))
