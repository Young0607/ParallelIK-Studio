# -*- coding: utf-8 -*-
"""dynamics.py — 并联机构逆动力学：由动平台运动（速度/角速度、加速度/角加速度）与六维外载
求各驱动关节所需力矩（转动副 N·m / 移动副 N）。

数学口径（全部在基座/空间系，SI 单位 m, kg, s, rad）：

1) 速度层（闭环速度约束 Jc·q̇ = 0）
   驱动速率 q̇_a → 全部广义速率 q̇ = Q·q̇_a（Q = driver_jacobian()["qdot_basis"]，nq×d），
   动平台空间 Twist V_ee = G·q̇_a（G = driver_jacobian()["G"]，6×d，Twist 取 [ω; v_O]，
   v_O 为空间原点 O 处的速度）。
   给定动平台参考点 P（动平台体坐标系原点，位置 p_P）的角速度 ω 与线速度 v_P：
       v_O = v_P − ω × p_P        （同一刚体：v_P = v_O + ω × p_P）
   驱动速率取最小范数解 q̇_a = G⁺ V；V 中不在 G 列空间的不可达分量就是残差 r_V。

2) 加速度层（闭环加速度约束 Jc·q̈ + J̇c·q̇ = 0）
   空间加速度 A = dV/dt = J·q̈ + J̇·q̇（对空间 Twist 求物质导数，A = [α; v̇_O]）。
   给定参考点 P 的角加速度 α 与物质线加速度 a_P：
       a_P = v̇_O + ω×v_O + α×p_P + ω×(ω×p_P)
       ⇒ v̇_O = a_P − α×p_P − ω×(ω×p_P) − ω×v_O
   （注意 ω×v_O 项：Twist 线性部分 v_O 的导数并不等于原点处物质点的加速度）
   拆分主动列 a 与被动列 p：q̈_p = −Jc_p⁺ (Jc_a·q̈_a + J̇c·q̇)，
   代入动平台加速度：
       A_ee = (Jee_a − Jee_p·Jc_p⁺·Jc_a)·q̈_a + (J̇ee − Jee_p·Jc_p⁺·J̇c)·q̇ ≡ G·q̈_a + b
   （第一项恒等于 G，模块内会数值校验；b 为“速度二次项/科氏加速度”部分）
   ⇒ q̈_a = G⁺ (A_target − b)；残差 r_A = G·q̈_a + b − A_target（目标中不可达的加速度分量）。
   J̇·q̇ 用中心差分：[J(q ⊕ h·q̇) − J(q ⊖ h·q̇)] / (2h)·q̇，其中 q ⊕ h·q̇ 用
   KinematicModel.increment 沿流形更新（球副为右乘 exp(δ)，与 qdot 坐标口径一致）。

3) 力层（虚功原理 / Jourdain 形式）
   对每个刚体 b（绝对空间 Jacobian Jb_b，Twist V_b = [ω_b; v_O,b]，加速度 A_b = Jb_b·q̈ + J̇b_b·q̇）：
       质心 c_b = R_b·com_b + p_b，空间惯量 I_c = R_b·I_body·R_bᵀ（I_body 为体坐标系下关于质心）
       Newton–Euler（关于空间原点 O 的旋量，A_b = dV_b/dt = [α_b; v̇_O,b]）：
         a_c = v̇_O + ω×v_O + α×c_b + ω×(ω×c_b)      （质心物质加速度，ω×v_O 不可漏）
         f_b = m_b·a_c
         n_b = I_c·α + ω×(I_c·ω) + c_b×f_b
         W_inertia,b = [n_b; f_b]        W_gravity,b = [c_b×m_b·g; m_b·g]
   作用在动平台参考点 P 的六维外载 W_P = [M_P; F] 平移到空间原点：n_O = M_P + p_P × F。
   虚功率平衡：τ_aᵀ·q̇_a = Σ_b V_bᵀ(W_inertia,b − W_gravity,b) − V_eeᵀ·W_ext,O
   ⇒ τ_a = Σ_b (Jb_b·Q)ᵀ(W_inertia,b − W_gravity,b) − Gᵀ·W_ext,O
   分项 τ = τ_inertia（全部运动刚体惯性力/陀螺项） + τ_gravity（重力） + τ_external（六维外载）。
   τ 为驱动件需沿驱动坐标正方向输出的广义力（转动副 N·m，移动副 N）。
"""
from __future__ import annotations

import math
from typing import Optional

import numpy as np

from .kinematics import KinematicModel

# 中心差分步长（在广义坐标速率流形上取 q ⊕ ±h·q̇）
_FD_STEP = 1e-6


class DynamicsError(ValueError):
    """逆动力学求解输入/位形错误。"""


def _skew(v: np.ndarray) -> np.ndarray:
    return np.array([[0.0, -v[2], v[1]], [v[2], 0.0, -v[0]], [-v[1], v[0], 0.0]], dtype=float)


def _vec3(x, name: str, default: Optional[list] = None) -> np.ndarray:
    if x is None:
        return np.zeros(3, dtype=float) if default is None else np.asarray(default, dtype=float).reshape(3)
    a = np.asarray(x, dtype=float).reshape(-1)
    if a.size != 3:
        raise DynamicsError(f"{name} 需要 3 个分量，实际 {a.size} 个")
    if not np.all(np.isfinite(a)):
        raise DynamicsError(f"{name} 含非有限数值")
    return a


def _pinv(A: np.ndarray, rel_tol: float = 1e-7) -> np.ndarray:
    """与 KinematicModel.driver_jacobian 同口径的 SVD 伪逆（相对阈值截断近零奇异值）。"""
    A = np.asarray(A, dtype=float)
    if A.size == 0:
        return np.zeros((A.shape[1], A.shape[0]), dtype=float)
    U, S, Vt = np.linalg.svd(A, full_matrices=False)
    if len(S) == 0 or S[0] <= 1e-14:
        return np.zeros((A.shape[1], A.shape[0]), dtype=float)
    tol = max(A.shape) * np.finfo(float).eps * S[0] * 100.0
    tol = max(tol, rel_tol * S[0])
    Sinv = np.where(S > tol, 1.0 / S, 0.0)
    return (Vt.T * Sinv) @ U.T


def _lst(a) -> list:
    return [float(x) for x in np.asarray(a, dtype=float).reshape(-1)]


def _fl(x) -> float:
    return float(x)


def body_inertial_props(model: KinematicModel, bid: str) -> dict:
    """读取刚体的质量属性（body.meta）：mass_kg、com_m（体坐标系）、inertia_kg_m2（体坐标系、关于质心）。"""
    meta = (model.mech.bodies[bid].meta or {}) if bid in model.mech.bodies else {}
    try:
        m = float(meta.get("mass_kg") or 0.0)
    except Exception:
        m = 0.0
    if not math.isfinite(m) or m < 0:
        m = 0.0
    try:
        com = np.asarray(meta.get("com_m") or [0.0, 0.0, 0.0], dtype=float).reshape(3)
        if not np.all(np.isfinite(com)):
            com = np.zeros(3)
    except Exception:
        com = np.zeros(3)
    try:
        I = np.asarray(meta.get("inertia_kg_m2") or np.zeros((3, 3)), dtype=float).reshape(3, 3)
        if not np.all(np.isfinite(I)):
            I = np.zeros((3, 3))
        I = 0.5 * (I + I.T)
    except Exception:
        I = np.zeros((3, 3))
    return {"mass_kg": m, "com_m": com, "inertia_kg_m2": I}


def inverse_dynamics(
    model: KinematicModel,
    q: np.ndarray,
    driver_ids: list[str],
    *,
    omega=(0.0, 0.0, 0.0),
    vel_p=(0.0, 0.0, 0.0),
    alpha=(0.0, 0.0, 0.0),
    acc_p=(0.0, 0.0, 0.0),
    wrench_p=(0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
    gravity=(0.0, 0.0, -9.81),
    include_gravity: bool = True,
    include_inertia: bool = True,
    max_force=None,
) -> dict:
    """逆动力学力矩求解（见模块文档）。全部输入/输出为基座（空间）坐标系，SI 单位。

    参数
    ----
    omega, vel_p : 动平台角速度 (rad/s) 与参考点 P（动平台体坐标系原点）的线速度 (m/s)
    alpha, acc_p : 动平台角加速度 (rad/s²) 与参考点 P 的线加速度 (m/s²)
    wrench_p     : 作用于 P 点的空间六维外载 [Mx,My,Mz,Fx,Fy,Fz]（N·m / N，力矩 + 力）
    gravity      : 重力加速度矢量 (m/s²)
    include_gravity / include_inertia : 是否计入重力项 / 惯性项
    max_force    : 可选，各驱动件配置上限（长度 d，与 drivers 同序；用于校核提示）
    """
    q = np.asarray(q, dtype=float).reshape(-1)
    if not driver_ids:
        raise DynamicsError("未设置驱动件，无法求解驱动力矩")
    d = len(driver_ids)
    w = _vec3(omega, "omega")
    vP = _vec3(vel_p, "vel_p")
    al = _vec3(alpha, "alpha")
    aP = _vec3(acc_p, "acc_p")
    wrench = np.asarray(wrench_p if wrench_p is not None else np.zeros(6), dtype=float).reshape(-1)
    if wrench.size != 6:
        raise DynamicsError(f"wrench 需要 6 个分量 [Mx,My,Mz,Fx,Fy,Fz]，实际 {wrench.size} 个")
    if not np.all(np.isfinite(wrench)):
        raise DynamicsError("六维外载含非有限数值")
    gvec = np.zeros(3) if not include_gravity else _vec3(gravity, "gravity")

    # ------------------------------------------------------------------
    # 0) 当前位形下的几何量
    # ------------------------------------------------------------------
    dj = model.driver_jacobian(q, driver_ids)
    G = np.asarray(dj["G"], dtype=float)            # 6×d
    Q = np.asarray(dj["qdot_basis"], dtype=float)   # nq×d
    active_idx = np.asarray(dj["active_indices"], dtype=int)
    passive_idx = np.asarray(dj["passive_indices"], dtype=int)
    poses, Jb = model.body_jacobians(q)
    Jee = Jb[model.ee_id]
    pP = np.asarray(poses[model.ee_id][:3, 3], dtype=float)  # 动平台参考点 P（体坐标系原点）在空间系位置
    if model.closure_joints:
        _, Jc, _ = model.closure_jacobian(q, poses, Jb)
    else:
        Jc = np.zeros((0, model.nq), dtype=float)

    warnings: list[str] = []

    # ------------------------------------------------------------------
    # 1) 速度层
    # ------------------------------------------------------------------
    vO_target = vP - np.cross(w, pP)                 # v_P = v_O + ω×p_P
    V_target = np.concatenate([w, vO_target])        # 空间 Twist [ω; v_O]
    G_pinv = _pinv(G)
    rates = G_pinv @ V_target
    V_ach = G @ rates
    qdot = Q @ rates
    w_ach = V_ach[:3]
    vO_ach = V_ach[3:]
    vP_ach = vO_ach + np.cross(w_ach, pP)
    res_w = w_ach - w
    res_vP = vP_ach - vP
    res_V = V_ach - V_target
    res_v_norm = _fl(np.linalg.norm(res_V))
    if res_v_norm > 1e-5 * max(1.0, float(np.linalg.norm(V_target))):
        warnings.append(
            f"目标速度旋量有 {res_v_norm:.4g} 的分量不在平台允许瞬时运动空间（G 的列空间），已按最小二乘投影取最接近的可达运动"
        )

    # ------------------------------------------------------------------
    # 2) 加速度层：J̇·q̇（中心差分）→ 闭环加速度约束 → q̈_a, q̈
    # ------------------------------------------------------------------
    h = _FD_STEP
    q_plus = model.increment(q, h * qdot)
    q_minus = model.increment(q, -h * qdot)
    poses_p, Jb_p = model.body_jacobians(q_plus)
    poses_m, Jb_m = model.body_jacobians(q_minus)
    Jee_dot_qdot = ((Jb_p[model.ee_id] - Jb_m[model.ee_id]) / (2.0 * h)) @ qdot
    Jdot_qdot: dict[str, np.ndarray] = {
        bid: ((Jb_p[bid] - Jb_m[bid]) / (2.0 * h)) @ qdot for bid in model.active_bodies
    }
    has_cl = Jc.shape[0] > 0
    if has_cl:
        _, Jc_p, _ = model.closure_jacobian(q_plus, poses_p, Jb_p)
        _, Jc_m, _ = model.closure_jacobian(q_minus, poses_m, Jb_m)
        Jc_dot_qdot = ((Jc_p - Jc_m) / (2.0 * h)) @ qdot
    else:
        Jc_dot_qdot = np.zeros(0, dtype=float)

    # P 点物质加速度 a_P = a_O,material + α×p_P + ω×(ω×p_P)，其中 a_O,material = v̇_O + ω×v_O
    # ⇒ 空间 Twist 导数 A = [α; v̇_O] 的线加速度目标为：
    aO_dot_target = aP - np.cross(al, pP) - np.cross(w, np.cross(w, pP)) - np.cross(w, vO_target)
    A_target = np.concatenate([al, aO_dot_target])

    G_consistency = 0.0
    if has_cl and len(passive_idx):
        Jc_a = Jc[:, active_idx]
        Jc_p = Jc[:, passive_idx]
        Jc_p_pinv = _pinv(Jc_p)
        Jee_p_term = Jee[:, passive_idx] @ Jc_p_pinv
        G_rebuilt = Jee[:, active_idx] - Jee_p_term @ Jc_a
        G_consistency = _fl(np.linalg.norm(G_rebuilt - G))
        b_acc = Jee_dot_qdot - Jee_p_term @ Jc_dot_qdot
    else:
        Jc_a = None
        Jc_p_pinv = None
        b_acc = Jee_dot_qdot

    qdd_a = G_pinv @ (A_target - b_acc)
    A_ach = G @ qdd_a + b_acc
    residual_A = A_ach - A_target
    res_a_norm = _fl(np.linalg.norm(residual_A))
    if res_a_norm > 1e-5 * max(1.0, float(np.linalg.norm(A_target)), float(np.linalg.norm(b_acc))):
        warnings.append(
            f"目标加速度有 {res_a_norm:.4g} 的分量不可由驱动加速度实现（超出 G 列空间 + 科氏项），已按最小二乘投影求解"
        )
    qdd = np.zeros(model.nq, dtype=float)
    qdd[active_idx] = qdd_a
    if Jc_p_pinv is not None and Jc_a is not None:
        qdd[passive_idx] = -Jc_p_pinv @ (Jc_a @ qdd_a + Jc_dot_qdot)
    cl_acc_res = _fl(np.linalg.norm(Jc @ qdd + Jc_dot_qdot)) if has_cl else 0.0

    al_ach = A_ach[:3]
    vO_dot_ach = A_ach[3:]
    aP_ach = vO_dot_ach + np.cross(w_ach, vO_ach) + np.cross(al_ach, pP) + np.cross(w_ach, np.cross(w_ach, pP))
    res_al = al_ach - al
    res_aP = aP_ach - aP

    # ------------------------------------------------------------------
    # 3) 力层：各刚体惯性旋量 / 重力旋量 → 虚功 → 驱动广义力
    # ------------------------------------------------------------------
    tau_in = np.zeros(d, dtype=float)
    tau_gr = np.zeros(d, dtype=float)
    tau_ex = np.zeros(d, dtype=float)
    p_in = 0.0
    p_gr = 0.0
    p_ex = 0.0
    moving_mass = 0.0
    n_moving = 0
    body_rows = []
    for bid in model.active_bodies:
        Tb = poses[bid]
        Rb = Tb[:3, :3]
        pb = Tb[:3, 3]
        props = body_inertial_props(model, bid)
        m = props["mass_kg"]
        c = Rb @ props["com_m"] + pb
        Ic = Rb @ props["inertia_kg_m2"] @ Rb.T
        JbQ = Jb[bid] @ Q                    # 6×d：驱动速率 → 该体空间 Twist
        Vb = Jb[bid] @ qdot                  # 当前速度场下该体空间 Twist
        Ab = Jb[bid] @ qdd + Jdot_qdot[bid]  # 该体空间加速度 [α; a_O]
        om = Vb[:3]
        vO_b = Vb[3:]
        alc = Ab[:3]
        vO_dot = Ab[3:]  # d/dt(v_O)：Twist 线性部分的物质导数
        # 质心物质加速度：a_c = v̇_O + ω×v_O + α×c + ω×(ω×c)
        # （前两项是“原点处物质点”的加速度；缺 ω×v_O 会破坏 dT/dt = ΣV·W_in 的能量恒等式）
        a_c = vO_dot + np.cross(om, vO_b) + np.cross(alc, c) + np.cross(om, np.cross(om, c))
        f_in = m * a_c
        n_in = Ic @ alc + np.cross(om, Ic @ om) + np.cross(c, f_in)
        W_in = np.concatenate([n_in, f_in])
        f_g = m * gvec
        W_gr = np.concatenate([np.cross(c, f_g), f_g])
        t_in_b = JbQ.T @ W_in
        t_gr_b = -(JbQ.T @ W_gr)
        if include_inertia:
            tau_in += t_in_b
            p_in += float(Vb @ W_in)
        tau_gr += t_gr_b
        p_gr += float(Vb @ W_gr)
        if m > 0 and float(np.linalg.norm(JbQ)) > 1e-12:
            moving_mass += m
            n_moving += 1
        body_rows.append(
            {
                "body_id": bid,
                "name": model.mech.bodies[bid].name,
                "is_ee": bid == model.ee_id,
                "is_base": bid == model.base_id,
                "mass_kg": m,
                "com_space": _lst(c),
                "wrench_inertia": _lst(W_in),
                "wrench_gravity": _lst(W_gr),
            }
        )

    M_P = wrench[:3]
    F_P = wrench[3:]
    n_O = M_P + np.cross(pP, F_P)
    W_ext_O = np.concatenate([n_O, F_P])
    tau_ex = -(G.T @ W_ext_O)
    p_ex = float(V_ach @ W_ext_O)  # V_ee 处外力功率（已在平衡式中带负号）

    tau_total = tau_gr + tau_in + tau_ex

    # ------------------------------------------------------------------
    # 4) 校核：虚功率恒等式（τ·q̇_a = Σ V_b·W_in − Σ V_b·W_grav − V_ee·W_ext）
    # ------------------------------------------------------------------
    p_act = float(tau_total @ rates)
    p_rhs = p_in - p_gr - p_ex
    power_diff = p_act - p_rhs

    # 驱动件逐项
    drivers_out = []
    name_by_id = {j.id: j for j in model.joints}
    for k, jid in enumerate(driver_ids):
        j = name_by_id.get(jid)
        jtype = j.type if j is not None else "revolute"
        unit = "N·m" if jtype == "revolute" else ("N" if jtype == "prismatic" else "—")
        item = {
            "joint_id": jid,
            "name": j.name if j is not None else jid,
            "type": jtype,
            "unit": unit,
            "tau": _fl(tau_total[k]),
            "tau_inertia": _fl(tau_in[k]),
            "tau_gravity": _fl(tau_gr[k]),
            "tau_external": _fl(tau_ex[k]),
            "rate": _fl(rates[k]),
            "accel": _fl(qdd_a[k]),
        }
        if max_force is not None and k < len(max_force):
            try:
                lim = float(max_force[k])
            except Exception:
                lim = float("nan")
            if math.isfinite(lim) and lim > 0:
                item["max_force"] = lim
                item["within_limit"] = abs(item["tau"]) <= lim
                if not item["within_limit"]:
                    warnings.append(
                        f"驱动件「{item['name']}」所需力矩 {item['tau']:.4g} {unit} 超过配置上限 {lim:g} {unit}"
                    )
        drivers_out.append(item)

    return {
        "ok": True,
        "units": {"length": "m", "angle": "rad", "force": "N", "moment": "N·m", "mass": "kg"},
        "driver_ids": list(driver_ids),
        "drivers": drivers_out,
        "tau_total": _lst(tau_total),
        "tau_inertia": _lst(tau_in),
        "tau_gravity": _lst(tau_gr),
        "tau_external": _lst(tau_ex),
        "driver_rates": _lst(rates),
        "driver_accels": _lst(qdd_a),
        "qdot": _lst(qdot),
        "qdd": _lst(qdd),
        "has_closure": bool(has_cl),
        "moving_mass_kg": _fl(moving_mass),
        "moving_body_count": int(n_moving),
        "platform_point": _lst(pP),
        "gravity": _lst(gvec),
        "include_gravity": bool(include_gravity),
        "include_inertia": bool(include_inertia),
        "wrench_P": {"moment": _lst(M_P), "force": _lst(F_P)},
        "twist": {
            "omega_target": _lst(w),
            "vel_P_target": _lst(vP),
            "omega_achieved": _lst(w_ach),
            "vel_P_achieved": _lst(vP_ach),
            "residual_omega": _lst(res_w),
            "residual_vel_P": _lst(res_vP),
            "residual_norm": res_v_norm,
            "residual_twist_O": _lst(res_V),
        },
        "accel": {
            "alpha_target": _lst(al),
            "acc_P_target": _lst(aP),
            "alpha_achieved": _lst(al_ach),
            "acc_P_achieved": _lst(aP_ach),
            "residual_alpha": _lst(res_al),
            "residual_acc_P": _lst(res_aP),
            "residual_norm": res_a_norm,
            "coriolis_acc_O": _lst(b_acc),
            "residual_acc_O": _lst(residual_A),
        },
        "checks": {
            "power_actuator": p_act,
            "power_inertia": p_in,
            "power_gravity": p_gr,
            "power_external": p_ex,
            "power_balance_diff": _fl(power_diff),
            "power_balance_ok": bool(abs(power_diff) <= 1e-7 * max(1.0, abs(p_act), abs(p_rhs))),
            "closure_accel_residual": cl_acc_res,
            "G_consistency": G_consistency,
        },
        "bodies": body_rows,
        "warnings": warnings,
    }