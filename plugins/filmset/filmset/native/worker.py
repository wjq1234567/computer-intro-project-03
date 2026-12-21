"""Trusted local render subprocess. Never imported by the HTTP handler.

The source project keeps its own Python/Skia interpreter, global state, assets
and shot clock. Only the cut, incoming dissolve and subtitle clocks move.
"""
import bisect
import builtins
import dis
import hashlib
import json
from pathlib import Path
import sys
import time
from types import CodeType, ModuleType, SimpleNamespace

if __package__:
    from .math_assets import MathAssets
    from .timewarp import convert
else:
    from math_assets import MathAssets
    from timewarp import convert


def global_names(code):
    """Include references inside comprehensions and local drawing functions."""
    for op in dis.get_instructions(code):
        if op.opname == 'LOAD_GLOBAL':
            yield op.argval
    for value in code.co_consts:
        if isinstance(value,CodeType):
            yield from global_names(value)


def scene_bindings(scene):
    """Use only the public globals referenced by this shot's own scene."""
    if not hasattr(scene,'__code__'): return {}
    namespace=scene.__globals__
    return {name:namespace[name] for name in set(global_names(scene.__code__))
            if name in namespace and not name.startswith('_') and name not in ('original','draw')
            and name not in vars(builtins) and not isinstance(namespace[name],ModuleType)}


class DrawingError(Exception):
    """A short diagnostic for the editor, without private paths or a Python stack."""


def drawing_error(exc,n,entry,dt=None,code=None):
    label=code or f'{n:03}'
    location=f'第 {label} 镜'
    if dt is not None: location+=f' · 镜内 {dt:.3f} 秒'
    line=None
    trace=exc.__traceback__
    while trace:
        if trace.tb_frame.f_code.co_filename==entry['path']:
            line=trace.tb_lineno
        trace=trace.tb_next
    if line: location+=f' · 方案第 {line} 行'
    if isinstance(exc,NameError) and getattr(exc,'name',None):
        reason=f'找不到名称「{exc.name}」。请检查拼写，或在方案中补充定义。'
    else:
        reason=' '.join(str(exc).split())[:280] or type(exc).__name__
    return DrawingError(f'{location} 试绘失败。{reason}')


def load_python(entry,symbol,scene=None,math=None):
    data=Path(entry['path']).read_bytes()
    if hashlib.sha256(data).hexdigest()!=entry['hash']:
        raise ValueError('原生绘制文件有变化，请重新检查方案')
    env=dict(__name__='filmset_local_'+symbol,__file__=entry['path'])
    if symbol!='insert':
        import objects
        env.update(scene_bindings(scene))
        # Preserve the established objects API and allow local definitions to
        # override helpers without modifying any imported module.
        env.update({k:v for k,v in vars(objects).items() if not k.startswith('_')})
        env['original']=scene
        if math: env['math_size']=math.measure
    exec(compile(data,entry['path'],'exec'),env)
    if not callable(env.get('draw')): raise ValueError('需提供 draw(n, p, dt) 绘图函数')
    if math and 'FORMULAS' in env: math.prepare(env['FORMULAS'])
    return env


def configure(job):
    sys.path.insert(0,job['engine'])
    import ink,film,render
    s=ink.state
    rows=[SimpleNamespace(**r) for r in job['timeline']['shots']]
    published={s.n:s for s in rows}
    starts=[s.start for s in rows]
    film.starts=starts
    film.seq=list(published)
    if job.get('matchCut'):
        # An authored match cut has one moving camera, without a frozen ghost.
        film.dissolves.discard(job['matchCut'])
    render.shots=published
    ink.cues=job['timeline']['cues']
    ink.cueTimes=[q['a'] for q in ink.cues]
    insert=load_python(job['insert'],'insert')['draw'] if job.get('insert') else None
    original={s.n:next((fn for lo,hi,fn in film.routes if lo<=s.n<=hi),None)
              if not s.extra else insert for s in rows}
    formulas=MathAssets(ink,job['engine'])
    overrides={}
    for key,entry in job.get('versions',{}).items():
        n=int(key)
        try:
            module=load_python(entry,'v'+key,original[n],formulas)
        except Exception as exc:
            raise drawing_error(exc,n,entry,code=getattr(published[n],'code',None)) from exc
        module['original']=original[n]
        overrides[n]=(module['draw'],entry)

    def artwork(t):
        row=rows[max(0,bisect.bisect_right(starts,t)-1)]
        n=row.n
        dt=t-row.start
        s.published=t
        if row.extra:
            s.shot=row
            s.t=row.origin+dt
            s.dt=dt
            s.n=n
            s.d=row.end-row.start
            s.p=p=ink.clamp(dt/s.d)
            s.entries=[]
            s.alpha=1.
            ink.background()
        else:
            # Use the authored source time even after an insert. Its physics,
            # cameras, chapter progress and time-based animation stay intact.
            if getattr(row,'sync',None):
                dt=convert(row.sync,dt*48000,inverse=True)/48000
                dt=min(dt,row.sync[-1][0]/48000-.000001)
            old,p,dt=ink.begin(row.origin+dt)
            if old!=n: raise ValueError('原始镜号与当前镜头不符')
        if n in overrides:
            fn,entry=overrides[n]
            try:
                fn(n,p,dt)
            except Exception as exc:
                raise drawing_error(exc,n,entry,dt,getattr(row,'code',None)) from exc
        else:
            original[n](n,p,dt)
        return n,p,dt

    def finish():
        # The subtitle track follows the edit. The native outro fade, like the
        # rest of the source, still runs against its original time.
        authored=s.t
        enabled=s.sub
        try:
            s.t=s.published
            ink.subtitle()
            s.t=authored
            s.sub=False
            return ink.finish()
        finally:
            s.t=authored
            s.sub=enabled

    film.artwork=artwork
    film.finish=finish
    return ink,render,published


def track_draw(renderer,shot,counter):
    """Count successful draws without changing the authoring engine's files."""
    if not hasattr(renderer,'draw'): return
    draw=renderer.draw
    count=0
    last=0.
    def tracked(n,*args,**kwargs):
        nonlocal count,last
        result=draw(n,*args,**kwargs)
        if n==shot:
            count+=1
            now=time.monotonic()
            if now-last>=.2:
                try: counter.write_text(str(count),'ascii')
                except OSError: pass  # Reporting must not invalidate a good frame.
                last=now
        return result
    renderer.draw=tracked


def main(path):
    job=json.loads(path.read_text(encoding='utf8'))
    output=path.parent
    if job.get('score'):
        sys.path.insert(0,job['engine'])
        fn=load_python(job['insert'],'insert')['score']
        signal=fn(job['score'])
        if signal.shape!=(round(job['score']*48000),2):
            raise ValueError('补段配乐不符合 48 kHz 双声道长度')
        signal.astype('<f4').tofile(str(output/'insert.f32'))
        return
    ink,renderer,rows=configure(job)
    ink.setup(job.get('width',2560))
    if job.get('counter'):
        track_draw(renderer,job['render'][0],output/job['counter'])
    if job.get('stills'):
        for n,at in job['stills']:
            r=rows[n]
            first,end=renderer.frame_limits(n)
            frame=max(first,min(end-1,round((r.start+at)*30)))
            renderer.draw(n,frame)
            dst=output/f'{n:03}-{round(at*1000):05}.jpg'
            ink.state.surface.makeImageSnapshot().save(str(dst),ink.sk.kJPEG,96)
    for n in job.get('render',[]):
        if not renderer.encode(n,output,width=ink.state.w,overwrite=True):
            raise ValueError(f'未完成第 {n} 镜')
    if ink.missing_chars:
        raise ValueError('画面缺字 '+''.join(sorted(ink.missing_chars)))


if __name__=='__main__':
    try:
        main(Path(sys.argv[1]).resolve())
    except DrawingError as exc:
        sys.exit(str(exc))
