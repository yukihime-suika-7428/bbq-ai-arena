"""炭火对决选手程序:按价值选肉、紧凑落子、保证余下手牌可放。"""
from math import pi
from engine import MENU

K = len(MENU)
VALUE = [f.value for f in MENU]
TIME = [f.time for f in MENU]
AREA = [f.w * f.h if f.h else pi * f.w ** 2 for f in MENU]
AT = [a * t for a, t in zip(AREA, TIME)]
MU = 0.10         # 占用锅面面积的惩罚系数
NLARGE = 2        # 每盘大块肉上限
PERKIND = 2       # 主 pass 每种肉上限
FILL = 3          # 每盘至少预留的小块肉槽位
SOONW = 0.5
ALPHA = 0.15      # 先放大块肉的奖励
END = 200

# ---------- 半单位网格:用于计算贴边/贴肉的接触率 ----------
G = 40            # 网格边长(半单位),覆盖 [-20,20)
def _bit(a, b):
    return (a + 20) * G + (b + 20)

def _center(a, b):
    return (a + 0.5) / 2, (b + 0.5) / 2

def _cell_masks(w, h):
    """以原点为中心的形状 w×h(h=0 表示半径 w 的圆)的覆盖/外圈位集。"""
    cov = ring = 0
    R = int(w + h) + 3
    for a in range(-R, R + 1):
        for b in range(-R, R + 1):
            cx, cy = _center(a, b)
            if h:
                inside = abs(cx) < w / 2 - 1e-9 and abs(cy) < h / 2 - 1e-9
                near = abs(cx) < w / 2 + 1 and abs(cy) < h / 2 + 1
            else:
                d2 = cx * cx + cy * cy
                inside = d2 < w * w
                near = d2 < (w + 1) ** 2
            if inside:
                cov |= 1 << _bit(a, b)
            elif near:
                ring |= 1 << _bit(a, b)
    return cov, ring

_SHAPE = {}
for k, f in enumerate(MENU):
    turns = (0, 1) if f.h and f.w != f.h else (0,)
    for t in turns:
        w, h = (f.h, f.w) if t else (f.w, f.h)
        _SHAPE[k, t] = _cell_masks(w, h)

OUT = 0
for a in range(-20, 20):
    for b in range(-20, 20):
        cx, cy = _center(a, b)
        if cx * cx + cy * cy > 64:
            OUT |= 1 << _bit(a, b)

def _shift(mask, x, y):
    s = 80 * x + 2 * y
    return mask << s if s >= 0 else mask >> -s

_COV = None
_RING = None

def _prepare(board):
    global _COV, _RING
    cov, ring = [], []
    for m in board.moves:
        c, r = _SHAPE[m.kind, m.turn]
        cov.append(_shift(c, m.x, m.y))
        ring.append(_shift(r, m.x, m.y))
    _COV, _RING = cov, ring
    # 网格外(锅外)的区域全部算作“墙”
    return

# ---------- 选肉 ----------
def _utility():
    return [VALUE[k] - MU * AT[k] for k in range(K)]

BIG = [AT[k] >= 60 for k in range(K)]            # 占锅久或面积大的肉
COMPACT = [k in (0, 2, 3, 7, 9) for k in range(K)]   # 哪都能塞的小块

def draft(v, board):
    stock = v.stocks[v.player]
    t = v.tick
    n = min(6, sum(stock))
    left = list(stock)
    order = sorted(range(K), key=lambda k: -_U[k])
    chosen = []
    slots = [False] * n            # 第 j 块最早在 t+j 轮放下

    def place(k):
        jmax = min(n - 1, END - t - TIME[k])
        for j in range(jmax, -1, -1):
            if not slots[j]:
                slots[j] = True
                chosen.append(k)
                left[k] -= 1
                return True
        return False

    big = 0
    per = {}
    for k in order:
        while left[k] > 0 and len(chosen) < n - FILL:
            if BIG[k] and big >= NLARGE:
                break
            if per.get(k, 0) >= PERKIND:
                break
            if place(k):
                big += BIG[k]
                per[k] = per.get(k, 0) + 1
            else:
                break
    for k in order:
        while left[k] > 0 and len(chosen) < n and COMPACT[k] and per.get(k, 0) < 1:
            if place(k):
                per[k] = per.get(k, 0) + 1
            else:
                break
    for k in order:
        while left[k] > 0 and len(chosen) < n:
            if not place(k):
                break
    for k in reversed(order):
        while len(chosen) < n and left[k] > 0:
            chosen.append(k)
            left[k] -= 1
    return chosen[:n]

_U = _utility()
_U[4] -= 20
_U[8] -= 6          # 培根又长又窄,容易卡手,降低优先级

# ---------- 落子 ----------
def _eval(i, free2, occ, hand_left, board, soon):
    contact = (_RING[i] & (occ | OUT)).bit_count() / max(1, _RING[i].bit_count())
    score = 3.0 * contact
    for k in hand_left:
        n = (board.masks[k] & free2).bit_count()
        if n:
            score += 0.5 * min(n, 40) / 40
        else:
            # 现在放不下:看即将成熟的肉释放空间后是否还有位置
            ns = (board.masks[k] & (free2 | soon)).bit_count()
            score += -1.0 + SOONW * min(ns, 40) / 40
    return score

def choose(v, board, legal):
    if _COV is None:
        _prepare(board)
    me = v.player
    hand = list(v.plates[me])
    occ = 0
    for p, m, end in v.grill:
        occ |= _COV[board.index[m]]
    free = -1
    for p, m, end in v.grill:
        free &= ~board.conflict[board.index[m]]
    soon = 0
    for p, m, end in v.grill:
        if end <= v.tick + 3:
            soon |= board.conflict[board.index[m]]
    kinds = []
    for k in hand:
        if k not in kinds:
            kinds.append(k)
    slack = {k: END - v.tick - TIME[k] for k in kinds}
    urgent = [k for k in kinds if slack[k] < 6]
    if urgent:
        kinds = sorted(kinds, key=lambda k: slack[k])
    else:
        kinds = sorted(kinds, key=lambda k: -AREA[k])
    best, best_move = None, None
    for k in kinds:
        mk = board.masks[k] & legal
        bestk = None
        while mk:
            bit = mk & -mk
            i = bit.bit_length() - 1
            mk ^= bit
            free2 = free & ~board.conflict[i]
            left = hand[:]
            left.remove(k)
            s = _eval(i, free2, occ, left, board, soon)
            if urgent:
                pass
            else:
                s += ALPHA * AREA[k]
            if bestk is None or s > bestk[0]:
                bestk = (s, i)
        if bestk is not None and (best is None or bestk[0] > best):
            best, best_move = bestk[0], bestk[1]
        if urgent and bestk is not None:
            break
    return board.moves[best_move]
