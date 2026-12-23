"""Build the marketplace and a standalone plugin from a reviewed Git commit only."""
import argparse
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

REPO = Path(__file__).resolve().parents[1]
PLUGIN = "plugins/filmset/"
ROOT_FILES = {".agents/plugins/marketplace.json", ".gitattributes", ".gitignore", "README.md",
              "启动片场.cmd", "安装片场.cmd", "tools/package.py", "docs/开发.md"}
DOC_IMAGES = {"docs/images/" + s + ".png" for s in ("comparison", "dub", "mixer", "review")}
DEMO_AUDIO = {PLUGIN + "demo/voice/" + s + ".ogg" for s in (
    "chain", "chainfx", "moonlight", "sound", "ECL-01", "ECL-02", "ECL-03",
    "star-1", "star-2", "star-3", "trial-01", "story-001", "story-002", "story-003", "story-004")}
PLUGIN_FILES = {"README.md", "plugin.json", ".codex-plugin/plugin.json", "requirements.txt",
                "requirements-native.txt", "launch.py", "studio.py", "assets/icon.svg",
                "skills/filmset/SKILL.md", "skills/filmset/agents/openai.yaml"}
PLUGIN_DIRS = {"filmset": {".py"}, "web": {".html", ".css", ".js", ".svg"},
               "manual": {".md"}, "demo": {".txt", ".json", ".jsonl", ".py"}}
FORBIDDEN = {".git", ".build", "workspace", ".filmset", ".env", ".codex", "__pycache__", "node_modules"}


def git(*args, data=None):
    return subprocess.run(["git", *args], cwd=REPO, input=data, check=True,
                          stdout=subprocess.PIPE).stdout


def allowed(name):
    path = PurePosixPath(name)
    if (path.is_absolute() or str(path) != name or re.search(r'[:\\\x00-\x1f]', name)
            or any(p.lower() in FORBIDDEN or p == ".." or p.endswith((" ", ".")) for p in path.parts)):
        return False
    if name in ROOT_FILES | DOC_IMAGES | DEMO_AUDIO:
        return True
    if name.startswith("tests/"):
        return len(path.parts) == 2 and path.suffix in {".py", ".cjs"}
    if not name.startswith(PLUGIN):
        return False
    local = name[len(PLUGIN):]
    return local in PLUGIN_FILES or path.suffix in PLUGIN_DIRS.get(local.partition("/")[0], set())


def snapshot():
    if Path(git("rev-parse", "--show-toplevel").decode().strip()).resolve() != REPO:
        raise ValueError("请从片场插件源的 Git 工作树打包。")
    revision = git("rev-parse", "--verify", "HEAD").strip().decode("ascii")
    git("diff", "--quiet", revision, "--")
    objects, seen = {}, set()
    for line in git("ls-tree", "-r", "-z", "--full-tree", revision).split(b"\0"):
        if not line:
            continue
        meta, filename = line.split(b"\t", 1)
        mode, kind, oid = meta.split()
        name = filename.decode("utf8")
        if mode not in (b"100644", b"100755") or kind != b"blob" or not allowed(name):
            raise ValueError(f"请先核对发行清单，路径或类型异常 {name}")
        if name.casefold() in seen:
            raise ValueError(f"同名文件 {name}")
        seen.add(name.casefold())
        objects[name] = oid
    missing = (ROOT_FILES | DOC_IMAGES | DEMO_AUDIO | {PLUGIN + n for n in PLUGIN_FILES}) - objects.keys()
    if missing:
        raise ValueError(f"缺少发行文件 {sorted(missing)}")
    stream = io.BytesIO(git("cat-file", "--batch", data=b"".join(oid+b"\n" for oid in objects.values())))
    files = {}
    for name, expected in objects.items():
        oid, kind, length = stream.readline().split()
        raw = stream.read(int(length))
        if oid != expected or kind != b"blob" or len(raw) != int(length) or stream.read(1) != b"\n":
            raise ValueError(f"Git 读取失败 {name}")
        if name not in DOC_IMAGES | DEMO_AUDIO:
            raw.decode("utf8")
            if b"\0" in raw:
                raise ValueError(f"文本中含有二进制数据 {name}")
        if name.endswith((".cmd", ".ps1")):
            raw = raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        files[name] = raw
    recordings = json.loads(files[PLUGIN + "demo/voice/index.json"])
    if {PurePosixPath(n).stem for n in DEMO_AUDIO} != set(recordings):
        raise ValueError("示例音频清单与允许发布的文件不一致")
    for name in DEMO_AUDIO:
        data = files[name]
        meta = recordings[PurePosixPath(name).stem]
        if not data.startswith(b"OggS") or hashlib.sha256(data).hexdigest() != meta["sha256"]:
            raise ValueError(f"示例音频校验失败 {name}")
    return revision, files


def archive(output, entries):
    with ZipFile(output, "w", compression=ZIP_DEFLATED, compresslevel=9) as z:
        for name, data in sorted(entries.items()):
            info = ZipInfo(name, date_time=(2000, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            z.writestr(info, data, compress_type=ZIP_DEFLATED, compresslevel=9)
    with ZipFile(output) as z:
        if z.testzip() or sorted(z.namelist()) != sorted(entries) or any(z.read(n) != v for n,v in entries.items()):
            raise ValueError(f"压缩包复核失败 {output.name}")
    return hashlib.sha256(output.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description="从当前提交生成片场插件和插件源压缩包")
    parser.add_argument("--output", type=Path, default=REPO / "dist")
    target = parser.parse_args().output.expanduser().resolve()
    revision, files = snapshot()
    plugin = {name[len(PLUGIN):]: data for name, data in files.items() if name.startswith(PLUGIN)}
    manifest = json.loads(plugin["plugin.json"])
    legacy = json.loads(plugin[".codex-plugin/plugin.json"])
    version = manifest["version"]
    if (not re.fullmatch(r"\d+\.\d+\.\d+", version) or version != legacy["version"]
            or manifest["name"] != "filmset" or legacy["name"] != manifest["name"]
            or manifest["extensions"]["com.openai"]["interface"] != legacy["interface"]):
        raise ValueError("插件版本、名称或界面信息不一致")
    package = f"filmset-tools-{version}"
    target.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=target) as tmp:
        folder = Path(tmp)
        names = [f"{package}.zip", f"filmset-{version}.zip"]
        sums = [archive(folder / names[0], {package + "/" + n: v for n, v in files.items()}),
                archive(folder / names[1], plugin)]
        (folder / "SHA256SUMS").write_text("".join(f"{s}  {n}\n" for s, n in zip(sums, names)),
                                          encoding="ascii", newline="\n")
        outputs = names + ["SHA256SUMS"]
        for name in outputs:
            out = target / name
            if out.is_symlink() or (out.exists() and out.read_bytes() != (folder / name).read_bytes()):
                raise ValueError(f"已有不同内容，未覆盖 {out}")
        print("Git", revision)
        for name in outputs:
            out = target / name
            if not out.exists():
                (folder / name).rename(out)
            print(out)
        print((target / "SHA256SUMS").read_text(encoding="ascii"), end="")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, subprocess.CalledProcessError) as error:
        sys.exit(f"未完成打包，请检查 Git 工作树、版本与输出目录。{error}")
