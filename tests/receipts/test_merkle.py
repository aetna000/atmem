import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from atmem.receipts.merkle import EMPTY, Tree, verify_consistency, verify_inclusion

# Published kInputs, kSHA256Roots, kSHA256Paths and kSHA256Proofs:
# https://github.com/google/certificate-transparency/blob/master/cpp/merkletree/merkle_tree_test.cc
LEAVES = [
    bytes.fromhex(s)
    for s in (
        "",
        "00",
        "10",
        "2021",
        "3031",
        "40414243",
        "5051525354555657",
        "606162636465666768696a6b6c6d6e6f",
    )
]
ROOTS = [
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "6e340b9cffb37a989ca544e6bb780a2c78901d3fb33738768511a30617afa01d",
    "fac54203e7cc696cf0dfcb42c92a1d9dbaf70ad9e621f4bd8d98662f00e3c125",
    "aeb6bcfe274b70a14fb067a5e5578264db0fa9b51af5e0ba159158f329e06e77",
    "d37ee418976dd95753c1c73862b9398fa2a2cf9b4ff0fdfe8b30cd95209614b7",
    "4e3bbb1f7b478dcfe71fb631631519a3bca12c9aefca1612bfce4c13a86264d4",
    "76e67dadbcdf1e10e1b74ddc608abd2f98dfb16fbce75277b5232a127f2087ef",
    "ddb89be403809e325750d3d263cd78929c2942b7942a34b77e122c9594a74c8c",
    "5dc9da79a70659a9ad559cb701ded9a2ab9d823aad2f4960cfe370eff4604328",
]
A = "96a296d224f285c67bee93c30f8a309157f0daa35dc5b87e410b78630a09cfc7"
B = "5f083f0a1a33ca076a95279832580db3e0ef4584bdff1f54c8a360f50de3031e"
C = "6b47aaf29ee3c2af9af889bc1fb9254dabd31177f16232dd6aab035ca39bf6e4"
D = "bc1a0643b12e4d2d7c77918f44e0f4f79a838b6cf9ec5b5c283e1f4d88599e6b"
E = "ca854ea128ed050b41b35ffc1b87b8eb2bde461e9e3b5596ece6b9d5975a0ae0"
F = "0ebc5d3437fbe2db158b9f126a1d118e308181031d0a949f8dededebc558ef6a"


def test_published_roots():
    tree = Tree(LEAVES)
    assert [tree.root(i).hex() for i in range(9)] == ROOTS


@pytest.mark.parametrize(
    "index,size,expected",
    [(0, 1, []), (0, 8, [A, B, C]), (5, 8, [D, E, ROOTS[4]]), (2, 3, [ROOTS[2]]), (1, 5, [ROOTS[1], B, D])],
)
def test_published_paths(index, size, expected):
    proof = [bytes.fromhex(h) for h in expected]
    assert Tree(LEAVES).inclusion(index, size) == proof
    assert verify_inclusion(LEAVES[index], index, size, bytes.fromhex(ROOTS[size]), proof)


@pytest.mark.parametrize(
    "old,size,expected", [(1, 1, []), (1, 8, [A, B, C]), (6, 8, [F, E, ROOTS[4]]), (2, 5, [B, D])]
)
def test_published_consistency(old, size, expected):
    proof = [bytes.fromhex(h) for h in expected]
    assert Tree(LEAVES).consistency(old, size) == proof
    assert verify_consistency(old, size, bytes.fromhex(ROOTS[old]), bytes.fromhex(ROOTS[size]), proof)


def flip(path, pos, mask):
    changed = path.copy()
    i, offset = divmod(pos % (len(path) * 32), 32)
    digest = bytearray(path[i])
    digest[offset] ^= mask
    changed[i] = bytes(digest)
    return changed


@settings(max_examples=45, deadline=None)
@given(st.integers(0, 300), st.binary(max_size=32), st.integers(0, 10000), st.integers(1, 255))
@example(0, b"", 0, 1)
@example(300, b"test", 999, 255)
def test_all_proofs_at_random_sizes(size, salt, position, mask):
    leaves = [salt + i.to_bytes(2, "big") for i in range(size)]
    tree = Tree(leaves)
    root = tree.root()
    for i, data in enumerate(leaves):
        proof = tree.inclusion(i)
        assert verify_inclusion(data, i, size, root, proof)
        assert not verify_inclusion(data + b"x", i, size, root, proof)
        if proof:
            assert not verify_inclusion(data, i, size, root, flip(proof, position, mask))
    for old in range(size + 1):
        proof = tree.consistency(old)
        before = tree.root(old)
        assert verify_consistency(old, size, before, root, proof)
        if proof:
            assert not verify_consistency(old, size, before, root, flip(proof, position, mask))


@settings(max_examples=25, deadline=None)
@given(st.integers(2, 300), st.integers(0, 300), st.integers(1, 255))
def test_every_path_byte(size, choice, mask):
    tree = Tree(i.to_bytes(2, "big") for i in range(size))
    index = choice % size
    old = choice % (size - 1) + 1
    path, proof = tree.inclusion(index), tree.consistency(old)
    for pos in range(len(path) * 32):
        assert not verify_inclusion(
            index.to_bytes(2, "big"), index, size, tree.root(), flip(path, pos, mask)
        )
    for pos in range(len(proof) * 32):
        assert not verify_consistency(old, size, tree.root(old), tree.root(), flip(proof, pos, mask))


def test_invalid_bounds_and_lengths():
    tree = Tree(LEAVES)
    for f, args in [(tree.root, (-1,)), (tree.inclusion, (8,)), (tree.consistency, (9,))]:
        with pytest.raises(ValueError):
            f(*args)
    assert not verify_inclusion(b"", 0, 0, EMPTY, [])
    assert not verify_inclusion(b"", 0, 1, tree.root(1), [EMPTY])
    assert not verify_consistency(0, 0, bytes(32), bytes(32), [])
    assert not verify_consistency(2, 1, EMPTY, EMPTY, [])
    assert not verify_consistency(0, 1, EMPTY, tree.root(1), [EMPTY])
    assert not verify_consistency(3, 8, tree.root(3), tree.root(), [])
    assert not verify_consistency(1, 8, tree.root(1), tree.root(), tree.consistency(1) + [EMPTY])
