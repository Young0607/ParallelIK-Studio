# -*- coding: utf-8 -*-
"""screw.py — 螺旋理论：支链识别、约束螺旋、平台自由度、驱动完备性与运动趋势。

坐标与符号约定（与 kinematics.py 一致）：
  * 运动螺旋 Twist  ξ = [ω; v_O] ∈ R^6，v_O 为世界（基座）原点处的线速度；
  * 力螺旋 Wrench  ζ = [f; m_O] ∈ R^6，m_O 为对世界原点的力矩；
  * 互易（reciprocal）条件：ξᵀ ζ = ω·m_O + v_O·f = 0；
  * 支链瞬时螺旋系 T_l = [ξ_1 ... ξ_r]；约束螺旋空间 = null(T_lᵀ)；
  * 平台允许瞬时运动 = ⋂_l span(T_l) 的对偶零空间 = null(Wᵀ)，W 为全部约束螺旋拼成的矩阵。
"""
from __future__ import annotations

import math
from collections import deque
from typing import Any, Optional

import numpy as np
from scipy.linalg import null_space, qr

from .kinematics import KinematicModel


def _rank(A: np.ndarray, rtol: float = 1e-7) -> int:
    if A.size == 0:
        return 0
    sv = np.linalg.svd(A, compute_uv=False)
    if len(sv) == 0 or sv[0] < 1e-12:
        return 0
    return int(np.sum(sv > max(rtol * sv[0], 1e-10)))


def _lst(a) -> list:
    return [float(x) for x in np.asarray(a).reshape(-1)]


def _unit(v: np.ndarray) -> np.ndarray:
    n = float(np.linalg.norm(v))
    return v / n if n > 1e-12 else v


# ----------------------------------------------------------------------------
# 螺旋分类与几何解释
# ----------------------------------------------------------------------------
def describe_twist(xi: np.ndarray) -> dict:
    """描述 6 维运动螺旋 [ω; v_O]。"""
    xi = np.asarray(xi, dtype=float).reshape(6)
    w = xi[:3]
    v = xi[3:]
    wn = float(np.linalg.norm(w))
    vn = float(np.linalg.norm(v))
    if wn < 1e-9:
        return {
            "kind": "pure_translation",
            "label": "纯移动",
            "direction": _lst(_unit(v)),
            "omega": _lst(w),
            "velocity": _lst(v),
            "speed": vn,
            "pitch": None,
            "axis_point": None,
            "axis_direction": _lst(_unit(v)),
        }
    wu = w / wn
    vu = v / wn
    pitch = float(wu @ vu)
    v_perp = vu - pitch * wu
    q = np.cross(wu, v_perp)
    if abs(pitch) < 1e-6 * max(1.0, float(np.linalg.norm(vu))):
        kind = "pure_rotation"
        label = "纯转动"
        pitch_out = 0.0
        # 对纯转动，轴上点的垂直分量；可再加任意沿轴分量
        q = np.cross(wu, vu)
    elif abs(vn) < 1e-9:
        # 只有角速度、原点线速度为零
        kind = "pure_rotation"
        label = "纯转动"
        pitch_out = 0.0
        q = np.zeros(3)
    else:
        kind = "screw"
        label = "一般螺旋（转动+移动）"
        pitch_out = pitch
    return {
        "kind": kind,
        "label": label,
        "direction": _lst(wu),
        "omega": _lst(w),
        "velocity": _lst(v),
        "omega_norm": wn,
        "speed": vn,
        "pitch": pitch_out,
        "axis_point": _lst(q),
        "axis_direction": _lst(wu),
    }


def _dual_to_wrench(z: np.ndarray) -> np.ndarray:
    """互易对偶向量排列为 [m_O; f]（因为 Twist=[ω; v_O] 的互易积是 ω·m + v·f），
    转为物理解释用的 [f; m_O] 排列。"""
    z = np.asarray(z, dtype=float).reshape(6)
    return np.concatenate([z[3:], z[:3]])


def describe_wrench(zeta: np.ndarray) -> dict:
    """描述 6 维力螺旋 [f; m_O]。"""
    zeta = np.asarray(zeta, dtype=float).reshape(6)
    f = zeta[:3]
    m = zeta[3:]
    fn = float(np.linalg.norm(f))
    mn = float(np.linalg.norm(m))
    if fn < 1e-9:
        return {
            "kind": "pure_couple",
            "label": "纯力偶",
            "direction": _lst(_unit(m)),
            "force": _lst(f),
            "moment": _lst(m),
            "moment_norm": mn,
            "pitch": None,
            "line_point": None,
            "line_direction": _lst(_unit(m)),
        }
    fu = f / fn
    mu = m / fn
    pitch = float(fu @ mu)  # N·m / N = m
    m_perp = mu - pitch * fu
    q = np.cross(fu, m_perp)
    if abs(pitch) < 1e-6 * max(1.0, float(np.linalg.norm(mu))):
        kind = "pure_force"
        label = "纯力（力线）"
        pitch_out = 0.0
        q = np.cross(fu, mu)
    else:
        kind = "wrench"
        label = "一般力螺旋（力+力偶）"
        pitch_out = pitch
    return {
        "kind": kind,
        "label": label,
        "direction": _lst(fu),
        "force": _lst(f),
        "moment": _lst(m),
        "force_norm": fn,
        "moment_norm": mn,
        "pitch": pitch_out,
        "line_point": _lst(q),
        "line_direction": _lst(fu),
    }


# ----------------------------------------------------------------------------
# 支链识别
# ----------------------------------------------------------------------------
def find_limbs(model: KinematicModel, max_limbs: int = 24) -> list[dict]:
    """在关节图中找 base→ee 的内部节点不相交简单路径（并联机构支链）。
    返回每个 limb: {index, name, path: [{from, joint_id, sign, to}], bodies: [...], joints: [...]}.
    """
    adj = model.adjacency()
    base_id, ee_id = model.base_id, model.ee_id
    used_internal: set[str] = set()
    consumed_joints: set[str] = set()
    limbs: list[dict] = []

    def bfs() -> Optional[list[dict]]:
        # parent map: body -> (prev_body, joint_id, sign_from_prev)
        parent: dict[str, tuple[str, str, int]] = {}
        q_bfs = deque([base_id])
        visited = {base_id}
        while q_bfs:
            u = q_bfs.popleft()
            if u == ee_id:
                break
            for v, jid, sign in adj.get(u, []):
                if jid in consumed_joints:
                    continue
                if v in visited:
                    continue
                if v in used_internal:
                    continue
                visited.add(v)
                # sign is from u to v
                parent[v] = (u, jid, sign)
                q_bfs.append(v)
        if ee_id not in visited:
            return None
        # reconstruct
        edges: list[dict] = []
        cur = ee_id
        while cur != base_id:
            prev, jid, sign = parent[cur]
            edges.append({"from": prev, "joint_id": jid, "sign": sign, "to": cur})
            cur = prev
        edges.reverse()
        return edges

    while len(limbs) < max_limbs:
        edges = bfs()
        if not edges:
            break
        internal_bodies = [e["to"] for e in edges[:-1] if e["to"] not in (base_id, ee_id)]
        # 安全阀：若不增加新的内部节点且不消耗新关节，则强制消耗路径上的一个关节避免死循环
        new_nodes = [b for b in internal_bodies if b not in used_internal]
        if not new_nodes:
            # 仅含 1 条边（base→ee 单关节）或全已用节点：消耗第一个关节后加入
            consumed_joints.add(edges[0]["joint_id"])
        else:
            used_internal.update(new_nodes)
        jids = [e["joint_id"] for e in edges]
        bodies = [edges[0]["from"]] + [e["to"] for e in edges]
        limbs.append(
            {
                "index": len(limbs),
                "name": f"支链 {len(limbs) + 1}",
                "path": edges,
                "bodies": bodies,
                "joint_ids": jids,
                "joints": [model.joint_map[j].name for j in jids],
            }
        )
    return limbs


# ----------------------------------------------------------------------------
# 支链螺旋系 / 约束螺旋 / 平台自由度
# ----------------------------------------------------------------------------
def limb_screw_analysis(model: KinematicModel, q: np.ndarray, limbs: list[dict], poses, Jb=None, light: bool = False) -> list[dict]:
    """逐支链螺旋系分析。light=True 时跳过约束螺旋的文字描述/名称列表（实时秩检测不需要）。"""
    out = []
    for limb in limbs:
        cols = []
        for e in limb["path"]:
            j = model.joint_map[e["joint_id"]]
            if j.dof == 0:
                continue
            T_from = poses[e["from"]]
            tw = model.relative_joint_twist(j, T_from, e["sign"], q)  # 6×dof
            for k in range(tw.shape[1]):
                cols.append(tw[:, k])
        T_l = np.column_stack(cols) if cols else np.zeros((6, 0))
        r = _rank(T_l, 1e-7)
        if T_l.shape[1] == 0:
            N = np.eye(6)
        else:
            N = null_space(T_l.T, rcond=1e-8) if T_l.shape[0] > 0 else np.eye(6)
        # 标准化约束螺旋列
        if N.size:
            for k in range(N.shape[1]):
                nn = float(np.linalg.norm(N[:, k]))
                if nn > 1e-12:
                    N[:, k] /= nn
        if light:
            out.append(
                {
                    "index": limb["index"],
                    "name": limb["name"],
                    "dof_sum": int(T_l.shape[1]),
                    "twist_rank": r,
                    "constraint_dim": int(N.shape[1]),
                    "T": T_l,
                    "N": N,
                }
            )
            continue
        constraints = [describe_wrench(_dual_to_wrench(N[:, k])) for k in range(N.shape[1])]
        out.append(
            {
                "index": limb["index"],
                "name": limb["name"],
                "bodies": [model.mech.bodies[b].name for b in limb["bodies"]],
                "joint_ids": limb["joint_ids"],
                "joints": limb["joints"],
                "dof_sum": int(T_l.shape[1]),
                "twist_rank": r,
                "constraint_dim": int(N.shape[1]),
                "T": T_l,
                "N": N,
                "constraints": constraints,
            }
        )
    return out


def analyze_platform(model: KinematicModel, q: np.ndarray, limb_results: list[dict], graph_info: dict) -> dict:
    W_list = [lr["N"] for lr in limb_results if lr["N"].size > 0]
    W = np.hstack(W_list) if W_list else np.zeros((6, 0))
    rank_W = _rank(W, 1e-7)
    F = 6 - rank_W
    # 平台约束空间基：从各支链约束螺旋列中选线性无关子集（列主元 QR）。
    # 注意：这里不直接用 SVD 的 U 列，因为对偶向量 [m_O; f] 中 N·m 与 N 量纲不同，
    # 欧氏正交化会把不同支链的力线混合成"几乎纯力偶"的非物理组合；选原始支链约束列
    # 可以保证每条约束都对应真实支链的力螺旋（如 3-RRS 的 3 条水平约束力线）。
    # 全部约束列按支链顺序拼接，天然保持物理含义。
    if W.shape[1] > 0:
        _, R_qr, piv = qr(W, mode="economic", pivoting=True)
        diag = np.abs(np.diag(R_qr)) if R_qr.size else np.array([])
        if len(diag) and diag[0] > 1e-10:
            rankW = int(np.sum(diag > max(1e-7 * diag[0], 1e-10)))
        else:
            rankW = 0
        selected = sorted(int(k) for k in piv[:rankW])
        global_constraints = [W[:, k] for k in selected]
        # 平台允许瞬时运动空间 = null(W^T)
        V = null_space(W.T, rcond=1e-8) if rankW > 0 else np.eye(6)
    else:
        global_constraints = []
        rankW = 0
        V = np.eye(6)
    # 重新确保维数 = F
    if V.shape[1] != F:
        # 数值保护
        if W.shape[1] > 0:
            V = null_space(W.T, rcond=1e-7)
        F = V.shape[1]
    Vw = V[:3, :]
    Vv = V[3:, :]
    r_R = _rank(Vw, 1e-7) if V.size else 0
    t_pure = max(0, F - r_R)
    r_lin = _rank(Vv, 1e-7) if V.size else 0

    # 纯移动方向：Vω c = 0
    trans_dirs: list[list[float]] = []
    if F > 0:
        C_t = null_space(Vw, rcond=1e-8) if r_R > 0 else np.eye(F)
        if C_t.shape[1] > 0:
            D = Vv @ C_t
            U_d, S_d, _ = np.linalg.svd(D, full_matrices=False)
            for k in range(min(U_d.shape[1], t_pure, len(S_d))):
                if S_d[k] > 1e-8 * (S_d[0] if len(S_d) else 1.0):
                    d = _unit(U_d[:, k])
                    # 统一符号：让主分量 > 0
                    idx = int(np.argmax(np.abs(d)))
                    if d[idx] < 0:
                        d = -d
                    trans_dirs.append(_lst(d))

    # 主转动螺旋：对 Vω 做 SVD，每个主方向给出单位角速度及对应螺旋
    principal_rotations: list[dict] = []
    if F > 0 and r_R > 0:
        Uw, Sw, Vtw = np.linalg.svd(Vw, full_matrices=False)
        for k in range(r_R):
            c = Vtw[k, :].copy()
            tw = V @ c
            wn = float(np.linalg.norm(tw[:3]))
            if wn < 1e-9:
                continue
            wu = tw[:3] / wn
            vu = tw[3:] / wn
            pitch = float(wu @ vu)
            if abs(pitch) < 1e-6:
                vu_perp = vu
                pitch_out = 0.0
                kind, label = "pure_rotation", "纯转动（瞬时转轴）"
            else:
                vu_perp = vu - pitch * wu
                pitch_out = pitch
                kind, label = "screw", "一般螺旋转动"
            q_axis = np.cross(wu, vu_perp)
            # 符号统一（q_axis = (ω×v)/||ω||² 对角速度符号不敏感，不随符号翻转）
            idx = int(np.argmax(np.abs(wu)))
            if wu[idx] < 0:
                wu, vu, vu_perp = -wu, -vu, -vu_perp
            principal_rotations.append(
                {
                    "kind": kind,
                    "label": label,
                    "direction": _lst(wu),
                    "pitch": pitch_out,
                    "axis_point": _lst(q_axis),
                    "unit_twist": _lst(np.concatenate([wu, vu])),
                }
            )

    # 前端 / 接口可直接使用的自由度控制通道：每个控件对应一条允许的运动螺旋。
    # 控件按"先转动、后移动"排序，与右侧自由度分解列表一致；滑块值即沿该螺旋的增量。
    dof_controls: list[dict] = []
    ee_rest = None
    rest_poses = getattr(model, "rest_poses", None)
    ee_id = getattr(model, "ee_id", None)
    if rest_poses and ee_id in rest_poses:
        ee_rest = np.asarray(rest_poses[ee_id], dtype=float)[:3, 3].copy()
    if ee_rest is None:
        ee_rest = np.zeros(3)

    def _fmt_vec(v: np.ndarray, digits: int = 3) -> str:
        return "(" + ", ".join(f"{float(x):.{digits}f}" for x in v) + ")"

    for k, rot in enumerate(principal_rotations, start=1):
        w = _unit(np.asarray(rot["direction"], dtype=float))
        q_axis = np.asarray(rot["axis_point"], dtype=float)
        # 同一条轴线上的点等价：把显示/锚点沿轴线移到最靠近动平台零位的位置
        q_disp = q_axis + float((ee_rest - q_axis) @ w) * w
        pitch = float(rot.get("pitch", 0.0))
        v = np.cross(q_disp, w) + pitch * w
        twist = np.concatenate([w, v])
        is_pure = rot.get("kind") == "pure_rotation"
        label = f"转动 R{k}" if is_pure else f"螺旋 R{k}"
        detail = f"轴 ω={_fmt_vec(w, 3)}，过点 {_fmt_vec(q_disp * 1000.0, 1)} mm"
        if not is_pure:
            detail += f"，节距 {pitch * 1000.0:.2f} mm/rad"
        dof_controls.append(
            {
                "id": f"R{k}",
                "kind": "rotation" if is_pure else "screw",
                "label": label,
                "detail": detail,
                "unit": "deg",
                "direction": _lst(w),
                "axis_point": _lst(q_disp),
                "pitch": pitch,
                "twist": _lst(twist),
                "step": 0.25,
                "jog_step": 0.5,
                "range_limit": 60.0,
            }
        )
    for k, d in enumerate(trans_dirs, start=1):
        dv = _unit(np.asarray(d, dtype=float))
        twist = np.concatenate([np.zeros(3), dv])
        dof_controls.append(
            {
                "id": f"T{k}",
                "kind": "translation",
                "label": f"移动 T{k}",
                "detail": f"方向 v={_fmt_vec(dv, 3)}（纯移动）",
                "unit": "mm",
                "direction": _lst(dv),
                "axis_point": None,
                "pitch": None,
                "twist": _lst(twist),
                "step": 0.1,
                "jog_step": 1.0,
                "range_limit": 60.0,
            }
        )

    dof_type = f"{r_R}R{t_pure}T"
    if F == 0:
        dof_type = "0R0T（完全约束）"
    elif r_R == 0:
        dof_type = f"{t_pure}T（纯移动）"
    elif t_pure == 0:
        dof_type = f"{r_R}R（纯转动）"

    # 由关节限位估计每个螺旋控制通道的可用行程（一阶线性化）：
    # 求满足 J_closure·dq=0 且 J_ee·dq=ξ 的最小范数 dq/ds，再由 q_i + dq_i·s ∈ [lo_i, hi_i]
    # 取所有 1-DOF 关节允许区间的交集，得到 ±s 的显示单位范围。
    # 仅作为滑块范围/限位提示的估计；精确边界仍由 IK 求解时的实时关节限位约束保证。
    try:
        _poses_lim, _Jb_lim = model.body_jacobians(q)
        if model.closure_joints:
            _, _Jc_lim, _ = model.closure_jacobian(q, _poses_lim, _Jb_lim)
        else:
            _Jc_lim = np.zeros((0, model.nq), dtype=float)
        _Jee_lim = _Jb_lim.get(model.ee_id)
        if _Jee_lim is not None and dof_controls:
            _A_lim = np.vstack([_Jc_lim, _Jee_lim]) if _Jc_lim.size else _Jee_lim
            _n_rows = _A_lim.shape[0]
            for c in dof_controls:
                _tw = np.asarray(c.get("twist", [0.0] * 6), dtype=float)
                _b = np.concatenate([np.zeros(max(0, _n_rows - 6), dtype=float), _tw]) if _n_rows > 6 else _tw
                try:
                    _dq, *_ = np.linalg.lstsq(_A_lim, _b, rcond=None)
                except Exception:
                    continue
                _s_hi = math.inf
                _s_lo = -math.inf
                for _j in model.joints:
                    if _j.type not in ("revolute", "prismatic"):
                        continue
                    _sl = model.joint_slices.get(_j.id)
                    if _sl is None:
                        continue
                    _idx = _sl.start
                    _vi = float(_dq[_idx])
                    if abs(_vi) < 1e-10:
                        continue
                    _qi = float(q[_idx])
                    _lo = float(model.q_lower[_idx])
                    _hi = float(model.q_upper[_idx])
                    if np.isfinite(_hi):
                        _bhi = (_hi - _qi) / _vi
                        if _vi > 0:
                            _s_hi = min(_s_hi, _bhi)
                        else:
                            _s_lo = max(_s_lo, _bhi)
                    if np.isfinite(_lo):
                        _blo = (_lo - _qi) / _vi
                        if _vi > 0:
                            _s_lo = max(_s_lo, _blo)
                        else:
                            _s_hi = min(_s_hi, _blo)
                _is_deg = c.get("unit") == "deg"
                _cap_disp = 180.0 if _is_deg else 300.0
                _cap_si = math.radians(_cap_disp) if _is_deg else _cap_disp * 1e-3
                _pos_si = max(0.0, min(_s_hi, _cap_si))
                _neg_si = max(0.0, min(-_s_lo, _cap_si))
                _mul = (180.0 / math.pi) if _is_deg else 1000.0
                _pos_disp = math.floor(_pos_si * _mul * 10.0 + 1e-9) / 10.0
                _neg_disp = math.floor(_neg_si * _mul * 10.0 + 1e-9) / 10.0
                c["range_pos"] = float(max(0.0, min(_pos_disp, _cap_disp)))
                c["range_neg"] = float(max(0.0, min(_neg_disp, _cap_disp)))
                c["range_limit"] = float(max(1.0, c["range_pos"], c["range_neg"]))
    except Exception:
        # 行程估计失败不影响核心螺旋分析与求解
        pass

    # 与图论/雅可比数值平台自由度对比
    dof_numeric = graph_info.get("platform_dof_numeric")
    match_numeric = dof_numeric is not None and int(dof_numeric) == int(F)

    warnings = []
    if not match_numeric and dof_numeric is not None:
        warnings.append(
            f"螺旋理论自由度 {F} 与雅可比零空间计算的平台瞬时自由度 {dof_numeric} 不一致，可能支链分解不完整或处于奇异位形"
        )
    if len(limb_results) <= 1 and rank_W == 0 and F == 6:
        warnings.append("仅识别到单条支链（串联/树状机构）；平台完整瞬时自由度 6")
    if len(dof_controls) != int(F):
        warnings.append(f"自由度控制通道数 {len(dof_controls)} 与螺旋自由度 {F} 不一致，可能存在数值退化")

    # 各支链约束是否冗余
    total_constraint_cols = sum(lr["N"].shape[1] for lr in limb_results)
    redundant = max(0, total_constraint_cols - rankW)

    return {
        "dof_screw": int(F),
        "dof_numeric": dof_numeric,
        "match_numeric": bool(match_numeric),
        "rotational_dof": int(r_R),
        "pure_translation_dof": int(t_pure),
        "linear_velocity_rank": int(r_lin),
        "type": dof_type,
        "translations": trans_dirs,
        "rotations": principal_rotations,
        "dof_controls": dof_controls,
        "constraint_rank": int(rankW),
        "constraint_basis": [describe_wrench(_dual_to_wrench(g)) for g in global_constraints],
        "redundant_constraints": int(redundant),
        "total_constraint_columns": int(total_constraint_cols),
        "allowed_twist_basis": [describe_twist(V[:, k]) for k in range(V.shape[1])],
        "twist_space_matrix": V,
        "W_matrix": W,
        "warnings": warnings,
    }


# ----------------------------------------------------------------------------
# 驱动件完备性
# ----------------------------------------------------------------------------
def analyze_drivers(model: KinematicModel, q: np.ndarray, driver_ids: list[str], platform_dof: int) -> dict:
    d = len(driver_ids)
    result: dict[str, Any] = {
        "ids": list(driver_ids),
        "names": [model.joint_map[j].name if j in model.joint_map else j for j in driver_ids],
        "count": d,
        "platform_dof": int(platform_dof),
        "rank": 0,
        "adequate": False,
        "over_actuated": False,
        "under_actuated": False,
        "singular_values": [],
        "condition_number": None,
        "columns": [],
        "G": np.zeros((6, d)),
        "warnings": [],
    }
    if d == 0:
        result["warnings"].append("尚未指定驱动件")
        result["under_actuated"] = platform_dof > 0
        return result
    try:
        dj = model.driver_jacobian(q, driver_ids)
    except Exception as exc:  # 非法驱动（如球铰）
        result["warnings"].append(f"驱动件设置失败: {exc}")
        return result
    G = dj["G"]
    result["G"] = G
    result["rank"] = int(dj["rank"])
    result["singular_values"] = dj["singular_values"]
    result["condition_number"] = dj["condition_number"]
    result["closure_rate_residuals"] = dj["closure_rate_residuals"]
    result["adequate"] = (dj["rank"] == platform_dof) and d >= platform_dof
    result["over_actuated"] = d > platform_dof
    result["under_actuated"] = dj["rank"] < platform_dof
    if not result["adequate"]:
        if dj["rank"] < platform_dof:
            result["warnings"].append(
                f"驱动秩 {dj['rank']} < 平台自由度 {platform_dof}：驱动不足以独立控制全部平台运动（欠驱动或处于奇异）"
            )
        elif d < platform_dof:
            result["warnings"].append(f"驱动数 {d} < 平台自由度 {platform_dof}")
    if result["over_actuated"] and result["adequate"]:
        result["warnings"].append(
            f"驱动数 {d} > 平台自由度 {platform_dof}：存在冗余驱动（过驱动），需协调分配"
        )
    if result["condition_number"] is not None and result["condition_number"] > 1e3:
        result["warnings"].append(
            f"驱动雅可比条件数较大（{result['condition_number']:.1f}）：接近奇异位形，速度传递可能失真"
        )
    for k, jid in enumerate(driver_ids):
        j = model.joint_map.get(jid)
        tw_col = G[:, k]
        desc = describe_twist(tw_col)
        unit = "rad/s" if (j and j.type == "revolute") else ("m/s" if j and j.type == "prismatic" else "1/s")
        desc.update(
            {
                "joint_id": jid,
                "name": j.name if j else jid,
                "joint_type": j.type if j else "?",
                "unit": unit,
                "twist": _lst(tw_col),
            }
        )
        result["columns"].append(desc)
    return result


# ----------------------------------------------------------------------------
# 运动趋势：给定驱动速率或末端目标 Twist → 全部连杆瞬时速度
# ----------------------------------------------------------------------------
def motion_trend(
    model: KinematicModel,
    q: np.ndarray,
    driver_ids: list[str],
    driver_rates: Optional[list[float]] = None,
    ee_twist: Optional[list[float]] = None,
) -> dict:
    """计算运动趋势（瞬时速度场）。
    输入二选一：
      * driver_rates: 各驱动件速率（rad/s 或 m/s）→ 正解出全部被动速率 → 各体 Twist
      * ee_twist: 期望平台 Twist [ω; v_O] → 反求驱动速率（最小范数）→ 各体 Twist
    """
    q = np.asarray(q, dtype=float)
    if not driver_ids:
        raise ValueError("未指定驱动件")
    dj = model.driver_jacobian(q, driver_ids)
    G = dj["G"]
    qdot_basis = dj["qdot_basis"]  # nq × d
    warnings: list[str] = []
    residual_twist = np.zeros(6)
    rates = np.zeros(len(driver_ids))
    mode = "drivers"
    if driver_rates is not None:
        rates = np.asarray(driver_rates, dtype=float).reshape(-1)
        if len(rates) != len(driver_ids):
            raise ValueError(f"驱动速率数量 {len(rates)} != 驱动件数量 {len(driver_ids)}")
        ee_v = G @ rates
    elif ee_twist is not None:
        mode = "ee_twist"
        ee_target = np.asarray(ee_twist, dtype=float).reshape(6)
        # 最小范数驱动速率：rates = G^+ ee_target
        if G.size:
            U, S, Vt = np.linalg.svd(G, full_matrices=False)
            tol = max(G.shape) * np.finfo(float).eps * (S[0] if len(S) else 1.0) * 100
            Sinv = np.where(S > tol, 1.0 / S, 0.0)
            G_pinv = (Vt.T * Sinv) @ U.T
            rates = G_pinv @ ee_target
        else:
            rates = np.zeros(len(driver_ids))
        ee_v = G @ rates
        residual_twist = ee_target - ee_v
        res_norm = float(np.linalg.norm(residual_twist))
        if res_norm > 1e-5:
            warnings.append(
                f"目标 Twist 有 {res_norm:.4g} 的分量不在平台允许运动空间（受约束螺旋限制），已给出最小二乘投影解"
            )
    else:
        raise ValueError("driver_rates 与 ee_twist 必须给出一个")

    poses, Jb = model.body_jacobians(q)
    qdot = qdot_basis @ rates if len(driver_ids) else np.zeros(model.nq)

    # 各刚体瞬时空间 Twist → 质心/体原点速度
    body_list = []
    for bid in model.active_bodies:
        b = model.mech.bodies[bid]
        T = poses[bid]
        p = T[:3, 3]
        V = Jb[bid] @ qdot if model.nq else np.zeros(6)
        w = V[:3]
        v_O = V[3:]
        v_p = v_O + np.cross(w, p)  # 体原点线速度（空间系）
        speed = float(np.linalg.norm(v_p))
        wn = float(np.linalg.norm(w))
        if wn < 1e-8 and speed < 1e-8:
            mtype = "静止"
        elif wn < 1e-8:
            mtype = "平动"
        elif speed < 1e-8:
            mtype = "定轴转动" if abs(float(_unit(w) @ v_O)) < 1e-6 else "转动"
        else:
            mtype = "一般运动"
        body_list.append(
            {
                "body_id": bid,
                "name": b.name,
                "is_base": bid == model.base_id,
                "is_ee": bid == model.ee_id,
                "position": _lst(p),
                "theta": _lst(T[:3, :3]),
                "omega": _lst(w),
                "velocity_origin": _lst(v_p),
                "speed": speed,
                "angular_speed": wn,
                "motion_type": mtype,
                "twist_spatial": _lst(V),
                "speed_arrow": _lst(_unit(v_p) if speed > 1e-12 else np.zeros(3)),
            }
        )

    # 关节速率
    joint_list = []
    for j in model.joints:
        if j.dof == 0:
            continue
        sl = model.joint_slices[j.id]
        qd = qdot[sl]
        if j.type == "revolute":
            val = float(qd[0])
            unit = "rad/s"
            desc = "角速度"
        elif j.type == "prismatic":
            val = float(qd[0])
            unit = "m/s"
            desc = "线速度"
        else:
            val = _lst(qd)
            unit = "rad/s (局部系)"
            desc = "球铰相对角速度矢量"
        joint_list.append(
            {
                "joint_id": j.id,
                "name": j.name,
                "type": j.type,
                "body0": model.mech.bodies[j.body0].name,
                "body1": model.mech.bodies[j.body1].name,
                "value": val,
                "unit": unit,
                "label": desc,
                "is_driver": j.id in driver_ids,
            }
        )

    ee_vel = next((b for b in body_list if b["body_id"] == model.ee_id), None)
    return {
        "mode": mode,
        "driver_ids": list(driver_ids),
        "driver_rates": _lst(rates),
        "ee_twist": _lst(ee_v),
        "ee_twist_description": describe_twist(ee_v),
        "target_twist": _lst(ee_twist) if ee_twist is not None else None,
        "residual_twist": _lst(residual_twist),
        "residual_norm": float(np.linalg.norm(residual_twist)),
        "qdot": _lst(qdot),
        "bodies": body_list,
        "joints": joint_list,
        "ee_velocity": _lst(np.array(ee_vel["velocity_origin"])) if ee_vel else None,
        "ee_omega": _lst(np.array(ee_vel["omega"])) if ee_vel else None,
        "warnings": warnings,
    }


# ----------------------------------------------------------------------------
# 完整分析（供 API / CLI / 前端使用）
# ----------------------------------------------------------------------------
def instantaneous_dof_controls(model: KinematicModel, q: Optional[np.ndarray] = None, base_controls: Optional[list[dict]] = None) -> list[dict]:
    """快速计算当前位形的平台瞬时允许运动通道（实时 IK 子步用）。

    与 analyze_mechanism() 中的平台螺旋分解数学等价：V = col(J_ee · null(J_closure))。
    传入 base_controls（装配零位基准通道）时，直接把每个基准单位螺旋投影到当前瞬时
    允许空间 V 并归一化：既保持通道编号/方向连续一致，又避免了在每个 IK 子步执行
    整套 analyze_mechanism（支链螺旋、驱动雅可比、描述文本、冗余统计），以及多维
    零空间 SVD 基底不唯一导致的通道旋转问题。Stewart / 五杆等可提速一个量级。
    """
    q = np.zeros(model.nq) if q is None else np.asarray(q, dtype=float)
    poses, Jb = model.body_jacobians(q)
    if model.nq == 0:
        return []
    if model.closure_joints:
        _, Jc, _ = model.closure_jacobian(q, poses, Jb)
        N = null_space(Jc, rcond=1e-8)
    else:
        N = np.eye(model.nq)
    Jee = Jb.get(model.ee_id)
    if Jee is None or N.size == 0:
        return []
    V_raw = Jee @ N
    U, S, _ = np.linalg.svd(V_raw, full_matrices=False)
    if len(S) == 0 or S[0] < 1e-12:
        return []
    F = int(np.sum(S > max(1e-7 * S[0], 1e-10)))
    if F <= 0:
        return []
    V = U[:, :F]

    if base_controls:
        # 把基准单位 Twist 投影到当前允许瞬时运动子空间
        B = np.column_stack([np.asarray(c.get("twist", [0.0] * 6), dtype=float) for c in base_controls])
        P = V @ (V.T @ B)
        out: list[dict] = []
        for i, c in enumerate(base_controls):
            b = np.asarray(c.get("twist", [0.0] * 6), dtype=float)
            p = P[:, i]
            cc = dict(c)
            if c.get("unit") == "deg":
                w = p[:3].copy()
                wn = float(np.linalg.norm(w))
                if wn < 0.15:
                    # 允许转动子空间几乎正交变化（接近奇异）→ 保留基准方向作降级
                    w = b[:3].copy()
                    v = b[3:].copy()
                else:
                    w = w / wn
                    v = p[3:] / wn
                pitch = float(w @ v)
                cc["direction"] = _lst(w)
                cc["twist"] = _lst(np.concatenate([w, v]))
                cc["pitch"] = pitch
                cc["kind"] = "rotation" if abs(pitch) < 1e-5 else "screw"
                # 过轴点：v = q×ω + pitch·ω → q_perp = ω×v / ||ω||²
                q_axis = np.cross(w, v - pitch * w)
                ee_rest = np.zeros(3)
                rest_poses = getattr(model, "rest_poses", None)
                ee_id = getattr(model, "ee_id", None)
                if rest_poses and ee_id in rest_poses:
                    ee_rest = np.asarray(rest_poses[ee_id], dtype=float)[:3, 3].copy()
                cc["axis_point"] = _lst(q_axis + float((ee_rest - q_axis) @ w) * w)
            else:
                v = p[3:].copy()
                vn = float(np.linalg.norm(v))
                if vn < 0.15:
                    v = b[3:].copy()
                    vn = float(np.linalg.norm(v))
                v = v / vn if vn > 1e-12 else np.zeros(3)
                cc["direction"] = _lst(v)
                cc["twist"] = _lst(np.concatenate([np.zeros(3), v]))
                cc["axis_point"] = None
                cc["pitch"] = None
            out.append(cc)
        return out

    # 无基准时仍给出通用“主转动 + 纯移动”分解（供独立调用/诊断）
    Vw = V[:3, :]
    Vv = V[3:, :]
    r_R = _rank(Vw, 1e-7) if V.size else 0
    t_pure = max(0, F - r_R)

    trans_dirs: list[np.ndarray] = []
    if F > 0:
        C_t = null_space(Vw, rcond=1e-8) if r_R > 0 else np.eye(F)
        if C_t.shape[1] > 0:
            D = Vv @ C_t
            U_d, S_d, _ = np.linalg.svd(D, full_matrices=False)
            for k in range(min(U_d.shape[1], t_pure, len(S_d))):
                if S_d[k] > 1e-8 * (S_d[0] if len(S_d) else 1.0):
                    d = _unit(U_d[:, k])
                    idx = int(np.argmax(np.abs(d)))
                    if d[idx] < 0:
                        d = -d
                    trans_dirs.append(d)

    principal_rotations: list[dict] = []
    if F > 0 and r_R > 0:
        Uw, Sw, Vtw = np.linalg.svd(Vw, full_matrices=False)
        for k in range(r_R):
            c = Vtw[k, :].copy()
            tw = V @ c
            wn = float(np.linalg.norm(tw[:3]))
            if wn < 1e-9:
                continue
            wu = tw[:3] / wn
            vu = tw[3:] / wn
            pitch = float(wu @ vu)
            if abs(pitch) < 1e-6:
                vu_perp = vu
                pitch_out = 0.0
                kind = "pure_rotation"
            else:
                vu_perp = vu - pitch * wu
                pitch_out = pitch
                kind = "screw"
            q_axis = np.cross(wu, vu_perp)
            idx = int(np.argmax(np.abs(wu)))
            if wu[idx] < 0:
                wu, vu, vu_perp = -wu, -vu, -vu_perp
            principal_rotations.append(
                {"kind": kind, "direction": _lst(wu), "pitch": pitch_out, "axis_point": _lst(q_axis)}
            )

    ee_rest = np.zeros(3)
    rest_poses = getattr(model, "rest_poses", None)
    ee_id = getattr(model, "ee_id", None)
    if rest_poses and ee_id in rest_poses:
        ee_rest = np.asarray(rest_poses[ee_id], dtype=float)[:3, 3].copy()

    controls: list[dict] = []
    for k, rot in enumerate(principal_rotations, start=1):
        w = _unit(np.asarray(rot["direction"], dtype=float))
        q_axis = np.asarray(rot["axis_point"], dtype=float)
        q_disp = q_axis + float((ee_rest - q_axis) @ w) * w
        pitch = float(rot.get("pitch", 0.0))
        v = np.cross(q_disp, w) + pitch * w
        controls.append(
            {
                "id": f"R{k}",
                "kind": "rotation" if rot.get("kind") == "pure_rotation" else "screw",
                "label": f"转动 R{k}",
                "unit": "deg",
                "direction": _lst(w),
                "axis_point": _lst(q_disp),
                "pitch": pitch,
                "twist": _lst(np.concatenate([w, v])),
                "step": 0.25,
                "jog_step": 0.5,
                "range_limit": 60.0,
            }
        )
    for k, d in enumerate(trans_dirs, start=1):
        dv = _unit(np.asarray(d, dtype=float))
        controls.append(
            {
                "id": f"T{k}",
                "kind": "translation",
                "label": f"移动 T{k}",
                "unit": "mm",
                "direction": _lst(dv),
                "axis_point": None,
                "pitch": None,
                "twist": _lst(np.concatenate([np.zeros(3), dv])),
                "step": 0.1,
                "jog_step": 1.0,
                "range_limit": 60.0,
            }
        )
    return controls


def analyze_mechanism(model: KinematicModel, q: Optional[np.ndarray] = None, driver_ids: Optional[list[str]] = None) -> dict:
    if q is None:
        q = np.zeros(model.nq)
    q = np.asarray(q, dtype=float)
    driver_ids = list(driver_ids or [])
    # 过滤无效驱动
    valid_drivers = []
    warnings = []
    for jid in driver_ids:
        if jid in model.joint_map:
            j = model.joint_map[jid]
            if j.dof == 1:
                valid_drivers.append(jid)
            else:
                warnings.append(f"驱动件 {j.name} 不是单自由度关节，已忽略")
        else:
            warnings.append(f"驱动件 {jid} 不在当前机构中，已忽略")
    driver_ids = valid_drivers

    positions = model.forward(q)
    numeric_poses, Jb = model.body_jacobians(q, positions)
    closure_errors = model.closure_errors(q, positions)
    gdof = model.graph_dof(q) if model.closure_joints else {
        "n_q": model.nq,
        "rank_closure": 0,
        "graph_dof": model.nq,
        "platform_dof_numeric": _rank(Jb[model.ee_id]) if model.nq else 0,
        "singular_values": [],
    }
    graph_info = {
        "n_bodies": len(model.active_bodies),
        "n_joints": len(model.joints),
        "n_tree_joints": len(model.tree_edges),
        "n_closure_joints": len(model.closure_joints),
        "n_q": int(gdof["n_q"]),
        "rank_closure": int(gdof["rank_closure"]),
        "graph_dof": int(gdof["graph_dof"]),
        "platform_dof_numeric": gdof.get("platform_dof_numeric"),
        "closure_singular_values": gdof.get("singular_values", []),
        "closure_pos_max_mm": closure_errors["closure_pos_max_m"] * 1000.0,
        "closure_rot_max_deg": math.degrees(closure_errors["closure_rot_max_rad"]),
        "closure_joints": closure_errors.get("closure_joints", []),
    }

    limbs = find_limbs(model)
    limb_results = limb_screw_analysis(model, q, limbs, positions, Jb)
    platform = analyze_platform(model, q, limb_results, graph_info)
    graph_info["platform_dof_numeric"] = platform["dof_numeric"]
    passive_dof = max(0, graph_info["graph_dof"] - int(platform["dof_screw"]))
    graph_info["internal_passive_dof"] = int(passive_dof)

    drivers_info = analyze_drivers(model, q, driver_ids, platform["dof_screw"])
    warnings.extend(platform.get("warnings", []))
    warnings.extend(drivers_info.get("warnings", []))

    # 序列化支链（去掉大矩阵）
    limbs_out = []
    for lr in limb_results:
        limbs_out.append(
            {
                "index": lr["index"],
                "name": lr["name"],
                "bodies": lr["bodies"],
                "joint_ids": lr["joint_ids"],
                "joints": lr["joints"],
                "dof_sum": lr["dof_sum"],
                "twist_rank": lr["twist_rank"],
                "constraint_dim": lr["constraint_dim"],
                "constraints": lr["constraints"],
            }
        )

    # 驱动列（不含矩阵）
    drivers_out = {k: v for k, v in drivers_info.items() if k != "G"}

    platform_out = {k: v for k, v in platform.items() if k not in ("twist_space_matrix", "W_matrix")}

    # 全局约束 = 独立约束螺旋基（若没有独立约束则空）
    # 每个约束螺旋按类型统计
    constraint_kinds = {}
    for c in platform_out["constraint_basis"]:
        constraint_kinds[c["kind"]] = constraint_kinds.get(c["kind"], 0) + 1

    return {
        "graph": graph_info,
        "limbs": limbs_out,
        "platform": platform_out,
        "constraint_kinds": constraint_kinds,
        "drivers": drivers_out,
        "warnings": warnings,
        "notes": [
            "平台自由度 = 6 − rank(W)，W 为各支链约束螺旋组成的矩阵",
            "纯移动维数 = F − rank(Vω)，即零角速度运动子空间维数",
            "驱动完备性：驱动雅可比 G 的秩应等于平台自由度（且驱动数不少于它）",
            "图论总自由度 n_q − rank(J_closure) 包含各支链内部被动自由度（如 S-P-S 腿绕自身轴自转）",
        ],
    }


# ----------------------------------------------------------------------------
# 逐位形螺旋约束秩检测（实时欠约束 / 降秩告警）
# ----------------------------------------------------------------------------
RANK_CHECK_RTOL = 1e-7


def constraint_rank_snapshot(
    model: KinematicModel,
    q: Optional[np.ndarray] = None,
    limbs: Optional[list[dict]] = None,
    driver_ids: Optional[list[str]] = None,
    poses=None,
    Jb=None,
) -> dict:
    """轻量计算当前位形的螺旋约束秩快照（不生成描述文本/IK 控件，供实时拖动调用）。

    检测四层秩：
      * 支链螺旋系 T_l 的秩（支链是否出现内部瞬时自运动/奇异）；
      * 全局约束螺旋矩阵 W = [N_1, N_2, ...] 的秩 → 平台瞬时自由度 F = 6 − rank(W)；
      * 闭环约束雅可比 J_closure 的秩 → 机构总瞬时自由度 n_q − rank(J_closure)；
      * 驱动雅可比 G 的秩（驱动能否独立控制名义平台自由度）。
    """
    q = np.zeros(model.nq) if q is None else np.asarray(q, dtype=float).reshape(-1)
    if poses is None or Jb is None:
        poses, Jb = model.body_jacobians(q)
    if limbs is None:
        limbs = find_limbs(model)
    limb_results = limb_screw_analysis(model, q, limbs, poses, Jb, light=True)
    ws = [lr["N"] for lr in limb_results if lr["N"].size > 0]
    W = np.hstack(ws) if ws else np.zeros((6, 0))
    if W.size:
        w_sv = np.linalg.svd(W, compute_uv=False)
        rank_w = 0 if (len(w_sv) == 0 or w_sv[0] < 1e-12) else int(np.sum(w_sv > max(RANK_CHECK_RTOL * w_sv[0], 1e-10)))
    else:
        w_sv = np.zeros(0)
        rank_w = 0

    Jc = None
    if getattr(model, "closure_joints", None):
        _, Jc, _ = model.closure_jacobian(q, poses, Jb)
        c_sv = np.linalg.svd(Jc, compute_uv=False) if Jc.size else np.zeros(0)
        rank_closure = 0 if (len(c_sv) == 0 or c_sv[0] < 1e-12) else int(np.sum(c_sv > max(RANK_CHECK_RTOL * c_sv[0], 1e-10)))
    else:
        rank_closure = 0
        c_sv = np.zeros(0)

    valid_drivers: list[str] = []
    for jid in (driver_ids or []):
        j = model.joint_map.get(jid)
        if j is not None and j.dof == 1:
            valid_drivers.append(jid)
    driver_rank = 0
    driver_sv = np.zeros(0)
    driver_cond = None
    if valid_drivers:
        try:
            dj = model.driver_jacobian(q, valid_drivers, poses=poses, Jb=Jb, Jc=Jc)
            driver_rank = int(dj.get("rank", 0))
            driver_sv = np.asarray(dj.get("singular_values", []), dtype=float)
            if len(driver_sv) and driver_sv[-1] > 1e-12:
                driver_cond = float(driver_sv[0] / driver_sv[-1])
        except Exception:
            driver_rank = 0
            driver_sv = np.zeros(0)
            driver_cond = None

    return {
        "n_q": int(model.nq),
        "constraint_rank": int(rank_w),
        "dof_screw": int(6 - rank_w),
        "constraint_cols": int(W.shape[1]),
        "constraint_singular_values": _lst(w_sv),
        "limb_twist_ranks": [int(lr["twist_rank"]) for lr in limb_results],
        "limb_dof_sums": [int(lr["dof_sum"]) for lr in limb_results],
        "limb_constraint_dims": [int(lr["constraint_dim"]) for lr in limb_results],
        "limb_names": [lr["name"] for lr in limb_results],
        "closure_rank": int(rank_closure),
        "graph_dof": int(model.nq - rank_closure),
        "closure_singular_values": _lst(c_sv),
        "driver_rank": int(driver_rank),
        "driver_count": int(len(valid_drivers)),
        "driver_singular_values": _lst(driver_sv),
        "driver_condition_number": driver_cond,
    }


def make_rank_baseline(snapshot: dict) -> dict:
    """从建模零位（名义位形）的秩快照提取实时检测基准。"""
    keys = (
        "n_q",
        "constraint_rank",
        "dof_screw",
        "limb_twist_ranks",
        "limb_dof_sums",
        "limb_constraint_dims",
        "limb_names",
        "closure_rank",
        "graph_dof",
        "driver_rank",
        "driver_count",
    )
    out = {}
    for k in keys:
        v = snapshot.get(k)
        out[k] = list(v) if isinstance(v, list) else v
    return out


def check_configuration_rank(
    model: KinematicModel,
    q: Optional[np.ndarray] = None,
    limbs: Optional[list[dict]] = None,
    baseline: Optional[dict] = None,
    driver_ids: Optional[list[str]] = None,
) -> dict:
    """在当前位形逐项比对螺旋约束秩与名义基准，发现降秩立即给出欠约束报错。

    约定：
      * 约束螺旋矩阵 W 降秩（rank(W) 低于名义值）或闭环约束雅可比降秩 →
        平台/机构瞬时自由度增加 = 欠约束；
      * 支链螺旋系降秩 → 支链内部瞬时自运动自由度 = 支链欠约束/奇异；
      * 驱动雅可比 G 降秩 → 驱动奇异（欠驱动/不可控），与平台欠约束区分标注。
    """
    q = np.zeros(model.nq) if q is None else np.asarray(q, dtype=float).reshape(-1)
    if limbs is None:
        limbs = find_limbs(model)
    snap = constraint_rank_snapshot(model, q, limbs=limbs, driver_ids=driver_ids)
    if not baseline:
        baseline = make_rank_baseline(snap)

    issues: list[dict] = []
    nom_rw = baseline.get("constraint_rank")
    cur_rw = snap["constraint_rank"]
    nom_f = baseline.get("dof_screw", 6 - int(nom_rw) if nom_rw is not None else None)
    cur_f = snap["dof_screw"]
    if nom_rw is not None and cur_rw < int(nom_rw):
        delta = int(nom_rw) - cur_rw
        issues.append(
            {
                "code": "constraint_rank_drop",
                "kind": "under_constrained",
                "under_constrained": True,
                "title": "欠约束 · 螺旋约束矩阵 W 降秩",
                "message": (
                    f"欠约束：当前位形螺旋约束矩阵 W 降秩（rank(W) {cur_rw} < 名义 {int(nom_rw)}），"
                    f"平台瞬时自由度 F = 6 − rank(W) 由 {nom_f} 增至 {cur_f}（多出 {delta} 个瞬时自由度）"
                ),
                "nominal": int(nom_rw),
                "current": cur_rw,
                "extra_dof": delta,
            }
        )
    elif nom_rw is not None and cur_rw > int(nom_rw):
        issues.append(
            {
                "code": "constraint_rank_rise",
                "kind": "over_constrained",
                "under_constrained": False,
                "title": "约束秩升高（过约束 / 锁死）",
                "message": (
                    f"约束螺旋矩阵 W 秩升高（rank(W) {cur_rw} > 名义 {int(nom_rw)}），"
                    f"平台瞬时自由度由 {nom_f} 降至 {cur_f}（可能过约束/锁死）"
                ),
                "nominal": int(nom_rw),
                "current": cur_rw,
            }
        )

    # 支链螺旋系降秩
    nom_limb_ranks = baseline.get("limb_twist_ranks") or []
    for i, cur_r in enumerate(snap["limb_twist_ranks"]):
        if i >= len(nom_limb_ranks):
            continue
        nom_r = int(nom_limb_ranks[i])
        if cur_r < nom_r:
            name = snap["limb_names"][i] if i < len(snap["limb_names"]) else f"支链 {i + 1}"
            issues.append(
                {
                    "code": "limb_twist_rank_drop",
                    "kind": "limb_under_constrained",
                    "under_constrained": True,
                    "limb": i + 1,
                    "title": f"欠约束 · {name}螺旋系 T_{i + 1} 降秩",
                    "message": (
                        f"欠约束：{name}螺旋系 T_{i + 1} 降秩（rank {cur_r} < 名义 {nom_r}），"
                        f"支链关节速率映射出现零空间，存在内部瞬时自运动自由度"
                    ),
                    "nominal": nom_r,
                    "current": int(cur_r),
                }
            )

    # 闭环约束雅可比降秩
    nom_rc = baseline.get("closure_rank")
    cur_rc = snap["closure_rank"]
    nom_g = baseline.get("graph_dof", snap["n_q"] - int(nom_rc) if nom_rc is not None else None)
    cur_g = snap["graph_dof"]
    if nom_rc is not None and cur_rc < int(nom_rc):
        delta = int(nom_rc) - cur_rc
        issues.append(
            {
                "code": "closure_rank_drop",
                "kind": "under_constrained",
                "under_constrained": True,
                "title": "欠约束 · 闭环约束雅可比 J_closure 降秩",
                "message": (
                    f"欠约束：当前位形闭环约束雅可比 J_closure 降秩（rank {cur_rc} < 名义 {int(nom_rc)}），"
                    f"机构瞬时自由度 n_q − rank(J_closure) 由 {nom_g} 增至 {cur_g}（多出 {delta} 个瞬时自由度）"
                ),
                "nominal": int(nom_rc),
                "current": cur_rc,
                "extra_dof": delta,
            }
        )
    elif nom_rc is not None and cur_rc > int(nom_rc):
        issues.append(
            {
                "code": "closure_rank_rise",
                "kind": "closure_over_constrained",
                "under_constrained": False,
                "title": "闭环约束雅可比秩升高",
                "message": (
                    f"闭环约束雅可比 J_closure 秩升高（rank {cur_rc} > 名义 {int(nom_rc)}），"
                    f"机构瞬时自由度由 {nom_g} 降至 {cur_g}"
                ),
                "nominal": int(nom_rc),
                "current": cur_rc,
            }
        )

    # 驱动雅可比降秩：属于驱动奇异/欠驱动警告，不等同于螺旋约束欠约束。
    # 并联机构在大范围运动中可能经过驱动雅可比降秩但平台螺旋约束仍满秩的位形，
    # 因此不阻断 IK/FK，只作为 warning 随响应下发。
    warnings: list[dict] = []
    nom_rg = baseline.get("driver_rank")
    cur_rg = snap["driver_rank"]
    if nom_rg is not None and cur_rg < int(nom_rg):
        warnings.append(
            {
                "code": "driver_rank_drop",
                "kind": "driver_singular",
                "title": "驱动雅可比 G 降秩（驱动奇异 / 欠驱动）",
                "message": (
                    f"驱动雅可比降秩：当前位形 rank(G) {cur_rg} < 名义 {int(nom_rg)}"
                    f"（平台名义自由度 {nom_f}），驱动奇异/欠驱动，当前驱动组合不能独立产生平台全部允许运动"
                ),
                "nominal": int(nom_rg),
                "current": cur_rg,
            }
        )

    if issues:
        codes = {x["code"] for x in issues}
        under = any(bool(x.get("under_constrained")) for x in issues)
        status = "under_constrained" if under else "rank_anomaly"
        first = issues[0]
        msg = first["message"]
        if under and "欠约束" not in msg:
            msg = "欠约束：" + msg
        heading = "欠约束：螺旋约束降秩" if under else first["title"]
    else:
        under = False
        status = "ok"
        heading = "螺旋约束满秩"
        msg = (
            f"当前位形螺旋约束满秩：rank(W) = {cur_rw}，平台瞬时自由度 {cur_f}，"
            f"闭环秩 {cur_rc}，驱动秩 {cur_rg}"
        )
        first = None

    return {
        "ok": len(issues) == 0,
        "error": len(issues) > 0,
        "status": status,
        "under_constrained": bool(under),
        "driver_singular": bool(warnings),
        "title": heading,
        "message": msg,
        "issues": issues,
        "warnings": warnings,
        "primary_issue": first["code"] if first else None,
        "baseline": dict(baseline),
        "current": snap,
    }