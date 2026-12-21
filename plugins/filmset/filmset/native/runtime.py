"""Launch the project-specific interpreter only for author-approved scene code."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from uuid import uuid4

from ..project import Cancelled
from ..recording import sha
from ..render import FLAGS, tool
from ..tools import executable, native_python
from .timeline import FPS


def atomic(path,data):
    path.parent.mkdir(exist_ok=True,parents=True)
    tmp=path.with_name(uuid4().hex+'.tmp')
    tmp.write_bytes(data.encode('utf8'))
    tmp.replace(path)


def put_json(path,data):
    atomic(path,json.dumps(data,ensure_ascii=False,indent=2))


def entry(path):
    return {'path':str(path.resolve()),'hash':sha(path)}


class Runtime:
    def __init__(self,work,source):
        self.work=work.resolve()
        self.src=source
        self.engine=self.work/'source'/'制作工程'
        self.worker=Path(__file__).with_name('worker.py').resolve()
        self.python=native_python()
        if not self.python.is_file(): raise ValueError('请检查 FILMSET_NATIVE_PYTHON 指向的 Python 程序')
        envdir=self.python.parent
        self.env=os.environ.copy()
        for key in list(self.env):
            if any(k in key.upper() for k in ('TOKEN','SECRET','API_KEY','PASSWORD','CREDENTIAL')):
                del self.env[key]
        bins=[envdir,envdir/'Library/bin',envdir/'Scripts']
        self.env.update(PYTHONUTF8='1',OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='2',
            PYTHONNOUSERSITE='1',PATH=os.pathsep.join([*map(str,bins),os.environ.get('PATH','')]),
            PYTHONPATH=os.pathsep.join(str(source.build/k) for k in ['skia87','deps']))
        self.ff=tool()
        self.probe=executable('ffprobe')
        if not self.ff: raise ValueError('请为原生片场配置 FFmpeg')
        self.env['FILMSET_FFMPEG']=self.ff
        self.stop=None
        self.on_frame=None
        self.frame_group=None
        self.work.mkdir(parents=True,exist_ok=True)

    def snapshot(self):
        # All program assets live in a private rendering copy. ink.py creates
        # temporary directories on import, so it must not be run in the original.
        source=self.src
        marker=self.engine.parent/'source.id'
        if marker.exists() and marker.read_text()==source.identity: return
        for f in source.source_files:
            rel=f.relative_to(source.engine)
            dst=self.engine/rel
            dst.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(f,dst)
        if source.program: shutil.copyfile(source.program,self.engine.parent/'insert.py')
        atomic(marker,source.identity)

    def score(self,directory):
        self.snapshot()
        file=directory/'score.json'
        put_json(file,dict(engine=str(self.engine),score=self.src.length,
                          insert=entry(self.engine.parent/'insert.py')))
        self.process([self.python,'-B','-s',self.worker,file],cwd=self.engine.parent)

    def info(self,path):
        if not self.probe: raise ValueError('原生片场需要 FFprobe 校验帧数和采样点')
        p=subprocess.run([self.probe,'-v','error','-show_streams','-show_chapters','-of','json',path],
                         env=self.env,timeout=30,capture_output=True,creationflags=FLAGS)
        if p.returncode: raise ValueError(f'无法读取 {path.name} 的媒体参数')
        return json.loads(p.stdout)

    def check(self):
        if self.stop and self.stop.is_set(): raise Cancelled()

    def process(self,args,cwd=None,timeout=360,tick=None):
        self.check()
        with tempfile.TemporaryFile(dir=self.work) as log:
            with subprocess.Popen([str(a) for a in args],cwd=cwd or self.work,env=self.env,
                                  stdin=subprocess.DEVNULL,stdout=log,stderr=log,creationflags=FLAGS) as p:
                try:
                    deadline=None if timeout is None else time.monotonic()+timeout
                    while True:
                        self.check()
                        try:
                            p.wait(.25)
                            break
                        except subprocess.TimeoutExpired:
                            if tick: tick()
                            if deadline is not None and time.monotonic()>=deadline:
                                raise ValueError('本机渲染超时，可以检查代码后重试')
                finally:
                    if p.poll() is None:
                        p.kill()
                        p.wait()
                self.check()
                if p.returncode:
                    log.seek(0)
                    msg=log.read().decode('utf8','replace').strip()
                    raise ValueError(msg[-700:] or '本机原生渲染未完成')

    def ffmpeg(self,args,**kw):
        self.process([self.ff,'-hide_banner','-v','error','-nostdin','-xerror','-y',*args],**kw)

    def draw(self,directory,timeline,versions,ids=(),stills=(),width=2560):
        self.snapshot()
        spec=dict(engine=str(self.engine),timeline=timeline,render=list(ids),stills=list(stills),
                  versions={k:entry(v) for k,v in versions.items()},width=width)
        if any(s['extra'] for s in timeline['shots']):
            spec['insert']=entry(self.engine.parent/'insert.py')
            if (self.src.config['insert'].get('matchCut') and
                    not {self.src.extra_ids[-1],self.src.next_id}.intersection(map(int,versions))):
                spec['matchCut']=self.src.next_id
        file=directory/'job.json'
        tick=None
        if self.on_frame and len(ids)==1:
            # The renderer can spend minutes in one encode(). Read a tiny
            # side file instead of parsing console output from user programs.
            n=ids[0]
            row=next(r for r in timeline['shots'] if r['n']==n)
            total=round(row['end']*FPS)-round(row['start']*FPS)
            spec['counter']=uuid4().hex+'.frames'
            counter=directory/spec['counter']
            self.on_frame(n,0,total)
            def tick():
                try: count=int(counter.read_text('ascii'))
                except (OSError,ValueError): return
                if 0<count<=total: self.on_frame(n,count,total)
        put_json(file,spec)
        # Complex formula and grid shots can legitimately run below 3 fps.
        # Keep reporting frames and observing manual cancellation for the
        # entire clip. A single still retains its separate diagnostic limit.
        self.process([self.python,'-B','-s',self.worker,file],cwd=self.engine.parent,
                     timeout=None if ids else 180,tick=tick)
        if tick: self.on_frame(n,total,total)
