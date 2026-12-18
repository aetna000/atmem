"""File behaviour that differs on Windows: appends while indexing, deletes while idle, long paths, CRLF."""

from __future__ import annotations

import json
import os
import threading

from atmem.history.adapters._jsonl import os_path


def all_turns(store):
    return [dict(r) for r in store.db.execute("SELECT * FROM history_turns ORDER BY session_pk, seq")]


def test_host_keeps_appending_while_we_index(hist):
    hist.consent("claude")
    indexer = hist.indexer()
    path = hist.project / "busy.jsonl"
    stop = threading.Event()
    written = []

    def writer():
        with open(path, "ab") as stream:  # the host's own long-lived append handle
            for index in range(200):
                row = hist.user(f"busy prompt number {index}", sid="busy")
                stream.write((json.dumps(row) + "\n").encode())
                stream.flush()
                written.append(index)
                if stop.is_set():
                    break

    thread = threading.Thread(target=writer)
    thread.start()
    for _ in range(5):
        indexer.sync()
    thread.join()
    indexer.sync()
    busy = [t for t in all_turns(indexer.store) if t["content"].startswith("busy prompt")]
    assert len(busy) == len(written) == 200
    assert [t["seq"] for t in busy] == list(range(200))


def test_session_file_can_be_deleted_while_idle(hist):
    hist.consent("claude")
    indexer = hist.indexer()
    indexer.sync()
    os.remove(hist.claude_file)  # fails on Windows if the indexer kept a handle open
    hist.codex_file.rename(hist.codex_file.with_suffix(".moved"))


def test_paths_longer_than_260_characters(hist):
    hist.consent("claude")
    # Claude Code names project folders after the working directory, so they can be very long.
    project = hist.claude / "projects" / ("-home-dev-" + "deeply-nested-folder-" * 11)[:240]
    target = project / "long-session.jsonl"
    assert len(str(target)) > 260
    os.makedirs(os_path(project), exist_ok=True)
    with open(os_path(target), "wb") as stream:
        stream.write((json.dumps(hist.user("a prompt about the long path puffin")) + "\n").encode())
    from atmem.history.adapters.claude import ClaudeAdapter

    assert target in list(ClaudeAdapter(hist.claude / "projects").discover())
    indexer = hist.indexer()
    indexer.sync()
    assert [t["content"] for t in all_turns(indexer.store) if "puffin" in t["content"]] == [
        "a prompt about the long path puffin"]
    os.remove(os_path(target))
    indexer.sync()
    indexer.sync()
    assert not [t for t in all_turns(indexer.store) if "puffin" in t["content"]]


def test_crlf_session_files(hist):
    hist.consent("claude")
    path = hist.project / "crlf.jsonl"
    hist.write(path, [hist.user("first crlf prompt", sid="crlf"), hist.user("second crlf prompt", sid="crlf")],
               newline="\r\n")
    indexer = hist.indexer()
    indexer.sync()
    rows = [t for t in all_turns(indexer.store) if "crlf prompt" in t["content"]]
    assert [r["content"] for r in rows] == ["first crlf prompt", "second crlf prompt"]
    assert not any("\r" in r["content"] for r in rows)
