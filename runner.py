"""Private JSON-lines adapter. Each game starts a new interpreter."""
import importlib.util
import json
import sys
from engine import Rules, View, Move, board_for

def main():
    spec = importlib.util.spec_from_file_location("entry_bot",sys.argv[1])
    bot = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = bot
    spec.loader.exec_module(bot)
    board = board_for(8)
    for line in sys.stdin:
        raw,mask = json.loads(line)
        v = View(Rules(**raw["rules"]),raw["tick"],raw["player"],
                 tuple(map(tuple,raw["plates"])),tuple(raw["scores"]),
                 tuple((p,Move(*m),end) for p,m,end in raw["grill"]),
                 tuple(raw["refill"]),raw["first"],tuple(map(tuple,raw["stocks"])))
        result = bot.draft(v,board) if mask is None else bot.choose(v,board,int(mask,16))
        print(json.dumps(result),flush=True)

if __name__=="__main__":
    main()

