# -*- coding: utf-8 -*-
"""ParallelIK Studio — 通用并联机构设计映射计算平台核心包。

模块：
    math3d       SE(3) / 旋转 / 四元数 / 欧拉角
    model        Mechanism / Body / Joint 数据结构
    usd_io       USD 读写（UsdPhysics 关节 + mesh + parIK hints）
    step_io      STEP 读取、组件提取、Link/Joint 配置校验与 USD 建模
    kinematics   通用闭环运动学、IK/FK、图论自由度
    screw        螺旋理论、约束/允许 Twist、驱动完备性、运动趋势
    session      会话编排、导出、报告
    server / cli 本地 HTTP 服务与命令行入口
"""

__version__ = "1.0.0"

__all__ = ["__version__"]