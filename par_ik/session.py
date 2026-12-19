# -*- coding: utf-8 -*-
"""session.py — 平台会话：管理一个导入的机构（USD / STEP→配置→USD）、当前位形、求解状态。
"""
from __future__ import annotations

import copy
import datetime
import json
import math
import os
import re
import threading
import time
import uuid
from typing import Any, Optional

import numpy as np

from .dynamics import DynamicsError, inverse_dynamics
from .features import list_body_local_features, resolve_joint_from_features, suggest_joints
from .kinematics import KinematicModel, KinematicsError
from .math3d import axis_to_rotation, inv_T, make_T, matrix_to_lists, rot_axis_angle, rot_exp, rot_log, rot_to_rpy, rotation_angle, se3_exp_twist
from .mass_props import MATERIALS, principal_inertia, resolve_material
from .model import JOINT_CN, WORLD_ID, Body, Joint, Mechanism
from .screw import (
    analyze_mechanism,
    check_configuration_rank,
    constraint_rank_snapshot,
    find_limbs,
    instantaneous_dof_controls,
    make_rank_baseline,
    motion_trend,
)
from .step_io import (
    StepIoError,
    build_mechanism_from_step,
    load_step,
    make_neck_demo_config,
    step_assembly_to_dict,
    validate_config,
)
from .usd_io import (
    DEFAULT_PHYSICS,
    UsdIoError,
    load_usd,
    normalize_rest_to_base,
    save_usd,
    suggest_base_ee,
)
from .urdf_io import UrdfIoError, load_urdf

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTPUT_DIR = os.path.join(ROOT_DIR, "outputs")
SAMPLES_DIR = os.path.join(ROOT_DIR, "samples")
UPLOAD_DIR = os.path.join(OUTPUT_DIR, "uploads")

os.makedirs(OUTPUT_DIR, exist_ok=True)
os.makedirs(UPLOAD_DIR, exist_ok=True)

SESSIONS: dict[str, "Session"] = {}
SESSIONS_LOCK = threading.RLock()

# IK 装配构型（肘部装配支路）登记数量：
#  - 一般多解闭环机构（如平面五杆 / 四杆）为 2 个槽位：0 = 含装配零位的支路，1 = 另一支路（两解机构）；
#  - 「平面 2R + 球副（RRS）」肘部支链机构：每条支链有 2 个肘部解（平面两圆交点），k 条支链共有 2^k 种
#    装配模式，槽位编号 = 肘部翻转掩码（bit i = 第 i 条支链的肘部翻转），容量 2^k（最多 8）。
IK_BRANCH_COUNT = 2
IK_BRANCH_TOL_ROT = 0.01     # rad：判定“同一 IK 根”的转动坐标容差（约 0.57°；精修后比较）
IK_BRANCH_TOL_TRANS = 2e-4   # m：判定“同一 IK 根”的移动坐标容差（0.2 mm）
IK_ELBOW_MAX_LIMBS = 3       # 肘部支链识别上限：2^3 = 8 种装配模式
IK_ELBOW_PARALLEL_DOT = 0.985  # 同一支链两转轴平行判定 |u1·u2|
IK_ELBOW_SING_EPS = 5e-3     # |sin(肘角)| 低于此值视为肘部共线奇异（两解合并 / 装配模式退化）
IK_ELBOW_FLIP_MAX_ITER = 40  # 解析翻转种子 → 无约束 LM 精修的最大迭代
IK_ELBOW_RELAX_MARGIN_DEG = 5.0  # 「放宽限位并切换」时给越限关节留的转动余量（°）
IK_ELBOW_RELAX_MARGIN_MM = 2.0   # 同上，移动副余量（mm）

# 热路径（交互拖动）快速 polish：interactive 求解容差放宽到 merit≤45 就收工后，用 3 次
# 严格 LM 迭代把根压回数值地板（实测 2~3 次即到 tp≈1.3e-5 m 的地板，与完整 30 次 polish
# 等价；原完整 polish 要 7 次迭代空转 ~6.5 ms）。精度不达标时自动回退完整 30 次 polish。
IK_POLISH_FAST_ITERS = 3
IK_POLISH_FULL_ITERS = 30
IK_POLISH_FAST_TOL = (2e-7, 2e-6, 2e-5, 6e-5)  # closure_pos / closure_rot (rad) / tp (m) / tr (rad)

# 物理配置（全局物理参数 / USD 导出自定义参数共用）允许的键
_PHYSICS_CFG_FLOAT_KEYS = (
    "static_friction", "dynamic_friction", "restitution",
    "revolute_stiffness", "revolute_damping", "revolute_max_force",
    "prismatic_stiffness", "prismatic_damping", "prismatic_max_force", "rl_fps",
)
_PHYSICS_CFG_KEYS = _PHYSICS_CFG_FLOAT_KEYS + (
    "collision_approximation", "self_collision", "gravity", "default_material",
    "gravity_direction", "gravity_magnitude",
)

SAMPLE_CATALOG = [
    {
        "id": "3rrs_neck",
        "name": "3-RRS 颈部并联机构",
        "file": "3rrs_neck.usda",
        "kind": "usd",
        "description": "由 NECK_stp.stp 生成的 3-RRS 颈部机构：3 条 RRS 支链，平台自由度 2R1T，驱动 R1×3。",
    },
    {
        "id": "stewart_6sps",
        "name": "6-SPS Stewart 平台",
        "file": "stewart_6sps.usda",
        "kind": "usd",
        "description": "6 条 SPS 支链的 Stewart 平台：平台自由度 3R3T，6 个移动副驱动，含 6 个支链内部被动自由度。",
    },
    {
        "id": "fourbar_rrrr",
        "name": "平面四杆机构 RRRR（1-DOF）",
        "file": "fourbar_rrrr.usda",
        "kind": "usd",
        "description": "单自由度平面四杆闭环：4 个转动副、1 个驱动，用于验证任意自由度通用建模与正逆解（非 3/6 自由度）。",
    },
    {
        "id": "fivebar_2dof",
        "name": "平面五杆机构 RRRRR（2-DOF）",
        "file": "fivebar_2dof.usda",
        "kind": "usd",
        "description": "双驱动平面五杆闭环（5 转动副 + 末端固定平台）：2 自由度、2 个驱动，验证平台对非 1/3/6 自由度不同拓扑机构的统一建模、螺旋分析与实时正逆解。",
    },
    {
        "id": "fivebar_urdf",
        "name": "平面五杆 URDF（2-DOF · 闭环扩展）",
        "file": "fivebar_2dof.urdf",
        "kind": "urdf",
        "description": "由 URDF 导入的平面五杆闭环（含 inertial 质量惯量与 visual 几何），验证 URDF 解析、运动副编辑与通用建模流程。",
    },
]


def safe_slug(text: str, default: str = "model") -> str:
    s = re.sub(r"[^0-9A-Za-z_\-\u4e00-\u9fff]+", "_", str(text or "")).strip("_")
    return (s[:48] or default)


def sanitize(obj: Any) -> Any:
    """递归转换为严格 JSON 可序列化对象（NaN/Inf → None，numpy → Python）。"""
    if obj is None or isinstance(obj, (bool, str)):
        return obj
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        v = float(obj)
        return v if math.isfinite(v) else None
    if isinstance(obj, np.ndarray):
        return sanitize(obj.tolist())
    if isinstance(obj, (list, tuple)):
        return [sanitize(x) for x in obj]
    if isinstance(obj, dict):
        return {str(k): sanitize(v) for k, v in obj.items()}
    return str(obj)


def _pose_list(T: Optional[np.ndarray]) -> Optional[list]:
    if T is None:
        return None
    return matrix_to_lists(np.asarray(T, dtype=float))


def _sync_world_pose(mech: Mechanism) -> None:
    for b in mech.bodies.values():
        b.meta["world_pose"] = b.rest_pose.copy()
    mech.bodies[WORLD_ID].rest_pose = np.eye(4)
    mech.bodies[WORLD_ID].meta["world_pose"] = np.eye(4)


def reroot_mech(mech: Mechanism, new_base: str) -> Mechanism:
    """把机构重新以 new_base 体坐标系为参考（刚体重扎根，不改变物理装配）。"""
    m = mech.copy()
    if new_base not in m.bodies:
        raise ValueError(f"静平台不存在: {new_base}")
    Tb = m.bodies[new_base].rest_pose.copy()
    inv_b = inv_T(Tb)
    for b in m.bodies.values():
        w = b.meta.get("world_pose")
        cur = np.asarray(w, dtype=float) if w is not None else b.rest_pose
        # current rest_pose 已经是当前参考系下的，直接用它重扎根更可靠
        b.rest_pose = inv_b @ b.rest_pose
    m.bodies[new_base].rest_pose = np.eye(4)
    _sync_world_pose(m)
    m.meta["default_base"] = new_base
    return m


class Session:
    def __init__(self, name: str = "", source_type: str = "", source_path: str = ""):
        self.id = uuid.uuid4().hex[:10]
        self.name = name or "未命名机构"
        self.source_type = source_type
        self.source_path = source_path
        self.stage = "empty"  # "step_config" | "ready"
        self.step_asm = None
        self.step_config: Optional[dict] = None
        self.mech: Optional[Mechanism] = None
        self.base_id: Optional[str] = None
        self.ee_id: Optional[str] = None
        self.drivers: list[str] = []
        self.model: Optional[KinematicModel] = None
        self.q: Optional[np.ndarray] = None
        self.target_T: Optional[np.ndarray] = None
        self.target_desc: str = ""
        self.last_ik: Optional[dict] = None
        self.last_fk: Optional[dict] = None
        self.last_trend: Optional[dict] = None
        self._screw_limbs: Optional[list[dict]] = None
        self._screw_baseline: Optional[dict] = None
        self._constraint_cache: Optional[dict] = None
        self._check_fail_warned = False
        # ---- IK 装配构型（肘部装配支路）状态 ----
        self.ik_branch_mode: str = "auto"              # "auto" 跟随当前构型连续求解 / "lock" 锁定构型
        self.ik_branch_locked: Optional[int] = None    # 锁定的构型编号 0/1
        self._ik_current_branch: int = 0               # 当前位形 q 所属构型编号
        self._ik_home_q: Optional[np.ndarray] = None   # 装配零位（用于定义“装配默认”支路）
        self._ik_branch_roots: list[Optional[np.ndarray]] = []  # 当前位姿下各构型的关节根
        self._ik_branch_pose: Optional[np.ndarray] = None       # 上述根对应的动平台位姿（= 当前 q 的实际 EE 位姿）
        self._ik_branch_multi: bool = False            # 机构是否可能存在多组逆解（存在被动关节的闭环机构）
        self._ik_branch_enumerated: bool = False       # 是否完成过一次全枚举（含随机种子搜索）
        self._ik_branch_full_done: bool = False        # 是否做过完整预算枚举（fast 刷新首次会自动升级为完整枚举）
        self._ik_branch_need_discovery: bool = False   # 下一轮完整分析时补枚举缺失的另一支路
        self._ik_branch_seq: int = 0                   # 构型登记表版本号（前端缓存刷新用）
        self._ik_branch_cap: int = IK_BRANCH_COUNT     # 构型槽位数：一般多解 = 2；肘部 RRS = 2^k
        self._ik_elbow_limbs: list[dict] = []          # 识别出的平面 2R+S 肘部支链描述（空 = 非肘部机构）
        self._ik_elbow_ref_signs: Optional[np.ndarray] = None  # 装配零位的肘部朝向符号（定义掩码 0）
        self._ik_elbow_modes: Optional[list[dict]] = None      # 当前位姿下 2^k 种肘部装配模式的枚举结果
        self.warnings: list[str] = []
        self.created_at = time.time()
        self.last_used = self.created_at
        # 每会话独立可重入锁：多人并发时不同会话的耗时计算（IK/动画/USD 导出）互不阻塞，
        # 同一会话内的请求仍严格串行，保证状态一致。
        self.lock = threading.RLock()

    # ------------------------------------------------------------------
    # 打开模型
    # ------------------------------------------------------------------
    @classmethod
    def open_sample(cls, sample_id: str) -> "Session":
        item = next((s for s in SAMPLE_CATALOG if s["id"] == sample_id or s["file"] == sample_id), None)
        if item is None:
            raise FileNotFoundError(f"未知示例: {sample_id}")
        path = os.path.join(SAMPLES_DIR, item["file"])
        if not os.path.exists(path):
            raise FileNotFoundError(f"示例文件不存在: {path}（请先运行 scripts/make_samples.py）")
        s = cls(name=item["name"], source_type="sample", source_path=path)
        if str(item.get("kind", "usd")).lower() == "urdf" or path.lower().endswith(".urdf"):
            s._open_urdf(path)
        else:
            s._open_usd(path)
        return s

    @classmethod
    def open_usd(cls, path: str) -> "Session":
        if not os.path.exists(path):
            raise FileNotFoundError(f"USD 文件不存在: {path}")
        s = cls(source_type="usd", source_path=os.path.abspath(path))
        s._open_usd(path)
        return s

    @classmethod
    def open_urdf(cls, path: str) -> "Session":
        if not os.path.exists(path):
            raise FileNotFoundError(f"URDF 文件不存在: {path}")
        s = cls(source_type="urdf", source_path=os.path.abspath(path))
        s._open_urdf(path)
        return s

    def _open_urdf(self, path: str) -> None:
        mech = load_urdf(path)
        if not self.name or self.source_type == "urdf":
            self.name = mech.name or os.path.basename(path)
        default_base = mech.meta.get("default_base")
        default_ee = mech.meta.get("default_ee")
        if default_base not in mech.bodies:
            default_base, default_ee = suggest_base_ee(mech)
        if default_ee not in mech.bodies:
            default_ee = suggest_base_ee(mech)[1]
        drivers_hint = mech.meta.get("drivers_hint") or mech.meta.get("drivers") or []
        self._init_ready(mech, default_base, default_ee, drivers_hint)
        for w in mech.meta.get("urdf_warnings") or []:
            if w not in self.warnings:
                self.warnings.append(str(w))

    def _open_usd(self, path: str) -> None:
        mech = load_usd(path)
        if not self.name or self.source_type == "usd":
            self.name = mech.name or os.path.basename(path)
        default_base = mech.meta.get("default_base")
        default_ee = mech.meta.get("default_ee")
        if default_base not in mech.bodies:
            default_base, default_ee = suggest_base_ee(mech)
        drivers_hint = mech.meta.get("drivers_hint") or mech.meta.get("drivers") or []
        self._init_ready(mech, default_base, default_ee, drivers_hint)

    @classmethod
    def open_step(cls, path: str) -> "Session":
        if not os.path.exists(path):
            raise FileNotFoundError(f"STEP 文件不存在: {path}")
        asm = load_step(path)
        s = cls(name=asm.name or os.path.basename(path), source_type="step", source_path=os.path.abspath(path))
        s.step_asm = asm
        s.stage = "step_config"
        return s

    def step_demo_config(self) -> Optional[dict]:
        if self.stage != "step_config" or self.step_asm is None:
            raise RuntimeError("当前会话不是 STEP 配置阶段")
        cfg = make_neck_demo_config(self.step_asm)
        if cfg is not None:
            self.step_config = copy.deepcopy(cfg)
        return cfg

    def step_suggestions(self, config: Optional[dict] = None) -> dict:
        """基于 B-rep 特征（圆柱面/球面）给出运动副自动建议。"""
        if self.stage != "step_config" or self.step_asm is None:
            raise RuntimeError("当前会话不是 STEP 配置阶段")
        if config is not None:
            self.step_config = copy.deepcopy(config)
        return suggest_joints(self.step_asm, config or self.step_config or {})

    def step_resolve_joint(self, joint: dict, config: Optional[dict] = None) -> dict:
        """按用户选择的 B-rep 圆柱面/球面特征解析运动副几何（不依赖坐标输入）。"""
        if self.stage != "step_config" or self.step_asm is None:
            raise RuntimeError("当前会话不是 STEP 配置阶段")
        cfg = config if isinstance(config, dict) else (self.step_config or {})
        return resolve_joint_from_features(self.step_asm, cfg, joint or {})

    def step_build(self, config: dict) -> str:
        """按 STEP 配置构建 Mechanism，导出 USD 到 outputs，并切换到 ready 阶段。"""
        if self.step_asm is None:
            raise RuntimeError("当前会话没有 STEP 装配")
        errors = validate_config(self.step_asm, config)
        if errors:
            raise ValueError("配置校验失败：" + "；".join(errors[:10]))
        mech = build_mechanism_from_step(self.step_asm, config)
        cfg_phys = config.get("physics")
        if isinstance(cfg_phys, dict):
            phys = dict(mech.meta.get("physics") or {})
            if cfg_phys.get("collision_approximation") is not None:
                val = str(cfg_phys["collision_approximation"])
                if val not in ("convexHull", "convexDecomposition", "boundingCube", "mesh"):
                    raise ValueError(f"不支持的碰撞近似方式: {val}")
                phys["collision_approximation"] = val
            if "self_collision" in cfg_phys:
                phys["self_collision"] = bool(cfg_phys["self_collision"])
            mech.meta["physics"] = phys
        base = config.get("base") or mech.meta.get("default_base")
        ee = config.get("ee") or mech.meta.get("default_ee")
        drivers = config.get("drivers") or []
        usd_name = f"step_{self.id}.usda"
        usd_path = os.path.join(OUTPUT_DIR, usd_name)
        save_usd(mech, usd_path, base_hint=base, ee_hint=ee, drivers_hint=drivers)
        self.step_config = copy.deepcopy(config)
        self.source_type = "step"
        self._init_ready(mech, base, ee, drivers)
        return usd_name

    def _init_ready(self, mech: Mechanism, base: str, ee: str, drivers_hint: list[str]) -> None:
        self.mech = mech
        # 记录导入时的原始质量/材料参数（STEP 配置结果 / USD MassAPI / URDF inertial），
        # 供物理卡片「STEP 导入参数」下拉项与「恢复 STEP 参数」使用。
        self._capture_import_baseline()
        self.base_id = base
        self.ee_id = ee
        self.mech.meta["default_base"] = base
        self.mech.meta["default_ee"] = ee
        # 驱动先过滤
        valid_ids = {j.id for j in self.mech.joints if j.dof == 1}
        self.drivers = []
        for d in drivers_hint or []:
            if d in valid_ids and d not in self.drivers:
                self.drivers.append(d)
            # 容错：支持短名匹配
            elif d not in valid_ids:
                for j in self.mech.joints:
                    if j.name == d and j.dof == 1 and j.id not in self.drivers:
                        self.drivers.append(j.id)
                        break
        self.warnings = []
        self._rebuild_model(reset_q=True)

    def _capture_import_baseline(self) -> None:
        """把刚导入时每个刚体的材料/密度/质量/惯量快照到 body.meta['import_baseline']。"""
        if self.mech is None:
            return
        for b in self.mech.visual_bodies():
            meta = b.meta
            if not isinstance(meta, dict) or isinstance(meta.get("import_baseline"), dict):
                continue
            try:
                base = {
                    "material": str(meta.get("material") or "aluminum"),
                    "density_kg_m3": float(meta.get("density_kg_m3") or 0.0),
                    "mass_kg": float(meta.get("mass_kg") or 0.0),
                    "volume_m3": float(meta.get("volume_m3") or 0.0),
                    "mass_source": str(meta.get("mass_source") or ""),
                    "com_m": copy.deepcopy(meta.get("com_m")),
                    "inertia_kg_m2": copy.deepcopy(meta.get("inertia_kg_m2")),
                }
            except Exception:
                continue
            meta["import_baseline"] = base

    def _rebuild_model(self, reset_q: bool = True) -> None:
        if self.mech is None:
            return
        # 校验 base/ee
        if self.base_id not in self.mech.bodies:
            self.base_id, self.ee_id = suggest_base_ee(self.mech)
        if self.ee_id not in self.mech.bodies:
            self.ee_id = suggest_base_ee(self.mech)[1]
        self.mech.meta["default_base"] = self.base_id
        self.mech.meta["default_ee"] = self.ee_id
        self.model = KinematicModel(self.mech, self.base_id, self.ee_id)
        if reset_q:
            res = self.model.project_closure(np.zeros(self.model.nq), max_iter=40)
            self.q = res["q"]
            self.target_T = None
            self.target_desc = ""
            self.last_ik = None
            self.last_fk = None
            self.last_trend = None
            ce = self.model.closure_errors(self.q)
            if ce["closure_pos_max_m"] > 1e-5 or ce["closure_rot_max_rad"] > 1e-4:
                self.warnings.append(
                    f"初始位形闭环误差较大：{ce['closure_pos_max_m']*1000:.4f} mm / {math.degrees(ce['closure_rot_max_rad']):.4f}°；请检查关节装配"
                )
        # 保证驱动仍然有效
        self.drivers = [d for d in self.drivers if d in self.model.joint_slices and self.model.joint_map[d].dof == 1]
        self.stage = "ready"
        # 以装配零位为基准缓存螺旋自由度控制通道，供增量 IK 对齐方向/符号
        self._dof_base_controls = []
        try:
            plat = analyze_mechanism(self.model, self.q, self.drivers).get("platform") or {}
            self._dof_base_controls = copy.deepcopy(plat.get("dof_controls") or [])
        except Exception as exc:
            self.warnings.append(f"自由度控制通道初始化失败: {exc}")
        # 以装配零位（名义位形）的螺旋约束秩快照作为实时降秩检测基准
        self._screw_limbs = None
        self._screw_baseline = None
        self._constraint_cache = None
        self._check_fail_warned = False
        try:
            self._screw_limbs = find_limbs(self.model)
            snap = constraint_rank_snapshot(
                self.model, self.q, limbs=self._screw_limbs, driver_ids=self.drivers
            )
            self._screw_baseline = make_rank_baseline(snap)
        except Exception as exc:
            self.warnings.append(f"螺旋约束秩基准初始化失败: {exc}")
        # 初始化 IK 装配构型登记表（轻量：仅登记当前根，另一支路在首次需要时惰性枚举）
        try:
            self._ik_branch_reset()
        except Exception as exc:
            self.warnings.append(f"IK 装配构型初始化失败: {exc}")

    # ------------------------------------------------------------------
    # 实时螺旋约束秩检测（欠约束 / 降秩）
    # ------------------------------------------------------------------
    def _constraint_check_payload(self, q=None, use_cache: bool = True) -> dict:
        """当前位形逐位形螺旋约束秩检测；IK/FK/拖动 lite 响应均携带该结果。"""
        model = self._require_ready()
        qq = self.q if q is None else np.asarray(q, dtype=float).reshape(-1)
        if len(qq) != model.nq:
            return {
                "ok": False,
                "error": True,
                "status": "check_failed",
                "under_constrained": False,
                "title": "螺旋约束秩检测失败",
                "message": f"位形向量长度 {len(qq)} != n_q {model.nq}",
                "issues": [],
            }
        qkey = qq.tobytes()
        cache = self._constraint_cache
        if (
            use_cache
            and cache is not None
            and cache.get("qkey") == qkey
            and cache.get("baseline") is self._screw_baseline
        ):
            return cache["result"]
        try:
            if self._screw_limbs is None:
                self._screw_limbs = find_limbs(model)
            if self._screw_baseline is None:
                snap0 = constraint_rank_snapshot(
                    model, qq, limbs=self._screw_limbs, driver_ids=self.drivers
                )
                self._screw_baseline = make_rank_baseline(snap0)
            result = check_configuration_rank(
                model,
                qq,
                limbs=self._screw_limbs,
                baseline=self._screw_baseline,
                driver_ids=self.drivers,
            )
            result["q"] = [float(x) for x in qq]
            result["baseline_is_initial"] = True
        except Exception as exc:
            if not self._check_fail_warned:
                self._check_fail_warned = True
                self.warnings.append(f"螺旋约束实时秩检测失败: {exc}")
            result = {
                "ok": False,
                "error": True,
                "status": "check_failed",
                "under_constrained": False,
                "title": "螺旋约束秩检测失败",
                "message": f"螺旋约束实时秩检测失败：{exc}",
                "issues": [],
                "q": [float(x) for x in qq],
            }
        self._constraint_cache = {
            "qkey": qkey,
            "baseline": self._screw_baseline,
            "result": result,
        }
        return result

    def check_screw_rank(self, q=None) -> dict:
        """公开接口：检测指定位形（默认当前位形）是否出现螺旋约束降秩/欠约束。"""
        return self._constraint_check_payload(q=q, use_cache=q is None)

    # ------------------------------------------------------------------
    # 配置更新
    # ------------------------------------------------------------------
    def set_configuration(self, base: Optional[str] = None, ee: Optional[str] = None, drivers: Optional[list[str]] = None) -> None:
        if self.stage != "ready" or self.mech is None:
            raise RuntimeError("机构尚未就绪")
        base_changed = False
        if base is not None and base != self.base_id:
            if base not in self.mech.bodies:
                raise ValueError(f"静平台不存在: {base}")
            self.mech = reroot_mech(self.mech, base)
            self.base_id = base
            base_changed = True
            # 若 ee 未指定且原来 ee 仍旧有效则保留
        if ee is not None and ee != self.ee_id:
            if ee not in self.mech.bodies:
                raise ValueError(f"动平台不存在: {ee}")
            self.ee_id = ee
        if drivers is not None:
            valid = {j.id for j in self.mech.joints if j.dof == 1}
            new_drivers = []
            for d in drivers:
                if d in valid and d not in new_drivers:
                    new_drivers.append(d)
                elif d not in valid:
                    for j in self.mech.joints:
                        if (j.id == d or j.name == d) and j.dof == 1 and j.id not in new_drivers:
                            new_drivers.append(j.id)
                            break
            self.drivers = new_drivers
        self._rebuild_model(reset_q=True)

    # ------------------------------------------------------------------
    # ready 阶段：按 BRep 特征面新建运动副（仅 STEP 来源）
    # ------------------------------------------------------------------
    @staticmethod
    def _feat_line_distance(p1: np.ndarray, d1: np.ndarray, p2: np.ndarray) -> float:
        v = np.asarray(p2, dtype=float) - np.asarray(p1, dtype=float)
        d = np.asarray(d1, dtype=float)
        n = float(np.linalg.norm(d))
        if n < 1e-12:
            return float(np.linalg.norm(v))
        d = d / n
        return float(np.linalg.norm(v - d * float(np.dot(v, d))))

    def _ready_feature_map(self) -> dict[str, dict]:
        """ready 阶段可用的 BRep 特征面（刚体局部系，按 fid 索引）；非 STEP 来源不可用。"""
        if self.step_asm is None or not self.step_config:
            raise RuntimeError("当前会话没有 STEP 特征面（仅 STEP 导入的模型支持按特征面新建运动副）")
        origins = {
            bid: (b.meta or {}).get("cad_origin_m", [0.0, 0.0, 0.0])
            for bid, b in self.mech.bodies.items()
        }
        res = list_body_local_features(self.step_asm, self.step_config, origins)
        feats = res.get("features") or []
        out: dict[str, dict] = {}
        for f in feats:
            out[str(f.get("fid"))] = f
        if not out:
            raise RuntimeError("当前 STEP 模型未识别到可用的圆柱面 / 球面特征面")
        return out

    def resolve_ready_joint(self, joint: dict) -> dict:
        """ready 阶段：按所选 BRep 特征面（圆柱面 / 球面）解析新建运动副几何。

        几何求法：把刚体局部系特征面用当前 rest_pose 变换到当前基准世界系（零位装配位形），
        再按与 STEP 配置阶段相同的共轴 / 同心规则求锚点与轴线，不依赖手工输入坐标。
        返回 anchor_m / anchor_mm / axis（当前世界系、米 / 毫米 / 单位向量）与展示摘要。
        """
        self._require_ready()
        joint = joint or {}
        ftype = str(joint.get("type") or "").strip().lower()
        if ftype not in ("revolute", "prismatic", "spherical", "fixed"):
            raise ValueError(f"未知关节类型: {ftype or '空'}")
        mech = self.mech
        parent = str(joint.get("parent") or "").strip()
        child = str(joint.get("child") or "").strip()
        if not parent:
            raise ValueError("请选择父刚体")
        if not child:
            raise ValueError("请选择子刚体")
        if parent != WORLD_ID and parent not in mech.bodies:
            raise ValueError(f"父刚体不存在: {parent}")
        if child not in mech.bodies or mech.bodies[child].is_world:
            raise ValueError(f"子刚体不存在或为世界体: {child}")
        if parent == child:
            raise ValueError("父刚体与子刚体不能相同")
        parent_fid = str(joint.get("parent_fid") or "").strip()
        child_fid = str(joint.get("child_fid") or "").strip()
        if ftype == "fixed":
            return {
                "type": ftype, "parent": parent, "child": child,
                "anchor_m": [0.0, 0.0, 0.0], "anchor_mm": [0.0, 0.0, 0.0], "axis": [0.0, 0.0, 1.0],
                "features": [], "parent_fid": "", "child_fid": "",
                "summary": "固定副无需选面：父子刚体在初始装配相对位姿下锁定。",
            }

        fm = self._ready_feature_map()
        selected: list[tuple[str, dict]] = []
        for role, key, fid, bid in (("parent", "parent_fid", parent_fid, parent), ("child", "child_fid", child_fid, child)):
            if not fid:
                continue
            if bid == WORLD_ID:
                raise ValueError("固定世界侧无需 / 不能选择特征面")
            f = fm.get(fid)
            if f is None:
                raise ValueError(f"{'父' if role == 'parent' else '子'}刚体所选特征已不存在，请重新选择特征面。")
            fbody = str(f.get("body") or f.get("link") or "")
            if fbody != bid:
                exp = mech.bodies[bid].name if bid in mech.bodies else bid
                act = str(f.get("link_name") or fbody)
                raise ValueError(
                    f"所选面属于刚体「{act}」，与当前{'父' if role == 'parent' else '子'}刚体「{exp}」不一致，请重新选择。"
                )
            selected.append((role, f))

        def feat_world(f: dict) -> dict:
            fbody = str(f.get("body") or f.get("link") or "")
            b = mech.bodies.get(fbody)
            T = np.asarray(b.rest_pose, dtype=float) if b is not None else np.eye(4)
            R = T[:3, :3]
            t = T[:3, 3]
            if f.get("kind") == "cylinder":
                p = R @ np.asarray(f.get("p"), dtype=float) + t
                d = R @ np.asarray(f.get("d"), dtype=float)
                n = float(np.linalg.norm(d))
                d = d / n if n > 1e-12 else np.array([0.0, 0.0, 1.0])
                s0 = float(f.get("s0") or 0.0)
                s1 = float(f.get("s1") or 0.0)
                mid = p + d * (0.5 * (s0 + s1))
                return {"kind": "cylinder", "p": p, "d": d, "r": float(f.get("r") or 0.0), "mid": mid}
            c = R @ np.asarray(f.get("c"), dtype=float) + t
            return {"kind": "sphere", "c": c, "r": float(f.get("r") or 0.0)}

        wsel = [(role, feat_world(f)) for role, f in selected]
        pub_feats = [f for _, f in selected]

        if ftype in ("revolute", "prismatic"):
            cyls = [w for _, w in wsel if w["kind"] == "cylinder"]
            if not cyls:
                raise ValueError("转动副 / 移动副需要选择圆柱面：请在父刚体或子刚体的特征面中选择一个圆柱面。")
            f1 = cyls[0]
            axis = f1["d"].copy()
            p1 = f1["p"]
            c1 = f1["mid"]
            if len(cyls) >= 2:
                f2 = cyls[1]
                dot = abs(float(np.dot(axis, f2["d"])))
                ang = math.degrees(math.acos(max(-1.0, min(1.0, dot))))
                line_dist = self._feat_line_distance(p1, axis, f2["p"])
                rmax = max(float(f1["r"]), float(f2["r"]))
                dist_tol = max(1.5e-3, 0.12 * rmax)
                if ang > 5.0 or line_dist > dist_tol:
                    raise ValueError(
                        f"所选两个圆柱面不共轴（轴线夹角 {ang:.2f}°，轴距 {line_dist * 1000:.2f} mm）。"
                        "请改选同一转动 / 移动轴线上的圆柱面，或只在刚体一侧选择圆柱面。"
                    )
                anchor = 0.5 * (c1 + f2["mid"])
                anchor = p1 + axis * float(np.dot(anchor - p1, axis))
                src = "两个共轴圆柱面"
            else:
                anchor = c1
                src = "单个圆柱面"
            if ftype == "revolute":
                summary = f"由{src}自动解析：转动轴方向 [{axis[0]:.3f}, {axis[1]:.3f}, {axis[2]:.3f}]，轴上点 ({anchor[0]*1000:.2f}, {anchor[1]*1000:.2f}, {anchor[2]*1000:.2f}) mm。"
            else:
                summary = f"由{src}自动解析：移动轴方向 [{axis[0]:.3f}, {axis[1]:.3f}, {axis[2]:.3f}]，轴上点 ({anchor[0]*1000:.2f}, {anchor[1]*1000:.2f}, {anchor[2]*1000:.2f}) mm。"
            if any(w["kind"] != "cylinder" for _, w in wsel):
                summary += "（所选球面未参与该运动副，可清空）"
            return {
                "type": ftype, "parent": parent, "child": child,
                "anchor_m": [round(float(x), 9) for x in anchor],
                "anchor_mm": [round(float(x) * 1000.0, 4) for x in anchor],
                "axis": [round(float(x), 8) for x in axis],
                "features": pub_feats, "parent_fid": parent_fid, "child_fid": child_fid,
                "summary": summary,
            }

        # spherical
        sphs = [w for _, w in wsel if w["kind"] == "sphere"]
        cyls = [w for _, w in wsel if w["kind"] == "cylinder"]
        if not sphs:
            raise ValueError("球副需要选择球面：请在父刚体或子刚体的特征面中选择一个球面。")
        if len(sphs) >= 2:
            dist = float(np.linalg.norm(sphs[0]["c"] - sphs[1]["c"]))
            if dist > 2.0e-3:
                raise ValueError(
                    f"所选两个球面不同心（球心距 {dist * 1000:.2f} mm）。请改选同一球心上的球面，或只在刚体一侧选择球面。"
                )
            anchor = 0.5 * (sphs[0]["c"] + sphs[1]["c"])
            src = "两个同心球面"
        else:
            anchor = sphs[0]["c"].copy()
            src = "单个球面"
        for w in cyls:
            dist = self._feat_line_distance(w["p"], w["d"], anchor)
            if dist > 2.0e-3:
                raise ValueError(
                    f"所选球面的球心不在圆柱轴线上（轴距 {dist * 1000:.2f} mm）。球副请只选择球面，或改选球心落在其轴线上的圆柱面。"
                )
        if cyls:
            src += " + 圆柱面轴线校验"
        summary = f"由{src}自动解析：球心 ({anchor[0]*1000:.2f}, {anchor[1]*1000:.2f}, {anchor[2]*1000:.2f}) mm。"
        return {
            "type": ftype, "parent": parent, "child": child,
            "anchor_m": [round(float(x), 9) for x in anchor],
            "anchor_mm": [round(float(x) * 1000.0, 4) for x in anchor],
            "axis": [0.0, 0.0, 1.0],
            "features": pub_feats, "parent_fid": parent_fid, "child_fid": child_fid,
            "summary": summary,
        }

    def add_joints(self, payload: dict) -> dict:
        """ready 阶段按所选 BRep 特征面新建运动副并原子重建闭环模型。

        payload: {"joint": {...}} 或 {"joints": [{...}, ...]}，每项字段：
          type: revolute / prismatic / spherical / fixed
          parent, child: 刚体 id（parent 可为 __world__，此时只有子刚体选面）
          parent_fid, child_fid: 对应刚体上的特征面 fid（圆柱面 / 球面）
          name: 可选显示名；lower / upper: 可选限位（转动 ° / 移动 mm）
        几何由特征面自动解析（不接收手填锚点 / 轴向），失败时恢复原机构。
        """
        self._require_ready()
        payload = payload or {}
        items = payload.get("joints")
        if items is None and payload.get("joint") is not None:
            items = [payload.get("joint")]
        if not isinstance(items, list) or not items:
            raise ValueError("缺少要新建的运动副定义（joints）")
        old_mech = self.mech
        old_base, old_ee = self.base_id, self.ee_id
        old_drivers = list(self.drivers)
        old_q = self.q.copy() if self.q is not None else None
        mech = self.mech.copy()
        existing_ids = {j.id for j in mech.joints}
        existing_names = {j.name for j in mech.joints}
        added: list[dict] = []
        seq = 1
        for raw in items:
            if not isinstance(raw, dict):
                raise ValueError("新建运动副定义必须是对象")
            res = self.resolve_ready_joint(raw)
            ftype = res["type"]
            parent = res["parent"]
            child = res["child"]
            n = seq
            while True:
                cand_id = f"J{n}"
                if cand_id not in existing_ids:
                    break
                n += 1
            cand_name = str(raw.get("name") or "").strip() or f"运动副 {n}"
            seq = n + 1
            anchor = np.asarray(res["anchor_m"], dtype=float).reshape(3)
            axis = np.asarray(res["axis"], dtype=float).reshape(3)
            na = float(np.linalg.norm(axis))
            axis = axis / na if na > 1e-12 else np.array([0.0, 0.0, 1.0])
            if ftype in ("revolute", "prismatic"):
                Tj = make_T(axis_to_rotation(axis), anchor)
                jaxis = np.array([0.0, 0.0, 1.0])
            else:
                Tj = make_T(np.eye(3), anchor)
                jaxis = axis.copy()
            rest_parent = mech.bodies[parent].rest_pose if parent in mech.bodies else np.eye(4)
            rest_child = mech.bodies[child].rest_pose
            T0 = inv_T(np.asarray(rest_parent, dtype=float)) @ Tj
            T1 = inv_T(np.asarray(rest_child, dtype=float)) @ Tj
            lower, upper = -math.inf, math.inf
            if ftype in ("revolute", "prismatic"):
                for key, is_lo in (("lower", True), ("upper", False)):
                    raw_v = raw.get(key)
                    if raw_v is None or str(raw_v).strip() == "":
                        continue
                    try:
                        v = float(raw_v)
                    except Exception as exc:
                        raise ValueError(f"关节 {cand_name} 限位无效: {exc}")
                    if not math.isfinite(v):
                        raise ValueError(f"关节 {cand_name} 限位必须是有限数")
                    val = math.radians(v) if ftype == "revolute" else v * 1e-3
                    if is_lo:
                        lower = val
                    else:
                        upper = val
                if lower > upper:
                    raise ValueError(f"关节 {cand_name} 下限大于上限")
            fid_meta = [x for x in (res.get("parent_fid"), res.get("child_fid")) if x]
            joint = Joint(
                id=cand_id,
                name=cand_name,
                type=ftype,
                body0=parent or WORLD_ID,
                body1=child,
                T0=T0,
                T1=T1,
                axis=jaxis,
                lower=lower,
                upper=upper,
                meta={
                    "created_from_features": True,
                    "feature_fids": fid_meta,
                    "resolve_summary": res.get("summary") or "",
                    "component_anchor_m": anchor.tolist(),
                    "component_axis": axis.tolist(),
                },
            )
            mech.joints.append(joint)
            existing_ids.add(cand_id)
            existing_names.add(cand_name)
            added.append({
                "id": cand_id, "name": cand_name, "type": ftype,
                "parent": parent, "child": child,
                "summary": res.get("summary") or "",
            })
        new_drivers = [d for d in self.drivers if any(x.id == d and x.dof == 1 for x in mech.joints)]
        try:
            self.mech = mech
            self.drivers = new_drivers
            self._rebuild_model(reset_q=True)
        except Exception:
            self.mech = old_mech
            self.base_id, self.ee_id, self.drivers = old_base, old_ee, old_drivers
            self._rebuild_model(reset_q=(old_q is None))
            if old_q is not None:
                self.q = old_q
            raise
        return self.envelope(include_mesh=True, extra={"joints_added": len(added), "added_joints": added})

    def update_joints(self, payload: dict) -> dict:
        """编辑/确认运动副：类型、父子刚体、世界系锚点(mm)/轴向、限位(deg|mm)。

        修改后重建统一闭环模型并返回完整 envelope。操作原子化：失败时恢复原机构。
        """
        self._require_ready()
        payload = payload or {}
        items = payload.get("joints")
        del_raw = payload.get("deleted_ids")
        if del_raw is None:
            del_raw = payload.get("delete_ids")
        if del_raw is not None and not isinstance(del_raw, list):
            raise ValueError("deleted_ids 必须是关节 id 列表")
        deleted_ids = [str(x).strip() for x in (del_raw or []) if str(x).strip()]
        if items is None:
            items = []
        if not isinstance(items, list) or (not items and not deleted_ids):
            raise ValueError("缺少关节修改列表 joints")
        old_mech = self.mech
        old_base, old_ee = self.base_id, self.ee_id
        old_drivers = list(self.drivers)
        old_q = self.q.copy() if self.q is not None else None
        mech = self.mech.copy()
        changed = 0
        removed = 0
        if deleted_ids:
            resolved_ids = []
            for did in deleted_ids:
                j = next((x for x in mech.joints if x.id == did), None)
                if j is None:
                    j = next((x for x in mech.joints if x.name == did), None)
                if j is None:
                    raise ValueError(f"要删除的关节不存在: {did}")
                if j.id not in resolved_ids:
                    resolved_ids.append(j.id)
            if len(resolved_ids) >= len(mech.joints):
                raise ValueError("不能删除全部运动副，至少保留一个运动副")
            mech.joints = [x for x in mech.joints if x.id not in resolved_ids]
            removed = len(resolved_ids)
            changed += removed
        for upd in items:
            if not isinstance(upd, dict):
                continue
            jid = upd.get("id")
            if jid is None:
                raise ValueError("关节修改缺少 id")
            j = next((x for x in mech.joints if x.id == str(jid)), None)
            if j is None:
                j = next((x for x in mech.joints if x.name == str(jid)), None)
            if j is None:
                raise ValueError(f"关节不存在: {jid}")
            snapshot = (
                j.name, j.type, j.body0, j.body1, j.T0.copy(), j.T1.copy(), j.axis.copy(),
                j.lower, j.upper, copy.deepcopy(j.meta),
            )
            new_type = str(upd.get("type", j.type)).strip().lower()
            if new_type not in ("fixed", "revolute", "prismatic", "spherical"):
                raise ValueError(f"不支持的关节类型: {new_type}")
            new_parent = str(upd.get("parent", upd.get("body0", j.body0)))
            new_child = str(upd.get("child", upd.get("body1", j.body1)))
            if new_parent not in mech.bodies:
                raise ValueError(f"关节 {j.name} 的 parent 不存在: {new_parent}")
            if new_child not in mech.bodies or mech.bodies[new_child].is_world:
                raise ValueError(f"关节 {j.name} 的 child 不存在或为世界体: {new_child}")
            if new_parent == new_child:
                raise ValueError(f"关节 {j.name} 的 parent 与 child 不能相同")

            # 当前装配零位下关节在基准世界系中的帧（用于未显式给出 anchor/axis 时的继承）
            Tj_old = mech.bodies[j.body0].rest_pose @ j.T0
            cur_anchor = Tj_old[:3, 3].copy()
            cur_axis = Tj_old[:3, :3] @ j.axis
            n_ax = float(np.linalg.norm(cur_axis))
            cur_axis = cur_axis / n_ax if n_ax > 1e-12 else np.array([0.0, 0.0, 1.0])

            geom_changed = (new_parent != j.body0) or (new_child != j.body1) or (new_type != j.type)
            anchor = cur_anchor
            if upd.get("anchor_mm") is not None:
                try:
                    arr = np.asarray([float(x) for x in upd["anchor_mm"]], dtype=float).reshape(-1)
                except Exception as exc:
                    raise ValueError(f"关节 {j.name} anchor_mm 无效: {exc}")
                if arr.size != 3 or not np.all(np.isfinite(arr)):
                    raise ValueError(f"关节 {j.name} anchor_mm 必须是 3 个有限数（mm）")
                if float(np.linalg.norm(arr - cur_anchor * 1000.0)) > 1e-3:
                    geom_changed = True
                anchor = arr / 1000.0
            axis = cur_axis.copy()
            if upd.get("axis") is not None:
                try:
                    av = np.asarray([float(x) for x in upd["axis"]], dtype=float).reshape(-1)
                except Exception as exc:
                    raise ValueError(f"关节 {j.name} axis 无效: {exc}")
                if av.size != 3 or not np.all(np.isfinite(av)):
                    raise ValueError(f"关节 {j.name} axis 必须是 3 个有限数")
                n = float(np.linalg.norm(av))
                if n < 1e-12:
                    raise ValueError(f"关节 {j.name} axis 长度不能为 0")
                av = av / n
                if float(np.linalg.norm(av - cur_axis)) > 1e-4:
                    geom_changed = True
                axis = av

            if geom_changed:
                if new_type in ("revolute", "prismatic"):
                    Rj = axis_to_rotation(axis)
                    Tj = make_T(Rj, anchor)
                    j.T0 = inv_T(mech.bodies[new_parent].rest_pose) @ Tj
                    j.T1 = inv_T(mech.bodies[new_child].rest_pose) @ Tj
                    j.axis = np.array([0.0, 0.0, 1.0])
                else:
                    Tj = make_T(np.eye(3), anchor)
                    j.T0 = inv_T(mech.bodies[new_parent].rest_pose) @ Tj
                    j.T1 = inv_T(mech.bodies[new_child].rest_pose) @ Tj
                    j.axis = axis.copy()

            j.type = new_type
            j.body0 = new_parent
            j.body1 = new_child
            if upd.get("name"):
                j.name = str(upd["name"])

            if new_type == "revolute":
                if "lower" in upd:
                    j.lower = -math.inf if upd["lower"] in (None, "") else math.radians(float(upd["lower"]))
                if "upper" in upd:
                    j.upper = math.inf if upd["upper"] in (None, "") else math.radians(float(upd["upper"]))
            elif new_type == "prismatic":
                if "lower" in upd:
                    j.lower = -math.inf if upd["lower"] in (None, "") else float(upd["lower"]) * 1e-3
                if "upper" in upd:
                    j.upper = math.inf if upd["upper"] in (None, "") else float(upd["upper"]) * 1e-3
            else:
                j.lower, j.upper = -math.inf, math.inf
            if np.isfinite(j.lower) and np.isfinite(j.upper) and j.lower > j.upper:
                raise ValueError(f"关节 {j.name} 下限大于上限")

            now = (
                j.name, j.type, j.body0, j.body1, j.T0, j.T1, j.axis,
                j.lower, j.upper,
            )
            before = snapshot[:9]
            same = now[0] == before[0] and now[1] == before[1] and now[2] == before[2] and now[3] == before[3]
            if same:
                same = (
                    np.allclose(now[4], before[4]) and np.allclose(now[5], before[5]) and np.allclose(now[6], before[6])
                    and ((now[7] == before[7]) or (np.isinf(now[7]) and np.isinf(before[7]) and np.sign(now[7]) == np.sign(before[7])))
                    and ((now[8] == before[8]) or (np.isinf(now[8]) and np.isinf(before[8]) and np.sign(now[8]) == np.sign(before[8])))
                )
            if not same:
                changed += 1
                if not isinstance(j.meta, dict):
                    j.meta = {}
                j.meta["edited"] = True

        new_drivers = [d for d in self.drivers if any(x.id == d and x.dof == 1 for x in mech.joints)]
        try:
            self.mech = mech
            self.drivers = new_drivers
            self._rebuild_model(reset_q=True)
        except Exception:
            self.mech = old_mech
            self.base_id, self.ee_id, self.drivers = old_base, old_ee, old_drivers
            self._rebuild_model(reset_q=(old_q is None))
            if old_q is not None:
                self.q = old_q
            raise
        return self.envelope(include_mesh=True, extra={"joints_updated": changed, "joints_deleted": removed})

    # ------------------------------------------------------------------
    # 求解
    # ------------------------------------------------------------------
    def _require_ready(self) -> KinematicModel:
        if self.stage != "ready" or self.model is None or self.mech is None or self.q is None:
            raise RuntimeError("机构尚未就绪：请先导入 USD 或完成 STEP 配置并生成 USD")
        return self.model

    def driver_values_si(self, q: Optional[np.ndarray] = None) -> dict:
        model = self._require_ready()
        q = self.q if q is None else q
        out = []
        for jid in self.drivers:
            j = model.joint_map.get(jid)
            if j is None:
                continue
            sl = model.joint_slices[jid]
            val = float(q[sl.start])
            if j.type == "revolute":
                disp, unit = math.degrees(val), "deg"
            elif j.type == "prismatic":
                disp, unit = val * 1000.0, "mm"
            else:
                disp, unit = val, ""
            out.append(
                {
                    "joint_id": jid,
                    "name": j.name,
                    "type": j.type,
                    "si": val,
                    "value": disp,
                    "unit": unit,
                    "lower": (math.degrees(j.lower) if j.type == "revolute" and np.isfinite(j.lower) else (j.lower * 1000.0 if j.type == "prismatic" and np.isfinite(j.lower) else None)),
                    "upper": (math.degrees(j.upper) if j.type == "revolute" and np.isfinite(j.upper) else (j.upper * 1000.0 if j.type == "prismatic" and np.isfinite(j.upper) else None)),
                }
            )
        return out

    # ------------------------------------------------------------------
    # IK 装配构型（肘部装配支路）：多解枚举、连续性追踪与切换
    # 闭环连杆式机构在同一动平台位姿下通常存在两组逆解（装配构型 1/2）。
    # 这里用“构型登记表”记录当前位姿下各构型的关节根，IK 求解时用上一姿态的
    # 另一支路根做一次延拓（continuation），从而稳定识别两支路并支持锁定。
    # ------------------------------------------------------------------
    def _ik_branch_tol(self) -> np.ndarray:
        """关节空间下判定“同一 IK 根”的容差向量（转动 rad / 球副 rad / 移动 m）。"""
        model = self._require_ready()
        tol = np.full(model.nq, IK_BRANCH_TOL_ROT, dtype=float)
        for j in model.joints:
            if j.type == "prismatic" and j.id in model.joint_slices:
                tol[model.joint_slices[j.id].start] = IK_BRANCH_TOL_TRANS
        return tol

    def _ik_roots_same(self, qa, qb) -> bool:
        if qa is None or qb is None:
            return False
        tol = self._ik_branch_tol()
        return bool(np.all(np.abs(np.asarray(qa, float) - np.asarray(qb, float)) <= tol))

    def _ik_root_dist(self, qa, qb) -> float:
        """归一化关节空间距离（1.0 ≈ 根判定阈值；用于支路连续性匹配）。"""
        if qa is None or qb is None:
            return 1e9
        tol = self._ik_branch_tol()
        return float(np.linalg.norm((np.asarray(qa, float) - np.asarray(qb, float)) / tol))

    # ------------------------------------------------------------------
    # 肘部 2R + 球副（RRS）装配模式识别 / 正反解
    #
    # 第一性原理：一条 RRS 支链 = 平面 2R（两根平行的转动副 R1、R2）+ 末端球副 S。
    # 动平台位姿给定 → 球心 C 固定；R1 绕轴 (A,u) 转动带动肘点 E 作圆周运动，R2 再绕 (E,u)
    # 转动把 S 球心落到 C —— 即“以 A 为圆心 r1 的圆”与“以 C 为圆心 r2 的圆”求交点：
    # 一般有 2 个交点 → 同样的末端位姿下每条支链有 2 个肘部装配解（肘部朝向镜像）。
    # k 条这样的支链互相独立 → 最多 2^k 种装配模式（3-RRS：2^3 = 8 种）。
    # 用“肘部朝向符号” sinθ_i = u·((E−A)×(C−E)) / (|perp(E−A)|·|perp(C−E)|) 的正负号
    # 作为装配模式不变量（位形连续变化时不变，只有经过肘部共线奇异才翻转）。
    # ------------------------------------------------------------------
    def _ik_is_elbow(self) -> bool:
        return bool(getattr(self, "_ik_elbow_limbs", None) and self._ik_elbow_ref_signs is not None)

    def _ik_elbow_detect(self) -> list[dict]:
        """识别“基座—R1—l1—R2—l2—S—动平台”且 R1/R2 转轴平行的肘部支链（最多 IK_ELBOW_MAX_LIMBS 条）。"""
        model = self.model
        if model is None:
            return []
        revs = [j for j in model.joints if j.type == "revolute" and j.id in model.joint_slices]
        sphs = [j for j in model.joints if j.type == "spherical" and j.id in model.joint_slices]
        if not revs or not sphs:
            return []
        try:
            poses = model.forward(np.asarray(self.q if self.q is not None else np.zeros(model.nq), dtype=float))
        except Exception:
            return []
        used: set[str] = set()
        limbs: list[dict] = []
        for js in sphs:
            if len(limbs) >= IK_ELBOW_MAX_LIMBS:
                break
            b = js.body0
            cands2 = [j for j in revs if j.id not in used and (j.body0 == b or j.body1 == b)]
            for j2 in cands2:
                l1 = j2.body0 if j2.body1 == b else j2.body1
                cands1 = [j for j in revs if j.id not in used and j.id != j2.id and (j.body0 == l1 or j.body1 == l1)]
                j1 = None
                for c in cands1:
                    other = c.body0 if c.body1 == l1 else c.body1
                    if other == self.base_id:
                        j1 = c
                        break
                if j1 is None:
                    continue
                # 两转轴平行判定（世界系当前位形）
                T1 = poses.get(j1.body0)
                T2 = poses.get(j2.body0)
                if T1 is None or T2 is None:
                    continue
                a1 = T1[:3, :3] @ j1.axis
                a2 = T2[:3, :3] @ j2.axis
                n1 = float(np.linalg.norm(a1))
                n2 = float(np.linalg.norm(a2))
                if n1 < 1e-12 or n2 < 1e-12:
                    continue
                if abs(float(np.dot(a1 / n1, a2 / n2))) < IK_ELBOW_PARALLEL_DOT:
                    continue
                # 支链编号：从关节名里取数字段（R1_2 → 2），取不到就用序号
                nums = re.findall(r"\d+", str(j1.name or ""))
                limb_no = int(nums[-1]) if nums else (len(limbs) + 1)
                limbs.append({"j1": j1, "j2": j2, "js": js, "l1": l1, "l2": b, "limb_no": limb_no,
                              "name": f"支链{limb_no}"})
                used.update([j1.id, j2.id, js.id])
                break
        limbs.sort(key=lambda d: (d["limb_no"], d["j1"].id))
        return limbs

    def _ik_elbow_geom(self, q) -> list[dict]:
        """各肘部支链在当前位形下的平面几何量：轴 (A,u)、肘点 E、球心 C、平面臂长 r1/r2、肘部朝向 sinθ。"""
        model = self.model
        q = np.asarray(q, dtype=float)
        poses = model.forward(q)
        out: list[dict] = []
        for lb in self._ik_elbow_limbs:
            j1, j2, js = lb["j1"], lb["j2"], lb["js"]
            T1 = poses[j1.body0] @ j1.T0
            A = T1[:3, 3].copy()
            u = T1[:3, :3] @ j1.axis
            nu = float(np.linalg.norm(u))
            u = u / nu if nu > 1e-12 else np.array([0.0, 0.0, 1.0])
            T2 = poses[j2.body0] @ j2.T0
            E = T2[:3, 3].copy()
            u2 = T2[:3, :3] @ j2.axis
            nu2 = float(np.linalg.norm(u2))
            u2 = u2 / nu2 if nu2 > 1e-12 else u
            C = (poses[js.body0] @ js.T0)[:3, 3].copy()
            dEA = E - A
            dCE = C - E
            eA = dEA - float(np.dot(dEA, u)) * u
            eC = dCE - float(np.dot(dCE, u)) * u
            r1 = float(np.linalg.norm(eA))
            r2 = float(np.linalg.norm(eC))
            den = r1 * r2
            sn = float(np.dot(u, np.cross(eA, eC)) / den) if den > 1e-15 else 0.0
            sn = max(-1.0, min(1.0, sn))
            out.append({
                "A": A, "u": u, "E": E, "u2": u2, "C": C,
                "eA": eA, "eC": eC, "r1": r1, "r2": r2,
                "sin_elbow": sn, "T_l2": poses[lb["l2"]].copy(),
            })
        return out

    def _ik_elbow_signs(self, q):
        """肘部朝向符号向量（±1）与 |sinθ|（用于奇异判定）。"""
        geo = self._ik_elbow_geom(q)
        sins = np.array([g["sin_elbow"] for g in geo], dtype=float)
        signs = np.where(sins >= 0.0, 1.0, -1.0)
        return signs, sins

    def _ik_elbow_mask_of(self, q):
        """当前位形的装配模式掩码：相对装配零位（参照符号），bit i = 第 i 条支链肘部朝向翻转。"""
        signs, sins = self._ik_elbow_signs(q)
        ref = self._ik_elbow_ref_signs
        mask = 0
        for i in range(len(signs)):
            if ref is not None and i < len(ref) and signs[i] * ref[i] < 0:
                mask |= (1 << i)
        return int(mask), sins

    def _ik_elbow_flip_seed(self, q_ref, mask: int, poses_ref=None, geo=None) -> Optional[np.ndarray]:
        """解析构造“掩码 mask 指定的肘部翻转组合”的完整 IK 种子（R1/R2 角度 + 球副朝向解析 RotVec）。

        平面 2R 求交：A 为 R1 锚点、u 为 R1 轴；肘点 E 落在过 A 垂直 u 的平面圆 r1=|perp(E−A)| 上，
        C 为球心，|perp(C−E)| = r2。两圆（圆心距 d=|perp(C−A)|）交点即 2 个肘部解：
            x = (d² + r1² − r2²)/(2d), h = √(r1² − x²), E± = A + x·ê ± h·n̂, ê=v/d, n̂=u×ê
        选另一个交点 → Δq1 = ∠(perp(E−A) → perp(E'−A))（绕 u 有符号角），
        Δφ = ∠(perp(C−E) → perp(C−E'))，Δq2 = sgn(u2·u)·(Δφ − Δq1)。
        随后 l2 的位姿由“绕 u 转 Δφ 且肘点由 E 搬到 E'”确定，球副 q_S 由
        “l2 新位姿 ↔ 动平台目标位姿”反解（rot_log），使种子本身闭环（无约束 LM 2~3 步收敛）。
        返回 None 表示该组合几何上不存在（两圆不相交）。
        """
        model = self.model
        q = np.asarray(q_ref, dtype=float).copy()
        if poses_ref is None:
            poses_ref = model.forward(q)
        if geo is None:
            geo = self._ik_elbow_geom(q)
        T_pl = poses_ref[self.ee_id]
        cur_mask, _ = self._ik_elbow_mask_of(q)
        toggles = int(cur_mask) ^ int(mask)
        if toggles == 0:
            return q
        for i, lb in enumerate(self._ik_elbow_limbs):
            if not ((toggles >> i) & 1):
                continue
            g = geo[i]
            A, u, E, C = g["A"], g["u"], g["E"], g["C"]
            if abs(float(np.dot(g["u2"], u))) < IK_ELBOW_PARALLEL_DOT:
                return None
            r1, r2 = g["r1"], g["r2"]
            dAC = C - A
            v = dAC - float(np.dot(dAC, u)) * u
            d = float(np.linalg.norm(v))
            if d < 1e-12 or d > r1 + r2 - 1e-9 or d < abs(r1 - r2) + 1e-9:
                return None
            x = (d * d + r1 * r1 - r2 * r2) / (2.0 * d)
            h = math.sqrt(max(0.0, r1 * r1 - x * x))
            eh = v / d
            nh = np.cross(u, eh)
            c1 = x * eh + h * nh
            c2 = x * eh - h * nh
            cur = g["eA"]
            ec_p = c1 if float(np.linalg.norm(c1 - cur)) >= float(np.linalg.norm(c2 - cur)) else c2
            dq1 = math.atan2(float(np.dot(u, np.cross(cur, ec_p))), float(np.dot(cur, ec_p)))
            w_ref = g["eC"]
            w_new = v - ec_p  # 从新肘点到球心 C 的平面向量（v = perp(C−A)）
            dphi = math.atan2(float(np.dot(u, np.cross(w_ref, w_new))), float(np.dot(w_ref, w_new)))
            sgn_axis = 1.0 if float(np.dot(g["u2"], u)) >= 0.0 else -1.0
            sl1 = model.joint_slices[lb["j1"].id]
            sl2 = model.joint_slices[lb["j2"].id]
            sls = model.joint_slices[lb["js"].id]
            q[sl1.start] = float(q[sl1.start]) + dq1
            q[sl2.start] = float(q[sl2.start]) + sgn_axis * (dphi - dq1)
            # 新 l2 位姿：绕 u 方向转 Δφ，把肘点 E 搬到 E'（轴向偏移不变）
            Ec = A + ec_p + float(np.dot(E - A, u)) * u
            Rm = rot_axis_angle(u, dphi)
            T_l2 = g["T_l2"]
            T_l2_new = np.eye(4)
            T_l2_new[:3, :3] = Rm @ T_l2[:3, :3]
            T_l2_new[:3, 3] = Ec + Rm @ (T_l2[:3, 3] - E)
            js = lb["js"]
            if js.body0 == lb["l2"]:
                M = inv_T(T_l2_new @ js.T0) @ (T_pl @ js.T1)
            else:
                M = inv_T(inv_T(T_pl @ js.T1) @ T_l2_new @ js.T0)
            rl = rot_log(M[:3, :3])
            q[sls] = np.asarray(rl, dtype=float)[: sls.stop - sls.start]
        return q

    def _ik_snap_periodic(self, q):
        """把转动关节坐标取“最贴近限位区间”的 2π 周期代表值（q 与 q+2πk 是同一物理位形），
        并返回仍越限的明细 [{joint_id,name,side,value,bound,excess,unit,lower,upper,value_si}]（显示单位）。"""
        model = self._require_ready()
        q = np.asarray(q, dtype=float).copy()
        out: list[dict] = []
        for j in model.joints:
            if j.type not in ("revolute", "prismatic") or j.id not in model.joint_slices:
                continue
            i = model.joint_slices[j.id].start
            v = float(q[i])
            lo, hi = float(model.q_lower[i]), float(model.q_upper[i])
            is_rev = j.type == "revolute"
            cands = [v + 2.0 * math.pi * k for k in (-1, 0, 1)] if is_rev else [v]
            best_v, best_ex, best_key = v, 0.0, None
            for vk in cands:
                ex = 0.0
                if np.isfinite(lo) and vk < lo:
                    ex = lo - vk
                if np.isfinite(hi) and vk > hi:
                    ex = max(ex, vk - hi)
                key = (round(ex, 12), abs(vk - v))
                if best_key is None or key < best_key:
                    best_key, best_v, best_ex = key, vk, ex
            q[i] = best_v
            if best_ex > 1e-7:
                side = "upper" if (np.isfinite(hi) and best_v > hi) else "lower"
                scale = (180.0 / math.pi) if is_rev else 1000.0
                unit = "°" if is_rev else " mm"
                out.append({
                    "joint_id": j.id, "name": j.name, "side": side, "unit": unit,
                    "value": best_v * scale,
                    "bound": ((hi if side == "upper" else lo) * scale),
                    "excess": best_ex * scale,
                    "lower": (lo * scale if np.isfinite(lo) else None),
                    "upper": (hi * scale if np.isfinite(hi) else None),
                    "value_si": best_v,
                })
        return q, out

    def _ik_relax_limits_for(self, violations) -> list[dict]:
        """把越限关节的限位放宽到刚好覆盖当前根（并留 IK_ELBOW_RELAX_MARGIN_* 余量），
        原位更新机构关节对象与模型的 q_lower/q_upper 数组（不重建模型）。返回放宽明细。"""
        model = self._require_ready()
        out: list[dict] = []
        step = 0.5  # 显示单位取整步长
        for v in violations or []:
            jid = v.get("joint_id")
            j = model.joint_map.get(jid)
            if j is None or jid not in model.joint_slices:
                continue
            i = model.joint_slices[jid].start
            is_rev = j.type == "revolute"
            scale = (180.0 / math.pi) if is_rev else 1000.0
            margin = math.radians(IK_ELBOW_RELAX_MARGIN_DEG) if is_rev else IK_ELBOW_RELAX_MARGIN_MM * 1e-3
            vsi = float(v.get("value_si", float(v["value"]) / scale))
            if v.get("side") == "upper":
                hi_disp = math.ceil((vsi + margin) * scale / step - 1e-9) * step
                old = float(model.q_upper[i])
                new = max(old, hi_disp / scale) if np.isfinite(old) else hi_disp / scale
                j.upper = float(new)
                model.q_upper[i] = float(new)
                out.append({"joint_id": jid, "name": j.name, "side": "upper", "unit": v.get("unit"),
                            "old": (old * scale if np.isfinite(old) else None), "new": new * scale})
            else:
                lo_disp = math.floor((vsi - margin) * scale / step + 1e-9) * step
                old = float(model.q_lower[i])
                new = min(old, lo_disp / scale) if np.isfinite(old) else lo_disp / scale
                j.lower = float(new)
                model.q_lower[i] = float(new)
                out.append({"joint_id": jid, "name": j.name, "side": "lower", "unit": v.get("unit"),
                            "old": (old * scale if np.isfinite(old) else None), "new": new * scale})
            if isinstance(j.meta, dict):
                j.meta["edited"] = True
            elif hasattr(j, "meta"):
                j.meta = {"edited": True}
        return out

    @staticmethod
    def _ik_violations_text(violations) -> str:
        parts = []
        for v in violations or []:
            unit = v.get("unit", "")
            side = "上限" if v.get("side") == "upper" else "下限"
            parts.append(
                f"{v.get('name', v.get('joint_id', '关节'))} {float(v.get('value', 0.0)):.1f}{unit}"
                f"（{side} {float(v.get('bound', 0.0)):.1f}{unit}，超出 {float(v.get('excess', 0.0)):.1f}{unit}）"
            )
        return "；".join(parts)

    def _ik_elbow_tag(self, mask: int) -> str:
        if mask == 0:
            return "装配默认"
        nums = []
        for i, lb in enumerate(self._ik_elbow_limbs):
            if (mask >> i) & 1:
                nums.append(str(lb.get("limb_no", i + 1)))
        return "肘镜像 " + "·".join(nums)

    def _ik_elbow_enumerate(self, T=None, q_ref=None) -> list[dict]:
        """在当前位姿枚举全部 2^k 种肘部装配模式（槽位 = 掩码）。

        掩码 = 相对装配零位（参照符号）的肘部翻转位图。掩码 0 = 全不翻转（装配默认）。
        对每种掩码：解析翻转种子（R1/R2 角 + 球副解析 RotVec）→ 无约束 LM 精修（~3 步）→
        2π 周期归一 → 越限明细 _ik_snap_periodic。几何不存在（两圆不相交 / 求解失败 / 共线奇异）→ geom_ok=False。
        结果写入 self._ik_elbow_modes，并同步 self._ik_branch_roots（仅可行根）。
        """
        model = self._require_ready()
        q_ref = np.asarray(self.q if q_ref is None else q_ref, dtype=float).copy()
        poses_ref = model.forward(q_ref)
        T = poses_ref[self.ee_id].copy() if T is None else np.asarray(T, dtype=float).copy()
        cap = int(self._ik_branch_cap)
        cur_mask, _ = self._ik_elbow_mask_of(q_ref)
        geo_ref = self._ik_elbow_geom(q_ref)
        modes: list[dict] = []
        for mask in range(cap):
            rec = {"id": mask, "mask": mask, "q": None, "geom_ok": False, "feasible": False,
                   "violations": [], "reason": None}
            q_m = None
            if mask == cur_mask:
                q_m = q_ref.copy()
            else:
                seed = self._ik_elbow_flip_seed(q_ref, mask, poses_ref=poses_ref, geo=geo_ref)
                if seed is None:
                    rec["reason"] = "elbow_unreachable"
                else:
                    try:
                        r = model.solve_ik(seed, T, respect_limits=False, max_iter=IK_ELBOW_FLIP_MAX_ITER, interactive=True)
                        good = (r["status"] in ("ok", "ok_limit") or (
                            r["pos_error_m"] < 2e-4 and r["rot_error_rad"] < 2e-3
                            and r["closure_pos_max_m"] < 2e-5 and r["closure_rot_max_rad"] < 2e-4))
                        if good:
                            q_m = np.asarray(r["q"], dtype=float).copy()
                            rp = self._ik_polish_root(q_m, T, False)
                            if rp is not None:
                                q_m = np.asarray(rp["q"], dtype=float).copy()
                    except Exception:
                        q_m = None
                    if q_m is None:
                        rec["reason"] = "solve_failed"
                    else:
                        mm, sins = self._ik_elbow_mask_of(q_m)
                        if mm != int(mask):
                            rec["reason"] = "mode_mismatch"
                            q_m = None
                        elif float(np.min(np.abs(sins))) < IK_ELBOW_SING_EPS:
                            rec["reason"] = "singular"
                            q_m = None
            if q_m is not None:
                q_s, viol = self._ik_snap_periodic(q_m)
                poses = model.forward(q_s)
                ee = poses[self.ee_id]
                tp = float(np.linalg.norm(ee[:3, 3] - T[:3, 3]))
                tr = float(rotation_angle(T[:3, :3].T @ ee[:3, :3]))
                try:
                    ce = model.closure_errors(q_s, poses)
                    cp = float(ce["closure_pos_max_m"])
                    cr = float(ce["closure_rot_max_rad"])
                except Exception:
                    cp, cr = 1.0, 1.0
                if tp > 2e-4 or tr > 2e-3 or cp > 2e-5 or cr > 2e-4:
                    rec["reason"] = "residual"
                else:
                    rec["geom_ok"] = True
                    rec["q"] = np.asarray(q_s, dtype=float)
                    rec["violations"] = viol
                    rec["feasible"] = (len(viol) == 0)
            modes.append(rec)
        for rec in modes:
            rec["drivers"] = []
            rec["schematic"] = None
            if rec["geom_ok"]:
                try:
                    rec["drivers"] = self.driver_values_si(rec["q"])
                except Exception:
                    rec["drivers"] = []
                if rec["feasible"]:
                    # 示意图只给可行构型（超限位卡片按紧凑版渲染，不画 SVG，减小 lite 载荷）
                    try:
                        rec["schematic"] = self._ik_branch_schematic(rec["q"])
                    except Exception:
                        rec["schematic"] = None
        self._ik_elbow_modes = modes
        self._ik_branch_roots = [(np.asarray(m["q"], dtype=float).copy() if m["feasible"] else None) for m in modes]
        self._ik_branch_pose = T.copy()
        return modes

    def _ik_elbow_refresh(self, T, q_ref, mark_full: bool = True) -> dict:
        """肘部机构：在当前位姿重新枚举 2^k 种装配模式并保持当前/锁定槽位。"""
        model = self._require_ready()
        self._ik_elbow_enumerate(T, q_ref)
        cur_mask, _ = self._ik_elbow_mask_of(q_ref)
        locked = self.ik_branch_locked if (self.ik_branch_mode == "lock" and self.ik_branch_locked is not None) else None
        if locked is not None and int(locked) != int(cur_mask):
            # 当前位形已不在锁定掩码内（如 FK 手动拖动把肘部带到了另一装配模式）：解除锁定并如实显示当前模式
            self.ik_branch_mode = "auto"
            self.ik_branch_locked = None
            locked = None
        self._ik_current_branch = int(cur_mask)
        self._ik_branch_pose = np.asarray(T, dtype=float).copy()
        self._ik_branch_enumerated = True
        self._ik_branch_need_discovery = False
        if mark_full:
            self._ik_branch_full_done = True
        self._ik_branch_seq += 1
        return self.ik_branches_payload()

    def _ik_elbow_update_after_solve(self, target_T, q_main, main_res: Optional[dict] = None, hot: bool = False) -> dict:
        """肘部机构：一次 IK 收敛后的装配模式登记（热路径，不做其它模式的重枚举）。
        锁定模式 = 掩码；若根被抛到别的掩码（肘部越过共线奇异）→ blocked（merged）。
        hot=True（交互拖动）：polish 用快速代数（不够精自动回退完整精修）。"""
        model = self._require_ready()
        q_raw = np.asarray(q_main, dtype=float).copy()
        if main_res is not None and main_res.get("stalled"):
            main_struct = self._ik_result_struct(q_raw, target_T, iterations=int(main_res.get("iterations", 0)))
        else:
            main_struct = self._ik_polish_root(
                q_raw, target_T, True, max_iter=(IK_POLISH_FAST_ITERS if hot else IK_POLISH_FULL_ITERS)
            )
            if main_struct is None:
                main_struct = main_res if main_res is not None else self._ik_result_struct(q_raw, target_T)
        q_m = np.asarray(main_struct["q"], dtype=float).copy()
        q_s, _viol = self._ik_snap_periodic(q_m)
        mask, sins = self._ik_elbow_mask_of(q_s)
        ambig = bool(np.any(np.abs(sins) < IK_ELBOW_SING_EPS))
        locked = self.ik_branch_locked if (self.ik_branch_mode == "lock" and self.ik_branch_locked is not None) else None
        if locked is not None and (int(mask) != int(locked) or ambig):
            return {"accepted_q": q_s, "accepted_res": main_struct, "swapped": False,
                    "merged": ambig, "blocked": True, "blocked_reason": "merged" if ambig else "left"}
        self._ik_current_branch = int(mask)
        cap = int(self._ik_branch_cap)
        roots = list(self._ik_branch_roots) if self._ik_branch_roots else []
        roots = (roots + [None] * cap)[:cap]
        roots[int(mask)] = q_s.copy()
        self._ik_branch_roots = roots
        if self._ik_elbow_modes is not None and 0 <= int(mask) < len(self._ik_elbow_modes):
            rec = self._ik_elbow_modes[int(mask)]
            if rec.get("geom_ok"):
                rec["q"] = q_s.copy()
                try:
                    rec["drivers"] = self.driver_values_si(q_s)
                except Exception:
                    pass
        # 位姿已变化：其它模式的枚举结果作废，交给下一次 refresh_ik_branches（拖动间隙/松手后的自动刷新）重算
        self._ik_branch_pose = None
        self._ik_branch_enumerated = False
        self._ik_branch_need_discovery = True
        self._ik_branch_seq += 1
        return {"accepted_q": q_s, "accepted_res": main_struct, "swapped": False, "merged": False, "blocked": False}

    def _ik_branch_reset(self) -> None:
        """以当前 q 重建装配构型登记表：构型 1 = 当前位形（模型重建时即装配零位），其余待枚举。

        肘部 2R+S 机构：识别肘部支链 → 槽位数 2^k（槽位 i = 肘部翻转掩码 i），掩码 0 = 装配零位的肘部朝向。"""
        model = self._require_ready()
        q_cur = np.asarray(self.q, dtype=float).copy()
        try:
            home = model.project_closure(np.zeros(model.nq), max_iter=40)["q"]
        except Exception:
            home = np.zeros(model.nq, dtype=float)
        self._ik_home_q = np.asarray(home, dtype=float).copy()
        poses = model.forward(q_cur)
        self._ik_branch_pose = poses[self.ee_id].copy()
        n_ctrl = len(getattr(self, "_dof_base_controls", None) or [])
        # 纯串联机构 nq == 驱动通道数 → 逆解唯一；存在被动关节的闭环机构才可能多解
        self._ik_branch_multi = bool(model.nq > max(n_ctrl, 1))
        self._ik_elbow_limbs = []
        self._ik_elbow_ref_signs = None
        self._ik_elbow_modes = None
        try:
            self._ik_elbow_limbs = self._ik_elbow_detect()
            if self._ik_elbow_limbs:
                self._ik_elbow_ref_signs = self._ik_elbow_signs(home)[0]
        except Exception:
            self._ik_elbow_limbs = []
            self._ik_elbow_ref_signs = None
        if self._ik_is_elbow():
            self._ik_branch_multi = True
            self._ik_branch_cap = int(2 ** len(self._ik_elbow_limbs))
            try:
                cur_mask, _ = self._ik_elbow_mask_of(q_cur)
            except Exception:
                cur_mask = 0
            self._ik_current_branch = int(cur_mask)
        else:
            self._ik_branch_cap = IK_BRANCH_COUNT
            self._ik_current_branch = 0
        self._ik_branch_roots = [None] * int(self._ik_branch_cap)
        self._ik_branch_roots[int(self._ik_current_branch)] = q_cur
        self._ik_branch_enumerated = False
        self._ik_branch_need_discovery = False
        self.ik_branch_mode = "auto"
        self.ik_branch_locked = None
        self._ik_branch_seq = int(getattr(self, "_ik_branch_seq", 0)) + 1

    def _ik_random_seed(self, rng: np.random.Generator) -> np.ndarray:
        """在关节限位内确定性随机采样一个 IK 种子。"""
        model = self.model
        q = np.zeros(model.nq, dtype=float)
        for j in model.joints:
            if j.type == "fixed" or j.id not in model.joint_slices:
                continue
            sl = model.joint_slices[j.id]
            if j.type == "revolute":
                i = sl.start
                lo, hi = float(model.q_lower[i]), float(model.q_upper[i])
                a = max(lo, -2.8) if np.isfinite(lo) else -2.8
                b = min(hi, 2.8) if np.isfinite(hi) else 2.8
                if not (b > a):
                    a, b = -1.0, 1.0
                q[i] = rng.uniform(a, b)
            elif j.type == "prismatic":
                i = sl.start
                lo, hi = float(model.q_lower[i]), float(model.q_upper[i])
                if np.isfinite(lo) and np.isfinite(hi) and hi > lo:
                    q[i] = rng.uniform(lo, hi)
                else:
                    q[i] = rng.uniform(-0.05, 0.05)
            elif j.type == "spherical":
                q[sl] = rng.uniform(-2.2, 2.2, size=3)
        return q

    def _ik_discover_roots(self, target_T, seeds=None, max_roots: int = IK_BRANCH_COUNT, seed_budget: int = 24, time_budget: float = 0.6, max_iter: int = 60) -> list[np.ndarray]:
        """枚举目标位姿下的全部（最多 max_roots 个）IK 根：先试给定种子/装配零位，再用确定性随机种子补足。"""
        model = self._require_ready()
        roots: list[np.ndarray] = []

        def _try(seed) -> None:
            if seed is None:
                return
            try:
                r = model.solve_ik(np.asarray(seed, float), target_T, respect_limits=True, max_iter=max_iter, interactive=True)
            except Exception:
                return
            if r["status"] not in ("ok", "ok_limit"):
                return
            q = np.asarray(r["q"], dtype=float)
            if any(self._ik_roots_same(q, qb) for qb in roots):
                return
            # 用严格容差精修后再去重（已停在数值地板的根精度已到极限，无需再精修）
            if r.get("stalled"):
                qn = q
            else:
                rp = self._ik_polish_root(q, target_T, True)
                qn = np.asarray(rp["q"], dtype=float) if rp is not None else q
            if any(self._ik_roots_same(qn, qb) for qb in roots):
                return
            roots.append(qn.copy())

        for s in (seeds or []):
            _try(s)
            if len(roots) >= max_roots:
                return roots
        if self._ik_home_q is not None:
            _try(self._ik_home_q)
            if len(roots) >= max_roots:
                return roots
        rng = np.random.default_rng(20261219)
        t0 = time.perf_counter()
        for _ in range(int(seed_budget)):
            if time.perf_counter() - t0 > time_budget:
                break
            _try(self._ik_random_seed(rng))
            if len(roots) >= max_roots:
                break
        return roots

    def _ik_polish_root(self, q_root, target_T, respect_limits: bool = True, max_iter: int = IK_POLISH_FULL_ITERS):
        """把根精修到严格容差（取 status ok/ok_limit 的结果）。

        max_iter < IK_POLISH_FULL_ITERS 视为热路径快速尝试：迭代上限小（默认 3 次），
        若残差未达 IK_POLISH_FAST_TOL（例如接近奇异/大跨步）则自动回退完整 30 次代数，
        保证根精度与原来完全等价。"""
        model = self._require_ready()
        try:
            r = model.solve_ik(np.asarray(q_root, float), target_T, respect_limits=respect_limits, max_iter=max_iter, interactive=False)
            if max_iter < IK_POLISH_FULL_ITERS and r["status"] in ("ok", "ok_limit"):
                cp_t, cr_t, tp_t, tr_t = IK_POLISH_FAST_TOL
                good = (
                    r["closure_pos_max_m"] <= cp_t
                    and r["closure_rot_max_rad"] <= cr_t
                    and r["pos_error_m"] <= tp_t
                    and r["rot_error_rad"] <= tr_t
                )
                if not good:
                    r = model.solve_ik(
                        np.asarray(q_root, float), target_T, respect_limits=respect_limits,
                        max_iter=IK_POLISH_FULL_ITERS, interactive=False,
                    )
        except Exception:
            return None
        if r["status"] in ("ok", "ok_limit"):
            return r
        return None

    def _ik_result_struct(self, q, target_T, iterations: int = 0) -> dict:
        """由给定位形 q 直接组装与 KinematicModel.solve_ik 同构的结果（不重新优化）。"""
        model = self._require_ready()
        q = np.asarray(q, dtype=float).copy()
        target_T = np.asarray(target_T, dtype=float)
        poses = model.forward(q)
        ee = poses[self.ee_id]
        ce = model.closure_errors(q, poses)
        cp = float(ce["closure_pos_max_m"])
        cr = float(ce["closure_rot_max_rad"])
        tp = float(np.linalg.norm(ee[:3, 3] - target_T[:3, 3]))
        tr = float(rotation_angle(target_T[:3, :3].T @ ee[:3, :3]))
        hits = model.limit_hits(q)
        if tp > 2e-4 or tr > 2e-3:
            status = "limit_blocked" if hits else ("closure_failed" if (cp > 2e-5 or cr > 2e-4) else "unreachable")
        elif cp > 2e-5 or cr > 2e-4:
            status = "closure_failed"
        else:
            status = "ok_limit" if hits else "ok"
        converged = bool(tp <= 8e-7 and tr <= 5e-6 and cp <= 2e-7 and cr <= 2e-6)
        return {
            "status": status,
            "converged": converged,
            "iterations": int(iterations),
            "q": q,
            "body_poses": poses,
            "joint_frames": model.joint_frames(q, poses),
            "ee_pose": ee,
            "target_pose": target_T,
            "pos_error_m": tp,
            "rot_error_rad": tr,
            "closure": ce.get("closure_joints", []),
            "closure_pos_max_m": cp,
            "closure_rot_max_rad": cr,
            "limits_hit": hits,
        }

    def _ik_assign_roots(self, prev: list, roots_u: list[np.ndarray], q_main: np.ndarray):
        """把去重后的根指派到构型编号：按与上一姿态各支路根的关节空间距离保持连续性。"""
        cap = int(getattr(self, "_ik_branch_cap", IK_BRANCH_COUNT) or IK_BRANCH_COUNT)
        new_roots: list[Optional[np.ndarray]] = [None] * cap
        used: set[int] = set()
        for j in range(cap):
            if j >= len(prev) or prev[j] is None:
                continue
            best_i, best_d = None, float("inf")
            for i, q in enumerate(roots_u):
                if i in used:
                    continue
                d = self._ik_root_dist(q, prev[j])
                if d < best_d:
                    best_d, best_i = d, i
            if best_i is not None:
                new_roots[j] = np.asarray(roots_u[best_i], dtype=float).copy()
                used.add(best_i)
        for i, q in enumerate(roots_u):
            if i in used:
                continue
            for j in range(cap):
                if new_roots[j] is None:
                    new_roots[j] = np.asarray(q, dtype=float).copy()
                    used.add(i)
                    break
        id_main = None
        for j in range(cap):
            if new_roots[j] is not None and self._ik_roots_same(new_roots[j], q_main):
                id_main = j
                break
        return new_roots, id_main

    def _ik_branch_update_after_solve(self, target_T, q_main, seed_is_current: bool = True, max_iter: int = 60, main_res: Optional[dict] = None, hot: bool = False) -> dict:
        """主解 q_main 收敛后更新装配构型登记表，并按锁定构型给出最终接受的根。

        做法：先把主解精修到严格容差；再把上一姿态每一支路的根向新目标位姿做一次延拓
        （continuation，并精修）——既可稳定得到同一末端位姿下的两组解，也能识别
        “主解跳支路”与“两支路合并（奇异/边界）”。
        hot=True（交互拖动）：各级 polish 用快速代数（3 次迭代 + 精度不足自动回退完整精修）。
        返回 dict: {"accepted_q", "accepted_res", "swapped", "merged", "blocked", "blocked_reason"}；
        blocked=True 表示锁定构型无法继续留在该支路（两构型合并或锁定根越限/丢失），登记表不提交。
        """
        if self._ik_is_elbow():
            # 肘部 2R+S 机构：槽位 = 肘部翻转掩码（2^k），按掩码符号不变量直接登记，不做 N 路延拓
            return self._ik_elbow_update_after_solve(target_T, q_main, main_res=main_res, hot=hot)
        model = self._require_ready()
        cap = int(getattr(self, "_ik_branch_cap", IK_BRANCH_COUNT) or IK_BRANCH_COUNT)
        prev = list(self._ik_branch_roots)
        while len(prev) < cap:
            prev.append(None)
        prev_cur = int(self._ik_current_branch) if 0 <= int(self._ik_current_branch) < cap else 0
        q_raw = np.asarray(q_main, dtype=float).copy()
        polish_iters = IK_POLISH_FAST_ITERS if hot else IK_POLISH_FULL_ITERS

        def _settle(r, seed=None):
            """把一次求解结果落到严格根：已停在数值地板（stalled，LM 代价不再是噪声级别的改善）的结果
            精度与再跑一遍严格精修完全等价，直接采用；其余（含交互模式 merit≤45 提前收工的）
            仍做严格精修，保证近奇异/近邻支路下根判定所需的精度。"""
            base = r if r is not None else None
            if base is not None and base.get("stalled"):
                q = np.asarray(base["q"], dtype=float).copy()
                return self._ik_result_struct(q, target_T, iterations=int(base.get("iterations", 0)))
            if seed is None:
                return self._ik_polish_root(q_raw, target_T, True, max_iter=polish_iters)
            rp = self._ik_polish_root(base["q"], target_T, True, max_iter=polish_iters)
            return rp if rp is not None else base

        # 0) 主解落到严格根（交互式求解容差放宽，支路判定需要准确根）
        main_struct = _settle(main_res, seed=None)
        if main_struct is not None:
            q_main = np.asarray(main_struct["q"], dtype=float).copy()
        else:
            q_main = q_raw
        # 1) 从上一姿态每一支路根延拓到目标位姿并落到严格根
        cont: list[Optional[np.ndarray]] = [None] * cap
        cont_res: list[Optional[dict]] = [None] * cap
        for j in range(cap):
            seed = prev[j]
            if seed is None:
                continue
            if j == prev_cur and seed_is_current and main_struct is not None:
                # 当前支路从当前 q 出发的主解精修结果即为该支路延拓根
                rp = main_struct
            else:
                try:
                    r = model.solve_ik(np.asarray(seed, float), target_T, respect_limits=True, max_iter=max_iter, interactive=True)
                except Exception:
                    r = None
                if r is None or r["status"] not in ("ok", "ok_limit"):
                    continue
                rp = _settle(r, seed="cont")
            cont_res[j] = rp
            cont[j] = np.asarray(rp["q"], dtype=float).copy()
        other_prev = (1 - prev_cur) if cap == 2 else None
        # 2) 合并检测：上一姿态当前支路根与另一支路根的延拓结果都等于主解 → 两支路在奇异位形合并
        same_other = bool(
            other_prev is not None and prev[other_prev] is not None and cont[other_prev] is not None
            and self._ik_roots_same(cont[other_prev], q_main)
        )
        same_cur = bool(cont[prev_cur] is not None and self._ik_roots_same(cont[prev_cur], q_main))
        merged = bool(same_other and (cont[prev_cur] is None or same_cur))
        locked = self.ik_branch_locked if (self.ik_branch_mode == "lock" and self.ik_branch_locked is not None) else None
        new_roots: list[Optional[np.ndarray]] = [None] * cap
        swapped = False
        accepted_struct: Optional[dict] = None
        if locked is not None:
            q_lock = cont[locked] if (0 <= locked < cap) else None
            lock_res = cont_res[locked] if (0 <= locked < cap) else None
            if q_lock is None:
                if prev[locked] is None:
                    # 登记表不完整：直接接受主解
                    new_roots[prev_cur] = q_main.copy()
                    id_commit = prev_cur
                    accepted_q = q_main
                    accepted_struct = main_struct
                else:
                    return {"accepted_q": q_main, "accepted_res": main_struct, "swapped": False, "merged": False, "blocked": True, "blocked_reason": "lost"}
            else:
                q_lock = np.asarray(q_lock, dtype=float).copy()
                if merged and self._ik_roots_same(q_lock, q_main):
                    return {"accepted_q": q_main, "accepted_res": main_struct, "swapped": False, "merged": True, "blocked": True, "blocked_reason": "merged"}
                swapped = not self._ik_roots_same(q_lock, q_main)
                accepted_q = q_main if not swapped else q_lock
                accepted_struct = main_struct if not swapped else lock_res
                id_commit = locked
                new_roots[locked] = q_lock
                other = (1 - locked) if cap == 2 else None
                if other is not None:
                    # 主解若已跳到另一支路，则另一支路的根就是主解 q_main；否则取另一支路的延拓根
                    cand = q_main if swapped else cont[other]
                    if cand is not None and not self._ik_roots_same(cand, q_lock):
                        new_roots[other] = np.asarray(cand, dtype=float).copy()
        else:
            roots_u: list[np.ndarray] = [q_main]
            for j in range(cap):
                c = cont[j]
                if c is None:
                    continue
                if any(self._ik_roots_same(c, qb) for qb in roots_u):
                    continue
                roots_u.append(c)
            new_roots, id_main = self._ik_assign_roots(prev, roots_u, q_main)
            if id_main is None:
                id_main = prev_cur
                new_roots[prev_cur] = q_main.copy()
            id_commit = int(id_main)
            accepted_q = q_main
            accepted_struct = main_struct
        id_commit = int(id_commit)
        if not (0 <= id_commit < cap):
            id_commit = 0
        self._ik_branch_roots = new_roots
        self._ik_current_branch = id_commit
        self._ik_branch_pose = model.forward(accepted_q)[self.ee_id].copy()
        if cap == 2:
            other = 1 - id_commit
            self._ik_branch_enumerated = bool(new_roots[other] is not None) or (not self._ik_branch_multi)
            self._ik_branch_need_discovery = bool(new_roots[other] is None and self._ik_branch_multi and not merged)
        self._ik_branch_seq += 1
        return {
            "accepted_q": np.asarray(accepted_q, dtype=float).copy(),
            "accepted_res": accepted_struct,
            "swapped": swapped,
            "merged": bool(merged),
            "blocked": False,
        }

    def _ik_try_discover_other(self, seed_budget: int = 8, time_budget: float = 0.25) -> bool:
        """补枚举缺失构型根。
        - 肘部 2R+S 机构：直接解析枚举 2^k 种装配模式（毫秒级），返回是否存在其它可行模式；
        - 其它多解机构：用少量确定性随机种子补枚举一次（失败也标记已尝试，避免重复耗时）。"""
        if self._ik_is_elbow():
            q_cur = np.asarray(self.q, dtype=float)
            if self._ik_elbow_modes is None or (not self._ik_branch_enumerated) or self._ik_branch_pose is None:
                T = self.model.forward(q_cur)[self.ee_id].copy()
                self._ik_elbow_enumerate(T, q_cur)
                self._ik_branch_enumerated = True
                self._ik_branch_need_discovery = False
                self._ik_branch_seq += 1
            cur = int(self._ik_current_branch)
            return any(m["feasible"] and m["mask"] != cur for m in (self._ik_elbow_modes or []))
        cap = int(getattr(self, "_ik_branch_cap", IK_BRANCH_COUNT) or IK_BRANCH_COUNT)
        if not self._ik_branch_multi or self._ik_branch_pose is None:
            return False
        roots = list(self._ik_branch_roots)
        while len(roots) < cap:
            roots.append(None)
        cur = int(self._ik_current_branch) if 0 <= int(self._ik_current_branch) < cap else 0
        other = 1 - cur
        if roots[other] is not None or roots[cur] is None:
            return False
        seeds = [roots[cur]]
        if self._ik_home_q is not None:
            seeds.append(self._ik_home_q)
        found = self._ik_discover_roots(
            np.asarray(self._ik_branch_pose, float), seeds=seeds, max_roots=cap,
            seed_budget=seed_budget, time_budget=time_budget, max_iter=60,
        )
        ok = False
        for q in found:
            if not self._ik_roots_same(q, roots[cur]):
                roots[other] = np.asarray(q, dtype=float).copy()
                self._ik_branch_roots = roots
                ok = True
                break
        self._ik_branch_enumerated = True
        self._ik_branch_need_discovery = False
        self._ik_branch_seq += 1
        return ok

    def refresh_ik_branches(self, seed_budget: int = 24, time_budget: float = 0.8, fast: bool = False) -> dict:
        """在当前动平台位姿重新枚举全部 IK 根，保持当前构型编号与锁定状态。

        肘部 2R+S 机构：解析枚举 2^k 种肘部装配模式（_ik_elbow_enumerate），一次全给；
        fast=True：拖动过程中的自动刷新使用——只做廉价种子延拓（当前 q / 上次各支路根 / 装配零位），
        不跑随机种子勘探，毫秒级返回；手动「重新枚举」走默认完整预算（可发现远离当前位形的另一支路）。
        位姿未变化且两支路根均已登记时直接复用缓存结果，不重复求解。
        """
        model = self._require_ready()
        q_cur = np.asarray(self.q, dtype=float).copy()
        T = model.forward(q_cur)[self.ee_id].copy()
        if self._ik_is_elbow():
            # 一致性护栏：若当前位形已不在锁定掩码内（外部把 q 带到了别的装配模式）→ 解除锁定
            locked0 = self.ik_branch_locked if (self.ik_branch_mode == "lock" and self.ik_branch_locked is not None) else None
            if locked0 is not None:
                try:
                    m_act = int(self._ik_elbow_mask_of(q_cur)[0])
                except Exception:
                    m_act = None
                if m_act is not None and m_act != int(locked0):
                    self.ik_branch_mode = "auto"
                    self.ik_branch_locked = None
            if (self._ik_branch_enumerated and self._ik_elbow_modes is not None
                    and self._ik_branch_pose is not None
                    and float(np.max(np.abs(T - self._ik_branch_pose))) < 1e-9):
                return self.ik_branches_payload()
            return self._ik_elbow_refresh(T, q_cur, mark_full=True)
        cap = int(getattr(self, "_ik_branch_cap", IK_BRANCH_COUNT) or IK_BRANCH_COUNT)
        if (self._ik_branch_enumerated and self._ik_branch_pose is not None
                and len(self._ik_branch_roots) >= cap
                and all(r is not None for r in self._ik_branch_roots)
                and float(np.max(np.abs(T - self._ik_branch_pose))) < 1e-9):
            return self.ik_branches_payload()
        prev = list(self._ik_branch_roots)
        while len(prev) < cap:
            prev.append(None)
        seeds = [q_cur] + [q for q in prev if q is not None]
        if self._ik_home_q is not None:
            seeds.append(self._ik_home_q)
        # fast 只是"拖动后的增量刷新"：会话首次枚举仍走完整预算，避免首次就漏掉远离当前位形的另一支路
        use_fast = bool(fast and self._ik_branch_full_done)
        roots_u = self._ik_discover_roots(
            T, seeds=seeds, max_roots=cap,
            seed_budget=(0 if use_fast else seed_budget),
            time_budget=(0.0 if use_fast else time_budget), max_iter=60,
        )
        if not use_fast:
            self._ik_branch_full_done = True
        if not roots_u:
            roots_u = [q_cur]
        new_roots, id_main = self._ik_assign_roots(prev, roots_u, q_cur)
        if id_main is None:
            id_main = int(self._ik_current_branch) if 0 <= int(self._ik_current_branch) < cap else 0
            new_roots[id_main] = q_cur.copy()
        locked = self.ik_branch_locked if (self.ik_branch_mode == "lock" and self.ik_branch_locked is not None) else None
        if locked is not None and 0 <= locked < cap and int(id_main) != locked:
            # 锁定状态下当前 q 必属锁定构型：把当前根交换到锁定槽，保证编号与锁定状态一致
            q_root = new_roots[id_main]
            new_roots[id_main] = new_roots[locked]
            new_roots[locked] = q_root
            id_main = locked
        self._ik_branch_roots = new_roots
        self._ik_current_branch = int(id_main)
        self._ik_branch_pose = T
        self._ik_branch_enumerated = True
        self._ik_branch_need_discovery = False
        self._ik_branch_seq += 1
        return self.ik_branches_payload()

    def set_ik_branch(self, branch_id: Optional[int], lock: bool = True, relax_limits: bool = False) -> dict:
        """切换 / 锁定 IK 装配构型。

        branch_id=None → 解除锁定（自动跟随当前位形连续求解）；
        branch_id=0/1（肘部机构 0..2^k-1）→ 保持当前动平台位姿不变，取该构型的 IK 根并锁定；
        relax_limits=True：目标构型几何存在但超出关节限位时，先把越限关节的限位放宽到刚好覆盖该根再切换。
        """
        model = self._require_ready()
        if branch_id is None:
            self.ik_branch_mode = "auto"
            self.ik_branch_locked = None
            self._ik_branch_seq += 1
            return self.ik_branches_payload()
        try:
            bid = int(branch_id)
        except Exception:
            raise ValueError(f"无效的构型编号: {branch_id}")
        cap = int(getattr(self, "_ik_branch_cap", IK_BRANCH_COUNT) or IK_BRANCH_COUNT)
        if bid < 0 or bid >= cap:
            raise ValueError(f"构型编号超出范围: {branch_id}（共 {cap} 种）")
        if self._ik_is_elbow():
            return self._set_ik_branch_elbow(bid, lock=lock, relax_limits=relax_limits)
        # 先在当前位姿重新枚举/校验各构型根（保持当前构型编号）
        self.refresh_ik_branches()
        roots = list(self._ik_branch_roots)
        q_target = roots[bid] if bid < len(roots) else None
        if q_target is None:
            raise ValueError(f"构型 {bid + 1} 在当前位姿不可达（超出关节限位，或与另一构型在奇异位形合并）")
        prev_cur = int(self._ik_current_branch)
        q_t = np.asarray(q_target, dtype=float).copy()
        T_ref = model.forward(q_t)[self.ee_id].copy()
        changed = not self._ik_roots_same(q_t, self.q)
        self.q = q_t
        self._ik_current_branch = bid
        self._ik_branch_pose = T_ref.copy()
        self.ik_branch_mode = "lock" if lock else "auto"
        self.ik_branch_locked = bid if lock else None
        self.target_T = T_ref.copy()
        self.target_desc = (
            f"装配构型 {bid + 1} 切换（末端位姿保持不变）" if changed else (self.target_desc or f"锁定装配构型 {bid + 1}")
        )
        self.last_fk = None
        self.last_trend = None
        res = self._ik_polish_root(q_t, T_ref, True)
        if res is None:
            res = self._ik_result_struct(q_t, T_ref, iterations=0)
        msg = (
            f"已从构型 {prev_cur + 1} 切换到构型 {bid + 1} 并锁定：动平台位姿保持不变，肘部装配支路已翻转（驱动值见下方）；"
            "拖动自由度滑块时 IK 将保持在该支路。"
            if changed
            else f"已锁定装配构型 {bid + 1}：拖动自由度滑块时 IK 将保持在该支路，不会跨奇异跳到另一构型。"
        )
        self._ik_branch_seq += 1
        return self._finalize_ik_result(res, T_ref, self.target_desc, message_override=msg)

    def _set_ik_branch_elbow(self, bid: int, lock: bool = True, relax_limits: bool = False) -> dict:
        """肘部 2R+S 机构：切换到掩码 bid 指定的装配模式并（默认）锁定。

        - 几何不存在（肘部两圆不相交 / 共线奇异 / 求解失败）→ ValueError（带原因）；
        - 几何存在但超出关节限位：relax_limits=False → ValueError（带越限明细）；True → 先把越限关节
          限位放宽（_ik_relax_limits_for）→ 重新枚举确认可行 → 切换；
        - 动平台目标位姿保持不变，只把驱动/被动关节搬到该模式的 IK 根。
        """
        model = self._require_ready()
        self.refresh_ik_branches()
        modes = self._ik_elbow_modes or []
        rec = modes[bid] if 0 <= bid < len(modes) else None
        if rec is None or not rec.get("geom_ok"):
            reason = (rec or {}).get("reason")
            why = {
                "elbow_unreachable": "肘部几何无解（球心超出 2R 平面两圆交点范围）",
                "singular": "肘部共线奇异（两解在此位姿合并）",
                "solve_failed": "IK 未收敛",
                "mode_mismatch": "根落在其它装配模式",
                "residual": "闭环/位姿残差超限",
            }.get(reason, "当前位姿不可达")
            raise ValueError(f"构型 {bid + 1} 在当前位姿不存在：{why}")
        relaxed: list[dict] = []
        if not rec.get("feasible"):
            viol = rec.get("violations") or []
            if not relax_limits:
                raise ValueError(
                    f"构型 {bid + 1}（{self._ik_elbow_tag(bid)}）超出关节限位：{self._ik_violations_text(viol)}；"
                    "可携带 relax_limits=true 放宽限位后切换"
                )
            relaxed = self._ik_relax_limits_for(viol)
            T_now = model.forward(self.q)[self.ee_id].copy()
            self._ik_elbow_enumerate(T_now, self.q)
            modes = self._ik_elbow_modes or []
            rec = modes[bid] if 0 <= bid < len(modes) else None
            if rec is None or not rec.get("geom_ok") or not rec.get("feasible"):
                raise ValueError(
                    f"构型 {bid + 1} 放宽限位后仍不可行：{self._ik_violations_text((rec or {}).get('violations'))}"
                )
        q_t = np.asarray(rec["q"], dtype=float).copy()
        T_ref = model.forward(q_t)[self.ee_id].copy()
        prev_cur = int(self._ik_current_branch)
        changed = not self._ik_roots_same(q_t, self.q)
        self.q = q_t
        self._ik_current_branch = bid
        self._ik_branch_pose = T_ref.copy()
        self.ik_branch_mode = "lock" if lock else "auto"
        self.ik_branch_locked = bid if lock else None
        self.target_T = T_ref.copy()
        self.target_desc = (
            f"装配构型 {bid + 1} 切换（末端位姿保持不变）" if changed else (self.target_desc or f"锁定装配构型 {bid + 1}")
        )
        self.last_fk = None
        self.last_trend = None
        res = self._ik_polish_root(q_t, T_ref, True)
        if res is None:
            res = self._ik_result_struct(q_t, T_ref, iterations=0)
        tag = self._ik_elbow_tag(bid)
        relax_txt = ""
        if relaxed:
            parts = []
            for r in relaxed:
                u = r.get("unit") or ""
                if r.get("side") == "upper":
                    old_txt = f"{float(r['old']):.1f}{u}" if r.get("old") is not None else "∞"
                    parts.append(f"{r.get('name')} 上限 {old_txt} → {float(r['new']):.1f}{u}")
                else:
                    old_txt = f"{float(r['old']):.1f}{u}" if r.get("old") is not None else "−∞"
                    parts.append(f"{r.get('name')} 下限 {old_txt} → {float(r['new']):.1f}{u}")
            relax_txt = "；已放宽关节限位：" + "，".join(parts) + "（可在②运动副限位中改回）"
        if changed:
            msg = (f"已从构型 {prev_cur + 1} 切换到构型 {bid + 1}（{tag}）并锁定：动平台位姿保持不变，"
                   f"肘部装配模式已翻转（驱动值见下方）{relax_txt}；拖动自由度滑块时 IK 将保持在该模式。")
        else:
            msg = (f"已锁定构型 {bid + 1}（{tag}）：拖动自由度滑块时 IK 将保持在该模式，"
                   f"不会跨奇异跳到其它模式{relax_txt}。")
        self._ik_branch_seq += 1
        return self._finalize_ik_result(res, T_ref, self.target_desc, message_override=msg)

    def _ik_branch_schematic(self, q) -> Optional[dict]:
        """机构在当前构型下的关节铰点/连杆/末端二维示意（用于前端装配构型卡片）。"""
        model = self._require_ready()
        q = np.asarray(q, dtype=float).reshape(-1)
        poses = model.forward(q)
        joints_s: list[dict] = []
        idx_of: dict[str, int] = {}
        for j in model.joints:
            if j.id not in model.joint_slices:
                continue
            p = None
            if j.body0 in poses:
                p = (poses[j.body0] @ j.T0)[:3, 3]
            elif j.body1 in poses:
                p = (poses[j.body1] @ j.T1)[:3, 3]
            if p is None:
                continue
            idx_of[j.id] = len(joints_s)
            joints_s.append({
                "id": j.id, "name": j.name, "type": j.type,
                "driver": bool(j.id in self.drivers), "p": np.asarray(p, dtype=float),
            })
        if not joints_s:
            return None
        ee_p = poses[self.ee_id][:3, 3]
        link_defs: list[dict] = []
        for bid in model.active_bodies:
            att = sorted({idx_of[j.id] for j in model.joints if j.id in idx_of and (j.body0 == bid or j.body1 == bid)})
            if len(att) == 2:
                link_defs.append({"idx": [att[0], att[1]], "base": bool(bid == self.base_id), "poly": False})
            elif len(att) >= 3:
                link_defs.append({"idx": att, "base": bool(bid == self.base_id), "poly": True})
        pts = np.array([e["p"] for e in joints_s] + [ee_p], dtype=float) * 1000.0
        ext = pts.max(axis=0) - pts.min(axis=0)
        plane = "XY"
        if ext[2] <= 0.15 * max(ext[0], ext[1], 1e-9):
            uv = pts[:, [0, 1]]
        elif ext[1] <= 0.15 * max(ext[0], ext[2], 1e-9):
            plane = "XZ"
            uv = pts[:, [0, 2]]
        elif ext[0] <= 0.15 * max(ext[1], ext[2], 1e-9):
            plane = "YZ"
            uv = pts[:, [1, 2]]
        else:
            plane = "PCA"
            c = pts.mean(axis=0)
            try:
                _, _, vt = np.linalg.svd(pts - c, full_matrices=False)
                uv = (pts - c) @ vt[:2].T
            except Exception:
                plane = "XY"
                uv = pts[:, [0, 1]]
        out_j = []
        for i, e in enumerate(joints_s):
            out_j.append({
                "id": e["id"], "name": e["name"], "type": e["type"], "driver": e["driver"],
                "x": round(float(uv[i, 0]), 4), "y": round(float(uv[i, 1]), 4),
            })
        return {
            "plane": plane,
            "joints": out_j,
            "links": link_defs,
            "ee": {"x": round(float(uv[-1, 0]), 4), "y": round(float(uv[-1, 1]), 4)},
        }

    def ik_branches_payload(self) -> dict:
        """IK 装配构型载荷：当前位姿下各构型是否可达、当前/锁定状态、驱动值与机构示意。"""
        if self.stage != "ready" or self.model is None or self.q is None:
            return {
                "supported": False, "multi_possible": False, "count": 0, "mode": "auto", "locked": None,
                "active": 0, "enumerated": False, "pending": False, "seq": 0, "pose": None, "items": [],
            }
        if self._ik_is_elbow():
            return self._ik_branches_payload_elbow()
        cap = int(getattr(self, "_ik_branch_cap", IK_BRANCH_COUNT) or IK_BRANCH_COUNT)
        roots = list(self._ik_branch_roots)
        while len(roots) < cap:
            roots.append(None)
        cur = int(self._ik_current_branch) if 0 <= int(self._ik_current_branch) < cap else 0
        locked_id = self.ik_branch_locked if (self.ik_branch_mode == "lock" and self.ik_branch_locked is not None) else None
        items = []
        for i in range(cap):
            q = roots[i]
            it = {
                "id": i,
                "label": f"构型 {i + 1}",
                "tag": "装配默认" if i == 0 else "镜像支路",
                "reachable": q is not None,
                "limited": False,
                "geometry_ok": q is not None,
                "limit_violations": [],
                "reason": None,
                "active": bool(i == cur and q is not None),
                "locked": bool(locked_id == i and q is not None),
                "q": None, "drivers": [], "schematic": None,
            }
            if q is not None:
                qa = np.asarray(q, dtype=float)
                it["q"] = [float(x) for x in qa]
                try:
                    it["drivers"] = self.driver_values_si(qa)
                except Exception:
                    it["drivers"] = []
                try:
                    it["schematic"] = self._ik_branch_schematic(qa)
                except Exception:
                    it["schematic"] = None
            items.append(it)
        return {
            "supported": bool(self._ik_branch_multi or any(r is not None for r in roots[1:])),
            "multi_possible": bool(self._ik_branch_multi),
            "elbow": False,
            "mode_count": cap,
            "count": int(sum(1 for r in roots if r is not None)),
            "mode": "lock" if locked_id is not None else "auto",
            "locked": locked_id,
            "active": cur,
            "enumerated": bool(self._ik_branch_enumerated),
            "pending": bool(self._ik_branch_multi and not self._ik_branch_enumerated),
            "seq": int(self._ik_branch_seq),
            "pose": _pose_list(self._ik_branch_pose) if self._ik_branch_pose is not None else None,
            "items": items,
        }

    def _ik_branches_payload_elbow(self) -> dict:
        """肘部 2R+S 机构构型载荷：2^k 张装配模式卡片（id = 肘部翻转掩码），区分 可行 / 超限位 / 几何不存在。"""
        cap = int(self._ik_branch_cap)
        modes = self._ik_elbow_modes or []
        enumerated = bool(self._ik_branch_enumerated and modes)
        cur = int(self._ik_current_branch) if 0 <= int(self._ik_current_branch) < cap else 0
        locked_id = self.ik_branch_locked if (self.ik_branch_mode == "lock" and self.ik_branch_locked is not None) else None
        items = []
        for mask in range(cap):
            rec = modes[mask] if mask < len(modes) else None
            geom_ok = bool(rec and rec.get("geom_ok"))
            feasible = bool(rec and rec.get("feasible"))
            viol = list(rec.get("violations") or []) if (rec and geom_ok and not feasible) else []
            it = {
                "id": mask,
                "label": f"构型 {mask + 1}",
                "tag": self._ik_elbow_tag(mask),
                "reachable": feasible,
                "limited": bool(geom_ok and not feasible),
                "geometry_ok": geom_ok,
                "limit_violations": viol,
                "reason": (rec or {}).get("reason"),
                "active": bool(mask == cur),
                "locked": bool(locked_id == mask and feasible),
                "q": None, "drivers": [], "schematic": None,
            }
            if geom_ok:
                it["q"] = [float(x) for x in np.asarray(rec["q"], dtype=float)]
                it["drivers"] = rec.get("drivers") or []
                it["schematic"] = rec.get("schematic")
            items.append(it)
        feasible_count = int(sum(1 for it in items if it["reachable"]))
        geom_count = int(sum(1 for it in items if it["geometry_ok"]))
        return {
            "supported": True,
            "multi_possible": True,
            "elbow": True,
            "elbow_limbs": len(self._ik_elbow_limbs),
            "mode_count": cap,
            "geometry_count": geom_count,
            "count": feasible_count,
            "mode": "lock" if locked_id is not None else "auto",
            "locked": locked_id,
            "active": cur,
            "enumerated": enumerated,
            "pending": bool(not enumerated),
            "seq": int(self._ik_branch_seq),
            "pose": _pose_list(self._ik_branch_pose) if self._ik_branch_pose is not None else None,
            "items": items,
        }

    def _finalize_ik_result(self, res: dict, target_T, target_desc: str, status_override: Optional[str] = None, message_override: Optional[str] = None, ok_override: Optional[bool] = None) -> dict:
        """把模型求解结果写回会话并生成 last_ik 摘要（含螺旋约束秩检查与构型信息）。"""
        model = self._require_ready()
        self.q = np.asarray(res["q"], dtype=float).copy()
        self.target_T = np.asarray(target_T, dtype=float).copy()
        self.target_desc = target_desc
        self.last_fk = None
        self.last_trend = None
        base_status = status_override or res["status"]
        ok = base_status in ("ok", "ok_limit") if ok_override is None else bool(ok_override)
        base_message = message_override or {
            "ok": "逆解收敛：动平台到达目标位姿，驱动值见下方。",
            "ok_limit": "逆解收敛，但有驱动关节触达限位，请检查结果。",
            "unreachable": "目标位姿不在当前并联机构可达工作空间内（已返回最接近的可达位姿）。",
            "limit_blocked": "驱动限位阻挡，目标位姿未能完全到达。",
            "closure_failed": "闭环约束未满足：可能处于奇异位形或初值不佳。",
            "branch_blocked": "锁定装配构型在该目标位姿与另一构型合并（奇异位形/工作空间边界），已停止推进并保持上一个有效位形。",
        }.get(base_status, base_status)
        chk = self._constraint_check_payload()
        rank_error = not bool(chk.get("ok", True))
        status = base_status
        message = base_message
        if rank_error:
            ok = False
            if chk.get("under_constrained"):
                status = "under_constrained"
            elif chk.get("status") == "driver_singular":
                status = "driver_singular"
            else:
                status = "rank_anomaly"
            message = chk.get("message", "螺旋约束秩异常")
            if base_status in ("ok", "ok_limit"):
                message += "；闭环与目标残差已收敛，但当前位形因约束降秩不可用"
            else:
                message += f"；{base_message}"
        ik_summary = {
            "status": status,
            "ok": bool(ok),
            "converged": bool(res.get("converged", False)),
            "iterations": int(res.get("iterations", 0)),
            "pos_error_mm": float(res["pos_error_m"] * 1000.0),
            "rot_error_deg": math.degrees(float(res["rot_error_rad"])),
            "closure_pos_max_mm": float(res["closure_pos_max_m"] * 1000.0),
            "closure_rot_max_deg": math.degrees(float(res["closure_rot_max_rad"])),
            "limits_hit": res.get("limits_hit", []),
            "drivers": self.driver_values_si(self.q),
            "target_pose": _pose_list(target_T),
            "target_desc": target_desc,
            "message": message,
            "constraint_ok": not rank_error,
            "constraint_error": bool(rank_error),
            "under_constrained": bool(chk.get("under_constrained")),
            "constraint": chk,
            "branch_active": int(self._ik_current_branch),
            "branch_locked": (int(self.ik_branch_locked) if (self.ik_branch_mode == "lock" and self.ik_branch_locked is not None) else None),
        }
        self.last_ik = ik_summary
        return ik_summary

    def solve_ik(self, target_T: np.ndarray, seed: Optional[np.ndarray] = None, respect_limits: bool = True, max_iter: int = 120, target_desc: str = "", interactive: bool = False, branch_discover: bool = True, finalize: bool = True) -> dict:
        model = self._require_ready()
        seed_is_current = seed is None
        seed_q = self.q if seed is None else np.asarray(seed, dtype=float)
        q_before = np.asarray(self.q, dtype=float).copy()
        res = model.solve_ik(seed_q, target_T, respect_limits=respect_limits, max_iter=max_iter, interactive=interactive)
        base_ok = res["status"] in ("ok", "ok_limit")
        if not finalize:
            # 拖动整片里的中间子步：只推进 q（供下一子步热启动），不登记构型 / 不做秩检测 /
            # 不生成 last_ik 摘要——这些固定开销（~3 ms/子步）由本请求最后一个子步统一承担，
            # 整片 N 个子步只付一次。返回结构与 last_ik 同名的关键字段供 solve_ik_dof 判定。
            self.q = np.asarray(res["q"], dtype=float).copy()
            self.target_T = np.asarray(target_T, dtype=float).copy()
            self.target_desc = target_desc
            self.last_fk = None
            self.last_trend = None
            return {
                "status": res["status"],
                "converged": bool(res.get("converged", False)),
                "stalled": bool(res.get("stalled", False)),
                "iterations": int(res.get("iterations", 0)),
                "q": res["q"],
                "pos_error_m": float(res.get("pos_error_m", 0.0)),
                "rot_error_rad": float(res.get("rot_error_rad", 0.0)),
                "closure_pos_max_m": float(res.get("closure_pos_max_m", 0.0)),
                "closure_rot_max_rad": float(res.get("closure_rot_max_rad", 0.0)),
                "limits_hit": res.get("limits_hit", []),
                "constraint_error": False,
            }
        if base_ok and self._ik_branch_roots:
            upd = self._ik_branch_update_after_solve(
                target_T, res["q"], seed_is_current=seed_is_current, max_iter=max(max_iter, 40), main_res=res,
                hot=interactive,
            )
            if upd.get("blocked"):
                # 锁定构型无法留在该支路（两构型合并 / 锁定根越限丢失）：撤销本步，保持上一个有效位形
                locked_id = self.ik_branch_locked if self.ik_branch_locked is not None else self._ik_current_branch
                reason = upd.get("blocked_reason") or "merged"
                why = (
                    "该方向已到达工作空间边界（两构型在奇异位形合并）"
                    if reason == "merged"
                    else "该方向已超出锁定构型的可达/关节限位范围"
                )
                res_b = self._ik_result_struct(q_before, target_T, iterations=int(res.get("iterations", 0)))
                return self._finalize_ik_result(
                    res_b, target_T, target_desc,
                    status_override="branch_blocked", ok_override=False,
                    message_override=(
                        f"锁定构型 {locked_id + 1}：{why}，"
                        "已停在上一个有效位形，未跨支路跳变；可解除锁定或切换构型后继续。"
                    ),
                )
            if upd.get("swapped") or (upd.get("accepted_res") is not None and self._ik_branch_multi):
                if upd.get("accepted_res") is not None:
                    res = upd["accepted_res"]
                else:
                    q_acc = np.asarray(upd["accepted_q"], dtype=float)
                    res = self._ik_polish_root(q_acc, target_T, respect_limits) or self._ik_result_struct(
                        q_acc, target_T, iterations=int(res.get("iterations", 0))
                    )
            if branch_discover and (not interactive):
                self._ik_try_discover_other()
        return self._finalize_ik_result(res, target_T, target_desc)

    # ------------------------------------------------------------------
    # 按螺旋允许自由度增量逆解（只暴露机构实际可动的 F 个自由度）
    # ------------------------------------------------------------------
    @staticmethod
    def _is_rot_control(c: dict) -> bool:
        return str(c.get("id", "")).startswith("R") or c.get("kind") in ("rotation", "screw")

    @classmethod
    def _align_dof_controls(cls, current: list[dict], base: list[dict]) -> list[dict]:
        """把当前位形下的瞬时螺旋控制通道对齐到装配零位的编号/方向/符号。"""
        if not base:
            return copy.deepcopy(current or [])
        if not current or len(current) != len(base):
            return copy.deepcopy(base)
        cur_used = [False] * len(current)
        aligned: list[dict] = []
        for b in base:
            b_rot = cls._is_rot_control(b)
            bd = np.asarray(b.get("direction", [0.0, 0.0, 0.0]), dtype=float)
            best_i = -1
            best_score = -1.0
            best_dot = 0.0
            for i, c in enumerate(current):
                if cur_used[i] or cls._is_rot_control(c) != b_rot:
                    continue
                cd = np.asarray(c.get("direction", [0.0, 0.0, 0.0]), dtype=float)
                dot = float(bd @ cd)
                score = abs(dot)
                if score > best_score:
                    best_score = score
                    best_i = i
                    best_dot = dot
            if best_i < 0 or best_score < 0.2:
                return copy.deepcopy(base)
            cur_used[best_i] = True
            c = copy.deepcopy(current[best_i])
            sign = -1.0 if best_dot < 0 else 1.0
            for key in ("id", "label", "detail", "unit", "step", "jog_step", "range_limit", "range_pos", "range_neg"):
                if key in b:
                    c[key] = b[key]
            if sign < 0:
                for key in ("direction", "twist"):
                    if key in c:
                        arr = np.asarray(c[key], dtype=float) * sign
                        c[key] = [float(x) for x in arr]
                if "axis_point" in c and c["axis_point"] is not None:
                    c["axis_point"] = [float(x) for x in c["axis_point"]]
            aligned.append(c)
        return aligned

    def _aligned_dof_controls(self) -> list[dict]:
        model = self._require_ready()
        base = getattr(self, "_dof_base_controls", None) or []
        if base:
            try:
                # 快速路径：一次 closure 雅可比 + 6×F SVD，把基准通道投影到当前允许
                # 瞬时运动空间，不再在每个 IK 子步运行完整 analyze_mechanism。
                cur_fast = instantaneous_dof_controls(model, self.q, base)
                if cur_fast and len(cur_fast) == len(base):
                    return cur_fast
            except Exception:
                pass
        try:
            plat = analyze_mechanism(model, self.q, self.drivers).get("platform") or {}
            current = plat.get("dof_controls") or []
        except Exception:
            current = []
        if not base:
            return copy.deepcopy(current)
        if not current:
            return copy.deepcopy(base)
        return self._align_dof_controls(current, base)

    def solve_ik_dof(self, delta_values, max_iter: int = 60, target_desc: str = "", interactive: bool = False) -> dict:
        """沿螺旋允许自由度做增量逆解：dof_delta[i] 为第 i 个通道的滑块增量（deg / mm）。

        默认细分子步（转动 ≤0.5°/步、移动 ≤2 mm/步）；实时连续拖动传 interactive=True 时
        放宽为转动 ≤2°/步、移动 ≤8 mm/步（仍每步重取当前瞬时螺旋并满足闭环；
        若某步未收敛仍会自适应二分细分，用来减少鼠标快速拖动时积压增量造成的卡顿）。每步左乘 Exp(Δξ) 构造目标位姿。
        """
        model = self._require_ready()
        base = getattr(self, "_dof_base_controls", None) or []
        if not base:
            raise ValueError("当前机构未生成螺旋自由度控制通道")
        # 起点若已降秩/欠约束，禁止继续沿旧螺旋通道积分（先报错，避免把错误位形继续放大）
        pre_chk = self._constraint_check_payload()
        if not pre_chk.get("ok", True):
            ce = model.closure_errors(self.q)
            ee = model.forward(self.q)[self.ee_id]
            p_err = [float(x) * 1000.0 for x in ee[:3, 3]]
            self.last_ik = {
                "status": "under_constrained" if pre_chk.get("under_constrained") else (
                    "driver_singular" if pre_chk.get("status") == "driver_singular" else "rank_anomaly"
                ),
                "ok": False,
                "converged": False,
                "iterations": 0,
                "pos_error_mm": 0.0,
                "rot_error_deg": 0.0,
                "closure_pos_max_mm": float(ce["closure_pos_max_m"] * 1000.0),
                "closure_rot_max_deg": math.degrees(float(ce["closure_rot_max_rad"])),
                "limits_hit": [],
                "drivers": self.driver_values_si(self.q),
                "target_pose": None,
                "target_desc": target_desc,
                "message": (
                    f"{pre_chk.get('message', '螺旋约束秩异常')}；当前位形已停止 IK 增量求解，"
                    "请先回到满秩位形或改用 FK 离开奇异位形。"
                ),
                "constraint_ok": False,
                "constraint_error": True,
                "under_constrained": bool(pre_chk.get("under_constrained")),
                "constraint": pre_chk,
                "ee_pos_mm": p_err,
                "ee_rpy_deg": [math.degrees(float(x)) for x in rot_to_rpy(ee[:3, :3])],
            }
            self.last_fk = None
            self.last_trend = None
            return self.last_ik
        if isinstance(delta_values, dict):
            deltas = []
            for c in base:
                cid = str(c.get("id", ""))
                v = delta_values.get(cid, delta_values.get(cid.lower(), delta_values.get(cid.upper(), 0.0)))
                deltas.append(float(v))
        else:
            deltas = [float(x) for x in (delta_values or [])]
        if len(deltas) != len(base):
            raise ValueError(f"自由度增量数量 {len(deltas)} != 螺旋自由度控制通道数 {len(base)}")
        n_steps = 1
        step_rot = 2.0 if interactive else 0.5
        step_trans = 8.0 if interactive else 2.0
        for c, v in zip(base, deltas):
            if not math.isfinite(v):
                raise ValueError("自由度增量必须是有限数值")
            if c.get("unit") == "deg":
                n_steps = max(n_steps, int(math.ceil(abs(v) / step_rot)))
            else:
                n_steps = max(n_steps, int(math.ceil(abs(v) / step_trans)))
        n_steps = max(1, min(n_steps, 160))
        desc_parts = [
            f"{c.get('id')}={v:+.3f}{c.get('unit', '')}" for c, v in zip(base, deltas) if abs(v) > 1e-12
        ]
        inc_desc = "螺旋自由度增量 " + ("、".join(desc_parts) if desc_parts else "0")
        if target_desc:
            inc_desc = f"{target_desc} · {inc_desc}"
        total_iters = 0
        segments = 0
        last: Optional[dict] = None
        state = {"light": False, "bisected": False, "good_depths": []}
        # 二分深度上限固定 4 级（实测：交互模式若降到 2~3 级，五杆近奇异 0.8° 步的自适应细分会收敛失败）
        max_bisect_depth = 4
        # 锁定装配构型时每个子步都必须做支路登记（检测两支路合并/越界的 branch_blocked），
        # 不能走轻量中间子步——否则中间子步会悄悄越过锁定支路边界，最后一步才被拦下，
        # 造成 q 相对上一次有效位形漂移（五杆回归「branch_blocked 时 q 保持不变」会失败）。
        branch_lock_active = (self.ik_branch_mode == "lock" and self.ik_branch_locked is not None)
        light_ok = not branch_lock_active

        def apply_scaled(scale: float, finalize: bool = True) -> tuple[Optional[dict], int]:
            controls = self._aligned_dof_controls()
            if len(controls) != len(deltas):
                controls = base
            T_delta = np.eye(4)
            for c, v in zip(controls, deltas):
                inc = float(v) * scale
                if c.get("unit") == "deg":
                    theta = math.radians(inc)
                else:
                    theta = inc / 1000.0
                if abs(theta) < 1e-15:
                    continue
                tw = np.asarray(c.get("twist", [0.0] * 6), dtype=float)
                T_delta = se3_exp_twist(tw, theta) @ T_delta
            T_cur = model.forward(self.q)[self.ee_id]
            res = self.solve_ik(
                T_delta @ T_cur, max_iter=max_iter, target_desc=inc_desc, interactive=interactive,
                branch_discover=False, finalize=finalize,
            )
            state["light"] = (not finalize) and res is not None
            return res, int(res.get("iterations", 0))

        def advance(scale: float, depth: int = 0, finalize: bool = True) -> tuple[Optional[dict], int, bool]:
            """推进一步；若落入局部极小/未收敛，退回该步起点并按二分步长自适应细分。"""
            nonlocal segments
            q_before = self.q.copy()
            res, it = apply_scaled(scale, finalize)
            good = res is not None and res["status"] in ("ok", "ok_limit")
            rank_stop = bool(res is not None and res.get("constraint_error"))
            limit_stop = res is not None and (
                res["status"] == "limit_blocked" or (bool(res.get("limits_hit")) and not good)
            )
            # 锁定装配构型到达两支路合并的奇异/边界：不二分重试，直接停止推进并保持上一个有效位形
            branch_stop = bool(res is not None and res["status"] == "branch_blocked")
            if good or rank_stop or limit_stop or branch_stop or depth >= max_bisect_depth:
                segments += 1
                if good:
                    state["good_depths"].append(depth)
                return res, it, bool(rank_stop or limit_stop or branch_stop)
            # 未收敛且非限位阻挡：恢复并二分步长重试，避免大步长被 5 杆等病态位形卡在局部极小
            # （二分产生的第一个半步子步必然是“中间子步”→ 轻量 finalize=False；只有最后一个
            #   半步才继承外层的 finalize 标记，整条递归链只做一次完整收尾）
            state["bisected"] = True
            self.q = q_before
            total = it
            last_res = res
            for ci in range(2):
                # 锁定构型时两个半步都要 finalize=True，保证支路边界在第一个越界子步就被拦住
                r2, it2, stop2 = advance(scale * 0.5, depth + 1, finalize if (ci == 1 or not light_ok) else False)
                total += it2
                if r2 is not None:
                    last_res = r2
                if stop2 or r2 is None or r2["status"] not in ("ok", "ok_limit"):
                    return last_res, total, stop2
            return last_res, total, False

        for step_i in range(n_steps):
            # 最后一个子步走完整路径（_finalize_ik_result：构型登记 / 秩检测 / last_ik 摘要）；
            # 之前的中间子步走轻量路径（finalize=False），整片只付一次固定开销。
            # 锁定构型时例外：每个子步都要完整路径以逐子步守卫锁定支路。
            is_last = (step_i == n_steps - 1) or branch_lock_active
            res, it, stop = advance(1.0 / n_steps, 0, is_last)
            total_iters += it
            last = res
            if stop or res is None or res["status"] not in ("ok", "ok_limit"):
                break
        if last is not None and state["light"]:
            # 提前停在了轻量中间子步上（如触限 / 二分到顶仍未收敛）：该子步没有登记构型、
            # 也没有生成 last_ik 摘要，按完整路径从当前 q 对同一目标补一次收尾。
            last = self.solve_ik(
                self.target_T, max_iter=max_iter, target_desc=target_desc, interactive=interactive,
                branch_discover=False, finalize=True,
            )
            total_iters += int(last.get("iterations", 0))
        if last is not None:
            self.last_ik["iterations"] = int(total_iters)
            if segments > 1:
                self.last_ik["substeps"] = int(segments)
            # 注：此处不再做「缺失支路的随机种子勘探」——以前每次显式点动/输入都附带最多 0.25 s 的
            # 随机搜索（3-RRS 只有单实根时每次都白跑 ~0.25 s，令 0.5° 点动也要数百毫秒）。
            # 缺失的另一支路改由 /api/analyze（小预算）与 /api/ik/branches 自动刷新负责。
            if isinstance(self.last_ik, dict):
                self.last_ik["branch_active"] = int(self._ik_current_branch)
                self.last_ik["branch_locked"] = (
                    int(self.ik_branch_locked)
                    if (self.ik_branch_mode == "lock" and self.ik_branch_locked is not None)
                    else None
                )
        return last if last is not None else {}

    def _ik_rebase_after_fk(self, prev_roots: list, prev_cur: int) -> None:
        """FK 更新位形后重建构型登记表：当前 q 为当前支路根，另一支路根延续到新 EE 位姿。"""
        model = self._require_ready()
        q_cur = np.asarray(self.q, dtype=float).copy()
        T = model.forward(q_cur)[self.ee_id].copy()
        if self._ik_is_elbow():
            # 肘部机构：槽位 = 肘部翻转掩码；FK 改变位形后按掩码直接登记当前根，其余模式待刷新重算
            try:
                mask, _ = self._ik_elbow_mask_of(q_cur)
            except Exception:
                mask = 0
            cap = int(self._ik_branch_cap)
            new_roots = [None] * cap
            new_roots[int(mask)] = q_cur
            self._ik_branch_roots = new_roots
            self._ik_current_branch = int(mask)
            # FK 手动拖动把肘部带离锁定掩码 → 锁定已无意义，自动解除锁定（mode=auto）
            locked_fk = self.ik_branch_locked if (self.ik_branch_mode == "lock" and self.ik_branch_locked is not None) else None
            if locked_fk is not None and int(locked_fk) != int(mask):
                self.ik_branch_mode = "auto"
                self.ik_branch_locked = None
            # 不置空 _ik_elbow_modes：FK 拖动期间保留上次枚举的卡片（避免 8 张卡片全部变灰闪烁），
            # 只把当前掩码的记录更新为最新根；enumerated=False → 前端在松手后自动重算全部 2^k 种模式。
            if self._ik_elbow_modes is not None and 0 <= int(mask) < len(self._ik_elbow_modes):
                rec = self._ik_elbow_modes[int(mask)]
                if rec.get("geom_ok"):
                    rec["q"] = q_cur.copy()
                    try:
                        rec["drivers"] = self.driver_values_si(q_cur)
                    except Exception:
                        pass
            self._ik_branch_pose = None
            self._ik_branch_enumerated = False
            self._ik_branch_need_discovery = True
            self._ik_branch_seq += 1
            return
        cap = int(getattr(self, "_ik_branch_cap", IK_BRANCH_COUNT) or IK_BRANCH_COUNT)
        cur = int(prev_cur) if 0 <= int(prev_cur) < cap else 0
        new_roots: list[Optional[np.ndarray]] = [None] * cap
        new_roots[cur] = q_cur
        other = 1 - cur
        seed = prev_roots[other] if (prev_roots and len(prev_roots) == cap) else None
        if seed is not None:
            try:
                r = model.solve_ik(np.asarray(seed, float), T, respect_limits=True, max_iter=80, interactive=True)
            except Exception:
                r = None
            if r is not None and r["status"] in ("ok", "ok_limit"):
                qo = np.asarray(r["q"], dtype=float)
                if not r.get("stalled"):
                    rp = self._ik_polish_root(qo, T, True)
                    if rp is not None:
                        qo = np.asarray(rp["q"], dtype=float)
                if not self._ik_roots_same(qo, q_cur):
                    new_roots[other] = qo
        self._ik_branch_roots = new_roots
        self._ik_current_branch = cur
        self._ik_branch_pose = T
        self._ik_branch_enumerated = bool(new_roots[other] is not None) or (not self._ik_branch_multi)
        self._ik_branch_need_discovery = bool(new_roots[other] is None and self._ik_branch_multi)
        self._ik_branch_seq += 1

    def solve_fk(self, values: dict | list, max_iter: int = 150) -> dict:
        model = self._require_ready()
        if isinstance(values, dict):
            vals = []
            for jid in self.drivers:
                v = values.get(jid)
                if v is None:
                    # 支持短 id / 名称匹配
                    for k, x in values.items():
                        if k.split("/")[-1] == jid.split("/")[-1] or k == model.joint_map[jid].name:
                            v = x
                            break
                if v is None:
                    raise ValueError(f"缺少驱动 {jid} 的值")
                vals.append(float(v))
        else:
            vals = [float(x) for x in values]
            if len(vals) != len(self.drivers):
                raise ValueError(f"驱动值数量 {len(vals)} != 驱动件数量 {len(self.drivers)}")
        if not self.drivers:
            raise ValueError("尚未设置驱动件")
        prev_roots = list(self._ik_branch_roots)
        prev_cur = int(self._ik_current_branch)
        res = model.solve_fk(self.q, self.drivers, vals, max_iter=max_iter)
        self.q = res["q"]
        if res["status"] == "ok" and self._ik_branch_roots:
            # FK 改变位形后：当前位形成为当前支路根，另一支路根延续到新位姿（不自动翻转，遵守锁定/当前构型）
            self._ik_rebase_after_fk(prev_roots, prev_cur)
        self.target_T = None
        self.target_desc = ""
        self.last_ik = None
        self.last_trend = None
        ok = res["status"] == "ok"
        base_status = res["status"]
        base_message = "正解收敛：被动关节已满足闭环约束。" if ok else "正解闭环未收敛：可能到达工作空间边界、奇异或初值不佳。"
        chk = self._constraint_check_payload()
        rank_error = not bool(chk.get("ok", True))
        status = base_status
        message = base_message
        if rank_error:
            ok = False
            if chk.get("under_constrained"):
                status = "under_constrained"
            elif chk.get("status") == "driver_singular":
                status = "driver_singular"
            else:
                status = "rank_anomaly"
            message = chk.get("message", "螺旋约束秩异常")
            if base_status == "ok":
                message += "；闭环残差已收敛，但当前位形因约束降秩不可用"
            else:
                message += f"；{base_message}"
        fk_summary = {
            "status": status,
            "ok": bool(ok),
            "converged": bool(res["converged"]),
            "iterations": int(res["iterations"]),
            "closure_pos_max_mm": float(res["closure_pos_max_m"] * 1000.0),
            "closure_rot_max_deg": math.degrees(float(res["closure_rot_max_rad"])),
            "limits_hit": res.get("limits_hit", []),
            "drivers": self.driver_values_si(self.q),
            "ee_pose": _pose_list(res["ee_pose"]),
            "ee_pos_mm": [float(x) * 1000.0 for x in res["ee_pose"][:3, 3]],
            "ee_rpy_deg": [math.degrees(float(x)) for x in rot_to_rpy(res["ee_pose"][:3, :3])],
            "message": message,
            "constraint_ok": not rank_error,
            "constraint_error": bool(rank_error),
            "under_constrained": bool(chk.get("under_constrained")),
            "constraint": chk,
        }
        self.last_fk = fk_summary
        return fk_summary

    def reset(self) -> None:
        model = self._require_ready()
        res = model.project_closure(np.zeros(model.nq), max_iter=40)
        self.q = res["q"]
        self.target_T = None
        self.target_desc = ""
        self.last_ik = None
        self.last_fk = None
        self.last_trend = None
        try:
            self._ik_branch_reset()
        except Exception:
            pass

    def run_trend(self, mode: str = "drivers", driver_rates: Optional[list] = None, ee_twist: Optional[list] = None) -> dict:
        model = self._require_ready()
        if not self.drivers:
            raise ValueError("尚未设置驱动件")
        if mode == "drivers":
            rates = [float(x) for x in (driver_rates or [])]
            if len(rates) != len(self.drivers):
                raise ValueError(f"驱动速率数量 {len(rates)} != 驱动件数量 {len(self.drivers)}")
            tr = motion_trend(model, self.q, self.drivers, driver_rates=rates)
        else:
            if not ee_twist or len(ee_twist) != 6:
                raise ValueError("ee_twist 需要 6 个分量 [ωx,ωy,ωz,vx,vy,vz]")
            tr = motion_trend(model, self.q, self.drivers, ee_twist=[float(x) for x in ee_twist])
        self.last_trend = tr
        return tr

    # ------------------------------------------------------------------
    # 逆动力学：由动平台运动（速度/加速度）与六维外载求驱动关节力矩
    # ------------------------------------------------------------------
    def run_inverse_dynamics(self, payload: dict) -> dict:
        """POST /api/inverse_dynamics 的会话级封装。

        输入（均可省略，缺省为 0 / 不含对应项）：
          omega  [3] rad/s      动平台角速度（空间系）
          vel_P  [3] m/s        动平台参考点 P 线速度（空间系）
          alpha  [3] rad/s²     动平台角加速度
          acc_P  [3] m/s²       动平台参考点 P 线加速度
          wrench [6]            [Mx,My,Mz,Fx,Fy,Fz] 作用于 P 点的六维外载（空间系，N·m / N）
          include_gravity       bool，默认 True
          include_inertia       bool，默认 True
          gravity [3]           可选覆盖重力加速度矢量 (m/s²)，默认取机构物理配置 config.gravity
        """
        model = self._require_ready()
        if not self.drivers:
            raise DynamicsError("尚未设置驱动件，无法求解驱动力矩")
        payload = payload or {}
        cfg = self._physics_config()
        grav = payload.get("gravity")
        if grav is None:
            grav = cfg.get("gravity", [0.0, 0.0, -9.81])
        # 各驱动件配置上限（用于校核提示）：转动副 N·m / 移动副 N
        max_force = []
        for jid in self.drivers:
            j = self.model.joint_map.get(jid)
            if j is not None and j.type == "prismatic":
                max_force.append(cfg.get("prismatic_max_force"))
            else:
                max_force.append(cfg.get("revolute_max_force"))
        res = inverse_dynamics(
            model,
            self.q,
            list(self.drivers),
            omega=payload.get("omega"),
            vel_p=payload.get("vel_P"),
            alpha=payload.get("alpha"),
            acc_p=payload.get("acc_P"),
            wrench_p=payload.get("wrench"),
            gravity=grav,
            include_gravity=bool(payload.get("include_gravity", True)),
            include_inertia=bool(payload.get("include_inertia", True)),
            max_force=max_force,
        )
        res["q"] = [float(x) for x in np.asarray(self.q, dtype=float).reshape(-1)]
        res["config_snapshot"] = {
            "revolute_max_force": cfg.get("revolute_max_force"),
            "prismatic_max_force": cfg.get("prismatic_max_force"),
        }
        return sanitize(res)

    # ------------------------------------------------------------------
    # 质量 / 物理参数（真实惯量、材料密度、摩擦、驱动）
    # ------------------------------------------------------------------
    def _physics_config(self) -> dict:
        cfg = dict(DEFAULT_PHYSICS)
        raw = self.mech.meta.get("physics") if self.mech is not None else None
        if isinstance(raw, dict):
            for k, v in raw.items():
                if k in _PHYSICS_CFG_KEYS and v is not None:
                    cfg[k] = v
            # 外部读入 USD 的重力以方向+大小存储，归一化为向量供 UI/导出使用
            if raw.get("gravity_direction") is not None and raw.get("gravity_magnitude") is not None:
                try:
                    gd = np.asarray(raw["gravity_direction"], dtype=float)
                    gn = float(np.linalg.norm(gd))
                    if gn > 1e-12:
                        cfg["gravity"] = (gd / gn * float(raw["gravity_magnitude"])).tolist()
                except Exception:
                    pass
        return cfg

    @staticmethod
    def _apply_physics_cfg_in(cfg_in: Any, target: dict) -> None:
        """校验一次物理配置输入并就地合并进 target；非法值抛 ValueError（全局物理与 USD 自定义导出共用）。"""
        if not isinstance(cfg_in, dict):
            return
        for k in _PHYSICS_CFG_FLOAT_KEYS:
            if k not in cfg_in or cfg_in[k] is None:
                continue
            try:
                v = float(cfg_in[k])
                if not math.isfinite(v):
                    raise ValueError("非有限数")
                if v < 0:
                    raise ValueError(f"{k} 不能为负")
            except ValueError as exc:
                raise ValueError(f"物理参数 {k} 无效: {exc}")
            except Exception as exc:
                raise ValueError(f"物理参数 {k} 无效: {exc}")
            target[k] = v
        if cfg_in.get("collision_approximation") is not None:
            val = str(cfg_in["collision_approximation"])
            if val not in ("convexHull", "convexDecomposition", "boundingCube", "mesh"):
                raise ValueError(f"不支持的碰撞近似方式: {val}")
            target["collision_approximation"] = val
        if "self_collision" in cfg_in:
            target["self_collision"] = bool(cfg_in["self_collision"])
        if "gravity" in cfg_in and cfg_in["gravity"] is not None:
            g = cfg_in["gravity"]
            if not isinstance(g, (list, tuple)) or len(g) != 3:
                raise ValueError("重力向量必须是 3 个分量 [gx, gy, gz]")
            try:
                gv = [float(x) for x in g]
            except Exception as exc:
                raise ValueError(f"重力向量无效: {exc}")
            if not all(math.isfinite(x) for x in gv):
                raise ValueError("重力向量无效: 非有限数")
            target["gravity"] = gv
            target.pop("gravity_direction", None)
            target.pop("gravity_magnitude", None)
        if cfg_in.get("default_material") is not None:
            mat, _ = resolve_material(cfg_in["default_material"])
            target["default_material"] = mat

    @staticmethod
    def _cfg_subset(cfg: dict) -> dict:
        """从完整物理配置中挑出可持久化到 usd_export.custom.config 的键。"""
        out: dict = {}
        for k in _PHYSICS_CFG_FLOAT_KEYS + ("collision_approximation", "self_collision", "gravity", "default_material"):
            if k in cfg and cfg[k] is not None:
                out[k] = copy.deepcopy(cfg[k])
        return out

    def _build_usd_custom_from_current(self) -> dict:
        """以当前力学参数（刚体材料/密度/质量覆盖 + 全局物理配置）为蓝本新建一份 USD 导出专用自定义集合。"""
        cfg = self._physics_config()
        bodies: dict[str, dict] = {}
        for b in self.mech.visual_bodies():
            meta = b.meta or {}
            mat = str(meta.get("material") or "aluminum").lower()
            try:
                rho = float(meta.get("density_kg_m3") or 0.0)
            except Exception:
                rho = 0.0
            if not math.isfinite(rho) or rho <= 0:
                mat, rho = resolve_material(mat)
            m_ov = None
            if str(meta.get("mass_source") or "") == "user_override_mass":
                try:
                    mv = float(meta.get("mass_kg") or 0.0)
                    m_ov = mv if (math.isfinite(mv) and mv > 0) else None
                except Exception:
                    m_ov = None
            bodies[b.id] = {"material": mat, "density_kg_m3": float(rho), "mass_kg": m_ov}
        return {"bodies": bodies, "config": self._cfg_subset(cfg)}

    @staticmethod
    def _apply_usd_custom_to_body(body: Body, c: dict) -> None:
        """把一条 USD 导出自定义刚体参数写到（导出副本的）body.meta 上：质量、惯量按导入基线线性换算。"""
        meta = body.meta
        base = meta.get("import_baseline") if isinstance(meta.get("import_baseline"), dict) else {}
        mat_raw = c.get("material", meta.get("material"))
        mat, rho_def = resolve_material(mat_raw, c.get("density_kg_m3"))
        try:
            rho = float(c.get("density_kg_m3")) if c.get("density_kg_m3") not in (None, "") else float(rho_def)
        except Exception:
            rho = float(rho_def)
        if not math.isfinite(rho) or rho <= 0:
            rho = float(rho_def)
        try:
            vol = float(meta.get("volume_m3") or base.get("volume_m3") or 0.0)
        except Exception:
            vol = 0.0
        try:
            base_mass = float(base.get("mass_kg") or meta.get("mass_kg") or 0.0)
        except Exception:
            base_mass = 0.0
        base_rho = base.get("density_kg_m3")
        try:
            base_rho = float(base_rho or 0.0)
        except Exception:
            base_rho = 0.0
        base_I = base.get("inertia_kg_m2") if base.get("inertia_kg_m2") is not None else meta.get("inertia_kg_m2")
        m_raw = c.get("mass_kg")
        m_ov = None
        if m_raw not in (None, ""):
            try:
                mv = float(m_raw)
                if math.isfinite(mv) and mv > 0:
                    m_ov = mv
            except Exception:
                m_ov = None
        if m_ov is not None:
            new_mass = m_ov
            mass_src = "user_override_mass"
        else:
            if vol > 0:
                new_mass = vol * rho
            elif base_mass > 0 and base_rho > 0:
                new_mass = base_mass * rho / base_rho
            else:
                new_mass = base_mass
            mass_src = str(base.get("mass_source") or meta.get("mass_source") or "mesh_polyhedron")
        try:
            I_arr = np.asarray(base_I, dtype=float).reshape(3, 3) if base_I is not None else None
        except Exception:
            I_arr = None
        if I_arr is not None and base_mass > 0 and math.isfinite(new_mass) and new_mass > 0:
            I_new = (I_arr * (new_mass / base_mass)).tolist()
        else:
            I_new = base_I if base_I is not None else meta.get("inertia_kg_m2")
        meta["material"] = mat
        meta["density_kg_m3"] = float(new_mass / vol) if (m_ov is not None and vol > 0) else float(rho)
        meta["mass_kg"] = float(new_mass)
        meta["inertia_kg_m2"] = I_new
        meta["mass_source"] = mass_src
        if vol > 0:
            meta["volume_m3"] = vol

    def _usd_export_mech(self) -> tuple[Mechanism, Optional[dict], str]:
        """导出 USD 时决定用哪套物理参数：复用当前力学参数，或应用导出专用的自定义覆盖集合。"""
        raw = self.mech.meta.get("physics") if isinstance(self.mech.meta.get("physics"), dict) else {}
        ux = raw.get("usd_export") if isinstance(raw.get("usd_export"), dict) else {}
        if bool(ux.get("reuse", True)) or not isinstance(ux.get("custom"), dict):
            return self.mech, None, "physics"
        custom = ux["custom"]
        clone = self.mech.copy()
        cfg_ov = self._cfg_subset(self._physics_config())
        stored_cfg = custom.get("config") if isinstance(custom.get("config"), dict) else {}
        for k in list(cfg_ov.keys()):
            if k in stored_cfg and stored_cfg[k] is not None:
                cfg_ov[k] = copy.deepcopy(stored_cfg[k])
        cb = custom.get("bodies") if isinstance(custom.get("bodies"), dict) else {}
        for b in clone.visual_bodies():
            c = cb.get(b.id)
            if isinstance(c, dict):
                self._apply_usd_custom_to_body(b, c)
        # 自定义全局驱动参数在导出副本上统一生效：去掉从旧 USD 读到的逐关节 DriveAPI 值
        for j in clone.joints:
            if j.type in ("revolute", "prismatic") and isinstance(j.meta, dict):
                j.meta.pop("drive", None)
        return clone, cfg_ov, "custom"

    def physics_payload(self) -> dict:
        self._require_ready()
        cfg = self._physics_config()
        raw_phys = self.mech.meta.get("physics") if isinstance(self.mech.meta.get("physics"), dict) else {}
        ux_raw = raw_phys.get("usd_export") if isinstance(raw_phys.get("usd_export"), dict) else {}
        usd_reuse = bool(ux_raw.get("reuse", True))
        stored_custom = ux_raw.get("custom") if isinstance(ux_raw.get("custom"), dict) else None
        custom_bodies_stored = (stored_custom or {}).get("bodies") if isinstance((stored_custom or {}).get("bodies"), dict) else {}
        custom_cfg_stored = (stored_custom or {}).get("config") if isinstance((stored_custom or {}).get("config"), dict) else {}
        custom_cfg = dict(DEFAULT_PHYSICS)
        custom_cfg.update({k: v for k, v in custom_cfg_stored.items() if k in _PHYSICS_CFG_KEYS and v is not None})
        bodies = []
        usd_custom_bodies = []
        total_mass = 0.0
        for b in self.mech.bodies.values():
            if b.is_world:
                continue
            meta = b.meta or {}
            try:
                mass = float(meta.get("mass_kg") or 0.0)
            except Exception:
                mass = 0.0
            total_mass += mass
            I = None
            try:
                I_arr = np.asarray(meta.get("inertia_kg_m2"), dtype=float).reshape(3, 3)
                diag = principal_inertia(I_arr)[0].tolist()
                I = I_arr.tolist()
            except Exception:
                diag = [0.0, 0.0, 0.0]
            mat = str(meta.get("material") or "aluminum").lower()
            try:
                vol_m3 = float(meta.get("volume_m3") or 0.0)
            except Exception:
                vol_m3 = 0.0
            try:
                rho_v = float(meta.get("density_kg_m3") or 0.0)
            except Exception:
                rho_v = 0.0
            if vol_m3 <= 0.0 and mass > 0 and rho_v > 0:
                vol_m3 = mass / rho_v
            # 导入基线（STEP 配置结果 / USD MassAPI / URDF inertial）：材料下拉「STEP 导入参数」与恢复用
            base_meta = meta.get("import_baseline") if isinstance(meta.get("import_baseline"), dict) else {}
            base_mat = str(base_meta.get("material") or mat)
            try:
                base_rho = float(base_meta.get("density_kg_m3") or rho_v)
            except Exception:
                base_rho = rho_v
            try:
                base_mass = float(base_meta.get("mass_kg") or mass)
            except Exception:
                base_mass = mass
            baseline = {
                "material": base_mat,
                "material_cn": (MATERIALS.get(base_mat) or {}).get("cn", base_mat),
                "density_kg_m3": base_rho,
                "mass_kg": base_mass,
                "mass_source": str(base_meta.get("mass_source") or meta.get("mass_source") or ""),
            }
            mass_src = str(meta.get("mass_source") or "unknown")
            bodies.append(
                {
                    "id": b.id,
                    "name": b.name,
                    "is_base": b.id == self.base_id,
                    "is_ee": b.id == self.ee_id,
                    "mass_kg": mass,
                    "volume_cm3": vol_m3 * 1e6,
                    "density_kg_m3": rho_v,
                    "material": mat,
                    "material_cn": (MATERIALS.get(mat) or {}).get("cn", mat),
                    "mass_source": mass_src,
                    "mass_estimated": bool(meta.get("mass_estimated", False)),
                    "com_mm": [float(x) * 1000.0 for x in (meta.get("com_m") or [0.0, 0.0, 0.0])],
                    "inertia_principal_kg_m2": [float(x) for x in diag],
                    "inertia_kg_m2": I,
                    "collision_enabled": bool(meta.get("collision_enabled", True)),
                    "collision_approximation": str(meta.get("collision_approximation") or ""),
                    "baseline": baseline,
                }
            )
            # USD 导出专用自定义集合（未初始化时镜像当前力学参数，便于导出卡片直接预览）
            c_stored = custom_bodies_stored.get(b.id) if isinstance(custom_bodies_stored, dict) else None
            if isinstance(c_stored, dict):
                c_mat = str(c_stored.get("material") or mat).lower()
                try:
                    c_rho = float(c_stored.get("density_kg_m3") or rho_v)
                except Exception:
                    c_rho = rho_v
                try:
                    c_m = float(c_stored["mass_kg"]) if c_stored.get("mass_kg") not in (None, "") else None
                except Exception:
                    c_m = None
            else:
                c_mat = mat
                c_rho = rho_v
                c_m = mass if mass_src == "user_override_mass" else None
            if c_m is not None and math.isfinite(c_m) and c_m > 0:
                c_eff_rho = (c_m / vol_m3) if vol_m3 > 0 else c_rho
                c_eff_mass = c_m
                c_src = "user_override_mass"
            else:
                c_m = None
                c_eff_mass = (vol_m3 * c_rho) if vol_m3 > 0 else mass
                c_eff_rho = c_rho
                c_src = str(baseline.get("mass_source") or mass_src)
            usd_custom_bodies.append(
                {
                    "id": b.id,
                    "name": b.name,
                    "is_base": b.id == self.base_id,
                    "is_ee": b.id == self.ee_id,
                    "material": c_mat,
                    "material_cn": (MATERIALS.get(c_mat) or {}).get("cn", c_mat),
                    "density_kg_m3": c_eff_rho,
                    "density_input_kg_m3": c_rho,
                    "mass_kg": c_eff_mass,
                    "mass_override_kg": c_m,
                    "volume_cm3": vol_m3 * 1e6,
                    "mass_source": c_src,
                    "baseline": baseline,
                }
            )
        return sanitize(
            {
                "config": cfg,
                "materials": {k: {"cn": v["cn"], "density": float(v["density"])} for k, v in MATERIALS.items()},
                "bodies": bodies,
                "total_mass_kg": total_mass,
                "usd_physics": {
                    "articulation_root": "/World",
                    "physics_scene": "/World/PhysicsScene",
                    "physics_material": "/World/Looks/PhysicsMaterial",
                    "collision_approximation": str(cfg.get("collision_approximation") or "convexHull"),
                    "self_collision": bool(cfg.get("self_collision", False)),
                    "collision_enabled_bodies": int(sum(1 for b in self.mech.visual_bodies() if bool((b.meta or {}).get("collision_enabled", True)))),
                    "drives": "UsdPhysics.DriveAPI (position drive) on driver joints",
                    "action_space": "driver_position_targets",
                    "action_dim": len(self.drivers),
                },
                # USD 导出是否复用本卡参数 + 导出专用自定义集合（bodies/config）
                "usd_export": {
                    "reuse": usd_reuse,
                    "source": "physics" if usd_reuse else "custom",
                    "custom_initialized": bool(stored_custom),
                    "custom": {"bodies": usd_custom_bodies, "config": custom_cfg},
                },
            }
        )

    def update_physics(self, payload: dict) -> dict:
        """更新材料/密度/质量覆盖与全局物理配置；保持组合运动学模型不变。"""
        self._require_ready()
        payload = payload or {}
        cfg_in = payload.get("config") or payload.get("physics") or {}
        if not isinstance(cfg_in, dict):
            raise ValueError("config/physics 需为 JSON 对象（键值字典）")
        phys_raw = self.mech.meta.get("physics")
        if not isinstance(phys_raw, dict):
            phys_raw = {}
        self._apply_physics_cfg_in(cfg_in, phys_raw)
        self.mech.meta["physics"] = phys_raw
        # 显式修改驱动刚度/阻尼/最大力时，同步覆盖已读取的逐关节 DriveAPI 元数据，
        # 否则导出 USD 时旧的 per-joint 值会优先于新的全局 cfg。
        if isinstance(cfg_in, dict):
            rev_map = {"revolute_stiffness": "stiffness", "revolute_damping": "damping", "revolute_max_force": "max_force"}
            pris_map = {"prismatic_stiffness": "stiffness", "prismatic_damping": "damping", "prismatic_max_force": "max_force"}
            for j in self.mech.joints:
                if j.type == "revolute":
                    mp, pref = rev_map, "revolute"
                elif j.type == "prismatic":
                    mp, pref = pris_map, "prismatic"
                else:
                    continue
                touched = [mp[k] for k in mp if k in cfg_in and cfg_in[k] is not None]
                if not touched:
                    continue
                drv = dict(j.meta.get("drive") or {}) if isinstance(j.meta, dict) else {}
                for k_src, k_dst in mp.items():
                    if k_src in cfg_in and cfg_in[k_src] is not None:
                        drv[k_dst] = float(phys_raw.get(k_src, drv.get(k_dst, 0.0)))
                if isinstance(j.meta, dict):
                    j.meta["drive"] = drv

        updates = payload.get("bodies") or payload.get("links") or []
        if not isinstance(updates, (list, tuple, dict)):
            raise ValueError("bodies/links 需为对象列表，或 {body_id: {...}} 形式的字典")
        if isinstance(updates, dict):
            # {"body_id": {"material":..., "density_kg_m3":...}}
            updates = [{"id": k, **v} for k, v in updates.items() if isinstance(v, dict)]
        changed = 0
        for upd in updates:
            if not isinstance(upd, dict) or upd.get("id") is None:
                continue
            key = str(upd["id"])
            target = None
            for b in self.mech.visual_bodies():
                if b.id == key or str(b.id).rstrip("/").split("/")[-1] == key or b.name == key:
                    target = b
                    break
            if target is None:
                continue
            meta = target.meta
            # 逐 body 碰撞开关 / 近似方式（与质量参数解耦，可单独提交）
            col_touched = False
            if "collision_enabled" in upd:
                meta["collision_enabled"] = bool(upd["collision_enabled"])
                col_touched = True
            if "collision_approximation" in upd:
                val = str(upd["collision_approximation"] or "")
                if val and val not in ("convexHull", "convexDecomposition", "boundingCube", "mesh"):
                    raise ValueError(f"Link {target.name} 碰撞近似方式无效: {val}")
                meta["collision_approximation"] = val
                col_touched = True
            if col_touched:
                changed += 1
            if not any(k in upd for k in ("material", "density_kg_m3", "mass_kg", "use_import_baseline")) and not upd.get("use_import_baseline"):
                continue
            # 选择「STEP 导入参数」：整项恢复为导入时的材料 / 密度 / 质量 / 惯量 / 来源
            if upd.get("use_import_baseline") or str(upd.get("material") or "") in ("__step__", "step_baseline"):
                base = meta.get("import_baseline") if isinstance(meta.get("import_baseline"), dict) else None
                if base:
                    meta["material"] = str(base.get("material") or meta.get("material") or "aluminum")
                    meta["density_kg_m3"] = float(base.get("density_kg_m3") or meta.get("density_kg_m3") or 0.0)
                    meta["mass_kg"] = float(base.get("mass_kg") or meta.get("mass_kg") or 0.0)
                    if base.get("inertia_kg_m2") is not None:
                        meta["inertia_kg_m2"] = copy.deepcopy(base.get("inertia_kg_m2"))
                    if base.get("com_m") is not None:
                        meta["com_m"] = copy.deepcopy(base.get("com_m"))
                    if base.get("volume_m3"):
                        meta["volume_m3"] = float(base.get("volume_m3"))
                    if base.get("mass_source"):
                        meta["mass_source"] = str(base.get("mass_source"))
                    meta.pop("prior_mass_source", None)
                    meta["mass_estimated"] = False
                    changed += 1
                    continue
            old_rho = float(meta.get("density_kg_m3") or 0.0)
            old_mass = float(meta.get("mass_kg") or 0.0)
            old_mat = meta.get("material")
            new_mat_raw = upd.get("material", old_mat)
            mat_name, rho_material = resolve_material(new_mat_raw)
            if upd.get("density_kg_m3") is not None and upd.get("density_kg_m3") != "":
                try:
                    rho = float(upd["density_kg_m3"])
                    if not math.isfinite(rho) or rho <= 0:
                        raise ValueError("密度必须 > 0")
                except Exception as exc:
                    raise ValueError(f"Link {target.name} 密度无效: {exc}")
            elif upd.get("material") is not None and upd.get("material") != old_mat:
                rho = rho_material
            else:
                rho = old_rho if old_rho > 0 else rho_material
            mass_override = upd.get("mass_kg")
            try:
                I_arr = np.asarray(meta.get("inertia_kg_m2"), dtype=float).reshape(3, 3)
            except Exception:
                I_arr = None
            vol = float(meta.get("volume_m3") or 0.0)
            if vol <= 0 and old_mass > 0 and old_rho > 0:
                vol = old_mass / old_rho
            if mass_override is not None and mass_override != "":
                try:
                    new_mass = float(mass_override)
                    if not math.isfinite(new_mass) or new_mass <= 0:
                        raise ValueError("质量必须 > 0")
                except Exception as exc:
                    raise ValueError(f"Link {target.name} 质量无效: {exc}")
                if I_arr is not None and old_mass > 0:
                    I_arr = I_arr * (new_mass / old_mass)
                else:
                    I_arr = np.eye(3) * max(new_mass * 1e-6, 1e-12)
                if meta.get("mass_source") != "user_override_mass":
                    meta["prior_mass_source"] = meta.get("mass_source")
                meta["mass_kg"] = new_mass
                meta["inertia_kg_m2"] = I_arr.tolist()
                meta["mass_source"] = "user_override_mass"
                if vol > 0:
                    meta["density_kg_m3"] = new_mass / vol
                meta["material"] = mat_name
                meta["mass_estimated"] = False
            elif old_rho > 0 and vol > 0 and I_arr is not None:
                # 保持 CAD B-rep / 网格体积惯量形状，只按密度线性缩放
                scale = rho / old_rho
                meta["mass_kg"] = vol * rho
                meta["inertia_kg_m2"] = (I_arr * scale).tolist()
                meta["density_kg_m3"] = rho
                meta["material"] = mat_name
                meta["mass_estimated"] = False
                if meta.get("mass_source") == "user_override_mass":
                    meta["mass_source"] = meta.pop("prior_mass_source", None) or "mesh_polyhedron"
            else:
                from .mass_props import compute_body_from_mesh

                props = compute_body_from_mesh(target, rho, mat_name)
                meta.update(props)
                meta["mass_estimated"] = False
            changed += 1

        # ---- USD 导出：是否复用本卡力学参数（usd_reuse） / 导出专用自定义集合（usd_custom） ----
        ux = phys_raw.get("usd_export") if isinstance(phys_raw.get("usd_export"), dict) else {}
        ux_changed = False
        if payload.get("usd_reuse") is not None:
            want = bool(payload.get("usd_reuse"))
            if not want and not isinstance(ux.get("custom"), dict):
                # 首次关闭复用：把当前已应用的力学参数复制为自定义集合的起点，随后可在导出卡里单独改
                ux["custom"] = self._build_usd_custom_from_current()
            ux["reuse"] = want
            ux_changed = True
        if payload.get("usd_custom_copy"):
            ux["custom"] = self._build_usd_custom_from_current()
            ux_changed = True
        custom_in = payload.get("usd_custom")
        if isinstance(custom_in, dict):
            cur = ux.get("custom") if isinstance(ux.get("custom"), dict) else self._build_usd_custom_from_current()
            cur_bodies = cur.get("bodies") if isinstance(cur.get("bodies"), dict) else {}
            cfg_full = dict(DEFAULT_PHYSICS)
            if isinstance(cur.get("config"), dict):
                cfg_full.update({k: v for k, v in cur["config"].items() if k in _PHYSICS_CFG_KEYS and v is not None})
            self._apply_physics_cfg_in(custom_in.get("config") or {}, cfg_full)
            blist = custom_in.get("bodies") or []
            if isinstance(blist, dict):
                blist = [{"id": k, **v} for k, v in blist.items() if isinstance(v, dict)]
            all_vis = self.mech.visual_bodies()
            for upd in blist:
                if not isinstance(upd, dict) or upd.get("id") is None:
                    continue
                key = str(upd["id"])
                target = None
                for b in all_vis:
                    if b.id == key or str(b.id).rstrip("/").split("/")[-1] == key or b.name == key:
                        target = b
                        break
                if target is None:
                    continue
                t_meta = target.meta or {}
                base = t_meta.get("import_baseline") if isinstance(t_meta.get("import_baseline"), dict) else {}
                if upd.get("use_import_baseline") or str(upd.get("material") or "") in ("__step__", "step_baseline"):
                    c_mat = str(base.get("material") or t_meta.get("material") or "aluminum")
                    c_mat, c_rho = resolve_material(c_mat, base.get("density_kg_m3"))
                    cur_bodies[target.id] = {"material": c_mat, "density_kg_m3": float(c_rho), "mass_kg": None}
                    continue
                prev = cur_bodies.get(target.id) if isinstance(cur_bodies.get(target.id), dict) else {}
                mat_raw = upd.get("material", prev.get("material", t_meta.get("material")))
                c_mat, rho_def = resolve_material(mat_raw)
                if upd.get("density_kg_m3") is not None and upd.get("density_kg_m3") != "":
                    try:
                        c_rho = float(upd["density_kg_m3"])
                        if not math.isfinite(c_rho) or c_rho <= 0:
                            raise ValueError("密度必须 > 0")
                    except Exception as exc:
                        raise ValueError(f"Link {target.name} USD 导出自定义密度无效: {exc}")
                elif "material" in upd and upd.get("material") != prev.get("material"):
                    c_rho = float(rho_def)
                else:
                    try:
                        c_rho = float(prev.get("density_kg_m3") or rho_def)
                    except Exception:
                        c_rho = float(rho_def)
                m_raw = upd.get("mass_kg", prev.get("mass_kg"))
                if m_raw is not None and str(m_raw).strip() != "":
                    try:
                        c_m = float(m_raw)
                        if not math.isfinite(c_m) or c_m <= 0:
                            raise ValueError("质量必须 > 0")
                    except Exception as exc:
                        raise ValueError(f"Link {target.name} USD 导出自定义质量无效: {exc}")
                else:
                    c_m = None
                cur_bodies[target.id] = {"material": c_mat, "density_kg_m3": c_rho, "mass_kg": c_m}
            cur["bodies"] = cur_bodies
            cur["config"] = self._cfg_subset(cfg_full)
            ux["custom"] = cur
            ux_changed = True
        if ux_changed:
            phys_raw["usd_export"] = ux
            self.mech.meta["physics"] = phys_raw

        if self.model is not None:
            # 物理参数变化不影响运动学，但清空可能过期的缓存
            pass
        out = self.physics_payload()
        out["updated"] = changed
        return out

    # ------------------------------------------------------------------
    # 运动动画：起点 → 终点 · 平均速度 · 插补轨迹
    # ------------------------------------------------------------------
    def _frame_payload(self, model: KinematicModel, q: np.ndarray, poses=None, jf=None) -> dict:
        if poses is None:
            poses = model.forward(q)
        if jf is None:
            jf = model.joint_frames(q, poses)
        ee = poses[self.ee_id]
        ce = model.closure_errors(q, poses)
        c_pos_mm = float(ce["closure_pos_max_m"]) * 1000.0
        c_rot_deg = math.degrees(float(ce["closure_rot_max_rad"]))
        drv = [
            {"joint_id": d["joint_id"], "name": d["name"], "value": d["value"], "unit": d["unit"], "si": d["si"]}
            for d in self.driver_values_si(q)
        ]
        return {
            "q": [float(x) for x in q],
            "driver_values": drv,
            "body_poses": {bid: _pose_list(poses[bid]) for bid in model.active_bodies},
            "joint_frames": jf,
            "ee_pos_mm": [float(x) * 1000.0 for x in ee[:3, 3]],
            "ee_rpy_deg": [math.degrees(float(x)) for x in rot_to_rpy(ee[:3, :3])],
            "closure_pos_max_mm": c_pos_mm,
            "closure_rot_max_deg": c_rot_deg,
            "closure": {"pos_max_mm": c_pos_mm, "rot_max_deg": c_rot_deg},
        }

    def _joint_step_q(self, model: KinematicModel, q0, q1, s, q_prev, driver_idx, driver_ids):
        if driver_idx:
            vals = [float(q0[i] + (q1[i] - q0[i]) * s) for i in driver_idx]
            res = model.solve_fk(q_prev, driver_ids, vals, max_iter=120)
            if res.get("status") != "ok":
                res = model.solve_fk(q_prev, driver_ids, vals, max_iter=260)
            if res.get("status") != "ok":
                raise ValueError(
                    f"关节/驱动空间插补在第 s={s:.3f} 帧正解未收敛（"
                    f"闭环残差 {res.get('closure_pos_max_mm', 0.0):.4f} mm）；"
                    "可能跨越奇异位形或驱动限位，请减小起终点距离或改用其它插补方式。"
                )
            return np.asarray(res["q"], dtype=float)
        qlin = q0 + (q1 - q0) * s
        res = model.project_closure(qlin, max_iter=120)
        qn = np.asarray(res["q"], dtype=float)
        ce = model.closure_errors(qn)
        if ce["closure_pos_max_m"] > 2e-5 or ce["closure_rot_max_rad"] > 2e-4:
            raise ValueError(f"无驱动件时关节空间投影在第 s={s:.3f} 帧未收敛；请设置驱动件。")
        return qn

    def plan_animation(
        self,
        q_start=None,
        q_target=None,
        speed_mm_s: float = 20.0,
        fps: int = 30,
        mode: str = "joint",
        duration_s: Optional[float] = None,
        max_frames: int = 360,
    ) -> dict:
        """生成起点→终点的运动动画轨迹（闭环逐帧插补），不改变当前会话位形。"""
        model = self._require_ready()
        mode = str(mode or "joint").lower()
        if mode not in ("joint", "cartesian"):
            raise ValueError("插补方式只能是 joint（驱动/关节空间线性）或 cartesian（笛卡尔直线+姿态插值）")
        try:
            fps_i = int(round(float(fps)))
        except Exception:
            fps_i = 30
        fps_i = max(5, min(120, fps_i))
        try:
            max_frames = int(max_frames)
        except Exception:
            max_frames = 360
        max_frames = max(2, min(1200, max_frames))
        q0 = self.q.copy() if q_start is None else np.asarray(q_start, dtype=float).reshape(-1)
        q1 = self.q.copy() if q_target is None else np.asarray(q_target, dtype=float).reshape(-1)
        if len(q0) != model.nq or len(q1) != model.nq:
            raise ValueError(f"起/终点关节向量长度必须为 {model.nq}")
        if not (np.all(np.isfinite(q0)) and np.all(np.isfinite(q1))):
            raise ValueError("起/终点关节向量包含非有限值")
        for label, qq in (("起点", q0), ("终点", q1)):
            ce = model.closure_errors(qq)
            if ce["closure_pos_max_m"] > 5e-5 or ce["closure_rot_max_rad"] > 5e-4:
                raise ValueError(
                    f"{label}位形不满足闭环约束（{ce['closure_pos_max_m']*1000:.4f} mm / "
                    f"{math.degrees(ce['closure_rot_max_rad']):.4f}°）"
                )
        if float(np.max(np.abs(q1 - q0))) < 1e-9:
            raise ValueError("起点与终点位形相同，请先移动机构或重新捕获目标位姿")

        warnings: list[str] = []
        driver_ids = [d for d in self.drivers if d in model.joint_slices]
        driver_idx = [int(model.joint_slices[d].start) for d in driver_ids]
        start_frame = self._frame_payload(model, q0)
        end_frame = self._frame_payload(model, q1)

        def _make_cart_T(s: float) -> np.ndarray:
            T0 = model.forward(q0)[self.ee_id]
            T1 = model.forward(q1)[self.ee_id]
            p = T0[:3, 3] * (1.0 - s) + T1[:3, 3] * s
            Rrel = T0[:3, :3].T @ T1[:3, :3]
            R = T0[:3, :3] @ rot_exp(rot_log(Rrel) * s)
            return make_T(R, p)

        def _path_ee_points(n_preview: int, cart: bool) -> list[np.ndarray]:
            pts = []
            q_prev = q0.copy()
            for i in range(n_preview):
                s = i / max(1, n_preview - 1)
                if i == 0:
                    q_cur = q0
                elif i == n_preview - 1:
                    q_cur = q1
                elif cart:
                    Ts = _make_cart_T(s)
                    res = model.solve_ik(q_prev, Ts, respect_limits=True, max_iter=100)
                    ok = res.get("status") in ("ok", "ok_limit") and res.get("pos_error_m", 1) < 2e-4
                    if not ok:
                        raise ValueError(
                            f"笛卡尔插补在第 s={s:.3f} 帧 IK 未收敛（位置误差 {res.get('pos_error_m', 0)*1000:.3f} mm）；"
                            "该机构末端可达流形可能不是全 6 维笛卡尔空间，请改用「驱动/关节空间线性」插补。"
                        )
                    q_cur = np.asarray(res["q"], dtype=float)
                else:
                    q_cur = self._joint_step_q(model, q0, q1, s, q_prev, driver_idx, driver_ids)
                q_prev = np.asarray(q_cur, dtype=float)
                pts.append(model.forward(q_cur)[self.ee_id][:3, 3].copy())
            return pts

        def _path_length_mm(pts: list[np.ndarray]) -> float:
            if len(pts) < 2:
                return 0.0
            return float(sum(float(np.linalg.norm(pts[i + 1] - pts[i])) for i in range(len(pts) - 1)) * 1000.0)

        # 1) 预览轨迹估计末端路径长度（用于由平均速度换算时长）
        try:
            preview_pts = _path_ee_points(25, mode == "cartesian")
        except ValueError:
            raise
        path_preview_mm = _path_length_mm(preview_pts)

        # 2) 时长：用户给 duration_s 优先；否则 duration = 路径长度 / 平均速度
        dur_override = None
        if duration_s is not None and duration_s != "":
            try:
                dur_override = float(duration_s)
                if not math.isfinite(dur_override) or dur_override <= 0:
                    raise ValueError
            except Exception:
                raise ValueError("时长必须是 > 0 的数字（或留空/0 使用平均速度）")
        if dur_override is not None:
            duration = dur_override
        else:
            try:
                spd = float(speed_mm_s)
                if not math.isfinite(spd) or spd <= 0:
                    raise ValueError
            except Exception:
                raise ValueError("平均速度必须是 > 0 的数字（单位 mm/s）")
            if path_preview_mm > 0.05:
                duration = path_preview_mm / spd
                if duration < 0.2:
                    duration = 0.2
                    warnings.append(f"按速度 {spd:g} mm/s 计算时长过短，已钳制为 0.2 s")
                elif duration > 30.0:
                    duration = 30.0
                    warnings.append(f"按速度 {spd:g} mm/s 计算时长超过 30 s，已钳制为 30 s")
            else:
                # 末端原点几乎不动（例如绕末端自身转轴纯转动）：退化为 1 s 并提示
                duration = 1.0
                warnings.append("末端位置轨迹长度接近 0（可能为纯转动），无法由 mm/s 换算出时长，已使用 1.0 s；可手动指定时长。")

        n_frames = max(2, min(max_frames, int(round(duration * fps_i)) + 1))
        if int(round(duration * fps_i)) + 1 > max_frames:
            warnings.append(f"帧数超过上限 {max_frames}，已截断为 {n_frames} 帧（有效帧率 {((n_frames-1)/duration):.1f} fps）")
        effective_fps = (n_frames - 1) / duration if duration > 0 else float(fps_i)

        # 3) 逐帧生成闭环轨迹
        frames: list[dict] = []
        q_prev = q0.copy()
        ee_points: list[np.ndarray] = []
        for i in range(n_frames):
            s = i / (n_frames - 1)
            if i == 0:
                q_cur = q0.copy()
            elif i == n_frames - 1:
                q_cur = q1.copy()
            elif mode == "cartesian":
                Ts = _make_cart_T(s)
                res = model.solve_ik(q_prev, Ts, respect_limits=True, max_iter=150)
                ok = res.get("status") in ("ok", "ok_limit") and res.get("pos_error_m", 1) < 2e-4
                if not ok:
                    raise ValueError(
                        f"笛卡尔插补第 {i + 1}/{n_frames} 帧 IK 未收敛（位置误差 {res.get('pos_error_m', 0)*1000:.3f} mm）；"
                        "建议改用「驱动/关节空间线性」插补。"
                    )
                q_cur = np.asarray(res["q"], dtype=float)
            else:
                q_cur = self._joint_step_q(model, q0, q1, s, q_prev, driver_idx, driver_ids)
            q_prev = np.asarray(q_cur, dtype=float)
            chk = self._constraint_check_payload(q=q_cur, use_cache=False)
            if not chk.get("ok", True):
                raise ValueError(
                    f"动画轨迹第 {i + 1}/{n_frames} 帧（s={s:.3f}）{chk.get('message', '螺旋约束秩异常')}；"
                    "已中止生成，请调整起点/终点或插补方式避开该位形。"
                )
            poses = model.forward(q_cur)
            jf = model.joint_frames(q_cur, poses)
            fr = self._frame_payload(model, q_cur, poses, jf)
            fr["index"] = i
            fr["t"] = float(s * duration)
            fr["s"] = float(s)
            frames.append(fr)
            ee_points.append(poses[self.ee_id][:3, 3].copy())

        path_len_mm = _path_length_mm(ee_points)
        avg_speed = path_len_mm / duration if duration > 0 else 0.0
        max_closure_pos_mm = max((fr["closure_pos_max_mm"] for fr in frames), default=0.0)
        max_closure_rot_deg = max((fr["closure_rot_max_deg"] for fr in frames), default=0.0)
        if dur_override is None:
            # 用最终采样路径校正显示速度
            try:
                spd_req = float(speed_mm_s)
            except Exception:
                spd_req = avg_speed
            # 路径长度会随采样细化略有修正；若与目标速度偏差明显，提示
            if path_len_mm > 0.05 and abs(avg_speed - spd_req) / max(spd_req, 1e-9) > 0.18:
                warnings.append(
                    f"实际末端平均速度 {avg_speed:.2f} mm/s 与设定 {spd_req:.2f} mm/s 有差异（由轨迹采样离散化/时长钳制导致）"
                )
        # 驱动值速度（用于评估各轴快慢）
        driver_speed = []
        for k, jid in enumerate(driver_ids):
            j = model.joint_map[jid]
            vals0 = start_frame["driver_values"][k]["value"] if k < len(start_frame["driver_values"]) else 0.0
            vals1 = end_frame["driver_values"][k]["value"] if k < len(end_frame["driver_values"]) else 0.0
            unit = start_frame["driver_values"][k]["unit"] if k < len(start_frame["driver_values"]) else ""
            driver_speed.append(
                {
                    "joint_id": jid, "name": j.name, "delta": vals1 - vals0,
                    "avg_speed": (vals1 - vals0) / duration if duration > 0 else 0.0,
                    "unit_per_s": f"{unit}/s" if unit else "1/s",
                }
            )
        return sanitize(
            {
                "ok": True,
                "mode": mode,
                "fps": float(effective_fps),
                "duration_s": float(duration),
                "frame_count": len(frames),
                "path_length_mm": float(path_len_mm),
                "avg_speed_mm_s": float(avg_speed),
                "start": {
                    "ee_pos_mm": start_frame["ee_pos_mm"],
                    "ee_rpy_deg": start_frame["ee_rpy_deg"],
                    "q": start_frame["q"],
                    "driver_values": start_frame["driver_values"],
                },
                "target": {
                    "ee_pos_mm": end_frame["ee_pos_mm"],
                    "ee_rpy_deg": end_frame["ee_rpy_deg"],
                    "q": end_frame["q"],
                    "driver_values": end_frame["driver_values"],
                },
                "driver_speed": driver_speed,
                "max_closure_pos_mm": float(max_closure_pos_mm),
                "max_closure_rot_deg": float(max_closure_rot_deg),
                "warnings": warnings,
                "frames": frames,
            }
        )

    # ------------------------------------------------------------------
    # 运动动画（录制路径）：滑块录制路点 → 多项式路径拟合 × 多项式速度时间律
    # ------------------------------------------------------------------
    @staticmethod
    def _poly_eval(coeffs: np.ndarray, u):
        """按幂次基 c0 + c1·u + c2·u² + … 求值（向量化，coeffs 升幂）。"""
        u = np.asarray(u, dtype=float)
        out = np.zeros_like(u)
        for c in coeffs[::-1]:
            out = out * u + c
        return out

    @staticmethod
    def _weighted_polyfit(u: np.ndarray, y: np.ndarray, deg: int, w: np.ndarray) -> np.ndarray:
        """加权最小二乘多项式拟合（升幂系数），用于把录制路点拟合成参数 u 的光滑路径。"""
        V = np.vander(u, deg + 1, increasing=True)
        coef, *_ = np.linalg.lstsq(V * w[:, None], y * w, rcond=None)
        return np.asarray(coef, dtype=float)

    @staticmethod
    def _pchip_slopes(u: np.ndarray, y: np.ndarray) -> np.ndarray:
        """Fritsch–Carlson 保形三次 Hermite（PCHIP）节点导数。

        对每个区间 [u_k, u_{k+1}] 使用三次 Hermite 多项式，导数取保形加权调和平均：
        - 相邻割线异号（局部极值/折返点）→ 导数置 0，保证不越过录制路点（不过冲、不放大关节）；
        - 同号 → w1/w2 加权调和平均，比普通样条更“保形”，且 C1 连续。
        """
        u = np.asarray(u, dtype=float)
        y = np.asarray(y, dtype=float)
        n = int(len(u))
        if n < 2:
            return np.zeros(n)
        h = np.diff(u)
        dl = np.diff(y) / h
        if n == 2:
            return np.array([dl[0], dl[0]], dtype=float)
        d = np.zeros(n, dtype=float)
        for k in range(1, n - 1):
            a, b = dl[k - 1], dl[k]
            if a * b > 0.0:
                w1 = 2.0 * h[k] + h[k - 1]
                w2 = h[k] + 2.0 * h[k - 1]
                d[k] = (w1 + w2) / (w1 / a + w2 / b)
        # 端点：三点单侧公式 + 保形限幅（scipy PCHIP 同款）
        def _end(h0: float, h1: float, d0: float, d1: float) -> float:
            if h0 + h1 <= 0.0:
                return 0.0
            s = ((2.0 * h0 + h1) * d0 - h0 * d1) / (h0 + h1)
            if s * d0 <= 0.0:
                return 0.0
            if d0 * d1 <= 0.0 and abs(s) > 3.0 * abs(d0):
                return 3.0 * d0
            return s
        d[0] = _end(h[0], h[1], dl[0], dl[1])
        d[-1] = _end(h[-1], h[-2], dl[-1], dl[-2])
        return d

    @staticmethod
    def _pchip_eval(u: np.ndarray, y: np.ndarray, d: np.ndarray, uq):
        """分段三次 Hermite 多项式求值：节点 (u, y, d) 上严格过点，支持标量/数组。"""
        uq_arr = np.asarray(uq, dtype=float)
        uv = np.clip(uq_arr, u[0], u[-1])
        k = np.searchsorted(u, uv, side="right") - 1
        k = np.clip(k, 0, len(u) - 2)
        h = u[k + 1] - u[k]
        t = (uv - u[k]) / np.where(h > 0.0, h, 1.0)
        t2 = t * t
        t3 = t2 * t
        y0 = y[k]
        y1 = y[k + 1]
        d0 = d[k]
        d1 = d[k + 1]
        return ((2.0 * t3 - 3.0 * t2 + 1.0) * y0 + (t3 - 2.0 * t2 + t) * h * d0
                + (-2.0 * t3 + 3.0 * t2) * y1 + (t3 - t2) * h * d1)

    def plan_recorded_animation(
        self,
        waypoints,
        fps: int = 30,
        poly_degree: int = 5,
        speed_law: str = "const",
        speed_mm_s: float = 20.0,
        duration_s: Optional[float] = None,
        law_params: Optional[dict] = None,
        max_frames: int = 720,
        path_mode: str = "spline",
    ) -> dict:
        """录制路点 → 驱动空间多项式路径 P(u) × 多项式速度时间律 s(τ) → 逐帧闭环 FK。

        路径（几何）与速度（时间）解耦：
            q_d(t) = P_d( s(τ) )，τ = t/T ∈ [0,1]，u = s(τ) ∈ [0,1]
        路径 P_d 有两种：
        - ``spline``（默认，分段三次多项式 / PCHIP 保形 Hermite 样条）：按末端弧长参数化 u_k 逐段
          插值全部录制路点，严格经过每个路点、C1 连续、不过冲——可完整还原多段往复/折返动作；
        - ``global``（全局单多项式）：对全部路点做一次加权最小二乘拟合（旧行为），只有单次平滑
          扫掠类动作才拟合得住，多段动作会被平均成很小的摆动（因此仅作为兼容选项保留）。
        s(τ) 由速度多项式 v(τ) 的归一化积分给出（匀速 / 线性 v0→v1 / 三次 S 曲线 / 五次 S 曲线 / 自定义 c0..c3）。
        每帧以驱动值调用闭环正解 solve_fk 求出所有构件位姿，保证严格满足闭链约束。
        """
        model = self._require_ready()
        law = str(speed_law or "const").lower()
        if law not in ("const", "linear", "cubic", "quintic", "custom"):
            raise ValueError("速度时间律只能是 const / linear / cubic / quintic / custom")
        pm = str(path_mode or "spline").strip().lower()
        if pm in ("spline", "pchip", "piecewise", "hermite"):
            pm = "spline"
        elif pm in ("global", "poly", "global_poly", "global-poly"):
            pm = "global"
        else:
            raise ValueError("路径拟合方式只能是 spline（分段三次保形多项式）或 global（全局单多项式）")
        law_params = dict(law_params or {})
        try:
            fps_i = int(round(float(fps)))
        except Exception:
            fps_i = 30
        fps_i = max(5, min(120, fps_i))
        try:
            max_frames = int(max_frames)
        except Exception:
            max_frames = 360
        max_frames = max(2, min(1200, max_frames))

        # 1) 路点解码、闭环校核与相邻去重
        if not isinstance(waypoints, (list, tuple)) or len(waypoints) < 2:
            raise ValueError("录制路点不足 2 个：请先点「开始录制」，拖动驱动滑块移动机构后再停止")
        qs: list[np.ndarray] = []
        for k, wp in enumerate(waypoints):
            qk = wp.get("q") if isinstance(wp, dict) else wp
            try:
                qv = np.asarray(qk, dtype=float).reshape(-1)
            except Exception:
                raise ValueError(f"第 {k + 1} 个录制路点数据格式无效")
            if qv.size != model.nq:
                raise ValueError(f"第 {k + 1} 个录制路点关节向量长度 {qv.size} ≠ {model.nq}")
            if not np.all(np.isfinite(qv)):
                raise ValueError(f"第 {k + 1} 个录制路点包含非有限值")
            ce = model.closure_errors(qv)
            if ce["closure_pos_max_m"] > 5e-5 or ce["closure_rot_max_rad"] > 5e-4:
                # 录制采样来自正解，误差通常极小；若略超阈值先投影回闭环流形再复核
                try:
                    pr = model.project_closure(qv, max_iter=60)
                    qp = np.asarray(pr["q"], dtype=float)
                    ce2 = model.closure_errors(qp)
                except Exception:
                    ce2 = None
                if ce2 is not None and ce2["closure_pos_max_m"] <= 5e-5 and ce2["closure_rot_max_rad"] <= 5e-4:
                    qv = qp
                else:
                    raise ValueError(
                        f"第 {k + 1} 个录制路点不满足闭环约束（{ce['closure_pos_max_m'] * 1000:.4f} mm / "
                        f"{math.degrees(ce['closure_rot_max_rad']):.4f}°），请重新录制"
                    )
            qs.append(qv)
        recorded_count = len(qs)
        dedup = [qs[0]]
        for qv in qs[1:]:
            if float(np.max(np.abs(qv - dedup[-1]))) > 1e-7:
                dedup.append(qv)
        qs = dedup
        M = len(qs)
        if M < 2:
            raise ValueError("录制路点去重后不足 2 个（机构几乎没有移动）：请录制时拖动滑块改变位形")

        driver_ids = [d for d in self.drivers if d in model.joint_slices]
        driver_idx = [int(model.joint_slices[d].start) for d in driver_ids]
        if not driver_ids:
            raise ValueError("多项式路径拟合需要至少 1 个驱动件：请先在「平台与驱动」中设置驱动件")
        q_lo = [float(model.q_lower[i]) for i in driver_idx]
        q_hi = [float(model.q_upper[i]) for i in driver_idx]
        warnings: list[str] = []

        # 2) 路径参数 u_k：优先按末端参考点累计弧长；末端几乎不动（纯转动）时退回驱动空间归一化弦长
        ee_pts = [model.forward(qv)[self.ee_id][:3, 3] for qv in qs]
        ee_seg = [float(np.linalg.norm(ee_pts[k + 1] - ee_pts[k])) for k in range(M - 1)]
        ee_chord = float(sum(ee_seg))
        drv_mat = np.array([[q[i] for i in driver_idx] for q in qs], dtype=float)
        drv_span = [max(float(np.max(drv_mat[:, c]) - np.min(drv_mat[:, c])), 1e-9) for c in range(len(driver_idx))]
        param_source = "ee_arc"
        if ee_chord > 1e-6:
            seg = list(ee_seg)
            for k in range(M - 1):
                if seg[k] <= 1e-12:
                    # 末端瞬时不动（换构型）：用驱动空间归一化距离补一个极小增量，避免 u_k 重复
                    dsc = math.sqrt(sum(((drv_mat[k + 1, c] - drv_mat[k, c]) / drv_span[c]) ** 2 for c in range(len(driver_idx))))
                    seg[k] = max(1e-9, 1e-3 * ee_chord * dsc)
            cum = np.concatenate([[0.0], np.cumsum(seg)])
            u_k = cum / cum[-1]
        else:
            param_source = "driver_chord"
            dseg = []
            for k in range(M - 1):
                dsc = math.sqrt(sum(((drv_mat[k + 1, c] - drv_mat[k, c]) / drv_span[c]) ** 2 for c in range(len(driver_idx))))
                dseg.append(max(dsc, 1e-12))
            cum = np.concatenate([[0.0], np.cumsum(dseg)])
            u_k = cum / cum[-1]
            warnings.append("录制路径中末端参考点位置几乎不变（可能为纯转动机构），路径参数 u 已改用驱动空间归一化弧长定义。")

        # 3) 路径 P(u)：spline = 分段三次多项式（PCHIP 保形 Hermite，逐段过全部录制路点）；
        #              global = 全局单多项式（旧行为：一次最小二乘拟合，多段动作会被平均掉）
        drv_y = [np.array([q[i] for q in qs], dtype=float) for i in driver_idx]
        coeffs: list[np.ndarray] = []
        sp_y: list[np.ndarray] = []
        sp_d: list[np.ndarray] = []
        fit_per: list[dict] = []
        deg = 3
        if pm == "spline":
            for c, i in enumerate(driver_idx):
                y = drv_y[c]
                d = self._pchip_slopes(u_k, y)
                sp_y.append(y)
                sp_d.append(d)
                j = model.joint_map[driver_ids[c]]
                fit_per.append({
                    "joint_id": driver_ids[c], "name": j.name, "max_err": 0.0,
                    "unit": "deg" if j.type == "revolute" else "mm",
                    "coeffs": None, "segments": int(M - 1),
                })
        else:
            try:
                deg_req = int(poly_degree)
            except Exception:
                deg_req = 5
            deg = max(1, min(deg_req, M - 1, 15))
            if deg < deg_req:
                warnings.append(f"录制路点仅 {M} 个，多项式阶数由 {deg_req} 自动降为 {deg}（阶数 ≤ 路点数 − 1）")
            w = np.ones(M)
            w[0] = 30.0
            w[-1] = 30.0
            bad_fit: list[str] = []
            for c, i in enumerate(driver_idx):
                y = drv_y[c]
                cf = self._weighted_polyfit(u_k, y, deg, w)
                coeffs.append(cf)
                err = np.abs(self._poly_eval(cf, u_k) - y)
                j = model.joint_map[driver_ids[c]]
                if j.type == "revolute":
                    e_show = float(np.max(err) * 180.0 / math.pi)
                    unit = "deg"
                    cf_show = [float(x * 180.0 / math.pi) for x in cf]
                    rng = float(np.max(y) - np.min(y)) * 180.0 / math.pi
                else:
                    e_show = float(np.max(err) * 1000.0)
                    unit = "mm"
                    cf_show = [float(x * 1000.0) for x in cf]
                    rng = float(np.max(y) - np.min(y)) * 1000.0
                fit_per.append({
                    "joint_id": driver_ids[c], "name": j.name, "max_err": e_show, "unit": unit,
                    "coeffs": cf_show, "range": rng,
                })
                if e_show > max(1.0, 0.10 * rng):
                    bad_fit.append(f"{j.name} 最大偏差 {e_show:.2f} {unit}（录制行程 {rng:.2f} {unit}）")
            if bad_fit:
                warnings.append(
                    f"全局 {deg} 阶多项式无法跟随录制路径：{'；'.join(bad_fit)}。"
                    "多段/往复动作会被平均成很小的摆动（动作严重简化）；请把「路径拟合方式」改为「分段三次多项式（保形样条）」以完整还原录制动作。"
                )

        # 4) 速度时间律 s(τ)（速度多项式 v(τ) 的归一化积分）与时长 T
        law_info: dict = {"type": law}
        v0 = v1 = 0.0
        c4 = [1.0, 0.0, 0.0, 0.0]
        integral = 1.0
        if law == "linear":
            def _num(key, fb=0.0):
                try:
                    vv = float(law_params.get(key, fb))
                    return vv if math.isfinite(vv) else fb
                except Exception:
                    return fb
            v0 = max(0.0, _num("v0_mm_s", 0.0))
            v1 = max(0.0, _num("v1_mm_s", 0.0))
            if v0 + v1 <= 1e-9:
                raise ValueError("线性速度多项式需要 起速 v₀ 与 末速 v₁ 不同时为 0（单位 mm/s）")
            law_info.update({"v0_mm_s": float(v0), "v1_mm_s": float(v1)})
        elif law == "custom":
            cc = law_params.get("coeffs", law_params.get("c", [1, 0, 0, 0]))
            try:
                c4 = [float(x) for x in list(cc)[:4]]
            except Exception:
                raise ValueError("自定义速度多项式系数 c₀..c₃ 必须是数字")
            while len(c4) < 4:
                c4.append(0.0)
            if not all(math.isfinite(x) for x in c4):
                raise ValueError("自定义速度多项式系数包含非有限值")
            integral = c4[0] + c4[1] / 2.0 + c4[2] / 3.0 + c4[3] / 4.0
            if integral <= 1e-9:
                raise ValueError(
                    "自定义速度多项式积分 ∫₀¹ v(τ)dτ 必须 > 0（当前为 %.4g），否则无法沿录制路径正向运动" % integral
                )
            law_info.update({"coeffs": [float(x) for x in c4], "integral": float(integral)})

        def _shape_s(tau):
            t = np.clip(np.asarray(tau, dtype=float), 0.0, 1.0)
            if law == "const":
                return t
            if law == "linear":
                return (2.0 * v0 * t + (v1 - v0) * t * t) / (v0 + v1)
            if law == "cubic":
                return t * t * (3.0 - 2.0 * t)
            if law == "quintic":
                return t * t * t * (10.0 + t * (-15.0 + 6.0 * t))
            num = c4[0] * t + c4[1] * t ** 2 / 2.0 + c4[2] * t ** 3 / 3.0 + c4[3] * t ** 4 / 4.0
            return num / integral

        # 速度形状采样（相对平均速度的倍率），用于报告与峰值提示
        tg = np.linspace(0.0, 1.0, 201)
        if law == "const":
            vg = np.ones_like(tg)
            denom_v = 1.0
            law_label, law_formula = "匀速（常数速度）", "v(t)=v̄，s(τ)=τ（τ=t/T）"
        elif law == "linear":
            vg = v0 + (v1 - v0) * tg
            denom_v = 0.5 * (v0 + v1)
            law_label, law_formula = "线性速度多项式（起速 v₀ → 末速 v₁）", "v(τ)=v₀+(v₁−v₀)τ；T=2L/(v₀+v₁)"
        elif law == "cubic":
            vg = 6.0 * tg * (1.0 - tg)
            denom_v = 1.0
            law_label, law_formula = "三次多项式时间律（S 曲线）", "s(τ)=3τ²−2τ³；v(τ)=6v̄·τ(1−τ)，峰值 1.5v̄"
        elif law == "quintic":
            vg = 30.0 * tg * tg * (1.0 - tg) ** 2
            denom_v = 1.0
            law_label, law_formula = "五次多项式时间律（平滑 S 曲线）", "s(τ)=10τ³−15τ⁴+6τ⁵；v(τ)=30v̄·τ²(1−τ)²，峰值 1.875v̄"
        else:
            vg = c4[0] + c4[1] * tg + c4[2] * tg ** 2 + c4[3] * tg ** 3
            denom_v = integral
            law_label, law_formula = (
                "自定义速度多项式 v(τ)=c₀+c₁τ+c₂τ²+c₃τ³",
                "s(τ)=∫₀^τv dτ / ∫₀¹v dτ；v̄ 为「平均速度」，实际 v(t)=v̄·v(τ)/∫₀¹v dτ",
            )
        vr = vg / denom_v
        law_info.update({
            "label": law_label, "formula": law_formula,
            "v_ratio": {
                "start": float(vr[0]), "end": float(vr[-1]),
                "peak": float(np.max(vr)), "min": float(np.min(vr)),
            },
        })
        if law == "custom" and float(np.min(vr)) < -1e-9:
            warnings.append("自定义速度多项式在部分时间区间为负 → 该区间沿路径回退（往复运动）")

        # 5) 路径长度预览（沿路径均匀采样闭环 FK），用于换算时长
        #    spline 多动作折线必须比 33 点更密采样，否则会漏掉往复段、低估路径长导致时长过短
        def _eval_drivers(u_val: float):
            vals: list[float] = []
            clamped: list[int] = []
            for c in range(len(driver_idx)):
                if pm == "spline":
                    v = float(self._pchip_eval(u_k, sp_y[c], sp_d[c], np.array([u_val]))[0])
                else:
                    v = float(self._poly_eval(coeffs[c], np.array([u_val]))[0])
                lo, hi = q_lo[c], q_hi[c]
                if np.isfinite(lo) and v < lo:
                    v = lo
                    clamped.append(c)
                if np.isfinite(hi) and v > hi:
                    v = hi
                    clamped.append(c)
                vals.append(v)
            return vals, clamped

        def _fk_at(u_val: float, q_seed: np.ndarray, max_iter: int = 120):
            vals, clamped = _eval_drivers(u_val)
            res = model.solve_fk(q_seed, driver_ids, vals, max_iter=max_iter)
            if res.get("status") != "ok":
                res = model.solve_fk(q_seed, driver_ids, vals, max_iter=260)
            return res, vals, clamped

        n_prev = 33 if pm == "global" else max(65, min(257, int(M)))
        prev_pts = []
        q_prev = qs[0].copy()
        for k in range(n_prev):
            uu = k / (n_prev - 1)
            if k == 0:
                q_cur = qs[0].copy()
            else:
                res, _v, _c = _fk_at(uu, q_prev, 100)
                if res.get("status") != "ok":
                    raise ValueError(
                        f"多项式路径在 u={uu:.3f} 处正解未收敛（闭环残差 {res.get('closure_pos_max_m', 0.0) * 1000:.4f} mm）；"
                        "可能多项式过冲或跨越奇异位形，请降低多项式阶数或重新录制更平滑的路径"
                    )
                q_cur = np.asarray(res["q"], dtype=float)
            q_prev = q_cur
            prev_pts.append(model.forward(q_cur)[self.ee_id][:3, 3].copy())

        def _plen_mm(pts) -> float:
            if len(pts) < 2:
                return 0.0
            return float(sum(float(np.linalg.norm(pts[i + 1] - pts[i])) for i in range(len(pts) - 1)) * 1000.0)

        path_preview_mm = _plen_mm(prev_pts)

        dur_override = None
        if duration_s is not None and duration_s != "":
            try:
                dur_override = float(duration_s)
                if not math.isfinite(dur_override) or dur_override <= 0:
                    raise ValueError
            except Exception:
                raise ValueError("时长必须是 > 0 的数字（或留空/0 使用平均速度）")

        if law == "linear" and dur_override is None:
            duration = 2.0 * path_preview_mm / (v0 + v1)
            if duration < 0.2:
                duration = 0.2
                warnings.append(f"按 v₀={v0:g} → v₁={v1:g} mm/s 计算时长过短，已钳制为 0.2 s")
            elif duration > 30.0:
                duration = 30.0
                warnings.append(f"按 v₀={v0:g} → v₁={v1:g} mm/s 计算时长超过 30 s，已钳制为 30 s")
        elif dur_override is not None:
            duration = dur_override
        else:
            try:
                spd = float(speed_mm_s)
                if not math.isfinite(spd) or spd <= 0:
                    raise ValueError
            except Exception:
                raise ValueError("平均速度必须是 > 0 的数字（单位 mm/s）")
            if path_preview_mm > 0.05:
                duration = path_preview_mm / spd
                if duration < 0.2:
                    duration = 0.2
                    warnings.append(f"按速度 {spd:g} mm/s 计算时长过短，已钳制为 0.2 s")
                elif duration > 30.0:
                    duration = 30.0
                    warnings.append(f"按速度 {spd:g} mm/s 计算时长超过 30 s，已钳制为 30 s")
            else:
                duration = 1.0
                warnings.append("录制路径末端位置长度接近 0（可能为纯转动），无法由 mm/s 换算出时长，已使用 1.0 s；可手动指定时长。")

        n_frames = max(2, min(max_frames, int(round(duration * fps_i)) + 1))
        if int(round(duration * fps_i)) + 1 > max_frames:
            warnings.append(f"帧数超过上限 {max_frames}，已截断为 {n_frames} 帧（有效帧率 {((n_frames - 1) / duration):.1f} fps）")
        effective_fps = (n_frames - 1) / duration if duration > 0 else float(fps_i)

        # 6) 逐帧生成：τ → u = s(τ) → 驱动多项式取值 → 闭环 FK → 帧载荷
        taus = np.linspace(0.0, 1.0, n_frames)
        raw_s = _shape_s(taus)
        if float(np.min(raw_s)) < -1e-6 or float(np.max(raw_s)) > 1.0 + 1e-6:
            warnings.append("路径参数 s(τ) 超出 [0, 1]（速度时间律含负速度区间），已钳制到路径首尾，避免多项式外推")
        us = np.clip(raw_s, 0.0, 1.0)
        frames: list[dict] = []
        q_prev = qs[0].copy()
        ee_points = []
        clamp_hits: dict[int, int] = {}
        for i in range(n_frames):
            tau = float(taus[i])
            uu = float(us[i])
            if i == 0:
                vals, clamped = _eval_drivers(uu)
                res = model.solve_fk(qs[0], driver_ids, vals, max_iter=200)
                if res.get("status") != "ok":
                    res = model.solve_fk(qs[0], driver_ids, vals, max_iter=400)
            elif i == n_frames - 1:
                res, vals, clamped = _fk_at(uu, q_prev, 200)
            else:
                res, vals, clamped = _fk_at(uu, q_prev, 120)
            if res.get("status") != "ok":
                msg = (
                    f"多项式轨迹第 {i + 1}/{n_frames} 帧（τ={tau:.3f}，u={uu:.3f}）闭环正解未收敛"
                    f"（残差 {res.get('closure_pos_max_m', 0.0) * 1000:.4f} mm）；"
                    "请降低多项式阶数、检查驱动限位或重新录制更平滑的路径"
                )
                if i == 0:
                    msg = f"多项式轨迹起点闭环正解未收敛（残差 {res.get('closure_pos_max_m', 0.0) * 1000:.4f} mm）；请重新录制"
                elif i == n_frames - 1:
                    msg = f"多项式轨迹终点闭环正解未收敛（残差 {res.get('closure_pos_max_m', 0.0) * 1000:.4f} mm）；请降低多项式阶数或重新录制"
                raise ValueError(msg)
            q_cur = np.asarray(res["q"], dtype=float)
            q_cur[driver_idx] = np.asarray(vals, dtype=float)
            for c in set(clamped):
                clamp_hits[c] = clamp_hits.get(c, 0) + 1
            q_prev = q_cur
            chk = self._constraint_check_payload(q=q_cur, use_cache=False)
            if not chk.get("ok", True):
                raise ValueError(
                    f"多项式轨迹第 {i + 1}/{n_frames} 帧（τ={tau:.3f}）{chk.get('message', '螺旋约束秩异常')}；"
                    "已中止生成，请调整录制路径或降低多项式阶数。"
                )
            poses = model.forward(q_cur)
            jf = model.joint_frames(q_cur, poses)
            fr = self._frame_payload(model, q_cur, poses, jf)
            fr["index"] = i
            fr["t"] = float(tau * duration)
            fr["s"] = tau
            fr["u"] = uu
            frames.append(fr)
            ee_points.append(poses[self.ee_id][:3, 3].copy())
        if clamp_hits:
            names = "、".join(model.joint_map[driver_ids[c]].name for c in sorted(clamp_hits))
            warnings.append(f"驱动 {names} 在轨迹中触及关节限位并已截断（多项式过冲），可能偏离录制路径；建议降低阶数或重新录制")

        path_len_mm = _plen_mm(ee_points)
        recorded_polyline_mm = float(ee_chord * 1000.0)
        if recorded_polyline_mm > 20.0 and (path_len_mm < 0.6 * recorded_polyline_mm or path_len_mm > 1.6 * recorded_polyline_mm):
            warnings.append(
                f"生成轨迹末端路径 {path_len_mm:.1f} mm 与录制折线 {recorded_polyline_mm:.1f} mm 差异较大，录制动作可能未被完整还原"
                + ("；请把「路径拟合方式」改为「分段三次多项式（保形样条）」" if pm == "global" else "；请检查录制路点是否过稀或包含奇异位形")
            )
        avg_speed = path_len_mm / duration if duration > 0 else 0.0
        max_closure_pos_mm = max((fr["closure_pos_max_mm"] for fr in frames), default=0.0)
        max_closure_rot_deg = max((fr["closure_rot_max_deg"] for fr in frames), default=0.0)

        # 速度设定校核提示
        if dur_override is None:
            if law == "linear":
                spd_req = 0.5 * (v0 + v1)
            else:
                try:
                    spd_req = float(speed_mm_s)
                except Exception:
                    spd_req = avg_speed
            if path_len_mm > 0.05 and abs(avg_speed - spd_req) / max(abs(spd_req), 1e-9) > 0.18:
                warnings.append(f"实际末端平均速度 {avg_speed:.2f} mm/s 与设定 {spd_req:.2f} mm/s 有差异（由采样离散化/时长钳制导致）")

        start_frame = frames[0]
        end_frame = frames[-1]
        driver_speed = []
        for k, jid in enumerate(driver_ids):
            j = model.joint_map[jid]
            vals0 = start_frame["driver_values"][k]["value"] if k < len(start_frame["driver_values"]) else 0.0
            vals1 = end_frame["driver_values"][k]["value"] if k < len(end_frame["driver_values"]) else 0.0
            unit = start_frame["driver_values"][k]["unit"] if k < len(start_frame["driver_values"]) else ""
            driver_speed.append({
                "joint_id": jid, "name": j.name, "delta": vals1 - vals0,
                "avg_speed": (vals1 - vals0) / duration if duration > 0 else 0.0,
                "unit_per_s": f"{unit}/s" if unit else "1/s",
            })

        return sanitize(
            {
                "ok": True,
                "mode": "poly",
                "fps": float(effective_fps),
                "duration_s": float(duration),
                "frame_count": len(frames),
                "path_length_mm": float(path_len_mm),
                "recorded_polyline_mm": float(recorded_polyline_mm),
                "avg_speed_mm_s": float(avg_speed),
                "start": {
                    "ee_pos_mm": start_frame["ee_pos_mm"],
                    "ee_rpy_deg": start_frame["ee_rpy_deg"],
                    "q": start_frame["q"],
                    "driver_values": start_frame["driver_values"],
                },
                "target": {
                    "ee_pos_mm": end_frame["ee_pos_mm"],
                    "ee_rpy_deg": end_frame["ee_rpy_deg"],
                    "q": end_frame["q"],
                    "driver_values": end_frame["driver_values"],
                },
                "driver_speed": driver_speed,
                "waypoint_count": int(M),
                "recorded_count": int(recorded_count),
                "path_mode": pm,
                "path_mode_label": ("分段三次多项式（PCHIP 保形 Hermite 样条）" if pm == "spline" else f"全局 {deg} 阶多项式"),
                "poly_segments": int(M - 1) if pm == "spline" else 1,
                "poly_degree": int(deg),
                "param_source": param_source,
                "fit_residual": {
                    "per_driver": fit_per,
                    "max_err": float(max((x["max_err"] for x in fit_per), default=0.0)),
                },
                "speed_law": law_info,
                "max_closure_pos_mm": float(max_closure_pos_mm),
                "max_closure_rot_deg": float(max_closure_rot_deg),
                "warnings": warnings,
                "frames": frames,
            }
        )

    # ------------------------------------------------------------------
    # 序列化
    # ------------------------------------------------------------------
    def _joint_values_payload(self, model: KinematicModel) -> dict:
        joint_values: dict[str, dict] = {}
        for j in self.mech.joints:
            if j.id in model.joint_map and j.dof > 0:
                sl = model.joint_slices[j.id]
                if j.type == "spherical":
                    vec = self.q[sl]
                    joint_values[j.id] = {
                        "type": j.type,
                        "dof": 3,
                        "si": [float(x) for x in vec],
                        "display": [float(x) for x in vec],
                        "unit": "rad-vec",
                        "lower": None,
                        "upper": None,
                    }
                else:
                    val = float(self.q[sl.start])
                    if j.type == "revolute":
                        disp, unit = math.degrees(val), "deg"
                        lo = math.degrees(j.lower) if np.isfinite(j.lower) else None
                        hi = math.degrees(j.upper) if np.isfinite(j.upper) else None
                    else:
                        disp, unit = val * 1000.0, "mm"
                        lo = j.lower * 1000.0 if np.isfinite(j.lower) else None
                        hi = j.upper * 1000.0 if np.isfinite(j.upper) else None
                    joint_values[j.id] = {
                        "type": j.type,
                        "dof": 1,
                        "si": val,
                        "display": disp,
                        "unit": unit,
                        "lower": lo,
                        "upper": hi,
                    }
            else:
                joint_values[j.id] = {"type": j.type, "dof": 0, "si": 0.0, "display": 0.0, "unit": ""}
        return joint_values

    def _target_payload(self) -> Optional[dict]:
        if self.target_T is None:
            return None
        return {
            "pose": _pose_list(self.target_T),
            "pos_mm": [float(x) * 1000.0 for x in self.target_T[:3, 3]],
            "rpy_deg": [math.degrees(float(x)) for x in rot_to_rpy(self.target_T[:3, :3])],
            "desc": self.target_desc,
        }

    @staticmethod
    def _closure_payload(ce: dict) -> dict:
        return {
            "pos_max_mm": ce["closure_pos_max_m"] * 1000.0,
            "rot_max_deg": math.degrees(ce["closure_rot_max_rad"]),
            "joints": ce.get("closure_joints", []),
        }

    def _dynamic_payload(self) -> dict:
        """仅包含随位形变化的动态字段（供实时拖动轻量刷新，不含网格/螺旋分析/静态拓扑）。"""
        model = self._require_ready()
        poses = model.forward(self.q)
        jf = model.joint_frames(self.q, poses)
        ce = model.closure_errors(self.q, poses)
        ee = poses[self.ee_id]
        return {
            "session_id": self.id,
            "stage": "ready",
            "q": [float(x) for x in self.q],
            "driver_values": self.driver_values_si(self.q),
            "joint_values": self._joint_values_payload(model),
            "body_poses": {bid: _pose_list(poses[bid]) for bid in model.active_bodies},
            "joint_frames": jf,
            "ee_pose": _pose_list(ee),
            "ee_pos_mm": [float(x) * 1000.0 for x in ee[:3, 3]],
            "ee_rpy_deg": [math.degrees(float(x)) for x in rot_to_rpy(ee[:3, :3])],
            "closure": self._closure_payload(ce),
            "target": self._target_payload(),
            "constraint_check": self._constraint_check_payload(),
        }

    def kinematics_envelope(self, include_analysis: bool = False) -> dict:
        """轻量实时响应包：不含网格/完整拓扑；可选附带螺旋理论分析（空闲刷新用）。"""
        state = self._dynamic_payload()
        analysis = None
        if include_analysis and self.stage == "ready":
            # 注：此处不再做「另一装配构型根」的随机种子勘探——空闲分析每次移动后都会调用，
            # 以前附带 ≤0.1 s 预算（实测 ~170-185 ms/次，多人/软件渲染环境下放大到秒级并占住会话锁）。
            # 缺失支路的补枚举统一由 /api/ik/branches（fast/full）负责。
            try:
                analysis = analyze_mechanism(self.model, self.q, self.drivers)
            except Exception as exc:
                self.warnings.append(f"螺旋理论分析失败: {exc}")
        return sanitize(
            {
                "lite": True,
                "session": state,
                "analysis": analysis,
                "ik": self.last_ik,
                "fk": self.last_fk,
                "trend": self.last_trend,
                "ik_branches": self.ik_branches_payload(),
            }
        )

    def _diagnostics_payload(self, model: KinematicModel) -> dict:
        """通用建模诊断：连通性、驱动数 vs 螺旋自由度、支持关节类型、被忽略刚体。"""
        visual = self.mech.visual_bodies()
        ignored = [b for b in visual if b.id not in model.active_set]
        dof_screw = len(getattr(self, "_dof_base_controls", []) or [])
        n_drv = len(self.drivers)
        issues: list[str] = []
        if ignored:
            issues.append(
                "以下刚体与静平台不连通，未参与运动学求解：" + "、".join(b.name for b in ignored[:6])
            )
        if dof_screw == 0:
            issues.append("螺旋理论分析未给出有效自由度通道：机构可能为刚性结构、闭环装配不满足约束或仅含固定副。")
        elif n_drv < dof_screw:
            issues.append(f"驱动数 {n_drv} < 螺旋自由度 {dof_screw}：欠驱动，动平台不能实现全部允许运动。")
        elif n_drv > dof_screw:
            issues.append(f"驱动数 {n_drv} > 螺旋自由度 {dof_screw}：冗余/过驱动，闭环约束下并非任意驱动组合都可达。")
        jtypes = sorted({j.type for j in model.joints})
        supported = {"fixed", "revolute", "prismatic", "spherical"}
        unknown = sorted(set(jtypes) - supported)
        if unknown:
            issues.append("存在未支持的关节类型：" + "、".join(unknown))
        return {
            "solver": "统一闭环约束残差 + 阻尼最小二乘（任意自由度 / 任意闭环拓扑）",
            "supported_joint_types": jtypes,
            "active_bodies": len(model.active_bodies),
            "total_bodies": len(visual),
            "ignored_bodies": [{"id": b.id, "name": b.name} for b in ignored],
            "dof_screw": int(dof_screw),
            "drivers_count": int(n_drv),
            "driver_match": bool(dof_screw > 0 and n_drv == dof_screw),
            "issues": issues,
            "note": "数值求解不承诺任意病态/奇异位形必收敛；请结合诊断、限位与无奇异起终点使用。",
        }

    def _state_payload(self, include_mesh: bool = True) -> dict:
        if self.stage == "step_config":
            return {
                "session_id": self.id,
                "name": self.name,
                "stage": "step_config",
                "source_type": "step",
                "source_path": self.source_path,
                "step": step_assembly_to_dict(self.step_asm) if self.step_asm else None,
                "step_config": self.step_config,
                "warnings": self.warnings,
            }
        model = self.model
        mech = self.mech
        if self.stage != "ready" or model is None or mech is None:
            return {"session_id": self.id, "name": self.name, "stage": self.stage}

        poses = model.forward(self.q)
        jf = model.joint_frames(self.q, poses)
        ce = model.closure_errors(self.q, poses)
        bodies = []
        for b in mech.bodies.values():
            if b.is_world:
                continue
            item = {
                "id": b.id,
                "name": b.name,
                "color": [float(c) for c in b.color],
                "rest_pose": _pose_list(b.rest_pose),
                "active": b.id in model.active_set,
                "is_base": b.id == self.base_id,
                "is_ee": b.id == self.ee_id,
            }
            if include_mesh and b.mesh is not None:
                item["mesh"] = b.mesh.pack()
            bodies.append(item)
        joints = []
        rest_poses = getattr(model, "rest_poses", {}) or {}
        for j in mech.joints:
            d = j.to_dict()
            d["active"] = j.id in model.joint_map
            d["is_driver"] = j.id in self.drivers
            d["parent_name"] = mech.bodies[j.body0].name if j.body0 in mech.bodies else j.body0
            d["child_name"] = mech.bodies[j.body1].name if j.body1 in mech.bodies else j.body1
            try:
                bp = rest_poses.get(j.body0)
                if bp is None and j.body0 in mech.bodies:
                    bp = mech.bodies[j.body0].rest_pose
                if bp is not None:
                    Tj = np.asarray(bp, dtype=float) @ j.T0
                else:
                    Tj = j.T0
                d["anchor_mm"] = [float(x) * 1000.0 for x in Tj[:3, 3]]
                axw = Tj[:3, :3] @ j.axis
                na = float(np.linalg.norm(axw))
                axw = axw / na if na > 1e-12 else np.array([0.0, 0.0, 1.0])
                d["axis_world"] = [float(x) for x in axw]
            except Exception:
                d["anchor_mm"] = [0.0, 0.0, 0.0]
                d["axis_world"] = [0.0, 0.0, 1.0]
            joints.append(d)

        # 关节当前值
        joint_values: dict[str, dict] = {}
        for j in mech.joints:
            if j.id in model.joint_map and j.dof > 0:
                sl = model.joint_slices[j.id]
                if j.type == "spherical":
                    vec = self.q[sl]
                    joint_values[j.id] = {
                        "type": j.type,
                        "dof": 3,
                        "si": [float(x) for x in vec],
                        "display": [float(x) for x in vec],
                        "unit": "rad-vec",
                        "lower": None,
                        "upper": None,
                    }
                else:
                    val = float(self.q[sl.start])
                    if j.type == "revolute":
                        disp, unit = math.degrees(val), "deg"
                        lo = math.degrees(j.lower) if np.isfinite(j.lower) else None
                        hi = math.degrees(j.upper) if np.isfinite(j.upper) else None
                    else:
                        disp, unit = val * 1000.0, "mm"
                        lo = j.lower * 1000.0 if np.isfinite(j.lower) else None
                        hi = j.upper * 1000.0 if np.isfinite(j.upper) else None
                    joint_values[j.id] = {
                        "type": j.type,
                        "dof": 1,
                        "si": val,
                        "display": disp,
                        "unit": unit,
                        "lower": lo,
                        "upper": hi,
                    }
            else:
                joint_values[j.id] = {"type": j.type, "dof": 0, "si": 0.0, "display": 0.0, "unit": ""}

        # 驱动候选（所有单自由度关节）
        driver_candidates = []
        for j in model.joints:
            if j.dof != 1:
                continue
            if j.type == "revolute":
                lo = math.degrees(j.lower) if np.isfinite(j.lower) else None
                hi = math.degrees(j.upper) if np.isfinite(j.upper) else None
                unit = "deg"
            else:
                lo = j.lower * 1000.0 if np.isfinite(j.lower) else None
                hi = j.upper * 1000.0 if np.isfinite(j.upper) else None
                unit = "mm"
            driver_candidates.append(
                {
                    "id": j.id,
                    "name": j.name,
                    "type": j.type,
                    "type_cn": JOINT_CN.get(j.type, j.type),
                    "unit": unit,
                    "lower": lo,
                    "upper": hi,
                }
            )

        ee = poses[self.ee_id]
        # ready 阶段保留 STEP 的 BRep 特征面（圆柱面 / 球面）：换算到所属刚体局部坐标系，
        # 供「选择过滤器 → 仅面」在建模 / 仿真阶段继续拾取与高亮（USD / URDF 无 BRep 面则为空）。
        ready_features: dict = {"features": [], "n_cylinders": 0, "n_spheres": 0}
        if self.step_asm is not None and self.step_config:
            try:
                origins = {
                    bid: (b.meta or {}).get("cad_origin_m", [0.0, 0.0, 0.0])
                    for bid, b in mech.bodies.items()
                }
                ready_features = list_body_local_features(self.step_asm, self.step_config, origins)
            except Exception as exc:
                self.warnings.append(f"ready 阶段特征面列表生成失败: {exc}")
        state = {
            "session_id": self.id,
            "name": self.name,
            "stage": "ready",
            "source_type": self.source_type,
            "source_path": self.source_path,
            "bodies": bodies,
            "joints": joints,
            "joint_values": joint_values,
            "base": self.base_id,
            "base_name": mech.bodies[self.base_id].name,
            "ee": self.ee_id,
            "ee_name": mech.bodies[self.ee_id].name,
            "drivers": list(self.drivers),
            "driver_candidates": driver_candidates,
            "driver_values": self.driver_values_si(self.q),
            "q": [float(x) for x in self.q],
            "nq": int(model.nq),
            "q_lower": [float(x) if np.isfinite(x) else None for x in model.q_lower],
            "q_upper": [float(x) if np.isfinite(x) else None for x in model.q_upper],
            "body_poses": {bid: _pose_list(poses[bid]) for bid in model.active_bodies},
            "rest_poses": {bid: _pose_list(model.rest_poses[bid]) for bid in model.active_bodies},
            "joint_frames": jf,
            "ee_pose": _pose_list(ee),
            "ee_pos_mm": [float(x) * 1000.0 for x in ee[:3, 3]],
            "ee_rpy_deg": [math.degrees(float(x)) for x in rot_to_rpy(ee[:3, :3])],
            "rest_ee_pos_mm": [float(x) * 1000.0 for x in model.rest_poses[self.ee_id][:3, 3]],
            "rest_ee_rpy_deg": [math.degrees(float(x)) for x in rot_to_rpy(model.rest_poses[self.ee_id][:3, :3])],
            "closure": {
                "pos_max_mm": ce["closure_pos_max_m"] * 1000.0,
                "rot_max_deg": math.degrees(ce["closure_rot_max_rad"]),
                "joints": ce.get("closure_joints", []),
            },
            "target": None
            if self.target_T is None
            else {
                "pose": _pose_list(self.target_T),
                "pos_mm": [float(x) * 1000.0 for x in self.target_T[:3, 3]],
                "rpy_deg": [math.degrees(float(x)) for x in rot_to_rpy(self.target_T[:3, :3])],
                "desc": self.target_desc,
            },
            "physics": self.physics_payload(),
            "diagnostics": self._diagnostics_payload(model),
            "constraint_check": self._constraint_check_payload(),
            "features": ready_features.get("features") or [],
            "feature_stats": {
                "n_cylinders": int(ready_features.get("n_cylinders") or 0),
                "n_spheres": int(ready_features.get("n_spheres") or 0),
            },
            "warnings": self.warnings,
        }
        return state

    def envelope(self, include_mesh: bool = True, extra: Optional[dict] = None) -> dict:
        state = self._state_payload(include_mesh=include_mesh)
        analysis = None
        if self.stage == "ready":
            try:
                analysis = analyze_mechanism(self.model, self.q, self.drivers)
            except Exception as exc:  # 分析失败不应阻断求解结果返回
                analysis = None
                self.warnings.append(f"螺旋理论分析失败: {exc}")
        env = {
            "session": state,
            "analysis": analysis,
            "ik": self.last_ik,
            "fk": self.last_fk,
            "trend": self.last_trend,
            "ik_branches": self.ik_branches_payload() if self.stage == "ready" else None,
        }
        if extra:
            env.update(extra)
        return sanitize(env)

    # ------------------------------------------------------------------
    # 导出
    # ------------------------------------------------------------------
    def export_usd(self) -> str:
        model = self._require_ready()
        _sync_world_pose(self.mech)
        name = f"model_{self.id}.usda"
        path = os.path.join(OUTPUT_DIR, name)
        mech_out, cfg_ov, src = self._usd_export_mech()
        if cfg_ov is not None:
            save_usd(mech_out, path, base_hint=self.base_id, ee_hint=self.ee_id, drivers_hint=self.drivers, physics=cfg_ov, physics_source=src)
        else:
            save_usd(self.mech, path, base_hint=self.base_id, ee_hint=self.ee_id, drivers_hint=self.drivers, physics_source=src)
        return name

    def build_report_markdown(self) -> str:
        model = self._require_ready()
        env = self.envelope(include_mesh=False)
        an = env.get("analysis") or {}
        st = env["session"]
        g = an.get("graph", {})
        p = an.get("platform", {})
        d = an.get("drivers", {})
        lines: list[str] = []
        lines.append(f"# 并联机构设计映射与运动学分析报告：{self.name}")
        lines.append("")
        lines.append(f"- 生成时间：{datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        lines.append(f"- 数据来源：{self.source_type} · `{os.path.basename(self.source_path)}`")
        lines.append(f"- 静平台：{st['base_name']}（`{st['base']}`）")
        lines.append(f"- 动平台：{st['ee_name']}（`{st['ee']}`）")
        lines.append(f"- 驱动件：{', '.join(x['name'] for x in st['driver_values']) if st['driver_values'] else '未指定'}")
        lines.append("")
        lines.append("## 1. 机构拓扑与运动学建模")
        lines.append("")
        lines.append("统一关节约束方程（内部单位：m / rad）：")
        lines.append("")
        lines.append("\\[ T_{body0}\\cdot T_0 \\cdot M(q_j) = T_{body1}\\cdot T_1 \\]")
        lines.append("")
        lines.append("| 项目 | 数值 |")
        lines.append("|---|---|")
        lines.append(f"| 连通刚体数（含动/静平台） | {g.get('n_bodies')} |")
        lines.append(f"| 关节总数（树边 + 闭环边） | {g.get('n_joints')}（{g.get('n_tree_joints')} + {g.get('n_closure_joints')}） |")
        lines.append(f"| 广义坐标数 n_q | {g.get('n_q')} |")
        lines.append(f"| 闭环约束秩 rank(J_closure) | {g.get('rank_closure')} |")
        lines.append(f"| 图论总自由度 n_q − rank(J_closure) | {g.get('graph_dof')} |")
        lines.append(f"| 支链内部被动自由度 | {g.get('internal_passive_dof')} |")
        lines.append(f"| 当前位形闭环误差 | 位置 {g.get('closure_pos_max_mm', 0):.6f} mm；姿态 {g.get('closure_rot_max_deg', 0):.6f}° |")
        lines.append("")
        lines.append("## 2. 螺旋理论自由度分析")
        lines.append("")
        lines.append("支链瞬时运动螺旋系与约束螺旋（W 为各支链约束螺旋拼成的矩阵）：")
        lines.append("")
        lines.append("| 支链 | 关节链 | 运动螺旋列数 | 螺旋秩 | 约束维数 | 约束类型 |")
        lines.append("|---|---|---|---|---|---|")
        for l in an.get("limbs", []):
            kinds = "、".join(sorted({c["label"] for c in l.get("constraints", [])})) or "—"
            lines.append(
                f"| {l['name']} | {' → '.join(l['joints'])} | {l['dof_sum']} | {l['twist_rank']} | {l['constraint_dim']} | {kinds} |"
            )
        lines.append("")
        lines.append("平台自由度结论：")
        lines.append("")
        lines.append(f"- 螺旋理论：**F = 6 − rank(W) = {p.get('dof_screw')} DOF**，类型 **{p.get('type')}**（转动维数 {p.get('rotational_dof')}，纯移动维数 {p.get('pure_translation_dof')}）")
        lines.append(f"- 数值校验（J_EE·Null(J_closure)）：{p.get('dof_numeric')} DOF，{'一致 ✓' if p.get('match_numeric') else '不一致 ✗'}")
        lines.append(f"- 约束螺旋总秩：{p.get('constraint_rank')}，冗余约束数：{p.get('redundant_constraints')}")
        if p.get("translations"):
            dirs = "; ".join("[" + ", ".join(f"{x:.4f}" for x in v) + "]" for v in p["translations"])
            lines.append(f"- 纯移动方向（基座系）：{dirs}")
        if p.get("rotations"):
            lines.append("")
            lines.append("| 主转动方向 | 类型 | 方向 ω | 节距 h (m/rad) | 轴上一点 q (m) |")
            lines.append("|---|---|---|---|---|")
            for r in p["rotations"]:
                lines.append(
                    f"| {r['label']} | {r['kind']} | [{', '.join(f'{x:.4f}' for x in r['direction'])}] | {r['pitch']:.6f} | [{', '.join(f'{x:.4f}' for x in r['axis_point'])}] |"
                )
        if p.get("constraint_basis"):
            lines.append("")
            lines.append("独立约束螺旋基：")
            lines.append("")
            lines.append("| # | 类型 | 力方向 f | 力矩 m_O（对基座原点） | 力线/轴线过点 q | 节距 |")
            lines.append("|---|---|---|---|---|---|")
            for i, c in enumerate(p["constraint_basis"]):
                lines.append(
                    f"| {i + 1} | {c['label']} | [{', '.join(f'{x:.4f}' for x in c['direction'])}] | [{', '.join(f'{x:.4f}' for x in c['moment'])}] | [{', '.join(f'{x:.4f}' for x in (c.get('line_point') or [0, 0, 0]))}] | {c.get('pitch')} |"
                )
        lines.append("")
        lines.append("## 3. 驱动件完备性")
        lines.append("")
        dd = d
        lines.append(f"- 驱动件：{', '.join(dd.get('names', [])) or '无'}")
        lines.append(f"- 驱动数 d = {dd.get('count')}，平台自由度 F = {dd.get('platform_dof')}，驱动雅可比秩 rank(G) = {dd.get('rank')}")
        lines.append(f"- 判定：{'✓ 驱动完备（可独立控制全部平台自由度）' if dd.get('adequate') else '✗ 驱动不完备 / 欠驱动 / 奇异'}")
        if dd.get("condition_number") is not None:
            lines.append(f"- 奇异值：{[round(x, 5) for x in dd.get('singular_values', [])]}；条件数：{dd.get('condition_number'):.4g}")
        if dd.get("columns"):
            lines.append("")
            lines.append("| 驱动件 | 单位输入下的动平台 Twist 类型 | 节距 | 说明 |")
            lines.append("|---|---|---|---|")
            for c in dd["columns"]:
                lines.append(f"| {c['name']} | {c['label']} | {c.get('pitch')} | 1 {c['unit']} → EE Twist = [{', '.join(f'{x:.4f}' for x in c['twist'])}] |")
        lines.append("")
        lines.append("## 4. 当前位形")
        lines.append("")
        lines.append(f"- 动平台位姿（基座系）：位置 = [{', '.join(f'{x:.3f}' for x in st['ee_pos_mm'])}] mm；ZYX 姿态 = [{', '.join(f'{x:.3f}' for x in st['ee_rpy_deg'])}]°")
        lines.append("")
        lines.append("### 4.1 刚体位姿与关节状态")
        lines.append("")
        lines.append("| 刚体 | 位置 x,y,z (mm) | 姿态 roll,pitch,yaw (°) |")
        lines.append("|---|---|---|")
        for b in st["bodies"]:
            if not b["active"]:
                continue
            T = np.array(st["body_poses"][b["id"]], dtype=float)
            rpy = [math.degrees(float(x)) for x in rot_to_rpy(T[:3, :3])]
            lines.append(f"| {b['name']} | {', '.join(f'{x:.2f}' for x in T[:3, 3] * 1000)} | {', '.join(f'{x:.2f}' for x in rpy)} |")
        lines.append("")
        lines.append("| 关节 | 类型 | 当前值 | 限位 | 驱动 |")
        lines.append("|---|---|---|---|---|")
        for j in st["joints"]:
            if not j["active"]:
                continue
            jv = st["joint_values"].get(j["id"], {})
            if j["dof"] == 0:
                val_s = "固定"
                lim_s = "—"
            elif j["type"] == "spherical":
                val_s = "旋转向量 [" + ", ".join(f"{x:.4f}" for x in jv.get("display", [])) + "] rad"
                lim_s = "—"
            else:
                val_s = f"{jv.get('display', 0):.4f} {jv.get('unit', '')}"
                lim_s = f"[{jv.get('lower')}, {jv.get('upper')}] {jv.get('unit', '')}" if jv.get("lower") is not None else "无"
            lines.append(f"| {j['name']} | {j['type_cn']} | {val_s} | {lim_s} | {'★' if j['is_driver'] else ''} |")
        lines.append("")
        if self.last_ik:
            ik = self.last_ik
            lines.append("## 5. 最近一次逆解（IK）")
            lines.append("")
            lines.append(f"- 状态：`{ik['status']}` — {ik['message']}")
            lines.append(f"- 位置误差：{ik['pos_error_mm']:.6f} mm；姿态误差：{ik['rot_error_deg']:.6f}°；闭环误差：{ik['closure_pos_max_mm']:.6f} mm；迭代 {ik['iterations']} 次")
            lines.append("")
            lines.append("| 驱动件 | 逆解值 |")
            lines.append("|---|---|")
            for dr in ik["drivers"]:
                lines.append(f"| {dr['name']} | {dr['value']:.4f} {dr['unit']} |")
            lines.append("")
        if self.last_fk:
            fk = self.last_fk
            lines.append("## 5. 最近一次驱动正解（FK）")
            lines.append("")
            lines.append(f"- 状态：`{fk['status']}` — {fk['message']}")
            lines.append(f"- 闭环误差：位置 {fk['closure_pos_max_mm']:.6f} mm；姿态 {fk['closure_rot_max_deg']:.6f}°；迭代 {fk['iterations']} 次")
            lines.append(f"- 动平台位置：[{', '.join(f'{x:.3f}' for x in fk['ee_pos_mm'])}] mm；ZYX 姿态：[{', '.join(f'{x:.3f}' for x in fk['ee_rpy_deg'])}]°")
            lines.append("")
        if self.last_trend:
            tr = self.last_trend
            lines.append("## 6. 运动趋势（瞬时速度场）")
            lines.append("")
            desc = tr.get("ee_twist_description", {})
            lines.append(f"- 动平台空间 Twist：[{', '.join(f'{x:.5f}' for x in tr.get('ee_twist', []))}] → {desc.get('label')}")
            lines.append(f"- 动平台速度：[{', '.join(f'{x:.5f}' for x in (tr.get('ee_velocity') or [0, 0, 0]))}] m/s；角速度：[{', '.join(f'{x:.5f}' for x in (tr.get('ee_omega') or [0, 0, 0]))}] rad/s")
            if tr.get("warnings"):
                lines.append(f"- 备注：{'；'.join(tr['warnings'])}")
            lines.append("")
            lines.append("| 刚体 | 运动类型 | 速度大小 (m/s) | 角速度大小 (rad/s) | 线速度矢量 (m/s) |")
            lines.append("|---|---|---|---|---|")
            for b in tr.get("bodies", []):
                lines.append(
                    f"| {b['name']} | {b['motion_type']} | {b['speed']:.6f} | {b['angular_speed']:.6f} | [{', '.join(f'{x:.5f}' for x in b['velocity_origin'])}] |"
                )
            lines.append("")
        if an.get("warnings"):
            lines.append("## 7. 警告与说明")
            lines.append("")
            for w in an["warnings"]:
                lines.append(f"- {w}")
            lines.append("")
        lines.append("---")
        lines.append("")
        lines.append("说明：本报告中的自由度、约束螺旋、驱动雅可比与运动趋势均为**当前位形下的瞬时量**；经过奇异位形时螺旋秩/驱动秩可能下降。坐标单位除特别注明外均为米/弧度，报告展示表格使用 mm/°。")
        lines.append("")
        return "\n".join(lines)

    def export_report(self) -> tuple[str, str]:
        md = self.build_report_markdown()
        name = f"report_{self.id}.md"
        path = os.path.join(OUTPUT_DIR, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(md)
        return name, md