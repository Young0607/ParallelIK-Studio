# -*- coding: utf-8 -*-
"""usd_io.py — USD Physics 场景读取 / 写入（RigidBody + 各类关节 + Mesh 可视化）。

支持：
  * 读取任意含 UsdPhysics RigidBodyAPI 与 PhysicsJoint 的 USD：
      RevoluteJoint / PrismaticJoint / SphericalJoint / FixedJoint
  * 关节局部坐标系 localPos0/1 + localRot0/1、轴 physics:axis、限位 lowerLimit/upperLimit
  * metersPerUnit 自动换算为米；静平台归一化
  * 提取每个刚体子树下的 UsdGeom.Mesh（body 局部坐标，合并为单网格）
  * 写回 round-trip：UsdPhysics 关节 + UsdGeom.Mesh + parIK:* hints
"""
from __future__ import annotations

import json
import math
import os
from typing import Optional

import numpy as np
from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics, UsdShade, Vt

from .math3d import (
    axis_to_rotation,
    inv_T,
    make_T,
    quat_wxyz_to_rot,
    rot_to_quat_wxyz,
    transform_points,
)
from .mass_props import (
    DEFAULT_MATERIAL,
    compute_body_from_mesh,
    ensure_mech_mass_properties,
    inertia_from_principal,
    principal_inertia,
    quat_from_principal,
    resolve_material,
)
from .model import WORLD_ID, Body, Joint, Mechanism, MeshData

DEFAULT_PHYSICS = {
    "gravity": [0.0, 0.0, -9.81],
    "static_friction": 0.6,
    "dynamic_friction": 0.45,
    "restitution": 0.02,
    "revolute_stiffness": 20.0,
    "revolute_damping": 2.0,
    "revolute_max_force": 100.0,
    "prismatic_stiffness": 2000.0,
    "prismatic_damping": 100.0,
    "prismatic_max_force": 500.0,
    "collision_approximation": "convexHull",
    "self_collision": False,
    "rl_fps": 60.0,
    "default_material": DEFAULT_MATERIAL,
}

PALETTE = [
    (0.55, 0.68, 0.82),
    (0.95, 0.72, 0.45),
    (0.58, 0.80, 0.65),
    (0.86, 0.58, 0.70),
    (0.66, 0.62, 0.88),
    (0.52, 0.78, 0.84),
    (0.92, 0.84, 0.50),
    (0.78, 0.66, 0.55),
]


class UsdIoError(RuntimeError):
    pass


# ----------------------------------------------------------------------------
# Gf.Matrix4d <-> numpy (Gf 采用行向量约定，numpy 采用列向量约定，需要转置)
# ----------------------------------------------------------------------------
def gf_matrix_to_np(m: Gf.Matrix4d) -> np.ndarray:
    rows = [[float(m[i][j]) for j in range(4)] for i in range(4)]
    return np.array(rows, dtype=float).T


def np_to_gf_matrix(T: np.ndarray) -> Gf.Matrix4d:
    T = np.asarray(T, dtype=float)
    vals = T.T.reshape(-1)
    return Gf.Matrix4d(*[float(x) for x in vals])


def _read_vec3(prim: Usd.Prim, attr_name: str, default=(0.0, 0.0, 0.0)) -> np.ndarray:
    attr = prim.GetAttribute(attr_name)
    if not attr or not attr.HasAuthoredValue():
        return np.array(default, dtype=float)
    v = attr.Get()
    if v is None:
        return np.array(default, dtype=float)
    return np.array([float(v[0]), float(v[1]), float(v[2])], dtype=float)


def _read_quat(prim: Usd.Prim, attr_name: str) -> np.ndarray:
    attr = prim.GetAttribute(attr_name)
    if not attr or not attr.HasAuthoredValue():
        return np.array([1.0, 0.0, 0.0, 0.0])
    q = attr.Get()
    if q is None:
        return np.array([1.0, 0.0, 0.0, 0.0])
    try:
        w = float(q.GetReal())
        im = q.GetImaginary()
        return np.array([w, float(im[0]), float(im[1]), float(im[2])], dtype=float)
    except Exception:
        # 若为 4 元组
        return np.array([float(q[0]), float(q[1]), float(q[2]), float(q[3])], dtype=float)


def _local_pose(prim: Usd.Prim, idx: int, units: float) -> np.ndarray:
    """读取第 idx 侧（0/1）的关节坐标系局部位姿（平移换算为米）。"""
    # 兼容极少数使用 localPose0 矩阵的资产
    pose_attr = prim.GetAttribute(f"physics:localPose{idx}")
    if pose_attr and pose_attr.HasAuthoredValue():
        val = pose_attr.Get()
        try:
            T = gf_matrix_to_np(val)
            T[:3, 3] *= units
            return T
        except Exception:
            pass
    pos = _read_vec3(prim, f"physics:localPos{idx}") * units
    quat = _read_quat(prim, f"physics:localRot{idx}")
    return make_T(quat_wxyz_to_rot(quat), pos)


def _target_body_path(prim: Usd.Prim, rel_name: str) -> Optional[str]:
    rel = prim.GetRelationship(rel_name)
    if not rel:
        return None
    try:
        targets = rel.GetTargets()
    except Exception:
        return None
    if not targets:
        return None
    tp = targets[0]
    if not tp.IsAbsolutePath():
        # 解析相对目标
        try:
            tp = tp.MakeAbsolutePath(prim.GetPath())
        except Exception:
            pass
    return str(tp)


def _resolve_body_prim(stage: Usd.Stage, target_path: Optional[str]) -> Optional[Usd.Prim]:
    """从关节 body 关系目标向上寻找最近的 RigidBodyAPI prim。"""
    if not target_path:
        return None
    p = stage.GetPrimAtPath(target_path)
    if not p or not p.IsValid():
        return None
    cur = p
    while cur and cur.IsValid() and not cur.IsPseudoRoot():
        try:
            if cur.HasAPI(UsdPhysics.RigidBodyAPI):
                return cur
        except Exception:
            pass
        cur = cur.GetParent()
    return p


def _get_color(prim: Usd.Prim) -> Optional[tuple]:
    cur = prim
    for _ in range(6):
        if not cur or not cur.IsValid():
            break
        for attr_name in ("primvars:displayColor", "displayColor"):
            attr = cur.GetAttribute(attr_name)
            if attr and attr.HasAuthoredValue():
                val = attr.Get()
                if val is not None and len(val) > 0:
                    c = val[0]
                    return (
                        max(0.0, min(1.0, float(c[0]))),
                        max(0.0, min(1.0, float(c[1]))),
                        max(0.0, min(1.0, float(c[2]))),
                    )
        cur = cur.GetParent()
    return None


def _extract_body_mesh(
    stage: Usd.Stage, body_prim: Usd.Prim, body_world_m: np.ndarray, units: float
) -> Optional[MeshData]:
    """提取 body_prim 子树内、且不属于子刚体的所有 Mesh，合并到 body 局部坐标系。"""
    all_v = []
    all_f = []
    colors = []
    offset = 0
    time = Usd.TimeCode.Default()
    body_prim_path = str(body_prim.GetPath())
    inv_body = inv_T(body_world_m)

    for p in Usd.PrimRange(body_prim):
        if not p.IsA(UsdGeom.Mesh):
            continue
        # 排除嵌套在子刚体中的网格
        cur = p.GetParent()
        nested = False
        while cur and cur.IsValid() and str(cur.GetPath()) != body_prim_path:
            try:
                if cur.HasAPI(UsdPhysics.RigidBodyAPI):
                    nested = True
                    break
            except Exception:
                pass
            cur = cur.GetParent()
        if nested:
            continue
        mesh = UsdGeom.Mesh(p)
        pts_attr = mesh.GetPointsAttr()
        if not pts_attr or not pts_attr.HasAuthoredValue():
            continue
        pts = pts_attr.Get(time)
        if pts is None or len(pts) == 0:
            continue
        counts = mesh.GetFaceVertexCountsAttr().Get(time)
        indices = mesh.GetFaceVertexIndicesAttr().Get(time)
        if not counts or not indices:
            continue
        counts = [int(c) for c in counts]
        indices = [int(i) for i in indices]
        if sum(counts) != len(indices):
            continue
        # 多边形扇形三角化
        tris = []
        cursor = 0
        for c in counts:
            if c < 3:
                cursor += c
                continue
            i0 = indices[cursor]
            for k in range(1, c - 1):
                tris.append((i0, indices[cursor + k], indices[cursor + k + 1]))
            cursor += c
        if not tris:
            continue

        # 网格 -> body 局部坐标
        try:
            m_world = gf_matrix_to_np(UsdGeom.Xformable(p).ComputeLocalToWorldTransform(time))
        except Exception:
            m_world = np.eye(4)
        # 统一换算到米：只缩放平移，对点坐标最后再乘 units
        M = inv_body @ m_world
        P = np.array([[float(v[0]), float(v[1]), float(v[2])] for v in pts], dtype=float)
        P = transform_points(M, P) * units

        tri = np.asarray(tris, dtype=np.int64)
        orientation = mesh.GetOrientationAttr().Get(time)
        if orientation == UsdGeom.Tokens.leftHanded:
            tri = tri[:, [0, 2, 1]]
        all_v.append(P.astype(np.float64))
        all_f.append(tri + offset)
        offset += len(P)
        c = _get_color(p)
        if c:
            colors.append(c)

    if not all_v:
        return None
    V = np.vstack(all_v).astype(np.float32)
    F = np.vstack(all_f).astype(np.int32)
    # 清理无效索引
    if len(F):
        max_idx = int(F.max())
        if max_idx >= len(V):
            ok = F.max(axis=1) < len(V)
            F = F[ok]
    color = colors[0] if colors else None
    return MeshData(vertices=V.astype(float), faces=F, color=color) if color else MeshData(V.astype(float), F)


def _read_body_mass_meta(prim: Usd.Prim, mesh: Optional[MeshData], units: float) -> dict:
    """读取 MassAPI；若未写入，则用网格体积 × 材料密度给出工程估算（如实标注 source）。"""
    meta: dict = {}
    try:
        mass_api = UsdPhysics.MassAPI(prim) if prim.HasAPI(UsdPhysics.MassAPI) else None
    except Exception:
        mass_api = None
    mass = None
    com = None
    inertia = None
    density_auth = None
    if mass_api is not None:
        try:
            ma = mass_api.GetMassAttr()
            if ma and ma.HasAuthoredValue():
                mass = float(ma.Get())
            ca = mass_api.GetCenterOfMassAttr()
            if ca and ca.HasAuthoredValue():
                v = ca.Get()
                com = np.array([float(v[0]), float(v[1]), float(v[2])], dtype=float) * units
            da = mass_api.GetDensityAttr()
            if da and da.HasAuthoredValue():
                density_auth = float(da.Get())
            ia = mass_api.GetDiagonalInertiaAttr()
            pa = mass_api.GetPrincipalAxesAttr()
            if ia and ia.HasAuthoredValue():
                di = ia.Get()
                diag = np.array([float(di[0]), float(di[1]), float(di[2])], dtype=float)
                quat = [1.0, 0.0, 0.0, 0.0]
                if pa and pa.HasAuthoredValue():
                    q = pa.Get()
                    quat = [float(q.GetReal()), float(q.GetImaginary()[0]), float(q.GetImaginary()[1]), float(q.GetImaginary()[2])]
                inertia = inertia_from_principal(diag, quat).tolist()
        except Exception:
            mass = None
    if mass is not None and mass > 0 and inertia is not None and com is not None:
        mat_attr = prim.GetAttribute("parIK:material")
        mat_name = str(mat_attr.Get()) if mat_attr and mat_attr.HasAuthoredValue() and mat_attr.Get() else DEFAULT_MATERIAL
        if density_auth and density_auth > 0:
            rho = density_auth
        else:
            dens_attr = prim.GetAttribute("parIK:density")
            rho = float(dens_attr.Get()) if dens_attr and dens_attr.HasAuthoredValue() and dens_attr.Get() else None
        extra = {"density_kg_m3": float(rho) if rho else None, "mass_source": "usd_mass_api"}
        if rho:
            extra["material"] = mat_name
        # 保留导出时记录的来源（cad_brep / mesh_polyhedron / user_override）
        src_attr = prim.GetAttribute("parIK:massSource")
        src = str(src_attr.Get()) if src_attr and src_attr.HasAuthoredValue() and src_attr.Get() else "usd_mass_api"
        meta.update({
            "mass_kg": float(mass),
            "com_m": com.tolist(),
            "inertia_kg_m2": inertia,
            "material": mat_name,
            "mass_source": src,
            "mass_api_authored": True,
        })
        if rho:
            meta["density_kg_m3"] = float(rho)
        vol_attr = prim.GetAttribute("parIK:volumeM3")
        if vol_attr and vol_attr.HasAuthoredValue() and vol_attr.Get() and float(vol_attr.Get()) > 0:
            meta["volume_m3"] = float(vol_attr.Get())
        elif rho and float(rho) > 0:
            meta["volume_m3"] = float(mass) / float(rho)
        else:
            meta["volume_m3"] = 0.0
        return meta
    # 未写入 MassAPI：按几何体积 × 默认/标注材料密度估算
    mat_attr = prim.GetAttribute("parIK:material")
    mat_name = str(mat_attr.Get()) if mat_attr and mat_attr.HasAuthoredValue() and mat_attr.Get() else DEFAULT_MATERIAL
    dens_attr = prim.GetAttribute("parIK:density")
    rho_in = float(dens_attr.Get()) if dens_attr and dens_attr.HasAuthoredValue() and dens_attr.Get() else density_auth
    mat_name, rho = resolve_material(mat_name, rho_in)
    if mesh is not None:
        tmp = Body(id="tmp", name="tmp", mesh=mesh)
        props = compute_body_from_mesh(tmp, rho, mat_name)
        props["mass_estimated"] = True
        meta.update(props)
    else:
        meta.update({
            "mass_kg": 1e-6, "volume_m3": 0.0, "density_kg_m3": rho, "material": mat_name,
            "com_m": [0.0, 0.0, 0.0], "inertia_kg_m2": (np.eye(3) * 1e-9).tolist(),
            "mass_source": "placeholder_no_mesh", "mass_estimated": True,
        })
    return meta


def _read_drive_meta(prim: Usd.Prim, jtype: str) -> Optional[dict]:
    if jtype == "revolute":
        inst = "angular"
    elif jtype == "prismatic":
        inst = "linear"
    else:
        return None
    try:
        drv = UsdPhysics.DriveAPI.Get(prim, inst)
        if not drv or not drv:
            return None
        out = {}
        for key, attr in (
            ("stiffness", "physics:stiffness"), ("damping", "physics:damping"),
            ("max_force", "physics:maxForce"), ("target_position", "physics:targetPosition"),
            ("target_velocity", "physics:targetVelocity"), ("drive_type", "physics:type"),
        ):
            a = prim.GetAttribute(f"drive:{inst}:{attr}")
            if a and a.HasAuthoredValue():
                v = a.Get()
                out[key] = str(v) if key == "drive_type" else float(v)
        return out or None
    except Exception:
        return None


def _read_stage_physics(stage: Usd.Stage) -> dict:
    out: dict = {}
    for prim in stage.Traverse():
        try:
            if prim.IsA(UsdPhysics.Scene):
                sc = UsdPhysics.Scene(prim)
                gd = sc.GetGravityDirectionAttr()
                gm = sc.GetGravityMagnitudeAttr()
                if gd and gd.HasAuthoredValue():
                    v = gd.Get()
                    out["gravity_direction"] = [float(v[0]), float(v[1]), float(v[2])]
                if gm and gm.HasAuthoredValue():
                    out["gravity_magnitude"] = float(gm.Get())
            if prim.HasAPI(UsdPhysics.MaterialAPI):
                ma = UsdPhysics.MaterialAPI(prim)
                for key, getter in (
                    ("static_friction", ma.GetStaticFrictionAttr),
                    ("dynamic_friction", ma.GetDynamicFrictionAttr),
                    ("restitution", ma.GetRestitutionAttr),
                ):
                    a = getter()
                    if a and a.HasAuthoredValue():
                        out.setdefault(key, float(a.Get()))
        except Exception:
            continue
    # 自定义 RL/物理元数据
    root = stage.GetPrimAtPath("/World")
    if root and root.IsValid():
        for attr_name, key in (
            ("parIK:physics:collisionApproximation", "collision_approximation"),
            ("parIK:physics:selfCollision", "self_collision"),
            ("parIK:physics:rlFps", "rl_fps"),
        ):
            a = root.GetAttribute(attr_name)
            if a and a.HasAuthoredValue():
                try:
                    out[key] = a.Get()
                except Exception:
                    pass
    return out


def normalize_rest_to_base(mech: Mechanism, base_id: str) -> Mechanism:
    """把机制的世界系归一化到 base 体坐标系：base 位于原点、姿态单位阵。

    使用 body.meta['world_pose']（若存在）否则 body.rest_pose。
    """
    if base_id not in mech.bodies:
        raise UsdIoError(f"base body not found: {base_id}")
    def world_pose(b: Body) -> np.ndarray:
        wp = b.meta.get("world_pose") if b.meta else None
        if wp is not None:
            return np.asarray(wp, dtype=float)
        return np.asarray(b.rest_pose, dtype=float)

    base_world = world_pose(mech.bodies[base_id])
    inv_base = inv_T(base_world)
    for b in mech.bodies.values():
        b.rest_pose = inv_base @ world_pose(b)
    return mech


def _read_collision_meta(prim: Usd.Prim) -> dict:
    """读取刚体下网格/碰撞 prim 的碰撞开关与近似方式；缺失时默认启用全局近似。"""
    enabled: Optional[bool] = None
    approx = ""
    try:
        for p in Usd.PrimRange(prim):
            if p.GetName() == "mesh" or p.HasAPI(UsdPhysics.CollisionAPI):
                a = p.GetAttribute("parIK:collision")
                if a and a.HasAuthoredValue():
                    try:
                        enabled = bool(a.Get())
                    except Exception:
                        pass
                if p.HasAPI(UsdPhysics.CollisionAPI):
                    if enabled is None:
                        try:
                            ce = UsdPhysics.CollisionAPI(p).GetCollisionEnabledAttr()
                            if ce and ce.HasAuthoredValue():
                                enabled = bool(ce.Get())
                        except Exception:
                            pass
                if p.HasAPI(UsdPhysics.MeshCollisionAPI):
                    try:
                        ov = p.GetAttribute("parIK:collisionApproxOverride")
                        if ov and ov.HasAuthoredValue() and ov.Get() is not None:
                            approx = str(ov.Get())
                    except Exception:
                        pass
                if enabled is not None and approx:
                    break
    except Exception:
        pass
    return {
        "collision_enabled": True if enabled is None else bool(enabled),
        "collision_approximation": approx,
    }


def load_usd(path: str, name: Optional[str] = None) -> Mechanism:
    """读取 USD 文件并返回 Mechanism（已换算为米，base 归一化延迟到确定 base 后）。"""
    if not os.path.exists(path):
        raise UsdIoError(f"USD 文件不存在: {path}")
    stage = Usd.Stage.Open(path)
    if stage is None:
        raise UsdIoError(f"无法打开 USD: {path}")
    try:
        units = float(UsdGeom.GetStageMetersPerUnit(stage))
        if not math.isfinite(units) or units <= 0:
            units = 1.0
    except Exception:
        units = float(stage.GetMetadata("metersPerUnit") or 1.0)
    up_axis = str(UsdGeom.GetStageUpAxis(stage)) if hasattr(UsdGeom, "GetStageUpAxis") else "Z"

    mech = Mechanism(name=name or os.path.splitext(os.path.basename(path))[0])
    mech.meta.update(
        {
            "source": "usd",
            "source_path": os.path.abspath(path),
            "meters_per_unit": units,
            "up_axis": up_axis,
        }
    )
    mech.ensure_world()
    mech.bodies[WORLD_ID].meta["world_pose"] = np.eye(4).tolist()
    mech.bodies[WORLD_ID].rest_pose = np.eye(4)

    prim_to_body: dict[str, str] = {}
    body_prims: dict[str, Usd.Prim] = {}
    body_world_raw: dict[str, np.ndarray] = {}

    def register_body(prim: Usd.Prim) -> str:
        bid = str(prim.GetPath())
        if bid in prim_to_body.values():
            return bid
        if bid in body_prims:
            return bid
        prim_to_body[bid] = bid
        body_prims[bid] = prim
        try:
            T = gf_matrix_to_np(UsdGeom.Xformable(prim).ComputeLocalToWorldTransform(Usd.TimeCode.Default()))
        except Exception:
            T = np.eye(4)
        T = T.copy()
        T[:3, 3] *= units
        body_world_raw[bid] = T
        return bid

    # 1) 所有 RigidBodyAPI prims
    for prim in stage.Traverse():
        try:
            if prim.HasAPI(UsdPhysics.RigidBodyAPI):
                register_body(prim)
        except Exception:
            continue

    # 2) 解析关节
    joint_classes = [
        (UsdPhysics.RevoluteJoint, "revolute"),
        (UsdPhysics.PrismaticJoint, "prismatic"),
        (UsdPhysics.SphericalJoint, "spherical"),
        (UsdPhysics.FixedJoint, "fixed"),
    ]
    raw_joints = []
    for prim in stage.Traverse():
        jtype = None
        for cls, tname in joint_classes:
            try:
                if prim.IsA(cls):
                    jtype = tname
                    break
            except Exception:
                continue
        if jtype is None:
            continue
        # 跳过导出时自动生成的“基座-世界”锚定固定副（不参与机构自由度）
        try:
            auto_anchor = prim.GetAttribute("parIK:autoWorldAnchor")
            if auto_anchor and auto_anchor.HasAuthoredValue() and bool(auto_anchor.Get()):
                continue
        except Exception:
            pass

        paths = []
        for relname in ("physics:body0", "physics:body1"):
            tp = _target_body_path(prim, relname)
            bp = _resolve_body_prim(stage, tp) if tp else None
            if bp is not None and bp.IsValid():
                paths.append(register_body(bp))
            else:
                paths.append(None)
        b0 = paths[0] or WORLD_ID
        b1 = paths[1] or WORLD_ID
        if b0 == WORLD_ID and b1 == WORLD_ID:
            continue
        if b0 == b1:
            continue

        T0 = _local_pose(prim, 0, units)
        T1 = _local_pose(prim, 1, units)

        axis = np.array([1.0, 0.0, 0.0])
        if jtype in ("revolute", "prismatic"):
            attr = prim.GetAttribute("physics:axis")
            tok = str(attr.Get()).upper() if attr and attr.HasAuthoredValue() else "X"
            if tok == "Y":
                axis = np.array([0.0, 1.0, 0.0])
            elif tok == "Z":
                axis = np.array([0.0, 0.0, 1.0])
            else:
                axis = np.array([1.0, 0.0, 0.0])

        lower, upper = -np.inf, np.inf
        if jtype in ("revolute", "prismatic"):
            la = prim.GetAttribute("physics:lowerLimit")
            ua = prim.GetAttribute("physics:upperLimit")
            if la and la.HasAuthoredValue():
                v = la.Get()
                if v is not None and math.isfinite(float(v)):
                    lower = float(v)
            if ua and ua.HasAuthoredValue():
                v = ua.Get()
                if v is not None and math.isfinite(float(v)):
                    upper = float(v)
            if jtype == "revolute":
                lower = math.radians(lower) if math.isfinite(lower) else -np.inf
                upper = math.radians(upper) if math.isfinite(upper) else np.inf
            else:
                lower = lower * units if math.isfinite(lower) else -np.inf
                upper = upper * units if math.isfinite(upper) else np.inf
        if jtype == "spherical":
            # 球铰锥角限位：转为警告信息（数值求解不强制）
            pass

        jid = str(prim.GetPath())
        try:
            disp = prim.GetAttribute("parIK:displayName")
            jdisp = str(disp.Get()) if disp and disp.HasAuthoredValue() and disp.Get() else prim.GetName()
        except Exception:
            jdisp = prim.GetName()
        jmeta = {"usd_path": jid}
        drive_meta = _read_drive_meta(prim, jtype)
        if drive_meta:
            jmeta["drive"] = drive_meta
        raw_joints.append(
            {
                "id": jid,
                "name": jdisp,
                "type": jtype,
                "body0": b0,
                "body1": b1,
                "T0": T0,
                "T1": T1,
                "axis": axis,
                "lower": lower,
                "upper": upper,
                "meta": jmeta,
            }
        )

    # 3) 创建 bodies（带网格）
    for idx, (bid, prim) in enumerate(body_prims.items()):
        world_m = body_world_raw[bid]
        mesh = _extract_body_mesh(stage, prim, world_m, units)
        color = None
        if mesh is not None and mesh.color is not None:
            color = mesh.color
        if color is None:
            color = PALETTE[idx % len(PALETTE)]
        if mesh is not None:
            mesh.color = color
        try:
            disp = prim.GetAttribute("parIK:displayName")
            disp_name = str(disp.Get()) if disp and disp.HasAuthoredValue() and disp.Get() else prim.GetName()
        except Exception:
            disp_name = prim.GetName()
        mass_meta = _read_body_mass_meta(prim, mesh, units)
        collision_meta = _read_collision_meta(prim)
        body = Body(
            id=bid,
            name=disp_name,
            rest_pose=world_m.copy(),
            mesh=mesh,
            color=color,
            meta={"usd_path": bid, "world_pose": world_m.copy(), **mass_meta, **collision_meta},
        )
        mech.add_body(body)

    for rj in raw_joints:
        mech.add_joint(Joint(**rj))

    # 读取舞台物理设置（重力/摩擦/驱动/RL 元数据）
    stage_physics = _read_stage_physics(stage)
    if stage_physics:
        mech.meta["physics"] = stage_physics

    # 读取 parIK hints（如果存在）
    try:
        root_prim = stage.GetPrimAtPath("/World")
        if root_prim and root_prim.IsValid():
            for attr_name, key in (("parIK:base", "base_hint"), ("parIK:ee", "ee_hint")):
                attr = root_prim.GetAttribute(attr_name)
                if attr and attr.HasAuthoredValue():
                    mech.meta[key] = str(attr.Get())
            attr = root_prim.GetAttribute("parIK:drivers")
            if attr and attr.HasAuthoredValue():
                try:
                    mech.meta["drivers_hint"] = json.loads(str(attr.Get()))
                except Exception:
                    pass
    except Exception:
        pass

    if not mech.visual_bodies():
        raise UsdIoError("USD 中未发现任何带 UsdPhysics.RigidBodyAPI 的刚体")
    if not mech.joints:
        raise UsdIoError("USD 中未发现任何 PhysicsJoint 关节")

    # 粗略的默认 base/ee 建议
    base_hint, ee_hint = suggest_base_ee(mech)
    if mech.meta.get("base_hint") in mech.bodies and not mech.bodies[mech.meta["base_hint"]].is_world:
        base_hint = mech.meta["base_hint"]
    if mech.meta.get("ee_hint") in mech.bodies and not mech.bodies[mech.meta["ee_hint"]].is_world:
        ee_hint = mech.meta["ee_hint"]
    mech.meta["default_base"] = base_hint
    mech.meta["default_ee"] = ee_hint
    normalize_rest_to_base(mech, base_hint)
    return mech


def suggest_base_ee(mech: Mechanism) -> tuple[str, str]:
    """启发式推荐静平台 / 动平台。"""
    real_bodies = [b for b in mech.bodies.values() if not b.is_world]
    if not real_bodies:
        return WORLD_ID, WORLD_ID
    world_connected = [j for j in mech.joints if j.body0 == WORLD_ID or j.body1 == WORLD_ID]
    # 名称启发
    import re

    def score_base(b: Body) -> float:
        nm = (b.name or "").lower()
        s = 0.0
        if re.search(r"(base|ground|fixed|static|静|底座|基座)", nm):
            s += 10
        if re.search(r"(platform|ee|end|tool|动|platform|floating|moving)", nm):
            s -= 6
        return s

    def score_ee(b: Body) -> float:
        nm = (b.name or "").lower()
        s = 0.0
        if re.search(r"(platform|moving|floating|ee|end|tool|动|末端)", nm):
            s += 10
        if re.search(r"(base|ground|fixed|static|静|底座)", nm):
            s -= 6
        return s

    deg = {b.id: 0 for b in real_bodies}
    for j in mech.joints:
        if j.body0 in deg:
            deg[j.body0] += 1
        if j.body1 in deg:
            deg[j.body1] += 1

    # volume proxy: bbox 包围盒体积 + 顶点数
    def vol(b: Body) -> float:
        if b.mesh is None or len(b.mesh.vertices) == 0:
            return 0.0
        lo, hi = b.mesh.bbox()
        d = np.maximum(hi - lo, 1e-6)
        return float(d[0] * d[1] * d[2])

    # 若存在 world 关节，优先选被固定到世界的刚体作为静平台（而不是 __world__ 本身），
    # 这样外部含“世界固定副”的 USD 与自动导出再读回的资产都能得到可用的 base 刚体。
    if world_connected:
        attached: list[str] = []
        for j in world_connected:
            other = j.body1 if j.body0 == WORLD_ID else j.body0
            if other in deg and other not in attached:
                attached.append(other)
        if attached:
            base = max(attached, key=lambda bid: (score_base(mech.bodies[bid]), deg[bid]))
            rest = [b for b in real_bodies if b.id != base]
            if not rest:
                return base, base
            ee = max(rest, key=lambda b: (score_ee(b), deg[b.id], -vol(b)))
            return base, ee.id
        return WORLD_ID, max(real_bodies, key=lambda b: deg[b.id]).id

    # 名称优先
    sb = sorted(real_bodies, key=lambda b: (score_base(b), deg[b.id]), reverse=True)
    se = sorted(real_bodies, key=lambda b: (score_ee(b), deg[b.id]), reverse=True)
    base = sb[0]
    ee_candidates = [b for b in se if b.id != base.id]
    ee = ee_candidates[0] if ee_candidates else real_bodies[0]
    # 若没有名称线索，用度数与体积
    if score_base(base) == 0 and score_ee(ee) == 0:
        by_deg = sorted(real_bodies, key=lambda b: (deg[b.id], vol(b)), reverse=True)
        base = by_deg[0]
        rest = [b for b in by_deg if b.id != base.id]
        if rest:
            # 动平台通常与基座具有相同的最大连接度，优先级：连接度更高、更小体积
            maxdeg = deg[rest[0].id]
            tied = [b for b in rest if deg[b.id] == maxdeg]
            if len(tied) >= 1 and maxdeg >= 2:
                ee = min(tied, key=lambda b: vol(b))
            else:
                ee = rest[0]
        else:
            ee = base
    return base.id, ee.id


# ----------------------------------------------------------------------------
# USD 写入
# ----------------------------------------------------------------------------
def _safe_identifier(name: str, fallback: str) -> str:
    ident = "".join(ch if (ch.isalnum() or ch == "_") else "_" for ch in name)
    if not ident or ident[0].isdigit():
        ident = f"_{ident}"
    return ident or fallback


def _unique_name(base: str, used: set) -> str:
    n = base
    i = 2
    while n in used:
        n = f"{base}_{i}"
        i += 1
    used.add(n)
    return n


def _canonicalize_joint_frame(j: Joint) -> tuple[np.ndarray, np.ndarray, str]:
    """返回 (T0', T1', axis_token)，必要时把任意轴转到局部 +Z。"""
    if j.type not in ("revolute", "prismatic"):
        return j.T0, j.T1, "Z"
    a = np.asarray(j.axis, dtype=float)
    n = np.linalg.norm(a)
    if n < 1e-12:
        a = np.array([0.0, 0.0, 1.0])
    else:
        a = a / n
    for tok, vec in (("X", [1, 0, 0]), ("Y", [0, 1, 0]), ("Z", [0, 0, 1])):
        if np.linalg.norm(a - np.array(vec, dtype=float)) < 1e-9:
            return j.T0, j.T1, tok
    # 任意方向：选 F 使 F e_z = a，然后 T' = T F（保持约束等价）
    F = axis_to_rotation(a)
    T0 = j.T0 @ make_T(F, [0, 0, 0])
    T1 = j.T1 @ make_T(F, [0, 0, 0])
    return T0, T1, "Z"


def _pose_attrs(T: np.ndarray) -> tuple[Gf.Vec3f, Gf.Quatf]:
    pos = Gf.Vec3f(float(T[0, 3]), float(T[1, 3]), float(T[2, 3]))
    q = rot_to_quat_wxyz(T[:3, :3])
    # 归一化四元数，保证数值健康
    n = float(np.linalg.norm(q))
    if n > 1e-15:
        q = q / n
    quat = Gf.Quatf(float(q[0]), Gf.Vec3f(float(q[1]), float(q[2]), float(q[3])))
    return pos, quat


def mechanism_relative_to_base(mech: Mechanism, base_id: str) -> Mechanism:
    """返回一个新机制：全部 body 的 rest_pose 归一化到 base 体坐标系。"""
    m = mech.copy()
    def wp(b: Body):
        v = b.meta.get("world_pose") if b.meta else None
        return np.asarray(v, dtype=float) if v is not None else b.rest_pose
    if base_id not in m.bodies:
        return m
    base_world = wp(m.bodies[base_id])
    inv_base = inv_T(base_world)
    for b in m.bodies.values():
        w = wp(b)
        b.rest_pose = inv_base @ w
        b.meta.pop("world_pose", None)
    m.bodies[base_id].rest_pose = np.eye(4)
    return m


def _joint_endpoints(j: Joint, valid_bodies: set) -> tuple[str, str]:
    a = j.body0 if j.body0 else WORLD_ID
    b = j.body1 if j.body1 else WORLD_ID
    if a != WORLD_ID and a not in valid_bodies:
        a = WORLD_ID
    if b != WORLD_ID and b not in valid_bodies:
        b = WORLD_ID
    return a, b


def _twist_subspace_basis(platform: dict) -> np.ndarray:
    """把 allowed_twist_basis 的 omega/velocity 组成 6×k 正交基。"""
    rows = []
    for it in platform.get("allowed_twist_basis") or []:
        if not isinstance(it, dict):
            continue
        w = it.get("omega")
        v = it.get("velocity")
        if w is None or v is None:
            continue
        w = [float(x) for x in list(w)[:3]]
        v = [float(x) for x in list(v)[:3]]
        if len(w) < 3 or len(v) < 3:
            continue
        rows.append(w + v)
    if not rows:
        return np.zeros((6, 0))
    B = np.asarray(rows, dtype=float).T
    U, S, _ = np.linalg.svd(B, full_matrices=False)
    if S.size == 0:
        return np.zeros((6, 0))
    keep = S > max(1e-9, float(S.max()) * 1e-8)
    return U[:, keep]


def _verify_spherical_closures(
    m: Mechanism,
    base_id: Optional[str],
    ee_id: Optional[str],
    driver_ids: list[str],
    closure_ids: set[str],
) -> bool:
    """校验：把 closure_ids 这批闭环转动副改为球副（点闭合）后，平台的自由度、
    约束秩与允许 Twist 子空间是否与原机构等价。等价才允许改类型导出。"""
    if not closure_ids:
        return True
    if not base_id or base_id not in m.bodies:
        return False
    ee = ee_id if (ee_id and ee_id in m.bodies and not m.bodies[ee_id].is_world) else None
    if ee is None:
        cands = [b.id for b in m.visual_bodies() if b.id != base_id]
        if not cands:
            cands = [bid for bid, b in m.bodies.items() if bid != base_id and not b.is_world]
        if not cands:
            return False
        ee = cands[-1]
    try:
        from .kinematics import KinematicModel
        from .screw import analyze_mechanism
    except Exception:
        return False
    m_alt = m.copy()
    for j in m_alt.joints:
        if j.id in closure_ids:
            j.type = "spherical"
            j.lower = -math.inf
            j.upper = math.inf
    try:
        k0 = KinematicModel(m, base_id, ee)
        k1 = KinematicModel(m_alt, base_id, ee)
        q0 = np.asarray(k0.project_closure(np.zeros(k0.nq), max_iter=60)["q"], dtype=float)
        q1 = np.asarray(k1.project_closure(np.zeros(k1.nq), max_iter=60)["q"], dtype=float)
        err1 = k1.closure_errors(q1)
        pe = float(err1.get("closure_pos_max_m", 1e9))
        re = float(err1.get("closure_rot_max_rad", 1e9))
        if (not math.isfinite(pe)) or (not math.isfinite(re)) or pe > 1e-3 or re > 1e-2:
            return False
    except Exception:
        return False
    drv0 = [d for d in driver_ids if d in getattr(k0, "joint_slices", {})]
    drv1 = [d for d in driver_ids if d in getattr(k1, "joint_slices", {})]
    if drv0 != drv1 or len(drv0) != len(list(driver_ids)):
        return False
    try:
        a0 = analyze_mechanism(k0, q0, drv0) or {}
        a1 = analyze_mechanism(k1, q1, drv1) or {}
        p0 = a0.get("platform") or {}
        p1 = a1.get("platform") or {}
    except Exception:
        return False
    for key in ("dof_screw", "rotational_dof", "pure_translation_dof", "constraint_rank"):
        v0, v1 = p0.get(key), p1.get(key)
        if v0 is None or v1 is None:
            continue
        try:
            if abs(float(v0) - float(v1)) > 1e-6:
                return False
        except Exception:
            if v0 != v1:
                return False
    if str(p0.get("type") or "") != str(p1.get("type") or ""):
        return False
    B0 = _twist_subspace_basis(p0)
    B1 = _twist_subspace_basis(p1)
    if B0.shape != B1.shape:
        return False
    if B0.shape[1] > 0:
        dist = float(np.linalg.norm(B0 @ B0.T - B1 @ B1.T))
        if (not math.isfinite(dist)) or dist > 1e-3:
            return False
    c0 = p0.get("dof_controls") or []
    c1 = p1.get("dof_controls") or []
    if len(c0) != len(c1):
        return False
    if [str(c.get("kind") or "") for c in c0] != [str(c.get("kind") or "") for c in c1]:
        return False
    return True


def _plan_closure_friendly_joints(
    m: Mechanism,
    base_id: Optional[str],
    ee_id: Optional[str],
    driver_ids: list[str],
) -> tuple[list[tuple[Joint, str]], list[tuple[Joint, str, bool]], list[dict]]:
    """为 USD→MJCF 转换器规划关节导出顺序与类型。

    背景：USD/PhysX 关节本身是树结构；SimReady（USD→MJCF）按 /World/Joints 子节点
    书写顺序用并查集构造生成树，树外球副可无损转为 MuJoCo 的 <connect> 点闭合约束，
    树外转动副（需要点位姿 + 2 个方向，共 5 个约束）会被拒绝。
    规则：
      1) 以最大权生成树（固定副 > 驱动/不可闭合副 > 被动转动副 > 球副）选树内边，
         让闭环闭合边优先落在被动球副/被动转动副上，绝不首选驱动副；
      2) 树内边保持原顺序先写，闭合边后写（世界锚定固定副也算树内边）；
      3) 若闭合边是转动副且非驱动，先做运动学数值等效校验（DOF/约束秩/允许 Twist
         子空间一致），通过后以 PhysicsSphericalJoint（点闭合）导出并记录标记；
         校验不通过则保留原类型。
    返回 (tree_entries, closure_entries, closure_records)；entry 为 (joint, exported_type)
    或 (joint, exported_type, converted)。
    """
    valid = set(m.bodies.keys())
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> bool:
        ra, rb = find(a), find(b)
        if ra == rb:
            return False
        parent[ra] = rb
        return True

    driver_set = set(driver_ids or [])

    def priority(j: Joint) -> int:
        if j.type == "fixed":
            return 5
        if j.type == "spherical" and j.id not in driver_set:
            return 1
        if j.type == "revolute" and j.id not in driver_set:
            return 2
        return 4

    n = len(m.joints)
    order = sorted(range(n), key=lambda i: (-priority(m.joints[i]), i))
    is_tree = [True] * n
    for i in order:
        a, b = _joint_endpoints(m.joints[i], valid)
        if not union(a, b):
            is_tree[i] = False

    tentative: set[str] = set()
    for i, j in enumerate(m.joints):
        if not is_tree[i] and j.type == "revolute" and j.id not in driver_set:
            tentative.add(j.id)
    converted: set[str] = set()
    if tentative:
        driver_unique = list(dict.fromkeys(driver_ids or []))
        try:
            if _verify_spherical_closures(m, base_id, ee_id, driver_unique, tentative):
                converted = tentative
        except Exception:
            converted = set()

    tree_entries: list[tuple[Joint, str]] = []
    closure_entries: list[tuple[Joint, str, bool]] = []
    closure_records: list[dict] = []
    for i, j in enumerate(m.joints):
        is_conv = j.id in converted
        etype = "spherical" if is_conv else j.type
        if is_tree[i]:
            tree_entries.append((j, etype))
        else:
            closure_entries.append((j, etype, is_conv))
            closure_records.append(
                {
                    "joint_id": j.id,
                    "name": j.name,
                    "original_type": j.type,
                    "exported_type": etype,
                    "converted": bool(is_conv),
                    "point_closure": etype == "spherical",
                }
            )
    return tree_entries, closure_entries, closure_records


def save_usd(
    mech: Mechanism,
    path: str,
    base_hint: Optional[str] = None,
    ee_hint: Optional[str] = None,
    drivers_hint: Optional[list[str]] = None,
    physics: Optional[dict] = None,
    physics_source: str = "physics",
) -> str:
    """把 Mechanism 写为强化学习/物理仿真可用的 UsdPhysics 场景。

    实际写入内容：
      * /World 上 ArticulationRootAPI + parIK:rl:*（动作/观测定义、关节顺序与限位、驱动顺序、各连杆质量、dt、重力）
      * /World/PhysicsScene：重力方向 + 大小
      * /World/Looks/PhysicsMaterial（唯一的全局 UsdPhysics.MaterialAPI）：静摩擦、动摩擦、恢复系数，
        绑定到所有启用碰撞的 mesh
      * 每个刚体 /World/Bodies/<name>：RigidBodyAPI + MassAPI（质量 mass、质心 centerOfMass、
        主惯量 diagonalInertia、主轴 principalAxes 四元数）；parIK:material / parIK:density /
        parIK:massSource / parIK:volumeM3 仅作元数据属性记录，不改变质量（质量由 MassAPI 决定）
      * 可视 Mesh 上的 CollisionAPI（collisionEnabled 逐刚体开关）+ MeshCollisionAPI
        （approximation：逐刚体覆盖或全局 collision_approximation）
      * 关节 Revolute / Prismatic / Spherical / Fixed + 限位；驱动件关节上 DriveAPI（angular/linear，
        type=force，stiffness / damping / maxForce / targetPosition=0 / targetVelocity=0）
      * 基座→世界的锚定 FixedJoint（WorldFix_*，避免 RL 中静平台自由漂浮）
      * 闭环转动副按球副（点闭合）导出并标 parIK:closurePoint=true，供 SimReady / MuJoCo 转等式约束
    不写入：视觉材质（UsdPreviewSurface）、每刚体独立 PhysicsMaterial —— 摩擦/恢复系数始终是全局一套。
    """
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    if base_hint is None:
        base_hint = mech.meta.get("default_base")
    if base_hint not in mech.bodies:
        base_hint = mech.visual_bodies()[0].id if mech.visual_bodies() else WORLD_ID
    if ee_hint is None:
        ee_hint = mech.meta.get("default_ee")
    if ee_hint not in mech.bodies:
        ee_hint = None
    if drivers_hint is None:
        drivers_hint = mech.meta.get("drivers") or mech.meta.get("drivers_hint")
    driver_ids: list[str] = []
    for dj in drivers_hint or []:
        for oj in mech.joints:
            if oj.id == dj or oj.name == dj or str(oj.id).endswith("/" + str(dj)):
                if oj.id not in driver_ids and oj.dof == 1:
                    driver_ids.append(oj.id)
                break
    m = mechanism_relative_to_base(mech, base_hint)

    # 物理配置合并：默认值 < 机构 meta.physics < 调用参数
    phys_cfg = dict(DEFAULT_PHYSICS)
    if isinstance(mech.meta.get("physics"), dict):
        phys_cfg.update({k: v for k, v in mech.meta["physics"].items() if v is not None})
    if isinstance(physics, dict):
        phys_cfg.update({k: v for k, v in physics.items() if v is not None})
    # 重力：兼容 gravity_direction + gravity_magnitude 或直接 gravity 向量
    grav = [0.0, 0.0, -9.81]
    try:
        if "gravity" in phys_cfg and phys_cfg["gravity"] is not None:
            g = [float(x) for x in phys_cfg["gravity"]]
            if len(g) == 3:
                grav = g
        elif "gravity_direction" in phys_cfg and "gravity_magnitude" in phys_cfg:
            gd = np.array(phys_cfg["gravity_direction"], dtype=float)
            gn = float(np.linalg.norm(gd))
            if gn > 1e-12:
                grav = (gd / gn * float(phys_cfg["gravity_magnitude"])).tolist()
    except Exception:
        grav = [0.0, 0.0, -9.81]
    gmag = float(np.linalg.norm(grav))
    gdir = (np.array(grav, dtype=float) / gmag).tolist() if gmag > 1e-12 else [0.0, 0.0, -1.0]

    ensure_mech_mass_properties(m, default_material=str(phys_cfg.get("default_material") or DEFAULT_MATERIAL))

    if os.path.exists(path):
        os.remove(path)
    stage = Usd.Stage.CreateNew(path)
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
    world = UsdGeom.Xform.Define(stage, "/World")
    stage.SetDefaultPrim(world.GetPrim())
    root_prim = world.GetPrim()
    # 关节链（articulation）根：/World 覆盖全部 Bodies 与 Joints
    UsdPhysics.ArticulationRootAPI.Apply(root_prim)

    # 物理场景
    scene = UsdPhysics.Scene.Define(stage, "/World/PhysicsScene")
    scene.CreateGravityDirectionAttr(Gf.Vec3f(float(gdir[0]), float(gdir[1]), float(gdir[2])))
    scene.CreateGravityMagnitudeAttr(float(gmag))

    # 物理材质（摩擦 / 恢复系数）
    mat_prim = UsdShade.Material.Define(stage, "/World/Looks/PhysicsMaterial").GetPrim()
    mat_api = UsdPhysics.MaterialAPI.Apply(mat_prim)
    mat_api.CreateStaticFrictionAttr(float(phys_cfg.get("static_friction", 0.6)))
    mat_api.CreateDynamicFrictionAttr(float(phys_cfg.get("dynamic_friction", 0.45)))
    mat_api.CreateRestitutionAttr(float(phys_cfg.get("restitution", 0.02)))
    phys_material = UsdShade.Material(mat_prim)

    bodies_scope = UsdGeom.Scope.Define(stage, "/World/Bodies")
    joints_scope = UsdGeom.Scope.Define(stage, "/World/Joints")

    body_paths: dict[str, str] = {WORLD_ID: ""}
    body_masses: dict[str, float] = {}
    used_body_names: set = set()
    for b in m.bodies.values():
        if b.is_world:
            continue
        raw_id = (b.id or "").rstrip("/").split("/")[-1]
        src = raw_id if (raw_id and raw_id.isascii() and not raw_id.startswith("__")) else (b.name or "body")
        nm = _unique_name(_safe_identifier(src, "body"), used_body_names)
        bpath = f"/World/Bodies/{nm}"
        body_paths[b.id] = bpath
        xf = UsdGeom.Xform.Define(stage, bpath)
        prim = xf.GetPrim()
        UsdPhysics.RigidBodyAPI.Apply(prim)
        try:
            UsdPhysics.RigidBodyAPI(prim).CreateRigidBodyEnabledAttr(True)
            UsdPhysics.RigidBodyAPI(prim).CreateKinematicEnabledAttr(False)
        except Exception:
            pass
        prim.CreateAttribute("parIK:displayName", Sdf.ValueTypeNames.String).Set(str(b.name))

        # ---- 质量属性（真实值：CAD/网格惯量 × 材料密度；用户覆盖亦保留） ----
        bmeta = b.meta or {}
        mass = float(bmeta.get("mass_kg") or 1e-6)
        if not math.isfinite(mass) or mass <= 0:
            mass = 1e-6
        com = np.asarray(bmeta.get("com_m") or [0.0, 0.0, 0.0], dtype=float).reshape(3)
        try:
            I_tensor = np.asarray(bmeta.get("inertia_kg_m2"), dtype=float).reshape(3, 3)
        except Exception:
            I_tensor = np.eye(3) * max(mass * 1e-6, 1e-12)
        if I_tensor.shape != (3, 3) or not np.all(np.isfinite(I_tensor)):
            I_tensor = np.eye(3) * max(mass * 1e-6, 1e-12)
        diag_inertia, R_princ = principal_inertia(I_tensor)
        q_princ = quat_from_principal(R_princ)
        qn = float(np.linalg.norm(q_princ))
        if qn > 1e-15:
            q_princ = q_princ / qn
        mass_api = UsdPhysics.MassAPI.Apply(prim)
        mass_api.CreateMassAttr(float(mass))
        mass_api.CreateCenterOfMassAttr(Gf.Vec3f(float(com[0]), float(com[1]), float(com[2])))
        mass_api.CreateDiagonalInertiaAttr(Gf.Vec3f(float(diag_inertia[0]), float(diag_inertia[1]), float(diag_inertia[2])))
        mass_api.CreatePrincipalAxesAttr(
            Gf.Quatf(float(q_princ[0]), Gf.Vec3f(float(q_princ[1]), float(q_princ[2]), float(q_princ[3])))
        )
        prim.CreateAttribute("parIK:material", Sdf.ValueTypeNames.String).Set(str(bmeta.get("material") or DEFAULT_MATERIAL))
        if bmeta.get("density_kg_m3") is not None:
            prim.CreateAttribute("parIK:density", Sdf.ValueTypeNames.Float).Set(float(bmeta["density_kg_m3"]))
        prim.CreateAttribute("parIK:massSource", Sdf.ValueTypeNames.String).Set(str(bmeta.get("mass_source") or "mesh_polyhedron"))
        try:
            vol_m3 = float(bmeta.get("volume_m3")) if bmeta.get("volume_m3") is not None else 0.0
        except Exception:
            vol_m3 = 0.0
        if vol_m3 <= 0.0 and mass > 0 and bmeta.get("density_kg_m3"):
            try:
                vol_m3 = float(mass) / float(bmeta["density_kg_m3"])
            except Exception:
                vol_m3 = 0.0
        if vol_m3 > 0.0:
            prim.CreateAttribute("parIK:volumeM3", Sdf.ValueTypeNames.Double).Set(float(vol_m3))
        body_masses[bpath] = float(mass)

        op = xf.AddTransformOp()
        op.Set(np_to_gf_matrix(b.rest_pose))
        if b.mesh is not None and len(b.mesh.vertices) > 0 and len(b.mesh.faces) > 0:
            mesh = UsdGeom.Mesh.Define(stage, bpath + "/mesh")
            V = b.mesh.vertices.astype(np.float32)
            F = b.mesh.faces.astype(np.int32)
            mesh.CreatePointsAttr(Vt.Vec3fArray.FromNumpy(V))
            mesh.CreateFaceVertexCountsAttr(Vt.IntArray([3] * len(F)))
            mesh.CreateFaceVertexIndicesAttr(Vt.IntArray(F.reshape(-1).tolist()))
            mesh.CreateSubdivisionSchemeAttr("none")
            mesh.CreateDoubleSidedAttr(True)
            col = b.mesh.color if b.mesh.color is not None else b.color
            cv = Vt.Vec3fArray([Gf.Vec3f(float(col[0]), float(col[1]), float(col[2]))])
            pv_api = UsdGeom.PrimvarsAPI(mesh.GetPrim())
            pv = pv_api.CreatePrimvar("displayColor", Sdf.ValueTypeNames.Color3fArray, UsdGeom.Tokens.constant)
            pv.Set(cv)
            # ---- 碰撞体 + 物理材质绑定（支持逐 body 开关与近似方式） ----
            mprim = mesh.GetPrim()
            col_enabled = bool(bmeta.get("collision_enabled", True))
            col_approx = str(bmeta.get("collision_approximation") or phys_cfg.get("collision_approximation") or "convexHull")
            if col_approx not in ("convexHull", "convexDecomposition", "boundingCube", "mesh"):
                col_approx = "convexHull"
            UsdPhysics.CollisionAPI.Apply(mprim)
            try:
                UsdPhysics.CollisionAPI(mprim).CreateCollisionEnabledAttr(col_enabled)
            except Exception:
                pass
            mcol = UsdPhysics.MeshCollisionAPI.Apply(mprim)
            mcol.CreateApproximationAttr(col_approx)
            if col_enabled:
                try:
                    UsdShade.MaterialBindingAPI.Apply(mprim).Bind(phys_material)
                except Exception:
                    try:
                        rel = mprim.CreateRelationship("material:binding")
                        rel.SetTargets([mat_prim.GetPath()])
                    except Exception:
                        pass
            mprim.CreateAttribute("parIK:collision", Sdf.ValueTypeNames.Bool).Set(col_enabled)
            if str(bmeta.get("collision_approximation") or ""):
                mprim.CreateAttribute("parIK:collisionApproxOverride", Sdf.ValueTypeNames.String).Set(col_approx)

    used_joint_names: set = set()
    joint_paths: dict[str, str] = {}
    joint_limits_rl: list[dict] = []
    joint_order_rl: list[str] = []
    tree_entries, closure_entries, closure_records = _plan_closure_friendly_joints(m, base_hint, ee_hint, driver_ids)
    ordered_entries = [(j, etype, False) for j, etype in tree_entries] + list(closure_entries)
    closure_records_by_id = {rec["joint_id"]: rec for rec in closure_records}
    for idx_j, (j, etype, converted) in enumerate(ordered_entries):
        raw_jid = (j.id or "").rstrip("/").split("/")[-1]
        src = raw_jid if (raw_jid and raw_jid.isascii() and not raw_jid.startswith("__")) else (j.name or "joint")
        jname = _unique_name(_safe_identifier(src, "joint"), used_joint_names)
        jpath = f"/World/Joints/{jname}"
        joint_paths[j.id] = jpath
        if etype == "revolute":
            obj = UsdPhysics.RevoluteJoint.Define(stage, jpath)
        elif etype == "prismatic":
            obj = UsdPhysics.PrismaticJoint.Define(stage, jpath)
        elif etype == "spherical":
            obj = UsdPhysics.SphericalJoint.Define(stage, jpath)
        else:
            obj = UsdPhysics.FixedJoint.Define(stage, jpath)
        prim = obj.GetPrim()
        prim.CreateAttribute("parIK:displayName", Sdf.ValueTypeNames.String).Set(str(j.name))
        is_driver = j.id in driver_ids
        if is_driver:
            prim.CreateAttribute("parIK:isDriver", Sdf.ValueTypeNames.Bool).Set(True)
        if converted:
            # 闭环转动副按球副（点闭合）导出，供 SimReady/MuJoCo 转成 <connect> 等式约束
            prim.CreateAttribute("parIK:closurePoint", Sdf.ValueTypeNames.Bool).Set(True)
            prim.CreateAttribute("parIK:originalType", Sdf.ValueTypeNames.String).Set("revolute")
            rec = closure_records_by_id.get(j.id)
            if rec is not None:
                rec["joint_path"] = jpath
            # 球副只有点锚定，不需要把局部系旋转到 +Z；原样写锚点即可
            T0, T1, axis_tok = j.T0, j.T1, "Z"
        else:
            T0, T1, axis_tok = _canonicalize_joint_frame(j)

        # body rels
        b0p = body_paths.get(j.body0, "")
        b1p = body_paths.get(j.body1, "")
        rel0 = prim.CreateRelationship("physics:body0")
        rel1 = prim.CreateRelationship("physics:body1")
        if b0p:
            rel0.SetTargets([Sdf.Path(b0p)])
        if b1p:
            rel1.SetTargets([Sdf.Path(b1p)])
        rec = closure_records_by_id.get(j.id)
        if rec is not None:
            rec["joint_path"] = jpath

        pos0, rot0 = _pose_attrs(T0)
        pos1, rot1 = _pose_attrs(T1)
        prim.CreateAttribute("physics:localPos0", Sdf.ValueTypeNames.Point3f).Set(pos0)
        prim.CreateAttribute("physics:localRot0", Sdf.ValueTypeNames.Quatf).Set(rot0)
        prim.CreateAttribute("physics:localPos1", Sdf.ValueTypeNames.Point3f).Set(pos1)
        prim.CreateAttribute("physics:localRot1", Sdf.ValueTypeNames.Quatf).Set(rot1)

        if etype in ("revolute", "prismatic"):
            prim.CreateAttribute("physics:axis", Sdf.ValueTypeNames.Token).Set(axis_tok)
            if np.isfinite(j.lower):
                val = math.degrees(j.lower) if etype == "revolute" else float(j.lower)
                prim.CreateAttribute("physics:lowerLimit", Sdf.ValueTypeNames.Float).Set(float(val))
            if np.isfinite(j.upper):
                val = math.degrees(j.upper) if etype == "revolute" else float(j.upper)
                prim.CreateAttribute("physics:upperLimit", Sdf.ValueTypeNames.Float).Set(float(val))
            joint_order_rl.append(jpath)
            joint_limits_rl.append(
                {
                    "joint_path": jpath,
                    "type": etype,
                    "lower": float(j.lower) if np.isfinite(j.lower) else None,
                    "upper": float(j.upper) if np.isfinite(j.upper) else None,
                    "unit": "rad" if etype == "revolute" else "m",
                    "is_driver": bool(is_driver),
                }
            )
        # ---- 驱动件：位置驱动 DriveAPI（RL 动作接口 = 驱动目标位置） ----
        if is_driver and etype in ("revolute", "prismatic"):
            inst = "angular" if etype == "revolute" else "linear"
            drv = UsdPhysics.DriveAPI.Apply(prim, inst)
            per_joint = (j.meta or {}).get("drive") if isinstance(j.meta, dict) else None
            if etype == "revolute":
                k = float((per_joint or {}).get("stiffness", phys_cfg.get("revolute_stiffness", 20.0)))
                c = float((per_joint or {}).get("damping", phys_cfg.get("revolute_damping", 2.0)))
                fmax = float((per_joint or {}).get("max_force", phys_cfg.get("revolute_max_force", 100.0)))
            else:
                k = float((per_joint or {}).get("stiffness", phys_cfg.get("prismatic_stiffness", 2000.0)))
                c = float((per_joint or {}).get("damping", phys_cfg.get("prismatic_damping", 100.0)))
                fmax = float((per_joint or {}).get("max_force", phys_cfg.get("prismatic_max_force", 500.0)))
            drv.CreateTypeAttr("force")
            drv.CreateStiffnessAttr(k)
            drv.CreateDampingAttr(c)
            drv.CreateMaxForceAttr(fmax)
            drv.CreateTargetPositionAttr(0.0)
            drv.CreateTargetVelocityAttr(0.0)
            prim.CreateAttribute("parIK:driveInstance", Sdf.ValueTypeNames.String).Set(inst)

    # ---- 基座固定到世界（避免 RL 训练时静平台自由漂浮；重读时自动跳过） ----
    if base_hint in m.bodies and not m.bodies[base_hint].is_world:
        already_anchored = any(
            (j.body0 == base_hint and j.body1 == WORLD_ID) or (j.body1 == base_hint and j.body0 == WORLD_ID)
            for j in m.joints
        )
        if not already_anchored:
            anchor_name = _unique_name("WorldFix_" + _safe_identifier(str(base_hint).rstrip("/").split("/")[-1], "base"), used_joint_names)
            apath = f"/World/Joints/{anchor_name}"
            aobj = UsdPhysics.FixedJoint.Define(stage, apath)
            aprim = aobj.GetPrim()
            aprim.CreateAttribute("parIK:displayName", Sdf.ValueTypeNames.String).Set("世界锚定 · 静平台固定副")
            aprim.CreateAttribute("parIK:autoWorldAnchor", Sdf.ValueTypeNames.Bool).Set(True)
            arel1 = aprim.CreateRelationship("physics:body1")
            arel1.SetTargets([Sdf.Path(body_paths[base_hint])])
            T0a = np.eye(4)
            T1a = inv_T(m.bodies[base_hint].rest_pose)
            p0a, r0a = _pose_attrs(T0a)
            p1a, r1a = _pose_attrs(T1a)
            aprim.CreateAttribute("physics:localPos0", Sdf.ValueTypeNames.Point3f).Set(p0a)
            aprim.CreateAttribute("physics:localRot0", Sdf.ValueTypeNames.Quatf).Set(r0a)
            aprim.CreateAttribute("physics:localPos1", Sdf.ValueTypeNames.Point3f).Set(p1a)
            aprim.CreateAttribute("physics:localRot1", Sdf.ValueTypeNames.Quatf).Set(r1a)

    # ---- parIK hints ----
    root_prim.CreateAttribute("parIK:base", Sdf.ValueTypeNames.String).Set(body_paths.get(base_hint, ""))
    if ee_hint:
        root_prim.CreateAttribute("parIK:ee", Sdf.ValueTypeNames.String).Set(body_paths.get(ee_hint, ""))
    driver_paths = [joint_paths[d] for d in driver_ids if d in joint_paths]
    if driver_paths:
        root_prim.CreateAttribute("parIK:drivers", Sdf.ValueTypeNames.String).Set(json.dumps(driver_paths))

    # ---- 物理/RL 元数据（便于 Isaac Sim / Isaac Lab / 其他 USD 物理工具直接读取） ----
    root_prim.CreateAttribute("parIK:physics:collisionApproximation", Sdf.ValueTypeNames.String).Set(
        str(phys_cfg.get("collision_approximation") or "convexHull")
    )
    root_prim.CreateAttribute("parIK:physics:selfCollision", Sdf.ValueTypeNames.Bool).Set(
        bool(phys_cfg.get("self_collision", False))
    )
    rl_fps = float(phys_cfg.get("rl_fps", 60.0))
    root_prim.CreateAttribute("parIK:physics:rlFps", Sdf.ValueTypeNames.Float).Set(rl_fps)
    # PhysX 常见自定义属性：关闭自碰撞（并联闭环相邻杆件避免数值爆炸）
    root_prim.CreateAttribute("physxArticulation:enabledSelfCollisions", Sdf.ValueTypeNames.Bool).Set(
        bool(phys_cfg.get("self_collision", False))
    )

    driver_limits = []
    for d in driver_ids:
        dj = next((x for x in m.joints if x.id == d), None)
        if dj is None:
            continue
        driver_limits.append(
            {
                "joint_path": joint_paths.get(d),
                "type": dj.type,
                "lower": float(dj.lower) if np.isfinite(dj.lower) else None,
                "upper": float(dj.upper) if np.isfinite(dj.upper) else None,
                "unit": "rad" if dj.type == "revolute" else "m",
            }
        )
    rl_meta = {
        "parIK:rl:version": "1.0",
        "parIK:rl:articulationRoot": "/World",
        "parIK:rl:base": body_paths.get(base_hint, ""),
        "parIK:rl:ee": body_paths.get(ee_hint, "") if ee_hint else "",
        "parIK:rl:actionSpace": "driver_position_targets",
        "parIK:rl:actionDim": len(driver_ids),
        "parIK:rl:controlMode": "UsdPhysics.DriveAPI position drive",
        "parIK:rl:obsSpace": "joint_positions[jointOrder]+joint_velocities[jointOrder]+ee_pose[7]",
        "parIK:rl:dt": 1.0 / rl_fps if rl_fps > 0 else 1.0 / 60.0,
        "parIK:rl:units": "SI (m, kg, s, rad)",
        "parIK:rl:gravity": [float(grav[0]), float(grav[1]), float(grav[2])],
        "parIK:rl:massSource": "per-link parIK:massSource / parIK:material / parIK:density on /World/Bodies/* (step config or cad_brep / mesh_polyhedron / usd_mass_api / urdf_inertial / user_override_mass)",
        "parIK:physics:paramsSource": "custom USD export parameters (independent of mechanism physics)" if str(physics_source) == "custom" else "mechanism physics parameters (physics card / imported defaults)",
    }
    for k, v in rl_meta.items():
        if isinstance(v, (list, tuple)):
            root_prim.CreateAttribute(k, Sdf.ValueTypeNames.Double3).Set(Gf.Vec3d(*[float(x) for x in v]))
        elif isinstance(v, bool):
            root_prim.CreateAttribute(k, Sdf.ValueTypeNames.Bool).Set(v)
        elif isinstance(v, int):
            root_prim.CreateAttribute(k, Sdf.ValueTypeNames.Int).Set(v)
        elif isinstance(v, float):
            root_prim.CreateAttribute(k, Sdf.ValueTypeNames.Double).Set(v)
        else:
            root_prim.CreateAttribute(k, Sdf.ValueTypeNames.String).Set(str(v))
    root_prim.CreateAttribute("parIK:rl:driverOrder", Sdf.ValueTypeNames.String).Set(json.dumps(driver_ids))
    root_prim.CreateAttribute("parIK:rl:driverJointPaths", Sdf.ValueTypeNames.String).Set(json.dumps(driver_paths))
    root_prim.CreateAttribute("parIK:rl:driverLimits", Sdf.ValueTypeNames.String).Set(json.dumps(driver_limits))
    root_prim.CreateAttribute("parIK:rl:jointOrder", Sdf.ValueTypeNames.String).Set(json.dumps(joint_order_rl))
    root_prim.CreateAttribute("parIK:rl:jointLimits", Sdf.ValueTypeNames.String).Set(json.dumps(joint_limits_rl))
    root_prim.CreateAttribute("parIK:closureJoints", Sdf.ValueTypeNames.String).Set(json.dumps(closure_records))
    root_prim.CreateAttribute("parIK:rl:linkMassesKg", Sdf.ValueTypeNames.String).Set(json.dumps(body_masses))
    if ee_hint:
        # 末端刚体惯量，便于 RL 计算末端负载/奖励
        ee_meta = m.bodies[ee_hint].meta or {}
        root_prim.CreateAttribute("parIK:rl:eeMassKg", Sdf.ValueTypeNames.Float).Set(float(ee_meta.get("mass_kg") or 0.0))
    root_prim.CreateAttribute("parIK:rl:ready", Sdf.ValueTypeNames.Bool).Set(True)

    stage.GetRootLayer().Save()
    return os.path.abspath(path)