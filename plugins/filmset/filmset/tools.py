"""Local dependencies and persistent paths shared by the CLI and Studio."""
import os
from pathlib import Path
import shutil
import sys


ROOT = Path(__file__).resolve().parents[1]


def workspace(path=None):
    """Keep projects outside the replaceable Codex installation."""
    override = path or os.environ.get("FILMSET_WORKSPACE")
    if override:
        result = Path(override).expanduser().resolve()
    elif Path.cwd().resolve().is_relative_to(ROOT):
        result = Path.home().resolve() / "FilmSet" / "workspace"
    else:
        result = Path.cwd().resolve() / ".filmset"
    if result.is_relative_to(ROOT):
        raise ValueError("工作区不能放进插件安装目录，请选择项目目录中的其他位置。")
    return result


def native_python():
    # Preserve a venv interpreter symlink. Resolving it can select base Python on Unix.
    return Path(os.environ.get("FILMSET_NATIVE_PYTHON") or sys.executable).expanduser().absolute()


def executable(name):
    """Explicit settings win. Look beside the other tool and in Python/conda prefixes."""
    key = "FILMSET_" + name.upper()
    custom = os.environ.get(key)
    if custom:
        result = shutil.which(os.path.expanduser(custom))
        return str(Path(result).resolve()) if result else None
    found = shutil.which(name)
    if found:
        return str(Path(found).resolve())
    other = os.environ.get("FILMSET_FFMPEG" if name == "ffprobe" else "FILMSET_FFPROBE")
    directories = [ROOT / "tools" / "ffmpeg"]
    if other and Path(other).is_absolute():
        directories.insert(0, Path(other).parent)
    prefixes = [native_python().parent, Path(sys.prefix), Path(sys.base_prefix)]
    if os.environ.get("CONDA_PREFIX"):
        prefixes.append(Path(os.environ["CONDA_PREFIX"]))
    # An existing manimce environment often provides FFmpeg on animation workstations.
    prefixes.extend([Path(sys.base_prefix) / "envs" / "manimce",
                     Path.home() / "miniforge3" / "envs" / "manimce"])
    for prefix in prefixes:
        directories.extend([prefix / "Library" / "bin", prefix / "bin", prefix])
    for directory in directories:
        if directory.is_absolute():
            result = shutil.which(name, path=str(directory))
            if result:
                return str(Path(result).resolve())
    return None
