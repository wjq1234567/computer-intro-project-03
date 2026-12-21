"""Additional TeX plates for trusted native proposals, built only in the worker."""
from pathlib import Path
import re
from tempfile import TemporaryDirectory


# Keep the input to the project's typesetter to short mathematical expressions.
# Only the project's own style file supplies TeX preamble and formatting commands.
COMMANDS=frozenset("""
frac dfrac tfrac sqrt overline underline widehat hat vec dot ddot bar
sin cos tan cot sec csc arcsin arccos arctan sinh cosh tanh exp ln log lim
alpha beta gamma delta epsilon varepsilon zeta eta theta vartheta iota kappa lambda mu
nu xi pi varpi rho varrho sigma tau upsilon phi varphi chi psi omega
Gamma Delta Theta Lambda Xi Pi Sigma Upsilon Phi Psi Omega
left right big Big bigg Bigg bigl bigr Bigl Bigr lvert rvert vert lVert rVert
cdot times div pm mp ast circ star degree infty prime partial nabla int sum prod
to mapsto implies iff rightarrow leftarrow Rightarrow Leftarrow Leftrightarrow
longrightarrow Longrightarrow Longleftrightarrow approx equiv sim neq le ge leq geq
leqslant geqslant propto in subset cup cap perp parallel cdots ldots
mathrm mathbf mathcal mathit mathbb mathop mathrel mathbin
quad qquad displaystyle textstyle scriptstyle scriptscriptstyle
ee ii dd ch shh Rea Ima ds G C R M W K Y B S A V
""".split())
TOKEN=re.compile(r"\\([a-zA-Z]+)|\\[,!;:{}| ]|[a-zA-Z0-9+\-*/=.,:;!|()<> '^_{}\[\]]")


def check_expression(tex):
    if not isinstance(tex,str) or not tex.strip() or len(tex)>320:
        raise ValueError('新增公式须为 1–320 个字符的 LaTeX 数学式')
    pos=depth=0
    while pos<len(tex):
        match=TOKEN.match(tex,pos)
        if not match or (match[1] and match[1] not in COMMANDS) or tex.startswith('^^',pos):
            raise ValueError(f'公式含未支持的命令或字符，位置 {pos+1}，请使用标准数学式')
        depth+=(match[0]=='{')-(match[0]=='}')
        if not 0<=depth<=16: raise ValueError('公式花括号不配对或嵌套过深')
        pos=match.end()
    if depth: raise ValueError('公式花括号不配对')


class MathAssets:
    def __init__(self,ink,engine):
        self.ink=ink
        self.cache=Path(engine).parent/'.build'/'filmset-tex-v1'
        self.original=getattr(ink,'texfile',None)
        self.plates={}

    def file(self,tex):
        if not self.original: raise ValueError('当前工程没有原生公式排版接口')
        return self.plates.get(tex) or self.original(tex)

    def measure(self,tex,size=64):
        """Use the same 16 pt, 10x raster scale as the skia-film/1 mathrun."""
        path=self.file(tex)
        if not path.is_file(): raise ValueError('请先在 FORMULAS 中声明公式 '+tex)
        image=self.ink.loadimg(path)
        scale=size/(16*10*72/72.27)
        return image.width()*scale,image.height()*scale

    def prepare(self,items):
        if (not isinstance(items,(tuple,list)) or len(items)>64
                or not all(isinstance(t,str) for t in items)):
            raise ValueError('FORMULAS 应是最多 64 项的公式列表')
        needed={}
        for tex in dict.fromkeys(items):
            if self.file(tex).is_file(): continue
            check_expression(tex)
            target=self.cache/(self.ink.key(tex)+'.png')
            if not target.is_file(): needed[tex]=target
            self.plates[tex]=target
        if needed:
            self._build(needed)
        if self.plates:
            # M and write use the ink module's file lookup. Only the current
            # worker can see these additions, never the original project.
            self.ink.texfile=self.file

    def _build(self,needed):
        self.cache.mkdir(exist_ok=True,parents=True)
        try:
            import typeset
            with TemporaryDirectory(dir=self.cache) as tmp:
                stage=Path(tmp)
                old=typeset.BUILD,typeset.expressions,typeset.texfile
                try:
                    typeset.BUILD=stage
                    typeset.expressions=set(needed)
                    typeset.texfile=lambda tex: stage/needed[tex].name
                    typeset.build_tex()
                finally:
                    typeset.BUILD,typeset.expressions,typeset.texfile=old
                for target in needed.values():
                    (stage/target.name).replace(target)
        except (ImportError,FileNotFoundError,AttributeError) as exc:
            raise ValueError('新公式需要原工程的 typeset.py、本机 pdfLaTeX 和 PyMuPDF，请检查渲染环境') from exc
        except RuntimeError as exc:
            raise ValueError('新公式排版失败，请检查 FORMULAS 中的 LaTeX 数学式。'+str(exc)[-180:]) from exc
