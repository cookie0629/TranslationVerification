"""Compile fixtures in isolation, verify class files and call real JVM methods."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from funny import analyze, build_parser, compile_module, jdk_bin, run_command, tool

COURSE = ROOT.parent / "TVDSL" / "project" / "examples"
DEMO = ROOT / "examples" / "demo.funny"
EDGES = ROOT / "tests" / "edges.funny"

# File stem -> method, JSON list of arguments, expected result.
GOOD = {
    "good_basic": ("main", [], 7),
    "good_parentheses": ("main", [], -3),
    "good_precedence": ("main", [], 3),
    "good_unary": ("main", [], 1),
    "good_calls_single": ("main", [], 5),
    "good_nested_calls": ("main", [], 8),
    "good_chain_multi": ("main", [], 9),
    "good_multi_return": ("main", [], 1),
    "good_if_basic": ("abs", [-15], 15),
    "good_nested_if": ("choose", [-1, -3], -3),
    "good_while_basic": ("sum", [6], 15),
    "good_array_head": ("head", [[9, 2]], 9),
    "good_arrays_read_copy": ("head", [[-4, 2]], -4),
    "good_array_update_nested": ("setdiag", [[7, 8, 9]], [1, 3, 9]),
    "good_array_update_sugar": ("setfirst", [[7, 8]], [42, 8]),
    "good_length_bounds": ("getlast", [[8, -4]], -4),
    "good_length_sum": ("sum2", [[1, 2, 3]], 4),
    "good_requires_ensures": ("incpos", [11], 12),
    "good_invariant_sum": ("sum", [5], 10),
    "good_assert_assume": ("safe_div", [12, 4], 3),
    "good_formulas_sorted": ("check_sorted", [[1, 3, 2]], 0),
    "good_recursion_fact": ("fact", [6], 720),
    "good_minmax_normalize": ("normalize", [[9, -4, 2, 12]], [-4, 12, 2, 12]),
}
BAD = {
    "bad_missing_semicolon": "3:1 [SyntaxError]",
    "bad_unknown_identifier": "2:9 [NameError]",
    "bad_arg_count": "4:9 [ArityError]",
    "bad_unknown_function": "2:9 [NameError]",
    "bad_multi_in_expr": "4:9 [ArityError]",
    "bad_tuple_mismatch": "4:9 [ArityError]",
    "bad_int_condition": "3:9 [TypeError]",
    "bad_missing_paren": "2:15 [SyntaxError]",
    "bad_modify_param": "2:5 [AssignmentError]",
    "bad_modify_param_array": "2:5 [AssignmentError]",
    "bad_index_not_int": "3:7 [TypeError]",
    "bad_length_on_int": "2:16 [TypeError]",
    "bad_ensures_unknown": "1:34 [NameError]",
    "bad_invariant_undeclared": "5:19 [NameError]",
    "bad_assert_nonpredicate": "3:12 [TypeError]",
    "bad_formula_arity": "5:12 [ArityError]",
    "bad_arg_mismatch_recursion": "2:9 [ArityError]",
    "bad_minmax_tuple_use": "5:9 [ArityError]",
    # This course example writes to the read-only parameter n.
    "good_while_nested": "5:9 [AssignmentError]",
}


def invoke(output, name, method, args, expected):
    values = [json.dumps(arg, separators=(",", ":")) for arg in args]
    result = subprocess.run(run_command(output, name, method, values),
                            text=True, capture_output=True, timeout=15)
    context = (name, method, args, result.stdout, result.stderr)
    if isinstance(expected, str):
        assert result.returncode == 2 and expected in result.stderr, context
    else:
        assert result.returncode == 0 and json.loads(result.stdout) == expected, context


def reject(output, source, expected):
    try:
        compile_module(source, output, source.stem)
    except ValueError as error:
        assert expected in str(error), (source, expected, str(error))
    else:
        raise AssertionError(f"{source} was accepted")
    assert not (output / f"{source.stem}.class").exists()


def test_course(output):
    if not COURSE.exists():
        print("SKIP  Course fixtures unavailable. See README for the optional TVDSL checkout.")
        return
    files = {source.stem: source for source in COURSE.glob("step*/*.funny")}
    for name, (method, args, expected) in GOOD.items():
        compile_module(files[name], output, name)
        invoke(output, name, method, args, expected)
    for name, diagnostic in BAD.items():
        reject(output, files[name], diagnostic)
    print(f"PASS  Course steps 01-14 | {len(GOOD)} JVM results, {len(BAD)} positioned errors")
    print("      good_while_nested writes to parameter n. Corrected countdown is in demo.funny.")


def test_frontend(output):
    parser = build_parser()
    tokens = subprocess.run([parser, "--project", "--tokens"], input="r = a[0];",
                            capture_output=True, text=True, check=True, timeout=10)
    assert tokens.stdout.splitlines() == [
        "1:1 IDENT r", "1:3 ASSIGN =", "1:5 IDENT a", "1:6 LBRACKET [",
        "1:7 INT 0", "1:8 RBRACKET ]", "1:9 SEMICOLON ;", "1:10 EOF",
    ]
    snapshots = ROOT.parent / "HW2_FunnyParser_C" / "tests"
    for name in ("precedence", "array_tuple", "contract"):
        result = subprocess.run([parser, "--project", "--json", snapshots / f"{name}.funny"],
                                capture_output=True, check=True, timeout=10)
        expected = json.loads((snapshots / "expected" / f"{name}.json").read_bytes())
        assert json.loads(result.stdout) == expected, name
    update = output / "infer.funny"
    update.write_text("f() returns r:int uses a { a[0] = 1; r = 0; }", encoding="ascii")
    local = analyze(update, parser)["children"][0]["children"][4]["children"][0]
    assert local["type"] == "int[]" and local["inferred"]
    for index, (source, error) in enumerate([
        ("f() returns r:int { r = 1 }", "[SyntaxError]"),
        ("f() returns r:int { r = missing; }", "[NameError]"),
        ("f(a:int[]) returns r:int { a[0] = 1; r = 0; }", "[AssignmentError]"),
        ("f() returns r:int { r = true; }", "[TypeError]"),
        ("f() returns r:int { r = 01; }", "[LexicalError]"),
        ("f() returns r:int { x = 1; x = true; r = x; }", "[TypeError]"),
        ("f() returns r:int { a, b = f(); r = a; }", "[ArityError]"),
    ]):
        file = output / f"error{index}.funny"
        file.write_text(source, encoding="ascii")
        reject(output, file, error)
    print("PASS  T0 | tokens, AST snapshots, desugaring and negative cases")


def test_jvm(output):
    compile_module(DEMO, output, "Demo", dump=True)
    api = subprocess.run([jdk_bin() / tool("javap"), "-public", "-s", "-cp", output, "Demo"],
                         check=True, text=True, capture_output=True, timeout=15).stdout
    assert "public final class Demo" in api and api.count("public static") == 6, api
    assert "(LImmutableIntArray;)[I" in api and "(LImmutableIntArray;)LImmutableIntArray;" in api
    assert "public static int fact(int);" in api
    ast = json.loads((output / "Demo.ast.json").read_bytes())
    assert ast["children"][0]["children"][4]["children"][0]["type"] == "int"
    ir = json.loads((output / "Demo.ir.json").read_bytes())
    loop = ir["functions"][0]["after"]["blocks"]
    assert any(b["hint"] == "while_header" and "invariant" in b for b in loop)
    main = ir["functions"][-1]["metrics"]
    assert main["after"]["instructions"] < main["before"]["instructions"]
    for method, args, expected in [
        ("main", [], 120), ("countdown", [8], 8), ("fact", [0], 1),
        ("normalize", [[7, -2, 10, 1]], [-2, 10, 10, 1]),
        ("minmax", [[7, -2, 10, 1]], [-2, 10]),
        ("divide", [-7, 2], -3), ("divide", [1, 0], "ArithmeticException"),
        ("normalize", [[1]], "ArrayIndexOutOfBoundsException"),
    ]:
        invoke(output, "Demo", method, args, expected)
    print("PASS  T1 | JVM descriptors, CFG, recursion, tuple order and arrays")

    for optimize in (False, True):
        compile_module(EDGES, output, "Edges", optimize=optimize)
        for method, args, expected in [
            ("logic", [0], 6), ("logic", [2], 7), ("logic", [10], 0),
            ("bounds", [[1], -1], "ArrayIndexOutOfBoundsException"),
            ("copycheck", [[5]], 104), ("mixed", [[4, 2]], [[3, 2], 2]),
            ("unpack", [[5, 6]], 5), ("add", [2147483647, 1], -2147483648),
            ("nested", [5], 10), ("order", [[], 0], "ArrayIndexOutOfBoundsException"),
            ("unused", [0], "ArithmeticException"), ("skip", [0], 7),
        ]:
            invoke(output, "Edges", method, args, expected)
    print("PASS  JVM | optimized and unoptimized, short circuit, overflow and exceptions")

    compile_module(EDGES, output, "Checks", checks=True)
    invoke(output, "Checks", "predicate", [3], 3)
    invoke(output, "Checks", "predicate", [-1], "AssertionError: assert failed")
    compile_module(DEMO, output, "Checks", checks=True)
    invoke(output, "Checks", "divide", [8, 2], 4)
    invoke(output, "Checks", "divide", [7, 2], "AssertionError: assert failed")
    invoke(output, "Checks", "divide", [7, 0], "AssertionError: assume failed")
    print("PASS  Runtime predicates | assert, assume, formula expansion and disabled checks")


def test_unreadable_cache(output):
    # Windows can expose timestamps while denying access to the actual file.
    import funny
    parser = build_parser()
    runner = output / "FunnyRunner.class"
    inaccessible = {parser, runner}
    original_open = Path.open

    def open_cached(path, *args, **kwargs):
        if path in inaccessible:
            raise PermissionError(str(path))
        return original_open(path, *args, **kwargs)

    with patch.object(Path, "open", open_cached):
        with patch.object(funny.subprocess, "run", side_effect=PermissionError("rebuild attempted")) as run:
            for action in (build_parser, lambda: funny.build_runtime(output, jdk_bin())):
                run.reset_mock()
                try:
                    action()
                except PermissionError:
                    pass
                assert run.called, "unreadable cache reused"
    print("PASS  Unreadable compiler and runtime caches trigger a rebuild")


def test_cli(output):
    cli = [sys.executable, ROOT / "funny.py", DEMO, "-d", output, "--run"]
    for method, raw, status, fragment in [
        ("minmax", "[[1,-3,7]]", 0, "[-3, 7]"),
        ("minmax", "[1]", 1, "expects int[]"),
        ("divide", "[1,0]", 2, "ArithmeticException"),
    ]:
        result = subprocess.run([*cli, method, "--args", raw], text=True,
                                capture_output=True, timeout=20)
        assert result.returncode == status, (result.stdout, result.stderr)
        assert fragment in (result.stderr if status else result.stdout)
    print("PASS  CLI | JSON arguments, result and error exit codes")


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        directory = Path(tmp)
        test_frontend(directory)
        test_jvm(directory)
        test_unreadable_cache(directory)
        test_cli(directory)
        test_course(directory)
    print("All available Funny JVM checks passed.")
