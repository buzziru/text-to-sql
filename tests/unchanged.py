import ast
import hashlib
import subprocess
from collections.abc import Collection, Container
from pathlib import Path

MODULE_ROOTS = ("src", ".claude/hooks", ".claude/harness", "scripts", "tests")
CONFTEST = "tests/conftest.py"
COMMON = (CONFTEST, "tests/startup/*.py", "pyproject.toml", "uv.lock")
SQL = "sql/**/*.sql"
READ_BY = {
    "src/text_to_sql/ontology.py": ("ontology/**/*.yaml",),
    "tests/eval_set.py": ("eval/*.jsonl",),
    "tests/ir_checks.py": ("docs/ir_questions.md",),
    ".claude/harness/open_pr.py": (".claude/harness/scripts/*.mjs",),
    "tests/test_agent_reads.py": (
        ".claude/agents/*.md", ".claude/harness/scripts/*.mjs", ".claude/harness/config.json",
    ),
    "tests/test_evaluator_shell.py": (".claude/agents/*.md", ".claude/settings.json"),
    "tests/test_hook_settings.py": (".claude/settings.json",),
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
    paths = {Path(name.replace(".", "/")) for name in names}
    paths = {path.with_suffix(".py") for path in paths} | {
        package / "__init__.py" for path in paths for package in (path, *path.parents)
    }
    files = {root / base / path for path in paths for base in MODULE_ROOTS}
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
    files = {test, *modules, *imported(root, root / CONFTEST, known)}
    patterns += [pattern for reader, read in READ_BY.items() if root / reader in files for pattern in read]
    return files | {path for pattern in patterns for path in root.glob(pattern)}


def all_inputs(root: Path) -> dict[str, set[Path]]:
    """건너뛸 수 있는 테스트 파일마다, 바뀌면 다시 돌릴 파일."""
    known: dict[Path, set[Path]] = {}
    found = {test.stem: inputs(root, test, known) for test in root.glob("tests/test_*.py")}
    return {name: paths for name, paths in found.items() if paths is not None}


def repository_files(root: Path) -> set[str]:
    """git이 추적하거나 새로 더할 파일. git 저장소가 아니면 비어 있다."""
    command = ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"]
    listed = subprocess.run(command, cwd=root, capture_output=True, check=False)
    return set(listed.stdout.decode("utf-8").split("\0")) - {""}


def unlisted(test: str, opened: dict[str, str], known: Container[str], repository: Container[str]) -> list[str]:
    """`test`가 열었지만 바뀌어도 다시 돌지 않는 파일을 `READ_BY`에 더할 줄로 낸다.

    연 코드가 `test`의 import로 닿지 않으면 `READ_BY`의 키로 쓸 수 없어 `test`를 키로 낸다.
    """
    return [
        f'"{opener if opener in known else test}": ("{file}",),'
        for file, opener in sorted(opened.items()) if file in repository and file not in known
    ]


def fingerprints(root: Path, tests: dict[str, set[Path]], repository: Collection[str]) -> dict[str, str]:
    """테스트 파일마다, 입력의 내용과 파이썬이 아닌 입력이 든 폴더의 이름 목록으로 만든 값.

    이름 목록이 있어야 폴더를 훑어 읽는 테스트가 새로 생긴 파일을 보고 다시 돈다.
    """
    found: dict[str, str] = {}
    names: dict[Path, set[str]] = {}
    for file in repository:
        path = root / file
        while path != root:
            names.setdefault(path.parent, set()).add(path.name)
            path = path.parent
    contents: dict[Path, bytes] = {}
    for test, paths in tests.items():
        digest = hashlib.sha256()
        for path in sorted(paths):
            if path not in contents:
                contents[path] = hashlib.sha256(path.read_bytes()).digest()
            digest.update(path.relative_to(root).as_posix().encode() + b"\0" + contents[path])
        for folder in sorted({path.parent for path in paths if path.suffix != ".py"}):
            digest.update("\0".join(sorted(names.get(folder, ()))).encode())
        database = root / DATABASE
        if paths & {root / module for module in DATABASE_MODULES} and database.is_file():
            stat = database.stat()
            digest.update(f"{stat.st_size} {stat.st_mtime_ns}".encode())
        found[test] = digest.hexdigest()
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


def still_failed(failed: dict[str, bool], seen: Collection[str]) -> dict[str, bool]:
    """실패 기록에서, 이번에 돌거나 건너뛴 테스트(`seen`)가 든 파일의 모으기 실패를 뺀다.

    모으다 실패한 파일은 파일 이름으로 기록에 오르고, 여러 프로세스로 돌리면 다시 모아도 지워지지 않는다. 프로세스마다
    모은 것이 다르면 `gw1` 같은 프로세스 이름이 오르고, 이것도 테스트가 돌았으면 뺀다.
    """
    collected = {nodeid.split("::")[0] for nodeid in seen}
    return {
        nodeid: value for nodeid, value in failed.items()
        if nodeid not in collected and not (collected and ".py" not in nodeid)
    }
