"""炭火对决选手程序：配方式库存排程 + 整手可完成性检查与贴边落子。"""
from engine import MENU, AREA
import time

DENY = 1.0
_plan = None
_plan_idx = 0


def _build_plan(stock, nplates):
    items = []
    for k, n in enumerate(stock):
        items += [k] * n
    items.sort(key=lambda k: (-MENU[k].value, -MENU[k].time, -AREA[k], k))
    high = [k for k in items if MENU[k].value >= 29][:6 * nplates]
    need_low = 6 * nplates - len(high)
    low_pool = [k for k in items if MENU[k].value < 29]
    low_pool.sort(key=lambda k: ({2: 0, 9: 1, 4: 2, 0: 3}.get(k, 4), -MENU[k].value))
    low = low_pool[:need_low]
    from collections import Counter
    hs = Counter(high)
    plan = []
    rem_low = len(low)
    early_fill = max(0, rem_low - 6)
    for pi in range(nplates):
        if pi == nplates - 1:
            take_fill = min(6, rem_low)
        elif early_fill > 0:
            take_fill = min(2, early_fill, rem_low)
        else:
            take_fill = 0
        fill = low[:take_fill]
        low = low[take_fill:]
        rem_low -= take_fill
        if pi != nplates - 1:
            early_fill -= take_fill
        need = 6 - take_fill
        picks = []
        used = Counter()
        while len(picks) < need:
            cand = []
            for k, n in hs.items():
                if n <= 0:
                    continue
                cap = 2 if (k == 11 and take_fill >= 2) else 1
                if used[k] < cap:
                    cand.append(k)
            if not cand:
                cand = [k for k, n in hs.items() if n > 0]
            if not cand:
                break
            k = max(cand, key=lambda k: (MENU[k].value, MENU[k].time, k))
            picks.append(k)
            used[k] += 1
            hs[k] -= 1
        arr = fill + picks
        arr.sort(key=lambda k: (-MENU[k].time, -MENU[k].value, k))
        plan.append(arr)
    return plan


def draft(v, board):
    global _plan, _plan_idx
    stock = list(v.stocks[v.player])
    maxc = min(6, sum(stock))
    if _plan is None:
        rounds = getattr(v.rules, "rounds", 200)
        _plan = _build_plan(stock, max(1, rounds // 9))
        _plan_idx = 0
    if _plan_idx < len(_plan):
        picks = list(_plan[_plan_idx])
        _plan_idx += 1
        tmp = stock[:]
        ok = len(picks) == maxc
        if ok:
            for k in picks:
                if tmp[k] <= 0:
                    ok = False
                    break
                tmp[k] -= 1
        if ok:
            return picks
    picks = []
    for _ in range(maxc):
        k = max((k for k in range(len(MENU)) if stock[k] > 0),
                key=lambda k: (MENU[k].value, -MENU[k].time, -k))
        picks.append(k)
        stock[k] -= 1
    return picks


def choose(v, board, legal):
    me = v.player
    opp = 1 - me
    masks = board.masks
    conf = board.conflict
    moves = board.moves
    counts = [0] * len(MENU)
    for k in v.plates[me]:
        counts[k] += 1
    ocounts = [0] * len(MENU)
    for k in v.plates[opp]:
        ocounts[k] += 1
    free = -1
    for owner, move, end in v.grill:
        free &= ~conf[board.index[move]]

    def can_finish(fr, rem, budget):
        """贪心+有限回溯：剩余手牌是否能全部放下。"""
        if sum(rem) == 0:
            return True
        if budget <= 0:
            return False
        best_k = -1
        minc = 10 ** 9
        best_lm = 0
        for k in range(len(MENU)):
            if rem[k]:
                lm = masks[k] & fr
                c = lm.bit_count()
                if c == 0:
                    return False
                if c < minc:
                    minc = c
                    best_k = k
                    best_lm = lm
        rem2 = list(rem)
        rem2[best_k] -= 1
        rem2 = tuple(rem2)
        left = sum(rem2)
        cands = []
        mm = best_lm
        while mm:
            bit = mm & -mm
            i = bit.bit_length() - 1
            mm ^= bit
            nf = fr & ~conf[i]
            if left:
                fit = 1
                own = 0
                for j in range(len(MENU)):
                    if rem2[j]:
                        c = (masks[j] & nf).bit_count()
                        if c == 0:
                            fit = 0
                            break
                        own += c * rem2[j]
                if not fit:
                    continue
            else:
                own = 0
            mv = moves[i]
            cands.append((own, mv.x * mv.x + mv.y * mv.y, i, nf))
        if not cands:
            return False
        cands.sort(key=lambda x: (-x[0], -x[1], -x[2]))
        for own, r, i, nf in cands[:5]:
            if can_finish(nf, rem2, budget - 1):
                return True
        return False

    # 候选首步：优先最高价值牌的所有合法落点（按贴边/机动排序），尝试找到可完成整手的。
    kinds = [k for k in range(len(MENU)) if counts[k] and (legal & masks[k])]
    if not kinds:
        i = (legal & -legal).bit_length() - 1
        return moves[i]
    kinds.sort(key=lambda k: (-MENU[k].value, -MENU[k].time, k))
    deadline = time.perf_counter() + 0.05
    for k in kinds[:2]:
        rem0 = counts[:]
        rem0[k] -= 1
        rem0 = tuple(rem0)
        firsts = []
        mm = legal & masks[k]
        while mm:
            bit = mm & -mm
            i = bit.bit_length() - 1
            mm ^= bit
            nf = free & ~conf[i]
            fit = 1
            robust = 1
            own = 0
            for j in range(len(MENU)):
                if rem0[j]:
                    c = (masks[j] & nf).bit_count()
                    if c == 0:
                        fit = 0
                    if MENU[j].time >= 4 and c < 4:
                        robust = 0
                    own += c * rem0[j]
            mv = moves[i]
            firsts.append((fit, robust, mv.x * mv.x + mv.y * mv.y, own, i, nf))
        firsts.sort(key=lambda x: (-x[0], -x[1], -x[2], -x[3], -x[4]))
        for fit, robust, r, own, i, nf in firsts:
            if not fit:
                break
            # 优先带安全余量的方案；若全部失败，退一步只要求能完成。
            if robust and can_finish(nf, rem0, 9):
                return moves[i]
        for fit, robust, r, own, i, nf in firsts:
            if not fit:
                break
            if can_finish(nf, rem0, 9):
                return moves[i]
            if time.perf_counter() > deadline:
                break
        if time.perf_counter() > deadline:
            break
    # 兜底：价值优先 + 剩余机动/贴边
    chosen = kinds[0]
    rem = counts[:]
    rem[chosen] -= 1
    rem_kinds = [(j, rem[j]) for j in range(len(MENU)) if rem[j]]
    best_i = -1
    best_score = None
    mm = legal & masks[chosen]
    while mm:
        bit = mm & -mm
        i = bit.bit_length() - 1
        mm ^= bit
        nf = free & ~conf[i]
        fit = 1
        own = 0
        for j, n in rem_kinds:
            c = (masks[j] & nf).bit_count()
            if c == 0:
                fit = 0
            own += c * n
        oppv = 0
        for j, n in enumerate(ocounts):
            if n:
                oppv += (masks[j] & nf).bit_count() * n
        mv = moves[i]
        sc = (fit, mv.x * mv.x + mv.y * mv.y, own - 0.5 * oppv, i)
        if best_score is None or sc > best_score:
            best_score = sc
            best_i = i
    return moves[best_i]
