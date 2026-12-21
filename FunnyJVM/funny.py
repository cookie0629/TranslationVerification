"""Compile a Funny module and optionally invoke one exported method on the JVM."""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

from backend import emit_class
from frontend import ROOT, analyze, lower

# Keep generated files separate from legacy, owner-only Windows artifacts.
BUILD = ROOT / "build" / "jvm"
HW2 = ROOT.parent / "HW2_FunnyParser_C"
RUNTIME = ROOT / "runtime"
WINDOWS = sys.platform == "win32"


def jdk_bin():
    candidates = []
    if os.environ.get("JAVA_HOME"):
        candidates.append(Path(os.environ["JAVA_HOME"]) / "bin")
    if javac := shutil.which("javac"):
        candidates.append(Path(javac).parent)
    if WINDOWS:
        for drive in ("C:", "D:"):
            base = Path(drive + "/Program Files/Java")
            candidates.extend(sorted(base.glob("jdk-*/bin"), reverse=True))
    for directory in candidates:
        if not all((directory / tool(name)).is_file() for name in ("java", "javac")):
            continue
        release = directory.resolve().parent / "release"
        if release.exists():
            version = re.search(r'JAVA_VERSION="(\d+)', release.read_text(encoding="utf-8"))
            if version and int(version[1]) < 11:
                continue
        return directory
    raise ValueError("JDK not found. Set JAVA_HOME to a JDK 11+ directory.")


def tool(name):
    return name + ".exe" if WINDOWS else name


def current(target, sources):
    # A Windows ACL can allow stat() while denying read/execute access.
    try:
        with target.open("rb") as stream:
            if not stream.read(1):
                return False
            timestamp = os.fstat(stream.fileno()).st_mtime_ns
    except (FileNotFoundError, PermissionError):
        return False
    return all(source.stat().st_mtime_ns <= timestamp for source in sources)


def publish(source, target):
    if not WINDOWS:
        source.replace(target)
        return
    # A rename from a private TemporaryDirectory retains its owner-only ACL.
    # Create the replacement in the destination so it inherits that folder's ACL.
    sibling = target.with_name(f".{uuid4().hex}.tmp")
    try:
        with source.open("rb") as src, sibling.open("xb") as dst:
            shutil.copyfileobj(src, dst)
        sibling.replace(target)
    finally:
        sibling.unlink(missing_ok=True)


def build_parser():
    target = BUILD / tool("funny_parser")
    sources = [HW2 / "parser.c", ROOT.parent / "HW1_FunnyLexer_C" / "main.c"]
    if not current(target, sources):
        BUILD.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=BUILD) as tmp:
            binary = Path(tmp) / target.name
            compilers = [os.environ["CC"]] if os.environ.get("CC") else ["gcc", "clang"]
            failures = []
            for compiler in compilers:
                if not shutil.which(compiler):
                    failures.append(f"{compiler} not found")
                    continue
                result = subprocess.run([compiler, "-std=c99", "-O2", "-D_CRT_SECURE_NO_WARNINGS",
                                         sources[0], "-o", binary], capture_output=True, timeout=90)
                if result.returncode == 0:
                    break
                failures.append(f"{compiler} exited with {result.returncode} "
                                + result.stderr.decode(errors="replace").strip())
            else:
                raise ValueError("cannot build HW2 parser\n" + "\n".join(failures))
            publish(binary, target)
    return target


def build_runtime(output, jdk):
    sources = sorted(RUNTIME.glob("*.java"))
    if all(current(output / f"{s.stem}.class", [s]) for s in sources):
        return
    with TemporaryDirectory(dir=output) as tmp:
        subprocess.run([jdk / tool("javac"), "--release", "11", "-encoding", "UTF-8",
                        "-d", tmp, *sources], check=True, timeout=60)
        for binary in Path(tmp).glob("*.class"):
            publish(binary, output / binary.name)


def compile_module(source, output, name, *, checks=False, optimize=True, dump=False):
    if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", name):
        raise ValueError("invalid class name, use --class-name with an ASCII identifier")
    if name.lower() in ("immutableintarray", "funnyrunner"):
        raise ValueError("class name reserved by the runtime, choose --class-name")
    parser = build_parser()
    ast = analyze(source, parser)
    program = lower(ast, checks, optimize)
    binary = emit_class(program, name)
    output.mkdir(parents=True, exist_ok=True)
    jdk = jdk_bin()
    build_runtime(output, jdk)
    with TemporaryDirectory(dir=output) as tmp:
        stage = Path(tmp)
        if dump:
            for kind, payload in (("ast", ast), ("ir", program)):
                (stage / f"{name}.{kind}.json").write_text(
                    json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            tokens = subprocess.run([parser, "--project", "--tokens"],
                                    input=source.read_bytes().removeprefix(b"\xef\xbb\xbf"),
                                    check=True, capture_output=True, timeout=30)
            (stage / f"{name}.tokens.txt").write_bytes(tokens.stdout)
        target = stage / f"{name}.class"
        target.write_bytes(binary)
        for file in stage.iterdir():
            publish(file, output / file.name)
    return program


def arguments(program, method, raw):
    function = next((f["after"] for f in program["functions"] if f["name"] == method), None)
    if function is None:
        raise ValueError(f"no exported function '{method}'")
    values = json.loads(raw)
    if not isinstance(values, list) or len(values) != len(function["params"]):
        raise ValueError(f"{method} expects a JSON list of {len(function['params'])} arguments")

    def integer(value):
        return type(value) is int and -(2**31) <= value < 2**31

    for param, value in zip(function["params"], values):
        valid = (integer(value) if param["type"] == "int"
                 else isinstance(value, list) and all(integer(item) for item in value))
        if not valid:
            raise ValueError(f"{method}: argument '{param['name']}' expects {param['type']} (signed 32-bit)")
    return [json.dumps(value, separators=(",", ":")) for value in values]


def run_command(output, name, method, values):
    return [jdk_bin() / tool("java"), "-Xverify:all", "-cp", output,
            "FunnyRunner", name, method, *values]


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path, help="Funny source module")
    cli.add_argument("-d", "--output", type=Path, default=BUILD / "classes")
    cli.add_argument("--class-name", help="JVM class name (default: source stem)")
    cli.add_argument("--run", metavar="FUNCTION", help="invoke a public static method")
    cli.add_argument("--args", metavar="JSON", default="[]", help='argument list, e.g. "[[5,2],0]"')
    cli.add_argument("--dump", action="store_true", help="save tokens, typed AST and IR/CFG")
    cli.add_argument("--no-opt", action="store_true", help="disable all HW4 optimizations")
    cli.add_argument("--runtime-asserts", action="store_true", help="execute assert and assume")
    args = cli.parse_args()
    name = args.class_name or re.sub(r"[^A-Za-z0-9_]", "_", args.source.stem)
    if not args.class_name and name[0].isdigit():
        name = "_" + name
    try:
        program = compile_module(args.source, args.output, name, checks=args.runtime_asserts,
                                 optimize=not args.no_opt, dump=args.dump)
        if args.run:
            values = arguments(program, args.run, args.args)
            return subprocess.run(run_command(args.output, name, args.run, values)).returncode
        print(f"Compiled {args.output / (name + '.class')}")
        for item in program["functions"]:
            fn = item["after"]
            params = ", ".join(p["name"] + ": " + p["type"] for p in fn["params"])
            returns = ", ".join(r["type"] for r in fn["returns"])
            print(f"  {fn['name']}({params}) -> {returns}")
        return 0
    except (ValueError, OSError, subprocess.SubprocessError, RecursionError) as error:
        print(f"Funny error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
