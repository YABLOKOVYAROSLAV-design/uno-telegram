"""Server long-poll and Telegram poller. Run with python -m unittest test_server_poll."""
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
import asyncio
import json
import tempfile
import time
import unittest

import server


class Stop(BaseException):
    pass


class Poller(unittest.TestCase):
    def test_bad_update_does_not_stall_the_rest(self):
        seen = []

        def telegram(method, data):
            if method == "getMe":
                return dict(username="p28bot")
            if method == "getUpdates":
                seen.append(data["offset"])
                if len(seen) == 1:
                    return [dict(update_id=1, callback_query=dict(id="a", data="x")),
                            dict(update_id=2, callback_query=dict(id="b", data="y"))]
                raise Stop
            if method == "answerCallbackQuery":
                answered.append(data["callback_query_id"])
            return {}

        answered = []
        replies = iter([RuntimeError("chat migrated"), "ok"])

        def rematch(cb):
            r = next(replies)
            if isinstance(r, Exception):
                raise r
            return r

        with patch.object(server, "telegram", telegram), patch.object(server, "rematch", rematch), \
             patch.object(server, "register11", lambda: None), patch.object(server, "posts6", lambda u: None), \
             patch.object(server, "extras10", lambda: None), patch.object(server, "publish_results", lambda u: None):
            with self.assertRaises(Stop):
                server.poll()
        self.assertEqual(answered, ["b"])
        self.assertEqual(seen, [0, 3])


class LongPoll(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = str(Path(folder.name) / "poll.sqlite")
        patcher = patch.object(server, "DB", self.db)
        patcher.start()
        self.addCleanup(patcher.stop)
        server.setup()
        with closing(server.connect()) as db, db:
            db.execute("INSERT INTO rooms VALUES('room',-1,?)", (json.dumps(dict(rev=5)),))

    def test_waiting_views_do_not_hold_threads(self):
        async def scenario():
            waits = [asyncio.create_task(server.await_revision("room", 5, f"u{i}")) for i in range(40)]
            await asyncio.sleep(0.2)
            started = time.monotonic()
            await asyncio.to_thread(lambda: None)
            quick = time.monotonic() - started
            server.wake_views("room")
            await asyncio.wait_for(asyncio.gather(*waits), 3)
            return quick

        self.assertLess(asyncio.run(scenario()), 1)
        self.assertEqual(server.listeners, {})

    def test_known_revision_returns_at_once(self):
        async def scenario():
            started = time.monotonic()
            await server.await_revision("room", 4, "u1")
            return time.monotonic() - started
        self.assertLess(asyncio.run(scenario()), 1)

    def test_one_user_cannot_open_unbounded_waits(self):
        async def scenario():
            waits = [asyncio.create_task(server.await_revision("room", 5, "u1")) for _ in range(10)]
            await asyncio.sleep(0.2)
            held = len(server.listeners.get("room", ()))
            server.wake_views("room")
            await asyncio.wait_for(asyncio.gather(*waits), 3)
            return held
        self.assertEqual(asyncio.run(scenario()), server.WAITS_PER_USER)
        self.assertEqual(server.waiting_users, {})


if __name__ == "__main__":
    unittest.main()
