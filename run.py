import argparse
from dataclasses import asdict
from pathlib import Path
from time import perf_counter
import json
import random

from audit import FeeOracle
from tape import ADD, REMOVE, COLLECT, SWAP, Replay, write_tape


def events(count,positions,seed):
    if not 8 <= positions <= count:
        raise ValueError("require 8 <= positions <= events")
    rng = random.Random(seed)
    bounds = [(-96,96),(-32,32),(-8,16),(0,64)]
    for owner in range(positions):
        lo,hi = bounds[(owner//8)%4]
        yield owner%8,ADD,owner,lo,hi,1024
    for i in range(count-positions):
        pid = (i//8)%8
        owner = pid + 8*rng.randrange((positions-1-pid)//8+1)
        lo,hi = bounds[(owner//8)%4]
        phase = i%8
        if phase == 0:
            yield pid,REMOVE,owner,lo,hi,128
            restore = owner,lo,hi
        elif phase == 1:
            yield pid,ADD,*restore,128
        elif phase in (2,5):
            token = int(phase == 2)
            yield pid,SWAP,0,token,48 if token else -48,10**8
        else:
            yield pid,COLLECT,owner,0,0,0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action",choices=("generate","replay"))
    parser.add_argument("tape",type=Path)
    parser.add_argument("--events",type=int,default=500000)
    parser.add_argument("--positions",type=int,default=25000)
    parser.add_argument("--seed",type=int,default=41)
    parser.add_argument("--oracle",action="store_true")
    parser.add_argument("--quarantine",type=Path)
    args = parser.parse_args()
    if args.action == "generate":
        write_tape(args.tape,events(args.events,args.positions,args.seed),args.events)
        return
    start = perf_counter()
    oracle = FeeOracle() if args.oracle else None
    engine = Replay(oracle)
    result = engine.read(args.tape,args.quarantine)
    report = asdict(result)
    if oracle:
        report["max_fee_error_units"] = oracle.verify(engine.pools)
    report["positions"] = sum(len(p.positions) for p in engine.pools)
    report["crossings"] = sum(p.crossings for p in engine.pools)
    report["events_per_second"] = round(result.accepted/(perf_counter()-start))
    print(json.dumps(report,indent=2))
    if result.reason != "complete":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
