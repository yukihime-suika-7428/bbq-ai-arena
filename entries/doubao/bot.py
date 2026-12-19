"""炭火对决 speedtrade 参赛程序（v3）。

draft：枚举 6 块组合 -> 多口径短名单 -> 真实位掩码放盘推演（最受限品类优先、
最少遮挡落点），并预测对手占用与双方锅内面积峰值，重罚卡手/超载/重肉集中，
兼顾终局成熟率与库存。
choose：按成熟轮精确释放表评估候选落点对本盘剩余食材的未来空间边际损失，
叠加成熟收益、落子紧迫度、接触贴边微项。
只依赖公开 engine，不向 stdout 输出。
"""
from engine import MENU, Move  # noqa: F401

N = len(MENU)
RADIUS = 8
AREA, TIME, VALUE = [], [], []
for _f in MENU:
    TIME.append(_f.time)
    VALUE.append(_f.value)
    AREA.append(float(_f.w * _f.h) if _f.h else 3.14159265 * _f.w * _f.w)

DRAIN_BUFFER = 8
SIM_HORIZON = 20
DELAY_COST = 45.0
UNPLACED_COST = 260.0
LOAD_PEN = 0.002
# 对手占用预测（主要用于同步装盘、对手手牌未知时的面积安全阈）
OPP_BURST_AREA = 13.0
OPP_BURST_COOK = 6
TOTAL_CAP = 152.0
PEAK_K = 1.2
HEAVY_AT = 90.0
HEAVY_MAX = 4
HEAVY_PEN = 25.0
# choose
FLEX_W = 6
FLEX_COEF = 2.2
URGENCY_COEF = 0.35
CONTACT_W = 0.012
WALL_W = 0.003
LATE_COEF = 0.15

TOP_QUICK, TOP_EFF, TOP_LOAD, TOP_VALUE = 90, 70, 50, 20


class Cache:
    __slots__ = ("moves", "kind", "conf", "masks", "allmask", "dist2",
                 "wall", "shape", "total")

    def __init__(self, board):
        self.moves = board.moves
        self.kind = [m.kind for m in board.moves]
        self.conf = board.conflict
        self.masks = board.masks
        self.allmask = (1 << len(board.moves)) - 1
        self.dist2 = [m.x * m.x + m.y * m.y for m in board.moves]
        self.total = [bin(x).count("1") for x in board.masks]
        self.shape, self.wall = [], []
        r2 = 4 * RADIUS * RADIUS
        for m in board.moves:
            f = MENU[m.kind]
            if f.h:
                a, b = (f.h, f.w) if m.turn else (f.w, f.h)
                self.shape.append((a, b, 1))
                expr = (2 * abs(m.x) + a) ** 2 + (2 * abs(m.y) + b) ** 2
                self.wall.append(max(0, r2 - expr))
            else:
                self.shape.append((f.w, 0, 0))
                self.wall.append(max(0, (RADIUS - f.w) ** 2 -
                                     (m.x * m.x + m.y * m.y)))


_CACHES = {}


def cache(board):
    c = _CACHES.get(id(board))
    if c is None:
        c = Cache(board)
        _CACHES[id(board)] = c
    return c


def mature_factor(t, cook):
    slack = 200 - t
    if slack >= cook + DRAIN_BUFFER:
        return 1.0
    if slack <= cook:
        return 0.0
    return max(0.0, (slack - cook) / float(DRAIN_BUFFER))


def _near(shi, shj, dx, dy, gap=1.0):
    a, b, c, d = shi[0], shi[1], shj[0], shj[1]
    ax, ay = 2.0 * abs(dx), 2.0 * abs(dy)
    if b and d:
        return ax < a + c + 2 * gap and ay < b + d + 2 * gap
    if not b and not d:
        rr = a + c + 2 * gap
        return ax * ax + ay * ay < 4.0 * rr * rr
    if not b:
        a, b, c, d = c, d, a, b
    hx, hy, r = a / 2.0 + gap, b / 2.0 + gap, c + gap
    qx = max(0.0, abs(dx) - hx)
    qy = max(0.0, abs(dy) - hy)
    return qx * qx + qy * qy < r * r


def _load_of(ct):
    return sum(ct[k] * AREA[k] * TIME[k] for k in range(N))


def _quick_score(ct, t, load_coef=LOAD_PEN):
    val = 0.0
    for k in range(N):
        if ct[k]:
            mf = mature_factor(t, TIME[k])
            val += ct[k] * VALUE[k] * (0.05 + 0.95 * mf)
    return val - load_coef * _load_of(ct)


def _greedy_pick(c, free, rem):
    """最受限品类优先、最少遮挡落点。返回 (move_idx, kind) 或 None。"""
    best_k, best_km, best_cnt = -1, 0, 1 << 30
    for k in range(N):
        if rem[k] > 0:
            km = c.masks[k] & free
            cn = km.bit_count()
            if cn and cn < best_cnt:
                best_cnt, best_k, best_km = cn, k, km
    if best_k < 0:
        return None
    best_i, best_key = -1, None
    bm = best_km
    while bm:
        bit = bm & -bm
        i = bit.bit_length() - 1
        bm ^= bit
        key = ((c.conf[i] & free).bit_count(), c.dist2[i])
        if best_key is None or key < best_key:
            best_key, best_i = key, i
    return best_i, best_k


def _drain(c, t, kinds, block_events, opp_kinds=(), me=0,
           horizon=SIM_HORIZON):
    """联合模拟本盘放置：对手公开手牌也按真实位掩码轮流落子。

    block_events 为当前锅内 (conf_idx,end)。返回
    (我方已放, 最后放置轮, 我方受阻轮数, 放置时间表[(tick,kind)])。
    """
    live = list(block_events)
    remain = [0] * N
    for k in kinds:
        remain[k] += 1
    orem = [0] * N
    for k in opp_kinds:
        orem[k] += 1
    total = len(kinds)
    placed = blocked = 0
    tau = t
    last = t - 1
    sched = []
    end_t = min(200, t + horizon)
    conf, allmask = c.conf, c.allmask
    while placed < total and tau <= end_t:
        live = [(i, e) for (i, e) in live if e > tau]

        def cur_free():
            occ = 0
            for i, _e in live:
                occ |= conf[i]
            return allmask & ~occ

        first = (tau - 1) & 1  # 规则：奇数轮 0 号先，偶数轮 1 号先
        for seat in (first, 1 - first):
            free = cur_free()
            if seat == me:
                if placed >= total:
                    break
                pick = _greedy_pick(c, free, remain)
                if pick is None:
                    if any(remain):
                        blocked += 1
                else:
                    i, k = pick
                    live.append((i, tau + TIME[k]))
                    remain[k] -= 1
                    placed += 1
                    last = tau
                    sched.append((tau, k))
            elif any(orem):
                pick = _greedy_pick(c, free, orem)
                if pick is not None:
                    i, k = pick
                    live.append((i, tau + TIME[k]))
                    orem[k] -= 1
        tau += 1
    return placed, last, blocked, sched


def _opp_new_area(v, opp, t, horizon):
    """对手“尚未落锅”的食材在未来各轮的面积预测（不含已在锅）。"""
    add = [0.0] * (horizon + 1)
    hand = v.plates[opp]
    if hand:
        # 公开手牌：近似每轮放一块，按各自成熟轮占用。
        for j, k in enumerate(hand):
            pt = t + j
            if pt > t + horizon:
                break
            last_d = min(horizon, pt + TIME[k] - 1 - t)
            first_d = pt - t
            a = AREA[k]
            for d in range(first_d, max(first_d, last_d + 1)):
                add[d] += a
        return add
    # 空手：由 refill 判断是同步装盘还是等待后补盘；未知新盘用中等爆发近似。
    r = v.refill[opp]
    start = None
    if r == t:
        start = t
    elif isinstance(r, int) and t < r <= t + horizon:
        start = r
    if start is None:
        return add
    for d in range(horizon + 1):
        age = t + d - start
        if age < 0:
            continue
        live = 0.0
        for j in range(6):
            a = age - j
            if 0 <= a < OPP_BURST_COOK:
                live += 1.0
        add[d] += live * OPP_BURST_AREA
    return add


def _peak_total_area(v, opp, t, horizon, own_existing, opp_existing, sched):
    """按轮对齐估计双方总 live 面积峰值。"""
    opp_add = _opp_new_area(v, opp, t, horizon)
    peak = 0.0
    for d in range(horizon + 1):
        tau = t + d
        if tau > 200:
            break
        own = sum(a for end, a in own_existing if end > tau)
        for pt, k in sched:
            if pt <= tau and pt + TIME[k] > tau:
                own += AREA[k]
        opp = sum(a for end, a in opp_existing if end > tau) + opp_add[d]
        peak = max(peak, own + opp)
    return peak


def draft(v, board):
    c = cache(board)
    p = v.player
    stock = v.stocks[p]
    total_stock = sum(stock)
    size = 6 if total_stock >= 6 else total_stock
    if size <= 0:
        return []
    t = v.tick
    opp = 1 - p
    opp_kinds = tuple(v.plates[opp])

    all_events = []
    own_existing, opp_existing = [], []
    for owner, m, end in v.grill:
        idx = board.index[m]
        all_events.append((idx, end))
        a = AREA[m.kind]
        if owner == p:
            own_existing.append((end, a))
        else:
            opp_existing.append((end, a))
    combos = []
    counts = [0] * N

    def rec(k, left):
        if k == N - 1:
            if left <= stock[k]:
                counts[k] = left
                combos.append((_quick_score(counts, t), tuple(counts)))
            counts[k] = 0
            return
        for cnt in range(min(stock[k], left) + 1):
            counts[k] = cnt
            rec(k + 1, left - cnt)
        counts[k] = 0

    rec(0, size)

    short = {}

    def add_top(ranked, n):
        for _qs, ct in ranked[:n]:
            short.setdefault(ct, _qs)

    by_quick = sorted(combos, key=lambda z: z[0], reverse=True)
    add_top(by_quick, TOP_QUICK)
    by_val = sorted(combos, key=lambda z: sum(
        z[1][k] * VALUE[k] for k in range(N)), reverse=True)
    add_top(by_val, TOP_VALUE)
    by_eff = sorted(combos, key=lambda z: z[0] / (
        1.0 + 0.02 * _load_of(z[1])), reverse=True)
    add_top(by_eff, TOP_EFF)
    by_load = sorted(combos, key=lambda z: _quick_score(
        z[1], t, load_coef=0.15), reverse=True)
    add_top(by_load, TOP_LOAD)

    best_ct, best_final = None, -1e100
    for ct, qs in short.items():
        members = []
        val_mf = 0.0
        heavy = 0
        for k in range(N):
            if ct[k]:
                members.extend([k] * ct[k])
                val_mf += ct[k] * VALUE[k] * (
                    0.05 + 0.95 * mature_factor(t, TIME[k]))
                if AREA[k] * TIME[k] >= HEAVY_AT:
                    heavy += ct[k]

        placed, last, _blocked, sched = _drain(
            c, t, members, all_events, opp_kinds, p)
        if placed == size:
            delay = max(0, last - (t + size - 1))
        else:
            delay = SIM_HORIZON
        unplaced = size - placed

        peak = _peak_total_area(
            v, opp, t, SIM_HORIZON, own_existing, opp_existing, sched)
        over = max(0.0, peak - TOTAL_CAP)
        peak_pen = PEAK_K * over * over
        heavy_pen = HEAVY_PEN * max(0, heavy - HEAVY_MAX)

        final = (val_mf + 0.02 * qs
                 - DELAY_COST * delay
                 - UNPLACED_COST * unplaced
                 - peak_pen - heavy_pen)
        if final > best_final:
            best_final, best_ct = final, ct

    if best_ct is None:
        return [k for k, n in enumerate(stock) for _ in range(n)][:size]

    picks = []
    for k, cnt in enumerate(best_ct):
        picks.extend([k] * cnt)
    picks.sort(key=lambda k: (TIME[k], -VALUE[k]))
    return picks


def choose(v, board, legal):
    c = cache(board)
    t = v.tick
    p = v.player
    hand = list(v.plates[p])

    events = [(board.index[m], end) for _o, m, end in v.grill]

    rem_count = [0] * N
    for k in hand:
        rem_count[k] += 1

    horizon = min(FLEX_W, max(0, 200 - t))
    bases = []
    for d in range(1, horizon + 1):
        tau = t + d
        occ = 0
        for idx, end in events:
            if end > tau:
                occ |= c.conf[idx]
        free = c.allmask & ~occ
        cnts = [(c.masks[k] & free).bit_count() for k in range(N)]
        bases.append((free, cnts))

    if bases:
        free_now, cnt_now = bases[0]
    else:
        free_now = c.allmask
        cnt_now = [(c.masks[k] & free_now).bit_count() for k in range(N)]

    live_moves = [(c.moves[idx], end) for idx, end in events]

    best_i, best_s = -1, -1e100
    mask = legal
    while mask:
        bit = mask & -mask
        i = bit.bit_length() - 1
        mask ^= bit
        k = c.kind[i]
        cook = TIME[k]
        ready = t + cook

        score = 0.0
        score += 0.02 * VALUE[k] if ready <= 200 else -8.0
        if t + cook + DRAIN_BUFFER > 200:
            score -= LATE_COEF * max(0, t + cook - 200 + DRAIN_BUFFER) * 0.15

        tot = c.total[k] or 1
        score += URGENCY_COEF * (1.0 - cnt_now[k] / tot)

        if bases:
            conf_i = c.conf[i]
            rem_kinds = [rk for rk in range(N)
                         if rem_count[rk] - (1 if rk == k else 0) > 0]
            loss = 0.0
            for d, (free, cnts) in enumerate(bases, start=1):
                tau = t + d
                if ready <= tau:
                    break
                free_with = free & ~conf_i
                for rk in rem_kinds:
                    base_n = cnts[rk]
                    if base_n <= 0:
                        continue
                    with_n = (c.masks[rk] & free_with).bit_count()
                    loss += (base_n - with_n) / (c.total[rk] or 1)
            score -= FLEX_COEF * loss

        mi = c.moves[i]
        shi = c.shape[i]
        contact = 0
        for om, end in live_moves:
            if end > t and _near(shi, c.shape[board.index[om]],
                                 mi.x - om.x, mi.y - om.y, 1.0):
                contact += 1
        score += CONTACT_W * contact
        score += WALL_W / (1.0 + c.wall[i] * 0.02)
        score -= 1e-7 * i

        if score > best_s:
            best_s, best_i = score, i

    if best_i < 0:
        best_i = (legal & -legal).bit_length() - 1
    return c.moves[best_i]
