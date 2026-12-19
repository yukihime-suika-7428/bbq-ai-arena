"""选手只需实现两个函数。当前为合法起点，可自由替换。"""
from engine import MENU, Move

def draft(v, board):
    # 按编号拿满 6 块，库存不足时取完。
    stock = v.stocks[v.player]
    return [k for k,n in enumerate(stock) for _ in range(min(n,6))][:6]

def choose(v, board, legal):
    # 每个置位对应 board.moves 的一个下标。这里选最低位。
    i = (legal & -legal).bit_length()-1
    return board.moves[i]

