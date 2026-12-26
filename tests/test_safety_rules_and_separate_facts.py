"""Safety rules are memories, and one message can hold several facts."""

from __future__ import annotations

import json
import subprocess
import sys
import time

import pytest

from atmem import Memory
from atmem.core.policy import forget_needle, is_forget_request
from atmem.extract import extract_facts
from atmem.mcp import MCPServer

THREE = "My name is Sam. My timezone is Sydney. Our deploy day is Tuesday."
RULES = [
    "Never delete customer records",
    "Never remove the audit table",
    "Do not remove the audit table",
    "Don't erase the logs.",
    "Please don't delete the backups folder",
    "Please don\u2019t delete the backups folder",
    "Please never erase the logs.",
    "You must not delete prod data.",
    "Remember that you must never delete prod data",
    "Always ask before you delete a branch.",
    "We remove trailing whitespace in CI",
    "I prefer that you delete unused imports",
    "Our script will remove old builds every Friday.",
]
REQUESTS = [
    "Forget my backup email.",
    "Please forget my shoe size.",
    "Delete my old address.",
    "Can you delete my old address?",
    "Could you please remove my phone number",
    "I want you to forget my phone number.",
    "Ok, now erase my phone number.",
    "Never mind, forget my phone number.",
    "You can forget my phone number.",
]


def _texts(memory: Memory) -> list[str]:
    return [row["content"] for row in memory.list("u")]


@pytest.mark.parametrize("text", RULES)
def test_a_safety_rule_or_statement_is_saved(text: str) -> None:
    memory = Memory(":memory:")
    assert not is_forget_request(text)
    result = memory.remember("u", text)
    assert result["outcome"] == "stored", result["reason"]
    assert len(_texts(memory)) == 1


@pytest.mark.parametrize("text", REQUESTS)
def test_a_request_to_forget_is_not_saved(text: str) -> None:
    memory = Memory(":memory:")
    assert is_forget_request(text)
    result = memory.remember("u", text)
    assert (result["outcome"], result["reason"]) == ("skipped", "forget_request")
    assert forget_needle(text)


@pytest.mark.parametrize("text", RULES)
def test_a_rule_never_forgets_anything(text: str) -> None:
    memory = Memory(":memory:")
    notes = ["The backups folder lives on the NAS.", "The audit table is in Postgres.", "The logs are in S3.",
             "Customer records are in Sydney.", "Prod data is encrypted.", "Unused imports are listed in lint.txt."]
    for note in notes:
        memory.remember("u", note, force=True)
    assert memory.forget("u", utterance=text)["deleted"] is False
    assert len(_texts(memory)) == len(notes)


def test_a_real_request_still_forgets_only_its_target() -> None:
    memory = Memory(":memory:")
    memory.remember("u", "The backups folder lives on the NAS.")
    memory.remember("u", "The office is in Sydney.")
    assert memory.forget("u", utterance="Never delete the logs. Please forget the backups folder.")["deleted"] is True
    assert _texts(memory) == ["The office is in Sydney."]


def test_a_request_to_forget_beside_a_fact_keeps_the_fact() -> None:
    memory = Memory(":memory:")
    memory.remember("u", "My phone is 555-0100. Forget my old number.")
    assert _texts(memory) == ["User's phone is 555-0100."]


def test_changing_one_fact_leaves_the_others() -> None:
    memory = Memory(":memory:")
    memory.remember("u", THREE)
    result = memory.remember("u", "My name is Samuel.")
    assert result["outcome"] == "updated"
    assert sorted(_texts(memory)) == ["Our deploy day is Tuesday.", "User's name is Samuel.", "User's timezone is Sydney."]
    assert any("Sydney" in row["content"] for row in memory.recall("u", "What is my timezone?"))
    assert any("Tuesday" in row["content"] for row in memory.recall("u", "Which day do we deploy?"))
    assert memory.inspect("u")["audit_chain_valid"] is True


def test_a_combined_memory_from_an_earlier_version_keeps_its_other_facts() -> None:
    memory = Memory(":memory:")
    memory.remember("u", THREE, interpreted_fact="User's name is Sam. My timezone is Sydney. Our deploy day is Tuesday.",
                    interpreted_fact_key="name")
    assert len(_texts(memory)) == 1
    memory.remember("u", "My timezone is Perth.")
    memory.remember("u", "My name is Samuel.")
    assert sorted(_texts(memory)) == ["Our deploy day is Tuesday.", "User's name is Samuel.", "User's timezone is Perth."]
    assert memory.inspect("u")["audit_chain_valid"] is True


def test_correcting_one_exact_memory_replaces_all_of_it() -> None:
    memory = Memory(":memory:")
    memory.remember("u", THREE, interpreted_fact="User's name is Sam. My timezone is Sydney.", interpreted_fact_key="name")
    [row] = memory.list("u")
    memory.correct_record("u", row["id"], "User's name is Samuel.")
    assert _texts(memory) == ["User's name is Samuel."]


@pytest.mark.parametrize(("text", "expected"), [
    ("My doctor is Dr. Smith. My dentist is Dr. J. Lee.", ["User's doctor is Dr. Smith.", "User's dentist is Dr. J. Lee."]),
    ("My city is St. Louis.", ["User's city is St. Louis."]),
    ("My site is docs.example.com/v2.1. My editor is Vim.", ["User's site is docs.example.com/v2.1.", "User's editor is Vim."]),
    ("My name is Sam and my timezone is Sydney", ["User's name is Sam.", "User's timezone is Sydney."]),
    ("My favorite band is Sam and the Shams", ["User's favorite band is Sam and the Shams."]),
    ("My backup email is a.b@example.com. It's only for work.", ["User's backup email is a.b@example.com. It's only for work."]),
    ("My name is Sam. What is the weather?", ["User's name is Sam."]),
    ("My name is Sam\nMy timezone is Sydney", ["User's name is Sam.", "User's timezone is Sydney."]),
    ("My name is Sam. Never delete the backups.", ["User's name is Sam.", "Never delete the backups."]),
])
def test_each_fact_is_separate_and_whole(text: str, expected: list[str]) -> None:
    facts = extract_facts(text, source_type="user_message")
    assert [fact.content for fact in facts] == expected
    for fact in facts:
        start, end = fact.source_span
        assert text[start:end] == fact.source_text


def test_the_same_holds_through_the_agent_tools() -> None:
    memory = Memory(":memory:")
    server = MCPServer(memory, default_subject="u")

    def call(name: str, **arguments):
        answer = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                "params": {"name": name, "arguments": arguments}})
        assert not answer["result"].get("isError"), answer
        return json.loads(answer["result"]["content"][0]["text"])

    call("add_memory", content="Never remove the audit table")
    call("memory_remember", message=THREE)
    call("memory_remember", message="My name is Samuel.")
    assert call("memory_forget", utterance="Please don't delete the audit table")["deleted"] is False
    assert sorted(_texts(memory)) == ["Never remove the audit table.", "Our deploy day is Tuesday.",
                                      "User's name is Samuel.", "User's timezone is Sydney."]


def test_the_same_holds_on_the_command_line(tmp_path) -> None:
    path = str(tmp_path / "memory.db")
    memory = Memory(path)
    memory.remember("u", "The backups folder lives on the NAS.")
    memory.close()

    def forget(utterance: str) -> bool:
        done = subprocess.run([sys.executable, "-m", "atmem.cli", "forget", path, "u", "--utterance", utterance],
                              capture_output=True, text=True, timeout=120)
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)["deleted"]

    assert forget("Please don't delete the backups folder") is False
    assert forget("Please forget the backups folder") is True


@pytest.mark.parametrize("text", [" " * 200_000, "My name is Sam. " + "It is so. " * 20_000, "The build is slow. " * 10_000])
def test_a_very_long_message_is_read_quickly(text: str) -> None:
    started = time.perf_counter()
    extract_facts(text, source_type="user_message")
    is_forget_request(text)
    assert time.perf_counter() - started < 5
