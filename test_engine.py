import random
import tempfile
import unittest
from pathlib import Path
from fractions import Fraction

from audit import FeeOracle
from engine import Pool,Q96,sqrt_price
from run import events
from tape import FRAME,HEADER,Replay,write_tape
from tick_vectors import PRICES


class IntegerMath(unittest.TestCase):
    def test_full_grid(self):
        for tick,expected in enumerate(PRICES,-1024):
            self.assertEqual(sqrt_price(tick),expected)

    def test_partial_step(self):
        for token in (0,1):
            p = Pool()
            p.modify(1,-500,500,10**10)
            used,out = p.swap(token,10000,400 if token else -400)
            net = 9970
            expected = (Fraction(Q96*10**10,10**10+net) if token == 0
                        else Fraction(Q96*(10**10+net),10**10))
            price = (-(-expected.numerator//expected.denominator) if not token else int(expected))
            self.assertEqual(p.price,price)
            self.assertEqual(used,10000)
            self.assertGreater(out,0)

    def test_reinitialize_and_collect(self):
        oracle = FeeOracle()
        r = Replay(oracle)
        for e in [(0,0,1,-100,100,100000),(0,0,2,0,20,50000),
                  (0,3,0,1,40,10**6),(0,1,2,0,20,50000),
                  (0,2,2,0,0,0),(0,3,0,0,-40,10**6),
                  (0,0,2,0,20,20000),(0,3,0,1,40,10**6)]:
            r.apply(e)
        oracle.verify(r.pools)
        r.pools[0].collect(2)
        self.assertEqual(r.pools[0].collect(2),[0,0])


class TapeFaults(unittest.TestCase):
    def test_random_faults(self):
        rng = random.Random(870)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            clean,broken,bad = (root/s for s in ("clean","broken","bad"))
            stream = list(events(360,40,17))
            write_tape(clean,stream,len(stream))
            raw = clean.read_bytes()
            for _ in range(8):
                index = rng.randrange(2,len(stream)-2)
                start = HEADER.size+index*FRAME
                cut = rng.randrange(FRAME)
                modified = bytearray(raw)
                modified[start+cut] ^= 1
                nxt = start+FRAME
                variants = [
                    (raw[:start+cut],"truncated"),
                    (bytes(modified),"corruption"),
                    (raw[:start]+raw[nxt:],"gap or forward reorder"),
                    (raw[:start]+raw[start-FRAME:start]+raw[start:],"duplicate"),
                    (raw[:start]+raw[start-2*FRAME:start-FRAME]+raw[start:],"out of order"),
                    (raw[:start]+raw[nxt:nxt+FRAME]+raw[start:nxt]+raw[nxt+FRAME:],"gap or forward reorder"),
                ]
                prefix = Replay()
                for e in stream[:index]:
                    prefix.apply(e)
                for content,reason in variants:
                    broken.write_bytes(content)
                    result = Replay().read(broken,bad)
                    self.assertEqual(result.reason,reason)
                    self.assertEqual(result.accepted,index)
                    self.assertEqual(result.state_hash,prefix.state_hash())
                    self.assertEqual(bad.read_bytes(),content[start:])
