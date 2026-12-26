"""새 클라우드 세션을 원격에 남은 작업 브랜치로 옮긴다. `.claude/cloud/start.sh`가 환경을 갖추기 전에 부른다.

SessionStart hook의 입력을 표준 입력으로 받고, Claude에게 알릴 말을 출력한다.
"""

import json
import subprocess
import sys
from pathlib import Path

import records

MAIN = "refs/remotes/origin/main"
REMOTE = "refs/remotes/origin/"
NOT_WORK = {"HEAD", "main", records.BRANCH.removeprefix("refs/heads/")}
RULES = ("CLAUDE.md", "*/CLAUDE.md", ".claude/rules")


def git(folder: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=folder, check=True, capture_output=True, text=True).stdout.strip()


def unmerged(folder: Path) -> dict[str, str]:
    """`main`에 병합되지 않은 커밋이 있는 원격 작업 브랜치와 그 끝 커밋. 최근 것부터."""
    lines = git(
        folder,
        "for-each-ref",
        "--sort=-committerdate",
        f"--no-merged={MAIN}",
        "--format=%(refname) %(objectname)",
        REMOTE,
    ).splitlines()
    tips = dict(line.removeprefix(REMOTE).split(" ") for line in lines)
    return {name: tip for name, tip in tips.items() if name not in NOT_WORK}


def resume(folder: Path) -> list[str]:
    """이어 갈 브랜치가 하나로 정해지면 옮기고, 아니면 고를 목록을 알린다."""
    git(folder, "fetch", "-q", "--prune", "origin", f"+refs/heads/*:{REMOTE}*")
    current = git(folder, "branch", "--show-current")
    head = git(folder, "rev-parse", "HEAD")
    work = unmerged(folder)
    if not work or current in work:
        return []

    same = [name for name, tip in work.items() if tip == head]
    choices = same or list(work)
    fresh = bool(same) or git(folder, "merge-base", "HEAD", MAIN) == head
    if not fresh or git(folder, "status", "--porcelain"):
        return [f"병합되지 않은 작업 브랜치가 있지만 지금 브랜치에 작업이 있어 옮기지 않았다: {', '.join(choices)}"]
    if len(choices) > 1:
        return [
            "병합되지 않은 작업 브랜치가 여럿이다. 작업을 시작하기 전에 어느 브랜치에서 이을지 사용자에게 묻는다.",
            *(f"- {git(folder, 'log', '-1', '--format=%cs %s', work[name])} ({name})" for name in choices),
        ]

    name = choices[0]
    git(folder, "switch", "-q", "-c", name, "--track", f"origin/{name}")
    if current and current != "main":
        git(folder, "branch", "-q", "-D", current)
    said = [
        f"작업 브랜치 {name}에 병합되지 않은 커밋이 있어 {current or 'HEAD'}에서 옮겼다."
        " 커밋과 push는 이 브랜치에 하고, 옮긴 것을 첫 답변에서 사용자에게 알린다."
    ]
    if changed := git(folder, "diff", "--name-only", head, "HEAD", "--", *RULES).splitlines():
        said.append(f"옮기면서 바뀐 규칙 파일이 있다. 작업하기 전에 다시 읽는다: {', '.join(changed)}")
    return said


def main() -> None:
    if json.load(sys.stdin).get("source") != "startup":
        return
    try:
        print("\n".join(resume(Path.cwd())))
    except subprocess.CalledProcessError as error:
        print(f"이어 갈 작업 브랜치를 확인하지 못했다. 직접 확인한다: {error.stderr.strip()}")


if __name__ == "__main__":
    main()
