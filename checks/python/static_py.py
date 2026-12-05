import ast
import json
import sys
from pathlib import Path

SECURITY_CALLS = {"eval", "exec", "compile", "__import__"}
SECURITY_ATTR = {"system", "popen"}
SECURITY_MODULES = {"pickle", "marshal", "shelve"}


def sloc_of(code):
    count = 0
    for line in code.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            count += 1
    return count


def cyclomatic(node):
    score = 1
    for child in ast.walk(node):
        if isinstance(child, (ast.If, ast.For, ast.While, ast.ExceptHandler, ast.IfExp)):
            score += 1
        elif isinstance(child, ast.BoolOp):
            score += len(child.values) - 1
        elif isinstance(child, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            score += sum(len(gen.ifs) + 1 for gen in child.generators)
    return score


class Analyzer(ast.NodeVisitor):
    def __init__(self):
        self.messages = []
        self.security_high = 0
        self.security_medium = 0
        self.functions = []
        self.scopes = [{}]

    def add(self, rule, severity, line, message):
        self.messages.append({"tool": "python", "rule": rule, "severity": severity, "line": line, "message": message})
        if severity == "error":
            self.security_high += 1 if rule.startswith("security/") else 0
            self.security_medium += 1 if rule.startswith("security/") else 0

    def visit_FunctionDef(self, node):
        self.functions.append((node.name, node.lineno, cyclomatic(node)))
        for default in node.args.defaults + [d for d in node.args.kw_defaults if d is not None]:
            if isinstance(default, (ast.List, ast.Dict, ast.Set)):
                self.add("mutable-default", "warning", default.lineno, f"Mutable default argument in {node.name}()")
        self.scopes.append({})
        self.generic_visit(node)
        used = self.scopes.pop()
        for name, line in list(used.items()):
            if name.startswith("_"):
                continue
            if not self._read_later(node, name):
                self.add("unused-local", "warning", line, f"Unused local variable '{name}' in {node.name}()")

    visit_AsyncFunctionDef = visit_FunctionDef

    def _read_later(self, node, name):
        for child in ast.walk(node):
            if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Load) and child.id == name:
                return True
            if isinstance(child, ast.Attribute) and isinstance(child.value, ast.Name) and child.value.id == name:
                return True
        return False

    def visit_Name(self, node):
        if isinstance(node.ctx, ast.Store) and self.scopes:
            self.scopes[-1].setdefault(node.id, node.lineno)
        self.generic_visit(node)

    def visit_Import(self, node):
        for alias in node.names:
            name = (alias.asname or alias.name).split(".")[0]
            if not self._used_in_tree(name):
                self.add("unused-import", "warning", node.lineno, f"Unused import '{alias.name}'")
        self.generic_visit(node)

    def visit_ImportFrom(self, node):
        for alias in node.names:
            name = alias.asname or alias.name
            if name != "*" and not self._used_in_tree(name):
                self.add("unused-import", "warning", node.lineno, f"Unused import '{name}'")
        self.generic_visit(node)

    def _used_in_tree(self, name):
        return any(
            isinstance(n, ast.Name) and n.id == name and isinstance(n.ctx, ast.Load)
            for n in ast.walk(self.root)
        )

    def visit_Compare(self, node):
        for op, comparator in zip(node.ops, node.comparators):
            if isinstance(op, (ast.Eq, ast.NotEq)) and isinstance(comparator, ast.Constant) and comparator.value is None:
                self.add("none-compare", "warning", node.lineno, "Use 'is None' / 'is not None' instead of == / !=")
        self.generic_visit(node)

    def visit_ExceptHandler(self, node):
        if node.type is None:
            self.add("bare-except", "warning", node.lineno, "Bare except hides errors")
        elif isinstance(node.type, ast.Name) and node.type.id == "Exception":
            if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                self.add("swallowed-exception", "warning", node.lineno, "except Exception: pass swallows errors")
        self.generic_visit(node)

    def visit_Lambda(self, node):
        parent_loop = getattr(node, "_in_loop", False)
        if parent_loop:
            names = {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
            if names & getattr(node, "_loop_vars", set()):
                self.add("late-binding", "warning", node.lineno, "Lambda in loop captures loop variable (late binding)")
        self.generic_visit(node)

    def visit_For(self, node):
        targets = {n.id for n in ast.walk(node.target) if isinstance(n, ast.Name)}
        for child in ast.walk(node):
            if isinstance(child, ast.Lambda):
                child._in_loop = True
                child._loop_vars = targets
        self.generic_visit(node)

    def visit_Call(self, node):
        func = node.func
        if isinstance(func, ast.Name) and func.id in SECURITY_CALLS:
            self.add("security/dynamic-exec", "error", node.lineno, f"Dynamic code execution via {func.id}()")
        if isinstance(func, ast.Attribute):
            if func.attr in SECURITY_ATTR and isinstance(func.value, ast.Name) and func.value.id in {"os", "subprocess", "commands"}:
                self.add("security/shell-exec", "error", node.lineno, f"Shell execution via {func.value.id}.{func.attr}()")
            if func.attr in {"loads", "load"} and isinstance(func.value, ast.Name) and func.value.id in SECURITY_MODULES:
                self.add("security/unsafe-deserialize", "error", node.lineno, f"Unsafe deserialization via {func.value.id}.{func.attr}()")
            if func.attr == "run" and isinstance(func.value, ast.Name) and func.value.id == "subprocess":
                for kw in node.keywords:
                    if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                        self.add("security/shell-exec", "error", node.lineno, "subprocess.run(shell=True)")
        self.generic_visit(node)


def duplication_of(code):
    seen = {}
    dup = 0
    total = 0
    for line in code.splitlines():
        norm = "".join(line.split())
        if len(norm) < 24 or norm.startswith("#"):
            continue
        total += 1
        if norm in seen:
            dup += 1
        else:
            seen[norm] = True
    return {"percent": round(100 * dup / total, 1) if total else 0.0, "duplicate_lines": dup}


def main():
    path = Path(sys.argv[1])
    code = path.read_text(encoding="utf-8", errors="replace")
    sloc = sloc_of(code)
    messages = []
    tool_errors = []
    tree = None
    try:
        tree = ast.parse(code)
    except SyntaxError as err:
        messages.append({"tool": "python", "rule": "syntax", "severity": "error", "line": err.lineno or 1, "message": f"SyntaxError: {err.msg}"})
    if tree is not None:
        analyzer = Analyzer()
        analyzer.root = tree
        analyzer.visit(tree)
        messages.extend(analyzer.messages)
        complex_funcs = [f for f in analyzer.functions if f[2] > 10]
        for name, line, score in complex_funcs:
            analyzer.messages.append({"tool": "python", "rule": "complexity", "severity": "warning", "line": line, "message": f"Function '{name}' has cyclomatic complexity {score}"})
        messages = analyzer.messages
        complexity = {"warnings": len(complex_funcs), "max": max([f[2] for f in analyzer.functions], default=0), "functions": len(analyzer.functions)}
        security_high = analyzer.security_high
        security_medium = analyzer.security_medium
    else:
        complexity = {"warnings": 0, "max": 0, "functions": 0}
        security_high = 0
        security_medium = 0
    errors = sum(1 for m in messages if m["severity"] == "error")
    warnings = sum(1 for m in messages if m["severity"] == "warning")
    basis = max(sloc, 60)
    weighted = errors * 4 + warnings * 0.5 + security_high * 8 + security_medium * 4
    density = (weighted / basis) * 1000 if sloc else 0
    static_score = round(100 * max(0, 1 - density / 120)) if sloc else 0
    report = {
        "ok": True,
        "schema": 1,
        "sloc": sloc,
        "totals": {"errors": errors, "warnings": warnings},
        "density": {
            "weighted": round(weighted, 1),
            "weighted_per_kloc": round(density, 1),
            "errors_per_kloc": round(errors / sloc * 1000, 1) if sloc else None,
            "warnings_per_kloc": round(warnings / sloc * 1000, 1) if sloc else None,
            "basis_lines": basis,
        },
        "security": {"high": security_high, "medium": security_medium, "findings": [m for m in messages if m["rule"].startswith("security/")][:10]},
        "complexity": complexity,
        "duplication": duplication_of(code),
        "format": {},
        "scores": {"static": static_score, "security": round(max(0, 100 - security_high * 15 - security_medium * 5))},
        "messages": messages[:40],
        "tool_errors": tool_errors,
    }
    print(json.dumps(report))


if __name__ == "__main__":
    main()