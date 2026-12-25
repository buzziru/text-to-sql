import ast
import hashlib
from collections.abc import Collection, Container
from pathlib import Path

MODULE_ROOTS = ("src", ".claude/hooks", ".claude/harness", "scripts", "tests")
COMMON = ("tests/conftest.py", "tests/unchanged.py", "uv.lock")
SQL = "sql/**/*.sql"
READ_BY = {
    "src/text_to_sql/ontology.py": ("ontology/**/*.yaml",),
    "tests/eval_set.py": ("eval/*.jsonl",),
    "tests/ir_checks.py": ("docs/ir_questions.md",),
    ".claude/hooks/read_limit.py": (".claude/settings.json",),
    "tests/test_evaluator_shell.py": (".claude/agents/*.md", ".claude/settings.json"),
    "tests/test_shell_guard.py": (".claude/githooks/*",),
}
DATABASE_MODULES = ("src/text_to_sql/build.py", "src/text_to_sql/config.py", "src/text_to_sql/database.py")
DATABASE = "data/database.duckdb"


def direct_imports(root: Path, path: Path) -> set[Path]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_bytes())):
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            names |= {node.module, *(f"{node.module}.{alias.name}" for alias in node.names)}
    files = {(root / base / name.replace(".", "/")).with_suffix(".py") for name in names for base in MODULE_ROOTS}
    return {file for file in files if file.is_file()}


def imported(root: Path, test: Path, known: dict[Path, set[Path]]) -> set[Path]:
    found: set[Path] = set()
    waiting = [test]
    while waiting:
        path = waiting.pop()
        if path not in known:
            known[path] = direct_imports(root, path)
        waiting += known[path] - found
        found |= known[path]
    return found


def inputs(root: Path, test: Path, known: dict[Path, set[Path]]) -> set[Path] | None:
    modules = imported(root, test, known)
    used = {module.relative_to(root).parts[0] for module in modules}
    if root / "src/text_to_sql/build.py" in modules or known[test] & {root / module for module in DATABASE_MODULES}:
        patterns = [*COMMON, SQL]
    elif ".claude" in used and not used & {"src", "scripts"}:
        patterns = [*COMMON]
    else:
        return None
    files = {test, *modules}
    patterns += [pattern for reader, read in READ_BY.items() if root / reader in files for pattern in read]
    return files | {path for pattern in patterns for path in root.glob(pattern)}


def fingerprints(root: Path) -> dict[str, str]:
    found: dict[str, str] = {}
    known: dict[Path, set[Path]] = {}
    contents: dict[Path, bytes] = {}
    for test in root.glob("tests/test_*.py"):
        if (paths := inputs(root, test, known)) is None:
            continue
        digest = hashlib.sha256()
        for path in sorted(paths):
            if path not in contents:
                contents[path] = hashlib.sha256(path.read_bytes()).digest()
            digest.update(path.relative_to(root).as_posix().encode() + b"\0" + contents[path])
        database = root / DATABASE
        if paths & {root / module for module in DATABASE_MODULES} and database.is_file():
            stat = database.stat()
            digest.update(f"{stat.st_size} {stat.st_mtime_ns}".encode())
        found[test.stem] = digest.hexdigest()
    return found


def module_of(nodeid: str) -> str:
    return nodeid.split("::")[0].rsplit("/", 1)[-1].removesuffix(".py")


def skippable(nodeid: str, passed_with: dict[str, str], current: dict[str, str], failed: Container[str]) -> bool:
    """`failed`는 지난번에 실패한 테스트와, 모으다 실패한 테스트 파일이다. 이것들은 다시 돌려야 실패 기록이 지워진다."""
    if nodeid in failed or nodeid.split("::")[0] in failed:
        return False
    return module_of(nodeid) in current and passed_with.get(nodeid) == current[module_of(nodeid)]


def updated(passed_with: dict[str, str], outcomes: dict[str, bool], current: dict[str, str]) -> dict[str, str]:
    passed = {
        nodeid: current[module_of(nodeid)]
        for nodeid, ok in outcomes.items()
        if ok and module_of(nodeid) in current
    }
    return {nodeid: known for nodeid, known in passed_with.items() if nodeid not in outcomes} | passed


def still_failed(failed: dict[str, bool], ran: Collection[str], skipped: Collection[str]) -> dict[str, bool]:
    """실패 기록에서 이번에 건너뛴 테스트와, 이번에 테스트가 돈 파일의 모으기 실패를 뺀다.

    모으다 실패한 파일은 파일 이름으로 기록에 오르고, 여러 프로세스로 돌리면 다시 모아도 지워지지 않는다.
    """
    collected = {nodeid.split("::")[0] for nodeid in (*ran, *skipped)}
    return {nodeid: value for nodeid, value in failed.items() if nodeid not in skipped and nodeid not in collected}
