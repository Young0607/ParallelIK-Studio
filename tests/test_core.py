# -*- coding: utf-8 -*-
"""ParallelIK Studio 核心回归测试：USD/STEP 解析、螺旋理论、IK/FK、运动趋势、导出往返。

运行：
    .venv\\Scripts\\python.exe -m unittest discover -s tests -v
"""

from __future__ import annotations

import copy
import io
import json
import math
import os
import tempfile
import unittest
from contextlib import redirect_stdout

import numpy as np

from types import SimpleNamespace

from par_ik.session import OUTPUT_DIR, Session
from par_ik.usd_io import load_usd, save_usd
from par_ik.step_io import validate_config

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STEP_NECK = r"D:\models\NECK_stp.stp"


def _trans_z(dz_m: float) -> np.ndarray:
    T = np.eye(4)
    T[2, 3] = dz_m
    return T


def _ee_pos_mm(session: Session) -> np.ndarray:
    return session.model.forward(session.q)[session.ee_id][:3, 3] * 1000.0


class TestThreeRRS(unittest.TestCase):
    def setUp(self) -> None:
        self.s = Session.open_sample("3rrs_neck")

    def test_structure_and_screw_analysis(self) -> None:
        env = self.s.envelope(include_mesh=False)
        a = env["analysis"]
        g = a["graph"]
        self.assertEqual(g["n_bodies"], 8)
        self.assertEqual(g["n_joints"], 9)
        self.assertEqual(g["graph_dof"], 3)
        self.assertEqual(g["internal_passive_dof"], 0)
        self.assertEqual(g["rank_closure"], 12)
        self.assertEqual(g["n_q"], 15)

        p = a["platform"]
        self.assertEqual(p["dof_screw"], 3)
        self.assertEqual(p["dof_numeric"], 3)
        self.assertTrue(p["match_numeric"])
        self.assertEqual(p["type"], "2R1T")
        self.assertEqual(p["constraint_rank"], 3)
        self.assertEqual(len(p["constraint_basis"]), 3)
        # 3-RRS 每条支链贡献 1 条纯力线约束：力线应为水平（z≈0），过平台中心平面 z≈35.5 mm
        for cb in p["constraint_basis"]:
            self.assertEqual(cb["kind"], "pure_force")
            self.assertLess(abs(cb["force"][2]), 0.05)
            self.assertIsNotNone(cb["line_point"])
            self.assertAlmostEqual(cb["line_point"][2], 0.030787, delta=0.003)
        # 允许运动空间：1 个纯移动（z 向）+ 2 个转动
        self.assertEqual(len(p["translations"]), 1)
        self.assertGreater(abs(p["translations"][0][2]), 0.99)
        self.assertEqual(len(p["rotations"]), 2)

        self.assertEqual(len(a["limbs"]), 3)
        for lb in a["limbs"]:
            self.assertEqual(lb["twist_rank"], 5)
            self.assertEqual(lb["constraint_dim"], 1)

        d = a["drivers"]
        self.assertEqual(d["count"], 3)
        self.assertEqual(d["rank"], 3)
        self.assertTrue(d["adequate"])
        self.assertFalse(d["over_actuated"])
        self.assertFalse(d["under_actuated"])
        self.assertLess(min(d["singular_values"]), max(d["singular_values"]))
        self.assertLess(d["condition_number"], 100.0)

    def test_ik_fk_roundtrip_and_large_step_fk(self) -> None:
        z0 = float(_ee_pos_mm(self.s)[2])
        Tcur = self.s.model.forward(self.s.q)[self.s.ee_id]
        ik = self.s.solve_ik(Tcur @ _trans_z(0.001))
        self.assertEqual(ik["status"], "ok")
        self.assertLess(ik["pos_error_mm"], 1e-3)
        self.assertEqual(len(ik["drivers"]), 3)
        for dv in ik["drivers"]:
            self.assertAlmostEqual(dv["value"], 2.6714, delta=0.02)
        self.assertAlmostEqual(float(_ee_pos_mm(self.s)[2]), z0 + 1.0, delta=1e-3)

        # 用 IK 得到的驱动值做 FK，应回到同一目标位姿
        si_vals = [dv["si"] for dv in ik["drivers"]]
        fk = self.s.solve_fk(si_vals)
        self.assertEqual(fk["status"], "ok")
        self.assertEqual(fk["converged"], True)
        self.assertLess(fk["closure_pos_max_mm"], 1e-3)
        self.assertAlmostEqual(fk["ee_pos_mm"][2], z0 + 1.0, delta=1e-3)

        # 大步长 FK（-60°）验证驱动值延拓：从零位直接跨到目标驱动值
        self.s.reset()
        fk_big = self.s.solve_fk([math.radians(-60.0)] * 3)
        self.assertEqual(fk_big["status"], "ok")
        self.assertEqual(fk_big["converged"], True)
        self.assertLess(fk_big["closure_pos_max_mm"], 1e-3)
        self.assertLess(fk_big["closure_rot_max_deg"], 1e-2)
        self.assertAlmostEqual(fk_big["ee_pos_mm"][2], 15.08, delta=0.05)
        # 平台仍保持水平
        self.assertLess(abs(fk_big["ee_rpy_deg"][0]), 1e-2)
        self.assertLess(abs(fk_big["ee_rpy_deg"][1]), 1e-2)

    def test_motion_trend(self) -> None:
        self.s.reset()
        tr = self.s.run_trend(mode="drivers", driver_rates=[0.1, 0.0, 0.0])
        self.assertEqual(len(tr["driver_rates"]), 3)
        self.assertEqual(len(tr["bodies"]), 8)
        self.assertEqual(len(tr["qdot"]), self.s.model.nq)
        self.assertTrue(np.all(np.isfinite(tr["qdot"])))
        ee_body = [b for b in tr["bodies"] if b["is_ee"]][0]
        self.assertGreater(ee_body["speed"], 0.0)
        self.assertLess(tr["residual_norm"], 1e-6)

        tr2 = self.s.run_trend(mode="ee_twist", ee_twist=[0, 0, 0, 0, 0, 0.01])
        self.assertEqual(len(tr2["driver_rates"]), 3)
        rates = tr2["driver_rates"]
        for r in rates:
            self.assertGreater(r, 1e-3)  # 末端 +z 移动对应三条支链同向回转
        # 三条对称支链的驱动速率一致
        self.assertLess(max(rates) - min(rates), 1e-3)
        self.assertLess(tr2["residual_norm"], 1e-8)
        self.assertAlmostEqual(tr2["ee_twist"][5], 0.01, delta=1e-6)
        for i in range(5):
            self.assertAlmostEqual(tr2["ee_twist"][i], 0.0, delta=1e-6)
        # 瞬时速度场线性：输入翻倍，驱动速率翻倍
        tr3 = self.s.run_trend(mode="ee_twist", ee_twist=[0, 0, 0, 0, 0, 0.02])
        for a, b in zip(rates, tr3["driver_rates"]):
            self.assertAlmostEqual(b, 2.0 * a, delta=1e-5)

    def test_export_report_and_usd_roundtrip(self) -> None:
        report = self.s.build_report_markdown()
        self.assertIn("3-RRS", report)
        self.assertIn("螺旋", report)

        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "roundtrip.usda")
            mech = load_usd(os.path.join(ROOT, "samples", "3rrs_neck.usda"))
            save_usd(
                mech,
                out,
                base_hint="/World/Bodies/base",
                ee_hint="/World/Bodies/platform",
                drivers_hint=["/World/Joints/R1_1", "/World/Joints/R1_2", "/World/Joints/R1_3"],
            )
            s2 = Session.open_usd(out)
            self.assertEqual(s2.stage, "ready")
            self.assertEqual(len(s2.drivers), 3)
            p = s2.envelope(include_mesh=False)["analysis"]["platform"]
            self.assertEqual(p["dof_screw"], 3)
            self.assertEqual(p["type"], "2R1T")
            self.assertEqual(p["constraint_rank"], 3)
            # 写出的 localRot 必须保留关节轴的物理方向（约束力线水平）
            for cb in p["constraint_basis"]:
                self.assertLess(abs(cb["force"][2]), 0.05)
                self.assertAlmostEqual(cb["line_point"][2], 0.030787, delta=0.003)
            z0 = float(_ee_pos_mm(s2)[2])
            Tcur = s2.model.forward(s2.q)[s2.ee_id]
            ik = s2.solve_ik(Tcur @ _trans_z(0.001))
            self.assertEqual(ik["status"], "ok")
            self.assertAlmostEqual(ik["drivers"][0]["value"], 2.6714, delta=0.02)
            self.assertAlmostEqual(float(_ee_pos_mm(s2)[2]), z0 + 1.0, delta=1e-3)


class TestStewart(unittest.TestCase):
    def setUp(self) -> None:
        self.s = Session.open_sample("stewart_6sps")

    def test_structure_screw_and_drivers(self) -> None:
        env = self.s.envelope(include_mesh=False)
        a = env["analysis"]
        p = a["platform"]
        self.assertEqual(p["dof_screw"], 6)
        self.assertEqual(p["dof_numeric"], 6)
        self.assertEqual(p["type"], "3R3T")
        self.assertEqual(p["constraint_rank"], 0)
        self.assertEqual(len(p["constraint_basis"]), 0)
        self.assertEqual(len(a["limbs"]), 6)
        for lb in a["limbs"]:
            self.assertEqual(lb["twist_rank"], 6)
            self.assertEqual(lb["constraint_dim"], 0)
        d = a["drivers"]
        self.assertEqual(d["count"], 6)
        self.assertEqual(d["rank"], 6)
        self.assertTrue(d["adequate"])
        self.assertFalse(d["over_actuated"])

    def test_fk_and_ik(self) -> None:
        self.s.reset()
        rest = self.s.model.forward(self.s.q)[self.s.ee_id].copy()
        fk = self.s.solve_fk([0.002, 0, 0, 0, 0, 0])
        self.assertEqual(fk["status"], "ok")
        self.assertLess(fk["closure_pos_max_mm"], 1e-2)
        self.assertAlmostEqual(fk["ee_pos_mm"][2], 498.075, delta=0.1)
        self.assertAlmostEqual(fk["ee_pos_mm"][0], -2.303, delta=0.1)

        self.s.reset()
        ik = self.s.solve_ik(rest @ _trans_z(0.002))
        self.assertEqual(ik["status"], "ok")
        self.assertLess(ik["pos_error_mm"], 1e-2)
        self.assertEqual(len(ik["drivers"]), 6)
        for dv in ik["drivers"]:
            self.assertEqual(dv["type"], "prismatic")
            # +2 mm 竖直抬升对应 6 个移动副伸长（约 1.15 mm）
            self.assertGreater(dv["value"], 0.2)
            self.assertLess(dv["value"], 3.0)
        T_back = self.s.model.forward(self.s.q)[self.s.ee_id]
        self.assertLess(np.linalg.norm(T_back[:3, 3] - (rest @ _trans_z(0.002))[:3, 3]), 1e-5)


class TestStepWorkflow(unittest.TestCase):
    def test_neck_step_config_build_and_reload(self) -> None:
        if not os.path.isfile(STEP_NECK):
            self.skipTest("需要本机 STEP 文件 NECK_stp.stp")
        s = Session.open_step(STEP_NECK)
        self.assertEqual(s.stage, "step_config")
        cfg = s.step_demo_config()
        self.assertIsNotNone(cfg)
        assert cfg is not None
        self.assertEqual(len(cfg["links"]), 8)
        self.assertEqual(len(cfg["joints"]), 9)
        self.assertEqual(cfg["base"], "base")
        self.assertEqual(cfg["ee"], "platform")
        self.assertEqual(set(cfg["drivers"]), {"R1_1", "R1_2", "R1_3"})
        # 转动副的轴向必须保留 CAD 中的水平方向（z=0 不能被默认值覆盖）
        r1 = [j for j in cfg["joints"] if j["id"] == "R1_1"][0]
        self.assertAlmostEqual(r1["axis"][2], 0.0, delta=1e-9)
        self.assertGreater(abs(r1["axis"][0]) + abs(r1["axis"][1]), 0.99)

        usd_name = s.step_build(cfg)
        self.assertTrue(usd_name.endswith(".usda"))
        self.assertEqual(s.stage, "ready")
        a = s.envelope(include_mesh=False)["analysis"]
        p = a["platform"]
        self.assertEqual(p["dof_screw"], 3)
        self.assertEqual(p["type"], "2R1T")
        self.assertEqual(p["constraint_rank"], 3)
        self.assertEqual(a["drivers"]["rank"], 3)
        for cb in p["constraint_basis"]:
            self.assertLess(abs(cb["force"][2]), 0.05)
            self.assertAlmostEqual(cb["line_point"][2], 0.030787, delta=0.003)
        # STEP B-rep 质量属性：真实体积/质心/惯量 × 默认铝密度，来源标记 cad_brep
        phys = s.envelope(include_mesh=False)["session"]["physics"]
        self.assertEqual(len(phys["bodies"]), 8)
        self.assertGreater(phys["total_mass_kg"], 0.1)
        for b in phys["bodies"]:
            self.assertEqual(b["mass_source"], "cad_brep")
            self.assertGreater(b["volume_cm3"], 0.0)
            self.assertGreater(b["mass_kg"], 0.0)
            self.assertAlmostEqual(b["density_kg_m3"], 2700.0, delta=1e-6)
            self.assertTrue(all(x > 0 for x in b["inertia_principal_kg_m2"]))
        diag = s.envelope(include_mesh=False)["session"]["diagnostics"]
        self.assertEqual(diag["dof_screw"], 3)
        self.assertTrue(diag["driver_match"])
        self.assertEqual(diag["issues"], [])

        # 把 STEP 生成的 USD 重新载入，确认写出的关节坐标系物理方向正确
        usd_path = os.path.join(OUTPUT_DIR, usd_name)
        s2 = Session.open_usd(usd_path)
        p2 = s2.envelope(include_mesh=False)["analysis"]["platform"]
        self.assertEqual(p2["type"], "2R1T")
        for cb in p2["constraint_basis"]:
            self.assertLess(abs(cb["force"][2]), 0.05)

    def test_multi_solid_leaf_splits_into_separate_components(self) -> None:
        """单个 STEP 零件标签内含多个实体时应拆成多个组件（默认各自一个 Link），不能合并为一个。"""
        import tempfile
        from OCP.BRep import BRep_Builder
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
        from OCP.STEPCAFControl import STEPCAFControl_Writer
        from OCP.STEPControl import STEPControl_AsIs
        from OCP.TCollection import TCollection_ExtendedString
        from OCP.TDocStd import TDocStd_Document
        from OCP.TopoDS import TopoDS_Compound
        from OCP.XCAFDoc import XCAFDoc_DocumentTool
        from OCP.gp import gp_Pnt
        from par_ik.step_io import load_step

        comp = TopoDS_Compound()
        builder = BRep_Builder()
        builder.MakeCompound(comp)
        for i in range(3):
            builder.Add(comp, BRepPrimAPI_MakeBox(gp_Pnt(i * 20.0, 0.0, 0.0), 10.0, 10.0, 10.0).Shape())
        doc = TDocStd_Document(TCollection_ExtendedString("XmlOcaf"))
        shape_tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
        shape_tool.AddShape(comp, False)
        writer = STEPCAFControl_Writer()
        writer.SetNameMode(True)
        writer.Transfer(doc, STEPControl_AsIs)
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "multi_solid_leaf.stp")
            writer.Write(path)
            asm = load_step(path)
        self.assertEqual(len(asm.components), 3)
        self.assertEqual([c.id for c in asm.components], ["c000", "c001", "c002"])
        self.assertEqual({c.meta.get("solid_count") for c in asm.components}, {3})
        self.assertEqual([c.meta.get("solid_index") for c in asm.components], [1, 2, 3])
        for c in asm.components:
            mp = c.meta.get("mass_props_unit") or {}
            self.assertAlmostEqual(float(mp.get("volume_m3", 0.0)), 1e-6, places=9)
        # 三个实体的包围盒应彼此分离（x 起点 0 / 20 / 40 mm）
        self.assertEqual([round(float(c.bbox_min[0]) * 1000.0) for c in asm.components], [0, 20, 40])

    def test_config_validation(self) -> None:
        asm = SimpleNamespace(components=[SimpleNamespace(id="c0")])
        bad = {
            "name": "bad",
            "links": [{"id": "a", "components": ["c0"]}, {"id": "dup", "components": ["c0"]}],
            "joints": [
                {"id": "j1", "type": "revolute", "parent": "a", "child": "nope", "anchor": [0, 0, 0], "axis": [0, 0, 1]}
            ],
            "base": "a",
            "ee": "nope",
            "drivers": ["j_missing"],
        }
        errs = validate_config(asm, bad)
        self.assertTrue(any("多个 Link" in e for e in errs))
        self.assertTrue(any("child" in e for e in errs))
        self.assertTrue(any("ee" in e for e in errs))
        unassigned = validate_config(asm, {"links": [], "joints": [], "base": "", "ee": ""})
        self.assertTrue(any("未分配" in e for e in unassigned))
        bad_density = validate_config(asm, {
            "links": [{"id": "a", "name": "A", "components": ["c0"], "material": "aluminum", "density_kg_m3": -5}],
            "joints": [], "base": "a", "ee": "a", "drivers": [],
        })
        self.assertTrue(any("密度" in e for e in bad_density))
        bad_mass = validate_config(asm, {
            "links": [{"id": "a", "name": "A", "components": ["c0"], "material": "aluminum", "mass_kg": -1}],
            "joints": [], "base": "a", "ee": "a", "drivers": [],
        })
        self.assertTrue(any("质量覆盖" in e for e in bad_mass))
        # 父子 Link 未选择 / 相同都必须在配置校验阶段报错
        empty_links = validate_config(asm, {
            "links": [{"id": "a", "name": "A", "components": ["c0"]}],
            "joints": [{"id": "j1", "name": "J1", "type": "fixed", "parent": "", "child": ""}],
            "base": "a", "ee": "a", "drivers": [],
        })
        self.assertTrue(any("未选择父 Link" in e for e in empty_links))
        self.assertTrue(any("未选择子 Link" in e for e in empty_links))
        same_links = validate_config(asm, {
            "links": [{"id": "a", "name": "A", "components": ["c0"]}],
            "joints": [{"id": "j1", "name": "J1", "type": "fixed", "parent": "a", "child": "a"}],
            "base": "a", "ee": "a", "drivers": [],
        })
        self.assertTrue(any("不能相同" in e for e in same_links))

    def test_mass_override_and_default_physics_on_step_build(self) -> None:
        """STEP 构件默认质量=体积×密度；配置提供 mass_kg 时覆盖质量，惯量按比例缩放且密度反算一致。"""
        if not os.path.isfile(STEP_NECK):
            self.skipTest("需要本机 STEP 文件 NECK_stp.stp")
        s = Session.open_step(STEP_NECK)
        cfg = s.step_demo_config()
        self.assertIsNotNone(cfg)
        assert cfg is not None
        target = next(l for l in cfg["links"] if l.get("components"))
        tname = target.get("name") or target["id"]
        target["mass_kg"] = 2.5
        usd_name = s.step_build(cfg)
        self.assertTrue(usd_name.endswith(".usda"))
        phys = s.envelope(include_mesh=False)["session"]["physics"]
        body = next(b for b in phys["bodies"] if b["name"] == tname)
        self.assertAlmostEqual(body["mass_kg"], 2.5, places=9)
        self.assertEqual(body["mass_source"], "user_override_mass")
        vol_m3 = body["volume_cm3"] / 1e6
        self.assertGreater(vol_m3, 0.0)
        self.assertAlmostEqual(body["density_kg_m3"], 2.5 / vol_m3, places=3)
        self.assertGreater(body["inertia_principal_kg_m2"][0], 0.0)
        # 配置留空 mass_kg 的其他 Link 仍按默认 体积×密度（cad_brep）
        others = [b for b in phys["bodies"] if b["name"] != tname]
        self.assertTrue(others and all(b["mass_source"] == "cad_brep" for b in others))


class TestFourBar(unittest.TestCase):
    """1-DOF 平面四杆 RRRR：验证任意自由度建模、FK/IK 与轻量实时包。"""

    def setUp(self) -> None:
        self.s = Session.open_sample("fourbar_rrrr")

    def test_structure_is_one_dof(self) -> None:
        env = self.s.envelope(include_mesh=False)
        a = env["analysis"]
        g = a["graph"]
        self.assertEqual(g["n_bodies"], 4)
        self.assertEqual(g["n_joints"], 4)
        self.assertEqual(g["n_q"], 4)
        self.assertEqual(g["rank_closure"], 3)
        self.assertEqual(g["graph_dof"], 1)
        self.assertEqual(g["internal_passive_dof"], 0)
        p = a["platform"]
        self.assertEqual(p["dof_screw"], 1)
        self.assertEqual(p["dof_numeric"], 1)
        self.assertTrue(p["match_numeric"])
        self.assertEqual(p["type"], "1R（纯转动）")
        self.assertEqual(a["drivers"]["count"], 1)
        self.assertEqual(a["drivers"]["rank"], 1)
        self.assertTrue(a["drivers"]["adequate"])

    def test_fk_ik_roundtrip_and_lite_payload(self) -> None:
        rest = self.s.model.forward(self.s.q)[self.s.ee_id].copy()
        fk = self.s.solve_fk([math.radians(20.0)])
        self.assertEqual(fk["status"], "ok")
        self.assertLess(fk["closure_pos_max_mm"], 1e-3)
        self.assertGreater(np.linalg.norm(self.s.model.forward(self.s.q)[self.s.ee_id][:3, 3] - rest[:3, 3]), 1e-4)

        # 记下 +20° 位姿，回到 -5° 后逆解应回到 +20°
        target = self.s.model.forward(self.s.q)[self.s.ee_id].copy()
        self.s.solve_fk([math.radians(-5.0)])
        ik = self.s.solve_ik(target, max_iter=100)
        self.assertEqual(ik["status"], "ok")
        self.assertLess(ik["pos_error_mm"], 1e-3)
        self.assertAlmostEqual(math.degrees(ik["drivers"][0]["si"]), 20.0, delta=0.2)

        lite = self.s.kinematics_envelope()
        self.assertTrue(lite["lite"])
        self.assertIsNone(lite["analysis"])
        self.assertNotIn("mesh", lite["session"])
        full = self.s.envelope(include_mesh=True)
        import json

        self.assertLess(len(json.dumps(lite)), len(json.dumps(full)))
        self.assertIn("ee_pos_mm", lite["session"])
        self.assertGreater(len(lite["session"]["body_poses"]), 0)


class TestDofLimitedIK(unittest.TestCase):
    """逆解只暴露螺旋理论允许自由度：dof_controls 与增量 dof_delta 求解。"""

    def test_controls_match_screw_dof(self) -> None:
        s3 = Session.open_sample("3rrs_neck")
        p3 = s3.envelope(include_mesh=False)["analysis"]["platform"]
        c3 = p3["dof_controls"]
        self.assertEqual(p3["dof_screw"], 3)
        self.assertEqual(len(c3), 3)
        self.assertEqual([c["id"] for c in c3], ["R1", "R2", "T1"])
        self.assertEqual([c["kind"] for c in c3], ["rotation", "rotation", "translation"])
        self.assertEqual([c["unit"] for c in c3], ["deg", "deg", "mm"])
        for c in c3:
            tw = np.asarray(c["twist"], dtype=float)
            if c["unit"] == "deg":
                # 转动螺旋以 ω 为单位角速度：||ω||=1（v 含轴距/节距分量，模长不必为 1）
                self.assertAlmostEqual(float(np.linalg.norm(tw[:3])), 1.0, delta=1e-6)
            else:
                self.assertAlmostEqual(float(np.linalg.norm(tw[3:])), 1.0, delta=1e-6)
        self.assertLess(float(np.linalg.norm(np.asarray(c3[2]["twist"][:3]))), 1e-9)
        self.assertAlmostEqual(float(c3[2]["direction"][2]), 1.0, delta=1e-6)

        s4 = Session.open_sample("fourbar_rrrr")
        p4 = s4.envelope(include_mesh=False)["analysis"]["platform"]
        self.assertEqual(len(p4["dof_controls"]), 1)
        self.assertEqual(p4["dof_controls"][0]["id"], "R1")
        self.assertEqual(p4["dof_controls"][0]["unit"], "deg")

        s6 = Session.open_sample("stewart_6sps")
        p6 = s6.envelope(include_mesh=False)["analysis"]["platform"]
        self.assertEqual(p6["dof_screw"], 6)
        c6 = p6["dof_controls"]
        self.assertEqual(len(c6), 6)
        self.assertEqual([c["id"] for c in c6], ["R1", "R2", "R3", "T1", "T2", "T3"])
        self.assertEqual(sum(1 for c in c6 if c["kind"] == "rotation"), 3)
        self.assertEqual(sum(1 for c in c6 if c["kind"] == "translation"), 3)

    def test_3rrs_dof_delta_ik_and_substeps(self) -> None:
        s = Session.open_sample("3rrs_neck")
        ee0 = s.model.forward(s.q)[s.ee_id][:3, 3].copy()

        ik = s.solve_ik_dof([0.0, 0.0, 5.0], max_iter=60)
        self.assertEqual(ik["status"], "ok")
        self.assertLess(ik["pos_error_mm"], 5e-3)
        self.assertLess(ik["closure_pos_max_mm"], 1e-2)
        ee1 = s.model.forward(s.q)[s.ee_id][:3, 3].copy()
        self.assertAlmostEqual((ee1 - ee0)[2] * 1000.0, 5.0, delta=0.05)

        # 单次 5° 转动增量应自动分 10 个子步积分（0.5°/步），并沿 2R1T 允许流形到达
        ik = s.solve_ik_dof([5.0, 0.0, 0.0], max_iter=60)
        self.assertEqual(ik["status"], "ok")
        self.assertEqual(int(ik.get("substeps", 0)), 10)
        self.assertLess(ik["pos_error_mm"], 2e-2)
        self.assertLess(ik["closure_pos_max_mm"], 2e-2)
        ee2 = s.model.forward(s.q)[s.ee_id][:3, 3].copy()
        self.assertGreater(float(np.linalg.norm(ee2 - ee1)), 1e-4)

        # 反向增量回到原处附近（有限运动路径可逆）
        ik_back = s.solve_ik_dof([-5.0, 0.0, 0.0], max_iter=60)
        self.assertEqual(ik_back["status"], "ok")
        ee3 = s.model.forward(s.q)[s.ee_id][:3, 3].copy()
        self.assertLess(float(np.linalg.norm(ee3 - ee1)) * 1000.0, 0.05)

        # 通道数不匹配应明确拒绝
        with self.assertRaises(ValueError):
            s.solve_ik_dof([1.0, 2.0])

        # 四杆 1-DOF 同样可按允许自由度增量逆解
        s4 = Session.open_sample("fourbar_rrrr")
        ik4 = s4.solve_ik_dof([5.0], max_iter=60)
        self.assertEqual(ik4["status"], "ok")
        self.assertLess(ik4["closure_pos_max_mm"], 1e-2)

    def test_joint_limit_range_estimate_and_interactive_substeps(self) -> None:
        # 每个控制通道都带关节限位驱动的正/负可用行程估计
        for sid in ("3rrs_neck", "fourbar_rrrr", "fivebar_2dof", "stewart_6sps"):
            s = Session.open_sample(sid)
            ctrls = s.envelope(include_mesh=False)["analysis"]["platform"]["dof_controls"]
            for c in ctrls:
                self.assertIn("range_pos", c)
                self.assertIn("range_neg", c)
                self.assertGreaterEqual(float(c["range_pos"]), 0.0)
                self.assertGreaterEqual(float(c["range_neg"]), 0.0)
                self.assertLessEqual(float(c["range_pos"]), 180.0 + 1e-6 if c["unit"] == "deg" else 300.0 + 1e-6)
                self.assertLessEqual(float(c["range_neg"]), 180.0 + 1e-6 if c["unit"] == "deg" else 300.0 + 1e-6)
            if sid != "fourbar_rrrr":
                self.assertGreater(max(max(c["range_pos"], c["range_neg"]) for c in ctrls), 1.0)

        # Stewart 各支链在初始位形的限位非对称 → 行程估计允许正负不同
        s6 = Session.open_sample("stewart_6sps")
        c6 = s6.envelope(include_mesh=False)["analysis"]["platform"]["dof_controls"]
        self.assertTrue(any(abs(c["range_pos"] - c["range_neg"]) > 1.0 for c in c6))

        # 实时拖动 interactive=True 使用更大的子步（默认 0.5°/步，交互 2°/步）：4° 正常 8 步、交互 2 步且同样收敛
        s = Session.open_sample("3rrs_neck")
        ik_n = s.solve_ik_dof([4.0, 0.0, 0.0], max_iter=60)
        self.assertEqual(ik_n["status"], "ok")
        self.assertEqual(int(ik_n.get("substeps", 0)), 8)
        s2 = Session.open_sample("3rrs_neck")
        ik_i = s2.solve_ik_dof([4.0, 0.0, 0.0], max_iter=60, interactive=True)
        self.assertEqual(ik_i["status"], "ok")
        self.assertEqual(int(ik_i.get("substeps", 0)), 2)
        self.assertLess(ik_i["closure_pos_max_mm"], 2e-2)

    def test_limited_driver_blocks_ik_and_reports_joint_hits(self) -> None:
        s = Session.open_sample("fivebar_urdf")
        s.set_configuration(drivers=["R_base_l1", "R_base_l4"])
        # 收紧两条驱动链根关节的限位：当前 0° 在 ±5° 内，但沿任一通道拖动会触达限位
        s.update_joints({"joints": [
            {"id": "R_base_l1", "lower": -5.0, "upper": 5.0},
            {"id": "R_base_l4", "lower": -5.0, "upper": 5.0},
        ]})
        p = s.envelope(include_mesh=False)["analysis"]["platform"]
        for c in p["dof_controls"]:
            self.assertLess(c["range_pos"], 10.0)
            self.assertLess(c["range_neg"], 10.0)

        ik = s.solve_ik_dof([15.0, 0.0], max_iter=80, interactive=True)
        self.assertEqual(ik["status"], "limit_blocked")
        self.assertTrue(ik["limits_hit"])
        hit = ik["limits_hit"][0]
        self.assertIsInstance(hit, dict)
        for key in ("joint_id", "name", "side", "value", "bound"):
            self.assertIn(key, hit)
        self.assertIn(hit["side"], ("lower", "upper"))
        self.assertIn(hit["joint_id"], ("R_base_l1", "R_base_l4"))
        # 被限位阻挡后所有关节仍严格停留在限位之内，闭环残差保持很小
        jmap = {j.id: j for j in s.mech.joints}
        for jid in ("R_base_l1", "R_base_l4"):
            q = float(s.q[s.model.joint_slices[jid]][0])
            self.assertGreaterEqual(q, jmap[jid].lower - 1e-9)
            self.assertLessEqual(q, jmap[jid].upper + 1e-9)
        self.assertLess(ik["closure_pos_max_mm"], 5e-2)

    def test_adaptive_substep_on_ill_conditioned_fivebar(self) -> None:
        # 2-DOF 五杆初始位形接近奇异：0.8° 单步会卡局部极小，自适应二分应自动细分并精确收敛
        s = Session.open_sample("fivebar_2dof")
        r1 = s.solve_ik_dof([0.8, 0.0], max_iter=60, interactive=True)
        self.assertIn(r1["status"], ("ok", "ok_limit"))
        self.assertLess(r1["pos_error_mm"], 2e-2)
        self.assertLess(r1["closure_pos_max_mm"], 1e-2)
        self.assertGreaterEqual(int(r1.get("substeps", 1)), 2)
        r2 = s.solve_ik_dof([-0.8, 0.0], max_iter=60, interactive=True)
        self.assertIn(r2["status"], ("ok", "ok_limit"))
        self.assertLess(r2["pos_error_mm"], 2e-2)
        self.assertLess(r2["closure_pos_max_mm"], 1e-2)


class TestFeatures(unittest.TestCase):
    """圆柱面/球面特征识别与运动副自动建议。"""

    def test_neck_feature_suggestions(self) -> None:
        if not os.path.isfile(STEP_NECK):
            self.skipTest("需要本机 STEP 文件 NECK_stp.stp")
        s = Session.open_step(STEP_NECK)
        assert s.step_asm is not None
        counts = s.step_asm.meta.get("feature_counts", {})
        self.assertEqual(counts.get("spheres"), 3)
        self.assertGreaterEqual(counts.get("cylinders", 0), 100)

        cfg = s.step_demo_config()
        assert cfg is not None
        sug = s.step_suggestions(cfg)
        items = sug["suggestions"]
        self.assertEqual(len(items), 9)
        types = sorted(x["type"] for x in items)
        self.assertEqual(types.count("revolute"), 6)
        self.assertEqual(types.count("spherical"), 3)
        self.assertEqual(sug["stats"]["n_links"], 8)
        self.assertTrue(sug["stats"]["connected"])
        self.assertTrue(all(x["confidence"] > 0.85 for x in items))
        self.assertEqual(sug["suggested_base"], "base")
        self.assertEqual(sug["suggested_ee"], "platform")
        # 球面建议的锚点应落在平台球孔轴线上
        sph = [x for x in items if x["type"] == "spherical"]
        self.assertTrue(all(abs(x["anchor"][2] - 0.23522) < 0.002 for x in sph))

        # 经由 STEP 配置构建后，任意自由度分析仍为 2R1T / 3 DOF
        s.step_build(cfg)
        a = s.kinematics_envelope(include_analysis=True)["analysis"]
        self.assertEqual(a["platform"]["dof_screw"], 3)
        self.assertEqual(a["platform"]["type"], "2R1T")
        self.assertTrue(a["drivers"]["adequate"])

    def test_select_surface_resolves_joint_geometry(self) -> None:
        """用户直接选择圆柱面/球面即可解析运动副几何，不依赖坐标输入。"""
        if not os.path.isfile(STEP_NECK):
            self.skipTest("需要本机 STEP 文件 NECK_stp.stp")
        s = Session.open_step(STEP_NECK)
        cfg = s.step_demo_config()
        assert cfg is not None
        sug = s.step_suggestions(cfg)
        feats = sug["features"]
        cyls = [f for f in feats if f["kind"] == "cylinder"]
        sphs = [f for f in feats if f["kind"] == "sphere"]
        self.assertEqual(len(feats), sug["stats"]["n_cylinders"] + sug["stats"]["n_spheres"])
        self.assertGreaterEqual(len(cyls), 100)
        self.assertEqual(len(sphs), 3)
        # 每个特征带可选标识、所属 Link、几何（圆柱轴/球心/半径）
        by_fid = {f["fid"]: f for f in feats}
        for f in feats:
            self.assertIn("link", f)
            self.assertIn("r_mm", f)
            self.assertGreater(f["r_mm"], 0.0)
            if f["kind"] == "cylinder":
                self.assertEqual(len(f["d"]), 3)
                self.assertEqual(len(f["p"]), 3)
                self.assertIn("len_mm", f)
            else:
                self.assertEqual(len(f["c"]), 3)
                self.assertEqual(len(f["center_mm"]), 3)

        # 直接按建议给出的两个面解析转动副：轴线与建议一致，锚点落在同一条轴线上
        rev = next(x for x in sug["suggestions"] if x["type"] == "revolute")
        self.assertIn(rev["parent_fid"], by_fid)
        self.assertIn(rev["child_fid"], by_fid)
        r = s.step_resolve_joint(
            {"type": "revolute", "parent": rev["parent"], "child": rev["child"],
             "parent_fid": rev["parent_fid"], "child_fid": rev["child_fid"]},
            cfg,
        )
        self.assertAlmostEqual(abs(float(np.dot(r["axis"], rev["axis"]))), 1.0, places=4)
        line_dist = float(np.linalg.norm(np.cross(np.asarray(r["anchor"]) - np.asarray(rev["anchor"]), np.asarray(r["axis"]))))
        self.assertLess(line_dist, 1e-4)
        self.assertIn("自动解析", r["summary"])

        # 同心球面 / 球面 + 轴线校验 → 球副
        sph_sg = next(x for x in sug["suggestions"] if x["type"] == "spherical")
        rs = s.step_resolve_joint(
            {"type": "spherical", "parent": sph_sg["parent"], "child": sph_sg["child"],
             "parent_fid": sph_sg["parent_fid"], "child_fid": sph_sg["child_fid"]},
            cfg,
        )
        self.assertLess(float(np.linalg.norm(np.asarray(rs["anchor"]) - np.asarray(sph_sg["anchor"]))), 1e-5)
        self.assertEqual(len(rs["features"]), 2)

        # 只选一侧圆柱面也可解析：轴向 = 该圆柱 d，锚点位于圆柱轴上
        one_cyl = next(f for f in cyls if f["link"] == "base")
        r1 = s.step_resolve_joint(
            {"type": "prismatic", "parent": "base", "child": "l1_1", "parent_fid": one_cyl["fid"], "child_fid": ""},
            cfg,
        )
        self.assertAlmostEqual(abs(float(np.dot(r1["axis"], one_cyl["d"]))), 1.0, places=5)
        p = np.asarray(one_cyl["p"]); dvec = np.asarray(one_cyl["d"])
        self.assertLess(float(np.linalg.norm(np.cross(np.asarray(r1["anchor"]) - p, dvec))), 1e-5)

        # 两侧圆柱明显不共轴 → 明确报错，而不是静默取一侧
        bad_pair = None
        for a in cyls:
            for b in cyls:
                if a["link"] == b["link"] or a["link"] == "platform" or b["link"] == "platform":
                    continue
                ang = float(np.degrees(np.arccos(min(1.0, abs(float(np.dot(a["d"], b["d"])))))))
                dist = float(np.linalg.norm(np.cross(np.asarray(b["p"]) - np.asarray(a["p"]), np.asarray(a["d"]))))
                if ang > 10.0 or dist > 5e-3:
                    bad_pair = (a, b)
                    break
            if bad_pair:
                break
        self.assertIsNotNone(bad_pair)
        a, b = bad_pair
        with self.assertRaises(ValueError) as cm:
            s.step_resolve_joint(
                {"type": "revolute", "parent": a["link"], "child": b["link"],
                 "parent_fid": a["fid"], "child_fid": b["fid"]},
                cfg,
            )
        self.assertIn("不共轴", str(cm.exception))

        # 面不属于所选 Link → 报错
        with self.assertRaises(ValueError) as cm2:
            s.step_resolve_joint(
                {"type": "spherical", "parent": "platform", "child": "l2_1",
                 "parent_fid": sphs[0]["fid"] if sphs[0]["link"] != "platform" else sphs[1]["fid"], "child_fid": ""},
                cfg,
            )
        self.assertIn("不一致", str(cm2.exception))

        # 球副只选圆柱面 → 提示需要球面
        with self.assertRaises(ValueError) as cm3:
            s.step_resolve_joint(
                {"type": "spherical", "parent": "base", "child": "l1_1", "parent_fid": one_cyl["fid"], "child_fid": ""},
                cfg,
            )
        self.assertIn("需要选择球面", str(cm3.exception))

        # 整机全部关节都只靠选面解析出 anchor/axis 后构建，仍得到 3 DOF / 2R1T
        cfg2 = copy.deepcopy(cfg)
        for jc in cfg2["joints"]:
            res = s.step_resolve_joint(
                {"type": jc["type"], "parent": jc["parent"], "child": jc["child"],
                 "parent_fid": jc.get("parent_fid", ""), "child_fid": jc.get("child_fid", "")},
                cfg2,
            )
            jc["anchor"] = res["anchor"]
            jc["axis"] = res["axis"]
        s.step_build(cfg2)
        a2 = s.kinematics_envelope(include_analysis=True)["analysis"]
        self.assertEqual(a2["platform"]["dof_screw"], 3)
        self.assertEqual(a2["platform"]["type"], "2R1T")
        self.assertTrue(a2["drivers"]["adequate"])


class TestCLI(unittest.TestCase):
    def test_fk_display_units(self) -> None:
        from par_ik import cli

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli.main(["fk", "3rrs_neck", "--values", "-60", "-60", "-60"])
        self.assertEqual(rc, 0)
        out = buf.getvalue()
        self.assertIn("15.08", out)
        self.assertIn("ok", out)

    def test_info_and_analyze(self) -> None:
        from par_ik import cli

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli.main(["info", "3rrs_neck"])
        self.assertEqual(rc, 0)
        self.assertIn("2R1T", buf.getvalue())
        buf2 = io.StringIO()
        with redirect_stdout(buf2):
            rc2 = cli.main(["analyze", "stewart_6sps"])
        self.assertEqual(rc2, 0)
        self.assertIn("3R3T", buf2.getvalue())


class TestFiveBar2DOFAndGeneralization(unittest.TestCase):
    """2-DOF 五杆样例：证明平台不只支持 3/6 自由度，统一闭环求解器可处理任意拓扑。"""

    def setUp(self) -> None:
        self.s = Session.open_sample("fivebar_2dof")

    def test_catalog_and_screw_dof(self) -> None:
        from par_ik.session import SAMPLE_CATALOG

        ids = {x["id"] for x in SAMPLE_CATALOG}
        self.assertTrue({"3rrs_neck", "fourbar_rrrr", "fivebar_2dof", "stewart_6sps"}.issubset(ids))
        env = self.s.envelope(include_mesh=False)
        a = env["analysis"]
        g = a["graph"]
        self.assertEqual(g["n_bodies"], 6)
        self.assertEqual(g["n_joints"], 6)
        self.assertEqual(g["graph_dof"], 2)
        self.assertEqual(g["internal_passive_dof"], 0)
        p = a["platform"]
        self.assertEqual(p["dof_screw"], 2)
        self.assertEqual(p["dof_numeric"], 2)
        self.assertTrue(p["match_numeric"])
        self.assertIn("1R1T", p["type"])
        self.assertEqual([c["id"] for c in p["dof_controls"]], ["R1", "T1"])
        self.assertEqual([c["unit"] for c in p["dof_controls"]], ["deg", "mm"])
        self.assertEqual(a["drivers"]["count"], 2)
        self.assertTrue(a["drivers"]["adequate"])

        diag = env["session"]["diagnostics"]
        self.assertEqual(diag["dof_screw"], 2)
        self.assertEqual(diag["drivers_count"], 2)
        self.assertTrue(diag["driver_match"])
        self.assertEqual(diag["issues"], [])
        self.assertEqual(diag["active_bodies"], 6)

    def test_dof_limited_ik(self) -> None:
        ik1 = self.s.solve_ik_dof([0.5, 0.0], max_iter=80)
        self.assertTrue(ik1.get("ok"), ik1)
        self.assertLess(ik1["pos_error_mm"], 5e-2)
        ik2 = self.s.solve_ik_dof([0.0, 1.0], max_iter=80)
        self.assertTrue(ik2.get("ok"), ik2)
        self.assertLess(ik2["pos_error_mm"], 5e-2)
        with self.assertRaises(ValueError):
            self.s.solve_ik_dof([1.0, 2.0, 3.0])


class TestPhysicsAndRLExport(unittest.TestCase):
    """质量属性真实（CAD B-rep / 网格积分 + 密度线性缩放）与 USD 强化学习 schema。"""

    def setUp(self) -> None:
        self.s = Session.open_sample("3rrs_neck")

    def test_physics_payload_and_density_scaling(self) -> None:
        phys = self.s.physics_payload()
        self.assertEqual(len(phys["bodies"]), 8)
        self.assertGreater(phys["total_mass_kg"], 0.1)
        by_name = {b["id"].split("/")[-1]: b for b in phys["bodies"]}
        for b in phys["bodies"]:
            self.assertGreater(b["mass_kg"], 0.0)
            self.assertGreater(b["density_kg_m3"], 0.0)
            self.assertGreater(b["volume_cm3"], 0.0)
            self.assertTrue(all(x > 0 for x in b["inertia_principal_kg_m2"]))
        plat = by_name["platform"]
        self.assertIn(plat["mass_source"], ("cad_brep", "usd_mass_api", "mesh_polyhedron"))
        old_mass = plat["mass_kg"]
        old_rho = plat["density_kg_m3"]

        # 密度线性缩放：mass 与惯量都随密度线性缩放
        res = self.s.update_physics({"bodies": [{"id": plat["id"], "material": "steel", "density_kg_m3": old_rho * 2.0}]})
        p2 = {b["id"].split("/")[-1]: b for b in res["bodies"]}["platform"]
        self.assertAlmostEqual(p2["mass_kg"] / old_mass, 2.0, places=6)
        self.assertAlmostEqual(p2["inertia_principal_kg_m2"][0] / plat["inertia_principal_kg_m2"][0], 2.0, places=6)
        self.assertEqual(p2["material"], "steel")

        # 质量覆盖：mass_source 标记用户覆盖，惯量按比例缩放
        res2 = self.s.update_physics({"bodies": [{"id": plat["id"], "material": "steel", "density_kg_m3": old_rho * 2.0, "mass_kg": 0.5}]})
        p3 = {b["id"].split("/")[-1]: b for b in res2["bodies"]}["platform"]
        self.assertAlmostEqual(p3["mass_kg"], 0.5, places=6)
        self.assertEqual(p3["mass_source"], "user_override_mass")
        self.assertAlmostEqual(p3["inertia_principal_kg_m2"][0] / p2["inertia_principal_kg_m2"][0], 0.5 / p2["mass_kg"], places=6)

        # 再次仅改密度：恢复非覆盖来源并按体积重算质量
        res3 = self.s.update_physics({"bodies": [{"id": plat["id"], "material": "aluminum", "density_kg_m3": old_rho}]})
        p4 = {b["id"].split("/")[-1]: b for b in res3["bodies"]}["platform"]
        self.assertAlmostEqual(p4["mass_kg"], old_mass, places=6)
        self.assertNotEqual(p4["mass_source"], "user_override_mass")
        self.assertEqual(p4["material"], "aluminum")

        with self.assertRaises(ValueError):
            self.s.update_physics({"bodies": [{"id": plat["id"], "density_kg_m3": -1}]})

    def test_physics_config_and_usd_schema_roundtrip(self) -> None:
        res = self.s.update_physics({
            "config": {
                "static_friction": 0.8, "dynamic_friction": 0.65, "restitution": 0.05,
                "revolute_stiffness": 35, "revolute_damping": 3, "revolute_max_force": 120,
                "prismatic_stiffness": 3000, "prismatic_damping": 150, "prismatic_max_force": 600,
                "gravity": [0, 0, -9.8], "collision_approximation": "convexHull",
                "rl_fps": 120, "self_collision": False,
            },
            "bodies": [{"id": "platform", "material": "steel", "density_kg_m3": 7850}],
        })
        cfg = res["config"]
        self.assertAlmostEqual(cfg["static_friction"], 0.8)
        self.assertAlmostEqual(cfg["revolute_stiffness"], 35.0)
        self.assertEqual(cfg["static_friction"] >= 0, True)

        from pxr import Usd, UsdPhysics, UsdShade, UsdGeom, Gf

        out = os.path.join(OUTPUT_DIR, "test_physics_schema.usda")
        try:
            save_usd(self.s.mech, out, base_hint=self.s.base_id, ee_hint=self.s.ee_id, drivers_hint=self.s.drivers)
            stage = Usd.Stage.Open(out)
            self.assertIsNotNone(stage)
            root = stage.GetPrimAtPath("/World")
            self.assertTrue(root.HasAPI(UsdPhysics.ArticulationRootAPI))
            scene = stage.GetPrimAtPath("/World/PhysicsScene")
            self.assertTrue(scene.IsValid())
            self.assertAlmostEqual(scene.GetAttribute("physics:gravityMagnitude").Get(), 9.8, places=4)
            gdir = scene.GetAttribute("physics:gravityDirection").Get()
            self.assertAlmostEqual(gdir[2], -1.0, places=4)

            mat_prim = stage.GetPrimAtPath("/World/Looks/PhysicsMaterial")
            self.assertTrue(mat_prim.IsValid())
            mat = UsdShade.Material(mat_prim)
            self.assertTrue(mat_prim.HasAPI(UsdPhysics.MaterialAPI))
            self.assertAlmostEqual(UsdPhysics.MaterialAPI(mat_prim).GetStaticFrictionAttr().Get(), 0.8, places=4)
            self.assertAlmostEqual(UsdPhysics.MaterialAPI(mat_prim).GetDynamicFrictionAttr().Get(), 0.65, places=4)

            coll_mesh = None
            for p in stage.Traverse():
                if p.IsA(UsdGeom.Mesh) and p.HasAPI(UsdPhysics.CollisionAPI):
                    coll_mesh = p
                    break
            self.assertIsNotNone(coll_mesh)
            self.assertTrue(coll_mesh.HasAPI(UsdPhysics.MeshCollisionAPI))
            binding = UsdShade.MaterialBindingAPI(coll_mesh)
            bound = binding.GetDirectBinding()
            self.assertTrue(bound.GetMaterial().GetPath().pathString.startswith("/World/Looks/PhysicsMaterial"))

            # 驱动关节 DriveAPI
            drives = []
            for p in stage.Traverse():
                if p.HasAPI(UsdPhysics.DriveAPI):
                    drives.append(p)
            self.assertGreaterEqual(len(drives), 3)
            drive_prim = [p for p in drives if "R1_1" in str(p.GetPath()) or "R1" in str(p.GetName())][0]
            drv = UsdPhysics.DriveAPI(drive_prim, "angular")
            self.assertAlmostEqual(drv.GetStiffnessAttr().Get(), 35.0, places=4)
            self.assertAlmostEqual(drv.GetDampingAttr().Get(), 3.0, places=4)
            self.assertAlmostEqual(drv.GetMaxForceAttr().Get(), 120.0, places=4)

            # RL 元数据
            self.assertEqual(int(root.GetAttribute("parIK:rl:actionDim").Get()), 3)
            self.assertTrue(bool(root.GetAttribute("parIK:rl:ready").Get()))
            self.assertEqual(root.GetAttribute("parIK:rl:actionSpace").Get(), "driver_position_targets")
            self.assertEqual(len(json.loads(root.GetAttribute("parIK:rl:driverOrder").Get())), 3)
            self.assertEqual(len(json.loads(root.GetAttribute("parIK:rl:linkMassesKg").Get())), 8)
            self.assertEqual(len(json.loads(root.GetAttribute("parIK:rl:jointOrder").Get())), 6)

            # 读回：质量参数、物理配置、平台/驱动
            from par_ik.usd_io import load_usd

            mech2 = load_usd(out)
            s2 = Session.open_usd(out)
            phys2 = s2.physics_payload()
            self.assertAlmostEqual(phys2["total_mass_kg"], self.s.physics_payload()["total_mass_kg"], places=5)
            p_plat = {b["id"].split("/")[-1]: b for b in phys2["bodies"]}["platform"]
            self.assertAlmostEqual(p_plat["density_kg_m3"], 7850.0, places=1)
            self.assertGreater(p_plat["volume_cm3"], 0.0)
            self.assertAlmostEqual(s2._physics_config()["static_friction"], 0.8, places=4)
            self.assertAlmostEqual(s2._physics_config()["rl_fps"], 120.0, places=4)
            self.assertEqual(len(s2.drivers), 3)
            self.assertEqual(s2.base_id, self.s.base_id)
            self.assertEqual(s2.ee_id, self.s.ee_id)
            self.assertFalse(any("WorldFix_" in j.id for j in mech2.joints))
        finally:
            if os.path.exists(out):
                os.remove(out)


class TestURDFWorkflowAndWizardEdits(unittest.TestCase):
    """URDF 导入、运动副编辑（限位/类型/原子回滚）、逐刚体碰撞与 USD 往返。"""

    def test_urdf_fivebar_load_and_metadata(self) -> None:
        from par_ik.session import SAMPLE_CATALOG

        self.assertIn("fivebar_urdf", {x["id"] for x in SAMPLE_CATALOG})
        s = Session.open_sample("fivebar_urdf")
        self.assertEqual(s.stage, "ready")
        self.assertEqual(s.base_id, "base_link")
        self.assertEqual(s.ee_id, "platform")
        self.assertEqual(s.drivers, [])

        env = s.envelope(include_mesh=False)
        a = env["analysis"]
        g = a["graph"]
        self.assertEqual(g["n_bodies"], 6)
        self.assertEqual(g["n_joints"], 6)
        p = a["platform"]
        self.assertEqual(p["dof_screw"], 2)
        self.assertEqual(p["dof_numeric"], 2)
        self.assertTrue(p["match_numeric"])
        self.assertIn("1R1T", p["type"])
        self.assertEqual([c["id"] for c in p["dof_controls"]], ["R1", "T1"])
        self.assertEqual([c["unit"] for c in p["dof_controls"]], ["deg", "mm"])
        ee = env["session"]["ee_pos_mm"]
        for got, exp in zip(ee, [13.8128, 141.8236, 0.0]):
            self.assertAlmostEqual(got, exp, delta=0.02)

        # 闭环关节告警保留，且所有 link 的质量来自 URDF <inertial>
        self.assertTrue(any("R_base_l4" in w and "闭环" in w for w in env["session"]["warnings"]))
        phys = env["session"]["physics"]
        self.assertEqual(len(phys["bodies"]), 6)
        self.assertEqual({b["id"] for b in phys["bodies"]}, {"base_link", "l1", "l2", "l3", "l4", "platform"})
        for b in phys["bodies"]:
            self.assertEqual(b["mass_source"], "urdf_inertial")
            self.assertFalse(b["mass_estimated"])
            self.assertGreater(b["mass_kg"], 0.0)
            self.assertGreater(b["density_kg_m3"], 0.0)
        self.assertAlmostEqual(phys["total_mass_kg"], 1.28, delta=1e-6)

        # 未设置驱动时欠驱动诊断明确；设置两条支链驱动后完备
        diag0 = env["session"]["diagnostics"]
        self.assertEqual(diag0["dof_screw"], 2)
        self.assertFalse(diag0["driver_match"])
        self.assertTrue(any("欠驱动" in x for x in diag0["issues"]))
        s.set_configuration(drivers=["R_base_l1", "R_base_l4"])
        env1 = s.envelope(include_mesh=False)
        diag1 = env1["session"]["diagnostics"]
        self.assertEqual(diag1["drivers_count"], 2)
        self.assertTrue(diag1["driver_match"])
        self.assertEqual(diag1["issues"], [])
        self.assertEqual(len(env1["analysis"]["platform"]["dof_controls"]), 2)

    def test_joint_edit_limit_type_and_atomic_rollback(self) -> None:
        s = Session.open_sample("fivebar_urdf")
        s.set_configuration(drivers=["R_base_l1", "R_base_l4"])

        # 批量编辑中途失败必须整体回滚，不留下半修改状态
        with self.assertRaises(ValueError):
            s.update_joints({"joints": [
                {"id": "R_l1_l2", "upper": 90.0},
                {"id": "does_not_exist", "type": "fixed"},
            ]})
        j0 = s.mech.joint_by_id("R_l1_l2")
        self.assertAlmostEqual(j0.upper, 2.8, places=6)
        self.assertEqual(s.drivers, ["R_base_l1", "R_base_l4"])

        # 修改转动副限位：API 使用显示单位 deg，状态内部为 SI rad
        res = s.update_joints({"joints": [{"id": "R_l1_l2", "upper": 120.0}]})
        self.assertEqual(res.get("joints_updated"), 1)
        j = next(x for x in res["session"]["joints"] if x["id"] == "R_l1_l2")
        self.assertAlmostEqual(j["upper"], math.radians(120.0), places=7)
        self.assertAlmostEqual(j["lower"], -2.8, places=7)
        self.assertEqual(j["parent_name"], "l1")
        self.assertEqual(j["child_name"], "l2")
        self.assertEqual(j["type"], "revolute")
        for got, exp in zip(j["anchor_mm"], [-30.417, 63.441, 0.0]):
            self.assertAlmostEqual(got, exp, delta=0.02)
        for got, exp in zip(j["axis_world"], [0.0, 0.0, 1.0]):
            self.assertAlmostEqual(got, exp, delta=1e-4)
        p = res["analysis"]["platform"]
        self.assertEqual(p["dof_screw"], 2)
        self.assertIn("1R1T", p["type"])

        # 非法限位（下限 > 上限）与零轴向必须报错且不破坏原机构
        with self.assertRaises(ValueError):
            s.update_joints({"joints": [{"id": "R_l1_l2", "lower": 130.0, "upper": 120.0}]})
        with self.assertRaises(ValueError):
            s.update_joints({"joints": [{"id": "R_base_l1", "axis": [0.0, 0.0, 0.0]}]})
        self.assertAlmostEqual(math.degrees(s.mech.joint_by_id("R_l1_l2").upper), 120.0, places=5)

        # 把驱动关节改为固定副：自由度降为 1R，驱动列表自动剔除不再是 1-DOF 的关节
        res2 = s.update_joints({"joints": [{"id": "R_base_l1", "type": "fixed"}]})
        self.assertEqual(res2.get("joints_updated"), 1)
        self.assertEqual(s.drivers, ["R_base_l4"])
        p2 = res2["analysis"]["platform"]
        self.assertEqual(p2["dof_screw"], 1)
        self.assertIn("1R", p2["type"])
        jf = next(x for x in res2["session"]["joints"] if x["id"] == "R_base_l1")
        self.assertEqual(jf["type"], "fixed")
        self.assertIsNone(jf["lower"])
        self.assertIsNone(jf["upper"])

    def test_joint_delete_via_update_joints(self) -> None:
        s = Session.open_sample("fivebar_urdf")
        s.set_configuration(drivers=["R_base_l1", "R_base_l4"])
        # 删除不存在的 id 必须报错，不改变原机构
        with self.assertRaises(ValueError):
            s.update_joints({"joints": [], "deleted_ids": ["no_such_joint"]})
        self.assertEqual(len(s.mech.joints), 6)
        self.assertEqual(s.drivers, ["R_base_l1", "R_base_l4"])

        res = s.update_joints({"joints": [], "deleted_ids": ["R_l1_l2"]})
        self.assertEqual(res.get("joints_deleted"), 1)
        ids = [j["id"] for j in res["session"]["joints"]]
        self.assertNotIn("R_l1_l2", ids)
        self.assertEqual(len(ids), 5)

        # 删除驱动关节：驱动列表自动剔除该关节
        res2 = s.update_joints({"joints": [], "deleted_ids": ["R_base_l1"]})
        self.assertEqual(res2.get("joints_deleted"), 1)
        self.assertNotIn("R_base_l1", [j["id"] for j in res2["session"]["joints"]])
        self.assertNotIn("R_base_l1", s.drivers)

        # 不允许删除全部运动副，且失败前后状态不变
        remaining = [j.id for j in s.mech.joints]
        with self.assertRaises(ValueError):
            s.update_joints({"joints": [], "deleted_ids": remaining})
        self.assertEqual(len(s.mech.joints), len(remaining))

    def test_collision_config_and_usd_roundtrip(self) -> None:
        s = Session.open_sample("fivebar_urdf")
        s.set_configuration(drivers=["R_base_l1", "R_base_l4"])
        mass0 = s.physics_payload()["total_mass_kg"]

        # 只提交碰撞字段：质量/密度不重算，逐刚体开关与近似覆盖 + 全局配置生效
        res = s.update_physics({
            "bodies": [
                {"id": "l2", "collision_enabled": False},
                {"id": "l1", "collision_approximation": "boundingCube"},
            ],
            "config": {"collision_approximation": "convexHull", "self_collision": True},
        })
        self.assertEqual(res["updated"], 2)
        self.assertAlmostEqual(res["total_mass_kg"], mass0, places=9)
        by = {b["id"]: b for b in res["bodies"]}
        self.assertFalse(by["l2"]["collision_enabled"])
        self.assertEqual(by["l2"]["collision_approximation"], "")
        self.assertTrue(by["l1"]["collision_enabled"])
        self.assertEqual(by["l1"]["collision_approximation"], "boundingCube")
        self.assertTrue(by["l3"]["collision_enabled"])
        self.assertEqual(by["l3"]["collision_approximation"], "")
        self.assertEqual(res["usd_physics"]["collision_approximation"], "convexHull")
        self.assertTrue(res["usd_physics"]["self_collision"])
        self.assertEqual(res["usd_physics"]["collision_enabled_bodies"], 5)
        self.assertEqual(res["config"]["collision_approximation"], "convexHull")
        self.assertTrue(res["config"]["self_collision"])

        with self.assertRaises(ValueError):
            s.update_physics({"bodies": [{"id": "l1", "collision_approximation": "bogus"}]})
        with self.assertRaises(ValueError):
            s.update_physics({"config": {"collision_approximation": "bogus"}})

        from pxr import Usd, UsdGeom, UsdPhysics

        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "fivebar_collision.usda")
            save_usd(s.mech, out, base_hint=s.base_id, ee_hint=s.ee_id, drivers_hint=s.drivers)

            stage = Usd.Stage.Open(out)
            self.assertIsNotNone(stage)
            mesh_paths = {str(p.GetPath()): p for p in stage.Traverse() if p.IsA(UsdGeom.Mesh)}
            p_l1 = mesh_paths["/World/Bodies/l1/mesh"]
            p_l2 = mesh_paths["/World/Bodies/l2/mesh"]
            p_l3 = mesh_paths["/World/Bodies/l3/mesh"]
            self.assertEqual(UsdPhysics.MeshCollisionAPI(p_l1).GetApproximationAttr().Get(), "boundingCube")
            self.assertEqual(str(p_l1.GetAttribute("parIK:collisionApproxOverride").Get()), "boundingCube")
            self.assertFalse(bool(UsdPhysics.CollisionAPI(p_l2).GetCollisionEnabledAttr().Get()))
            self.assertEqual(UsdPhysics.MeshCollisionAPI(p_l2).GetApproximationAttr().Get(), "convexHull")
            self.assertTrue(bool(UsdPhysics.CollisionAPI(p_l3).GetCollisionEnabledAttr().Get()))
            self.assertEqual(UsdPhysics.MeshCollisionAPI(p_l3).GetApproximationAttr().Get(), "convexHull")
            ov3 = p_l3.GetAttribute("parIK:collisionApproxOverride")
            self.assertTrue((not ov3) or (not ov3.HasAuthoredValue()) or ov3.Get() in (None, ""))

            # 重读 USD：逐刚体碰撞元数据与全局物理配置均保留
            m2 = load_usd(out)
            self.assertEqual(m2.meta["physics"]["collision_approximation"], "convexHull")
            self.assertTrue(bool(m2.meta["physics"]["self_collision"]))
            b2 = {b.id.split("/")[-1]: b for b in m2.bodies.values() if not b.is_world}
            self.assertFalse(b2["l2"].meta["collision_enabled"])
            self.assertEqual(b2["l2"].meta["collision_approximation"], "")
            self.assertTrue(b2["l1"].meta["collision_enabled"])
            self.assertEqual(b2["l1"].meta["collision_approximation"], "boundingCube")
            self.assertEqual(b2["l3"].meta["collision_approximation"], "")

            s2 = Session.open_usd(out)
            self.assertEqual(s2.stage, "ready")
            self.assertEqual(len(s2.drivers), 2)
            p2 = s2.envelope(include_mesh=False)["analysis"]["platform"]
            self.assertEqual(p2["dof_screw"], 2)
            self.assertIn("1R1T", p2["type"])
            phys2 = s2.physics_payload()
            b2p = {b["id"].split("/")[-1]: b for b in phys2["bodies"]}
            self.assertFalse(b2p["l2"]["collision_enabled"])
            self.assertEqual(b2p["l1"]["collision_approximation"], "boundingCube")
            self.assertEqual(phys2["usd_physics"]["collision_enabled_bodies"], 5)
            self.assertEqual(phys2["config"]["collision_approximation"], "convexHull")


class TestAnimation(unittest.TestCase):
    """初始位姿 → 目标位姿 + 平均速度 + 插补 → 帧序列动画。"""

    def test_fivebar_joint_animation(self) -> None:
        s = Session.open_sample("fivebar_2dof")
        q0 = s.q.copy()
        fk = s.solve_fk([4.0, 0.0])
        self.assertEqual(fk["status"], "ok")
        q1 = s.q.copy()
        plan = s.plan_animation(q_start=q0, q_target=q1, speed_mm_s=5.0, fps=30, mode="joint")
        self.assertEqual(plan["mode"], "joint")
        self.assertGreaterEqual(plan["frame_count"], 2)
        self.assertGreater(plan["duration_s"], 0.1)
        self.assertGreater(plan["path_length_mm"], 0.05)
        self.assertGreater(plan["avg_speed_mm_s"], 0.1)
        self.assertLess(plan["max_closure_pos_mm"], 1e-3)
        self.assertEqual(plan["frames"][0]["index"], 0)
        self.assertEqual(plan["frames"][-1]["index"], plan["frame_count"] - 1)
        self.assertAlmostEqual(plan["frames"][0]["t"], 0.0)
        self.assertAlmostEqual(plan["frames"][-1]["t"], plan["duration_s"], places=6)
        for fr in plan["frames"]:
            self.assertIn("body_poses", fr)
            self.assertIn("joint_frames", fr)
            self.assertIn("driver_values", fr)
            self.assertIn("closure", fr)
            self.assertLess(fr["closure"]["pos_max_mm"], 1e-3)
            self.assertEqual(len(fr["q"]), s.model.nq)
        self.assertEqual(len(plan["driver_speed"]), 2)
        self.assertTrue(all("avg_speed" in d for d in plan["driver_speed"]))

    def test_speed_scales_duration_and_cartesian_3rrs(self) -> None:
        s = Session.open_sample("3rrs_neck")
        q0 = s.q.copy()
        ik = s.solve_ik_dof([0.0, 0.0, 5.0], max_iter=80)
        self.assertTrue(ik.get("ok"), ik)
        q1 = s.q.copy()
        p_slow = s.plan_animation(q_start=q0, q_target=q1, speed_mm_s=5.0, fps=30, mode="cartesian")
        p_fast = s.plan_animation(q_start=q0, q_target=q1, speed_mm_s=10.0, fps=30, mode="cartesian")
        self.assertEqual(p_slow["mode"], "cartesian")
        self.assertAlmostEqual(p_slow["path_length_mm"], 5.0, delta=0.02)
        self.assertAlmostEqual(p_slow["duration_s"], p_fast["duration_s"] * 2.0, delta=0.02)
        self.assertAlmostEqual(p_slow["avg_speed_mm_s"], 5.0, delta=0.05)
        self.assertAlmostEqual(p_fast["avg_speed_mm_s"], 10.0, delta=0.1)
        self.assertGreater(p_slow["frame_count"], p_fast["frame_count"])
        self.assertLess(p_slow["max_closure_pos_mm"], 1e-2)
        # 起终点 EE 位置差约 5 mm（+z）
        dz = p_slow["target"]["ee_pos_mm"][2] - p_slow["start"]["ee_pos_mm"][2]
        self.assertAlmostEqual(dz, 5.0, delta=0.05)

        # 时长覆盖
        p_manual = s.plan_animation(q_start=q0, q_target=q1, speed_mm_s=5.0, fps=20, mode="joint", duration_s=1.5)
        self.assertAlmostEqual(p_manual["duration_s"], 1.5, places=6)
        self.assertAlmostEqual(p_manual["fps"], 20.0, delta=0.1)

        with self.assertRaises(ValueError):
            s.plan_animation(q_start=q0, q_target=q0, speed_mm_s=5.0)
        with self.assertRaises(ValueError):
            s.plan_animation(q_start=q0, q_target=q1, speed_mm_s=0.0)


class TestLiveConstraintRankCheck(unittest.TestCase):
    """逐位形螺旋约束降秩（欠约束）实时检测。"""

    def test_normal_samples_report_full_rank_and_payload(self) -> None:
        for sid, exp_rank, exp_dof in (("3rrs_neck", 3, 3), ("fivebar_2dof", 4, 2), ("fourbar_rrrr", 5, 1)):
            s = Session.open_sample(sid)
            chk = s.check_screw_rank()
            self.assertTrue(chk["ok"], chk)
            self.assertEqual(chk["status"], "ok")
            self.assertFalse(chk["under_constrained"])
            self.assertEqual(chk["current"]["constraint_rank"], exp_rank)
            self.assertEqual(chk["current"]["dof_screw"], exp_dof)
            self.assertEqual(chk["baseline"]["constraint_rank"], exp_rank)
            # 完整 envelope 与轻量 lite 响应都必须带 constraint_check
            full = s.envelope(include_mesh=False)
            self.assertIn("constraint_check", full["session"])
            self.assertTrue(full["session"]["constraint_check"]["ok"])
            lite = s.kinematics_envelope(include_analysis=False)
            self.assertIn("constraint_check", lite["session"])
            self.assertTrue(lite["session"]["constraint_check"]["ok"])

    def test_constraint_rank_drop_reports_under_constrained_in_fk_ik_lite(self) -> None:
        s = Session.open_sample("3rrs_neck")
        # 把名义约束秩抬高 1 来构造“当前位形相对名义降秩”的等价场景：
        # 名义 4 个独立约束(F=2) → 当前位形只有 3 个独立约束(F=3)，多出 1 个瞬时自由度。
        s._screw_baseline["constraint_rank"] += 1
        s._screw_baseline["dof_screw"] -= 1
        s._constraint_cache = None
        chk = s.check_screw_rank()
        self.assertFalse(chk["ok"])
        self.assertEqual(chk["status"], "under_constrained")
        self.assertTrue(chk["under_constrained"])
        self.assertIn("欠约束", chk["message"])
        self.assertIn("rank(W)", chk["message"])
        self.assertEqual([i["code"] for i in chk["issues"]], ["constraint_rank_drop"])
        self.assertEqual(chk["issues"][0]["extra_dof"], 1)

        fk = s.solve_fk([0.1, 0.1, 0.1], max_iter=100)
        self.assertFalse(fk["ok"])
        self.assertEqual(fk["status"], "under_constrained")
        self.assertTrue(fk["constraint_error"])
        self.assertTrue(fk["under_constrained"])
        self.assertIn("欠约束", fk["message"])
        self.assertLess(fk["closure_pos_max_mm"], 1e-3)

        lite = s.kinematics_envelope(include_analysis=False)
        self.assertEqual(lite["session"]["constraint_check"]["status"], "under_constrained")
        self.assertEqual(lite["fk"]["status"], "under_constrained")

        q_before = s.q.copy()
        ik = s.solve_ik_dof([0.2, 0.0, 0.0], max_iter=60)
        self.assertFalse(ik["ok"])
        self.assertEqual(ik["status"], "under_constrained")
        self.assertIn("欠约束", ik["message"])
        self.assertTrue(np.allclose(s.q, q_before))

    def test_closure_jacobian_rank_drop_reports_under_constrained(self) -> None:
        s = Session.open_sample("fivebar_2dof")
        s._screw_baseline["closure_rank"] += 1
        s._screw_baseline["graph_dof"] = max(0, int(s._screw_baseline.get("graph_dof", 2)) - 1)
        s._constraint_cache = None
        fk = s.solve_fk([4.0, 0.0], max_iter=100)
        self.assertEqual(fk["status"], "under_constrained")
        self.assertFalse(fk["ok"])
        self.assertTrue(fk["constraint_error"])
        codes = [i["code"] for i in fk["constraint"]["issues"]]
        self.assertEqual(codes, ["closure_rank_drop"])
        self.assertIn("欠约束", fk["message"])
        self.assertIn("J_closure", fk["message"])

    def test_driver_singular_is_warning_not_blocking(self) -> None:
        s = Session.open_sample("3rrs_neck")
        # 模拟当前位形驱动雅可比相对名义降秩 1；平台螺旋约束仍满秩 → 只给 warning，不阻断求解
        s._screw_baseline["driver_rank"] += 1
        s._constraint_cache = None
        fk = s.solve_fk([0.1, 0.1, 0.1], max_iter=100)
        self.assertTrue(fk["ok"], fk)
        self.assertEqual(fk["status"], "ok")
        chk = s.check_screw_rank()
        self.assertTrue(chk["ok"])
        self.assertFalse(chk["under_constrained"])
        self.assertTrue(chk["driver_singular"])
        self.assertEqual(chk["warnings"][0]["code"], "driver_rank_drop")
        self.assertNotIn("driver_rank_drop", [i["code"] for i in chk["issues"]])

    def test_animation_aborts_when_trajectory_enters_rank_drop(self) -> None:
        s = Session.open_sample("3rrs_neck")
        q0 = s.q.copy()
        fk = s.solve_fk([0.5, 0.5, 0.5], max_iter=120)
        self.assertEqual(fk["status"], "ok")
        q1 = s.q.copy()
        s._screw_baseline["constraint_rank"] += 1
        s._screw_baseline["dof_screw"] -= 1
        s._constraint_cache = None
        with self.assertRaises(ValueError) as cm:
            s.plan_animation(q_start=q0, q_target=q1, speed_mm_s=5.0, fps=30, mode="joint")
        msg = str(cm.exception)
        self.assertIn("欠约束", msg)
        self.assertIn("动画轨迹", msg)


class TestClosedChainUsdExport(unittest.TestCase):
    """闭链导出兼容 SimReady / MuJoCo：树内边先写、闭合边后写，闭合转动副经校验后按球副点闭合导出。"""

    def _export_sample(self, sample_id: str):
        s = Session.open_sample(sample_id)
        fd, out = tempfile.mkstemp(suffix=".usda", prefix=f"parik_{sample_id}_")
        os.close(fd)
        try:
            save_usd(s.mech, out, base_hint=s.base_id, ee_hint=s.ee_id, drivers_hint=s.drivers)
            return s, out
        except Exception:
            if os.path.exists(out):
                os.remove(out)
            raise

    @staticmethod
    def _simready_tree_closures(path: str) -> tuple[list[str], list[str], object]:
        """按 SimReady 的规则（/World/Joints 子节点书写顺序 + 并查集）划分树内/树外关节。"""
        from pxr import Usd

        stage = Usd.Stage.Open(path)
        joints_root = stage.GetPrimAtPath("/World/Joints")
        parent: dict[str, str] = {}

        def find(x: str) -> str:
            parent.setdefault(x, x)
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        tree: list[str] = []
        closures: list[str] = []
        for prim in joints_root.GetChildren():
            b0 = prim.GetRelationship("physics:body0")
            b1 = prim.GetRelationship("physics:body1")
            t0 = b0.GetTargets() if b0 else []
            t1 = b1.GetTargets() if b1 else []
            n0 = str(t0[0]) if t0 else "__world__"
            n1 = str(t1[0]) if t1 else "__world__"
            r0, r1 = find(n0), find(n1)
            if r0 == r1:
                closures.append(str(prim.GetPath()))
            else:
                parent[r0] = r1
                tree.append(str(prim.GetPath()))
        return tree, closures, stage

    @staticmethod
    def _twist_projection(session: Session) -> np.ndarray:
        env = session.envelope(include_mesh=False)
        rows = []
        for it in (env["analysis"]["platform"].get("allowed_twist_basis") or []):
            rows.append([float(x) for x in it["omega"]] + [float(x) for x in it["velocity"]])
        B = np.asarray(rows, dtype=float).T
        if B.size == 0:
            return np.zeros((6, 0))
        U, S, _ = np.linalg.svd(B, full_matrices=False)
        keep = S > max(1e-9, float(S.max()) * 1e-8)
        return U[:, keep]

    def test_fourbar_closure_becomes_spherical_point_constraint(self) -> None:
        from pxr import UsdPhysics

        s, out = self._export_sample("fourbar_rrrr")
        try:
            tree, closures, stage = self._simready_tree_closures(out)
            self.assertEqual(len(closures), 1)
            closure_prim = stage.GetPrimAtPath(closures[0])
            # 关键：闭合边必须是球副，不能留给 SimReady 一个树外 PhysicsRevoluteJoint
            self.assertEqual(closure_prim.GetTypeName(), "PhysicsSphericalJoint")
            self.assertEqual(str(closure_prim.GetName()), "R_rocker_base")
            self.assertTrue(bool(closure_prim.GetAttribute("parIK:closurePoint").Get()))
            self.assertEqual(closure_prim.GetAttribute("parIK:originalType").Get(), "revolute")
            self.assertFalse(closure_prim.GetAttribute("physics:axis").HasAuthoredValue())
            self.assertFalse(closure_prim.GetAttribute("physics:lowerLimit").HasAuthoredValue())
            self.assertFalse(closure_prim.HasAPI(UsdPhysics.DriveAPI))
            # 树内运动副都写在闭合边之前（自动世界锚定固定副可排在其后，不影响并查集树结构）
            joint_paths = [str(p.GetPath()) for p in stage.GetPrimAtPath("/World/Joints").GetChildren()]
            moving_tree = [t for t in tree if not t.split("/")[-1].startswith("WorldFix_")]
            self.assertLess(max(joint_paths.index(t) for t in moving_tree), joint_paths.index(closures[0]))
            # 闭合转动副不再进入 RL 关节顺序/限位；驱动仍在
            root = stage.GetPrimAtPath("/World")
            order = json.loads(root.GetAttribute("parIK:rl:jointOrder").Get())
            self.assertEqual(len(order), 3)
            self.assertFalse(any(x.endswith("/R_rocker_base") for x in order))
            recs = json.loads(root.GetAttribute("parIK:closureJoints").Get())
            self.assertEqual(len(recs), 1)
            self.assertTrue(recs[0]["converted"])
            self.assertEqual(recs[0]["exported_type"], "spherical")
            # 重新读回：驱动保留，自由度/约束秩/允许 Twist 子空间不变
            s2 = Session.open_usd(out)
            self.assertEqual(s2.drivers, s.drivers)
            p0 = s.envelope(include_mesh=False)["analysis"]["platform"]
            p1 = s2.envelope(include_mesh=False)["analysis"]["platform"]
            self.assertEqual(p1["dof_screw"], p0["dof_screw"])
            self.assertEqual(p1["constraint_rank"], p0["constraint_rank"])
            Q0, Q1 = self._twist_projection(s), self._twist_projection(s2)
            self.assertEqual(Q0.shape, Q1.shape)
            self.assertLess(float(np.linalg.norm(Q0 @ Q0.T - Q1 @ Q1.T)), 1e-6)
        finally:
            if os.path.exists(out):
                os.remove(out)

    def test_fivebar_closure_picks_passive_joint_not_driver(self) -> None:
        from pxr import UsdPhysics

        s, out = self._export_sample("fivebar_2dof")
        try:
            tree, closures, stage = self._simready_tree_closures(out)
            self.assertEqual(len(closures), 1)
            closure_prim = stage.GetPrimAtPath(closures[0])
            self.assertEqual(closure_prim.GetTypeName(), "PhysicsSphericalJoint")
            # 五杆原顺序树外是驱动副 R_base_l4；必须改选被动副 R_l3_l4 闭合，不能丢驱动
            self.assertEqual(str(closure_prim.GetName()), "R_l3_l4")
            self.assertTrue(bool(closure_prim.GetAttribute("parIK:closurePoint").Get()))
            # 两个驱动仍是带 DriveAPI 的转动副
            for name in ("R_base_l1", "R_base_l4"):
                p = stage.GetPrimAtPath(f"/World/Joints/{name}")
                self.assertEqual(p.GetTypeName(), "PhysicsRevoluteJoint")
                self.assertTrue(bool(p.GetAttribute("parIK:isDriver").Get()))
                self.assertTrue(p.HasAPI(UsdPhysics.DriveAPI))
            root = stage.GetPrimAtPath("/World")
            order = json.loads(root.GetAttribute("parIK:rl:jointOrder").Get())
            self.assertEqual(len(order), 4)
            self.assertFalse(any(x.endswith("/R_l3_l4") for x in order))
            s2 = Session.open_usd(out)
            self.assertEqual(s2.drivers, s.drivers)
            p0 = s.envelope(include_mesh=False)["analysis"]["platform"]
            p1 = s2.envelope(include_mesh=False)["analysis"]["platform"]
            self.assertEqual(p1["dof_screw"], p0["dof_screw"])
            self.assertEqual(p1["constraint_rank"], p0["constraint_rank"])
            self.assertTrue(p1["match_numeric"])
            Q0, Q1 = self._twist_projection(s), self._twist_projection(s2)
            self.assertLess(float(np.linalg.norm(Q0 @ Q0.T - Q1 @ Q1.T)), 1e-6)
        finally:
            if os.path.exists(out):
                os.remove(out)

    def test_3rrs_and_stewart_closure_joints_stay_spherical(self) -> None:
        for sample_id, n_closure in (("3rrs_neck", 2), ("stewart_6sps", 5)):
            s, out = self._export_sample(sample_id)
            try:
                tree, closures, stage = self._simready_tree_closures(out)
                self.assertEqual(len(closures), n_closure, sample_id)
                for cp in closures:
                    prim = stage.GetPrimAtPath(cp)
                    self.assertEqual(prim.GetTypeName(), "PhysicsSphericalJoint")
                    self.assertFalse(prim.HasAttribute("parIK:closurePoint"))
                recs = json.loads(stage.GetPrimAtPath("/World").GetAttribute("parIK:closureJoints").Get())
                self.assertEqual(len(recs), n_closure)
                self.assertTrue(all((not r["converted"]) and r["original_type"] == "spherical" for r in recs))
                self.assertTrue(all(r["point_closure"] for r in recs))
            finally:
                if os.path.exists(out):
                    os.remove(out)


class TestInverseDynamics(unittest.TestCase):
    """逆动力学（六维外载 + 给定平台速度/加速度 → 驱动关节力矩）的物理自洽性测试。"""

    def setUp(self) -> None:
        self.s = Session.open_sample("3rrs_neck")
        self.m = self.s.model
        self.q = np.asarray(self.s.q, dtype=float)
        self.dj = self.m.driver_jacobian(self.q, self.s.drivers)
        self.poses, self.Jb = self.m.body_jacobians(self.q)

    def _kinetic(self, qq: np.ndarray, qd: np.ndarray) -> float:
        from par_ik.dynamics import body_inertial_props
        poses, Jb = self.m.body_jacobians(qq)
        T = 0.0
        for bid in self.m.active_bodies:
            pr = body_inertial_props(self.m, bid)
            Rb = poses[bid][:3, :3]
            c = Rb @ pr["com_m"] + poses[bid][:3, 3]
            Ic = Rb @ pr["inertia_kg_m2"] @ Rb.T
            Vb = Jb[bid] @ qd
            om, vO = Vb[:3], Vb[3:]
            vc = vO + np.cross(om, c)
            T += 0.5 * pr["mass_kg"] * float(vc @ vc) + 0.5 * float(om @ (Ic @ om))
        return T

    def _potential(self, qq: np.ndarray) -> float:
        from par_ik.dynamics import body_inertial_props
        poses = self.m.forward(qq)
        g = np.array([0.0, 0.0, -9.81])
        U = 0.0
        for bid in self.m.active_bodies:
            pr = body_inertial_props(self.m, bid)
            c = poses[bid][:3, :3] @ pr["com_m"] + poses[bid][:3, 3]
            U += -pr["mass_kg"] * float(g @ c)
        return U

    def test_static_gravity_hold_and_symmetry(self) -> None:
        res = self.s.run_inverse_dynamics({})
        self.assertTrue(res["ok"])
        self.assertEqual(len(res["drivers"]), 3)
        self.assertTrue(res["checks"]["power_balance_ok"])
        self.assertLess(res["checks"]["G_consistency"], 1e-10)
        self.assertLess(res["checks"]["closure_accel_residual"], 1e-10)
        # 静止保持：惯性项为 0，只剩重力项，且三条对称支链一致
        for v in res["tau_inertia"]:
            self.assertAlmostEqual(v, 0.0, delta=1e-12)
        self.assertGreater(res["tau_gravity"][0], 0.0)
        self.assertLess(max(res["tau_gravity"]) - min(res["tau_gravity"]), 1e-6)
        # 重力项 = 位形势能沿约束流形（被动坐标随动）的导数：τ_g = Qᵀ∇U
        # 用增量路径 U(q ⊕ h·Q e_k) 做中心差分验证
        from par_ik.screw import motion_trend
        h = 1e-6
        mt = motion_trend(self.m, self.q, self.s.drivers, driver_rates=[1.0, 0.0, 0.0])
        qd = np.asarray(mt["qdot"], dtype=float)
        dU = (self._potential(self.m.increment(self.q, h * qd)) - self._potential(self.m.increment(self.q, -h * qd))) / (2 * h)
        self.assertAlmostEqual(dU, res["tau_gravity"][0], delta=1e-6)

    def test_six_axis_wrench_duality(self) -> None:
        # 零速度零加速度下：τ_ext = −Gᵀ W_O。逐轴施加单位六维力，检查与 G 的列空间正交性 / 线性可加性
        W = np.array([0.02, -0.01, 0.015, 3.0, -2.0, 5.0])
        res = self.s.run_inverse_dynamics({"wrench": W.tolist(), "include_gravity": False})
        pP = self.poses[self.m.ee_id][:3, 3]
        nO = W[:3] + np.cross(pP, W[3:])
        expected = -(self.dj["G"].T @ np.concatenate([nO, W[3:]]))
        self.assertTrue(np.allclose(res["tau_total"], expected, atol=1e-12))
        self.assertLess(res["accel"]["residual_norm"], 1e-12)
        self.assertLess(res["twist"]["residual_norm"], 1e-12)
        # 施加力 + 反向力矩、再叠加：总外载项线性
        res2 = self.s.run_inverse_dynamics({"wrench": (-2 * W).tolist(), "include_gravity": False})
        self.assertTrue(np.allclose(res2["tau_total"], -2 * expected, atol=1e-12))
        # 沿驱动虚位移方向施加与 G 列正交的“不可做功力”不产生广义力
        lam = self.dj["G"].T @ np.concatenate([nO, W[3:]])
        self.assertTrue(np.allclose(res["tau_external"], -lam, atol=1e-12))

    def test_achievable_twist_and_acceleration_roundtrip(self) -> None:
        G = self.dj["G"]
        pP = self.poses[self.m.ee_id][:3, 3]
        rates = np.array([0.4, -0.25, 0.3])
        V = G @ rates
        w, vO = V[:3], V[3:]
        vP = vO + np.cross(w, pP)
        # 零速度下给定纯加速度（零速度时 a_P = v̇_O + α×p_P）：A = G a_r
        a_r = np.array([2.0, -1.0, 0.5])
        A = G @ a_r
        al, vOdot = A[:3], A[3:]
        res0 = self.s.run_inverse_dynamics({"alpha": al.tolist(), "acc_P": (vOdot + np.cross(al, pP)).tolist(), "include_gravity": False})
        self.assertTrue(np.allclose(res0["driver_accels"], a_r, atol=1e-9))
        self.assertLess(res0["accel"]["residual_norm"], 1e-12)
        self.assertLess(res0["checks"]["closure_accel_residual"], 1e-10)
        # τ_inertia = M̃ a_r（M̃ = Σ (Jb Q)ᵀ M_b (Jb Q)，空间惯量矩阵）
        from par_ik.dynamics import body_inertial_props
        Q = self.dj["qdot_basis"]
        Mt = np.zeros((3, 3))
        for bid in self.m.active_bodies:
            pr = body_inertial_props(self.m, bid)
            Tb = self.poses[bid]
            c = Tb[:3, :3] @ pr["com_m"] + Tb[:3, 3]
            Ic = Tb[:3, :3] @ pr["inertia_kg_m2"] @ Tb[:3, :3].T
            mm = pr["mass_kg"]
            C = np.array([[0, -c[2], c[1]], [c[2], 0, -c[0]], [-c[1], c[0], 0]])
            M6 = np.zeros((6, 6))
            M6[:3, :3] = Ic + mm * (float(c @ c) * np.eye(3) - np.outer(c, c))
            M6[:3, 3:] = mm * C
            M6[3:, :3] = -mm * C
            M6[3:, 3:] = mm * np.eye(3)
            JQ = self.Jb[bid] @ Q
            Mt += JQ.T @ M6 @ JQ
        self.assertTrue(np.allclose(res0["tau_inertia"], Mt @ a_r, atol=1e-14))
        # 给定可达速度：驱动速率 = G⁺V 精确还原，残差 ~0
        res1 = self.s.run_inverse_dynamics({"omega": w.tolist(), "vel_P": vP.tolist()})
        self.assertTrue(np.allclose(res1["driver_rates"], rates, atol=1e-8))
        self.assertLess(res1["twist"]["residual_norm"], 1e-12)
        # 不可达速度（纯 z 轴自转不在 3-RRS 允许空间）：给出残差告警而不报错
        res2 = self.s.run_inverse_dynamics({"omega": [0.0, 0.0, 0.5]})
        self.assertGreater(res2["twist"]["residual_norm"], 0.1)
        self.assertTrue(any("不可达" in w or "允许" in w for w in res2["warnings"]))

    def test_energy_power_identities(self) -> None:
        rates = np.array([0.5, -0.2, 0.3])
        qd = self.dj["qdot_basis"] @ rates
        h = 1e-6
        # 1) 重力功率：−P_grav = dU/dt（沿约束流形增量路径）
        V = self.dj["G"] @ rates
        pP = self.poses[self.m.ee_id][:3, 3]
        w, vO = V[:3], V[3:]
        res = self.s.run_inverse_dynamics({"omega": w.tolist(), "vel_P": (vO + np.cross(w, pP)).tolist()})
        self.assertTrue(res["checks"]["power_balance_ok"])
        dU = (self._potential(self.m.increment(self.q, h * qd)) - self._potential(self.m.increment(self.q, -h * qd))) / (2 * h)
        self.assertAlmostEqual(-res["checks"]["power_gravity"], dU, delta=1e-6)
        # 2) 惯性功率：P_in = dT/dt（取 A_target = b̂（科氏项）→ 驱动加速度 q̈_a = 0，即恒驱动速率的真实约束运动）
        b = np.array(res["accel"]["coriolis_acc_O"], dtype=float)
        aP = b[3:] + np.cross(w, vO) + np.cross(b[:3], pP) + np.cross(w, np.cross(w, pP))
        res2 = self.s.run_inverse_dynamics({
            "omega": w.tolist(), "vel_P": (vO + np.cross(w, pP)).tolist(),
            "alpha": b[:3].tolist(), "acc_P": aP.tolist(), "include_gravity": False,
        })
        self.assertTrue(np.allclose(res2["driver_accels"], 0.0, atol=1e-7))
        self.assertLess(res2["accel"]["residual_norm"], 1e-8)
        # 恒驱动速率运动：驱动坐标 q_a(t) = q_a + t·rates，被动坐标由 FK 闭环求到 → 动能的中心差分 = 惯性功率
        sB = Session.open_sample("3rrs_neck")
        qa0 = np.asarray(self.s.q, dtype=float)[self.dj["active_indices"]]
        hs = 1e-2

        def T_at(t: float) -> float:
            vals = (qa0 + t * rates).tolist()
            fk = sB.solve_fk(vals, max_iter=200)
            self.assertEqual(fk["status"], "ok")
            qt = np.asarray(sB.q, dtype=float)
            dj_t = self.m.driver_jacobian(qt, self.s.drivers)
            return self._kinetic(qt, dj_t["qdot_basis"] @ rates)

        dT = (T_at(hs) - T_at(-hs)) / (2 * hs)
        self.assertAlmostEqual(res2["checks"]["power_inertia"], dT, delta=max(1e-11, 5e-4 * abs(dT)))
        # 总功率恒等式：τ·q̇ = P_in − P_grav − P_ext
        W = np.array([0.005, -0.004, 0.003, 1.0, -0.5, 0.8])
        res3 = self.s.run_inverse_dynamics({
            "omega": w.tolist(), "vel_P": (vO + np.cross(w, pP)).tolist(),
            "alpha": b[:3].tolist(), "acc_P": aP.tolist(), "wrench": W.tolist(),
        })
        self.assertTrue(res3["checks"]["power_balance_ok"])
        self.assertLess(abs(res3["checks"]["power_balance_diff"]), 1e-12)

    def test_switch_flags_and_invalid_input(self) -> None:
        r_no_g = self.s.run_inverse_dynamics({"include_gravity": False})
        self.assertTrue(np.allclose(r_no_g["tau_total"], 0.0, atol=1e-14))
        r_no_i = self.s.run_inverse_dynamics({"alpha": [1.0, 0.0, 0.0], "include_inertia": False})
        self.assertTrue(np.allclose(r_no_i["tau_inertia"], 0.0, atol=1e-16))
        self.assertTrue(np.allclose(r_no_i["tau_total"], r_no_i["tau_gravity"], atol=1e-14))
        # 显式重力覆盖（零重力）等价于 include_gravity=False
        r_g0 = self.s.run_inverse_dynamics({"gravity": [0.0, 0.0, 0.0]})
        self.assertTrue(np.allclose(r_g0["tau_total"], 0.0, atol=1e-14))
        with self.assertRaises(ValueError):
            self.s.run_inverse_dynamics({"omega": [1.0, 2.0]})
        with self.assertRaises(ValueError):
            self.s.run_inverse_dynamics({"wrench": [1.0, 2.0, 3.0]})
        with self.assertRaises(ValueError):
            self.s.run_inverse_dynamics({"wrench": [float("nan"), 0, 0, 0, 0, 0]})
        # 超限提示：把转动上限临时改小后应给出 warning
        cfg_bak = json.loads(json.dumps(self.s.mech.meta.get("physics") or {}))
        try:
            cfg = self.s._physics_config()
            self.s.update_physics({"config": {"revolute_max_force": 1e-4}})
            r = self.s.run_inverse_dynamics({})
            self.assertTrue(any("超过配置上限" in w for w in r["warnings"]))
        finally:
            self.s.mech.meta["physics"] = cfg_bak


class RecordedPathSplineTest(unittest.TestCase):
    """方式 B 录制路径：分段三次保形多项式（PCHIP）完整还原多段动作（v2.1.2 修复）。"""

    _wp_cache = None

    @classmethod
    def _multi_action_waypoints(cls, n=120):
        if cls._wp_cache is not None and cls._wp_cache[0] == n:
            return cls._wp_cache
        s = Session.open_sample("3rrs_neck")
        model = s._require_ready()
        driver_ids = [d for d in s.drivers if d in model.joint_slices]
        d_idx = [int(model.joint_slices[d].start) for d in driver_ids]
        lo = [float(model.q_lower[i]) for i in d_idx]
        hi = [float(model.q_upper[i]) for i in d_idx]
        q0 = np.asarray(s.q, dtype=float)
        vals0 = [float(q0[i]) for i in d_idx]
        mids = [0.5 * (l + h) for l, h in zip(lo, hi)]
        amps = [0.3 * (h - l) for l, h in zip(lo, hi)]
        wps = []
        q_prev = q0.copy()
        last = list(vals0)
        for k in range(n):
            t = k / (n - 1)
            seg = min(len(driver_ids) - 1, int(t * len(driver_ids)))
            lt = (t * len(driver_ids)) - seg
            vals = []
            for c in range(len(driver_ids)):
                if k == 0:
                    vals.append(vals0[c])
                elif c == seg:
                    vals.append(mids[c] + amps[c] * math.sin(lt * 2.0 * math.pi * 2.0))
                else:
                    vals.append(last[c])
            res = model.solve_fk(q_prev, driver_ids, vals, max_iter=200)
            if res.get("status") != "ok":
                raise RuntimeError("synthetic waypoint FK failed: %s" % res.get("status"))
            q = np.asarray(res["q"], dtype=float)
            q[d_idx] = np.asarray(vals, dtype=float)
            ce = model.closure_errors(q)
            if ce["closure_pos_max_m"] > 5e-5 or ce["closure_rot_max_rad"] > 5e-4:
                q = np.asarray(model.project_closure(q, max_iter=60)["q"], dtype=float)
            wps.append({"q": q.tolist()})
            q_prev = q
            last = vals
        ee = [model.forward(np.asarray(w["q"], dtype=float))[s.ee_id][:3, 3] for w in wps]
        lrec = sum(float(np.linalg.norm(ee[k + 1] - ee[k])) for k in range(len(ee) - 1)) * 1000.0
        cls._wp_cache = (n, s, model, wps, lrec)
        return cls._wp_cache

    def test_pchip_interpolates_nodes_and_preserves_shape(self):
        u = np.linspace(0.0, 1.0, 9)
        y = np.array([0.0, 1.0, 0.2, 3.0, 2.5, 1.0, 4.0, 0.5, 2.0])
        d = Session._pchip_slopes(u, y)
        self.assertLess(float(np.max(np.abs(Session._pchip_eval(u, y, d, u) - y))), 1e-12)
        uu = np.linspace(0.0, 1.0, 401)
        yy = Session._pchip_eval(u, y, d, uu)
        self.assertLessEqual(float(np.max(yy)), float(np.max(y)) + 1e-9)
        self.assertGreaterEqual(float(np.min(yy)), float(np.min(y)) - 1e-9)

    def test_spline_restores_multi_action_path(self):
        _n, s, model, wps, lrec = self._multi_action_waypoints()
        plan = s.plan_recorded_animation(
            waypoints=wps, fps=60, poly_degree=3, speed_law="const",
            speed_mm_s=10.0, duration_s=3.0, max_frames=360, path_mode="spline",
        )
        self.assertEqual(plan["path_mode"], "spline")
        self.assertEqual(plan["poly_segments"], len(wps) - 1)
        self.assertEqual(plan["fit_residual"]["max_err"], 0.0)
        self.assertAlmostEqual(plan["recorded_polyline_mm"], lrec, delta=0.5)
        # 生成轨迹末端路径长度应完整保留录制折线（允许少量样条平滑差异）
        self.assertGreater(plan["path_length_mm"], 0.88 * lrec)
        self.assertLess(plan["path_length_mm"], 1.12 * lrec)
        self.assertEqual(plan["frame_count"], 181)
        self.assertEqual(len(plan["frames"]), 181)
        self.assertFalse(any("差异较大" in w for w in plan["warnings"]))
        # 驱动覆盖录制范围：各驱动在帧中的最大值-最小值与录制数据一致（误差 < 1°）
        for c in range(3):
            rec = [w["q"][int(model.joint_slices[s.drivers[c]].start)] for w in wps]
            got = [fr["driver_values"][c]["value"] for fr in plan["frames"]]
            exp_rng = (max(rec) - min(rec)) * 180.0 / math.pi if fr_unit_is_deg(plan, c) else (max(rec) - min(rec)) * 1000.0
            got_rng = max(got) - min(got)
            # 帧是 τ 均匀采样（181 帧 vs 120 路点），峰值落在两帧之间会有 <5% 的采样差；
            # 关键是不再像全局多项式那样被压成几十分之一
            self.assertGreater(got_rng, 0.95 * exp_rng)
            self.assertLess(got_rng, 1.03 * exp_rng)

    def test_global_poly_reports_motion_loss_warnings(self):
        _n, s, _model, wps, lrec = self._multi_action_waypoints()
        plan = s.plan_recorded_animation(
            waypoints=wps, fps=30, poly_degree=3, speed_law="const",
            speed_mm_s=10.0, duration_s=3.0, max_frames=360, path_mode="global",
        )
        self.assertEqual(plan["path_mode"], "global")
        self.assertLess(plan["path_length_mm"], 0.5 * lrec)
        self.assertTrue(any("全局 3 阶多项式无法跟随录制路径" in w for w in plan["warnings"]))
        self.assertTrue(any("差异较大" in w for w in plan["warnings"]))

    def test_invalid_path_mode_rejected(self):
        _n, s, _model, wps, _lrec = self._multi_action_waypoints()
        with self.assertRaises(ValueError):
            s.plan_recorded_animation(waypoints=wps, path_mode="no-such-mode")


def fr_unit_is_deg(plan, c):
    return str((plan["frames"][0]["driver_values"][c].get("unit") or "")).lower().find("deg") >= 0

if __name__ == "__main__":
    unittest.main(verbosity=2)