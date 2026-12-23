"""Explicit GitHub release checks and side-by-side updates for local Film Set installs."""
import hashlib
from http.client import HTTPException
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
import urllib.error
import urllib.request
import zlib
from urllib.parse import urlsplit
from uuid import uuid4
from zipfile import BadZipFile, ZipFile

ROOT = Path(__file__).resolve().parents[1]
REPO = 'wjq1234567/computer-intro-project-03'
SITE = 'https://github.com/' + REPO
LATEST = 'https://api.github.com/repos/' + REPO + '/releases/latest'
MAX_ZIP = 32 * 1024 * 1024
MAX_TREE = 96 * 1024 * 1024
REQUIRED = {'plugin.json', '.codex-plugin/plugin.json', 'launch.py', 'studio.py',
            'skills/filmset/SKILL.md', 'filmset/__init__.py', 'web/native.html', 'web/native-mix.js'}
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def number(version):
    if not isinstance(version, str) or not re.fullmatch(r'(?:0|[1-9]\d{0,5})(?:\.(?:0|[1-9]\d{0,5})){2}', version):
        raise ValueError('无法识别发布版本号')
    return tuple(map(int, version.split('.')))


def bundled():
    path = ROOT / 'plugin.json'
    return json.loads(path.read_text(encoding='utf8'))['version'] if path.is_file() else '1.1.0'


def storage():
    return Path.home().resolve() / '.filmset-runtime' / 'updates'


def origin():
    # A forwarded process continues to maintain the launcher that started it.
    if ROOT.is_relative_to(storage()) and os.environ.get('_FILMSET_LAUNCHER'):
        return Path(os.environ['_FILMSET_LAUNCHER']).resolve()
    return ROOT


def pointer():
    key = hashlib.sha256(os.path.normcase(str(origin())).encode('utf8')).hexdigest()[:24]
    return storage() / 'active' / (key + '.json')


def codex_cache(folder):
    home = Path(os.environ.get('CODEX_HOME') or Path.home()/'.codex').expanduser().resolve()
    return folder.parent == home/'plugins'/'cache'/'filmset-tools'/'filmset'


def _tree(folder):
    """Compare the installed program with the package, tolerating Git line endings."""
    digest = hashlib.sha256()
    for file in sorted(folder.rglob('*'), key=lambda p: p.relative_to(folder).as_posix()):
        if file.is_symlink():
            raise ValueError('版本目录中发现链接')
        if not file.is_file() or '__pycache__' in file.parts:
            continue
        name = file.relative_to(folder).as_posix()
        digest.update(name.encode('utf8') + b'\0')
        raw = file.read_bytes()
        if file.suffix in {'.py','.js','.css','.html','.txt','.md','.json','.jsonl','.svg','.yaml','.ps1'}:
            raw = raw.replace(b'\r\n', b'\n')
        digest.update(hashlib.sha256(raw).digest())
    return digest.hexdigest()


def package_dir(version, digest):
    number(version)
    if not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{64}', digest):
        raise ValueError('更新包缺少校验值')
    target = storage() / 'versions' / (version + '-' + digest[:20])
    if target.resolve() != target:
        raise ValueError('版本目录不能指向其他位置')
    return target


def active():
    try:
        record = json.loads(pointer().read_text(encoding='utf8'))
        dest = package_dir(record['version'], record['sha256'])
        if dest.is_dir() and _tree(dest) == record['tree']:
            return record['version'], dest
    except (KeyError, ValueError, OSError, TypeError):
        pass
    return None, None


def _snapshot():
    # Codex may retire the previous cache when plugin add succeeds. A stable copy
    # keeps this server's UI, subprocesses and open projects on the running version.
    stamp = _tree(ROOT)
    target = storage() / 'running' / stamp
    if target.is_dir() and _tree(target) == stamp:
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as tmp:
        staging = Path(tmp) / 'program'
        shutil.copytree(ROOT, staging, ignore=shutil.ignore_patterns('__pycache__'))
        if _tree(staging) != stamp:
            raise ValueError('插件缓存发生变化，请重新启动')
        try:
            staging.rename(target)
        except OSError:
            if not target.is_dir() or _tree(target) != stamp:
                raise
    return target


def delegate(script):
    """Run an explicitly installed version next time. Never replace the open program."""
    if os.environ.get('FILMSET_BUNDLED') == '1' or ROOT.is_relative_to(storage()):
        return
    candidate, target = active()
    if not candidate or number(candidate) <= number(bundled()):
        changing = sys.argv[1:2] == ['update'] and '--install' in sys.argv[2:]
        if not codex_cache(ROOT) or (script == 'launch.py' and sys.argv[1:2] != ['open'] and not changing):
            return
        try:
            target = _snapshot()
        except (OSError, ValueError):
            return
    if not (target/script).is_file():
        return
    args = sys.argv[1:]
    env = dict(os.environ, _FILMSET_LAUNCHER=str(ROOT), PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1')
    if script == 'studio.py' and not (ROOT/'plugin.json').exists() and not any(a.split('=')[0]=='--workspace' for a in args):
        args = [*args, '--workspace', str(ROOT/'workspace')]
    elif Path.cwd().resolve().is_relative_to(ROOT):
        env.setdefault('FILMSET_WORKSPACE', str(Path.home()/'FilmSet'/'workspace'))
    raise SystemExit(subprocess.call([sys.executable, '-B', '-u', str(target/script), *args], env=env))


class GitHubRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urlsplit(newurl)
        if (url.scheme != 'https' or url.netloc not in {'api.github.com', 'github.com',
                'objects.githubusercontent.com', 'release-assets.githubusercontent.com',
                'github-releases.githubusercontent.com'}):
            raise ValueError('更新下载地址异常，已停止')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url, limit):
    request = urllib.request.Request(url, headers={'User-Agent': 'FilmSet-Release-Check',
                                      'Accept': 'application/vnd.github+json' if url == LATEST else 'application/octet-stream'})
    try:
        with urllib.request.build_opener(GitHubRedirects()).open(request, timeout=18) as response:
            data = response.read(limit + 1)
    except urllib.error.HTTPError as exc:
        if exc.code in (403, 429):
            raise ValueError('GitHub 暂时限制了请求，请稍后再试，或打开发布页') from exc
        raise ValueError(f'GitHub 返回 {exc.code}，请稍后重试') from exc
    except (OSError, HTTPException) as exc:
        raise ValueError('暂时无法连接 GitHub，请检查网络后重试') from exc
    if not data or len(data) > limit:
        raise ValueError('下载内容为空或超过大小限制')
    return data


def latest():
    try:
        doc = json.loads(download(LATEST, 1024*1024))
        tag = doc['tag_name']
        if doc['draft'] is not False or doc['prerelease'] is not False or not tag.startswith('v'):
            raise ValueError('没有可用的正式版')
        version = tag[1:]
        number(version)
        name = 'filmset-' + version + '.zip'
        files = [a for a in doc['assets'] if a.get('name') == name and a.get('state') == 'uploaded']
        if len(files) != 1:
            raise ValueError('本次发布没有完整的插件安装包，请查看发布页')
        file = files[0]
        digest = file.get('digest', '')
        size = file['size']
        if (not isinstance(digest, str) or not re.fullmatch('sha256:[0-9a-f]{64}', digest)
                or type(size) is not int or not 0 < size <= MAX_ZIP):
            raise ValueError('GitHub 未提供有效的安装包大小或校验值')
        return dict(version=version, sha256=digest[7:], size=size,
                    notes=str(doc.get('body') or '')[:6000], published=str(doc.get('published_at') or '')[:10],
                    link=f'{SITE}/releases/tag/{tag}')
    except (json.JSONDecodeError, KeyError, TypeError, AttributeError, UnicodeError) as exc:
        raise ValueError('GitHub 发布信息不完整，请稍后重试') from exc


def unpack(blob, release, target):
    if len(blob) != release['size'] or hashlib.sha256(blob).hexdigest() != release['sha256']:
        raise ValueError('安装包校验失败，保留现有版本')
    seen = set()
    total = 0
    try:
        with ZipFile(io.BytesIO(blob)) as archive:
            if len(archive.infolist()) > 2500:
                raise ValueError('安装包内文件过多')
            for info in archive.infolist():
                name = info.filename
                path = PurePosixPath(name)
                kind = stat.S_IFMT(info.external_attr >> 16)
                total += info.file_size
                if (not name or name!=info.orig_filename or path.is_absolute() or str(path) != name or name.casefold() in seen
                        or re.search(r'[:\\\x00-\x1f]', name) or total > MAX_TREE
                        or any(s.casefold() in ('..', '.git', '.filmset', 'workspace') or s.endswith((' ', '.'))
                               or re.fullmatch(r'(?i)(con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\..*)?',s) for s in path.parts)
                        or kind not in (0, stat.S_IFREG) or info.is_dir() or info.flag_bits & 1):
                    raise ValueError('安装包路径、类型或大小异常，未启用此版本')
                seen.add(name.casefold())
                file = target.joinpath(*path.parts)
                file.parent.mkdir(parents=True, exist_ok=True)
                with file.open('xb') as out, archive.open(info) as src:
                    shutil.copyfileobj(src, out)
        if not all((target/name).is_file() for name in REQUIRED):
            raise ValueError('缺少必要的插件文件，未启用此版本')
        for name in ('plugin.json', '.codex-plugin/plugin.json'):
            manifest = json.loads((target/name).read_text(encoding='utf8'))
            if (manifest['name'] != 'filmset' or manifest['version'] != release['version']
                    or manifest['repository'] != SITE):
                raise ValueError('插件身份或版本不匹配，未启用此版本')
    except (BadZipFile, KeyError, OSError, RuntimeError, TypeError, EOFError, json.JSONDecodeError, zlib.error) as exc:
        raise ValueError('无法展开或识别片场安装包，保留原版') from exc


def activate(release):
    version, digest = release['version'], release['sha256']
    target = package_dir(version, digest)
    if number(version) <= number(bundled()):
        raise ValueError('无需安装更旧或相同的版本')
    url = f'{SITE}/releases/download/v{version}/filmset-{version}.zip'
    data = download(url, release['size'])
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as tmp:
        staging = Path(tmp)/'plugin'
        staging.mkdir()
        unpack(data, release, staging)
        tree = _tree(staging)
        if target.exists():
            if not target.is_dir() or _tree(target) != tree:
                raise ValueError('版本目录已存在且内容不同，未覆盖')
        else:
            staging.rename(target)
    current, _ = active()
    if current and number(current) > number(version):
        raise ValueError('已经安装了更高版本，请重新检查')
    path = pointer()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.' + uuid4().hex + '.tmp')
    tmp.write_text(json.dumps(dict(version=version, sha256=digest, tree=tree)), encoding='utf8')
    tmp.replace(path)
    return target


def sync_codex(target, version):
    """Refresh only the matching, already installed official Git marketplace."""
    if not codex_cache(origin()) or not ROOT.is_relative_to(storage()):
        return ''
    cli = shutil.which(os.environ.get('FILMSET_CODEX') or 'codex')
    if not cli:
        return '未找到 Codex 命令，启动器将直接使用新版。'

    def call(*args):
        result = subprocess.run([cli, 'plugin', *args, '--json'], capture_output=True, check=True,
                                env=dict(os.environ, GIT_TERMINAL_PROMPT='0'), timeout=90, creationflags=NO_WINDOW)
        return json.loads(result.stdout)
    try:
        listed = call('list', '--marketplace', 'filmset-tools')
        installed = next(p for p in listed['installed'] if p.get('pluginId') == 'filmset@filmset-tools')
        src = installed.get('marketplaceSource', {})
        if src.get('sourceType') != 'git' or src.get('source') not in (SITE, SITE+'.git'):
            return '本地插件源保持原样，Codex 列表可能仍显示原安装版本。'
        if installed['version'] != origin().name or not installed.get('enabled'):
            return 'Codex 安装记录已更改，未重装其他版本。'
        changed = call('marketplace','upgrade','filmset-tools')
        roots = changed.get('upgradedRoots', [])
        if changed.get('errors') or len(roots) != 1:
            raise ValueError()
        candidate = Path(roots[0])/'plugins'/'filmset'
        if not candidate.is_dir() or _tree(candidate) != _tree(target):
            return '插件源与正式版不同，已保留原注册信息，启动器将使用校验通过的正式版。'
        result = call('add', 'filmset@filmset-tools')
        if result['version'] != version:
            raise ValueError()
        return 'Codex 插件登记已同步，请新开本地对话。'
    except (ValueError, OSError, KeyError, TypeError, StopIteration, subprocess.SubprocessError):
        return '无法同步 Codex 的登记信息，原启动器仍可载入新版。'


class Manager:
    """One explicit check, then an optional confirmation bound to the checked artifact."""
    def __init__(self):
        self.token = uuid4().hex
        self.lock = threading.Lock()
        self.offer = None

    def status(self):
        version = bundled()
        pending, _ = active()
        if pending and number(pending) <= number(version):
            pending = None
        return dict(current=version, pending=pending, token=self.token,
                    installed=codex_cache(origin()), link=SITE+'/releases/latest')

    def check(self):
        result = self.status()
        self.offer = None
        info = latest()
        if number(info['version']) > number(result['pending'] or result['current']):
            self.offer = (time.monotonic(), info.copy())
        return dict(result, **info, available=self.offer is not None)

    def install(self, version, digest):
        if not self.lock.acquire(blocking=False):
            raise ValueError('正在更新片场，请稍候')
        try:
            offer = self.offer
            if (not offer or time.monotonic()-offer[0] > 1800 or offer[1]['version'] != version
                    or offer[1]['sha256'] != digest):
                raise ValueError('更新信息已过期，请重新检查')
            target = activate(offer[1])
            self.offer = None
            note = sync_codex(target, version)
            return dict(pending=version, note=note)
        finally:
            self.lock.release()
