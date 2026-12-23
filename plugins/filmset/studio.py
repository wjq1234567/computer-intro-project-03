"""Local entry point for Film Set. No DSH or web framework required."""
import argparse
import io
import json
import os
from pathlib import Path
import re
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit,quote

from filmset import updates
if __name__=='__main__':
    updates.delegate('studio.py')

from filmset.project import Project,Conflict,validate
from filmset import approval,art,books,motion,palette,rework,wardrobe,recording,narrated
from filmset.render import ROOT,srt,digest,frame_at,ticks
from filmset.native import editing, handoff, mixing, pauses, takes, retime
from filmset.native.project import NativeProject
from filmset.native.timeline import Source as NativeSource
from filmset.tools import workspace

class StudioServer(ThreadingHTTPServer):
    # Loading all editor modules while thumbnails are still rendering can exceed
    # the default backlog of five simultaneous connections on Windows.
    request_queue_size=64

    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.updater=updates.Manager()

    def service_actions(self):
        project=getattr(self,'project',None)
        if isinstance(project,NativeProject):
            project.collect_chat()


class Studio(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def local(self):
        port=self.server.server_port
        hosts=[f'127.0.0.1:{port}',f'localhost:{port}']
        return self.headers.get('Host') in hosts and self.headers.get('Origin') in [None,*['http://'+host for host in hosts]]

    def reject_post(self,code):
        # Windows may reset a loopback connection if a small POST is still in
        # flight at close. Refuse first, then discard a bounded body without
        # parsing it or waiting for a large upload to finish.
        try:
            self.send_error(code)
            remaining=int(self.headers.get('Content-Length','0'))
            if not 0 < remaining <= 65536: return
            self.connection.settimeout(0.1)
            for _ in range(4):
                chunk=self.rfile.read1(remaining)
                remaining-=len(chunk)
                if not chunk or not remaining: break
        except (OSError,ValueError):
            pass

    def headers_for(self,code,length,mime,extra=None):
        self.send_response(code)
        self.send_header('Content-Type',mime)
        self.send_header('Content-Length',str(length))
        self.send_header('Cache-Control','private, max-age=86400, immutable' if mime=='image/png' else 'no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Security-Policy',"default-src 'self'; img-src 'self' blob:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'")
        for key,value in (extra or {}).items(): self.send_header(key,value)
        self.end_headers()

    def send(self,obj,code=200,mime='application/json; charset=utf-8',filename=None):
        body=obj if isinstance(obj,bytes) else json.dumps(obj,ensure_ascii=False).encode()
        extra={'Content-Disposition':"attachment; filename*=UTF-8''"+quote(filename)} if filename else {}
        self.headers_for(code,len(body),mime,extra)
        if self.command!='HEAD': self.wfile.write(body)

    def file(self,path,mime,download=None):
        if not path.is_file(): return self.send_error(404)
        size=path.stat().st_size
        more={'Accept-Ranges':'bytes'}
        if download: more['Content-Disposition']="attachment; filename*=UTF-8''"+quote(download)
        start,end,status=0,size-1,200
        header=self.headers.get('Range')
        if header:
            m=re.fullmatch(r'bytes=(\d*)-(\d*)',header)
            if m:
                a,b=m.groups()
                if a: start=int(a)
                elif b: start=max(0,size-int(b))
                if a and b: end=min(end,int(b))
            if not m or start>end or (not a and not b):
                return self.headers_for(416,0,mime,{'Content-Range':f'bytes */{size}'})
            more['Content-Range']=f'bytes {start}-{end}/{size}'
            status=206
        remaining=end-start+1
        self.headers_for(status,remaining,mime,more)
        if self.command=='HEAD': return
        with path.open('rb') as f:
            f.seek(start)
            while remaining>0:
                buf=f.read(min(remaining,1024*256))
                if not buf: break
                self.wfile.write(buf)
                remaining-=len(buf)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        try:
            path=urlsplit(self.path).path
            if path in ('/api/version','/updates.js','/updates.css'):
                if not self.local():return self.send_error(403)
                if path=='/api/version':return self.send(self.server.updater.status())
                mime='text/javascript' if path.endswith('.js') else 'text/css'
                return self.file(ROOT/'web'/path[1:],mime+'; charset=utf-8')
            self.read()
        except (ConnectionError,TimeoutError):
            pass  # Video scrubbing often aborts an outstanding range request.
        except (OSError,ValueError):
            self.send_error(404)

    def resolve(self):
        path=urlsplit(self.path).path
        match=re.fullmatch(r'/p/([a-f0-9]{32})(/.*)',path)
        if match:
            return match[2],self.server.books.open(match[1])
        return path,self.server.project

    def read(self):
        if not self.local(): return self.send_error(403)
        route,p=self.resolve()
        if isinstance(p,recording.Recording):
            if route=='/script.srt':
                with p.lock: content=narrated.srt(p.shots())
                return self.send(content.encode('utf-8-sig'),200,'text/plain; charset=utf-8',p.title+'.srt')
            if route=='/materials.zip': return self.file(p.package(),'application/zip',p.title+'素材.zip')
            if route=='/track.m4a': return self.file(p.audio(),'audio/mp4','旁白音频.m4a')
            m=re.fullmatch(r'/takes/(base|insert|joined)\.(wav|json)',route)
            if m and m[1] in p.takes:
                if m[2]=='json': return self.send(p.takes[m[1]])
                return self.file(p.work/(m[1]+'.wav'),'audio/wav')
        if route=='/api/story/home': return self.send(self.server.books.home(p))
        if route=='/api/state': return self.send(p.state())
        if route=='/api/codex': return self.send(rework.status())
        if route=='/api/progress':
            with p.lock: job=p.job.copy()
            return self.send(job)
        if route.startswith('/api/history/'):
            uid=route.split('/')[-1]
            with p.lock: history=p.history.get(uid,[])[:]
            return self.send(history)
        if route=='/script.srt':
            return self.send(srt(p.shots(),'full').encode('utf-8-sig'),200,'text/plain; charset=utf-8',p.title+'.srt')
        if route=='/storyboard.jsonl':
            output=p.export()
            return self.send(output.encode(),200,'application/x-ndjson',p.title+'.jsonl')
        if route=='/release.mp4':
            state=p.state()
            if not state['released']: return self.send({'error':'当前版本尚未放行'},409)
            return self.file(p.work/'render'/state['full']['name'],'video/mp4',p.title+'.mp4')
        if re.fullmatch(r'/frames/[a-f0-9]{24}\.png',route):
            return self.file(p.work/route[1:],'image/png')
        if re.fullmatch(r'/render/[A-Za-z0-9_-]{1,48}-[a-f0-9]{24}\.mp4',route):
            return self.file(p.work/route[1:],'video/mp4')
        if route in ('/','/app.js','/style.css','/rework.js','/rework.css','/motion.js','/motion.css','/story.js','/story.css','/recording.js','/recording.css','/logo.svg'):
            name=route[1:] or 'index.html'
            return self.file(ROOT/'web'/name,{'.html':'text/html','.js':'text/javascript','.css':'text/css','.svg':'image/svg+xml'}[Path(name).suffix]+'; charset=utf-8')
        return self.send_error(404)

    def preview_frame(self,data,p):
        # Unsaved edits and unadopted proposals never create files or change the review state.
        shot=validate(data.get('shot'),recorded=p.recorded)
        shot['tones']=palette.overrides(data.get('tones',p.tones))
        style=data.get('style',p.style)
        t=data.get('t')
        if style not in art.STYLES or type(t) not in (float,int) or not 0<=t<=1:
            raise ValueError('预览时间或风格无效')
        if shot['scene']=='custom' and shot['effect']=='animate':
            im=motion.pose(shot,style,t,draft=True)
        else:
            im=frame_at(shot,style,round(t*(ticks(shot)-1)))
        if data.get('captions') is True:
            if isinstance(p,recording.Recording):
                cues=narrated.captions(dict(shot,cues=p.cues.get(data['shot'].get('unitId'),[])))
                frame=round(t*(ticks(shot)-1))
                for c in cues:
                    if c['start']<=frame<c['end']: art.subtitle(im,narrated.display(c['text'].strip()))
            else: art.subtitle(im,shot['spoken'])
        output=io.BytesIO()
        im.save(output,'JPEG',quality=90,subsampling=0)
        self.send(output.getvalue(),200,'image/jpeg')

    def update_action(self):
        if self.path not in ('/api/check-update','/api/install-update'):return False
        updater=self.server.updater
        if (not self.local() or self.headers.get_content_type()!='application/json'
                or self.headers.get('X-Filmset-Update')!=updater.token):
            self.reject_post(403)
            return True
        try:
            size=int(self.headers.get('Content-Length','0'))
            if not 0<size<=2048:raise ValueError('更新请求大小异常')
            payload=json.loads(self.rfile.read(size))
            if not isinstance(payload,dict):raise ValueError('更新请求格式异常')
            if self.path=='/api/check-update':
                result=updater.check()
            else:
                project=self.server.project
                if (getattr(project,'job',{}).get('phase')=='running'
                        or getattr(getattr(project,'chat',None),'active',False)):
                    raise Conflict('当前还有任务进行中，请完成后再更新')
                if payload.get('confirmed') is not True:
                    raise ValueError('请确认更新到所选版本')
                result=updater.install(payload.get('version'),payload.get('sha256'))
            self.send(result)
        except (ConnectionError,TimeoutError):
            pass
        except (ValueError,TypeError,RecursionError) as exc:
            self.send({'error':str(exc)},409 if isinstance(exc,Conflict) else 400)
        except OSError:
            self.send({'error':'无法保存新版，请检查用户目录的空间和写入权限'},400)
        return True

    def do_POST(self):
        if self.update_action():return
        if not self.local() or self.headers.get_content_type()!='application/json': return self.reject_post(403)
        try:
            route,p=self.resolve()
            size=int(self.headers.get('Content-Length','0'))
            limit=rework.MAX_ANSWER if route=='/api/import' else 196608
            if not 0<size<=limit: raise ValueError('请求大小异常')
            data=json.loads(self.rfile.read(size))
            if not isinstance(data,dict) or not route.startswith('/api/'): raise ValueError('请求格式异常')
            if route=='/api/pose': return self.preview_frame(data,p)
            if route.startswith('/api/story/'): return self.send(self.server.books.dispatch(route[11:],data))
            self.send(p.change(route[5:],data))
        except (ConnectionError,TimeoutError):
            pass
        except (ValueError,TypeError,OSError,RecursionError) as exc:
            self.send({'error':str(exc)},409 if isinstance(exc,Conflict) else 400)

class ApprovalStudio(Studio):
    """Static shot and character editing. No timeline renderer or release routes."""
    def read(self):
        if not self.local(): return self.send_error(403)
        path=urlsplit(self.path).path
        project=self.server.project
        if path=='/api/state': return self.send(project.state)
        if path=='/api/wardrobe': return self.send(project.wardrobe.catalog(project.state))
        match=re.fullmatch(r'/wardrobe/([a-f0-9]{24})\.png',path)
        if match: return self.send(project.wardrobe.thumbnail(match[1]),200,'image/png')
        if path=='/plan.json': return self.send(project.state,filename='分镜与角色方案.json')
        if path=='/plan.md':
            return self.send(approval.markdown(project.state).encode(),200,'text/markdown; charset=utf-8','分镜稿.md')
        match=re.fullmatch(r'/source/([0-9]{1,7})\.jpg',path)
        if match: return self.file(project.still(int(match[1])),'image/jpeg')
        if path in ('/','/approval.js','/wardrobe.js','/sketch.js','/style.css','/approval.css','/wardrobe.css','/logo.svg'):
            name=path[1:] or 'approval.html'
            mime={'.html':'text/html','.js':'text/javascript','.css':'text/css','.svg':'image/svg+xml'}
            return self.file(ROOT/'web'/name,mime[Path(name).suffix]+'; charset=utf-8')
        self.send_error(404)

    def do_POST(self):
        if self.update_action():return
        if not self.local() or self.headers.get_content_type()!='application/json': return self.reject_post(403)
        route=re.fullmatch(r'/api/wardrobe/(upload|generate|poll|cancel)',self.path)
        try:
            if not route and self.path!='/api/review': return self.reject_post(404)
            size=int(self.headers.get('Content-Length','0'))
            limit=wardrobe.MAX_BODY if route and route[1]=='upload' else 65536
            if not 0<size<=limit: raise ValueError('请上传 8 MB 以内的图片。' if route else '请求大小异常')
            data=json.loads(self.rfile.read(size))
            if not isinstance(data,dict): raise ValueError('请求格式异常')
            if route: return self.send(self.server.project.wardrobe.dispatch(route[1],data))
            self.send(self.server.project.change(data))
        except (ConnectionError,TimeoutError):
            pass
        except (TypeError,ValueError,OSError,RecursionError) as exc:
            self.send({'error':str(exc)},409 if isinstance(exc,Conflict) else 400)


class NativeStudio(Studio):
    """Allowlist media by registered version or server-created proof name."""

    def read(self):
        if not self.local(): return self.send_error(403)
        route=urlsplit(self.path).path
        project=self.server.project
        media=project.media
        if route=='/': route='/native.html'
        if route in ('/native.js','/native-checks.js','/native-reprocess.js','/native-dubbing.js','/native-voice.js',
                     '/native-repair.js','/native-depop.js','/native-levels.js','/native-balance.js','/native-pauses.js',
                     '/native-chat.js','/native-mix.js','/native-mix.css','/native.css','/native.html','/logo.svg'):
            mime={'.html':'text/html','.css':'text/css','.js':'text/javascript','.svg':'image/svg+xml'}
            path=ROOT/'web'/route[1:]
            return self.file(path,mime[path.suffix]+'; charset=utf-8')
        if route=='/api/state': return self.send(project.state())
        mix=re.fullmatch(r'/mix/([a-f0-9]{24})/([a-zA-Z0-9.-]{1,48})',route)
        if mix:
            if mix[2]=='grid.json':return self.send(mixing.playback_grid(media,mix[1]))
            return self.file(*mixing.file_for(media,mix[1],mix[2]))
        if route=='/api/chat':
            with project.lock: chat=project.chat.view()
            return self.send(chat)
        if route=='/api/progress':
            with project.lock: job=project.job.copy()
            return self.send(job)
        if route=='/insert.wav' and project.src.extra:
            return self.file(media.audio.listen,'audio/wav')
        take=re.fullmatch(r'/take/([a-f0-9]{64})\.wav',route)
        if take and project.src.dubbing:
            return self.file(takes.recording(media.audio,take[1],verify=True),'audio/wav')
        gap=re.fullmatch(r'/dubbing/pause/([0-9]{1,5})/(?:([0-9]{1,6})/)?(-?[0-9]{1,5})\.wav',route)
        if gap and project.src.dubbing:
            k=int(gap[2]) if gap[2] else None
            return self.send(pauses.listen(media.audio,int(gap[1]),int(gap[3]),k),mime='audio/wav')
        original=re.fullmatch(r'/dubbing/original/([0-9]{1,5})/([0-9]{1,6})\.wav',route)
        if original and project.src.dubbing:
            n,k=map(int,original.groups())
            if n not in project.src.original: return self.send_error(404)
            return self.file(media.audio.clip(n,'voice',k),'audio/wav')
        clip=re.fullmatch(r'/dubbing/(voice|score|mix)/([0-9]{1,5})(?:/([0-9]{1,6}))?\.wav',route)
        if clip and project.src.dubbing:
            n=int(clip[2])
            if n not in project.src.original: return self.send_error(404)
            track=clip[1]
            if track=='score' and project.src.score not in project.src.hashes: return self.send_error(404)
            line=int(clip[3]) if clip[3] is not None else None
            with project.lock: edit=project.current
            edited=None
            if track=='voice' and retime.voice_key(edit):
                edited=media.voice(edit)
            elif (edit['edits'] or retime.voice_key(edit)) and track!='voice':
                stem,mix=media.sound(edit,cached_only=True)
                edited=stem if track=='score' else mix
            path=media.audio.clip(n,track,line,edited=edited,timeline=project.src.timeline(edit))
            return self.file(path,'audio/wav')
        m=re.fullmatch(r'/check-image/([a-f0-9]{32})/([0-2])/([0-8])\.png',route)
        if m:
            return self.file(project.check_image(m[1],int(m[2]),int(m[3])),'image/png')
        m=re.fullmatch(r'/note-image/([a-f0-9]{32})/(frame|reference)\.png',route)
        if m:
            with project.lock:
                note=editing.find_note(project.data,m[1])
                image=handoff.attachment(media,note,m[2])
            return self.file(image,'image/png')
        m=re.fullmatch(r'/api/code/([a-f0-9]{32})/([a-f0-9]{32})',route)
        if m: return self.send(project.code(m[1],m[2]))
        m=re.fullmatch(r'/chat-film/([a-f0-9]{32})/([a-f0-9]{32})\.mp4',route)
        if m:
            with project.lock:
                note=editing.find_note(project.data,m[1])
                offer=editing.candidate(note,m[2])
                path=project.chat.preview(note,offer)
            return self.file(path,'video/mp4') if path else self.send_error(404)
        m=re.fullmatch(r'/proof/([a-f0-9]{24})/([0-9]{1,5})\.jpg',route)
        if m:
            with project.lock: edit=editing.entry(project.data,m[1])['plan']
            i=int(m[2])
            if i>=len(project.src.proofs): return self.send_error(404)
            proof=project.src.proofs[i]
            at=proof['at']
            if retime.voice_key(edit):
                at=retime.mapped({r['n']:r for r in project.src.timeline(edit)['shots']},proof['n'],at)
            with project.thumbnails: path=media.proof(edit,proof['n'],at)
            return self.file(path,'image/jpeg')
        m=re.fullmatch(r'/preview/([a-f0-9]{24}-[0-9]{3,5}-[0-9]{3,5}\.mp4)',route)
        if m: return self.file(media.previews/m[1],'video/mp4')
        m=re.fullmatch(r'/(movie|export)/([a-f0-9]{24})\.(mp4|csv|srt|tsv|json|verified\.json|m4a|flac)',route)
        if m:
            with project.lock: item=editing.entry(project.data,m[2])
            ext=m[3]
            filename=f"{project.src.title}-{item['shots']}镜-{m[2][:6]}.{ext}"
            if ext=='mp4':
                return self.file(media.master(item['plan']),'video/mp4',filename if m[1]=='export' else None)
            if m[1]!='export': return self.send_error(404)
            if ext in ('m4a','flac'):
                if not (project.src.extra or project.src.dubbing): return self.send_error(404)
                if ext=='m4a':
                    path=media.voice(item['plan'])
                    return self.file(path,'audio/mp4','旁白-'+filename)
                path,_=media.sound(item['plan'],cached_only=True)
                if not path.is_file(): return self.send_error(404)
                return self.file(path,'audio/flac','配乐与拟音-'+filename)
            return self.file(media.render/(m[2]+'.'+ext),'application/octet-stream',filename)
        return self.send_error(404)

    def do_POST(self):
        if self.update_action():return
        project=self.server.project
        upload=self.path in ('/api/voice-upload','/api/music-upload')
        mime='application/octet-stream' if upload else 'application/json'
        if (not self.local() or self.headers.get_content_type()!=mime
                or self.headers.get('X-Filmset')!=project.nonce):
            return self.reject_post(403)
        try:
            route=re.fullmatch(r'/api/([a-z-]{1,24})',self.path)
            if not route: return self.reject_post(404)
            size=int(self.headers.get('Content-Length','0'))
            if self.path=='/api/music-upload':
                return self.send(project.upload_music(self.rfile,size,self.headers.get('X-Music-Name',''),
                    int(self.headers.get('X-Filmset-Rev','-1')),self.headers.get('X-Filmset-Cut')))
            if upload:
                if not project.src.dubbing:raise ValueError('此工程没有独立的按镜配音')
                if not 0<size<=takes.MAX_BYTES:raise ValueError('请选择 64 MB 以内的录音')
                with project.voice_upload:
                    data=self.rfile.read(size)
                    if len(data)!=size:raise ValueError('录音未上传完整')
                    return self.send(takes.ingest(project.media.audio,data))
            limit=wardrobe.MAX_BODY+16384 if route[1] in ('note','followup') else 16384
            if route[1] in ('voice-balance','voice-pauses') and project.src.dubbing:
                limit+=160*len(project.src.base['cues'])
            if not 0<size<=limit: raise ValueError('请求大小异常')
            payload=json.loads(self.rfile.read(size))
            if not isinstance(payload,dict): raise ValueError('请求格式异常')
            if route[1]=='shutdown':
                with project.lock:
                    if project.job['phase']=='running': raise Conflict('请先等待任务完成或停止任务')
                    if payload.get('rev')!=project.data['rev'] or payload.get('confirmed') is not True:
                        raise Conflict('请刷新后确认要关闭此原生工作台')
                    self.send({'closed':True})
                    self.server.shutdown()
                    return
            self.send(project.change(route[1],payload))
        except (ConnectionError,TimeoutError):
            pass
        except (KeyError,TypeError,ValueError,OSError,RecursionError) as exc:
            self.send({'error':str(exc)},409 if isinstance(exc,Conflict) else 400)


def serve(project,port,launch,lock):
    review=isinstance(project,approval.Approval)
    native=isinstance(project,NativeProject)
    handler=NativeStudio if native else ApprovalStudio if review else Studio
    with StudioServer(('127.0.0.1',port),handler) as server:
        server.project=project
        if handler is Studio: server.books=books.Books(project)
        url='http://127.0.0.1:'+str(server.server_port)
        lock.seek(1)
        lock.truncate()
        lock.write(str(server.server_port).encode())
        lock.flush()
        print(f'片场  {url}   按 Ctrl+C 停止',flush=True)
        if handler is Studio and project.state()['missing']: project.start('frames')
        if launch: webbrowser.open(url+('#audio' if isinstance(project,recording.Recording) else '#story' if hasattr(project,'draft') else ''))
        try: server.serve_forever()
        except KeyboardInterrupt: pass
        finally:
            if review: project.wardrobe.close()
            elif native: project.close()
            else: server.books.close()

def load_exercise(project):
    """Replay the recorded two-note example locally, without calling a model."""
    if project.rev: return
    uid='trial-01'
    items=json.loads((ROOT/'demo/练习回执.json').read_text(encoding='utf8'))
    for item in items:
        state=project.change('review',dict(action='add',unitId=uid,text=item.pop('text'),rev=project.rev))
        item['id']=state['comments'][-1]['id']
    task=rework.assignment(project,list(project.reviews))
    groups=project.stage(task,dict(ticket=task['ticket'],items=items))
    project.record('proposal',id='exercise',source='Codex · 练习回放',groups=groups)

def run(work,args,lock):
    # Keep a single writer even when the launcher is double-clicked twice.
    screenplay=args.script and args.script.suffix.lower() in ('.txt','.md')
    try:
        if os.name=='nt':
            import msvcrt
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except OSError:
        lock.seek(1)
        port=lock.read(5)
        if not args.build and not args.narration and port.isdigit():
            url='http://127.0.0.1:'+port.decode()+('#audio' if args.recording else '#story' if screenplay else '')
            print('该工程已在运行  '+url,flush=True)
            if args.open: webbrowser.open(url)
            return
        sys.exit('工作台正在使用该项目，请先关闭原服务。')
    if getattr(args,'native',None):
        p=NativeProject(work,args.native)
        if args.build:
            if args.build=='frames':
                for row in p.src.proofs: print(p.media.proof(p.current,row['n'],row['at']))
            elif args.build=='preview':
                if p.src.extra:
                    for edit in editing.splice_plans(p.src,p.current,p.data.get('savedInsert')):
                        print(p.media.preview(edit,p.src.after,p.src.next_id))
                else:
                    first=p.src.base['shots'][0]['n']
                    print(p.media.preview(p.current,first,first))
            else:
                print(p.media.verify(p.current))
                print(p.media.master(p.current))
            return
        return serve(p,args.port,args.open,lock)
    if args.review:
        p=approval.Approval(work,*args.review)
        p.prepare()
        return serve(p,args.port,args.open,lock)
    if args.recording:
        p=recording.Recording(work,*args.recording)
    elif screenplay:
        p=books.from_text(work,args.script)
    else:
        p=Project(work,args.script)
    if args.script and args.script.resolve()==ROOT/'demo/返工练习.jsonl':
        load_exercise(p)
    if not args.recording:
        from filmset import narration
        if args.narration:
            p.voice_table=narration.import_folder(p.work,args.narration,p.shots())
        shots=p.voiced(p.shots())
        if args.build=='narration':
            print(narration.sheet(p.work,shots))
            return
        info=p.voice_info(shots)
        if not info['ready'] and not args.silent and args.build!='frames':
            ids='、'.join(info['missing'])
            if args.narration and args.build:
                raise ValueError('逐镜配音尚未补齐，已保留导入的录音。仍缺 '+ids)
            print('待配音 · 当前预览和导出无旁白。缺少录音的镜头 '+ids,flush=True)
        elif args.narration and not p.settings['voice'] and not args.silent:
            if args.build in ('preview','full'):
                p.settings=dict(p.settings,voice=True)
                print('本次导出使用新导入的配音，已保存的静音设置不变。',flush=True)
            else:
                print('已导入配音。已保存的设置中关闭了旁白，可在视频设置中开启。',flush=True)
    if not args.build:
        serve(p,args.port,args.open,lock)
        return
    if args.silent:
        # One-off export only. Do not change the saved narration settings.
        p.settings = dict(p.settings, voice=False)
    p.start(args.build)
    while p.worker.is_alive():
        p.worker.join(5)
        print(p.job['percent'],p.job['message'],flush=True)
    if p.job['phase']!='done': sys.exit(1)
    if args.build!='frames': print(p.work/'render'/p.state()[args.build]['name'])

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--port',type=int,default=8765)
    parser.add_argument('--open',action='store_true')
    parser.add_argument('--workspace',type=Path,help='工作区根目录，默认为当前项目下的 .filmset')
    parser.add_argument('--silent',action='store_true',help='仅本次普通分镜导出不合成旁白')
    parser.add_argument('--script',type=Path,help='导入剧本、分镜 JSONL、录音项目 .film.json、原生工程 .native.json 或制作工程目录、静态确认稿 .review.json 或其配套 MP4')
    parser.add_argument('--build',choices=['frames','preview','full','narration'])
    parser.add_argument('--demo',choices=['native','chain'],help='打开内置原生示例')
    parser.add_argument('--narration',type=Path,help='按镜号导入独立配音文件')
    args=parser.parse_args()
    try: work=workspace(args.workspace)
    except ValueError as err: parser.error(str(err))
    if not 0<=args.port<=65535: parser.error('端口必须在 0 到 65535 之间')
    if args.demo:
        if args.script: parser.error('示例与已有项目请只选一项。')
        if args.silent: parser.error('原生练习保留独立音轨，请去掉 --silent。')
        if args.narration or args.build=='narration':
            parser.error('原生练习请使用配音台导入或录制旁白。')
        from filmset.native.practice import prepare
        args.script=prepare(work,args.demo)
        work=args.script.parent/'workspace'
    if args.script and not args.script.exists(): parser.error(f'没有找到输入文件 {args.script}')
    if args.narration or args.build=='narration':
        if args.script and (args.script.is_dir() or args.script.suffix.lower() not in ('.jsonl','.md','.txt')):
            parser.error('逐镜配音清单和导入仅用于普通剧本和分镜。')
        if args.narration and not args.narration.is_dir():
            parser.error('请指定含逐镜配音文件的目录。')
    if args.silent and (args.build not in ('preview','full') or
            (args.script and args.script.suffix.lower() not in ('.jsonl','.md','.txt'))):
        parser.error('--silent 仅用于普通剧本和分镜的预览或成片，不会静音录音工程')
    args.review=None
    args.recording=None
    args.native=None
    if args.script and (args.script.is_dir() or args.script.name=='时间线.json' or
                        args.script.name.lower().endswith('.native.json')):
        try: args.native=NativeSource(args.script)
        except (OSError,ValueError,KeyError,TypeError,AttributeError,SyntaxError) as err:
            parser.error('无法读取原生工程，'+str(err))
        work=work/'native'/args.native.identity
    elif args.script and args.script.name.lower().endswith('.film.json'):
        try: args.recording=recording.load(args.script)
        except (OSError,ValueError) as err: parser.error(str(err))
        work=work/'recordings'/args.recording[2]
    elif args.script and args.script.name.lower().endswith(('.review.json','.mp4')):
        if args.build: parser.error('静态确认稿不支持合成或生成视频。')
        try:
            args.review=approval.load_plan(args.script)
        except (OSError,ValueError,TypeError,KeyError) as err:
            parser.error(str(err))
        work=work/'reviews'/digest(args.review[0])
    elif args.script:
        ext=args.script.suffix.lower()
        if ext not in ('.jsonl','.txt','.md'): parser.error('请输入 .txt、.md 剧本或 .jsonl 分镜文件')
        name=args.script.stem if ext=='.jsonl' else args.script.name
        work=work/'projects'/digest([name,args.script.read_text(encoding='utf-8-sig')])
    work.mkdir(parents=True,exist_ok=True)
    with (work/'.lock').open('a+b',buffering=0) as lock:
        lock.seek(0)
        run(work,args,lock)

if __name__=='__main__':
    try: main()
    except (OSError, ValueError, RuntimeError, KeyError) as exc: sys.exit(f'片场无法完成此操作，{exc}')
