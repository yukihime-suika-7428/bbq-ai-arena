"""Balanced inventory planning with compact, opponent-aware placement."""
from math import pi
from engine import MENU, Move

_FAST = (2, 9, 4, 0)
_KEY = (2, 9, 4, 0, 7, 11, 1, 5)
_AREA = tuple(f.w * f.h if f.h else pi * f.w * f.w for f in MENU)
_cache = {}
_INITIAL = None
_STRONG_STYLE = False
_EDGE = 2.8


def _set_style(v):
    global _INITIAL, _STRONG_STYLE, _EDGE
    if _INITIAL is None:
        _INITIAL = v.stocks[v.player]
    if (not _STRONG_STYLE and v.tick <= 160
            and _INITIAL[3] - v.stocks[1 - v.player][3] > 0):
        _STRONG_STYLE = True
    _EDGE = 2.3 if _STRONG_STYLE else 2.8


def _free(v, board, horizon=0):
    """Free mask after foods maturing by tick+horizon are removed."""
    free = -1
    for _, m, end in v.grill:
        if end > v.tick + horizon:
            free &= ~board.conflict[board.index[m]]
    return free


def _prepare(board):
    key = id(board)
    data = _cache.get(key)
    if data is None:
        totals = tuple(mask.bit_count() for mask in board.masks)
        radial = tuple(
            ((2 * abs(m.x) + (MENU[m.kind].h if m.turn else MENU[m.kind].w)) ** 2
             + (2 * abs(m.y) + (MENU[m.kind].w if m.turn else MENU[m.kind].h)) ** 2) / 4
            if MENU[m.kind].h else
            ((m.x * m.x + m.y * m.y) ** 0.5 + MENU[m.kind].w) ** 2
            for m in board.moves
        )
        data = totals, radial
        _cache[key] = data
    return data


def _mobility(plate, free, board, totals):
    if not plate:
        return 0.0
    result = 0.0
    for k in set(plate):
        fraction = (board.masks[k] & free).bit_count() / totals[k]
        result += min(1.0, fraction * 12.0)
    return result / len(set(plate))


# value, speed, meat-pie penalty, early-fast bonus, slow penalty, late-fast bonus
_PROFILES = (
    (1.0, 1.5, 15.0, 12.0, 16.0, 15.0),
    (1.15, 1.1, 10.0, 8.0, 12.0, 10.0),
    (1.3, 0.8, 5.0, 4.0, 8.0, 8.0),
    (1.45, 0.5, 0.0, 0.0, 6.0, 5.0),
    (0.85, 1.8, 15.0, 12.0, 16.0, 15.0),
    (1.6, 0.2, 0.0, 0.0, 4.0, 0.0),
)


def _greedy_plate(v, board, initial_stock, profile):
    raw, speed, pie_penalty, fast_bonus, slow_penalty, late_fast = profile
    if v.tick >= 80:
        slow_penalty *= 0.35
    stock = list(initial_stock)
    totals, _ = _prepare(board)
    free = _free(v, board)
    remaining_rounds = v.rules.rounds - v.tick
    picks = []
    for slot in range(min(6, sum(stock))):
        best_k = None
        best_score = -1.0e9
        fast_count = sum(k in _FAST for k in picks)
        slow_count = sum(MENU[k].time >= 6 for k in picks)
        short_left = stock[2] + stock[9] + sum(picks.count(k) for k in (2, 9))
        for k, f in enumerate(MENU):
            if stock[k] <= 0:
                continue
            score = (raw * f.value + speed * f.value / f.time
                     - 0.08 * _AREA[k] * f.time - 0.3 * _AREA[k])
            if k == 3:
                score -= pie_penalty
            same = picks.count(k)
            score -= same * (7.0 if f.time >= 6 or _AREA[k] >= 15 else 2.0)
            if raw > 1.1:
                if same >= 2 and (f.time >= 6 or _AREA[k] >= 15):
                    continue
                if slow_count >= 2 and f.time >= 6:
                    score -= 60.0
            if slot < 2 and fast_count == slot and k in _FAST:
                score += fast_bonus
            if slow_count >= 2 and f.time >= 6:
                score -= slow_penalty
            if fast_count < 2 and slot >= 4 and k in _FAST:
                score += late_fast
            available = (board.masks[k] & free).bit_count() / totals[k]
            score += min(0.12, available) * 25.0
            if not available:
                release = None
                for dt in range(1, 10):
                    if board.masks[k] & _free(v, board, dt):
                        release = dt
                        break
                score -= 4.0 if release is not None else 12.0
            if v.tick < 190 and k in (2, 9) and short_left <= 16:
                score -= 24.0
            if v.tick + f.time > v.rules.rounds:
                score -= 500.0
                if remaining_rounds <= 2:
                    score = -_AREA[k] * 0.1
            elif remaining_rounds < 25:
                score += 5.0 * f.value / f.time
            if score > best_score:
                best_score = score
                best_k = k
        if best_k is None:
            break
        picks.append(best_k)
        stock[best_k] -= 1
    return picks


def _sim_move(board, hand, legal, free, tick, totals, radial):
    counts = {k: (legal & board.masks[k]).bit_count() for k in set(hand)}
    best = None
    best_score = -1.0e9
    mask = legal
    while mask:
        bit = mask & -mask
        i = bit.bit_length() - 1
        m = board.moves[i]
        f = MENU[m.kind]
        after = free & ~board.conflict[i]
        rest = hand.copy()
        rest.remove(m.kind)
        score = (f.value + 20.0 * (1.0 - min(1.0, counts[m.kind] / 12.0))
                 + 7.0 * _mobility(rest, after, board, totals)
                 + _EDGE * radial[i] / 64.0 - 0.32 * f.time - 0.08 * _AREA[m.kind])
        for k in set(rest):
            if counts.get(k, 0) and not (board.masks[k] & after):
                score -= 35.0 + 0.3 * MENU[k].value
        if tick + f.time > 200:
            score -= 100.0
        if score > best_score:
            best_score = score
            best = i
        mask ^= bit
    return best


def _rollout(v, board, picks):
    me = v.player
    opp = 1 - me
    totals, radial = _prepare(board)
    hands = [[], []]
    hands[me] = list(picks)
    hands[opp] = list(v.plates[opp])
    stocks = [list(v.stocks[0]), list(v.stocks[1])]
    refill = [0, 0]
    refill[opp] = v.refill[opp]
    grill = [(p, board.index[m], end) for p, m, end in v.grill]
    scores = [0, 0]
    blocked = 0
    finish = 18
    for dt in range(18):
        tick = v.tick + dt
        if tick > v.rules.rounds:
            break
        free = -1
        live = []
        for p, i, end in grill:
            if end > tick:
                live.append((p, i, end))
                free &= ~board.conflict[i]
        grill = live
        for p in range(2):
            if p == opp and not hands[p] and refill[p] == tick and sum(stocks[p]):
                hands[p] = _greedy_plate(v._replace(tick=tick, player=p), board,
                                         stocks[p], _PROFILES[2])
                for k in hands[p]:
                    stocks[p][k] -= 1
        first = (tick - 1) % 2
        for p in (first, 1 - first):
            hand = hands[p]
            if not hand:
                continue
            legal = board.legal(hand, free)
            if not legal:
                if p == me:
                    blocked += 1
                continue
            i = _sim_move(board, hand, legal, free, tick, totals, radial)
            m = board.moves[i]
            hand.remove(m.kind)
            end = tick + MENU[m.kind].time
            grill.append((p, i, end))
            free &= ~board.conflict[i]
            if end <= v.rules.rounds:
                scores[p] += MENU[m.kind].value
            if not hand:
                refill[p] = tick + 4
                if p == me:
                    finish = dt
        if not hands[me]:
            break
    free = -1
    for _, i, _ in grill:
        free &= ~board.conflict[i]
    future = sum(min(1.0, (board.masks[k] & free).bit_count() / totals[k] * 12.0)
                 for k in _KEY)
    return (scores[me] - 0.08 * scores[opp] - 35.0 * blocked
            - 30.0 * len(hands[me]) - 1.2 * finish + 2.0 * future)


def draft(v, board):
    _set_style(v)
    stock = v.stocks[v.player]
    candidates = []
    for profile in _PROFILES:
        picks = _greedy_plate(v, board, stock, profile)
        if picks not in candidates:
            candidates.append(picks)
    best = candidates[0]
    best_score = -1.0e9
    for picks in candidates:
        score = _rollout(v, board, picks)
        if picks == candidates[0]:
            score += 12.0
        score -= 0.03 * sum(_AREA[k] * MENU[k].time for k in picks)
        if score > best_score:
            best_score = score
            best = picks
    return best


def choose(v, board, legal):
    _set_style(v)
    totals, radial = _prepare(board)
    free = _free(v, board)
    me = v.player
    opponent = 1 - me
    own_plate = list(v.plates[me])
    opp_plate = list(v.plates[opponent])
    opp_before = board.legal(opp_plate, free)
    own_counts = {k: (legal & board.masks[k]).bit_count() for k in set(own_plate)}
    ranked = []
    mask = legal

    while mask:
        bit = mask & -mask
        i = bit.bit_length() - 1
        m = board.moves[i]
        f = MENU[m.kind]
        after = free & ~board.conflict[i]
        rest = own_plate.copy()
        rest.remove(m.kind)
        scoring = f.value if v.tick + f.time <= v.rules.rounds else 0
        mobility = _mobility(rest, after, board, totals)
        key_space = sum(
            min(1.0, (board.masks[k] & after).bit_count() / totals[k] * 15.0)
            for k in _KEY
        ) / len(_KEY)
        edge = radial[i] / 64.0
        urgency = 20.0 * (1.0 - min(1.0, own_counts[m.kind] / 12.0))
        score = (scoring + urgency + 7.0 * mobility + 3.0 * key_space + _EDGE * edge
                 - 0.32 * f.time - 0.08 * _AREA[m.kind])
        for k in set(rest):
            if own_counts.get(k, 0) and not (board.masks[k] & after):
                score -= 35.0 + 0.3 * MENU[k].value
        if not scoring:
            score -= 30.0 + 0.1 * _AREA[m.kind]
        ranked.append((score, i, after))
        mask ^= bit

    ranked.sort(reverse=True)
    best_move = board.moves[ranked[0][1]]
    best_value = -1.0e9
    for base, i, after in ranked[:24]:
        m = board.moves[i]
        opp_after = board.legal(opp_plate, after)
        denial = 0.0
        for k in set(opp_plate):
            before = (opp_before & board.masks[k]).bit_count()
            if before:
                blocked = before - (opp_after & board.masks[k]).bit_count()
                denial += 18.0 * blocked / before * min(2.0, MENU[k].value / 30.0)
        response = 0
        response_mask = opp_after
        while response_mask:
            bit = response_mask & -response_mask
            j = bit.bit_length() - 1
            om = board.moves[j]
            if v.tick + MENU[om.kind].time <= v.rules.rounds:
                response = max(response, MENU[om.kind].value)
            response_mask ^= bit
        score = base + denial - 0.45 * response
        if opp_plate and not opp_after:
            score += 40.0
        if score > best_value:
            best_value = score
            best_move = m
    return best_move
