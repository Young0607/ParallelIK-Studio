# -*- coding: utf-8 -*-
"""make_samples.py — 生成示例 USD 与 STEP 配置 JSON：
   1) samples/3rrs_neck.usda  + samples/neck_step_demo_config.json （由用户提供的 NECK_stp.stp 自动生成）
   2) samples/stewart_6sps.usda（程序化构造的 6-SPS Stewart 平台）
"""
import json
import math
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from par_ik.math3d import axis_to_rotation, inv_T, make_T, rot_x, rot_y, rot_z  # noqa: E402
from par_ik.model import Body, Joint, Mechanism, MeshData, WORLD_ID  # noqa: E402
from par_ik.step_io import build_mechanism_from_step, load_step, make_neck_demo_config  # noqa: E402
from par_ik.usd_io import save_usd  # noqa: E402

SAMPLES = os.path.join(ROOT, "samples")
os.makedirs(SAMPLES, exist_ok=True)


# ----------------------------------------------------------------------------
# 程序化网格
# ----------------------------------------------------------------------------
def cylinder_mesh(radius: float, z0: float, z1: float, segments: int = 16, color=(0.7, 0.7, 0.75)) -> MeshData:
    V = []
    for k in range(segments):
        a = 2 * math.pi * k / segments
        V.append([radius * math.cos(a), radius * math.sin(a), z0])
    for k in range(segments):
        a = 2 * math.pi * k / segments
        V.append([radius * math.cos(a), radius * math.sin(a), z1])
    V = np.array(V, dtype=np.float32)
    F = []
    for k in range(segments):
        k2 = (k + 1) % segments
        a, b, c, d = k, k2, segments + k2, segments + k
        F.append([a, b, c])
        F.append([a, c, d])
    # end caps
    c0 = len(V)
    V = np.vstack([V, [[0, 0, z0]]])
    c1 = len(V)
    V = np.vstack([V, [[0, 0, z1]]])
    for k in range(segments):
        k2 = (k + 1) % segments
        F.append([c0, k2, k])
        F.append([c1, segments + k, segments + k2])
    return MeshData(V, np.array(F, dtype=np.int32), color)


def prism_mesh(radius: float, z0: float, z1: float, sides: int = 6, color=(0.5, 0.55, 0.65), rot: float = 0.0) -> MeshData:
    V = []
    for z in (z0, z1):
        for k in range(sides):
            a = rot + 2 * math.pi * k / sides
            V.append([radius * math.cos(a), radius * math.sin(a), z])
    V = np.array(V, dtype=np.float32)
    F = []
    for k in range(sides):
        k2 = (k + 1) % sides
        a, b, c, d = k, k2, sides + k2, sides + k
        F.append([a, b, c])
        F.append([a, c, d])
    c0 = len(V)
    V = np.vstack([V, [[0, 0, z0]]])
    c1 = len(V)
    V = np.vstack([V, [[0, 0, z1]]])
    for k in range(sides):
        k2 = (k + 1) % sides
        F.append([c0, k2, k])
        F.append([c1, sides + k, sides + k2])
    return MeshData(V, np.array(F, dtype=np.int32), color)


# ----------------------------------------------------------------------------
# 6-SPS Stewart 平台
# ----------------------------------------------------------------------------
def make_stewart_6sps(base_radius=0.38, plat_radius=0.24, h=0.50):
    mech = Mechanism(name="6-SPS Stewart 并联平台")
    mech.meta.update(
        {
            "source": "builtin_sample",
            "meters_per_unit": 1.0,
            "up_axis": "Z",
            "default_base": "base",
            "default_ee": "platform",
        }
    )
    mech.ensure_world()
    mech.bodies[WORLD_ID].rest_pose = np.eye(4)

    base_mesh = prism_mesh(base_radius * 1.18, -0.045, 0.0, sides=6, color=(0.22, 0.25, 0.31), rot=0.0)
    plat_mesh = prism_mesh(plat_radius * 1.16, -0.022, 0.022, sides=6, color=(0.24, 0.47, 0.85), rot=0.0)
    base_rest = np.eye(4)
    plat_rest = make_T(np.eye(3), np.array([0.0, 0.0, h]))

    R_align = None  # placeholder
    cyl_rest_list = []
    rod_rest_list = []
    B_list = []
    P_list = []
    L_list = []
    u_list = []

    pair_base = [30.0, 150.0, 270.0]
    pair_plat = [90.0, 210.0, 330.0]
    delta_b = math.radians(9.0)
    delta_p = math.radians(9.0)
    base_angles = sorted([math.radians(c) + s * delta_b for c in pair_base for s in (-1, 1)])
    plat_angles = sorted([math.radians(c) + s * delta_p for c in pair_plat for s in (-1, 1)])

    for i in range(6):
        bi = base_angles[i]
        # 同一对内的两个锚点交叉连接（i↔i+1），形成三角桁架式 6-6 Stewart；
        # 若按同序连接（i→i）在对称位形会退化为架构奇异（驱动雅可比秩降为 3）。
        pi = plat_angles[i ^ 1]
        B = np.array([base_radius * math.cos(bi), base_radius * math.sin(bi), 0.0])
        P = np.array([plat_radius * math.cos(pi), plat_radius * math.sin(pi), h])
        u = (P - B) / np.linalg.norm(P - B)
        L = float(np.linalg.norm(P - B))
        R = axis_to_rotation(u)  # R[:,2]=u
        cyl_rest = make_T(R, B)
        rod_rest = make_T(R, P)
        B_list.append(B)
        P_list.append(P)
        L_list.append(L)
        u_list.append(u)
        cyl_rest_list.append(cyl_rest)
        rod_rest_list.append(rod_rest)

        cyl_mesh = cylinder_mesh(0.030, 0.0, 0.56 * L, segments=16, color=(0.82, 0.48, 0.18))
        rod_mesh = cylinder_mesh(0.018, -0.62 * L, 0.0, segments=14, color=(0.72, 0.75, 0.80))

        mech.add_body(Body(id=f"cyl_{i+1}", name=f"缸筒缸体 {i+1}", rest_pose=cyl_rest, mesh=cyl_mesh, color=(0.82, 0.48, 0.18)))
        mech.add_body(Body(id=f"rod_{i+1}", name=f"活塞杆 {i+1}", rest_pose=rod_rest, mesh=rod_mesh, color=(0.72, 0.75, 0.80)))

    mech.add_body(Body(id="base", name="静平台 · Stewart 底座", rest_pose=base_rest, mesh=base_mesh, color=(0.22, 0.25, 0.31), meta={"world_pose": base_rest.copy()}))
    mech.add_body(Body(id="platform", name="动平台 · Stewart 上平台", rest_pose=plat_rest, mesh=plat_mesh, color=(0.24, 0.47, 0.85), meta={"world_pose": plat_rest.copy()}))

    # 顺序：先放 base / platform，其它 body 已在上面加入，但视觉顺序由前端决定
    # 关节：
    for i in range(6):
        B = B_list[i]
        P = P_list[i]
        L = L_list[i]
        u = u_list[i]
        R = axis_to_rotation(u)
        cyl_rest = cyl_rest_list[i]
        rod_rest = rod_rest_list[i]
        # 基座球铰：base — spherical — cyl_i（世界关节坐标系放在 B_i，姿态对齐杆轴）
        Jb = make_T(R, B)
        T0 = inv_T(base_rest) @ Jb
        T1 = inv_T(cyl_rest) @ Jb
        mech.add_joint(
            Joint(
                id=f"S_b{i+1}",
                name=f"基座球铰 S{i+1}",
                type="spherical",
                body0="base",
                body1=f"cyl_{i+1}",
                T0=T0,
                T1=T1,
                axis=np.array([0.0, 0.0, 1.0]),
            )
        )
        # 移动副：cyl_i — prismatic — rod_i（局部 Z = 杆轴，q>0 伸长）
        Jp = make_T(R, B)
        T0p = inv_T(cyl_rest) @ Jp
        T1p = inv_T(rod_rest) @ Jp
        mech.add_joint(
            Joint(
                id=f"P_{i+1}",
                name=f"驱动缸 P{i+1}",
                type="prismatic",
                body0=f"cyl_{i+1}",
                body1=f"rod_{i+1}",
                T0=T0p,
                T1=T1p,
                axis=np.array([0.0, 0.0, 1.0]),
                lower=-0.10,
                upper=0.25,
                meta={"rest_length_m": L},
            )
        )
        # 平台球铰：rod_i — spherical — platform（世界关节坐标系放在 P_i）
        Jt = make_T(R, P)
        T0t = inv_T(rod_rest) @ Jt
        T1t = inv_T(plat_rest) @ Jt
        mech.add_joint(
            Joint(
                id=f"S_p{i+1}",
                name=f"平台球铰 U{i+1}",
                type="spherical",
                body0=f"rod_{i+1}",
                body1="platform",
                T0=T0t,
                T1=T1t,
                axis=np.array([0.0, 0.0, 1.0]),
            )
        )

    # 归一化 rest 到 base 坐标系（base 在原点）
    mech.meta["drivers"] = [f"P_{i+1}" for i in range(6)]
    mech.meta["default_base"] = "base"
    mech.meta["default_ee"] = "platform"
    return mech


def box_mesh(x0, x1, y0, y1, z0, z1, color=(0.55, 0.65, 0.78)) -> MeshData:
    """轴对齐长方体网格（局部坐标）。"""
    V = np.array(
        [
            [x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0],
            [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1],
        ],
        dtype=np.float32,
    )
    F = np.array(
        [
            [0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7],
            [0, 1, 5], [0, 5, 4], [2, 3, 7], [2, 7, 6],
            [1, 2, 6], [1, 6, 5], [3, 0, 4], [3, 4, 7],
        ],
        dtype=np.int32,
    )
    return MeshData(V, F, color)


def make_fourbar_rrrr():
    """平面四杆机构 RRRR（1-DOF）：用于验证任意自由度机构的通用建模与正逆解。"""
    O2 = np.array([0.0, 0.0, 0.0])
    l1 = 0.040
    O4 = np.array([0.080, 0.0, 0.0])
    l3 = 0.050
    l2 = 0.060
    A = O2 + np.array([l1, 0.0, 0.0])
    # 两圆交点求 B（取 y>0 支）
    d = float(np.linalg.norm(O4 - A))
    a = (l2 * l2 - l3 * l3 + d * d) / (2.0 * d)
    h2 = l2 * l2 - a * a
    h = math.sqrt(max(0.0, h2))
    ex = (O4 - A) / d
    ey = np.array([-ex[1], ex[0], 0.0])
    B = A + a * ex + h * ey
    # 保证 B 在上方
    if B[1] < 0:
        B = A + a * ex - h * ey

    ang_crank = math.atan2(A[1] - O2[1], A[0] - O2[0])
    ang_coupler = math.atan2(B[1] - A[1], B[0] - A[0])
    ang_rocker = math.atan2(O4[1] - B[1], O4[0] - B[0])

    def rest(R, p):
        return make_T(R, p)

    rest_base = np.eye(4)
    rest_crank = rest(rot_z(ang_crank), O2)
    rest_coupler = rest(rot_z(ang_coupler), A)
    rest_rocker = rest(rot_z(ang_rocker), B)

    mech = Mechanism(name="平面四杆机构 RRRR（1-DOF）")
    mech.meta.update(
        {
            "source": "builtin_sample",
            "meters_per_unit": 1.0,
            "up_axis": "Z",
            "default_base": "base",
            "default_ee": "coupler",
            "drivers": ["R_base_crank"],
        }
    )
    mech.ensure_world()
    mech.bodies[WORLD_ID].rest_pose = np.eye(4)
    w = 0.0055
    t = 0.006
    mech.add_body(
        Body(
            id="base", name="机架 · base", rest_pose=rest_base,
            mesh=box_mesh(-0.012, 0.092, -0.012, 0.012, -0.010, -0.002, (0.24, 0.28, 0.34)),
            color=(0.24, 0.28, 0.34), meta={"world_pose": rest_base.copy()},
        )
    )
    mech.add_body(
        Body(
            id="crank", name="曲柄 · crank", rest_pose=rest_crank,
            mesh=box_mesh(-0.004, l1 + 0.004, -w, w, 0.0, t, (0.22, 0.52, 0.92)),
            color=(0.22, 0.52, 0.92), meta={"world_pose": rest_crank.copy()},
        )
    )
    mech.add_body(
        Body(
            id="coupler", name="连杆 · coupler（动平台）", rest_pose=rest_coupler,
            mesh=box_mesh(-0.004, l2 + 0.004, -w, w, t + 0.002, 2 * t + 0.002, (0.24, 0.78, 0.62)),
            color=(0.24, 0.78, 0.62), meta={"world_pose": rest_coupler.copy()},
        )
    )
    mech.add_body(
        Body(
            id="rocker", name="摇杆 · rocker", rest_pose=rest_rocker,
            mesh=box_mesh(-0.004, l3 + 0.004, -w, w, 0.0, t, (0.92, 0.55, 0.22)),
            color=(0.92, 0.55, 0.22), meta={"world_pose": rest_rocker.copy()},
        )
    )

    def add_rev(jid, name, b0, b1, anchor):
        J = np.eye(4)
        J[:3, 3] = anchor
        r0 = mech.bodies[b0].rest_pose
        r1 = mech.bodies[b1].rest_pose
        mech.add_joint(
            Joint(
                id=jid, name=name, type="revolute", body0=b0, body1=b1,
                T0=inv_T(r0) @ J, T1=inv_T(r1) @ J,
                axis=np.array([0.0, 0.0, 1.0]),
            )
        )

    add_rev("R_base_crank", "驱动曲柄 R1（机架–曲柄）", "base", "crank", O2)
    add_rev("R_crank_coupler", "肘部 R2（曲柄–连杆）", "crank", "coupler", A)
    add_rev("R_coupler_rocker", "肘部 R3（连杆–摇杆）", "coupler", "rocker", B)
    add_rev("R_rocker_base", "支座 R4（摇杆–机架）", "rocker", "base", O4)
    return mech


def make_fivebar_2dof():
    """平面五杆机构（2-DOF）：base + 4 连杆构成单闭环 + 末端平台固定于连杆 l2。

    5 个转动副闭环 + 1 个固定副（末端平台），2 个曲柄驱动（R_base_l1 / R_base_l4）。
    用于验证平台对非 1/3/6 自由度、不同拓扑并联机构的统一建模与正逆解泛化能力。
    """
    O1 = np.array([-0.060, 0.0, 0.0])
    O2 = np.array([0.060, 0.0, 0.0])
    l1, l2, l3, l4 = 0.070, 0.090, 0.085, 0.065
    ang1 = math.radians(65.0)
    ang4 = math.radians(115.0)
    A = O1 + l1 * np.array([math.cos(ang1), math.sin(ang1), 0.0])
    C = O2 + l4 * np.array([math.cos(ang4), math.sin(ang4), 0.0])
    dv = C - A
    d = float(np.linalg.norm(dv))
    a = (l2 * l2 - l3 * l3 + d * d) / (2.0 * d)
    h = math.sqrt(max(0.0, l2 * l2 - a * a))
    ex = dv / d
    ey = np.array([-ex[1], ex[0], 0.0])
    B = A + a * ex + h * ey
    if B[1] < A[1]:
        B = A + a * ex - h * ey
    ang2 = math.atan2(B[1] - A[1], B[0] - A[0])
    ang3 = math.atan2(C[1] - B[1], C[0] - B[0])

    mech = Mechanism(name="平面五杆机构 RRRRR（2-DOF）")
    mech.meta.update(
        {
            "source": "builtin_sample",
            "meters_per_unit": 1.0,
            "up_axis": "Z",
            "default_base": "base",
            "default_ee": "platform",
            "drivers": ["R_base_l1", "R_base_l4"],
        }
    )
    mech.ensure_world()
    mech.bodies[WORLD_ID].rest_pose = np.eye(4)
    w = 0.006
    t = 0.006
    plates = [
        ("base", "机架 · base", np.eye(4),
         box_mesh(-0.078, 0.078, -0.020, 0.020, -0.014, -0.004, (0.24, 0.28, 0.34)), (0.24, 0.28, 0.34)),
        ("l1", "驱动曲柄 l1", make_T(rot_z(ang1), O1),
         box_mesh(-0.004, l1 + 0.004, -w, w, 0.0, t, (0.22, 0.52, 0.92)), (0.22, 0.52, 0.92)),
        ("l2", "连杆 l2（末端所属）", make_T(rot_z(ang2), A),
         box_mesh(-0.004, l2 + 0.004, -w, w, t + 0.002, 2 * t + 0.002, (0.24, 0.78, 0.62)), (0.24, 0.78, 0.62)),
        ("l3", "连杆 l3", make_T(rot_z(ang3), B),
         box_mesh(-0.004, l3 + 0.004, -w, w, 0.0, t, (0.92, 0.55, 0.22)), (0.92, 0.55, 0.22)),
        ("l4", "驱动曲柄 l4", make_T(rot_z(ang4), O2),
         box_mesh(-0.004, l4 + 0.004, -w, w, t + 0.002, 2 * t + 0.002, (0.66, 0.40, 0.86)), (0.66, 0.40, 0.86)),
        ("platform", "动平台 · 末端平台", make_T(np.eye(3), B),
         box_mesh(-0.012, 0.012, -0.010, 0.010, 2 * t + 0.006, 2 * t + 0.014, (0.96, 0.82, 0.25)), (0.96, 0.82, 0.25)),
    ]
    for bid, name, rest, mesh, col in plates:
        mech.add_body(Body(id=bid, name=name, rest_pose=rest, mesh=mesh, color=col, meta={"world_pose": rest.copy()}))

    def add_rev(jid, name, b0, b1, anchor, lower=-np.inf, upper=np.inf):
        J = np.eye(4)
        J[:3, 3] = anchor
        r0 = mech.bodies[b0].rest_pose
        r1 = mech.bodies[b1].rest_pose
        mech.add_joint(Joint(id=jid, name=name, type="revolute", body0=b0, body1=b1,
                             T0=inv_T(r0) @ J, T1=inv_T(r1) @ J, axis=np.array([0.0, 0.0, 1.0]),
                             lower=lower, upper=upper))

    add_rev("R_base_l1", "驱动 R1（机架–l1）", "base", "l1", O1, math.radians(-120), math.radians(120))
    add_rev("R_l1_l2", "肘部 R2（l1–l2）", "l1", "l2", A)
    add_rev("R_l2_l3", "肘部 R3（l2–l3）", "l2", "l3", B)
    add_rev("R_l3_l4", "肘部 R4（l3–l4）", "l3", "l4", C)
    add_rev("R_base_l4", "驱动 R5（机架–l4）", "base", "l4", O2, math.radians(-120), math.radians(120))
    # 固定副：末端平台固定于 l2 的 B 点
    Jplat = make_T(np.eye(3), B)
    r2 = mech.bodies["l2"].rest_pose
    rp = mech.bodies["platform"].rest_pose
    mech.add_joint(Joint(id="F_l2_platform", name="固定副（l2–末端平台）", type="fixed", body0="l2", body1="platform",
                         T0=inv_T(r2) @ Jplat, T1=inv_T(rp) @ Jplat, axis=np.array([0.0, 0.0, 1.0])))
    mech.meta["default_base"] = "base"
    mech.meta["default_ee"] = "platform"
    return mech


def main():
    # 1) 3-RRS 颈部：STEP → 配置 JSON → USD
    step_path = r"D:\models\NECK_stp.stp"
    if os.path.exists(step_path):
        asm = load_step(step_path)
        cfg = make_neck_demo_config(asm)
        if cfg:
            with open(os.path.join(SAMPLES, "neck_step_demo_config.json"), "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
            mech = build_mechanism_from_step(asm, cfg)
            p = save_usd(mech, os.path.join(SAMPLES, "3rrs_neck.usda"), drivers_hint=cfg.get("drivers"))
            print("saved", p, os.path.getsize(p))
        else:
            print("STEP 模板不匹配 NECK 3-RRS，跳过 3rrs 样例")
    else:
        print("未找到 STEP 文件，跳过 3rrs 样例:", step_path)

    # 2) Stewart 6-SPS
    st = make_stewart_6sps()
    p = save_usd(st, os.path.join(SAMPLES, "stewart_6sps.usda"), drivers_hint=st.meta["drivers"])
    print("saved", p, os.path.getsize(p))

    # 3) 平面四杆机构 RRRR（1-DOF，验证任意自由度）
    fb = make_fourbar_rrrr()
    p = save_usd(fb, os.path.join(SAMPLES, "fourbar_rrrr.usda"), drivers_hint=fb.meta["drivers"])
    print("saved", p, os.path.getsize(p))

    # 4) 平面五杆机构 RRRRR（2-DOF，验证非 1/3/6 自由度与不同拓扑）
    five = make_fivebar_2dof()
    p = save_usd(five, os.path.join(SAMPLES, "fivebar_2dof.usda"), drivers_hint=five.meta["drivers"])
    print("saved", p, os.path.getsize(p))


if __name__ == "__main__":
    main()