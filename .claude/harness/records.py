"""작업 기록(findings, 읽기 요약, 핸드오프, 관찰 기록)을 원격의 records 브랜치와 맞춘다.

records.py create   브랜치를 처음 만든다. 다른 명령은 원격에 브랜치가 없으면 아무 일도 하지 않는다.
records.py start    원격에서 바뀐 것을 받고 여기서 바뀐 것을 올린다(SessionStart).
records.py stop     여기서 바뀐 것이 있을 때만 원격과 맞춘다(Stop).
"""

import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

BRANCH = "refs/heads/records"
BASE = "refs/records/base"
FETCHED = "refs/records/remote"
FOLDERS = ("findings", "reads")
QUEUE = "queue.jsonl"
SECRET = re.compile(
    rb"\bsk-[A-Za-z0-9_-]{16,}|\bgh[pousr]_[A-Za-z0-9]{20,}|\bgithub_pat_\w{20,}|\bAKIA[0-9A-Z]{16}\b"
    rb"|\bdp\.(?:pt|st|ct)\.[A-Za-z0-9_-]{16,}|\bhf_[A-Za-z0-9]{20,}|\bdapi[0-9a-f]{32}|-----BEGIN [A-Z ]*PRIVATE KEY"
)

Tree = dict[str, str]


class SecretFound(Exception):
    pass


class Repo:
    def __init__(self, cwd: str | Path = ".") -> None:
        self.cwd = Path(cwd)
        self.git_dir = Path(self.git("rev-parse", "--path-format=absolute", "--git-common-dir"))
        self.root = self.git_dir.parent

    def raw(self, *args: str, given: bytes = b"", env: dict[str, str] | None = None) -> bytes:
        run = subprocess.run(
            ["git", "-c", "core.autocrlf=false", *args],
            cwd=self.cwd, input=given, capture_output=True, env={**os.environ, **(env or {})},
        )
        if run.returncode:
            raise RuntimeError(f"git {args[0]}: {run.stderr.decode('utf-8', 'replace').strip()}")
        return run.stdout

    def git(self, *args: str, given: bytes = b"", env: dict[str, str] | None = None) -> str:
        return self.raw(*args, given=given, env=env).decode("utf-8").strip()

    def ref(self, name: str) -> str | None:
        return self.git("for-each-ref", "--format=%(objectname)", name) or None

    def path(self, name: str) -> Path:
        if name == QUEUE:
            return self.git_dir / "solo-harness" / QUEUE
        return self.root / name if name == "handoff.md" else self.root / "_workspace" / name

    def queue(self, check_passes: bool) -> list[bytes]:
        """관찰 기록의 줄. 전체 검사 통과 기록은 이 컴퓨터에서 돌린 결과라 올리지 않는다."""
        path = self.path(QUEUE)
        lines = path.read_bytes().splitlines() if path.is_file() else []
        return [line for line in lines if line.strip() and (json.loads(line)["kind"] == "check-pass") == check_passes]

    def local(self) -> Tree:
        names = [
            path.relative_to(self.root / "_workspace").as_posix()
            for folder in FOLDERS
            for path in sorted((self.root / "_workspace" / folder).rglob("*"))
            if path.is_file()
        ]
        if self.path("handoff.md").is_file():
            names.append("handoff.md")
        paths = "".join(f"{self.path(name).as_posix()}\n" for name in names).encode()
        blobs = self.git("hash-object", "-w", "--no-filters", "--stdin-paths", given=paths).split() if names else []
        tree = dict(zip(names, blobs, strict=True))
        if lines := self.queue(check_passes=False):
            tree[QUEUE] = self.blob(lines)
        return tree

    def blob(self, lines: list[bytes]) -> str:
        return self.git("hash-object", "-w", "--stdin", given=b"".join(line + b"\n" for line in lines))

    def tree(self, commit: str | None) -> Tree:
        if not commit:
            return {}
        rows = self.raw("ls-tree", "-r", "-z", commit).decode("utf-8").split("\0")
        return {name: meta.split()[2] for meta, name in (row.split("\t", 1) for row in rows if row)}

    def commit(self, tree: Tree, parents: list[str]) -> str:
        rows = "".join(f"100644 {blob}\t{name}\0" for name, blob in tree.items()).encode()
        with tempfile.TemporaryDirectory() as folder:
            env = {"GIT_INDEX_FILE": str(Path(folder) / "index")}
            self.git("update-index", "-z", "--index-info", given=rows, env=env)
            written = self.git("write-tree", env=env)
        listed = [arg for parent in parents for arg in ("-p", parent)]
        who = ("-c", "user.name=records", "-c", "user.email=records@localhost")
        return self.git(*who, "commit-tree", written, *listed, "-m", "작업 기록")

    def fetch(self) -> str | None:
        if not self.git("ls-remote", "origin", BRANCH):
            return None
        self.git("fetch", "-q", "--no-tags", "origin", f"+{BRANCH}:{FETCHED}")
        return self.ref(FETCHED)

    def refuse_secrets(self, tree: Tree, known: Tree) -> None:
        for name, blob in tree.items():
            if known.get(name) != blob and SECRET.search(self.raw("cat-file", "blob", blob)):
                raise SecretFound(name)

    def write(self, tree: Tree, before: Tree, commit: str) -> None:
        for name in before.keys() - tree.keys():
            self.path(name).unlink(missing_ok=True)
        changed = {name for name, blob in tree.items() if before.get(name) != blob}
        if not changed:
            return
        with tarfile.open(fileobj=io.BytesIO(self.raw("archive", "--format=tar", commit))) as archive:
            for member in archive:
                content = archive.extractfile(member) if member.name in changed else None
                if content is None:
                    continue
                data = content.read()
                if member.name == QUEUE:
                    data += b"".join(line + b"\n" for line in self.queue(check_passes=True))
                path = self.path(member.name)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)


def merged(repo: Repo, base: Tree, ours: Tree, theirs: Tree) -> tuple[Tree, list[str]]:
    """양쪽에서 바뀐 것을 파일 단위로 합친다. 같은 파일이 양쪽에서 바뀌면 여기 것을 쓰고 이름을 돌려준다."""
    result: Tree = {}
    clashes: list[str] = []
    for name in sorted(base.keys() | ours.keys() | theirs.keys()):
        was, here, there = base.get(name), ours.get(name), theirs.get(name)
        blob = there if here == was else here
        if here != was and there != was and here != there:
            if name == QUEUE and here and there:
                lines = repo.raw("cat-file", "blob", there).splitlines()
                seen = set(lines)
                blob = repo.blob(lines + [x for x in repo.raw("cat-file", "blob", here).splitlines() if x not in seen])
            elif here and there:
                clashes.append(name)
            else:
                blob = here or there
        if blob:
            result[name] = blob
    return result, clashes


def sync(repo: Repo, *, fetch: bool, create: bool = False) -> list[str]:
    """원격과 맞추고, 양쪽에서 고쳐 사람이 합쳐야 하는 파일의 이름을 돌려준다."""
    base, ours = repo.ref(BASE), repo.local()
    known = repo.tree(base)
    if not fetch and base and ours == known:
        return []
    remote = repo.fetch()
    if remote is None and not create:
        return []

    theirs = repo.tree(remote)
    result, clashes = merged(repo, known, ours, theirs)
    if result == theirs and remote:
        commit = remote
    else:
        repo.refuse_secrets(result, theirs)
        commit = repo.commit(result, [remote] if remote else [])
        repo.git("push", "-q", "origin", f"{commit}:{BRANCH}")
    for name in clashes:
        copy = repo.root / "_workspace" / "tmp" / "records" / name
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes(repo.raw("cat-file", "blob", theirs[name]))
    repo.write(result, ours, commit)
    repo.git("update-ref", BASE, commit)
    return clashes


def main(mode: str) -> int:
    if mode == "stop" and json.loads(sys.stdin.buffer.read() or b"{}").get("stop_hook_active"):
        return 0
    try:
        clashes = sync(Repo(), fetch=mode != "stop", create=mode == "create")
    except SecretFound as found:
        print(f"{found}에 비밀 값으로 보이는 문자열이 있어 기록을 올리지 않았다. 지운 뒤 다시 맞춘다.", file=sys.stderr)
        return 2
    except RuntimeError as error:
        print(f"작업 기록을 원격과 맞추지 못했다. 여기 파일은 그대로다. {error}", file=sys.stderr)
        return 1
    if clashes:
        message = (
            f"다른 세션도 고친 기록이 있다: {', '.join(clashes)}. "
            "여기 것을 올렸고, 다른 쪽은 `_workspace/tmp/records/`에 두었다. 빠진 내용을 합친다."
        )
        print(message, file=sys.stderr if mode == "stop" else sys.stdout)
        return 2 if mode == "stop" else 0
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
