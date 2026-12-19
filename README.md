# ParallelIK Studio · 并联机构设计映射计算平台

**STEP / USD / URDF → 运动副与碰撞 → 螺旋理论建模 → 实时正逆解 · 六维力 / 逆动力学力矩 · 动画 · UsdPhysics USD（RL 元数据）导出**

[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.13-3776AB.svg)](requirements.txt)
[![Platform](https://img.shields.io/badge/platform-Windows%20x64-lightgrey.svg)](#快速开始)
[![Version](https://img.shields.io/badge/version-v2.3.0-blue.svg)](CHANGELOG.md)

开源（MIT）· 本地优先 · 永久免费 ｜ 官方仓库：https://github.com/Young0607/ParallelIK-Studio ｜ 内测 QQ 群：**1072561960**（内测版提前批与版本反馈；正式版永远在 GitHub 免费公开）

![ParallelIK Studio 桌面工作台](docs/assets/demo.png)

## 30 秒看懂

- **四步向导**：① 导入模型（STEP / USD / URDF，内置 5 个示例）→ ② 运动副与碰撞（STEP 点选圆柱面/球面建运动副，不用手填坐标）→ ③ 螺旋理论建模（自动给出平台自由度、约束力线、驱动秩与条件数）→ ④ 仿真与导出（IK / FK / 运动趋势 / 六维力·关节力矩 / 动画 / USD）。
- **同一套闭环约束内核，已验证 1 / 2 / 3 / 6 自由度**：四杆 RRRR（1R）、五杆 RRRRR（1R1T，USD 与 URDF 两个示例）、3-RRS（2R1T，2³ = 8 种肘部装配构型）、Stewart 6-SPS（3R3T）。
- **能算力**：给动平台参考点施加六维外载，由虚功率原理 + 闭环加速度消元求各驱动关节力矩/推力，输出 **总 / 惯性 / 重力 / 外载** 分项，并带虚功率恒等式校验与驱动上限标红校核。
- **能带走**：导出含 UsdPhysics（MassAPI / CollisionAPI / DriveAPI / PhysicsScene）与 `parIK:rl:*` 元数据的 USD，以及 Markdown 分析报告；动画支持 60 fps 播放与 WebM 录制。
- **工程化**：桌面端采用 Beta（内测）/ Stable（发布）双通道与双周发布节奏，带 SHA-256 校验、版本切换与回滚；自测清单 116 项（110 实测通过 / 4 代码审查 / 2 未复测）与 72 条 unittest 记录在 `docs/selfcheck/`。

## 它和 SolidWorks / Adams / MATLAB 是什么关系

不替代 CAD 建模和多体动力学软件。它补的是机械方向长期缺的那条线：**从 CAD/URDF 模型出发，把运动副定义、螺旋理论自由度、实时正逆解、驱动力矩和 RL 就用 USD 串成一个本地工作台**。机械方向的开源工具本来就少，能一条线串通的更少。

## 快速开始

环境：Windows 10/11 x64 + Python 3.13（64 位）。依赖：`usd-core`、`numpy`、`scipy`、`cadquery-ocp`。

```powershell
# 1) 在项目根目录创建虚拟环境并安装依赖（国内可用清华源：-i https://pypi.tuna.tsinghua.edu.cn/simple）
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2) 启动（默认只监听本机，自动打开浏览器）
.\.venv\Scripts\python.exe -m par_ik.cli serve --host 127.0.0.1 --port 8760
```

浏览器访问 `http://127.0.0.1:8760/`；也可以双击 `run_server.bat`。Windows 桌面端 exe 与安装包见 [GitHub Releases](https://github.com/Young0607/ParallelIK-Studio/releases)，内测源码包/内测桌面端在 QQ 群文件。

> 只在本机使用：默认监听 `127.0.0.1`、无内置登录鉴权、不上传模型。部署与安全边界见 [SECURITY.md](SECURITY.md)。

## 内测与反馈

- QQ 群：**1072561960**（ParallelIK Studio 内测群）—— 内测版提前批在群文件，免费，禁止倒卖。
- 反馈格式：① Windows 版本 ② 卡在哪一步 ③ 现象/截图 ④ 期望结果。也欢迎直接开 [Issue](https://github.com/Young0607/ParallelIK-Studio/issues)。
- 节奏：双周一个正式版；群内反馈最多的问题优先修，内测用户写进 Release 致谢。
- 完整文档：本 README 下文（数学模型、REST API、操作流程、已知边界）；自测清单 `docs/selfcheck/feature_checklist.md`。

## 当前已知边界（请先读）

- 只支持 `fixed / revolute / prismatic / spherical` 四类运动副；`universal / cylindrical / 平面副 / 螺旋副` 暂不支持。
- 统一数值闭环求解依赖初值：极端奇异、病态位形或超大步长可能不收敛（`closure_failed`）；不宣称"任意机构 100% 收敛"。
- 导出 USD 已通过 `usd-core` schema 与读回校验，但**并联闭环机构进 PhysX / Isaac Lab 不是零改动直接训练**——闭环需按目标框架处理（详见下文第 7 节）。本机未安装 Isaac 实测。
- STEP 组件→Link 分组、静/动平台与驱动件由用户确认；特征建议默认不写入。
- 详见下文「7. 与 cad2urdf 的对照与限制 / 当前已知边界」。

## 官方源与名称声明

- 官方仓库只有：https://github.com/Young0607/ParallelIK-Studio 。其它任何来源的"内测包/安装包"请先回群里核对。
- 代码以 MIT 许可证开源，© 2026 ParallelIK Studio contributors；**"ParallelIK Studio" 名称与 Logo 不包含在 MIT 授权内**，修改版不得以官方名义发布或暗示背书。

## 许可证

[MIT](LICENSE) © 2026 ParallelIK Studio contributors

---

> **以下为历史 README 全文（保留原始设计记录）**：正文写于 v2.1.x 及更早版本，其中部分章节（如公网隧道 / 云端协作 / 浏览器扩展）已在 v2.2.0 中移除，列出的本机路径也仅为开发环境示例；以本页顶部的速览、当前代码与 [CHANGELOG.md](CHANGELOG.md) 为准。
# ParallelIK Studio · 通用并联机构设计映射计算平台

> **桌面端双通道（v2.3.0 起）**：采用主流软件的 **内测版 Beta → 发布版 Stable** 工作流。`D:\ParallelIK` 是内测版开发工作区（`ParallelIK-Studio-Beta.exe` · 端口 8761 · 版本 `BETA_VERSION`），所有后续改动只在这里进行；自测通过后运行 `scripts\promote.ps1`（或内测版主面板「同步到发布版…」按钮）把内测版测试、编译、打包并原子同步到冻结发布运行区 `D:\ParallelIK\Release`（`ParallelIK-Studio.exe` · 端口 8760 · 版本 `VERSION`）。两通道可同时运行、完全隔离。详见 §11.9 与 `docs\RELEASE_GUIDE.md` §12。

本地网页工作台 + 通用运动学求解内核：

```
向导式四步流程：
① 导入模型（STEP / USD / URDF，支持拖拽或内置示例）
② 确认 / 修改运动副并设置碰撞（平台与驱动件、逐关节 anchor/轴向/限位/类型、逐刚体碰撞开关与近似方式）
   （STEP 在此阶段完成组件→Link 分组、Joint 配置、特征建议与碰撞设置，再生成 UsdPhysics USD）
③ 运动学建模与计算（统一闭环模型 → 螺旋约束与允许自由度 → 驱动完备性 → 闭环残差）
④ 运动学仿真与导出（按螺旋允许自由度动态 IK / 驱动 FK / 运动趋势 / 初→终位姿+平均速度插补动画 / 质量与物理参数 / 导出 USD 与报告）
```

核心升级：不再只支持 3-RRS / 6-SPS 两种固定构型，也不限于 3/6 自由度。STEP / USD / URDF 导入后由**用户自己定义运动关系**（组件归属 Link、关节类型/父子 Link/anchor/axis/限位、静/动平台、驱动件，流程参考 cad2urdf）；平台仅把 B-rep 圆柱面/球面识别当作**可选候选建议**（默认不勾选、不自动写入、不自动填 base/ee）。就绪后可在第二步直接修改已载入模型（USD/URDF）的任意运动副与逐刚体碰撞设置；再进入独立的「运动学建模与计算」步骤按统一闭环约束自动建模，螺旋理论求出平台允许自由度 `F`，逆解面板**只显示这 `F` 个自由度**：每个滑块沿 `analysis.platform.dof_controls` 中对应允许螺旋做增量拖动，大增量自动分步积分并重新取瞬时轴。1-DOF 四杆、2-DOF 五杆（USD 与 URDF 闭环扩展）、3-DOF 2R1T、6-DOF Stewart 均走同一内核与同一套动态面板。

工作流按 [cad2urdf 上传页](https://cad2urdf.stackforce.cc/upload) 的思路在本地复现：STEP 组件 → Link / Joint 配置 → 生成 UsdPhysics USD → 平台与驱动件选择 → 求解；并把「运动副/碰撞编辑 → 建模计算 → 仿真导出」串成循序渐进、带前置条件校验的按钮式向导。它**不调用 cad2urdf 的在线服务**（其无公开后端 API），求解、分析和界面均为本地独立实现，界面不是逐像素复刻。

---

## 1. 快速启动

环境：Windows + Python 3.13（项目自带 `.venv`），依赖已安装。

```powershell
# 方式 A：双击或命令行运行
D:\ParallelIKStudio\run_server.bat

# 方式 B：手动启动（默认自动打开浏览器）
cd D:\ParallelIKStudio
.\.venv\Scripts\python.exe -m par_ik.cli serve --host 127.0.0.1 --port 8760

# 无浏览器 / 静默
.\.venv\Scripts\python.exe -m par_ik.cli serve --port 8760 --no-browser --quiet
```

浏览器访问 `http://127.0.0.1:8760/`。

全新环境安装依赖：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 命令行工具

```powershell
python -m par_ik samples                          # 列出内置示例
python -m par_ik info 3rrs_neck                   # 模型摘要 + 自由度 + 驱动完备性
python -m par_ik analyze stewart_6sps --json      # 螺旋理论 / 约束 / 支链 / 驱动分析
python -m par_ik ik 3rrs_neck --target -13.192 32.078 36.501   # 目标位置 mm + ZYX 姿态 deg
python -m par_ik fk 3rrs_neck --values -60 -60 -60             # 驱动值默认显示单位 deg / mm
python -m par_ik analyze D:\models\NECK_stp.stp   # STEP 符合内置 3-RRS 模板时自动建模
```

`<model>` 支持示例 id、`.usd/.usda/.usdc` 路径、`.stp/.step` 路径（STEP 优先尝试特征识别 3-RRS 模板，不匹配时走手动配置）以及 `.urdf` 路径。

内置示例：`3rrs_neck`（3-DOF 2R1T）、`stewart_6sps`（6-DOF 3R3T）、`fourbar_rrrr`（1-DOF 平面四杆 1R）、`fivebar_2dof`（2-DOF 平面五杆 1R1T）、`fivebar_urdf`（同一五杆的 URDF 闭环扩展导入示例，含 `<inertial>` 质量、基础几何与闭环关节；导入后需在第二步手动勾选两条支链驱动）。

---

## 2. 网页工作台怎么用

### A. 四步向导（顶栏「导入模型 STEP / USD / URDF」）
顶部步骤条显示「① 导入模型 → ② 运动副与碰撞 → ③ 运动学建模与计算 → ④ 运动学仿真与导出」，前置条件未满足时后续步骤锁定：
1. **① 导入模型**：点击或拖拽 `.stp/.step/.usd/.usda/.usdc/.urdf`，或直接点内置示例（3-RRS、Stewart、四杆、五杆 USD、五杆 URDF）。导入成功自动进入第二步；在第二步也可点「← 上一步：导入模型」再次替换文件。
2. **② 运动副与碰撞**：
   - **就绪模型（USD / URDF）**：先看导入摘要与「平台与驱动件确认」（重新映射静/动平台、勾选 1-DOF 驱动并应用）；在「运动副确认 / 编辑」逐关节修改类型（`revolute / prismatic / spherical / fixed`）、父/子刚体、世界系锚点 anchor（mm）、轴向 axis、限位（转动 ° / 移动 mm，留空不限位），点「应用运动副修改」由后端校验并**原子重建**统一闭环模型（失败自动回滚；驱动列表自动剔除不再是 1-DOF 的关节）；**每张运动副卡片带实时限位汇总标签（如 `限位 [-120, 120] °` / `不限位` / `无限位（fixed）`），切换类型时单位标签与默认限位联动（revolute ±180°，prismatic ±100mm，spherical/fixed 清空），提交前校验「下限 ≤ 上限」**。限位不仅写入模型，还在 IK/FK 每一步子步后强制投影裁剪，越界会返回 `limit_blocked` 并列出触达的关节（`limits_hit`）；在「碰撞设置」设置全局近似（`convexHull / convexDecomposition / boundingCube / mesh`）与逐刚体启用开关/近似覆盖（留空=跟随全局），点「应用碰撞设置」只更新碰撞元数据、不重算质量。USD 自定义属性 `parIK:collision` 与 `parIK:collisionApproxOverride` 随导出写入。
   - **STEP 导入**：在本步完成「组件 → Link 分组（含材料 / 密度 / 质量覆盖）→ 运动副配置（选圆柱面 / 球面，无需输入坐标）→ 可选特征自动匹配 → 逐 Link 碰撞设置 → 静/动平台与驱动件」，点击「生成 USD 并进入建模计算 →」生成 UsdPhysics USD 后自动进入第三步。
   - STEP 卡片顺序与选面配置细节：
     - **主从式按钮列表（左侧各栏，避免一屏堆满卡片）**：组件归属 / Link / 运动副 / 逐 Link 碰撞 / 特征建议各栏只渲染一列紧凑按钮（名称 + 关键摘要 + 状态 ✓/⚠，列表可滚动），默认不展开任何编辑卡片；点击某个按钮在列表下方展开**该项唯一**的详情卡片（组件、碰撞、建议再点一次可收起），`+ 新建 Link` / `+ 新建运动副` 位于对应栏标题右侧；右侧模型树或 3D 单击 Link / 运动副会同步展开对应详情并高亮按钮，重命名 id 或切换运动副类型后详情保持展开；各栏冗长说明折叠为可展开的「说明」。
     - **组件 → Link 分组（含材料 / 密度 / 质量覆盖）**：每个 CAD 组件默认一个 Link，由你勾选合并固连组件（多个组件同属一个刚体）；每个 Link 可选材料（铝/钢/不锈钢/钛/碳纤维/ABS/PLA/黄铜/尼龙）并填写密度 kg/m³，**默认质量 = STEP B-rep 精确体积 × 密度**，惯量由 OCCT `VolumeProperties` + `MatrixOfInertia` 精确积分；另提供「质量覆盖 (kg，可选)」输入，留空即用体积×密度默认值，填写正数则直接覆盖质量（惯量按新/旧质量比例缩放、密度反算为 `质量/体积`、`mass_source=user_override_mass`，留空则恢复默认）；新建运动副时父 Link / 子 Link 默认均为「（请选择）」不自动预选，缺失时卡片与「生成 USD」校验都会提示，父/子相同会被拦截；
     - **运动副配置（选面定义运动关系，无 anchor/axis 输入框）**：新建/编辑运动副时只选类型、父/子 Link 与 B-rep 面，几何由后端按所选面自动解析并只读展示：<br>· 转动副 / 移动副：在父面 / 子面的 **face-box** 里点击「在模型上选圆柱面…」进入点选模式（顶部出现绿色提示条，3D 光标变十字），直接在 3D 模型上点击对应 Link 的**圆柱面**（只需选一侧；两侧都选时要求共轴：轴线夹角 ≤5°、轴距 ≤max(1.5mm, 0.12r)，锚点取两段圆柱中点在公共轴线上的投影）；点选模式下只接受目标 Link 上符合当前运动副类型的面，点空白/错误面会 toast 提示，Esc / 右键 / 取消按钮退出；<br>· 球副：同样点击「在模型上选球面/圆柱面…」在 3D 模型上选**球面**（两侧都选时要求同心，球心距 ≤2mm）；也可再选另一侧**圆柱面**作轴线校验（球心到轴线距离 ≤2mm）；<br>· 固定副：无需选面。<br>悬停模型上的特征面时出现**绿色半透明表面高亮壳**（内外双壳，外圆柱与内孔都可见）+ 拾取提示；选中的面在 3D 视口高亮（蓝 = 父侧面，黄 = 子侧面，独立选中特征 = 粉色；圆柱同时画轴线 + 端面圆环，球面画线框球 + 球心标记）。限位（转动副 ° / 移动副 mm，留空不限位）仍在卡片内设置；
     - **父/子零件 3D 直接点选（Link / 刚体）**：STEP 运动副卡片提供「在 3D 中选父 Link / 在 3D 中选子 Link」按钮，ready 阶段（USD / URDF / 示例）运动副卡片提供「在 3D 中选父刚体 / 在 3D 中选子刚体」按钮。点击进入零件点选模式：顶部出现绿色提示条、3D 光标变十字、按钮变为「点击模型中的…（取消）」；鼠标悬停任意零件时**整块 Link / 刚体高亮为绿色**（STEP 按组件所属 Link 聚合高亮，ready 按刚体高亮），右侧模型树对应 Link/刚体行同步 `.hovering` 高亮，`#pick-tip` 显示 Link/刚体名称与将要设置的角色（父/子）；单击即回填对应下拉框并退出点选（STEP 会清空该侧旧特征面并自动重新解析几何；ready 只回填下拉，需点击「应用运动副修改」生效）。点空白提示未命中；父/子选中同一零件会拦截并提示；Esc / 右键 / 取消按钮 / 切换模型树选择 / 切换向导步骤都会退出点选。原下拉框保留（世界固定等场景仍可从下拉选择）。
     - **特征面识别与自动匹配（可选）**：`/api/step/suggest` 返回当前 Link 分组下**全部**识别到的圆柱面/球面目录 `features[]`（`fid / kind / link / comp / r_mm / 轴向长度或球心` 等）以及自动匹配候选；候选默认全部**不勾选**，「应用勾选建议」会对每条勾选候选按所选面重新调用解析（用户改了类型导致面不匹配会明确报错并跳过），**不会自动填静/动平台或驱动件**；应用后仍可在卡片中改选任意面；
     - **CAD 风格模型导航 / 零件树（右侧面板）**：右侧「模型导航」提供三个页签——**模型树**（按静平台/第一个 Link 为根，`Link → Joint → 子 Link` 层级嵌套，支持闭环/世界/未归属运动副标记；每行显示静/动平台、驱动、件数、解析状态 `✓/⚠` 徽标与折叠箭头，`◉` 可隐藏/显示 Link；单击选中与 3D 高亮、左侧卡片双向同步并滚动定位，双击跳到左侧输入框编辑）、**特征面**（按 Link 分组的圆柱面/球面库，显示半径/长度/元件与父/子面标记，可直接点「设为父侧面/子侧面」绑定到当前运动副；过滤与折叠）、**运动副**（平铺全部运动副及连接/驱动/状态）。工具栏支持 `+ Link`、`+ 运动副`、`重识别面`、`折叠/展开`、`全部显示`、`适应视图`，并带搜索框筛选节点；底部「当前选择 · 属性」卡片展示 Link 组件/材料/密度或运动副解析结果/限位，或特征面的半径/面积/轴线/球心及可用绑定按钮（不满足父子归属或类型的按钮会禁用并说明原因）。第三步「运动学建模与计算」与第四步「运动学仿真与导出」时右侧自动切回螺旋分析/空态；ready 阶段的配置页也复用同一模型树，展示刚体（`/World/Bodies/...`）与关节、驱动/闭环徽标，并支持隐藏刚体、树↔左侧运动副卡片选择同步；
     - **3D 视口直接选面 + 双向悬停高亮（CAD 风格）**：运动副卡片的父/子面已从原生 `<select>` 改为 face-box + 「在模型上选…」按钮。点击按钮进入点选模式（卡片绿色脉冲、顶部提示条、3D 十字光标），鼠标悬停目标 Link 上的圆柱面/球面时：模型上出现绿色半透明表面高亮壳 + `#pick-tip` 显示类型/半径/所属 Link/将绑定为父或子侧面；右侧「特征面」页签对应特征行与所属 Link 分组头（即使折叠）同步 `.hovering` 绿色高亮，模型树页签对应 Link 行也高亮；单击即可绑定并退出点选模式（Esc / 右键 / 取消按钮也可取消）。反过来，鼠标悬停在右侧「特征面」列表行会直接在 3D 模型上预高亮该面，悬停在模型树 Link 行会预高亮该 Link（离开恢复选中态）；点击特征行选中该特征（粉色高亮，3D↔属性卡↔模型树同步），不再叠加绿色悬停壳。未进入点选模式时仍保留旧能力：选中一个运动副后直接点击其父/子 Link 的面即可绑定，点击其他 Link/类型不匹配的面会 toast 拦截；未选中运动副时点击面选中该特征，点击零件选中所属 Link。刚体/特征面拾取采用不可见低面数代理网格做 Raycaster，命中后按「点到真实半径相对误差」在多个重叠同轴面中择优；
     - **ready 阶段（建模 / 仿真）继续用「选择过滤器」选面**：STEP 模型进入 ready 后 BRep 特征面不再丢失——后端 `state.session` 仍返回 `features[]`（圆柱面 / 球面，`f.frame='body'`、`f.body=<刚体 id>`，几何已由 `cad_origin_m` 换算到所属刚体局部坐标系，`feature_stats` 给出数量；USD / URDF 无 BRep 面则为空数组）。前端把不可见拾取代理网格与悬停 / 选中高亮壳直接挂到对应刚体网格 `viewer.meshById.get(body)` 下，随 `body_poses`（FK 滑块、IK 拖动、动画插帧、步进）自动变换，永远贴合当前位姿；射线命中点先 `worldToLocal` 回刚体局部系再与真实半径比对择优。`#sel-filter` 在第二步（ready）、第三步、第四步均可用：**仅面**在 STEP 来源的 ready 会话中可选（悬停绿色高亮 + 提示，单击选中该特征面并弹出 toast「已选中圆柱面/球面 … 所属刚体 …」，直接 `navSel.kind='feature'` 高亮粉色壳 + 轻微刚体光晕，不做运动副绑定）；**仅体**点击选中 Link / 刚体；**无过滤器**保持与 STEP 配置阶段一致的面优先；USD / URDF 无特征面时会话里「仅面」option 保持禁用，过滤器其余选项不受影响（修复此前进入 ready 后整个过滤器不可用 / 仅面被禁的问题）。第二步 ready 配置页的右侧「特征面」页签同时启用（列出 ready 特征面、支持折叠 / 搜索 / 悬停预览 / 点击选中高亮，属性卡标注「刚体局部坐标 / 随所属刚体运动」并提供「选中所属刚体」）；悬停刚体（仅体 / 无过滤器）仍按刚体高亮与提示。
     - **3D 视口右键零件显隐 / 空白处反转隐藏（模型树共用）**：在 3D 视口中**右键短按**（位移 ≤4px）零件即弹出显隐菜单——标题显示 Link/刚体名与所属（`Link [id] · N 个组件` / `刚体 [id]`）及当前显示状态，菜单项：`隐藏此零件`（已隐藏时为 `显示此零件`）/ `仅显示此零件（隔离）` / `反转隐藏`（附 `可见 ⇄ 隐藏` 计数）/ `显示全部` / `隐藏全部`；**右键短按空白处**弹出全局菜单：`反转隐藏` / `显示全部` / `隐藏全部`；隐藏后左上角 HUD 出现提示条 `◌ 已隐藏 N / M 个零件` + `⇄ 反转隐藏` / `显示全部` 快捷按钮。隐藏集合沿用 `nav.hiddenComps`（STEP 阶段按 Link 整组或未分组组件）/ `nav.hiddenBodies`（ready 阶段按刚体），与模型树行 `◉` 按钮、工具栏「全部显示」共用同一数据源；在模型树 Link 行上右键也弹出同一菜单（隐藏行可在此重新显示）。**与 CAD 鼠标键位共存**：右键拖动（位移 >4px，任意键位预设下的平移/旋转）仍导航且不弹菜单；3D 拾取模式（选面 / 选父/子零件 / 选平台）下右键仍是取消拾取、不弹菜单；Esc / 点击菜单外 / 滚轮 / 失焦自动关闭菜单；菜单挂到 `body` 且 `position:fixed`，自动避让视口右/下边界，亮/暗主题各有配色。STEP 阶段被整组隐藏的 Link 其特征面同步退出 3D 拾取与悬停（`viewer.setHiddenFeatureLinks`），ready 阶段被隐藏刚体的特征面沿用既有 `hiddenBody` 过滤。调试句柄 `window.__parikDebug.vis() / projectPart() / hitAt() / featAt()` 供自动化回归读取显隐快照与屏幕投影。
     - **哑光模型外观（哑光材质 + 柔和漫反射布光）**：模型本体（STEP 配置阶段组件 / ready 阶段刚体 / USD 刚体）统一经 `makeModelMaterial(col)` 生成 `MeshStandardMaterial`：`metalness=0`、`roughness=0.95`（高粗糙度非金属，去掉镜面高光与油亮反光），并把过亮的 CAD 浅色/纯白基色压到温和的漫反射区间（最大通道 ≤0.85 后再 ×0.92），避免受光后整块泛白；场景灯光改为哑光漫反射布光（半球光 + 中性主光 / 补光 / 弱轮廓光，总照度约 1.1，暗 / 亮主题分别适配，见 `init()` 与 `viewer.applyTheme()`），只保留柔和的明暗梯度，便于分辨圆柱面 / 球面 / 平面等特征；选中高亮仍通过 `mat.emissive` 实现（仅选中件发光），与哑光底色区分明显。调试句柄 `window.__parikDebug.modelMats()` 可读取当前模型材质参数（`type / metalness / roughness / emissive`）。
     - **ready 阶段按特征面新建运动副（`+ 新建运动副`）**：「运动副确认 / 编辑」卡片头部新增计数标题（`运动副（N）`）与 **`+ 新建运动副`** 按钮（无可用特征面时禁用并提示仅 STEP 来源模型支持）。点击后在运动副列表末尾追加虚线 **草稿卡**（`[data-rj-draft]`，不计入已有关节收集）：填名称 → 选类型（转动 / 移动 / 球副 / 固定副）→ 选父/子刚体（下拉或「在 3D 中选父/子刚体」，父默认当前静平台）→ 选特征面——父/子侧面各有一个按刚体与类型过滤的 **特征面下拉**（`revolute/prismatic` 仅列圆柱面，`spherical` 列球面/圆柱面）和「在模型上选…」按钮（3D 点选时只接受对应刚体且类型匹配的圆柱面 / 球面并高亮）；`fixed` 无需选面。选定刚体与特征面后前端调用 `POST /api/joints/resolve` 由后端按圆柱面轴线 / 球面球心自动解析锚点与轴向（**不提供手填坐标**；两侧面不共轴 / 不同心 / 球心不在轴线上时后端返回原因，解析通过前「添加运动副」保持禁用）；解析通过点击「添加运动副」调用 `POST /api/joints/add`，后端按所选特征面新建关节并**原子重建**闭环模型与诊断，成功后草稿关闭、关节数 +1、特征面保留、新卡锚点 / 轴向回填后端解析结果（限位可在添加后继续调整或删除）。切换类型会自动清空不兼容的面、重置限位并重新解析；取消 / Esc / 右键 / 切换向导步骤会退出点选，`取消` 按钮关闭草稿。调试句柄 `window.__parikDebug.readyDraft()` 可读取草稿状态（回归脚本 `ready_add_joint.mjs` 24+ 项断言）。
     - **多实体 STEP 拆分**：若一个 STEP 零件标签的 shape 是含多个 `TopoDS_SOLID` 的 compound（例如用户上传的 `EAR-0112` 含 5 个实体），`load_step` 会按 solid 拆成多个组件（`c000..c004`，名称 `EAR-0112` / `EAR-0112 #2`...，`label_path` 带 `/solidN`，元数据 `solid_index / solid_count`），默认各自生成一个 Link，避免导入后只显示一个合并 Link；NECK 等单实体标签文件仍保持原组件数；
     - **静平台 / 动平台 / 驱动件**：完全由你选择。
   - 识别规则（`par_ik/features.py`，仅用于生成候选建议）：
     - 圆柱 ↔ 圆柱：轴向夹角 ≤2°、轴线距离 ≤0.6mm、半径比 ≥0.78、半径差 ≤1.5mm、半径 ≥2mm、面积 ≥4mm²、轴向间隙 ≤1mm → 建议 `revolute`（圆柱面几何本身无法区分转动/移动副，需用户确认是否改为 `prismatic`）；
     - 球 ↔ 球：球心距 ≤0.8mm、半径 ≥2mm、面积足够 → `spherical`；
     - 球心 ↔ 另一组件圆柱轴线：圆柱半径在球半径 10%~95% 且 ≥0.8mm、轴线距离 ≤0.6mm、球心投影落在圆柱轴向范围内 → `spherical`；
     - 同一组件内共轴同半径/同心同半径的碎面自动合并；每个无序 Link 对只保留最高置信度候选；建议摘要中的 base/ee 仅作参考，需要用户自己选择。
     - 组件→Link 分组仍是区分“刚性固定件”和“相对运动件”的关键：例如 NECK 中 `LINK2+NECK11` 应合并为一个 Link（球头与远架杆固连），`NECK8×3` 合并为 base，`M_PLATFORM` 为 platform。对 `NECK_stp.stp` 可点「可选：载入 3-RRS 示例分组」快速得到示例分组（8 Link / 9 Joint），也可完全从 13 个组件手动归并并手工新建运动副。
3. **③ 运动学建模与计算**：点击「执行运动学建模与计算」，后端建立统一闭环约束模型 → 约束雅可比与螺旋零空间 → 动平台自由度/允许运动 → 驱动完备性 → 链路位姿与闭环残差。完成后左栏显示建模结果（平台自由度、1R/1T 分解、约束秩、拓扑、驱动条件数、当前残差与初始位姿）并解锁「下一步：运动学仿真 →」。若返回第二步改动平台/驱动/运动副，配置签名变化会使建模结果自动失效。
4. **④ 运动学仿真与导出**：IK / FK / 运动动画 / 质量与 USD 物理 / 运动趋势 / 导出。顶栏「导出 USD」与左侧主导出按钮只在建模完成后启用；点击任一「导出 USD」都会先打开系统另存为对话框选择电脑上的保存位置（首次在豆包内置浏览器中会先弹一次网站文件权限确认，允许后进入另存为；取消则中止导出并提示），保存完成后才提示成功并附服务端副本链接；「← 返回建模计算」「← 返回修改运动副」可随时回退。

> 单位：前端配置界面使用显示单位（anchor mm、限位 °/mm），内部与 API 配置 JSON 使用 SI（m、rad）。轴向分量的 `0` 必须保留（例如水平转轴 `[0.51, -0.86, 0]` 的 z=0）。`/api/joints` 请求体为 `{session_id, joints:[{id, type, parent, child, anchor_mm:[mm×3], axis:[世界系×3], lower, upper}]}`，输入/输出限位均为显示单位（转动 ° / 移动 mm）。

### B. 仿真工作区卡片（第四步）

> **界面收纳（第四步 / 第二步）**：卡片按功能归组为「大按钮 → 点开才显示组内小功能」（手风琴式，`web/ui.js` 在加载时把原卡片原样搬进 `.acc-group`，全部元素 id 与事件委托不变，原有逻辑无需知晓收纳层）。第四步左栏 6 组：**运动学求解（IK / FK）**、**六维力 · 关节力矩**、**运动趋势**、**运动动画**、**质量参数与 USD 物理**、**导出**；第二步 3 组：平台与驱动件确认 / 运动副确认 · 编辑 / 碰撞设置。首组默认展开、其余收起，展开状态持久化到 `localStorage['parik-ui-acc']`；组内聚焦或卡片被业务逻辑打上 `.selected/.active`（如右侧模型树点选运动副）时自动展开所在组。顶栏 `wiz-nav-card` 的「导出 USD / 导出报告」按钮始终可见。

| 卡片 | 功能 |
|---|---|
| 平台与驱动（第二步） | 重新指定静/动平台（重新归一化基座系），勾选 1-DOF 关节作为驱动件，分析驱动秩与完备性；下方通用建模诊断检查连通性、活跃刚体、关节类型、螺旋自由度与驱动数量是否匹配 |
| 逆解 IK | **按螺旋允许自由度动态生成**：3-RRS 只有 3 个控件（转动 R1/R2 + 移动 T1），四杆只有 1 个（R1），五杆 2 个（R1、T1），Stewart 6 个（R1–R3, T1–T3）；每个控件支持滑块拖动、数值输入、+/− 点动；**滑块范围由螺旋理论 + 各 1-DOF 关节限位在当前位形下一阶估计（`range_pos/range_neg`，支持正负非对称，并显示「关节限位估计行程：+X / −Y」；双向都被限位夹死时滑块禁用）**；后端沿当前瞬时螺旋 `ΔT=Exp(ξ·δ)` 增量求解，大增量自动分步并重新取瞬时螺旋轴，**交互拖动时每子步放宽到 2°/8mm（非交互仍 0.5°/2mm），失败时自动二分步长自适应细分（最多 4 层），每子步仍做闭环与螺旋降秩检查**；拖动链路无固定节流（空闲即发、在途只保留最新输入、回包立即续发），lite 响应驱动 3D 以 30ms 指数平滑 60fps 追随，结果框每 75ms 节流刷新；「滑杆归零」只把增量显示清零、不移动机构 |
| 驱动正解 FK | 每个驱动一条**实时滑块** + 数值输入，拖动同样走无固定节流的在途合并链路与 60fps 平滑追随；显示闭环收敛状态、动平台位姿、迭代次数与实时响应 ms；大步长自动分段延拓 |
| 运动动画 | 卡片顶部两个大标签：**A 起终点插补**——点「起点←当前位姿」把当前位形记为起点，用 IK/FK 移到目标后点「终点←当前位姿」，输入末端平均速度 mm/s（或手动时长）、fps、插补方式，生成逐帧闭环轨迹；**B 录制路径 · 多项式速度**——点「开始录制」后拖动「驱动正解 FK」滑块（或 IK 滑杆 / 3D 拖拽）实时采集路径路点，「停止录制」后可继续录制或清空；选择路径拟合阶数（3/5/7/9）与速度时间律（匀速 / 三次 S 曲线 / 五次 S 曲线 / 线性 v₀→v₁ / 自定义 c₀..c₃）后「生成多项式动画」= 路点拟合多项式路径 P(u) × 速度时间律 s(τ) 逐帧闭环 FK；两种方式共用输出参数（平均速度 / fps / 手动时长）与播放/暂停、停止回到目标、循环、进度拖动、轨迹 JSON 导出（方式 B 额外附录制路点）、播放同时录制 3D 视口 WebM。生成后前端预解算全部帧缓存，播放时按显示刷新率在相邻帧间连续插值；播放/录制自动切到**演示视图**隐藏叠加层，可随时点视口右上角「演示」手动开关 |
| 六维力 · 逆运动学关节力矩（逆动力学） | 给动平台参考点 P（动平台体坐标系原点）施加**六维外载** `W_P = [Mx, My, Mz; Fx, Fy, Fz]`（基座空间系，N·m / N），并给定 P 点速度 `v_P` · 角速度 `ω` 与加速度 `a_P` · 角加速度 `α`（SI，基座空间系），由**虚功率原理 + 闭环加速度消元**一次性求出各驱动关节所需广义力矩/推力 `τ`，并分解为 **惯性 / 重力 / 外载** 三分项（惯性项含全部运动刚体：球副被动连杆 + 动平台；静平台 Jb=0 不参算）；结果表给出每驱动 `τ 总 / 惯性 / 重力 / 外载 / q̈_a`，下方给出 **速度残差 |ΔV|**（目标旋量中不可达分量，最小二乘投影）、**加速度残差 |ΔA|**（超出驱动加速度子空间，由约束反力承担）、**虚功率恒等式** `τ·q̇ = ΣP_惯性 − ΣP_重力 − P_外载` 的功率值与残差、以及按物理卡 `revolute/prismatic_max_force` 的**驱动上限校核**（超限行标红）；「重力保持」一键清零输入并求静止位形的重力保持力矩；可勾选「计重力 / 计惯性」。3D 视口在 P 点画玫红作用点、玫红外力箭头与紫色外力矩箭头（HUD「图层」组新增「外载」开关，图例同步）。 |
| 质量参数与 USD 物理 | 每个刚体表格显示体积、质量来源、**质心 [mm]**、**主惯量（科学计数法，如 `[2.466e-4, 2.466e-4, 3.949e-4] kg·m²`）**、当前质量/材料/密度；材料下拉 = **`STEP 导入参数（原…）`（默认，即导入/建模时定格的材料·密度·质量·质心·主惯量快照）+ 常见工程材料 20 种（金属 9 / 复合材料·无机 3 / 工程塑料·弹性体 8）+ `自定义（材料名 · 密度）`**；手动改密度/质量覆盖会自动切到「自定义」并保留材料名，再选回「STEP 导入参数」逐项恢复原值（惯量按质量比例同步缩放）。可展开设置静/动摩擦、恢复系数、转动/移动驱动刚度阻尼最大力、重力向量、碰撞近似、RL 控制频率、自碰撞。卡片内有 **`复用到下方「导出 USD」` 开关**（默认开）：开 = USD 导出直接写本卡已应用的力学参数；关 = 导出改用「导出」卡中的**自定义 USD 导出参数**（逐刚体材料 / 密度 / 质量覆盖 + 独立全局摩擦 / 驱动 / 重力 / 碰撞 / RL 频率 / 自碰撞，可在导出卡折叠面板中改、保存或「从上方力学参数复制」），**完全不影响本卡与逆动力学**。卡片顶部 `<details>` 逐项说明 USD 实际写入内容（MassAPI、CollisionAPI/MeshCollisionAPI、全局唯一 PhysicsMaterial、PhysicsScene、ArticulationRootAPI、DriveAPI、WorldFix、闭环关节处理、`parIK:rl:*`；不写外观材质/颜色、不按刚体分别设摩擦）。质量来源支持 STEP `cad_brep`、USD 网格 `mesh_polyhedron`、`usd_mass_api`、URDF `<inertial>` `urdf_inertial` 等 |
| 运动趋势 | 给定驱动速率 → 全部连杆速度/角速度与末端 Twist；或给定末端 Twist → 反求驱动速率与全部连杆速度场 |
| 导出 | **点击「导出 USD」会先弹出系统「另存为」对话框，由你选择电脑上的保存位置和文件名**（File System Access API，建议默认名 `<机构名>_<session>.usda`），确认后后端生成并直接把 ASCII USD 内容写入所选位置；保存成功后显示「✅ 已保存到你选择的位置：xxx.usda」并保留「再次下载服务端副本」链接。取消对话框则中止导出并提示。浏览器不支持或被策略禁止时回退为传统下载链接并明确提示。USD 含 UsdPhysics + RL 元数据与碰撞配置，可再次导入；卡片顶部有**参数来源条**（复用物理卡 / 自定义 USD 参数，含导出总质量与摩擦数值）与「自定义 USD 导出物理参数…」折叠面板（逐刚体材料/密度/质量 + 全局参数，保存后写入 `parIK:physics:paramsSource` 标记来源）。导出 Markdown 分析报告；动画卡的轨迹 JSON / WebM 在浏览器本地生成下载 |

**USD 强化学习就绪内容**（导出与重读均保留）：
- `/World`：`UsdPhysics.ArticulationRootAPI` + `physxArticulation:enabledSelfCollisions` + `parIK:rl:*` 元数据（`actionDim`、`actionSpace=driver_position_targets`、`driverOrder`、`driverLimits`、`jointOrder`、`jointLimits`、`linkMassesKg`、`eeMassKg`、`dt`、`gravity`、`controlMode`、`ready` 等）；
- `/World/PhysicsScene`：重力方向/大小；`/World/Looks/PhysicsMaterial`：`UsdPhysics.MaterialAPI` 静/动摩擦与恢复系数，并绑定到所有碰撞 mesh；
- 每个刚体：`UsdPhysics.RigidBodyAPI` + `MassAPI`（质量、质心、对角主惯量、主轴四元数）+ 视觉 `Mesh` + `CollisionAPI` + `MeshCollisionAPI` + 自定义 `parIK:material/density/massSource/volumeM3`；
- 驱动关节：`UsdPhysics.DriveAPI`（`angular/linear`，`type=force`，stiffness/damping/maxForce/targetPosition/targetVelocity）；
- 自动为静平台生成锚定到世界的 `FixedJoint`（`parIK:autoWorldAnchor=True`），重读时自动跳过，不污染机构拓扑。

中间视口：左键旋转、右键平移、滚轮缩放（**可切换为各 CAD 软件的原生导航键位，见下方「鼠标键位方案」**）；开关网格/关节锚点与转轴/约束力线/转轴/目标 ghost/趋势箭头；视图适应/等轴测/俯视/主视；**「演示」按钮**一键隐藏全部叠加层（网格淡化）只留机构本体，动画播放/录制时自动开启并在结束时自动关闭（手动开启的不受自动关闭影响）。lite 更新只改刚体位姿与缓存的关节标记，不重建网格/约束几何，并对未变化的约束告警跳过 DOM 重建；全部 Three.js 资源本地离线（`web/vendor/`）。

> **鼠标键位方案（CAD 导航键位适配 + 自定义）**：视口右下角提示条内嵌「键位」按钮（显示当前方案简称，如 `键位 默认 / UG/NX / SolidWorks / Creo / FreeCAD / Fusion 360 / 自定义`），点击弹出 `.mouse-nav-pop` 弹层：上方单选卡片切换预设，中间以键帽 chips 列出当前方案的**完整绑定**（含和弦附加手势），下方三行「旋转 / 平移 / 缩放 → 鼠标按键 + 修饰键（无 / Shift / Ctrl / Ctrl+Shift / Alt / Alt+Shift / Alt+Ctrl）」可直接编辑，**改动任一项立即切到「自定义」并生效**；若两项动作绑到同一组合，弹层给出 ⚠ 冲突提示并按 旋转 → 平移 → 缩放 优先级生效。「恢复默认」一键回到本软件默认键位。选择保存在 `localStorage['parik-ui-mouse']`（`{preset, custom}`，含合法性校验），刷新后恢复；HUD 底部提示文字与「演示视图」提示互不覆盖（`#hud-hint-text`），3D 视口宽度 < 1000px 时提示条自动叠放到左下角图例上方并动态上移弹层，长键位提示不截断、不遮图例。**滚轮缩放与左键单击拾取（位移 ≤ 5px）在任何方案下都保持可用**。
>
> | 方案 | 旋转 | 平移 | 缩放 | 备注（原生默认，已核实） |
> |---|---|---|---|---|
> | 本软件默认 | 左键拖动 | 右键拖动 | 滚轮 / 中键拖动 | 原行为，向后兼容 |
> | UG / NX（Siemens） | 中键 | Shift+中键 | Ctrl+中键（另：中键+左键 和弦） | 另支持 中键+右键 和弦平移 |
> | SolidWorks | 中键 | Ctrl+中键 | Shift+中键 | 官方帮助默认 |
> | Creo（PTC） | 中键（Spin） | Shift+中键 | Ctrl+中键 | Creo Parametric 默认 |
> | FreeCAD | 中键+左键拖动（或 中键+右键）旋转；另 Shift+右键 | 中键（另 Ctrl+右键） | Ctrl+Shift+右键 | 默认 CAD 导航样式 |
> | Fusion 360 | Shift+中键 | 中键 | 滚轮 / Ctrl+Shift+中键 | 默认 Fusion 方案（中键=平移，与 SW 相反） |
> | 自定义 | 自选 按键 × 修饰键 | 同左 | 同左 | 冲突检测 + 优先级提示 |
>
> **底层原理（为何要在捕获阶段改 `mouseButtons`）**：老版 `OrbitControls` 只在 `pointerdown → onMouseDown` 里按 `event.button` 读取 `controls.mouseButtons.LEFT/MIDDLE/RIGHT`，而且对 ROTATE / PAN 遇到 `ctrl | meta | shift` 会**自动互换**（ROTATE→PAN、PAN→ROTATE），直接绑定无法表达「Ctrl+中键=缩放」「Shift+中键=旋转」这类组合。因此在画布上注册**捕获阶段** `pointerdown`（早于 OrbitControls 的冒泡监听）：先按当前方案解析「按键 + 修饰键 + 已按住的其他键（`event.buttons` 位掩码：左 1 / 右 2 / 中 4）」得到用户期望动作，再对互换规则做**反变换**写入 `mouseButtons`（期望 ROTATE 且带修饰键 → 写 PAN；期望 PAN 且带修饰键 → 写 ROTATE；DOLLY 不受影响；未命中任何规则 → 写 `-1` 使该拖动不导航，左键拾取不受影响）。**和弦手势**（如 FreeCAD 中键+左键旋转、NX 中键+右键平移）：按 Pointer Events 规范，已按住一键时再按另一键不会触发 `pointerdown` 而是带 `button` 的 `pointermove`，故在捕获阶段 `pointermove` 里比较 `event.buttons` 新增位识别出新按下的键，解析为动作后合成一次 `pointerdown` 交给 OrbitControls 切换状态（松开任一键即结束本次拖动）。

右侧分析栏：自由度主卡（螺旋理论 DOF 与数值 DOF 交叉校验）、允许运动空间分解（纯移动方向、转动螺旋、节距与轴上点）、约束螺旋基（力/力偶/力螺线、作用线与过点 q）、每条支链螺旋系、驱动完备性（奇异值、条件数）、连杆位姿/关节状态、运动趋势表。

> 动态自由度 IK 与关节限位说明：IK 面板不再固定显示 6 个位姿滑块，而是严格由 `analysis.platform.dof_controls` 决定控件数量、方向与由关节限位估计的可用行程（例如 3-RRS 为 2R1T → 2 个转动 + 1 个移动；Stewart 初始位形各通道正负行程非对称，如 T3 约 `+281.2 / −112.5 mm`）。滑块值是“本次累计增量”，不是绝对位姿坐标；「滑杆归零」后从当前位姿继续增量。FK 拖动会移动位姿基准并自动把 IK 增量滑杆归零。**每一步子步后都会按关节限位投影裁剪，数值输入超过可用行程仍可提交并由后端按实际限位判定；触达限位时结果显示为「触达限位：驱动 R5（机架–l4）（下限）」并标记 `limit_blocked`。**

---

## 3. 目录结构

```
D:\ParallelIKStudio
├─ par_ik\
│  ├─ math3d.py      # SE(3)、旋转/四元数/欧拉角、axis_to_rotation
│  ├─ model.py       # Mechanism / Body / Joint 数据结构
│  ├─ mass_props.py  # 材料密度表、网格多面体体积/质心/惯量积分、质量合并与主轴变换
│  ├─ usd_io.py      # USD 读写（UsdPhysics 关节/质量/碰撞/材质/场景/驱动、RL 元数据、parIK hints）
│  ├─ step_io.py     # STEP 读取/网格化/组件提取/特征提取；OCCT B-rep 精确质量属性；配置校验 build
│  ├─ urdf_io.py     # URDF 导入：link/joint（fixed/revolute/continuous/prismatic/floating→spherical）、visual 基本几何与 STL/OBJ、inertial 质量属性、闭环关节扩展与 warnings
│  ├─ features.py    # B-rep 圆柱面/球面特征识别、跨 Link 运动副自动建议、3-RRS 特征配置
│  ├─ kinematics.py  # 通用闭环运动学：树+BFS、正运动、闭环残差与雅可比、IK/FK、图论 DOF
│  ├─ screw.py       # 螺旋理论：Twist/Wrench 互易、支链约束、全局约束基、驱动完备性、运动趋势
│  ├─ dynamics.py    # 逆动力学：速度/加速度层最小二乘投影 + 虚功率原理求各驱动力矩（含六维外载 / 重力 / 全连杆惯性）与功率校核
│  ├─ session.py     # 会话：打开/配置/运动副编辑/碰撞与物理参数/IK/FK/趋势/逆动力学/动画规划/导出/序列化/轻量实时包
│  ├─ server.py      # 标准库 ThreadingHTTPServer + REST API + 静态文件
│  ├─ cli.py / __main__.py
├─ web\              # index.html / style.css / app.js / ui.js / vendor(three.min.js, OrbitControls.js)（四步向导式界面，亮/暗双主题，左右栏可拖拽调宽）
├─ samples\          # 3rrs_neck.usda、stewart_6sps.usda、fourbar_rrrr.usda、fivebar_2dof.usda、fivebar_2dof.urdf、neck_step_demo_config.json
├─ scripts\          # make_samples.py、probe_step.py、publish_public.ps1（cloudflared 方案）、tunnel_watchdog.ps1（公网隧道看门狗：守护 8760 后端 + Tunnelmole 隧道 + 同步运行器 webUrl）
├─ runner\           # 桌面运行器 ComputeRunner.cs / build.bat / ParallelIK-ComputeRunner.exe（轻量）
├─ extension\        # 旧版浏览器扩展（仍可用）
├─ tools\            # 本地运行时依赖（已 .gitignore）：cloudflared.exe、node\node.exe（独立 node v22，脱离 sandbox_runtime）、tunnelmole\（npm 模块）
├─ tests\            # test_core.py、test_server.py、test_multiuser.py、test_elbow_modes.py（unittest，68 项，其中 5 项 STEP 相关在无样例文件时跳过）
├─ outputs\          # 运行时导出的 USD、报告、上传副本
├─ requirements.txt
├─ run_server.bat
└─ README.md
```

---

## 4. 数学模型与底层原理

### 4.1 位姿与统一闭环约束
每个刚体有体坐标系，齐次变换 `T = [R, p; 0, 1]`。单个关节连接 `body0`(父) 与 `body1`(子)，关节局部坐标系由 `T0 / T1` 分别相对 body0 / body1 描述：

```
单关节约束：  T_b0(q) · T0 · M_j(q_j) = T_b1(q) · T1
M_j(q_j)    = Exp(ξ_j · q_j)                       （转动/移动副，1 维）
球副：        3 维旋转参数化（局部张量积 / 旋转向量）
```

- **树形部分**（由 base 出发 BFS 选择生成树）：给定种子 `q`，所有刚体位姿由 `forward(q)` 唯一算出。
- **闭环部分**（非树边关节，例如 3-RRS 的三个球铰中两个闭合边、Stewart 的支链闭合）：上式在种子 `q` 处可能不满足，`closure_errors(q)` 返回各闭环关节的位置/姿态残差。
- **广义坐标数** `n_q = Σ 关节自由度`，闭环约束雅可比 `J_closure` 的秩为 `rank_closure`。
  图论自由度为 `n_q − rank_closure`；平台瞬时自由度 `F = 6 − rank(W)`；内部被动自由度 = 图论总自由度 − `F`。

### 4.2 螺旋理论与自由度
Twist（运动螺旋）坐标取 `[ω; v_O]`（角速度；基座原点处线速度），Wrench（力螺旋）取 `[f; m_O]`（力；基座原点力矩）。两者互易积：

```
ξᵀ ζ = ω · m_O + v_O · f = 0
```

- 对于过空间点 `q` 的纯转动关节（单位轴 `ω̂`）：`ξ = [ω̂; −ω̂ × q]`。
- 对于纯移动关节（方向 `v̂`）：`ξ = [0; v̂]`。
- 在基座系、平台参考点处，用每个关节在**当前位形 `q`** 的空间螺旋/或相对于平台参考点的螺旋，重定位组成支链瞬时 Twist 系 `T_l`（`6 × n_l` 列）。支链约束空间为：
  `N_l = null(T_lᵀ)`（即与支链所有瞬时 Twist 互易的 Wrench 集合）。
- 合并全部支链约束列得到 `W`（`6 × m`）。全局独立约束基用**列主元 QR**选取 `W` 中线性无关的原始支链约束列（避免把不同支链的 Wrench 做 SVD 线性组合而产生无量纲混合的非物理“纯力偶”）。
- 平台瞬时自由度：

```
F = 6 − rank(W)
V = null(Wᵀ)          允许的末端 Twist 空间，dim V = F
```

从 `V` 中分解运动类型（“2R1T”“3R3T”“3R（纯转动）”等）：
- 角速度投影 `V_ω`（取每个基的 ω 分量），`r_R = rank(V_ω)` 为转动自由度数；
- 纯移动方向个数 = `F − r_R`，从 `V` 中找 ω=0 的纯移动方向；
- 转动螺旋给出瞬时转轴方向、轴上点 `q` 与节距 `h = (ω·v_O)/|ω|²`（纯转动 h=0）。

**说明**：这是瞬时（一阶）自由度分析，不代替全周运动分支/奇异路径研究；在奇异位形处约束秩可能升高。

**自由度控制通道 `dof_controls`**：`analyze_platform` 把允许 Twist 空间分解成可直接驱动的 UI 控件列表：
- 每个主转动螺旋 → 一个转动控件 `Rk`（`unit="deg"`, `kind="rotation"|"screw"`）：`twist=[ω̂; q×ω̂+hω̂]`，轴点 `q` 沿轴线平移到靠近动平台装配零位处用于显示；
- 每个纯移动方向 → 一个移动控件 `Tk`（`unit="mm"`）：`twist=[0; v̂]`；
- 控件数量恒等于螺旋自由度 `F`；3-RRS 为 `[R1,R2,T1]`，四杆为 `[R1]`，Stewart 为 `[R1,R2,R3,T1,T2,T3]`。前端只渲染这些通道，不再出现“明明是 2R1T 却给 6 个位姿输入”的情况。

### 4.3 逆解 IK 与正解 FK
- **IK**：求解自由度全为 `q` 的非线性最小二乘：
  `min_q  || target 位姿的 log 残差 ||² + 闭环残差²`，带限位投影，使用受约束的阻尼最小二乘/递推高斯-牛顿迭代（`_solve_constrained`）。目标残差用 SE(3) log（位置 m、姿态 rad），收敛判据：闭环位置 `≤2e-7 m`、闭环姿态 `≤2e-6 rad`、目标位置 `≤8e-7 m`（0.0008mm）、目标姿态 `≤5e-6 rad`。状态区分 `ok / ok_limit / unreachable / limit_blocked / closure_failed`（驱动已触达限位且目标未完全到达时优先报 `limit_blocked`，并返回 `limits_hit` 列表：`joint_id/name/side/value/bound`）。**性能优化**：闭环/目标雅可比向量化（`skew(p)` 矩阵乘代替逐列循环）、`rot_log` 纯 NumPy 快速路径、LM 试步直接复用雅可比；瞬时螺旋通道快速算法 `instantaneous_dof_controls` 只算 `body_jacobians + closure_jacobian` 的零空间投影（不再每子步跑完整支链分析），并把基准通道投影到当前允许空间保持编号/方向连续。
- **按允许自由度的增量 IK**：给定滑块增量 `δ=[δ₁…δ_F]`（转动 deg / 移动 mm），当前位形下取对齐后的瞬时螺旋控件 `ξᵢ=[ωᵢ;vᵢ]`：
  `ΔT = Exp(ξ₁δ₁)·Exp(ξ₂δ₂)…`（左乘在基座系），`T_target = ΔT · T_ee(current)`，再调用统一闭环 IK；常规模式按转动 ≤0.5°/步、移动 ≤2mm/步拆成子步，每一步重新做螺旋分析取当前瞬时轴再积分（有限转动存在 O(θ²) 耦合，固定初始轴大步长会偏离可达流形）。方向/符号每步与装配零位基准控件按 `|ω·ω_base|` 匹配对齐，避免经过中间位形时指向翻转。**实时交互模式**（`interactive:true`）放宽到转动 ≤1°/步、移动 ≤4mm/步，并在 20 倍容差内（约 0.013 mm / 0.006°）提前收敛；若某子步落入局部极小/未收敛（例如五杆初始位形附近病态），自动退回该子步起点按二分步长细分重试（最多 4 层），因此 `solve_ik_dof` 常规模式保持高精度，交互模式在 2-DOF 五杆、1-DOF 四杆、6-DOF Stewart 上也能流畅拖动。实测真实滑块步长拖动单次热态（进程内）：3-RRS 约 2.8ms、四杆约 1.1ms、五杆 USD/URDF 约 1.5–1.6ms、Stewart 约 6.2ms；HTTP lite 往返中位数分别为 5.3 / 2.6 / 3.7 / 3.7 / 11.3ms。
- **IK 装配构型（肘部装配支路）选择 · 双解登记**：连杆式闭环机构（五杆 RRRRR、四杆 RRRR 等）在同一末端位姿下通常存在**两组离散逆解**（`构型 1（装配默认）` 支路与 `构型 2（镜像支路）`，对应肘部内收/外翻两种装配）。数值 IK 只依赖初值，不加以约束时会收敛到离初值最近的那一支，或在中途跨支路跳变。平台的做法不是每次随机重启枚举，而是**基于上一姿态的双支路延拓（continuation）**：会话记录当前支路根 `q` 与另一支路根；每次 IK 求解先严格精修主解（`_ik_polish_root`，容差 0.01 rad ≈ 0.57° 判定两解是否合并），再从上一姿态两条支路根分别延拓到新目标并精修，据此判定 `merged`（两支路合并于奇异位形）/`swap`（主解跳到另一支路）/`lost`（根丢失）。
  - **自动跟随（默认，`mode="auto"`）**：按关节空间连续性给两根指派编号 0/1，拖动 IK 滑块时沿当前支路连续跟随；
  - **锁定（`mode="lock"`，`locked ∈ {0,1}`）**：锁定支路根为唯一合法解。若主解跳到另一支路且锁定支路可达，则采用锁定支路的根（`swap` 后仍停留原构型）；若两支路在该处合并或锁定根丢失，返回 `status="branch_blocked"`，**不提交本次增量、保持 q 在上一个有效位形**，前端以 warn 样式与 toast 提示，不会跨支路跳变；
  - **切换构型**：点选另一张构型卡即从当前支路根切换到另一根——**保持动平台末端位姿不变**（`set_ik_branch` 以当前 `target_desc` 重新精修），同时锁定；点当前卡片为仅锁定；「自动跟随」按钮解除锁定；「↻ 重新枚举」在当前位姿用确定性种子（当前根 + 历史根 + 装配零位 + rng(20261219) 预算 24 次 / 0.8s）重新求双根；
  - **前端呈现**：IK 卡顶部新增「连杆位形 · 肘部装配构型」选择器（`#ik-branch-panel`），对非肘部双解机构为左右两张卡片（`构型 1 装配默认` / `构型 2 镜像支路`）各含一幅**机构示意 SVG**（由后端 `_ik_branch_schematic` 给出平面投影 plane=XY/XZ/YZ/PCA、各铰点 mm 坐标、闭环连杆与末端点，2D 投影自适应居中），实时刷新驱动值；当前构型高亮为冰蓝，锁定后转为琥珀色并显示「当前构型 · 已锁定」，不可达支路显示为虚线占位「不可达」；IK 结果框新增「装配构型」一行（`构型 N · 已锁定 / 自动跟随`；肘部机构显示为 `构型 N（肘镜像 …）· 已锁定`）。面板在 `step_config` 等非 ready 阶段、或单解机构（`multi_possible=false`）时自动隐藏。`ik_branches` 载荷随 `/api/solve_ik`、`/api/solve_fk`、`/api/analyze`、`/api/ik/branches` 以及完整/轻量信封一起返回（字段：`supported/multi_possible/elbow/elbow_limbs/mode_count/geometry_count/count/mode/locked/active/enumerated/pending/seq/pose/items[]`；item 含 `id/label/tag/reachable/limited/geometry_ok/limit_violations/reason/active/locked/q/drivers/schematic`）。
  - **肘部 2R+S 多装配模式（3-RRS：每条 RRS 支路 2 个解 → 2³ = 8 种装配模式）**：3-RRS 每条支链 = 驱动 R1 + 肘部 R2 + 球副 S，且 R1/R2 转轴平行但有垂直偏置（|perp(E−A)| = 30.0 mm ≠ L1 = 30.67 mm、|perp(C−E)| = 39.50 mm ≠ L2 = 39.73 mm）。给定平台位姿后，把球心 C 投到 2R 平面内，肘部两解等价于「以 A 为心 r1、以 C 投影为心 r2 的两圆求交」→ 每支链 2 个肘部解（实线 / 镜像），3 条支链独立选 → 2^k 种装配模式（`_ik_elbow_detect` 识别；槽位 `id` = 肘部翻转**掩码**：bit i = 第 i 条支链翻转；`构型 1` = 掩码 0 = 装配零位朝向，tag `装配默认`；其余 tag 为 `肘镜像 1`、`肘镜像 1·2`、`肘镜像 1·2·3` …）。位形不变量取肘部有向二面角符号 `sinθ_i = u·((E−A)×(C−E)) / (r1·r2)`：跨位形连续不变，只在肘部共线奇异（|sinθ|<5e-3）处翻号 → 锁定模式下若 IK 根的掩码改变或判别式过零，判 `merged` 并 `branch_blocked`，不跨模式跳变。锁定仅约束 IK 求解；若 FK 手动拖动把肘部带到别的掩码，锁定自动解除（`mode=auto`）并如实显示当前模式。
  - **解析翻转种子 + 无约束精修**：对每种掩码，`_ik_elbow_flip_seed` 解析给出翻转侧的 R1/R2 角并**同时反解球副 S 的解析旋转向量**（由支链新位姿 ↔ 平台目标位姿 `rot_log`），再用无约束 LM（`respect_limits=False`，≤40 步，通常 2–3 步收敛）精修；随后 `_ik_snap_periodic` 把转角按 2π 归一进 [lower, upper] 并输出**越限明细**（`joint_id/name/side/value/bound/excess/unit`，单位 ° / mm）。8 种模式全量枚举 ~18–30 ms（无需随机种子勘探），拖动热路径 `_ik_elbow_update_after_solve` 只更新当前掩码记录并置 `enumerated=False`，松手后前端 `ensureIkBranchesEnumerated`（`pending=true`）自动刷新完整重算 8 种；`fast` 刷新同样直接完整枚举。
  - **可行 / 超限位 / 几何不存在 三态 + 点击放宽限位**：以样例 `3rrs_neck` 装配零位为例，构型 1 可行；构型 2..8 几何存在但每条被翻转支链的 R1 需 171.53° > 上限 150°（超出 21.53°）→ `limited`（`reason` 取值 `elbow_unreachable/solve_failed/mode_mismatch/singular/residual` 用于几何不存在时给出原因）。前端把这 7 张卡渲染为可点击的琥珀虚线**紧凑卡**（不画 SVG，直接列出越限量：`R1-1 171.5°（上限 150.0°，超出 21.5°）`；同值多条合并为 `R1-1、R1-2、R1-3 171.5°（上限 150.0°，超出 21.5°）`），可行卡片才画机构示意 SVG。点击超限位卡片发 `select {branch, relax_limits:true}`（非 lite 完整信封 → ②运动副限位面板同步刷新）：`_ik_relax_limits_for` 把越限关节限位原位放宽到刚好覆盖该根 + 余量（转动 5° / 移动 2 mm，取整到 0.5 单位；如 150°→177°），重新枚举确认可行后再切换并锁定，toast / 结果消息 / ② 面板显示放宽明细（可在②改回）。
- **FK（并联正解）**：固定驱动关节坐标 `q_driver = 给定值`，只允许被动关节更新，最小化闭环残差（`free_idx = 非驱动关节`）。球副用旋转向量参数化，接近 ±180° 时 log 在 π 附近梯度退化，因此当一步大步长失败时，从种子驱动值向目标驱动值按约 0.1 rad 步长延拓求解。FK 成功后 `_ik_rebase_after_fk` 以当前 q 为当前支路根并延拓更新另一支路根（不自动翻转构型）。
- **退化说明**：数值法依赖初值，工作空间边界或奇异点附近可能不收敛或收敛到邻近位姿，这属于通用数值求解器的固有限制。

### 4.4 驱动完备性与运动趋势
在闭环速度约束下，所有关节速度由平台 Twist 决定。对每个驱动列 `i`（令该驱动速率 = 1、其余驱动 = 0），通过闭环速度方程求出所有被动关节速度，进而得到末端 Twist，组成 `6 × d` 的驱动雅可比 `G`（末端平台参考点、基座系）：

```
驱动完备 ⇔ rank(G) = F 且 驱动数 d ≥ F
条件数 κ(G) = σ_max / σ_min 衡量驱动灵敏度/奇异程度
```

运动趋势：
- 模式 `drivers`：给定驱动速率向量 `q̇_d`，`ξ_ee = G q̇_d`，再由关节速度求所有刚体 `v_O, ω` 与关节速率；
- 模式 `ee_twist`：给定目标 `[ω; v]`（6 维），解最小二乘 `G q̇_d ≈ ξ_ee` 得驱动速率与残余 `residual_twist`。
- 每个刚体输出 `position, theta, velocity_origin, speed, angular_speed, motion_type, twist_spatial, speed_arrow`；每个关节输出当前值、速率和是否驱动。

### 4.5 真实质量属性与物理参数
- **常见工程材料表（20 种，kg/m³）**：
  - 金属材料（9）：铝合金 6061 = 2700、铝合金 7075 = 2810、碳钢 45 = 7850、不锈钢 304 = 7930、灰铸铁 HT250 = 7200、钛合金 TC4 = 4500、镁合金 AZ31 = 1780、紫铜 T2 = 8960、黄铜 H62 = 8500；
  - 复合材料 · 无机（3）：碳纤维复合材料 CFRP = 1600、玻璃 = 2500、FR-4 环氧玻纤板 = 1850；
  - 工程塑料 · 弹性体（8）：ABS = 1050、PLA = 1240、尼龙 PA66 = 1140、POM = 1410、PEEK = 1320、聚碳酸酯 PC = 1200、亚克力 PMMA = 1190、橡胶（丁腈/天然）= 1100；
  - 另有 **STEP 导入参数**（默认项：建模就绪时对每个刚体快照的 `material/density/mass/volume/mass_source/COM/主惯量`，即 STEP 配置阶段写入的默认参数；USD/URDF 导入则为该格式原始导入值）与 **自定义**（材料名 + 任意正密度）。
- **质量/质心/惯量**：STEP 路径用 OCCT `BRepGProp.VolumeProperties_s` 对 B-rep 实体精确积分体积 V、质心 c、单位密度惯量 I（内部 SI：V×10⁻⁹、c×10⁻³、I×10⁻¹⁵）；USD 路径对封闭三角网格用有符号四面体积分（散度定理）得 V、c、I，未焊接顶点只要三角形朝向一致仍精确；多组件合并用平行轴定理：
  `m = Σ mᵢ`，`c = (Σ mᵢcᵢ)/m`，`I = Σ (Iᵢ + mᵢ(|rᵢ|²E − rᵢrᵢᵀ))`。
- 修改材料/密度时保持体积与惯量形状不变，按 `mass = ρV`、`I = I_old·(ρ/ρ_old)` 线性缩放；质量覆盖时 `mass = m_new`、`I = I_old·(m_new/m_old)`，并标记 `mass_source=user_override_mass`（再改密度或选回 STEP 参数会恢复基线来源）。
- **力学参数 → USD 导出：默认复用，可切换为独立自定义**：
  - `physics.usd_export.reuse = true`（默认）：`export_usd` 直接使用物理卡已应用的 `bodies + config`；
  - `usd_export.reuse = false`：导出改用 `usd_export.custom.{bodies, config}`（首次关闭时自动从当前已应用参数复制一份）；物理卡的改动不再影响 USD，USD 自定义也不改变物理卡与逆动力学；`POST /api/physics {usd_custom_copy:true}` 可随时用当前物理卡覆盖自定义集合；`{usd_reuse:true|false}` 切换开关；`{usd_custom:{bodies, config}}` 保存自定义（逐刚体 `use_import_baseline` / `material + density_kg_m3` / 可选 `mass_kg`；全局同物理卡 `config`）。
- **导出 USD 实际写入清单**（导出卡/物理卡说明与 `par_ik/usd_io.py` 一致）：
  1. 每个刚体 `UsdPhysics.RigidBodyAPI` + `MassAPI`（`mass`、`centerOfMass`、`diagonalInertia`、`principalAxes` 四元数）——惯量由 3×3 张量特征分解而来，`MassAPI.mass` 为体积×密度或质量覆盖值；
  2. 每个刚体视觉 `Mesh` + `CollisionAPI` + `MeshCollisionAPI.approximation` + `PhysicsMaterialAPI` 绑定；`collisionEnabled` 与 `parIK:collision/parIK:collisionApproxOverride` 记录逐刚体开关；
  3. **全局唯一** `/World/Looks/PhysicsMaterial`（静/动摩擦、恢复系数来自全局 `config`，绑定到所有碰撞 mesh，不按材料分别设）；`/World/PhysicsScene` 写全局重力方向/大小；
  4. `/World` 写 `ArticulationRootAPI`、`physxArticulation:enabledSelfCollisions` 与 `parIK:rl:*` 元数据（`actionDim/driverOrder/jointOrder/jointLimits/linkMassesKg/eeMassKg/dt/gravity/controlMode/ready/massSource` 等）；
  5. 每个非固定关节写限位（`lowerLimit/upperLimit`），驱动件写 `UsdPhysics.DriveAPI`（`angular/linear`，`type=force`，`stiffness/damping/maxForce/targetPosition/targetVelocity`）；固定连接写成带 `WorldFix` 标记的固定关节；闭链树外转动副按 4.9 节球副化并附 `parIK:closurePoint`；
  6. `parIK:physics:paramsSource` 标明本次导出参数来源（物理卡 `physics` 或自定义 `custom USD export parameters`）。
  说明：USD **不写外观材质/颜色/纹理**（只写物理材质与碰撞），也不逐刚体写摩擦；摩擦、恢复系数、重力、驱动、碰撞近似、RL 频率、自碰撞均为全局量；动平台/静平台仅在 `parIK:base/ee` 中标记。

### 4.6 运动动画插补
给定起点位形 `q₀`、终点位形 `q₁`、末端平均速度 `v̄`（mm/s）：
1. 先用 25 个预览点沿插补路径求末端位置折线长度 `L = Σ‖p_{i+1}−p_i‖`，则 `T = L / v̄`（钳制 0.2–30 s；若手动指定时长 `duration_s` 则优先；`L≈0` 退化为 1 s 并给出警告）。
2. 帧数 `N = round(T·fps)+1`（上限 360），第 i 帧 `s_i = i/(N−1)`：
   - **joint 模式**：驱动坐标线性插值 `q_d(s)=q_d0+s(q_d1−q_d0)`，其余被动坐标用 FK 闭环求解（`solve_fk`，以上一帧为种子）；无驱动件时对 `q₀+s(q₁−q₀)` 做闭环投影。
   - **cartesian 模式**：`p(s)=(1−s)p₀+s p₁`，姿态 `R(s)=R₀·Exp(s·log(R₀ᵀR₁))`，逐帧调用统一 IK；若机构可达流形不是全 6 维笛卡尔空间（如 2R1T/平面机构）会明确报错并建议改用 joint 模式。
3. 每帧记录 `t`、全部刚体位姿、关节帧、末端位姿与闭环残差；返回实际平均速度 `L/T` 与各驱动总变化/平均速度。前端把全部帧预解算成 Float32Array 缓存（刚体质心位置/四元数、关节位置/轴向、末端位置/四元数），播放时按时间取 `f = u·(N−1)`，在相邻两帧间对位置线性插值、四元数球面插值，关节轴向插值后归一化，每帧在 rAF 中按显示刷新率连续渲染（60Hz 屏即 60fps）；暂停保留浮点帧位置可继续；WebM 由 `canvas.captureStream(fps)` + `MediaRecorder` 在播放同时录制。

#### 4.6.1 录制路径 + 多项式速度时间律（方式 B，`plan_recorded_animation`）
把「路径（几何）」与「速度（时间）」解耦：**滑块录制只负责采集路点**，最终快慢由多项式速度时间律决定。

1. **路点采集（前端）**：点「开始录制」后，`handleKinematicsLite` 每次收到 FK 滑块 / IK 滑杆 / 3D 拖拽的轻量运动学响应就把当前位形 `q`（及末端位置）追加为路点；相邻位形差 `<1e-6` 的重复点跳过，上限 600 点自动停止；支持「继续录制」追加与「清空路点」。录制时间戳只决定路点顺序，不参与最终速度。
2. **路径参数化**：对原始路点做闭环校核（必要时投影回闭环流形）并去重得 `M` 个路点；以末端参考点累计弧长为参数 `u_k ∈ [0,1]`（若末端位置几乎不动，如绕自身轴纯转动机构，改用驱动空间按行程归一化的弦长并给出警告）。
3. **多项式路径拟合**：对每个驱动坐标 `q_d(u) = c_0 + c_1 u + … + c_p u^p` 做加权最小二乘（默认 5 阶，可选 3/5/7/9；首末路点权重 30 使轨迹贴合录制起终点；阶数自动 ≤ 路点数−1）。结果返回各驱动的拟合系数（° 或 mm）与路点处最大残差。
4. **多项式速度时间律 `s(τ)`**（`τ = t/T ∈ [0,1]`，`q_d(t) = P_d(s(τ))`）：

| `speed_law` | 速度 `v(τ)`（相对平均速度 `v̄`） | 位移律 `s(τ)` | 说明 |
|---|---|---|---|
| `const` | `v̄` | `τ` | 匀速，`T = L/v̄` |
| `cubic` | `6v̄·τ(1−τ)` | `3τ²−2τ³` | 三次 S 曲线，起停速度 0，峰值 1.5`v̄` |
| `quintic` | `30v̄·τ²(1−τ)²` | `10τ³−15τ⁴+6τ⁵` | 五次 S 曲线，起停速度与加速度均为 0，峰值 1.875`v̄` |
| `linear` | `v₀+(v₁−v₀)τ`（mm/s） | `[2v₀τ+(v₁−v₀)τ²]/(v₀+v₁)` | 起速 v₀ → 末速 v₁；未给手动时长时 `T = 2L/(v₀+v₁)` |
| `custom` | `c₀+c₁τ+c₂τ²+c₃τ³` | `∫₀^τv dτ / ∫₀¹v dτ` | 要求 `∫₀¹v dτ > 0`；含负速度区间时警告路径往复并钳制 `s∈[0,1]`；整体快慢仍由 `v̄` 缩放 |

`T` 默认由 33 点预览轨迹长度 `L` 换算（`L/v̄`，0.2–30 s 钳制；`duration_s > 0` 时优先采用并保持速度形状）。
5. **逐帧闭环求解**：`τ_i = i/(N−1)` → `u_i = s(τ_i)` → 各驱动取 `P_d(u_i)`（超关节限位则截断并警告）→ `solve_fk` 以上一帧为种子求全部构件位姿 → 逐帧检查螺旋约束降秩并写帧载荷（`t, s=τ, u`、刚体位姿、驱动值、闭环误差）。返回 `waypoint_count / poly_degree / fit_residual / speed_law（含 v_ratio 起/峰/末倍率）/ frames`。前端复用方式 A 的播放、进度条、WebM 录制与轨迹 JSON 导出（JSON 额外附 `recorded_waypoints`）。

### 4.7 逐位形螺旋约束降秩（欠约束）实时检测
装配零位建模时保存一份名义秩基准（`_screw_baseline`：约束矩阵 `W` 秩、支链 Twist 系秩、闭环约束雅可比 `J_closure` 秩、驱动雅可比 `G` 秩等）。之后**每一次 IK / FK（含实时拖动 lite 链路）以及动画逐帧规划**，都在当前位形 `q` 重新计算同一组秩并与基准比较：

- **欠约束判定**：`rank(W(q))` 低于名义值 → `F = 6 − rank(W)` 增大、平台多出瞬时自由度，状态 `under_constrained`、标题「欠约束：螺旋约束降秩」；支链 Twist 系降秩或 `J_closure` 降秩同样归为欠约束；任一发生即令本次求解 `ok=false`、`status="under_constrained"`，并在消息中明确写出「欠约束」与名义/当前秩。
- **过约束 / 锁死判定**：任一秩高于名义值 → `status="rank_anomaly"`，同样阻断并说明。
- **驱动雅可比 `G` 降秩**：仅作 warning（`driver_singular=true`、最小奇异值/条件数提示），不阻断求解——驱动奇异 / 瞬时欠驱动与螺旋约束空间欠约束是两个概念；同时保留既有五杆近奇异位形的自适应二分 IK 行为。
- 实时响应新增 `constraint_check` 字段（lite 与完整信封都有，按 `q` 缓存）：`{ok, status, under_constrained, driver_singular, title, message, issues[], warnings[], baseline, current, q}`；`current` 含 `constraint_rank/dof_screw/closure_rank/graph_dof/driver_rank`、奇异值与条件数。
- 前端：顶栏下方红色告警卡 `#constraint-guard` 展示欠约束原因、`rank(W) 名义→当前`、自由度增量与恢复提示；IK 面板在降秩时锁定为提示（不再允许沿错误允许空间积分），FK 结果加红字「⛔ 欠约束」前缀，toast 提示并在恢复满秩时提示恢复；`/api/animation` 逐帧检查，遇降秩帧立即 400 报错「第 i/n 帧欠约束」并中止生成。

### 4.8 实时交互与运动仿真流畅度优化
1. **交互 IK 步长**：`solve_ik_dof(..., interactive=True)` 的子步阈值由 1°/4mm 放宽到 **2°/8mm**（非交互仍 0.5°/2mm），减少拖动时冗余子步与雅可比重算；每个子步依然执行完整闭环求解、关节限位投影与螺旋约束降秩检查；若某子步失败则退回该子步起点并按二分法自适应细分（最多 4 层），因此大步长不会牺牲闭环或欠约束安全。
2. **请求链路无固定节流**：删除拖动链路的 24ms 固定最小发送间隔和 rAF 轮询。输入事件到来时若链路空闲立即发请求；若上一请求仍在途，只把最新输入累积为 `dirty`；响应返回后在 `finally` 里若仍有新输入立即续发，否则结束并做一次最终结果刷新（IK/FK 结果框、FK 滑块回填）和延迟分析刷新。输入频率超过网络往返时自然合并为「在途 1 个 + 待发 1 个」，不会堆积过期请求。
3. **3D 位姿零分配平滑追随**：lite 响应不再每帧直接硬切 Three.js 位姿，而是写入每个刚体/关节标记的目标位置与目标四元数；rAF 渲染循环里按时间常数 **30 ms** 的指数阻尼 `α = 1 − exp(−Δt/0.030)` 在 60fps 帧间对位置 lerp、四元数 slerp，合成矩阵直接写已有 `Matrix4` 元素（不新建对象）。拖动高频响应之间因此呈现连续运动；收敛后自动停止平滑循环，全量包/复位/静态帧则立即落位。
4. **DOM 更新降频**：拖动进行中 IK/FK 结果框最多每 75ms 重绘一次（结束强制刷新）；约束告警卡按内容签名缓存，签名不变不重建；目标三轴改为复用 holder + 直接写位置/四元数，不再触发 `applyVisibility()`；滑块/数值回填只在最终响应时做一次。
5. **动画连续帧插值**：见 4.6 第 3 点，进度条 `#anim-progress` 支持浮点显示，帧号标签仅在整数帧变化时更新，实时帧信息至多 80ms 更新一次。
6. **演示视图**：新增 `state.presentation` 与视口「演示」按钮；开启时隐藏关节锚点/转轴、约束力线、目标 ghost、趋势箭头与底部图例，网格不透明度降到 0.24；进入运动动画播放或录制时自动开启，暂停/停止/播放结束/录制结束后恢复（若用户手动提前开启则保持）。

### 4.9 闭链 USD 导出兼容 SimReady / MuJoCo（树外关节处理）
- **根因**：USD/PhysX 关节表达的是树；下游 SimReady（USD→MJCF）按 `/World/Joints` 子节点书写顺序用并查集构造生成树，树外球副可无损转成 `point closure`（MuJoCo `<connect>` 等式约束），树外 `PhysicsRevoluteJoint`（点位姿 + 2 个方向共 5 个约束）会被拒绝并报「树外 PhysicsRevoluteJoint 不能无损简化为点闭合约束」。纯转动闭环（四杆、五杆、2R 耳部）按原始关节顺序选生成树时，树外恰好是转动副。
- **导出规划**：`save_usd` 先按最大权生成树（固定副 > 驱动/不可闭合副 > 被动转动副 > 球副，原顺序作 tie-break）划分树内/闭合边：树内关节按原顺序先写、闭环闭合边最后写（固定世界锚定副仍保持兼容）；树外首选被动球副（3-RRS 的 `S_2/S_3`、Stewart 的 `S_p2..S_p6` 原样保持）。
- **被动闭合转动副→球副点闭合**：四杆 `R_rocker_base`、五杆被动 `R_l3_l4`、2R 耳部闭环 `J5` 等若是树外转动副且非驱动，导出前做数值等效校验：将候选闭合副改为球副后用 `KinematicModel` 闭环投影并 `analyze_mechanism`，要求平台 `dof_screw / rotational_dof / pure_translation_dof / constraint_rank / type`、控制通道类型一致，且 6 维允许 Twist 子空间投影矩阵差 `‖Q₀Q₀ᵀ−Q₁Q₁ᵀ‖_F < 1e-3`。校验通过才以 `PhysicsSphericalJoint` 导出（不写限位/驱动、不进入 `parIK:rl:jointOrder/jointLimits`），并写 `parIK:closurePoint=true`、`parIK:originalType="revolute"`；不通过则保留原类型。驱动副绝不选作闭合边（如五杆原顺序树外的 `R_base_l4` 是驱动，会自动改选被动 `R_l3_l4` 闭合）。
- **元数据与实测**：根 prim 写 `parIK:closureJoints`（`joint_id/name/original_type/exported_type/converted/point_closure/joint_path`）。耳部 2R 导出后关节顺序为 `J1..J4 revolute → J6 fixed → J5 spherical`，重读 DOF 2、约束秩 4、驱动 2 与原模型一致；四杆/五杆/3-RRS/Stewart 重读 DOF、约束秩、驱动数及允许 Twist 子空间均与原模型一致（差 <1e-6）；单次导出耗时 0.03~0.2 s。

### 4.10 逆运动学关节力矩（逆动力学，`par_ik/dynamics.py`）
目标：给定当前位形 `q`、动平台参考点 P（动平台体坐标系原点）的速度 `v_P` / 角速度 `ω` 与加速度 `a_P` / 角加速度 `α`，以及作用于 P 点的六维外载 `W_P = [M_P; F_P]`，求各驱动关节的广义力矩 `τ_a`（转动副 N·m、移动副 N）。全部为基座（空间）坐标系、SI 单位。三层递推：

1. **速度层**：闭环约束 `J_c·q̇ = 0`，驱动速率 `q̇_a` 唯一决定全关节速率 `q̇ = Q·q̇_a`（`Q = qdot_basis`，n_q×d）与动平台空间 Twist `V = G·q̇_a`（`G = driver_jacobian['G']`，6×d）。给定 `(ω, v_P)` 先换算到基座原点 O：`v_O = v_P − ω×p_P`，`V_target = [ω; v_O]`，取最小范数解 `q̇_a = G⁺·V_target`。目标含不可达分量时 `V − G·q̇_a = ΔV` 即最小二乘残差（界面显示 |ΔV|）。
2. **加速度层**：`A = J·q̈ + J̇·q̇`；闭环加速度约束 `J_c·q̈ + J̇_c·q̇ = 0` 消去被动加速度得 `A_ee = G·q̈_a + b`（`b = J̇_ee·q̇ − J_ee,p·(J_c,p⁺·J̇_c·q̇)`；`J̇·q̇` 用中心差分 `h = 1e-6`，`q±h·q̇` 经 `model.increment` 保持球副在 SO(3) 流形上）。P 点物质加速度 `a_P = v̇_O + ω×v_O + α×p_P + ω×(ω×p_P)`，反解得 `v̇_O` 后取 `q̈_a = G⁺·(A_target − b)`；`ΔA` 为不可由驱动加速度实现的分量（由约束反力承担）。
3. **力层（虚功率 / Kane 方程）**：对每个运动刚体 b（质心 `c`、旋转 `R_b`、体惯量 `I_body`→空间 `I_c = R_b·I_body·R_bᵀ`、质量 m）Newton–Euler 惯性旋量 `W_惯性,b = [I_c·α + ω_b×I_c·ω_b + c×f_b; f_b]`，`f_b = m·(v̇_O,b + ω_b×v_O,b + α_b×c + ω_b×(ω_b×c))`；重力旋量 `W_重力,b = [c×m·g; m·g]`；外载平移到 O：`W_外载,O = [M_P + p_P×F_P; F_P]`。则
   `τ_a = Σ_b (J_b·Q)ᵀ·(W_惯性,b − W_重力,b) − Gᵀ·W_外载,O`
   虚功率恒等式 `τ_a·q̇_a = ΣP_惯性 − ΣP_重力 − P_外载` 作为数值校核（`power_balance_ok`），另有 `G` 重建一致性 `‖G_rebuilt − G‖`（由 `J_ee,a − J_ee,p·J_c,p⁺·J_c,a` 重建，约 1e-16）。
4. **输出与校核**：`drivers[]`（`tau / tau_inertia / tau_gravity / tau_external / accel / rate / max_force / within_limit`）、`driver_rates / driver_accels / qdot / qdd`、`twist`（target/achieved/residual）、`accel`（alpha_target/acc_P_target/achieved/residual）、`checks`（各功率项、`power_balance_diff/ok`、`closure_accel_residual`、`G_consistency`）、`bodies[]`（逐刚体惯性/重力旋量）、`warnings[]`、`platform_point`、`wrench_P`。无状态接口，不写会话历史。

数值验收（3-RRS 样例，`TestInverseDynamics`）：零速零重力时三驱动 `τ_grav = 0.01262 N·m` 对称一致；可达 Twist 回代驱动速率误差 ~1e-16；重力功率 `−P_grav = dU/dt` 误差 ~1e-10；惯性功率 `P_in = dT/dt`（沿恒驱动速率流形 FK 采样）相对误差 3.3e-6；零速加速度 `A = G·a_r`、`τ_inertia = M̃·a_r` 差 1e-20；不可达纯 `ω_z` 目标残差 0.5 并给出 warning；六维力对偶、开关（`include_gravity/include_inertia`）与非法输入报错均覆盖。

---

## 5. REST API 摘要

所有 POST 请求体为 JSON；常规接口成功返回 `{ok: true, session, analysis, ik, fk, trend, ik_branches}` 完整信封。会话通过 `session_id` 关联，默认最多保留 16 个会话。

**轻量实时链路**：`/api/solve_ik`、`/api/solve_fk` 传 `"lite": true` 时只返回动态字段 `{ok, lite:true, session:{q, driver_values, joint_values, body_poses, joint_frames, ee_pose, ee_pos_mm, ee_rpy_deg, closure, target}, constraint_check, analysis:null, ik, fk, trend, ik_branches}`，不含网格/静态拓扑；`/api/analyze` 直接返回同结构的轻量包（含 `analysis`），供拖动结束后刷新螺旋分析与约束线。前端拖动使用**无固定节流的在途合并**（空闲立即发、在途只记最新输入、响应回来立即续发）+ 序号丢弃过期响应，3D 位姿由 30ms 指数平滑按显示刷新率连续追随；`/api/solve_ik` 拖动时传 `interactive:true`。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 健康检查 |
| GET | `/api/samples` | 内置示例列表（含 `fourbar_rrrr`、`fivebar_2dof`、`fivebar_urdf`） |
| GET | `/api/state?session_id=` | 当前会话完整状态（含网格） |
| POST | `/api/open` | `{sample}` 或 `{path}` 打开示例 / USD / STEP / URDF |
| POST | `/api/upload` | `{filename, data_base64}` 上传并打开 `.usd/.usda/.usdc/.stp/.step/.urdf` |
| POST | `/api/step/demo_config` | 当前 STEP 会话尝试生成 3-RRS 配置（优先特征识别，SI 单位） |
| POST | `/api/step/suggest` | `{session_id, config?}` → 自动识别圆柱/球面特征并给出运动副建议 `{suggestions, suggested_base, suggested_ee, link_names, features, stats}`（`features` 为全部可选的 B-rep 面目录，建议项含 `parent_fid/child_fid`） |
| POST | `/api/step/resolve_joint` | `{session_id, config?, joint:{type,parent,child,parent_fid?,child_fid?}}` → 仅按所选圆柱面/球面解析 `{anchor, axis, features, summary}`（无需坐标输入；不共轴/不同心/面与 Link 不匹配等返回 400 说明） |
| POST | `/api/step/build` | `{session_id, config}` 校验并生成 USD，进入 ready 阶段，返回 `usd_url` |
| POST | `/api/configure` | `{session_id, base?, ee?, drivers?}` 重新映射平台与驱动件 |
| POST | `/api/joints` | `{session_id, joints:[{id, type?, parent?, child?, anchor_mm?:[x,y,z]mm, axis?:[x,y,z], lower?, upper?}]}` 修改/确认运动副（限位显示单位：转动 ° / 移动 mm），原子重建闭环模型；返回完整信封 + `joints_updated` |
| POST | `/api/joints/resolve` | `{session_id, joint:{type, parent, child, parent_fid?, child_fid?}}` → 按所选圆柱面 / 球面解析新建运动副的锚点与轴向 `{ok, resolved:{type,parent,child,anchor_mm,axis,features,parent_fid,child_fid,summary}}`（ready 阶段 `+ 新建运动副` 草稿实时预览；`fixed` 免选面；几何不合法 / 类型与面不匹配 / 面不属于对应刚体返回 400 说明） |
| POST | `/api/joints/add` | `{session_id, joints:[{type, parent, child, parent_fid?, child_fid?, name?, lower?, upper?}]}` → 按特征面新建运动副并原子重建闭环模型（新 id 取未占用 `J{n}`，缺省名 `运动副 n`，`meta.created_from_features=true` 记录 feature_fids / resolve_summary）；返回完整信封 + `joints_added` + `added_joints` |
| POST | `/api/analyze` | `{session_id}` 返回 `{ok, lite:true, session:动态字段, analysis, ik, fk, trend}`（无网格）；第三步「执行运动学建模与计算」即调用此接口 |
| POST | `/api/solve_ik` | `{session_id, target:{xyz_mm, rpy_deg}}` / `{delta:{...}}` / `{target_matrix}`，或按允许自由度增量 `{dof_delta:[...], lite:true, interactive?:true}`（长度必须等于 `analysis.platform.dof_controls` 数量，转动 deg / 移动 mm）；可选 `lite:true, interactive, max_iter`；`interactive:true` 用于实时拖动，放宽子步与收敛阈值并在失败时自动二分细分 |
| POST | `/api/ik/branches` | `{session_id, action:"refresh"}` 在当前位姿重新枚举装配构型（非肘部：双根；肘部 2R+S：2^k 种装配模式）；`{action:"select", branch:0..2^k-1, lock?:true}` 保持末端位姿不变切换到该构型并锁定（`lock:false` 仅切换）；`relax_limits?:true` 时，若目标构型几何存在但超出关节限位，先把越限关节限位放宽到刚好覆盖该根（+余量 5°/2mm）再切换（不回退则返回 400 越限明细）；`{action:"auto"}` 进入自动跟随并解除锁定；返回 `{ok, ...信封(含 ik_branches)}`（见 4.3 装配构型 / 肘部 2R+S 多装配模式） |
| POST | `/api/solve_fk` | `{session_id, driver_values:[...], unit:"display"|"si"}`，可选 `lite:true` |
| POST | `/api/motion_trend` | `{session_id, mode:"drivers", driver_rates:[...]}` 或 `{mode:"ee_twist", ee_twist:[ωx,ωy,ωz,vx,vy,vz]}` |
| POST | `/api/inverse_dynamics` | `{session_id, wrench:[Mx,My,Mz,Fx,Fy,Fz], omega:[..], vel_P:[..], alpha:[..], acc_P:[..], include_gravity?:true, include_inertia?:true, gravity?:[x,y,z]}` → `{ok:true, inverse_dynamics:{drivers[], checks{...}, twist, accel, bodies[], warnings[], platform_point, wrench_P, ...}}`（见 4.10；无状态，不落会话；非法输入或未设驱动件返回 400） |
| POST | `/api/physics` | `{session_id, bodies?:[{id, material?, density_kg_m3?, mass_kg?, collision_enabled?, collision_approximation?}], config?:{static_friction, dynamic_friction, restitution, revolute_stiffness, revolute_damping, revolute_max_force, prismatic_stiffness, prismatic_damping, prismatic_max_force, gravity:[x,y,z], collision_approximation, rl_fps, self_collision}}` → `{ok, physics}`（`physics` 含每刚体 `baseline` STEP 导入参数快照与 `usd_export{reuse, source, custom_initialized, custom{bodies, config}}`）；仅提交碰撞字段时不触发质量/密度重算；`collision_approximation=""` 表示跟随全局。另支持：`{usd_reuse:true|false}` 切换 USD 导出是否复用物理卡参数；`{usd_custom:{bodies:[{id, use_import_baseline?:true} | {id, material, density_kg_m3, mass_kg?}], config:{…}}}` 保存 USD 导出自定义参数（不改物理卡与逆动力学）；`{usd_custom_copy:true}` 用当前物理卡参数覆盖自定义集合；`bodies:[{id, use_import_baseline:true}]` 恢复该刚体 STEP 导入参数 |
| POST | `/api/animation` | **方式 A（插补）**：`{session_id, q_start, q_target, speed_mm_s?, fps?, mode?:"joint"|"cartesian", duration_s?, max_frames?}`；**方式 B（录制路径 · 多项式速度）**：`{session_id, kind:"recorded", waypoints:[{q}|[q…]], poly_degree?, speed_law?:"const"|"cubic"|"quintic"|"linear"|"custom", law_params?:{v0_mm_s?, v1_mm_s?, coeffs?:[c0,c1,c2,c3]}, speed_mm_s?, fps?, duration_s?, max_frames?}` → `{ok, plan}`（方式 A 含 `duration_s, fps, frame_count, path_length_mm, avg_speed_mm_s, driver_speed, max_closure_pos_mm, warnings, frames[]`；方式 B 另含 `mode:"poly", waypoint_count, recorded_count, poly_degree, param_source, fit_residual, speed_law`，帧内附 `u`） |
| POST | `/api/reset` | 回到装配零位 |
| POST | `/api/export_usd` | 导出当前模型为 `outputs/model_<sid>.usda`，返回 `usd_url` |
| POST | `/api/export_report` | 导出 Markdown 报告，返回 `report_url, file_name, report_markdown` |

静态资源：`/`、`/static/*`；导出文件：`/files/*`（仅允许访问 `outputs/` 与 `samples/` 下的文件名）。

---

## 6. 测试与验证

```powershell
cd D:\ParallelIKStudio
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

当前 **68 项测试**（63 项通过 + 5 项 STEP 样例相关跳过；`Ran 68 tests ... OK (skipped=5)`，约 19 s；含多人并发套件 `tests/test_multiuser.py` 9 项：每会话锁隔离、多会话并发、同会话并发一致、同名并发上传、畸形入参 400 矩阵、CORS/OPTIONS、LRU 淘汰、TTL 过期、锁作用域刷新；以及 3-RRS 肘部 8 模式套件 `tests/test_elbow_modes.py` 6 项，见下）：

- `tests/test_core.py`
  - 3-RRS（特征识别配置）：结构/图论 DOF（n_q=15、rank_closure=12、内部被动 0）、螺旋自由度 3=2R1T、约束力线水平且过 z≈30.79 mm（球心平面）、允许运动空间分解、驱动秩 3/完备/条件数；
  - 3-RRS：IK +z 1 mm → 驱动约 +2.6714°（三条支链同向），驱动值 FK 回代一致；大步长 FK −60° 延拓收敛（末端 z≈15.08 mm、平台水平）；
  - **动态自由度 IK**：3-RRS/四杆/Stewart 的 `dof_controls` 数量、ID、类型、单位与单位螺旋校验（3/1/6）；3-RRS `solve_ik_dof([0,0,5])` 沿 T1 抬升 5mm；`solve_ik_dof([5,0,0])` 自动 10 子步积分、误差/闭环 <0.02mm，反向 −5° 回到原处 <0.05mm；通道数不匹配抛 `ValueError`；四杆 1-DOF 增量逆解收敛；**关节限位与实时性**：所有控制通道带有限非负 `range_pos/range_neg`（Stewart 初始位形正负非对称）、`interactive=True` 时同一 4° 增量由 8 子步降为 2 子步且仍收敛（闭环 <0.02mm）、把五杆 URDF 两条驱动限位收紧到 ±5° 后 `dof_delta:[15,0]` 返回 `limit_blocked`、`limits_hit[0]` 含 `joint_id/name/side/value/bound` 且所有关节严格位于限位内；五杆 2-DOF 病态位形 0.8° 单步通过自适应二分自动细分收敛（`substeps≥2`）并反向返回；
  - 3-RRS：运动趋势 drivers / ee_twist 两种模式、线性缩放关系、残差 <1e-8；
  - 3-RRS：报告导出、USD 写出再读回的螺旋方向与 IK 回归；
  - 四杆 1-DOF：图论 DOF 1、平台 1R、驱动完备；FK +20° 闭环收敛，IK 回到 +20°（驱动误差 <0.2°）；lite 包小于完整包且不含网格；
  - 特征识别：NECK 识别 3 个球面组、≥100 个圆柱面组；示例分组下输出 9 条建议（6 revolute + 3 spherical），球铰锚点 z≈235.22mm，置信度 >0.85；生成后分析为 2R1T / 3 DOF；**选面定义运动副**：`features[]` 数量等于圆柱+球面组数，按建议的 `parent_fid/child_fid` 解析出的轴线/锚点与建议一致，同心球 + 轴线校验解析球副，单侧圆柱解析移动副，明显不共轴/面不属于所选 Link/球副只选圆柱面均明确报错，全部关节仅靠选面解析 anchor/axis 后构建仍为 3 DOF / 2R1T；
  - Stewart 6-SPS：3R3T、约束秩 0、6 支链每链秩 6、驱动秩 6；FK +2 mm 与 IK 回代；
  - STEP `NECK_stp.stp`：13 个组件读取、特征配置 8 Link/9 Joint、水平转轴 z=0 保留、生成 USD 后为 2R1T、全部 Link 质量属性来自 `cad_brep`（体积/质量/主惯量>0，密度 2700）、写出 USD 重读仍为 2R1T；配置校验报错覆盖（含密度≤0、质量覆盖≤0、空父/子 Link、父子 Link 相同）；配置某 Link `mass_kg` 后构建：该 Link 质量为覆盖值、`mass_source=user_override_mass`、密度=质量/体积、惯量按比例缩放，其余 Link 保持 `cad_brep` 默认 体积×密度；
  - **单标签多实体 STEP 拆分回归**：用 XCAF 构造一个包含 3 个 `TopoDS_SOLID` 的单个零件标签（compound）写出 STEP，`load_step` 拆成 `c000/c001/c002` 三个组件，`solid_count=3`、`solid_index=[1,2,3]`，体积均为 1 cm³、包围盒 x 起点 0/20/40 mm 彼此分离，回归验证多实体导入不再合并成单一 Link；
  - **五杆 2-DOF 泛化**：`fivebar_2dof` 6 刚体/6 关节、图论 DOF=2、螺旋 DOF=2=1R1T、`dof_controls=[R1,T1]`、2 驱动完备、诊断 issues=[]；`solve_ik_dof([0.5°,0])` 与 `[0,1mm]` 收敛、通道数不匹配抛 `ValueError`；
  - **质量属性与 USD schema**：3-RRS 8 刚体质量/体积/主惯量>0；密度×2 → 质量与惯量×2；质量覆盖 → `user_override_mass` 且惯量按比例；再改密度恢复原来源；非法密度报错；导出 USD 后校验 `ArticulationRootAPI`、`PhysicsScene` 重力方向/大小、`MaterialAPI` 静/动摩擦、mesh `CollisionAPI/MeshCollisionAPI/MaterialBinding`、驱动 `DriveAPI` 刚度/阻尼/最大力、`parIK:rl:*`（actionDim=3、driverOrder 3、linkMassesKg 8、jointOrder 6）；重读后总质量/密度/摩擦/RL 频率/平台/驱动一致且自动世界锚定关节被跳过；
  - **动画插补**：五杆 joint 模式驱动 +4° 逐帧闭环残差 <1e-3mm、帧时间/帧数/驱动速度字段完整；3-RRS cartesian 5mm：速度 5 vs 10 mm/s 时长成 2 倍、路径≈5mm、实际均速≈设定值、闭环 <1e-2mm、手动时长覆盖帧率；相同起终点/速度≤0 报错；
  - **URDF 导入 / 运动副编辑 / 碰撞往返**：`fivebar_urdf` 6 刚体/6 关节、默认 base=`base_link`/ee=`platform`、驱动为空时欠驱动诊断、设 `R_base_l1/R_base_l4` 后驱动完备、2 DOF 1R1T、`dof_controls=[R1,T1]`；全部 Link 质量来自 `urdf_inertial`（总质量 1.28kg）、闭环关节告警保留；`update_joints` 支持限位修改（deg→rad，anchor/axis/parent/child 保持）、批量失败原子回滚、非法限位/零轴向报错、把驱动关节改为固定副后自由度降为 1R 且驱动列表自动剔除；仅提交碰撞字段时质量不重算、逐刚体 `collision_enabled/collision_approximation` + 全局近似/自碰撞生效、非法近似方式报错，导出 USD 后 `CollisionAPI.collisionEnabled`、`MeshCollisionAPI.approximation`、`parIK:collision`、`parIK:collisionApproxOverride` 写入正确，重读后碰撞元数据/全局配置/2-DOF 拓扑/驱动与 USD 提示均保留；
  - **实时螺旋约束降秩检测**：`TestLiveConstraintRankCheck` 5 项——3-RRS/四杆/Stewart 正常位形 `check_screw_rank().ok=true`；名义 `W` 秩下调 1 后 `solve_ik` 返回 `ok=false/under_constrained` 且消息含「欠约束」、`solve_ik_dof` 不移动 `q` 并报错、`solve_fk` 覆盖状态并附 `constraint`；`J_closure` 秩降同样判欠约束；动画逐帧检查在降秩帧抛 `ValueError` 中止；驱动雅可比 `G` 降秩仅进入 `warnings`（`driver_rank_drop`）不阻断；
  - **闭链 USD 导出兼容 SimReady**：`TestClosedChainUsdExport` 3 项——按 SimReady 并查集规则重放导出文件 `/World/Joints` 顺序，四杆闭合边 `R_rocker_base` 导出为 `PhysicsSphericalJoint`（带 `parIK:closurePoint/originalType`、无限位/驱动、排除出 `parIK:rl:jointOrder`）；五杆自动选被动 `R_l3_l4` 闭合而非驱动 `R_base_l4`，两个驱动仍为带 `DriveAPI` 的转动副、RL 关节 4 个；3-RRS/Stewart 原有球副闭合边保持不变且 `converted=false`；重新读回后驱动、DOF、约束秩、允许 Twist 子空间与原模型一致（差 <1e-6）；
  - **逆动力学**：`TestInverseDynamics` 5 项——静止重力保持力矩对称且非零、零速零加速度下惯性/外载分项为 0；六维外载对偶（纯力 Fz 与力矩 Mz 产生的驱动外载分项与 `−GᵀW_O` 一致、与支链受力方向对应）；可达 Twist 回代驱动速率误差 <1e-12、可达加速度 `A = G·a_r` 且 `τ_inertia = M̃·a_r`；虚功率恒等式 `τ·q̇ = ΣP惯性 − ΣP重力 − P外载` 与 `G` 一致性；`include_gravity/include_inertia` 开关与非法输入（wrench 长度≠6、非有限数、无驱动件）抛 `DynamicsError`；
  - CLI：`fk --values -60 -60 -60`（显示单位换算）、`info` / `analyze`。
- `tests/test_server.py`
  - 线程内临时端口启动真实 HTTP 服务，覆盖 `/api/health`、`/api/samples`（含 `fourbar_rrrr`）、静态资源、示例打开、delta IK、显示单位 FK、两种趋势模式、报告/USD 导出下载、配置/复位、错误请求 400；
  - 四杆实时链路：FK `lite:true` 返回动态字段且不含网格，并携带 `constraint_check`（`ok=true`、`constraint_rank=5`）；完整 FK 仍返回 analysis+网格；IK 目标逆解回到 +20°；`/api/analyze` 返回轻量包+analysis；
  - 3-RRS `lite` IK +0.5mm 收敛且体积小于完整 state；上传 NECK STEP 后 `/api/step/suggest` 自动识别 ≥3 球副 + ≥6 转动副，返回完整 `features` 目录；`/api/step/resolve_joint` 按所选面解析 anchor/axis 成功，转动副只给球面返回 400 并提示需要圆柱面；
  - **动态自由度 HTTP 增量 IK**：3-RRS `/api/solve_ik {dof_delta:[0,0,5], lite:true}` 返回 3 个控件、`T1` 抬升 5mm（子步 ≥3、闭环 <0.01mm）；`dof_delta:[5,0,0]` 自动 10 子步；`dof_delta` 长度不匹配返回 400；
  - **五杆 HTTP 物理/动画**：打开 `fivebar_2dof` 返回 2-DOF 螺旋与 6 刚体物理载荷、诊断 driver_match；`/api/physics` 动平台改钢 7850 后质量按密度比放大、全局摩擦/RL 频率更新、非法密度 400；FK 移动后 `/api/animation` joint 模式生成闭环帧、相同起终点 400；3-RRS `/api/animation` cartesian 5mm@10mm/s → 时长≈0.5s、路径≈5mm、均速≈10mm/s、闭环 <0.01mm；
  - **URDF / 运动副 / 碰撞 HTTP 全链路**：上传 `.urdf` 可直接 ready；打开 `fivebar_urdf` 后 `/api/configure` 设两驱动 → `/api/analyze` 为 2 DOF、`[R1,T1]`；`/api/joints` 改限位生效、批量非法请求 400 且原限位不变；`/api/physics` 只改碰撞时总质量不变、逐刚体开关/近似覆盖与全局配置生效、非法近似 400；`/api/export_usd` 导出文件重读保留碰撞配置与全局物理配置；
  - **逆动力学 HTTP**：`test_inverse_dynamics_http`——3-RRS `/api/inverse_dynamics` 空请求（静止 + 重力）返回 `drivers[]` 3 项、`tau_total` 对称一致且 `checks.power_balance_ok=true`；带 `wrench` 时 `tau_external` 随外载线性响应（幅值 >1e-4）；`omega` 或 `wrench` 长度非法返回 400。
- `tests/test_elbow_modes.py`（6 项，3-RRS 肘部 2R+S 装配模式）
  - 会话层：`refresh_ik_branches` 枚举 8 种模式（`elbow=true`、`mode_count=8`、`geometry_count=8`），装配零位 1 可行 + 7 超限位，逐条校验越限条数 = 掩码位计数、越限关节名含对应 `R1-k`、`bound=150°`、`value≈171.53°`、`excess≈21.5°`、`unit='°'`，tag 依次为 `肘镜像 1 / 1·2 / … / 1·2·3`；五杆/四杆样例 `elbow=false`、仍为 2 槽不误判；`select(1)` 不带放宽报 `ValueError`（含「超出关节限位」「R1-1」「relax_limits」），`select(1, relax_limits=True)` 后末端位姿不变（<1e-6 m）、掩码=1、`R1-1≈171.53°`、上限放宽 ≥171.5°、`count=2` 且消息含放宽说明；锁定掩码 1 拖动 3 步每步 `ok` 且掩码不漂移，拖动后载荷 `enumerated=false/pending=true`，`refresh(fast=True)` 后恢复 `enumerated=true`、构型 2 仍可行且无越限，切回掩码 0 位姿不变、继续拖动掩码恒 0，最后解除锁定；锁定掩码与当前位形掩码不一致时刷新自动解除锁定并如实报告当前模式；
  - HTTP 层：`refresh` 返回 8 项（7 项 `limited`）；`select` 不带 `relax_limits` 返回 400 且错误文案含「超出关节限位」；带 `relax_limits` 返回完整信封（非 lite），`ik_branches.active/locked=1`、`count=2`、`session.driver_values` 中 `R1-1` 上限 ≥171.5°、`session.joints[i].upper`（rad）同步放宽、`ik.branch_active/branch_locked=1`。

浏览器端到端实测（内置浏览器，向导四步）：初始停留在「① 导入模型」，后续步骤锁定、顶栏导出禁用；点「平面五杆 URDF」自动进入「② 运动副与碰撞」，显示 6 张运动副编辑卡与 6 行碰撞开关（卡片带限位汇总标签，fixed 显示「无限位（fixed）」；切换为 prismatic 后标签/输入框单位变为 mm、默认 ±100；下限 50 > 上限 −50 提交被前端拦截并提示「关节 R_base_l1 限位无效：下限 50mm 大于上限 -50mm」）；勾选 `R_base_l1/R_base_l4` 后驱动完备，改 `R_l1_l2` 上限 120° 应用后提示模型已重建并使建模结果失效；取消 `l2` 碰撞、`l1` 近似设为 `boundingCube` 应用后提示 5/6 刚体启用碰撞；点「下一步：运动学建模与计算」进入「③」，点「执行运动学建模与计算」得到 2 DOF / 1R1T、约束秩 4、驱动完备、κ=35.32、闭环残差 0，解锁「下一步：运动学仿真 →」；第四步 IK 面板只出现 2 个控件（转动 R1 + 移动 T1）、3D 视口正常；FK 滑块 +2° 求解收敛；捕获起终点生成 7 帧 / 0.20s 插补动画并可播放、导出轨迹 JSON；运动趋势显示各连杆速度/角速度表；导出 USD 后读回 `collisionEnabled=false`（l2）、`approximation=boundingCube` + `parIK:collisionApproxOverride`（l1）、`ArticulationRootAPI`、`PhysicsScene`、MassAPI 与 `parIK:rl:*`（actionDim=2、driverOrder 含 `R_base_l1/R_base_l4`）。另上传 `NECK_stp.stp` → 第二步载入 3-RRS 示例分组 → 设置碰撞并「生成 USD 并进入建模计算」→ 建模为 3 DOF / 2R1T、3 驱动完备、残差≈0。**限位与实时性补充实测**：五杆 USD 把 `R_base_l1/R_base_l4` 限位收紧到 ±5° 后，IK 面板显示「关节限位估计行程：+0.7 / −0.7 °」与「+1.9 / −1.9 mm」，数值输入 10° 返回 `limit_blocked`、闭环残差 0.0189mm，结果显示「触达限位 驱动 R5（机架–l4）（下限）」；Stewart 6-DOF 面板显示 6 条非对称行程滑块（如 T3 `+281.2 / −112.5 mm`），浏览器内以 25ms 间隔连续拖动 T3 1.28s 共 38 个请求，median 11.3ms / p90 17.2ms / max 18.7ms，最终 `status=ok`（位置误差 3.9e-5mm）。控制台无 error。**实时降秩告警验收**：3-RRS 正常位形下进入第三步 `#constraint-guard` 隐藏，IK 拖动 20° 返回 `ok`、220.7 ms（21 子步），FK 拖动 20° 返回 `ok`、12.8 ms、闭环残差 2.08e-5 mm；用临时测试包装器把名义 `W` 秩上调 1 模拟降秩后，下一次 FK lite 响应立即显示红色告警卡（`UNDER-CONSTRAINED`、秩 4→3、自由度 2→3、欠约束说明与恢复提示）、FK 结果带「⛔ 欠约束：螺旋约束降秩」红字前缀、IK 通道锁定为提示、toast 弹出欠约束消息；恢复名义基准后下一次 lite 响应告警卡隐藏、IK 面板恢复 3 个通道并 toast「已离开降秩位形：螺旋约束恢复满秩」。

**实时性与动画流畅度实测（本轮，内置浏览器 60Hz 环境）**：
- **IK 拖动请求链路（3-RRS）**：以 8ms 间隔注入 30 个 `+0.8°` 滑块输入。优化前固定 24ms 节流 + rAF 轮询：仅发出 9 个请求、最后响应墙钟 305ms、单请求 avg 18.7ms / max 24ms，输入结束后约 65ms 才追平。优化后：30 个请求全部即时发出（无固定间隔）、墙钟 253ms、avg≈7ms / max 10ms、结束后约 13ms 追平；最终驱动 R1-1 45.34° 与优化前 45.34° 一致。
- **IK 拖动请求链路（Stewart 6-SPS）**：30 个 `0.4°` 输入，优化前 6 个请求 / 墙钟 332ms / avg 46ms / max 81ms；优化后 14 个请求 / 墙钟约 330ms / avg 22.6ms / max 38ms，最终 `status=ok`、驱动 P1≈28.5mm。接近限位或奇异时仍可能因自适应二分出现单次 100~170ms 响应（算法安全代价）。
- **3D 平滑追随**：通过 hook `THREE.Vector3.lerp` 记录，3-RRS 拖动后 25 个渲染批次在 416ms 内完成（间隔 15~18ms，约 60fps），位姿收敛后自动停止，不再占用 rAF；每帧 8 刚体 + 8 关节标记各一次插值，无对象分配。
- **运动动画播放（3-RRS，91 帧 / 3s）**：优化前 `#anim-frame-label` 每 33ms 跳一次（30fps 离散）；优化后连续 1.5s 内 rAF 91 次、`#anim-progress.value` 每帧变化 91 次、更新间隔 p50 16.7ms / p95 16.8ms / max 16.9ms（60fps 连续插值）。暂停保持 20/91、继续可从暂停点推进、停止回到 91/91。Stewart 73 帧 / 1.2s 播放同样 73 次进度更新、p50 16.5ms。
- **演示视图**：播放/录制自动开启 `#btn-present` 与 `#viewport-wrap.presenting`（隐藏图例/关节/约束线/转轴/目标/趋势），暂停/停止/结束自动关闭；手动点击可独立开关。WebM 录制回归正常（`录制中…` → 结束后恢复 `录制 WebM`、自动退出演示视图并提示「WebM 动画已生成并开始下载」，控制台 0 error）。
- **自动化测试**：`python -m unittest discover -s tests` 46 项全部通过；`node --check web/app.js` 通过。

---

## 7. 与 cad2urdf 的对照与限制

| 能力 | 本项目 | 说明 |
|---|---|---|
| STEP 上传 → 组件 → Link/Joint 配置 → 生成 USD | ✅ 本地网页 + API | 按 cad2urdf 工作流复现；不直接调用其服务 |
| USD / URDF 导入 → 就绪模型运动副确认与编辑 | ✅ | URDF 解析 link/joint/visual/inertial，支持 fixed/revolute/continuous/prismatic 与闭环关节扩展；USD/URDF 就绪后可在第二步改关节类型/父子/anchor/轴/限位，`/api/joints` 原子重建 |
| 逐刚体碰撞配置并随 USD 导出 | ✅ | 全局近似 + 每 body 开关/近似覆盖；写入 `CollisionAPI.collisionEnabled`、`MeshCollisionAPI.approximation`、`parIK:collision`、`parIK:collisionApproxOverride`，重读保留 |
| 循序渐进按钮式向导 | ✅ | ① 导入 → ② 运动副与碰撞 →（STEP 的生成 USD）→ ③ 运动学建模与计算 → ④ 仿真与导出；前置条件门控，配置变化使建模结果失效 |
| 选择静/动平台与驱动件 | ✅ | 支持重新映射并重算 |
| 螺旋理论自由度（Force/Constraint/Twist） | ✅ | 含支链约束力线、转轴、节距、允许 Twist 基 |
| IK / FK / 运动趋势 | ✅ 通用数值闭环求解 | 支持 revolute/prismatic/spherical/fixed |
| 导出 USD / 报告 | ✅ | USD 带 `parIK:base/ee/drivers` 提示、完整 UsdPhysics 质量/碰撞/材质/场景/驱动与 `parIK:rl:*` 元数据，可再次导入 |
| 质量属性 / 惯量 / 摩擦 / 驱动动力学参数 | ✅ 静态物理属性 | STEP B-rep 精确积分 / USD 网格积分 × 材料密度；STEP 导入参数（默认基线）/ 常见工程材料 20 种 / 自定义；导出 MassAPI、CollisionAPI、MaterialAPI、DriveAPI |
| 力学参数复用 / USD 导出自定义 | ✅ | 物理卡「复用到导出 USD」开关（默认开）；关闭后导出用独立的逐刚体材料/密度/质量 + 全局摩擦/驱动/重力/碰撞/RL 参数，并可「从上方力学参数复制」；`parIK:physics:paramsSource` 标记来源 |
| 强化学习直接训练（Isaac Sim / Isaac Lab + PhysX） | ⚠️ schema 就绪，未在 Isaac 实测 | 已按 UsdPhysics 写全质量/碰撞/驱动/场景/元数据并通过 usd-core 校验；但**并联闭环机构**在 PhysX articulation 中属于闭环约束，直接加载可能需要闭环处理（如固定/球副转换为约束、mimic 或自定义闭环求解器），且本机未安装 Isaac 验证；不要把“导出成功”等同于“任意 RL 环境零改动可训练” |
| 任意 STEP 自动识别关节 | ⚠️ 仅可选辅助建议 | 运动副由用户手动选择圆柱面/球面定义（或主动勾选应用候选建议，同样按面解析）；组件→Link 归属由用户分组；不自动写入/不自动选平台与驱动 |
| 任意自由度正逆解 | ✅（统一数值闭环求解器） | 统一闭环约束；1-DOF 四杆、2-DOF 五杆、3-DOF 2R1T、6-DOF Stewart 均走同一内核；支持 fixed/revolute/prismatic/spherical；未覆盖 universal/cylindrical 等其它关节类型 |
| IK 只暴露螺旋允许自由度 | ✅ | `analysis.platform.dof_controls` 动态生成滑块/点动，长度 = F；增量沿允许螺旋积分，自动子步 |
| 连杆位形 / 肘部装配构型选择 | ✅ | 非肘部双解机构（五杆/四杆）：双支路延拓登记 + 锁定/自动跟随 + 保持末端位姿不变切换 + `branch_blocked` 边界保护 + 双卡片 + 机构示意 SVG；**肘部 2R+S 机构（3-RRS）：枚举全部 2^k=8 种肘部装配模式（每条支路 2 解），区分 可行 / 超限位（含越限关节与超出量）/ 几何不存在；超限位卡片点击即放宽限位并切换（②面板同步）；锁定掩码跨拖动保持不变；`/api/ik/branches`；回归 `ik_elbow_ui.mjs` 40 PASS + `tests/test_elbow_modes.py` 6 项** |
| 公网页面调用本机算力 | ✅ | **桌面运行器 `runner/`（推荐）**：「连接计算电脑」右侧抽屉 + 顶栏状态胶囊 + `/files/ParallelIK-ComputeRunner-v1.0.0-win-x64.zip`（单文件 exe：本机算力管理 + 桥接 `127.0.0.1:8762` + 网页心跳检测 + 一键打开网页自动配对 + **网页链接健康探测**（打开前 `GET /api/health`；死链自动切内置最新默认地址；仍失效且本机 8760 正常则弹窗一键回退本地版 `http://127.0.0.1:8760/`）+ 「检测链接」按钮与每 30 s 巡检状态行 + 托盘 + 自动回退云端）；旧版浏览器扩展 `extension/`（MV3）仍可用 |
| 实时 IK/FK 滑块拖动 | ✅ | rAF 合帧 + 取消过期请求 + lite 动态包 + 瞬时螺旋快速投影 + 雅可比向量化 + 自适应二分细分；各自由度热态单步 1–11ms（见 4.3 实测） |
| 实时螺旋约束降秩（欠约束）检测 | ✅ | 每次 IK/FK/实时拖动/动画帧都在当前位形重算 `W`、支链 Twist 系、`J_closure`、`G` 的秩并与装配零位基准比较；欠约束（降秩）立即阻断 IK/FK 并返回 `status="under_constrained"` 与「欠约束」消息，前端红色告警卡 + IK 锁定 + FK 红字 + toast；`G` 降秩仅警告；完整/快速信封均含 `constraint_check` |
| 关节限位编辑与生效 | ✅ | 第二步逐关节设置限位（转动 ° / 移动 mm）并实时显示限位汇总，类型切换联动单位与默认值、校验下限≤上限；IK/FK 每子步强制投影裁剪，`limit_blocked` + `limits_hit` 报告触达关节；IK 滑块范围按当前位形与关节限位非对称估计 |
| 运动动画（初始→目标 + 平均速度 + 插补） | ✅ | joint / cartesian 两种插补，逐帧闭环；前端播放、进度拖动、WebM 录制、轨迹 JSON 导出 |
| 运动动画（滑块录制路径 + 多项式速度时间律） | ✅ | 卡片内双模式大标签 A/B：录制时拖动 FK 滑块 / IK 滑杆 / 3D 拖拽实时采路点；驱动多项式路径拟合（3–9 阶，端点加权）+ 5 种速度时间律（匀速 / 三次 S / 五次 S / 线性 v₀→v₁ / 自定义 c₀..c₃）；逐帧闭环 FK；复用播放 / WebM / JSON 导出；回归 `anim_record.mjs` 37 PASS |
| 选择 B-rep 面定义运动副 | ✅ | STEP 卡片已移除 anchor/axis 坐标输入框与原生下拉：点击父/子面 face-box 的「在模型上选…」进入点选模式，直接在 3D 模型上点选圆柱面/球面；悬停出现绿色表面高亮壳 + 特征列表/模型树同步高亮；后端按面解析轴线/球心；共轴/同心/球心在轴线上的容差校验与错误提示；自动建议应用时也按所选面重新解析 |
| 3D 视口鼠标点选与 CAD 式高亮联动 | ✅ | 不可见低面数拾取代理网格（圆柱/球面）+ Raycaster 按半径误差择优；点选模式按目标 Link 与运动副类型过滤；表面高亮内外双壳（外圆柱/内孔可见）；蓝/黄/粉选中与绿色悬停；3D↔特征列表↔模型树双向 hover；Esc/右键取消 |
| 父/子零件 3D 直接点选 | ✅ | STEP 父/子 Link 与 ready 父/子刚体卡片新增「在 3D 中选…」按钮；悬停整块 Link/刚体绿色高亮 + 模型树行同步 + 名称/角色提示条；单击回填下拉；STEP 清旧特征面并自动解析，ready 回填后应用生效；父子同件拦截、空白提示、Esc/右键/取消/切步骤退出；原下拉保留 |
| 全局可达性/工作空间边界的严格证明 | ❌ | 数值 IK 受初值影响；可用多点种子/密集采样近似工作空间 |
| 与 cad2urdf UI 逐像素一致 | ❌ | 功能复现，界面为本项目自研深色工作台 |

### 当前已知边界
- 螺旋自由度是**当前位形的一阶（瞬时）结果**；经过奇异位形时约束秩可能跳变，平台现在会在每次 IK/FK/实时拖动/动画帧实时与装配零位名义基准比较并阻断降秩位形（`under_constrained`）。判定基准是装配零位的一次快照：如果机构零位本身就是奇异/降秩位形，则后续以该降秩秩作为名义值，不会误报；驱动雅可比 `G` 降秩只作 warning 不阻断（与约束空间欠约束区分）；
- `solve_fk` 驱动延拓已覆盖 ±150° 量级的步长，但极端位形/奇异附近仍可能返回 `closure_failed`；
- 圆柱面本身无法区分转动副与移动副（两者 B-rep 都是圆柱面），自动建议默认 `revolute`，需在建议卡片下拉改为 `prismatic`；
- 未分组时每个 STEP 组件独立成 Link，刚性连接件（例如 NECK11 球头与 LINK2 远架杆）会被拆开，导致球-轴线候选被拒；应先将固连组件合并为一个 Link，再点「按当前 Link 分组重新识别」；
- base/ee 启发式只基于候选关节图度数与高度，复杂机构可能给反，需在配置区手动指定静/动平台；
- 低自由度机构的 IK 滑块只在允许自由度空间内表示增量：例如 3-RRS 的 `R1/R2` 是绕水平轴的有限转动（转动时末端伴随少量 z 位移，沿真实流形）、`T1` 是沿 z 的纯移动；滑块显示累计增量，不是绝对位姿；
- STEP 3-RRS 特征模板依赖组件 `base_name` 命名特征（NECK8/NECK11/LINK1/LINK2/M_PLATFORM），不同 CAD 命名会退回“每组件一 Link + 自动建议”；
- 导出报告/USD 写入 `outputs/`，上传文件副本在 `outputs/uploads/`，可手动清理；
- **泛化性边界（诚实说明）**：平台用同一套统一闭环约束方程 + 阻尼最小二乘求解 + 螺旋分析，不针对每个拓扑写解析公式，因此适用于任意**由 fixed/revolute/prismatic/spherical 组成的闭环并联机构**；已用 1-DOF（四杆）、2-DOF（五杆 USD 与 URDF）、3-DOF（3-RRS）和 6-DOF（Stewart）四种不同拓扑验证。但数值迭代依赖初值，极端奇异/病态/多解分支/超大规模机构可能不收敛；目前不支持 universal/cylindrical/平面副/螺旋副等关节类型，不能宣称“数学上保证任意机构 100% 收敛”；
- **URDF 导入边界**：URDF 标准为树结构；本平台扩展支持“闭环关节”（child 已有父关节时按闭环约束处理，T1 自动对齐树位姿），因此可导入并联闭环 URDF，但普通 ROS 工具链未必接受该扩展。visual 支持 box/cylinder/sphere 与 STL/OBJ，DAE 或缺失网格用 30mm 占位盒并写入 warnings；无 `<inertial>` 的 link 按默认铝合金由网格估算质量；`floating` 关节近似为 spherical（忽略平移）并告警；不解析 `package://` 的真实 ROS 包路径，只尝试 URDF 同目录/上级目录；
- **碰撞存储边界**：`collision_approximation` 为逐 body 空字符串表示“跟随全局”；USD 读回时只认自定义 `parIK:collisionApproxOverride` 作为逐 body 覆盖，否则回退全局近似。PhysX 对 mesh/凸包近似的实际碰撞行为仍需在目标物理引擎中验证；
- **前端步骤 2/3 门控**：仿真与导出按钮只有在“当前配置签名与最近一次建模计算一致”时才可用；在第二步改动平台/驱动/运动副后需要重新执行建模计算。STEP 导入的 Link 分组/特征建议仍在第二步内完成；基于 STEP 空间位置自动判断并联构型、全自动建运动副的智能功能按要求暂未开发；
- **强化学习使用边界**：导出的 USD 已包含 UsdPhysics 质量/质心/主惯量/碰撞/摩擦/重力/驱动与 RL 元数据，并通过 usd-core schema 与读回验证；并联机构的多闭环在 PhysX articulation 中不是开箱即用的树结构。导出器现已按 4.9 节做 SimReady/MuJoCo 兼容规划：树内关节先写、树外闭合边后写，球副或被校验为运动学等价的被动闭合转动副按 `PhysicsSphericalJoint` 导出（下游转为 `<connect>` 点闭合约束），驱动副不会被选为闭合边；若某个树外转动副无法无损等价替换为球副，则保留原类型并在 `parIK:closureJoints` 中标记 `converted=false`，此时 SimReady 仍会拒绝，需要手工改拓扑或换其他导出格式。若目标是直接 Isaac Lab 训练，建议先用导出的 USD 做刚体/质量/驱动检查，再按目标框架处理闭环（例如将部分闭环关节改为外部约束/mimic，或用平台导出的 `parIK:rl:*` 关节/驱动顺序与帧率对齐自定义环境）。

---

## 8. 关键样例与数值参考

- **3-RRS 颈部机构（特征识别配置）**：8 刚体 / 9 关节；`n_q=15`，`rank_closure=12`，内部被动 0；平台瞬时自由度 `3 = 2R1T`；3 条支链各 1 条水平约束力线（球心平面 z≈30.79 mm，基座系）；驱动 R1×3 秩 3、条件数约 29.06；装配位形平台位置约 `[-13.192, 32.078, 35.501] mm`；驱动 −60° → 平台 z≈15.08 mm；`dof_controls=[R1,R2,T1]`（R1 ω≈[0.472,0.882,0]、R2 ω≈[0.882,-0.472,0]、T1 v=[0,0,1]）；沿 T1 +1mm → 驱动约 +2.671°×3，沿 R1 +0.5° → 驱动约 [+1.21,+1.18,-0.52]°。
- **Stewart 6-SPS**：14 刚体 / 18 关节；`n_q=42`，`rank_closure=30`，平台自由度 6=3R3T，约束秩 0，每条 SPS 支链 0 约束；6 个移动副驱动秩 6、条件数约 36.6；装配位形平台 z≈500 mm；驱动 [2,0,0,0,0,0] mm → 末端约 `[-2.303, 2.845, 498.075] mm`。
- **四杆 RRRR（1-DOF）**：4 刚体 / 4 关节；`n_q=4`，`rank_closure=3`，图论 DOF=1，平台瞬时自由度 `1R（纯转动）`；1 个驱动（曲柄转动副）秩 1 完备；驱动 +20° → coupler 参考点约 `[37.59, 13.68, 0] mm`、姿态 `[0, 0, 36.88]°`。
- **五杆 RRRRR（2-DOF）**：6 刚体 / 6 关节（5 转动副 + 1 固定副），`n_q=5`，`rank_closure=3`，图论 DOF=2，平台瞬时自由度 `2 = 1R1T`（`dof_controls=[R1,T1]`，R1 绕 z 轴转动，T1 沿 `[0.906,-0.423,0]` 平移）；2 驱动（`R_base_l1`、`R_base_l4`）秩 2 完备；装配位形平台 `[13.813, 141.824, 0] mm`；IK T1 +5mm → 驱动约 −4.096° / +7.493°；质量属性来自封闭网格积分（铝 2700 kg/m³），总质量约 0.245 kg。
- **五杆 URDF 闭环扩展（`fivebar_urdf`）**：6 刚体 / 6 关节（`R_base_l1`、`R_l1_l2`、`R_l2_l3`、`R_l3_l4`、`R_base_l4` 五个转动副，其中 `R_base_l4` 为闭环关节，另加固定副 `F_l2_platform`）；`base_link` 为默认静平台、`platform` 为默认动平台；质量属性全部来自 URDF `<inertial>`（总质量 1.28 kg、来源 `urdf_inertial`）；默认驱动为空 → 诊断欠驱动，手动勾选 `R_base_l1`、`R_base_l4` 后 2 驱动完备（κ≈35.3）；限位由 URDF `limit` 读入（±2.6 rad / ±2.8 rad，界面显示约 ±149.0° / ±160.4°）；把 `R_base_l1` 改为固定副后平台降为 1R（驱动自动只保留 `R_base_l4`）。

## 9. 桌面软件模式（v2.2.0 起仅本地运行）

> **当前有效形态（v2.2.0，2026-12-19）**：ParallelIK Studio 已是**纯本地桌面软件** —— 双击 `ParallelIK-Studio.exe` / 桌面快捷方式启动，桌面端只负责守护本机计算服务 `127.0.0.1:8760` 并用 Edge/Chrome `--app` 独立应用窗口打开本地工作台。**v2.2.0 已彻底删除网页模式**：公网隧道（tunnelmole / keepalive）、公网分享开关、8762 桥接配对与代理、网页端「云端计算 / 连接计算电脑」入口、`local_compute.js`、浏览器扩展 `extension/`、v1 `ComputeRunner.exe` 及全部公网脚本/打包产物均已移除。详见 §11.8 与 `CHANGELOG.md` v2.2.0。
>
> 以下 9.x 子节是 v2.0.0–v2.1.2 的历史实现记录，仅作查阅，**其中的公网隧道 / 8762 桥接 / 连接计算电脑 / 浏览器扩展 / 实时同步均已删除**。

### 一体化桌面软件 ParallelIK Studio v2.1.0（本地优先 · 推荐入口，2026-12-19）

> 一句话：**双击桌面快捷方式 `ParallelIK Studio` 即可** —— 不用管隧道、不用管 PowerShell 看门狗、不用手动开 python、不用守着浏览器标签页。v2.1.0 起内置「版本与更新」面板：启动自动检查 + 每 30 分钟轮询，双周发布的更新可一键下载、SHA-256 校验、切换并重启、回滚（详见 §11 与 `docs/RELEASE_GUIDE.md`）。

`ParallelIK-Studio.exe`（单文件、免安装，v2.1.0 约 102 KB，`runner/StudioApp.cs` 编译，打包 `dist/ParallelIK-Studio-v2.1.0-win-x64.zip`，`outputs/` 与 `releases/v2.1.0/` 有副本）把「本机后端守护 + 网页桥接配对 + 公网隧道保活 + 应用窗口 + 托盘常驻 + 本地版本管理/更新」收进一个 exe：

- **本地优先，永不走网络**：主按钮 `▶ 打开 ParallelIK Studio` 用 Edge/Chrome 的 `--app` 模式打开**独立应用窗口**（无地址栏/标签页）直连 `http://127.0.0.1:8760/` —— 页面与后端同在本机，零网络依赖、不会白屏，计算延迟 1–2 ms（公网隧道只是给手机/其他电脑的可选分享入口）；
- **开机自启 + 单实例 + 托盘常驻**：登录项 `HKCU\...\Run\ParallelIKStudio = "...\ParallelIK-Studio.exe" --minimized`（只见托盘）；桌面快捷方式带 `--open`（启动即弹出应用窗口）；再次双击 exe/快捷方式不会多开，而是唤醒已有实例并打开应用窗口；关闭主面板最小化到托盘继续守护；
- **自动守护（全部内置，无需外部脚本）**：
  - 本机计算服务：离线自动重启（前 3 次间隔 8 s，之后 30 s 退避；在线 60 s 后计数归零）；已在跑的后端（如崩溃后遗留）直接复用；
  - 桥接与配对服务 8762：首次绑定失败（端口刚释放）每 2 s 自动重试；
  - 公网隧道：内置拉起 `tools\node\node.exe tools\tunnelmole\keepalive.mjs 8760`（用 `cmd` 文件重定向 + 日志尾随代替管道），解析 `[PARIK_URL]` 新地址 → 写 `.publish\public_url.txt` + 热更新 `config.txt/webUrl` + 面板/`cboUrl` 同步（不重启、配对保留）；保活进程退出 1 s→5 s 退避自动重启；面板「公网分享」卡片可一键**开启/关闭**（写 `config.txt` 的 `publicShare=1/0`）、复制链接、在浏览器打开；
  - **崩溃恢复无幽灵占用（v2.0.0 关键修复）**：旧实现用 .NET `Process.Start(UseShellExecute=false)` 拉子进程（python 后端 / cmd+node 隧道 / powershell），Windows 会把 Studio 的 8762 监听 socket（可继承句柄）复制给这些长子进程；Studio 被强杀后孤儿进程仍持有该 socket → 端口 `LISTENING` 但属主 PID 已死，新实例绑定必失败（实测 D 测试踩中）。现改用原生 `CreateProcess(bInheritHandles=false)` 启动所有子进程（`ProcUtil.StartHidden`），并加强 `ProcUtil.KillOrphans()`（启动时清掉上次崩溃遗留的 Edge 应用窗口与 keepalive 隧道进程，实测 ~1.1–1.5 s）+ 桥接失败自动重试；另在启动应用窗口前把专属 Profile 的 `exit_type` 重置为 `Normal`（避免 Edge 崩溃恢复气泡/恢复旧窗口）并自动把最小化的应用窗口还原置前；
- **启动参数**：`--minimized`（托盘模式，登录项用）/ `--open`（弹出应用窗口，桌面快捷方式用）/ 无参数（显示主面板）；
- **日志**：界面「运行日志」+ `%APPDATA%\ParallelIK\ComputeRunner\studio.log`（超 2 MB 轮转 `.log.1`，含 `[tunnel]` 隧道日志与 `[KillOrphans]` 清理耗时）；
- **稳定性实测（2026-12-19 晚）**：A 启动（—minimized）→ 自动起后端/隧道、URL 同步；B 强杀 python 后端 → 8.7 s 内自动重启恢复；C 强杀 keepalive node → 3.6 s 换新地址并同步、公网 `/api/health` 200；**D 强杀 Studio 模拟崩溃 → 桌面快捷方式重启：1.9 s 恢复（桥接已绑、后端复用、新隧道已连、应用窗口 1480×940 @140,60 正常弹出）**；另实测崩溃后 8762 立即释放（无幽灵占用）；
- **与旧版关系**：`runner/ComputeRunner.cs`（v1 运行器）、`scripts/tunnel_watchdog.ps1`（v2.1 外部看门狗）保留作兼容/回归，但**登录项已移除、不再使用** —— Studio 自带隧道管理，两者同开会各起一个 keepalive 互相打架，请勿同时运行。`打开ParallelIK公网页面.bat` 仍可读 `.publish\public_url.txt` 打开公网页面（与 Studio 兼容）。

### 当前公网地址（Tunnelmole 免费隧道 · 自动维护）

**（旧版公网隧道地址，v2.2.0 起已移除）**（2026-12-19 19:06 当前值，隧道每次重连都会换随机域名；实时最新地址永远以 `D:\ParallelIK\.publish\public_url.txt` 为准；直接双击项目根目录 **`打开ParallelIK公网页面.bat`** 会读取该文件并探活后打开）

> ⚠️ tunnelmole 免费隧道有两个硬约束（读客户端源码 + 日志实测确认）：① 每次连接分配的子域名都是**随机**的（只有付费订阅才能 `tmole <port> as <子域名>` 固定）；② **免费模式客户端根本不做断线重连** —— `setup-auto-reconnect.js` 里 `if (typeof options.domain !== 'string') return;`。所以 websocket 一断（实测频繁出现 `ws_close code=1006`、重连时服务端 `502`、`connect ECONNABORTED`，连接寿命从十几秒到几分钟不等）/ 服务端下发 `clientDisconnect` → node 进程静默退出（无任何报错）→ 子域名被释放 → 旧链接打开就是 `No matching tunnelmole domain for ...` 白屏。历史地址 `0kdvby… l8bwxi… rrocyc… vyu5vs… ksmrkz… iiufce… hojjfe… utu1xu… ebtrfl… 7axuml… ofppz6… trh2co… 9bci2l…` 均已失效。

**2026-12-19 彻查后的根治方案（四层）**：

1. **保活包装器 `tools\tunnelmole\keepalive.mjs`**（新）：不修改 npm 包，直接复用 tunnelmole 内部 `connect()` / `messageHandlers`，补上免费模式缺失的重连：`ws close / error / clientDisconnect / hostnameAlreadyTaken` → 800 ms 起步指数退避（上限 5 s）自动重连；ws 协议层 ping/pong 心跳（20 s，`PARIK_TM_PING_MS` 可调）识别半开连接；每次拿到新地址打印一行 `[PARIK_URL] https://…tunnelmole.net/`；自检钩子 `PARIK_TM_SELFTEST_CLOSE_AFTER=<秒>` 可模拟断线验证全链路。实测：ws 被 terminate → 2.5 s 内重连并拿到新地址（日志 `ws_close code=1006 → reconnect_scheduled → ws_open → url`）。
2. **看门狗 v2.1 `scripts\tunnel_watchdog.ps1`**：固定用独立 `tools\node\node.exe`（不再用 sandbox_runtime 里会被会话回收的 node），每 **5 s** 巡检：① `127.0.0.1:8760/api/health` 掉线 → `.venv` python 拉起；② 读 `tunnelmole.out.log` 最新的 `[PARIK_URL]` → 变址立刻写 `.publish\public_url.txt` + 改写 `%APPDATA%\ParallelIK\ComputeRunner\config.txt` 的 `webUrl`；③ 进程没了立即重启（旧日志轮转存 `tunnelmole.prev.log` 供排查），进程在但 `{url}/api/health` 连续 2 次失败 → 杀掉重启。由登录项 `HKCU\...\Run\ParallelIKTunnelWatchdog` + WMI `Win32_Process.Create` 脱离会话常驻；日志 `.publish\tunnel_watchdog.log`。
3. **桌面运行器热更新 `webUrl`（不再重启）**：`runner/ComputeRunner.cs` 新增 `CheckConfigHotReload()`（每 0.5 s 比对 config.txt 修改时间）+ `/runner/heartbeat` 响应增加 `webUrl` 字段。看门狗改完 config.txt → 运行器 0.5 s 内自动切到新地址（`/runner/status.webUrl`、网页地址框、后台探测同步），**桥接令牌 / 已配对网页 / 统计全部保留**（此前每次换址都重启运行器 → 配对失效、计数清零）。实测日志：`runner config hot-updated with webUrl=https://bwehox-… (runner pid=28880 kept, no restart)`，同一 pid 的 `/runner/status.webUrl` 已变成新地址。
4. **还开在旧地址的网页自动跟随（`web/local_compute.js`）**：页面从 `GET /runner/status` 与 `/runner/heartbeat` 的 `webUrl` 发现自己已不是最新地址且仍是 `*.tunnelmole.net` 时 —— 云端模式（未接通本机算力，原站已死）→ 先探活新地址 `/api/health` 再 `location.replace` 自动跳过去，并把配对令牌带在 `?rcTok=…&rcUrl=…`（新域 localStorage 为空，`adoptFollowParams()` 读入即免重新配对，读完用 `history.replaceState` 清掉）；本机算力模式（经运行器代理仍可用）→ 不打断当前操作，只弹横幅「公网隧道地址已更新…〔跟随到新地址〕」。实测（Edge + `--host-resolver-rules` 把假旧域名指到本机）：旧域名页面 6/6 自动跳到最新地址、落地 URL 无参数残留、无 JS 报错、当前地址不循环跳转。

- 实测记录（2026-12-19 17:40–17:46）：`keepalive` 上线后 ws 断线全部自动重连（`ws_close 1006 lived_ms=11571 / 85496` 等），watchdog 热更新 4 次、同一 runner pid 全程未重启；`pub_smoke.mjs` 10/10 PASS（`/api/health` 700 ms）。
- 兜底：运行器仍保留「检测链接」按钮、每 30 s 巡检、内置 `DefaultWebUrl` 自动切换与一键改用本地版 `http://127.0.0.1:8760/`（本地版无需隧道，本身就在本机计算）；`打开ParallelIK公网页面.bat` 等 20 s 仍探活失败也会回退打开本地版并弹窗说明。
- 仍不可行/已排除的方案：Cloudflare Quick Tunnel（本机出口 IP 被 `429` 限流，17:17 / 17:32 两次重试仍 429）、localtunnel（`loca.lt` 连接超时不可达）、localhost.run（无 SSH key 不给 URL）、Serveo（匿名 10 分钟过期）、云主机 vm（NAT 内网 `169.254.x`，无公网 IP）、tunnelmole 固定子域名（付费订阅功能）。**要彻底固定地址，只能自有云服务器/域名或付费隧道**。

### 连接计算电脑：桌面运行器（`runner/`，推荐）

类似 SimReady「连接训练电脑」的体验：下载一个 **Windows 桌面运行器**（单文件 exe，约 57 KB，免安装、无需 Python 环境），之后公网页面在浏览器里直接调用**本机算力**计算 —— 不需要装浏览器扩展，也不需要手动开 Python。

- **下载**：网页右侧「连接计算电脑」抽屉（点击顶栏状态胶囊 `云端计算 / 本机算力 x ms / 计算电脑离线 / 计算电脑待配对`，或导入页底部「连接计算电脑（桌面运行器）」卡片打开），Windows 标签页大按钮下载 `/files/ParallelIK-ComputeRunner-v1.0.0-win-x64.zip`（`dist/` 与 `outputs/` 各一份，内含 `ParallelIK-ComputeRunner.exe` + `使用说明.txt`）；
- **三步使用**（面板内同款说明，类比参考站 01/02/03）：01 下载并打开桌面运行器 → 02 运行器自动检测 CPU / 内存并启动（或复用）本机计算服务 `127.0.0.1:8760`，同时开启桥接与配对服务 `127.0.0.1:8762` → 03 点运行器里的 **「连接 ParallelIK 并打开网页」**（生成 6 位配对码并把 `?pair=配对码` 带到页面地址，网页打开后自动配对、刷新并启用本机算力）；也可点「生成新配对码」后在网页「手动配对」填入 6 位数字；
- **检测网页是否打开与连接状态**：运行器窗口每 1.2 s 轮询 `GET /runner/status`，实时显示「网页连接状态」：`已连接 · N 个标签页在线 · 最近心跳 x.x s 前` + 页面 URL + 本页来源；网页每 2.5 s `POST /runner/heartbeat`，超过 8 s 无心跳显示「网页已断开」；窗口还显示计算服务（在线 / 延迟 / 目录，可「重启」「更改目录…」）、CPU / 内存、转发统计（次数 / 平均 / 最近 / 失败）、网页地址下拉框（可改成最新隧道地址或本地版，右侧「检测链接」按钮 + 下方链接状态行：`● 链接正常（公网隧道）· x ms` / `● 链接正常（本地服务）· x ms` / `● 链接不可用：HTTP 404（隧道域名已失效）…`）与日志；关闭窗口最小化到托盘继续服务（右键托盘：显示 / 连接并打开网页 / 退出）；
- **链接失效自动处理**（tunnelmole 免费隧道重建/断开后）：① 每次打开网页前与每 30 s 后台巡检都会探测 `GET {网页地址}/api/health`（不走系统代理）；② 若保存的旧地址已失效而内置最新默认地址可用 → 自动切换并写回 `config.txt`（日志「原网页地址已失效（旧）→ 已自动切换到最新默认地址：新」）；③ 都不可用但本机 `127.0.0.1:8760` 正常 → 弹窗「当前网页地址不可用…本机计算服务正常（http://127.0.0.1:8760/，1 ms），是否改用本地版页面打开？」，点「是」直接打开本地版（本地版本就在本机计算，不配对也不走隧道）；④ 本机也不可用 → 提示先点「重启」或填入最新隧道地址；
- **网页端路由原理**（`web/local_compute.js`，`<head>` 内同步加载，先于 `app.js`）：`window.fetch` 补丁只接管 **同源 `/api/*`** 且已配对、运行器在线时的请求，改经桌面运行器 `http://127.0.0.1:8762` 的 `/api/*` 代理（校验 `X-Parik-Token` + `X-Parik-Page`）转发到本机 `127.0.0.1:8760`；`AbortSignal` 透传、请求体 ≤24 MB；运行器返回 401 `parik_unauthorized`（运行器重启 / 被解除配对）→ 清令牌回退云端并弹横幅提示重新配对；连续心跳失败 → 标记离线回退云端（`X-Parik-Proxy-Error:1` 的 502 同样回退）；静态资源 `/static/*`、`/files/*` 与页面本身仍从公网加载，**后端零改动**；本地版页面（`127.0.0.1:8760`）自动判定为本地源、不路由，面板给出提示；
- **安全边界**：运行器只监听 `127.0.0.1`，响应带 CORS + `Access-Control-Allow-Private-Network` / `Access-Control-Allow-Local-Network` 头；配对码 6 位、仅 2 分钟窗口内有效，`/api/*` 与 `/runner/heartbeat` 必须携带配对令牌；外部页面无法读取 `/runner/status` 以外的敏感数据（不含令牌），`/runner/unpair` 需要令牌；
- **配置**：`%APPDATA%\ParallelIK\ComputeRunner\config.txt`（`webUrl` / `studioDir` / `port`；`studioDir` 自动探测 `D:\ParallelIK`、exe 附近的工程目录等，需含 `.venv\Scripts\python.exe` 与 `par_ik\`）；运行器默认网页地址即编译时的隧道地址（`DefaultWebUrl`），但**实际地址由看门狗热更新**：`CheckConfigHotReload()` 每 0.5 s 比对 `config.txt` 修改时间，看门狗写入新 `webUrl` 后 0.5 s 内自动切换（不重启、不丢配对/令牌），`/runner/status.webUrl` 与 `/runner/heartbeat` 响应里的 `webUrl` 同步给出最新地址（网页端据此「自动跟随」，见 §9）；
- **调试句柄**：公网页面 `window.__PARIK_COMPUTE__`（`active/paired/runnerOnline/token/runnerUrl/isLocalOrigin/stats/runnerInfo/hb/probeError/probe()/refresh()/pairWithCode()/unpair()/setRunnerUrl()/openDrawer()/closeDrawer()/rawFetch()`）；
- **端到端实测**（Playwright + Edge 130 无头加载公网 tunnelmole https 页面 + 真实 `ParallelIK-ComputeRunner.exe`，**37/37 PASS，控制台零报错**，完整日志 `runner/runner_e2e.log`；日志里的 tunnelmole 域名为当时临时地址）：Edge 130 允许 https 页面 `fetch http://127.0.0.1:8762`（CORS/PNA 响应头生效，无需额外授权）；未配对时胶囊「计算电脑待配对」→ 手动配对后 `active=true`、胶囊绿色「本机算力 27 ms」→ 同源 `/api/health` 走本机 ≈ 25–32 ms vs 原生公网 ≈ 640–720 ms（**约 22 倍**）；加载 3-RRS 示例 3 个 `/api/*` 请求全部命中本机并成功建模（8 刚体 / 9 关节）；`?pair=CODE` 自动配对并清理 URL；断开连接后 `/api` 回到云端；杀掉运行器 6 s 内回退云端并弹横幅、请求仍成功；重启运行器后旧令牌 401 → 清令牌、提示重新配对；运行器窗口「网页连接状态」实时显示 `已连接 · 1 个标签页在线 · 最近心跳 1.0 s 前`；本地版页面（127.0.0.1）显示「本地版 · 本机计算」且不路由、抽屉给出本地版提示（`runner_ui_local` 检查 8/8 项：抽屉渲染 / 系统标签 / 下载按钮 / 手动配对 / 页脚链接 / 亮暗主题）；
- **链接失效修复回归**（2026-12-19，tunnelmole 旧域名返回 404 `No matching tunnelmole domain` 之后）：① `config.txt` 写入旧死链 `vyu5vs-…` 启动运行器 → 自动探测 404 并切到新默认地址 `ksmrkz-…`（`config.txt` 与 `/runner/status.webUrl` 同步更新，日志「原网页地址已失效（…）→ 已自动切换到最新默认地址：…」）；② 用默认地址也是死链的测试 exe 启动 → 状态行红色 `● 链接不可用：HTTP 404（隧道域名已失效）…`，点「仅打开网页」→ 弹窗「本机计算服务正常（http://127.0.0.1:8760/，1 ms），是否改用本地版页面打开？」→ 点「是」打开本地版页面（状态行变绿色 `● 链接正常（本地服务）· 1 ms`，日志「打开网页：http://127.0.0.1:8760/（本地版页面，本身就在本机计算）」）；③ 生产 exe 点「连接 ParallelIK 并打开网页」→ 探测通过（1449 ms）→ Edge 打开新公网地址并自动配对，`/runner/status` 显示 `pagesOnline=1`、`lastPageUrl=https://ksmrkz-…/`；④ 无头 Edge 对公网新地址 `pub_smoke.mjs` **10/10 PASS**（页面 200、标题、`__PARIK_COMPUTE__` 注入、公网源判定、`计算电脑待配对` chip、隧道 `/api/health` 746 ms、最新 app.js 含肘部构型逻辑、3D 画布、控制台零报错）；
- **源码与构建**：`runner/ComputeRunner.cs`（C# 5 WinForms，单文件；用 Windows 自带 `csc.exe` 编译）、`runner/build.bat`（编译 + `pack.ps1` 打包 zip 到 `dist/` 与 `outputs/`）、`runner/app.manifest`（PerMonitorV2 DPI）、`runner/runner.ico`。与上一版浏览器扩展并存时以桌面运行器路由优先。

### 本地算力加速插件（浏览器扩展，`extension/`，旧版 · 仍可用）

公网隧道把每个 `/api/*` 请求绕经中继转发，实测浏览器内单次 `/api/health` 往返 **0.55–0.95 s**（随隧道波动；PowerShell 新建 TLS 连接测算 1.8–3.0 s），本机 `127.0.0.1:8760` 仅 **1–8 ms**。`extension/` 提供 Edge / Chrome 通用 Manifest V3 扩展 **ParallelIK 本地算力加速器 v1.0.0**：让公网页面调用**本机**后端算力，IK 拖动 / 建模 / 动力学从「每次请求 ~2 s 卡顿」变为本机毫秒级实时响应。

- **原理**：`content/inject.js`（`world:"MAIN"`，`document_start`）在页面脚本前接管 `window.fetch`，把同源 `/api/*` 请求经 `postMessage` → `content/bridge.js`（ISOLATED world）→ `chrome.runtime.sendMessage` → `background.js`（Service Worker）转发到 `http://127.0.0.1:8760`；manifest `host_permissions` 已授权 `http://127.0.0.1/*` 与 `*.tunnelmole.net/*`，因此**不受混合内容 / 私有网络访问（PNA）/ CORS 限制，后端零改动**；静态页面仍从公网加载，`/files/`、`/static/` 不拦截；
- **健壮性**：`AbortSignal` 透传（拖动 IK 取消在途请求会 `parik:abort` 同步中止本机转发，不堆积过期算力）；启动先探测 `/api/health`（校验 `name=="ParallelIK Studio"`）再决定路由；本机网络失败自动回退原生 `fetch` 走云端并计数；每 15 s 复检：本机离线→页面底部横幅「立即启用本地加速」、本机中断→「已回退云端」提示并保留手动刷新；请求体 >24 MB（超大 STEP base64）直通远端；
- **配置与会话**：扩展开关 / 本机地址（默认 `http://127.0.0.1:8760`）存 `chrome.storage.local`；切换开关或地址后向所有标签页广播 `configChanged`，页面提示并自动 `location.reload()` 重建会话（会话保存在后端内存）；工具栏徽标 `L`（本地在线，绿）/ `C`（云端，灰）/ `–`（关闭）；启动成功时页面顶部 toast 提示本机延迟；弹层 `popup/` 显示在线状态、探测延迟、已转发 / 本地平均耗时 / 最近一次 / 回退次数、开关、地址与用法；
- **安装**：导入页「本地算力加速插件」卡片直接下载 `/files/ParallelIK-LocalAccelerator-v1.0.0.zip`（源文件在 `extension/`，打包在 `dist/` 与 `outputs/`），解压后 `edge://extensions` 开「开发人员模式」→「加载解压缩的扩展」选择 `ParallelIK-LocalAccelerator` 文件夹；或双击 `extension\安装助手.bat`；本机后端用 `run_server.bat` / `extension\启动本地后端.bat` 启动。详见 `extension/README.md`；
- **调试句柄**：公网页面 `window.__PARIK_LOCAL__`（`enabled/online/localBase/latencyMs/bridgeReady/stats/refresh()/setEnabled()/setLocalBase()/rawFetch()`）；
- **实测（Playwright 持久化 Edge + 扩展，公网 tunnelmole 页面）**：页面启动的 `/api/*` 远端请求 0 次（全部命中本机），五杆样例建模 + IK 拖动全流程正常；本机代理单次 `/api/health` 中位 ≈ 5–8 ms vs 原生公网直连 ≈ 560–670 ms（**66–137×**）；IK 增量求解 20 次中位 ≈ 23 ms / P90 ≈ 27 ms；弹层、开关、地址切换（含错端口离线回退）与恢复均通过，控制台零报错。

### 实时更新机制

本机运行 `scripts/cloud_sync_watch.ps1` 持续监听 `par_ik/`、`web/`、`samples/`、`requirements.txt`、`README.md` 的改动；文件稳定约 2 秒后自动打包并通过同步接口推送到云端，云端自动覆盖源码、必要时安装依赖并重启 8760 服务。当前已在后台启动监听，并写入当前用户登录项 `HKCU\...\Run\ParallelIKCloudSync`，下次登录自动恢复监听。

手动立即推送一次（不等待监听）：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File D:\ParallelIKStudio\scripts\cloud_sync_watch.ps1 -Once
```

配置文件在 `.publish\cloud_sync.json`（包含云端地址与部署 token，不要公开）；同步日志在 `.publish\cloud_sync.log`。公共接口 `/__parik_deploy__` 需要 `X-Deploy-Token`，无 token 返回 403；`/api/open` 的本地 `path` 参数仅允许项目 `samples/`、`outputs/`、`outputs/uploads/` 目录内文件。

### 稳定性说明

- 当前是**免费公网隧道（Tunnelmole，本机 8760 转发）环境**：免费隧道既不能固定子域名，客户端又内置「免费模式不重连」（见 §9 的上游原因），所以地址会变是常态（`0kdvby…` → `l8bwxi…` → `rrocyc…` → `vyu5vs…` → `ksmrkz…` → `iiufce…` → `hojjfe…` → `utu1xu…` → `ebtrfl…` → `7axuml…` → `ofppz6…` → `trh2co…` → `9bci2l…` → 当前 `bwehox…`）。**现已由四层机制兜底**：`keepalive.mjs` 2 s 级自动重连 → 看门狗 v2.1（5 s 巡检，进程/健康双判，热更新运行器 config）→ 运行器热更新 `webUrl`（不重启、不丢配对）→ 旧页面自动跟随新地址（云端模式自动跳、本机算力模式横幅一键跟随）；用户侧固定入口：项目根目录 `打开ParallelIK公网页面.bat`、运行器「连接 ParallelIK 并打开网页」按钮、本地版 `http://127.0.0.1:8760/`；
- **为什么 2026-12-19 之前总白屏**：① 早先隧道用 PATH 里的 sandbox_runtime `node.exe` 启动，会话回收时被清理；② 换成独立 node 后，tunnelmole 免费模式本身不重连 —— websocket 被服务端断开（`ws_close 1006` / 重连 `502`）后进程静默退出且子域名被回收；③ 旧浏览器标签停在旧地址，没人通知它新地址（现在由第 4 层解决）；
- 如果之后有了自己的云服务器（阿里云/腾讯云轻量等）或自有域名，可以把 `par_ik` 部署为常驻服务并用固定域名 + HTTPS，彻底消除临时隧道的域名变化问题。

## 10. 自检 · 压测 · 多人部署（开源准备）

面向开源与多人使用，已完成一轮全功能自查（2026-12-19），完整内容见：

- **自测功能清单（116 项）**：`docs/selfcheck/feature_checklist.md`
- **自查与压测报告（问题清单 + 前后对比 + 回归矩阵）**：`docs/selfcheck/selfcheck_report.md`
- **HTTP 压测原始数据**：`docs/selfcheck/stress_result.json`
- **多人部署指引**：`docs/DEPLOY_MULTIUSER.md`
- **安全说明**：`SECURITY.md` ｜ **忽略规则**：`.gitignore`（含 `.publish/`、`.venv/`、`outputs/`、日志等，`.publish/cloud_sync.json` 含部署令牌切勿提交）

### 10.1 后端多人加固（`par_ik/server.py` · `par_ik/session.py`）

| 环境变量 | 默认 | 作用 |
|---|---|---|
| `PARIK_MAX_SESSIONS` | `16` | 会话上限，超出按 LRU 淘汰 |
| `PARIK_SESSION_TTL_S` | `21600` | 会话空闲超时（秒） |
| `PARIK_CORS_ORIGIN` | `*` | CORS 允许来源（生产建议改为具体站点） |
| `PARIK_TRACE` | 未设置 | 设为 `1` 向 stderr 逐请求打印 `[trace 时:分:秒] METHOD path -> status xx.x ms` |

- 每会话独立 `RLock`（`_session_scope`）：会话 A 慢请求不阻塞会话 B；同会话请求按序排队。
- 所有响应带 `X-Parik-Elapsed-Ms`（服务端处理耗时，毫秒）并通过 `Access-Control-Expose-Headers` 暴露；`PARIK_TRACE=1` 可看逐请求日志。
- 畸形入参统一 400（JSON 解析错、类型错、越界下标、除零、`/api/physics` 的 `bodies/links/config/physics` 非 dict/list 等）；上传文件名加 `{ts}_{uuid8}_` 前缀防同名覆盖。
- 单测：`tests.test_core tests.test_server tests.test_multiuser tests.test_elbow_modes` → **68 tests OK (skipped=5)**，约 13–15 s（10.3.1 优化后由 ~19 s 缩短）。

### 10.2 压测结果（`stress_http.py`，最终代码）

| 组 | 场景 | 结果 |
|---|---|---|
| A | 3-RRS 单会话 40 步 3° 增量 IK | 0 失败，avg 35.68 / p50 34.76 / p95 51.28 / max 56.62 ms |
| G | 五杆 2-DOF 单会话 20 步 | 0 失败，avg 27.53 / p50 25.27 / p95 60.87 ms |
| B | 8 会话 × 15 步 = 120 请求并发 | wall 3663.5 ms，32.76 req/s，avg 237 / p95 339 ms，0 error（单进程 GIL，吞吐≈单会话） |
| C | 同会话 20 并发 | 20/20 HTTP 200 且 ik ok，事后状态正常 |
| D | 23 个畸形入参 | 22×400 + 1×404，0×5xx |
| E | 6 路同名并发上传 | 6 个唯一文件名 |
| F | 连开 22 会话 | health.sessions=16（LRU 生效） |

### 10.3 运动学操作流畅度优化（IK 拖动 / 点动 / 空闲刷新）

针对「拖动 IK 滑块卡顿、不跟手」做了从渲染 → 请求 → 求解 → 锁四层的定位与修复（细节与前后数据见自查报告第 3、6 节）：

- **按需渲染**：3D 渲染循环改为脏标记（`_dirty` / `requestRender()` + `installViewerDirtyHooks` 包装 26 个变更方法），静止零渲染（`diag_idle` 静止 4 s draw=0），相机 `controls.change` 也置脏。
- **LM 收敛平台快速退出**（`par_ik/kinematics.py` `LM_STALL_*`）：3-RRS 交互步 20° 由 ~61→12.9 ms；五杆 `converged` 仍精修不误判。
- **IK 拖动分片**：单次 `/api/solve_ik` 最多 3°（转动）/ 6 mm（移动），余量留在 `pending` 由 `finally` 自动续发；显式（「求解」按钮 / 数值输入）不分片。3-RRS 无头实测 53 个分片请求、0 失败、avg 102 / p50 90.5 / p95 220 / max 318 ms；五杆 p95 83.9 ms。
- **构型补枚举 fast 模式 + 节流退避**：`refresh_ik_branches(fast=True)` 缓存 + `_ik_branch_full_done`（首次强制完整预算），自动补枚举 ≥900 ms 间隔、失败退避 2.5 s；fast 13–24 ms（原 850–2500 ms）。
- **`/api/analyze` 瘦身**：移除空闲分析里的随机种子勘探（185 ms → ~5 ms in-process）；指针按住滑块期间（`holding`）不发起 analyze；显式点动不再附带 0.25 s 勘探（0.5° 点动 693 ms → 9–18 ms in-process）；非显式拖动清除残留 `flushFull`，避免误入显式慢路径。

#### 10.3.1 第二轮：滑块拖动热路径深度剖析与优化（2026-12-19）

**剖析结论（改前基线）**：交互步 3-RRS 3° 请求 `solve_ik_dof` p50 19.6 ms；拆开看，`Model.solve_ik`(LM) ~10.7 ms、`_ik_branch_update_after_solve` 4.28、`_ik_polish_root` 3.65、`_finalize_ik_result` 3.27、`_constraint_check_payload` 3.23（`constraint_rank_snapshot` 3.20）、`_aligned_dof_controls` 1.26 ms。1.3° 微步 p50 11.76 ms 中，`_ik_polish_root` 被调用 30 次、**每次恒跑满 7 次迭代且 conv=0/30（avg 6.17 ms）**——残差早已到达浮点地板，迭代纯属空转。另外整片 N 个子步（交互模式 2°/步，3° 片 = 2 子步）每步都要付一次构型登记 + 秩检测 + `last_ik` 摘要的固定开销。客户端侧实测（无头 Edge + RTX 4050 ANGLE D3D11 GPU）rAF P50 4.2 ms、长任务 0、JS 采样仅 ~1%，**瓶颈在服务端热路径而非渲染/前端**。

**后端优化（`par_ik/kinematics.py`、`par_ik/session.py`、`par_ik/screw.py`）**：

| 优化 | 内容 | 收益 |
|---|---|---|
| 交互收敛阈值 | 新增 `INTERACTIVE_MERIT = 45.0`，替换 `_solve_constrained` 里硬编码的 `merit <= 20.0` 提前收工阈值（仅 `interactive=True` 生效；约 0.036 mm / 0.013° 量级） | 交互子步 2~3 次迭代即可收工，不再空转到停滞判据 |
| 旋转残差雅可比闭式化 | 新增 `_rot_residual_jac_matrix(R)`：`L = 0.5·(tr(R)·I − R)`（与原 3 列 `np.column_stack([...])` 数值逐元素相等，diff=0.0），替换 `_closure_residual_and_jac` / `_target_residual_and_jac` 的列拼装 | 每步少一次 3 列临时构造与多次数组切片 |
| 雅可比/螺旋分析复用 | `driver_jacobian(q, ids, poses, Jb, Jc)` 支持复用已算好的正解/雅可比；`limb_screw_analysis(..., light=True)` 跳过 `describe_wrench` 文本与名称列表；`constraint_rank_snapshot` 用 `light=True` + **单次 SVD 同时取秩**（原来 `_rank` 后又 svd 两次） | 秩检测 3.20 → ~2.0 ms |
| 根精修快速尝试 + 回退 | `_ik_polish_root(q, target_T, respect_limits, max_iter=IK_POLISH_FULL_ITERS)`：热路径传 `IK_POLISH_FAST_ITERS = 3`，3 次内若 status ok/ok_limit 但残差未达 `IK_POLISH_FAST_TOL=(2e-7, 2e-6, 2e-5, 6e-5)` 才回退完整 30 次；`_ik_branch_update_after_solve(..., hot=interactive)` / `_ik_elbow_update_after_solve(..., hot=...)` 透传 | 「7 次空转」→ 3 次以内，1.3° 微步 p50 11.76 → 7.4~8.0 ms |
| 轻量中间子步 `finalize=False` | `Session.solve_ik(..., finalize=False)` 只推进 `q / target_T / target_desc`（供下一子步热启动），**整片 N 个子步只在最后一个子步**做构型登记 / 秩检测 / `last_ik` 摘要；`solve_ik_dof` 的 `advance(scale, depth, finalize)` 二分时首半步轻量、末半步继承外层 `finalize`；若提前停在轻量步上（触限等）再按 `finalize=True` 补一次收尾 | 每片少付 (N−1)×~3.3 ms 固定开销 |
| **锁定构型守卫**（修复回归暴露的问题） | `branch_lock_active = (ik_branch_mode == "lock" and ik_branch_locked is not None)` 时禁用轻量中间子步（每子步都走完整路径；二分两个半步都 finalize） | 否则中间子步会悄悄越过锁定支路边界，最后一步才拦下 → 五杆 `branch_blocked` 时 q 相对上次有效位形漂移 0.0137 rad，`ik_branch_ui` 2 项 FAIL；修复后 40/40 |
| 二分深度上限 | 保持固定 4 级（实测交互模式降到 2~3 级会让五杆近奇异 0.8° 步的细分收敛失败，`test_adaptive_substep_on_ill_conditioned_fivebar` 挂）；「自适应步长记忆 hint」试验反而更差（掉到下限 0.0625，24 叶子 ~125 ms），已回退 | 不牺牲病态位形收敛 |

**前端优化（`web/app.js`）**：

- `sendIkDrag` 自适应 boost 分片：慢拖仍是 3°/6 mm 的 `IK_DRAG_CHUNK_*`；当 `pending[i]` 超过单片上限 1.5 倍时，`boost = clamp(max(ratio), 1, 2)` 把单片 cap 临时放大到最多 6°/12 mm（`cap = cap0 * boost`），快速甩动时单次请求消化更多角度、不积压几十片；
- `_stepSmooth` 平滑时间常数 `0.030 → 0.024 s`（`alpha = 1 − exp(−dt/τ)`，更跟手）；
- 录制路点徽标即时刷新：`pushAnimPathSample` 在 100 ms 节流窗口内新增 `updateAnimRecBadge()`（只改 `textContent`），修复服务端变快后徽标路点数落后实际采集数 1~2 点的旧问题（`anim_record` 由 36/37 → 37/37）。

**实测对比（改后）**：

| 口径 | 指标 | 改前 | 改后 |
|---|---|---|---|
| 进程内 `solve_ik_dof`+`kinematics_envelope`（`bench_opt3.py`） | 3-RRS 1.3° 微步 | p50 11.76 ms | **p50 7.59 ms**（p95 11.76 / max 11.95） |
| 同上 | 3-RRS 3.0° 片 | p50 19.6 ms | **p50 10.82 ms**（p95 15.19） |
| 同上 | 五杆 1.5° / 3.0° | 1.5° p50 41.10 / max 157.79；3.0° p50 31.55 / max 147.51 | 1.5° **p50 9.75** / p95 145.84；3.0° **p50 8.76** / p95 293.92（近奇异区 16 叶子级联仍在，旧基线已有） |
| HTTP keep-alive（`prof_drag_http.py`，与浏览器 fetch 同路径） | 3-RRS 3° 片 RTT | p50 19.64 / p95 25.41 / max 28.52 ms | **p50 12.16 / p95 15.19 / max 15.43 ms**（srv p50 11.60；往返开销 0.5 ms） |
| 同上 | 五杆 24 次 | p50 10.51 / max 102.49 ms | **p50 7.63 / p95 11.94 / max 59.20 ms** |
| 无头 Edge + RTX 4050 GPU `perf_smooth.mjs`（`PARIK_GL=gpu`）fast-drag | 分片数 / RTT p50 / p95 / max | 35 / 53.8 / 137.8 / 189 ms | **56 / 12.2 / 22.8 / 29 ms** |
| 同上 | 请求完成间隔 gap p50 / p95 / max | 59.7 / 140.2 / 190.9 ms | **31.6 / 39.9 / 46.5 ms**（已贴到脚本注入步距） |
| 同上 slow-drag | RTT p50 / p95 / max | 46.8 / 93.4 / 118 ms | **11.4 / 13.6 / 13.7 ms** |
| 拖动末位姿精度（fast-drag，锁定/自动构型不变） | pos_err / rot_err | 0.0121 mm / 0.0013° | **0.0077 mm / 0.00084°**（status ok，精度未降反升） |
| 渲染帧率 | rAF P50 / >25ms 帧 / 长任务 | 4.2 ms / 0 / 0 | 4.2 ms / 0 / 0（`perf_smooth_opt2-gpu.json`） |
| 单测 4 模块 | 68 tests | 约 19 s | **13~15 s OK (skipped=5)** |

> 说明：本地 8760「浏览器拖动 → fetch → 后端 → 渲染」全链路的 RTT p50 已压到 **~12 ms**（60 Hz 帧预算 16.7 ms 以内）；公网隧道页面配桌面运行器（本机算力直连）同样走本机后端，拖动响应与本地版一致。

### 10.4 浏览器回归（无头 Edge + SwiftShader，本地 8760）

| 回归脚本 | 结果 |
|---|---|
| `phys_usd_custom`（物理/USD/复用开关/自定义） | 41/41 PASS |
| `dyn_tabs`（逆动力学/六维力） | 20/20 |
| `anim_record`（动画双模式 + 录制 + 多项式速度） | 37/37（10.3.1 后首跑 36/37：服务端变快后录制徽标 100 ms 节流暴露「徽标路点数落后 1~2 点」——已改为路点徽标即时刷新，复跑 37/37） |
| `step_face_ready`（STEP 配置 + 选面过滤） | 31/31 |
| `ready_add_joint`（ready 添加运动副 + 选面解析） | 28/28（含 1 条预期 400） |
| `ik_branch_ui`（肘部装配构型 · 五杆/四杆 2 槽契约） | 40/40（10.3.1 中暴露并修复「锁定构型下轻量中间子步越过支路边界」后复跑 40/40） |
| `ik_elbow_ui`（3-RRS 肘部 8 种装配模式：7 超限位卡 → 点击放宽限位切换 → 锁定拖动保持 → 切回 → 亮/暗主题） | 40/40 |
| `perf_elbow_drag`（3-RRS IK 拖动性能回归） | 55 个分片请求 0 失败；client p50 85.6 / p95 224 ms，与 10.3 基线（p50 90.5 / p95 220 ms）持平；拖动后自动重算 8 模式 1 次（143 ms 含完整往返） |
| `mouse_nav`（5 预设 + 自定义键位） | 82/82 |
| `perf_ik_drag`（IK 拖动性能） | 3-RRS 53 请求 0 失败；五杆 14 请求 0 失败 |
| `perf_smooth`（无头 Edge + RTX 4050 ANGLE D3D11 GPU，3-RRS 滑块 fast/slow/very-slow 三场景；10.3.1 新基线 `perf_smooth_opt2-gpu.json`） | fast-drag 56 请求 0 失败，rttP50 12.2 / p95 22.8 / max 29 ms（基线 53.8 / 137.8 / 189），gapP50 31.6 / max 46.5 ms，rAF P50 4.2 ms、0 丢帧、0 长任务；slow-drag rttP50 11.4 ms |
| `pub_smoke`（新公网 tunnelmole 地址：页面 200 / `__PARIK_COMPUTE__` / 公网源判定 / 隧道 `/api/health` 420 ms / app.js 含肘部构型 / 3D 画布 / 零报错） | 10/10 PASS |

> 无头 SwiftShader 渲染会占满多核 CPU 使服务端耗时膨胀 3–5 倍，上表为最不利环境的相对对比；真实 GPU 下更快（`perf_smooth` 一行即 GPU 口径）。

### 10.5 开源前遗留事项（需维护者决定）

1. `LICENSE` 尚未添加（需选 MIT / Apache-2.0 等）。
2. 仓库尚未 `git init`；`.publish/`（含部署令牌）、`outputs/`、`.venv/` 已列入 `.gitignore`。
3. `outputs/uploads/` 无自动清理策略（建议部署层 cron 清理 7 天前文件）。
4. 默认无鉴权：公网部署请置于带认证与限流的反向代理之后（见 `SECURITY.md`、`docs/DEPLOY_MULTIUSER.md`）。

## 11. 本地软件管理与双周发布生态（v2.1.0 · 2026-12-19）

> 目标：像成熟开源桌面软件一样**可持续分发** —— 每 **14 天**发一个稳定版，一条命令走完「测试 → 编译 → 打包 → SHA-256 → 更新清单 → 下次发布日期」，用户端在桌面软件里「检查更新 → 下载并安装（SHA-256 校验）→ 切换并重启」，并可在本地版本库**切换 / 回滚**旧版本。
> 完整操作手册见 **`docs/RELEASE_GUIDE.md`**；本节为摘要与实测记录。

### 11.1 仓库新增的发布设施

| 路径 | 作用 |
|---|---|
| `VERSION` | 版本号源真值（当前 `2.2.0`） |
| `CHANGELOG.md` | 顶部 `## [Unreleased]` 草稿段 + 历史版本段；发布时脚本自动折叠为 `## [x.y.z] - 日期` 并重开空草稿 |
| `scripts/release.ps1` | 一键发布 / `-Status` / `-List` / `-Verify` / `-DryRun` / `-Force`（见 §11.2） |
| `releases/manifest.json` | 完整发布清单：`schema/name/cadence_days=14/latest/updated_at/next_release_date/releases[]`（每条含 `version/date/title/file/url/size/sha256/notes`） |
| `releases/latest.json` | 轻量更新源（`latest` + `release` 最新条目 + 历史摘要），适合挂到静态托管/对象存储 |
| `releases/v2.0.0/`、`releases/v2.1.0/`、`releases/v2.1.1/` | 每版目录：`ParallelIK-Studio-v<ver>-win-x64.zip` + `release-notes.md` + `sha256.txt`（v2.0.0 = 47173 B 历史种子；v2.1.0 = 56239 B，SHA-256 `6a73c841…`；v2.1.1 = 56687 B，SHA-256 `238ea645bf2a0868541abb203a8e9e2b204f0b43250905d5c62f7497522502a8`） |
| `runner/使用说明模板.txt` | 打包进 zip 的 `使用说明.txt` 模板（`{{VERSION}}` / `{{DATE}}` 占位 + 版本管理/更新/config 键说明） |
| `runner/pack_studio.ps1`、`runner/build_studio.bat` | 改为读取 `VERSION` 与模板；csc 增加 `System.IO.Compression.dll` / `System.IO.Compression.FileSystem.dll` 引用；正式发版统一走 `release.ps1` |

### 11.2 发布命令速查

```powershell
cd D:\ParallelIK
pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\release.ps1 -Status    # 当前/最新/下次倒计时(剩 N 天)/Unreleased 草稿/运行中程序/已装版本库
pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\release.ps1 -DryRun    # 只打印计划（目标版本、日期、下次日期、步骤），不写文件
pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\release.ps1 -Bump minor   # ★ 双周常规发布（-Bump patch 修复版 / major 不兼容版）
pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\release.ps1 -List      # 版本列表
pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\release.ps1 -Verify    # 全量校验：zip 存在 / 大小 / SHA-256 / sha256.txt / notes / latest 一致性
pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\release.ps1 -Version 2.1.0 -Force -SkipTests   # 重发同版本（保留既有 notes）
```

发布流程 6 步：① unittest（`tests.test_elbow_modes tests.test_multiuser tests.test_server tests.test_core`，**Ran 68 tests OK (skipped=5)**，14–21 s）→ ② 正则替换 `StudioApp.cs` 的 `AppConfig.Version` 并 `csc` 编译（失败自动恢复源码）→ ③ 模板生成 `使用说明.txt` + 打 zip → ④ 写 `release-notes.md` / `sha256.txt` → ⑤ 更新 `manifest.json` / `latest.json` / `CHANGELOG.md` / `VERSION`（`next_release_date = 发布日期 + cadence_days`，v2.1.0 发布日 2026-12-19 → 下次 **2027-01-02**）→ ⑥ 同步 `dist\`、`outputs\`，尝试覆盖根目录 exe（被运行中实例占用则跳过并提示）。发布耗时约 20–27 s；`-Verify` 实测 v2.1.0 / v2.0.0 两版本全 OK。

### 11.3 桌面端「版本与更新（本地软件管理）」卡片（v2.1.0）

- **UI**：主面板在「公网分享」与「运行日志」之间新增卡片（窗体高度 840→936）：状态行 + 信息行（`发布节奏：每 14 天 · 最新发布 日期 · 下次计划 日期（剩 N 天）· 版本库已安装：…`）+ 最新说明摘要；按钮 **`检查更新`** / **`下载并安装更新`**（已装则变 **`切换到 vY`**）/ **`切换并重启`** / **`打开版本库`** + `版本库` 下拉框。
- **`ReleaseManager`**（`runner/StudioApp.cs`，C# 5）：semver 比较 / 解析 `manifest.json` 或 `latest.json` / 更新源 = `config.txt` 的 `releaseDir`（显式设置即以它为准）→ `feedUrl`（HTTP GET）→ 自动探测 `<studioDir>\releases` 或 exe 上 4 级的 `releases` 或 `%LOCALAPPDATA%\ParallelIK\releases` / `Install()` 先校验 `size` 再校验 `SHA-256`，全过才 `ZipFile.ExtractToDirectory` 到版本库 `%LOCALAPPDATA%\ParallelIK\versions\v<ver>\`（含 `使用说明.txt`、`installed.json`），失败不落盘 / 拒绝不高于当前版本 / 目标被占用时清晰报错 / `ListInstalled()` / `NotesSummary()` / `ScheduleLaunch(exe, "--open", 3)`。
- **自动检查**：`OnShown` 检查一次；`OnTick` 每 **30 分钟**轮询 + 跨天刷新倒计时。发现新版本写日志（`检查更新：发现新版本 v…` / `已是最新版本 v…`）。
- **切换并重启**：安装完成弹框（是/否）→ 确认框（确定/取消）→ `ScheduleLaunch` 用 `ProcUtil.StartHidden`（原生 `CreateProcess(bInheritHandles=false)`）拉起隐藏 `cmd` 延迟 3 s `start "" "<版本库 exe>" --open` → 当前实例 `ExitApp()` 正常退出（关隧道、停自启后端）→ 新版本以 `--open` 启动、复用本机后端 8760、重新绑定桥接 8762、重连公网隧道。
- **回滚**：下拉框选任意已安装版本 → `切换并重启`。
- **新增 `config.txt` 键**（`AppConfig` 每 0.5 s 热加载因此热生效）：`releaseDir=` / `feedUrl=` / `versionsDir=`（默认 `%LOCALAPPDATA%\ParallelIK\versions`）。默认零配置即可读本地 `releases\`；公开分发时把 `releases\` 上传静态托管并设 `feedUrl=https://…/latest.json`。

### 11.4 两处关键缺陷（实测发现并已修复）

1. **多显示器 / 高 DPI 缩放裁切**：旧构造用 `AutoScaleMode.Font + AutoScaleDimensions(96,96) + StartPosition.CenterScreen`，窗口落到 150% 缩放副屏 DISPLAY1（1707×960@144DPI）时被 WinForms 按字体缩成 2/3（520×624）且控件裁剪；另 `MaximumSize=W,H` 把外框压成客户区 780×936 导致底部提示行被裁。**修复**：`AutoScaleMode.None`（固定像素布局）、`FormBorderStyle=FixedSingle`、`Font=YaHei 9F`、`ClientSize=new Size(W,H)`、`MinimumSize=MaximumSize=Size`、`StartPosition=Manual` 手动在主屏工作区居中（异常回退 CenterScreen）。实测外框 786×965 位于主屏 (567,33)，底部提示行完整。
2. **「切换并重启」幽灵端口 8762（关键）**：`ScheduleLaunch` 最初用 `.NET Process.Start(cmd.exe, UseShellExecute=false)`（`bInheritHandles=TRUE`）→ 子进程继承旧实例 8762 监听 socket，旧实例退出后端口仍 `LISTEN` 而属主 PID 已死，新实例日志反复 `桥接服务启动失败（端口 8762）`。**修复**：改用 `ProcUtil.StartHidden`（`bInheritHandles=false`，与后端/keepalive 同款）。复测日志 `桥接与配对服务已启动：http://127.0.0.1:8762`，`Get-NetTCPConnection -LocalPort 8762` 属主 = 新实例 PID。

### 11.5 测试与端到端验证

- **`ReleaseManager` 程序化自测 67/67 PASS**（`%TEMP%\parik_tools\reltest\RelTest.cs`，与 `StudioApp.cs` 同编译、`/main:ParallelIKStudioApp.RelTestMain`）：`compare` 10/10（semver 比较、规范化、`NotesSummary`）· `local` 32/32（manifest / latest.json-only / 安装解压内容一致 / `installed.json` / `ListInstalled` / 旧版本拒绝安装 / 显式空或缺失发布目录报错）· `errors` 13/13（SHA-256 不符中止且不落盘 / 大小不符 / 包缺失 / 损坏 JSON / 空目录 / 不存在目录 / feedUrl 不可达）· `remote` 12/12（`.venv` python `-m http.server 8799` 作 HTTP 更新源：Check → 下载 + SHA 校验 + 安装 → 404 回退报错）。
- **unittest**：每次 `release.ps1` 实跑 `Ran 68 tests … OK (skipped=5)`。
- **真机 UI 端到端**（合成更新源 v9.9.9 + 临时 `releaseDir`/`versionsDir`）：`检查更新` → 面板「发现新版本 v9.9.9（当前 v2.1.0）」→ `下载并安装更新` → 版本库出现 `ParallelIK-Studio.exe` + `使用说明.txt` + `installed.json`、按钮变「切换到 v9.9.9」→ 弹框「是」→ 确认框「确定」→ 旧进程退出、新实例从 `uiversions\v9.9.9\ParallelIK-Studio.exe --open` 启动 → 8762 正常绑定、后端复用、隧道重连成功。测试后已清理临时版本库与 config 临时键。
- **当前状态**：根目录 `ParallelIK-Studio.exe` **v2.1.1** 运行中（PID 35256，19:25 启动），`releases\manifest.json` latest=2.1.1 / 下次 2027-01-02，公网地址见 `.publish\public_url.txt`（19:25 重连后为 `（旧版公网隧道地址，v2.2.0 起已移除）`）。
- **待维护者拍板**（见 §10.5 与 `docs/RELEASE_GUIDE.md` §9）：`LICENSE` 选型；仓库 `git init`；是否接 GitHub Releases 自动上传 / 公网静态更新源；双周节奏是否固定周六（当前为「发布日期 + 14 天」顺延，每逢周六发即恒为周六）。

### 11.6 v2.1.1 稳定性修复：STEP 点「生成 USD」反复报「会话不存在或已过期」（2026-12-19）

- **现象**：上传 `v1.stp`（7 组件，读取 3–6 s）→ 配置 Link / 运动副 → 点「生成 USD 并进入建模计算 →」反复弹 `生成失败：会话不存在或已过期，请重新导入模型`，重新导入后过一会儿又复现。
- **根因链（三处叠加）**：
  1. **Windows `SO_REUSEADDR` 允许同端口双绑定**：`StudioHTTPServer` 默认 `allow_reuse_address=True`，两个 `par_ik.cli serve --port 8760` 可同时 LISTEN 同一端口（8771 临时端口实测复现），请求随机落到其中一个 → 落到新进程（内存 `SESSIONS` 为空）就报「会话不存在或已过期」。
  2. **桌面端健康探针误判离线**：旧 `Backend.CheckHealth()` 只做 1.5 s 单次探测，而 STEP 大文件上传期间 `/api/health` 实测被拖到 1.5–6.4 s → `OnTick` 误判「本机计算服务离线，自动重启」→ `EnsureRunningCore` 不检查 8760 是否已被监听就再起一个 python 后端（`studio.log` 18:20–19:13 多次误报为证）。
  3. **网页端没有会话恢复路径**：STEP 配置全在前端 `state.step.cfg`，但旧 session_id 失效后只能整页重来。
- **修复（三处）**：
  - `par_ik/server.py`：`StudioHTTPServer` 在 Windows 设 `SO_EXCLUSIVEADDRUSE=1` 独占端口（`allow_reuse_address=(os.name!='nt')`、`request_queue_size=64`、`daemon_threads=True`）；`serve()` 启动前用 `_existing_backend_running()` 探 `http://127.0.0.1:<port>/api/health`，已运行则打印「检测到端口 … 上已有 ParallelIK 后端在运行，本进程退出（避免双实例导致会话丢失）」退出 0，绑定 `OSError` 同样清晰提示；`_get_session` 文案加「（本机计算服务可能刚重启）」。
  - `runner/StudioApp.cs`：`CheckHealth()` 改两段式（`ProbeHealth(1500)` 失败 → `ProbeHealth(15000)` 长超时复探）；`EnsureRunningCore` 先 `PortListening(8760)`，端口被监听时记「等待其恢复响应，不重复启动后端」并 20×300 ms 轮询等待。
  - `web/app.js`：新增 `state.lastStepFile`（仅内存，上传成功保存、选样例清空）；`onStepBuild()` 捕获 `/会话不存在|已过期/` 时提示「检测到本机会话已失效…正在自动重新导入 STEP 并恢复 Link / 运动副配置后重试生成」→ `fileToBase64` 重新 `/api/upload` → `handleEnvelope`（清旧定时器）→ `builderFromConfig(savedCfg)` 回填 + 绑定新会话 → 用 `savedCfg` 重试 `/api/step/build` → 成功提示「USD 已生成（已自动恢复会话并保留原 Link / 运动副配置）。」
- **验证证据**：
  - 单测：`tests.test_elbow_modes test_multiuser test_server test_core` → `Ran 68 tests OK (skipped=5)`；`release.ps1 -Bump patch` 实跑通过并生成 v2.1.1；`-Verify` 三版全 OK。
  - 单实例守卫：在 8760 已有 v2.1.1 后端时再启一个 `serve --port 8760` → 第二实例立即打印守卫文案并退出 0，`Get-NetTCPConnection 8760` 仍只有一个属主（38760）。
  - 端到端自动恢复（headless Edge + CDP，`%TEMP%\parik_tools\repro_recover_211.mjs`）：上传 v1.stp → 应用 6 条建议 → 选 base/ee → 勾驱动 → 强杀后端（Studio 17.6 s 内自动重启新后端，`sessions=0`）→ 点生成 USD：`400 /api/step/build`（旧 sid `41af80fb0c`）→ 自动 `200 /api/upload`（7.2 s，新 sid `a4b751f1ab`）→ `200 /api/step/build`（984 ms）→ `stage=ready`、98 个特征面、提示文案正确、console/page error = 0；截图 `%TEMP%\parik_tools\repro3_recovered.png`（已进入第三步运动学建模与计算）。
  - 正常路径回归（`repro_step_build2.mjs`）：不杀后端时仍为单次 `/api/upload`（5.8 s）→ `/api/step/build`（327 ms）→ ready，无多余重传。
  - `studio.log` 证据：上传耗时 5.8–6.4 s 期间新桌面端**未再**出现「检测到本机计算服务离线」误判（仅测试脚本真杀后端那一次出现 1 条并 13 s 内拉起就绪）；新版块级日志 `ParallelIK-ComputeRunner/2.1.1`。
  - 顺手清理：`CHANGELOG.md` 去除先前重复的 4 段 `[2.1.0]`（发布脚本折叠逻辑本身无重复问题，属此前手工追加所致）。

### 11.7 v2.1.2 修复：方式 B「录制路径」生成动画动作变少（2026-12-19）

- **现象**：方式 B 已采集 377 个路点（17.0 s，末端折线约 1612.91 mm），选 3 阶多项式 + 匀速生成后，动画里「很多动作」只剩很小的摆动。
- **根因**：采集没有丢点，问题出在「生成多项式动画」——旧 `plan_recorded_animation` 用**一条全局多项式 P(u)**（u 为末端弧长参数 0→1）最小二乘拟合整条录制轨迹。多段、往复、折返动作在单个低阶（3/5/7 阶）多项式下被平均成很小的平滑摆动。复现（3-RRS，3 驱动轮流 2 周期往复，377 点，记录折线 342.51 mm）：全局 3 阶 → 末端路径 **2.43 mm** / 9 帧 / 拟合残差 112.374°；5 阶 → 6.90 mm；7 阶 → 28.74 mm，旧代码静默无警告。
- **修复**：
  - **后端** `par_ik/session.py`：新增 Fritsch–Carlson PCHIP 保形导数 `_pchip_slopes` 与分段三次 Hermite 求值 `_pchip_eval`；`plan_recorded_animation` 新增 `path_mode`（`spline` 默认 / `global` 旧行为）与 `max_frames=720`（原 360，内部上限 1200）。`spline` 模式对每个驱动按 u 逐段插值，逐点严格过全部路点（残差 0）、节点速度连续、极值点导数 0 不过冲；路径预览采样 `33 → max(65, min(257, M))` 避免多段折线长度低估→时长过短；`global` 模式残差超 `max(1°, 10% 行程)` 时输出「全局 N 阶多项式无法跟随录制路径…请改用分段三次多项式」警告，另在生成轨迹与录制折线长度差异 >40% 时再给一条警告；返回新增 `path_mode / path_mode_label / poly_segments / recorded_polyline_mm`。`par_ik/server.py` `/api/animation` 录制分支透传 `path_mode`、`max_frames`。
  - **前端** `web/index.html` / `web/app.js`：动画卡新增「路径拟合方式」下拉（默认「分段三次多项式（保形样条·推荐）」，可选「全局单多项式（仅单次平滑动作）」，全局时才显示阶数下拉）；`ANIM_REC_MAX` 600 → 1200；续录时间基衔接（`t0 = now - last.t`）；结果文案显示分段数、录制折线→生成路径长度与残差；录制采集增强——录制中每次 FK 滑块输入入 FIFO 快照队列（上限 36，超限对半抽稀），由 `sendFkDrag` 按序求解采集，停止录制时若有积压先显示「正在收尾：补采排队中的 N 个快照」并在排空后自动结束。
- **验证**：
  - 单测 `tests/test_core.py` 新增 `RecordedPathSplineTest` 4 条（PCHIP 过点/保形；多段动作还原 0.88–1.12×Lrec、每驱动行程 95–103%；global 模式丢动作并含两条警告；非法 `path_mode` 拒绝）通过；全量见 `release.ps1` 输出。
  - 后端 377 点复现：`spline` → 末端路径 **338.44 mm（录制折线的 98.8%）**、720 帧、30 s、残差 0、376 段；`global` 3 阶仍 2.43 mm / 9 帧 / 残差 112.374° 但现带两条警告。
  - headless Edge E2E（`%TEMP%\parik_tools\anim_rec_e2e.mjs`，3-RRS 示例）：135 次滑块输入 → 采到 **79 路点**（旧 42；采集队列生效），停止时自动补采 34 个排队快照后结束；`spline` → 79 点 / 78 段 / 末端路径 210.23 mm（录制折线 211.68 mm）/ 314 帧 / 10.425 s / 残差 0 / 无警告；`global` 3 阶 → 4.04 mm / 7 帧 / 两条警告清晰显示；切回 `spline` 再次生成成功；console/page error = 0。

### 11.8 v2.2.0：删除网页模式 · 仅保留本地桌面软件模式 + 稳定更新加固（2026-12-19）

**一句话**：v2.2.0 起只有一种运行形态 —— 本地桌面软件。桌面端守护 `127.0.0.1:8760` 并打开 `--app` 独立窗口；更新链路做到「校验不过不安装、安装原子落位可回滚、切换等旧进程退出再启动」。

**① 删除网页 / 公网模式（全部已移除）**
- 桌面端 `runner/StudioApp.cs` 删除 `TunnelManager`、`UrlProbe`、`Bridge`（8762 / 配对 / 心跳 / 代理）、公网与普通浏览器打开入口，以及配置键 `webUrl / port / publicShare`；`Program.Main` 启动读取配置后立即 `Save()` 清理旧键（实测旧 `webUrl/port/publicShare` 被清除，只保留 `studioDir`）。
- 前端 `web/index.html` 删除 `local_compute.js` 引用、`#compute-chip` 云端计算胶囊、`#compute-connect-card` 连接计算电脑卡片；删除 `web/local_compute.js`。
- 仓库删除：`extension/`、`runner/ComputeRunner.cs`、`runner/ParallelIK-ComputeRunner.exe`、`runner/build.bat`、`runner/pack.ps1`、`scripts/cloud_sync_watch.ps1`、`scripts/open_public_page.ps1`、`scripts/publish_public.ps1`、`scripts/tunnel_watchdog.ps1`、`打开ParallelIK公网页面.bat`、`.publish/`、`tools/tunnelmole/`、`tools/cloudflared.exe`，以及 `dist/`、`outputs/` 中的 ComputeRunner / LocalAccelerator 旧包；重写 `runner/使用说明模板.txt`、`runner/README.md`、`PACKAGE_INFO.txt`、`.gitignore`。
- 运行时只监听 `127.0.0.1:8760`，8762 无监听；`web/`、`samples/`、`par_ik/` 与 `run_server.bat` 保留（本地开发/排查用），`tools/node/` 保留作开发工具。

**② 桌面端主面板重做（4 张卡片，窗口 780×664）**
- ① 本机计算服务：在线状态 / 延迟 / 计算服务目录 / 更改目录 / 重启，并明示「仅本机运行：无公网隧道、无 8762 桥接配对、无浏览器打开入口」+ CPU / 内存 / 延迟 / 仅监听 `127.0.0.1:8760`。
- ② 桌面工作台：大按钮「▶ 打开 ParallelIK Studio 桌面工作台」+「置前 / 还原已有窗口」，仅用 Edge/Chrome `--app` 独立窗口（无地址栏/标签页、独立 Profile）。
- ③ 版本与更新：检查更新 / 下载并安装更新 / 最新说明 / 版本库下拉 + 切换并重启 + 打开版本库 / 更新来源。
- ④ 运行日志。托盘仅保留：打开工作台 / 显示主面板 / 重启服务 / 退出。
- 可用性加固：启动路径改用 1.5 s `CheckHealthFast`（去掉重复探测，启动就绪约 6.8 s）；`Ensuring` volatile 标志防止定时器并发触发自动重启；`StopIfOwned` 改用 `ProcUtil.KillTree(pid)`（`taskkill /F /T`）结束整棵进程树，解决 Windows venv launcher + 真实解释器导致的后端残留；`KillOrphans` 扩展清理旧版 ComputeRunner / tunnelmole / keepalive。

**③ 稳定更新加固（`ReleaseManager`，`runner/StudioApp.cs`）**
- `Check`：本地 `releases\` 或 `feedUrl` 静态更新源，HTTP 3 次重试。
- `Install`：**强制校验取包大小与 64 位 SHA-256**，缺失/不符立即中止且当前版本不受影响；在版本库同卷 `.stage_v<ver>_<guid>` 临时目录解压组装 → `.old_` 备份 → 目录改名原子落位到 `%LOCALAPPDATA%\ParallelIK\versions\v<ver>\`，失败自动回滚旧目录；写 `installed.json`（含 exe SHA-256、安装时间、来源、日期）。
- `IsInstalled`：切换前重新校验 `installed.json` 的 SHA-256 与当前 exe 一致，半安装/损坏版本不会被启动。
- `ScheduleLaunchForPid(oldPid, exePath, args, maxWaitSeconds)`：隐藏 PowerShell 轮询旧 PID 直到完全退出（超时则 `Stop-Process -Force`）再 `Start-Process <新 exe> --open`，避免单实例 Mutex 抢占竞态；新版本自动拉起本机计算服务并打开桌面工作台。

**④ 验证证据（全部通过）**
- **unittest**：`release.ps1 -Bump minor` 实跑 `Ran 72 tests in 22.722s OK (skipped=5)`；`-Verify`：v2.2.0 / v2.1.2 / v2.1.1 / v2.1.0 / v2.0.0 五个发布包全部 OK，latest=2.2.0，下次计划 2027-01-02。
- **`ReleaseManager` 程序化自测 10/10 PASS**（`%TEMP%\parik_tools\reltest_v220\RelTest.cs`）：T1 Check 本地源；T2 原子落位 + meta sha；T3 无 `.stage_` 残留；T4 重复安装原子替换无 `.old_` 残留；T5 SHA 不符中止不留目录；T6 大小不符中止；T7 缺 sha 拒绝；T8 `ListInstalled` 只含完整版本；T9 等旧进程退出后启动（约 5.3 s）；T10 超时强杀并继续（约 4.9 s）。
- **headless Edge 本地 UI 回归**（`%TEMP%\parik_tools\local_ui_e2e.mjs`）：`#compute-chip` / `#compute-connect-card` / `local_compute` script 均不存在，`window.__PARIK_COMPUTE__ === undefined`，`/api/health` ok，3-RRS 示例加载到 `stage=ready wizard=configure`，bad requests / consoleErrors / pageErrors 全 0；截图 `%TEMP%\parik_tools\local_ui_ready.png`。
- **真机更新切换端到端**（合成更新源 `%TEMP%\parik_tools\update_e2e\feed` 提供 v2.2.1 包，临时 `releaseDir` 指向它）：v2.2.0 面板「检查更新」→「发现新版本 v2.2.1（当前 v2.2.0）」→ 点「下载并安装更新」：强制校验大小/SHA-256 → `.stage_` 组装 → 原子落位 `%LOCALAPPDATA%\ParallelIK\versions\v2.2.1\`（exe + 使用说明 + installed.json）；随后切换并重启：旧进程 pid 30120 退出 → 新进程 pid 22464 从 `versions\v2.2.1\ParallelIK-Studio.exe --open` 启动 → 本机服务 8760 重新拉起 → health ok → 自动打开桌面工作台 → 检查更新「已是最新版本 v2.2.1」。测试后已恢复真实 config 并清理合成版本目录。
- **正式版运行态**：根目录 `ParallelIK-Studio.exe` v2.2.0（与 `runner\ParallelIK-Studio.exe` 同 73,728 B）已发布并启动；仅 `127.0.0.1:8760` 监听（属主为本机后端），无 8762；`/api/health` `{"ok":true,"name":"ParallelIK Studio","version":"1.0.0","sessions":0}`；主面板显示「桌面软件模式 v2.2.0」「已是最新版本 v2.2.0」。
- **发布包**：`releases\v2.2.0\ParallelIK-Studio-v2.2.0-win-x64.zip`（44,281 B，SHA-256 `38f1ddb75e90c646034a008efb3a316df7b83b1d793cabc2e42ec3d4c08198a9`），已同步 `dist\`、`outputs\` 与根目录 exe。

**待维护者拍板（未变）**：`LICENSE` 选型；`git init`；公网静态更新源 `feedUrl` / GitHub Releases；双周是否固定周六。

### 11.9 v2.3.0：双通道工作流（内测版 Beta → 发布版 Stable，参考主流软件工作模式，2026-12-19 晚）

**一句话**：以后所有改动只改**内测版工作区** `D:\ParallelIK`（Beta，端口 8761，`ParallelIK-Studio-Beta.exe`，版本 `BETA_VERSION`）；自测通过后运行 `scripts\promote.ps1`（或内测版主面板「同步到发布版…」按钮），自动测试→编译→打包→把冻结快照原子同步到**发布版运行区** `D:\ParallelIK\Release`（Stable，端口 8760，`ParallelIK-Studio.exe`，版本 `VERSION`）。

**① 两个版本 / 两条通道（完全隔离，可同时运行）**

| 项 | 内测版 Beta（开发工作区） | 发布版 Stable（冻结发布运行区） |
|---|---|---|
| 目录 | `D:\ParallelIK` | `D:\ParallelIK\Release` |
| 可执行文件 | `ParallelIK-Studio-Beta.exe`（+ `runner\ParallelIK-Studio-Beta.exe`） | `ParallelIK-Studio.exe`（+ `runner\ParallelIK-Studio.exe`） |
| 版本源 | `BETA_VERSION`（当前 `2.3.0-beta.1`，基准版 `2.3.0`） | `VERSION`（当前 `2.3.0`） |
| 本机服务端口 | `127.0.0.1:8761` | `127.0.0.1:8760` |
| 配置 / 日志 | `%APPDATA%\ParallelIK\Beta\ComputeRunner\` | `%APPDATA%\ParallelIK\ComputeRunner\` |
| 版本库 | `%LOCALAPPDATA%\ParallelIK\Beta\versions` | `%LOCALAPPDATA%\ParallelIK\versions` |
| 应用窗口 Profile | `%LOCALAPPDATA%\ParallelIK\Beta\StudioAppWindow` | `%LOCALAPPDATA%\ParallelIK\StudioAppWindow` |
| 更新源 | `<工作区>\releases-beta\` | `<发布区>\releases\`（并与工作区 `releases\` 同步） |
| 单实例互斥体 / 唤醒事件 | `ParallelIKStudioDesktop_Beta_SingleInstance` / `ParallelIKStudio_Beta_ShowMain` | `ParallelIKStudioDesktop_SingleInstance` / `ParallelIKStudio_ShowMain` |
| 桌面快捷方式 | `ParallelIK Studio 内测版` | `ParallelIK Studio`（发布版） |
| 界面标识 | 标题栏「内测版 v…」+ BETA 标签 + 工作台标题「（内测版）」/「内测版 BETA」徽标 | 正文「发布版 v…」 |

- `StudioApp.cs` 新增构建期常量 `Channel = "beta"`、`Version = "2.3.0-beta.1"`、`ChannelLabel`、`ExeName`、`Port`；`Build-StudioExe` 在**临时源码副本**中替换 `Channel/Version` 再编译，源码默认保持 Beta，不污染工作区。
- `CompareVersions` 升级为预发布语义：`2.3.0-beta.2 < 2.3.0-beta.10 < 2.3.0`；`IsVersionLike`、版本库校验/安装/切换均支持 `-beta.N` 与内测 exe 名；`KillOrphans` 只清理本通道 Profile 的应用窗口，`EnsureAppWindowFront` 按标题是否含「内测版」匹配本通道工作台；`LaunchAppWindow` 内测版打开 `http://127.0.0.1:8761/?channel=beta`，`web/index.html` 检测 `channel=beta` 自动改标题并加「内测版 BETA」徽标。
- 内测版主面板日志卡右上新增「同步到发布版…」按钮（确认 → 调用 `scripts\promote.ps1` → 日志实时回显 `[同步]` 行 → 成功后可直接启动发布版；失败弹窗显示最后输出）。

**② 工作流脚本**

| 脚本 | 作用 | 关键参数 |
|---|---|---|
| `scripts\channel-lib.ps1` | 公共库：版本号（预发布比较/递增）、CHANGELOG 折叠、编译（临时源码替换 Channel/Version）、打包 zip、更新 manifest/latest、配置/快捷方式、进程/测试、状态输出 | 被其余脚本点源引用 |
| `scripts\beta.ps1` | **内测构建**：递增 `BETA_VERSION`（基准版 ≤ 发布版时自动进入下一 minor `beta.1`）→ unittest → 编译 `ParallelIK-Studio-Beta.exe` → 打包 `releases-beta\` → 可选重启内测版并等 8761 就绪 | `-Restart`、`-Bump none`、`-Version x.y.z-beta.N`、`-SkipTests`、`-SkipPackage`、`-Status` |
| `scripts\promote.ps1` | **同步发布**：unittest → 以 `Channel=stable` 编译并打包/SHA-256 → 折叠 `CHANGELOG [Unreleased]` → 临时目录组装冻结快照（源码 + web/par_ik/... + `.venv` 目录联接 + 发布版 exe + releases 清单）→ 停发布版 → 旧目录备份 → 原子改名落位（失败回滚）→ 保留 `outputs` → 更新 `VERSION/CHANGELOG/releases/dist`、发布版 config、快捷方式 → 发布版原在运行则自动重启验证 8760 | `-DryRun`（只编译打包校验不改文件）、`-Version`、`-StableDir`、`-SkipTests`、`-NoRestartStable`、`-Force`、`-Status` |
| `scripts\release.ps1` | 旧入口保留为兼容包装，直接转发 `promote.ps1`（防止旧命令绕过通道直接发版） | 同 `promote.ps1` |

**③ 标准操作流程（后续每次改动都照此执行）**
1. 改代码（只动 `D:\ParallelIK` 内测工作区）→ `pwsh -File scripts\beta.ps1 -Restart`（或 `powershell.exe -File ...`）→ 自动递增 `2.3.0-beta.1 → 2.3.0-beta.2`、跑 72 条单测、编译内测 exe、更新 `releases-beta\`、重启内测版等待 8761 就绪。
2. 在内测版（8761 /「ParallelIK Studio 内测版」）里自测。
3. 自测通过 → 点内测版主面板「同步到发布版…」或运行 `pwsh -File scripts\promote.ps1` → 发布版原子更新到目标版 `2.3.0`（或更高），发布版若在运行会自动重启并等 8760 就绪。
4. 发布版保持稳定；内测版继续下一轮改动（基准版已等于发布版时，下次 `beta.ps1` 自动进入 `2.4.0-beta.1`）。

**④ 验证记录（2026-12-19 晚）**
- 基线冻结：发布版快照区 `ParallelIKStudio-Release` 先以 v2.2.0 源码 + exe 建立，独立 config 指向快照区，health ok，任务栏/桌面快捷方式「ParallelIK Studio」指向发布版。
- 内测构建（PS 5.1 实跑 `beta.ps1 -Bump none -Restart`）：`Ran 72 tests in 18.211s OK (skipped=5)` → `ParallelIK-Studio-Beta.exe` **79,872 B**（SHA-256 `89a25647…75576`）→ `releases-beta\v2.3.0-beta.1\ParallelIK-Studio-Beta-v2.3.0-beta.1-win-x64.zip` 46,029 B → 8761 health ok（9.3 s）。
- 双通道同时运行：stable pid 1956（`...-Release\ParallelIK-Studio.exe`，8760 后端 pid 5432，health ok）与 beta pid 38528（`...\ParallelIK-Studio-Beta.exe`，8761 后端 pid 23240，health ok）并存；配置/日志分别落 `%APPDATA%\ParallelIK\ComputeRunner` 与 `%APPDATA%\ParallelIK\Beta\ComputeRunner`；beta 日志确认 `检查更新：已是最新版本 v2.3.0-beta.1（来源：本地发布目录 ...\releases-beta）`。
- `beta.ps1 -Status` / `promote.ps1 -DryRun`（PS 5.1）：DryRun 通过（72 tests OK；stable exe 79,872 B；zip 45,956 B；`DRY_RUN_OK target=2.3.0 beta=2.3.0-beta.1`）。
- 正式同步（`promote.ps1` 实跑，PS 5.1）：见 §15 / 本轮交付记录（发布版由 2.2.0 → 2.3.0，快照原子替换，发布版自动重启 8760 就绪，快捷方式/配置/发布源更新，旧 2.2.0 包保留在 `releases\v2.2.0\` 可回滚）。