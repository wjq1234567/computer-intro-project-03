"""Inspection tests use small fake clips and never invoke an account or a renderer."""
from copy import deepcopy
import json
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_native import ProjectFixture,VARIANT
from filmset import rework
from filmset.native import editing as ed,handoff,inspection_agent as agent,tuning,worker
from filmset.native.media import Media
from filmset.native.project import NativeProject
from filmset.native.runtime import atomic,put_json
from filmset.native.soundtrack import Soundtrack
from filmset.project import Conflict


def adjustment(**fields):
    return {**dict(id=1,dx=10,dy=0,ds=0,math=False),**fields}


def answer(kind='pass',**fields):
    item=dict(decision=kind,summary='查看抽帧',issues=[] if kind=='pass' else [dict(frame=8,detail='偏左')],
              adjustments=[adjustment()] if kind=='tune' else [],
              code=VARIANT.replace('720','790') if kind=='rewrite' else '')
    return {**item,**fields}


class AdjustmentTests(unittest.TestCase):
    def test_every_frame_of_a_short_shot_and_bounds_on_long_shots(self):
        row=dict(n=1,start=.05,end=.16)
        self.assertEqual(agent.sample_points(row,[],1,VARIANT),[0,1,2])
        with self.assertRaises(ValueError): agent.sample_points(row,[],3,VARIANT)
        row.update(start=0,end=8)
        source='raise RuntimeError()\ndef draw(n,p,dt):\n    go(dt,.9,1.1)\n'
        pts=agent.sample_points(row,[],97,source)
        self.assertTrue({0,30,91,97,103,239}.issubset(pts))
        self.assertEqual(len(pts),9)
        self.assertEqual(pts,sorted(set(pts)))
        self.assertEqual(pts,agent.sample_points(row,[],97,source))

    def test_literal_controls_convert_math_and_preserve_other_statements(self):
        text="""FORMULAS=('a',)
def draw(n,p,dt):
    T(10, 20, '标题', 36); T(110, y, 'cos θ' if p else 'sin θ', 30, G, p, 'm')
    M(100, 200, 'a', 40)
"""
        controls=tuning.controls(text)
        self.assertEqual([c['math'] for c in controls],[False,True,False])
        self.assertIsNone(controls[1]['y'])
        result=tuning.apply(text,[adjustment(id=2,math=True,ds=5),adjustment(id=3,dy=-20)])
        self.assertIn("T(10, 20, '标题', 36); M(120, y,",result)
        self.assertIn(r"\\cos\\theta",result)
        self.assertIn("35, G, p)",result)
        self.assertIn("M(110, 180, 'a', 40)",result)
        self.assertIn('FORMULAS = (*FORMULAS,',result)

    def test_bounded_controls_are_not_arbitrary_source_edits(self):
        for fields in [dict(id=2),dict(id=True),dict(dx=True),dict(dx=1.1),dict(dx='x'),
                       dict(dx=300),dict(dy=-161),dict(dx=0),dict(ds=1),dict(math=True),
                       dict(math=1),dict(extra='return'),dict(dx=0,dy=0,ds=0)]:
            with self.subTest(fields=fields),self.assertRaises(ValueError):
                tuning.apply(VARIANT,[adjustment(**fields)])
        with self.assertRaises(ValueError): tuning.apply(VARIANT,[adjustment()]*2)
        for prefix in ['import sys as dot\n','from mod import *\n','def dot(*args): pass\n','dot=other\n']:
            self.assertEqual(tuning.controls(prefix+VARIANT),[])
        with self.assertRaises(ValueError): tuning.apply(VARIANT.replace('720','x+p'),[adjustment()])

    def test_structured_replies_must_reference_images_and_stay_in_scope(self):
        for obj in [None,answer('tune',code='raise'),answer('rewrite',code=3),answer('bad'),
                    answer('pass',issues=[dict(frame=7,detail='错误帧号')]),
                    answer('flag',adjustments=[adjustment()]),answer('tune',issues=[])]:
            with self.subTest(obj=obj),self.assertRaises(ValueError):
                agent.parse(obj,VARIANT,[0,7,14],True)
        with self.assertRaises(ValueError): agent.parse(answer('tune'),VARIANT,[7],False)
        result,program=agent.parse(answer('pass',issues=[dict(frame=8,detail='需复核')]),VARIANT,[7],False)
        self.assertEqual(result['decision'],'flag')
        self.assertIsNone(program)


class InspectionTests(ProjectFixture):
    def setUp(self):
        super().setUp()
        self.identical=False

        def proof(media,edit,n,at,png=True):
            file=media.proof_path(edit,n,at,png)
            key='' if self.identical else edit['edits'].get(str(n))
            atomic(file,f'{key} {n} {at}')
            return file

        for obj,name,fn in [
            (Media,'assemble',lambda m,edit,*args:m.master(edit)),
            (Soundtrack,'audition',lambda a:a.listen),
            (Media,'preview',lambda m,edit,a,b,*args,**kw:m.previews/m.preview_name(edit,a,b)),
            (Media,'proof',proof),
        ]:
            fake=patch.object(obj,name,fn)
            fake.start()
            self.addCleanup(fake.stop)
        fake=patch.object(rework,'structured',side_effect=AssertionError('unexpected request'))
        self.ask=fake.start()
        self.addCleanup(fake.stop)
        self.p=NativeProject(self.work,self.src)
        self.addCleanup(self.p.close)
        uid=self.send('note',n=1,frame=7,text='蓝色方块向右',scope='shot')['note']
        self.folder=handoff.task_dir(self.p.media,ed.find_note(self.p.data,uid))
        atomic(self.folder/'方案.py',VARIANT)
        self.job('local',note=uid)
        offer=ed.candidate(ed.find_note(self.p.data,uid))
        self.job('compare',note=uid,offer=offer['id'],trust=offer['key'])
        c=ed.candidate(ed.find_note(self.p.data,uid))['comparison']
        self.point=dict(note=uid,offer=offer['id'],n=1,frame=7,offset=7,base=c['base'],next=c['next'])
        self.initial=deepcopy(self.p.data)

    def send(self,action,**fields):
        return self.p.change(action,dict(rev=self.p.data['rev'],**fields))

    def job(self,action,ok=True,**fields):
        self.send(action,**fields)
        self.p.worker.join(5)
        self.assertEqual(self.p.job['phase'],'done' if ok else 'error',self.p.job)
        return self.p.checks.get(self.p.job.get('check'))

    def sample(self):
        r=self.job('check-sample',**self.point)
        self.assertEqual(r['status'],'ready')
        return dict(check=r['id'],send=True,tune=True,limit=1)

    def test_no_account_or_revision_change_for_sampling_or_read_only_inspection(self):
        body=self.sample()
        self.ask.assert_not_called()
        self.assertEqual(self.p.data,self.initial)
        self.ask.side_effect=[answer('flag')]
        r=self.job('check-run',**dict(body,limit=0,tune=False))
        self.assertEqual(r['calls'],1)
        self.assertEqual(r['status'],'flag')
        self.assertEqual(r['rounds'][0]['issues'][0]['frame'],7)
        self.assertEqual(self.p.data,self.initial)
        self.job('check-run',False,**body)
        self.ask.assert_called_once()

    def test_scope_consent_and_stale_comparisons(self):
        for fields in [dict(base='other'),dict(next=None),dict(offset=0),dict(n=2,offset=37)]:
            self.job('check-sample',False,**dict(self.point,**fields))
        self.assertEqual(self.p.checks,{})
        body=self.sample()
        for fields in [dict(send=False),dict(tune=False),dict(limit=True),dict(limit=3),dict(focus=1)]:
            self.job('check-run',False,**dict(body,**fields))
        self.job('adopt',note=self.point['note'],offer=self.point['offer'])
        self.job('check-run',False,**body)
        self.ask.assert_not_called()
        # The historical 'after' is still addressable as a fresh local selection.
        self.sample()

    def test_changed_or_missing_images_are_not_sent(self):
        body=self.sample()
        uid=body['check']
        for k,i in [(0,-1),(1,0),(0,9)]:
            with self.assertRaises(ValueError): self.p.check_image(uid,k,i)
        self.p.check_image(uid,0,0).write_bytes(b'changed')
        r=self.job('check-run',False,**body)
        self.assertEqual(r['status'],'error')
        self.assertEqual(r['calls'],0)
        self.ask.assert_not_called()

    def test_tune_reuses_same_offsets_then_verifies_and_never_adopts(self):
        self.ask.side_effect=[answer('tune'),answer()]
        r=self.job('check-run',**self.sample())
        self.assertEqual((r['status'],r['calls'],r['fixes']),('pass',2,1))
        a,b=r['rounds']
        self.assertNotEqual(a['images'],b['images'])
        self.assertEqual(len(a['images']),9)
        requests=[call.args[:3] for call in self.ask.call_args_list]
        first,second=[json.loads(prompt.splitlines()[-1]) for prompt,_,_ in requests]
        self.assertEqual(first['samples'],second['samples'])
        self.assertEqual(second['previousFindings'][0][0]['frame'],8)
        self.assertEqual(second['previousSamples'],[dict(image=10,frame=8)])
        self.assertEqual(requests[1][2][-1],requests[0][2][r['points'].index(7)])
        self.assertEqual(requests[1][1]['properties']['decision']['enum'],['pass','flag'])
        self.assertIn('dot(730, 200, G, 6)',second['program'])
        self.assertEqual(self.p.data['current'],self.initial['current'])
        self.assertEqual(self.p.data['history'],self.initial['history'])
        self.assertEqual(self.p.data['notes'][0],self.initial['notes'][0])
        child=ed.find_note(self.p.data,r['child'])
        self.assertEqual(child['followup']['version'],self.point['next'])
        self.assertEqual(ed.candidate(child)['comparison']['next'],b['version'])
        self.assertEqual([s['stage'] for s in r['steps']].count('examining'),2)

    def test_identical_images_share_an_attachment_but_keep_all_frame_numbers(self):
        def still(media,edit,n,at,png):
            path=media.proof_path(edit,n,at,png)
            atomic(path,str(edit['edits'][str(n)]))
            return path
        self.ask.side_effect=[answer('tune'),answer()]
        with patch.object(Media,'proof',still):
            r=self.job('check-run',**self.sample())
        self.assertEqual([rnd['attachments'] for rnd in r['rounds']],[1,2])
        spec,_,images,*_=self.ask.call_args.args
        reviewed=json.loads(spec.splitlines()[-1])
        self.assertEqual(len(images),2)
        self.assertEqual({s['image'] for s in reviewed['samples']},{1})
        self.assertEqual([s['frame']-1 for s in reviewed['samples']],r['points'])
        self.assertEqual(reviewed['previousSamples'],[dict(image=2,frame=8)])

    def test_opt_in_reference_is_hashed_and_disabled_by_default(self):
        parent=ed.find_note(self.p.data,self.point['note'])
        ref=self.folder/'参考图.png'
        ref.write_bytes(b'opt-in')
        parent['referenceHash']=handoff.sha(ref)
        self.ask.side_effect=[answer(),answer()]
        for enabled in (False,True):
            r=self.job('check-run',**self.sample(),reference=enabled)
            images=self.ask.call_args.args[2]
            self.assertEqual(ref in images,enabled)
            self.assertEqual(len(images),len(r['points'])+int(enabled))
        ref.write_bytes(b'changed')
        self.job('check-run',False,**self.sample(),reference=True)
        self.assertEqual(self.ask.call_count,2)

    def test_double_retry_limit_and_non_compliant_final_answer(self):
        self.ask.side_effect=[answer('tune')]*3
        r=self.job('check-run',False,**dict(self.sample(),limit=2))
        self.assertEqual((r['status'],r['calls'],r['fixes']),('error',3,2))
        self.assertEqual(self.ask.call_count,3)
        self.assertEqual(len(ed.find_note(self.p.data,r['child'])['offers']),2)
        self.assertEqual(self.p.data['current'],self.initial['current'])

    def test_duplicate_program_stops_before_costly_verification(self):
        self.ask.side_effect=[answer('rewrite',code=VARIANT)]
        r=self.job('check-run',**self.sample())
        self.assertEqual((r['status'],r['calls'],r['child']),('flag',1,None))
        self.ask.assert_called_once()

    def test_unchanged_samples_stop_before_costly_verification(self):
        # The initial sample must also come from the unchanged-frame renderer.
        self.ask.side_effect=[answer('tune')]
        self.identical=True
        r=self.job('check-run',**self.sample())
        self.assertEqual((r['status'],r['calls'],r['fixes']),('flag',1,1))
        self.assertIn('完全相同',r['message'])
        self.ask.assert_called_once()

    def test_new_source_waits_for_exact_trust_and_survives_restart(self):
        self.ask.side_effect=[answer('rewrite'),answer()]
        with patch.object(ed,'compare',side_effect=AssertionError('unexpected render')):
            r=self.job('check-run',**self.sample())
        self.assertEqual((r['status'],r['calls'],r['fixes']),('waiting',1,0))
        self.p=NativeProject(self.work,self.src)
        self.addCleanup(self.p.close)
        self.assertEqual(self.p.checks[r['id']]['status'],'waiting')
        offer=ed.candidate(ed.find_note(self.p.data,r['child']))
        self.assertIsNone(offer['comparison'])
        body=dict(check=r['id'],send=True,trust=offer['key'])
        self.job('check-continue',False,**dict(body,trust='wrong'))
        self.job('check-continue',False,**dict(body,send=False))
        self.send('resolve',note=r['child'],closed=True)
        self.job('check-continue',False,**body)
        self.send('resolve',note=r['child'],closed=False)
        self.ask.assert_called_once()
        result=self.job('check-continue',**body)
        self.assertEqual(result['status'],'pass')
        self.assertEqual(result['calls'],2)
        self.job('check-continue',False,**body)
        self.assertEqual(self.ask.call_count,2)

    def test_corrupt_rewrite_fails_before_drawing(self):
        self.ask.side_effect=[answer('rewrite')]
        r=self.job('check-run',**self.sample())
        offer=ed.candidate(ed.find_note(self.p.data,r['child']))
        self.p.media.segments.version(offer['key']).write_bytes(b'changed')
        with patch.object(ed,'compare') as draw:
            self.job('check-continue',False,check=r['id'],send=True,trust=offer['key'])
            draw.assert_not_called()
        self.ask.assert_called_once()

    def test_interrupted_request_is_not_resubmitted(self):
        uid=self.sample()['check']
        r=deepcopy(self.p.checks[uid])
        r.update(status='examining',calls=1,limit=1)
        put_json(self.work/'checks'/uid/'check.json',r)
        self.p=NativeProject(self.work,self.src)
        self.addCleanup(self.p.close)
        self.assertEqual(self.p.checks[uid]['status'],'interrupted')
        self.job('check-run',False,check=uid,send=True,limit=0)
        self.ask.assert_not_called()

    def test_cancel_during_second_call_keeps_completed_comparison(self):
        active=threading.Event()
        def respond(spec,schema,images,stop,report):
            if self.ask.call_count==1: return answer('tune')
            active.set()
            stop.wait(4)
            self.fail('expected cancellation')
        self.ask.side_effect=respond
        body=self.sample()
        uid=self.send('check-run',**body)['job']['id']
        self.assertTrue(active.wait(3))
        self.assertEqual(self.p.state()['job']['stage'],'examining')
        self.assertEqual(self.p.job['calls'],2)
        with self.assertRaises(Conflict): self.send('check-run',**body)
        self.send('cancel',id='previous')
        self.assertFalse(self.p.stop.is_set())
        self.send('cancel',id=uid)
        self.p.worker.join(3)
        self.assertEqual(self.p.job['phase'],'cancelled')
        r=self.p.checks[body['check']]
        self.assertEqual(r['status'],'cancelled')
        self.assertEqual(r['rounds'][0]['decision'],'tune')
        self.assertTrue(ed.candidate(ed.find_note(self.p.data,r['child']))['comparison'])
        self.assertEqual(self.p.data['current'],self.initial['current'])
        self.job('check-run',False,**body)
        self.assertEqual(self.ask.call_count,2)

    def test_error_during_render_keeps_proposal_and_ends_task(self):
        self.ask.side_effect=[answer('tune')]
        with patch.object(ed,'compare',side_effect=ValueError('render failed')):
            r=self.job('check-run',False,**self.sample())
        self.assertEqual((r['status'],r['calls']),('error',1))
        self.assertIn('render failed',r['message'])
        self.assertIsNone(ed.candidate(ed.find_note(self.p.data,r['child']))['comparison'])
        self.assertEqual(self.p.data['current'],self.initial['current'])

    def test_frame_counters_only_count_successful_draws_and_account_for_transitions(self):
        def draw(n,k):
            if k==9: raise ValueError('bad frame')
            return k
        counter=self.folder/'count'
        renderer=SimpleNamespace(draw=draw)
        worker.track_draw(renderer,2,counter)
        with patch.object(worker.time,'monotonic',side_effect=[10.,11.]):
            renderer.draw(1,0)
            self.assertFalse(counter.exists())
            self.assertEqual(renderer.draw(2,0),0)
            with self.assertRaises(ValueError): renderer.draw(2,9)
            renderer.draw(2,1)
            self.assertEqual(counter.read_text(),'2')
        self.p.job=dict(phase='running')
        self.p.media.rt.frame_group=(2,2,30,60)
        self.p._frame(2,10,30)
        j=self.p.job['rendering']
        self.assertEqual((j['overall'],j['overallTotal'],j['part'],j['parts']),(40,60,2,2))
