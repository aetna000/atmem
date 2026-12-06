"""Ordered packs. A delta always commits to the fully expanded list."""

from .encoding import ZERO, jcs, keyed, sha, tag, unhex
from .merkle import Tree


def policy_hash(key, snapshot):
    return keyed(key, "policy", jcs(snapshot)).hex()


def pack_id(root, policy, parent, count):
    previous = ZERO if parent is None else unhex(parent, 32)
    return sha(tag("pack") + root + unhex(policy, 32) + previous + count.to_bytes(8, "big")).hex()


def pack(blocks, policy, parent=None):
    items = list(blocks)
    root = Tree(unhex(item["commit"], 32) for item in items).root()
    return {
        "blocks": items,
        "root": root.hex(),
        "policy_hash": policy,
        "parent_pack_id": parent,
        "pack_id": pack_id(root, policy, parent, len(items)),
    }
