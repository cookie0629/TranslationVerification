"""Check selected HW6 contracts by executing the Funny examples through HW2–HW4."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parent
HW4 = ROOT.parent / "HW4_FunnyIR"
sys.path.insert(0, str(HW4))
from runtime import IRRuntimeError, execute  # noqa: E402


def check_case(program: dict, name: str, args: tuple[int, ...], pre: bool,
               expected: list[int] | None) -> bool:
    call = f"{name}({', '.join(map(str, args))})"
    if pre != (expected is not None):
        raise ValueError(f"{call}: unexpected precondition result")
    if not pre:
        print(f"  SKIP  {call}  (P is false)")
        return False

    result = execute(program, name, list(args), step_limit=1_000_000)
    if name == "abs_value":
        (x,), (r,) = args, result
        post = r >= 0 and (r == x or r == -x)
    elif name == "sum_prefix":
        (n,), (r,) = args, result
        post = r >= 0 and 2 * r == n * (n - 1)
    else:
        (n, d), (q, r) = args, result
        post = q >= 0 and 0 <= r < d and n == q * d + r

    if not post or result != expected:
        raise ValueError(f"{call}: Q={post}, expected {expected}, got {result}")
    print(f"  PASS  {call}  ->  {', '.join(map(str, result))}")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parser", type=Path, help="path to the built HW2 parser")
    options = parser.parse_args()
    command = [sys.executable, str(HW4 / "hw4.py"), "--json", "--no-opt",
               str(ROOT / "examples.funny")]
    if options.parser:
        command.extend(("--parser", str(options.parser.resolve())))

    try:
        compiled = subprocess.run(command, capture_output=True, timeout=45)
        if compiled.returncode:
            print(compiled.stderr.decode("utf-8", errors="replace").rstrip(), file=sys.stderr)
            return 1
        program = json.loads(compiled.stdout)

        checked = skipped = 0
        print("abs_value | sign and integer limits")
        for x, expected in ((-2147483647, [2147483647]), (-7, [7]), (0, [0]),
                            (7, [7]), (2147483647, [2147483647]), (-2147483648, None)):
            passed = check_case(program, "abs_value", (x,), x >= -2147483647, expected)
            checked += passed
            skipped += not passed

        print("\nsum_prefix | empty sum and accumulation limit")
        for n, expected in ((0, [0]), (1, [0]), (6, [15]), (65536, [2147450880]),
                            (-1, None), (65537, None)):
            passed = check_case(program, "sum_prefix", (n,), 0 <= n <= 65536, expected)
            checked += passed
            skipped += not passed

        print("\ndivide | zero iterations, exact division and remainder")
        for n, d, expected in ((0, 4, [0, 0]), (3, 5, [0, 3]), (12, 3, [4, 0]),
                               (17, 5, [3, 2]), (5, 1, [5, 0]),
                               (2147483647, 2147483646, [1, 1]),
                               (-1, 3, None), (5, 0, None)):
            passed = check_case(program, "divide", (n, d), n >= 0 and d > 0, expected)
            checked += passed
            skipped += not passed
    except (OSError, ValueError, IRRuntimeError, subprocess.TimeoutExpired) as exc:
        print(f"HW6 error: {exc}", file=sys.stderr)
        return 1

    print(f"\nHW6 examples: {checked} passed, {skipped} outside the precondition")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
