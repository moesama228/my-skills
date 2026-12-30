"""Inspect one local Codex thread in offline snapshots. Python 3.11+."""
import argparse
import hashlib
import json
import sqlite3
import sys
import tomllib
import uuid
from contextlib import closing
from pathlib import Path


class Unverified(Exception):
    pass


def require(condition, code):
    if not condition:
        raise Unverified(code)


def snapshot(path):
    require(path.is_file(), "missing_database")
    # immutable ignores outstanding writes. An alias can hide the real sidecars.
    require(not path.is_symlink() and path.stat().st_nlink == 1, "use_consistent_snapshot")
    path = path.resolve(strict=True)
    for suffix in ("-wal", "-journal"):
        side = Path(str(path) + suffix)
        require(not side.is_symlink() and (not side.exists() or side.stat().st_size == 0),
                "use_consistent_snapshot")
    return closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True))


def one(db, query, key):
    rows = db.execute(query, (key,)).fetchmany(2)
    require(len(rows) == 1, "missing_or_ambiguous_row")
    return rows[0]


def rollout(path, thread):
    with path.open("rb") as stream:
        row = json.loads(stream.readline())
        require(row["type"] == "session_meta", "unexpected_header")
        meta = row["payload"]
        require(meta["id"] == thread and meta.get("session_id", thread) == thread,
                "wrong_thread")
    return meta


def audit(a):
    require(a.old != a.new, "same_spelling")
    require(not a.profile or a.repo, "missing_repo")
    require(not a.domain or (a.repo and a.chat), "missing_repo_or_chat")
    report = {}
    mismatches = []

    def check(key, value, good):
        report[key] = value
        if not good:
            mismatches.append(key)

    def cwd(key, value):
        label = {str(a.old): "old", str(a.new): "new"}.get(value, "other")
        check(key, label, label == "new")

    def workspace(key, identifier):
        repo, sep, path = identifier.partition("::")
        require(sep and repo == a.repo, "wrong_" + key)
        cwd(key, path)

    # Compare the recorded spellings, even if the OS resolves both to one inode.
    meta = rollout(a.rollout, a.thread)
    cwd("rollout", meta["cwd"])
    check("fork", bool(meta.get("forked_from_id") or meta.get("history_base")),
          not (meta.get("forked_from_id") or meta.get("history_base")))
    if "runtime_workspace_roots" in meta:
        roots = meta["runtime_workspace_roots"]
        require(isinstance(roots, list), "unsupported_roots")
        ok = str(a.new) in roots and str(a.old) not in roots
        check("roots_match", ok, ok)
    if a.state:
        with snapshot(a.state) as db:
            folder, archived = one(db, "SELECT cwd, archived FROM threads WHERE id=?", a.thread)
            cwd("codex_index", folder)
            check("archived", bool(archived), archived == 0)
    if a.config:
        projects = tomllib.loads(a.config.read_text(encoding="utf-8")).get("projects", {})
        for label, path in (("old", a.old), ("new", a.new)):
            level = projects.get(str(path), {}).get("trust_level")
            report[label + "_trust"] = ("absent" if level is None else
                                        "trusted" if level == "trusted" else "other")
    if a.profile:
        with snapshot(a.profile) as db:
            for key in ("repos", "projectHostSetups"):
                payload, digest = one(db, "SELECT payload, content_hash FROM "
                                      "profile_state_documents WHERE domain=?", key)
                require(hashlib.sha256(payload.encode()).hexdigest() == digest,
                        "profile_checksum")
                matches = [v for v in json.loads(payload)
                           if v.get("id" if key == "repos" else "repoId") == a.repo]
                require(len(matches) == 1, "missing_or_ambiguous_repo")
                row = matches[0]
                require(row.get("hostId", "local") == "local" and not row.get("connectionId"),
                        "nonlocal_registration")
                cwd(key, row["path"])
                if row.get("folderUpgradeGitRootPath"):
                    cwd("git_root", row["folderUpgradeGitRootPath"])
    if a.domain:
        with snapshot(a.domain) as db:
            chat, raw = one(db, "SELECT session_id, record_json FROM agent_session_records "
                            "WHERE adopted_native_id=?", a.thread)
            data = json.loads(raw)
            require(chat == a.chat == data["sessionId"] and data["provider"] == "codex",
                    "wrong_chat")
            loc = data["location"]
            require(loc["executionHostId"] == "local" and not loc.get("wslDistro"),
                    "nonlocal_chat")
            workspace("chat_workspace", loc["workspaceId"])
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='journal_chat_state' "
                          "COLLATE NOCASE").fetchone():
                journal, = one(db, "SELECT workspace_id FROM journal_chat_state "
                               "WHERE session_id=?", chat)
                workspace("journal_workspace", journal)
            else:
                report["journal_workspace"] = "table_absent"
    if a.search:
        with snapshot(a.search) as db:
            path, key, count = one(db, "SELECT cwd, cwd_key, message_count FROM sessions "
                                   "WHERE agent='codex' AND session_id=?", a.thread)
            cwd("search", path)
            cwd("search_key", key)
            require(isinstance(count, int), "invalid_count")
            check("indexed_messages", count, count > 0)
    return {"checked": report, "review": mismatches}, int(bool(mismatches))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("old", "new", "rollout", "state", "config", "profile", "domain", "search"):
        parser.add_argument("--" + field, type=Path, required=field in ("old", "new", "rollout"))
    parser.add_argument("--thread", required=True)
    parser.add_argument("--repo")
    parser.add_argument("--chat")
    args = parser.parse_args()
    try:
        require(all(not isinstance(x, Path) or (x.is_absolute() and ".." not in x.parts)
                    for x in vars(args).values()), "use_absolute_paths")
        require(str(uuid.UUID(args.thread)) == args.thread, "invalid_thread")
        result, status = audit(args)
    except Unverified as exc:
        result, status = {"error": str(exc)}, 2
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        result, status = {"error": "unreadable_or_unknown_format"}, 2
    print(json.dumps(result, ensure_ascii=False))
    return status


if __name__ == "__main__":
    sys.exit(main())
