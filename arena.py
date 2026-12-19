"""Local two-leg referee. Use python arena.py --help."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from contextlib import ExitStack
import json
from pathlib import Path
from queue import Queue, Empty
from statistics import mean
import subprocess
import sys
from threading import Thread
import time

from engine import MENU, Move, Rules, board_for, play, validate_plate
from sparring.bots import make

ROOT = Path(__file__).resolve().parent
LEVELS = {"weak":"greedy","mid":"minimax","strong":"budget"}
RULES = Rules(pool="limited")

class Player:
    def __init__(self,path,stack):
        self.path = path
        self.peak = [0.,0.]
        self.stack = stack
        self.started = False

    def launch(self):
        path = self.path
        proc = subprocess.Popen([sys.executable,"-B","-u",str(ROOT/"runner.py"),str(path)],
                                cwd=ROOT,stdin=subprocess.PIPE,stdout=subprocess.PIPE)
        self.proc = proc
        self.stack.callback(self.close)
        self.queue = Queue()
        def read():
            while True:
                data = proc.stdout.readline(65537)
                self.queue.put(data)
                if not data or len(data)>65536: return
        self.thread = Thread(target=read,daemon=True)
        self.thread.start()

    def close(self):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait()
        self.thread.join(timeout=1)
        self.proc.stdin.close()
        self.proc.stdout.close()

    def request(self,v,mask):
        first = not self.started
        start = time.perf_counter()
        if first:
            self.launch()
            self.started = True
        limit = 2.0 if first else .25
        raw = v._asdict()
        raw["rules"] = vars(v.rules)
        try:
            self.proc.stdin.write((json.dumps([raw,mask])+"\n").encode())
            self.proc.stdin.flush()
            data = self.queue.get(timeout=max(0,limit-time.perf_counter()+start))
            elapsed = time.perf_counter()-start
            if elapsed>limit: raise Empty
            self.peak[int(not first)] = max(self.peak[int(not first)],elapsed*1000)
            if not data: raise ValueError("程序退出")
            if len(data)>65536: raise ValueError("输出过长")
            return json.loads(data)
        except Empty:
            raise ValueError(f"{self.path} T{v.tick} 超过 {limit}s") from None
        except (OSError,ValueError) as e:
            raise ValueError(f"{self.path} T{v.tick} 通信失败 {e}") from None

    def draft(self,v,b):
        a = self.request(v,None)
        if not isinstance(a,list): raise ValueError(f"{self.path} T{v.tick} 装盘必须是列表")
        try:
            return validate_plate(a,v.stocks[v.player])
        except ValueError as e:
            raise ValueError(f"{self.path} T{v.tick} 装盘非法 {e}") from None

    def __call__(self,v,b,legal):
        a = self.request(v,hex(legal))
        if not isinstance(a,list) or len(a)!=4 or any(type(x)!=int for x in a):
            raise ValueError(f"{self.path} T{v.tick} 动作需要四个整数")
        m = Move(*a)
        if m not in b.index or not (legal>>b.index[m]&1):
            raise ValueError(f"{self.path} T{v.tick} 非法落点 {m}")
        return m

def fight(job):
    names,seed,record = job
    board_for(8)
    totals,peak,games = [0,0],[0.,0.],[]
    for leg in range(2):
        seats = names[::-1] if leg else names
        with ExitStack() as stack:
            players = []
            for p,name in enumerate(seats):
                if name in LEVELS:
                    player = make(LEVELS[name],2*seed+p)
                else:
                    path = (ROOT/("submission/bot.py" if name=="me" else name)).resolve()
                    if not path.is_relative_to(ROOT) or not path.is_file() or path.suffix!=".py":
                        raise ValueError(f"请指定工作区内的 .py 文件 {name}")
                    player = Player(path,stack)
                players.append(player)
            g = play(players,seed,RULES,record)
            for p,player in enumerate(players):
                totals[p^leg] += g["score"][p]
                if isinstance(player,Player):
                    peak = list(map(max,peak,player.peak))
            g["names"] = seats
            games.append(g)
    return dict(names=names,games=games,total=totals,peak=peak)

def replay(result,name):
    if not name or Path(name).name!=name or name in (".",".."):
        raise ValueError("--out 只填文件名，不带目录")
    base = ROOT/"replays"
    base.mkdir(exist_ok=True)
    labels = {x:("选手" if x=="me" else x if x in LEVELS else "自定义 "+str(i+1))
              for i,x in enumerate(result["names"])}
    data = json.dumps(dict(result,menu=MENU,labels=labels),ensure_ascii=True).replace("<",r"\u003c")
    (base/(name+".json")).write_text(data,encoding="utf8")
    template = (ROOT/"template.html").read_text(encoding="utf8")
    (base/(name+".html")).write_text(template.replace("__MATCH__",data),encoding="utf8")

def main():
    cli = argparse.ArgumentParser()
    sub = cli.add_subparsers(dest="cmd",required=True)
    for cmd in ("check","play","batch"):
        p = sub.add_parser(cmd)
        if cmd!="check":
            p.add_argument("a")
            p.add_argument("b")
        p.add_argument("--seed","--seed-base",type=int,default=42)
        if cmd=="play": p.add_argument("--out",default="demo")
        if cmd=="batch":
            p.add_argument("--games",type=int,default=10)
            p.add_argument("--workers",type=int,default=1)
    show = sub.add_parser("show")
    show.add_argument("path",type=Path)
    show.add_argument("tick",type=int,choices=None)
    show.add_argument("--leg",type=int,choices=[1,2],default=1)
    args = cli.parse_args()
    if args.cmd=="show":
        if not 1<=args.tick<=200: cli.error("轮次应为 1–200")
        g = json.loads(args.path.read_text(encoding="utf8"))["games"][args.leg-1]
        print(g["names"],json.dumps(g["frames"][args.tick-1],ensure_ascii=False))
        return
    names = ["me","weak"] if args.cmd=="check" else [args.a,args.b]
    count,workers = getattr(args,"games",1),getattr(args,"workers",1)
    if min(count,workers)<1: cli.error("场数及并发数须为正数")
    jobs = [(names,args.seed+i,args.cmd=="play") for i in range(count)]
    if workers==1:
        results = list(map(fight,jobs))
    else:
        with ProcessPoolExecutor(workers) as pool:
            results = list(pool.map(fight,jobs))
    if args.cmd=="play":
        replay(results[0],args.out)
        print("replays/"+args.out+".html")
    if count==1:
        for game in results[0]["games"]:
            print(game["names"],game["score"],"受阻",game["blocked"])
        print("两局合计",names,results[0]["total"])
    ds = [r["total"][0]-r["total"][1] for r in results]
    print(names[0],"胜/平/负",sum(x>0 for x in ds),ds.count(0),sum(x<0 for x in ds),
          "场均净胜分",round(mean(ds),2))
    if any(n not in LEVELS for n in names):
        print("选手进程首请求/后续请求最大耗时 ms",*[round(max(r["peak"][i] for r in results),2) for i in range(2)])

if __name__=="__main__":
    try:
        main()
    except (OSError,ValueError) as e:
        raise SystemExit(f"评测失败：{e}")

