"""Portable tests. No CLI, model account, private film files or Skia required."""
import base64
from io import BytesIO
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image, PngImagePlugin

from filmset.native import batch, editing, handoff
from filmset.native.math_assets import MathAssets,check_expression
from filmset.native.media import Media, listing, metadata
from filmset.native.project import NativeProject
from filmset.native.runtime import atomic, put_json
from filmset.native.segments import math_text_lines, plan, validate_code
from filmset.native.soundtrack import Soundtrack, event_list, join_graph
from filmset.native.timeline import Source, read, srt, validate
from filmset.project import Conflict
from filmset.render import digest

VARIANT = "def draw(n,p,dt):\n    original(n,p,dt)\n    dot(720,200,G,6)\n"


def fixture(folder):
    root = folder/'外部工程'
    engine = root/'制作工程'
    build = root/'.build'
    rows, cues = [], []
    for i,n in enumerate([1,2,3,7,8]):
        rows.append(dict(n=n,start=i,end=i+1,part=1 if n<=3 else 2,group='前' if n<=3 else '后',
                         title='镜头',text=str(n),shot='示意',notes='跟随旁白',chap=1,subs=[i+.1]))
        cues.append(dict(n=n,k=0,a=i+.1,b=i+(1.05 if n==1 else .9),text=f'旁白 {n}'))
        atomic(build/'clips'/f'{n:03}.mp4',str(n))
    put_json(engine/'时间线.json',dict(shots=rows,cues=cues,total=5))
    atomic(engine/'film.py',"""from demo import motion
routes=[(1,3,motion),(7,8,motion)]
dissolves={2,3,7,8}
raise RuntimeError('must not run during import')
""")
    atomic(engine/'demo.py','def motion(n,p,dt):\n    pass\n')
    atomic(build/'声音事件.tsv','0001.144\t前奏\n0002.960\t片尾\n0004.110\t收束\n')
    for path in (build/'mix.m4a',root/'成片/输入.mp4',root/'旁白音频.m4a',
                 engine/'素材/配乐与拟音.flac',folder/'插入/旁白音频.m4a'):
        atomic(path,'test '+path.name)
    extra=[dict(unitId=n,title='标题',spoken='旁白',duration=d,composition='画面',motion='说明')
           for n,d in zip([4,5,6],[.5,1,1.5])]
    atomic(folder/'插入/分镜.jsonl','\n'.join(json.dumps(s) for s in extra))
    config=folder/'原生片场/测试.native.json'
    atomic(config.parent/'insert.py','def draw(n,p,dt):\n    pass\n')
    put_json(config,dict(format='filmset.native/1',adapter='skia-film/1',title='测试',project='../外部工程',
        master='成片/输入.mp4',insert=dict(source='../插入',program='insert.py',after=3,scoreLead=.04,
        cues=[[[0,'甲']],[[.1,'乙']],[[.05,'丙']]],tail=.05)))
    return config


class ProjectFixture(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name)
        self.path=fixture(self.folder)
        self.src=Source(self.path)
        self.work=self.folder/'work'
        # Runtime tests stub out encoding. Invalid executable paths are now rejected
        # by the real resolver, which is separately exercised by the launcher tests.
        fake=patch('filmset.native.runtime.tool',return_value='unused-test-executable')
        fake.start()
        self.addCleanup(fake.stop)
        self.media=Media(self.work,self.src)


class ImportTests(ProjectFixture):
    def test_missing_historical_clip_never_executes_a_previous_proposal(self):
        old=plan(False,{'1':'a'*64})
        with patch.object(self.media.segments,'ensure',side_effect=AssertionError('cannot redraw')):
            self.assertIsNone(self.media.preview(old,1,2,cached_only=True))

    def test_local_annotation_frame_does_not_round_absolute_time_a_second_time(self):
        self.src.all[1]['start']=.05
        def frame(args): args[-1].write_bytes(b'preview')
        with patch.object(self.media.rt,'ffmpeg',side_effect=frame) as extract:
            self.media.proof(plan(),1,1/30,True)
            args=extract.call_args.args[0]
            self.assertAlmostEqual(float(args[args.index('-ss')+1]),1/30-.00001)

    def test_import_by_descriptor_project_or_timeline(self):
        for path in [self.folder,self.src.root,self.src.engine,self.src.engine/'时间线.json']:
            self.assertEqual(self.src.identity,Source(path).identity)

    def test_source_clock_and_subtitles_are_independent_of_edit_time(self):
        src=self.src
        self.assertEqual(list(src.original),[1,2,3,7,8])
        self.assertEqual(list(src.all),list(range(1,9)))
        self.assertEqual(src.original[7]['start'],3)
        self.assertEqual((src.all[7]['origin'],src.all[7]['start'],src.all[7]['subs']),(3,6,[6.1]))
        self.assertEqual(src.all[4]['module'],'insert.py')
        self.assertEqual(src.all[1]['scene'],'001–003')
        self.assertIn('def motion',src.function_source(2))
        self.assertEqual(src.inserted['cues'][0]['b'],1.05)
        self.assertIn('00:00:06,100 --> 00:00:06,900',srt(src.inserted['cues']))
        self.assertIn('START=6000',metadata(src,src.inserted))
        self.assertAlmostEqual(src.inserted['total'],8)
        self.assertEqual(src.base['cues'][-1]['a'],4.1)

    def test_sound_lead_moves_together_with_credits(self):
        self.assertIn('start_sample=144000',join_graph(self.src.cut))
        self.assertIn('start_sample=142080',join_graph(self.src.cut-self.src.lead))
        self.assertEqual([round(t,3) for t,_ in event_list(self.src,True)],[1.144,5.96,7.11])
        self.assertIn('0002.960\t片尾',self.media.audio.events(False))

    def test_rejects_unknown_master_and_damaged_timing(self):
        spec=read(self.path)
        spec['master']='../other.mp4'
        put_json(self.path,spec)
        with self.assertRaises(ValueError): Source(self.path)
        rows=self.src.base['shots']
        with self.assertRaises(ValueError): validate(rows+[rows[0]],[],6)
        with self.assertRaises(ValueError): validate(rows,[],float('nan'))
        with self.assertRaises(ValueError): validate(rows,[dict(n=11,a=0,b=.5,text='x')],5)

    def test_rejects_subtitle_cut_at_insertion_or_duplicate_shot(self):
        path=self.src.engine/'时间线.json'
        orig=read(path)
        orig['cues'][2]['b']=3.05
        put_json(path,orig)
        with self.assertRaisesRegex(ValueError,'接缝'): Source(self.path)
        orig['cues'][2]['b']=2.9
        put_json(path,orig)
        file=self.src.extra_script
        rows=[json.loads(r) for r in file.read_text().splitlines()]
        rows[1]['unitId']=7
        atomic(file,'\n'.join(json.dumps(r) for r in rows))
        with self.assertRaisesRegex(ValueError,'镜号'): Source(self.path)

    def test_detect_source_change(self):
        before=self.src.identity
        atomic(self.src.clips[1],'replacement')
        with self.assertRaisesRegex(ValueError,'变动'): self.src.check_inputs()
        self.assertNotEqual(before,Source(self.path).identity)

    def test_dependencies_do_not_propagate_through_incoming_dissolves(self):
        base=plan()
        cut=plan(False,{'1':'edited'})
        self.assertEqual(self.media.diff(base,cut),[1,2])
        self.assertEqual(self.media.diff(cut,plan(True,cut['edits'])),[4,5,6,7])
        self.assertEqual(self.media.diff(base,plan(True,{'1':'edited'})),[1,2,4,5,6,7])
        self.assertEqual(self.media.diff(plan(True),plan(True,{'6':'new'})),[6,7])
        self.assertEqual(self.media.diff(plan(True),plan(True,{'3':'new'})),[3])
        self.assertEqual(self.media.master(base),self.src.master)
        self.assertNotEqual(self.media.master(cut),self.src.master)

    def test_each_renderer_only_loads_its_shot_and_the_incoming_dissolve(self):
        segments=self.media.segments
        key=segments.save_code(VARIANT)
        edit=plan(False,{str(n):key for n in (1,2,3,7)})
        calls=[]
        def draw(folder,timeline,versions,shots):
            n,=shots
            calls.append((n,set(versions)))
            (folder/f'{n:03}.mp4').write_bytes(b'test')
        info=dict(streams=[dict(codec_name='h264',width=2560,height=1440,avg_frame_rate='30/1',
                                pix_fmt='yuv420p',time_base='1/15360',nb_frames='30')])
        with patch.object(segments.rt,'draw',side_effect=draw),patch.object(segments.rt,'info',return_value=info):
            segments.ensure(edit,[1,3,8])
        self.assertEqual(calls,[(1,{'1'}),(3,{'2','3'}),(8,{'7'})])

    def test_cumulative_rounding_of_many_segments(self):
        rows=[dict(n=i,start=i/30,end=(i+1)/30) for i in range(300)]
        data=listing(rows,{i:self.folder/"a'b.mp4" for i in range(len(rows))})
        self.assertEqual(sum(round(float(line.split()[1])*1e6) for line in data.splitlines()
                             if line.startswith('duration ')),10000000)
        self.assertIn("a'\\''b",data)

    def test_immutable_code_hash_and_compile_without_execution(self):
        key=self.media.segments.save_code('raise RuntimeError("not run")\n'+VARIANT)
        path=self.media.segments.version(key)
        atomic(path,'changed')
        with self.assertRaises(ValueError): self.media.segments.version(key)
        for bad in ['def draw(n): pass','def draw(:','42','',None]:
            with self.assertRaises(ValueError): validate_code(bad)



class MathAssetsTests(ProjectFixture):
    def test_prepare_compiles_only_missing_math_in_a_temporary_directory(self):
        # The original constructor and cached plates are read-only to the worker.
        existing=self.folder/'old.png'
        existing.write_bytes(b'old')
        formula=r'\G{T}\cos\theta'
        ink=SimpleNamespace(texfile=lambda t:existing if t=='T' else self.folder/'missing',
                            key=lambda t:'new',loadimg=lambda p:SimpleNamespace(width=lambda:300,height=lambda:90))
        engine=self.folder/'snapshot'/'engine'
        m=MathAssets(ink,engine)
        original=lambda t:existing
        module=SimpleNamespace(BUILD=self.folder,expressions={'T'},texfile=original)
        calls=[]
        def typeset():
            self.assertEqual(module.expressions,{formula})
            self.assertNotEqual(module.BUILD,self.folder)
            calls.append(module.BUILD)
            module.texfile(formula).write_bytes(b'new')
        module.build_tex=typeset
        with patch.dict(sys.modules,typeset=module):
            m.prepare(('T',formula,formula))
            m.prepare([formula])
        self.assertEqual(len(calls),1)
        self.assertFalse(calls[0].exists())
        self.assertEqual(module.BUILD,self.folder)
        self.assertIs(module.texfile,original)
        self.assertEqual(module.expressions,{'T'})
        self.assertEqual(ink.texfile('T').read_bytes(),b'old')
        self.assertEqual(ink.texfile(formula).read_bytes(),b'new')
        w,h=m.measure(formula,16*10*72/72.27)
        self.assertAlmostEqual(w,300)
        self.assertAlmostEqual(h,90)
        with self.assertRaisesRegex(ValueError,'FORMULAS'): m.measure('q')

    def test_expression_validation_and_typesetter_recovery(self):
        for expr in (r"\G{(}ap\G{)'}=\G{(}s\G{)'}",r'\sqrt{1+p^2}\,dx',r'\frac{dp}{dx}',r'\div'):
            check_expression(expr)
        for expr in ('',None,'x'*321,'x}}',r'\frac{p}{x',r'\input{a}','%','^' * 2+'41',r'\write18{a}'):
            with self.subTest(expr=expr),self.assertRaises(ValueError): check_expression(expr)
        ink=SimpleNamespace(texfile=lambda t:self.folder/'missing',key=lambda t:'new')
        m=MathAssets(ink,self.folder/'snapshot'/'engine')
        for items in ('abc',[True],['x']*65):
            with self.assertRaisesRegex(ValueError,'FORMULAS'): m.prepare(items)
        module=SimpleNamespace(BUILD=self.folder,expressions=set(),texfile=ink.texfile)
        def fail(): raise RuntimeError('bad formula')
        module.build_tex=fail
        with patch.dict(sys.modules,typeset=module),self.assertRaisesRegex(ValueError,'排版失败'):
            m.prepare(['x'])
        self.assertIs(module.texfile,ink.texfile)
        self.assertEqual(module.expressions,set())
        self.assertEqual(module.BUILD,self.folder)
        self.assertFalse(list(m.cache.iterdir()))

    def test_hints_only_match_math_labels_and_never_execute_proposals(self):
        self.assertEqual(math_text_lines("""raise AssertionError()
T(1,2,'sin θ' if vertical else 'cos θ',43,W)
M(4,2,r'T\\cos\\theta',52,W)
T(1,2,'1 + p²',42,G)
hint(1,2,'对 θ 求导',MUT)
T(1,2,'(',24); T(2,2,')′',24)
"""),[2,4,6])


class DrawingWorkerTests(ProjectFixture):
    """Exercise the real worker in a subprocess with a tiny in-memory drawing API."""
    def setUp(self):
        super().setUp()
        engine=self.src.engine
        atomic(engine/'ink.py',"""from types import SimpleNamespace
state=SimpleNamespace()
missing_chars=set()
def setup(width):
    state.w=width
def begin(t):
    n=[1,2,3,7,8][int(t)]
    return n,t%1,t%1
""")
        atomic(engine/'objects.py',"def common(): return 'objects'\n")
        atomic(engine/'demo.py',"""import sys
ORIGIN=10
def slidingPoint(z,dx=3): return ORIGIN+z+dx
def unused(): return 42
def common(): return 'scene'
def _private(): return 43
def motion(n,p,dt):
    def track(): return slidingPoint(p)
    _private(),common(),sys.version
    return track()+ORIGIN
""")
        atomic(engine/'other.py',"""def slidingPoint(z): return 40+z
def motion(n,p,dt): return slidingPoint(p)
""")
        atomic(engine/'film.py',"""from demo import motion
from other import motion as other
routes=[(1,3,motion),(7,8,other)]
dissolves={2}
""")
        atomic(engine/'render.py',"""import film
def encode(n,*args,**kwargs):
    film.artwork(shots[n].start+.25)
    return True
""")
        self.src=Source(self.path)
        self.media=Media(self.work,self.src)
        self.media.rt.python=Path(sys.executable)

    def draw(self,code,shots):
        key=self.media.segments.save_code(code)
        versions={str(n):self.media.segments.version(key) for n in shots}
        self.media.rt.draw(self.work,self.src.base,versions,shots)

    def test_shared_proposal_uses_helpers_of_each_original_scene(self):
        self.draw("""def draw(n,p,dt):
    if n==3:
        assert slidingPoint(p)==13.25
        assert original(n,p,dt)==23.25
        assert ORIGIN==10 and common()=='objects'
        assert not {'sys','unused','_private'}.intersection(globals())
    elif n==7:
        assert slidingPoint(p)==40.25 and 'ORIGIN' not in globals()
""",[1,3,7])
        self.draw("""def slidingPoint(z): return 100
def draw(n,p,dt):
    assert slidingPoint(p)==100 and original(n,p,dt)==23.25
""",[3])

    def test_error_names_the_failing_shot_and_source_line_without_a_traceback(self):
        with self.assertRaises(ValueError) as context:
            self.draw('def draw(n,p,dt):\n    if n==3:\n        missingPoint(p)\n',[1,3])
        msg=str(context.exception)
        for part in ('第 003 镜','0.250 秒','方案第 3 行','missingPoint'):
            self.assertIn(part,msg)
        for part in ('Traceback',str(self.work),'第 001 镜'):
            self.assertNotIn(part,msg)
        with self.assertRaisesRegex(ValueError,'第 007 镜.*方案第 1 行.*missingStyle'):
            self.draw('shade=missingStyle()\ndef draw(n,p,dt): pass\n',[7])

    def test_helper_signature_in_scene_description_excludes_unrelated_code(self):
        description=self.src.function_source(3)
        self.assertIn('slidingPoint(z, dx=3)',description)
        self.assertNotIn('return ORIGIN+z+dx',description)
        self.assertNotIn('unused',description)
        self.assertNotIn('辅助函数 _private',description)
        self.assertNotIn('slidingPoint(z, dx=3)',self.src.function_source(7))


class NativeWorkflowTests(ProjectFixture):
    def setUp(self):
        super().setUp()
        frame=self.folder/'approved-frame.png'
        frame.write_bytes(b'frame')
        for obj,name,fn in [
            (Media,'assemble',lambda m,edit,*args:m.master(edit)),
            (Soundtrack,'audition',lambda s:s.listen),
            (Media,'preview',lambda m,edit,a,b,*args,**kwargs:m.previews/m.preview_name(edit,a,b)),
            (Media,'verify',lambda m,edit:None),
            (Media,'proof',lambda *args:frame),
        ]:
            fake=patch.object(obj,name,fn)
            fake.start()
            self.addCleanup(fake.stop)
        self.p=NativeProject(self.work,self.src)
        self.origin=self.p.data['current']

    def send(self,action,**fields):
        return self.p.change(action,dict(rev=self.p.data['rev'],**fields))

    def job(self,action,ok=True,**fields):
        self.send(action,**fields)
        self.p.worker.join(5)
        self.assertEqual(self.p.job['phase'],'done' if ok else 'error',self.p.job)
        return self.p.state()

    def note(self,scope='shot'):
        key=self.send('note',n=1,frame=7,text='加引线',scope=scope)['note']
        return editing.find_note(self.p.data,key)

    def local(self):
        note=self.note()
        folder=handoff.task_dir(self.media,note)
        self.assertEqual((folder/'批注帧.png').read_bytes(),b'frame')
        self.assertIn('第 8 帧',(folder/'委托.md').read_text(encoding='utf8'))
        self.job('local',False,note=note['id'])
        atomic(folder/'方案.py',VARIANT)
        data=self.job('local',note=note['id'])
        o=data['notes'][0]['offers'][0]
        return dict(note=note['id'],offer=o['id']),o['key']

    def compared(self):
        body,key=self.local()
        state=self.job('compare',trust=key,**body)
        c=state['notes'][0]['offers'][0]['comparison']
        return dict(**body,base=c['base'],next=c['next'],side='after',offset=7,n=1,frame=7,
                    scope='shot',text='保留颜色，移除多余的手'),key

    @staticmethod
    def reference():
        png=BytesIO()
        picture=Image.new('RGBA',(50,36))
        picture.putpixel((23,4),(255,100,0,255))
        meta=PngImagePlugin.PngInfo()
        meta.add_text('private','not for sharing')
        picture.save(png,'PNG',pnginfo=meta)
        return base64.b64encode(png.getvalue()).decode('ascii')

    def test_plain_note_attaches_its_own_clean_image_and_controls_consent(self):
        self.assertTrue(self.p.state()['noteReferences'])
        ids=[self.send('note',n=1,frame=8+i,text='按示意图调整',scope='shot',
                       reference=self.reference())['note'] for i in range(2)]
        first=editing.find_note(self.p.data,ids[0])
        self.assertNotIn('followup',first)
        with Image.open(handoff.attachment(self.media,first,'reference')) as img:
            self.assertEqual(img.size,(50,36))
            self.assertEqual(img.getpixel((0,0))[3],0)
            self.assertNotIn('private',img.info)
        self.assertNotIn('referenceHash',self.note())
        with patch.object(handoff.rework,'structured',return_value=dict(groups=[self.answer(ids)])) as ask:
            for enabled in (False,True):
                self.job('codex-batch',notes=ids,send=True,frames=False,references=enabled)
                prompt,_,images,*_=ask.call_args.args
                notes=json.loads(prompt.splitlines()[-1])['tasks'][0]['notes']
                self.assertEqual([p.name for p in images],['参考图.png'] if enabled else [])
                self.assertTrue(all(('reference' in m)==enabled and 'image' not in m for m in notes))
        self.assertEqual(self.p.data['current'],self.origin)

    def test_invalid_picture_cannot_save_a_plain_note_without_the_image(self):
        rev=self.p.data['rev']
        for invalid in ('broken',123,base64.b64encode(b'nonimage').decode()):
            with self.assertRaises(ValueError):
                self.send('note',n=1,frame=8,text='附图',scope='shot',reference=invalid)
        self.assertEqual(self.p.data['rev'],rev)
        self.assertFalse(self.p.data['notes'])

    def test_followup_keeps_candidate_exact_frame_and_reference_separate_from_parent(self):
        point,key=self.compared()
        saved=self.p.state()
        self.assertTrue(saved['followups'])
        with patch.object(handoff.rework,'structured') as ask:
            uid=self.send('followup',reference=self.reference(),**point)['note']
            ask.assert_not_called()
        again=NativeProject(self.work,self.src)
        state=again.state()
        self.assertEqual(state['current'],self.origin)
        self.assertEqual(state['history'],saved['history'])
        self.assertEqual(state['notes'][:-1],saved['notes'])
        self.assertNotIn('base',state['notes'][-1])
        note=editing.find_note(again.data,uid)
        self.assertEqual(note['offers'],[])
        self.assertEqual(note['followup']['offer'],point['offer'])
        self.assertEqual(note['followup']['version'],point['next'])
        self.assertEqual(note['base'],plan(False,{'1':key}))
        task=handoff.task_dir(self.media,note)
        self.assertEqual((task/'方案.py').read_text(encoding='utf8'),VARIANT)
        self.assertEqual(handoff.attachment(self.media,note,'frame').read_bytes(),b'frame')
        with Image.open(handoff.attachment(self.media,note,'reference')) as ref:
            self.assertEqual(ref.size,(50,36))
            self.assertEqual(ref.getpixel((0,0))[3],0)
            self.assertNotIn('private',ref.info)
        spec=(task/'委托.md').read_text(encoding='utf8')
        self.assertIn('改后',spec)
        self.assertIn('参考图.png',spec)
        self.assertIn('"start": 0.1',spec)
        self.assertNotIn('加引线',spec)

    def test_followup_rejects_bad_positions_versions_images_and_scope_without_writes(self):
        point,_=self.compared()
        before=self.p.path.read_bytes()
        tasks=list((self.work/'tasks').iterdir())
        for changes in (dict(n=2),dict(offset=-1),dict(offset=True),dict(offset=60),dict(side='unknown'),dict(side='prior'),
                        dict(frame=8),dict(frame=True),dict(base='stale'),dict(next='changed'),
                        dict(offer=None),dict(offer='wrong'),dict(text=' '),dict(reference='!!'),
                        dict(reference='YWJj'),dict(scope='range',bounds=[2,3]),
                        dict(scope='range',bounds=[1,7]),dict(scope='range',bounds=[True,1]),
                        dict(scope='adjacent',bounds=[1,3]),dict(scope='adjacent',bounds=[1,True])):
            with self.subTest(fields=changes),self.assertRaises((ValueError,Conflict)):
                self.send('followup',**{**point,**changes})
        self.assertEqual(self.p.path.read_bytes(),before)
        self.assertEqual(list((self.work/'tasks').iterdir()),tasks)
        self.job('splice',attached=True)
        with self.assertRaises(Conflict): self.send('followup',**point)

    def test_adjacent_note_uses_visible_neighbours_across_scene_and_insert_boundaries(self):
        self.assertTrue(self.p.state()['adjacentNotes'])
        for n,bounds,targets in [(1,[1,2],[1,2]),(8,[7,8],[7,8]),(3,[2,3],[2,3]),
                                 (3,[3,7],[3,7]),(3,[2,7],[2,3,7])]:
            uid=self.send('note',n=n,frame=8,text='衔接',scope='adjacent',bounds=bounds)['note']
            note=editing.find_note(self.p.data,uid)
            self.assertEqual((note['n'],note['frame'],note['targets']),(n,8,targets))
        self.assertEqual(editing.revision_label(note),'第 002、003、007 镜返工')
        self.assertEqual(handoff.instruction(self.media,note).count('def motion('),1)
        self.job('splice',attached=True)
        with self.assertRaises(ValueError):
            self.send('note',n=3,frame=8,text='旧范围',scope='adjacent',bounds=[2,7])
        uid=self.send('note',n=3,frame=8,text='接上补段',scope='adjacent',bounds=[2,4])['note']
        saved=NativeProject(self.work,self.src).data
        new=editing.find_note(saved,uid)
        self.assertEqual(new['targets'],[2,3,4])
        self.assertEqual(saved['notes'][-2]['targets'],[2,3,7])
        spec=(handoff.task_dir(self.media,new)/'委托.md').read_text(encoding='utf8')
        for token in ('def motion(', 'def draw(', 'demo.py','insert.py','第 9 帧'):
            self.assertIn(token,spec)

    def test_adjacent_note_rejects_unrelated_or_missing_neighbours_before_writing(self):
        before=self.p.path.read_bytes()
        for bounds in (None,[],[2],[3,3],[2,3,7],[1,3],[3,8],[3,4],[7,2],[2,2],[7,7],
                       [True,7],[2,7.0],['2',3],{'from':2,'to':7}):
            with self.subTest(bounds=bounds),self.assertRaises(ValueError):
                self.send('note',n=3,frame=8,text='范围',scope='adjacent',bounds=bounds)
        self.assertEqual(self.p.path.read_bytes(),before)
        self.assertFalse(list((self.work/'tasks').glob('*')))

    def test_adjacent_trial_keeps_frame_order_and_excludes_the_dissolve_from_changes(self):
        uid=self.send('note',n=3,frame=11,scope='adjacent',bounds=[2,7],text='保持轨迹')['note']
        note=editing.find_note(self.p.data,uid)
        atomic(handoff.task_dir(self.media,note)/'方案.py',VARIANT)
        offer=self.job('local',note=uid)['notes'][0]['offers'][0]
        state=self.job('compare',note=uid,offer=offer['id'],trust=offer['key'])
        c=state['notes'][0]['offers'][0]['comparison']
        self.assertEqual(c['changes'],dict.fromkeys(('2','3','7'),offer['key']))
        self.assertIn(8,c['affected'])
        self.assertAlmostEqual(c['at'],1+11/30)
        self.assertEqual(state['current'],self.origin)
        point=dict(note=uid,offer=offer['id'],base=c['base'],next=c['next'],side='after',
                   offset=65,n=7,frame=5,scope='adjacent',bounds=[3,8],text='从这一帧调整')
        child_id=self.send('followup',**point)['note']
        child=editing.find_note(self.p.data,child_id)
        self.assertEqual((child['n'],child['frame'],child['targets']),(7,5,[3,7,8]))
        self.assertEqual(child['followup']['parentShot'],3)
        self.assertNotIn('8',child['base']['edits'])

    def test_adjacent_request_uses_playback_order_instead_of_sorting_numbers(self):
        timeline=self.src.base
        # Reorder the two neighbours without changing their individual durations.
        flipped={2:7,7:2}
        for row in timeline['shots']+timeline['cues']:
            row['n']=flipped.get(row['n'],row['n'])
        self.src.all={row['n']:row for row in timeline['shots']}
        uid=self.send('note',n=3,frame=9,scope='adjacent',bounds=[7,2],text='按播放顺序')['note']
        notes=[editing.find_note(self.p.data,uid)]
        payload,_=batch.collect(self.media,self.p.current,timeline['shots'],batch.group_scopes(notes),
                                False,lambda *_:None)
        task=payload['tasks'][0]
        self.assertEqual(task['targets'],[7,3,2])
        self.assertEqual(task['targets'],task['notes'][0]['targets'])

    def test_adjacent_followup_keeps_exact_side_and_groups_only_overlapping_targets(self):
        point,key=self.compared()
        uid=self.send('followup',**{**point,'scope':'adjacent','bounds':[1,2],
                                    'reference':self.reference()})['note']
        child=editing.find_note(self.p.data,uid)
        self.assertEqual(child['base']['edits'],{'1':key})
        self.assertEqual(child['targets'],[1,2])
        other=self.send('note',n=3,frame=5,scope='adjacent',bounds=[2,7],text='接上')['note']
        last=self.mark(8,'独立')
        rows=self.src.timeline(self.p.current)['shots']
        notes=batch.select(self.p.data,self.p.current,rows,[other,last,uid])
        payload,images=batch.collect(self.media,self.p.current,rows,batch.group_scopes(notes),
                                     True,lambda *_:None,True)
        self.assertEqual([g['targets'] for g in payload['tasks']],[[1,2,3,7],[8]])
        marks=payload['tasks'][0]['notes']
        self.assertEqual([m['targets'] for m in marks],[[1,2],[2,3,7]])
        self.assertEqual(marks[0]['startingPrograms'],{'1':key,'2':None})
        self.assertEqual((marks[0]['frame'],marks[0]['side']),(8,'after'))
        self.assertEqual(images[marks[0]['reference']-1],handoff.attachment(self.media,child,'reference'))
        self.assertEqual(self.p.data['current'],self.origin)

    def test_followup_can_mark_before_or_after_even_after_adoption(self):
        point,k=self.compared()
        self.job('adopt',note=point['note'],offer=point['offer'])
        for side,base in (('before',plan()),('after',plan(False,{'1':k}))):
            point.update(side=side)
            uid=self.send('followup',**point)['note']
            self.assertEqual(editing.find_note(self.p.data,uid)['base'],base)
        self.assertEqual(self.p.data['current'],point['next'])

    def test_next_round_can_compare_against_prior_without_adopting_or_rerunning_it(self):
        point,old_key=self.compared()
        uid=self.send('followup',**point)['note']
        child=editing.find_note(self.p.data,uid)
        folder=handoff.task_dir(self.media,child)
        atomic(folder/'方案.py',VARIANT+'# revised\n')
        state=self.job('local',note=uid)
        offer=state['notes'][-1]['offers'][0]
        with patch.object(self.p.media,'preview',wraps=self.p.media.preview) as preview:
            state=self.job('compare',note=uid,offer=offer['id'],trust=offer['key'])
            self.assertEqual(preview.call_args.kwargs,dict(cached_only=True))
        c=state['notes'][-1]['offers'][0]['comparison']
        self.assertEqual(c['prior'],point['next']+'-001-002.mp4')
        self.assertEqual(c['before'],self.origin+'-001-002.mp4')
        point.update(note=uid,offer=offer['id'],side='prior',next=c['next'])
        key=self.send('followup',**point)['note']
        self.assertEqual(editing.find_note(self.p.data,key)['base'],plan(False,{'1':old_key}))
        self.assertEqual(self.p.current,plan())

    def test_batch_comparison_keeps_prior_source_at_new_run_boundaries(self):
        point,_=self.compared()
        uid=self.send('followup',**point)['note']
        state,_=self.ask_round([uid],[self.answer([uid],VARIANT+'# another\n')])
        offer=state['notes'][-1]['offers'][0]
        after=self.job('compare-batch',batch=offer['batch'],trust=[offer['key']])
        c=after['notes'][-1]['offers'][0]['comparison']
        self.assertEqual(c['prior'],point['next']+'-001-002.mp4')
        self.assertEqual(self.origin,c['base'])
        self.assertNotEqual(c['after'],c['prior'])

    def test_followup_recovers_older_batch_and_uses_the_visible_neighbouring_proposal(self):
        a=self.mark(1,'首镜')
        b=self.mark(3,'下一方案')
        s,_=self.ask_round([a,b],[self.answer([a]),self.answer([b],VARIANT+'# extra\n','2')])
        one,two=[note['offers'][0] for note in s['notes']]
        self.job('compare-batch',batch=one['batch'],trust=sorted([one['key'],two['key']]))
        for note in self.p.data['notes']:
            c=editing.candidate(note)['comparison']
            self.assertEqual(c.pop('changes'),{'1':one['key'],'3':two['key']})
        point=dict(note=a,offer=one['id'],base=c['base'],next=c['next'],side='after',
                   offset=63,n=3,frame=3,scope='range',bounds=[2,3],text='统一两个镜头的位置')
        uid=self.send('followup',**point)['note']
        child=editing.find_note(self.p.data,uid)
        self.assertEqual(child['targets'],[2,3])
        self.assertEqual(child['followup']['parentShot'],1)
        self.assertIn('# extra',handoff.instruction(self.media,child))
        self.assertEqual(child['base']['edits']['3'],two['key'])
        sibling=editing.candidate(editing.find_note(self.p.data,b))
        sibling['comparison']=None
        self.send('followup',**point)
        editing.candidate(editing.find_note(self.p.data,b))['key']='a'*64
        with self.assertRaisesRegex(Conflict,'旧对比'): self.send('followup',**point)

    def test_followup_on_older_preview_does_not_revert_an_unrelated_edit(self):
        point,_=self.compared()
        other=self.mark(7,'改动另外一段')
        state,_=self.ask_round([other],[self.answer([other],VARIANT+'# other\n')])
        o=state['notes'][-1]['offers'][0]
        self.job('compare',note=other,offer=o['id'],trust=o['key'])
        self.job('adopt',note=other,offer=o['id'])
        uid=self.send('followup',**point)['note']
        self.assertEqual(self.p.current['edits'],{'7':o['key']})
        self.assertEqual(editing.find_note(self.p.data,uid)['followup']['version'],point['next'])

    def test_followup_images_require_consent_and_hash_match(self):
        point,_=self.compared()
        uid=self.send('followup',reference=self.reference(),**point)['note']
        child=editing.find_note(self.p.data,uid)
        folder=handoff.task_dir(self.media,child)
        with patch.object(handoff.rework,'structured',return_value=dict(code=VARIANT+'# next\n',reply='继续')) as ask:
            self.job('codex',note=uid,send=True)
            self.assertEqual(ask.call_args.args[2],[folder/'批注帧.png'])
            self.job('codex',note=uid,send=True,reference=True)
            self.assertEqual(ask.call_args.args[2],[folder/'批注帧.png',folder/'参考图.png'])
            (folder/'参考图.png').write_bytes(b'not approved')
            ask.reset_mock()
            self.job('codex',False,note=uid,send=True,reference=True)
            self.job('codex-batch',False,notes=[uid],send=True,frames=False,references=True)
            ask.assert_not_called()

    def test_batch_followups_select_frames_and_references_independently(self):
        point,key=self.compared()
        ids=[self.send('followup',reference=self.reference(),**point)['note'] for _ in range(2)]
        same=dict(groups=[self.answer(ids)])
        with patch.object(handoff.rework,'structured',return_value=same) as ask:
            state=self.job('codex-batch',notes=ids,send=True,frames=False,references=True)
            spec,_,files,*_=ask.call_args.args
            req=json.loads(spec.splitlines()[-1])
            self.assertEqual([p.name for p in files],['参考图.png'])
            self.assertNotIn('加引线',spec)
            self.assertEqual(list(req['programs']),[key])
            self.assertEqual(req['shots'][0]['cues'][0]['start'],.1)
            for mark in req['tasks'][0]['notes']:
                self.assertEqual(mark['startingPrograms'],{'1':key})
                self.assertEqual(mark['reference'],1)
                self.assertNotIn('image',mark)
            self.assertIsNone(state['notes'][-1]['offers'][-1]['key'])
        both=[point['note'],*ids]
        _,args=self.ask_round(both,[self.answer(both,VARIANT+'# revision\n')],frames=True)
        marks=json.loads(args[0].splitlines()[-1])['tasks'][0]['notes']
        self.assertEqual([m['image'] for m in marks],[1,2,2])
        self.assertTrue(all('reference' not in mark for mark in marks))
        self.assertEqual(len(args[2]),2)
        self.assertEqual(self.p.data['current'],self.origin)

    def test_math_hints_belong_to_view_only_and_do_not_modify_proposals(self):
        uid=self.mark(1,'检查字形')
        code=VARIANT+"    T(1,1,'cos θ',48,W)\n"
        note=editing.find_note(self.p.data,uid)
        atomic(handoff.task_dir(self.media,note)/'方案.py',code)
        state=self.job('local',note=uid)
        self.assertEqual(state['notes'][0]['offers'][0]['mathLines'],[4])
        self.assertNotIn('mathLines',self.p.data['notes'][0]['offers'][0])
        self.assertEqual(state['shots'][0]['startFrame'],0)
        self.assertEqual(state['shots'][0]['endFrame'],30)
        self.assertNotIn('startFrame',self.src.base['shots'][0])

    def test_local_proposal_requires_review_and_keeps_history(self):
        body,key=self.local()
        self.assertEqual(self.origin,self.p.data['current'])
        self.job('adopt',False,**body)
        self.job('compare',False,trust='not-the-code',**body)
        state=self.job('compare',trust=key,**body)
        self.assertEqual(state['notes'][0]['offers'][0]['comparison']['affected'],[1,2])
        self.assertEqual(len(state['history']),1)
        state=self.job('adopt',**body)
        self.assertFalse(state['notes'][0]['pending'])
        self.assertEqual(len(state['history']),2)
        self.assertEqual(self.p.current['edits'],{'1':key})
        reopened=NativeProject(self.work,self.src)
        self.assertEqual(reopened.current,self.p.current)
        state=self.job('restore',version=self.origin)
        self.assertTrue(state['notes'][0]['pending'])
        self.assertEqual(len(state['history']),2)

    def test_existing_render_and_preview_ids_survive_worker_fixes(self):
        # Both line endings were used for worker.py before render IDs were versioned.
        for old_hash in ('db92e250b3b60f3a81e082a5a1a1993fe61bd10646dd77e232d10f340f2e74eb',
                         'e37c86ae51e2d2de5d49433182c61c8dc382a31e96fc0c0be4d3567b74733bf2'):
            renderer=digest(['native-1',old_hash])
            def key(edit):
                return digest([renderer,self.src.identity,edit])
            cut=plan(True,{'1':'a'*64})
            data=read(self.p.path)
            data['current']=key(cut)
            data['history']=[dict(id=key(e),plan=e) for e in [plan(),cut]]
            put_json(self.p.path,data)
            stored=self.p.path.read_bytes()
            p=NativeProject(self.work,self.src)
            self.assertEqual(p.media.key(cut),key(cut))
            self.assertEqual(p.media.key(plan()),key(plan()))
            self.assertEqual(p.media.preview_name(cut,1,2),key(cut)+'-001-002.mp4')
            self.assertEqual(p.media.segments.renderer,renderer)
            self.assertEqual(self.p.path.read_bytes(),stored)

    def test_mock_agent_only_receives_targeted_material_after_consent(self):
        note=self.note('scene')
        self.assertEqual(note['targets'],[1,2,3])
        with patch.object(handoff.rework,'structured',return_value=dict(code=VARIANT,reply='已添加')) as ask:
            self.job('codex',False,note=note['id'])
            ask.assert_not_called()
            data=self.job('codex',send=True,note=note['id'])
            spec,schema,images,*_=ask.call_args.args
            self.assertIn('加引线',spec)
            self.assertIn('def motion',spec)
            self.assertNotIn('旁白 7',spec)
            self.assertEqual(images,[self.folder/'approved-frame.png'])
            self.assertNotIn(str(self.folder),spec)
            self.assertFalse(schema['additionalProperties'])
            self.assertIsNone(data['notes'][0]['offers'][0]['comparison'])
            self.assertEqual(self.p.data['current'],self.origin)

    def test_stale_adoptions_and_stale_revisions_rejected(self):
        body,key=self.local()
        self.job('compare',trust=key,**body)
        self.job('splice',attached=True)
        with self.assertRaises(Conflict): self.p.change('splice',dict(rev=0,attached=False))
        self.job('adopt',False,**body)
        self.assertEqual(self.p.current,plan(True))
        self.job('compare',trust=key,**body)
        self.job('adopt',**body)
        self.assertEqual(self.p.current,plan(True,{'1':key}))
        self.job('splice',attached=False)
        self.assertEqual(self.p.current,plan(False,{'1':key}))

    def test_no_implicit_signoff_and_reversible_insert(self):
        self.job('signoff',False,confirmed=True)
        preview=self.job('preview-splice')
        self.assertEqual(preview['current'],self.origin)
        note=self.note()
        new=self.job('splice',attached=True)
        self.assertEqual(len(new['shots']),8)
        self.assertIsNone(new['signoff'])
        self.job('signoff',False,confirmed=True)
        self.send('resolve',note=note['id'],closed=True)
        self.job('signoff',False,confirmed=False)
        checked=self.job('signoff',confirmed=True)
        self.assertEqual(checked['signoff']['id'],new['current'])
        old=self.job('splice',attached=False)
        self.assertEqual(old['current'],self.origin)
        self.assertIsNone(old['signoff'])

    def test_withdraw_and_reinsert_keeps_work_on_inserted_shot(self):
        self.job('splice',attached=True)
        key=self.send('note',n=5,frame=2,text='给补段加标注',scope='shot')['note']
        note=editing.find_note(self.p.data,key)
        atomic(handoff.task_dir(self.media,note)/'方案.py',VARIANT)
        proposal=self.job('local',note=key)['notes'][0]['offers'][0]
        self.job('compare',note=key,offer=proposal['id'],trust=proposal['key'])
        revised=self.job('adopt',note=key,offer=proposal['id'])
        gap=self.job('splice',attached=False)
        self.assertEqual(gap['current'],self.origin)
        self.assertEqual(gap['insert']['custom'],[5])
        restored=self.job('splice',attached=True)
        self.assertEqual(restored['current'],revised['current'])
        self.assertFalse(restored['notes'][0]['pending'])

    def test_cancel_or_failed_mux_leaves_active_cut_unchanged(self):
        def block(edit,report):
            self.p.stop.wait(3)
            self.p.media.rt.check()
        with patch.object(self.p.media,'assemble',side_effect=block):
            resp=self.send('splice',attached=True)
            with self.assertRaises(Conflict): self.note()
            self.send('cancel',id=resp['job']['id'])
            self.p.worker.join(5)
            self.assertEqual(self.p.job['phase'],'cancelled')
        with patch.object(self.p.media,'assemble',side_effect=ValueError('failed')):
            self.job('splice',False,attached=True)
        self.assertEqual(self.p.state()['rev'],0)
        self.assertEqual(read(self.p.path)['current'],self.origin)


    def test_batch_capability_is_advertised_without_editing_the_saved_project(self):
        before=self.p.path.read_bytes()
        self.assertTrue(self.p.state()['batchReview'])
        self.assertEqual(self.p.path.read_bytes(),before)
        self.assertNotIn('batchReview',self.p.data)

    def mark(self,n,words,frame=7,scope='shot'):
        return self.send('note',n=n,frame=frame,text=words,scope=scope)['note']

    @staticmethod
    def answer(ids,code=VARIANT,group='1'):
        return dict(group=group,decision='draw' if code else 'clarify',code=code,
                    replies=[dict(id=i,reply='回复 '+i) for i in reversed(ids)])

    def ask_round(self,ids,answers,*,frames=False,ok=True):
        with patch.object(handoff.rework,'structured',return_value=dict(groups=answers)) as ask:
            result=self.job('codex-batch',ok,notes=ids,send=True,frames=frames)
            ask.assert_called_once()
            return result,ask.call_args.args

    def test_round_links_overlapping_scopes_and_sends_only_selected_material_once(self):
        a=self.mark(1,'蓝色')
        b=self.mark(3,'亮一点')
        c=self.mark(1,'加粗')
        d=self.mark(2,'整个场景同步',scope='scene')
        e=self.mark(7,'新颜色')
        omitted=self.mark(8,'不能包含这条')
        ids=[e,d,c,b,a]
        result,args=self.ask_round(ids,[self.answer([e],VARIANT+'# gold\n','2'),
                                        self.answer([d,b,a,c])],frames=True)
        prompt,schema,images,*_=args
        request=json.loads(prompt.splitlines()[-1])
        self.assertEqual(len(images),4)
        self.assertEqual(len(request['functions']),1)
        self.assertEqual([s['n'] for s in request['shots']],[1,2,3,7])
        self.assertEqual([g['targets'] for g in request['tasks']],[[1,2,3],[7]])
        self.assertNotIn('不能包含这条',prompt)
        self.assertNotIn(omitted,prompt)
        self.assertNotIn(str(self.folder),prompt)
        self.assertFalse(schema['additionalProperties'])
        notes=result['notes']
        self.assertEqual(len({n['offers'][0]['key'] for n in notes[:4]}),1)
        self.assertEqual(len({n['offers'][0]['batch'] for n in notes[:5]}),1)
        self.assertEqual(notes[-1]['offers'],[])
        for n in notes[:5]:
            self.assertTrue(n['pending'])
            self.assertEqual(n['offers'][0]['reply'],'回复 '+n['id'])
            self.assertIsNone(n['offers'][0]['comparison'])
        self.assertEqual(result['current'],self.origin)
        self.assertEqual(len(result['history']),1)

    def test_round_preflight_rejects_unconfirmed_ineligible_and_stale_requests(self):
        plain=self.mark(1,'测试')
        closed=self.mark(2,'已处理')
        self.send('resolve',note=closed,closed=True)
        sample=editing.add_note(self.media,self.p.data,1,3,'样例',example=True)
        self.job('splice',attached=True)
        absent=self.mark(4,'补段镜头')
        self.job('splice',attached=False)
        before=self.p.path.read_bytes()
        with patch.object(handoff.rework,'structured') as ask,patch.object(self.p.media,'proof') as proof:
            for ids in ([],[plain,plain],[plain,'bad'],[closed],[sample['id']],[absent],[[plain]]):
                self.job('codex-batch',False,notes=ids,send=True,frames=True)
            self.job('codex-batch',False,notes=[plain],send=False,frames=True)
            self.job('codex-batch',False,notes=[plain],send=True,frames='yes')
            with self.assertRaises(Conflict):
                self.p.change('codex-batch',dict(rev=0,notes=[plain],send=True,frames=True))
            ask.assert_not_called()
            proof.assert_not_called()
        self.assertEqual(self.p.path.read_bytes(),before)

    def test_round_incomplete_or_invalid_responses_are_atomic(self):
        a=self.mark(1,'a')
        b=self.mark(7,'b')
        valid=self.answer([a])
        other=self.answer([b],group='2')
        before=self.p.path.read_bytes()
        cases=[[],[valid],[valid,valid],[valid,dict(other,replies=[])],
               [valid,self.answer([a],group='2')],[valid,self.answer([b],'not valid(!','2')],
               [valid,dict(other,decision='clarify')],[valid,dict(other,replies=[dict(id=b,reply=' ')])]]
        for answers in cases:
            self.ask_round([a,b],answers,ok=False)
            self.assertEqual(self.p.path.read_bytes(),before)
            self.assertFalse(list(self.media.segments.versions.glob('*.py')))


    def test_round_preserves_drafts_and_keeps_clarifications_open(self):
        a=self.mark(1,'引线')
        b=self.mark(3,'不确定')
        first,_=self.ask_round([a],[self.answer([a])])
        with patch.object(Media,'proof') as proof:
            result,args=self.ask_round([a,b],[self.answer([a],VARIANT+'# v2\n'),
                                                 self.answer([b],'','2')])
            proof.assert_not_called()
        self.assertEqual(args[2],[])
        self.assertNotIn('"image": 1',args[0])
        self.assertEqual(first['notes'][0]['offers'][0],result['notes'][0]['offers'][0])
        self.assertEqual(len(result['notes'][0]['offers']),2)
        candidate=result['notes'][1]['offers'][0]
        self.assertTrue(result['notes'][1]['pending'])
        self.assertIsNone(candidate['key'])
        self.assertFalse(candidate['applied'])
        with self.assertRaises(ValueError): self.p.code(b,candidate['id'])
        self.job('compare',False,trust=None,note=b,offer=candidate['id'])

    def test_round_preview_and_single_atomic_adoption(self):
        a=self.mark(1,'放大')
        b=self.mark(1,'加粗',frame=15)
        c=self.mark(7,'第二段')
        d=self.mark(3,'请确认')
        state,_=self.ask_round([a,b,c,d],[self.answer([a,b]),self.answer([d],'','2'),
                                           self.answer([c],VARIANT+'# blue\n','3')])
        offers=[n['offers'][0] for n in state['notes']]
        uid=offers[0]['batch']
        keys=sorted({o['key'] for o in offers if o['key']})
        self.job('adopt-batch',False,batch=uid)
        self.job('compare-batch',False,batch=uid,trust=keys[:1])
        with patch.object(self.p.media,'preview',wraps=self.p.media.preview) as preview:
            checked=self.job('compare-batch',batch=uid,trust=keys)
            self.assertEqual([call.args[1:3] for call in preview.call_args_list],
                             [(1,2),(1,2),(7,8),(7,8)])
        self.assertEqual(self.p.data['current'],self.origin)
        self.assertAlmostEqual(checked['notes'][1]['offers'][0]['comparison']['at'],.5)
        self.job('adopt',False,note=a,offer=offers[0]['id'])
        with patch.object(self.p.media,'assemble',side_effect=ValueError('failed mux')):
            self.job('adopt-batch',False,batch=uid)
        self.assertEqual(len(self.p.data['history']),1)
        adopted=self.job('adopt-batch',batch=uid)
        self.assertEqual(len(adopted['history']),2)
        self.assertEqual(adopted['history'][1]['generated'],[1,2,7,8])
        self.assertEqual([n['pending'] for n in adopted['notes']],[False,False,False,True])
        self.assertIsNone(adopted['signoff'])
        with patch.object(handoff.rework,'structured') as ask:
            self.job('codex-batch',False,send=True,notes=[a,c],frames=False)
            ask.assert_not_called()
        self.assertEqual(NativeProject(self.work,self.src).current,self.p.current)
        restored=self.job('restore',version=self.origin)
        self.assertTrue(all(n['pending'] for n in restored['notes']))

    def test_round_stale_or_interrupted_does_not_change_the_cut(self):
        a=self.mark(1,'一')
        b=self.mark(1,'二')
        result,_=self.ask_round([a,b],[self.answer([a,b])])
        offer=result['notes'][0]['offers'][0]
        uid=offer['batch']
        self.job('compare-batch',batch=uid,trust=[offer['key']])
        self.job('splice',attached=True)
        self.job('adopt-batch',False,batch=uid)
        self.job('restore',version=self.origin)
        self.send('resolve',note=b,closed=True)
        self.job('adopt-batch',False,batch=uid)
        previous=self.p.path.read_bytes()
        def block(prompt,schema,images,stop,report):
            stop.wait(3)
        with patch.object(handoff.rework,'structured',side_effect=block):
            req=self.send('codex-batch',send=True,frames=False,notes=[a])
            with self.assertRaises(Conflict):
                self.send('codex-batch',send=True,frames=False,notes=[a])
            self.send('cancel',id=req['job']['id'])
            self.p.worker.join(5)
        self.assertEqual(self.p.job['phase'],'cancelled')
        self.assertEqual(self.p.path.read_bytes(),previous)

    def test_bounds(self):
        for n,frame in [(4,0),(1,30),(7,-1),(False,1)]:
            with self.assertRaises(ValueError):
                self.send('note',n=n,frame=frame,text='a',scope='shot')
        with self.assertRaises(ValueError): self.note('all')


if __name__=='__main__':
    unittest.main()
