# -*- coding: utf-8 -*-
"""mass_props.py — 刚体质量属性（质量 / 质心 / 惯量张量）计算。

来源分三类，均在 body.meta 中如实标注 mass_source：
  * "cad_brep"        STEP B-rep 由 OCCT GProp 精确积分体积/质心/惯量，再乘材料密度
  * "usd_mass_api"    直接读取 USD 中已写入的 MassAPI 参数
  * "mesh_polyhedron" 对封闭三角网格做有符号四面体积分（视觉网格体积 × 密度）
  * "bbox_estimate"   网格不封闭/退化时的包围盒近似（不推荐，仅兜底）
  * "user_override"   用户直接指定质量

内部单位：kg, m, kg·m²；惯量张量在 body 局部坐标系、关于质心。
"""
from __future__ import annotations

import math
from typing import Any, Optional

import numpy as np

from .math3d import quat_wxyz_to_rot, rot_to_quat_wxyz

# 常用工程材料密度 kg/m³（前端按 金属 / 复合材料·无机 / 工程塑料·弹性体 分组展示）
MATERIALS: dict[str, dict[str, Any]] = {
    # —— 金属材料 ——
    "aluminum": {"cn": "铝合金 6061", "density": 2700.0},
    "aluminum_7075": {"cn": "铝合金 7075", "density": 2810.0},
    "steel": {"cn": "碳钢 45", "density": 7850.0},
    "stainless": {"cn": "不锈钢 304", "density": 7930.0},
    "cast_iron": {"cn": "灰铸铁 HT250", "density": 7200.0},
    "titanium": {"cn": "钛合金 TC4", "density": 4500.0},
    "magnesium": {"cn": "镁合金 AZ31B", "density": 1780.0},
    "copper": {"cn": "纯铜 T2", "density": 8960.0},
    "brass": {"cn": "黄铜 H62", "density": 8500.0},
    # —— 复合材料 / 无机 ——
    "carbon_fiber": {"cn": "碳纤维复合材料", "density": 1600.0},
    "glass": {"cn": "玻璃", "density": 2500.0},
    "fr4": {"cn": "FR4 环氧板", "density": 1850.0},
    # —— 工程塑料 / 弹性体 ——
    "abs": {"cn": "ABS 工程塑料", "density": 1050.0},
    "pla": {"cn": "PLA 3D 打印", "density": 1240.0},
    "nylon": {"cn": "尼龙 PA66", "density": 1140.0},
    "pom": {"cn": "POM 赛钢", "density": 1410.0},
    "peek": {"cn": "PEEK", "density": 1320.0},
    "pc": {"cn": "PC 聚碳酸酯", "density": 1200.0},
    "pmma": {"cn": "亚克力 PMMA", "density": 1190.0},
    "rubber": {"cn": "橡胶", "density": 1100.0},
}

DEFAULT_MATERIAL = "aluminum"
DEFAULT_DENSITY = MATERIALS[DEFAULT_MATERIAL]["density"]


def resolve_material(material: Optional[str], density: Optional[float] = None) -> tuple[str, float]:
    """返回 (标准化材料名, 密度 kg/m³)。density 显式给出时优先。"""
    mat = str(material or DEFAULT_MATERIAL).strip().lower()
    if mat in MATERIALS:
        rho = float(MATERIALS[mat]["density"])
    else:
        # 允许直接传 "2700" 之类的字符串或未知材料名：未知材料保留名称、密度回退默认
        rho = DEFAULT_DENSITY
        mat = mat or DEFAULT_MATERIAL
    if density is not None:
        try:
            d = float(density)
            if math.isfinite(d) and d > 0:
                rho = d
        except Exception:
            pass
    return mat, rho


def _bbox_estimate(vertices: np.ndarray, faces: np.ndarray):
    lo = vertices.min(axis=0)
    hi = vertices.max(axis=0)
    d = np.maximum(hi - lo, 1e-6)
    vol = float(d[0] * d[1] * d[2])
    centroid = 0.5 * (lo + hi)
    m = vol
    # 长方体关于质心的惯量
    I = m / 12.0 * np.diag([d[1] ** 2 + d[2] ** 2, d[0] ** 2 + d[2] ** 2, d[0] ** 2 + d[1] ** 2])
    return vol, centroid, I


def polyhedron_mass_props(vertices, faces) -> dict:
    """对三角网格做四面体分解，计算 体积 / 质心 / 单位密度惯量张量(关于质心)。

    即使网格顶点未焊接（CAD 分面三角化常见），只要三角形朝向整体一致仍可精确积分。
    """
    V = np.asarray(vertices, dtype=float).reshape(-1, 3)
    F = np.asarray(faces, dtype=np.int64).reshape(-1, 3)
    if len(V) < 4 or len(F) < 4:
        return {"ok": False, "reason": "empty mesh"}
    # 平移到包围盒中心，降低大坐标数值抵消误差
    c0 = 0.5 * (V.min(axis=0) + V.max(axis=0))
    P = V - c0
    a = P[F[:, 0]]
    b = P[F[:, 1]]
    c = P[F[:, 2]]
    vol6 = np.einsum("ij,ij->i", a, np.cross(b, c))
    vols = vol6 / 6.0
    signed_vol = float(np.sum(vols))
    flip = 1.0
    if signed_vol < 0:
        flip = -1.0
        vols = -vols
        signed_vol = -signed_vol
    if signed_vol < 1e-15:
        vol, com, I = _bbox_estimate(V, F)
        return {
            "ok": True, "method": "bbox_estimate", "volume_m3": vol, "centroid": com,
            "inertia_m5_at_com": I, "winding": "flat_or_degenerate",
        }
    # 一阶矩 / 二阶矩（∫ x dV, ∫ x x^T dV）
    s = a + b + c
    first = np.einsum("i,ij->j", vols, s) / 4.0
    outer_s = np.einsum("ij,ik->ijk", s, s)
    aa = np.einsum("ij,ik->ijk", a, a)
    bb = np.einsum("ij,ik->ijk", b, b)
    cc = np.einsum("ij,ik->ijk", c, c)
    second = np.einsum("i,ijk->jk", vols / 20.0, outer_s + aa + bb + cc)
    first *= flip
    second *= flip
    com_shift = first / signed_vol
    centroid = com_shift + c0
    C = second - signed_vol * np.outer(com_shift, com_shift)
    C = 0.5 * (C + C.T)
    inertia = np.trace(C) * np.eye(3) - C
    inertia = 0.5 * (inertia + inertia.T)
    # 合理性检查：惯量必须正定；否则回退 bbox
    eig = np.linalg.eigvalsh(inertia)
    if not np.all(np.isfinite(inertia)) or float(np.min(eig)) < -1e-12:
        vol, com, I = _bbox_estimate(V, F)
        return {
            "ok": True, "method": "bbox_estimate", "volume_m3": vol, "centroid": com,
            "inertia_m5_at_com": I, "winding": "invalid_inertia_fallback",
        }
    return {
        "ok": True,
        "method": "mesh_polyhedron",
        "volume_m3": signed_vol,
        "centroid": centroid,
        "inertia_m5_at_com": inertia,
        "winding": "outward" if flip > 0 else "inward_flipped",
    }


def make_mass_props(volume_m3: float, centroid, inertia_m5: np.ndarray, density: float, material: str, source: str, extra: Optional[dict] = None) -> dict:
    """把单位密度体积属性换算为实际质量属性。"""
    rho = float(density)
    vol = float(volume_m3)
    mass = rho * vol
    I = rho * np.asarray(inertia_m5, dtype=float).reshape(3, 3)
    I = 0.5 * (I + I.T)
    out = {
        "mass_kg": float(mass),
        "volume_m3": float(vol),
        "density_kg_m3": rho,
        "material": str(material or DEFAULT_MATERIAL),
        "com_m": [float(x) for x in np.asarray(centroid, dtype=float).reshape(3)],
        "inertia_kg_m2": I.tolist(),
        "mass_source": source,
    }
    if extra:
        out.update(extra)
    return out


def principal_inertia(inertia: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """对称惯量张量 → (主惯量升序 (3,), 主轴旋转矩阵 R columns=主轴 in body frame)。"""
    I = np.asarray(inertia, dtype=float).reshape(3, 3)
    I = 0.5 * (I + I.T)
    w, R = np.linalg.eigh(I)
    # 固定右手系
    if np.linalg.det(R) < 0:
        R[:, 2] *= -1.0
    w = np.maximum(w, 1e-12)
    return w, R


def inertia_from_principal(diag_inertia, principal_axes_quat_wxyz) -> np.ndarray:
    d = np.asarray(diag_inertia, dtype=float).reshape(3)
    R = quat_wxyz_to_rot(np.asarray(principal_axes_quat_wxyz, dtype=float).reshape(4))
    I = R @ np.diag(d) @ R.T
    return 0.5 * (I + I.T)


def quat_from_principal(R: np.ndarray) -> np.ndarray:
    return rot_to_quat_wxyz(np.asarray(R, dtype=float))


def combine_parts_mass_props(parts: list[dict], origin=None) -> Optional[dict]:
    """合并多个部件（每项含 density、volume_m3、centroid_m、inertia_m5_at_com，世界/CAD 轴）。

    返回关于总质心的质量属性（惯性轴仍为世界/CAD 轴），质心平移到 origin 局部坐标。
    """
    items = []
    for p in parts or []:
        if not p:
            continue
        try:
            rho = float(p.get("density_kg_m3"))
            vol = float(p["volume_m3"])
            com = np.asarray(p["centroid_m"], dtype=float).reshape(3)
            I5 = np.asarray(p["inertia_m5_at_com"], dtype=float).reshape(3, 3)
        except Exception:
            continue
        if not (math.isfinite(rho) and rho > 0 and math.isfinite(vol) and vol > 0):
            continue
        items.append((rho * vol, com, rho * I5))
    if not items:
        return None
    total_m = float(sum(it[0] for it in items))
    if total_m <= 0:
        return None
    com_total = sum(it[0] * it[1] for it in items) / total_m
    I_total = np.zeros((3, 3), dtype=float)
    for m, com, Icom in items:
        d = com - com_total
        I_total += Icom + m * (float(d @ d) * np.eye(3) - np.outer(d, d))
    I_total = 0.5 * (I_total + I_total.T)
    if origin is not None:
        com_local = com_total - np.asarray(origin, dtype=float).reshape(3)
    else:
        com_local = com_total
    return {
        "mass_kg": total_m,
        "com_m": com_local,
        "inertia_kg_m2": I_total,
    }


def compute_body_from_mesh(body, density: float, material: str, source: str = "mesh_polyhedron") -> dict:
    """对 body.mesh 计算质量属性并返回写入 body.meta 的字段。"""
    if body.mesh is None or len(body.mesh.vertices) == 0 or len(body.mesh.faces) == 0:
        # 无网格：极小占位质量，避免 USD 物理失效
        I = np.eye(3) * 1e-6
        return make_mass_props(1e-9, [0, 0, 0], I, max(density, 1.0), material, "placeholder_no_mesh")
    props = polyhedron_mass_props(body.mesh.vertices, body.mesh.faces)
    method = props.get("method", source)
    if not props.get("ok"):
        lo, hi = body.mesh.bbox()
        d = np.maximum(hi - lo, 1e-6)
        vol = float(d[0] * d[1] * d[2])
        com = 0.5 * (lo + hi)
        I5 = vol / 12.0 * np.diag([d[1] ** 2 + d[2] ** 2, d[0] ** 2 + d[2] ** 2, d[0] ** 2 + d[1] ** 2])
        method = "bbox_estimate"
    else:
        vol = float(props["volume_m3"])
        com = np.asarray(props["centroid"], dtype=float)
        I5 = np.asarray(props["inertia_m5_at_com"], dtype=float)
    return make_mass_props(vol, com, I5, density, material, method)


def apply_body_mass_meta(body, density: Optional[float] = None, material: Optional[str] = None, force: bool = False) -> dict:
    """确保 body.meta 带质量属性；force=True 时按新密度重算网格质量。"""
    meta = body.meta
    if not force and meta.get("mass_kg") and meta.get("inertia_kg_m2") is not None and density is None:
        return meta
    prev_density = meta.get("density_kg_m3") if isinstance(meta.get("density_kg_m3"), (int, float)) else None
    mat_name, rho = resolve_material(material if material is not None else meta.get("material"), density if density is not None else prev_density)
    props = compute_body_from_mesh(body, rho, mat_name)
    meta.update(props)
    return meta


def ensure_mech_mass_properties(mech, default_material: str = DEFAULT_MATERIAL) -> None:
    """为机构内所有非世界刚体补齐质量属性（已有的不覆盖）。"""
    default_mat, default_rho = resolve_material(default_material)
    for b in mech.bodies.values():
        if b.is_world:
            continue
        if b.meta.get("mass_kg") is not None and b.meta.get("inertia_kg_m2") is not None:
            continue
        mat_name = b.meta.get("material") or default_mat
        _, rho = resolve_material(mat_name, b.meta.get("density_kg_m3"))
        props = compute_body_from_mesh(b, rho, mat_name)
        b.meta.update(props)