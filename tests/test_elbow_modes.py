# -*- coding: utf-8 -*-
"""3-RRS 肘部装配构型（2R+S 支链）回归测试：8 种装配模式枚举、越限位分类、放宽限位切换、锁定拖动保持。

背景：3-RRS 每条支链 = R1（驱动） + R2（肘） + S（球副），给定平台位姿后每支链的肘部有 2 个解
（实线 / 镜像），3 条支链共 2³ = 8 种装配模式。旧实现只按「2 槽」处理，用户只能看到 2 张卡片、
其余 6 种构型无法选择。本测试锁定新的枚举与切换契约。

运行：
    .venv\\Scripts\\python.exe -m unittest tests.test_elbow_modes -v
"""

from __future__ import annotations

import json
import math
import threading
import unittest
import urllib.error
import urllib.request

import numpy as np

from par_ik.server import make_server
from par_ik.session import Session


class TestElbowModesSession(unittest.TestCase):
    def setUp(self) -> None:
        self.s = Session.open_sample("3rrs_neck")

    def test_refresh_enumerates_all_eight_modes(self) -> None:
        br = self.s.refresh_ik_branches()
        self.assertTrue(br["supported"])
        self.assertTrue(br["multi_possible"])
        self.assertTrue(br["elbow"])
        self.assertEqual(br["mode_count"], 8)
        self.assertEqual(br["geometry_count"], 8)
        self.assertEqual(len(br["items"]), 8)
        self.assertTrue(br["enumerated"])
        self.assertFalse(br["pending"])
        # 装配零位：掩码 0 为唯一不越限的可行模式，其余 7 种几何存在但越限（R1 需 ~171.5° > 150°）
        self.assertEqual(br["count"], 1)
        for i, it in enumerate(br["items"]):
            self.assertEqual(it["id"], i)
            self.assertEqual(it["label"], f"构型 {i + 1}")
            if i == 0:
                self.assertEqual(it["tag"], "装配默认")
                self.assertTrue(it["reachable"])
                self.assertFalse(it["limited"])
                self.assertTrue(it["active"])
            else:
                self.assertTrue(it["tag"].startswith("肘镜像 "), it["tag"])
                self.assertFalse(it["reachable"], f"模式 {i} 不应可行")
                self.assertTrue(it["limited"], f"模式 {i} 应判为超限位而非几何不存在")
                self.assertTrue(it["geometry_ok"])
                # 掩码里有几位被翻转，就对应几条支链的 R1 越上限（每条 R1 约 171.5° > 150°）
                flipped = [k + 1 for k in range(3) if (i >> k) & 1]
                self.assertEqual(len(it["limit_violations"]), len(flipped), f"模式 {i}")
                seen_limbs = set()
                for v in it["limit_violations"]:
                    self.assertEqual(v["side"], "upper")
                    self.assertAlmostEqual(v["bound"], 150.0, delta=1e-6)
                    self.assertAlmostEqual(v["value"], 171.526, delta=0.1)
                    self.assertGreater(v["excess"], 21.0)
                    self.assertEqual(v["unit"], "°")
                    for k in flipped:
                        if f"R1-{k}" in (v.get("name") or ""):
                            seen_limbs.add(k)
                self.assertEqual(sorted(seen_limbs), flipped, f"模式 {i} 越限关节与掩码不一致")
        # 7 种镜像模式分别对应 3 条支链 R1 的越限组合（非零掩码的位计数）
        tags = {it["id"]: it["tag"] for it in br["items"] if it["id"] > 0}
        self.assertEqual(tags[1], "肘镜像 1")
        self.assertEqual(tags[2], "肘镜像 2")
        self.assertEqual(tags[3], "肘镜像 1·2")
        self.assertEqual(tags[7], "肘镜像 1·2·3")

    def test_non_elbow_samples_are_not_misdetected(self) -> None:
        for sid_ in ("fivebar_2dof", "fourbar_rrrr"):
            try:
                s = Session.open_sample(sid_)
            except Exception:
                continue
            br = s.refresh_ik_branches()
            self.assertFalse(br.get("elbow"), sid_)
            self.assertEqual(br.get("mode_count"), 2, sid_)
            self.assertLessEqual(len(br["items"]), 2, sid_)

    def test_select_limited_requires_relax_then_relaxes_and_keeps_pose(self) -> None:
        self.s.refresh_ik_branches()
        ee0 = self.s.model.forward(self.s.q)[self.s.ee_id][:3, 3].copy()
        with self.assertRaises(ValueError) as cm:
            self.s.set_ik_branch(1, lock=True)
        msg = str(cm.exception)
        self.assertIn("超出关节限位", msg)
        self.assertIn("R1-1", msg)
        self.assertIn("relax_limits", msg)
        # 带 relax_limits 切换：位姿不变、掩码=1、越限关节上限被放宽
        r = self.s.set_ik_branch(1, lock=True, relax_limits=True)
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["branch_active"], 1)
        self.assertEqual(r["branch_locked"], 1)
        ee1 = self.s.model.forward(self.s.q)[self.s.ee_id][:3, 3]
        self.assertLess(float(np.linalg.norm(ee1 - ee0)), 1e-6)
        self.assertEqual(self.s._ik_elbow_mask_of(self.s.q)[0], 1)
        drv = self.s.driver_values_si()
        self.assertAlmostEqual(drv[0]["value"], 171.526, delta=0.1)
        jmap = {j.id: j for j in self.s.mech.joints}
        self.assertGreaterEqual(math.degrees(jmap[self.s.drivers[0]].upper), 171.5)
        self.assertIn("放宽关节限位", r["message"])
        p = self.s.ik_branches_payload()
        self.assertEqual(p["count"], 2)
        self.assertEqual(p["active"], 1)
        self.assertEqual(p["locked"], 1)
        self.assertTrue(p["enumerated"])
        self.assertTrue(p["items"][0]["reachable"])
        self.assertTrue(p["items"][1]["reachable"])

    def test_locked_mask_survives_drag_and_fast_refresh(self) -> None:
        self.s.refresh_ik_branches()
        self.s.set_ik_branch(1, lock=True, relax_limits=True)
        base = self.s._dof_base_controls
        delta = [2.0 if c.get("unit") == "deg" else 0.0 for c in base]
        for k in range(3):
            res = self.s.solve_ik_dof(delta, interactive=True)
            self.assertEqual(res["status"], "ok", f"step {k}")
            self.assertEqual(res["branch_locked"], 1)
            self.assertEqual(self.s._ik_elbow_mask_of(self.s.q)[0], 1, f"step {k} 掩码漂移")
        p = self.s.ik_branches_payload()
        self.assertFalse(p["enumerated"])
        self.assertTrue(p["pending"])
        self.assertEqual(p["active"], 1)
        self.assertEqual(p["locked"], 1)
        # 拖动结束后的 fast 自动刷新：完整重算 8 种模式并确认锁定模式仍可行
        br = self.s.refresh_ik_branches(fast=True)
        self.assertTrue(br["enumerated"])
        self.assertFalse(br["pending"])
        self.assertTrue(br["items"][1]["reachable"])
        self.assertEqual(br["items"][1]["limit_violations"], [])
        # 切回装配默认模式（无需放宽）仍可行，且位姿不变
        ee0 = self.s.model.forward(self.s.q)[self.s.ee_id][:3, 3].copy()
        r0 = self.s.set_ik_branch(0, lock=True)
        self.assertEqual(r0["status"], "ok")
        self.assertEqual(self.s._ik_elbow_mask_of(self.s.q)[0], 0)
        ee1 = self.s.model.forward(self.s.q)[self.s.ee_id][:3, 3]
        self.assertLess(float(np.linalg.norm(ee1 - ee0)), 1e-6)
        # 锁定掩码 0 再拖动：保持掩码 0
        for k in range(2):
            res = self.s.solve_ik_dof(delta, interactive=True)
            self.assertEqual(res["status"], "ok", f"step {k}")
            self.assertEqual(self.s._ik_elbow_mask_of(self.s.q)[0], 0, f"step {k} 掩码漂移")
        # 解除锁定（自动模式）
        p_auto = self.s.set_ik_branch(None)
        self.assertEqual(p_auto["mode"], "auto")
        self.assertIsNone(p_auto["locked"])

    def test_lock_guard_releases_when_pose_mask_changes(self) -> None:
        """锁定掩码与当前位形掩码不一致时（外部改变 q / FK 把肘部带到别的模式），刷新应自动解除锁定并如实显示当前模式。"""
        self.s.refresh_ik_branches()
        self.s.set_ik_branch(1, lock=True, relax_limits=True)
        self.assertEqual(self.s._ik_elbow_mask_of(self.s.q)[0], 1)
        # 模拟外部把 q 留在掩码 1 而锁定写成 0
        self.s.ik_branch_mode = "lock"
        self.s.ik_branch_locked = 0
        br = self.s.refresh_ik_branches()
        self.assertEqual(br["mode"], "auto")
        self.assertIsNone(br["locked"])
        self.assertEqual(br["active"], 1)
        self.assertTrue(br["items"][1]["active"])


class TestElbowModesHTTP(unittest.TestCase):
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

    def _req(self, method: str, path: str, body=None):
        data = None
        headers = {}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                raw = resp.read()
                status = resp.status
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            status = exc.code
        return status, json.loads(raw.decode("utf-8"))

    def test_branches_refresh_select_relax_over_http(self) -> None:
        st, j = self._req("POST", "/api/open", {"sample": "3rrs_neck"})
        self.assertEqual(st, 200)
        sid_ = j["session"]["session_id"]
        st, j = self._req("POST", "/api/ik/branches", {"session_id": sid_, "action": "refresh", "lite": True})
        self.assertEqual(st, 200)
        br = j["ik_branches"]
        self.assertTrue(br["elbow"])
        self.assertEqual(br["mode_count"], 8)
        self.assertEqual(br["count"], 1)
        self.assertEqual(len(br["items"]), 8)
        self.assertEqual(sum(1 for it in br["items"] if it["limited"]), 7)
        # 不携带 relax_limits：拒绝并返回越限说明
        st, j = self._req("POST", "/api/ik/branches", {"session_id": sid_, "action": "select", "branch": 1, "lock": True, "lite": True})
        self.assertEqual(st, 400)
        self.assertFalse(j["ok"])
        self.assertIn("超出关节限位", j.get("error", ""))
        # 携带 relax_limits：完整响应里 ik_branches 已切换并锁定，session.joints 限位同步更新
        st, j = self._req("POST", "/api/ik/branches", {"session_id": sid_, "action": "select", "branch": 1, "lock": True, "relax_limits": True})
        self.assertEqual(st, 200)
        self.assertFalse(j.get("lite", False))
        br = j["ik_branches"]
        self.assertEqual(br["active"], 1)
        self.assertEqual(br["locked"], 1)
        self.assertEqual(br["count"], 2)
        self.assertTrue(br["items"][1]["reachable"])
        dv = next(x for x in j["session"]["driver_values"] if "R1-1" in (x.get("name") or ""))
        self.assertGreaterEqual(dv["upper"], 171.5)
        self.assertEqual(dv["unit"], "deg")
        jid = dv["joint_id"]
        jt = next(x for x in j["session"]["joints"] if x["id"] == jid)
        self.assertGreaterEqual(math.degrees(jt["upper"]), 171.5)
        self.assertEqual(j["ik"]["branch_active"], 1)
        self.assertEqual(j["ik"]["branch_locked"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)