"""炭火对决参赛程序：双解围牌装盘 + 品类槽位落子。"""
from collections import Counter
from engine import MENU, AREA, Move

VALUE = [f.value for f in MENU]
TIME = [f.time for f in MENU]
FOOT = [AREA[k] * TIME[k] for k in range(len(MENU))]
ROUNDS = 200
COMPACT = [k for k in range(len(MENU)) if AREA[k] <= 6.5]

# 评分权重（便于本地对照实验）
W_VAL = 0.35
W_AREA = 0.10
W_URG = 300.0
W_ZERO = 12.0
W_LOSS = 12.0
W_SLOT = 12.0
W_TOTAL = 0.03
W_OPP = 3.0
W_HOLD = 30.0
N_FILL = 3
W_BIG_LAMBDA = 0.10
DRAFT_BUDGET = 560.0
END_TICK = 999
W_SNUG = 0.025
BIG = [k for k in range(len(MENU)) if k not in COMPACT]

SLOTS = {
    0: [(-6, 1, 0), (4, 4, 1), (-4, -4, 1), (-3, 5, 1), (5, -3, 0), (-5, -3, 0)],
    1: [(1, 5, 1), (0, 0, 0), (-1, -4, 1), (4, 2, 0), (-4, 2, 0), (-1, 5, 1)],
    2: [(-7, 0, 0), (7, 0, 0), (0, 7, 0), (3, -6, 0), (3, -2, 0), (6, -3, 0)],
    3: [(6, 0, 0), (0, -6, 0), (0, 6, 0)],
    4: [(1, 6, 1), (4, 3, 1), (-3, 4, 1), (-2, -5, 1), (5, 2, 0), (-3, -4, 1)],
    5: [(-6, 0, 0), (4, -3, 0), (-5, -2, 1), (0, 6, 1), (-4, 3, 1), (0, -6, 1)],
    6: [(0, -6, 1), (0, 6, 1), (2, -2, 0), (6, 0, 0), (5, 2, 0), (4, 3, 1)],
    7: [(6, 1, 0), (1, 6, 0), (-6, 1, 0), (0, 0, 0), (-1, 4, 0), (-1, 6, 0)],
    8: [(-6, 1, 0), (1, -6, 1), (6, 1, 0), (1, 6, 1), (-1, 6, 1), (2, 3, 0)],
    9: [(3, 5, 0), (-6, -2, 0), (2, 6, 1), (2, -6, 1), (1, 2, 1), (5, -3, 0)],
    10: [(0, -6, 1), (0, 6, 1), (6, 0, 0), (-6, 0, 0), (0, 1, 0), (0, 0, 1)],
    11: [(5, 1, 0), (1, -5, 0), (4, -3, 0), (-4, 3, 0), (-5, -1, 0), (-1, -3, 0)],
}
RANK = {}
for _k, _seq in SLOTS.items():
    for _r, _p in enumerate(_seq):
        # 近圆心的槽位会切碎中央空间，不作为先验。
        if _p[0] * _p[0] + _p[1] * _p[1] >= 9:
            RANK[(_k, _p[0], _p[1], _p[2])] = _r


def draft(v, board):
    stock = list(v.stocks[v.player])
    tick = v.tick
    picks = []

    def ok(k):
        return stock[k] > 0 and TIME[k] <= ROUNDS - (tick + len(picks))

    compact_order = sorted(COMPACT, key=lambda k: (AREA[k], -VALUE[k]))
    big_order = sorted(BIG, key=lambda k: -(VALUE[k] - W_BIG_LAMBDA * FOOT[k]))
    if tick >= END_TICK:
        # 终局：改用短烤时优先，确保落下的肉能赶在第 200 轮结算。
        big_order = sorted(BIG, key=lambda k: (TIME[k], -VALUE[k]))
        compact_order = sorted(COMPACT, key=lambda k: (TIME[k], -VALUE[k]))

    # 两块不同品类的紧凑肉作为解围牌。
    for k in compact_order:
        if len(picks) >= N_FILL:
            break
        if ok(k):
            picks.append(k)
            stock[k] -= 1

    budget = DRAFT_BUDGET - sum(FOOT[k] for k in picks)
    # 大块肉：单盘每种最多 2 块，并受体积预算约束。
    for limit in (budget, budget * 1.35, 1 << 24):
        for k in big_order:
            if len(picks) >= 6:
                break
            used = picks.count(k)
            while (stock[k] > 0 and used < 2 and len(picks) < 6
                   and ok(k) and FOOT[k] <= limit):
                picks.append(k)
                stock[k] -= 1
                used += 1
                limit -= FOOT[k]
        if len(picks) >= 6:
            break

    # 兜底补齐。
    if len(picks) < 6:
        for k in sorted(range(len(MENU)), key=lambda k: -VALUE[k]):
            while stock[k] > 0 and len(picks) < 6 and ok(k):
                picks.append(k)
                stock[k] -= 1
    if len(picks) < 6:
        for k in sorted(range(len(MENU)), key=lambda k: -VALUE[k]):
            while stock[k] > 0 and len(picks) < 6:
                picks.append(k)
                stock[k] -= 1
    return picks


def choose(v, board, legal):
    moves = board.moves
    masks = board.masks
    conflict = board.conflict
    index = board.index

    free = -1
    occupied = 0
    for _, m, _ in v.grill:
        ci = conflict[index[m]]
        free &= ~ci
        occupied |= ci

    counts = Counter(v.plates[v.player])
    opp = Counter(v.plates[1 - v.player])
    avail = {k: (masks[k] & free).bit_count() for k in counts}
    orel = 0
    for k in opp:
        orel |= masks[k]
    orel_count = max(1, orel.bit_count())
    has_big = any(k in BIG_IDX and n > 0 for k, n in counts.items())

    best_i = -1
    best_score = -1e30
    tick = v.tick
    mask = legal
    while mask:
        bit = mask & -mask
        i = bit.bit_length() - 1
        mask ^= bit
        m = moves[i]
        k = m.kind
        c = conflict[i]
        fn = free & ~c

        loss = 0.0
        zero = 0
        for kk, nn in counts.items():
            if kk == k:
                nn -= 1
            if nn <= 0:
                continue
            after = (masks[kk] & fn).bit_count()
            before = avail[kk]
            if after == 0:
                zero += nn
            loss += nn * (before - after) / max(1.0, before)

        rank = RANK.get((k, m.x, m.y, m.turn))
        slot = 0.0 if rank is None else W_SLOT / (1.0 + rank)
        total = (c & free).bit_count()
        odmg = (c & free & orel).bit_count() / orel_count
        urgency = W_URG * counts[k] / (avail[k] + 1.0)

        score = (W_VAL * VALUE[k]
                 + W_AREA * AREA[k]
                 + urgency
                 + slot
                 - W_ZERO * zero
                 - W_LOSS * loss
                 - W_TOTAL * total
                 + W_OPP * odmg
                 + W_SNUG * (c & occupied).bit_count())
        # 还有大块肉时，先把解围牌留在手里。
        if k in COMPACT_IDX and has_big:
            score -= W_HOLD
        if tick + TIME[k] > ROUNDS:
            score -= 500.0
        if score > best_score:
            best_score = score
            best_i = i
    return moves[best_i]


COMPACT_IDX = set(COMPACT)
BIG_IDX = set(BIG)
