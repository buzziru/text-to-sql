"""이 프로세스와 여기서 띄운 파이썬 프로세스가 연 저장소 파일을 모은다."""

import os
import re
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).parents[1]
LOGS = "OPENED_FILES_LOGS"
STARTUP = Path(__file__).parent / "startup"
_UNDER_ROOT = re.compile(re.escape(ROOT.as_posix()) + r"/([^\"'\s]+)", re.IGNORECASE)
_NOT_OPENERS = ("tests/opened.py", "tests/conftest.py")

_logs = TemporaryDirectory(ignore_cleanup_errors=True)
_found: dict[str, str] = {}
_own_log: list[Path] = []


def take() -> dict[str, str]:
    """지난번에 부른 뒤로 연 파일과, 그 파일을 연 저장소의 코드."""
    found = dict(_found)
    _found.clear()
    for log in Path(_logs.name).iterdir():
        found |= dict(line.split("\t") for line in log.read_text(encoding="utf-8").splitlines())
        log.unlink()
    return found


def follow_children() -> None:
    """이 뒤로 띄우는 파이썬 프로세스도 연 파일을 남기게 한다."""
    os.environ[LOGS] = _logs.name
    paths = os.environ.get("PYTHONPATH", "").split(os.pathsep)
    if str(STARTUP) not in paths:
        os.environ["PYTHONPATH"] = os.pathsep.join([str(STARTUP), str(STARTUP.parent), *filter(None, paths)])


def leave_log() -> None:
    """이 프로세스가 연 파일을, 이 프로세스를 띄운 테스트가 읽을 자리에 남긴다."""
    _own_log.append(Path(os.environ[LOGS]) / str(os.getpid()))


def _note(event: str, args: tuple[object, ...]) -> None:
    for path, opener in _opened(event, args).items():
        if path not in _found:
            _found[path] = opener
            for log in _own_log:
                with log.open("a", encoding="utf-8") as file:
                    file.write(f"{path}\t{opener}\n")


def _opened(event: str, args: tuple[object, ...]) -> dict[str, str]:
    if event == "open" and isinstance(args[0], (str, os.PathLike)):
        paths = [os.path.abspath(args[0])]
    elif event == "subprocess.Popen":
        paths = [str(args[1])]
    else:
        return {}
    names = [name for path in paths for name in _UNDER_ROOT.findall(path.replace("\\", "/"))]
    files = [file for name in names if not name.startswith(".venv/") for file in _files(name)]
    return dict.fromkeys(files, _opener()) if files else {}


def _files(name: str) -> list[str]:
    path = ROOT / name
    if path.is_dir():
        return [f"{name}/{file.name}" for file in path.iterdir()]
    if path.parent.name == "__pycache__":
        return [f"{Path(name).parents[1].as_posix()}/{path.name.split('.')[0]}.py"]
    return [name]


def _opener() -> str:
    frame = sys._getframe()
    while frame is not None:
        found = _UNDER_ROOT.match(frame.f_code.co_filename.replace("\\", "/"))
        if found and not found[1].startswith(".venv/") and found[1] not in _NOT_OPENERS:
            return found[1]
        frame = frame.f_back
    return ""


sys.addaudithook(_note)
