"""Private music imports use generated audio and a fresh, disposable timeline."""
from io import BytesIO
import json
from pathlib import Path
import shutil
import threading
import unittest
from unittest.mock import Mock, patch
from urllib.parse import quote
import wave

import numpy as np

from filmset.native import mixing, music_uploads as songs
from filmset.native.project import NativeProject
from filmset.native.runtime import Runtime, put_json
from filmset.native.timeline import HZ
from filmset.project import Cancelled, Conflict
from filmset.recording import sha
import test_native_mixing as fixtures


def tone(duration=2.2, freq=229.2, rate=32000):
    file = BytesIO()
    with wave.open(file, 'wb') as w:
        w.setparams((1, 2, rate, 0, 'NONE', 'none'))
        x = np.arange(round(rate * duration)) / rate
        w.writeframes((np.sin(2*np.pi*freq*x)*21000).astype('<i2').tobytes())
    return file.getvalue()


class Imports(unittest.TestCase):
    def setUp(self):
        f = fixtures.Mixing()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.f = f
        self.media = f.media

    def stage(self, data, name="第一首.wav"):
        return songs.stage(self.media, BytesIO(data), len(data), quote(name))

    def test_title_and_invalid_uploads(self):
        self.assertEqual(songs.title(quote(r"C:\test\歌曲.版本2.mp3")), '歌曲.版本2')
        self.assertEqual(songs.title(quote("../<a>*\r\n.wav")), 'a')
        for data, size in [(b'x', 0), (tone(1), songs.MAX_BYTES+1), (tone(1), len(tone(1))+1),
                           (b'#EXTM3U', 7), (b'not audio', 9)]:
            with self.assertRaises(ValueError):
                songs.stage(self.media, BytesIO(data), size, 'x')
        self.assertFalse(list(songs.home(self.media).iterdir()))
        for name in ['music', 'bg-..', 'bg-'+'4'*24+'/b', 'bg-123', None]:
            with self.assertRaises(ValueError):
                songs.directory(self.media, name)
        with self.assertRaises(ValueError):
            songs.remove(self.media, 'demo')
        self.assertEqual(mixing.catalog(self.media), self.f.tracks)

    def test_no_preset_music_desk(self):
        (self.f.lib/'catalog.json').unlink()
        m = mixing.available(self.media,self.f.edit)
        self.assertEqual(m['tracks'], [])
        self.assertEqual(m['defaults']['track'], 'none')
        with patch.object(mixing,'prepare') as prepare:
            mixing.execute(self.media,self.f.edit,'mix-prepare',dict(
                source='current', key=m['cuts'][0]['key']), self.f.report)
            prepare.assert_called_once()

    def test_oversize_and_nonfinite_pcm(self):
        p = self.f.root/'sparse.f32'
        with p.open('wb') as stream:
            stream.truncate((songs.MAX_SECONDS*HZ + 1)*8)
        with self.assertRaisesRegex(ValueError,'30 分钟'):
            songs.process_audio(p,self.media.rt,mixing.peaks,self.f.report)
        silent = np.zeros((HZ,2),dtype='<f4')
        silent[0] = np.nan
        silent.tofile(p)
        with self.assertRaisesRegex(ValueError,'无效采样'):
            songs.process_audio(p,self.media.rt,mixing.peaks,self.f.report)

    def test_stopped_or_broken_decode_is_never_visible(self):
        for exc in (Cancelled(), ValueError('bad audio')):
            self.media.rt.ffmpeg = Mock(side_effect=exc)
            with self.assertRaises(type(exc)):
                songs.finish(self.media,self.stage(tone()),mixing.peaks,self.f.report)
            self.assertEqual(songs.listing(self.media), [])
            self.assertFalse(list(songs.home(self.media).iterdir()))

    def test_staging_is_private_and_does_not_accept_json_paths(self):
        p = NativeProject.__new__(NativeProject)
        p.media,p.src = self.media,self.f.src
        p.stop,p.lock,p.voice_upload = threading.Event(),threading.RLock(),threading.BoundedSemaphore(1)
        p.data = dict(current='one',history=[dict(id='one',plan=self.f.edit)],rev=6)
        p.job,p.chat = dict(phase='idle'),Mock(active=False)
        p.commit = Mock(side_effect=AssertionError('must not commit'))
        wave_bytes = tone()
        def upload(rev=6, key=self.f.key):
            return p.upload_music(BytesIO(wave_bytes),len(wave_bytes),'ok.wav',rev,key)
        with self.assertRaises(Conflict):upload(5)
        with self.assertRaises(Conflict):upload(key='invalid')
        with self.assertRaises((ValueError, KeyError)):p.change('music-upload', {'rev':6,'upload':{'temp':'foo'}})
        p.job['phase'] = 'running'
        with self.assertRaises(Conflict):upload()
        p.job['phase'] = 'idle'
        p.media.rt.ffmpeg = Mock(side_effect=ValueError('bad'))
        status = upload()
        self.assertIn('job',status)
        p.worker.join(10)
        self.assertEqual(p.job['phase'],'error')
        self.assertEqual(p.data['rev'],6)
        self.assertFalse(list(songs.home(self.media).iterdir()))
        p.commit.assert_not_called()


@unittest.skipUnless(shutil.which('ffmpeg'), 'requires FFmpeg')
class ImportAudio(unittest.TestCase):
    def setUp(self):
        f = fixtures.Mixing()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.f = f
        self.media = f.media
        self.media.rt = Runtime(f.work, f.src)

    def add(self,data,name='测试配乐.wav'):
        request=songs.stage(self.media, BytesIO(data), len(data), quote(name))
        return songs.finish(self.media,request,mixing.peaks,self.f.report)

    def test_loop_continuity_dedup_and_existing_sessions(self):
        f=self.f
        put_json(f.folder/'grid.json',dict(key=f.key,levels={}))
        (f.folder/'picture.mp4').write_bytes(b'unchanged')
        old=sha(f.folder/'grid.json')
        item, duplicate = self.add(tone(), '../../私人目录/风声.wav')
        self.assertFalse(duplicate)
        self.assertEqual(item['title'],'风声')
        self.assertEqual(mixing.credit(item),'')
        self.assertNotIn('私人',json.dumps(item,ensure_ascii=False))
        self.assertEqual(self.add(tone(),'rename.wav'),(item,True))
        config=mixing.available(self.media,f.edit)
        self.assertEqual(len(config['tracks']),2)
        self.assertEqual(config['cuts'][0]['key'],f.key)
        self.assertTrue(config['cuts'][0]['ready'])
        self.assertEqual(sha(f.folder/'grid.json'),old)
        levels=mixing.playback_grid(self.media,f.key)['levels']
        self.assertEqual(max(levels[item['id']]),255)
        path,mime,_=mixing.file_for(self.media,f.key,item['id']+'.f32')
        self.assertEqual(mime,'application/octet-stream')
        self.assertEqual(sha(path),item['sha256'])
        self.assertTrue(path.is_relative_to(f.work))
        self.assertEqual(item['samples'],round(HZ*2.2))
        bed=np.fromfile(path,dtype='<f4').reshape(-1,2)
        self.assertTrue(.10 < np.abs(bed).max() < .90)
        self.assertLess(abs(float(bed[-1,0]-bed[item['loopStart'],0])),.012)
        samples=HZ*18+687
        (f.folder/'fx.f32').write_bytes(bytes(samples*8))
        (f.folder/'voice.f32').write_bytes(bytes(samples*4))
        grid=dict(samples=samples,duck=[255]*((samples+mixing.GRID-1)//mixing.GRID))
        cfg=dict(mixing.defaults(item['id']),music=0,duck=0)
        out=np.concatenate([chunk for _,chunk in mixing.mix_blocks(f.folder,path.parent,grid,item,cfg)])
        self.assertEqual(len(out),samples)
        k=item['loopStart']
        expected=np.concatenate([bed,np.tile(bed[k:],(10,1))])[:samples]
        np.testing.assert_allclose(out[3*HZ:-5*HZ],expected[3*HZ:-5*HZ],atol=1e-6)
        # A same-name import of different content is distinct. No preset is modified.
        second, reused=self.add(tone(freq=435),'风声.wav')
        self.assertNotEqual(item['id'],second['id'])
        self.assertFalse(reused)
        changed=type('AnotherMedia',(),{'work':f.work.parent/'other'})()
        self.assertEqual(mixing.catalog(changed),f.tracks)
        songs.remove(self.media,item['id'])
        self.assertFalse(path.exists())
        self.assertEqual(mixing.available(self.media,f.edit)['cuts'][0]['key'],f.key)
        with self.assertRaises(ValueError):mixing.file_for(self.media,f.key,item['id']+'.f32')
        self.assertEqual(self.add(tone())[0]['id'],item['id'])
        self.assertEqual(sha(f.folder/'grid.json'),old)

    def test_silence_too_short_and_damaged_inputs_leave_no_files(self):
        for data in (tone(.2),tone(freq=0),b'RIFF1234WAVEshort'):
            with self.assertRaises(ValueError):self.add(data)
            self.assertFalse(list(songs.home(self.media).iterdir()))

    def test_supported_formats(self):
        input_file=self.f.root/'test.wav'
        input_file.write_bytes(tone())
        for suffix,codec in [('wav','pcm_s16le'),('m4a','aac'),('aac','aac'),('mp3','libmp3lame'),
                             ('flac','flac'),('ogg','libopus'),('webm','libopus')]:
            with self.subTest(suffix=suffix):
                temp=self.f.root/('sample.'+suffix)
                self.media.rt.ffmpeg(['-i',input_file,'-c:a',codec,temp])
                item,_=self.add(temp.read_bytes(),temp.name)
                self.assertTrue(2.1 < item['seconds'] < 2.4)
                self.assertGreater(item['loopStart'],0)
