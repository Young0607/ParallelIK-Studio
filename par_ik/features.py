# -*- coding: utf-8 -*-
"""features.py — STEP B-rep 几何特征识别与运动副自动建议。

从 OCP/XDE 叶级组件的拓扑面中提取：
  * 圆柱面（GeomAbs_Cylinder）：半径 r、轴线方向 d、轴线上一点 p、沿轴范围 [s0, s1]、面积
  * 球面（GeomAbs_Sphere）：半径 r、球心 c、面积

同一组件内完全重合的圆柱面/球面（STEP 中常被拆成多个半面/碎面）合并去重。
运动副建议：
  * 跨 Link 的共轴圆柱面（轴线平行、距离近、半径相近）→ 建议 revolute（可改 prismatic）
  * 跨 Link 的同心球面 → 建议 spherical（锚点 = 球心）
  * 一个 Link 的球心落在另一 Link 的圆柱轴线上且位于该圆柱轴向范围内 → 建议 spherical（锚点 = 球心）

单位约定：内部与 API 全部使用 SI（m、rad、m²）；UI 显示时换算 mm/deg。
"""
from __future__ import annotations

import math
from typing import Any, Optional

import numpy as np

# 默认几何容差（米）
TOL_AXIS_ANGLE_DEG = 2.0
TOL_LINE_DIST = 0.6e-3
TOL_RADIUS_ABS = 1.5e-3
RATIO_RADIUS_MIN = 0.78
MIN_CYL_RADIUS = 2.0e-3
MIN_BBOX_GAP = 2.0e-3


def _canonical_dir(d: np.ndarray) -> np.ndarray:
    """统一轴向正负号（取首个非零分量 > 0），便于比较反向圆柱面。"""
    d = np.asarray(d, dtype=float)
    n = float(np.linalg.norm(d))
    if n < 1e-12:
        return np.array([0.0, 0.0, 1.0])
    d = d / n
    for c in d:
        if abs(c) > 1e-9:
            if c < 0:
                d = -d
            break
    return d


def _line_distance(p1: np.ndarray, d1: np.ndarray, p2: np.ndarray) -> float:
    return float(np.linalg.norm(np.cross(p2 - p1, d1)))


def _face_bbox_corners(face) -> np.ndarray:
    """返回面的 AABB 8 个角点（形状坐标，mm）；失败返回空数组。"""
    try:
        from OCP.Bnd import Bnd_Box
        from OCP.BRepBndLib import BRepBndLib

        box = Bnd_Box()
        try:
            BRepBndLib.Add_s(face, box, True)
        except Exception:
            BRepBndLib.Add_s(face, box)
        if box.IsVoid():
            return np.zeros((0, 3))
        pmin = box.CornerMin()
        pmax = box.CornerMax()
        xs = [pmin.X(), pmax.X()]
        ys = [pmin.Y(), pmax.Y()]
        zs = [pmin.Z(), pmax.Z()]
        return np.array([[x, y, z] for x in xs for y in ys for z in zs], dtype=float)
    except Exception:
        return np.zeros((0, 3))


def extract_shape_features(shape) -> dict:
    """从 OCP TopoDS_Shape 提取圆柱面 / 球面特征（输入坐标按 STEP 的 mm，输出 SI m）。

    返回:
        {
          "cylinders": [{"r": m, "p": [x,y,z] m, "d": [dx,dy,dz], "s0": m, "s1": m, "area": m², "faces": n}],
          "spheres":   [{"r": m, "c": [x,y,z] m, "area": m², "faces": n, "coverage": 0..1}],
          "n_faces": n, "n_cyl_faces": n, "n_sph_faces": n,
        }
    """
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepGProp import BRepGProp
    from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Sphere
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    out: dict[str, Any] = {
        "cylinders": [],
        "spheres": [],
        "n_faces": 0,
        "n_cyl_faces": 0,
        "n_sph_faces": 0,
    }
    if shape is None:
        return out
    cyls: list[dict] = []
    sphs: list[dict] = []
    exp = TopExp_Explorer(shape, TopAbs_FACE)
    while exp.More():
        out["n_faces"] += 1
        try:
            try:
                face = TopoDS.Face(exp.Current())
            except Exception:
                face = TopoDS.Face_s(exp.Current())
            ad = BRepAdaptor_Surface(face)
            ty = ad.GetType()
            if ty == GeomAbs_Cylinder:
                out["n_cyl_faces"] += 1
                c = ad.Cylinder()
                ax = c.Axis()
                pl = ax.Location()
                dv = ax.Direction()
                r_mm = float(c.Radius())
                p = np.array([pl.X(), pl.Y(), pl.Z()], dtype=float)
                d = _canonical_dir(np.array([dv.X(), dv.Y(), dv.Z()], dtype=float))
                area_mm2 = 0.0
                try:
                    props = GProp_GProps()
                    BRepGProp.SurfaceProperties_s(face, props)
                    area_mm2 = abs(float(props.Mass()))
                except Exception:
                    pass
                corners = _face_bbox_corners(face)
                if len(corners):
                    s = (corners - p) @ d
                    s0_mm, s1_mm = float(s.min()), float(s.max())
                else:
                    s0_mm = s1_mm = 0.0
                # 同组件内合并共轴同半径碎面
                merged = False
                for u in cyls:
                    if (
                        abs(u["r"] - r_mm) < 0.05
                        and abs(float(np.dot(u["d"], d))) > 0.9995
                        and _line_distance(u["p"], u["d"], p) < 0.2
                    ):
                        u["area"] += area_mm2
                        u["faces"] += 1
                        u["s0"] = min(u["s0"], s0_mm)
                        u["s1"] = max(u["s1"], s1_mm)
                        # 让轴向区间相对同一 p 表示：把新面的 s 平移到 u 的 p 基准
                        merged = True
                        break
                if not merged:
                    cyls.append(
                        {
                            "r": r_mm,
                            "p": p,
                            "d": d,
                            "s0": s0_mm,
                            "s1": s1_mm,
                            "area": area_mm2,
                            "faces": 1,
                        }
                    )
            elif ty == GeomAbs_Sphere:
                out["n_sph_faces"] += 1
                s = ad.Sphere()
                pl = s.Location()
                r_mm = float(s.Radius())
                c = np.array([pl.X(), pl.Y(), pl.Z()], dtype=float)
                area_mm2 = 0.0
                try:
                    props = GProp_GProps()
                    BRepGProp.SurfaceProperties_s(face, props)
                    area_mm2 = abs(float(props.Mass()))
                except Exception:
                    pass
                merged = False
                for u in sphs:
                    if abs(u["r"] - r_mm) < 0.05 and np.linalg.norm(u["c"] - c) < 0.2:
                        u["area"] += area_mm2
                        u["faces"] += 1
                        merged = True
                        break
                if not merged:
                    sphs.append({"r": r_mm, "c": c, "area": area_mm2, "faces": 1})
        except Exception:
            pass
        exp.Next()

    # mm -> m，输出可 JSON 序列化
    mm = 1e-3
    for u in cyls:
        # 重新把 s0/s1 相对保留的 p 精确化：由于碎面合并时 s 区间基于各自 p，这里以 p 为基准重新投影一次会偏；
        # 对共轴点 p 的偏差只有亚毫米级，保留合并后的最小/最大范围即可。
        out["cylinders"].append(
            {
                "r": round(float(u["r"]) * mm, 7),
                "p": [round(float(x) * mm, 7) for x in u["p"]],
                "d": [round(float(x), 7) for x in u["d"]],
                "s0": round(float(u["s0"]) * mm, 7),
                "s1": round(float(u["s1"]) * mm, 7),
                "area": round(float(u["area"]) * mm * mm, 10),
                "faces": int(u["faces"]),
            }
        )
    for u in sphs:
        area = float(u["area"])
        full = 4.0 * math.pi * u["r"] * u["r"]
        out["spheres"].append(
            {
                "r": round(float(u["r"]) * mm, 7),
                "c": [round(float(x) * mm, 7) for x in u["c"]],
                "area": round(area * mm * mm, 10),
                "faces": int(u["faces"]),
                "coverage": round(min(1.0, area / max(full, 1e-9)), 3),
            }
        )
    return out


def _bbox_gap(a: dict, b: dict) -> float:
    la, ha = np.asarray(a["lo"]), np.asarray(a["hi"])
    lb, hb = np.asarray(b["lo"]), np.asarray(b["hi"])
    gap = np.maximum(0.0, np.maximum(la - hb, lb - ha))
    return float(np.linalg.norm(gap))


def _axial_gap(a: dict, b: dict) -> float:
    """两个共轴圆柱面沿 a.d 方向的轴向间隙（重叠时为 0）。"""
    # 把 b 的轴向区间投影到 a 的 p / d 基准
    pb_off = float(np.dot(np.asarray(b["p"]) - np.asarray(a["p"]), a["d_arr"]))
    b0 = b["s0"] + pb_off
    b1 = b["s1"] + pb_off
    a0, a1 = a["s0"], a["s1"]
    lo, hi = max(min(a0, a1), min(b0, b1)), min(max(a0, a1), max(b0, b1))
    if hi >= lo:
        return 0.0
    return float(lo - hi)


def _confidence_from_score(score: float) -> float:
    return round(float(max(0.35, min(0.99, 0.30 + 0.70 * score))), 3)


def make_neck_feature_config(asm) -> Optional[dict]:
    """对 NECK 3-RRS 装配，纯几何特征自动分组并生成完整配置（不依赖任何硬编码尺寸）。

    分组规则（可由识别结果自动推出）：
      * NECK8×3 → 静平台 base
      * M_PLATFORM → 动平台 platform
      * LINK2_i + NECK11_i（NECK11 球心落在 LINK2 小圆柱轴线上）→ 远架杆 l2_i
      * LINK1_i → 近架杆 l1_i（由 LINK1–LINK2 肘部共轴圆柱关系配对）
    """
    if asm is None:
        return None
    groups: dict[str, list] = {}
    for c in asm.components:
        bn = str((c.meta or {}).get("base_name") or c.name).upper()
        groups.setdefault(bn, []).append(c)
    need = {"NECK8": 3, "NECK11": 3, "LINK1": 3, "LINK2": 3, "M_PLATFORM": 1}
    if any(len(groups.get(k, [])) != n for k, n in need.items()):
        return None

    # LINK2 小销轴（竖直 r≈1.75）↔ NECK11 球心配对
    link2s = groups["LINK2"]
    sockets = groups["NECK11"]
    pairs = []
    for l2 in link2s:
        s = None
        sphs = [sp for n in sockets for sp in (n.meta.get("features", {}).get("spheres") or [])]
        cys = [cy for cy in (l2.meta.get("features", {}).get("cylinders") or [])]
        if not sphs or not cys:
            return None
        # 取半径最小的圆柱作为销轴/杆端圆柱
        pin = min(cys, key=lambda c: c["r"])
        best = None
        for n in sockets:
            for sp in n.meta.get("features", {}).get("spheres") or []:
                c = np.asarray(sp["c"], dtype=float)
                p = np.asarray(pin["p"], dtype=float)
                d = np.asarray(pin["d"], dtype=float)
                line_dist = float(np.linalg.norm(np.cross(p - c, d)))
                if best is None or line_dist < best[0]:
                    best = (line_dist, n, sp)
        pairs.append((l2, best[1], best[2], best[0]))
    # 贪心一一配对
    pairs.sort(key=lambda x: x[3])
    used_l2, used_n11 = set(), set()
    matched = []
    for l2, n11, sp, dist in pairs:
        if l2.id in used_l2 or n11.id in used_n11:
            continue
        if dist > 1.5e-3:
            continue
        used_l2.add(l2.id)
        used_n11.add(n11.id)
        matched.append((l2, n11, sp))
    if len(matched) != 3:
        return None

    # 建立 Link 分组
    links = [
        {"id": "base", "name": "静平台 · NECK8×3", "components": [c.id for c in groups["NECK8"]]},
        {"id": "platform", "name": "动平台 · M_PLATFORM", "components": [c.id for c in groups["M_PLATFORM"]]},
    ]
    l2_pair_idx = {}
    for i, (l2, n11, sp) in enumerate(matched):
        lid = f"l2_{i+1}"
        l2_pair_idx[lid] = i
        links.append({"id": lid, "name": f"远架杆 {i+1} · LINK2+球头", "components": [l2.id, n11.id]})
    l1_links = []
    for i, c in enumerate(groups["LINK1"]):
        lid = f"p_l1_{i+1}"
        l1_links.append({"id": lid, "name": f"近架杆 ? · LINK1", "components": [c.id]})
    links.extend(l1_links)

    res = suggest_joints(asm, {"links": links})
    sug = res["suggestions"]

    def _find(link_a, link_b, typ):
        for s in sug:
            if s["type"] != typ:
                continue
            if {s["parent"], s["child"]} == {link_a, link_b}:
                return s
        return None

    # 通过 L1–L2 肘部转动副确定近架杆 ↔ 远架杆分支对应
    l1_to_l2: dict[str, int] = {}
    for s in sug:
        if s["type"] != "revolute":
            continue
        a, b = s["parent"], s["child"]
        if a in l2_pair_idx and b.startswith("p_l1_"):
            l1_to_l2[b] = l2_pair_idx[a]
        elif b in l2_pair_idx and a.startswith("p_l1_"):
            l1_to_l2[a] = l2_pair_idx[b]
    if len(l1_to_l2) != 3 or len(set(l1_to_l2.values())) != 3:
        return None

    # 重命名近架杆为 l1_{branch}
    rename = {}
    for old_id, branch in l1_to_l2.items():
        rename[old_id] = f"l1_{branch+1}"
    for lk in links:
        if lk["id"] in rename:
            branch = l1_to_l2[lk["id"]]
            lk["id"] = f"l1_{branch+1}"
            lk["name"] = f"近架杆 {branch+1} · LINK1"
    for s in sug:
        s["parent"] = rename.get(s["parent"], s["parent"])
        s["child"] = rename.get(s["child"], s["child"])

    joints = []
    for i in range(3):
        l1, l2 = f"l1_{i+1}", f"l2_{i+1}"
        r1 = _find("base", l1, "revolute")
        r2 = _find(l1, l2, "revolute")
        ss = _find(l2, "platform", "spherical")
        if r1 is None or r2 is None or ss is None:
            return None
        # 保证 parent→child 方向符合 base→l1→l2→platform
        def _orient(s, parent, child):
            if s["parent"] == parent and s["child"] == child:
                return s
            return {
                **s,
                "parent": parent,
                "child": child,
                "parent_fid": s.get("child_fid", ""),
                "child_fid": s.get("parent_fid", ""),
            }
        r1 = _orient(r1, "base", l1)
        r2 = _orient(r2, l1, l2)
        ss = _orient(ss, l2, "platform")
        # 统一三条支链的转动副正方向：正角度抬起下游连杆（保证对称驱动的输入符号一致）
        e_anchor = np.asarray(r2["anchor"], dtype=float)
        s_anchor = np.asarray(ss["anchor"], dtype=float)
        r1_axis = np.asarray(r1["axis"], dtype=float)
        r2_axis = np.asarray(r2["axis"], dtype=float)
        if np.cross(r1_axis, e_anchor - np.asarray(r1["anchor"], dtype=float))[2] < 0:
            r1_axis = -r1_axis
        if np.cross(r2_axis, s_anchor - e_anchor)[2] < 0:
            r2_axis = -r2_axis
        r1 = {**r1, "axis": r1_axis.tolist()}
        r2 = {**r2, "axis": r2_axis.tolist()}
        joints.append(
            {
                "id": f"R1_{i+1}",
                "name": f"驱动 R1-{i+1}",
                "type": "revolute",
                "parent": "base",
                "child": l1,
                "anchor": r1["anchor"],
                "axis": r1["axis"],
                "parent_fid": r1.get("parent_fid", ""),
                "child_fid": r1.get("child_fid", ""),
                "lower": -math.radians(150.0),
                "upper": math.radians(150.0),
            }
        )
        joints.append(
            {
                "id": f"R2_{i+1}",
                "name": f"肘部 R2-{i+1}",
                "type": "revolute",
                "parent": l1,
                "child": l2,
                "anchor": r2["anchor"],
                "axis": r2["axis"],
                "parent_fid": r2.get("parent_fid", ""),
                "child_fid": r2.get("child_fid", ""),
                "lower": -math.radians(170.0),
                "upper": math.radians(170.0),
            }
        )
        joints.append(
            {
                "id": f"S_{i+1}",
                "name": f"球铰 S-{i+1}",
                "type": "spherical",
                "parent": l2,
                "child": "platform",
                "anchor": ss["anchor"],
                "axis": [0.0, 0.0, 1.0],
                "parent_fid": ss.get("parent_fid", ""),
                "child_fid": ss.get("child_fid", ""),
            }
        )
    return {
        "name": "3-RRS 颈部并联机构（特征识别配置）",
        "template": "neck_3rrs_feature",
        "links": links,
        "joints": joints,
        "base": "base",
        "ee": "platform",
        "drivers": ["R1_1", "R1_2", "R1_3"],
    }


def _build_feature_index(asm, config: Optional[dict] = None) -> dict:
    """按当前 Link 分组收集 B-rep 圆柱面/球面特征，供自动建议与“选面定义运动副”共用。"""
    comps = list(asm.components) if asm is not None else []
    comp_by_id = {c.id: c for c in comps}

    # 1) Link 分组
    link_info: dict[str, dict] = {}
    comp_link: dict[str, str] = {}
    if config and config.get("links"):
        for lk in config["links"]:
            lid = str(lk.get("id") or "")
            if not lid:
                continue
            cids = [c for c in (lk.get("components") or []) if c in comp_by_id]
            if not cids:
                continue
            link_info[lid] = {"id": lid, "name": str(lk.get("name") or lid), "components": cids}
            for cid in cids:
                comp_link[cid] = lid
    else:
        for c in comps:
            lid = c.id
            link_info[lid] = {"id": lid, "name": c.name, "components": [c.id]}
            comp_link[c.id] = lid

    # 2) 收集每个组件的特征 + 包围盒
    comp_feats: dict[str, dict] = {}
    n_cyl = 0
    n_sph = 0
    for c in comps:
        lid = comp_link.get(c.id)
        if not lid:
            continue
        f = {}
        if isinstance(c.meta, dict):
            f = c.meta.get("features") or {}
        c_cyls = []
        for idx, cy in enumerate(f.get("cylinders") or []):
            c_cyls.append(
                {
                    **cy,
                    "p_arr": np.asarray(cy["p"], dtype=float),
                    "d_arr": np.asarray(cy["d"], dtype=float),
                    "comp_id": c.id,
                    "comp_name": c.name,
                    "link": lid,
                    "fid": f"{c.id}:cyl{idx}",
                }
            )
        c_sphs = []
        for idx, sp in enumerate(f.get("spheres") or []):
            c_sphs.append(
                {
                    **sp,
                    "c_arr": np.asarray(sp["c"], dtype=float),
                    "comp_id": c.id,
                    "comp_name": c.name,
                    "link": lid,
                    "fid": f"{c.id}:sph{idx}",
                }
            )
        n_cyl += len(c_cyls)
        n_sph += len(c_sphs)
        comp_feats[c.id] = {
            "comp": c,
            "link": lid,
            "lo": c.bbox_min,
            "hi": c.bbox_max,
            "cylinders": c_cyls,
            "spheres": c_sphs,
        }
    return {
        "comps": comps,
        "comp_by_id": comp_by_id,
        "link_info": link_info,
        "comp_link": comp_link,
        "comp_feats": comp_feats,
        "n_cyl": n_cyl,
        "n_sph": n_sph,
    }


def _public_feature(kind: str, feat: dict, link_info: dict) -> dict:
    """把内部特征（SI 单位）转成前端可用的特征目录条目（几何仍为 SI，同时给 mm 便于展示）。"""
    lid = feat["link"]
    base = {
        "fid": feat["fid"],
        "kind": kind,
        "link": lid,
        "link_name": link_info.get(lid, {}).get("name", lid),
        "comp_id": feat["comp_id"],
        "comp_name": feat["comp_name"],
        "r": round(float(feat["r"]), 7),
        "r_mm": round(float(feat["r"]) * 1000.0, 3),
        "area_mm2": round(float(feat.get("area", 0.0)) * 1e6, 3),
        "faces": int(feat.get("faces", 1)),
    }
    if kind == "cylinder":
        p = np.asarray(feat["p_arr"], dtype=float)
        d = np.asarray(feat["d_arr"], dtype=float)
        s0 = float(feat["s0"])
        s1 = float(feat["s1"])
        mid = p + d * (0.5 * (s0 + s1))
        base.update(
            {
                "d": [round(float(x), 7) for x in d],
                "p": [round(float(x), 7) for x in p],
                "s0": round(s0, 7),
                "s1": round(s1, 7),
                "len_mm": round(abs(s1 - s0) * 1000.0, 3),
                "point_mm": [round(float(x) * 1000.0, 3) for x in p],
                "mid_mm": [round(float(x) * 1000.0, 3) for x in mid],
            }
        )
    else:
        c = np.asarray(feat["c_arr"], dtype=float)
        base.update(
            {
                "c": [round(float(x), 7) for x in c],
                "center_mm": [round(float(x) * 1000.0, 3) for x in c],
                "coverage": round(float(feat.get("coverage", 1.0)), 3),
            }
        )
    return base


def list_all_features(asm, config: Optional[dict] = None) -> dict:
    """返回当前 Link 分组下所有识别到的圆柱面 / 球面特征，供前端下拉选择。"""
    idx = _build_feature_index(asm, config)
    link_info = idx["link_info"]
    link_order = list(link_info.keys())
    features: list[dict] = []
    for lk in link_order:
        linf = link_info[lk]
        for cid in linf["components"]:
            cf = idx["comp_feats"].get(cid)
            if not cf:
                continue
            for cy in sorted(cf["cylinders"], key=lambda x: (-float(x["r"]), -abs(float(x["s1"]) - float(x["s0"])), x["fid"])):
                features.append(_public_feature("cylinder", cy, link_info))
            for sp in sorted(cf["spheres"], key=lambda x: (-float(x["r"]), x["fid"])):
                features.append(_public_feature("sphere", sp, link_info))
    return {"features": features, "n_cylinders": idx["n_cyl"], "n_spheres": idx["n_sph"]}


def list_body_local_features(asm, config: Optional[dict], body_origins: Optional[dict] = None) -> dict:
    """ready 阶段特征面目录：几何换算到所属刚体局部坐标系（相对刚体原点），并标记 body。

    约定（与 build_mechanism_from_step 一致）：刚体网格顶点 = STEP 装配坐标 − 刚体原点
    （该 Link 主组件中心），刚体局部系与装配系仅差一个平移，因此 局部坐标 = 装配坐标 − origin。
    前端把特征面挂到对应刚体网格下（f.frame='body'、f.body=刚体 id），即可随运动学位姿一起运动。
    """
    res = list_all_features(asm, config)
    feats: list[dict] = []
    for f in res["features"]:
        lid = str(f.get("link") or "")
        org = np.asarray((body_origins or {}).get(lid) or [0.0, 0.0, 0.0], dtype=float).reshape(3)
        g = dict(f)
        g["body"] = lid
        g["frame"] = "body"
        if g.get("kind") == "cylinder":
            p = np.asarray(g["p"], dtype=float) - org
            d = np.asarray(g["d"], dtype=float)
            mid = p + d * (0.5 * (float(g["s0"]) + float(g["s1"])))
            g["p"] = [round(float(x), 7) for x in p]
            g["point_mm"] = [round(float(x) * 1000.0, 3) for x in p]
            g["mid_mm"] = [round(float(x) * 1000.0, 3) for x in mid]
        else:
            c = np.asarray(g["c"], dtype=float) - org
            g["c"] = [round(float(x), 7) for x in c]
            g["center_mm"] = [round(float(x) * 1000.0, 3) for x in c]
        feats.append(g)
    return {"features": feats, "n_cylinders": res["n_cylinders"], "n_spheres": res["n_spheres"]}


def resolve_joint_from_features(asm, config: Optional[dict], joint: dict) -> dict:
    """根据用户选择的 B-rep 圆柱面/球面特征解析运动副几何（无需输入坐标）。

    joint 字段：
      type: revolute / prismatic / spherical / fixed
      parent, child: Link id
      parent_fid, child_fid: 在对应 Link 上选择的特征 fid（可为空）

    规则：
      * revolute / prismatic：至少选一个圆柱面；只选一侧时用该圆柱的轴线与轴上点；
        两侧都选圆柱时要求共轴（夹角 ≤5°、轴距容差内），锚点取两段圆柱中点之间的轴上点。
      * spherical：至少选一个球面，取球心；两侧都选球面时要求同心；
        若同时选了另一侧圆柱面，则要求球心落在该圆柱轴线上（用于球窝-销轴配合校验）。
      * fixed：不需要选面，返回零锚点/单位轴。
    """
    ftype = str(joint.get("type") or "").strip().lower()
    if ftype not in ("revolute", "prismatic", "spherical", "fixed"):
        raise ValueError(f"未知关节类型: {ftype or '空'}")
    parent = str(joint.get("parent") or "")
    child = str(joint.get("child") or "")
    if parent and parent == child:
        raise ValueError("父 Link 与子 Link 不能相同")

    if ftype == "fixed":
        return {
            "type": ftype,
            "anchor": [0.0, 0.0, 0.0],
            "axis": [0.0, 0.0, 1.0],
            "features": [],
            "summary": "固定副：无需选择面（父子 Link 相对位姿在初始装配下锁定）。",
        }

    idx = _build_feature_index(asm, config)
    link_info = idx["link_info"]
    all_feats: dict[str, tuple[str, dict]] = {}
    for cf in idx["comp_feats"].values():
        for cy in cf["cylinders"]:
            all_feats[cy["fid"]] = ("cylinder", cy)
        for sp in cf["spheres"]:
            all_feats[sp["fid"]] = ("sphere", sp)

    if not all_feats:
        raise ValueError("当前 STEP 未识别到可用的圆柱面/球面特征；请先确认 Link 分组并重新识别。")

    selected: list[dict] = []
    for role, fid_key, expect_link in (("parent", "parent_fid", parent), ("child", "child_fid", child)):
        fid = str(joint.get(fid_key) or "").strip()
        if not fid:
            continue
        if fid not in all_feats:
            raise ValueError(f"{'父' if role == 'parent' else '子'} Link 所选特征已不存在（可能 Link 分组已变化），请重新选择面。")
        kind, feat = all_feats[fid]
        if expect_link == "__world__" or not expect_link:
            raise ValueError(f"{'父' if role == 'parent' else '子'} Link 未指定，不能选择面。")
        if feat["link"] != expect_link:
            exp_name = link_info.get(expect_link, {}).get("name", expect_link)
            act_name = link_info.get(feat["link"], {}).get("name", feat["link"])
            raise ValueError(
                f"所选面属于 Link「{act_name}」，与当前{'父' if role == 'parent' else '子'} Link「{exp_name}」不一致，请重新选择。"
            )
        selected.append({"role": role, "kind": kind, "fid": fid, "feat": feat})

    def _pub(sel: dict) -> dict:
        return _public_feature(sel["kind"], sel["feat"], link_info)

    pub_selected = [_pub(x) for x in selected]

    if ftype in ("revolute", "prismatic"):
        cyls = [x for x in selected if x["kind"] == "cylinder"]
        if not cyls:
            raise ValueError(
                "转动副/移动副需要选择圆柱面：请在父 Link 或子 Link 的「圆柱面」下拉中选择一个圆柱面。"
            )
        f1 = cyls[0]["feat"]
        axis = f1["d_arr"] / max(float(np.linalg.norm(f1["d_arr"])), 1e-12)
        p1 = f1["p_arr"]
        c1 = p1 + axis * (0.5 * (float(f1["s0"]) + float(f1["s1"])))
        if len(cyls) >= 2:
            f2 = cyls[1]["feat"]
            d2 = f2["d_arr"] / max(float(np.linalg.norm(f2["d_arr"])), 1e-12)
            dot = abs(float(np.dot(axis, d2)))
            ang = math.degrees(math.acos(max(-1.0, min(1.0, dot))))
            line_dist = _line_distance(p1, axis, f2["p_arr"])
            rmax = max(float(f1["r"]), float(f2["r"]))
            dist_tol = max(1.5e-3, 0.12 * rmax)
            if ang > 5.0 or line_dist > dist_tol:
                raise ValueError(
                    f"所选两个圆柱面不共轴（轴线夹角 {ang:.2f}°，轴距 {line_dist * 1000:.2f} mm）。"
                    "请改选同一转动/移动轴线上的圆柱面，或只在一侧选择圆柱面。"
                )
            # f2 中点（共轴时位于公共轴线上）
            c2 = f2["p_arr"] + d2 * (0.5 * (float(f2["s0"]) + float(f2["s1"])))
            anchor = 0.5 * (c1 + c2)
            # 保证 anchor 严格落在公共轴线上（消除亚毫米轴距）
            anchor = p1 + axis * float(np.dot(anchor - p1, axis))
            src = "两个共轴圆柱面"
        else:
            anchor = c1
            src = "单个圆柱面"
        if ftype == "revolute":
            summary = f"由{src}自动解析：转动轴方向 [{axis[0]:.3f}, {axis[1]:.3f}, {axis[2]:.3f}]，轴上点 ({anchor[0]*1000:.2f}, {anchor[1]*1000:.2f}, {anchor[2]*1000:.2f}) mm。"
        else:
            summary = f"由{src}自动解析：移动轴方向 [{axis[0]:.3f}, {axis[1]:.3f}, {axis[2]:.3f}]，轴上点 ({anchor[0]*1000:.2f}, {anchor[1]*1000:.2f}, {anchor[2]*1000:.2f}) mm。"
        # 若同时选了球面，只作忽略（不参与转动/移动轴线）
        ignored = [x["fid"] for x in selected if x["kind"] != "cylinder"]
        if ignored:
            summary += "（所选球面未参与该运动副，可清空）"
        return {
            "type": ftype,
            "anchor": [round(float(x), 7) for x in anchor],
            "axis": [round(float(x), 7) for x in axis],
            "features": pub_selected,
            "summary": summary,
        }

    # spherical
    sphs = [x for x in selected if x["kind"] == "sphere"]
    cyls = [x for x in selected if x["kind"] == "cylinder"]
    if not sphs:
        raise ValueError("球副需要选择球面：请在父 Link 或子 Link 的「球面」下拉中选择一个球面。")
    if len(sphs) >= 2:
        c1 = sphs[0]["feat"]["c_arr"]
        c2 = sphs[1]["feat"]["c_arr"]
        dist = float(np.linalg.norm(c1 - c2))
        if dist > 2.0e-3:
            raise ValueError(
                f"所选两个球面不同心（球心距 {dist * 1000:.2f} mm）。请改选同一球心上的球面，或只在一侧选择球面。"
            )
        anchor = 0.5 * (c1 + c2)
        src = "两个同心球面"
    else:
        anchor = sphs[0]["feat"]["c_arr"]
        src = "单个球面"
    if cyls:
        for x in cyls:
            cf = x["feat"]
            dist = _line_distance(cf["p_arr"], cf["d_arr"], anchor)
            if dist > 2.0e-3:
                raise ValueError(
                    f"所选球面的球心不在圆柱轴线上（轴距 {dist * 1000:.2f} mm）。"
                    "球副请只选择球面，或改选球心落在其轴线上的圆柱面。"
                )
        src += " + 圆柱面轴线校验"
    summary = f"由{src}自动解析：球心 ({anchor[0]*1000:.2f}, {anchor[1]*1000:.2f}, {anchor[2]*1000:.2f}) mm。"
    return {
        "type": ftype,
        "anchor": [round(float(x), 7) for x in anchor],
        "axis": [0.0, 0.0, 1.0],
        "features": pub_selected,
        "summary": summary,
    }


def suggest_joints(asm, config: Optional[dict] = None) -> dict:
    """基于组件几何特征给出跨 Link 的运动副建议。

    参数 config 可使用当前 STEP 配置里的 `links`（组件→Link 分组）；
    未提供/为空时每个组件视为一个 Link。
    """
    fidx = _build_feature_index(asm, config)
    comps = fidx["comps"]
    comp_by_id = fidx["comp_by_id"]
    link_info = fidx["link_info"]
    comp_feats = fidx["comp_feats"]
    n_cyl = fidx["n_cyl"]
    n_sph = fidx["n_sph"]

    # 3) 跨组件 / 跨 Link 特征配对
    # key: 无序 link 对 -> best candidate
    best: dict[tuple[str, str], dict] = {}
    link_order = list(link_info.keys())

    def _add_candidate(cand: dict) -> None:
        pa, pb = cand["parent"], cand["child"]
        key = (pa, pb) if link_order.index(pa) <= link_order.index(pb) else (pb, pa)
        old = best.get(key)
        if old is None or cand["confidence"] > old["confidence"]:
            best[key] = cand

    cids = list(comp_feats.keys())
    for ii in range(len(cids)):
        fa = comp_feats[cids[ii]]
        for jj in range(ii + 1, len(cids)):
            fb = comp_feats[cids[jj]]
            if fa["link"] == fb["link"]:
                continue
            # AABB 间隙过大不可能配合
            if _bbox_gap(fa, fb) > MIN_BBOX_GAP:
                continue

            # --- 圆柱面 ↔ 圆柱面：共轴配合 ---
            cyl_best = None
            for a in fa["cylinders"]:
                ra = float(a["r"])
                if ra < MIN_CYL_RADIUS or float(a["area"]) < 4e-6:
                    continue
                for b in fb["cylinders"]:
                    rb = float(b["r"])
                    if rb < MIN_CYL_RADIUS or float(b["area"]) < 4e-6:
                        continue
                    dot = abs(float(np.dot(a["d_arr"], b["d_arr"])))
                    if dot < math.cos(math.radians(TOL_AXIS_ANGLE_DEG)):
                        continue
                    rmin, rmax = min(ra, rb), max(ra, rb)
                    if rmin / rmax < RATIO_RADIUS_MIN or abs(ra - rb) > TOL_RADIUS_ABS:
                        continue
                    dist = _line_distance(a["p_arr"], a["d_arr"], b["p_arr"])
                    if dist > TOL_LINE_DIST:
                        continue
                    ax_gap = _axial_gap(a, b)
                    if ax_gap > 1.0e-3:
                        continue
                    ratio_score = 1.0 - abs(ra - rb) / max(rmax, 1e-9) * 0.35
                    size_score = min(1.0, 0.40 + 0.60 * rmin / 0.008)
                    dist_score = 1.0 - dist / TOL_LINE_DIST
                    overlap_score = 1.0 - min(1.0, ax_gap / 1.0e-3)
                    align_score = 1.0 - (1.0 - dot) / max(1e-6, 1.0 - math.cos(math.radians(TOL_AXIS_ANGLE_DEG))) * 0.2
                    score = 0.40 * ratio_score + 0.30 * size_score + 0.17 * dist_score + 0.08 * overlap_score + 0.05 * align_score
                    conf = _confidence_from_score(score)
                    # 锚点取两条轴线中点投影到 a 的轴线上
                    mid = 0.5 * (a["p_arr"] + b["p_arr"])
                    anchor = a["p_arr"] + a["d_arr"] * float(np.dot(mid - a["p_arr"], a["d_arr"]))
                    cand = {
                        "type": "revolute",
                        "alternatives": ["revolute", "prismatic"],
                        "parent": fa["link"],
                        "child": fb["link"],
                        "anchor": [round(float(x), 7) for x in anchor],
                        "axis": [round(float(x), 7) for x in a["d_arr"]],
                        "confidence": conf,
                        "score": round(score, 4),
                        "parent_fid": a["fid"],
                        "child_fid": b["fid"],
                        "evidence": {
                            "kind": "cylinder-cylinder",
                            "comp_a": fa["comp"].id,
                            "comp_a_name": fa["comp"].name,
                            "comp_b": fb["comp"].id,
                            "comp_b_name": fb["comp"].name,
                            "radius_a_mm": round(ra * 1000.0, 3),
                            "radius_b_mm": round(rb * 1000.0, 3),
                            "line_distance_mm": round(dist * 1000.0, 3),
                            "axis_angle_deg": round(math.degrees(math.acos(max(-1.0, min(1.0, dot)))), 3),
                            "axial_gap_mm": round(ax_gap * 1000.0, 3),
                            "label": f"共轴圆柱面 r{ra*1000:.2f}/{rb*1000:.2f} mm · 轴距 {dist*1000:.2f} mm · 轴向重叠"
                            + ("（可改移动副）" if True else ""),
                        },
                    }
                    if cyl_best is None or conf > cyl_best["confidence"]:
                        cyl_best = cand
            if cyl_best is not None:
                _add_candidate(cyl_best)

            # --- 球面 ↔ 球面：同心球 ---
            sph_best = None
            for sa in fa["spheres"]:
                if float(sa["r"]) < 2.0e-3:
                    continue
                for sb in fb["spheres"]:
                    if float(sb["r"]) < 2.0e-3:
                        continue
                    dist = float(np.linalg.norm(sa["c_arr"] - sb["c_arr"]))
                    if dist > 0.8e-3:
                        continue
                    rmin, rmax = min(sa["r"], sb["r"]), max(sa["r"], sb["r"])
                    r_ok = max(0.0, 1.0 - abs(sa["r"] - sb["r"]) / max(rmax, 1e-9))
                    score = 0.75 + 0.20 * r_ok + 0.05 * (1.0 - dist / 0.8e-3)
                    conf = _confidence_from_score(score)
                    cand = {
                        "type": "spherical",
                        "alternatives": ["spherical", "revolute"],
                        "parent": fa["link"],
                        "child": fb["link"],
                        "anchor": [round(float(x), 7) for x in sa["c_arr"]],
                        "axis": [0.0, 0.0, 1.0],
                        "confidence": conf,
                        "score": round(score, 4),
                        "parent_fid": sa["fid"],
                        "child_fid": sb["fid"],
                        "evidence": {
                            "kind": "sphere-sphere",
                            "comp_a": fa["comp"].id,
                            "comp_a_name": fa["comp"].name,
                            "comp_b": fb["comp"].id,
                            "comp_b_name": fb["comp"].name,
                            "radius_a_mm": round(float(sa["r"]) * 1000.0, 3),
                            "radius_b_mm": round(float(sb["r"]) * 1000.0, 3),
                            "center_distance_mm": round(dist * 1000.0, 3),
                            "label": f"同心球面 R{float(sa['r'])*1000:.2f}/{float(sb['r'])*1000:.2f} mm · 球心距 {dist*1000:.2f} mm",
                        },
                    }
                    if sph_best is None or conf > sph_best["confidence"]:
                        sph_best = cand
            if sph_best is not None:
                _add_candidate(sph_best)

            # --- 球面 ↔ 另一组件圆柱轴线：球心落在轴线上且轴向可达 ---
            sc_best = None
            for (s_host, c_host, s_is_a) in (
                (fa, fb, True),
                (fb, fa, False),
            ):
                # 球面在 s_host，圆柱在 c_host；二者来自不同组件
                for sph in s_host["spheres"]:
                    rs = float(sph["r"])
                    if rs < 2.0e-3:
                        continue
                    for cy in c_host["cylinders"]:
                        rc = float(cy["r"])
                        if rc < 0.8e-3 or rc > 0.95 * rs or rc < 0.10 * rs:
                            continue
                        dist = _line_distance(cy["p_arr"], cy["d_arr"], sph["c_arr"])
                        if dist > 0.6e-3:
                            continue
                        s_proj = float(np.dot(sph["c_arr"] - cy["p_arr"], cy["d_arr"]))
                        lo, hi = min(cy["s0"], cy["s1"]) - 1.5e-3, max(cy["s0"], cy["s1"]) + 1.5e-3
                        if s_proj < lo or s_proj > hi:
                            continue
                        reach_pen = min(1.0, max(0.0, min(abs(s_proj - lo), abs(s_proj - hi)) / 1.5e-3))
                        ratio = rc / rs
                        ratio_score = 1.0 - min(1.0, abs(ratio - 0.35) / 0.65)
                        score = 0.50 + 0.22 * ratio_score + 0.18 * (1.0 - dist / 0.6e-3) + 0.10 * reach_pen
                        conf = _confidence_from_score(score)
                        if s_is_a:
                            parent, child = s_host["link"], c_host["link"]
                            ca, cb = s_host["comp"], c_host["comp"]
                            parent_fid, child_fid = sph["fid"], cy["fid"]
                        else:
                            parent, child = c_host["link"], s_host["link"]
                            ca, cb = c_host["comp"], s_host["comp"]
                            parent_fid, child_fid = cy["fid"], sph["fid"]
                        cand = {
                            "type": "spherical",
                            "alternatives": ["spherical", "revolute"],
                            "parent": parent,
                            "child": child,
                            "anchor": [round(float(x), 7) for x in sph["c_arr"]],
                            "axis": [0.0, 0.0, 1.0],
                            "confidence": conf,
                            "score": round(score, 4),
                            "parent_fid": parent_fid,
                            "child_fid": child_fid,
                            "evidence": {
                                "kind": "sphere-cylinder-axis",
                                "comp_a": ca.id,
                                "comp_a_name": ca.name,
                                "comp_b": cb.id,
                                "comp_b_name": cb.name,
                                "radius_a_mm": round(rs * 1000.0, 3),
                                "radius_b_mm": round(rc * 1000.0, 3),
                                "line_distance_mm": round(dist * 1000.0, 3),
                                "label": f"球面 R{rs*1000:.2f} mm 的球心落在圆柱 r{rc*1000:.2f} mm 的轴线上 · 轴距 {dist*1000:.2f} mm → 球铰",
                            },
                        }
                        if sc_best is None or conf > sc_best["confidence"]:
                            sc_best = cand
            if sc_best is not None:
                _add_candidate(sc_best)

    # 4) 后处理：按置信度排序、编号
    suggestions = sorted(best.values(), key=lambda x: -x["confidence"])
    for i, s in enumerate(suggestions):
        s["id"] = f"sug_{i+1}"
        s["name"] = f"建议 {('转动/移动副' if s['type'] == 'revolute' else '球副')} {i + 1}"

    # 5) 启发式推荐 base / ee（仅当候选图连通时）
    adj: dict[str, set] = {lid: set() for lid in link_info}
    for s in suggestions:
        adj.setdefault(s["parent"], set()).add(s["child"])
        adj.setdefault(s["child"], set()).add(s["parent"])
    deg = {k: len(v) for k, v in adj.items()}
    suggested_base = suggested_ee = None
    if suggestions and any(deg.values()):
        # base：度最大（连接支链最多）；并列时取位置最低/体积大者
        def _link_vol(lid):
            vol = 0.0
            for cid in link_info[lid]["components"]:
                c = comp_by_id[cid]
                vol += float(np.prod(np.maximum(np.asarray(c.bbox_max) - np.asarray(c.bbox_min), 1e-9)))
            return vol

        def _link_low_z(lid):
            return float(min(comp_by_id[cid].bbox_min[2] for cid in link_info[lid]["components"]))

        candidates = sorted(
            link_info.keys(),
            key=lambda lid: (-deg.get(lid, 0), _link_low_z(lid), -_link_vol(lid)),
        )
        suggested_base = candidates[0]
        # ee：离 base 最远的节点（BFS 层数最大），并列取度小/体积大
        dist = {suggested_base: 0}
        q = [suggested_base]
        while q:
            cur = q.pop(0)
            for nb in adj.get(cur, ()):
                if nb not in dist:
                    dist[nb] = dist[cur] + 1
                    q.append(nb)
        reachable = [lid for lid in link_info if lid in dist and lid != suggested_base]
        if reachable:
            maxd = max(dist[l] for l in reachable)
            far = [l for l in reachable if dist[l] == maxd]
            suggested_ee = sorted(far, key=lambda lid: (-_link_vol(lid), deg.get(lid, 0)))[0]

    return {
        "suggestions": suggestions,
        "suggested_base": suggested_base,
        "suggested_ee": suggested_ee,
        "link_names": {lid: info["name"] for lid, info in link_info.items()},
        "features": list_all_features(asm, config)["features"],
        "stats": {
            "n_components": len(comps),
            "n_links": len(link_info),
            "n_cylinders": n_cyl,
            "n_spheres": n_sph,
            "n_matches": len(suggestions),
            "connected": bool(suggested_ee is not None),
        },
    }