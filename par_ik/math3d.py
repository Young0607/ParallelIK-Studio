# -*- coding: utf-8 -*-
"""math3d.py — SE(3)/SO(3) 基础数学工具（列向量约定，Twist = [omega; v]）。"""
from __future__ import annotations

import math
from typing import Iterable

import numpy as np


def skew(v: np.ndarray) -> np.ndarray:
    x, y, z = float(v[0]), float(v[1]), float(v[2])
    return np.array([[0.0, -z, y], [z, 0.0, -x], [-y, x, 0.0]], dtype=float)


def so3_vee(S: np.ndarray) -> np.ndarray:
    """反对称矩阵 -> 旋转向量（要求输入为反对称）。"""
    return np.array([S[2, 1], S[0, 2], S[1, 0]], dtype=float)


def rot_x(a: float) -> np.ndarray:
    c, s = math.cos(a), math.sin(a)
    return np.array([[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]], dtype=float)


def rot_y(a: float) -> np.ndarray:
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]], dtype=float)


def rot_z(a: float) -> np.ndarray:
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]], dtype=float)


def rot_axis_angle(axis: np.ndarray, angle: float) -> np.ndarray:
    """Rodrigues：绕单位轴 axis 旋转 angle 弧度。"""
    a = np.asarray(axis, dtype=float)
    n = np.linalg.norm(a)
    if n < 1e-15:
        return np.eye(3)
    a = a / n
    x, y, z = a
    c, s = math.cos(angle), math.sin(angle)
    C = 1.0 - c
    return np.array(
        [
            [c + x * x * C, x * y * C - z * s, x * z * C + y * s],
            [y * x * C + z * s, c + y * y * C, y * z * C - x * s],
            [z * x * C - y * s, z * y * C + x * s, c + z * z * C],
        ],
        dtype=float,
    )


def rot_exp(w: np.ndarray) -> np.ndarray:
    """so(3) 指数映射：旋转向量 -> 旋转矩阵。"""
    w = np.asarray(w, dtype=float)
    th = float(np.linalg.norm(w))
    if th < 1e-12:
        K = skew(w)
        return np.eye(3) + K + 0.5 * (K @ K)
    return rot_axis_angle(w / th, th)


def rot_log(R: np.ndarray) -> np.ndarray:
    """SO(3) 对数映射：旋转矩阵 -> 旋转向量（常见小/中角度走纯 NumPy 快速路径）。"""
    R = np.asarray(R, dtype=float)
    tr = float(R[0, 0] + R[1, 1] + R[2, 2])
    c = max(-1.0, min(1.0, 0.5 * (tr - 1.0)))
    theta = math.acos(c)
    vee = np.array([R[2, 1] - R[1, 2], R[0, 2] - R[2, 0], R[1, 0] - R[0, 1]], dtype=float)
    if theta < 1e-7:
        return 0.5 * vee
    if theta < math.pi - 1e-3:
        s = math.sin(theta)
        if abs(s) > 1e-9:
            return (0.5 * theta / s) * vee
    # 接近 ±π：使用 scipy 的稳健分支（旋转向量在 π 附近对数值误差敏感）
    from scipy.spatial.transform import Rotation

    return Rotation.from_matrix(R).as_rotvec()


def quat_wxyz_to_rot(q: Iterable[float]) -> np.ndarray:
    w, x, y, z = [float(v) for v in q]
    n = math.sqrt(w * w + x * x + y * y + z * z)
    if n < 1e-15:
        return np.eye(3)
    w, x, y, z = w / n, x / n, y / n, z / n
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ],
        dtype=float,
    )


def rot_to_quat_wxyz(R: np.ndarray) -> np.ndarray:
    from scipy.spatial.transform import Rotation

    xyzw = Rotation.from_matrix(np.asarray(R, dtype=float)).as_quat()
    return np.array([xyzw[3], xyzw[0], xyzw[1], xyzw[2]], dtype=float)


def rpy_to_rot(roll: float, pitch: float, yaw: float) -> np.ndarray:
    """ZYX 欧拉角（先滚转 Rx，再俯仰 Ry，最后偏航 Rz）：R = Rz(yaw) Ry(pitch) Rx(roll)。"""
    return rot_z(yaw) @ rot_y(pitch) @ rot_x(roll)


def rot_to_rpy(R: np.ndarray) -> np.ndarray:
    """旋转矩阵 -> ZYX 欧拉角 [roll, pitch, yaw]（弧度）。"""
    R = np.asarray(R, dtype=float)
    sp = -R[2, 0]
    sp = max(-1.0, min(1.0, float(sp)))
    pitch = math.asin(sp)
    if abs(abs(sp) - 1.0) > 1e-9:
        roll = math.atan2(R[2, 1], R[2, 2])
        yaw = math.atan2(R[1, 0], R[0, 0])
    else:
        # 万向节锁：roll=0，解出 yaw
        roll = 0.0
        yaw = math.atan2(-R[0, 1], R[1, 1])
    return np.array([roll, pitch, yaw], dtype=float)


def make_T(R: np.ndarray | None = None, p: Iterable[float] | None = None) -> np.ndarray:
    T = np.eye(4, dtype=float)
    if R is not None:
        T[:3, :3] = np.asarray(R, dtype=float)
    if p is not None:
        T[:3, 3] = np.asarray(p, dtype=float)
    return T


def inv_T(T: np.ndarray) -> np.ndarray:
    """SE(3) 逆变换（解析，避免通用矩阵求逆误差）。"""
    T = np.asarray(T, dtype=float)
    R = T[:3, :3]
    p = T[:3, 3]
    out = np.eye(4, dtype=float)
    out[:3, :3] = R.T
    out[:3, 3] = -R.T @ p
    return out


def transform_points(T: np.ndarray, pts: np.ndarray) -> np.ndarray:
    pts = np.asarray(pts, dtype=float)
    if pts.ndim == 1:
        return T[:3, :3] @ pts + T[:3, 3]
    return pts @ T[:3, :3].T + T[:3, 3]


def adjoint(T: np.ndarray) -> np.ndarray:
    """Ad_T: 把 T 坐标系下的 Twist 变到父坐标系（[omega; v]，v 在父坐标系原点）。"""
    T = np.asarray(T, dtype=float)
    R = T[:3, :3]
    p = T[:3, 3]
    Ad = np.zeros((6, 6), dtype=float)
    Ad[:3, :3] = R
    Ad[3:, :3] = skew(p) @ R
    Ad[3:, 3:] = R
    return Ad


def ad(T: np.ndarray, twist: np.ndarray) -> np.ndarray:
    return adjoint(T) @ np.asarray(twist, dtype=float)


def axis_to_rotation(axis: Iterable[float]) -> np.ndarray:
    """构造旋转矩阵 R，使 R[:,2] = 归一化 axis（关节局部 Z 轴 = 关节轴）。"""
    a = np.asarray(axis, dtype=float)
    n = float(np.linalg.norm(a))
    if n < 1e-15:
        return np.eye(3)
    z = a / n
    # 选与 z 最不平行的参考轴
    ref = np.array([1.0, 0.0, 0.0]) if abs(z[0]) < 0.8 else np.array([0.0, 1.0, 0.0])
    x = np.cross(ref, z)
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    return np.column_stack([x, y, z])


def unit(v: Iterable[float], eps: float = 1e-12) -> np.ndarray:
    a = np.asarray(v, dtype=float)
    n = float(np.linalg.norm(a))
    if n < eps:
        return np.zeros_like(a)
    return a / n


def rotation_angle(R: np.ndarray) -> float:
    """旋转矩阵对应转角（rad），数值稳定。"""
    c = (float(np.trace(R)) - 1.0) / 2.0
    c = max(-1.0, min(1.0, c))
    return math.acos(c)


def pose_to_matrix(pos, quat_wxyz=None, euler_deg=None) -> np.ndarray:
    """由位置 + (四元数或 ZYX 欧拉角) 生成 4x4（位置单位米，角度输入为度）。"""
    if quat_wxyz is not None:
        R = quat_wxyz_to_rot(quat_wxyz)
    elif euler_deg is not None:
        r, p, y = [math.radians(float(v)) for v in euler_deg]
        R = rpy_to_rot(r, p, y)
    else:
        R = np.eye(3)
    return make_T(R, pos)


def matrix_to_lists(T: np.ndarray) -> list[list[float]]:
    return [[float(x) for x in row] for row in np.asarray(T)]


def se3_exp_twist(xi: Iterable[float], theta: float) -> np.ndarray:
    """运动螺旋 ξ=[ω; v_O] 的指数映射 Exp(ξ·θ) → SE(3) 4×4。

    约定单位螺旋：||ω||=1 时 θ 为转角(rad)；ω=0 时 θ 为线位移(m)。
    对螺旋运动 v_O = q×ω + hω，有限位移为 R=Exp(ωθ)，p=(I-R)(ω×v_O)+ω(ω·v_O)θ。
    """
    t = np.asarray(xi, dtype=float).reshape(6)
    w = t[:3]
    v = t[3:]
    th = float(theta)
    if float(np.linalg.norm(w)) < 1e-12:
        return make_T(np.eye(3), v * th)
    w = unit(w)
    # 重新投影 v 到与单位 ω 一致（若传入未严格单位化）
    R = rot_axis_angle(w, th)
    p = (np.eye(3) - R) @ np.cross(w, v) + w * float(w @ v) * th
    return make_T(R, p)