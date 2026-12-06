"""Content commitments and selective disclosure."""

from .encoding import jcs, keyed, sha, tag, unhex

META_FIELDS = {"source_id", "item_id", "version", "media_type"}


def _meta_bytes(meta):
    if not isinstance(meta, dict) or meta.keys() != META_FIELDS:
        raise ValueError("invalid block metadata")
    return jcs(meta)


def _commit(salt, meta_bytes, content_hash):
    return sha(tag("block") + salt + sha(meta_bytes) + content_hash)


def block(key, meta, content):
    meta_bytes = _meta_bytes(meta)
    content_hash = sha(content)
    salt = keyed(key, "salt", meta_bytes + content_hash)
    return {
        "meta": meta.copy(),
        "content": content.hex(),
        "salt": salt.hex(),
        "commit": _commit(salt, meta_bytes, content_hash).hex(),
    }


def erase(item):
    """Replace the caller's disclosure in place. Other copies are independent."""
    digest = unhex(item["commit"], 32)
    item.clear()
    item.update(commit=digest.hex(), erased=True)


def check_block(item, require_content=False):
    digest = unhex(item["commit"], 32)
    if item.keys() == {"commit"} or (item.keys() == {"commit", "erased"} and item["erased"] is True):
        if require_content:
            raise ValueError("missing block opening")
        return digest
    if item.keys() != {"commit", "meta", "content", "salt"}:
        raise ValueError("incomplete block opening")
    actual = _commit(unhex(item["salt"], 32), _meta_bytes(item["meta"]), sha(unhex(item["content"])))
    if digest != actual:
        raise ValueError("block commitment mismatch")
    return digest
