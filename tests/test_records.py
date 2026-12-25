import json
import shutil
import subprocess
from pathlib import Path
from typing import NamedTuple

import pytest
import records

OBSERVED = b'{"kind":"observation","id":"%s"}'
PASSED = b'{"kind":"check-pass","tree":"%s"}'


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
    here.put(records.QUEUE, OBSERVED % b"1" + b"\n" + PASSED % b"here" + b"\n")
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
    assert pair.there.has(records.QUEUE) == OBSERVED % b"1" + b"\n"


def test_changes_on_both_sides_are_kept(pair: Pair) -> None:
    pair.here.put("findings/feat/a/r2.json", b"2")
    pair.here.put(records.QUEUE, b"\n".join([OBSERVED % b"1", PASSED % b"here", OBSERVED % b"2"]) + b"\n")
    pair.there.put("reads/feat/a/x.md", b"x")
    pair.there.put(records.QUEUE, OBSERVED % b"1" + b"\n" + OBSERVED % b"3" + b"\n")
    pair.there.repo.path("findings/feat/a/r1.json").unlink()

    assert pair.here.stop() == pair.there.stop() == pair.here.start() == []

    for machine in (pair.here, pair.there):
        assert machine.has("findings/feat/a/r1.json") is None
        assert machine.has("findings/feat/a/r2.json") == b"2"
        assert machine.has("reads/feat/a/x.md") == b"x"
        ids = {json.loads(line).get("id") for line in machine.repo.queue(check_passes=False)}
        assert ids == {"1", "2", "3"}
    assert pair.here.repo.queue(check_passes=True) == [PASSED % b"here"]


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
