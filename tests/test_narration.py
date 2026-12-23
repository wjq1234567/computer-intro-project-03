"""Ordinary storyboards use verified takes, never a machine voice or its cache."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import wave

import numpy as np

from filmset import books, narration
from filmset.native import practice
from filmset.project import Project
from filmset.render import ROOT, digest, run, tool, voice_track


class Narration(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.work = self.base / 'empty'
        self.script = self.base / '短片.jsonl'
        self.spoken = '打个招呼。'
        self.script.write_text(json.dumps(dict(unitId='test-01', title='开头', duration=1.0, spoken=self.spoken)),
                               encoding='utf8')
        self.takes = self.base / '已确认配音'
        self.takes.mkdir()
        self.p = Project(self.work, self.script)

    def render_test_signal(self, length=.6, value=1372, uid='test-01'):
        # A short calibration signal with silence on each side, never a synthetic voice.
        sample=np.zeros(round(length*narration.RATE),dtype='<i2')
        sample[4400:-3700:2]=value
        sample[4401:-3700:2]=-value
        with wave.open(str(self.takes/(uid+'.wav')),'wb') as w:
            w.setparams((1,2,narration.RATE,0,'NONE',''))
            w.writeframes(sample.tobytes())
        return sample.tobytes()

    def import_all(self):
        self.p.voice_table=narration.import_folder(self.work,self.takes,self.p.shots())

    def test_existing_system_speech_cache_never_counts_as_a_recording(self):
        old=self.work/'speech'
        old.mkdir(exist_ok=True)
        self.render_test_signal()
        shutil.copyfile(self.takes/'test-01.wav', old/(digest(self.spoken)+'.wav'))
        self.p.record('settings',settings=dict(voice=True,captions=True))
        with patch('subprocess.Popen',side_effect=AssertionError('no system speech')):
            p=Project(self.work,self.script)
            state=p.state()
            self.assertFalse(state['settings']['voice'])
            self.assertEqual(state['narration']['missing'],['test-01'])
            with self.assertRaisesRegex(ValueError,'补齐'):
                p.change('settings',dict(rev=p.rev,voice=True,captions=True))
        self.assertFalse((ROOT/'filmset'/'voice.ps1').exists())
        files=[*ROOT.joinpath('filmset').rglob('*.py'),ROOT/'launch.py',ROOT/'studio.py']
        for path in files:
            text=path.read_text(encoding='utf8').lower()
            self.assertNotIn('speechsynthesizer',text)
            self.assertNotIn('voice.ps1',text)
        policy=(ROOT/'skills/filmset/SKILL.md').read_text(encoding='utf8')
        self.assertIn('Windows 讲述人',policy)
        self.assertIn('--narration',policy)

    @unittest.skipUnless(tool(), 'requires FFmpeg')
    def test_use_exact_take_including_silences_and_invalidate_when_editing(self):
        expected=self.render_test_signal()
        self.import_all()
        saved=self.p.state()
        self.assertTrue(saved['settings']['voice'])
        self.assertEqual(saved['narration']['examples'],0)
        shot=saved['shots'][0]
        self.assertNotIn('voiceKey',shot)
        out=voice_track([(self.p.voiced([shot])[0],30)],self.base,self.work,tool(),lambda *_:None)
        with wave.open(str(out)) as w:
            self.assertEqual(w.getframerate(),48000)
            self.assertEqual(w.readframes(48000),expected.ljust(96000,b'\0'))
        p=Project(self.work,self.script)
        self.assertTrue(p.state()['narration']['ready'])
        new=p.change('edit',dict(rev=0,unitId='test-01',shot=shot | {'spoken':'换一句。'}))
        self.assertFalse(new['settings']['voice'])
        self.assertNotEqual(saved['full']['name'],new['full']['name'])
        old=p.change('restore',dict(rev=p.rev,unitId='test-01',index=0))
        self.assertEqual(saved['full']['name'],old['full']['name'])
        self.render_test_signal(value=2860)
        self.import_all()
        self.assertNotEqual(saved['full']['name'],self.p.state()['full']['name'])
        asset=next(s for s in (self.work/'narration').glob('*.pcm') if s.stem in self.p.voice_table.values())
        asset.write_bytes(b'gone')
        self.assertFalse(self.p.state()['settings']['voice'])

    @unittest.skipUnless(tool(), 'requires FFmpeg')
    def test_bad_take_rejected_without_changing_existing_mapping(self):
        self.render_test_signal()
        self.import_all()
        before=narration.load(self.work)
        for length,value,reason in [(1.1,200,'长于'),(.4,0,'可听')]:
            self.render_test_signal(length,value)
            with self.assertRaisesRegex(ValueError,reason):
                self.import_all()
            self.assertEqual(before,narration.load(self.work))
        (self.takes/'test-01.aac').write_bytes(b'more')
        with self.assertRaisesRegex(ValueError,'同名'):
            self.import_all()
        self.assertEqual(before,narration.load(self.work))

    def test_demo_recordings_are_bound_to_the_example_and_exact_script(self):
        for script in ('月影追光.jsonl','星灯归航.jsonl','返工练习.jsonl','风的来信.txt'):
            demo=narration.DEMO/script
            (self.base/demo.stem).mkdir()
            p=(books.from_text if demo.suffix=='.txt' else Project)(self.base/demo.stem,demo)
            state=p.state()
            self.assertTrue(state['narration']['ready'],script)
            self.assertEqual(state['narration']['examples'],len(state['shots']))
            for s in state['shots']:
                self.assertEqual(narration.catalog()[s['unitId']]['samples'],round(s['duration']*48000))
            if demo.suffix=='.jsonl':
                copied = self.base/script
                shutil.copyfile(demo,copied)
                self.assertFalse(Project(self.work,copied).state()['settings']['voice'])
                first=state['shots'][0]
                change=p.change('edit',dict(rev=p.rev,unitId=first['unitId'],shot=first | {'spoken':'新的台词。'}))
                self.assertEqual(change['narration']['missing'],[first['unitId']])
                self.assertTrue(all(not s['voiceReady'] for s in p.voiced(p.shots())))
                self.assertNotIn('voiceKey',p.export())

    @unittest.skipUnless(tool(), 'requires FFmpeg')
    def test_native_lessons_have_exact_48khz_voices_and_music(self):
        for name,table in [('sound',practice.timeline_for_practice()),('chain',practice.timeline_for_chain())]:
            pcm=practice.decode(tool(),name)
            self.assertEqual(len(pcm),table['dubbing']['samples'])
            self.assertLess(np.max(abs(pcm.astype(int))),32766)
            for q in table['cues']:
                clip=pcm[round(q['a']*48000):round(q['b']*48000)].astype(float)
                self.assertGreater(np.sqrt(np.mean(clip*clip)),300)
        for name in ('chainfx','moonlight'):
            stereo=practice.decode(tool(),name,2)
            self.assertEqual(stereo.shape,(26*48000,2))
            self.assertLess(np.max(abs(stereo)),1)

    @unittest.skipUnless(tool(),'requires FFmpeg')
    def test_end_to_end_sheet_import_export_and_one_off_mute(self):
        def cli(*args):
            result=subprocess.run([sys.executable,'-B',str(ROOT/'launch.py'),'build',str(self.script),*args,
                                   '--workspace',str(self.base/'cli-work')],cwd=self.base,timeout=90,
                                  env=dict(os.environ,FILMSET_PYTHON=sys.executable,FILMSET_BUNDLED='1',PYTHONUTF8='1'),
                                  capture_output=True)
            self.assertEqual(result.returncode,0,result.stderr.decode('utf8','replace'))
            return Path(result.stdout.decode('utf8').strip().splitlines()[-1])
        plan=cli('--target','narration')
        self.assertEqual(json.loads(plan.read_text(encoding='utf8'))[0]['file'],'test-01.wav')
        self.render_test_signal()
        first=cli('--target','full','--narration',str(self.takes))
        second=cli('--target','full','--silent')
        self.assertNotEqual(first,second)
        self.assertEqual(cli('--target','full'),first)
        p=Project(plan.parent.parent,self.script)
        p.change('settings',dict(rev=p.rev,voice=False,captions=True))
        self.assertEqual(cli('--target','full','--narration',str(self.takes)),first)
        self.assertEqual(cli('--target','full'),second)
        self.assertTrue(second.is_file())
        samples=run([tool(),'-nostdin','-v','error','-i',str(first),'-map','0:a:0','-ac','1','-f','s16le','-'])
        self.assertGreaterEqual(len(samples),96000)
        self.assertLess(len(samples),99000)
        with self.assertRaises(RuntimeError):
            run([tool(),'-nostdin','-v','error','-i',str(second),'-map','0:a:0','-f','null','-'])
