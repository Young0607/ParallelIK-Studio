# -*- coding: utf-8 -*-
"""model.py — 机构数据结构：Body / Joint / Mesh / Mechanism。

约定：
  * 内部长度单位统一为米 (m)，角度统一为弧度 (rad)。
  * Twist = [omega; v]，v 为世界坐标系原点处的线速度（空间 Twist）。
  * 关节约束：T_body0 * T0 * M(q) = T_body1 * T1
      - T0/T1 为关节坐标系在 body0 / body1 局部坐标系中的位姿；
      - M(q) 为关节相对运动（绕局部轴旋转 / 沿局部轴平移 / 球铰旋转向量）。
  * rest_pose 为装配位形下 body 在“模型世界系（原始 CAD/Stage 系）”中的位姿。
  * 世界固定体 ID 约定为 "__world__"。
"""
from __future__ import annotations

import base64
import copy
from dataclasses import dataclass, field
from typing import Any, Optional

import numpy as np

from .math3d import inv_T, matrix_to_lists

WORLD_ID = "__world__"

JOINT_DOF = {"fixed": 0, "revolute": 1, "prismatic": 1, "spherical": 3}
JOINT_CN = {"fixed": "固定副", "revolute": "转动副", "prismatic": "移动副", "spherical": "球副"}


@dataclass
class MeshData:
    vertices: np.ndarray  # (N,3) float32/64, body local frame, meters
    faces: np.ndarray     # (M,3) int32, CCW outward
    color: tuple = (0.55, 0.68, 0.82)

    def copy(self) -> "MeshData":
        return MeshData(self.vertices.copy(), self.faces.copy(), tuple(self.color))

    def bbox(self):
        v = self.vertices
        if v is None or len(v) == 0:
            return None, None
        return v.min(axis=0), v.max(axis=0)

    def pack(self) -> dict:
        """打包为 base64 二进制，前端直接解为 Float32Array / Uint32Array。"""
        v = np.ascontiguousarray(self.vertices, dtype="<f4")
        f = np.ascontiguousarray(self.faces.reshape(-1), dtype="<u4")
        return {
            "positions_b64": base64.b64encode(v.tobytes()).decode("ascii"),
            "indices_b64": base64.b64encode(f.tobytes()).decode("ascii"),
            "n_verts": int(v.shape[0]),
            "n_tris": int(self.faces.shape[0]),
            "color": [float(c) for c in self.color],
        }


@dataclass
class Body:
    id: str
    name: str
    rest_pose: np.ndarray = field(default_factory=lambda: np.eye(4))
    mesh: Optional[MeshData] = None
    color: tuple = (0.55, 0.68, 0.82)
    meta: dict[str, Any] = field(default_factory=dict)
    is_world: bool = False

    def copy(self) -> "Body":
        return Body(
            id=self.id,
            name=self.name,
            rest_pose=self.rest_pose.copy(),
            mesh=self.mesh.copy() if self.mesh is not None else None,
            color=tuple(self.color),
            meta=copy.deepcopy(self.meta),
            is_world=self.is_world,
        )

    def to_dict(self, include_mesh: bool = False) -> dict:
        d = {
            "id": self.id,
            "name": self.name,
            "is_world": self.is_world,
            "color": [float(c) for c in self.color],
            "rest_pose": matrix_to_lists(self.rest_pose),
            "meta": self.meta,
        }
        if include_mesh:
            if self.mesh is not None:
                d["mesh"] = self.mesh.pack()
            else:
                d["mesh"] = None
        return d


@dataclass
class Joint:
    id: str
    name: str
    type: str  # fixed / revolute / prismatic / spherical
    body0: str
    body1: str
    T0: np.ndarray = field(default_factory=lambda: np.eye(4))
    T1: np.ndarray = field(default_factory=lambda: np.eye(4))
    axis: np.ndarray = field(default_factory=lambda: np.array([0.0, 0.0, 1.0]))
    lower: float = -np.inf
    upper: float = np.inf
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def dof(self) -> int:
        return JOINT_DOF.get(self.type, 0)

    @property
    def unit(self) -> str:
        if self.type == "revolute":
            return "deg"
        if self.type == "prismatic":
            return "mm"
        return ""

    def copy(self) -> "Joint":
        return Joint(
            id=self.id,
            name=self.name,
            type=self.type,
            body0=self.body0,
            body1=self.body1,
            T0=self.T0.copy(),
            T1=self.T1.copy(),
            axis=self.axis.copy(),
            lower=self.lower,
            upper=self.upper,
            meta=copy.deepcopy(self.meta),
        )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "type": self.type,
            "type_cn": JOINT_CN.get(self.type, self.type),
            "body0": self.body0,
            "body1": self.body1,
            "dof": self.dof,
            "axis": [float(x) for x in self.axis],
            "lower": float(self.lower) if np.isfinite(self.lower) else None,
            "upper": float(self.upper) if np.isfinite(self.upper) else None,
            "unit": self.unit,
            "meta": self.meta,
        }


@dataclass
class Mechanism:
    name: str = "mechanism"
    bodies: dict[str, Body] = field(default_factory=dict)
    joints: list[Joint] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)

    # ---------- 构造 / 查询 ----------
    def add_body(self, body: Body) -> None:
        self.bodies[body.id] = body

    def add_joint(self, joint: Joint) -> None:
        self.joints.append(joint)

    def joint_by_id(self, jid: str) -> Joint:
        for j in self.joints:
            if j.id == jid:
                return j
        raise KeyError(f"joint not found: {jid}")

    def body_by_id(self, bid: str) -> Body:
        if bid not in self.bodies:
            raise KeyError(f"body not found: {bid}")
        return self.bodies[bid]

    def ensure_world(self) -> Body:
        if WORLD_ID not in self.bodies:
            self.bodies[WORLD_ID] = Body(
                id=WORLD_ID, name="固定世界 (World)", rest_pose=np.eye(4), mesh=None,
                color=(0.45, 0.48, 0.52), is_world=True,
            )
        return self.bodies[WORLD_ID]

    def visual_bodies(self) -> list[Body]:
        return [b for b in self.bodies.values() if not b.is_world]

    def real_joint_count(self) -> dict:
        out = {k: 0 for k in JOINT_DOF}
        for j in self.joints:
            out[j.type] = out.get(j.type, 0) + 1
        return out

    def copy(self) -> "Mechanism":
        m = Mechanism(name=self.name, meta=copy.deepcopy(self.meta))
        for bid, b in self.bodies.items():
            m.bodies[bid] = b.copy()
        m.joints = [j.copy() for j in self.joints]
        return m

    # ---------- 序列化 ----------
    def to_dict(self, include_meshes: bool = False) -> dict:
        return {
            "name": self.name,
            "meta": self.meta,
            "bodies": [b.to_dict(include_mesh=include_meshes) for b in self.bodies.values()],
            "joints": [j.to_dict() for j in self.joints],
        }