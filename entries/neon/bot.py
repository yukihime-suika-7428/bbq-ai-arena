"""Charcoal Duel AI - v11: Symmetric 3-Ply Alpha-Beta + 4-Ply Exact Killer/Trap Guards + Exact Endgame Scheduling."""
import time
from engine import MENU, Move

N_KINDS = len(MENU)
VAL = tuple(f.value for f in MENU)
TIME = tuple(f.time for f in MENU)
AREA = tuple(f.w * f.h if f.h else 3.141592653589793 * f.w * f.w for f in MENU)

BY_VAL = tuple(sorted(range(N_KINDS), key=lambda k: (VAL[k], -AREA[k], -TIME[k]), reverse=True))
HUGE_SET = frozenset((11, 1))          # 4x4 (68,t=9), 4x5 (57,t=6)
LARGE_SET = frozenset((5, 6, 10, 3))   # 3x4 (46,t=8), 3x5 (41,t=5), 2x6 (37,t=6), r=2 (31,t=4)
BIG_SET = HUGE_SET | LARGE_SET
TINY_SET = frozenset((2, 9))           # r=1 (26,t=2), 2x3 (27,t=2)

HARDNESS = (2, 11, 0, 7, 3, 9, 8, 5, 4, 1, 6, 10)

_INIT = False
_ALL_MASK = 0
_MOVE_KIND = ()
_MOVE_TIME = ()
_MOVE_VAL = ()
_MOVE_R2 = ()
_BIG_MASK = 0
_HUGE_MASK = 0


def _ensure_init(board):
    global _INIT, _ALL_MASK, _MOVE_KIND, _MOVE_TIME, _MOVE_VAL, _MOVE_R2, _BIG_MASK, _HUGE_MASK
    if _INIT:
        return
    n = len(board.moves)
    _ALL_MASK = (1 << n) - 1
    _HUGE_MASK = board.masks[11] | board.masks[1]
    _BIG_MASK = _HUGE_MASK | board.masks[5] | board.masks[6] | board.masks[10] | board.masks[3]
    _MOVE_KIND = tuple(m.kind for m in board.moves)
    _MOVE_TIME = tuple(TIME[m.kind] for m in board.moves)
    _MOVE_VAL = tuple(VAL[m.kind] for m in board.moves)
    _MOVE_R2 = tuple(m.x * m.x + m.y * m.y for m in board.moves)
    _INIT = True


def _free_timeline(board, grill, tick, horizon=8):
    idx = board.index
    conf = board.conflict
    by_end = {}
    for _, m, end in grill:
        if end > tick:
            d = end - tick
            if d > horizon:
                d = horizon
            by_end[d] = by_end.get(d, 0) | conf[idx[m]]
    res = [0] * horizon
    occ = 0
    for d in range(horizon, 0, -1):
        if d in by_end:
            occ |= by_end[d]
        res[d - 1] = _ALL_MASK & ~occ
    return res


def _apply_move(f_arr, start_d, dur, not_ci):
    end_d = start_d + dur
    h = len(f_arr)
    if end_d > h:
        end_d = h
    out = f_arr[:]
    for d in range(start_d, end_d):
        out[d] &= not_ci
    return out


def _exact_one_move_killers(conflict, attacker_legal, target_spots):
    """Exact bitmask of all moves in attacker_legal that eliminate ALL target_spots."""
    if not attacker_legal or not target_spots:
        return 0
    lo = (target_spots & -target_spots).bit_length() - 1
    killers = attacker_legal & conflict[lo]
    if not killers:
        return 0
    hi = target_spots.bit_length() - 1
    if hi != lo:
        killers &= conflict[hi]
        if not killers:
            return 0
    tmp = target_spots ^ (1 << lo)
    if hi != lo:
        tmp ^= (1 << hi)
    while tmp and killers:
        b = tmp & -tmp
        killers &= conflict[b.bit_length() - 1]
        tmp ^= b
    return killers


def _remaining_capacity(next_tick, hand_len, refill_tick, stock_sum, rounds=200, wait=3):
    end_tick = rounds - 2
    slots = 0
    rem = stock_sum
    plates_after = 0
    last_place = next_tick - 1

    if hand_len > 0:
        if next_tick <= end_tick:
            usable = min(hand_len, end_tick - next_tick + 1)
            slots += usable
            last_place = next_tick + usable - 1
        rf = next_tick + hand_len + wait
    else:
        rf = refill_tick if refill_tick > 0 else rounds + 10
        if rf < next_tick:
            rf = next_tick

    while rf <= end_tick and rem > 0:
        sz = 6 if rem >= 6 else rem
        usable = min(sz, end_tick - rf + 1)
        slots += usable
        last_place = rf + usable - 1
        rem -= sz
        plates_after += 1
        rf += sz + wait

    slack = end_tick - last_place
    return slots, plates_after, slack


def _marginal_slot_value(stock, hand, slots):
    if slots <= 0:
        return 0.0
    counts = list(stock)
    for k in hand:
        counts[k] += 1
    rem = slots
    last_v = 26.0
    for k in BY_VAL:
        c = counts[k]
        if c <= 0:
            continue
        last_v = float(VAL[k])
        if c >= rem:
            return last_v
        rem -= c
    return last_v


def _block_value(next_tick, hand, refill_tick, stock, rounds=200, wait=3):
    hand_len = len(hand)
    if next_tick > rounds - 2:
        return 0.0
    if hand_len > 0 and next_tick + hand_len + wait > rounds - 2:
        if not any(next_tick + TIME[k] <= rounds for k in hand):
            return 0.0
    stock_sum = sum(stock)
    s0, _, slack0 = _remaining_capacity(next_tick, hand_len, refill_tick, stock_sum, rounds, wait)
    if s0 == 0:
        return 0.0
    mv = _marginal_slot_value(stock, hand, s0)
    s1, _, _ = _remaining_capacity(next_tick + 1, hand_len, refill_tick + (1 if hand_len == 0 else 0), stock_sum, rounds, wait)
    if s1 < s0:
        return mv * 1.05
    if slack0 <= 1:
        return mv * 0.90
    if slack0 == 2:
        return mv * 0.80
    return mv * 0.72


def _lockout_eval(board, hand, f_arr, start_d, tick, rounds, bv, seq_pack_w=0.0):
    if not hand or bv <= 0.0:
        return 0.0, 0.0, False
    masks = board.masks
    conflict = board.conflict
    horizon = len(f_arr)
    if start_d >= horizon:
        return 0.0, 0.0, False
    f0 = f_arr[start_d]

    distinct = set(hand)
    first_open = {}
    fit_start = {}
    any_legal_now = False

    for k in distinct:
        mk = masks[k]
        c0 = (mk & f0).bit_count()
        fit_start[k] = c0
        if c0 > 0:
            any_legal_now = True
            first_open[k] = start_d
        else:
            w = horizon
            for d in range(start_d + 1, horizon):
                if mk & f_arr[d]:
                    w = d
                    break
            first_open[k] = w

    # Exact sequential scheduling lower bound (also catches multi-item endgame deadline collisions!)
    if tick >= rounds - 16:
        # Order by (first_open, tightest deadline)
        sched = sorted(hand, key=lambda k: (first_open[k], rounds - TIME[k]))
        cur = start_d
        exact_blocks = 0
        deadline_loss = 0.0
        for k in sched:
            w = first_open[k]
            if w > cur:
                exact_blocks += (w - cur)
                cur = w
            place_t = tick + cur
            if tick + start_d + TIME[k] <= rounds and place_t + TIME[k] > rounds:
                deadline_loss += VAL[k] * 0.95
            cur += 1
    else:
        waits = sorted(first_open[k] for k in hand)
        cur = start_d
        exact_blocks = 0
        for w in waits:
            if w > cur:
                exact_blocks += (w - cur)
                cur = w
            cur += 1
        deadline_loss = 0.0

    # Full-horizon 2-piece sequential pack check (one-pocket trap detector!)
    pack_pen = 0.0
    if seq_pack_w > 0.0 and len(hand) >= 2 and start_d + 1 < horizon:
        bigs = [k for k in hand if k in BIG_SET]
        if len(bigs) >= 2:
            bigs.sort(key=lambda k: HARDNESS[k], reverse=True)
            k1, k2 = bigs[0], bigs[1]
            m1 = masks[k1] & f0
            if m1 and fit_start[k2] > 0:
                i1_a = m1.bit_length() - 1
                i1_b = (m1 & -m1).bit_length() - 1
                mk2 = masks[k2]
                t1 = TIME[k1]
                best_open = horizon
                for i1 in (i1_a, i1_b) if i1_a != i1_b else (i1_a,):
                    not_c1 = ~conflict[i1]
                    d_op = horizon
                    for d in range(start_d + 1, horizon):
                        fd = (f_arr[d] & not_c1) if (d < start_d + t1) else f_arr[d]
                        if mk2 & fd:
                            d_op = d
                            break
                    if d_op < best_open:
                        best_open = d_op
                        if best_open == start_d + 1:
                            break
                extra_w = best_open - (start_d + 1)
                if extra_w > 0:
                    n_easy = sum(1 for k in hand if k not in BIG_SET)
                    if extra_w > n_easy:
                        pack_pen += (extra_w - n_easy) * bv * 0.72 * seq_pack_w
                    else:
                        pack_pen += 0.22 * bv * seq_pack_w

    frag_pen = 0.0
    mob = 0.0
    for k in hand:
        c0 = fit_start[k]
        if tick + start_d + TIME[k] > rounds:
            continue
        if c0 == 0:
            if k in HUGE_SET:
                frag_pen += 2.8
            elif k in LARGE_SET:
                frag_pen += 1.4
        elif c0 == 1:
            frag_pen += (3.5 if k in HUGE_SET else (2.4 if k in LARGE_SET else 1.2))
        elif c0 <= 3:
            frag_pen += (1.6 if k in HUGE_SET else (0.9 if k in LARGE_SET else 0.4))
        elif c0 <= 6:
            frag_pen += (0.45 if k in HUGE_SET else 0.15)
        else:
            mob += min(c0, 26) * (0.09 if k in HUGE_SET else (0.06 if k in LARGE_SET else 0.03))

    loss = exact_blocks * bv + pack_pen + frag_pen + deadline_loss
    return loss, mob, (not any_legal_now)


def draft(v, board):
    _ensure_init(board)
    me = v.player
    tick = v.tick
    rounds = v.rules.rounds
    wait = v.rules.wait
    stock = list(v.stocks[me])
    total_stock = sum(stock)
    need = min(6, total_stock)
    if need == 0:
        return []

    f_arr = _free_timeline(board, v.grill, tick, horizon=5)
    masks = board.masks
    fit0 = [(masks[k] & f_arr[0]).bit_count() for k in range(N_KINDS)]
    fit1 = [(masks[k] & f_arr[1]).bit_count() for k in range(N_KINDS)]
    fit2 = [(masks[k] & f_arr[2]).bit_count() for k in range(N_KINDS)]

    # --- ENDGAME DRAFT: last scoring plate ---
    if tick + need + wait > rounds - 2:
        score_slots = max(0, min(need, (rounds - 2) - tick + 1))
        chosen = []
        avail = stock[:]
        slot_used = [False] * score_slots
        for k in BY_VAL:
            t_k = TIME[k]
            while avail[k] > 0:
                placed = False
                for j in range(score_slots - 1, -1, -1):
                    if not slot_used[j] and tick + j + t_k <= rounds:
                        if fit0[k] == 0 and fit1[k] == 0 and j <= 1:
                            continue
                        slot_used[j] = True
                        chosen.append(k)
                        avail[k] -= 1
                        placed = True
                        break
                if not placed:
                    break
        if len(chosen) < score_slots:
            for k in BY_VAL:
                while len(chosen) < score_slots and avail[k] > 0 and tick + TIME[k] <= rounds:
                    chosen.append(k)
                    avail[k] -= 1
        if len(chosen) < need:
            for k in (1, 11, 6, 3, 5, 10, 8, 7, 4, 0, 9, 2):
                while len(chosen) < need and avail[k] > 0:
                    chosen.append(k)
                    avail[k] -= 1
        return chosen[:need]

    # --- NORMAL / PRE-ENDGAME DRAFT ---
    slots_left, plates_after, slack = _remaining_capacity(tick, 0, tick, total_stock, rounds, wait)
    plates_total = plates_after + 1

    target = [0] * N_KINDS
    rem_slots = slots_left
    for k in (11, 1, 5, 6, 10):
        take = min(stock[k], rem_slots)
        target[k] = take
        rem_slots -= take

    if rem_slots > 0:
        want_tiny_total = min(rem_slots, plates_total)
        take9 = min(stock[9], (want_tiny_total * 11 + 10) // 20)
        target[9] += take9
        rem_slots -= take9
        take2 = min(stock[2], want_tiny_total - take9, rem_slots)
        target[2] += take2
        rem_slots -= take2
        rem_tiny_need = want_tiny_total - (target[9] + target[2])
        if rem_tiny_need > 0 and rem_slots > 0:
            for tk in (9, 2):
                ex = min(stock[tk] - target[tk], rem_tiny_need, rem_slots)
                target[tk] += ex
                rem_tiny_need -= ex
                rem_slots -= ex

    for k in (3, 7, 8, 4, 0, 9, 2):
        if rem_slots <= 0:
            break
        take = min(stock[k] - target[k], rem_slots)
        if take > 0:
            target[k] += take
            rem_slots -= take

    occ_now = sum(AREA[m.kind] for _, m, _ in v.grill) / 201.06

    wagyu_plates = max(1, plates_total - (3 if plates_total >= 5 else (2 if plates_total >= 3 else 1)))
    huge_plates = max(1, plates_total - (2 if plates_total >= 4 else (1 if plates_total >= 2 else 0)))
    long_plates = max(1, plates_total - (2 if plates_total >= 4 else (1 if plates_total >= 3 else 0)))

    rem_huge = target[11] + target[1]
    ideal_huge = (rem_huge + huge_plates - 1) // huge_plates

    if occ_now > 0.54 and fit0[11] == 0 and fit0[1] == 0 and plates_total >= 5:
        max_huge = min(1, ideal_huge)
    else:
        max_huge = max(2, ideal_huge) if rem_huge > huge_plates else min(2, max(1, ideal_huge))
    if ideal_huge <= 2:
        max_huge = min(max_huge, 2)

    urgent = []
    if plates_total <= 4:
        next_rf = tick + 10
        for k in (11, 5, 1, 10, 6):
            if target[k] > 0:
                future_cap = max(0, (rounds - TIME[k]) - next_rf + 1)
                if target[k] > future_cap:
                    urgent.append((k, target[k] - future_cap))

    chosen = []
    avail = stock[:]
    rem_tgt = target[:]
    huge_cnt = 0
    big_cnt = 0
    tiny_cnt = 0

    def add_item(k):
        nonlocal huge_cnt, big_cnt, tiny_cnt
        chosen.append(k)
        avail[k] -= 1
        if rem_tgt[k] > 0:
            rem_tgt[k] -= 1
        if k in HUGE_SET:
            huge_cnt += 1
        if k in BIG_SET:
            big_cnt += 1
        if k in TINY_SET:
            tiny_cnt += 1

    for k, cnt in urgent:
        for _ in range(cnt):
            if len(chosen) < need and avail[k] > 0 and (fit0[k] > 0 or fit1[k] > 0 or fit2[k] > 0):
                add_item(k)

    want_tiny = 1
    if occ_now > 0.50 and (rem_tgt[2] + rem_tgt[9]) > plates_total:
        want_tiny = 2
    while tiny_cnt < want_tiny and len(chosen) < need:
        best_t = -1
        best_ts = -1e9
        for k in (9, 2):
            if rem_tgt[k] <= 0 or avail[k] <= 0:
                continue
            sc = VAL[k] + (rem_tgt[k] / max(1, plates_total)) * 4.5
            if k == 2 and (occ_now > 0.34 or fit0[9] < 8):
                sc += 2.5
            if fit0[k] == 0:
                sc -= 7.0
            sc -= chosen.count(k) * 4.0
            if sc > best_ts:
                best_ts = sc
                best_t = k
        if best_t < 0:
            break
        add_item(best_t)

    while len(chosen) < need:
        best_k = -1
        best_sc = -1e9
        has_tgt = any(rem_tgt[k] > 0 and avail[k] > 0 for k in range(N_KINDS))
        for k in range(N_KINDS):
            if avail[k] <= 0:
                continue
            if has_tgt and rem_tgt[k] <= 0:
                continue

            is_huge = k in HUGE_SET
            is_big = k in BIG_SET
            is_tiny = k in TINY_SET

            if k in (11, 5):
                denom = wagyu_plates
            elif k == 1:
                denom = huge_plates
            elif k in (10, 6):
                denom = long_plates
            else:
                denom = plates_total
            q_ratio = rem_tgt[k] / max(1, denom)

            sc = q_ratio * 24.0 + VAL[k] * 0.35

            if is_huge:
                if huge_cnt >= max_huge:
                    sc -= 40.0
                elif huge_cnt == 0 and rem_huge > 0:
                    sc += 8.0
                if k == 11:
                    sc += 2.5

            if is_big and big_cnt >= 4 and occ_now > 0.32:
                sc -= 14.0

            if is_tiny and tiny_cnt >= want_tiny:
                sc -= 14.0

            f0, f1, f2 = fit0[k], fit1[k], fit2[k]
            if f0 == 0 and f1 == 0 and f2 == 0:
                sc -= 35.0
            elif f0 == 0 and f1 == 0:
                sc -= 12.0
            elif f0 == 0:
                sc -= 4.0 if is_huge else 2.0

            cnt_k = chosen.count(k)
            if is_huge:
                sc -= cnt_k * 16.0
            elif k in LARGE_SET:
                sc -= cnt_k * 7.5
            else:
                sc -= cnt_k * 3.5

            if sc > best_sc:
                best_sc = sc
                best_k = k

        if best_k < 0:
            for k in BY_VAL:
                if avail[k] > 0:
                    best_k = k
                    break
        add_item(best_k)

    if not any(fit0[k] > 0 for k in chosen):
        for k in (2, 9, 0, 4, 7, 8, 3, 10, 5, 6, 1, 11):
            if stock[k] > 0 and fit0[k] > 0:
                worst_idx = min(range(len(chosen)), key=lambda idx: (fit1[chosen[idx]], VAL[chosen[idx]]))
                chosen[worst_idx] = k
                break

    return chosen


def _remove_one(plate_tup, kind):
    lst = list(plate_tup)
    lst.remove(kind)
    return tuple(lst)


def _hand_mask(masks, plate):
    m = 0
    for k in set(plate):
        m |= masks[k]
    return m


def _kind_order_bonus(k, free0, masks, tick, rounds, is_last, pure_blocker=False):
    t_k = TIME[k]
    v_k = VAL[k]
    rem_ticks = rounds - tick
    if pure_blocker:
        return AREA[k] * 0.4 + t_k * 0.5
    if t_k > rem_ticks:
        return -150.0

    bonus = 0.0
    dl_slack = rem_ticks - t_k
    if dl_slack == 0:
        bonus += v_k * 1.55
    elif dl_slack == 1:
        bonus += v_k * 0.72
    elif dl_slack == 2:
        bonus += v_k * 0.25

    if not is_last:
        if k in HUGE_SET:
            bonus += 6.8 + (v_k - 50) * 0.08
            fit_k = (free0 & masks[k]).bit_count()
            if fit_k <= 6:
                bonus += 5.5
            elif fit_k <= 14:
                bonus += 2.0
        elif k in LARGE_SET:
            bonus += 4.0 + (v_k - 30) * 0.06
            fit_k = (free0 & masks[k]).bit_count()
            if fit_k <= 6:
                bonus += 3.0
        elif k in TINY_SET:
            bonus -= 5.2 if k == 2 else 3.8
        else:
            bonus += 0.5
    return bonus


def _select_ply2_cands(board, plate, free0, target_mask, self_mask, ko_all, ko_hard, is_last, tick, rounds, limit=14):
    masks = board.masks
    conflict = board.conflict
    r2_arr = _MOVE_R2
    distinct = sorted(set(plate), key=lambda k: VAL[k], reverse=True)
    has_scorable = any(tick + TIME[k] <= rounds and (masks[k] & free0) for k in distinct)

    cands = []
    seen = set()

    def add_idx(idx):
        if idx >= 0 and idx not in seen:
            seen.add(idx)
            cands.append(idx)

    if ko_all:
        m = ko_all
        ko1 = ko2 = -1
        sl1 = sl2 = 10**9
        cnt = 0
        while m and cnt < 20:
            b = m & -m
            idx = b.bit_length() - 1
            m ^= b
            cnt += 1
            sl = (conflict[idx] & self_mask).bit_count() if self_mask else 0
            if sl < sl1:
                sl2, ko2 = sl1, ko1
                sl1, ko1 = sl, idx
            elif sl < sl2:
                sl2, ko2 = sl, idx
        add_idx(ko1)
        add_idx(ko2)
        add_idx((ko_all & -ko_all).bit_length() - 1)
    if ko_hard:
        add_idx((ko_hard & -ko_hard).bit_length() - 1)
        add_idx(ko_hard.bit_length() - 1)

    scored_all = []
    for k in distinct:
        if has_scorable and tick + TIME[k] > rounds:
            continue
        km = masks[k] & free0
        if not km:
            continue
        rem = _remove_one(plate, k)
        rh = any(rk in HUGE_SET for rk in rem)
        rl = any(rk in LARGE_SET for rk in rem)
        next_ov = max(0, TIME[k] - (len(plate) + 3))
        if is_last and next_ov == 0:
            self_w = 0.0
        elif not rh and not rl and next_ov == 0:
            self_w = 0.20
        elif not rh:
            self_w = 0.72
        else:
            self_w = 1.45
        vk_b = VAL[k] * 0.14
        r2_w = 0.25 if rh else -0.05

        b1_i = b2_i = b3_i = -1
        b1_v = b2_v = b3_v = -1e18
        k1_i = k2_i = -1
        k1_v = k2_v = -1
        p1_i = p2_i = -1
        p1_v = p2_v = -1e18

        m = km
        if target_mask and self_w > 0.0 and self_mask:
            while m:
                b = m & -m
                idx = b.bit_length() - 1
                m ^= b
                ci = conflict[idx]
                okill = (ci & target_mask).bit_count()
                sloss = (ci & self_mask).bit_count()
                r2 = r2_arr[idx]
                bal = okill * 1.15 - sloss * self_w + r2 * r2_w
                if bal > b1_v:
                    b3_v, b3_i = b2_v, b2_i
                    b2_v, b2_i = b1_v, b1_i
                    b1_v, b1_i = bal, idx
                elif bal > b2_v:
                    b3_v, b3_i = b2_v, b2_i
                    b2_v, b2_i = bal, idx
                elif bal > b3_v:
                    b3_v, b3_i = bal, idx
                if okill > k1_v:
                    k2_v, k2_i = k1_v, k1_i
                    k1_v, k1_i = okill, idx
                elif okill > k2_v:
                    k2_v, k2_i = okill, idx
                pk = -sloss + r2 * 0.25
                if pk > p1_v:
                    p2_v, p2_i = p1_v, p1_i
                    p1_v, p1_i = pk, idx
                elif pk > p2_v:
                    p2_v, p2_i = pk, idx
        elif target_mask:
            while m:
                b = m & -m
                idx = b.bit_length() - 1
                m ^= b
                okill = (conflict[idx] & target_mask).bit_count()
                if okill > b1_v:
                    b3_v, b3_i = b2_v, b2_i
                    b2_v, b2_i = b1_v, b1_i
                    b1_v, b1_i = okill, idx
                elif okill > b2_v:
                    b3_v, b3_i = b2_v, b2_i
                    b2_v, b2_i = okill, idx
                elif okill > b3_v:
                    b3_v, b3_i = okill, idx
        else:
            b1_i = km.bit_length() - 1
            b1_v = 0.0
            b2_i = (km & -km).bit_length() - 1
            b2_v = -1.0

        if b1_i >= 0:
            scored_all.append((b1_v + vk_b, b1_i))
        if b2_i >= 0:
            scored_all.append((b2_v + vk_b - 0.3, b2_i))
        if b3_i >= 0:
            scored_all.append((b3_v + vk_b - 0.6, b3_i))
        if k1_i >= 0:
            scored_all.append((k1_v * 1.05 + vk_b * 0.7, k1_i))
        if k2_i >= 0:
            scored_all.append((k2_v * 1.00 + vk_b * 0.6, k2_i))
        if p1_i >= 0:
            scored_all.append((b1_v * 0.80 + vk_b, p1_i))
        if p2_i >= 0:
            scored_all.append((b1_v * 0.74 + vk_b, p2_i))

    scored_all.sort(reverse=True)
    for _, idx in scored_all:
        add_idx(idx)
        if len(cands) >= limit:
            break

    if not cands:
        for k in distinct:
            km = masks[k] & free0
            if km:
                add_idx((km & -km).bit_length() - 1)
                add_idx(km.bit_length() - 1)

    return cands[:limit]


def _select_ply3_cands(board, plate, free0, target_mask, self_mask, ko_all, tick, rounds, limit=8):
    masks = board.masks
    conflict = board.conflict
    distinct = sorted(set(plate), key=lambda k: VAL[k], reverse=True)
    has_scorable = any(tick + TIME[k] <= rounds and (masks[k] & free0) for k in distinct)

    cands = []
    seen = set()

    def add_idx(idx):
        if idx >= 0 and idx not in seen:
            seen.add(idx)
            cands.append(idx)

    if ko_all:
        add_idx((ko_all & -ko_all).bit_length() - 1)
        add_idx(ko_all.bit_length() - 1)
        if len(cands) >= limit:
            return cands[:limit]

    scored = []
    for k in distinct:
        if has_scorable and tick + TIME[k] > rounds:
            continue
        km = masks[k] & free0
        if not km:
            continue
        vk = VAL[k]
        if target_mask:
            k1_i = k2_i = -1
            k1_v = k2_v = -1
            b1_i = b2_i = -1
            b1_v = b2_v = -1e18
            m = km
            if self_mask:
                while m:
                    b = m & -m
                    idx = b.bit_length() - 1
                    m ^= b
                    ci = conflict[idx]
                    okill = (ci & target_mask).bit_count()
                    if okill > k1_v:
                        k2_v, k2_i = k1_v, k1_i
                        k1_v, k1_i = okill, idx
                    elif okill > k2_v:
                        k2_v, k2_i = okill, idx
                    bal = okill * 1.15 - (ci & self_mask).bit_count() * 0.72
                    if bal > b1_v:
                        b2_v, b2_i = b1_v, b1_i
                        b1_v, b1_i = bal, idx
                    elif bal > b2_v:
                        b2_v, b2_i = bal, idx
            else:
                while m:
                    b = m & -m
                    idx = b.bit_length() - 1
                    m ^= b
                    okill = (conflict[idx] & target_mask).bit_count()
                    if okill > k1_v:
                        k2_v, k2_i = k1_v, k1_i
                        k1_v, k1_i = okill, idx
                    elif okill > k2_v:
                        k2_v, k2_i = okill, idx
            if k1_i >= 0:
                scored.append((k1_v * 1.12 + vk * 0.08, k1_i))
            if k2_i >= 0:
                scored.append((k2_v * 1.06 + vk * 0.06, k2_i))
            if b1_i >= 0:
                scored.append((b1_v + vk * 0.12, b1_i))
            if b2_i >= 0:
                scored.append((b2_v + vk * 0.10 - 0.5, b2_i))
            scored.append((vk * 0.05, km.bit_length() - 1))
        else:
            scored.append((vk, km.bit_length() - 1))
            scored.append((vk - 1.0, (km & -km).bit_length() - 1))

    scored.sort(reverse=True)
    for _, idx in scored:
        add_idx(idx)
        if len(cands) >= limit:
            break

    if not cands:
        for k in distinct:
            km = masks[k] & free0
            if km:
                add_idx((km & -km).bit_length() - 1)
                add_idx(km.bit_length() - 1)

    return cands[:limit]


def _select_root_candidates(board, plate, free0, opp_mask, opp_hard_mask, self_mask,
                            my_has_rem_huge, my_has_rem_large, kind_bonus, is_last, tick, rounds, limit=34):
    masks = board.masks
    conflict = board.conflict
    distinct = sorted(set(plate), key=lambda k: VAL[k], reverse=True)
    n_dist = len(distinct)
    per_kind = max(6, limit // max(1, n_dist))

    has_scorable = any(tick + TIME[k] <= rounds and (masks[k] & free0) for k in distinct)

    full_l = 0
    for k in distinct:
        full_l |= (masks[k] & free0)
    ko_all = _exact_one_move_killers(conflict, full_l, opp_mask) if opp_mask else 0
    ko_hard = _exact_one_move_killers(conflict, full_l, opp_hard_mask) if opp_hard_mask else 0

    chosen_scored = []
    seen = set()

    for k in distinct:
        kmask = masks[k] & free0
        if not kmask:
            continue
        scorable = (tick + TIME[k] <= rounds)
        k_limit = per_kind if (scorable or not has_scorable) else 2
        t_k = TIME[k]
        rh = my_has_rem_huge[k]
        rl = my_has_rem_large[k]
        next_overlap = max(0, t_k - (len(plate) + 3))
        kb = kind_bonus[k]

        if is_last and next_overlap == 0:
            self_w = 0.0
        elif not rh and not rl and next_overlap == 0:
            self_w = 0.20
        elif not rh:
            self_w = 0.72
        else:
            self_w = 1.45

        scored = []
        m = kmask
        while m:
            bit = m & -m
            i = bit.bit_length() - 1
            m ^= bit
            ci = conflict[i]
            opp_kill = (ci & opp_mask).bit_count() if opp_mask else 0
            self_loss = (ci & self_mask).bit_count() if (self_w > 0.0 and self_mask) else 0
            r2 = _MOVE_R2[i]
            is_ko_all = 1 if (ko_all >> i & 1) else 0
            is_ko_hard = 1 if (ko_hard >> i & 1) else 0
            bal = opp_kill * 1.15 - self_loss * self_w + r2 * (0.25 if rh else -0.05)
            g_prio = kb + bal * 0.08 + is_ko_all * 35.0 + is_ko_hard * 10.0
            scored.append((g_prio, bal, opp_kill, -self_loss, r2, i))

        k_ko = kmask & (ko_all | ko_hard)
        if k_ko:
            ko_items = [x for x in scored if (k_ko >> x[5] & 1)]
            ko_items.sort(key=lambda x: (1 if (ko_all >> x[5] & 1) else 0, x[3], x[2]), reverse=True)
            for item in ko_items[:3]:
                if item[5] not in seen:
                    seen.add(item[5])
                    chosen_scored.append((item[0], item[5]))

        scored.sort(key=lambda x: x[1], reverse=True)
        for item in scored[:max(2, k_limit - 3)]:
            if item[5] not in seen:
                seen.add(item[5])
                chosen_scored.append((item[0], item[5]))

        if opp_mask:
            scored.sort(key=lambda x: (x[2], x[3]), reverse=True)
            for item in scored[:2]:
                if item[5] not in seen:
                    seen.add(item[5])
                    chosen_scored.append((item[0], item[5]))

        if self_w > 0.0:
            scored.sort(key=lambda x: (x[3], x[4], x[2]), reverse=True)
            for item in scored[:2]:
                if item[5] not in seen:
                    seen.add(item[5])
                    chosen_scored.append((item[0], item[5]))

    chosen_scored.sort(reverse=True)
    return [i for _, i in chosen_scored[:limit + 4]]


def choose(v, board, legal):
    _ensure_init(board)
    t_start = time.perf_counter()
    # Hard safety cutoff at 105ms (>2.3x headroom under 250ms limit!)
    time_limit = t_start + 0.105

    me = v.player
    opp = 1 - me
    tick = v.tick
    rounds = v.rules.rounds
    wait = v.rules.wait

    if (legal & (legal - 1)) == 0:
        return board.moves[legal.bit_length() - 1]

    my_plate = v.plates[me]
    opp_plate = v.plates[opp]
    is_last = (len(my_plate) == 1)
    opp_moves_this_tick = (v.first == me)

    horizon = 8
    f_base = _free_timeline(board, v.grill, tick, horizon=horizon)
    masks = board.masks
    conflict = board.conflict

    my_bv = _block_value(tick, my_plate, v.refill[me], v.stocks[me], rounds, wait)
    opp_next_tick = tick if opp_moves_this_tick else tick + 1
    opp_bv = _block_value(opp_next_tick, opp_plate, v.refill[opp], v.stocks[opp], rounds, wait)
    pure_blocker = (my_bv <= 0.0)

    distinct_my = set(my_plate)
    my_rem_by_kind = {}
    my_has_rem_huge = {}
    my_has_rem_large = {}
    my_rem_mask_by_kind = {}
    for k in distinct_my:
        rem = _remove_one(my_plate, k)
        my_rem_by_kind[k] = rem
        my_has_rem_huge[k] = False if pure_blocker else any(rk in HUGE_SET for rk in rem)
        my_has_rem_large[k] = False if pure_blocker else any(rk in LARGE_SET for rk in rem)
        my_rem_mask_by_kind[k] = _hand_mask(masks, rem)

    opp_hand_mask = 0
    opp_hard_mask = 0
    if opp_plate:
        for ok in set(opp_plate):
            if opp_next_tick + TIME[ok] <= rounds or opp_bv <= 0.0:
                opp_hand_mask |= masks[ok]
                if ok in BIG_SET or opp_next_tick + TIME[ok] >= rounds - 1:
                    opp_hard_mask |= masks[ok]
        if opp_hand_mask == 0:
            opp_hand_mask = _hand_mask(masks, opp_plate)
        f_opp_ref = f_base[0] if opp_moves_this_tick else f_base[1]
        opp_target_mask = opp_hand_mask & f_opp_ref
        opp_hard_target = opp_hard_mask & f_opp_ref
    else:
        opp_rf_d = v.refill[opp] - tick
        if 1 <= opp_rf_d < horizon:
            opp_target_mask = _BIG_MASK & f_base[opp_rf_d]
            opp_hard_target = _HUGE_MASK & f_base[opp_rf_d]
        else:
            opp_target_mask = _BIG_MASK & f_base[3]
            opp_hard_target = _HUGE_MASK & f_base[3]

    if not is_last and not pure_blocker:
        my_hand_mask = _hand_mask(masks, my_plate)
        self_target_mask = my_hand_mask & f_base[1]
    else:
        self_target_mask = 0 if pure_blocker else (_BIG_MASK & f_base[4])

    kind_bonus = {
        k: _kind_order_bonus(k, f_base[0], masks, tick, rounds, is_last, pure_blocker)
        for k in distinct_my
    }

    cands = _select_root_candidates(
        board, my_plate, legal, opp_target_mask, opp_hard_target,
        self_target_mask, my_has_rem_huge, my_has_rem_large, kind_bonus,
        is_last, tick, rounds, limit=34
    )
    if not cands:
        return board.moves[(legal & -legal).bit_length() - 1]

    opp_full_mask = _hand_mask(masks, opp_plate) if opp_plate else 0
    distinct_opp = set(opp_plate)
    opp_rem_by_kind = {ok: _remove_one(opp_plate, ok) for ok in distinct_opp}
    opp_rem_mask_by_kind = {ok: _hand_mask(masks, opp_rem_by_kind[ok]) for ok in distinct_opp}

    best_i = cands[0]
    best_score = -1e18

    my_next_rf_d = len(my_plate) + wait
    opp_rf_d = (v.refill[opp] - tick) if not opp_plate else (len(opp_plate) + wait + (0 if opp_moves_this_tick else 1))

    # Symmetric zero-sum leaf evaluation (includes 0.50 one-pocket trap credit against opp!)
    def eval_leaf(f_cur, my_r, opp_r, my_d, opp_d):
        v_leaf = 0.0
        if my_r and my_bv > 0.0:
            ml, mm, _ = _lockout_eval(board, my_r, f_cur, my_d, tick, rounds, my_bv, seq_pack_w=1.0)
            v_leaf -= ml * 1.10 - mm * 0.75
        if opp_r and opp_bv > 0.0:
            ol, om, _ = _lockout_eval(board, opp_r, f_cur, opp_d, tick, rounds, opp_bv, seq_pack_w=0.50)
            v_leaf += ol * 1.12 - om * 0.65
        return v_leaf

    for idx_c, i in enumerate(cands):
        if idx_c >= 4 and time.perf_counter() >= time_limit:
            break

        k = _MOVE_KIND[i]
        t_k = _MOVE_TIME[i]
        ci = conflict[i]
        not_ci = ~ci
        my_rem = my_rem_by_kind[k]
        my_rem_mask = my_rem_mask_by_kind[k]

        f_a = _apply_move(f_base, 0, t_k, not_ci)

        base_sc = kind_bonus[k]

        if not pure_blocker and t_k > my_next_rf_d and tick + my_next_rf_d <= rounds - 2:
            ov = min(t_k - my_next_rf_d, 4)
            d_rf = min(horizon - 1, my_next_rf_d)
            base_sc -= (ci & _BIG_MASK & f_base[d_rf]).bit_count() * 0.03 * ov

        if opp_bv > 0.0 and 1 <= opp_rf_d < t_k and tick + opp_rf_d <= rounds - 2:
            ov_opp = min(t_k - opp_rf_d, 4)
            d_orf = min(horizon - 1, opp_rf_d)
            base_sc += (ci & _HUGE_MASK & f_base[d_orf]).bit_count() * 0.06 * ov_opp

        if my_has_rem_huge[k]:
            base_sc += _MOVE_R2[i] * 0.06 - (ci & f_base[1] & my_rem_mask).bit_count() * 0.035
        elif not my_has_rem_large[k]:
            base_sc += (ci & _BIG_MASK & f_base[1]).bit_count() * 0.04

        alpha_sub = best_score - base_sc

        # ==========================================================
        # CASE 1: WE MOVE FIRST AT TICK t -> ME(t) -> OPP(t) -> OPP(t+1) [+ 4-ply ME(t+1) trap!]
        # ==========================================================
        if opp_moves_this_tick:
            if opp_plate:
                opp_legal0 = opp_full_mask & f_a[0]
                if opp_legal0 == 0:
                    opp_legal1 = opp_full_mask & f_a[1]
                    if opp_legal1 == 0 or opp_bv <= 0.0:
                        opp_loss, opp_mob, _ = _lockout_eval(board, opp_plate, f_a, 0, tick, rounds, opp_bv, seq_pack_w=0.50)
                        sub_sc = opp_loss * 1.14 - opp_mob * 0.55
                        if my_rem and my_bv > 0.0:
                            ml, mm, _ = _lockout_eval(board, my_rem, f_a, 1, tick, rounds, my_bv, seq_pack_w=1.0)
                            sub_sc -= ml * 1.10 - mm * 0.75
                    else:
                        my_t1 = my_rem_mask & f_a[1]
                        k_j1 = _exact_one_move_killers(conflict, opp_legal1, my_t1) if (my_t1 and my_bv > 0.0) else 0
                        opp_c1 = _select_ply2_cands(
                            board, opp_plate, f_a[1], my_t1, opp_full_mask & f_a[2],
                            k_j1, 0, len(opp_plate) == 1, tick + 1, rounds, limit=10
                        )
                        worst1 = 1e18
                        for j1 in opp_c1:
                            ok1 = _MOVE_KIND[j1]
                            ot1 = _MOVE_TIME[j1]
                            f_b1 = _apply_move(f_a, 1, ot1, ~conflict[j1])
                            opp_r1 = opp_rem_by_kind[ok1]
                            v1 = opp_bv * 1.14
                            if tick + 1 + ot1 > rounds and opp_bv > 0.0:
                                v1 += 42.0
                            v1 += eval_leaf(f_b1, my_rem, opp_r1, 1, 2)
                            # Exact 4-ply offensive trap: ME(t+1) knocks out opp_r1 at t+2!
                            if opp_r1 and my_rem and opp_bv > 0.0:
                                opp_t2 = opp_rem_mask_by_kind[ok1] & f_b1[2]
                                if opp_t2:
                                    my_l1 = my_rem_mask & f_b1[1]
                                    if my_l1 and _exact_one_move_killers(conflict, my_l1, opp_t2):
                                        v1 += opp_bv * 0.65
                            if v1 < worst1:
                                worst1 = v1
                                if worst1 <= alpha_sub:
                                    break
                        sub_sc = worst1 if worst1 < 1e17 else (opp_bv * 1.14)
                else:
                    my_t1_mask = my_rem_mask & f_a[1]
                    k_j0 = _exact_one_move_killers(conflict, opp_legal0, my_t1_mask) if (my_t1_mask and my_bv > 0.0) else 0
                    opp_cands = _select_ply2_cands(
                        board, opp_plate, f_a[0], my_t1_mask, opp_full_mask & f_a[1],
                        k_j0, 0, len(opp_plate) == 1, tick, rounds, limit=14
                    )

                    worst_for_me = 1e18
                    aborted = False
                    for j_idx, j in enumerate(opp_cands):
                        if idx_c >= 4 and j_idx >= 3 and time.perf_counter() >= time_limit:
                            aborted = True
                            break
                        ok = _MOVE_KIND[j]
                        ot = _MOVE_TIME[j]
                        f_b = _apply_move(f_a, 0, ot, ~conflict[j])
                        opp_rem = opp_rem_by_kind[ok]
                        ply2_bonus = 0.0
                        if opp_bv > 0.0:
                            if tick + ot > rounds:
                                ply2_bonus = 42.0
                            elif tick + ot == rounds:
                                ply2_bonus = -VAL[ok] * 0.25

                        if opp_rem:
                            opp_rem_m = opp_rem_mask_by_kind[ok]
                            opp_l1 = opp_rem_m & f_b[1]
                            if opp_l1 == 0:
                                val = ply2_bonus + eval_leaf(f_b, my_rem, opp_rem, 1, 1)
                            else:
                                my_t1_s = my_rem_mask & f_b[1]
                                k_j1 = _exact_one_move_killers(conflict, opp_l1, my_t1_s) if (my_t1_s and my_bv > 0.0) else 0
                                opp_c1 = _select_ply3_cands(
                                    board, opp_rem, f_b[1], my_t1_s, opp_rem_m & f_b[2],
                                    k_j1, tick + 1, rounds, limit=7
                                )
                                worst3 = 1e18
                                for j1 in opp_c1:
                                    ok1 = _MOVE_KIND[j1]
                                    ot1 = _MOVE_TIME[j1]
                                    f_c = _apply_move(f_b, 1, ot1, ~conflict[j1])
                                    opp_r2 = _remove_one(opp_rem, ok1)
                                    v3 = ply2_bonus
                                    if opp_bv > 0.0:
                                        if tick + 1 + ot1 > rounds:
                                            v3 += 40.0
                                        elif tick + 1 + ot1 == rounds:
                                            v3 -= VAL[ok1] * 0.20
                                    v3 += eval_leaf(f_c, my_rem, opp_r2, 1, 2)
                                    # Exact 4-ply offensive trap: ME(t+1) knocks out opp_r2 at t+2!
                                    if opp_r2 and my_rem and opp_bv > 0.0:
                                        opp_r2_t2 = _hand_mask(masks, opp_r2) & f_c[2]
                                        if opp_r2_t2:
                                            my_l1 = my_rem_mask & f_c[1]
                                            if my_l1 and _exact_one_move_killers(conflict, my_l1, opp_r2_t2):
                                                v3 += opp_bv * 0.65
                                    if v3 < worst3:
                                        worst3 = v3
                                        if worst3 <= alpha_sub:
                                            break
                                val = worst3 if worst3 < 1e17 else (ply2_bonus + eval_leaf(f_b, my_rem, opp_rem, 1, 1))
                        else:
                            val = ply2_bonus + eval_leaf(f_b, my_rem, (), 1, 2)

                        if val < worst_for_me:
                            worst_for_me = val
                            if worst_for_me <= alpha_sub:
                                break

                    if aborted:
                        break
                    sub_sc = worst_for_me if worst_for_me < 1e17 else 0.0
                    if opp_bv > 0.0:
                        oc = opp_legal0.bit_count()
                        if oc <= 5:
                            sub_sc += (6 - oc) * 1.4
                        if opp_hard_mask:
                            hc = (opp_hard_mask & f_a[0]).bit_count()
                            if hc == 0:
                                sub_sc += 4.2
                            elif hc <= 3:
                                sub_sc += (4 - hc) * 0.9
            else:
                sub_sc = eval_leaf(f_a, my_rem, (), 1, 1)

        # ==========================================================
        # CASE 2: WE MOVE SECOND AT TICK t -> ME(t) -> ME(t+1) -> OPP(t+1) [+ 4-ply OPP(t+2) killer guard!]
        # ==========================================================
        else:
            if my_rem:
                my_l1 = my_rem_mask & f_a[1]
                if my_l1 == 0:
                    sub_sc = eval_leaf(f_a, my_rem, opp_plate, 1, 1)
                else:
                    if opp_plate:
                        opp_t1_mask = opp_full_mask & f_a[1]
                        opp_t1_hard = opp_hard_mask & f_a[1]
                        ko2_all = _exact_one_move_killers(conflict, my_l1, opp_t1_mask)
                        ko2_hard = _exact_one_move_killers(conflict, my_l1, opp_t1_hard)
                    else:
                        d_ref = min(horizon - 1, max(1, opp_rf_d))
                        opp_t1_mask = _BIG_MASK & f_a[d_ref]
                        ko2_all = 0
                        ko2_hard = 0

                    my_c2 = _select_ply2_cands(
                        board, my_rem, f_a[1], opp_t1_mask, my_rem_mask & f_a[2],
                        ko2_all, ko2_hard, len(my_rem) == 1, tick + 1, rounds, limit=14
                    )

                    best_combo = -1e18
                    aborted = False
                    for c2_idx, i2 in enumerate(my_c2):
                        if idx_c >= 4 and c2_idx >= 4 and time.perf_counter() >= time_limit:
                            aborted = True
                            break
                        k2 = _MOVE_KIND[i2]
                        t2 = _MOVE_TIME[i2]
                        f_a2 = _apply_move(f_a, 1, t2, ~conflict[i2])
                        my_rem2 = _remove_one(my_rem, k2)
                        my_rem2_m = _hand_mask(masks, my_rem2) if my_rem2 else 0
                        kb2 = _kind_order_bonus(k2, f_a[1], masks, tick + 1, rounds, len(my_rem) == 1, pure_blocker) * 0.25

                        if opp_plate:
                            opp_l1 = opp_full_mask & f_a2[1]
                            if opp_l1 == 0:
                                ol1, om1, _ = _lockout_eval(board, opp_plate, f_a2, 1, tick, rounds, opp_bv, seq_pack_w=0.50)
                                c_val = kb2 + ol1 * 1.15 - om1 * 0.55 + (5.0 if opp_bv > 0.0 else 0.0)
                                if my_rem2 and my_bv > 0.0:
                                    ml2, mm2, _ = _lockout_eval(board, my_rem2, f_a2, 2, tick, rounds, my_bv, seq_pack_w=1.0)
                                    c_val -= ml2 * 1.08 - mm2 * 0.72
                            else:
                                my_t2_s = my_rem2_m & f_a2[2]
                                k_o1 = _exact_one_move_killers(conflict, opp_l1, my_t2_s) if (my_t2_s and my_bv > 0.0) else 0
                                opp_c1 = _select_ply3_cands(
                                    board, opp_plate, f_a2[1], my_t2_s, opp_full_mask & f_a2[2],
                                    k_o1, tick + 1, rounds, limit=8
                                )
                                alpha_c2 = best_combo - kb2
                                worst_o1 = 1e18
                                for j1 in opp_c1:
                                    ok1 = _MOVE_KIND[j1]
                                    ot1 = _MOVE_TIME[j1]
                                    f_b2 = _apply_move(f_a2, 1, ot1, ~conflict[j1])
                                    opp_r1 = opp_rem_by_kind[ok1]
                                    v3 = 0.0
                                    if opp_bv > 0.0:
                                        if tick + 1 + ot1 > rounds:
                                            v3 += 40.0
                                        elif tick + 1 + ot1 == rounds:
                                            v3 -= VAL[ok1] * 0.20
                                    v3 += eval_leaf(f_b2, my_rem2, opp_r1, 2, 2)
                                    if opp_r1 and my_rem2 and my_bv > 0.0:
                                        my_t2_post = my_rem2_m & f_b2[2]
                                        if my_t2_post:
                                            opp_l2 = opp_rem_mask_by_kind[ok1] & f_b2[2]
                                            if opp_l2 and _exact_one_move_killers(conflict, opp_l2, my_t2_post):
                                                v3 -= my_bv * 0.75
                                    if v3 < worst_o1:
                                        worst_o1 = v3
                                        if worst_o1 <= alpha_c2:
                                            break
                                c_val = kb2 + (worst_o1 if worst_o1 < 1e17 else 0.0)
                        else:
                            c_val = kb2 + eval_leaf(f_a2, my_rem2, (), 2, 2)

                        if c_val > best_combo:
                            best_combo = c_val

                    if aborted:
                        break
                    sub_sc = best_combo if best_combo > -1e17 else eval_leaf(f_a, my_rem, opp_plate, 1, 1)
            else:
                if opp_plate:
                    opp_l1 = opp_full_mask & f_a[1]
                    if opp_l1 == 0 or opp_bv <= 0.0:
                        ol1, om1, _ = _lockout_eval(board, opp_plate, f_a, 1, tick, rounds, opp_bv, seq_pack_w=0.50)
                        sub_sc = ol1 * 1.15 - om1 * 0.60
                    else:
                        opp_c1 = _select_ply2_cands(
                            board, opp_plate, f_a[1], 0, opp_full_mask & f_a[2],
                            0, 0, len(opp_plate) == 1, tick + 1, rounds, limit=10
                        )
                        worst_o1 = 1e18
                        for j1 in opp_c1:
                            ok1 = _MOVE_KIND[j1]
                            ot1 = _MOVE_TIME[j1]
                            f_b1 = _apply_move(f_a, 1, ot1, ~conflict[j1])
                            opp_r1 = opp_rem_by_kind[ok1]
                            v1 = 40.0 if (tick + 1 + ot1 > rounds and opp_bv > 0.0) else 0.0
                            if opp_r1:
                                ol2, om2, _ = _lockout_eval(board, opp_r1, f_b1, 2, tick, rounds, opp_bv, seq_pack_w=0.50)
                                v1 += ol2 * 1.12 - om2 * 0.62
                            if v1 < worst_o1:
                                worst_o1 = v1
                                if worst_o1 <= alpha_sub:
                                    break
                        sub_sc = worst_o1 if worst_o1 < 1e17 else 0.0
                else:
                    sub_sc = 0.0

        sc = base_sc + sub_sc
        if sc > best_score:
            best_score = sc
            best_i = i

    return board.moves[best_i]
