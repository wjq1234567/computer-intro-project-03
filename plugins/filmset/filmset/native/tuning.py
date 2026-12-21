"""Bounded edits to literal drawing arguments of an already reviewed module.

Never interpret a patch as Python. A new program takes the normal source
review path, even when the reviewer asks for a second pass.
"""
import ast
import math

from .segments import validate_code


_DRAW={'M':3,'T':3,'hint':5,'title':3,'box':None,'dot':None}
_LABELS={
    'sin θ':r'\sin\theta','cos θ':r'\cos\theta','tan θ':r'\tan\theta',
    'θ':r'\theta','ρ':r'\rho','÷':r'\div','ap′':"ap'",
    '1 + p²':'1+p^2','1+p²':'1+p^2','√(1+p²)':r'\sqrt{1+p^2}',
    **{x:x for x in ('a','s','p','x','y','T','g','dp','ds','dx','dy')},
}


def _number(args,i):
    if i is not None and i<len(args) and isinstance(args[i],ast.Constant):
        v=args[i].value
        if type(v) in (int,float) and 0<=v<=4096 and math.isfinite(v): return v


def _labels(call):
    if call.func.id!='T' or call.keywords or not 4<=len(call.args)<=7: return []
    if len(call.args)==7 and not isinstance(call.args[6],ast.Constant): return []
    label=call.args[2]
    items=[label.body,label.orelse] if isinstance(label,ast.IfExp) else [label]
    if all(isinstance(it,ast.Constant) and isinstance(it.value,str) and it.value in _LABELS
           for it in items):
        return items
    return []


def _controls(tree):
    # Only stand-alone API calls. Avoid names rebound by a local helper.
    shadow={n.id for n in ast.walk(tree) if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Store)}
    shadow.update(n.name for n in ast.walk(tree)
                  if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef,ast.ExceptHandler)))
    shadow.update(n.name for n in ast.walk(tree) if isinstance(n,(ast.MatchAs,ast.MatchStar)))
    shadow.update(n.arg for n in ast.walk(tree) if isinstance(n,ast.arg))
    shadow.update(n.asname or n.name for n in ast.walk(tree) if isinstance(n,ast.alias))
    if '*' in shadow: return {}
    calls=sorted((n.value for n in ast.walk(tree) if isinstance(n,ast.Expr)
                  and isinstance(n.value,ast.Call) and isinstance(n.value.func,ast.Name)),
                 key=lambda c:(c.lineno,c.col_offset))
    result={}
    for call in calls:
        name=call.func.id
        if name not in _DRAW or name in shadow or any(isinstance(a,ast.Starred) for a in call.args):
            continue
        attrs={k:_number(call.args,i) for k,i in (('x',0),('y',1),('size',_DRAW[name]))}
        attrs['math']='M' not in shadow and bool(_labels(call))
        if not attrs['math'] and all(attrs[k] is None for k in ('x','y','size')): continue
        ident=len(result)+1
        result[ident]=(call,dict(id=ident,line=call.lineno,kind=name,**attrs))
    return result


def controls(source):
    return [info for call,info in _controls(ast.parse(source)).values()]


def apply(source,patches):
    if not isinstance(patches,list) or not 1<=len(patches)<=12:
        raise ValueError('每次可调整 1–12 个已有绘图项')
    tree=ast.parse(source)
    catalog=_controls(tree)
    buf=source.encode('utf8')
    starts=[0]
    for line in buf.split(b'\n'): starts.append(starts[-1]+len(line)+1)
    edits=[]
    formulas=set()
    for patch in patches:
        if (not isinstance(patch,dict) or set(patch)!={'id','dx','dy','ds','math'}
                or type(patch['id'])!=int or patch['id'] not in catalog
                or type(patch['math'])!=bool):
            raise ValueError('修正引用了未知或重复的绘图项')
        call,info=catalog.pop(patch['id'])
        if not any(patch[k] for k in ('dx','dy','ds','math')):
            raise ValueError('修正未改变绘图参数')
        for field,key,index,limit,lo,hi in (
                ('dx','x',0,240,0,1920),('dy','y',1,160,0,930),
                ('ds','size',_DRAW[info['kind']],20,12,160)):
            delta=patch[field]
            if type(delta)!=int or abs(delta)>limit:
                raise ValueError('自动调整幅度超出限制，请手动核对方案')
            if delta:
                if info[key] is None or not lo<=info[key]+delta<=hi:
                    raise ValueError('不能自动修改动态参数或将绘图项移出画面')
                call.args[index].value+=delta
        if patch['math']:
            if not info['math']: raise ValueError('此标签需要人工检查排版代码')
            for value in _labels(call):
                value.value=_LABELS[value.value]
                formulas.add(value.value)
            call.func.id='M'
            call.args=call.args[:6]
        edits.append((starts[call.lineno-1]+call.col_offset,
                      starts[call.end_lineno-1]+call.end_col_offset,ast.unparse(call).encode('utf8')))
    for start,end,replacement in sorted(edits,reverse=True):
        buf=buf[:start]+replacement+buf[end:]
    result=buf.decode('utf8')
    if formulas:
        prefix='*FORMULAS, ' if any(isinstance(n,ast.Name) and n.id=='FORMULAS'
                                    and isinstance(n.ctx,ast.Store) for n in ast.walk(tree)) else ''
        extension='\nFORMULAS = ('+prefix+', '.join(map(repr,sorted(formulas)))+',)\n'
        result+=extension
        tree.body.extend(ast.parse(extension).body)
    validate_code(result)
    # The splice offsets refer to UTF-8 bytes. Reject any unintended change
    # in syntax, including a change outside the edited drawing expression.
    if ast.dump(ast.parse(result))!=ast.dump(tree):
        raise ValueError('无法精确替换绘图参数，已停止自动修正')
    return result
