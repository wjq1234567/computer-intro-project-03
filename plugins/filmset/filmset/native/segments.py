"""Content-addressed native shot versions and the dependencies of an edit."""
import ast
import hashlib
from pathlib import Path
import re
import tempfile

from ..recording import sha
from ..render import digest
from .score_cues import read_cues
from .runtime import atomic
from .timeline import FPS,HZ,shot_code

# These are the native-1 render IDs from the original LF and CRLF installs.
# They are part of saved edition, preview and segment names. Bump this format
# only when valid frames change, not when editing the subprocess source.
RENDER_V1='6385fce0b778365dc0b8fcb6'
RENDER_V1_CRLF='9409ddf33151afd30d38e0d4'


def plan(attached=False,edits=None,*,takes=None,pauses=None):
    cut=dict(attached=bool(attached),edits=dict(edits or {}))
    # Older hashes must not change when a project has no voice edits.
    if takes:cut['takes']=dict(takes)
    if pauses:cut['pauses']=dict(pauses)
    return cut


def frames(row):
    return round(row['end']*FPS)-round(row['start']*FPS)


def changed(before,after):
    return [n for n,file in after.items() if file!=before.get(n)]


def clocks(table,base):
    """A replacement with identical timings and text needs no new pixels."""
    if not table.get('spans'):return {}
    changed={p['n'] for p in table['spans']}
    def labels(timeline):
        starts={r['n']:r['voice']['first'] for r in timeline['shots']}
        grouped={n:[] for n in changed}
        for c in timeline['cues']:
            n=c['n']
            if n not in changed:continue
            grouped[n].append((round(c['a']*HZ)-starts[n],round(c['b']*HZ)-starts[n],c['text']))
        return grouped
    old,new=labels(base),labels(table)
    return {r['n']:digest(['voice-clock-1',r.get('sync'),new[r['n']]]) for r in table['shots']
            if r['n'] in changed and (r.get('sync') or new[r['n']]!=old[r['n']])}


def validate_code(code):
    if not isinstance(code,str) or not code.strip() or len(code.encode('utf8'))>96000:
        raise ValueError('需要 96 KB 以内的原生绘图代码')
    try:
        node=ast.parse(code)
        compile(node,'方案.py','exec')
    except (SyntaxError,ValueError) as ex:
        raise ValueError(f'绘图代码语法有误，{ex}') from None
    if not any(isinstance(f,ast.FunctionDef) and f.name=='draw' and len(f.args.args)==3
               for f in node.body):
        raise ValueError('方案应提供 draw(n, p, dt) 函数')
    read_cues(node)


def math_text_lines(code):
    """Hint at math-like literal captions without running untrusted proposals."""
    suspicious=set()
    for call in ast.walk(ast.parse(code)):
        if (not isinstance(call,ast.Call) or not isinstance(call.func,ast.Name)
                or call.func.id not in ('T','hint') or len(call.args)<3):
            continue
        for node in ast.walk(call.args[2]):
            if not isinstance(node,ast.Constant) or not isinstance(node.value,str): continue
            value=node.value.strip()
            if re.search(r'[\u3400-\u9fff]',value): continue  # A sentence may mention a symbol.
            if (re.search(r'[α-ωΑ-Ω√′″²³÷∑∫±∞≈≤≥]',value)
                    or re.fullmatch(r'(?:(?:sin|cos|tan)h?|[adgpstxyzT]|d[psxy])',value)):
                suspicious.add(call.lineno)
    return sorted(suspicious)


class Segments:
    def __init__(self,runtime):
        self.rt=runtime
        self.src=runtime.src
        self.work=runtime.work
        self.clips=self.work/'segments'
        self.versions=self.work/'versions'
        self.clips.mkdir(exist_ok=True)
        self.versions.mkdir(exist_ok=True)
        self.renderer=RENDER_V1
        self._warnings={}
        self._sound={}
        self.predecessors={}
        prev=None
        for n in self.src.original:
            self.predecessors[n]=prev
            prev=n

    def match_edition(self,edit,uid):
        if digest([RENDER_V1_CRLF,self.src.identity,edit])==uid:
            self.renderer=RENDER_V1_CRLF

    def save_code(self,code):
        validate_code(code)
        key=hashlib.sha256(code.encode('utf8')).hexdigest()
        path=self.versions/(key+'.py')
        if not path.is_file(): atomic(path,code)
        self.version(key)
        return key

    def version(self,key):
        if not re.fullmatch(r'[a-f0-9]{64}',key):
            raise ValueError('无法识别方案版本号')
        file=self.versions/(key+'.py')
        if not file.is_file() or sha(file)!=key:
            raise ValueError('保存的绘图版本缺失或已被修改，请重新检查代码')
        return file

    def sound_cues(self,key):
        if key not in self._sound:
            source=self.version(key).read_text(encoding='utf8')
            self._sound[key]=read_cues(ast.parse(source)) if 'SOUND_CUES' in source else ()
        return self._sound[key]

    def math_warnings(self,key):
        if key not in self._warnings:
            try:
                self._warnings[key]=math_text_lines(self.version(key).read_text(encoding='utf8'))
            except (OSError,ValueError,SyntaxError,RecursionError):
                # An unavailable old offer shouldn't prevent opening the project.
                return []
        return self._warnings[key]

    def paths(self,edit):
        # A dissolve samples the last pose of the preceding program, not its
        # incoming fade. A change to A can affect B without invalidating C.
        versions=edit['edits']
        prev=None
        result={}
        table=self.src.timeline(edit)
        timing=clocks(table,self.src.base) if table.get('spans') else {}
        for row in table['shots']:
            n=row['n']
            current=versions.get(str(n))
            dependency=None
            if n in self.src.dissolves and prev is not None:
                prior=versions.get(str(prev))
                if prev in timing:
                    dependency=(prev,prior,timing[prev])
                elif prev!=self.predecessors.get(n) or prior:
                    dependency=(prev,prior)
            if not current and not dependency and not row['extra'] and n not in timing:
                result[n]=self.src.clips[n]
            else:
                parts=[self.renderer,self.src.identity,n,current,dependency]
                if n in timing:parts.append(timing[n])
                key=digest(parts)
                result[n]=self.clips/f'{n:03}-{key}.mp4'
            prev=n
        return result

    def active(self,edit,ids):
        return {str(n):self.version(edit['edits'][str(n)]) for n in ids if str(n) in edit['edits']}

    def ensure(self,edit,ids=None,report=lambda *args:None):
        paths=self.paths(edit)
        selected=set(paths if ids is None else ids)
        needed=[n for n,p in paths.items() if n in selected and not p.is_file()]
        if not needed: return []
        if any(paths[n]==self.src.clips.get(n) for n in needed):
            raise ValueError('源分镜文件丢失，请重新打开原生工程')
        self.src.check_inputs()
        timeline=self.src.timeline(edit)
        rows=timeline['shots']
        by_id={r['n']:r for r in rows}
        # Each encoder process draws one shot and optionally the last pose of
        # its predecessor. Don't execute other proposals merely to load a shot.
        deps={n:[n] for n in needed}
        for a,b in zip(rows,rows[1:]):
            if b['n'] in deps and b['n'] in self.src.dissolves: deps[b['n']].append(a['n'])
        versions={n:self.active(edit,scope) for n,scope in deps.items()}
        total=sum(frames(by_id[n]) for n in needed)
        done=0
        with tempfile.TemporaryDirectory(dir=self.work) as tmp:
            directory=Path(tmp)
            for i,n in enumerate(needed):
                report(7+int(54*i/len(needed)),f'原生绘制 {shot_code(self.src.all[n])} · {i+1} / {len(needed)}')
                self.rt.frame_group=(i+1,len(needed),done,total)
                try:
                    self.rt.draw(directory,timeline,versions[n],[n])
                finally:
                    self.rt.frame_group=None
                output=directory/f'{n:03}.mp4'
                vs=self.rt.info(output)['streams'][0]
                if (vs['codec_name']!='h264' or vs['width']!=2560 or vs['height']!=1440 or
                        vs['avg_frame_rate']!='30/1' or vs['pix_fmt']!='yuv420p' or
                        vs['time_base']!='1/15360' or int(vs['nb_frames'])!=frames(by_id[n])):
                    raise ValueError(f'镜头 {n} 的帧数或画幅不符合工程')
                self.rt.check()
                output.replace(paths[n])
                done+=frames(by_id[n])
        return needed
