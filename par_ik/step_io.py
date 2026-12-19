# -*- coding: utf-8 -*-
"""step_io.py — STEP 装配读取（OCP/XDE）与 CAD→Mechanism 映射。

流程对应 cad2urdf.stackforce.cc 的核心工作流：
  ① 导入 STEP 装配 → 拆分组件（名称/颜色/三角网格/装配位姿）
  ② 配置 Link（组件合并）与 Joint（类型/锚点/轴向/限位）→ 得到机构描述
  ③ 导出 UsdPhysics 场景，供运动学/螺旋理论分析使用
"""
from __future__ import annotations

import math
import os
import time
from dataclasses import dataclass, field
from typing import Any, Optional

import numpy as np

from .model import JOINT_DOF, WORLD_ID, Body, Joint, Mechanism, MeshData
from .math3d import axis_to_rotation, inv_T, make_T
from .mass_props import DEFAULT_DENSITY, MATERIALS, combine_parts_mass_props, make_mass_props, polyhedron_mass_props, resolve_material

# STEP 默认按毫米读取（机械 CAD 常见单位），内部换算为米
STEP_MM_TO_M = 0.001

PALETTE = [
    (0.55, 0.68, 0.82),
    (0.95, 0.72, 0.45),
    (0.58, 0.80, 0.65),
    (0.86, 0.58, 0.70),
    (0.66, 0.62, 0.88),
    (0.52, 0.78, 0.84),
    (0.92, 0.84, 0.50),
    (0.78, 0.66, 0.55),
    (0.70, 0.78, 0.58),
    (0.88, 0.70, 0.62),
]


class StepIoError(RuntimeError):
    pass


@dataclass
class StepComponent:
    id: str
    name: str
    mesh: MeshData  # 世界/CAD 坐标系（米）
    color: tuple = (0.55, 0.68, 0.82)
    bbox_min: np.ndarray = field(default_factory=lambda: np.zeros(3))
    bbox_max: np.ndarray = field(default_factory=lambda: np.zeros(3))
    center: np.ndarray = field(default_factory=lambda: np.zeros(3))
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = self.mesh.pack()
        d.update(
            {
                "id": self.id,
                "name": self.name,
                "color": [float(c) for c in self.color],
                "bbox_min_mm": [float(x) * 1000.0 for x in self.bbox_min],
                "bbox_max_mm": [float(x) * 1000.0 for x in self.bbox_max],
                "center_mm": [float(x) * 1000.0 for x in self.center],
                "size_mm": [float(x) * 1000.0 for x in (self.bbox_max - self.bbox_min)],
                "meta": self.meta,
            }
        )
        return d


@dataclass
class StepAssembly:
    path: str
    name: str
    components: list[StepComponent] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)


# ----------------------------------------------------------------------------
# OCP / XDE 读取
# ----------------------------------------------------------------------------
def _label_name(label) -> str:
    try:
        from OCP.TDataStd import TDataStd_Name

        attr = TDataStd_Name()
        if label.FindAttribute(TDataStd_Name.GetID_s(), attr):
            return str(attr.Get().ToExtString())
    except Exception:
        pass
    return ""


def _label_color(color_tool, label) -> Optional[tuple]:
    try:
        from OCP.Quantity import Quantity_Color
        from OCP.XCAFDoc import XCAFDoc_ColorType

        for ctype in (
            XCAFDoc_ColorType.XCAFDoc_ColorSurf,
            XCAFDoc_ColorType.XCAFDoc_ColorGen,
            XCAFDoc_ColorType.XCAFDoc_ColorCurv,
        ):
            col = Quantity_Color()
            try:
                ok = color_tool.GetColor_s(label, ctype, col)
            except Exception:
                ok = False
            if ok:
                return (
                    max(0.0, min(1.0, float(col.Red()))),
                    max(0.0, min(1.0, float(col.Green()))),
                    max(0.0, min(1.0, float(col.Blue()))),
                )
    except Exception:
        pass
    return None


def _mesh_shape_ocp(shape, lin_defl: float) -> tuple[np.ndarray, np.ndarray]:
    """用 OpenCascade 对 TopoDS_Shape 三角化，返回 (顶点 (N,3), 三角面 (M,3))。"""
    from OCP.BRep import BRep_Tool
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    try:
        mesher = BRepMesh_IncrementalMesh(shape, float(lin_defl), False, 0.35, True)
    except Exception:
        mesher = BRepMesh_IncrementalMesh(shape, float(lin_defl), False, 0.5)

    verts_list = []
    tris_list = []
    offset = 0
    explorer = TopExp_Explorer(shape, TopAbs_FACE)
    while explorer.More():
        try:
            face = TopoDS.Face(explorer.Current())
        except Exception:
            face = TopoDS.Face_s(explorer.Current())
        loc = None
        try:
            from OCP.TopLoc import TopLoc_Location

            loc = TopLoc_Location()
            tri = BRep_Tool.Triangulation_s(face, loc)
        except Exception:
            tri = None
        if tri is not None and tri.NbNodes() > 0 and tri.NbTriangles() > 0:
            nb_nodes = int(tri.NbNodes())
            nb_tris = int(tri.NbTriangles())
            try:
                trsf = loc.Transformation()
                pts = np.empty((nb_nodes, 3), dtype=float)
                for i in range(1, nb_nodes + 1):
                    p = tri.Node(i).Transformed(trsf)
                    pts[i - 1] = (p.X(), p.Y(), p.Z())
            except Exception:
                pts = np.empty((nb_nodes, 3), dtype=float)
                for i in range(1, nb_nodes + 1):
                    p = tri.Node(i)
                    pts[i - 1] = (p.X(), p.Y(), p.Z())
            f = np.empty((nb_tris, 3), dtype=np.int64)
            for j in range(1, nb_tris + 1):
                a, b, c = tri.Triangle(j).Get()
                f[j - 1] = (a - 1, b - 1, c - 1)
            if face.Orientation() == TopAbs_REVERSED:
                f[:, [1, 2]] = f[:, [2, 1]]
            verts_list.append(pts)
            tris_list.append(f + offset)
            offset += nb_nodes
        explorer.Next()

    if not verts_list:
        return np.zeros((0, 3), dtype=np.float32), np.zeros((0, 3), dtype=np.int32)

    V = np.vstack(verts_list).astype(np.float32)
    F = np.vstack(tris_list).astype(np.int32)
    # 清理退化/越界面
    ok = (F.min(axis=1) >= 0) & (F.max(axis=1) < len(V))
    F = F[ok]
    # 去除重复面（可显著减少相邻面共享网格造成的冗余？此处仅清理完全相同的索引组）
    return V, F


def _shape_mass_props(shape) -> Optional[dict]:
    """用 OCCT GProp 对 B-rep 实体做精确体积 / 质心 / 惯量积分（单位密度，SI）。

    GProp 的坐标单位为 mm：体积 mm³ → m³ (×1e-9)；质心 mm → m (×1e-3)；
    MatrixOfInertia 关于质心，密度=1（质量单位=mm³ 体积数）→ 惯量 mm⁵ ×1e-15 = m⁵。
    """
    try:
        from OCP.BRepGProp import BRepGProp
        from OCP.GProp import GProp_GProps

        gp = GProp_GProps()
        BRepGProp.VolumeProperties_s(shape, gp)
        vol_mm3 = float(gp.Mass())
        if not math.isfinite(vol_mm3) or vol_mm3 <= 1e-9:
            return None
        c = gp.CentreOfMass()
        com_mm = np.array([float(c.X()), float(c.Y()), float(c.Z())], dtype=float)
        mat = gp.MatrixOfInertia()
        I_mm5 = np.array(
            [[float(mat.Value(i + 1, j + 1)) for j in range(3)] for i in range(3)],
            dtype=float,
        )
        I_m5 = 0.5 * (I_mm5 + I_mm5.T)
        # 数值健康检查
        if not np.all(np.isfinite(I_m5)) or float(np.max(np.abs(I_m5))) <= 0:
            return None
        return {
            "volume_m3": vol_mm3 * 1e-9,
            "centroid_m": com_mm * 1e-3,
            "inertia_m5_at_com": I_m5 * 1e-15,
            "source": "cad_brep",
        }
    except Exception:
        return None


def _shape_bbox(shape) -> tuple[np.ndarray, np.ndarray]:
    from OCP.BRepBndLib import BRepBndLib
    from OCP.Bnd import Bnd_Box

    box = Bnd_Box()
    try:
        BRepBndLib.Add_s(shape, box, True)
    except Exception:
        try:
            BRepBndLib.AddOptimal_s(shape, box, True, False)
        except Exception:
            BRepBndLib.Add_s(shape, box)
    if box.IsVoid():
        return np.zeros(3), np.zeros(3)
    try:
        pmin = box.CornerMin()
        pmax = box.CornerMax()
        return (
            np.array([pmin.X(), pmin.Y(), pmin.Z()], dtype=float),
            np.array([pmax.X(), pmax.Y(), pmax.Z()], dtype=float),
        )
    except Exception:
        return (
            np.array([box.GetXMin(), box.GetYMin(), box.GetZMin()], dtype=float),
            np.array([box.GetXMax(), box.GetYMax(), box.GetZMax()], dtype=float),
        )


def load_step(path: str, name: Optional[str] = None) -> StepAssembly:
    """读取 STEP 装配并将其展平为叶级组件（每个组件带三角网格）。"""
    if not os.path.exists(path):
        raise StepIoError(f"STEP 文件不存在: {path}")
    from OCP.OCP.collections import Sequence_TDF_Label
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopAbs import TopAbs_SOLID, TopAbs_FACE, TopAbs_COMPOUND, TopAbs_SHELL
    from OCP.TopExp import TopExp_Explorer
    from OCP.XCAFDoc import XCAFDoc_DocumentTool

    t0 = time.time()
    doc = TDocStd_Document(TCollection_ExtendedString("XmlOcaf"))
    reader = STEPCAFControl_Reader()
    reader.SetNameMode(True)
    reader.SetColorMode(True)
    reader.SetLayerMode(True)
    reader.SetPropsMode(True)
    status = reader.ReadFile(path)
    try:
        ok = str(status) == "IFSelect_RetDone" or int(status) == 1
    except Exception:
        ok = "RetDone" in str(status)
    if not ok:
        raise StepIoError(f"STEP 读取失败: {status}")
    reader.Transfer(doc)

    shape_tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    color_tool = XCAFDoc_DocumentTool.ColorTool_s(doc.Main())
    roots = Sequence_TDF_Label()
    shape_tool.GetFreeShapes(roots)

    asm = StepAssembly(path=os.path.abspath(path), name=name or os.path.splitext(os.path.basename(path))[0])
    asm.meta.update({"source": "step", "source_path": os.path.abspath(path), "unit": "mm→m", "read_seconds": None})

    component_labels: list[tuple[str, Any, str]] = []  # (name, label, hierarchical path)

    def visit(label, prefix="", depth=0):
        nm = _label_name(label)
        cur_path = f"{prefix}/{nm}" if prefix else nm
        comps = Sequence_TDF_Label()
        is_asm = False
        try:
            is_asm = bool(shape_tool.IsAssembly_s(label))
            shape_tool.GetComponents_s(label, comps, False)
        except Exception:
            is_asm = False
        n = comps.Length() if comps is not None else 0
        if n > 0:
            for i in range(1, n + 1):
                comp = comps.Value(i)
                cname = _label_name(comp)
                if not cname:
                    ref = comp
                    try:
                        from OCP.TDF import TDF_Label

                        ref = TDF_Label()
                        if shape_tool.GetReferredShape_s(comp, ref):
                            pass
                        cname = _label_name(ref)
                    except Exception:
                        pass
                visit(comp, cur_path, depth + 1)
            return
        # 叶节点
        component_labels.append((nm or "part", label, cur_path))

    for i in range(1, roots.Length() + 1):
        visit(roots.Value(i))

    # 计算全局包围盒以确定三角化精度。
    # 关键：一个 leaf label / free shape 可能是 Compound，内部含多个 TopoDS_SOLID
    # （常见于单零件名的多实体 STEP）。这里按实体拆分，保证每个实体成为独立组件 → 默认独立 Link，
    # 否则用户只能看到一个组件，无法在第二步给各实体分组、设运动副。
    leaf_entries = []  # (name, label, label_path, shape, solid_index, solid_count)
    for nm, label, lpath in component_labels:
        try:
            shape = shape_tool.GetShape_s(label)
        except Exception:
            shape = None
        if shape is None:
            leaf_entries.append((nm, label, lpath, None, 0, 1))
            continue
        solids = []
        try:
            exp = TopExp_Explorer(shape, TopAbs_SOLID)
            while exp.More():
                solids.append(exp.Current())
                exp.Next()
        except Exception:
            solids = []
        if len(solids) > 1:
            for si, solid in enumerate(solids):
                leaf_entries.append((nm, label, f"{lpath}/solid{si + 1}", solid, si + 1, len(solids)))
        else:
            leaf_entries.append((nm, label, lpath, shape, 0, 1))

    # 以整体尺寸估算线性偏差（目标 0.25% 包围盒对角线，至少 0.05mm）
    all_lo = []
    all_hi = []
    for _nm, _label, _lpath, shape, _si, _sn in leaf_entries:
        if shape is None:
            continue
        lo, hi = _shape_bbox(shape)
        all_lo.append(lo)
        all_hi.append(hi)
    if all_lo:
        lo = np.min(np.vstack(all_lo), axis=0)
        hi = np.max(np.vstack(all_hi), axis=0)
        diag = float(np.linalg.norm(hi - lo))
    else:
        diag = 100.0
    lin_defl = max(diag * 0.002, 0.05)

    from .features import extract_shape_features

    name_count: dict[str, int] = {}
    feat_total_cyl = 0
    feat_total_sph = 0
    for idx, (nm, label, lpath, shape, solid_idx, solid_count) in enumerate(leaf_entries):
        if shape is None:
            continue
        try:
            V, F = _mesh_shape_ocp(shape, lin_defl)
        except Exception as exc:
            asm.meta.setdefault("warnings", []).append(f"{nm}: 三角化失败 {exc}")
            continue
        if len(V) == 0 or len(F) == 0:
            continue
        V_m = V.astype(float) * STEP_MM_TO_M
        lo = V_m.min(axis=0)
        hi = V_m.max(axis=0)
        center = 0.5 * (lo + hi)
        color = _label_color(color_tool, label)
        if color is None:
            try:
                from OCP.TDF import TDF_Label

                ref = TDF_Label()
                if shape_tool.GetReferredShape_s(label, ref):
                    color = _label_color(color_tool, ref)
            except Exception:
                pass
        if color is None:
            color = PALETTE[idx % len(PALETTE)]
        name_count[nm] = name_count.get(nm, 0) + 1
        disp = nm if name_count[nm] == 1 else f"{nm} #{name_count[nm]}"
        cid = f"c{idx:03d}"
        # B-rep 特征识别：圆柱面/球面（失败不影响网格导入）
        try:
            feats = extract_shape_features(shape)
        except Exception as exc:
            feats = {"cylinders": [], "spheres": [], "error": str(exc)}
        feat_total_cyl += len(feats.get("cylinders") or [])
        feat_total_sph += len(feats.get("spheres") or [])
        # 精确 B-rep 质量属性（失败则构建 Link 时退回网格多面体积分）
        mp = _shape_mass_props(shape)
        if mp is None:
            mesh_mp = polyhedron_mass_props(V_m, F)
            if mesh_mp.get("ok"):
                mp = {
                    "volume_m3": float(mesh_mp["volume_m3"]),
                    "centroid_m": np.asarray(mesh_mp["centroid"], dtype=float),
                    "inertia_m5_at_com": np.asarray(mesh_mp["inertia_m5_at_com"], dtype=float),
                    "source": str(mesh_mp.get("method") or "mesh_polyhedron"),
                }
        comp_meta = {"label_path": lpath, "base_name": nm, "features": feats}
        if solid_count > 1:
            comp_meta["solid_index"] = solid_idx
            comp_meta["solid_count"] = solid_count
        if mp is not None:
            comp_meta["mass_props_unit"] = {
                "volume_m3": float(mp["volume_m3"]),
                "centroid_m": [float(x) for x in np.asarray(mp["centroid_m"], dtype=float)],
                "inertia_m5_at_com": np.asarray(mp["inertia_m5_at_com"], dtype=float).tolist(),
                "source": str(mp.get("source") or "cad_brep"),
            }
        asm.components.append(
            StepComponent(
                id=cid,
                name=disp,
                mesh=MeshData(V_m.astype(np.float32).astype(float), F, color),
                color=color,
                bbox_min=lo,
                bbox_max=hi,
                center=center,
                meta=comp_meta,
            )
        )

    asm.meta["read_seconds"] = round(time.time() - t0, 3)
    asm.meta["lin_deflection_mm"] = round(lin_defl, 4)
    asm.meta["feature_counts"] = {
        "cylinders": int(feat_total_cyl),
        "spheres": int(feat_total_sph),
    }
    if not asm.components:
        raise StepIoError("STEP 中未解析出任何实体/网格")
    return asm


# ----------------------------------------------------------------------------
# 配置 → Mechanism（STEP + Link/Joint 参数）
# ----------------------------------------------------------------------------
def validate_config(asm: StepAssembly, config: dict) -> list[str]:
    errors = []
    comp_ids = {c.id for c in asm.components}
    links = config.get("links") or []
    seen_links = set()
    assigned = []
    for lk in links:
        lid = lk.get("id")
        if not lid:
            errors.append("Link 缺少 id")
            continue
        if lid in seen_links:
            errors.append(f"Link id 重复: {lid}")
        if lid == WORLD_ID:
            errors.append("Link id 不能使用保留字 __world__")
        seen_links.add(lid)
        cs = lk.get("components") or []
        if not cs:
            errors.append(f"Link {lk.get('name', lid)} 未包含任何组件")
        for c in cs:
            if c not in comp_ids:
                errors.append(f"Link {lid} 引用了不存在的组件 {c}")
            assigned.append(c)
        if lk.get("collision_approximation"):
            if str(lk.get("collision_approximation")) not in ("convexHull", "convexDecomposition", "boundingCube", "mesh"):
                errors.append(f"Link {lid} 碰撞近似方式无效: {lk.get('collision_approximation')}")
        if lk.get("density_kg_m3") is not None:
            try:
                if float(lk.get("density_kg_m3")) <= 0:
                    errors.append(f"Link {lid} 密度必须 > 0")
            except Exception:
                errors.append(f"Link {lid} 密度不是有效数字")
        if lk.get("mass_kg") is not None and str(lk.get("mass_kg")).strip() != "":
            try:
                mv = float(lk.get("mass_kg"))
                if not math.isfinite(mv) or mv <= 0:
                    errors.append(f"Link {lid} 质量覆盖必须 > 0")
            except Exception:
                errors.append(f"Link {lid} 质量覆盖不是有效数字")
    dup = {c for c in assigned if assigned.count(c) > 1}
    if dup:
        errors.append(f"组件被分配到多个 Link: {sorted(dup)}")
    unassigned = comp_ids - set(assigned)
    if unassigned:
        errors.append(f"存在未分配 Link 的组件: {sorted(unassigned)}")
    base = config.get("base")
    ee = config.get("ee")
    if base != WORLD_ID and base not in seen_links:
        errors.append(f"静平台 base 不存在: {base}")
    if ee != WORLD_ID and ee not in seen_links:
        errors.append(f"动平台 ee 不存在: {ee}")
    if base == ee and base is not None:
        errors.append("静平台与动平台不能是同一个 Link")
    for j in config.get("joints") or []:
        if j.get("type") not in JOINT_DOF:
            errors.append(f"未知关节类型: {j.get('type')}")
        for key in ("parent", "child"):
            v = j.get(key)
            if not v:
                role_cn = "父" if key == "parent" else "子"
                errors.append(f"关节 {j.get('name', '?')} 未选择{role_cn} Link")
            elif v != WORLD_ID and v not in seen_links:
                errors.append(f"关节 {j.get('name', '?')} 的 {key} 不存在: {v}")
        if j.get("parent") and j.get("child") and j.get("parent") == j.get("child"):
            errors.append(f"关节 {j.get('name', '?')} 的父 Link 与子 Link 不能相同")
        a = j.get("anchor")
        ax = j.get("axis")
        jt = j.get("type")
        if jt in ("revolute", "prismatic", "spherical"):
            valid_a = False
            try:
                valid_a = bool(a) and len(a) == 3 and all(math.isfinite(float(x)) for x in a)
            except Exception:
                valid_a = False
            if not valid_a:
                hint = "缺少 anchor（请在关节卡片中选择圆柱面/球面自动解析）"
                errors.append(f"关节 {j.get('name', '?')} {hint}")
        if jt in ("revolute", "prismatic"):
            valid_ax = False
            try:
                valid_ax = bool(ax) and len(ax) == 3 and float(np.linalg.norm(np.asarray(ax, dtype=float))) >= 1e-12
            except Exception:
                valid_ax = False
            if not valid_ax:
                errors.append(f"关节 {j.get('name', '?')} 缺少有效 axis（请选择圆柱面自动解析轴线）")
    return errors


def build_mechanism_from_step(asm: StepAssembly, config: dict, name: Optional[str] = None) -> Mechanism:
    """按 config 将 STEP 组件组合为 Link，并创建关节，返回 Mechanism（base 归一化到原点）。"""
    errors = validate_config(asm, config)
    if errors:
        raise StepIoError("；".join(errors[:8]))

    comp_by_id = {c.id: c for c in asm.components}
    links = config.get("links") or []
    base = config.get("base")
    ee = config.get("ee")
    mech = Mechanism(name=name or config.get("name") or asm.name)
    mech.meta.update(
        {
            "source": "step_config",
            "step_path": asm.path,
            "meters_per_unit": 1.0,
            "up_axis": "Z",
            "default_base": base,
            "default_ee": ee,
            "drivers": list(config.get("drivers") or []),
        }
    )
    mech.ensure_world()
    mech.bodies[WORLD_ID].meta["world_pose"] = np.eye(4).tolist()
    mech.bodies[WORLD_ID].rest_pose = np.eye(4)

    rest_cad: dict[str, np.ndarray] = {WORLD_ID: np.eye(4)}
    link_name_map: dict[str, str] = {}

    for li, lk in enumerate(links):
        lid = str(lk["id"])
        lname = str(lk.get("name") or lid)
        link_name_map[lid] = lname
        comps = [comp_by_id[c] for c in lk.get("components") or []]
        if not comps:
            continue
        # 原点：取体积（包围盒对角线）最大的组件中心，主零件更符合直觉
        def _diag(c):
            return float(np.linalg.norm(c.bbox_max - c.bbox_min))

        main_comp = max(comps, key=_diag)
        origin = np.asarray(main_comp.center, dtype=float)
        V = np.vstack([c.mesh.vertices - origin for c in comps]).astype(float)
        F_list = []
        off = 0
        for c in comps:
            F_list.append(c.mesh.faces + off)
            off += len(c.mesh.vertices)
        F = np.vstack(F_list).astype(np.int32)
        color = PALETTE[li % len(PALETTE)]
        mesh = MeshData(V.astype(np.float32).astype(float), F, color)
        rest = make_T(np.eye(3), origin)
        rest_cad[lid] = rest
        # 质量属性：优先使用 STEP B-rep 精确积分，再乘 Link 指定的材料密度
        mat_name, rho = resolve_material(lk.get("material"), lk.get("density_kg_m3"))
        parts = []
        for c in comps:
            mp = (c.meta or {}).get("mass_props_unit")
            if mp:
                parts.append(
                    {
                        "density_kg_m3": rho,
                        "volume_m3": mp.get("volume_m3"),
                        "centroid_m": mp.get("centroid_m"),
                        "inertia_m5_at_com": mp.get("inertia_m5_at_com"),
                    }
                )
        combined = combine_parts_mass_props(parts, origin=origin) if parts else None
        if combined is not None:
            # 判断是否全部来自 cad_brep
            src_set = {(c.meta or {}).get("mass_props_unit", {}).get("source", "") for c in comps}
            mass_source = "cad_brep" if src_set == {"cad_brep"} else "mesh_polyhedron"
            vol_total = float(sum(float((c.meta or {}).get("mass_props_unit", {}).get("volume_m3", 0.0)) for c in comps))
            mass_meta = {
                "mass_kg": float(combined["mass_kg"]),
                "volume_m3": vol_total,
                "density_kg_m3": rho,
                "material": mat_name,
                "com_m": [float(x) for x in np.asarray(combined["com_m"], dtype=float)],
                "inertia_kg_m2": np.asarray(combined["inertia_kg_m2"], dtype=float).tolist(),
                "mass_source": mass_source,
            }
        else:
            tmp_body = Body(id=lid, name=lname, rest_pose=rest.copy(), mesh=mesh, color=color)
            from .mass_props import compute_body_from_mesh
            mass_meta = compute_body_from_mesh(tmp_body, rho, mat_name)
        # 可选质量覆盖：用户显式给出质量时优先于 体积×密度；保持惯量形状不变，按质量比例缩放
        mass_override = lk.get("mass_kg")
        if mass_override is not None and str(mass_override).strip() != "":
            try:
                new_mass = float(mass_override)
                if not math.isfinite(new_mass) or new_mass <= 0:
                    raise ValueError("必须 > 0")
            except Exception as exc:
                raise StepIoError(f"Link {lid} 质量覆盖无效: {exc}")
            old_mass = float(mass_meta.get("mass_kg") or 0.0)
            try:
                I_arr = np.asarray(mass_meta.get("inertia_kg_m2"), dtype=float).reshape(3, 3)
            except Exception:
                I_arr = None
            if I_arr is not None and old_mass > 0:
                I_arr = I_arr * (new_mass / old_mass)
            else:
                I_arr = np.eye(3) * max(new_mass * 1e-6, 1e-12)
            prior = mass_meta.get("mass_source") or "mesh_polyhedron"
            mass_meta["prior_mass_source"] = prior
            mass_meta["mass_kg"] = float(new_mass)
            mass_meta["inertia_kg_m2"] = np.asarray(I_arr, dtype=float).tolist()
            mass_meta["mass_source"] = "user_override_mass"
            vol_now = float(mass_meta.get("volume_m3") or 0.0)
            if vol_now > 0:
                mass_meta["density_kg_m3"] = float(new_mass) / vol_now
            mass_meta["mass_estimated"] = False
        body_meta = {
            "components": [c.id for c in comps],
            # STEP 装配坐标系下的刚体原点（主组件中心）：刚体网格顶点 = 装配坐标 − origin，
            # ready 阶段用它把 BRep 特征面换算到刚体局部坐标系（随刚体一起运动）。
            "cad_origin_m": [float(x) for x in np.asarray(origin, dtype=float).tolist()],
            "world_pose": rest.copy(),
            "collision_enabled": bool(lk.get("collision_enabled", True)),
            "collision_approximation": str(lk.get("collision_approximation") or ""),
            **mass_meta,
        }
        body = Body(
            id=lid,
            name=lname,
            rest_pose=rest.copy(),
            mesh=mesh,
            color=color,
            meta=body_meta,
        )
        mech.add_body(body)

    joints_cfg = config.get("joints") or []
    for ji, jc in enumerate(joints_cfg):
        jtype = jc["type"]
        jid = str(jc.get("id") or f"j{ji:02d}")
        jname = str(jc.get("name") or f"{jtype}_{ji + 1}")
        parent = jc["parent"]
        child = jc["child"]
        anchor = jc.get("anchor")
        anchor = np.zeros(3) if anchor is None else np.asarray(anchor, dtype=float)
        axis = np.asarray(jc.get("axis", [0.0, 0.0, 1.0]), dtype=float)
        n = float(np.linalg.norm(axis))
        if n < 1e-12:
            axis = np.array([0.0, 0.0, 1.0])
        axis = axis / n
        if jtype in ("revolute", "prismatic"):
            Rj = axis_to_rotation(axis)
        else:
            Rj = np.eye(3)
        Tj = make_T(Rj, anchor)
        T0 = inv_T(rest_cad.get(parent, np.eye(4))) @ Tj
        T1 = inv_T(rest_cad.get(child, np.eye(4))) @ Tj
        lower, upper = -np.inf, np.inf
        if jtype in ("revolute", "prismatic"):
            if jc.get("lower") is not None:
                lower = float(jc["lower"])
            if jc.get("upper") is not None:
                upper = float(jc["upper"])
        mech.add_joint(
            Joint(
                id=jid,
                name=jname,
                type=jtype,
                body0=parent if parent else WORLD_ID,
                body1=child,
                T0=T0,
                T1=T1,
                axis=np.array([0.0, 0.0, 1.0]) if jtype in ("revolute", "prismatic") else axis,
                lower=lower,
                upper=upper,
                meta={"component_anchor_m": anchor.tolist(), "component_axis": axis.tolist()},
            )
        )

    # 归一化到 base 坐标系
    from .usd_io import normalize_rest_to_base

    if base in mech.bodies:
        normalize_rest_to_base(mech, base)
    # 记录 components 的 rest pose 归一化后的值，供重新配置 base 使用
    for b in mech.bodies.values():
        if b.is_world:
            continue
        b.meta["world_pose"] = b.rest_pose.copy()
    mech.meta["default_base"] = base
    mech.meta["default_ee"] = ee
    return mech


def step_assembly_to_dict(asm: StepAssembly) -> dict:
    return {
        "path": asm.path,
        "name": asm.name,
        "meta": asm.meta,
        "components": [c.to_dict() for c in asm.components],
    }


# ----------------------------------------------------------------------------
# 3-RRS 颈部示例模板（针对 NECK_stp.stp：3×NECK8 + 3×LINK1 + 3×LINK2 + 3×NECK11 + M_PLATFORM）
# ----------------------------------------------------------------------------
def make_neck_demo_config(asm: StepAssembly) -> Optional[dict]:
    """若 STEP 组件命名符合颈部 3-RRS，优先用几何特征识别自动生成 Link/关节配置，失败时回退解析模板。"""
    import math

    try:
        from .features import make_neck_feature_config

        feat_cfg = make_neck_feature_config(asm)
        if feat_cfg is not None:
            return feat_cfg
    except Exception:
        pass

    groups: dict[str, list[StepComponent]] = {}
    for c in asm.components:
        bn = (c.meta.get("base_name") or c.name).upper()
        groups.setdefault(bn, []).append(c)
    need = {"NECK8": 3, "NECK11": 3, "LINK1": 3, "LINK2": 3, "M_PLATFORM": 1}
    if any(len(groups.get(k, [])) != n for k, n in need.items()):
        return None
    try:
        plat_comp = groups["M_PLATFORM"][0]
        # 该装配的已知设计参数（与 NECK_stp.stp 的几何一致）
        Rb = 27.537e-3
        Rp = 48.7473e-3
        L1 = 30.80749181933646e-3
        L2 = 49.951157586253984e-3
        base_z = 216.9309e-3
        B0 = np.array([plat_comp.center[0], plat_comp.center[1], base_z])
        h = plat_comp.center[2] - base_z

        # NECK11 对应动平台球铰座，按方位角确定三条支链
        sockets = sorted(
            groups["NECK11"],
            key=lambda c: math.atan2(c.center[1] - B0[1], c.center[0] - B0[0]),
        )
        limb_angles = []
        for s in sockets:
            d = s.center[:2] - B0[:2]
            limb_angles.append(math.atan2(d[1], d[0]))

        def assign_branch(comps):
            """把一组组件按最近方位角分配给三条支链。"""
            out = {}
            for c in comps:
                ang = math.atan2(c.center[1] - B0[1], c.center[0] - B0[0])
                best = min(range(3), key=lambda i: abs(math.atan2(math.sin(ang - limb_angles[i]), math.cos(ang - limb_angles[i]))))
                out.setdefault(best, []).append(c)
            return out

        link1_map = assign_branch(groups["LINK1"])
        link2_map = assign_branch(groups["LINK2"])
        base_map = assign_branch(groups["NECK8"])
        if any(i not in link1_map or i not in link2_map or i not in base_map for i in range(3)):
            return None

        links = [{"id": "base", "name": "静平台 · NECK8×3", "components": [c.id for c in groups["NECK8"]]}]
        platform_comps = [plat_comp] + groups["NECK11"]
        links.append({"id": "platform", "name": "动平台 · M_PLATFORM+球铰座", "components": [c.id for c in platform_comps]})
        for i in range(3):
            links.append({"id": f"l1_{i+1}", "name": f"近架杆 {i+1} · LINK1", "components": [c.id for c in link1_map[i]]})
            links.append({"id": f"l2_{i+1}", "name": f"远架杆 {i+1} · LINK2", "components": [c.id for c in link2_map[i]]})

        joints = []
        for i, beta in enumerate(limb_angles):
            er = np.array([math.cos(beta), math.sin(beta), 0.0])
            ez = np.array([0.0, 0.0, 1.0])
            t = np.array([-math.sin(beta), math.cos(beta), 0.0])
            B = B0 + Rb * er
            S = np.array([B0[0] + Rp * math.cos(beta), B0[1] + Rp * math.sin(beta), B0[2] + h])
            w = S - B
            u = float(w @ er)
            v = float(w[2])
            dist = math.hypot(u, v)
            cos_alpha = (L1 * L1 + dist * dist - L2 * L2) / (2 * L1 * dist)
            alpha = math.acos(max(-1.0, min(1.0, cos_alpha)))
            gamma = math.atan2(v, u)
            q1 = gamma - alpha  # elbow_sign = -1
            M = B + L1 * (math.cos(q1) * er + math.sin(q1) * ez)
            joints.append(
                {
                    "id": f"R1_{i+1}",
                    "name": f"驱动 R1-{i+1}",
                    "type": "revolute",
                    "parent": "base",
                    "child": f"l1_{i+1}",
                    "anchor": B.tolist(),
                    "axis": t.tolist(),
                    "lower": math.radians(-150.0),
                    "upper": math.radians(150.0),
                }
            )
            joints.append(
                {
                    "id": f"R2_{i+1}",
                    "name": f"肘部 R2-{i+1}",
                    "type": "revolute",
                    "parent": f"l1_{i+1}",
                    "child": f"l2_{i+1}",
                    "anchor": M.tolist(),
                    "axis": t.tolist(),
                    "lower": math.radians(-170.0),
                    "upper": math.radians(170.0),
                }
            )
            joints.append(
                {
                    "id": f"S_{i+1}",
                    "name": f"球铰 S-{i+1}",
                    "type": "spherical",
                    "parent": f"l2_{i+1}",
                    "child": "platform",
                    "anchor": S.tolist(),
                    "axis": [0.0, 0.0, 1.0],
                }
            )
        return {
            "name": "3-RRS 颈部并联机构",
            "template": "neck_3rrs",
            "links": links,
            "joints": joints,
            "base": "base",
            "ee": "platform",
            "drivers": ["R1_1", "R1_2", "R1_3"],
        }
    except Exception:
        return None