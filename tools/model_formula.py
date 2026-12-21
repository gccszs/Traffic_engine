"""Parse a small numerical subset of Python. Source is never imported or executed."""
import ast
import math
import operator


# Keep variable indices in sync with the native calls in Veh.cpp.
INPUTS = {
    'following': ('speed', 'gap', 'leader_speed', 'limit'),
    'lane_change': ('gain', 'old_gain', 'rear_gain', 'gap', 'rear_gap', 'speed', 'urgency'),
    'signal': ('phase', 'green', 'approaches', 'cross_id', 'step', 'queue'),
}
OPERATORS = {ast.Add: '+', ast.Sub: '-', ast.Mult: '*', ast.Div: '/', ast.Lt: '<',
             ast.LtE: '<=', ast.Gt: '>', ast.GtE: '>=', ast.Eq: '==', ast.NotEq: '!='}
FUNCTIONS = {'+': operator.add, '-': operator.sub, '*': operator.mul, '/': operator.truediv,
             '<': operator.lt, '<=': operator.le, '>': operator.gt, '>=': operator.ge,
             '==': operator.eq, '!=': operator.ne, 'abs': abs, 'min': min, 'max': max}


def number(value):
    if type(value) not in (int, float) or not -1e8 <= value <= 1e8:
        raise ValueError('参数和常数必须是绝对值不超过 1 亿的有限数字。')
    return float(value)


def compile_formula(kind, source):
    if not isinstance(kind, str) or kind not in INPUTS:
        raise ValueError('请选择信号策略、跟驰模型或换道模型。')
    if not isinstance(source, str) or len(source.encode('utf-8')) > 4096:
        raise ValueError('公式文件不能超过 4 KB。')
    try:
        module = ast.parse(source.lstrip('\ufeff'))
    except (SyntaxError, RecursionError, ValueError) as exc:
        raise ValueError('Python 公式语法错误，请对照示例检查。') from exc
    args = INPUTS[kind]
    if not module.body or not isinstance(module.body[-1], ast.FunctionDef):
        raise ValueError(f'文件最后需要定义函数 {kind}。')
    fn = module.body[-1]
    a = fn.args
    if (fn.name != kind or tuple(p.arg for p in a.args) != args or a.posonlyargs or a.vararg
            or a.kwarg or a.kwonlyargs or a.defaults or any(p.annotation for p in a.args)
            or fn.decorator_list or fn.returns or getattr(fn, 'type_params', None)
            or len(fn.body) != 1 or not isinstance(fn.body[0], ast.Return)):
        raise ValueError(f'需要 def {kind}({", ".join(args)})，函数内只写一条 return 公式。')
    params = {}
    for line in module.body[:-1]:
        if (not isinstance(line, ast.Assign) or len(line.targets) != 1
                or not isinstance(line.targets[0], ast.Name) or len(params) >= 16):
            raise ValueError('函数前只允许最多 16 个数字参数赋值。')
        name = line.targets[0].id
        if name in args or name in params or name in FUNCTIONS or name == kind:
            raise ValueError(f'参数名重复或与输入冲突 · {name}')
        node = line.value
        negative = isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub)
        if negative:
            node = node.operand
        if not isinstance(node, ast.Constant):
            raise ValueError('参数只能赋值为数字。')
        params[name] = (-1 if negative else 1) * number(node.value)

    count = 0
    def convert(node, depth=0):
        nonlocal count
        count += 1
        if depth > 12 or count > 64:
            raise ValueError('公式过长或嵌套过深。')
        def child(value):
            return convert(value, depth + 1)
        if isinstance(node, ast.Constant):
            return number(node.value)
        if isinstance(node, ast.Name):
            if node.id in params:
                return params[node.id]
            if node.id in args:
                return ['v', args.index(node.id)]
        if isinstance(node, ast.BinOp) and type(node.op) in OPERATORS:
            return [OPERATORS[type(node.op)], child(node.left), child(node.right)]
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in OPERATORS:
            return [OPERATORS[type(node.ops[0])], child(node.left), child(node.comparators[0])]
        if isinstance(node, ast.IfExp):
            return ['if', child(node.test), child(node.body), child(node.orelse)]
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return ['-', 0.0, child(node.operand)]
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords
                and {'min': 2, 'max': 2, 'abs': 1}.get(node.func.id) == len(node.args)):
            return [node.func.id, *map(child, node.args)]
        raise ValueError('只支持输入变量、数值参数、四则运算、比较、if/else、min、max 和 abs。')

    return convert(fn.body[0].value), params


def green_seconds(expr, phase, green, approaches, cross_id, step, queue):
    values = (phase, green, approaches, cross_id, step, queue)
    def calculate(node):
        if isinstance(node, float):
            return node
        op, *args = node
        if op == 'v':
            return values[args[0]]
        if op == 'if':
            return calculate(args[1] if calculate(args[0]) else args[2])
        value = FUNCTIONS[op](*map(calculate, args))
        if not math.isfinite(value):
            raise ArithmeticError
        return value
    try:
        return max(5, min(300, round(calculate(expr))))
    except ArithmeticError:
        return green
