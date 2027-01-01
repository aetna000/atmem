"""Runs the 15 GMES memory broker tests against AtMem's own broker, with no gateway in between.

    python benchmarks/memory_broker/adapter.py --suite /path/to/brain/research/memory-broker

The suite is not copied here. It is a draft (gmes-org/brain, pull request 14) by the maintainer of AtMem.
Every agent gets its own key and its own database connection, as separate processes would have.
"""
import argparse
from copy import copy
import asyncio
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
RIGHTS = {"r": "read", "w": "write", "s": "share", "a": "admin"}


def build(suite, postgres_bin=None):
    sys.path[:0] = [str(ROOT), str(suite)]
    from atmem import broker as ab
    from tests15 import Delivery, NotSupported, Refused

    def allowed(call, *args, **kwargs):
        try:
            return call(*args, **kwargs)
        except ab.Refused as error:
            raise Refused(str(error)) from None

    def delivery(record):
        return Delivery(record.receipt, record.author, record.body) if record else None

    class Space:
        offers_receipts, opens_older, tries = True, False, 3

        def __init__(self, path, cast, wait, pair):
            self.pair, self.prefix = pair, f"w{path.stem}_" if pair else ""
            self.keys, self.connections, self.cast = {}, {}, cast
            self.wait, self.retry_after = wait, wait * 1.5
            self.brokers, self.agents = [self.connect(path)], {}
            for name in ("main", "other"):
                self.brokers[0].create_workspace(self.prefix + name)
            for name, a in cast.items():
                key = self.brokers[0].enrol(self.prefix + a.workspace, name, group=a.group, rights={RIGHTS[r] for r in a.rights})
                self.brokers.append(self.connect(path))
                self.keys[name] = key
                self.connections[name] = self.brokers[-1]
                self.agents[name] = self.authenticate(name, name)

        def authenticate(self, name, by):
            return allowed(self.connections[by].session, self.keys[by],
                           expected_identity=(self.prefix + self.cast[name].workspace, name))

        async def login(self, name, by):
            self.authenticate(name, by)
            return True

        def as_other(self, agent, other):
            view = copy(self)
            view.agents = {other: self.authenticate(other, agent)}
            return view

        def connect(self, path):
            if self.pair:
                return ab.PostgresBroker(self.pair.dsn, initialize=False, retry_after=self.wait, tries=self.tries)
            return ab.Broker(path, retry_after=self.wait, tries=self.tries)

        def close(self):
            for broker in self.brokers:
                broker.close()

        async def call(self, method, *args, **kwargs):
            # psycopg is synchronous. A replica commit for one worker must
            # allow the other workers to keep polling their independent inboxes.
            if self.pair:
                return await asyncio.to_thread(allowed, method, *args, **kwargs)
            return allowed(method, *args, **kwargs)

        async def share(self, agent, record, to, key=None):
            kind, target = to
            where = {"agents": target} if kind == "to" else {"group": target, "below": kind == "tree"}
            if self.pair and key is not None:
                import psycopg
                if self.pair.error:
                    raise self.pair.error
                try:
                    return await self.call(self.agents[agent].share, record, request_id=str(key), **where)
                except psycopg.OperationalError as exc:
                    # Let the suite retry this same request ID within its own deadline.
                    raise Refused("PostgreSQL write unconfirmed") from exc
            return await self.call(self.agents[agent].share, record, request_id=None if key is None else str(key), **where)

        async def pull(self, agent):
            return delivery(await self.call(self.agents[agent].pull))

        async def confirm(self, agent, d):
            await self.call(self.agents[agent].confirm, d.receipt)

        async def open(self, agent, receipt):
            return delivery(await self.call(self.agents[agent].open, receipt))

        async def search(self, agent, word):
            return [delivery(r) for r in await self.call(self.agents[agent].search, word)]

        async def pass_on(self, agent, receipt, name):
            await self.call(self.agents[agent].pass_on, receipt, name)

        async def join(self, by, agent, group):
            await self.call(self.agents[by].join, agent, group)

        async def leave(self, by, agent):
            await self.call(self.agents[by].leave, agent)

        async def block(self, by, agent, group):
            await self.call(self.agents[by].block, agent, group)

        async def status(self, agent, receipt):
            return await self.call(self.agents[agent].status, receipt)

        async def failures(self, by):
            return await self.call(self.agents[by].failures)

        async def recover(self, by, receipt, name):
            await self.call(self.agents[by].recover, receipt, name)

    class System:
        async def start(self, test, workers):
            self.pair = None
            self.workers = workers
            self.arrived = []
            self.test, self.folder, self.spaces, self.count = test, tempfile.TemporaryDirectory(), {}, 0

            if postgres_bin:
                from cluster import LocalPair
                self.pair = LocalPair(postgres_bin)
                await asyncio.to_thread(self.pair.start)
                ab.PostgresBroker(self.pair.dsn).close()

        async def stop(self):
            for space in self.spaces.values():
                space.close()
            self.folder.cleanup()
            if self.pair:
                await asyncio.to_thread(self.pair.close)

        async def space(self, worker):
            if worker in self.spaces:
                self.spaces.pop(worker).close()
            self.count += 1
            path = Path(self.folder.name) / f"{self.count}.db"
            wait = 0.25 if self.test.fast_retry else (1 if self.test.crash else 30)
            args = path, self.test.cast, wait, self.pair
            self.spaces[worker] = await asyncio.to_thread(Space, *args) if self.pair else Space(*args)
            return self.spaces[worker]

        async def crash(self, space=None, kill=None):
            if not self.pair or kill is None:
                raise NotSupported("server failure requires --postgres-bin and the GMES crash callback")
            # Every worker has committed its first four records before one shared primary dies.
            pending = asyncio.get_running_loop().create_future()
            self.arrived.append(pending)
            if len(self.arrived) == self.workers:
                waiting, self.arrived = self.arrived, []
                try:
                    pid = self.pair.primary.pid
                    kill(pid)
                    for future in waiting:
                        future.set_result(pid)
                except Exception as exc:
                    for future in waiting:
                        if not future.done():
                            future.set_exception(exc)
            return await asyncio.wait_for(pending, 35)

        async def after_crash(self, space):
            pass

    return System


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--suite", type=Path, required=True)
    p.add_argument("--blocks", type=int, default=96)
    p.add_argument("--tests", type=lambda s: [int(x) for x in s.split(",")])
    p.add_argument("--seed", type=int, default=20261230)
    p.add_argument("--at-once", type=int, default=4)
    p.add_argument("--json", type=Path)
    p.add_argument("--postgres-bin", type=Path, help="Start disposable local PostgreSQL pairs. Test 13 kills their primaries.")
    a = p.parse_args()
    system = build(a.suite.resolve(), a.postgres_bin)
    from run import measure
    from tests15 import TESTS

    tests = [t for t in TESTS if not a.tests or t.number in a.tests]
    rows = asyncio.run(measure(system, tests, a.blocks, 8, a.seed, a.at_once))
    if a.json:
        a.json.write_text(json.dumps({"system": "atmem", "backend": "postgres" if a.postgres_bin else "sqlite", "seed": a.seed, "rows": rows}, indent=1) + "\n")
    sys.exit(any(r["verdict"] != "pass" for r in rows))


if __name__ == "__main__":
    main()
