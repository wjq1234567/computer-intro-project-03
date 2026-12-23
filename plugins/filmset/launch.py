"""Film Set entry point. The installation is read-only; work belongs to the caller."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent
VERSION = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))["version"]
RUNTIME = Path.home() / ".filmset-runtime" / f"v1-py{sys.version_info.major}{sys.version_info.minor}"
RUNTIME_PY = RUNTIME / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
DEMOS = {"sky": None, "moon": "月影追光.jsonl", "stars": "星灯归航.jsonl",
         "story": "风的来信.txt", "review": "返工练习.jsonl", "native": None, "chain": None}


def setup(native):
    # Never install into the user's base Python, the project, or the plugin cache.
    if RUNTIME.exists() and not (RUNTIME / "pyvenv.cfg").is_file() and any(RUNTIME.iterdir()):
        raise ValueError(f"目录有其他内容，未覆盖 {RUNTIME}")
    if not RUNTIME_PY.is_file():
        subprocess.run([sys.executable, "-I", "-m", "venv", str(RUNTIME)], check=True)
    req = ROOT / ("requirements-native.txt" if native else "requirements.txt")
    subprocess.run([str(RUNTIME_PY), "-I", "-m", "pip", "--disable-pip-version-check", "--no-cache-dir",
                    "install", "--only-binary=:all:", "-r", str(req)], check=True)
    print("片场运行环境已就绪", RUNTIME)


def interpreter():
    if os.environ.get("FILMSET_PYTHON"):
        return Path(os.environ["FILMSET_PYTHON"]).expanduser().absolute()
    if RUNTIME_PY.is_file() and (RUNTIME / "pyvenv.cfg").is_file():
        return RUNTIME_PY
    return Path(sys.executable)


def doctor(args):
    from filmset.tools import executable, native_python, workspace
    from importlib import metadata
    result = {"version": VERSION, "python": sys.executable, "workspace": str(workspace(args.workspace))}
    missing = []
    for name, minimum in (("Pillow", (10, 1)), ("numpy", (1, 24))):
        try:
            version = metadata.version(name)
            ok = tuple(int(v) for v in version.split(".")[:2]) >= minimum
            if name == "Pillow":
                from PIL import Image, ImageFont
                Image.new("L", (1, 1))
            else:
                import numpy
                numpy.zeros(1)
        except (OSError, ImportError, ValueError, metadata.PackageNotFoundError):
            version, ok = None, False
        result[name] = version
        if not ok:
            missing.append(f"{name} 请运行 setup 或检查 Python 环境")
    result["font"] = None
    try:
        from filmset.art import font
        face = font(24)
        result["font"] = str(face.path)
    except (OSError, RuntimeError, ImportError, ValueError):
        missing.append("请把 FILMSET_FONT 设为支持中文的字体文件")
    for name in ("ffmpeg", "ffprobe"):
        path = executable(name)
        result[name] = path
        try:
            if not path:
                raise FileNotFoundError()
            reply = subprocess.run([path, "-hide_banner", "-encoders" if name == "ffmpeg" else "-version"],
                                   capture_output=True, timeout=12, check=True)
            if name == "ffmpeg" and not all(x in reply.stdout.split() for x in (b"libx264", b"aac")):
                missing.append("FFmpeg 需支持 libx264 和 AAC 编码")
        except (OSError, subprocess.SubprocessError):
            result[name] = None
            if name == "ffmpeg" or args.native:
                missing.append(f"请安装 {name} 或设置 FILMSET_{name.upper()}")
    result["nativePython"] = str(native_python())
    try:
        check = subprocess.run([str(native_python()), "-B", "-s", "-c",
                                "import av; print(av.__version__)"],
                               cwd=ROOT, capture_output=True, timeout=15, check=True)
        result["PyAV"] = check.stdout.decode("ascii", errors="replace").strip()
    except (OSError, subprocess.SubprocessError):
        result["PyAV"] = None
        if args.native:
            missing.append("原生逐帧校验需要 PyAV，请用 setup --native 或指定 FILMSET_NATIVE_PYTHON")
    result["scipy"] = bool(importlib.util.find_spec("scipy"))
    result["codex"] = shutil.which(os.environ.get("FILMSET_CODEX") or "codex")
    result["narration"] = "项目原声、按镜导入、内置示例录音"
    result.update(ready=not missing, problems=missing)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("片场 · Film Set", VERSION)
        for key, value in result.items():
            if key not in ("version", "ready", "problems"):
                print(f"  {key:14} {value or '未检测到'}")
        print("环境检查通过" if not missing else "\n".join(missing))
    return int(bool(missing))


def options():
    parser = argparse.ArgumentParser(description="片场 · 本地动画工作台")
    parser.add_argument("--version", action="version", version=f"Film Set {VERSION}")
    sub = parser.add_subparsers(dest="action", required=True)
    check = sub.add_parser("doctor", help="检查本机环境，不安装或上传任何内容")
    check.add_argument("--json", action="store_true")
    check.add_argument("--native", action="store_true", help="额外检查 FFprobe 与 PyAV")
    update = sub.add_parser("update", help="查询 GitHub 最新正式版，默认只检查")
    update.add_argument("--install", action="store_true", help="下载并校验新版，下次启动时使用")
    update.add_argument("--json", action="store_true", help="输出版本信息")
    install = sub.add_parser("setup", help="在用户目录创建片场虚拟环境，并用 pip 安装依赖")
    install.add_argument("--native", action="store_true", help="同时安装 PyAV 和 SciPy")
    view = sub.add_parser("open", help="打开本机工作台")
    view.add_argument("--port", default=0, type=int, help="默认自动选择空闲端口")
    view.add_argument("--no-browser", action="store_true", help="只打印本机网址，不启动浏览器")
    build = sub.add_parser("build", help="渲染或校验，无需打开浏览器")
    build.add_argument("--target", choices=("frames", "preview", "full", "narration"), default="preview")
    build.add_argument("--silent", action="store_true", help="仅本次普通分镜预览或导出关闭旁白")
    for item in (view, build):
        item.add_argument("--narration", type=Path, help="按镜号导入已经录好或生成的独立旁白文件")
        src = item.add_mutually_exclusive_group()
        src.add_argument("file", type=Path, nargs="?", help="剧本、分镜、录音、静态确认或原生工程")
        src.add_argument("--demo", choices=tuple(DEMOS), help="内置示例。打开工作台默认 chain，直接构建默认 sky")
    music = sub.add_parser("music", help="从本机的三个匹配 MP3 准备可选曲库")
    music.add_argument("folder", type=Path)
    for item in (check, view, build, music):
        item.add_argument("--workspace", type=Path, help="工作区根目录")
    hand = sub.add_parser("chat", help="接手或交回已选批注的本地任务")
    hand.add_argument("step", choices=("start", "progress", "submit"))
    hand.add_argument("folder", type=Path)
    hand.add_argument("--message", default="")
    return parser.parse_args()


def main():
    if sys.version_info < (3, 10):
        raise ValueError("片场需要 Python 3.10 或更新版本。")
    from filmset import updates
    updates.delegate("launch.py")
    args = options()
    os.environ.update(PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    if args.action == "update":
        manager = updates.Manager()
        info = manager.check()
        info.pop("token")
        if args.install and info["available"]:
            info.update(manager.install(info["version"], info["sha256"]), available=False)
        if args.json:
            print(json.dumps(info, ensure_ascii=False, indent=2))
        else:
            print("当前版本", info["current"], " · GitHub 最新正式版", info["version"])
            if info["pending"]:
                print("已准备", info["pending"], "下次启动生效。", info.get("note", ""))
            elif info["available"]:
                print(info["notes"])
                print("执行 launch.py update --install 更新片场。")
            else:
                print("暂无更新。")
        return 0
    if args.action == "setup":
        setup(args.native)
        return 0
    py = interpreter()
    if not py.is_file():
        raise ValueError(f"未找到 Python 程序 {py}")
    # Some Python launchers change sys.executable and some venv interpreters are
    # symlinks. Preserve the selected venv and permit only one interpreter change.
    restarted = os.environ.pop("_FILMSET_REEXEC", None)
    if not restarted and py != Path(sys.executable):
        return subprocess.call([str(py), "-B", str(ROOT / "launch.py"), *sys.argv[1:]],
                               env=dict(os.environ, _FILMSET_REEXEC="1"))
    if args.action == "doctor":
        return doctor(args)
    if args.action == "chat":
        from filmset.native.chat import update
        print(update(args.folder, args.step, args.message))
        return 0
    from filmset.tools import workspace
    work = workspace(args.workspace)
    if args.action == "music":
        from filmset.native.music_library import install
        print(install(args.folder.resolve(), work))
        return 0
    import studio
    argv = [str(ROOT / "studio.py")]
    if args.action == "open":
        argv += ["--port", str(args.port)]
        if not args.no_browser:
            argv.append("--open")
    else:
        argv += ["--build", args.target]
        if args.silent:
            argv.append("--silent")
    source = args.file
    if args.narration:
        argv += ["--narration", str(args.narration.expanduser().resolve())]
    if args.demo in ("native", "chain"):
        argv += ["--demo", args.demo]
    elif not args.demo and not source and args.action == "open" and not args.narration:
        argv += ["--demo", "chain"]
    elif args.demo and DEMOS[args.demo]:
        source = ROOT / "demo" / DEMOS[args.demo]
    argv += ["--workspace", str(work)]
    if source:
        argv += ["--script", str(source.expanduser().resolve())]
    sys.argv = argv
    studio.main()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ImportError as exc:
        sys.exit(f"运行环境缺少 {exc.name}，请先用 launch.py setup 检查依赖。")
    except (ValueError, RuntimeError, KeyError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(f"片场未完成本次操作，{exc}")
    except KeyboardInterrupt:
        sys.exit(130)
