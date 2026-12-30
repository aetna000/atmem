import inspect
import sqlite3
import subprocess
import sys
import threading

import pytest

from atmem.broker import Broker, Conflict, Refused, Session


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def world(tmp_path):
    clock = Clock()
    broker = Broker(tmp_path / "b.db", retry_after=10, tries=2, clock=clock)
    for space in ("main", "other"):
        broker.create_workspace(space)
    keys = {
        "lead": broker.enrol("main", "lead"),
        "boss": broker.enrol("main", "boss", rights=["admin"]),
        "fin": broker.enrol("main", "fin", group="company.finance"),
        "pay": broker.enrol("main", "pay", group="company.finance.payroll"),
        "eu": broker.enrol("main", "eu", group="company.finance-eu"),
        "zed": broker.enrol("main", "zed"),
        "far": broker.enrol("other", "far", group="company.finance"),
    }
    yield broker, {n: broker.session(k) for n, k in keys.items()}, clock, tmp_path / "b.db"
    broker.close()


def test_no_agent_call_accepts_the_callers_name():
    for name, call in inspect.getmembers(Session, inspect.isfunction):
        if not name.startswith("_"):
            assert not {"author", "caller", "sender", "by", "workspace"} & set(inspect.signature(call).parameters), name


def test_session_claim_must_match_both_workspace_and_name(world):
    broker, _, _, _ = world
    key = broker.enrol("main", "alice")
    broker.enrol("other", "alice")
    broker.session(key, expected_identity=("main", "alice"))
    for identity in (("other", "alice"), ("main", "boss")):
        with pytest.raises(Refused):
            broker.session(key, expected_identity=identity)
    broker.revoke("main", "alice")
    with pytest.raises(Refused):
        broker.session(key, expected_identity=("main", "alice"))


def test_forged_and_revoked_keys_are_refused(world):
    broker, s, _, path = world
    with pytest.raises(Refused):
        broker.session("atb_guess")
    receipt = s["lead"].share("hello", agents=["zed"])
    broker.revoke("main", "zed")
    for call in (s["zed"].pull, lambda: s["zed"].open(receipt), lambda: s["zed"].search("hello")):
        with pytest.raises(Refused):
            call()
    with pytest.raises(ValueError):
        broker.enrol("main", "zed")
    assert not [r for r in sqlite3.connect(path).execute("SELECT key_sha256 FROM broker_agents") if (r[0] or "").startswith("atb_")]


def test_equal_text_from_two_authors_stays_two_records(world):
    _, s, _, _ = world
    s["lead"].share({"value": 5}, agents=["zed"])
    s["fin"].share({"value": 5}, agents=["zed"])
    assert [s["zed"].pull().author, s["zed"].pull().author] == ["lead", "fin"]


@pytest.mark.parametrize("body", ["é ☃ \n", {"a": [1, None, True, 1.5]}, "", 0, None, [], {"b": 1, "a": 2}])
def test_body_comes_back_as_written(world, body):
    _, s, _, _ = world
    receipt = s["lead"].share(body, agents=["zed"])
    assert s["zed"].pull().body == body
    s["zed"].confirm(receipt)
    assert s["zed"].pull() is None


def test_secrets_and_bad_requests_are_not_stored(world):
    _, s, _, _ = world
    for body, where in (("my password is hunter2-Xy81!", {"agents": ["zed"]}), ("x", {}), ("x", {"agents": []}),
                        ("x", {"agents": "zed"}), ("x", {"group": "a..b"}), ("x" * 70000, {"agents": ["zed"]}),
                        ({1: 2}, {"agents": ["zed"]}), (float("nan"), {"agents": ["zed"]})):
        with pytest.raises(ValueError):
            s["lead"].share(body, **where)
    assert s["zed"].pull() is None


def test_request_id_repeats_safely_and_detects_reuse(world):
    _, s, _, _ = world
    first = s["lead"].share("a", agents=["zed"], request_id="1")
    assert s["lead"].share("a", agents=["zed"], request_id="1") == first
    assert s["fin"].share("a", agents=["zed"], request_id="1") != first
    for body, who in (("b", ["zed"]), ("a", ["fin"])):
        with pytest.raises(Conflict):
            s["lead"].share(body, agents=who, request_id="1")


def test_group_reach_and_workspace_boundary(world):
    _, s, _, _ = world
    tree = s["lead"].share("tree", group="company.finance", below=True)
    only = s["lead"].share("only", group="company.finance")
    can = lambda r: {n for n in ("fin", "pay", "eu", "zed", "far", "lead") if s[n].open(r)}
    assert can(tree) == {"fin", "pay"} and can(only) == {"fin"}
    with pytest.raises(Refused):
        s["lead"].share("x", agents=["far"])


def test_block_wins_everywhere_and_can_be_lifted(world):
    _, s, clock, _ = world
    receipt = s["lead"].share("budget", group="company.finance", below=True)
    assert s["fin"].pull()
    s["pay"].pass_on(receipt, "fin")
    s["boss"].block("fin", "company.finance")
    clock.now += 11
    assert s["fin"].pull() is None and s["fin"].open(receipt) is None and s["fin"].search("budget") == []
    with pytest.raises(Refused):
        s["fin"].pass_on(receipt, "zed")
    s["boss"].leave("fin")
    s["boss"].join("fin", "company.finance")
    assert s["fin"].open(receipt) is None
    s["boss"].unblock("fin", "company.finance")
    assert s["fin"].open(receipt)


@pytest.mark.parametrize("call", ["join", "block", "unblock", "leave"])
def test_only_administrators_change_access_and_never_their_own(world, call):
    _, s, _, _ = world
    extra = () if call == "leave" else ("company",)
    for who in ("lead", "fin"):
        with pytest.raises(Refused):
            getattr(s[who], call)("zed", *extra)
    for target in ("boss", "far"):
        with pytest.raises(Refused):
            getattr(s["boss"], call)(target, *extra)


def test_each_right_stands_alone(world):
    broker, s, _, _ = world
    receipt = s["lead"].share("x", group="g")
    only = {r: broker.session(broker.enrol("main", "only-" + r, group="g", rights=[r])) for r in ("read", "write", "share", "admin")}
    receipt = s["lead"].share("x", group="g")
    calls = {"read": lambda a: a.pull(), "write": lambda a: a.share("y", agents=["zed"]),
             "share": lambda a: a.pass_on(receipt, "zed"), "admin": lambda a: a.failures()}
    for have, agent in only.items():
        for need, call in calls.items():
            if have == need:
                call(agent)
            else:
                with pytest.raises(Refused):
                    call(agent)
        assert bool(agent.open(receipt)) == (have == "read")


def test_retry_limit_failure_recovery_and_status(world):
    _, s, clock, _ = world
    receipt = s["lead"].share("x", agents=["zed", "fin"])
    assert s["lead"].status(receipt) == {"fin": "stored", "zed": "stored"}
    s["fin"].confirm(s["fin"].pull().receipt)
    assert s["zed"].pull().attempt == 1 and s["zed"].pull() is None
    clock.now += 10
    assert s["zed"].pull().attempt == 2 and s["boss"].failures() == []
    clock.now += 10
    assert s["zed"].pull() is None and s["boss"].failures() == [(receipt, "zed")]
    assert s["lead"].status(receipt) == {"fin": "acknowledged", "zed": "failed"}
    for who in ("fin", "zed", "boss"):
        with pytest.raises(Refused):
            s[who].status(receipt)
    s["boss"].recover(receipt, "zed")
    assert s["boss"].failures() == [] and s["zed"].pull().author == "lead"
    with pytest.raises(Refused):
        s["boss"].recover(receipt, "zed")


def test_confirm_needs_a_delivery(world):
    _, s, _, _ = world
    receipt = s["lead"].share("x", agents=["fin"])
    for who in ("zed", "fin"):
        with pytest.raises(Refused):
            s[who].confirm(receipt)


def test_withdrawn_text_is_gone(world):
    _, s, _, path = world
    receipt = s["lead"].share("regret", agents=["zed"], request_id="1")
    with pytest.raises(Refused):
        s["zed"].withdraw(receipt)
    s["lead"].withdraw(receipt)
    assert s["zed"].pull() is None and s["zed"].open(receipt) is None and s["zed"].search("regret") == []
    assert s["lead"].share("regret", agents=["zed"], request_id="1") == receipt and s["zed"].open(receipt) is None
    assert sqlite3.connect(path).execute("SELECT body FROM broker_records").fetchall() == [(None,)]


def test_search_treats_wildcards_as_text(world):
    _, s, _, _ = world
    s["lead"].share("100% done", agents=["zed"])
    s["lead"].share("plain", agents=["zed"])
    assert [r.body for r in s["zed"].search("%")] == ["100% done"] and s["zed"].search("_") == []


def test_two_connections_never_take_the_same_delivery(world, tmp_path):
    broker, s, _, path = world
    key = broker.enrol("main", "worker")
    sent = {s["lead"].share(n, agents=["worker"]) for n in range(40)}
    got = []

    def work():
        mine = Broker(path, retry_after=1000)
        agent = mine.session(key)
        while record := agent.pull():
            got.append(record.receipt)
        mine.close()
    threads = [threading.Thread(target=work) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(got) == 40 and set(got) == sent


def test_confirmed_writes_survive_a_killed_process(world):
    _, s, _, path = world
    key = world[0].enrol("main", "writer")
    code = ("import sys; from atmem.broker import Broker\ns = Broker(sys.argv[1]).session(sys.argv[2])\n"
            "while True: print(s.share('n', agents=['zed']), flush=True)")
    process = subprocess.Popen([sys.executable, "-c", code, str(path), key], stdout=subprocess.PIPE, text=True)
    receipts = [process.stdout.readline().strip() for _ in range(30)]
    process.kill()
    process.communicate()
    assert all(len(r) == 32 and s["zed"].open(r) for r in receipts)
