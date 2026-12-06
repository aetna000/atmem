"""RFC 9162 section 2.1. Levels store completed perfect subtrees."""

from .encoding import sha

EMPTY = sha(b"")


def leaf(data):
    return sha(b"\x00" + data)


def node(left, right):
    return sha(b"\x01" + left + right)


def _split(size):
    return 1 << ((size - 1).bit_length() - 1)


class Tree:
    def __init__(self, leaves=()):
        self._levels: list[list[bytes]] = [[]]
        for data in leaves:
            self.append(data)

    def __len__(self):
        return len(self._levels[0])

    def append(self, data):
        digest = leaf(data)
        level = 0
        while True:
            nodes = self._levels[level]
            nodes.append(digest)
            if len(nodes) % 2:
                return
            digest = node(nodes[-2], nodes[-1])
            level += 1
            if level == len(self._levels):
                self._levels.append([])

    def _range(self, start, size):
        if size == 0:
            return EMPTY
        if size & (size - 1) == 0:
            return self._levels[size.bit_length() - 1][start // size]
        k = _split(size)
        return node(self._range(start, k), self._range(start + k, size - k))

    def _size(self, size):
        if size is None:
            return len(self)
        if type(size) is not int or not 0 <= size <= len(self):
            raise ValueError("invalid tree size")
        return size

    def root(self, size=None):
        return self._range(0, self._size(size))

    def inclusion(self, index, size=None):
        size = self._size(size)
        if type(index) is not int or not 0 <= index < size:
            raise ValueError("invalid leaf index")

        def path(start, n):
            if n == 1:
                return []
            k = _split(n)
            if index < start + k:
                return path(start, k) + [self._range(start + k, n - k)]
            return path(start + k, n - k) + [self._range(start, k)]

        return path(0, size)

    def consistency(self, old, size=None):
        size = self._size(size)
        if type(old) is not int or not 0 <= old <= size:
            raise ValueError("invalid prefix size")

        def path(start, m, n, known):
            if m == n:
                return [] if known else [self._range(start, n)]
            k = _split(n)
            if m <= k:
                return path(start, m, k, known) + [self._range(start + k, n - k)]
            return path(start + k, m - k, n - k, False) + [self._range(start, k)]

        return path(0, old, size, True) if old else []


def _hashes(values):
    return all(isinstance(h, bytes) and len(h) == 32 for h in values)


def verify_inclusion(data, index, size, root, proof):
    if (
        type(index) is not int
        or type(size) is not int
        or not 0 <= index < size
        or not _hashes([root, *proof])
    ):
        return False
    last = size - 1
    digest = leaf(data)
    for sibling in proof:
        if last == 0:
            return False
        if index & 1 or index == last:
            digest = node(sibling, digest)
            while index and not index & 1:
                index >>= 1
                last >>= 1
        else:
            digest = node(digest, sibling)
        index >>= 1
        last >>= 1
    return last == 0 and digest == root


def verify_consistency(old, size, old_root, root, proof):
    if (
        type(old) is not int
        or type(size) is not int
        or not 0 <= old <= size
        or not _hashes([old_root, root, *proof])
    ):
        return False
    if old == size:
        return not proof and old_root == root and (old != 0 or root == EMPTY)
    if old == 0:
        return not proof and old_root == EMPTY
    first, last = old - 1, size - 1
    while first & 1:
        first >>= 1
        last >>= 1
    hashes = iter(proof)
    left = right = old_root if first == 0 else next(hashes, None)
    if left is None:
        return False
    for sibling in hashes:
        if last == 0:
            return False
        if first & 1 or first == last:
            left = node(sibling, left)
            right = node(sibling, right)
            while first and not first & 1:
                first >>= 1
                last >>= 1
        else:
            right = node(right, sibling)
        first >>= 1
        last >>= 1
    return last == 0 and left == old_root and right == root
