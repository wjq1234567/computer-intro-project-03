"""Batch rework regressions with synthetic clips and offline agent responses."""
from copy import deepcopy
import json
from pathlib import Path
import threading
from unittest.mock import patch

from test_native import ProjectFixture,VARIANT
from test_native_checks import answer
from filmset import rework
from filmset.native import editing as ed,feedback,handoff,reprocess
from filmset.native.media import Media
from filmset.native.project import NativeProject
from filmset.native.runtime import atomic,put_json
from filmset.native.segments import plan
from filmset.native.soundtrack import Soundtrack
from filmset.project import Conflict


def batch_answer(spec,schema,images,stop,report):
    body=json.loads(spec.splitlines()[-1])
    def create(task):
        marker='redo' if 'restartInstructions' in body else 'first'
        return dict(group=task['group'],decision='draw',code=VARIANT+f"# {marker} {task['group']}\n",
                    replies=[dict(id=n['id'],reply='调整布局') for n in task['notes']])
    return dict(groups=[create(task) for task in body['tasks']])


class ReprocessTests(ProjectFixture):
    def setUp(self):
        super().setUp()
        def proof(media,edit,n,at,png):
            path=media.proof_path(edit,n,at,png)
            atomic(path,f"{edit['edits'].get(str(n),'clean')} {n} {at}")
            return path
        for obj,name,fn in [
            (Media,'assemble',lambda m,edit,*args:m.master(edit)),
            (Soundtrack,'audition',lambda s:s.listen),
            (Media,'preview',lambda m,edit,a,b,*args,**kwargs:m.previews/m.preview_name(edit,a,b)),
            (Media,'proof',proof),
        ]:
            fake=patch.object(obj,name,fn)
            fake.start()
            self.addCleanup(fake.stop)
        fake=patch.object(rework,'structured',side_effect=batch_answer)
        self.ask=fake.start()
        self.addCleanup(fake.stop)
        self.reopen()
        # Preserve an unrelated earlier edit. Then adopt a round containing
        # an overlapping scene and one single shot, like the 125 regression.
        self.single(self.mark(8,'earlier'),'earlier')
        self.before=self.p.data['current']
        self.a=self.mark(1,'one',scope='scene')
        self.b=self.mark(2,'two')
        self.c=self.mark(7,'protected')
        self.job('codex-batch',notes=[self.a,self.b,self.c],frames=True,send=True)
        self.original=self.offer(self.a)['batch']
        self.job('compare-batch',batch=self.original,trust=self.keys())
        self.job('adopt-batch',batch=self.original)
        self.previous=self.p.data['current']
        o=self.offer(self.c)
        view=o['comparison']
        self.later=self.send('followup',note=self.c,offer=o['id'],side='after',n=7,frame=7,
            offset=round(view['at']*30),base=view['base'],next=view['next'],
            text='revised separately',scope='shot')['note']
        self.single(self.later,'newer')
        self.snapshot=deepcopy(self.p.data)
        self.saved=self.p.data['current']
        self.source=self.p.state()['reprocess'][0]
        self.fields=dict(current=self.saved,source=self.source['id'],groups=[self.a],
                         scope='marks',send=True,limit=1,tune=True,references=False,frames=True)
        self.ask.reset_mock()
        self.ask.side_effect=AssertionError('unconfirmed agent request')

    def reopen(self):
        self.p=NativeProject(self.work,self.src)
        self.addCleanup(self.p.close)

    def send(self,action,**args):
        return self.p.change(action,dict(rev=self.p.data['rev'],**args))

    def job(self,action,ok=True,**args):
        self.send(action,**args)
        self.p.worker.join(10)
        self.assertEqual(self.p.job['phase'],'done' if ok else 'error',self.p.job)
        return self.p.state()

    def mark(self,n,words,scope='shot'):
        return self.send('note',n=n,frame=7,text=words,scope=scope)['note']

    def single(self,key,label):
        note=ed.find_note(self.p.data,key)
        atomic(handoff.task_dir(self.p.media,note)/'方案.py',VARIANT+'# '+label+'\n')
        self.job('local',note=key)
        o=self.offer(key)
        self.job('compare',note=key,offer=o['id'],trust=o['key'])
        self.job('adopt',note=key,offer=o['id'])

    def offer(self,key):
        return ed.candidate(ed.find_note(self.p.data,key))

    def keys(self):
        return sorted({self.offer(k)['key'] for k in (self.a,self.b,self.c)
                       if self.offer(k)['batch']==self.offer(self.a)['batch']})

    def test_snapshot_superseded_mark_does_not_reenter_unified_pending_list(self):
        s=self.p.state()
        group,protected=self.source['groups']
        self.assertEqual(group['notes'],[self.a,self.b])
        self.assertEqual(group['targets'],[1,2,3])
        self.assertEqual(protected['protected'],[7])
        n=ed.find_note(s,self.c)
        self.assertTrue(n['replaced'])
        self.assertFalse(n['closed'] or n['pending'])
        self.assertNotIn('replaced',ed.find_note(self.p.data,self.c))
        self.job('codex-batch',False,notes=[self.c],send=True,frames=True)
        self.ask.assert_not_called()
        prior=self.job('restore',version=self.previous)
        self.assertFalse(ed.find_note(prior,self.c)['replaced'])
        self.assertTrue(ed.find_note(prior,self.later)['pending'])

    def test_redraft_and_queue_fail_closed_on_stale_or_expanded_requests(self):
        for fields in [dict(current='stale'),dict(source='stale'),dict(groups=[self.c]),
                       dict(groups=[self.a]*2),dict(groups=[self.b]),dict(groups=[]),
                       dict(references='yes'),dict(send=False),dict(focus='x'*501)]:
            for action in ['redraft-batch','check-batch']:
                self.job(action,False,**dict(self.fields,**fields))
        for fields in [dict(limit=True),dict(limit=2),dict(tune=False),dict(scope='bad')]:
            self.job('check-batch',False,**dict(self.fields,**fields))
        self.assertEqual(self.p.data,self.snapshot)
        self.assertEqual(self.p.queues,{})
        self.ask.assert_not_called()

    def test_redraft_input_and_three_way_comparison_preserve_newer_cut(self):
        self.ask.side_effect=batch_answer
        result=self.job('redraft-batch',**dict(self.fields,focus='preserve layout'))
        self.ask.assert_called_once()
        prompt,_,images,*_=self.ask.call_args.args
        body=json.loads(prompt.splitlines()[-1])
        self.assertEqual(body['restartInstructions'],'preserve layout')
        self.assertNotIn('protected',prompt)
        self.assertEqual(body['programs'],{})
        self.assertTrue(all(file.read_text().startswith('clean ') for file in images))
        self.assertEqual(len(result['notes']),len(self.snapshot['notes']))
        self.assertEqual(result['current'],self.saved)
        self.assertEqual(self.p.data['history'],self.snapshot['history'])
        for key in (self.c,self.later):
            self.assertEqual(ed.find_note(self.snapshot,key),ed.find_note(self.p.data,key))
        for key in (self.a,self.b):
            self.assertTrue(ed.find_note(result,key)['pending'])
            self.assertEqual(ed.find_note(self.p.data,key)['offers'][:-1],ed.find_note(self.snapshot,key)['offers'])
        new=self.offer(self.a)
        self.assertEqual(new['redo']['base'],self.before)
        self.job('adopt-batch',False,batch=new['batch'])
        self.job('compare-batch',batch=new['batch'],trust=self.keys())
        proposal=self.offer(self.a)
        c=proposal['comparison']
        self.assertEqual(c['base'],self.saved)
        self.assertEqual(c['priorVersion'],self.before)
        self.assertEqual(set(c['changes']),{'1','2','3'})
        obj=feedback.preview_plan(self.p.media,self.p.data,ed.find_note(self.p.data,self.a),proposal,c,'prior')
        self.assertEqual(self.p.media.key(obj),self.before)
        self.job('adopt-batch',batch=new['batch'])
        self.assertEqual(self.p.current['edits']['7'],self.offer(self.later)['key'])
        self.assertEqual(self.p.current['edits']['8'],ed.entry(self.snapshot)['plan']['edits']['8'])
        self.assertEqual(len(self.p.data['history']),len(self.snapshot['history'])+1)
        self.assertEqual(ed.entry(self.p.data,self.saved),ed.entry(self.snapshot))

    def test_explicit_redraft_of_changed_group_uses_old_inputs_and_never_switches_cut(self):
        self.ask.side_effect=batch_answer
        self.job('redraft-batch',**dict(self.fields,includeChanged=True,groups=[self.c]))
        self.assertEqual(self.p.data['current'],self.saved)
        spec=json.loads(self.ask.call_args.args[0].splitlines()[-1])
        self.assertEqual(spec['shots'][0]['n'],7)
        self.assertEqual(spec['programs'],{})
        self.assertEqual(self.offer(self.c)['redo']['base'],self.before)
        self.assertEqual(ed.find_note(self.p.data,self.later),ed.find_note(self.snapshot,self.later))

    def test_check_only_marks_or_entire_scene_including_related_comments(self):
        self.ask.side_effect=[answer()]*5
        for scope,count in [('marks',2),('all',3)]:
            state=self.job('check-batch',**dict(self.fields,scope=scope,limit=0,tune=False))
            q=state['queues'][0]
            self.assertEqual([m['n'] for m in q['items']],list(range(1,count+1)))
            self.assertTrue(all(m['status']=='pass' for m in q['items']))
            self.assertEqual(self.p.data,self.snapshot)
        calls=[json.loads(req.args[0].splitlines()[-1]) for req in self.ask.call_args_list]
        self.assertEqual([d['shot']['n'] for d in calls],[1,2,1,2,3])
        self.assertEqual(calls[1]['comment'],'two')
        self.assertEqual(calls[1]['related'][0]['comment'],'one')
        self.assertEqual(calls[4]['pausedFrame'],1)
        self.assertNotIn('controls',calls[0])
        self.reopen()
        self.assertEqual(len(self.p.queues),2)
        self.assertEqual(len(self.p.checks),5)

    def test_pending_rewrites_are_collected_then_checked_together(self):
        self.ask.side_effect=[answer('rewrite'),answer('rewrite'),answer(),answer()]
        with patch.object(ed,'compare',side_effect=AssertionError('unapproved draw')):
            q=self.job('check-batch',**self.fields)['queues'][0]
        self.assertEqual([m['status'] for m in q['items']],['waiting','waiting'])
        self.reopen()
        approved={}
        for m in q['items']:
            r=self.p.checks[m['check']]
            child=ed.find_note(self.p.data,r['child'])
            approved[r['id']]=ed.candidate(child)['key']
        body=dict(queue=q['id'],updated=q['updated'],send=True,trust=approved)
        with patch.object(ed,'compare',side_effect=AssertionError('unapproved draw')):
            for fields in [dict(send=False),dict(updated='old'),dict(trust={}),
                           dict(trust={**approved,q['items'][-1]['check']:'wrong'})]:
                self.job('continue-checks',False,**dict(body,**fields))
        self.assertEqual(self.ask.call_count,2)
        done=self.job('continue-checks',**body)['queues'][0]
        self.assertEqual([m['status'] for m in done['items']],['pass','pass'])
        self.assertEqual(self.p.data['current'],self.saved)
        self.assertEqual(self.ask.call_count,4)
        self.job('continue-checks',False,**body)
        self.assertEqual(self.ask.call_count,4)

    def test_merge_verified_corrections_only_after_fresh_joint_preview(self):
        self.ask.side_effect=[answer('tune'),answer(),answer('tune'),answer()]
        q=self.job('check-batch',**self.fields)['queues'][0]
        checks=[self.p.checks[m['check']] for m in q['items']]
        self.assertEqual([r['status'] for r in checks],['pass','pass'])
        trust={r['id']:r['rounds'][-1]['key'] for r in checks}
        params=dict(queue=q['id'],updated=q['updated'],trust=trust)
        solo=[deepcopy(self.offer(r['child'])) for r in checks]
        previous=deepcopy(self.p.data)
        for wrong in [dict(trust={}),dict(trust={**trust,checks[-1]['id']:'x'}),dict(updated='old')]:
            self.job('compare-fixes',False,**dict(params,**wrong))
            self.assertEqual(self.p.data,previous)
        self.job('compare-fixes',**params)
        both=[self.offer(r['child']) for r in checks]
        self.assertEqual(self.p.data['current'],self.saved)
        self.assertEqual(both[0]['batch'],both[1]['batch'])
        self.assertEqual(both[0]['comparison']['next'],both[1]['comparison']['next'])
        self.assertEqual(set(both[0]['comparison']['changes']),{'1','2'})
        for i,r in enumerate(checks):
            self.assertEqual(ed.find_note(self.p.data,r['child'])['offers'][0],solo[i])
        self.job('compare-fixes',False,**params)
        self.job('adopt-batch',batch=both[0]['batch'])
        self.assertEqual(len(self.p.data['history']),len(previous['history'])+1)
        self.assertEqual(self.p.current['edits']['7'],self.offer(self.later)['key'])
        self.assertEqual(self.ask.call_count,4)

    def test_queue_cancellation_retains_finished_results_and_resumes_only_unstarted(self):
        ready=threading.Event()
        def inspect(spec,schema,images,stop,report):
            if self.ask.call_count==2:
                ready.set()
                stop.wait(6)
                self.fail('expected interruption')
            return answer()
        self.ask.side_effect=inspect
        uid=self.send('check-batch',**dict(self.fields,scope='all'))['job']['id']
        self.assertTrue(ready.wait(5))
        self.assertEqual(self.p.job['series']['index'],2)
        self.assertEqual(self.p.job['series']['count'],3)
        self.assertEqual(self.p.job['series']['other'],1)
        self.assertEqual(self.p.state()['job']['series']['items'],[(1,'pass'),(2,'running'),(3,'queued')])
        with self.assertRaises(Conflict): self.send('check-batch',**self.fields)
        self.send('cancel',id=uid)
        self.p.worker.join(4)
        self.assertEqual(self.p.job['phase'],'cancelled')
        self.reopen()
        q=self.p.state()['queues'][0]
        self.assertEqual([m['status'] for m in q['items']],['pass','cancelled','queued'])
        body=dict(queue=q['id'],updated=q['updated'],send=True,tune=True)
        self.job('resume-checks',False,**dict(body,tune=False))
        self.job('resume-checks',False,**dict(body,send=False))
        final=self.job('resume-checks',**body)['queues'][0]
        self.assertEqual([m['status'] for m in final['items']],['pass','cancelled','pass'])
        self.assertEqual(self.ask.call_count,3)
        self.assertEqual(self.p.data,self.snapshot)
        self.job('resume-checks',False,**body)
        self.assertEqual(self.ask.call_count,3)

    def test_agent_failure_or_restart_never_replays_requests(self):
        self.ask.side_effect=ValueError('offline')
        q=self.job('check-batch',False,**self.fields)['queues'][0]
        self.assertEqual(q['status'],'error')
        self.assertEqual(q['items'][0]['status'],'error')
        self.assertEqual(q['items'][1]['status'],'queued')
        q['status']='running'
        q['items'][0]['status']='running'
        put_json(self.work/'check-queues'/(q['id']+'.json'),q)
        self.reopen()
        self.assertEqual(self.p.state()['queues'][0]['status'],'interrupted')
        self.assertEqual(self.p.data,self.snapshot)
        self.ask.assert_called_once()

    def test_unified_trial_opt_in_checkpoint_and_no_calls_after_bad_trust(self):
        self.ask.side_effect=batch_answer
        self.job('redraft-batch',**self.fields)
        uid=self.offer(self.a)['batch']
        opts=dict(batch=uid,trust=self.keys(),send=True,limit=0,scope='marks',references=False)
        self.ask.reset_mock()
        self.ask.side_effect=[answer(),ValueError('offline')]
        self.job('compare-and-check',False,**dict(opts,trust=[]))
        self.job('compare-and-check',False,**dict(opts,send=False))
        self.ask.assert_not_called()
        self.assertIsNone(self.offer(self.a)['comparison'])
        final=self.job('compare-and-check',False,**opts)
        self.assertEqual(final['current'],self.saved)
        self.assertEqual([m['status'] for m in final['queues'][0]['items']],['pass','error'])
        self.reopen()
        self.assertEqual(self.offer(self.b)['comparison']['base'],self.saved)
        self.assertEqual(self.ask.call_count,2)


class InspectionExtractionTests(ProjectFixture):
    def test_one_decode_only_for_missing_frames_with_progress_and_cache(self):
        original=self.media
        edit=plan()
        pts=[0,4,10,19]
        atomic(original.proof_path(edit,1,4/30,True),'cached')
        got=[]
        def receive(i,file): got.append((i,file.read_text()))
        def extract(args,**opts):
            self.assertIn("select='eq(n,0)+eq(n,10)+eq(n,19)',scale=1280:720",args)
            out=Path(args[-1]).parent
            for j in range(3):
                atomic(out/f'frame-{j:02}.png',str(j))
                opts['tick']()
                if j==0:self.assertEqual(got,[(0,'0'),(1,'cached')])
        with patch.object(original.rt,'ffmpeg',side_effect=extract) as ff:
            original.inspection_frames(edit,1,pts,receive)
            self.assertEqual(got,[(0,'0'),(1,'cached'),(2,'1'),(3,'2')])
            got.clear()
            original.inspection_frames(edit,1,pts,receive)
            self.assertEqual(len(got),4)
            ff.assert_called_once()

    def test_fallback_for_older_encoder_and_preservation_of_real_errors(self):
        def legacy(args,**kw):
            if '-fps_mode' in args:raise ValueError('Unrecognized option fps_mode')
            atomic(args[-1],'still')
        with patch.object(self.media.rt,'ffmpeg',side_effect=legacy) as ff:
            self.media.inspection_frames(plan(),1,[0,4],lambda *a:None)
            self.assertEqual(ff.call_count,3)
        with patch.object(self.media.rt,'ffmpeg',side_effect=ValueError('failure')):
            with self.assertRaisesRegex(ValueError,'failure'):
                self.media.inspection_frames(plan(),1,[5,9],lambda *a:None)
