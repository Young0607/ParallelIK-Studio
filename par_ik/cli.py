# -*- coding: utf-8 -*-
"""cli.py — 命令行入口：serve / samples / info / analyze / ik / fk。"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys

import numpy as np

from . import __version__
from .session import SAMPLE_CATALOG, SAMPLES_DIR, Session, sanitize
from .math3d import make_T, rpy_to_rot


def _open_any(arg: str):
    # 示例 id 或文件名
    for s in SAMPLE_CATALOG:
        if arg == s["id"] or arg == s["file"] or os.path.abspath(arg) == os.path.abspath(os.path.join(SAMPLES_DIR, s["file"])):
            return Session.open_sample(s["id"])
    if not os.path.exists(arg):
        raise FileNotFoundError(f"找不到模型: {arg}")
    ext = os.path.splitext(arg)[1].lower()
    if ext in (".usd", ".usda", ".usdc"):
        return Session.open_usd(arg)
    if ext in (".stp", ".step"):
        s = Session.open_step(arg)
        cfg = s.step_demo_config()
        if cfg is None:
            raise RuntimeError("该 STEP 不符合内置 3-RRS 模板，请使用网页端手动配置或 API")
        s.step_build(cfg)
        return s
    raise ValueError("仅支持 .usd/.usda/.usc/.stp/.step 或示例 id")


def _apply_drivers(s: Session, drivers):
    if drivers:
        ids = []
        for d in drivers:
            for part in str(d).split(","):
                part = part.strip()
                if not part:
                    continue
                for j in s.mech.joints:
                    if (j.id == part or j.name == part or j.id.endswith("/" + part)) and j.dof == 1:
                        ids.append(j.id)
                        break
        s.set_configuration(drivers=ids)


def cmd_serve(args):
    from .server import serve

    serve(host=args.host, port=args.port, open_browser=not args.no_browser, quiet=args.quiet)


def cmd_samples(args):
    for s in SAMPLE_CATALOG:
        f = os.path.join(SAMPLES_DIR, s["file"])
        print(f"{s['id']:16s} {s['name']:20s} {'✓' if os.path.isfile(f) else '✗ 未生成'}  {f}")
        print(f"{'':16s} {s['description']}")


def cmd_info(args):
    s = _open_any(args.model)
    _apply_drivers(s, args.drivers)
    env = s.envelope(include_mesh=False)
    if args.json:
        print(json.dumps(sanitize(env), ensure_ascii=False, indent=2))
        return
    st = env["session"]
    an = env["analysis"] or {}
    print(f"模型: {s.name}  [{s.source_type}] {s.source_path}")
    print(f"静平台: {st['base_name']}   动平台: {st['ee_name']}")
    print(f"刚体 {len(st['bodies'])} 个; 关节 {len(st['joints'])} 个; 广义坐标 n_q={st['nq']}")
    if an:
        g, p, d = an["graph"], an["platform"], an["drivers"]
        print(f"支链: {len(an['limbs'])} 条")
        print(f"平台自由度: {p['dof_screw']} DOF · {p['type']}（螺旋理论） / 数值 {p['dof_numeric']} {'✓' if p['match_numeric'] else '✗'}")
        print(f"约束螺旋秩: {p['constraint_rank']}；图论总自由度: {g['graph_dof']}（内部被动 {g['internal_passive_dof']}）")
        print(f"驱动件: {', '.join(d['names']) or '未指定'}；完备: {'是' if d['adequate'] else '否'}；条件数: {d['condition_number']}")
    for w in env["session"].get("warnings", []) + (an.get("warnings", []) if an else []):
        print("警告:", w)


def cmd_analyze(args):
    s = _open_any(args.model)
    _apply_drivers(s, args.drivers)
    env = s.envelope(include_mesh=False)
    if args.json:
        print(json.dumps(sanitize(env["analysis"]), ensure_ascii=False, indent=2))
        return
    an = env["analysis"]
    p = an["platform"]
    print(f"== 螺旋理论分析：{s.name} ==")
    print(f"平台自由度 F = {p['dof_screw']} DOF，类型 {p['type']}（转动 {p['rotational_dof']} 维，纯移动 {p['pure_translation_dof']} 维）; 数值校验 {p['dof_numeric']} {'✓' if p['match_numeric'] else '✗'}")
    print("纯移动方向:", ", ".join(str([round(x, 4) for x in v]) for v in p["translations"]))
    for r in p["rotations"]:
        print(f"  转动轴: ω={[round(x, 4) for x in r['direction']]}  pitch={r['pitch']:.6f}  过点 q={[round(x, 4) for x in r['axis_point']]}")
    print(f"约束秩 {p['constraint_rank']}，冗余约束 {p['redundant_constraints']}")
    for i, c in enumerate(p["constraint_basis"], 1):
        print(f"  约束 {i}: {c['label']} f={[round(x, 4) for x in c['direction']]} m={[round(x, 4) for x in c['moment']]} q={[round(x, 4) for x in (c.get('line_point') or [0, 0, 0])]}")
    print("支链:")
    for l in an["limbs"]:
        kinds = "、".join(sorted({c["label"] for c in l["constraints"]})) or "无"
        print(f"  {l['name']}: {' → '.join(l['joints'])} | 螺旋秩 {l['twist_rank']} | 约束 {l['constraint_dim']}（{kinds}）")
    d = an["drivers"]
    print(f"驱动件: {', '.join(d['names']) or '无'} -> rank(G)={d['rank']}/{d['platform_dof']}，完备={d['adequate']}，条件数={d['condition_number']}")
    for w in an.get("warnings", []):
        print("警告:", w)


def cmd_ik(args):
    s = _open_any(args.model)
    _apply_drivers(s, args.drivers)
    if args.si:
        xyz = [float(x) * 1000.0 for x in args.target]
    else:
        xyz = [float(x) for x in args.target]
    rpy = [math.radians(float(x)) for x in args.rpy]
    T = make_T(rpy_to_rot(rpy[0], rpy[1], rpy[2]), np.array(xyz) / 1000.0)
    seed = np.zeros(s.model.nq) if args.seed == "zeros" else None
    ik = s.solve_ik(T, seed=seed, respect_limits=not args.no_limits, max_iter=args.max_iter, target_desc="CLI IK")
    if args.json:
        print(json.dumps(sanitize(s.envelope(include_mesh=False)), ensure_ascii=False, indent=2))
        return
    print(f"IK 状态: {ik['status']} — {ik['message']}")
    print(f"位置误差 {ik['pos_error_mm']:.6f} mm，姿态误差 {ik['rot_error_deg']:.6f}°，闭环误差 {ik['closure_pos_max_mm']:.6f} mm / {ik['closure_rot_max_deg']:.6f}°，迭代 {ik['iterations']}")
    for d in ik["drivers"]:
        print(f"  {d['name']}: {d['value']:.4f} {d['unit']}")


def cmd_fk(args):
    s = _open_any(args.model)
    _apply_drivers(s, args.drivers)
    raw = [float(x) for x in args.values]
    if len(raw) != len(s.drivers):
        raise ValueError(f"驱动值数量 {len(raw)} != 驱动件数量 {len(s.drivers)}")
    if args.si:
        vals = raw
    else:
        # 显示单位 -> SI：转动副 deg→rad，移动副 mm→m
        vals = []
        for jid, v in zip(s.drivers, raw):
            t = s.model.joint_map[jid].type
            if t == "revolute":
                vals.append(math.radians(v))
            elif t == "prismatic":
                vals.append(v / 1000.0)
            else:
                vals.append(v)
    fk = s.solve_fk(vals, max_iter=args.max_iter)
    if args.json:
        print(json.dumps(sanitize(s.envelope(include_mesh=False)), ensure_ascii=False, indent=2))
        return
    print(f"FK 状态: {fk['status']} — {fk['message']}")
    print(f"闭环误差 {fk['closure_pos_max_mm']:.6f} mm / {fk['closure_rot_max_deg']:.6f}°，迭代 {fk['iterations']}")
    print(f"动平台位置: {[round(x, 3) for x in fk['ee_pos_mm']]} mm；ZYX 姿态: {[round(x, 3) for x in fk['ee_rpy_deg']]}°")
    for d in fk["drivers"]:
        print(f"  {d['name']}: {d['value']:.4f} {d['unit']}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="par_ik", description="ParallelIK Studio · 通用并联机构设计映射计算平台")
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = ap.add_subparsers(dest="cmd")

    p = sub.add_parser("serve", help="启动本地网页工作台")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8760)
    p.add_argument("--no-browser", action="store_true")
    p.add_argument("--quiet", action="store_true")
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser("samples", help="列出内置示例")
    p.set_defaults(func=cmd_samples)

    p = sub.add_parser("info", help="显示模型摘要")
    p.add_argument("model", help="示例 id / USD 路径 / STEP 路径")
    p.add_argument("--drivers", nargs="*", help="驱动件 id 或名称（逗号或空格分隔）")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_info)

    p = sub.add_parser("analyze", help="螺旋理论分析与驱动完备性")
    p.add_argument("model")
    p.add_argument("--drivers", nargs="*")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_analyze)

    p = sub.add_parser("ik", help="逆运动学：目标位姿 → 驱动值")
    p.add_argument("model")
    p.add_argument("--target", nargs=3, type=float, default=[0, 0, 0], metavar=("X", "Y", "Z"), help="目标位置（默认 mm；--si 时 m）")
    p.add_argument("--rpy", nargs=3, type=float, default=[0, 0, 0], metavar=("R", "P", "Y"), help="ZYX 欧拉角（deg）")
    p.add_argument("--si", action="store_true", help="target 使用米")
    p.add_argument("--drivers", nargs="*")
    p.add_argument("--seed", choices=["current", "zeros"], default="current")
    p.add_argument("--no-limits", action="store_true")
    p.add_argument("--max-iter", type=int, default=120)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_ik)

    p = sub.add_parser("fk", help="驱动正解：驱动值 → 被动关节与动平台位姿")
    p.add_argument("model")
    p.add_argument("--values", nargs="+", type=float, required=True, help="驱动值（默认显示单位：转动副 deg / 移动副 mm；--si 时 rad / m）")
    p.add_argument("--drivers", nargs="*")
    p.add_argument("--si", action="store_true")
    p.add_argument("--max-iter", type=int, default=150)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_fk)

    args = ap.parse_args(argv)
    if not getattr(args, "func", None):
        ap.print_help()
        return 0
    try:
        args.func(args)
    except Exception as exc:
        sys.stderr.write(f"错误: {exc}\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())