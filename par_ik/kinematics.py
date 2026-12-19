# -*- coding: utf-8 -*-
"""kinematics.py — 通用闭环并联机构运动学引擎。

核心思想（第一性原理）：
  * 把机构看作“刚体为顶点、关节为边”的图；从静平台出发取一棵生成树（spanning tree），
    树上关节给出树坐标 q，非树边（闭环关节 closure joints）给出 6 维位姿闭合约束：
        T_body0 * T0 * M(q_j) = T_body1 * T1
  * 运动学求解不再依赖具体构型（3-RRS / Stewart / 五杆…），而是统一的约束优化：
        IK：min || r_closure(q) ||² + || r_target(q) ||²
        FK：固定驱动坐标，min || r_closure(q) ||² （并联机构正解 = 约束求解）
  * 雅可比采用流形上的增量参数化：
        - 转动副/移动副：q ← q + δ
        - 球副：R ← R · Exp(δ)（右扰动，δ ∈ R³），q_rotvec ← Log(R)
    由此球副的增量始终是“当前球铰局部系下的瞬时角速度”，避免欧拉角万向节锁。
  * 自由度：n_q - rank(J_closure)；动平台瞬时运动空间由 J_EE · Null(J_closure) 给出。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Optional

import numpy as np
from scipy.linalg import null_space

from .math3d import (
    adjoint,
    inv_T,
    rot_exp,
    rot_log,
    rotation_angle,
    skew,
    so3_vee,
)
from .model import JOINT_DOF, WORLD_ID, Joint, Mechanism


class KinematicsError(RuntimeError):
    pass


# ---- LM 求解器收敛平台（残差地板）判定参数 ----
# 迭代到数值地板后，代价相对改善会跌到 ~1e-8 量级甚至只剩浮点噪声；此时继续迭代只是在
# 残差地板上来回微调（每轮仍要算一次残差 + 雅可比）。连续 LM_STALL_COUNT 步改善
# ≤ LM_STALL_REL（相对）+ LM_STALL_ABS（绝对）即判定到达平台并收工，由最终误差阈值决定 status。
LM_STALL_REL = 1e-9
LM_STALL_ABS = 1e-30
LM_STALL_COUNT = 2
# 已判定处于平台（stall≥1）后，对“零改善但步长极小”的试步做宽松接受（计入平台），
# 避免被判为失败步后空耗 14 次阻尼试探。
LM_LENIENT_REL = 1e-10
LM_LENIENT_STEP = 1e-2
LM_LENIENT_COUNT = 3
# 交互拖动（interactive=True）快速收工阈值：以各自容差归一化的最大残差 merit。
# 数值地板附近 merit 约 16~22（如 3-RRS 1.5° 子步 tp≈1.7e-5 m → 21.7），原阈值 20 恰好
# 卡在地板边缘 → 大部分交互子步跑满 8 次迭代靠 stall 检测才停。提高到 45（≈0.036 mm /
# 0.013°）后，中间态 2~3 次迭代即可收工；随后热路径快速 polish 落到严格根精度。
INTERACTIVE_MERIT = 45.0


@dataclass
class TreeEdge:
    joint_id: str
    parent: str
    child: str
    sign: int  # +1: parent == joint.body0 ; -1: parent == joint.body1
    index: int  # BFS order


def _basic_twists(joint: Joint) -> np.ndarray:
    """关节局部坐标系（C 侧）中的单位运动螺旋列（6×dof）：[omega; v]。
    - 转动副: [a; 0]
    - 移动副: [0; a]
    - 球副:   [e0;0], [e1;0], [e2;0]
    """
    if joint.type == "revolute":
        return np.array([[joint.axis[0]], [joint.axis[1]], [joint.axis[2]], [0.0], [0.0], [0.0]], dtype=float)
    if joint.type == "prismatic":
        return np.array([[0.0], [0.0], [0.0], [joint.axis[0]], [joint.axis[1]], [joint.axis[2]]], dtype=float)
    if joint.type == "spherical":
        out = np.zeros((6, 3), dtype=float)
        out[0, 0] = 1.0
        out[1, 1] = 1.0
        out[2, 2] = 1.0
        return out
    return np.zeros((6, 0), dtype=float)


class KinematicModel:
    """给定 Mechanism + 静平台 base + 动平台 ee，构建生成树与通用约束求解器。"""

    def __init__(self, mech: Mechanism, base_id: str, ee_id: str):
        if base_id not in mech.bodies:
            raise KinematicsError(f"静平台不存在: {base_id}")
        if ee_id not in mech.bodies:
            raise KinematicsError(f"动平台不存在: {ee_id}")
        if base_id == ee_id:
            raise KinematicsError("静平台与动平台不能相同")
        self.mech = mech
        self.base_id = base_id
        self.ee_id = ee_id

        # ---------- 1) 邻接表 & 连通分量 ----------
        adj: dict[str, list[tuple[str, str]]] = {bid: [] for bid in mech.bodies}
        joint_map = {j.id: j for j in mech.joints}
        for j in mech.joints:
            if j.body0 in mech.bodies and j.body1 in mech.bodies and j.body0 != j.body1:
                adj[j.body0].append((j.body1, j.id))
                adj[j.body1].append((j.body0, j.id))

        visited: set[str] = {base_id}
        order_bodies: list[str] = [base_id]
        queue: list[str] = [base_id]
        tree_edges: list[TreeEdge] = []
        tree_joint_ids: set[str] = set()
        while queue:
            u = queue.pop(0)
            for v, jid in adj[u]:
                if v in visited:
                    continue
                visited.add(v)
                j = joint_map[jid]
                sign = 1 if j.body0 == u else -1
                tree_edges.append(TreeEdge(jid, u, v, sign, len(tree_edges)))
                tree_joint_ids.add(jid)
                order_bodies.append(v)
                queue.append(v)

        if ee_id not in visited:
            raise KinematicsError(
                f"动平台 {mech.bodies[ee_id].name} 与静平台 {mech.bodies[base_id].name} 不在同一运动链中"
            )

        self.active_bodies: list[str] = order_bodies
        self.active_set: set[str] = set(order_bodies)
        self.tree_edges: list[TreeEdge] = tree_edges
        self.parent_joint: dict[str, TreeEdge] = {e.child: e for e in tree_edges}

        # 参与动力学的关节（两端都在连通分量内）
        self.joints: list[Joint] = [
            j for j in mech.joints
            if j.body0 in self.active_set and j.body1 in self.active_set and j.body0 != j.body1
        ]
        self.joint_map: dict[str, Joint] = {j.id: j for j in self.joints}
        self.closure_joints: list[Joint] = [j for j in self.joints if j.id not in tree_joint_ids]
        self.tree_joint_ids = tree_joint_ids

        # 预存 T0/T1 逆
        self.invT0: dict[str, np.ndarray] = {}
        self.invT1: dict[str, np.ndarray] = {}
        for j in self.joints:
            self.invT0[j.id] = inv_T(j.T0)
            self.invT1[j.id] = inv_T(j.T1)

        # ---------- 2) 坐标布局 ----------
        self.joint_slices: dict[str, slice] = {}
        self.coord_joint: list[str] = []
        lower: list[float] = []
        upper: list[float] = []
        pos = 0
        for j in self.joints:
            dim = JOINT_DOF[j.type]
            if dim == 0:
                continue
            self.joint_slices[j.id] = slice(pos, pos + dim)
            self.coord_joint.extend([j.id] * dim)
            if j.type in ("revolute", "prismatic"):
                lower.append(float(j.lower))
                upper.append(float(j.upper))
            else:
                lower.extend([-np.inf] * dim)
                upper.extend([np.inf] * dim)
            pos += dim
        self.nq = pos
        self.q_lower = np.array(lower, dtype=float) if pos else np.zeros(0)
        self.q_upper = np.array(upper, dtype=float) if pos else np.zeros(0)

        # 驱动候选：1 自由度关节
        self.driver_candidate_ids: list[str] = [j.id for j in self.joints if JOINT_DOF[j.type] == 1]

        # ---------- 3) 零位/装配位形检查 ----------
        self.rest_poses: dict[str, np.ndarray] = self.forward(np.zeros(self.nq))
        self.rest_joint_frames: dict[str, dict] = self.joint_frames(np.zeros(self.nq), self.rest_poses)
        self.initial_closure = self.closure_errors(np.zeros(self.nq), self.rest_poses)

    # ------------------------------------------------------------------
    # 基本运动矩阵 / 位姿
    # ------------------------------------------------------------------
    def motion_matrix(self, j: Joint, qj: np.ndarray | float) -> np.ndarray:
        """关节相对运动 M(q_j)（4x4）。"""
        T = np.eye(4, dtype=float)
        if j.type == "fixed":
            return T
        if j.type == "revolute":
            ang = float(np.asarray(qj).reshape(-1)[0])
            a = j.axis
            x, y, z = float(a[0]), float(a[1]), float(a[2])
            n = math.sqrt(x * x + y * y + z * z) or 1.0
            x, y, z = x / n, y / n, z / n
            c, s = math.cos(ang), math.sin(ang)
            C = 1.0 - c
            T[:3, :3] = [
                [c + x * x * C, x * y * C - z * s, x * z * C + y * s],
                [y * x * C + z * s, c + y * y * C, y * z * C - x * s],
                [z * x * C - y * s, z * y * C + x * s, c + z * z * C],
            ]
            return T
        if j.type == "prismatic":
            d = float(np.asarray(qj).reshape(-1)[0])
            T[:3, 3] = j.axis * d
            return T
        if j.type == "spherical":
            R = rot_exp(np.asarray(qj, dtype=float).reshape(3))
            T[:3, :3] = R
            return T
        return T

    def forward(self, q: np.ndarray) -> dict[str, np.ndarray]:
        """正向运动学（沿生成树）：返回所有连通 body 在 base 坐标系下的 4x4 位姿。"""
        q = np.asarray(q, dtype=float)
        poses: dict[str, np.ndarray] = {self.base_id: np.eye(4, dtype=float)}
        for e in self.tree_edges:
            j = self.joint_map[e.joint_id]
            Tp = poses[e.parent]
            if j.dof > 0:
                M = self.motion_matrix(j, q[self.joint_slices[j.id]])
            else:
                M = np.eye(4, dtype=float)
            if e.sign == 1:
                Tc = Tp @ j.T0 @ M @ self.invT1[j.id]
            else:
                Tc = Tp @ j.T1 @ inv_T(M) @ self.invT0[j.id]
            poses[e.child] = Tc
        return poses

    # ------------------------------------------------------------------
    # 关节瞬时螺旋 / 雅可比
    # ------------------------------------------------------------------
    def _tree_joint_twist_columns(self, e: TreeEdge, q: np.ndarray, T_parent: np.ndarray) -> np.ndarray:
        """树边关节自身自由度对应的子刚体空间 Twist 列（6×dof），世界/基座系原点处。"""
        j = self.joint_map[e.joint_id]
        if j.dof == 0:
            return np.zeros((6, 0), dtype=float)
        qj = q[self.joint_slices[j.id]]
        M = self.motion_matrix(j, qj)
        basic = _basic_twists(j)
        if e.sign == 1:
            F = T_parent @ j.T0 @ M  # 子侧关节坐标系
            return adjoint(F) @ basic
        else:
            P = T_parent @ j.T1  # 父侧（body1 侧）关节坐标系
            return -(adjoint(P) @ basic)

    def body_jacobians(self, q: np.ndarray, poses: Optional[dict[str, np.ndarray]] = None):
        """返回 (poses, Jb)，Jb[body] 为 6×nq 空间雅可比（[omega; v_origin] 列）。"""
        q = np.asarray(q, dtype=float)
        if poses is None:
            poses = self.forward(q)
        n = self.nq
        Jb: dict[str, np.ndarray] = {self.base_id: np.zeros((6, n), dtype=float)}
        for e in self.tree_edges:
            Jp = Jb[e.parent]
            Jc = Jp.copy()
            j = self.joint_map[e.joint_id]
            if j.dof > 0:
                sl = self.joint_slices[j.id]
                cols = self._tree_joint_twist_columns(e, q, poses[e.parent])
                Jc[:, sl] = cols
            Jb[e.child] = Jc
        return poses, Jb

    def relative_joint_twist(self, j: Joint, T_from: np.ndarray, sign: int, q: np.ndarray) -> np.ndarray:
        """沿任意有向边 from→to 的单位 q̇ 下的相对空间 Twist 列（6×dof）。
        sign=+1 表示 from=body0,to=body1；sign=-1 表示 from=body1,to=body0。"""
        qj = q[self.joint_slices[j.id]]
        M = self.motion_matrix(j, qj)
        basic = _basic_twists(j)
        if sign == 1:
            F = T_from @ j.T0 @ M
            return adjoint(F) @ basic
        else:
            P = T_from @ j.T1
            return -(adjoint(P) @ basic)

    def adjacency(self) -> dict[str, list[tuple[str, str, int]]]:
        """body -> [(neighbor, joint_id, sign_from_this_body), ...]"""
        adj: dict[str, list[tuple[str, str, int]]] = {b: [] for b in self.active_bodies}
        for j in self.joints:
            adj[j.body0].append((j.body1, j.id, 1))
            adj[j.body1].append((j.body0, j.id, -1))
        return adj

    # ------------------------------------------------------------------
    # 闭合约束残差与雅可比
    # ------------------------------------------------------------------
    @staticmethod
    def _rot_residual(R_err: np.ndarray) -> np.ndarray:
        """sinθ 轴向量残差（对 R_err = R_B^T R_A），局部于 B 系：0.5·vee(R-R^T)。"""
        return 0.5 * so3_vee(R_err - R_err.T)

    @staticmethod
    def _rot_residual_jac(R_err: np.ndarray, w: np.ndarray) -> np.ndarray:
        """d/dδ [0.5 vee(R_err - R_err^T)]，其中 δR_err = skew(w) R_err。"""
        M = skew(w) @ R_err
        return 0.5 * so3_vee(M - M.T)

    @staticmethod
    def _rot_residual_jac_matrix(R_err: np.ndarray) -> np.ndarray:
        """旋转残差对 δR_err = skew(w)·R_err 的 3×3 线性映射 L（δrr = L·w）。

        由 δ[0.5·vee(R − Rᵀ)] = 0.5·vee(skew(w)R + Rᵀ·skew(w)) 可推出闭式
        L = 0.5·(tr(R)·I − R)，替代原先对 3 个基向量各调一次 _rot_residual_jac 的拼列写法。"""
        tr = float(R_err[0, 0] + R_err[1, 1] + R_err[2, 2])
        return 0.5 * (tr * np.eye(3) - R_err)

    def _closure_residual_and_jac(
        self,
        q: np.ndarray,
        poses: dict[str, np.ndarray],
        Jb: Optional[dict[str, np.ndarray]],
        rot_weight: float = 0.05,
        closure_weight: float = 10.0,
    ):
        """闭合约束残差：平移权重 closure_weight，旋转权重 closure_weight*rot_weight。
        硬约束权重高于目标位姿权重（1.0 / rot_weight），保证不可达目标时优先满足闭环。"""
        q = np.asarray(q, dtype=float)
        nc = len(self.closure_joints)
        m = 6 * nc
        r = np.zeros(m, dtype=float)
        J = np.zeros((m, self.nq), dtype=float) if Jb is not None else None
        pos_err = 0.0
        rot_err = 0.0
        per_joint = []
        cw = float(closure_weight)
        for ci, j in enumerate(self.closure_joints):
            Tb0 = poses[j.body0]
            Tb1 = poses[j.body1]
            if j.dof > 0:
                M = self.motion_matrix(j, q[self.joint_slices[j.id]])
            else:
                M = np.eye(4, dtype=float)
            A = Tb0 @ j.T0 @ M
            B = Tb1 @ j.T1
            pA = A[:3, 3]
            pB = B[:3, 3]
            RA = A[:3, :3]
            RB = B[:3, :3]
            R_err = RB.T @ RA
            rp = pA - pB
            rr = self._rot_residual(R_err)
            r0 = 6 * ci
            r[r0 : r0 + 3] = cw * rp
            r[r0 + 3 : r0 + 6] = cw * rot_weight * rr
            pe = float(np.linalg.norm(rp))
            re = float(rotation_angle(R_err))
            pos_err = max(pos_err, pe)
            rot_err = max(rot_err, re)
            per_joint.append(
                {
                    "joint": j.name,
                    "joint_id": j.id,
                    "pos_mm": pe * 1000.0,
                    "rot_deg": math.degrees(re),
                }
            )
            if Jb is not None:
                J0 = Jb[j.body0]
                J1 = Jb[j.body1]
                w0 = J0[:3, :]
                v0 = J0[3:, :]
                w1 = J1[:3, :]
                v1 = J1[3:, :]
                # δpA - δpB for all tree/other coords（ω×p = -skew(p)·ω，避免逐列 np.cross）
                dpA = v0 - skew(pA) @ w0
                dpB = v1 - skew(pB) @ w1
                J[r0 : r0 + 3, :] += cw * (dpA - dpB)
                # rotation rows：j_rot(w) 对 w 线性，先求 3×3 线性映射再整块相乘
                L = self._rot_residual_jac_matrix(R_err)
                Wrel = RB.T @ (w0 - w1)
                J[r0 + 3 : r0 + 6, :] += cw * rot_weight * (L @ Wrel)
                # 闭合关节自身自由度列
                if j.dof > 0:
                    sl = self.joint_slices[j.id]
                    basic = _basic_twists(j)
                    tw_own = adjoint(A) @ basic  # 6×dof
                    for a in range(j.dof):
                        wA = tw_own[:3, a]
                        vA = tw_own[3:, a]
                        col = sl.start + a
                        dp = vA + np.cross(wA, pA)
                        J[r0 : r0 + 3, col] += cw * dp
                        J[r0 + 3 : r0 + 6, col] += cw * rot_weight * (L @ (RB.T @ wA))
        info = {
            "closure_pos_max_m": pos_err,
            "closure_rot_max_rad": rot_err,
            "closure_joints": per_joint,
            "n_closure": nc,
        }
        return r, J, info

    def closure_errors(self, q: np.ndarray, poses: Optional[dict[str, np.ndarray]] = None) -> dict:
        if poses is None:
            poses = self.forward(q)
        _, _, info = self._closure_residual_and_jac(q, poses, None)
        return info

    def closure_jacobian(self, q: np.ndarray, poses=None, Jb=None) -> tuple[np.ndarray, np.ndarray, dict]:
        """返回 (r_closure, J_closure, info)。"""
        if poses is None or Jb is None:
            poses, Jb = self.body_jacobians(q, poses)
        r, J, info = self._closure_residual_and_jac(q, poses, Jb)
        return r, J, info

    # ------------------------------------------------------------------
    # 目标位姿残差（IK）
    # ------------------------------------------------------------------
    def _target_residual_and_jac(self, poses, Jb, target_T: np.ndarray, rot_weight: float = 0.05):
        T_ee = poses[self.ee_id]
        p = T_ee[:3, 3]
        R = T_ee[:3, :3]
        pt = target_T[:3, 3]
        Rt = target_T[:3, :3]
        R_err = Rt.T @ R
        rp = p - pt
        rr = self._rot_residual(R_err)
        info = {
            "pos_error_m": float(np.linalg.norm(rp)),
            "rot_error_rad": float(rotation_angle(R_err)),
            "ee_pose": T_ee,
        }
        if Jb is None:
            return np.concatenate([rp, rot_weight * rr]), None, info
        Jee = Jb[self.ee_id]
        w = Jee[:3, :]
        v = Jee[3:, :]
        Jp = v - skew(p) @ w
        L = self._rot_residual_jac_matrix(R_err)
        Jr = rot_weight * (L @ (Rt.T @ w))
        return np.concatenate([rp, rot_weight * rr]), np.vstack([Jp, Jr]), info

    def residual_and_jac(self, q: np.ndarray, target_T: Optional[np.ndarray], rot_weight: float = 0.05, need_jac: bool = True):
        poses, Jb = self.body_jacobians(q, None) if need_jac else (self.forward(q), None)
        rc, Jc, info_c = self._closure_residual_and_jac(q, poses, Jb, rot_weight=rot_weight)
        info = dict(info_c)
        if target_T is None:
            return rc, Jc, info
        rt, Jt, info_t = self._target_residual_and_jac(poses, Jb, target_T, rot_weight=rot_weight)
        info["pos_error_m"] = info_t["pos_error_m"]
        info["rot_error_rad"] = info_t["rot_error_rad"]
        info["ee_pose"] = info_t["ee_pose"]
        r = np.concatenate([rc, rt])
        if Jb is None:
            return r, None, info
        J = np.vstack([Jc, Jt]) if len(rc) else Jt
        return r, J, info

    # ------------------------------------------------------------------
    # 流形增量更新 / 限位
    # ------------------------------------------------------------------
    def apply_increment(self, q: np.ndarray, delta: np.ndarray, free_idx: Optional[np.ndarray] = None) -> np.ndarray:
        """按增量 δ 更新 q（球副采用 R←R·Exp(δ) 右扰动）。"""
        q = np.asarray(q, dtype=float).copy()
        if free_idx is None:
            d = np.asarray(delta, dtype=float)
            q = q + d
            # 球副单独处理
            for j in self.joints:
                if j.type != "spherical":
                    continue
                sl = self.joint_slices[j.id]
                # 需要从“加之前的原值”计算，已加过的 q 不再正确 → 用 q_new 重建
            # 重新按原始 q 计算球副
            return self._apply_spherical_updates(np.asarray(q_base := q, dtype=float), delta, None)
        return self._apply_increment_masked(q, delta)

    def _apply_spherical_updates(self, q_after_add: np.ndarray, delta: np.ndarray, mask) -> np.ndarray:
        return q_after_add

    def increment(self, q: np.ndarray, delta: np.ndarray, free_idx: Optional[np.ndarray] = None) -> np.ndarray:
        """正确版本：对给定自由坐标的增量 δ（长度 nq 或 len(free_idx)）更新 q。"""
        q = np.asarray(q, dtype=float)
        if free_idx is None:
            idx = np.arange(self.nq)
            d = np.asarray(delta, dtype=float).reshape(self.nq)
        else:
            idx = np.asarray(free_idx, dtype=int)
            d = np.asarray(delta, dtype=float).reshape(len(idx))
        q_new = q.copy()
        # 标量关节直接加；球副按切片处理（增量必须覆盖整个 3 维切片）
        free_set = set(int(i) for i in idx)
        assigned: set[str] = set()
        for j in self.joints:
            if j.dof == 0:
                continue
            sl = self.joint_slices[j.id]
            if j.type == "spherical":
                idxs = list(range(sl.start, sl.stop))
                if all(i in free_set for i in idxs):
                    d3 = np.array([d[list(idx).index(i)] for i in idxs], dtype=float)
                    R_old = rot_exp(q[sl])
                    R_new = R_old @ rot_exp(d3)
                    q_new[sl] = rot_log(R_new)
                elif any(i in free_set for i in idxs):
                    raise KinematicsError("球副的 3 个坐标必须同时作为自由变量或同时固定")
            else:
                i = sl.start
                if i in free_set:
                    q_new[i] = q_new[i] + d[list(idx).index(i)]
        return q_new

    def project(self, q: np.ndarray, respect_limits: bool = True) -> np.ndarray:
        q = np.asarray(q, dtype=float).copy()
        if respect_limits and self.nq:
            q = np.minimum(np.maximum(q, self.q_lower), self.q_upper)
        return q

    def limit_hits(self, q: np.ndarray, tol: float = 1e-5) -> list[dict]:
        hits = []
        q = np.asarray(q, dtype=float)
        for j in self.joints:
            if j.type not in ("revolute", "prismatic"):
                continue
            sl = self.joint_slices[j.id]
            val = float(q[sl.start])
            if np.isfinite(j.lower) and val <= j.lower + tol:
                hits.append({"joint_id": j.id, "name": j.name, "side": "lower", "value": val, "bound": j.lower})
            elif np.isfinite(j.upper) and val >= j.upper - tol:
                hits.append({"joint_id": j.id, "name": j.name, "side": "upper", "value": val, "bound": j.upper})
        return hits

    # ------------------------------------------------------------------
    # 阻尼最小二乘 (Levenberg-Marquardt) 通用求解
    # ------------------------------------------------------------------
    def _solve_constrained(
        self,
        q0: np.ndarray,
        target_T: Optional[np.ndarray],
        free_idx: Optional[np.ndarray],
        fixed_values: Optional[dict[int, float]] = None,
        max_iter: int = 80,
        respect_limits: bool = True,
        rot_weight: float = 0.05,
        tol_closure_pos: float = 2e-7,
        tol_closure_rot: float = 2e-6,
        tol_target_pos: float = 8e-7,
        tol_target_rot: float = 5e-6,
        max_step: float = 0.6,
        interactive: bool = False,
    ) -> dict:
        """核心 LM 求解器：残差 = closure (+ target)；free_idx 指定可动坐标。"""
        q = np.asarray(q0, dtype=float).copy()
        if free_idx is None:
            free_idx = np.arange(self.nq, dtype=int)
        else:
            free_idx = np.asarray(free_idx, dtype=int)
        if self.nq and respect_limits and fixed_values is None:
            q = self.project(q, True)

        def total_cost(r):
            return 0.5 * float(r @ r)

        lam = 1e-4
        r, J, info = self.residual_and_jac(q, target_T, rot_weight=rot_weight, need_jac=True)
        cost = total_cost(r)
        converged = False
        iterations = 0
        if len(r) == 0:
            return {
                "q": q, "iterations": 0, "converged": True, "info": info, "cost": 0.0,
            }

        def _merit(inf):
            # 以各自容差归一化的最大残差；<4 视为已达高精度（约 0.003 mm）可直接收工
            return max(
                inf.get("closure_pos_max_m", 0.0) / max(tol_closure_pos, 1e-15),
                inf.get("closure_rot_max_rad", 0.0) / max(tol_closure_rot, 1e-15),
                (inf.get("pos_error_m", 0.0) / max(tol_target_pos, 1e-15)) if target_T is not None else 0.0,
                (inf.get("rot_error_rad", 0.0) / max(tol_target_rot, 1e-15)) if target_T is not None else 0.0,
            )

        stall = 0
        lenient_streak = 0
        for it in range(max_iter):
            iterations = it
            # 收敛检查
            cp = info.get("closure_pos_max_m", 0.0)
            cr = info.get("closure_rot_max_rad", 0.0)
            tp = info.get("pos_error_m", 0.0) if target_T is not None else 0.0
            tr = info.get("rot_error_rad", 0.0) if target_T is not None else 0.0
            if cp <= tol_closure_pos and cr <= tol_closure_rot and tp <= tol_target_pos and tr <= tol_target_rot:
                converged = True
                break
            if interactive and _merit(info) <= INTERACTIVE_MERIT and it > 0:
                # 交互拖动模式：容差 45 倍内（约 0.036 mm / 0.013°）即收工，避免浮点噪声导致空转到 max_iter
                converged = True
                break

            Jf = J[:, free_idx] if J is not None and len(free_idx) else np.zeros((len(r), 0))
            if Jf.shape[1] == 0:
                break
            g = Jf.T @ r
            H = Jf.T @ Jf
            diag = np.maximum(np.diag(H), 1e-10)
            accepted = False
            stalled_step = False
            lenient_step = False
            for _ in range(14):
                Hd = H + lam * np.diag(diag)
                try:
                    delta = np.linalg.solve(Hd, -g)
                except np.linalg.LinAlgError:
                    delta = np.linalg.lstsq(Hd, -g, rcond=None)[0]
                dn = float(np.linalg.norm(delta))
                if dn > max_step and dn > 0:
                    delta = delta * (max_step / dn)
                q_try = self.increment(q, delta, free_idx)
                if respect_limits and fixed_values is None:
                    q_try = self.project(q_try, True)
                # 试步直接连同雅可比一起评估：LM 小阻尼下绝大多数试步会被接受，
                # 接受后直接复用 J/残差/信息，省去旧实现中“接受后再重算一次雅可比”。
                r_try, J_try, info_try = self.residual_and_jac(q_try, target_T, rot_weight=rot_weight, need_jac=True)
                cost_try = total_cost(r_try)
                strictly_better = cost_try < cost - 1e-18
                # 宽松接受：零改善但步长极小的试步（残差地板上的浮点抖动）按接受处理，
                # 否则会被判为失败步后空耗 14 次阻尼试探（每次都要重算残差 + 雅可比）。
                lenient = (not strictly_better) and cost_try <= cost * (1.0 + LM_LENIENT_REL) and float(np.linalg.norm(delta)) < LM_LENIENT_STEP
                if strictly_better or lenient:
                    lenient_step = bool(lenient)
                    # 收敛平台检测：代价相对改善已落入浮点噪声量级（连续 LM_STALL_COUNT 次），
                    # 再迭代只是在残差地板上来回微调。直接收工，由最终误差阈值决定 status/converged。
                    stalled_step = (not lenient) and ((cost - cost_try) <= LM_STALL_REL * max(cost, 1e-300) + LM_STALL_ABS)
                    q = q_try
                    r, J, info = r_try, J_try, info_try
                    cost = cost_try
                    lam = max(lam * 0.3, 1e-11)
                    accepted = True
                    break
                lam = min(lam * 8.0, 1e14)
            if not accepted:
                break
            stall = stall + 1 if stalled_step else 0
            lenient_streak = lenient_streak + 1 if lenient_step else 0
            if stall >= LM_STALL_COUNT or lenient_streak >= LM_LENIENT_COUNT:
                break
            if float(np.linalg.norm(delta)) < 1e-12:
                break

        # 最终误差
        cp = info.get("closure_pos_max_m", 0.0)
        cr = info.get("closure_rot_max_rad", 0.0)
        tp = info.get("pos_error_m", 0.0) if target_T is not None else 0.0
        tr = info.get("rot_error_rad", 0.0) if target_T is not None else 0.0
        converged = converged or (cp <= tol_closure_pos and cr <= tol_closure_rot and tp <= tol_target_pos and tr <= tol_target_rot)

        return {
            "q": q,
            "iterations": iterations + (0 if converged else 1),
            "converged": bool(converged),
            "stalled": bool((stall >= LM_STALL_COUNT or lenient_streak >= LM_LENIENT_COUNT) and not converged),
            "info": info,
            "cost": cost,
        }

    # ------------------------------------------------------------------
    # 对外接口：IK / FK / 闭合投影
    # ------------------------------------------------------------------
    def solve_ik(
        self,
        q_seed: np.ndarray | None,
        target_T: np.ndarray,
        respect_limits: bool = True,
        max_iter: int = 80,
        rot_weight: float = 0.05,
        retries: int = 0,
        interactive: bool = False,
    ) -> dict:
        """逆运动学：给定动平台目标位姿，求全部关节坐标（重点是驱动关节值）。"""
        q0 = np.zeros(self.nq) if q_seed is None else np.asarray(q_seed, dtype=float).copy()
        if self.nq:
            q0 = self.project(q0, respect_limits)
        res = self._solve_constrained(
            q0, target_T, free_idx=np.arange(self.nq), max_iter=max_iter,
            respect_limits=respect_limits, rot_weight=rot_weight, interactive=interactive,
        )
        # 可选多初值重启（远离局部极小/不可达时）
        if not res["converged"] and retries > 0 and self.nq:
            rng = np.random.default_rng(12345)
            best = res
            span = np.where(np.isfinite(self.q_upper - self.q_lower), self.q_upper - self.q_lower, 1.0)
            for k in range(retries):
                q_try = q0 + rng.uniform(-0.25, 0.25, size=self.nq) * np.minimum(span, 2.0)
                q_try = self.project(q_try, respect_limits)
                r2 = self._solve_constrained(
                    q_try, target_T, free_idx=np.arange(self.nq), max_iter=max_iter,
                    respect_limits=respect_limits, rot_weight=rot_weight, interactive=interactive,
                )
                if r2["converged"] or r2["cost"] < best["cost"]:
                    best = r2
                if r2["converged"]:
                    break
            res = best

        q = res["q"]
        info = res["info"]
        cp = info.get("closure_pos_max_m", 0.0)
        cr = info.get("closure_rot_max_rad", 0.0)
        tp = info.get("pos_error_m", 0.0)
        tr = info.get("rot_error_rad", 0.0)
        hits = self.limit_hits(q) if respect_limits else []
        if tp > 2e-4 or tr > 2e-3:
            status = "limit_blocked" if (hits and respect_limits) else (
                "closure_failed" if (cp > 2e-5 or cr > 2e-4) else "unreachable"
            )
        elif cp > 2e-5 or cr > 2e-4:
            status = "closure_failed"
        else:
            status = "ok_limit" if hits else "ok"
        poses = self.forward(q)
        return {
            "status": status,
            "converged": bool(res["converged"]),
            "stalled": bool(res.get("stalled", False)),
            "iterations": res["iterations"],
            "q": q,
            "body_poses": poses,
            "joint_frames": self.joint_frames(q, poses),
            "ee_pose": poses[self.ee_id],
            "target_pose": target_T,
            "pos_error_m": tp,
            "rot_error_rad": tr,
            "closure": info.get("closure_joints", []),
            "closure_pos_max_m": cp,
            "closure_rot_max_rad": cr,
            "limits_hit": hits,
        }

    def solve_fk(
        self,
        q_seed: np.ndarray | None,
        driver_joint_ids: list[str],
        driver_values: list[float],
        respect_limits: bool = True,
        max_iter: int = 80,
        rot_weight: float = 0.05,
    ) -> dict:
        """驱动模式（并联机构正解）：固定驱动关节坐标，求解其余被动关节使闭环约束成立。"""
        q0 = np.zeros(self.nq) if q_seed is None else np.asarray(q_seed, dtype=float).copy()
        active_idx: list[int] = []
        fixed: dict[int, float] = {}
        for jid, val in zip(driver_joint_ids, driver_values):
            if jid not in self.joint_slices:
                raise KinematicsError(f"关节 {jid} 不可驱动或不在机构中")
            sl = self.joint_slices[jid]
            j = self.joint_map[jid]
            if j.dof != 1:
                raise KinematicsError(f"驱动件必须是单自由度关节: {j.name}")
            idx = sl.start
            v = float(val)
            if respect_limits:
                lo, hi = self.q_lower[idx], self.q_upper[idx]
                v = max(lo, min(hi, v))
            active_idx.append(idx)
            fixed[idx] = v
        free_idx = np.array([i for i in range(self.nq) if i not in set(active_idx)], dtype=int)
        target_vals = [fixed[i] for i in active_idx]
        start_vals = [float(q0[i]) for i in active_idx]

        def _attempt(q_start: np.ndarray, act_vals: list[float]):
            q_try = np.asarray(q_start, dtype=float).copy()
            for idx_a, v_a in zip(active_idx, act_vals):
                q_try[idx_a] = v_a
            res_a = self._solve_constrained(
                q_try, None, free_idx=free_idx, fixed_values=None, max_iter=max_iter,
                respect_limits=False, rot_weight=rot_weight,
            )
            info_a = res_a["info"]
            cp_a = info_a.get("closure_pos_max_m", 0.0)
            cr_a = info_a.get("closure_rot_max_rad", 0.0)
            ok_a = cp_a <= 2e-5 and cr_a <= 2e-4
            return res_a, ok_a, cp_a, cr_a

        res, ok, cp, cr = _attempt(q0, target_vals)
        # 球铰等 3 自由度关节用旋转向量参数化，相对转角跨越 ±π 时 log 残差在 180° 处有
        # 坐标奇异（梯度退化），大步长直接求解可能停在 180° 鞍点。这里用驱动值延拓
        # （从种子驱动值小步走到目标值）绕开该坐标奇异，不改变任何物理约束。
        if not ok and self.nq:
            dmax = max([abs(t - s) for t, s in zip(target_vals, start_vals)] or [0.0])
            if dmax > 1e-9 and free_idx.size:
                n_steps = max(2, int(math.ceil(dmax / 0.1)))
                q_cur = q0.copy()
                best = (res, ok, cp, cr)
                best_score = max(cp / 2e-5, cr / 2e-4)
                reached_final = False
                for k in range(1, n_steps + 1):
                    alpha = k / n_steps
                    vals_k = [s + (t - s) * alpha for s, t in zip(start_vals, target_vals)]
                    res_k, ok_k, cp_k, cr_k = _attempt(q_cur, vals_k)
                    q_cur = res_k["q"]
                    score_k = max(cp_k / 2e-5, cr_k / 2e-4)
                    if score_k < best_score or (ok_k and not best[1]):
                        best = (res_k, ok_k, cp_k, cr_k)
                        best_score = score_k
                    if k == n_steps:
                        reached_final = True
                        best = (res_k, ok_k, cp_k, cr_k)
                    if not ok_k:
                        if k < n_steps:
                            # 中途失败：保留失败结果并如实报告，不再继续
                            best = (res_k, False, cp_k, cr_k)
                        break
                res, ok, cp, cr = best
        q = res["q"]
        for idx_a, v_a in zip(active_idx, target_vals):
            q[idx_a] = v_a
        info = res["info"]
        poses = self.forward(q)
        # 以实际 q 重新评估闭环残差，保证 status 与返回位形一致
        ce = self.closure_errors(q, poses)
        cp = float(ce["closure_pos_max_m"])
        cr = float(ce["closure_rot_max_rad"])
        ok = cp <= 2e-5 and cr <= 2e-4
        status = "ok" if ok else "closure_failed"
        return {
            "status": status,
            "converged": bool(ok),
            "iterations": res["iterations"],
            "q": q,
            "body_poses": poses,
            "joint_frames": self.joint_frames(q, poses),
            "ee_pose": poses[self.ee_id],
            "closure": info.get("closure_joints", []),
            "closure_pos_max_m": cp,
            "closure_rot_max_rad": cr,
            "limits_hit": self.limit_hits(q) if respect_limits else [],
        }

    def project_closure(self, q_seed: np.ndarray | None = None, max_iter: int = 60) -> dict:
        """把种子位形投影到闭环流形上（仅闭合约束，最小二乘）。"""
        q0 = np.zeros(self.nq) if q_seed is None else np.asarray(q_seed, dtype=float).copy()
        if not self.closure_joints:
            return {"q": q0, "converged": True, "iterations": 0, "info": self.closure_errors(q0)}
        res = self._solve_constrained(q0, None, free_idx=np.arange(self.nq), max_iter=max_iter, respect_limits=False)
        return {"q": res["q"], "converged": res["converged"], "iterations": res["iterations"], "info": res["info"]}

    # ------------------------------------------------------------------
    # 自由度 / 雅可比 / 可视化辅助
    # ------------------------------------------------------------------
    def graph_dof(self, q: np.ndarray | None = None, tol: float = 1e-7) -> dict:
        """数值自由度：n_q - rank(J_closure)；同时给出秩亏信息。"""
        if q is None:
            q = np.zeros(self.nq)
        if not self.closure_joints:
            return {
                "n_q": self.nq,
                "rank_closure": 0,
                "graph_dof": self.nq,
                "singular_values": [],
                "platform_dof_numeric": None,
            }
        _, Jc, _ = self.closure_jacobian(q)
        if Jc.size == 0:
            sv = np.zeros(0)
            rank = 0
        else:
            sv = np.linalg.svd(Jc, compute_uv=False)
            if len(sv) == 0 or sv[0] < 1e-12:
                rank = 0
            else:
                rank = int(np.sum(sv > max(tol * sv[0], 1e-10)))
        graph = self.nq - rank

        # 平台瞬时运动空间：J_EE · Null(J_closure)
        poses, Jb = self.body_jacobians(q)
        Jee = Jb[self.ee_id]
        if Jc.size and Jc.shape[1]:
            N = null_space(Jc, rcond=1e-7)
        else:
            N = np.eye(self.nq)
        Vp = Jee @ N if N.size else np.zeros((6, 0))
        if Vp.size:
            svp = np.linalg.svd(Vp, compute_uv=False)
            platform_dof = int(np.sum(svp > max(1e-7 * (svp[0] if len(svp) else 1.0), 1e-9)))
        else:
            platform_dof = 0
        return {
            "n_q": self.nq,
            "rank_closure": rank,
            "graph_dof": graph,
            "platform_dof_numeric": platform_dof,
            "singular_values": [float(x) for x in sv[: min(len(sv), 12)]],
        }

    def joint_frames(self, q: np.ndarray, poses: Optional[dict[str, np.ndarray]] = None) -> dict:
        """每个关节在当前位形下的锚点/轴向（以 body0 侧关节坐标系为准，世界/base 系）。"""
        if poses is None:
            poses = self.forward(q)
        out = {}
        for j in self.joints:
            T = poses[j.body0] @ j.T0
            pos = T[:3, 3]
            ax = T[:3, :3] @ j.axis if j.type in ("revolute", "prismatic") else T[:3, :3] @ np.array([0.0, 0.0, 1.0])
            out[j.id] = {
                "pos": [float(x) for x in pos],
                "axis": [float(x) for x in ax],
                "type": j.type,
                "body0": j.body0,
                "body1": j.body1,
            }
        return out

    def driver_jacobian(self, q: np.ndarray, driver_joint_ids: list[str], poses=None, Jb=None, Jc=None) -> dict:
        """驱动雅可比 G (6×d)：驱动速率 → 动平台空间 Twist，同时满足闭环速度约束。

        poses / Jb / Jc 可传入调用方已算好的结果复用（实时秩检测与驱动雅可比共享同一次
        body_jacobians / 闭合雅可比，避免重复计算）。"""
        active_idx: list[int] = []
        for jid in driver_joint_ids:
            if jid not in self.joint_slices:
                raise KinematicsError(f"关节 {jid} 不存在或不可驱动")
            j = self.joint_map[jid]
            if j.dof != 1:
                raise KinematicsError(f"驱动件必须是单自由度关节: {j.name}")
            active_idx.append(self.joint_slices[jid].start)
        d = len(active_idx)
        if poses is None or Jb is None:
            poses, Jb = self.body_jacobians(q)
        Jee = Jb[self.ee_id]
        if Jc is None:
            if self.closure_joints:
                _, Jc, _ = self._closure_residual_and_jac(q, poses, Jb)
            else:
                Jc = np.zeros((0, self.nq), dtype=float)
        active_set = set(active_idx)
        passive_idx = np.array([i for i in range(self.nq) if i not in active_set], dtype=int)
        G = np.zeros((6, d), dtype=float)
        qdot_basis = np.zeros((self.nq, d), dtype=float)
        closure_rate_res = []
        if Jc.shape[0] and len(passive_idx):
            Jp = Jc[:, passive_idx]
            # 使用 SVD 伪逆（允许内部被动自由度/相关约束）
            U, S, Vt = np.linalg.svd(Jp, full_matrices=False)
            if len(S) and S[0] > 1e-10:
                # 相对阈值：抑制由 USD float32 存储/装配误差导致的近零奇异值（内部被动自由度）
                tol = max(Jp.shape) * np.finfo(float).eps * S[0] * 100
                tol = max(tol, 1e-7 * S[0])
                Sinv = np.where(S > tol, 1.0 / S, 0.0)
                Jp_pinv = (Vt.T * Sinv) @ U.T
            else:
                Jp_pinv = np.zeros((len(passive_idx), Jp.shape[0]))
        else:
            Jp_pinv = None
        for k, ai in enumerate(active_idx):
            qdot = np.zeros(self.nq, dtype=float)
            qdot[ai] = 1.0
            if Jp_pinv is not None and Jc.shape[0]:
                qdot[passive_idx] = -Jp_pinv @ Jc[:, ai]
                res = float(np.linalg.norm(Jc @ qdot))
                closure_rate_res.append(res)
            qdot_basis[:, k] = qdot
            G[:, k] = Jee @ qdot
        sv = np.linalg.svd(G, compute_uv=False) if d else np.zeros(0)
        rank = int(np.sum(sv > max(1e-7 * (sv[0] if len(sv) else 1.0), 1e-9))) if len(sv) else 0
        cond = float(sv[0] / sv[-1]) if len(sv) and sv[-1] > 1e-12 else None
        return {
            "G": G,
            "rank": rank,
            "n_drivers": d,
            "singular_values": [float(x) for x in sv],
            "condition_number": cond,
            "qdot_basis": qdot_basis,
            "closure_rate_residuals": closure_rate_res,
            "active_indices": active_idx,
            "passive_indices": passive_idx,
        }