from collections.abc import Iterable, Mapping
from typing import Any, TypeAliasType, get_args, get_origin, get_type_hints

import pytest
import unchanged

pytest_plugins = ["pytester"]

PASSED_WITH = "text_to_sql/passed_with"
LAST_FAILED = "cache/lastfailed"
fingerprints = pytest.StashKey[dict[str, str]]()
outcomes: dict[str, bool] = {}
skipped: set[str] = set()


def pytest_sessionstart(session: pytest.Session) -> None:
    session.config.stash[fingerprints] = unchanged.fingerprints(session.config.rootpath)


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    cache = getattr(config, "cache", None)
    passed_with = cache.get(PASSED_WITH, {}) if cache else {}
    failed = cache.get(LAST_FAILED, {}) if cache else {}
    for item in items:
        if unchanged.skippable(item.nodeid, passed_with, config.stash[fingerprints], failed):
            item.add_marker(pytest.mark.skip(reason="지난번 통과한 뒤로 관련 파일이 바뀌지 않음"))


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    if report.skipped:
        skipped.add(report.nodeid)
    if report.failed or (report.when == "call" and report.passed):
        outcomes[report.nodeid] = report.passed and outcomes.get(report.nodeid, True)


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session: pytest.Session) -> None:
    config = session.config
    cache = getattr(config, "cache", None)
    if hasattr(config, "workerinput") or not cache:
        return
    cache.set(PASSED_WITH, unchanged.updated(cache.get(PASSED_WITH, {}), outcomes, config.stash[fingerprints]))
    failed = cache.get(LAST_FAILED, {})
    if (still_failed := unchanged.still_failed(failed, outcomes, skipped)) != failed:
        cache.set(LAST_FAILED, still_failed)


def resolved(hint: object) -> object:
    while isinstance(hint, TypeAliasType):
        hint = hint.__value__
    return hint


def untyped_cases(hints: Mapping[str, object], names: Iterable[str]) -> list[str]:
    types = {name: resolved(hints[name]) for name in names}
    found = [name for name, hint in types.items() if hint in (Any, object)]
    for name, hint in types.items():
        if get_origin(hint) is tuple and len({resolved(arg) for arg in get_args(hint) if arg is not ...}) > 1:
            found.append(name)
        if isinstance(hint, type) and issubclass(hint, tuple) and hasattr(hint, "_fields"):
            found += [f"{name}.{field}" for field, kind in get_type_hints(hint).items() if kind in (Any, object)]
    if len(set(map(repr, types.values()))) > 1:
        found.append(", ".join(types))
    return found


def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
    hints = get_type_hints(metafunc.function)
    for mark in metafunc.definition.iter_markers("parametrize"):
        names = mark.args[0] if mark.args else mark.kwargs["argnames"]
        if isinstance(names, str):
            names = [name.strip() for name in names.split(",")]
        if found := untyped_cases(hints, names):
            pytest.fail(f"사례의 타입 선언이 tests/CLAUDE.md의 규칙과 다르다: {found}", pytrace=False)
