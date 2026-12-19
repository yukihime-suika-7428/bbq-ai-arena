"""Plan trays and placements using the public shared-grill state.

The referee runs a fresh process for each leg. The cached geometry and
opponent observations are local to that process.
"""
from math import exp, sqrt
from time import perf_counter

from engine import AREA, MENU

VALUES = tuple(food.value for food in MENU)
TIMES = tuple(food.time for food in MENU)
N = len(MENU)
WEIGHT = tuple(0.7 + v / 80 for v in VALUES)
PEAK = (28, 19, 22, 20, 27, 18, 21, 20, 22, 25, 18, 16)
_geometry = None


def _bits(mask):
    while mask:
        bit = mask & -mask
        yield bit.bit_length() - 1
        mask ^= bit


def _geometry_for(board):
    global _geometry
    if _geometry is None or _geometry[0] is not board:
        edge = []
        for m in board.moves:
            f = MENU[m.kind]
            w, h = (f.h, f.w) if m.turn else (f.w, f.h)
            if h:
                depth = sqrt((abs(m.x) + w / 2) ** 2 + (abs(m.y) + h / 2) ** 2)
            else:
                depth = sqrt(m.x * m.x + m.y * m.y) + w
            edge.append(depth / 8)
        grid = [0] * 5
        for i, m in enumerate(board.moves):
            grid[(m.x + 2 * m.y + 3 * m.turn) % len(grid)] |= 1 << i
        _geometry = board, edge, tuple(grid)
    return _geometry[1:]


def _free_at(board, grill, tick, length):
    free = [-1] * length
    for _, m, end in grill:
        keep = ~board.conflict[board.index[m]]
        for t in range(min(length, end - tick)):
            free[t] &= keep
    return free


_initial_stock = None
_opponent_stock = None
_opponent_mix = [0.0] * N
_opponent_orders = 0
_last_style_tick = 0
_style_loss = [0.0] * 4
_STYLE_PRIOR = (0.27, 0.31, 0.18, 0.24)


def _observe_stock(v):
    global _opponent_stock, _opponent_orders
    stock = v.stocks[1 - v.player]
    if _opponent_stock is not None:
        debits = [a - b for a, b in zip(_opponent_stock, stock)]
        if sum(debits) in range(1, 7) and min(debits) >= 0:
            for k, n in enumerate(debits):
                _opponent_mix[k] = 0.72 * _opponent_mix[k] + n
            _opponent_orders += 1
    _opponent_stock = stock

# Small cuts buy flexibility, while slow cuts need room and an early start.
UTILITY = (30, 57, 23, 31, 32, 46, 41, 31, 30, 28, 37, 68)



# Value, stock pace, repetition, large cuts, slow cuts, fit, spare slots.
PLATE_PROFILES = (
    (0.38, 8, 7, 7, 4, 4, 1),
    (0.65, 8, 6, 8, 3, 3, 1),
    (0.72, 4, 7, 6, 3, 3, 1),
    (0.33, 13, 8, 7, 4, 3, 1),
    (0.46, 9, 8, 9, 5, 8, -3),
    (0.59, 9, 5, 9, 2, 7, 2),
    (0.78, 8, 5, 7, 4, 11, 0),
    (0.28, 11, 11, 12, 6, 14, 2),
)


def _choose_plate(stock, available, remaining, size, pace, profile=0):
    quality, frequency, repeat, pairing, congestion, fit, extra = PLATE_PROFILES[profile]
    count = [max(0, q) if q >= 0 else 100 for q in stock]
    target = count.copy()
    cycles = max(1.0, (remaining + 4) / pace)
    budget = min(sum(count), max(size, round(6 * cycles + extra)))
    surplus = sum(count) - budget
    for k in sorted(range(N), key=lambda k: UTILITY[k]):
        spare = min(surplus, max(0, target[k] - (round(cycles * 0.18) if k in (2, 9) else 0)))
        target[k] -= spare
        surplus -= spare
    plate = []
    used = [0] * N
    big = slow = 0
    for slot in range(size):
        best = -1
        best_score = -float("inf")
        for k, qty in enumerate(count):
            if qty <= used[k]:
                continue
            a = available[k]
            premium = AREA[k] >= 14
            is_slow = TIMES[k] >= 6
            fraction = target[k] / cycles
            score = quality * VALUES[k] + frequency * fraction - repeat * used[k]
            if target[k] == 0:
                score -= 14
            score += fit * min(1.0, a / PEAK[k])
            if premium:
                score -= pairing * big + 4 * max(0, big - 1)
            if is_slow:
                score -= congestion * slow + 3 * max(0, slow - 1)
            if k in (2, 4, 9):
                score += 1.9 if slot >= 4 else 0
            if remaining <= 18:
                slack = remaining - slot - TIMES[k]
                if slack < 0:
                    score = -60 - TIMES[k] + 0.02 * VALUES[k]
                else:
                    score += (VALUES[k] / 3) - max(0, 3 - slack) * 4
            if score > best_score:
                best, best_score = k, score
        used[best] += 1
        plate.append(best)
        big += AREA[best] >= 14
        slow += TIMES[best] >= 6
    return plate


def draft(v, board):
    """Return a valid tray ranked by inventory plans and short simulations."""
    global _initial_stock
    _observe_stock(v)
    stock = v.stocks[v.player]
    if v.tick == 1 or _initial_stock is None:
        _initial_stock = sum(stock)
    trays = max(0, _initial_stock - sum(stock)) / 6
    pace = max(9, (v.tick - 1 + 9.6 * 5) / (trays + 5))
    size = 6 if -1 in stock else min(6, sum(stock))
    free = _free_at(board, v.grill, v.tick, 4)
    available = [
        0.35 * (free[0] & mask).bit_count()
        + 0.35 * (free[1] & mask).bit_count()
        + 0.30 * (free[3] & mask).bit_count()
        for mask in board.masks
    ]
    rem = v.rules.rounds - v.tick
    base = _choose_plate(stock, available, rem, size, pace)
    if size < 2 or rem < 2:
        return base
    return _plan_plate(v, board, stock, available, size, pace, base)


def _groups(board, plate, free):
    return tuple((k, free & board.masks[k]) for k in set(plate))


def _opportunities(groups, keep, excluded=-1):
    count = 0
    quality = 0.0
    for k, mask in groups:
        if k == excluded:
            continue
        n = (mask & keep).bit_count()
        count += n
        quality += WEIGHT[k] * n / (n + 12)
    return count, quality


def choose(v, board, legal):
    """Return a legal placement after checking plausible replies."""
    _observe_stock(v)
    edge, grid = _geometry_for(board)
    _observe_style(v, board, edge, grid)
    tick = v.tick
    p = v.player
    own = v.plates[p]
    other = v.plates[1 - p]
    free = _free_at(board, v.grill, tick, 4)
    first = v.first == p
    remaining = v.rules.rounds - tick
    unique = set(k for k in own if own.count(k) == 1)
    soon_own = _groups(board, own, free[1])
    late_own = _groups(board, own, free[3])
    soon_opp = _groups(board, other, free[0 if first else 1])
    late_opp = _groups(board, other, free[2])
    own_present = [(free[0] & b).bit_count() for b in board.masks]
    other_active = sum(TIMES[k] <= remaining + int(first) for k in other)
    ours, theirs = len(own), len(other)
    ranked = []
    for i in _bits(legal):
        k = board.moves[i].kind
        keep = ~board.conflict[i]
        exclude = k if k in unique else -1
        own_count, own_q = _opportunities(soon_own, keep, exclude)
        late_count, late_q = _opportunities(late_own, keep if TIMES[k] > 3 else -1, exclude)
        opp_count, opp_q = _opportunities(soon_opp, keep)
        late_opp_count, late_opp_q = _opportunities(late_opp, keep if TIMES[k] > 2 else -1)
        priority = 0.12 * VALUES[k] + 3.8 / (1 + own_present[k] / 12.0)
        priority += 0.055 * AREA[k]
        if remaining <= 14:
            priority = 0.20 * VALUES[k] if TIMES[k] <= remaining else -8
            priority += 0.55 * TIMES[k] if TIMES[k] <= remaining else 0
        score = priority + (2.5 + 1.0 * ours / 6) * edge[i]
        score += 3.3 * own_count / (own_count + 12) + 0.75 * own_q
        score += 2.4 * late_count / (late_count + 14) + 0.54 * late_q
        if ours > 1 and not own_count:
            score -= 3.8
        pressure = 1.0 if other_active else 0.25
        score -= pressure * (3.25 * opp_count / (opp_count + 14) + 1.05 * opp_q)
        score -= pressure * (2.1 * late_opp_count / (late_opp_count + 16) + 0.7 * late_opp_q)
        if theirs and not opp_count:
            score += pressure * (4.6 if first else 2.9)
        if theirs and not late_opp_count:
            score += pressure * 2.25
        ranked.append((score, i))

    ranked.sort(reverse=True)
    if len(ranked) == 1:
        return board.moves[ranked[0][1]]
    return board.moves[_search(v, board, ranked, edge, grid)]


def _plate_mask(plate, masks):
    mask = 0
    for k in plate:
        mask |= masks[k]
    return mask


def _sim_pick(legal, own, their_mask, their_delay, free, t, first, board, edge, grid,
              rounds_left, mode, observed=-1):
    """Predict a plausible choice while preserving the order of successive actions."""
    masks = board.masks
    conflicts = board.conflict
    own_mask = _plate_mask(own, masks)
    now = free[t]
    following = free[t + 1]
    opp_free = now if first else following
    opp = their_mask & opp_free if their_delay <= (0 if first else 1) else 0
    ours = own_mask & following
    count = len(own)
    kinds = tuple(set(own))
    unique = {k for k in kinds if own.count(k) == 1}
    best, best_score = -1, -float("inf")
    if observed >= 0:
        observed_score = None
        samples = []

    for k in kinds:
        pool = legal & masks[k]
        n = pool.bit_count()
        if not n:
            continue
        probe = pool & grid[(t + k) % 5] if n > 13 else pool
        if not probe:
            probe = pool
        if observed >= 0:
            probe |= pool & (1 << observed)
        mine = ours & ~masks[k] if k in unique else ours
        base = (0.24 if mode == 2 else 0.09) * VALUES[k] + 2.6 / (1 + n / 10)
        if rounds_left <= 12:
            base = (0.34 * VALUES[k] + 0.9 * TIMES[k]) if TIMES[k] <= rounds_left else -35
        for i in _bits(probe):
            keep = ~conflicts[i]
            a = (mine & keep).bit_count()
            b = (opp & keep).bit_count()
            wall = (3.1, 2.1, 4.4, 1.6)[mode]
            score = base + wall * edge[i]
            if count > 1:
                score += 5 * a / (a + 16)
                if a == 0:
                    score -= 3.5
            if opp:
                score -= (3.7, 5.7, 1.9, 9.0)[mode] * b / (b + 15)
                if b == 0:
                    score += (4.3 if first else 3.2) + (2.7 if mode == 3 else 0.0)
            if observed >= 0:
                samples.append(score)
                if i == observed:
                    observed_score = score
            if score > best_score:
                best, best_score = i, score
    if observed < 0:
        return best
    if observed_score is None or len(samples) < 3:
        return None
    return sum(score > observed_score + 0.02 for score in samples) / (len(samples) - 1)


def _observe_style(v, board, edge, grid):
    global _last_style_tick
    p = v.player
    if v.first == p or v.tick == _last_style_tick or v.tick > v.rules.rounds - 15:
        return
    observed = next(
        (entry for entry in v.grill if entry[0] != p and entry[2] == v.tick + TIMES[entry[1].kind]),
        None,
    )
    if observed is None:
        return
    _last_style_tick = v.tick
    q, move, _ = observed
    previous = [entry for entry in v.grill if entry != observed]
    free = _free_at(board, previous, v.tick, 2)
    enemy = (*v.plates[q], move.kind)
    legal = _plate_mask(enemy, board.masks) & free[0]
    if legal.bit_count() < 9:
        return
    ours = _plate_mask(v.plates[p], board.masks)
    for mode in range(4):
        loss = _sim_pick(legal, enemy, ours, 0, free, 0, True, board, edge, grid,
                         v.rules.rounds - v.tick, mode, board.index[move])
        if loss is not None:
            _style_loss[mode] = 0.94 * _style_loss[mode] + 0.06 * loss


def _style_weights():
    weights = tuple(prior * exp(-2.7 * loss) for prior, loss in zip(_STYLE_PRIOR, _style_loss))
    total = sum(weights)
    return tuple(w / total for w in weights)


def _advance(plates, refill, free, p, t, i, wait, board):
    k = board.moves[i].kind
    plates[p].remove(k)
    if not plates[p]:
        refill[p] = t + wait + 1
    keep = ~board.conflict[i]
    for j in range(t, min(len(free), t + TIMES[k])):
        free[j] &= keep
    return k


def _predict_plate(v, board, p, initial_free):
    stock = v.stocks[p]
    size = 6 if -1 in stock else min(6, sum(stock))
    available = [(initial_free & mask).bit_count() for mask in board.masks]
    rem = v.rules.rounds - v.tick - 4
    baseline = _choose_plate(stock, available, rem, size, 9.5)
    if p == v.player or _opponent_orders < 2 or rem < 12:
        return baseline
    counts = [0] * N
    prediction = []
    for _ in range(size):
        pick = max(
            (k for k in range(N) if stock[k] < 0 or counts[k] < stock[k]),
            key=lambda k: 3.3 * _opponent_mix[k] + 1.8 * baseline.count(k)
                          + 0.09 * VALUES[k] - 8.5 * counts[k]
                          + 2.0 * available[k] / (available[k] + 13),
        )
        prediction.append(pick)
        counts[pick] += 1
    return prediction


def _rival_plate(v, board, initial_free, variant):
    p = 1-v.player
    predicted = _predict_plate(v, board, p, initial_free)
    stock = v.stocks[p]
    if not predicted or v.rules.rounds - v.tick < 13:
        return predicted
    availability = [(initial_free & mk).bit_count() for mk in board.masks]
    proposal = _choose_plate(stock, availability, v.rules.rounds - v.tick - 3,
                             len(predicted), 9.6, 2 if variant == 1 else 7)
    if _opponent_orders < 2:
        return proposal
    # Use the inferred hand as an anchor and vary its least persistent pick.
    common = sorted(set(predicted), key=lambda k: (_opponent_mix[k], availability[k]))
    change = 2 if variant == 1 else 1
    for removal in common[:change]:
        new = max(
            (k for k in set(proposal) if stock[k] < 0 or predicted.count(k) < stock[k]),
            key=lambda k: 3 * (proposal.count(k) - predicted.count(k)) + _opponent_mix[k],
            default=removal,
        )
        if removal != new:
            predicted.remove(removal)
            predicted.append(new)
    return predicted


def _rollout(v, board, initial, edge, grid, initial_free, future_plates, length, mode, end_plans=None):
    """Roll forward both plates with exact release times and refill delays."""
    p = v.player
    free = initial_free.copy()
    plates = [list(hand) for hand in v.plates]
    refill = [r - v.tick if r else len(free) for r in v.refill]
    wait = v.rules.wait
    rem = v.rules.rounds - v.tick
    kind = _advance(plates, refill, free, p, 0, initial, wait, board)
    terminal = end_plans is not None
    if terminal:
        stocks = [list(v.stocks[0]), list(v.stocks[1])]
        refilled = [False, False]
    gain = (VALUES[kind] if TIMES[kind] <= rem else 0) if terminal else 0
    discount = 1.0
    for t in range(length):
        first = (v.first + t) % 2 if v.rules.alternate else v.first
        if t:
            for q in (0, 1):
                if refill[q] == t:
                    if not terminal:
                        plates[q] = list(future_plates[q])
                    elif not refilled[q]:
                        plates[q] = list(end_plans[q][t])
                        refilled[q] = True
                        for k in plates[q]:
                            if stocks[q][k] > 0:
                                stocks[q][k] -= 1
                    else:
                        size = 6 if -1 in stocks[q] else min(6, sum(stocks[q]))
                        available = [(free[t] & mk).bit_count() for mk in board.masks]
                        plates[q] = _choose_plate(stocks[q], available, rem - t, size, 9.5)
            order = (first, 1 - first)
        else:
            order = (1 - p,) if p == first else ()
        for q in order:
            if not plates[q]:
                continue
            their = 1 - q
            own_mask = _plate_mask(plates[q], board.masks)
            legal = own_mask & free[t]
            sign = 1 if q == p else -1
            if not legal:
                if not terminal:
                    gain -= sign * discount
                continue
            next_plate = plates[their] or future_plates[their]
            their_mask = _plate_mask(next_plate, board.masks)
            delay = 0 if plates[their] else refill[their] - t
            i = _sim_pick(legal, plates[q], their_mask, delay, free, t, q == first,
                          board, edge, grid, rem - t, mode if q != p else 0)
            k = _advance(plates, refill, free, q, t, i, wait, board)
            if terminal and t + TIMES[k] <= rem:
                gain += sign * VALUES[k]
        discount *= 0.88
    if terminal:
        return gain * 0.49
    return gain * 13.0


def _search(v, board, ranked, edge, grid):
    start = perf_counter()
    moves = board.moves
    conflict = board.conflict
    top, fallback = ranked[0]
    candidates = []
    used = set()
    diversity = set()
    for score, i in ranked:
        if score < top - 10 or len(candidates) >= 16:
            break
        m = moves[i]
        arc = (m.x >= 0, m.y >= 0, max(abs(m.x), abs(m.y)) > 2)
        distinct = (m.kind, arc)
        if distinct in diversity and not all((conflict[i] ^ conflict[j]).bit_count() > 65 for _, j in candidates):
            continue
        candidates.append((score, i))
        diversity.add(distinct)
        used.add(m.kind)
    for score, i in ranked:
        k = moves[i].kind
        if k not in used and score >= top - 12:
            candidates.append((score, i))
            used.add(k)

    rem = v.rules.rounds - v.tick
    length = 6 if rem > 16 else max(1, rem - 1)
    initial_free = _free_at(board, v.grill, v.tick, length + 1)
    future = [_predict_plate(v, board, q, initial_free[min(length, 4)]) for q in (0, 1)]
    end_plans = None
    if rem <= 16:
        long_free = _free_at(board, v.grill, v.tick, max(10, rem+2))
        end_plans = []
        for q in (0, 1):
            plans = []
            for t in range(length):
                size = len(future[q])
                plan = _deadline_plate(v.stocks[q], future[q], board, long_free[t:] + [-1]*9,
                                       rem - t, size, v.rules.wait, 0)
                plans.append(plan)
            end_plans.append(plans)
    versatile = future.copy()
    versatile[1 - v.player] = _rival_plate(v, board, initial_free[min(length, 4)], 2)
    pool = []
    w = _style_weights()
    for score, i in candidates:
        a = _rollout(v, board, i, edge, grid, initial_free, future, length, 0, end_plans)
        b = _rollout(v, board, i, edge, grid, initial_free, future, length, 1, end_plans)
        pool.append((score + (w[0] * a + w[1] * b) / (w[0] + w[1]), score, i, a, b))
        if perf_counter() - start > 0.045:
            break
    pool.sort(reverse=True)
    best, value = fallback, -float("inf")
    for _, score, i, a, b in pool[:8]:
        c = _rollout(v, board, i, edge, grid, initial_free, future, length, 2, end_plans)
        d = _rollout(v, board, i, edge, grid, initial_free, versatile, length, 3, end_plans)
        score += 0.90 * (w[0] * a + w[1] * b + w[2] * c + w[3] * d)
        score += 0.10 * min(a, b, c, d)
        if score > value:
            best, value = i, score
        if perf_counter() - start > 0.075:
            break
    return best


def _draft_score(v, board, plate, edge, grid, initial_free, future, length, mode):
    """Compare trays with both players allowed to contest the same space."""
    p = v.player
    rem = v.rules.rounds - v.tick
    free = initial_free.copy()
    plates = [list(hand) for hand in v.plates]
    refill = [r - v.tick if r else length + 1 for r in v.refill]
    plates[p] = list(plate)
    refill[p] = length + 1
    discount = 1.0
    net = 0.0
    for t in range(length):
        for q in (0, 1):
            if refill[q] == t and q != p:
                plates[q] = list(future[q])
        first = (v.first + t) % 2 if v.rules.alternate else v.first
        for q in (first, 1 - first):
            if not plates[q]:
                continue
            b = 1 - q
            sign = 1 if q == p else -1
            legal = _plate_mask(plates[q], board.masks) & free[t]
            if not legal:
                if rem >= 12:
                    net -= (1.0 if q == p else 0.85) * sign * discount
                continue
            enemy = _plate_mask(plates[b] or future[b], board.masks)
            delay = 0 if plates[b] else refill[b] - t
            i = _sim_pick(legal, plates[q], enemy, delay, free, t, q == first, board,
                          edge, grid, rem - t, mode if q != p else 0)
            k = _advance(plates, refill, free, q, t, i, v.rules.wait, board)
            if rem < 12 and t + TIMES[k] <= rem:
                net += sign * VALUES[k]
        discount *= 0.91
    if rem < 12:
        return net
    return 18 * net - 19 * len(plates[p])


def _deadline_plate(stock, base, board, free, remaining, size, wait, slip):
    # Match high-value cuts to distinct rounds on or before their deadlines.
    # The second block starts after the first tray and the refill delay.
    slots = list(range(slip, slip + size))
    second = slip + size + wait + slip
    slots.extend(range(second, min(second + 6, remaining - 1)))
    feasible = [
        tuple(j for j, t in enumerate(slots)
              if t + TIMES[k] <= remaining and free[t] & board.masks[k])
        for k in range(N)
    ]
    assigned = [-1] * len(slots)

    def augment(k, seen):
        for j in feasible[k]:
            if j in seen:
                continue
            seen.add(j)
            if assigned[j] < 0 or augment(assigned[j], seen):
                assigned[j] = k
                return True
        return False

    for k in sorted(range(N), key=lambda k: (VALUES[k], -TIMES[k]), reverse=True):
        for _ in range(min(len(feasible[k]), stock[k]) if stock[k] >= 0 else len(feasible[k])):
            if not augment(k, set()):
                break
    plate = [k for k in assigned[:size] if k >= 0]
    for k in (*base, *range(N)):
        limit = size if stock[k] < 0 else stock[k]
        if plate.count(k) < limit and len(plate) < size:
            plate.append(k)
    return plate


def _plan_plate(v, board, stock, available, size, pace, base):
    start = perf_counter()
    p = v.player
    rem = v.rules.rounds - v.tick
    edge, grid = _geometry_for(board)
    length = min(9, rem + 1)
    initial_free = _free_at(board, v.grill, v.tick, length + 1)
    future = [_predict_plate(v, board, q, initial_free[min(length, 3)]) for q in (0, 1)]
    future[p] = base
    aggressive = future.copy()
    adaptive = future.copy()
    aggressive[1 - p] = _rival_plate(v, board, initial_free[min(length, 3)], 1)
    adaptive[1 - p] = _rival_plate(v, board, initial_free[min(length, 3)], 2)
    candidates = {tuple(sorted(base)): base}
    if rem <= 19:
        long_free = _free_at(board, v.grill, v.tick, max(9, rem + 1))
        for slip in (0, 1):
            plate = _deadline_plate(stock, base, board, long_free, rem, size, v.rules.wait, slip)
            candidates.setdefault(tuple(sorted(plate)), plate)
    for profile in range(1, len(PLATE_PROFILES)):
        plate = _choose_plate(stock, available, rem, size, pace, profile)
        candidates.setdefault(tuple(sorted(plate)), plate)
    cycles = max(1.0, (rem + 4) / pace)
    # A flexible reserve can prevent the last piece of a tray from carrying the
    # whole cooldown. Try swapping a slower piece or the hardest shape first.
    ranked_out = sorted(set(base), key=lambda k: (available[k] / PEAK[k], -TIMES[k]))
    for out in ranked_out[:4]:
        for add in (2, 4, 6, 9, 10, 11, 1, 5, 7):
            if add == out or 0 <= stock[add] <= base.count(add):
                continue
            if rem < 12 and TIMES[add] > rem:
                continue
            plate = base.copy()
            plate.remove(out)
            plate.append(add)
            candidates.setdefault(tuple(sorted(plate)), plate)
    best, best_score = base, -float("inf")
    for plate in candidates.values():
        quality = 0.18 * sum(VALUES[k] for k in plate)
        distribution = sum(min(1.25, max(0, stock[k]) / cycles) for k in plate)
        repeats = sum(plate.count(k)-1 for k in set(plate))
        scarcity = sum(0.0 if k in base else (3.4 if k in (2, 9) else 0.8) for k in plate)
        schedule = quality + 5.0 * distribution - 2.6 * repeats - scarcity
        if rem < 12:
            schedule *= 0.22
        estimate = _draft_score(v, board, plate, edge, grid, initial_free, future, length, 0)
        estimate2 = _draft_score(v, board, plate, edge, grid, initial_free, aggressive, length, 1)
        estimate3 = _draft_score(v, board, plate, edge, grid, initial_free, adaptive, length, 3)
        score = schedule + 0.34 * estimate + 0.30 * estimate2 + 0.19 * estimate3
        score += 0.17 * min(estimate, estimate2, estimate3)
        if score > best_score:
            best, best_score = plate, score
        if perf_counter() - start > 0.07:
            break
    return best
