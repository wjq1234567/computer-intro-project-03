"""No network, Codex installation or real user profile is needed for these checks."""
import hashlib
from http.client import HTTPConnection, IncompleteRead
import io
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo

from filmset import updates as u
from studio import Studio, StudioServer


def fixture(version='3.10.0', *, extra=None, manifest=None, missing=None):
    buf = io.BytesIO()
    meta = dict(name='filmset', version=version, repository=u.SITE) if manifest is None else manifest
    with ZipFile(buf, 'w') as file:
        for name in sorted(u.REQUIRED):
            if name == missing:
                continue
            body = json.dumps(meta) if name.endswith('plugin.json') else ''
            if name == 'launch.py':
                body = 'print("standalone ' + version + '")'
            file.writestr(name, body)
        if extra is not None:
            file.writestr(extra, b'bytes')
    data = buf.getvalue()
    if extra == 'folder\\bad':
        # Python's ZIP writer on Windows rewrites separators on output.
        data = data.replace(b'folder/bad',b'folder\\bad')
    return data, dict(sha256=hashlib.sha256(data).hexdigest(), size=len(data), version=version,
                      notes='Release', link=u.SITE+'/releases/tag/v'+version, published='2026-04-01')


class Updates(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.original = self.root/'test-launcher'
        self.original.mkdir()
        (self.original/'plugin.json').write_text('{"version":"3.9.7"}', encoding='utf8')
        self.patches = [
            patch.dict(os.environ, USERPROFILE=str(self.root), HOME=str(self.root),
                       CODEX_HOME=str(self.root/'isolated-codex'), FILMSET_BUNDLED='0'),
            patch.object(u,'ROOT',self.original)
        ]
        for mock in self.patches:
            mock.start()
            self.addCleanup(mock.stop)
        self.assertTrue(u.storage().is_relative_to(self.root))
        self.blob, self.release = fixture()

    def test_check_is_opt_in_stable_and_semantic(self):
        manager = u.Manager()
        with patch.object(u, 'download', side_effect=AssertionError('unexpected network')):
            self.assertFalse(manager.status()['pending'])
            self.assertFalse(u.storage().exists())
        asset = dict(name='filmset-3.10.0.zip', state='uploaded', size=len(self.blob),
                     digest='sha256:'+self.release['sha256'])
        doc = dict(tag_name='v3.10.0', draft=False, prerelease=False, assets=[asset])
        def check(**change):
            with patch.object(u,'download',return_value=json.dumps(doc | change).encode()) as fetch:
                result=manager.check()
                fetch.assert_called_once_with(u.LATEST,1024*1024)
                return result
        offer=check()
        self.assertTrue(offer['available'])
        self.assertEqual(offer['version'],'3.10.0')
        for change in (dict(draft=True),dict(prerelease=True),dict(tag_name='v3.10.0-rc1'),
                       dict(assets=[asset,asset]),dict(assets=[asset | dict(digest='')]),
                       dict(assets=[asset | dict(size=u.MAX_ZIP+1)]),dict(assets=[])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                check(**change)
        self.assertIsNone(manager.offer)
        for version in ('3.8.99','3.9.7'):
            with patch.object(u,'latest',return_value=self.release | dict(version=version)):
                self.assertFalse(manager.check()['available'])

    def test_incomplete_download_and_foreign_redirect(self):
        with patch.object(u.urllib.request, 'build_opener') as opener:
            opener.return_value.open.side_effect=IncompleteRead(b'partial')
            with self.assertRaisesRegex(ValueError,'GitHub'):
                u.download(u.LATEST, 300)
        for link in ('http://github.com/test','https://github.com.bad.example/','file:///local'):
            with self.assertRaises(ValueError):
                u.GitHubRedirects().redirect_request(None,None,302,'',{},link)

    def test_rejects_malformed_and_mismatched_packages(self):
        link = ZipInfo('just-a-link')
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        packs=[(self.blob[:-1], self.release), (b'!' + self.blob[1:], self.release),
               fixture(missing='launch.py'), fixture(manifest=dict(name='filmset',version='3.10.1',repository=u.SITE)),
               fixture(manifest=dict(name='filmset',version='3.10.0',repository='https://example.org/'))]
        packs += [fixture(extra=f) for f in (link,'../outside','x/./file','C:temp','AUX.txt','folder\\bad',
                                            'Workspace/user.wav','folder./x','PLUGIN.JSON','/absolute')]
        for i,(blob, release) in enumerate(packs):
            with self.subTest(i=i), TemporaryDirectory(dir=self.root) as tmp, self.assertRaises(ValueError):
                u.unpack(blob,release,Path(tmp))
        self.assertFalse((self.root/'outside').exists())
        self.assertFalse(u.pointer().exists())

    def test_offer_required_expiry_and_failed_install_leave_project_intact(self):
        manager = u.Manager()
        project=self.root/'我的工程.json'
        project.write_bytes(b'unchanged')
        v,d = self.release['version'], self.release['sha256']
        with patch.object(u,'latest',return_value=self.release), patch.object(u,'download',return_value=b'bad') as fetch:
            with self.assertRaisesRegex(ValueError,'重新检查'):
                manager.install(v,d)
            manager.check()
            for args in ((v,'0'*64),('9.0.0',d)):
                with self.assertRaises(ValueError):
                    manager.install(*args)
            with patch.object(u.time,'monotonic',return_value=manager.offer[0]+1801),self.assertRaises(ValueError):
                manager.install(v,d)
            fetch.assert_not_called()
            with self.assertRaisesRegex(ValueError,'校验失败'):
                manager.install(v,d)
            fetch.assert_called_once_with(u.SITE+'/releases/download/v3.10.0/filmset-3.10.0.zip',len(self.blob))
        self.assertFalse(u.pointer().exists())
        self.assertEqual(project.read_bytes(),b'unchanged')

    def test_real_relaunch_side_by_side_and_damaged_copy_fallback(self):
        src=Path(__file__).resolve().parents[1]/'plugins'/'filmset'
        (self.original/'filmset').mkdir()
        for name in ('launch.py','filmset/__init__.py','filmset/updates.py'):
            shutil.copyfile(src/name,self.original/name)
        def start(**flags):
            result=subprocess.run([sys.executable,'-B',str(self.original/'launch.py'),'--version'],
                                  cwd=self.root, env=dict(os.environ,**flags), check=True, capture_output=True)
            return result.stdout.decode('utf8').strip()
        self.assertEqual(start(),'Film Set 3.9.7')
        manager=u.Manager()
        with patch.object(u,'latest',return_value=self.release),patch.object(u,'download',return_value=self.blob):
            offer=manager.check()
            self.assertEqual(manager.install(offer['version'],offer['sha256'])['pending'],'3.10.0')
            self.assertFalse(manager.check()['available'])
            self.assertEqual(manager.status()['current'],'3.9.7')
            self.assertEqual(start(),'standalone 3.10.0')
            self.assertEqual(start(FILMSET_BUNDLED='1'),'Film Set 3.9.7')
            version,folder=u.active()
            self.assertEqual(version,'3.10.0')
            (folder/'launch.py').write_text('print("unverified")',encoding='utf8')
            self.assertEqual(start(),'Film Set 3.9.7')
            with self.assertRaisesRegex(ValueError,'未覆盖'):
                u.activate(offer)

    def test_early_refusal_discards_only_small_requests_after_sending_status(self):
        for length,consumed in [('5',5),('0',0),('67108864',0),('invalid',0)]:
            calls=[]
            stream=io.BytesIO(b'xxxxx')
            request=SimpleNamespace(headers={'Content-Length':length},rfile=stream,
                                    send_error=lambda code:calls.append((code,stream.tell())),
                                    connection=SimpleNamespace(settimeout=lambda seconds:self.assertLess(seconds,1)))
            Studio.reject_post(request,403)
            self.assertEqual(calls,[(403,0)])
            self.assertEqual(stream.tell(),consumed)

    def test_http_confirmation_same_origin_and_busy_job(self):
        s=StudioServer(('127.0.0.1',0), Studio)
        self.addCleanup(s.server_close)
        s.project=SimpleNamespace(job=dict(phase='idle'),chat=SimpleNamespace(active=False))
        thread=Thread(target=s.serve_forever,kwargs={'poll_interval':.05},daemon=True)
        thread.start()
        self.addCleanup(s.shutdown)
        def request(path,data=None,token=None,origin=None):
            conn=HTTPConnection('127.0.0.1',s.server_port,timeout=5)
            try:
                headers={'Content-Type':'application/json'}
                if token:headers['X-Filmset-Update']=token
                if origin:headers['Origin']=origin
                conn.request('GET' if data is None else 'POST','/api/'+path,
                             json.dumps(data) if data is not None else None,headers)
                res=conn.getresponse()
                body=res.read()
                return res.status,json.loads(body) if res.status!=403 else {}
            finally:
                conn.close()
        with patch.object(u,'latest',return_value=self.release) as check,patch.object(u,'download',return_value=self.blob):
            status,local=request('version')
            token=local['token']
            self.assertEqual(status,200)
            self.assertEqual(request('version',origin='https://example.org')[0],403)
            self.assertEqual(request('check-update',{})[0],403)
            check.assert_not_called()
            status,result=request('check-update',{},token)
            self.assertTrue(result['available'])
            payload={k:result[k] for k in ('version','sha256')}
            def attempt():
                return request('install-update',payload,token)[0]
            self.assertEqual(attempt(),400)
            payload.update(confirmed=True)
            s.project.job['phase']='running'
            self.assertEqual(attempt(),409)
            s.project.job['phase']='done'
            s.project.chat.active=True
            self.assertEqual(attempt(),409)
            self.assertFalse(u.pointer().exists())
            s.project.chat.active=False
            self.assertEqual(attempt(),200)
            self.assertEqual(request('version')[1]['pending'],'3.10.0')
            self.assertEqual(attempt(),400)
