"""炭火对决。

一盘留两块快肉把出餐节奏保住，和牛最多两块；锅上还有和牛时牛排只拿一块，
剩下的格子给厚切。落子放还能烤完的最高分，同样分值选离锅心最远的格。
陪练习惯把和牛锚在 (5,1)，我们锚在对面的锅边，两边各放各的。
"""
from engine import MENU

VALUE = tuple(f.value for f in MENU)
TIME = tuple(f.time for f in MENU)
BODY = (11, 1, 5, 6, 10, 3, 7, 8, 4, 0, 9, 2)
FILLERS = (9, 2, 4, 0)

_READY = False
MOVES = KIND = None


def boot(board):
    global _READY, MOVES, KIND
    if _READY:
        return
    MOVES = board.moves
    KIND = [m.kind for m in MOVES]
    _READY = True


def _live(k, tick):
    return tick + TIME[k] <= 200


def _cap(k, body, stock, tick):
    if k == 11:
        return 2
    if k == 1:
        holding = any(x == 11 for x in body) or (stock[11] > 0 and _live(11, tick))
        return 1 if holding else 2
    return 3


def draft(v, board):
    boot(board)
    tick = v.tick
    stock = list(v.stocks[v.player])
    need = min(6, sum(stock))
    if need <= 0:
        return []
    fillers = []
    worst = tick + need - 1
    if _live(11, tick):
        for k in FILLERS:
            if len(fillers) >= 2:
                break
            if stock[k] > 0 and _live(k, worst):
                fillers.append(k)
                stock[k] -= 1
    body = []
    slots = need - len(fillers)
    for k in BODY:
        cap = _cap(k, body, stock, tick)
        while len(body) < slots and stock[k] > 0 and body.count(k) < cap:
            if not _live(k, tick + len(body)):
                break
            body.append(k)
            stock[k] -= 1
    plate = body + fillers
    while len(plate) < need:
        slot = len(plate)
        best, score = None, -10**9
        for k in range(12):
            if stock[k] <= 0:
                continue
            if _live(k, tick + slot):
                over = plate.count(k) >= _cap(k, plate, stock, tick)
                s = VALUE[k] - (400 if over else 0)
            else:
                s = -1000 - TIME[k]
            if s > score:
                score, best = s, k
        plate.append(best)
        stock[best] -= 1
    return plate


def choose(v, board, legal):
    boot(board)
    tick = v.tick
    best_i = None
    best_key = None
    mask = legal
    moves = MOVES
    kind = KIND
    while mask:
        bit = mask & -mask
        i = bit.bit_length() - 1
        mask ^= bit
        k = kind[i]
        mv = moves[i]
        far = mv.x * mv.x + mv.y * mv.y
        if _live(k, tick):
            key = (1, VALUE[k], far, -i)
        else:
            key = (0, -TIME[k], -far, -i)
        if best_key is None or key > best_key:
            best_key = key
            best_i = i
    mv = moves[best_i]
    return [mv.kind, mv.x, mv.y, mv.turn]
