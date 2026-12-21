"""Local chat handoff without a live Codex account or any real dispatch."""
import json
import os
import subprocess
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path
import threading
import unittest
from unittest.mock import MagicMock, Mock, patch

from test_native import ProjectFixture, VARIANT
from filmset import rework
from filmset.project import Cancelled, Conflict
from filmset.native import chat, chat_delivery, handoff
from filmset.native.media import Media
from filmset.native.project import NativeProject
from filmset.native.runtime import Runtime, atomic, put_json
from filmset.native.soundtrack import Soundtrack
from filmset.native.timeline import read

THREAD='aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'


class ChatTests(ProjectFixture):
    def setUp(self):
        super().setUp()
        frame=self.folder/'sample.png'
        frame.write_bytes(b'image only')
        stack=ExitStack()
        self.addCleanup(stack.close)
        for obj,name,fn in [(Media,'assemble',lambda m,e,*a:m.master(e)),
                            (Media,'proof',lambda *a:frame),
                            (Soundtrack,'audition',lambda s:s.listen)]:
            stack.enter_context(patch.object(obj,name,fn))
        self.transport=stack.enter_context(patch.object(chat_delivery,'enqueue',return_value=False))
        self.p=NativeProject(self.work,self.src)
        self.original=self.p.data['current']
        self.ids=[self.call('note',n=n,frame=3,scope='shot',text='私有意见'+str(i))['note']
                  for i,n in enumerate((1,1,2,3))]
        self.call('bind-chat',thread='codex://threads/'+THREAD.upper(),title='中文\n名称',confirmed=True)
        self.params=dict(thread=THREAD,send=True,notes=self.ids[:3],frames=True)

    def call(self,action,**args):
        return self.p.change(action,dict(rev=self.p.data['rev'],**args))

    def send(self,**fields):
        self.call('chat-batch',**{**self.params,**fields})
        self.p.worker.join(5)
        self.assertEqual(self.p.job['phase'],'done',self.p.job)
        self.root=self.p.chat.folder
        self.ticket=self.root.name
        self.packet=read(self.root/chat.REQUEST)

    def complete(self,number,draw=True):
        group=self.root/f'{number:02}'
        reply=read(group/chat.REPLIES)
        for key in reply['replies']:
            reply['replies'][key]='候选改动' if draw else '待确认'
        if draw:
            atomic(group/chat.CODE,VARIANT)
        else:
            reply['decision']='clarify'
        put_json(group/chat.REPLIES,reply)

    def test_packaged_chat_from_a_different_working_directory(self):
        self.send()
        entry = Path(chat.__file__).resolve().parents[2]/'launch.py'
        guide = (self.root/chat.GUIDE).read_text(encoding='utf-8')
        self.assertIn(str(entry).replace("'", "''"), guide)
        def invoke(action, *args):
            return subprocess.run([sys.executable, '-B', str(entry), 'chat', action,
                                   str(self.root), *args], cwd=self.folder, capture_output=True,
                                  env=dict(os.environ, FILMSET_PYTHON=sys.executable, PYTHONUTF8='1'),
                                  text=True, encoding='utf8', timeout=25)
        started = invoke('start')
        self.assertEqual(started.returncode, 0, started.stderr)
        self.assertNotEqual(invoke('start').returncode, 0)
        self.complete(1)
        progress = invoke('progress', '--message', '第一组已核对')
        self.assertEqual(progress.returncode, 0, progress.stderr)
        self.p.collect_chat()
        self.assertEqual(self.p.state()['chat']['ticket']['done'], 1)
        self.complete(2, False)
        result = invoke('submit')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.p.collect_chat()
        state = self.p.state()
        self.assertEqual(state['chat']['ticket']['phase'], 'received')
        self.assertEqual(state['current'], self.original)
        self.transport.assert_called_once()

    def test_single_dispatch_resume_and_receive_exactly_once(self):
        self.send()
        self.transport.assert_called_once()
        dest,body,stop=self.transport.call_args.args
        self.assertEqual(dest,THREAD)
        self.assertIn('001、002',body)
        self.assertIn(str(self.root/chat.GUIDE),body)
        self.assertNotIn('私有意见',body)
        self.assertNotIn('私有意见3',json.dumps(self.packet,ensure_ascii=False))
        self.assertEqual(len(self.packet['images']),2)
        self.assertEqual(self.p.state()['chat']['ticket']['phase'],'queued')
        with self.assertRaises(Conflict):
            self.call('chat-batch',**self.params)
        with self.assertRaises(Conflict):
            self.call('bind-chat',thread=THREAD,title='换聊天',confirmed=True)
        chat.update(self.root,'start')
        with self.assertRaisesRegex(ValueError,'已有进度'):
            chat.update(self.root,'start')
        self.complete(1)
        with self.assertRaisesRegex(ValueError,'第 2 组'):
            chat.update(self.root,'submit')
        self.assertFalse((self.root/chat.ANSWER).exists())
        chat.update(self.root,'progress','已画第一组')
        self.p=NativeProject(self.work,self.src)
        state=self.p.state()
        self.assertEqual(state['chat']['target']['title'],'中文 名称')
        self.assertEqual(state['chat']['ticket']['done'],1)
        self.assertEqual(state['chat']['ticket']['phase'],'working')
        self.call('note',n=3,frame=20,text='新批注',scope='shot')
        self.complete(2,False)
        chat.update(self.root,'submit')
        prior=read(self.p.chat.pointer)
        self.p.collect_chat()
        state=self.p.state()
        self.assertEqual(state['current'],self.original)
        self.assertEqual(state['rev'],6)
        self.assertEqual(state['chat']['ticket']['phase'],'received')
        self.assertFalse(state['chat']['ticket']['active'])
        self.assertEqual([len(n['offers']) for n in state['notes']],[1,1,1,0,0])
        a,b,c=[n['offers'][0] for n in state['notes'][:3]]
        self.assertTrue(a['key'])
        self.assertEqual(a['key'],b['key'])
        self.assertEqual(a['source'],'Codex · 聊天')
        self.assertIsNone(c['key'])
        self.assertEqual(a['batch'],self.ticket)
        self.assertIsNone(a['comparison'])
        # Simulate exit after committing the edition, before marking the receipt.
        put_json(self.p.chat.pointer,prior)
        self.p=NativeProject(self.work,self.src)
        self.assertEqual(self.p.state()['chat']['ticket']['phase'],'received')
        self.assertEqual(self.p.data['rev'],6)
        self.transport.assert_called_once()
        with self.assertRaisesRegex(ValueError,'已取消、过期或完成'):
            chat.update(self.root,'submit')

    def test_optional_chat_preview_only_matches_the_selected_version(self):
        self.send()
        self.complete(1)
        self.complete(2,False)
        chat.update(self.root,'submit')
        self.p.collect_chat()
        note=self.p.data['notes'][0]
        offer=note['offers'][0]
        self.assertIsNone(self.p.chat.preview(note,offer))
        folder=self.root/'试看'
        folder.mkdir()
        file=folder/f"001-{offer['key']}.mp4"
        file.write_bytes(b'not a video')
        self.assertIsNone(self.p.chat.preview(note,offer))
        file.write_bytes(b'\0\0\0 ftypisom')
        self.assertEqual(self.p.chat.preview(note,offer),file)
        for field in [dict(batch='../'),dict(key='0'*64),dict(source='本地')]:
            self.assertIsNone(self.p.chat.preview(note,dict(offer,**field)))
        display=self.p.state()['notes'][0]['offers'][0]
        self.assertTrue(display['chatPreview'])
        self.assertFalse(display['applied'])
        self.assertIsNone(display['comparison'])
        self.assertNotIn('chatPreview',offer)
        self.assertEqual(self.p.data['current'],self.original)

    def test_unsupported_soundtrack_cannot_be_silently_accepted(self):
        self.send()
        self.assertFalse(self.packet['soundCues'])
        self.complete(1)
        self.complete(2)
        atomic(self.root/'02'/chat.CODE,VARIANT+'\nSOUND_CUES = [("mute-score",0,.5)]\n')
        chat.update(self.root,'submit')
        self.p.collect_chat()
        self.assertEqual(self.p.chat.record['phase'],'invalid')
        self.assertFalse(any(n['offers'] for n in self.p.data['notes']))

    def test_wrong_target_or_missing_approval_sends_nothing(self):
        for thread in ['a','-x','codex://threads/'+THREAD+'/else','https://example.org/',None]:
            with self.assertRaises(ValueError):
                self.call('bind-chat',thread=thread,title='test',confirmed=True)
        with self.assertRaises(ValueError):
            self.call('bind-chat',thread=THREAD)
        for args in [dict(thread='b'*36),dict(send=False),dict(frames=1),dict(references='yes'),
                     dict(notes=[self.ids[0]]*2)]:
            self.call('chat-batch',**{**self.params,**args})
            self.p.worker.join(5)
            self.assertEqual(self.p.job['phase'],'error')
        self.transport.assert_not_called()
        self.assertFalse(self.p.chat.active)

    def test_uncertain_delivery_does_not_retry_cancel_rejects_late_result(self):
        self.transport.side_effect=OSError('no acknowledgment')
        self.send(frames=False)
        self.assertEqual(self.packet['images'],{})
        self.assertNotIn('image',self.packet['tasks'][0]['notes'][0])
        self.assertEqual(self.p.chat.record['phase'],'uncertain')
        self.p=NativeProject(self.work,self.src)
        self.assertTrue(self.p.chat.active)
        self.complete(1)
        self.complete(2)
        chat.update(self.root,'submit')
        with self.assertRaises(Conflict):
            self.call('stop-chat',ticket='00',confirmed=True)
        self.call('stop-chat',ticket=self.ticket,confirmed=True)
        self.p.collect_chat()
        self.assertEqual(self.p.chat.record['phase'],'cancelled')
        self.assertEqual(self.p.data['rev'],4)
        self.transport.assert_called_once()

    def test_changed_selection_rejects_entire_receipt(self):
        self.send()
        self.complete(1)
        self.complete(2)
        self.call('resolve',note=self.ids[2],closed=True)
        chat.update(self.root,'submit')
        self.p.collect_chat()
        self.assertEqual(self.p.chat.record['phase'],'stale')
        self.assertTrue(all(not n['offers'] for n in self.p.data['notes']))

    def test_invalid_or_mismatched_receipt_can_be_fixed_without_resending(self):
        self.send()
        self.complete(1)
        self.complete(2)
        chat.update(self.root,'submit')
        receipt=read(self.root/chat.ANSWER)
        receipt['ticket']='wrong'
        put_json(self.root/chat.ANSWER,receipt)
        self.p.collect_chat()
        self.assertEqual(self.p.chat.record['phase'],'invalid')
        self.assertEqual(self.p.data['rev'],4)
        receipt['ticket']=self.ticket
        receipt['groups'][1]['code']='invalid python breaks last group'
        put_json(self.root/chat.ANSWER,receipt)
        self.p.collect_chat()
        self.assertEqual(self.p.chat.record['phase'],'invalid')
        self.assertTrue(all(not n['offers'] for n in self.p.data['notes']))
        chat.update(self.root,'submit')
        self.p.collect_chat()
        self.assertEqual(self.p.chat.record['phase'],'received')
        self.transport.assert_called_once()

    def test_changed_packet_does_not_import(self):
        self.send()
        self.complete(1)
        self.complete(2)
        chat.update(self.root,'submit')
        put_json(self.root/chat.REQUEST,dict(self.packet,title='另外一轮'))
        self.p.collect_chat()
        self.assertEqual(self.p.chat.record['phase'],'stale')
        self.assertEqual(self.p.data['rev'],4)


class CommandTests(unittest.TestCase):
    def setUp(self):
        stack=ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(rework,'executable',return_value='codex-test'))
        self.launch=stack.enter_context(patch.object(rework.subprocess,'Popen'))
        self.child=MagicMock()
        self.child.__enter__.return_value=self.child
        self.child.returncode=0
        self.launch.return_value=self.child

    def test_resume_warning_means_queued(self):
        def launch(args,**kw):
            kw['stdout'].write(b'Warning: failed to resume')
            return self.child
        self.launch.side_effect=launch
        self.child.poll.return_value=0
        self.assertTrue(chat_delivery.enqueue(THREAD,'测试任务',threading.Event()))
        self.assertEqual(self.launch.call_args.args[0],[
            'codex-test','queue','--thread',THREAD,'--message','测试任务','--resume'])
        self.launch.assert_called_once()

    def test_slow_native_clip_keeps_reporting_until_finished_or_stopped(self):
        rt=Runtime.__new__(Runtime)
        rt.stop=threading.Event()
        rt.env={}
        with tempfile.TemporaryDirectory() as tmp:
            rt.work=Path(tmp)
            rt.engine=rt.work/'test'
            rt.python='python'
            rt.worker=rt.work/'worker.py'
            rt.on_frame=Mock()
            rt.snapshot=Mock()
            timeline=dict(shots=[dict(n=1,start=0,end=39,extra=False)])
            with patch.object(rt,'process') as process:
                rt.draw(rt.work,timeline,{},ids=[1])
                self.assertIsNone(process.call_args.kwargs['timeout'])
                rt.on_frame.assert_called_with(1,1170,1170)
            tick=Mock()
            self.child.poll.return_value=0
            timeout=subprocess.TimeoutExpired('test',.25)
            self.child.wait.side_effect=[timeout,timeout,0]
            rt.process(['python'],timeout=None,tick=tick)
            self.assertEqual(tick.call_count,2)
            self.child.kill.assert_not_called()
            self.child.poll.return_value=None
            self.child.wait.side_effect=[timeout,0]
            with self.assertRaises(Cancelled):
                rt.process(['python'],timeout=None,tick=rt.stop.set)
            self.child.kill.assert_called_once()

    def test_wait_past_four_minutes_and_allow_manual_cancellation(self):
        def launch(args,**kw):
            put_json(Path(kw['cwd'])/'answer.json',{'ok':True})
            return self.child
        self.launch.side_effect=launch
        report=Mock()
        self.child.poll.side_effect=[None,None,0,0]
        with patch.object(rework.time,'monotonic',side_effect=[0,241,960]):
            result=rework.structured('任务',{},[],Mock(),report)
        self.assertEqual(result,{'ok':True})
        self.assertIn('960 秒',report.call_args.args[1])
        self.child.kill.assert_not_called()
        stop=threading.Event()
        stop.set()
        self.child.poll.side_effect=None
        self.child.poll.return_value=None
        with self.assertRaises(Cancelled):
            rework.structured('任务',{},[],handoff.Stop(stop),report)
        self.child.kill.assert_called_once()
