# -*- coding: utf-8 -*-
"""多人/多会话并发回归测试（为开源多人使用做准备）。

覆盖：
1. 不同会话的耗时计算并行执行（每会话独立锁，不再被全局锁串行化）；
2. 同一会话的并发请求仍严格串行、结果自洽（无 500、状态不损坏）；
3. 同名文件并发上传不互相覆盖；
4. 畸形入参返回 400（而非 500）；
5. 会话 LRU 淘汰 + 空闲 TTL 过期；
6. CORS / OPTIONS 预检头。
"""

from __future__ import annotations

import json
import threading
import time
import unittest
import urllib.error
import urllib.request

from par_ik import server as server_mod
from par_ik.server import make_server


class _Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.srv = make_server("127.0.0.1", 0, quiet=True)
        cls.port = int(cls.srv.server_address[1])
        cls.base = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.thread.join(timeout=5)

    def _req(self, method: str, path: str, body=None, headers=None, expect_json: bool = True):
        data = None
        hdrs = dict(headers or {})
        if body is not None:
            data = json.dumps(body).encode("utf-8") if not isinstance(body, (bytes, bytearray)) else bytes(body)
            hdrs.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(self.base + path, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                raw = resp.read()
                status = resp.status
                rh = dict(resp.headers)
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            status = exc.code
            rh = dict(exc.headers)
        if expect_json and raw:
            return status, json.loads(raw.decode("utf-8")), rh
        return status, raw, rh

    def _new_session(self, sample: str = "3rrs_neck") -> str:
        st, j, _ = self._req("POST", "/api/open", {"sample": sample})
        self.assertEqual(st, 200)
        return j["session"]["session_id"]

    def _step(self, sid: str, deg: float = 0.5):
        return self._req("POST", "/api/solve_ik", {
            "session_id": sid, "dof_delta": [deg, 0.0, 0.0], "lite": True, "interactive": True, "max_iter": 60,
        })


class TestMultiUserConcurrency(_Base):
    def test_session_locks_are_isolated(self) -> None:
        """确定性验证每会话独立锁：A 会话被长请求占锁时，B 会话请求立即返回；同会话请求排队等待。"""
        from par_ik.session import SESSIONS

        sid_a = self._new_session()
        sid_b = self._new_session()
        self._step(sid_a, 0.5)
        self._step(sid_b, 0.5)
        sess_a = SESSIONS[sid_a]

        res_b: dict = {}

        def call_b() -> None:
            t0 = time.perf_counter()
            st2, j2, _ = self._step(sid_b, 0.5)
            res_b["st"] = st2
            res_b["dt"] = time.perf_counter() - t0

        with sess_a.lock:
            tb = threading.Thread(target=call_b)
            tb.start()
            tb.join(timeout=5.0)
            self.assertFalse(tb.is_alive(), "B 会话请求被 A 会话的锁阻塞：会话锁未隔离")
            self.assertEqual(res_b.get("st"), 200)
            # 同会话请求此刻应被 sess_a.lock 挡住
            st_holder: dict = {}

            def call_a() -> None:
                st_holder["st"] = self._step(sid_a, 0.5)[0]

            ta = threading.Thread(target=call_a)
            ta.start()
            time.sleep(0.25)
            self.assertTrue(ta.is_alive(), "同会话请求未等待会话锁（存在状态竞争风险）")
            self.assertNotIn("st", st_holder)
        ta.join(timeout=15.0)
        self.assertEqual(st_holder.get("st"), 200)

    def test_concurrent_sessions_smoke(self) -> None:
        """多会话并发请求全部 200、结果正确、无异常（含同会话并发混跑）。"""
        n = 4
        steps = 6
        sids = [self._new_session() for _ in range(n)]
        for s in sids:
            self._step(s, 0.5)
            self._step(s, -0.5)
        results: list[list] = [[] for _ in range(n)]
        errors: list[Exception] = []

        def worker(k: int) -> None:
            try:
                for i in range(steps):
                    st, j, _ = self._step(sids[k], 0.5 if i % 2 == 0 else -0.5)
                    results[k].append((st, (j.get("ik") or {}).get("status")))
            except Exception as exc:  # pragma: no cover
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(k,)) for k in range(n)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=90)
        self.assertFalse(errors, f"并发线程异常: {errors}")
        for k in range(n):
            self.assertEqual(len(results[k]), steps)
            self.assertTrue(all(st == 200 and s == "ok" for st, s in results[k]), results[k][:5])

    def test_same_session_concurrent_requests_stay_consistent(self) -> None:
        sid = self._new_session("fivebar_2dof")
        # 五杆：2 个自由度通道
        st, j, _ = self._req("POST", "/api/solve_ik", {"session_id": sid, "dof_delta": [0.6, 0.0], "lite": True, "interactive": True})
        self.assertEqual(st, 200)
        out: list[int] = []
        lock = threading.Lock()

        def worker(i: int) -> None:
            st2, j2, _ = self._req("POST", "/api/solve_ik", {
                "session_id": sid, "dof_delta": [0.3 if i % 2 == 0 else -0.3, 0.0], "lite": True, "interactive": True, "max_iter": 60,
            })
            with lock:
                out.append(st2)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=60)
        self.assertEqual(len(out), 10)
        self.assertTrue(all(s == 200 for s in out), out)
        # 会话状态仍完整可用
        st, j, _ = self._req("GET", f"/api/state?session_id={sid}")
        self.assertEqual(st, 200)
        self.assertEqual(j["session"]["stage"], "ready")
        self.assertTrue(all(isinstance(x, (int, float)) for x in j["session"]["q"]))

    def test_concurrent_upload_same_name_not_overwritten(self) -> None:
        # 用内置 URDF 的最小内容做并发上传（同名）
        urdf = (
            '<?xml version="1.0"?><robot name="tiny">'
            '<link name="base"/><link name="arm"/>'
            '<joint name="j1" type="revolute"><parent link="base"/><child link="arm"/>'
            '<axis xyz="0 0 1"/><origin xyz="0 0 0"/><limit lower="-1" upper="1"/></joint></robot>'
        )
        import base64
        b64 = base64.b64encode(urdf.encode("utf-8")).decode("ascii")
        names: list[str] = []
        statuses: list[int] = []
        lock = threading.Lock()

        def worker() -> None:
            st, j, _ = self._req("POST", "/api/upload", {"filename": "tiny.urdf", "data_base64": b64})
            with lock:
                statuses.append(st)
                if isinstance(j, dict) and j.get("uploaded_file"):
                    names.append(j["uploaded_file"])

        threads = [threading.Thread(target=worker) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=60)
        self.assertEqual(statuses.count(200), 4, statuses)
        self.assertEqual(len(set(names)), 4, f"并发同名上传发生覆盖: {names}")

    def test_malformed_payloads_return_400(self) -> None:
        sid = self._new_session()
        bad_cases = [
            ("/api/solve_ik", {"session_id": sid, "target_matrix": [[1, 0], [0, 1]]}),
            ("/api/solve_ik", {"session_id": sid, "dof_delta": "not-a-list"}),
            ("/api/solve_ik", {"session_id": sid, "dof_delta": [1.0, 2.0, 3.0, 4.0]}),
            ("/api/solve_fk", {"session_id": sid, "driver_values": {"bad": 1}}),
            ("/api/solve_fk", {"session_id": sid}),
            ("/api/physics", {"session_id": sid, "bodies": "oops"}),
            ("/api/joints", {"session_id": sid, "joints": "oops"}),
            ("/api/ik/branches", {"session_id": sid, "action": "select", "branch": "abc"}),
            ("/api/ik/branches", {"session_id": sid, "action": "nope"}),
            ("/api/step/suggest", {"session_id": sid, "config": 123}),
            ("/api/animation", {"session_id": sid, "q_start": "xx", "q_target": "yy"}),
        ]
        for path, payload in bad_cases:
            st, j, _ = self._req("POST", path, payload)
            self.assertEqual(st, 400, f"{path} {payload} → {st} {str(j)[:120]}")
            self.assertFalse(j.get("ok", True))
        # 非 JSON 请求体
        st, j, _ = self._req("POST", "/api/solve_ik", b"{not-json", headers={"Content-Type": "application/json"})
        self.assertEqual(st, 400)

    def test_cors_and_options(self) -> None:
        st, _, rh = self._req("OPTIONS", "/api/solve_ik")
        self.assertEqual(st, 204)
        lower = {k.lower(): v for k, v in rh.items()}
        self.assertIn("access-control-allow-methods", lower)
        self.assertIn("access-control-allow-origin", lower)
        st, _, rh = self._req("GET", "/api/health")
        lower = {k.lower(): v for k, v in rh.items()}
        self.assertIn("access-control-allow-origin", lower)


class TestSessionLifecycle(unittest.TestCase):
    """会话 LRU 淘汰 / 空闲 TTL（直接对 server 模块 + SESSIONS 注册表做进程内测试）。"""

    def setUp(self) -> None:
        self._old_max = server_mod.MAX_SESSIONS
        self._old_ttl = server_mod.SESSION_TTL_S
        self._ids: list[str] = []

    def tearDown(self) -> None:
        server_mod.MAX_SESSIONS = self._old_max
        server_mod.SESSION_TTL_S = self._old_ttl
        for sid in self._ids:
            server_mod.SESSIONS.pop(sid, None)

    def _dummy(self, tag: str):
        from par_ik.session import SESSIONS, SESSIONS_LOCK, Session

        s = Session(name=tag)
        with SESSIONS_LOCK:
            SESSIONS[s.id] = s
            self._ids.append(s.id)
        return s

    def test_lru_eviction_keeps_recently_used(self) -> None:
        from par_ik.session import SESSIONS, SESSIONS_LOCK

        with SESSIONS_LOCK:
            SESSIONS.clear()
        server_mod.MAX_SESSIONS = 2
        server_mod.SESSION_TTL_S = 0
        a = self._dummy("a")
        b = self._dummy("b")
        c = self._dummy("c")
        # 模拟 a 最近被使用过（last_used 最新）
        a.last_used = time.time() + 5
        b.last_used = time.time() - 10
        c.last_used = time.time() - 5
        server_mod._prune_sessions()
        self.assertIn(a.id, SESSIONS)
        self.assertNotIn(b.id, SESSIONS)
        self.assertIn(c.id, SESSIONS)
        self.assertEqual(len(SESSIONS), 2)

    def test_idle_ttl_expiry(self) -> None:
        from par_ik.session import SESSIONS, SESSIONS_LOCK, Session

        with SESSIONS_LOCK:
            SESSIONS.clear()
        server_mod.MAX_SESSIONS = 8
        server_mod.SESSION_TTL_S = 60.0
        old = self._dummy("old")
        fresh = self._dummy("fresh")
        old.last_used = time.time() - 3600
        fresh.last_used = time.time()
        server_mod._prune_sessions()
        self.assertNotIn(old.id, SESSIONS)
        self.assertIn(fresh.id, SESSIONS)
        # 清理：恢复一个空注册表，避免影响同进程其它用例
        with SESSIONS_LOCK:
            SESSIONS.pop(fresh.id, None)
        self.assertIsInstance(Session(name="x"), Session)

    def test_session_scope_refreshes_last_used(self) -> None:
        from par_ik.session import SESSIONS, SESSIONS_LOCK

        s = self._dummy("touch")
        s.last_used = 1.0
        with server_mod._session_scope({"session_id": s.id}) as got:
            self.assertIs(got, s)
            self.assertGreater(got.last_used, 1.0)
        self.assertGreater(s.last_used, 1.0)
        # 不存在 / 缺 id → ValueError
        with self.assertRaises(ValueError):
            with server_mod._session_scope({"session_id": "missing"}):
                pass
        with self.assertRaises(ValueError):
            with server_mod._session_scope({}):
                pass
        with SESSIONS_LOCK:
            SESSIONS.pop(s.id, None)


if __name__ == "__main__":
    unittest.main(verbosity=2)