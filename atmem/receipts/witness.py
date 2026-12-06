"""A witness instance follows one pinned gateway log."""

from threading import Lock

from .encoding import uint
from .log import check_head
from .merkle import EMPTY, verify_consistency
from .receipts import sign


def statement(sth, t_witness):
    return {"sth": sth, "t_witness": uint(t_witness)}


class Witness:
    def __init__(self, witness_id, key, gateway_key_id, gateway_public):
        self.witness_id = witness_id
        self.key = key
        self.gateway_key_id = gateway_key_id
        self.gateway_public = gateway_public
        self._history = []
        self._lock = Lock()

    @property
    def history(self):
        return tuple(self._history)

    def cosign(self, head, proof, t_witness):
        size, root = check_head(head, self.gateway_key_id, self.gateway_public)
        if uint(t_witness) < head["sth"]["t"]:
            raise ValueError("head dated after witness observation")
        with self._lock:
            old, old_root = self._history[-1] if self._history else (0, EMPTY)
            if size < old:
                raise ValueError("ROLLBACK")
            if not verify_consistency(old, size, old_root, root, proof):
                raise ValueError("FORK")
            signature = sign(self.key, "witness", statement(head["sth"], t_witness))
            self._history.append((size, root))
        return {"witness_id": self.witness_id, "t_witness": t_witness, "sig": signature}
