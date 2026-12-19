# -*- coding: utf-8 -*-
"""HTTP 接口端到端回归测试（线程内启动临时端口服务）。"""

from __future__ import annotations

import json
import os
import threading
import unittest
import urllib.error
import urllib.request

from par_ik.server import make_server


class TestHTTPServer(unittest.TestCase):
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

    def _req(self, method: str, path: str, body=None, expect_json: bool = True):
        data = None
        headers = {}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw = resp.read()
                status = resp.status
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            status = exc.code
        if expect_json:
            return status, json.loads(raw.decode("utf-8"))
        return status, raw

    def test_health_samples_and_static(self) -> None:
        st, j = self._req("GET", "/api/health")
        self.assertEqual(st, 200)
        self.assertTrue(j["ok"])
        st, j = self._req("GET", "/api/samples")
        self.assertEqual(st, 200)
        ids = {s["id"] for s in j["samples"]}
        self.assertIn("3rrs_neck", ids)
        self.assertIn("stewart_6sps", ids)
        for path in ("/", "/static/app.js", "/static/style.css", "/static/vendor/three.min.js"):
            st, raw = self._req("GET", path, expect_json=False)
            self.assertEqual(st, 200, path)
            self.assertGreater(len(raw), 500, path)

    def test_3rrs_http_flow(self) -> None:
        st, j = self._req("POST", "/api/open", {"sample": "3rrs_neck"})
        self.assertEqual(st, 200)
        self.assertTrue(j["ok"])
        sid = j["session"]["session_id"]
        self.assertEqual(j["analysis"]["platform"]["dof_screw"], 3)
        self.assertEqual(j["analysis"]["platform"]["type"], "2R1T")

        # 相对点动 +z 1 mm
        st, j = self._req("POST", "/api/solve_ik", {"session_id": sid, "delta": {"xyz_mm": [0, 0, 1], "rpy_deg": [0, 0, 0]}})
        self.assertEqual(st, 200)
        self.assertTrue(j["ik"]["ok"])
        self.assertEqual(j["ik"]["status"], "ok")
        self.assertLess(j["ik"]["pos_error_mm"], 1e-3)
        vals = [d["value"] for d in j["ik"]["drivers"]]
        for v in vals:
            self.assertAlmostEqual(v, 2.6714, delta=0.02)

        # 显示单位的大步长 FK（-60°）
        st, j = self._req("POST", "/api/solve_fk", {"session_id": sid, "driver_values": [-60, -60, -60]})
        self.assertEqual(st, 200)
        self.assertTrue(j["fk"]["ok"])
        self.assertEqual(j["fk"]["status"], "ok")
        self.assertAlmostEqual(j["fk"]["ee_pos_mm"][2], 15.08, delta=0.05)

        # 运动趋势：末端目标 Twist -> 驱动速率
        st, j = self._req("POST", "/api/motion_trend", {"session_id": sid, "mode": "ee_twist", "ee_twist": [0, 0, 0, 0, 0, 0.01]})
        self.assertEqual(st, 200)
        tr = j["trend"]
        rates1 = tr["driver_rates"]
        self.assertEqual(len(rates1), 3)
        self.assertLess(tr["residual_norm"], 1e-8)
        for r in rates1:
            self.assertGreater(r, 1e-3)
        self.assertLess(max(rates1) - min(rates1), 1e-3)
        self.assertAlmostEqual(tr["ee_twist"][5], 0.01, delta=1e-6)

        # 速度场线性：输入翻倍，驱动速率翻倍
        st, j = self._req("POST", "/api/motion_trend", {"session_id": sid, "mode": "ee_twist", "ee_twist": [0, 0, 0, 0, 0, 0.02]})
        self.assertEqual(st, 200)
        for a, b in zip(rates1, j["trend"]["driver_rates"]):
            self.assertAlmostEqual(b, 2.0 * a, delta=1e-5)

        # 导出报告与 USD
        st, j = self._req("POST", "/api/export_report", {"session_id": sid})
        self.assertEqual(st, 200)
        self.assertTrue(j["report_url"].startswith("/files/"))
        self.assertIn("3-RRS", j["report_markdown"])
        st, raw = self._req("GET", j["report_url"], expect_json=False)
        self.assertEqual(st, 200)
        self.assertIn("3-RRS", raw.decode("utf-8", errors="ignore"))

        st, j = self._req("POST", "/api/export_usd", {"session_id": sid})
        self.assertEqual(st, 200)
        self.assertTrue(j["usd_url"].startswith("/files/"))
        st, raw = self._req("GET", j["usd_url"], expect_json=False)
        self.assertEqual(st, 200)
        self.assertIn(b"PhysicsRevoluteJoint", raw)

        # 重新映射平台与驱动、复位
        st, j = self._req("POST", "/api/configure", {"session_id": sid, "base": "/World/Bodies/base", "ee": "/World/Bodies/platform"})
        self.assertEqual(st, 200)
        self.assertTrue(j["ok"])
        st, j = self._req("POST", "/api/reset", {"session_id": sid})
        self.assertEqual(st, 200)
        self.assertTrue(j["ok"])
        st, j = self._req("GET", f"/api/state?session_id={sid}")
        self.assertEqual(st, 200)
        self.assertEqual(j["session"]["stage"], "ready")

    def test_fourbar_and_lite_payload(self) -> None:
        st, j = self._req("POST", "/api/open", {"sample": "fourbar_rrrr"})
        self.assertEqual(st, 200)
        self.assertEqual(j["analysis"]["platform"]["type"], "1R（纯转动）")
        self.assertEqual(j["analysis"]["platform"]["dof_screw"], 1)
        sid = j["session"]["session_id"]

        # 轻量 FK：只回动态字段，不含网格/螺旋分析
        st, j = self._req("POST", "/api/solve_fk", {"session_id": sid, "driver_values": [20.0], "lite": True})
        self.assertEqual(st, 200)
        self.assertTrue(j["lite"])
        self.assertIsNone(j["analysis"])
        self.assertNotIn("mesh", j["session"])
        self.assertNotIn("bodies", j["session"])
        self.assertIn("constraint_check", j["session"])
        self.assertTrue(j["session"]["constraint_check"]["ok"])
        self.assertEqual(j["session"]["constraint_check"]["current"]["constraint_rank"], 5)
        self.assertEqual(j["fk"]["status"], "ok")
        ee_after = j["session"]["ee_pos_mm"]
        rpy_after = j["session"]["ee_rpy_deg"]

        # 非轻量响应保持完整 envelope（含 analysis 与网格）
        st, j_full = self._req("POST", "/api/solve_fk", {"session_id": sid, "driver_values": [-5.0]})
        self.assertEqual(st, 200)
        self.assertNotIn("lite", j_full)
        self.assertIn("bodies", j_full["session"])
        self.assertIn("mesh", j_full["session"]["bodies"][0])
        self.assertIsNotNone(j_full["analysis"])
        self.assertLess(len(json.dumps(j)), len(json.dumps(j_full)))

        # 用 +20° 的 FK 位姿做目标逆解，应回到 20°
        st, ik = self._req(
            "POST",
            "/api/solve_ik",
            {"session_id": sid, "target": {"xyz_mm": ee_after, "rpy_deg": rpy_after}, "lite": True, "max_iter": 100},
        )
        self.assertEqual(st, 200)
        self.assertTrue(ik["lite"])
        self.assertEqual(ik["ik"]["status"], "ok")
        self.assertLess(ik["ik"]["pos_error_mm"], 1e-2)
        self.assertAlmostEqual(ik["ik"]["drivers"][0]["value"], 20.0, delta=0.2)

        # /api/analyze 返回 analysis 且不带网格
        st, ja = self._req("POST", "/api/analyze", {"session_id": sid})
        self.assertEqual(st, 200)
        self.assertTrue(ja["lite"])
        self.assertIsNotNone(ja["analysis"])
        self.assertNotIn("mesh", ja["session"])

    def test_three_rrs_lite_ik_and_step_suggest(self) -> None:
        st, j = self._req("POST", "/api/open", {"sample": "3rrs_neck"})
        self.assertEqual(st, 200)
        sid = j["session"]["session_id"]
        st, j = self._req(
            "POST",
            "/api/solve_ik",
            {"session_id": sid, "delta": {"xyz_mm": [0, 0, 0.5], "rpy_deg": [0, 0, 0]}, "lite": True, "max_iter": 60},
        )
        self.assertEqual(st, 200)
        self.assertTrue(j["lite"])
        self.assertEqual(j["ik"]["status"], "ok")
        self.assertNotIn("mesh", j["session"])
        self.assertLess(j["session"]["closure"]["pos_max_mm"], 1e-2)
        # 轻量包体积显著小于完整状态
        st, full = self._req("GET", f"/api/state?session_id={sid}")
        self.assertEqual(st, 200)
        self.assertLess(len(json.dumps(j)), len(json.dumps(full)))

        step = r"D:\models\NECK_stp.stp"
        if not os.path.isfile(step):
            self.skipTest("需要本机 STEP 文件 NECK_stp.stp")
        import base64

        with open(step, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("ascii")
        st, up = self._req("POST", "/api/upload", {"filename": "NECK_stp.stp", "data_base64": b64})
        self.assertEqual(st, 200)
        step_id = up["session"]["session_id"]
        self.assertEqual(up["session"]["stage"], "step_config")
        st, sug = self._req("POST", "/api/step/suggest", {"session_id": step_id})
        self.assertEqual(st, 200)
        self.assertTrue(sug["ok"])
        self.assertGreaterEqual(len(sug["suggestions"]), 9)
        self.assertIn("n_cylinders", sug["stats"])
        # 默认每组件一个 Link 时仍能识别出 3 条球铰 + 6 条转动副
        types = [s["type"] for s in sug["suggestions"]]
        self.assertGreaterEqual(types.count("spherical"), 3)
        self.assertGreaterEqual(types.count("revolute"), 6)
        # 全部识别出的圆柱面/球面作为特征目录返回，供前端下拉选面
        feats = sug.get("features") or []
        self.assertEqual(len(feats), sug["stats"]["n_cylinders"] + sug["stats"]["n_spheres"])
        self.assertTrue(all("fid" in f and "link" in f and "kind" in f for f in feats))
        # 选面解析接口：按建议中的两个圆柱面/球面自动得到 anchor/axis
        sg = sug["suggestions"][0]
        self.assertTrue(sg.get("parent_fid") and sg.get("child_fid"))
        st, rj = self._req(
            "POST",
            "/api/step/resolve_joint",
            {
                "session_id": step_id,
                "joint": {
                    "type": sg["type"], "parent": sg["parent"], "child": sg["child"],
                    "parent_fid": sg["parent_fid"], "child_fid": sg["child_fid"],
                },
            },
        )
        self.assertEqual(st, 200)
        self.assertTrue(rj["ok"])
        self.assertEqual(len(rj["anchor"]), 3)
        self.assertEqual(len(rj["axis"]), 3)
        self.assertIn("自动解析", rj["summary"])
        # 转动副只给球面 → 400 并给出选面提示
        sph_f = next(f for f in feats if f["kind"] == "sphere")
        st, err = self._req(
            "POST",
            "/api/step/resolve_joint",
            {
                "session_id": step_id,
                "joint": {"type": "revolute", "parent": sph_f["link"], "child": sg["child"], "parent_fid": sph_f["fid"], "child_fid": ""},
            },
        )
        self.assertEqual(st, 400)
        self.assertIn("圆柱面", err.get("error", ""))

    def test_dof_controls_and_delta_ik(self) -> None:
        st, j = self._req("POST", "/api/open", {"sample": "3rrs_neck"})
        self.assertEqual(st, 200)
        sid = j["session"]["session_id"]
        plat = j["analysis"]["platform"]
        self.assertEqual(plat["dof_screw"], 3)
        ctrls = plat["dof_controls"]
        self.assertEqual([c["id"] for c in ctrls], ["R1", "R2", "T1"])
        z0 = j["session"]["ee_pos_mm"][2]

        # 只沿允许的 T1（纯移动 +z）给 5 mm 增量：自动分子步，不收其他轴输入
        st, j = self._req(
            "POST",
            "/api/solve_ik",
            {"session_id": sid, "dof_delta": [0, 0, 5.0], "lite": True, "max_iter": 60},
        )
        self.assertEqual(st, 200)
        self.assertTrue(j["lite"])
        self.assertIsNone(j["analysis"])
        self.assertEqual(j["ik"]["status"], "ok")
        self.assertLess(j["ik"]["pos_error_mm"], 5e-3)
        self.assertLess(j["session"]["closure"]["pos_max_mm"], 1e-2)
        self.assertAlmostEqual(j["session"]["ee_pos_mm"][2] - z0, 5.0, delta=0.05)
        self.assertGreaterEqual(int(j["ik"].get("substeps", 1)), 3)

        # 转动 R1 增量 5°（单次请求自动 10 子步）
        st, j = self._req(
            "POST",
            "/api/solve_ik",
            {"session_id": sid, "dof_delta": [5.0, 0, 0], "lite": True, "max_iter": 60},
        )
        self.assertEqual(st, 200)
        self.assertEqual(j["ik"]["status"], "ok")
        self.assertEqual(int(j["ik"].get("substeps", 0)), 10)
        self.assertLess(j["ik"]["pos_error_mm"], 2e-2)
        self.assertLess(j["session"]["closure"]["pos_max_mm"], 2e-2)

        # 通道数量必须与螺旋自由度一致
        st, j = self._req("POST", "/api/solve_ik", {"session_id": sid, "dof_delta": [1.0, 2.0], "lite": True})
        self.assertEqual(st, 400)
        self.assertFalse(j["ok"])

    def test_physics_animation_http(self) -> None:
        # 五杆 2-DOF：物理载荷 + 驱动作用域动画
        st, j = self._req("POST", "/api/open", {"sample": "fivebar_2dof"})
        self.assertEqual(st, 200)
        sid = j["session"]["session_id"]
        self.assertEqual(j["analysis"]["platform"]["dof_screw"], 2)
        self.assertEqual(len(j["analysis"]["platform"]["dof_controls"]), 2)
        self.assertEqual(len(j["session"]["physics"]["bodies"]), 6)
        self.assertEqual(j["session"]["diagnostics"]["dof_screw"], 2)
        self.assertTrue(j["session"]["diagnostics"]["driver_match"])
        plat = [b for b in j["session"]["physics"]["bodies"] if b["is_ee"]][0]
        old_mass = plat["mass_kg"]

        st, j = self._req("POST", "/api/physics", {
            "session_id": sid,
            "bodies": [{"id": plat["id"], "material": "steel", "density_kg_m3": 7850}],
            "config": {"static_friction": 0.75, "rl_fps": 90},
        })
        self.assertEqual(st, 200)
        self.assertTrue(j["ok"])
        self.assertEqual(j["physics"]["updated"], 1)
        plat2 = [b for b in j["physics"]["bodies"] if b["is_ee"]][0]
        self.assertGreater(plat2["mass_kg"], old_mass * 2.5)
        self.assertAlmostEqual(j["physics"]["config"]["static_friction"], 0.75)
        self.assertAlmostEqual(j["physics"]["config"]["rl_fps"], 90.0)

        st, j = self._req("POST", "/api/physics", {"session_id": sid, "bodies": [{"id": plat["id"], "density_kg_m3": 0}]})
        self.assertEqual(st, 400)
        self.assertFalse(j["ok"])

        # 读取当前 q 作为起点，再 FK 到新位形作为终点
        st, j = self._req("POST", "/api/solve_fk", {"session_id": sid, "driver_values": [0.0, 0.0]})
        self.assertEqual(st, 200)
        q_start = j["session"]["q"]
        st, j = self._req("POST", "/api/solve_fk", {"session_id": sid, "driver_values": [4.0, 0.0]})
        self.assertEqual(st, 200)
        self.assertEqual(j["fk"]["status"], "ok")
        q_target = j["session"]["q"]
        self.assertNotEqual(q_start, q_target)

        st, j = self._req("POST", "/api/animation", {
            "session_id": sid, "q_start": q_start, "q_target": q_target,
            "speed_mm_s": 5.0, "fps": 20, "mode": "joint",
        })
        self.assertEqual(st, 200)
        self.assertTrue(j["ok"])
        plan = j["plan"]
        self.assertGreaterEqual(plan["frame_count"], 2)
        self.assertLess(plan["max_closure_pos_mm"], 1e-3)
        self.assertGreater(plan["avg_speed_mm_s"], 0.1)
        self.assertEqual(len(plan["frames"][0]["body_poses"]), 6)

        st, j = self._req("POST", "/api/animation", {
            "session_id": sid, "q_start": q_start, "q_target": q_start,
            "speed_mm_s": 5.0, "fps": 20, "mode": "joint",
        })
        self.assertEqual(st, 400)
        self.assertFalse(j["ok"])

        # 3-RRS：笛卡尔插补 + 速度→时长换算
        st, j = self._req("POST", "/api/open", {"sample": "3rrs_neck"})
        sid3 = j["session"]["session_id"]
        q0 = j["session"]["q"]
        st, j = self._req("POST", "/api/solve_ik", {"session_id": sid3, "dof_delta": [0.0, 0.0, 5.0], "max_iter": 60})
        self.assertEqual(st, 200)
        self.assertTrue(j["ik"]["ok"])
        q1 = j["session"]["q"]
        st, j = self._req("POST", "/api/animation", {
            "session_id": sid3, "q_start": q0, "q_target": q1,
            "speed_mm_s": 10.0, "fps": 30, "mode": "cartesian",
        })
        self.assertEqual(st, 200)
        plan = j["plan"]
        self.assertEqual(plan["mode"], "cartesian")
        self.assertAlmostEqual(plan["path_length_mm"], 5.0, delta=0.05)
        self.assertAlmostEqual(plan["duration_s"], 0.5, delta=0.02)
        self.assertAlmostEqual(plan["avg_speed_mm_s"], 10.0, delta=0.2)
        self.assertLess(plan["max_closure_pos_mm"], 1e-2)
        self.assertGreaterEqual(plan["frame_count"], 10)

    def test_urdf_joints_and_collision_http_flow(self) -> None:
        import base64

        from par_ik.session import OUTPUT_DIR
        from par_ik.usd_io import load_usd

        # 上传 .urdf 文件（闭环扩展五杆）
        urdf_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "samples", "fivebar_2dof.urdf")
        with open(urdf_path, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("ascii")
        st, up = self._req("POST", "/api/upload", {"filename": "fivebar_2dof.urdf", "data_base64": b64})
        self.assertEqual(st, 200)
        self.assertEqual(up["session"]["stage"], "ready")
        self.assertEqual(up["analysis"]["platform"]["dof_screw"], 2)
        self.assertIn("1R1T", up["analysis"]["platform"]["type"])

        # 打开内置 URDF 示例，设置驱动并执行建模分析
        st, j = self._req("POST", "/api/open", {"sample": "fivebar_urdf"})
        self.assertEqual(st, 200)
        sid = j["session"]["session_id"]
        self.assertEqual(j["analysis"]["platform"]["dof_screw"], 2)
        self.assertEqual(len(j["analysis"]["platform"]["dof_controls"]), 2)
        self.assertEqual(j["session"]["drivers"], [])
        st, j = self._req("POST", "/api/configure", {
            "session_id": sid, "drivers": ["R_base_l1", "R_base_l4"],
        })
        self.assertEqual(st, 200)
        self.assertEqual(j["session"]["diagnostics"]["drivers_count"], 2)
        self.assertTrue(j["session"]["diagnostics"]["driver_match"])
        self.assertEqual(j["session"]["diagnostics"]["issues"], [])
        st, ja = self._req("POST", "/api/analyze", {"session_id": sid})
        self.assertEqual(st, 200)
        self.assertTrue(ja["lite"])
        self.assertEqual(ja["analysis"]["platform"]["dof_screw"], 2)
        self.assertEqual([c["id"] for c in ja["analysis"]["platform"]["dof_controls"]], ["R1", "T1"])

        # 运动副编辑：限位 + 原子失败回滚
        st, j = self._req("POST", "/api/joints", {
            "session_id": sid,
            "joints": [{"id": "R_l1_l2", "upper": 120.0}],
        })
        self.assertEqual(st, 200)
        self.assertEqual(j["joints_updated"], 1)
        jr = next(x for x in j["session"]["joints"] if x["id"] == "R_l1_l2")
        self.assertAlmostEqual(jr["upper"], 2.0943951023931953, places=7)
        self.assertEqual(jr["parent_name"], "l1")
        self.assertEqual(jr["child_name"], "l2")
        self.assertEqual(len(jr["anchor_mm"]), 3)
        self.assertEqual(len(jr["axis_world"]), 3)
        st, bad = self._req("POST", "/api/joints", {
            "session_id": sid,
            "joints": [{"id": "R_l1_l2", "upper": 90.0}, {"id": "nope", "type": "fixed"}],
        })
        self.assertEqual(st, 400)
        self.assertFalse(bad["ok"])
        st, st_after = self._req("GET", f"/api/state?session_id={sid}")
        self.assertEqual(st, 200)
        jr2 = next(x for x in st_after["session"]["joints"] if x["id"] == "R_l1_l2")
        self.assertAlmostEqual(jr2["upper"], 2.0943951023931953, places=7)

        # 逐刚体碰撞设置（不改质量参数）
        mass0 = st_after["session"]["physics"]["total_mass_kg"]
        self.assertAlmostEqual(mass0, 1.28, places=5)
        st, j = self._req("POST", "/api/physics", {
            "session_id": sid,
            "bodies": [
                {"id": "l2", "collision_enabled": False},
                {"id": "l1", "collision_approximation": "boundingCube"},
            ],
            "config": {"collision_approximation": "convexHull", "self_collision": True},
        })
        self.assertEqual(st, 200)
        self.assertEqual(j["physics"]["updated"], 2)
        self.assertAlmostEqual(j["physics"]["total_mass_kg"], mass0, places=9)
        by = {b["id"].split("/")[-1]: b for b in j["physics"]["bodies"]}
        self.assertFalse(by["l2"]["collision_enabled"])
        self.assertEqual(by["l1"]["collision_approximation"], "boundingCube")
        self.assertTrue(by["l3"]["collision_enabled"])
        self.assertEqual(by["l3"]["collision_approximation"], "")
        self.assertEqual(j["physics"]["usd_physics"]["collision_enabled_bodies"], 5)
        self.assertTrue(j["physics"]["config"]["self_collision"])
        st, bad = self._req("POST", "/api/physics", {
            "session_id": sid, "bodies": [{"id": "l1", "collision_approximation": "bogus"}],
        })
        self.assertEqual(st, 400)
        self.assertFalse(bad["ok"])

        # 导出 USD：碰撞配置写入文件并可重读
        st, j = self._req("POST", "/api/export_usd", {"session_id": sid})
        self.assertEqual(st, 200)
        usd_name = os.path.basename(j["usd_url"])
        usd_path = os.path.join(OUTPUT_DIR, usd_name)
        try:
            self.assertTrue(os.path.isfile(usd_path))
            mech2 = load_usd(usd_path)
            self.assertEqual(mech2.meta["physics"]["collision_approximation"], "convexHull")
            self.assertTrue(bool(mech2.meta["physics"]["self_collision"]))
            b2 = {b.id.split("/")[-1]: b for b in mech2.bodies.values() if not b.is_world}
            self.assertFalse(b2["l2"].meta["collision_enabled"])
            self.assertEqual(b2["l1"].meta["collision_approximation"], "boundingCube")
            self.assertEqual(b2["l3"].meta["collision_approximation"], "")
        finally:
            if os.path.isfile(usd_path):
                os.remove(usd_path)

    def test_inverse_dynamics_http(self) -> None:
        st, j = self._req("POST", "/api/open", {"sample": "3rrs_neck"})
        self.assertEqual(st, 200)
        sid = j["session"]["session_id"]
        # 静止 + 重力：三条对称支链的保持力矩一致且为正
        st, j = self._req("POST", "/api/inverse_dynamics", {"session_id": sid})
        self.assertEqual(st, 200)
        self.assertTrue(j["ok"])
        dyn = j["inverse_dynamics"]
        self.assertEqual(len(dyn["drivers"]), 3)
        self.assertTrue(dyn["checks"]["power_balance_ok"])
        self.assertGreater(dyn["tau_total"][0], 0.0)
        self.assertLess(max(dyn["tau_total"]) - min(dyn["tau_total"]), 1e-6)
        self.assertAlmostEqual(dyn["drivers"][0]["tau"], dyn["tau_total"][0], places=12)
        # 六维外载：结果随外载线性变化，且与 GᵀW 一致
        st, j2 = self._req("POST", "/api/inverse_dynamics", {
            "session_id": sid, "wrench": [0.01, 0.0, 0.0, 2.0, 0.0, 0.0], "include_gravity": True,
        })
        self.assertEqual(st, 200)
        tau_ext = j2["inverse_dynamics"]["tau_external"]
        self.assertGreater(max(abs(x) for x in tau_ext), 1e-4)
        # 非法输入 → 400
        st, j3 = self._req("POST", "/api/inverse_dynamics", {"session_id": sid, "omega": [1.0, 2.0]})
        self.assertEqual(st, 400)
        self.assertFalse(j3["ok"])
        st, j4 = self._req("POST", "/api/inverse_dynamics", {"session_id": sid, "wrench": [1, 2, 3]})
        self.assertEqual(st, 400)

    def test_errors(self) -> None:
        st, j = self._req("POST", "/api/open", {})
        self.assertEqual(st, 400)
        self.assertFalse(j["ok"])
        st, j = self._req("GET", "/api/state")
        self.assertEqual(st, 400)
        self.assertFalse(j["ok"])
        st, j = self._req("POST", "/api/solve_ik", {"session_id": "doesnotexist", "delta": {"xyz_mm": [0, 0, 1]}})
        self.assertEqual(st, 400)
        self.assertFalse(j["ok"])


if __name__ == "__main__":
    unittest.main(verbosity=2)