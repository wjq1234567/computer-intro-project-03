"""Exercise the dubbed production path with generated samples and no user recordings."""
import csv
import hashlib
import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace

from filmset.native import dubbing, editing, handoff
from filmset.native.runtime import Runtime
from filmset.native.soundtrack import Soundtrack, voice_region
from filmset.native.timeline import HZ, read, schedule, shot_code, validate_dubbing


def wav(path, pcm, width, rate=HZ):
    with wave.open(str(path), 'wb') as handle:
        handle.setparams((1, width, rate, 0, 'NONE', ''))
        handle.writeframes(pcm)


class DubbingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.pack = self.home/'试音'
        self.cuts = self.pack/'按镜预剪'
        self.cuts.mkdir(parents=True)
        self.board = self.home/'分镜稿.md'
        self.voice = self.home/'旁白稿.md'
        self.srt = self.pack/'全片旁白_预剪.srt'
        self.full = self.pack/'全片旁白_预剪.wav'
        self.table = self.pack/'剪辑对照.csv'
        self.board.write_text('## 一、变换\n### 42A 左\n向左\n- **声音与剪辑**　木琴\n'
                              '### 42B 右\n向右\n## 制作附录甲\n### 99 例外\n', encoding='utf8')
        self.voice.write_text('## 一、变换\n### 42A 左\n> 试听\n第一句\n'
                              '### 42B 右\n第二句\n', encoding='utf8')
        self.srt.write_text('1\n00:00:00,040 --> 00:00:00,225\n第一句\n\n'
                            '2\n00:00:02,505 --> 00:00:02,875\n第二句\n', encoding='utf-8-sig')
        with self.table.open('w', encoding='utf-8-sig', newline='') as out:
            writer = csv.writer(out)
            writer.writerow(['镜号','镜名','成片起','成片止','镜长秒','处理后源文件','预剪文件'])
            writer.writerow(['镜42A','左','00:00','00:02.500','2.500','A.wav','42A.wav'])
            writer.writerow(['镜42B','右','00:02.500','00:03','0.5','B.wav','42B.wav'])
        self.record(2)

    def record(self, width):
        # Use every byte, including the low byte of 24-bit PCM. Vary all samples
        # so an off-by-one error in seeking cannot pass the content comparison.
        block = b''.join((i*167 % (1 << (width*8))).to_bytes(width, 'little') for i in range(4093))
        self.pcm = (block*36)[:3*HZ*width]
        self.boundary = 120000*width
        wav(self.full, self.pcm, width)
        wav(self.cuts/'42A.wav', self.pcm[:self.boundary], width)
        wav(self.cuts/'42B.wav', self.pcm[self.boundary:], width)

    def load(self):
        return dubbing.read_pack(self.pack, self.board, self.voice)

    def change(self, path, old, new):
        source = path.read_text(encoding='utf-8-sig')
        self.assertIn(old, source)
        path.write_text(source.replace(old, new), encoding='utf8')

    def test_import_and_editorial_ids(self):
        tl = self.load()
        first, second = tl['shots']
        self.assertEqual(tl['total'], 3)
        self.assertEqual([shot_code(r) for r in tl['shots']], ['42A','42B'])
        self.assertEqual(shot_code({'n':7}), '007')
        self.assertEqual(first['group'], '变换')
        self.assertEqual(first['shot'], '向左')
        self.assertIn('木琴', first['notes'])
        self.assertEqual(second['text'], '第二句')
        self.assertEqual(second['voice']['source'], 'B.wav')
        self.assertEqual(len(second['voice']['peaks']), 25)
        self.assertEqual(tl['dubbing']['pcmSha256'], hashlib.sha256(self.pcm).hexdigest())
        self.assertEqual(voice_region(tl, second), (120000,24000))
        self.assertEqual(voice_region(tl, second, 0), (120240,17760))
        self.assertEqual(voice_region(tl, first, 0), (1920,8880))
        with self.assertRaisesRegex(ValueError, '字幕'):
            voice_region(tl, first, 1)
        rows = {r['n']:r for r in tl['shots']}
        self.assertIn('42B', editing.revision_label({'n':2, 'targets':[2]}, rows))
        self.assertIn('42A–42B', editing.revision_label({'n':1, 'targets':[1,2]}, rows))
        self.assertIn('42B,00:00:02.500', schedule([dict(second, module='scene.py')]))
        desc = handoff.shot_description(dict(second, origin=2.5),tl['cues'])
        self.assertEqual((desc['code'], desc['n'], desc['cues'][0]['start']), ('42B',2,.005))
        self.assertNotIn('peaks', str(desc))

    def test_show_only_in_shot_audio_and_keep_cross_cut_subtitle(self):
        self.change(self.srt, '00:00:00,225', '00:00:02,501')
        tl = self.load()
        self.assertEqual(tl['cues'][0]['b'], 2.501)
        self.assertEqual(voice_region(tl,tl['shots'][0],0), (1920,118080))

    def test_pcm_replaced_without_length_change(self):
        wav(self.cuts/'42B.wav', b'\0'*48000, 2)
        with self.assertRaisesRegex(ValueError, '与全片不同'):
            self.load()

    def test_single_sample_missing(self):
        wav(self.cuts/'42B.wav', self.pcm[self.boundary:-2], 2)
        with self.assertRaisesRegex(ValueError, '采样点'):
            self.load()

    def test_wrong_rate_or_depth(self):
        for width, rate in [(2,44100),(1,HZ),(4,HZ)]:
            with self.subTest(width=width, rate=rate):
                wav(self.full, self.pcm, width, rate)
                with self.assertRaisesRegex(ValueError, '48 kHz'):
                    self.load()

    def test_invalid_filename_or_table(self):
        self.change(self.table, '42B.wav', '../42B.wav')
        with self.assertRaisesRegex(ValueError, '文件名'):
            self.load()
        self.change(self.table, '成片起', '缺失')
        with self.assertRaisesRegex(ValueError, '成片起'):
            self.load()

    def test_time_and_order_mismatches(self):
        self.change(self.table, '0.5,B.wav', '0.49,B.wav')
        with self.assertRaisesRegex(ValueError, '时长'):
            self.load()
        self.change(self.table, '0.49,B.wav', '0.5,B.wav')
        self.voice.write_text('### 42B 右\n第二句\n### 42A 左\n第一句', encoding='utf8')
        with self.assertRaisesRegex(ValueError, '顺序'):
            self.load()
        self.change(self.board, '42B', '42A')
        with self.assertRaisesRegex(ValueError, '重复'):
            self.load()

    def test_captions_and_clock(self):
        for value in ['23:60','01:60:00','00:00:-0.1','00:NaN','1e2','00:01e0']:
            with self.subTest(value=value), self.assertRaises(ValueError):
                dubbing.clock(value)
        self.assertEqual(dubbing.clock('01:01:01,123'),3661.123)
        self.change(self.srt, '00:00:02,505', '00:00:00,155')
        with self.assertRaisesRegex(ValueError, '重叠'):
            self.load()

    def test_corrupt_waveform_or_editorial_id(self):
        for field, value in [('first',120001),('samples',23999),('peaks',[]),('peaks',[129]*25)]:
            tl = self.load()
            tl['shots'][1]['voice'][field] = value
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, '配音长度或波形'):
                validate_dubbing(tl)
        tl = self.load()
        tl['shots'][1]['code'] = '42a'
        with self.assertRaisesRegex(ValueError, '重复'):
            validate_dubbing(tl)
        tl = self.load()
        tl['cues'][0]['k'] = 999
        with self.assertRaisesRegex(ValueError, '字幕序号'):
            validate_dubbing(tl)
        self.assertIsNone(validate_dubbing({'shots':[]}))

    def test_no_in_place_import(self):
        for dest in [self.pack,self.cuts]:
            with self.assertRaisesRegex(ValueError, '独立'):
                dubbing.prepare(self.pack,self.board,self.voice,dest,None)
        self.assertFalse((self.pack/'旁白音频.m4a').exists())

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), '需要 FFmpeg 和 FFprobe')
    def test_lossless_import_and_exact_wav_export(self):
        for width in [2,3]:
            with self.subTest(width=width):
                self.record(width)
                out = self.home/f'新工程 {width}'
                tl = dubbing.prepare(self.pack,self.board,self.voice,out,shutil.which('ffmpeg'))
                self.assertEqual(read(out/'制作工程'/'时间线.json'), tl)
                voice = out/'旁白音频.m4a'
                src = SimpleNamespace(base=tl, dubbing=tl['dubbing'], build=out, voice=voice,
                                      mix=out/'mix.m4a', score=out/'score.flac', hashes={voice},
                                      original={s['n']:s for s in tl['shots']}, check_inputs=lambda:None)
                rt = Runtime(out, src)
                rt.ff, rt.probe = shutil.which('ffmpeg'), shutil.which('ffprobe')
                audio = Soundtrack(rt)
                for cue in [None,0]:
                    path = audio.clip(2,'voice',cue)
                    self.assertEqual(path, audio.clip(2,'voice',cue))
                    pcm = subprocess.check_output([rt.ff,'-v','error','-i',str(path),
                                                   '-f',f's{width*8}le','-'])
                    start,size = (120000,24000) if cue is None else (120240,17760)
                    self.assertEqual(pcm, self.pcm[start*width:(start+size)*width])
                for n, track in [(3,'voice'), (2,'score'), (2,'none')]:
                    with self.assertRaises(ValueError):
                        audio.clip(n, track)
