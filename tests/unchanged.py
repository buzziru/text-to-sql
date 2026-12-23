import hashlib
from pathlib import Path

HARNESS = (".claude/hooks/*.py", ".claude/harness/*.py", ".claude/harness/config.json", ".claude/settings.json")
COMMON = ("tests/conftest.py", "tests/unchanged.py", "uv.lock")
INPUTS: dict[str, tuple[str, ...]] = {
    "test_build": ("sql/**/*.sql", "src/text_to_sql/build.py", "src/text_to_sql/config.py"),
    "test_agent_reads": HARNESS,
    "test_evaluator_shell": (*HARNESS, ".claude/agents/*.md"),
    "test_look": HARNESS,
    "test_lookup_total": HARNESS,
    "test_read_limit": HARNESS,
    "test_reader_scope": HARNESS,
    "test_review_diffs": HARNESS,
    "test_shell_guard": HARNESS,
    "test_stale_terms": HARNESS,
    "test_test_handoff": HARNESS,
    "test_test_run_guard": HARNESS,
}
INPUTS["test_unchanged"] = tuple({pattern: None for patterns in INPUTS.values() for pattern in patterns})
DATABASE = {"test_build": "data/database.duckdb"}


def fingerprint(root: Path, module: str) -> str:
    digest = hashlib.sha256()
    patterns = (f"tests/{module}.py", *COMMON, *INPUTS[module])
    for path in sorted({path for pattern in patterns for path in root.glob(pattern)}):
        digest.update(path.relative_to(root).as_posix().encode() + b"\0" + path.read_bytes() + b"\0")
    if module in DATABASE and (database := root / DATABASE[module]).is_file():
        stat = database.stat()
        digest.update(f"{stat.st_size} {stat.st_mtime_ns}".encode())
    return digest.hexdigest()
