"""炭火对决。按盘规划库存，按双方实际行动顺序推演连续三次落子。"""
from math import log
from time import perf_counter

from engine import MENU


VALUE = tuple(f.value for f in MENU)
TIME = tuple(f.time for f in MENU)
END = 200
SIZE = 6
CYCLE = 9
FASTEST = min(TIME)
ORDER = (1, 11, 6, 5, 10, 3, 7, 8, 4, 0, 9, 2)
LATE_ORDER = (1, 11, 6, 5, 3, 10, 7, 0, 9, 2, 8, 4)
PRIORITY = (2, 20, 0, 8, 3, 12, 14, 5, 6, 1, 15, 17)
LOG = tuple(log(i + 0.5) for i in range(256))
WIDTH = 10
BUDGET = 0.075

# 每局是新进程。相邻两次补盘超过九轮的部分就是上一盘受阻次数。
_last_draft = 0
_delay = 0.0


def forecast(v, board):
    """free[d] 只排除第 d 轮后仍在锅内的肉，成熟当轮就可以复用。"""
    free = [-1] * (max(TIME) + 1)
    for _, move, end in v.grill:
        allowed = ~board.conflict[board.index[move]]
        for d in range(end - v.tick):
            free[d] &= allowed
    return free


def finish(cuts, tick):
    """倒序分配最后一盘。越晚的格子，可选的烤制时间越短。"""
    result = []
    last = min(SIZE - 1, END - FASTEST - tick, len(cuts) - 1)
    for offset in range(last, -1, -1):
        feasible = (k for k in cuts if tick + offset + TIME[k] <= END)
        k = max(feasible, key=VALUE.__getitem__, default=None)
        if k is not None:
            cuts.remove(k)
            result.append(k)
    result.reverse()
    # 多出来的格子也要按规则取满，备选肉优先考虑还能成熟的。
    while cuts and len(result) < SIZE:
        k = max(cuts, key=lambda j: (TIME[j] + tick <= END, VALUE[j], -TIME[j]))
        cuts.remove(k)
        result.append(k)
    return result


def draft(v, board):
    global _last_draft, _delay
    tick, p = v.tick, v.player
    _delay = 0 if tick == 1 else max(0, _delay * 0.55 + tick - _last_draft - CYCLE)
    _last_draft = tick
    stock = v.stocks[p]
    cuts = [k for k in ORDER for _ in range(stock[k])]

    # 假定此后畅通无阻，以最短烤制时间求剩余可结算块数的上界。
    cycles, extra = divmod(max(0, END - FASTEST + 1 - tick), CYCLE)
    capacity = min(len(cuts), SIZE * cycles + min(SIZE, extra))
    if capacity <= SIZE:
        return finish(cuts, tick)
    plates = (capacity + SIZE - 1) // SIZE
    opp = v.stocks[1-p]
    hand = v.plates[1-p]
    pressure = opp[1] + opp[11] + hand.count(1) + hand.count(11)

    if plates > 4 and pressure >= 6:
        free = forecast(v, board)
        room = (free[0] & board.masks[1]).bit_count()
        soon = (free[1] & board.masks[1]).bit_count()
        # 首选牛排、和牛、厚切牛肉，拥挤时改拿较快腾空的羊排。
        target = [1, 11, 5 if _delay < 0.9 else 6, 0, 9, 2]
        if room == 0:
            target = [6, 5, 3, 10, 9, 2] if soon < 5 else [11, 6, 10, 7, 9, 2]
        elif room <= 6:
            target = [1, 5, 3, 7, 9, 2]

        # 补消耗中档库存，避免最后几盘只有大块可选。
        backlog = sum(stock[k] for k in ORDER if VALUE[k] >= 29)
        if backlog > 5 * plates or pressure < 13:
            target[3] = 3
        if backlog > 5.35 * plates:
            target[4] = 7
        if backlog > 5.65 * plates:
            target[5] = 0

        result = []
        for k in target:
            if k not in cuts:
                k = next((j for j in cuts if j not in result), cuts[0])
            cuts.remove(k)
            result.append(k)
        return result

    # 在剩余盘数上分层抽取，重的略微提前。每个位置对应不同的库存单位。
    planned = sorted(cuts, key=LATE_ORDER.index)[:capacity]
    m = plates
    if m == 2:
        return planned[:SIZE]
    return [planned[i] for i in (0, m-1, 2*m-2, 3*m-2, 4*m-3, 5*m-4)]


def windows(board, hand, free, first):
    """按品类压缩未来的合法动作集，只记有新位置释放的时点。"""
    rows = []
    for k in set(hand):
        mask = board.masks[k]
        changes = []
        previous = 0
        for d in range(first, len(free)):
            current = free[d] & mask
            if current != previous:
                changes.append((d, current))
                previous = current
                if current == mask:
                    break
        rows.append((k, hand.count(k), changes))
    return rows


def earliest(changes, allowed, span):
    for d, mask in changes:
        if d >= span:
            # 新肉成熟的那轮即使旧锅面没有变化，也可能重新可放。
            return max(span, changes[0][0])
        if mask & allowed:
            return d
    # 推演末尾若仍被刚放的肉占据，它自己成熟即释放。
    return span


def stall(rows, allowed, span, first):
    """忽略后续新冲突，各块最早可落子的时间排序后给出必等轮数下界。"""
    dates = []
    for _, count, changes in rows:
        d = earliest(changes, allowed, span)
        dates.append(d)
        if count > 1:
            dates.extend([d] * (count - 1))
    dates.sort()
    delay = 0
    for j, d in enumerate(dates):
        if d > first + j + delay:
            delay = d - first - j
    return delay


def payout(rows, allowed, span, tick, first, memo):
    """终局估算。对最多六块肉做子集调度，兼顾空间释放日与最迟开烤日。"""
    jobs = []
    for k, count, changes in rows:
        start = earliest(changes, allowed, span)
        end = END - tick - TIME[k]
        if start <= end:
            jobs.extend([(start, end, VALUE[k])] * count)
    key = first, tuple(jobs)
    if key in memo:
        return memo[key]

    # 相同子集的总分固定，每一轮允许新增至多一块。
    dp = {0: 0}
    for d in range(first, END - FASTEST + 1 - tick):
        previous = dp.copy()
        for j, (start, end, value) in enumerate(jobs):
            if start <= d <= end:
                flag = 1 << j
                for used, score in previous.items():
                    if not used & flag:
                        dp[used | flag] = score + value
    memo[key] = max(dp.values())
    return memo[key]


def rank(board, free, hand, enemy, dt, tick, legal, refill=0, stock=()):
    """从当前行动者视角评估每个合法动作。dt 是对手下次行动的相对轮次。"""
    masks = board.masks
    attack = 1.75 if len(hand) > 2 else 1.6
    expected = enemy
    if not enemy and 0 < refill <= 3:
        # 补盘未公开时只施加较轻的空间压力，不计为确定的受阻。
        dt = refill
        expected = [k for k in (1, 11, 6, 5, 10, 3) if stock[k]][:3]
        attack *= 0.55
    pressure = []
    for k in set(expected):
        x, y = masks[k] & free[dt], masks[k] & free[dt+1]
        weight = attack * (1 + PRIORITY[k] * 0.05)
        pressure.append((x, y, weight, LOG[x.bit_count()], LOG[y.bit_count()]))
    threat = windows(board, enemy, free, dt)
    memo = {}
    scores = []
    for k in set(hand):
        available = legal & masks[k]
        if not available:
            continue
        left = list(hand)
        left.remove(k)
        after = windows(board, left, free, 1)
        keep = []
        for j in set(left):
            x, y = masks[j] & free[1], masks[j] & free[2]
            keep.append((x, y, LOG[x.bit_count()], LOG[y.bit_count()]))
        span = TIME[k]
        base = PRIORITY[k] + 2 / (1 + available.bit_count() * 0.1)
        if tick >= 190:
            base = 0.35 * base + (5 * VALUE[k] if tick + span <= END else 0)

        while available:
            i = available.bit_length() - 1
            available ^= 1 << i
            allowed = ~board.conflict[i]
            score = base
            # 对数差强调从几个空位缩到零的影响，减弱宽松时的微小差别。
            for x, y, lx, ly in keep:
                score += (LOG[(x & allowed).bit_count()] - lx) * 1.7
                if span > 2:
                    score += (LOG[(y & allowed).bit_count()] - ly) * 0.8
            if span > dt:
                for x, y, w, lx, ly in pressure:
                    score += w * (lx - LOG[(x & allowed).bit_count()])
                    if span > dt + 1:
                        score += w * (ly - LOG[(y & allowed).bit_count()]) * 0.5

            if tick < 190:
                if after:
                    score -= 35 * stall(after, allowed, span, 1)
                if threat:
                    score += 32 * stall(threat, allowed, span, dt)
            else:
                if after:
                    score += 5 * payout(after, allowed, span, tick, 1, memo)
                if threat:
                    score -= 5 * payout(threat, allowed, span, tick, dt, memo)
            scores.append((score, i))
    return scores


def place(board, free, i, advance=0):
    """模拟落子，并按行动顺序决定是否进入下一轮。"""
    allowed = ~board.conflict[i]
    span = TIME[board.moves[i].kind]
    return [x & allowed if d < span else x
            for d, x in enumerate(free) if d >= advance]


def choose(v, board, legal):
    start = perf_counter()
    tick, p = v.tick, v.player
    hand, enemy = v.plates[p], v.plates[1-p]
    second = int(p != v.first)
    free = forecast(v, board)
    refill = v.refill[1-p] - tick
    stock = v.stocks[1-p]
    scores = rank(board, free, hand, enemy, second, tick, legal, refill, stock)
    scores.sort(reverse=True)
    top, chosen = scores[0]
    if (len(scores) == 1 or tick >= 189 or
            (not second and not enemy) or (second and len(hand) == 1)):
        return board.moves[chosen]

    # 只展开高分候选，同一品类最多占一半名额。始终保留一个合法答案。
    best = -float('inf')
    seen = {}
    count = 0
    for score, i in scores:
        if score < top - 17 or count >= WIDTH or perf_counter() - start > BUDGET:
            break
        k = board.moves[i].kind
        if seen.get(k, 0) >= WIDTH // 2:
            continue
        seen[k] = seen.get(k, 0) + 1
        count += 1
        left = list(hand)
        left.remove(k)
        future = place(board, free, i, second)

        if second:
            # 本轮后手，下轮先手，先看自己的连续两手，再预测对手回击。
            actions = board.legal(left, future[0])
            if actions:
                value, j = max(rank(board, future, left, enemy, 0, tick+1,
                                    actions, refill-1, stock))
                score += 0.75 * value
                left.remove(board.moves[j].kind)
                future = place(board, future, j)
            else:
                score -= 10
            actions = board.legal(enemy, future[0])
            if actions:
                score -= 0.32 * max(rank(board, future, enemy, left, 1, tick+1, actions))[0]
        else:
            # 本轮先手，对手可能连续放两块。第一手受阻也要检查下一轮。
            opp = list(enemy)
            actions = board.legal(opp, future[0])
            if actions:
                value, j = max(rank(board, future, opp, left, 1, tick, actions))
                score -= 0.55 * value
                opp.remove(board.moves[j].kind)
                future = place(board, future, j)
            else:
                score += 10
            actions = board.legal(opp, future[1])
            if actions:
                score -= 0.32 * max(rank(board, future[1:], opp, left, 0, tick+1, actions))[0]
        if score > best:
            best, chosen = score, i
    return board.moves[chosen]
