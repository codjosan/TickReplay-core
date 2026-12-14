"""Fixed-width big-endian tape with a declared length and a SHA-256 chain."""
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
import json
import shutil
import struct

from engine import Pool

HEADER = struct.Struct(">8sQ")
EVENT = struct.Struct(">QBBIiiq")
MAGIC = b"TICKRP01"
FRAME = EVENT.size + 64
ADD, REMOVE, COLLECT, SWAP = range(4)


def write_tape(path, events, count):
    import os
    from tempfile import NamedTemporaryFile
    header = HEADER.pack(MAGIC,count)
    with NamedTemporaryFile(dir=Path(path).parent, delete=False) as f:
        name = f.name
        try:
            f.write(header)
            previous = sha256(header).digest()
            actual = 0
            for seq, event in enumerate(events):
                body = EVENT.pack(seq,*event)
                digest = sha256(previous+body).digest()
                f.write(previous+body+digest)
                previous = digest
                actual += 1
            if actual != count:
                raise ValueError("event count mismatch")
            f.close()
            os.replace(name,path)
        finally:
            Path(name).unlink(missing_ok=True)


@dataclass
class Result:
    accepted: int
    reason: str
    offset: int
    state_hash: str


class Replay:
    def __init__(self, oracle=None):
        self.pools = [Pool() for _ in range(8)]
        self.oracle = oracle

    def apply(self, event):
        pid,kind,owner,a,b,n = event
        if pid >= len(self.pools):
            raise ValueError("invalid pool")
        pool = self.pools[pid]
        if kind in (ADD,REMOVE):
            if n <= 0:
                raise ValueError("invalid size")
            delta = n if kind == ADD else -n
            pool.modify(owner,a,b,delta)
            if self.oracle:
                self.oracle.modify(pid,owner,a,b,delta)
        elif kind == COLLECT and (a,b,n) == (0,0,0):
            pool.collect(owner)
        elif kind == SWAP and owner == 0:
            observe = self.oracle.observer(pid) if self.oracle else None
            pool.swap(a,n,b,observe)
        else:
            raise ValueError("invalid event")

    def state_hash(self):
        digest = sha256()
        def update(obj):
            digest.update(json.dumps(obj,sort_keys=True,separators=(",",":")).encode()+b"\n")
        for pid,p in enumerate(self.pools):
            update([pid,p.tick,p.price,p.liquidity,p.crossings,p.growth,p.fees,p.dust_q128])
            for k in p.keys:
                update(["tick",k,asdict(p.ticks[k])])
            for owner,pos in sorted(p.positions.items()):
                update(["lp",owner,asdict(pos)])
        return digest.hexdigest()

    def read(self, path, quarantine=None):
        if any(p.positions or p.price != 1<<96 or p.tick != 0 for p in self.pools):
            raise ValueError("replay requires fresh pools")
        if quarantine and Path(quarantine).resolve() == Path(path).resolve():
            raise ValueError("quarantine must be a separate path")
        with open(path,"rb") as stream:
            accepted = 0
            offset = 0
            header = stream.read(HEADER.size)
            reason = "invalid header"
            if len(header) == HEADER.size and header[:8] == MAGIC:
                _,count = HEADER.unpack(header)
                previous = sha256(header).digest()
                while True:
                    offset = stream.tell()
                    frame = stream.read(FRAME)
                    if accepted == count:
                        reason = "trailing bytes" if frame else "complete"
                        break
                    if len(frame) != FRAME:
                        reason = "truncated"
                        break
                    parent,body,digest = frame[:32],frame[32:-32],frame[-32:]
                    seq,*event = EVENT.unpack(body)
                    if sha256(parent+body).digest() != digest:
                        reason = "corruption"
                    elif seq < accepted:
                        reason = "duplicate" if seq == accepted-1 else "out of order"
                    elif seq > accepted:
                        reason = "gap or forward reorder"
                    elif parent != previous:
                        reason = "broken chain"
                    else:
                        try:
                            self.apply(event)
                        except ValueError as exc:
                            reason = str(exc)
                            break
                        previous = digest
                        accepted += 1
                        continue
                    break
            if quarantine and reason != "complete":
                stream.seek(offset)
                with open(quarantine,"wb") as rejected:
                    shutil.copyfileobj(stream,rejected)
        return Result(accepted,reason,offset,self.state_hash())
