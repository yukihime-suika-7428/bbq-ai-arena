"""炭火对决 AI v12: 基于 v6 稳健落子，优化选盘（肋条移出高分限额防饥饿 + 精确终局选肉）。"""
from math import pi
from engine import MENU, board_for

_B = board_for(8)
_MOVES = _B.moves
_CONFLICT = _B.conflict
_MASKS = _B.masks
_N_MOVES = len(_MOVES)
_ALL_MASK = (1 << _N_MOVES) - 1

_KIND_OF = [m.kind for m in _MOVES]
_VAL_OF = [MENU[m.kind].value for m in _MOVES]
_TIME_OF = [MENU[m.kind].time for m in _MOVES]
_R2_OF = [m.x * m.x + m.y * m.y for m in _MOVES]

_AREA = [f.w * f.h if f.h else pi * f.w * f.w for f in MENU]
_K_VAL = [f.value for f in MENU]
_K_TIME = [f.time for f in MENU]

_HARDNESS = [
    10.0,  # 0: 五花肉 2x4
    38.0,  # 1: 牛排 4x5
    2.0,   # 2: 牛肉粒 r=1
    26.0,  # 3: 肉饼 r=2
    18.0,  # 4: 培根 1x6
    24.0,  # 5: 厚切 3x4
    30.0,  # 6: 羊排 3x5
    16.0,  # 7: 鸡腿排 3x3
    15.0,  # 8: 猪颈肉 2x5
    5.0,   # 9: 牛舌 2x3
    26.0,  # 10: 肋条 2x6
    36.0,  # 11: 和牛 4x4
]

_HIGH_KINDS = (11, 1, 5, 6)       # Top 4 bulky-high meats (~50-58 total -> ~2.6/plate)
_BULKY_KINDS = {1, 11, 6, 3}
_FAST_TINY = {2, 9}
_BIG_POCKET_MASK = _MASKS[11] | _MASKS[1]


def _free_at_ticks(grill, base_tick, count):
    frees = [_ALL_MASK] * count
    for _, m, end in grill:
        if end > base_tick:
            c = ~_CONFLICT[_B.index[m]]
            limit = min(count, end - base_tick)
            for dt in range(limit):
                frees[dt] &= c
    return frees


def _best_packing_move(legal_mask, free_mask):
    best_i = -1
    best_s = -1e18
    m = legal_mask
    while m:
        bit = m & -m
        i = bit.bit_length() - 1
        m ^= bit
        s = _R2_OF[i] * 0.6 - (_CONFLICT[i] & free_mask).bit_count()
        if s > best_s:
            best_s = s
            best_i = i
    return best_i


def _opp_best_move(opp_plate, free_mask, rem_ticks):
    best_i = -1
    best_s = -1e18
    seen_k = set()
    for k in opp_plate:
        if k in seen_k:
            continue
        seen_k.add(k)
        km = free_mask & _MASKS[k]
        if not km:
            continue
        k_base = -5000.0 if _K_TIME[k] > rem_ticks else (_HARDNESS[k] * 4.0 + _K_VAL[k] * 1.2)
        i = _best_packing_move(km, free_mask)
        if i >= 0:
            s = k_base + _R2_OF[i] * 0.5
            if s > best_s:
                best_s = s
                best_i = i
    return best_i


def _simulate_self_blocks(rem_plate, frees_after):
    if not rem_plate:
        return 0
    rem = sorted(rem_plate, key=lambda k: (-_HARDNESS[k], -_K_VAL[k]))
    horizon = len(frees_after)
    sim_frees = list(frees_after)
    blocks = 0
    dt = 0
    for k in rem:
        placed = False
        while dt < horizon:
            km = sim_frees[dt] & _MASKS[k]
            if km:
                i = _best_packing_move(km, sim_frees[dt])
                c = ~_CONFLICT[i]
                limit = min(horizon, dt + _K_TIME[k])
                for s in range(dt, limit):
                    sim_frees[s] &= c
                dt += 1
                placed = True
                break
            else:
                blocks += 1
                dt += 1
        if not placed and dt >= horizon:
            blocks += 1
    return blocks


def draft(v, board):
    stock = list(v.stocks[v.player])
    total = sum(stock)
    need = min(6, total)
    if need == 0:
        return []

    t = v.tick
    if t >= 194:
        picks = []
        for s in range(need):
            max_kt = 200 - (t + s)
            best_k = -1
            best_sc = -1e18
            for k in range(len(MENU)):
                if stock[k] <= 0:
                    continue
                kt = _K_TIME[k]
                if kt <= max_kt:
                    sc = _K_VAL[k] * 100.0 + kt * 5.0 - _AREA[k] * 0.5
                else:
                    sc = -1000.0 - _AREA[k]
                if sc > best_sc:
                    best_sc = sc
                    best_k = k
            picks.append(best_k)
            stock[best_k] -= 1
        return picks

    frees = _free_at_ticks(v.grill, t, 6)
    grill_area = sum(_AREA[m.kind] for _, m, end in v.grill if end > t)
    rem_plates = (1 + (195 - t) // 9) if t <= 195 else 1

    high_left = sum(stock[k] for k in _HIGH_KINDS)
    pace_plates = max(1, rem_plates - 1) if rem_plates > 3 else rem_plates
    target_high = (high_left + pace_plates - 1) // pace_plates

    if grill_area > 95:
        target_high = min(target_high, 2)
    elif grill_area > 65:
        target_high = min(target_high, 3)
    else:
        target_high = min(target_high, 4)

    tiny_left = stock[2] + stock[9]
    if grill_area > 90:
        min_tiny = 2
    elif grill_area > 60:
        min_tiny = 1
    else:
        min_tiny = 0
    if rem_plates > 2 and tiny_left <= 3:
        min_tiny = 0
    min_tiny = min(min_tiny, tiny_left, need)

    picks = []
    pick_counts = [0] * len(MENU)
    sim_frees = list(frees)
    high_picked = 0
    bulky_picked = 0
    tiny_picked = 0

    for slot in range(need):
        slots_left = need - slot
        need_tiny_now = (tiny_picked < min_tiny) and (slots_left <= (min_tiny - tiny_picked))

        best_k = -1
        best_score = -1e18

        for k in range(len(MENU)):
            if stock[k] <= 0:
                continue
            val = _K_VAL[k]
            kt = _K_TIME[k]

            if t + kt > 200:
                score = -2000.0 - _AREA[k]
            elif t + 5 + kt > 200:
                latest_tick = 200 - kt
                tight_count = sum(1 for pk in picks if _K_TIME[pk] >= kt)
                if t + tight_count > latest_tick:
                    score = -1500.0 + val * 0.01
                else:
                    score = val * 15.0 - _AREA[k] * 1.0
            else:
                cnt_now = (sim_frees[slot] & _MASKS[k]).bit_count()
                cnt_max = cnt_now
                if cnt_now == 0:
                    cnt_max = max((sim_frees[s] & _MASKS[k]).bit_count() for s in range(slot, need))

                if cnt_max == 0:
                    score = -1200.0 + val * 0.1
                else:
                    score = val * 10.0

                    if cnt_now == 0:
                        score -= 130.0
                    elif cnt_now < 5:
                        score -= (5 - cnt_now) * 24.0

                    if k == 3:
                        score -= 35.0 if grill_area > 75 else 15.0

                    if k in (11, 1):
                        if pick_counts[k] >= 2:
                            score -= 600.0
                        elif pick_counts[k] == 1:
                            if stock[k] > rem_plates and grill_area < 60:
                                score -= 35.0
                            else:
                                score -= 280.0
                    elif k == 6:
                        if pick_counts[k] >= 2:
                            score -= 400.0
                        elif pick_counts[k] == 1:
                            score -= 90.0
                    elif k == 4:
                        if pick_counts[k] >= 1 and grill_area > 60:
                            score -= 100.0
                    elif k in (5, 10):
                        if pick_counts[k] >= 2:
                            score -= 160.0

                    if k in _BULKY_KINDS and bulky_picked >= (2 if grill_area > 75 else 3):
                        score -= 260.0

                    if k in _HIGH_KINDS and high_picked >= target_high:
                        score -= 220.0

                    if k in _FAST_TINY:
                        if rem_plates > 2 and tiny_left <= 3:
                            score -= 90.0
                        elif need_tiny_now:
                            score += 280.0
                        elif tiny_picked < min_tiny:
                            score += 90.0
                    elif need_tiny_now:
                        score -= 300.0

            if score > best_score:
                best_score = score
                best_k = k

        picks.append(best_k)
        stock[best_k] -= 1
        pick_counts[best_k] += 1
        if best_k in _HIGH_KINDS:
            high_picked += 1
        if best_k in _BULKY_KINDS:
            bulky_picked += 1
        if best_k in _FAST_TINY:
            tiny_picked += 1
            tiny_left -= 1

        for s in range(slot, need):
            m_mask = sim_frees[s] & _MASKS[best_k]
            if m_mask:
                i = _best_packing_move(m_mask, sim_frees[s])
                c = ~_CONFLICT[i]
                limit = min(need, s + _K_TIME[best_k])
                for ss in range(s, limit):
                    sim_frees[ss] &= c
                break

    return picks


def choose(v, board, legal):
    t = v.tick
    me = v.player
    opp = 1 - me
    plate = v.plates[me]
    opp_plate = v.plates[opp]

    horizon = max(2, len(plate) + 1)
    frees = _free_at_ticks(v.grill, t, horizon)
    free = frees[0]
    free_next = frees[1]

    opp_after_us = (me == v.first) and bool(opp_plate)
    opp_before_us_next = (me != v.first) and bool(opp_plate)
    opp_mask = 0
    if opp_plate:
        for ok in opp_plate:
            opp_mask |= _MASKS[ok]

    kind_counts = {}
    for k in plate:
        kind_counts[k] = kind_counts.get(k, 0) + 1
    rem_ticks = 200 - t

    kind_moves = {}
    kind_min_lost = {}
    mask = legal
    while mask:
        bit = mask & -mask
        i = bit.bit_length() - 1
        mask ^= bit
        k = _KIND_OF[i]
        lost = (_CONFLICT[i] & free).bit_count()
        kind_moves.setdefault(k, []).append((i, lost))
        if k not in kind_min_lost or lost < kind_min_lost[k]:
            kind_min_lost[k] = lost

    candidates = []
    for k, moves_list in kind_moves.items():
        kt = _K_TIME[k]
        val = _K_VAL[k]
        k_cnt = len(moves_list)
        min_lost = kind_min_lost[k]

        if kt > rem_ticks:
            kind_base = -10000.0
        else:
            slack = rem_ticks - kt
            if slack <= 6:
                kind_base = 2500.0 - slack * 150.0 + val * 5.0
            else:
                kind_base = _HARDNESS[k] * 4.5 + val * 1.1
                if k_cnt < 15:
                    kind_base += (15 - k_cnt) * 7.0

        scored_k = []
        for i, lost in moves_list:
            conf_i = _CONFLICT[i]
            geo_score = _R2_OF[i] * 0.75 - (lost - min_lost) * 1.15
            s1 = kind_base + geo_score

            new_free_next = free_next & ~conf_i
            if t < 185:
                s1 += 0.30 * (new_free_next & _BIG_POCKET_MASK).bit_count()

            if len(plate) > 1:
                zero_kinds = 0
                for rk, rcnt in kind_counts.items():
                    rem_c = rcnt - (1 if rk == k else 0)
                    if rem_c > 0 and (new_free_next & _MASKS[rk]) == 0:
                        zero_kinds += 1
                s1 -= zero_kinds * 900.0

            if opp_after_us:
                opp_rem = opp_mask & (free & ~conf_i)
                if opp_rem == 0:
                    s1 += 550.0
            elif opp_before_us_next:
                opp_rem_next = opp_mask & (free_next & ~conf_i)
                if opp_rem_next == 0:
                    s1 += 320.0

            scored_k.append((s1, i, k))

        scored_k.sort(reverse=True)
        candidates.extend(scored_k[:4])

    candidates.sort(reverse=True)
    top_cands = candidates[:16]

    best_i = top_cands[0][1]
    best_total = -1e18

    for s1, i, k in top_cands:
        conf_i = _CONFLICT[i]
        kt = _K_TIME[k]

        frees_after = list(frees[1:])
        limit = min(len(frees_after), kt - 1)
        not_conf = ~conf_i
        for dt in range(limit):
            frees_after[dt] &= not_conf

        opp_bonus = 0.0
        if opp_after_us:
            opp_free_now = free & not_conf
            oi = _opp_best_move(opp_plate, opp_free_now, rem_ticks)
            if oi < 0:
                opp_bonus += 150.0
            else:
                oc = ~_CONFLICT[oi]
                olimit = min(len(frees_after), _TIME_OF[oi] - 1)
                for dt in range(olimit):
                    frees_after[dt] &= oc
        elif opp_before_us_next and frees_after:
            oi = _opp_best_move(opp_plate, frees_after[0], rem_ticks - 1)
            if oi < 0:
                opp_bonus += 100.0
            else:
                oc = ~_CONFLICT[oi]
                olimit = min(len(frees_after), _TIME_OF[oi])
                for dt in range(olimit):
                    frees_after[dt] &= oc

        rem_plate = list(plate)
        rem_plate.remove(k)
        self_blocks = _simulate_self_blocks(rem_plate, frees_after)

        total_score = s1 + opp_bonus - self_blocks * 420.0
        if total_score > best_total:
            best_total = total_score
            best_i = i

    return _MOVES[best_i]
