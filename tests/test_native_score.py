"""A sound proposal is data, scoped to the native dubbed cut, never executable."""
import array
import ast
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch
import wave

from filmset.native import score_cues as score
from filmset.native.media import Media
from filmset.native.segments import validate_code,plan
from filmset.native.timeline import HZ


class ScoreCueTests(unittest.TestCase):
    def test_only_literal_bounded_intervals_in_the_right_order(self):
        self.assertEqual(score.read_cues(ast.parse("x = 1")),())
        self.assertEqual(score.read_cues(ast.parse(
            "SOUND_CUES: tuple = [('mute-score',0,.5),('double-tone',.5,.4)]")),
            ((0,24000,'mute-score'),(24000,43200,'double-tone')))
        for expr in ["None","open('bad')","[('delete',0,.5)]","[('mute-score',0)]",
                     "[('mute-score',False,.5)]","[('mute-score',1e999,1)]",
                     "[('mute-score',-.05,.5)]","[('mute-score',.1,121)]",
                     "[('double-tone',.2,.01)]","[('double-tone',.2,1.21)]",
                     "[('mute-score',0,.5),('double-tone',.42,.3)]",
                     "[('mute-score',0,.5)]\nSOUND_CUES = []",
                     repr([('mute-score',n,.5) for n in range(13)])]:
            with self.subTest(expr=expr), self.assertRaises(ValueError):
                validate_code(f"SOUND_CUES = {expr}\ndef draw(n,p,t): pass\n")

    def test_shot_local_and_stem_required(self):
        src=SimpleNamespace(dubbing=True,score='score',voice='voice',mix='mix',
                            hashes={'score','voice'},original={1:dict(start=1.25,end=2)})
        program=Mock()
        program.sound_cues.return_value=((0,36000,'mute-score'),)
        edit=plan(False,{'1':'a'})
        self.assertEqual(score.gather(src,program,edit),[(60000,96000,'mute-score')])
        with self.assertRaises(ValueError):score.gather(src,program,plan(True,edit['edits']))
        with self.assertRaises(ValueError):score.gather(src,program,plan(False,{'2':'a'}))
        program.sound_cues.return_value=((0,36001,'mute-score'),)
        with self.assertRaisesRegex(ValueError,'长度'):score.gather(src,program,edit)
        program.sound_cues.return_value=((0,36000,'mute-score'),)
        src.hashes.remove('score')
        with self.assertRaisesRegex(ValueError,'分轨'):score.gather(src,program,edit)

    def test_preview_filter_and_no_execution_on_cached_only(self):
        src=SimpleNamespace(dubbing=True,score='score',voice='voice',mix='mix',
                            hashes={'score','voice'},original={1:dict(start=1,end=2)})
        program=Mock()
        program.sound_cues.return_value=((0,36000,'mute-score'),)
        edit=plan(False,{'1':'a'})
        media=SimpleNamespace(src=src,segments=program,audio=Mock())
        with patch.object(score,'prepare') as render,patch.object(score,'paths',return_value=(Mock(),Mock())) as paths:
            self.assertEqual(Media.sound(media,edit,ids=[2]),('score','mix'))
            self.assertEqual(Media.sound(media,edit,ids=[1],cached_only=True),paths.return_value)
            paths.return_value[0].is_file.return_value=False
            with self.assertRaises(ValueError):Media.sound(media,edit,cached_only=True)
            render.assert_not_called()
            self.assertIs(Media.sound(media,edit),render.return_value)
            render.assert_called_once()

    def test_packet_windows_merge_and_do_not_extend_past_track(self):
        self.assertEqual(score.windows([],100000),[])
        cues=[(0,6144,'a'),(8192,16000,'b'),(92750,100000,'c')]
        self.assertEqual(score.windows(cues,100000),[(0,20480),(88064,100000)])

    def test_cue_sheet_keeps_partial_events_and_removes_silenced_ones(self):
        text='0000.750\t部分\t0.500\n0001.100\t上行\t0.750\n0003.000\t其他\n'
        result=score.events(text,[(HZ,2*HZ,'mute-score'),(2*HZ,2*HZ+19200,'double-tone')])
        self.assertNotIn('上行',result)
        self.assertIn('部分',result)
        self.assertIn('0002.000\t双音提示\t0.400',result)
        self.assertIn('暂时静音',result)
        self.assertTrue(result.endswith('其他\n'))

    @unittest.skipUnless(shutil.which('ffmpeg'),'needs FFmpeg')
    def test_rendered_bed_changes_only_the_declared_samples(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            bed=folder/'bed.wav'
            with wave.open(str(bed),'wb') as out:
                out.setparams((2,2,HZ,0,'NONE',''))
                out.writeframes(b'\x00\x10\x00\x10'*HZ)
            cues=[(3840,18240,'double-tone'),(24000,43200,'mute-score')]
            inputs,graph=score.score_graph(folder,cues,HZ)
            args=['ffmpeg','-hide_banner','-nostdin','-loglevel','error','-i',bed]
            for file in inputs:args+=['-i',file]
            pcm=subprocess.check_output([*args,'-filter_complex',graph,'-map','[stem]','-f','s16le','pipe:1'])
            data=array.array('h',pcm)
            if sys.byteorder!='little':data.byteswap()
            self.assertEqual(len(data),HZ*2)
            self.assertEqual(data[::2],data[1::2])
            left=data[::2]
            self.assertEqual(set(left[:3840]+left[18240:24000]+left[43200:]),{4096})
            self.assertGreater(max(left[3840:11040]),5300)
            self.assertGreater(max(left[11040:18240]),5300)
            self.assertEqual(set(left[25920:41280]),{0})
            self.assertGreater(left[24000],left[24960])
            self.assertLess(left[42240],left[43199])
