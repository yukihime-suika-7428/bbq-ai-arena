"""炭火对决 参赛程序：价值装盘 + 多轮自推演落子（含对抗式对手模型）。"""
import time as _time
from engine import MENU, Move

NK = len(MENU)
VAL = tuple(f.value for f in MENU)
TIME = tuple(f.time for f in MENU)
AREA = tuple(f.w * f.h if f.h else 3.141592653589793 * f.w * f.w for f in MENU)
ROUNDS = 200
CAP_AREA = 3.141592653589793 * 64.0
BIG = (11, 1, 5, 6, 3)

CAND = 24        # 每个品类的候选落点数
SIMCAP = 16      # 推演内每个品类抽样落点数
HORIZON = 10      # 推演轮数
URG = 120.0       # 受限优先紧迫度权重
BLOCKPEN = 35.0  # 推演中自己被阻塞一轮的惩罚
BIGCAP = 3       # 每盘大块上限

_PREP = {}


def _prep(board):
    d = _PREP.get(id(board))
    if d is None:
        order = []
        for k in range(NK):
            idxs = [i for i, m in enumerate(board.moves) if m.kind == k]
            idxs.sort(key=lambda i: -(board.moves[i].x ** 2 + board.moves[i].y ** 2))
            order.append(tuple(idxs))
        d = dict(order=order, conf=board.conflict, masks=board.masks,
                 moves=board.moves, index=board.index)
        _PREP[id(board)] = d
    return d


def _low_damage(conf, mk, free, cap):
    tmp = []
    mm = mk
    n = 0
    while mm and n < cap:
        bit = mm & -mm
        i = bit.bit_length() - 1
        mm ^= bit
        n += 1
        tmp.append(((conf[i] & free).bit_count(), i))
    tmp.sort()
    return tmp


def _sample(mk, cap):
    out = []
    mm = mk
    while mm:
        bit = mm & -mm
        out.append(bit.bit_length() - 1)
        mm ^= bit
    n = len(out)
    if n > cap:
        step = n / cap
        out = [out[int(j * step)] for j in range(cap)]
    return out


def _pick(conf, masks, hand, f, cap):
    bestk = None
    bestc = None
    for kk in hand:
        c = (masks[kk] & f).bit_count()
        if c == 0:
            continue
        if bestc is None or c < bestc:
            bestc = c
            bestk = kk
    if bestk is None:
        return None
    bi = None
    bw = None
    for i in _sample(masks[bestk] & f, cap):
        w = (conf[i] & f).bit_count()
        if bw is None or w < bw:
            bw = w
            bi = i
    return bi, bestk


def _adv(conf, masks, hand, f, cap, mh):
    """对手模型：挑最能压缩我方空间的落点。"""
    bestk = None
    bestc = None
    for kk in hand:
        c = (masks[kk] & f).bit_count()
        if c == 0:
            continue
        if bestc is None or c < bestc:
            bestc = c
            bestk = kk
    if bestk is None:
        return None
    bi = None
    bs = None
    for i in _sample(masks[bestk] & f, cap):
        nf = f & ~conf[i]
        s = 0
        for kk in mh:
            c = (masks[kk] & nf).bit_count()
            s += c if c < 20 else 20
        if bs is None or s < bs:
            bs = s
            bi = i
    if bi is None:
        return None
    return bi, bestk


def _sim(conf, masks, tick, me, mh, oh, items, horizon, cap):
    items = list(items)
    mh = list(mh)
    oh = list(oh)
    got = 0
    blk = 0
    goto = 0
    for step in range(horizon):
        r = tick + 1 + step
        if not mh and not oh:
            break
        f = -1
        for i, e in items:
            if e > r:
                f &= ~conf[i]
        first = (r - 1) % 2
        for p in (first, 1 - first):
            hand = mh if p == me else oh
            if not hand:
                continue
            if f == 0:
                if p == me:
                    blk += 1
                continue
            if p == me:
                res = _pick(conf, masks, set(hand), f, cap)
            else:
                res = _adv(conf, masks, hand, f, cap, mh)
            if res is None:
                if p == me:
                    blk += 1
                continue
            i, k = res
            f &= ~conf[i]
            items.append((i, r + TIME[k]))
            hand.remove(k)
            if r + TIME[k] <= ROUNDS:
                if p == me:
                    got += VAL[k]
                else:
                    goto += VAL[k]
    return got, blk, goto


def choose(v, board, legal):
    P = _prep(board)
    me = v.player
    opp = 1 - me
    tick = v.tick
    conf = P["conf"]
    masks = P["masks"]
    index = P["index"]
    myhand = list(v.plates[me])
    opphand = list(v.plates[opp])
    items = [(index[m], end) for _, m, end in v.grill]
    free = -1
    for i, e in items:
        free &= ~conf[i]

    mykinds = set(myhand)
    opt = {k: (masks[k] & legal).bit_count() for k in mykinds}
    cands = []
    for k in mykinds:
        mk = legal & masks[k]
        if not mk:
            continue
        cands.extend((k, i) for _, i in _low_damage(conf, mk, free, CAND))

    if not cands:
        return board.moves[(legal & -legal).bit_length() - 1]

    t0 = _time.perf_counter()
    best = None
    best_s = None
    for n, (k, i) in enumerate(cands):
        if n >= 12 and _time.perf_counter() - t0 > 0.15:
            break
        base = VAL[k] if tick + TIME[k] <= ROUNDS else 0
        got, blk, goto = _sim(conf, masks, tick, me, myhand, opphand,
                              items + [(i, tick + TIME[k])], HORIZON, SIMCAP)
        s = base + got - BLOCKPEN * blk - 0.25 * goto
        s += URG / (opt[k] + 1.0)
        s -= 0.02 * (conf[i] & free).bit_count()
        if best_s is None or s > best_s:
            best_s = s
            best = i
    return board.moves[best]


def draft(v, board):
    me = v.player
    stock = list(v.stocks[me])
    tick = v.tick
    occ = 0.0
    free = -1
    for _, m, end in v.grill:
        occ += AREA[m.kind]
        free &= ~board.conflict[board.index[m]]
    crowd = occ / CAP_AREA
    room11 = (board.masks[11] & free).bit_count()
    room1 = (board.masks[1] & free).bit_count()

    st = list(stock)
    picks = []
    nbig = 0
    bigcap = BIGCAP
    if crowd > 0.36 or room11 < 14 or room1 < 22:
        bigcap = max(1, BIGCAP - 1)
    for _ in range(6):
        best = None
        for k in range(NK):
            if st[k] <= 0:
                continue
            if tick + TIME[k] > ROUNDS:
                continue
            if k in BIG and nbig >= bigcap:
                continue
            if best is None or VAL[k] > VAL[best]:
                best = k
        if best is None:
            for k in range(NK):
                if st[k] > 0 and (best is None or VAL[k] > VAL[best]):
                    best = k
        if best is None:
            break
        picks.append(best)
        st[best] -= 1
        if best in BIG:
            nbig += 1
    while len(picks) < 6 and sum(st) > 0:
        for k in range(NK):
            if st[k] > 0:
                picks.append(k)
                st[k] -= 1
                break
    return picks
