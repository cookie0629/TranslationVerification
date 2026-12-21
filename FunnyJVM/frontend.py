"""Project dialect of the HW2 parser and HW3 type checker."""

from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT.parent / stage) for stage in ("HW3_FunnyTypes", "HW4_FunnyIR")]
from checker import Analyzer, ERROR, UNKNOWN, parser_diagnostics
from hw4 import generate


def walk(node):
    yield node
    for child in node["children"]:
        yield from walk(child)


class ProjectAnalyzer(Analyzer):
    def declaration(self, node):
        # Several course fixtures omit "uses". Only assignment targets introduce
        # implicit locals; a reference on the right never declares a name.
        if node["kind"] == "Function":
            params, _, results, _, uses, body = node["children"]
            names = {d["value"] for group in (params, results, uses) for d in group["children"]}
            for statement in walk(body):
                if statement["kind"] == "Assign":
                    targets = statement["children"][:1]
                elif statement["kind"] == "TupleAssign":
                    targets = statement["children"][0]["children"]
                else:
                    continue
                for target in targets:
                    if target["kind"] == "Var" and target["value"] not in names:
                        names.add(target["value"])
                        uses["kind"] = "Uses"
                        uses["children"].append({**target, "kind": "VarDef", "implicit": True})
        super().declaration(node)

    def statement(self, node):
        # In a[i] = v the desugared Set reads a before the ordinary assignment
        # checker sees its target. The update itself determines its array type.
        if node["kind"] == "Assign" and node["children"][1]["kind"] == "Set":
            target = node["children"][0]
            symbol = self.scopes[0].get(target.get("value"))
            if symbol and symbol.role == "local" and symbol.type == UNKNOWN:
                self.assign_target(target, "int[]")
        super().statement(node)

    def expression(self, node, predicate=False):
        if node["kind"] == "Quantifier" and not predicate:
            self.error(node, "quantifier allowed only in a specification")
            return self.annotated(node, ERROR)
        return super().expression(node, predicate)


def analyze(source, parser):
    raw = source.read_bytes().removeprefix(b"\xef\xbb\xbf")
    if b"\0" in raw:
        lines = raw.split(b"\0", 1)[0].split(b"\n")
        raise ValueError(f"{len(lines)}:{len(lines[-1]) + 1} [LexicalError] NUL byte")
    result = subprocess.run([parser, "--project", "--json"], input=raw,
                            capture_output=True, timeout=30)
    errors = parser_diagnostics(result.stderr.decode("utf-8", errors="replace"))
    if result.returncode and not errors:
        raise ValueError(f"parser exited with status {result.returncode}")
    if not errors:
        ast = json.loads(result.stdout)
        if any(child is None for node in walk(ast) for child in node["children"]):
            raise ValueError("AST exceeds the parser depth limit (256)")
        checker = ProjectAnalyzer(ast)
        checker.run()
        errors = checker.errors
    if errors:
        errors.sort(key=lambda err: (err["line"], err["column"]))
        raise ValueError("\n".join(
            f"{source.name}:{e['line']}:{e['column']} [{e['category']}] {e['message']}"
            for e in errors))
    return ast


def executable_ast(ast, checks):
    """Erase entire disabled checks before lowering, including operand evaluation."""
    ast = deepcopy(ast)
    formulas = {d["value"]: d for d in ast["children"] if d["kind"] == "Formula"}

    def expand(node, bindings, active):
        kind, name = node["kind"], node.get("value")
        if kind == "Var" and name in bindings:
            return deepcopy(bindings[name])
        if kind == "Quantifier" or (kind == "Call" and name in active):
            raise ValueError(f"{node['line']}:{node['column']} [RuntimeCheckError] "
                             "runtime predicates require finite, nonrecursive expressions")
        children = [expand(child, bindings, active) for child in node["children"]]
        if kind == "Call" and name in formulas:
            params, predicate = formulas[name]["children"]
            arguments = {p["value"]: arg for p, arg in zip(params["children"], children)}
            return expand(predicate, arguments, active | {name})
        return {**node, "children": children}

    for declaration in ast["children"]:
        if declaration["kind"] == "Function":
            for node in walk(declaration["children"][5]):
                if node["kind"] in ("Assert", "Assume"):
                    if checks:
                        node["children"][0] = expand(node["children"][0], {}, set())
                    else:
                        node.update(kind="Missing", children=[])
    return ast


def lower(ast, checks=False, optimize=True):
    return generate(executable_ast(ast, checks), constants=optimize, algebra=optimize, dce=optimize)
