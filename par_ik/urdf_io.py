# -*- coding: utf-8 -*-
"""urdf_io.py — URDF 导入：把 URDF 树解析为统一的 Mechanism。

支持：
  * link / joint（fixed, revolute, continuous, prismatic；floating 近似为 spherical）
  * visual 基本几何（box / cylinder / sphere）与 mesh（STL 二进制/ASCII、OBJ；DAE 等不支持格式给出警告并用占位盒）
  * inertial（质量、质心、惯量张量，直接写入 body.meta 作为真实物理参数）
  * 串联树正向运动学生成各 body 的 rest_pose，默认 base=根 link，按名称/拓扑启发式推荐 ee
  * 关节轴默认遵循 URDF 规范 (1, 0, 0)，限位单位按 URDF 规范为 rad / m（与内部 SI 一致）

边界：
  * URDF 标准是树结构；本平台扩展支持“闭环关节”（child 已有父关节时按闭环约束处理，
    T1 自动对齐树计算的 child 位姿），因此可直接导入并联机构闭环 URDF 扩展文件。
  * 不支持 DAE / package:// 解析到真实包路径；找不到的 mesh 会以占位盒代替并在 warnings 中说明。
"""
from __future__ import annotations

import math
import os
import struct
import xml.etree.ElementTree as ET
from typing import Optional

import numpy as np

from .mass_props import compute_body_from_mesh, polyhedron_mass_props, DEFAULT_MATERIAL, resolve_material
from .math3d import make_T, inv_T, rpy_to_rot
from .model import WORLD_ID, Body, Joint, Mechanism, MeshData
from .usd_io import PALETTE, suggest_base_ee, normalize_rest_to_base


class UrdfIoError(ValueError):
    pass


def _floats(text: Optional[str], n: int, default: Optional[list[float]] = None) -> np.ndarray:
    if text is None or str(text).strip() == "":
        if default is not None:
            return np.asarray(default, dtype=float)
        return np.zeros(n, dtype=float)
    parts = str(text).replace(",", " ").split()
    if len(parts) < n:
        raise UrdfIoError(f"URDF 向量维度不足：'{text}'（期望 {n} 个分量）")
    try:
        return np.asarray([float(x) for x in parts[:n]], dtype=float)
    except Exception as exc:
        raise UrdfIoError(f"URDF 数值解析失败：'{text}'") from exc


def _parse_origin(elem: Optional[ET.Element]) -> np.ndarray:
    if elem is None:
        return np.eye(4)
    xyz = _floats(elem.get("xyz"), 3, [0, 0, 0])
    rpy = _floats(elem.get("rpy"), 3, [0, 0, 0])
    return make_T(rpy_to_rot(float(rpy[0]), float(rpy[1]), float(rpy[2])), xyz)


# ---------------------------------------------------------------------------
# 基本几何三角网格（外法向 CCW）
# ---------------------------------------------------------------------------
def _mesh_box(sx: float, sy: float, sz: float) -> tuple[np.ndarray, np.ndarray]:
    hx, hy, hz = sx / 2.0, sy / 2.0, sz / 2.0
    V = np.array(
        [
            [-hx, -hy, -hz], [hx, -hy, -hz], [hx, hy, -hz], [-hx, hy, -hz],
            [-hx, -hy, hz], [hx, -hy, hz], [hx, hy, hz], [-hx, hy, hz],
        ],
        dtype=float,
    )
    F = np.array(
        [
            [0, 2, 1], [0, 3, 2],  # -z
            [4, 5, 6], [4, 6, 7],  # +z
            [0, 1, 5], [0, 5, 4],  # -y
            [2, 3, 7], [2, 7, 6],  # +y
            [0, 4, 7], [0, 7, 3],  # -x
            [1, 2, 6], [1, 6, 5],  # +x
        ],
        dtype=np.int32,
    )
    return V, F


def _mesh_cylinder(radius: float, length: float, seg: int = 24) -> tuple[np.ndarray, np.ndarray]:
    """URDF 圆柱沿局部 Z 轴，中心在原点。"""
    r = max(float(radius), 1e-6)
    hl = max(float(length), 1e-6) / 2.0
    verts = []
    for z in (-hl, hl):
        for k in range(seg):
            a = 2.0 * math.pi * k / seg
            verts.append([r * math.cos(a), r * math.sin(a), z])
    verts.append([0.0, 0.0, -hl])
    verts.append([0.0, 0.0, hl])
    V = np.asarray(verts, dtype=float)
    c_bot = 2 * seg
    c_top = 2 * seg + 1
    faces = []
    for k in range(seg):
        k2 = (k + 1) % seg
        b0, b1 = k, k2
        t0, t1 = seg + k, seg + k2
        # 侧面（外法向）
        faces.append([b0, b1, t1])
        faces.append([b0, t1, t0])
        # 底盖（-z 朝外）
        faces.append([c_bot, b1, b0])
        # 顶盖（+z 朝外）
        faces.append([c_top, t0, t1])
    F = np.asarray(faces, dtype=np.int32)
    return V, F


def _mesh_sphere(radius: float, rings: int = 12, seg: int = 24) -> tuple[np.ndarray, np.ndarray]:
    r = max(float(radius), 1e-6)
    verts = [[0.0, 0.0, r]]
    for i in range(1, rings):
        phi = math.pi * i / rings
        for k in range(seg):
            th = 2.0 * math.pi * k / seg
            verts.append([r * math.sin(phi) * math.cos(th), r * math.sin(phi) * math.sin(th), r * math.cos(phi)])
    verts.append([0.0, 0.0, -r])
    V = np.asarray(verts, dtype=float)
    faces = []
    top = 0
    bottom = len(verts) - 1

    def idx(i, k):
        return 1 + (i - 1) * seg + (k % seg)

    for k in range(seg):
        faces.append([top, idx(1, k), idx(1, k + 1)])
    for i in range(1, rings - 1):
        for k in range(seg):
            a, b = idx(i, k), idx(i, k + 1)
            c, d = idx(i + 1, k), idx(i + 1, k + 1)
            faces.append([a, c, d])
            faces.append([a, d, b])
    for k in range(seg):
        faces.append([bottom, idx(rings - 1, k + 1), idx(rings - 1, k)])
    F = np.asarray(faces, dtype=np.int32)
    return V, F


def _load_stl(path: str) -> tuple[np.ndarray, np.ndarray]:
    with open(path, "rb") as f:
        data = f.read()
    if len(data) >= 84:
        n_tri = struct.unpack_from("<I", data, 80)[0]
        if n_tri > 0 and 84 + n_tri * 50 <= len(data) + 4:
            dtype = np.dtype(
                [("normal", "<f4", (3,)), ("v0", "<f4", (3,)), ("v1", "<f4", (3,)), ("v2", "<f4", (3,)), ("attr", "<u2")]
            )
            arr = np.frombuffer(data, dtype=dtype, count=n_tri, offset=84)
            V = np.stack([arr["v0"], arr["v1"], arr["v2"]], axis=1).reshape(-1, 3).astype(float)
            F = np.arange(len(V), dtype=np.int32).reshape(-1, 3)
            return V, F
    # ASCII STL
    text = data.decode("utf-8", errors="ignore")
    if "facet" not in text.lower():
        raise UrdfIoError(f"无法解析 STL 文件：{path}")
    verts = []
    for line in text.splitlines():
        s = line.strip().split()
        if len(s) >= 4 and s[0].lower() == "vertex":
            verts.append([float(s[1]), float(s[2]), float(s[3])])
    if len(verts) < 3:
        raise UrdfIoError(f"STL 顶点为空：{path}")
    V = np.asarray(verts, dtype=float)
    n = (len(V) // 3) * 3
    V = V[:n]
    F = np.arange(n, dtype=np.int32).reshape(-1, 3)
    return V, F


def _load_obj(path: str) -> tuple[np.ndarray, np.ndarray]:
    verts = []
    faces = []
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            s = line.strip().split()
            if not s:
                continue
            if s[0] == "v" and len(s) >= 4:
                verts.append([float(s[1]), float(s[2]), float(s[3])])
            elif s[0] == "f" and len(s) >= 4:
                idxs = []
                for tok in s[1:]:
                    a = tok.split("/")[0]
                    if not a:
                        continue
                    vi = int(a)
                    idxs.append(vi - 1 if vi > 0 else len(verts) + vi)
                for k in range(1, len(idxs) - 1):
                    faces.append([idxs[0], idxs[k], idxs[k + 1]])
    if not verts or not faces:
        raise UrdfIoError(f"OBJ 网格为空：{path}")
    return np.asarray(verts, dtype=float), np.asarray(faces, dtype=np.int32)


def _resolve_mesh_path(filename: str, urdf_dir: str) -> Optional[str]:
    fn = (filename or "").strip()
    if not fn:
        return None
    if fn.startswith("file://"):
        fn = fn[7:]
    if fn.startswith("package://"):
        # 无法知道 ROS 包根目录：尝试按相对路径在 URDF 同目录及上级目录查找
        rel = fn[len("package://"):]
        parts = rel.split("/", 1)
        cand = os.path.join(urdf_dir, parts[1] if len(parts) > 1 else rel)
        if os.path.exists(cand):
            return cand
        cand2 = os.path.join(urdf_dir, os.path.basename(rel))
        return cand2 if os.path.exists(cand2) else None
    p = fn if os.path.isabs(fn) else os.path.join(urdf_dir, fn)
    return p if os.path.exists(p) else None


def _geometry_mesh(geom: ET.Element, urdf_dir: str, warnings: list[str], link_name: str) -> tuple[Optional[np.ndarray], Optional[np.ndarray], list[str]]:
    """返回 (V, F, warnings)；V/F 在 visual 局部（已含 mesh scale，不含 visual origin）。"""
    def warn(msg: str):
        warnings.append(msg)

    box = geom.find("box")
    if box is not None:
        size = _floats(box.get("size"), 3, [0.05, 0.05, 0.05])
        V, F = _mesh_box(max(abs(float(size[0])), 1e-4), max(abs(float(size[1])), 1e-4), max(abs(float(size[2])), 1e-4))
        return V, F, warnings
    cyl = geom.find("cylinder")
    if cyl is not None:
        r = float(cyl.get("radius") or 0.02)
        l = float(cyl.get("length") or 0.05)
        V, F = _mesh_cylinder(r, l)
        return V, F, warnings
    sph = geom.find("sphere")
    if sph is not None:
        r = float(sph.get("radius") or 0.02)
        V, F = _mesh_sphere(r)
        return V, F, warnings
    mesh_el = geom.find("mesh")
    if mesh_el is not None:
        fname = mesh_el.get("filename") or ""
        scale = _floats(mesh_el.get("scale"), 3, [1, 1, 1])
        path = _resolve_mesh_path(fname, urdf_dir)
        if path is None:
            warn(f"Link {link_name}: 找不到网格文件 '{fname}'，使用占位盒代替")
            return None, None, warnings
        ext = os.path.splitext(path)[1].lower()
        try:
            if ext == ".stl":
                V, F = _load_stl(path)
            elif ext == ".obj":
                V, F = _load_obj(path)
            else:
                warn(f"Link {link_name}: 暂不支持网格格式 {ext}（'{os.path.basename(path)}'），使用占位盒代替")
                return None, None, warnings
            V = V * np.asarray(scale, dtype=float).reshape(1, 3)
            return V, F, warnings
        except Exception as exc:
            warn(f"Link {link_name}: 读取网格 '{os.path.basename(path)}' 失败（{exc}），使用占位盒代替")
            return None, None, warnings
    return None, None, warnings


def _placeholder_box(link_name: str) -> tuple[np.ndarray, np.ndarray]:
    return _mesh_box(0.03, 0.03, 0.03)


def _parse_link_mesh(link_el: ET.Element, urdf_dir: str, warnings: list[str], mat_colors: dict[str, tuple]) -> tuple[MeshData, Optional[tuple]]:
    lname = link_el.get("name") or "link"
    V_parts: list[np.ndarray] = []
    F_parts: list[np.ndarray] = []
    off = 0
    color = None
    for vis in link_el.findall("visual"):
        geom = vis.find("geometry")
        if geom is None:
            continue
        V, F, _ = _geometry_mesh(geom, urdf_dir, warnings, lname)
        if V is None or F is None:
            V, F = _placeholder_box(lname)
        origin = _parse_origin(vis.find("origin"))
        Vw = V @ origin[:3, :3].T + origin[:3, 3].reshape(1, 3)
        V_parts.append(Vw)
        F_parts.append(F + off)
        off += len(Vw)
        if color is None:
            mat_el = vis.find("material")
            if mat_el is not None:
                c_el = mat_el.find("color")
                if c_el is not None and c_el.get("rgba"):
                    try:
                        rgba = _floats(c_el.get("rgba"), 4, [0.6, 0.7, 0.8, 1.0])
                        color = (float(rgba[0]), float(rgba[1]), float(rgba[2]))
                    except Exception:
                        pass
                elif mat_el.get("name") in mat_colors:
                    color = mat_colors[mat_el.get("name")]
    if not V_parts:
        V, F = _placeholder_box(lname)
        warnings.append(f"Link {lname}: 没有 visual 几何，使用 30mm 占位盒")
        return MeshData(V, F, color or (0.6, 0.68, 0.78)), color
    V_all = np.vstack(V_parts).astype(float)
    F_all = np.vstack(F_parts).astype(np.int32)
    return MeshData(V_all, F_all, color or (0.6, 0.68, 0.78)), color


def _parse_inertial(link_el: ET.Element, mesh: MeshData, lname: str, warnings: list[str]) -> dict:
    in_el = link_el.find("inertial")
    if in_el is not None:
        mass_el = in_el.find("mass")
        inertia_el = in_el.find("inertia")
        try:
            mass = float(mass_el.get("value")) if mass_el is not None and mass_el.get("value") is not None else None
        except Exception:
            mass = None
        if mass is not None and math.isfinite(mass) and mass > 0 and inertia_el is not None:
            origin = _parse_origin(in_el.find("origin"))
            com = origin[:3, 3].copy()
            R = origin[:3, :3]
            ixx = float(inertia_el.get("ixx") or 0.0)
            ixy = float(inertia_el.get("ixy") or 0.0)
            ixz = float(inertia_el.get("ixz") or 0.0)
            iyy = float(inertia_el.get("iyy") or 0.0)
            iyz = float(inertia_el.get("iyz") or 0.0)
            izz = float(inertia_el.get("izz") or 0.0)
            I_mat = np.array([[ixx, ixy, ixz], [ixy, iyy, iyz], [ixz, iyz, izz]], dtype=float)
            I_link = R @ I_mat @ R.T
            # 校验正定 / 非退化
            eig = np.linalg.eigvalsh(0.5 * (I_link + I_link.T))
            if float(np.min(eig)) > 1e-12:
                props = polyhedron_mass_props(mesh.vertices, mesh.faces)
                vol = float(props.get("volume_m3", 0.0)) if props.get("ok") else 0.0
                out = {
                    "mass_kg": float(mass),
                    "mass_source": "urdf_inertial",
                    "mass_estimated": False,
                    "com_m": [float(x) for x in com],
                    "inertia_kg_m2": I_link.tolist(),
                    "material": "urdf_inertial",
                }
                if vol > 0:
                    out["volume_m3"] = vol
                    out["density_kg_m3"] = float(mass) / vol
                return out
        warnings.append(f"Link {lname}: inertial 缺失或非正定，将按默认铝合金密度由网格估算质量")
    mat_name, rho = resolve_material(DEFAULT_MATERIAL)
    tmp = Body(id=lname, name=lname, mesh=mesh)
    props = compute_body_from_mesh(tmp, rho, mat_name)
    props["mass_estimated"] = True
    return props


def load_urdf(path: str) -> Mechanism:
    """读取 URDF 文件并构造统一 Mechanism（stage=ready 可直接建模）。"""
    path = os.path.abspath(path)
    if not os.path.exists(path):
        raise FileNotFoundError(f"URDF 文件不存在: {path}")
    try:
        tree = ET.parse(path)
    except Exception as exc:
        raise UrdfIoError(f"URDF XML 解析失败: {exc}") from exc
    root = tree.getroot()
    if root.tag.lower() != "robot":
        raise UrdfIoError("不是有效的 URDF：根节点应为 <robot>")
    urdf_dir = os.path.dirname(path)
    warnings: list[str] = []
    mech = Mechanism(name=root.get("name") or os.path.splitext(os.path.basename(path))[0])
    mech.ensure_world()

    # 全局材质颜色表
    mat_colors: dict[str, tuple] = {}
    for mat_el in root.findall("material"):
        nm = mat_el.get("name")
        c_el = mat_el.find("color")
        if nm and c_el is not None and c_el.get("rgba"):
            try:
                rgba = _floats(c_el.get("rgba"), 4, [0.6, 0.7, 0.8, 1.0])
                mat_colors[nm] = (float(rgba[0]), float(rgba[1]), float(rgba[2]))
            except Exception:
                pass

    link_els = root.findall("link")
    if not link_els:
        raise UrdfIoError("URDF 中没有任何 <link>")
    link_names: list[str] = []
    link_meshes: dict[str, MeshData] = {}
    link_meta: dict[str, dict] = {}
    link_color: dict[str, tuple] = {}
    for li, l_el in enumerate(link_els):
        lname = l_el.get("name") or f"link_{li}"
        if lname in link_meshes:
            raise UrdfIoError(f"URDF link 名称重复：{lname}")
        link_names.append(lname)
        mesh, col = _parse_link_mesh(l_el, urdf_dir, warnings, mat_colors)
        c = col or PALETTE[li % len(PALETTE)]
        mesh.color = c
        link_meshes[lname] = mesh
        link_color[lname] = c
        link_meta[lname] = _parse_inertial(l_el, mesh, lname, warnings)

    # 解析 joints
    raw_joints = []
    parent_of: dict[str, str] = {}
    type_map = {
        "fixed": "fixed",
        "revolute": "revolute",
        "continuous": "revolute",
        "prismatic": "prismatic",
        "floating": "spherical",
    }
    for ji, j_el in enumerate(root.findall("joint")):
        jname = j_el.get("name") or f"joint_{ji}"
        jtype_raw = (j_el.get("type") or "fixed").strip().lower()
        if jtype_raw not in type_map:
            warnings.append(f"Joint {jname}: 不支持的 URDF 关节类型 '{jtype_raw}'，已跳过")
            continue
        if jtype_raw == "floating":
            warnings.append(f"Joint {jname}: URDF floating 近似为球副 spherical（忽略 3 个平移自由度）")
        jtype = type_map[jtype_raw]
        p_el = j_el.find("parent")
        c_el = j_el.find("child")
        if p_el is None or c_el is None:
            warnings.append(f"Joint {jname}: 缺少 parent/child，已跳过")
            continue
        parent = p_el.get("link")
        child = c_el.get("link")
        if parent not in link_meshes or child not in link_meshes:
            warnings.append(f"Joint {jname}: parent/child link 不存在，已跳过")
            continue
        origin = _parse_origin(j_el.find("origin"))
        axis = _floats((j_el.find("axis").get("xyz") if j_el.find("axis") is not None else None), 3, [1.0, 0.0, 0.0])
        n = float(np.linalg.norm(axis))
        axis = axis / n if n > 1e-12 else np.array([1.0, 0.0, 0.0])
        lower, upper = -math.inf, math.inf
        lim = j_el.find("limit")
        if jtype in ("revolute", "prismatic") and lim is not None:
            if lim.get("lower") is not None:
                try:
                    lower = float(lim.get("lower"))
                except Exception:
                    pass
            if lim.get("upper") is not None:
                try:
                    upper = float(lim.get("upper"))
                except Exception:
                    pass
            if lower > upper:
                lower, upper = upper, lower
        is_tree = child not in parent_of
        if is_tree:
            parent_of[child] = parent
        else:
            warnings.append(f"Joint {jname}: link {child} 已有父关节，按闭环约束关节处理（URDF 闭环扩展）")
        raw_joints.append(
            {
                "id": jname,
                "name": jname,
                "type": jtype,
                "body0": parent,
                "body1": child,
                "origin": origin,
                "axis": axis,
                "lower": lower,
                "upper": upper,
                "raw_type": jtype_raw,
                "is_tree": is_tree,
            }
        )

    # 树根：没有父关节的 link（取第一个作为默认 base）
    roots = [n for n in link_names if n not in parent_of]
    if not roots:
        # 全部有父节点（纯环）：把第一个 link 当作根，并跳过其余一个树边
        roots = [link_names[0]]
        warnings.append("URDF 关节全部成环，默认把第一个 link 当作根")
    root_link = roots[0]
    if len(roots) > 1:
        warnings.append("URDF 存在多个根 link：" + "、".join(roots) + "；默认静平台为 " + root_link)

    # 正向计算各 link 的 rest_pose（root 为世界原点），只用树边
    children_map: dict[str, list[dict]] = {}
    for rj in raw_joints:
        if rj["is_tree"]:
            children_map.setdefault(rj["body0"], []).append(rj)
    rest_map: dict[str, np.ndarray] = {root_link: np.eye(4)}
    queue = [root_link]
    visited = {root_link}
    while queue:
        cur = queue.pop(0)
        T_cur = rest_map[cur]
        for rj in children_map.get(cur, []):
            ch = rj["body1"]
            if ch in visited or ch in rest_map:
                continue
            rest_map[ch] = T_cur @ rj["origin"]
            visited.add(ch)
            queue.append(ch)
    for nm in link_names:
        if nm not in rest_map:
            # 不连通的子图：从该 link 起再遍历
            rest_map[nm] = np.eye(4)
            warnings.append(f"Link {nm} 与根 {root_link} 不连通，该子树以原点为参考")
            q2 = [nm]
            visited.add(nm)
            while q2:
                cur = q2.pop(0)
                for rj in children_map.get(cur, []):
                    ch = rj["body1"]
                    if ch in rest_map:
                        continue
                    rest_map[ch] = rest_map[cur] @ rj["origin"]
                    visited.add(ch)
                    q2.append(ch)

    for nm in link_names:
        T = rest_map[nm]
        body = Body(
            id=nm,
            name=nm,
            rest_pose=T.copy(),
            mesh=link_meshes[nm],
            color=link_color[nm],
            meta={
                "world_pose": T.copy(),
                **link_meta[nm],
            },
        )
        mech.add_body(body)

    for rj in raw_joints:
        T0 = rj["origin"].copy()
        if rj["is_tree"]:
            T1 = np.eye(4)
            ax_joint_local = rj["axis"].copy()
        else:
            # 闭环关节：T0 仍为相对 parent 的原点帧；T1 把该帧映射到已由树确定的 child 局部系
            Tj_world = rest_map[rj["body0"]] @ rj["origin"]
            T1 = inv_T(rest_map[rj["body1"]]) @ Tj_world
            ax_joint_local = rj["axis"].copy()
        j = Joint(
            id=rj["id"],
            name=rj["name"],
            type=rj["type"],
            body0=rj["body0"],
            body1=rj["body1"],
            T0=T0,
            T1=T1,
            axis=ax_joint_local,
            lower=float(rj["lower"]),
            upper=float(rj["upper"]),
            meta={"usd_path": None, "urdf_type": rj["raw_type"], "urdf_closure": not rj["is_tree"]},
        )
        mech.add_joint(j)

    # 默认 base/ee 建议（base 默认 root link；ee 用名称/拓扑启发式）
    base_hint = root_link
    try:
        sb, se = suggest_base_ee(mech)
        ee_hint = se if se in mech.bodies else (link_names[-1] if len(link_names) > 1 else root_link)
        # 名称明显是 base 时仍以树根为准更可靠
        if sb in mech.bodies and sb != WORLD_ID and ("base" in (sb or "").lower() or "base" in (mech.bodies[sb].name or "").lower()):
            base_hint = sb if sb == root_link else root_link
    except Exception:
        ee_hint = link_names[-1] if link_names else root_link
    if ee_hint == base_hint and len(link_names) > 1:
        ee_hint = link_names[-1]
    normalize_rest_to_base(mech, base_hint)
    for b in mech.bodies.values():
        if not b.is_world:
            b.meta["world_pose"] = b.rest_pose.copy()
    mech.meta["default_base"] = base_hint
    mech.meta["default_ee"] = ee_hint
    mech.meta["urdf_warnings"] = warnings
    mech.meta["source_format"] = "urdf"
    return mech