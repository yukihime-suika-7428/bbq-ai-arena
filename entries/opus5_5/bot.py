"""炭火对决参赛程序：库存节奏选盘 + 保留大块空间的落子。"""
from math import pi
from engine import MENU, Move

N = len(MENU)
ROUNDS = 200
AREA = [f.w * f.h if f.h else pi * f.w * f.w for f in MENU]
BIG_KINDS = (11, 1, 5, 6, 10)
CONGEST = 0.2
LAMBDA = 4.0
CYCLE = 9.6
CAP = 200
MAXBIG = 4
TINY = 2
TINY_KINDS = (9, 2)
POW = 0.5
MULT = 1.0
VW = 0.0
PREDICT = 1
HORIZON = 1
TIMING = 0
SEARCH = 0
TOPN = 8
SEARCH_BUDGET = 3000
BLOCK_BONUS = 5.0
BIGEND = 0
PLAN = 1
URG = 2.0

_state = {"acc": [0.7] * N, "refills": []}


def _cycle():
    r = _state["refills"]
    if len(r) >= 3:
        c = (r[-1] - r[0]) / (len(r) - 1)
        return max(9.0, min(14.0, c))
    return CYCLE


def draft(v, board):
    t = v.tick
    _state["refills"].append(t)
    stock = list(v.stocks[v.player])
    total = sum(stock)
    if total <= 6:
        return [k for k in range(N) for _ in range(stock[k])]
    cyc = _cycle()
    acc = _state["acc"]
    plate = []
    # 预计剩余槽位只够吃掉部分库存：按分值从高到低圈定计划
    slots = 6 * (int((ROUNDS - t - 3) / cyc) + 1)
    plan = [0] * N
    for k in sorted(range(N), key=lambda q: -MENU[q].value):
        take = min(stock[k], slots)
        plan[k] = take
        slots -= take
    # 大块按库存与剩余可用盘数均匀铺开
    for k in BIG_KINDS:
        T = MENU[k].time
        last = ROUNDS - T - 5 - BIGEND
        if t > last or stock[k] <= 0:
            continue
        plates_left = max(1.0, (last - t) / cyc + 1)
        acc[k] += stock[k] / plates_left
    order = sorted(BIG_KINDS, key=lambda k: -MENU[k].value)
    nbig = 0
    for k in order:
        while acc[k] >= 1 and stock[k] > 0 and nbig < MAXBIG:
            pos = len(plate)
            if t + pos + MENU[k].time > ROUNDS:
                break
            plate.append(k)
            stock[k] -= 1
            acc[k] -= 1
            nbig += 1
    # 保底小块，拥挤时仍可落子；按剩余盘数均摊，避免中途耗尽
    tiny_stock = sum(stock[k] for k in TINY_KINDS)
    plates_all = max(1.0, (ROUNDS - t - 3) / cyc + 1)
    _state["tacc"] = _state.get("tacc", 0.0) + tiny_stock / plates_all
    ntiny = max(1, min(TINY, int(_state["tacc"])))
    _state["tacc"] -= ntiny
    for _ in range(ntiny):
        cands = [k for k in TINY_KINDS if stock[k] > 0]
        if not cands or len(plate) >= 6:
            break
        k = max(cands, key=lambda q: (stock[q], MENU[q].value))
        plate.append(k)
        stock[k] -= 1
    for k in plate:
        plan[k] -= 1
    # 余位用拥挤成本修正后的收益填充
    while len(plate) < 6:
        pos = len(plate)
        best, bs = None, None
        for k in range(N):
            if stock[k] <= 0:
                continue
            f = MENU[k]
            ok = t + pos + f.time <= ROUNDS
            s = (f.value - CONGEST * AREA[k] * f.time) if ok else -1000 + f.value - f.time
            if k in BIG_KINDS and ok:
                s -= 1000
            if PLAN and plan[k] <= 0:
                s -= 500
            if bs is None or s > bs:
                best, bs = k, s
        plate.append(best)
        stock[best] -= 1
        plan[best] -= 1
    return plate


def _feas(n):
    # 凹函数：可落位数接近 0 时惩罚陡增
    return min(n, CAP) ** POW


def _w(q, cnt):
    return cnt ** MULT * (MENU[q].value / 40) ** VW


def choose(v, board, legal):
    me = v.player
    t = v.tick
    hand = v.plates[me]
    opp_hand = v.plates[1 - me]
    masks = board.masks
    conf = board.conflict
    idx = board.index
    cache = {}

    def free_at(T):
        if T not in cache:
            fr = -1
            for _, m, end in v.grill:
                if end > T:
                    fr &= ~conf[idx[m]]
            cache[T] = fr
        return cache[T]

    free_next = free_at(t + HORIZON)
    if TIMING:
        if opp_hand:
            t_opp = t if v.first == me else t + 1
        else:
            t_opp = max(t + 1, v.refill[1 - me])
        free_opp = free_at(t_opp)
        free_own_wait = free_at(t + 4)
    else:
        free_opp = free_own_wait = free_next
    opp_list = list(opp_hand)
    if not opp_list:
        if PREDICT:
            ost = v.stocks[1 - me] if v.stocks else ()
            opp_list = sorted((q for q in range(N) if ost and ost[q] > 0),
                              key=lambda q: -MENU[q].value)[:2] or [11, 1]
        else:
            opp_list = [11, 1]
    ok_ = [(masks[q], LAMBDA * _w(q, opp_list.count(q))) for q in set(opp_list)]
    best_i, best_s = None, None
    scored = []
    for k in set(hand):
        cand = legal & masks[k]
        if not cand:
            continue
        f = MENU[k]
        rest = list(hand)
        rest.remove(k)
        own = free_next
        if not rest:
            rest = [11, 1]
            own = free_own_wait
        bonus = 0.0 if t + f.time <= ROUNDS else -1000.0 - f.time
        if bonus == 0.0 and t > ROUNDS - 16:
            bonus = URG * f.time
        mk = [(masks[q], _w(q, rest.count(q))) for q in set(rest)]
        while cand:
            bit = cand & -cand
            i = bit.bit_length() - 1
            cand ^= bit
            c = ~conf[i]
            after = own & c
            s = bonus + i * 1e-7
            for m, w in mk:
                s += w * _feas((after & m).bit_count())
            after = free_opp & c
            for m, w in ok_:
                s -= w * _feas((after & m).bit_count())
            scored.append((s, i, mk, own, bonus))
            if best_s is None or s > best_s:
                best_i, best_s = i, s
    if SEARCH and opp_hand and v.first == me and len(scored) > 1:
        best_i = _search(v, board, scored, opp_list, free_at(t), best_i)
    return board.moves[best_i]


def _search(v, board, scored, opp_list, free_now, fallback):
    # 对手紧接着落子：按其最不利于我的回应重排前若干候选
    masks = board.masks
    conf = board.conflict
    moves = board.moves
    opp_set = set(opp_list)
    opp_rest = {}
    for j in opp_set:
        r = list(opp_list)
        r.remove(j)
        opp_rest[j] = [(masks[q], LAMBDA * _w(q, r.count(q))) for q in set(r)]
    scored.sort(key=lambda x: -x[0])
    best_i, best_v = fallback, None
    budget = SEARCH_BUDGET
    for s, i, mk, own, bonus in scored[:TOPN]:
        c = ~conf[i]
        ol = board.legal(opp_set, free_now & c)
        n = ol.bit_count()
        if n > budget:
            return fallback
        budget -= n
        if not ol:
            val = s + BLOCK_BONUS
        else:
            val = None
            base = own & c
            while ol:
                bit = ol & -ol
                j = bit.bit_length() - 1
                ol ^= bit
                cj = ~conf[j]
                after = base & cj
                x = bonus
                for m, w in mk:
                    x += w * _feas((after & m).bit_count())
                for m, w in opp_rest[moves[j].kind]:
                    x -= w * _feas((after & m).bit_count())
                if val is None or x < val:
                    val = x
        if best_v is None or val > best_v:
            best_i, best_v = i, val
    return best_i
