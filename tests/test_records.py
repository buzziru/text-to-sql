import json
import shutil
import subprocess
from pathlib import Path
from typing import NamedTuple

import pytest
import records

PASSED = b'{"kind":"check-pass","tree":"%s"}'


def observed(day: str) -> bytes:
    return json.dumps({"kind": "observation", "at": f"2026-01-0{day}"}).encode()


class Machine:
    """원격 하나를 함께 쓰는 작업 폴더 하나."""

    def __init__(self, folder: Path) -> None:
        if not folder.exists():
            subprocess.run(["git", "init", "-q", str(folder)], check=True)
            subprocess.run(["git", "remote", "add", "origin", "../origin.git"], cwd=folder, check=True)
        self.folder = folder
        self.repo = records.Repo(folder)

    def put(self, name: str, content: bytes) -> None:
        path = self.repo.path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    def has(self, name: str) -> bytes | None:
        path = self.repo.path(name)
        return path.read_bytes() if path.is_file() else None

    def start(self) -> list[str]:
        return records.sync(self.repo, fetch=True)

    def stop(self) -> list[str]:
        return records.sync(self.repo, fetch=False)


class Pair(NamedTuple):
    here: Machine
    there: Machine
    origin: records.Repo


@pytest.fixture(scope="module")
def synced(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("synced")
    subprocess.run(["git", "init", "-q", "--bare", str(folder / "origin.git")], check=True)
    here = Machine(folder / "here")
    here.put("handoff.md", "할 일\r\n".encode())
    here.put("findings/feat/a/r1.json", b"{}\n")
    here.put(records.QUEUE, observed("1") + b"\n" + PASSED % b"here" + b"\n")
    records.sync(here.repo, fetch=True, create=True)
    Machine(folder / "there").start()
    return folder


@pytest.fixture
def pair(synced: Path, tmp_path: Path) -> Pair:
    folder = tmp_path / "copy"
    shutil.copytree(synced, folder)
    return Pair(Machine(folder / "here"), Machine(folder / "there"), records.Repo(folder / "origin.git"))


def test_new_machine_gets_the_same_bytes_without_check_passes(pair: Pair) -> None:
    assert pair.there.has("handoff.md") == "할 일\r\n".encode()
    assert pair.there.has("findings/feat/a/r1.json") == b"{}\n"
    assert pair.there.has(records.QUEUE) == observed("1") + b"\n"


def test_changes_on_both_sides_are_kept(pair: Pair) -> None:
    pair.here.put("findings/feat/a/r2.json", b"2")
    pair.here.put(records.QUEUE, b"\n".join([observed("1"), PASSED % b"here", observed("3")]) + b"\n")
    pair.there.put("reads/feat/a/x.md", b"x")
    pair.there.put(records.QUEUE, observed("1") + b"\n" + observed("2") + b"\n")

    assert pair.here.stop() == pair.there.stop() == pair.here.start() == []

    for machine in (pair.here, pair.there):
        assert machine.has("findings/feat/a/r2.json") == b"2"
        assert machine.has("reads/feat/a/x.md") == b"x"
        assert machine.repo.shared_queue() == [observed("1"), observed("2"), observed("3")]
    assert PASSED % b"here" in pair.here.repo.queue()
    assert PASSED % b"here" not in pair.there.repo.queue()


def test_file_changed_on_both_sides_keeps_both_versions(pair: Pair) -> None:
    pair.here.put("handoff.md", b"here")
    pair.there.put("handoff.md", b"there")
    pair.here.stop()

    assert pair.there.stop() == ["handoff.md"]
    assert pair.there.has("handoff.md") == b"there"
    assert (pair.there.folder / "_workspace/tmp/records/handoff.md").read_bytes() == b"here"
    assert pair.there.stop() == []


def test_failed_restore_does_not_erase_remote_records(pair: Pair) -> None:
    fresh = Machine(pair.here.folder.parent / "fresh")
    fresh.put("findings/feat/b/r1.json", b"b")

    assert fresh.stop() == []
    assert fresh.has("findings/feat/a/r1.json") == b"{}\n"
    pair.here.start()
    assert pair.here.has("findings/feat/b/r1.json") == b"b"


def test_deleted_branch_is_not_made_again(pair: Pair) -> None:
    pair.origin.git("update-ref", "-d", records.BRANCH)
    pair.here.put("handoff.md", b"after")

    assert pair.here.start() == pair.here.stop() == []
    assert pair.origin.ref(records.BRANCH) is None
    assert pair.here.has("handoff.md") == b"after"


def test_secret_is_not_uploaded(pair: Pair) -> None:
    before = pair.origin.ref(records.BRANCH)
    pair.here.put("reads/feat/a/x.md", b"key: " + b"sk-" + b"a1" * 12)

    with pytest.raises(records.SecretFound, match="x.md"):
        pair.here.stop()
    assert pair.origin.ref(records.BRANCH) == before


def test_erased_folder_is_restored_and_not_erased_elsewhere(pair: Pair) -> None:
    shutil.rmtree(pair.here.folder / "_workspace")
    pair.here.repo.path("handoff.md").unlink()

    assert pair.here.stop() == pair.there.start() == []
    for machine in (pair.here, pair.there):
        assert machine.has("handoff.md") == "할 일\r\n".encode()
        assert machine.has("findings/feat/a/r1.json") == b"{}\n"


def test_branch_can_be_made_again_without_losing_records(pair: Pair) -> None:
    pair.origin.git("update-ref", "-d", records.BRANCH)
    records.sync(pair.here.repo, fetch=True, create=True)

    assert pair.here.has("findings/feat/a/r1.json") == b"{}\n"
    assert PASSED % b"here" in pair.here.repo.queue()
    assert "findings/feat/a/r1.json" in pair.origin.tree(records.BRANCH)


def test_line_added_while_syncing_is_kept(pair: Pair, monkeypatch: pytest.MonkeyPatch) -> None:
    pair.there.put(records.QUEUE, observed("1") + b"\n" + observed("2") + b"\n")
    pair.there.stop()
    fetch = pair.here.repo.fetch

    def add_line_then_fetch() -> str | None:
        pair.here.put(records.QUEUE, observed("1") + b"\n" + observed("3") + b"\n")
        return fetch()

    monkeypatch.setattr(pair.here.repo, "fetch", add_line_then_fetch)
    pair.here.start()
    assert set(pair.here.repo.queue()) == {observed("1"), observed("2"), observed("3")}


def test_push_refused_by_a_newer_commit_is_tried_again(pair: Pair, monkeypatch: pytest.MonkeyPatch) -> None:
    pair.here.put("reads/here.md", b"here")
    pair.there.put("reads/there.md", b"there")
    commit = pair.here.repo.commit

    def commit_after_the_other(tree: records.Tree, parents: list[str]) -> str:
        pair.there.stop()
        return commit(tree, parents)

    monkeypatch.setattr(pair.here.repo, "commit", commit_after_the_other)
    assert pair.here.stop() == []
    assert {"reads/here.md", "reads/there.md"} <= pair.origin.tree(records.BRANCH).keys()


def test_unreadable_queue_line_does_not_stop_upload(pair: Pair) -> None:
    pair.here.put(records.QUEUE, observed("1") + b"\n" + b'{"kind":\n' + observed("2") + b"\n")
    pair.here.stop()
    pair.there.start()
    assert pair.there.repo.queue() == [observed("1"), observed("2")]


class Ending(NamedTuple):
    trouble: str
    blocked_before: bool
    code: int


def make_trouble(trouble: str, pair: Pair) -> None:
    pair.here.put("handoff.md", b"here")
    if trouble == "secret":
        pair.here.put("handoff.md", b"sk-" + b"a1" * 12)
    if trouble == "clash":
        pair.there.put("handoff.md", b"there")
        pair.there.stop()
    if trouble == "offline":
        pair.here.repo.git("remote", "set-url", "origin", "../missing.git")


@pytest.mark.parametrize("ending", [
    Ending("none", False, 0),
    Ending("secret", False, 2),
    Ending("secret", True, 0),
    Ending("clash", False, 2),
    Ending("clash", True, 0),
    Ending("offline", False, 0),
], ids=lambda ending: f"{ending.trouble}-{ending.blocked_before}")
def test_stop_tells_about_trouble_and_blocks_once(
    ending: Ending, pair: Pair, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str],
) -> None:
    make_trouble(ending.trouble, pair)
    monkeypatch.chdir(pair.here.folder)

    assert records.main("stop", blocked_before=ending.blocked_before) == ending.code
    out, err = capfd.readouterr()
    assert bool(err) is (ending.code == 2)
    assert ("systemMessage" in out) is (ending.trouble != "none" and ending.code == 0)


def test_records_fixed_after_a_block_are_uploaded(pair: Pair, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(pair.here.folder)
    pair.here.put("handoff.md", b"sk-" + b"a1" * 12)
    assert records.main("stop") == 2
    pair.here.put("handoff.md", b"fixed")
    assert records.main("stop", blocked_before=True) == 0
    pair.there.start()
    assert pair.there.has("handoff.md") == b"fixed"


@pytest.mark.parametrize("mode", ["start", "create"])
@pytest.mark.parametrize("ending", [
    Ending("none", False, 0), Ending("secret", False, 0), Ending("clash", False, 0), Ending("offline", False, 1),
], ids=lambda ending: ending.trouble)
def test_other_modes_print_trouble_and_fail_only_when_not_synced(
    mode: str, ending: Ending, pair: Pair, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str],
) -> None:
    make_trouble(ending.trouble, pair)
    monkeypatch.chdir(pair.here.folder)

    assert records.main(mode) == ending.code
    out, err = capfd.readouterr()
    assert bool(out) is (ending.trouble != "none")
    assert "systemMessage" not in out
    assert not err
