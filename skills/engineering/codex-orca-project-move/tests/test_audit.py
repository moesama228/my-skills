import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/audit.py"
THREAD = "11111111-1111-4111-8111-111111111111"
OLD, NEW = "/sample/old project", "/sample/新 project"
SECRET = "sensitive-placeholder"


class AuditTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.header()
        self.sql("state", "CREATE TABLE threads(id, cwd, archived)",
                 ("INSERT INTO threads VALUES(?,?,?)", (THREAD, NEW, 0)))
        self.file("config").write_text(f'[projects."{OLD}"]\ntrust_level="trusted"\n')
        self.opts = dict(old=OLD, new=NEW, thread=THREAD, rollout=self.file("rollout"),
                         config=self.file("config"), state=self.file("state"))

    def file(self, name):
        return self.root / name

    def header(self, **kwargs):
        metadata = dict(id=THREAD, cwd=NEW, runtime_workspace_roots=[NEW])
        metadata.update(kwargs)
        self.file("rollout").write_text(json.dumps(dict(type="session_meta", payload=metadata))
                                        + "\n" + json.dumps({"text": SECRET}) + "\n")

    def sql(self, name, *statements):
        connection = sqlite3.connect(self.file(name))
        try:
            with connection:
                for statement in statements:
                    if isinstance(statement, str):
                        connection.execute(statement)
                    else:
                        connection.execute(*statement)
        finally:
            connection.close()

    def orca(self):
        self.opts.update(profile=self.file("profile"), repo="repo", chat="chat",
                         domain=self.file("domain"), search=self.file("search"))
        self.sql("profile", "CREATE TABLE profile_state_documents(domain,payload,content_hash)")
        for key in ("repos", "projectHostSetups"):
            entry = {"path": NEW, "id": "repo", "repoId": "repo", "hostId": "local"}
            raw = json.dumps([entry])
            self.sql("profile", ("INSERT INTO profile_state_documents VALUES(?,?,?)",
                                 (key, raw, hashlib.sha256(raw.encode()).hexdigest())))
        data = dict(sessionId="chat", provider="codex",
                    location=dict(executionHostId="local", workspaceId="repo::"+NEW))
        self.sql("domain", "CREATE TABLE agent_session_records(session_id,record_json,adopted_native_id)",
                 ("INSERT INTO agent_session_records VALUES(?,?,?)", ("chat", json.dumps(data), THREAD)))
        self.sql("search", "CREATE TABLE sessions(agent,session_id,cwd,cwd_key,message_count)",
                 ("INSERT INTO sessions VALUES(?,?,?,?,?)", ("codex", THREAD, NEW, NEW, 4)))

    def check(self, code, **changes):
        def contents():
            return {p.name: p.readlink() if p.is_symlink() else p.read_bytes()
                    for p in self.root.iterdir()}
        before = contents()
        cmd = [sys.executable, "-I", "-B", str(SCRIPT)]
        for key, val in (self.opts | changes).items():
            if val is not None:
                cmd.extend(["--"+key, str(val)])
        run = subprocess.run(cmd, cwd=self.root, capture_output=True, text=True)
        self.assertEqual(before, contents())
        self.assertEqual(run.returncode, code, run.stderr + run.stdout)
        self.assertEqual(run.stderr, "")
        self.assertNotIn(SECRET, run.stdout)
        return json.loads(run.stdout)

    def test_codex_alone(self):
        result = self.check(0)["checked"]
        self.assertEqual(result["old_trust"], "trusted")
        self.assertEqual(result["new_trust"], "absent")
        self.assertNotIn("search", result)
        self.assertNotIn("codex_index", self.check(0, state=None, config=None)["checked"])

    def test_legacy_header_and_fork(self):
        self.header(cwd=OLD, runtime_workspace_roots=[OLD], forked_from_id="original")
        self.assertCountEqual(self.check(1)["review"], ["rollout", "roots_match", "fork"])

    def test_other_project_and_archive(self):
        self.sql("state", ("UPDATE threads SET cwd=?, archived=1", (NEW+"-other",)))
        result = self.check(1)
        self.assertEqual(result["checked"]["codex_index"], "other")
        self.assertIn("archived", result["review"])

    def test_identity_and_format(self):
        self.header(id="not-this-thread")
        self.assertEqual(self.check(2)["error"], "wrong_thread")
        self.file("rollout").write_text(SECRET)
        self.check(2)

    def test_missing_and_live_database(self):
        self.check(2, state=self.file("missing"))
        self.file("state-wal").write_text(SECRET)
        self.assertEqual(self.check(2)["error"], "use_consistent_snapshot")

    def test_alias_cannot_hide_wal(self):
        self.file("state-wal").write_text(SECRET)
        alias = self.file("alias.db")
        alias.symlink_to("state")
        self.assertEqual(self.check(2, state=alias)["error"], "use_consistent_snapshot")

    def test_linked_journal_is_not_an_offline_snapshot(self):
        self.file("state-journal").symlink_to("missing")
        self.assertEqual(self.check(2)["error"], "use_consistent_snapshot")

    def test_orca_journal_must_agree_with_chat(self):
        self.orca()
        self.sql("domain", "CREATE TABLE journal_chat_state(session_id, workspace_id)",
                 ("INSERT INTO journal_chat_state VALUES(?,?)", ("chat", "repo::"+OLD)))
        result = self.check(1)
        self.assertEqual(result["checked"]["chat_workspace"], "new")
        self.assertEqual(result["review"], ["journal_workspace"])
        self.sql("domain", ("UPDATE journal_chat_state SET workspace_id=?", ("repo::"+NEW,)))
        self.assertEqual(self.check(0)["checked"]["journal_workspace"], "new")
        self.sql("domain", "DELETE FROM journal_chat_state")
        self.assertEqual(self.check(2)["error"], "missing_or_ambiguous_row")

    def test_orca_and_stale_index(self):
        self.orca()
        self.assertEqual(self.check(0)["checked"]["chat_workspace"], "new")
        self.sql("search", ("UPDATE sessions SET cwd=?, cwd_key=?", (OLD, OLD)))
        self.assertCountEqual(self.check(1)["review"], ["search", "search_key"])
        self.check(2, chat="different")
        self.check(2, repo=None)

    def test_inconsistent_profile(self):
        self.orca()
        self.sql("profile", "UPDATE profile_state_documents SET content_hash='changed'")
        self.assertEqual(self.check(2)["error"], "profile_checksum")

    def test_duplicate_search_hits(self):
        self.orca()
        self.sql("search", "INSERT INTO sessions SELECT * FROM sessions")
        self.assertEqual(self.check(2)["error"], "missing_or_ambiguous_row")
