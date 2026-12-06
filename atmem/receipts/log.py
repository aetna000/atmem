"""Append-only digest log and signed checkpoints."""

from .encoding import uint, unhex
from .merkle import EMPTY, Tree
from .receipts import authentic, entry, sign


def check_head(head, key_id, public_key):
    sth = head["sth"]
    if sth.keys() != {"size", "root", "t", "gateway_key_id"} or sth["gateway_key_id"] != key_id:
        raise ValueError("invalid head fields or gateway")
    size = uint(sth["size"])
    uint(sth["t"])
    root = unhex(sth["root"], 32)
    if size == 0 and root != EMPTY:
        raise ValueError("invalid empty root")
    if not authentic(public_key, "sth", sth, head["sig"]):
        raise ValueError("invalid gateway head signature")
    return size, root


class Log:
    def __init__(self, key_id, key):
        self.tree = Tree()
        self.key_id = key_id
        self.key = key

    def append(self, signed):
        self.tree.append(entry(signed))
        return len(self.tree) - 1

    def head(self, t):
        sth = {
            "size": len(self.tree),
            "root": self.tree.root().hex(),
            "t": uint(t),
            "gateway_key_id": self.key_id,
        }
        return {"sth": sth, "sig": sign(self.key, "sth", sth)}
