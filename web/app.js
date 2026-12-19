/* ParallelIK Studio — 前端工作台逻辑
 * 结构：STEP 配置 → USD/螺旋分析 → IK/FK/运动趋势 → 导出；Three.js 视口 + 双栏面板。
 */
(function () {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const DEG = Math.PI / 180;
  // 常见工程材料（密度 kg/m³）按类别分组；与后端 par_ik/mass_props.py 的 MATERIALS 保持一致
  const MATERIAL_GROUPS = [
    ['金属材料', [
      ['aluminum', '铝合金 6061', 2700], ['aluminum_7075', '铝合金 7075', 2810],
      ['steel', '碳钢 45', 7850], ['stainless', '不锈钢 304', 7930],
      ['cast_iron', '灰铸铁 HT250', 7200], ['titanium', '钛合金 TC4', 4500],
      ['magnesium', '镁合金 AZ31B', 1780], ['copper', '纯铜 T2', 8960], ['brass', '黄铜 H62', 8500],
    ]],
    ['复合材料 / 无机', [
      ['carbon_fiber', '碳纤维复合材料', 1600], ['glass', '玻璃', 2500], ['fr4', 'FR4 环氧板', 1850],
    ]],
    ['工程塑料 / 弹性体', [
      ['abs', 'ABS 工程塑料', 1050], ['pla', 'PLA 3D 打印', 1240], ['nylon', '尼龙 PA66', 1140],
      ['pom', 'POM 赛钢', 1410], ['peek', 'PEEK', 1320], ['pc', 'PC 聚碳酸酯', 1200],
      ['pmma', '亚克力 PMMA', 1190], ['rubber', '橡胶', 1100],
    ]],
  ];
  const MATERIAL_ITEMS = MATERIAL_GROUPS.flatMap(([g, items]) => items.map(([k, lb, d]) => ({ key: k, label: lb, density: d, group: g })));
  const MATERIAL_OPTIONS = MATERIAL_ITEMS.map((m) => [m.key, `${m.label} (${m.density})`]);
  const MATERIAL_DENSITY = {};
  const MATERIAL_CN = {};
  MATERIAL_ITEMS.forEach((m) => { MATERIAL_DENSITY[m.key] = m.density; MATERIAL_CN[m.key] = m.label; });

  // ---------------------------------------------------------------------------
  // 工具函数
  // ---------------------------------------------------------------------------
  function esc(s) {
    return String(s === null || s === undefined ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  function isNum(v) { return v !== null && v !== undefined && isFinite(Number(v)); }
  function fmt(v, d) {
    if (d === undefined) d = 3;
    if (!isNum(v)) return '—';
    let n = Number(v);
    const a = Math.abs(n);
    if (a !== 0 && a < 1e-9 && d <= 4) n = 0;
    const a2 = Math.abs(n);
    if (a2 !== 0 && (a2 >= 1e5 || a2 < 1e-4)) return n.toExponential(2);
    return n.toFixed(d);
  }
  function fmtTrim(v, d) {
    if (!isNum(v)) return '0';
    const r = Number(Number(v).toFixed(d === undefined ? 3 : d));
    return (r === 0 ? 0 : r).toString();
  }
  // 科学计数法（小量级工程参数专用：主惯量 ~1e-4…1e-7 kg·m²、微小力矩等）
  function fmtSci(v, d) {
    if (!isNum(v)) return '—';
    const n = Number(v);
    if (n === 0) return '0';
    return n.toExponential(d === undefined ? 3 : d);
  }
  // 力矩/推力的自适应格式：大值 4 位小数，小值（<1e-3）转科学计数法
  function fmtTau(v) {
    if (!isNum(v)) return '—';
    const n = Number(v);
    const a = Math.abs(n);
    if (a === 0) return '0';
    if (a >= 1e-2) return n.toFixed(4);
    if (a >= 1e-3) return n.toFixed(5);
    return n.toExponential(3);
  }
  function vecText(v, d) {
    if (!v) return '—';
    return '[' + v.map((x) => fmt(x, d === undefined ? 3 : d)).join(', ') + ']';
  }
  function vecChip(v, d) {
    if (!v) return '—';
    return '<span class="vec-chip">[' + v.map((x) => fmt(x, d === undefined ? 3 : d)).join(', ') + ']</span>';
  }
  function clamp(x, lo, hi) { return Math.max(lo, Math.min(hi, x)); }
  function norm3(v) {
    const n = Math.hypot(v[0], v[1], v[2]);
    return n > 1e-12 ? [v[0] / n, v[1] / n, v[2] / n] : [0, 0, 0];
  }
  function b64ToBytes(b64) {
    const bin = atob(b64 || '');
    const out = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }
  function debounce(fn, ms) {
    let timer = null;
    const wrapped = function () {
      const args = arguments;
      clearTimeout(timer);
      timer = setTimeout(() => { timer = null; fn.apply(null, args); }, ms);
    };
    wrapped.cancel = () => { clearTimeout(timer); timer = null; };
    return wrapped;
  }
  function poseToPosRpy(T) {
    // 与后端 math3d.rot_to_rpy 一致的 ZYX 欧拉角
    const pos = [T[0][3], T[1][3], T[2][3]];
    const R00 = T[0][0], R01 = T[0][1], R02 = T[0][2];
    const R10 = T[1][0], R11 = T[1][1], R12 = T[1][2];
    const R20 = T[2][0], R21 = T[2][1], R22 = T[2][2];
    const sy = clamp(-R20, -1, 1);
    const pitch = Math.asin(sy);
    let roll, yaw;
    if (Math.abs(Math.abs(sy) - 1) < 1e-6) {
      yaw = 0;
      roll = Math.atan2(R11, -R12);
    } else {
      roll = Math.atan2(R21, R22);
      yaw = Math.atan2(R10, R00);
    }
    return { pos: pos, rpy: [roll / DEG, pitch / DEG, yaw / DEG] };
  }
  function poseToMatrix4(T) {
    const m = new THREE.Matrix4();
    setMatrixFromPose(T, m);
    return m;
  }
  // 零分配写入 4×4 位姿矩阵（Three.js 列主序 elements）
  function setMatrixFromPose(T, m) {
    const e = m.elements;
    const r0 = T[0], r1 = T[1], r2 = T[2], r3 = T[3];
    e[0] = r0[0]; e[1] = r1[0]; e[2] = r2[0]; e[3] = r3[0];
    e[4] = r0[1]; e[5] = r1[1]; e[6] = r2[1]; e[7] = r3[1];
    e[8] = r0[2]; e[9] = r1[2]; e[10] = r2[2]; e[11] = r3[2];
    e[12] = r0[3]; e[13] = r1[3]; e[14] = r2[3]; e[15] = r3[3];
  }
  // 四元数数组（[x,y,z,w]）球面插值；避免播放时每帧新建对象
  function quatSlerpArrays(a, ia, b, ib, t, out) {
    let ax = a[ia], ay = a[ia + 1], az = a[ia + 2], aw = a[ia + 3];
    let bx = b[ib], by = b[ib + 1], bz = b[ib + 2], bw = b[ib + 3];
    let dot = ax * bx + ay * by + az * bz + aw * bw;
    if (dot < 0) { bx = -bx; by = -by; bz = -bz; bw = -bw; dot = -dot; }
    if (dot > 0.9995) {
      out.set(ax + (bx - ax) * t, ay + (by - ay) * t, az + (bz - az) * t, aw + (bw - aw) * t);
      out.normalize();
      return out;
    }
    const th = Math.acos(dot > 1 ? 1 : dot);
    const st = Math.sin(th);
    const w0 = Math.sin((1 - t) * th) / st;
    const w1 = Math.sin(t * th) / st;
    out.set(ax * w0 + bx * w1, ay * w0 + by * w1, az * w0 + bz * w1, aw * w0 + bw * w1);
    out.normalize();
    return out;
  }
  function rpyDegToMatrix4(xyzM, rpyDeg) {
    // R = Rz(yaw) * Ry(pitch) * Rx(roll)，与后端 rpy_to_rot 一致
    const r = (rpyDeg[0] || 0) * DEG, p = (rpyDeg[1] || 0) * DEG, y = (rpyDeg[2] || 0) * DEG;
    const Rx = new THREE.Matrix4().makeRotationX(r);
    const Ry = new THREE.Matrix4().makeRotationY(p);
    const Rz = new THREE.Matrix4().makeRotationZ(y);
    const M = new THREE.Matrix4().makeRotationZ(y).multiply(Ry).multiply(Rx);
    M.setPosition(xyzM[0], xyzM[1], xyzM[2]);
    return M;
  }

  // ---------------------------------------------------------------------------
  // 全局状态
  // ---------------------------------------------------------------------------
  function blankStepState() {
    return {
      info: null, cfg: null, initializedSession: null,
      suggestions: [], sugChoices: {}, featMeta: null, features: [],
      sugSeq: 0, suggestTimer: null, lastLinkSig: '', pick: null,
      // 左侧配置区的「按钮列表 + 单项详情」主从选择状态（空 = 不展开任何详情）
      ui: { comp: '', link: '', joint: '', col: '', sug: -1 },
    };
  }
  function stepUi() {
    const st = state.step;
    if (!st) return { comp: '', link: '', joint: '', col: '', sug: -1 };
    if (!st.ui) st.ui = { comp: '', link: '', joint: '', col: '', sug: -1 };
    return st.ui;
  }
  function blankNav() {
    return {
      sel: null, activeJointId: '', tab: 'structure', filter: '',
      collapsed: {}, featFold: {}, hiddenComps: new Set(), hiddenBodies: new Set(),
    };
  }
  function blankDragState() {
    return {
      dirty: false, running: false, inflight: false, active: false,
      controller: null, lastSend: 0, seq: 0,
    };
  }
  function blankIkDof() {
    return {
      key: '', controls: [], vals: [], pending: [], limNeg: [], limPos: [], flushFull: false,
    };
  }
  function blankAnimState() {
    return {
      sig: '', start: null, end: null, plan: null, frameIdx: 0, framePos: 0,
      animCache: null, lastUiAt: 0, lastUiFrame: -1,
      playing: false, raf: 0, playStartPerf: 0, loop: false,
      autoPresentation: false,
      recording: false, recorder: null, recordChunks: [], recordingOnce: false,
      animMode: 'interp',
      pathRec: { active: false, t0: 0, samples: [], _lastUi: 0 },
    };
  }
  const state = {
    env: null,
    sessionId: null,
    // 最近一次上传的 STEP 文件（File 对象，仅存内存）：会话失效时用于自动重传并恢复配置
    lastStepFile: null,
    ready: false,
    samples: [],
    busy: false,
    step: blankStepState(),
    nav: blankNav(),
    show: { grid: true, joints: true, constraints: true, axes: true, target: true, trend: true, wrench: true },
    presentation: false,
    lastLiteUiAt: 0,
    fkSig: '',
    fkRows: [],
    fkReqSeq: 0,
    trendSig: '',
    trendVals: {},
    ikDrag: blankDragState(),
    ikDof: blankIkDof(),
    ikBranch: { busy: false, renderSig: '', autoTried: '', lastAutoAt: 0, autoFailUntil: 0, retryTimer: null },
    fkDrag: blankDragState(),
    analysisTimer: null,
    analysisSeq: 0,
    lastIkMs: 0,
    lastFkMs: 0,
    lastConstraintError: false,
    anim: blankAnimState(),
    physSig: '',
    physRows: [],
    dyn: null,
    pickFilter: 'any',
    targetPick: null,
    readyDraft: null,
    wizard: { step: 'import', modelDone: false, modelKey: '' },
  };

  // ---------------------------------------------------------------------------
  // DOM 提示 / API
  // ---------------------------------------------------------------------------
  let toastTimer = null;
  function showToast(msg, type) {
    const el = $('toast');
    el.textContent = msg;
    el.className = 'show ' + (type || '');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.className = ''; }, type === 'err' ? 4200 : 2600);
  }
  function setBtnLoading(btn, on) {
    if (!btn) return;
    if (on) { btn.classList.add('loading'); btn.disabled = true; }
    else { btn.classList.remove('loading'); btn.disabled = false; }
  }
  async function api(method, path, body, opts) {
    if (path === undefined) { path = method; method = 'GET'; body = undefined; }
    const reqOpts = { method: method, headers: {} };
    if (opts && opts.signal) reqOpts.signal = opts.signal;
    if (body !== undefined) {
      reqOpts.headers['Content-Type'] = 'application/json';
      reqOpts.body = JSON.stringify(body);
    }
    let res;
    try {
      res = await fetch(path, reqOpts);
    } catch (err) {
      if (err && err.name === 'AbortError') throw err;
      throw new Error('无法连接本地服务：' + err.message);
    }
    let data = null;
    const text = await res.text();
    try { data = JSON.parse(text); } catch (e) { data = null; }
    if (!res.ok || !data || data.ok === false) {
      const msg = (data && data.error) ? data.error : ('HTTP ' + res.status + ' ' + text.slice(0, 160));
      if (data && data.ok === true) return data;
      throw new Error(msg);
    }
    return data;
  }
  const apiPost = (path, body, opts) => api('POST', path, body, opts);
  const sid = () => (state.env && state.env.session ? state.env.session.session_id : state.sessionId);

  // ===========================================================================
  // 0. 循序渐进向导：导入模型 → 运动副与碰撞 → 建模计算 → 运动学仿真与导出
  // ===========================================================================
  function hasSession() {
    const st = state.env && state.env.session;
    return !!(st && st.stage && st.stage !== 'empty');
  }

  function modelingSignature() {
    const st = state.env && state.env.session;
    if (!st || st.stage !== 'ready') return '';
    const js = (st.joints || []).map((j) => {
      const a = (j.anchor_mm || []).map((x) => Math.round(Number(x) * 1000) / 1000).join(',');
      const ax = (j.axis_world || []).map((x) => Math.round(Number(x) * 1000) / 1000).join(',');
      return [j.id, j.type, j.body0, j.body1, a, ax].join(':');
    }).join('|');
    return [st.session_id, st.stage, st.base, st.ee, (st.drivers || []).join(','), js].join('#');
  }

  function resetWizardModeling() {
    state.wizard.modelDone = false;
    state.wizard.modelKey = '';
  }

  function canAccessWizard(step) {
    const st = state.env && state.env.session;
    if (step === 'import') return { ok: true };
    if (!hasSession()) return { ok: false, msg: '请先导入模型（STEP / USD / URDF）' };
    if (step === 'configure') return { ok: true };
    if (st.stage !== 'ready') return { ok: false, msg: '请先在第二步完成配置并点击「下一步：生成 USD 并进入建模计算」' };
    if (step === 'model') return { ok: true };
    if (step === 'simulate') {
      const sig = modelingSignature();
      if (!state.wizard.modelDone || state.wizard.modelKey !== sig) {
        return { ok: false, msg: '请先在「运动学建模与计算」中点击「执行运动学建模与计算」' };
      }
      return { ok: true };
    }
    return { ok: false, msg: '未知步骤' };
  }

  function setWizardStep(step, force) {
    if (!force) {
      const chk = canAccessWizard(step);
      if (!chk.ok) { showToast(chk.msg, 'err'); return false; }
    }
    if (step !== 'configure') {
      if (state.step && state.step.pick) cancelFacePick(true);
      if (state.pickPart) cancelPartPick(true);
      if (state.targetPick) cancelTargetPick(true);
      if (state.readyDraft && state.readyDraft.pickRole && typeof cancelReadyDraftFacePick === 'function') cancelReadyDraftFacePick(true);
    }
    if (step !== 'simulate' && state.presentation) {
      state.anim.autoPresentation = false;
      setPresentationView(false, false);
    }
    state.wizard.step = step;
    renderWizard();
    return true;
  }

  function wizardTipText() {
    const st = state.env && state.env.session;
    switch (state.wizard.step) {
      case 'import': return '第一步：导入 STEP / USD / URDF 模型，或载入内置示例';
      case 'configure': return st && st.stage === 'step_config'
        ? '第二步：配置 Link 分组、运动副、碰撞、平台与驱动件，完成后点击「下一步」生成 USD'
        : '第二步：确认 / 修改运动副与平台驱动，设置碰撞，完成后点击「下一步」';
      case 'model': return '第三步：执行统一闭环建模与螺旋理论自由度 / 驱动 / 残差计算';
      default: return '第四步：IK 拖动 / FK / 运动趋势 / 插补动画，并导出含物理参数的 USD';
    }
  }

  function updateImportSummary() {
    const el = $('import-summary');
    if (!el) return;
    const st = state.env && state.env.session;
    if (!st) {
      el.innerHTML = '尚未导入模型。导入后进入第二步：确认 / 修改运动副并设置碰撞。';
      return;
    }
    if (st.stage === 'step_config') {
      const nC = (st.step && st.step.components) ? st.step.components.length : 0;
      el.innerHTML = `已导入 <b>STEP</b>：<b>${esc(st.name || '')}</b> · CAD 组件 <b>${nC}</b> 个。<br>点击下方进入第二步：分组 Link、定义运动副与碰撞、选择静/动平台与驱动件，再生成 USD。`;
    } else {
      const nB = (st.bodies || []).length, nJ = (st.joints || []).length;
      el.innerHTML = `已导入 <b>${esc((st.source_type || 'USD').toUpperCase())}</b>：<b>${esc(st.name || '')}</b> · 刚体 <b>${nB}</b> · 关节 <b>${nJ}</b>。<br>可进入第二步确认 / 修改运动副与碰撞，或直接重新选择文件替换当前模型。`;
    }
  }

  function renderWizard(keepScroll) {
    document.querySelectorAll('.wiz-view').forEach((v) => {
      v.classList.toggle('hidden', v.id !== 'wiz-' + state.wizard.step);
    });
    const st = state.env && state.env.session;
    const ready = !!(st && st.stage === 'ready');
    const sig = modelingSignature();
    const modelDone = !!(ready && state.wizard.modelDone && state.wizard.modelKey === sig);
    const elMap = { import: $('wstep-import'), configure: $('wstep-configure'), model: $('wstep-model'), simulate: $('wstep-simulate') };
    for (const k of ['import', 'configure', 'model', 'simulate']) {
      const b = elMap[k];
      if (!b) continue;
      b.classList.toggle('active', state.wizard.step === k);
      b.classList.toggle('done', k === 'import' ? hasSession() : (k === 'configure' ? (hasSession() && ready) : (k === 'model' ? modelDone : false)));
    }
    if (elMap.configure) elMap.configure.classList.toggle('locked', !hasSession());
    if (elMap.model) elMap.model.classList.toggle('locked', !(hasSession() && ready));
    if (elMap.simulate) elMap.simulate.classList.toggle('locked', !modelDone);
    const tip = $('wizard-tip');
    if (tip) tip.textContent = wizardTipText();
    const lp = $('left-panel');
    if (lp && !keepScroll) lp.scrollTop = 0;
    refreshWizardGating();
    syncRightPanelVisibility();
    if (typeof updateSelFilterUI === 'function') updateSelFilterUI();
  }

  function syncRightPanelVisibility() {
    const st = state.env && state.env.session;
    const nav = $('step-nav-panel');
    const showNav = !!(st && state.wizard.step === 'configure' && (st.stage === 'step_config' || st.stage === 'ready'));
    if (nav) nav.classList.toggle('hidden', !showNav);
    if (showNav) {
      $('right-empty').classList.add('hidden');
      $('right-content').classList.add('hidden');
      renderTreePanel();
      if (typeof updatePickModeUI === 'function') updatePickModeUI();
      if (typeof updateSelFilterUI === 'function') updateSelFilterUI();
      return;
    }
    if (state.targetPick) cancelTargetPick(true);
    if (state.wizard.step === 'model' || state.wizard.step === 'simulate') {
      if (state.env && state.env.analysis) {
        $('right-empty').classList.add('hidden');
        $('right-content').classList.remove('hidden');
      } else {
        $('right-empty').classList.remove('hidden');
        $('right-content').classList.add('hidden');
      }
    } else {
      $('right-empty').classList.remove('hidden');
      $('right-content').classList.add('hidden');
    }
    if (viewer && viewer.setSelectionHighlight) viewer.setSelectionHighlight({ compIds: [], bodyIds: [] });
    if (viewer && viewer.setFeatureHighlight) viewer.setFeatureHighlight([]);
    if (viewer && viewer.setHoverFeature) viewer.setHoverFeature(null);
    if (state.step && state.step.pick) {
      state.step.pick = null;
      if (typeof updatePickModeUI === 'function') updatePickModeUI();
    }
    if (state.readyDraft && state.readyDraft.pickRole) {
      state.readyDraft.pickRole = null;
      if (typeof updatePickModeUI === 'function') updatePickModeUI();
    }
    hidePickTip();
  }

  function refreshWizardGating() {
    const st = state.env && state.env.session;
    const ready = !!(st && st.stage === 'ready');
    const sig = modelingSignature();
    const modelDone = !!(ready && state.wizard.modelDone && state.wizard.modelKey === sig);
    const toConf = $('btn-to-configure');
    if (toConf) toConf.disabled = !hasSession();
    const sub = $('wiz-configure-sub');
    if (sub) {
      if (!st) sub.textContent = '尚未导入模型。';
      else if (st.stage === 'step_config') sub.innerHTML = `当前为 <b>STEP 配置阶段</b>：请配置 Link 分组、运动副与碰撞、静/动平台与驱动件；点击「下一步」将生成 UsdPhysics 并进入建模计算。`;
      else sub.innerHTML = `当前模型：<b>${esc(st.name || '')}</b>（${esc((st.source_type || 'USD').toUpperCase())}）· 可修改平台 / 驱动 / 运动副与碰撞；修改后需重新执行建模计算。`;
    }
    const toModel = $('btn-to-model');
    if (toModel) {
      toModel.disabled = !hasSession();
      toModel.textContent = st && st.stage === 'step_config' ? '生成 USD 并进入建模计算 →' : '下一步：运动学建模与计算 →';
    }
    const runBtn = $('btn-run-modeling');
    if (runBtn) runBtn.disabled = !ready;
    const toSim = $('btn-to-simulate');
    if (toSim) toSim.disabled = !modelDone;
    const topExp = $('btn-top-export-usd');
    if (topExp) topExp.disabled = !(ready && modelDone);
    const mainUsd = $('btn-export-usd-main');
    if (mainUsd) mainUsd.disabled = !(ready && modelDone);
    const mainRep = $('btn-export-report-main');
    if (mainRep) mainRep.disabled = !(ready && modelDone);
    updateImportSummary();
    renderModelingResult();
  }

  function renderModelingResult() {
    const el = $('model-result');
    if (!el) return;
    const st = state.env && state.env.session;
    if (!st) {
      el.className = 'result-box';
      el.innerHTML = '尚未导入模型。';
      return;
    }
    if (st.stage !== 'ready') {
      el.className = 'result-box';
      el.innerHTML = '当前为 STEP 配置阶段：请先在第二步完成 Link / 运动副 / 碰撞 / 平台驱动配置并点击「下一步」生成统一闭环模型。';
      return;
    }
    const sig = modelingSignature();
    if (!state.wizard.modelDone || state.wizard.modelKey !== sig) {
      el.className = 'result-box';
      el.innerHTML = '尚未执行建模计算（或第二步配置已变更）。点击上方「执行运动学建模与计算」：建立统一闭环约束模型 → 约束雅可比与螺旋零空间 → 动平台自由度 / 允许运动 → 驱动完备性 → 链路位姿与闭环残差。';
      return;
    }
    const env = state.env || {};
    const an = env.analysis || {};
    const p = an.platform || {};
    const d = st.diagnostics || {};
    const drv = an.drivers || {};
    const g = an.graph || {};
    const dof = p.dof_screw !== undefined ? p.dof_screw : d.dof_screw;
    const dofType = p.type || '—';
    const rotDof = p.rotational_dof !== undefined ? p.rotational_dof : '—';
    const trDof = p.pure_translation_dof !== undefined ? p.pure_translation_dof : '—';
    const nLimbs = (an.limbs || []).length;
    const cond = drv.condition_number !== null && drv.condition_number !== undefined ? fmt(drv.condition_number, 2) : '—';
    const issues = [].concat(d.issues || [], an.platform && an.platform.warnings || []).filter(Boolean);
    let html = '<div><b>建模计算完成</b> <span class="badge ok">统一闭环模型已建立</span></div>';
    html += '<div class="model-grid">';
    html += `<div class="model-kv"><div class="k">动平台自由度（螺旋理论）</div><div class="v">${esc(dof)} DOF · ${esc(dofType)}</div></div>`;
    html += `<div class="model-kv"><div class="k">旋转 / 纯移动自由度</div><div class="v">${esc(rotDof)} R / ${esc(trDof)} T</div></div>`;
    html += `<div class="model-kv"><div class="k">约束秩 / 冗余约束</div><div class="v">${p.constraint_rank !== undefined ? esc(p.constraint_rank) : '—'} / ${p.redundant_constraints !== undefined ? esc(p.redundant_constraints) : '—'}</div></div>`;
    html += `<div class="model-kv"><div class="k">拓扑（刚体 / 关节 / 支链）</div><div class="v">${esc(d.active_bodies !== undefined ? d.active_bodies : '—')} / ${esc((st.joints || []).length)} / ${esc(nLimbs || '—')}</div></div>`;
    const drvTxt = `${drv.count !== undefined ? drv.count : (st.drivers || []).length} / ${dof} · ${drv.adequate ? '驱动完备' : (drv.over_actuated ? '过驱动' : '欠驱动')}`;
    html += `<div class="model-kv"><div class="k">驱动件与雅可比条件数</div><div class="v">${esc(drvTxt)} · κ=${esc(cond)}</div></div>`;
    const cl = st.closure || {};
    html += `<div class="model-kv"><div class="k">当前闭环残差 (mm / °)</div><div class="v">${fmt(cl.pos_max_mm, 5)} / ${fmt(cl.rot_max_deg, 5)}</div></div>`;
    const eePos = st.ee_pos_mm || [];
    html += `<div class="model-kv wide"><div class="k">动平台当前位姿（${esc(st.ee_name || '')}）</div><div class="v">位置 [${eePos.map((x) => fmt(x, 3)).join(', ')}] mm · 姿态 [${(st.ee_rpy_deg || []).map((x) => fmt(x, 2)).join(', ')}]°</div></div>`;
    html += '</div>';
    if (issues.length) {
      html += '<ul class="diag-issues" style="margin-top:6px">' + issues.map((x) => `<li>${esc(x)}</li>`).join('') + '</ul>';
    } else {
      html += '<div class="muted tiny" style="margin-top:6px">连通性 / 闭环约束 / 驱动完备性检查通过；可进入第四步进行运动学仿真与导出。</div>';
    }
    el.className = 'result-box ok';
    el.innerHTML = html;
  }

  async function runModeling(btn) {
    const s = sid();
    const st = state.env && state.env.session;
    if (!s || !st) { showToast('请先导入模型', 'err'); return; }
    if (st.stage !== 'ready') {
      showToast('请先在第二步完成配置并生成 USD 模型', 'err');
      return;
    }
    const el = $('model-result');
    setBtnLoading(btn, true);
    if (el) { el.className = 'result-box'; el.innerHTML = '正在建立统一闭环约束模型并执行螺旋理论分析：连通性 → 约束秩 → 螺旋零空间 → 驱动雅可比 → 闭环残差…'; }
    try {
      const res = await apiPost('/api/analyze', { session_id: s });
      if (sid() !== s) return;
      if (res.session) mergeDynamicSession(res.session);
      state.env.analysis = res.analysis || state.env.analysis;
      state.env.ik = res.ik !== undefined ? res.ik : state.env.ik;
      state.env.fk = res.fk !== undefined ? res.fk : state.env.fk;
      if (res.trend !== undefined) state.env.trend = res.trend;
      const stNow = state.env.session;
      viewer.lastState = stNow;
      viewer.lastAnalysis = state.env.analysis;
      viewer.rebuildConstraints(state.env.analysis);
      viewer.rebuildAxes(state.env.analysis);
      viewer.applyVisibility();
      renderRight(state.env);
      updateHud(stNow, state.env.analysis);
      rebuildIkDofPanel(stNow, state.env.analysis, false);
      renderIkResult(state.env.ik, stNow);
      renderFkResult(state.env.fk, stNow);
      state.wizard.modelDone = true;
      state.wizard.modelKey = modelingSignature();
      renderModelingResult();
      renderWizard();
      showToast('运动学建模与计算完成，可进入第四步运动学仿真', 'ok');
    } catch (err) {
      if (el) { el.className = 'result-box err'; el.innerHTML = '建模计算失败：' + esc(err.message); }
      showToast('建模计算失败：' + err.message, 'err');
    } finally {
      setBtnLoading(btn, false);
    }
  }

  async function proceedToModeling(btn) {
    const st = state.env && state.env.session;
    if (!st) { showToast('请先导入模型', 'err'); return; }
    if (st.stage === 'step_config') {
      await onStepBuild();
      return;
    }
    if (st.stage === 'ready') {
      setWizardStep('model');
    }
  }

  // ===========================================================================
  // 1. Three.js 3D 视口
  // ===========================================================================
  // 模型本体统一使用哑光（matte）材质：非金属（metalness=0）+ 高粗糙度（roughness=0.95），
  // 去掉镜面高光与油亮反光，只保留柔和的漫反射明暗层次，便于分辨圆柱面 / 球面 / 平面等特征。
  // 材质基色会把过亮的 CAD 浅色/纯白压到温和的漫反射区间（最大通道 ≤ 0.85 再乘 0.92），
  // 避免受光后整块泛白、和选中高亮混淆；选中高亮仍通过 mat.emissive 实现。
  function makeModelMaterial(col) {
    const c = new THREE.Color(col.r, col.g, col.b);
    const mx = Math.max(c.r, c.g, c.b);
    if (mx > 0.85) c.multiplyScalar(0.85 / mx);
    c.multiplyScalar(0.92);
    return new THREE.MeshStandardMaterial({ color: c, metalness: 0.0, roughness: 0.95, side: THREE.DoubleSide });
  }

  const viewer = {
    scene: null, camera: null, renderer: null, controls: null,
    bodyGroup: null, jointGroup: null, constraintGroup: null, axisGroup: null,
    targetGroup: null, trendGroup: null, gridGroup: null, featureGroup: null, featureHoverGroup: null, wrenchGroup: null,
    _featSig: '', _hoverFeatId: '',
    grid: null, axisOrigin: null,
    meshById: new Map(),
    compMeshById: new Map(),
    _pickMeshes: [], _pickSig: '', _pickMat: null,
    _selCompIds: new Set(), _selBodyIds: new Set(),
    _hiddenCompIds: new Set(), _hiddenBodyIds: new Set(), _hiddenFeatLinks: new Set(),
    _selColor: 0x38bdf8, _selIntensity: 0.55,
    _hoverFeat: null, _lastHoverAt: 0, _down: null, _rdown: null,
    sessionKey: '', bodyKey: '',
    jointMap: new Map(), jointSig: '', driverSet: new Set(), jointNames: {},
    targetHolder: null, targetScale: 0,
    homeBox: null, homeCenter: new THREE.Vector3(0, 0, 0.1), homeRadius: 0.12,
    homeMin: new THREE.Vector3(), scale: 0.15,
    lastState: null, lastAnalysis: null,
    ready: false,
    _smoothActive: false, _smoothLastTs: 0,
    _dirty: true,
    _scratchMat: null, _scratchVec: null, _scratchQuat: null,

    init() {
      const wrap = $('viewport-wrap');
      const container = $('viewport');
      const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false, preserveDrawingBuffer: false });
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
      renderer.setClearColor(0x070c14, 1);
      renderer.domElement.style.width = '100%';
      renderer.domElement.style.height = '100%';
      container.appendChild(renderer.domElement);
      this.renderer = renderer;

      // 第二步 3D 交互：单击拾取特征面 / 零件，移动悬停提示（与 OrbitControls 拖动区分：位移 < 5px 才算点击）
      const cv = renderer.domElement;
      cv.addEventListener('pointerdown', (ev) => {
        this._down = ev.button === 0 ? { x: ev.clientX, y: ev.clientY } : null;
        // 右键按下记录起点：contextmenu 时用来区分「短按弹菜单」与「右键拖动平移/旋转」
        if (ev.button === 2) this._rdown = { x: ev.clientX, y: ev.clientY };
      });
      cv.addEventListener('pointerup', (ev) => {
        const d = this._down;
        this._down = null;
        if (ev.button !== 0 || !d) return;
        if (Math.hypot(ev.clientX - d.x, ev.clientY - d.y) > 5) return;
        this._onCanvasClick(ev);
      });
      cv.addEventListener('pointermove', (ev) => { this._onCanvasHover(ev); });
      cv.addEventListener('pointerleave', () => {
        this._hoverFeat = null;
        this.setHoverFeature(null);
        cv.style.cursor = '';
        if (typeof bodyHoverContext === 'function' && bodyHoverContext()) handleViewportPartHover(null, null);
        if (typeof hidePickTip === 'function') hidePickTip();
      });
      cv.addEventListener('contextmenu', (ev) => {
        const rd = this._rdown;
        this._rdown = null;
        if (state.targetPick || state.pickPart || (state.step && state.step.pick) || (state.readyDraft && state.readyDraft.pickRole)) {
          ev.preventDefault();
          if (state.targetPick && typeof cancelTargetPick === 'function') cancelTargetPick();
          else if (state.pickPart && typeof cancelPartPick === 'function') cancelPartPick();
          else if (state.readyDraft && state.readyDraft.pickRole && typeof cancelReadyDraftFacePick === 'function') cancelReadyDraftFacePick();
          else if (typeof cancelFacePick === 'function') cancelFacePick();
          return;
        }
        // 非拾取模式：屏蔽浏览器原生右键菜单
        ev.preventDefault();
        if (typeof openViewportCtxMenu !== 'function') return;
        // 右键拖动（位移 > 4px）走 OrbitControls 平移/旋转，不弹菜单；短按才弹零件显隐菜单
        if (rd && Math.hypot(ev.clientX - rd.x, ev.clientY - rd.y) > 4) { if (typeof closeVisCtxMenu === 'function') closeVisCtxMenu(); return; }
        openViewportCtxMenu(ev);
      });

      const scene = new THREE.Scene();
      // 轻微雾效增加纵深感
      scene.fog = new THREE.FogExp2(0x070c14, 0.035);
      this.scene = scene;

      const camera = new THREE.PerspectiveCamera(42, 1, 0.002, 200);
      camera.up.set(0, 0, 1);
      this.camera = camera;

      const controls = new THREE.OrbitControls(camera, renderer.domElement);
      controls.enableDamping = true;
      controls.dampingFactor = 0.09;
      controls.screenSpacePanning = true;
      controls.minDistance = 0.005;
      controls.maxDistance = 50;
      controls.mouseButtons = { LEFT: THREE.MOUSE.ROTATE, MIDDLE: THREE.MOUSE.DOLLY, RIGHT: THREE.MOUSE.PAN };
      this.controls = controls;
      // 按需渲染：相机被旋转/平移/缩放或阻尼惯性仍在推进时，OrbitControls 会派发 change 事件
      controls.addEventListener('change', () => { this._dirty = true; });
      document.addEventListener('visibilitychange', () => { this._dirty = true; });

      // 灯光（哑光漫反射布光：主光 + 中性补光 + 弱轮廓光；总照度约 1.1，避免高光溢出泛白）
      const hemi = new THREE.HemisphereLight(0xd6e8ff, 0x22344d, 0.68);
      scene.add(hemi);
      this._hemi = hemi;
      const d1 = new THREE.DirectionalLight(0xffffff, 0.66);
      d1.position.set(1.6, -1.4, 2.6);
      scene.add(d1);
      const d2 = new THREE.DirectionalLight(0xe6f1ff, 0.3);
      d2.position.set(-2.0, 1.6, 0.6);
      scene.add(d2);
      const d3 = new THREE.DirectionalLight(0xfff0d8, 0.14);
      d3.position.set(0.5, 2.2, -1.5);
      scene.add(d3);
      this._dirLights = [d1, d2, d3];

      // 分组
      this.gridGroup = new THREE.Group();
      this.bodyGroup = new THREE.Group();
      this.jointGroup = new THREE.Group();
      this.constraintGroup = new THREE.Group();
      this.axisGroup = new THREE.Group();
      this.targetGroup = new THREE.Group();
      this.trendGroup = new THREE.Group();
      this.wrenchGroup = new THREE.Group();
      this.featureGroup = new THREE.Group();
      this.featureGroup.renderOrder = 18;
      this.featureHoverGroup = new THREE.Group();
      this.featureHoverGroup.renderOrder = 17;
      scene.add(this.gridGroup, this.bodyGroup, this.jointGroup, this.constraintGroup, this.axisGroup, this.targetGroup, this.trendGroup, this.wrenchGroup, this.featureHoverGroup, this.featureGroup);

      // 网格（XZ 平面旋转到 XY 平面，Z-up）
      const grid = new THREE.GridHelper(1, 24, 0x2b4668, 0x152540);
      grid.rotation.x = Math.PI / 2;
      grid.material.transparent = true;
      grid.material.opacity = 0.55;
      grid.material.depthWrite = false;
      this.grid = grid;
      this.gridGroup.add(grid);
      const axes = new THREE.AxesHelper(1);
      axes.material.depthTest = false;
      axes.material.transparent = true;
      axes.material.opacity = 0.85;
      axes.renderOrder = 2;
      this.axisOrigin = axes;
      this.gridGroup.add(axes);

      // 初始相机
      camera.position.set(0.35, -0.45, 0.35);
      controls.target.set(0, 0, 0.1);
      controls.update();

      // 尺寸同步
      this.resize();
      if (window.ResizeObserver) {
        new ResizeObserver(() => this.resize()).observe(wrap);
      } else {
        window.addEventListener('resize', () => this.resize());
      }

      const loop = (ts) => {
        requestAnimationFrame(loop);
        const camMoved = controls.update();
        if (this._smoothActive) this._stepSmooth(typeof ts === 'number' ? ts : performance.now());
        // 按需渲染（on-demand render）：只在相机/位姿/场景发生变化时重绘，静止时不再 60fps 空转。
        // 这样弱显卡 / 软件渲染（远程桌面、虚拟机、SwiftShader）下主线程不被无意义的帧占满，
        // 拖动 IK 时的请求回调能被及时处理，交互显著更跟手；有独显时行为与之前完全一致。
        if (camMoved || this._dirty) {
          this._dirty = false;
          renderer.render(scene, camera);
        }
      };
      requestAnimationFrame(loop);
      this.ready = true;
      this.applyVisibility();
    },

    // 外部通知「场景/位姿/可见性/高亮有变化，下一帧需要重绘」
    requestRender() { this._dirty = true; },

    // 切换 3D 视口主题（明亮 / 昏暗）：背景、雾、环境光与地面网格同步
    applyTheme(theme) {
      const light = theme === 'light';
      const bg = light ? 0xe8eef6 : 0x070c14;
      if (this.renderer) this.renderer.setClearColor(bg, 1);
      if (this.scene && this.scene.fog) {
        this.scene.fog.color.setHex(bg);
        this.scene.fog.density = light ? 0.016 : 0.035;
      }
      if (this._hemi) {
        this._hemi.color.setHex(light ? 0xffffff : 0xd6e8ff);
        this._hemi.groundColor.setHex(light ? 0x8d9cb0 : 0x22344d);
        this._hemi.intensity = light ? 0.62 : 0.68;
      }
      if (this._dirLights) {
        const ints = light ? [0.5, 0.16, 0.08] : [0.66, 0.3, 0.14];
        this._dirLights.forEach((l, i) => { if (l) l.intensity = ints[i] || 1; });
      }
      if (this.grid && this.gridGroup) {
        const old = this.grid;
        this.gridGroup.remove(old);
        if (old.geometry) { try { old.geometry.dispose(); } catch (e) { /* ignore */ } }
        if (old.material) { try { old.material.dispose(); } catch (e) { /* ignore */ } }
        const grid = new THREE.GridHelper(1, 24, light ? 0x9db3cc : 0x2b4668, light ? 0xc3d2e3 : 0x152540);
        grid.rotation.x = Math.PI / 2;
        grid.material.transparent = true;
        grid.material.opacity = light ? 0.9 : 0.55;
        grid.material.depthWrite = false;
        this.grid = grid;
        this.gridGroup.add(grid);
      }
      if (this.renderer && this.scene && this.camera) {
        try { this.renderer.render(this.scene, this.camera); } catch (e) { /* ignore */ }
      }
    },

    resize() {
      if (!this.renderer) return;
      const wrap = $('viewport-wrap');
      const w = Math.max(50, wrap.clientWidth);
      const h = Math.max(50, wrap.clientHeight);
      this.renderer.setSize(w, h, false);
      this.camera.aspect = w / h;
      this.camera.updateProjectionMatrix();
    },

    clearGroup(group) {
      if (!group) return;
      const stack = group.children.slice();
      for (const child of stack) {
        group.remove(child);
        child.traverse((o) => {
          if (o.geometry) { try { o.geometry.dispose(); } catch (e) { /* ignore */ } }
          if (o.material) {
            const mats = Array.isArray(o.material) ? o.material : [o.material];
            for (const m of mats) {
              if (m.map) { try { m.map.dispose(); } catch (e) { /* ignore */ } }
              try { m.dispose(); } catch (e) { /* ignore */ }
            }
          }
        });
      }
    },

    computeBoundsFromGeometries(meshMap, poses) {
      const box = new THREE.Box3();
      const tmp = new THREE.Box3();
      const corners = [];
      for (let i = 0; i < 8; i++) corners.push(new THREE.Vector3());
      for (const [id, mesh] of meshMap.entries()) {
        const geom = mesh.geometry;
        if (!geom.boundingBox) geom.computeBoundingBox();
        const bb = geom.boundingBox;
        if (!bb || bb.isEmpty()) continue;
        const T = (poses && poses[id]) ? poseToMatrix4(poses[id]) : new THREE.Matrix4();
        let k = 0;
        for (const x of [bb.min.x, bb.max.x]) for (const y of [bb.min.y, bb.max.y]) for (const z of [bb.min.z, bb.max.z]) {
          corners[k++].set(x, y, z).applyMatrix4(T);
        }
        tmp.makeEmpty();
        for (const c of corners) tmp.expandByPoint(c);
        box.union(tmp);
      }
      if (box.isEmpty()) {
        box.set(new THREE.Vector3(-0.1, -0.1, 0), new THREE.Vector3(0.1, 0.1, 0.2));
      }
      this.homeBox = box;
      box.getCenter(this.homeCenter);
      this.homeMin.copy(box.min);
      const size = new THREE.Vector3();
      box.getSize(size);
      this.homeRadius = Math.max(size.length() * 0.5, 0.02);
      this.scale = Math.max(this.homeRadius, 0.04);
      // 网格与坐标轴
      const span = this.niceSize(this.homeRadius * 4.2);
      this.grid.scale.set(span, 1, span);
      this.grid.position.set(this.homeCenter.x, this.homeCenter.y, this.homeMin.z - this.homeRadius * 0.06);
      this.axisOrigin.scale.setScalar(this.scale * 0.42);
      // 若模型远离原点（STEP CAD 世界系），轴系保持在原点可能看不见：移到网格中心高度
      if (this.homeCenter.length() > this.scale * 4) {
        this.axisOrigin.position.set(this.homeCenter.x, this.homeCenter.y, this.homeMin.z - this.homeRadius * 0.06);
      } else {
        this.axisOrigin.position.set(0, 0, 0);
      }
    },

    niceSize(x) {
      if (!(x > 0)) return 1;
      const p = Math.pow(10, Math.floor(Math.log10(x)));
      const f = x / p;
      let nf;
      if (f < 1.5) nf = 1; else if (f < 3.5) nf = 2; else if (f < 7.5) nf = 5; else nf = 10;
      return nf * p;
    },

    setView(mode) {
      const c = this.homeCenter.clone();
      const r = this.homeRadius;
      const fov = this.camera.fov * DEG;
      const dist = (r / Math.sin(fov / 2)) * 1.25;
      let dir;
      if (mode === 'top') dir = new THREE.Vector3(0, -0.0015, 1);
      else if (mode === 'front') dir = new THREE.Vector3(0, -1, 0.08);
      else if (mode === 'side') dir = new THREE.Vector3(1, 0, 0.12);
      else dir = new THREE.Vector3(1, -1.15, 0.72);
      dir.normalize();
      this.camera.position.copy(c).addScaledVector(dir, dist);
      this.camera.near = Math.max(r * 0.002, 0.0005);
      this.camera.far = Math.max(r * 200, 40);
      this.camera.updateProjectionMatrix();
      this.controls.target.copy(c);
      this.controls.minDistance = Math.max(r * 0.05, 0.002);
      this.controls.maxDistance = Math.max(r * 60, 10);
      this.controls.update();
    },

    buildGeometryFromPack(pack) {
      const pBytes = b64ToBytes(pack.positions_b64);
      const iBytes = b64ToBytes(pack.indices_b64);
      const pos = new Float32Array(pBytes.buffer, 0, pack.n_verts * 3);
      const idx = new Uint32Array(iBytes.buffer, 0, pack.n_tris * 3);
      const geom = new THREE.BufferGeometry();
      geom.setAttribute('position', new THREE.BufferAttribute(pos.slice(), 3));
      geom.setIndex(new THREE.BufferAttribute(idx.slice(), 1));
      geom.computeVertexNormals();
      geom.computeBoundingBox();
      geom.computeBoundingSphere();
      return geom;
    },

    rebuildBodies(stateObj) {
      this.clearGroup(this.bodyGroup);
      this._resetAttachedFeatureCaches();
      this.meshById.clear();
      this.compMeshById.clear();
      this.sessionKey = stateObj.session_id + '|' + (stateObj.bodies || []).map((b) => b.id + ':' + (b.mesh ? b.mesh.n_verts : 0)).join(',');
      for (const b of stateObj.bodies || []) {
        if (!b.mesh) continue;
        const geom = this.buildGeometryFromPack(b.mesh);
        const col = new THREE.Color((b.color && b.color[0]) || 0.55, (b.color && b.color[1]) || 0.68, (b.color && b.color[2]) || 0.82);
        const mat = makeModelMaterial(col);
        const mesh = new THREE.Mesh(geom, mat);
        mesh.matrixAutoUpdate = false;
        mesh.frustumCulled = false;
        mesh.userData.bodyId = b.id;
        this.bodyGroup.add(mesh);
        this.meshById.set(b.id, mesh);
      }
      this.computeBoundsFromGeometries(this.meshById, stateObj.rest_poses);
      this.setView('iso');
    },

    _getSmooth(obj) {
      let sm = obj.userData._smooth;
      if (!sm) {
        sm = {
          curPos: new THREE.Vector3(), curQuat: new THREE.Quaternion(),
          tgtPos: new THREE.Vector3(), tgtQuat: new THREE.Quaternion(),
          ready: false, has: false,
        };
        obj.userData._smooth = sm;
      }
      return sm;
    },

    applyBodyPoses(poses, opts) {
      const smooth = !!(opts && opts.smooth);
      if (!this._scratchMat) {
        this._scratchMat = new THREE.Matrix4();
        this._scratchQuat = new THREE.Quaternion();
        this._unitScale = new THREE.Vector3(1, 1, 1);
      }
      const mat = this._scratchMat;
      this._smoothActive = false;
      let anySmooth = false;
      for (const [id, mesh] of this.meshById.entries()) {
        const T = poses ? poses[id] : null;
        if (!T) {
          mesh.visible = false;
          const old = mesh.userData._smooth;
          if (old) old.has = false;
          continue;
        }
        mesh.visible = !this._hiddenBodyIds.has(id);
        const sm = smooth ? this._getSmooth(mesh) : (mesh.userData._smooth || null);
        if (smooth && sm && sm.ready) {
          // 实时拖动目标位姿：不直接跳变，由渲染循环按显示刷新率平滑追随
          sm.tgtPos.set(T[0][3], T[1][3], T[2][3]);
          setMatrixFromPose(T, mat);
          sm.tgtQuat.setFromRotationMatrix(mat);
          sm.has = true;
          anySmooth = true;
        } else {
          setMatrixFromPose(T, mat);
          mesh.matrix.copy(mat);
          mesh.matrixWorldNeedsUpdate = true;
          if (sm) {
            sm.curPos.set(T[0][3], T[1][3], T[2][3]);
            sm.curQuat.setFromRotationMatrix(mat);
            sm.tgtPos.copy(sm.curPos);
            sm.tgtQuat.copy(sm.curQuat);
            sm.ready = true;
            sm.has = false;
          }
        }
      }
      if (anySmooth) { this._smoothActive = true; this._smoothLastTs = 0; }
      this.bodyGroup.updateMatrixWorld(true);
    },

    _stepSmooth(ts) {
      const dt = this._smoothLastTs > 0
        ? Math.min(0.05, Math.max(0.001, (ts - this._smoothLastTs) / 1000))
        : 0.016;
      this._smoothLastTs = ts;
      // 时间常数 24 ms：比 30 ms 更跟手（拖滑块时画面滞后更小），同时仍能把 40~80 Hz 的求解结果补成 60 fps 连续运动
      const alpha = 1 - Math.exp(-dt / 0.024);
      const scale = this._unitScale || (this._unitScale = new THREE.Vector3(1, 1, 1));
      let active = false;
      for (const mesh of this.meshById.values()) {
        const sm = mesh.userData._smooth;
        if (!sm || !sm.has || !mesh.visible) continue;
        const dp = sm.curPos.distanceToSquared(sm.tgtPos);
        const dq = 1 - Math.abs(sm.curQuat.dot(sm.tgtQuat));
        if (dp < 1e-14 && dq < 1e-10) {
          sm.curPos.copy(sm.tgtPos);
          sm.curQuat.copy(sm.tgtQuat);
          sm.has = false;
        } else {
          sm.curPos.lerp(sm.tgtPos, alpha);
          sm.curQuat.slerp(sm.tgtQuat, alpha);
          active = true;
        }
        mesh.matrix.compose(sm.curPos, sm.curQuat, scale);
        mesh.matrixWorldNeedsUpdate = true;
      }
      for (const obj of this.jointMap.values()) {
        if (!obj._smHas || !obj.group.visible) continue;
        const g = obj.group;
        const dp = g.position.distanceToSquared(obj._smTgtPos);
        // 注意：关节标记的朝向在 obj.orient.quaternion 上，group 自身四元数保持单位阵
        const dq = 1 - Math.abs(obj.orient.quaternion.dot(obj._smTgtQuat));
        if (dp < 1e-14 && dq < 1e-10) {
          g.position.copy(obj._smTgtPos);
          obj.orient.quaternion.copy(obj._smTgtQuat);
          obj._smHas = false;
        } else {
          g.position.lerp(obj._smTgtPos, alpha);
          obj.orient.quaternion.slerp(obj._smTgtQuat, alpha);
          active = true;
        }
      }
      if (active) {
        this.bodyGroup.updateMatrixWorld(true);
      } else {
        this._smoothActive = false;
      }
    },

    _jointSignature(stateObj) {
      const jf = stateObj.joint_frames || {};
      const parts = [];
      for (const [jid, j] of Object.entries(jf)) {
        parts.push(jid + ':' + (j.type || 'fixed') + ':' + (this.driverSet.has(jid) ? '1' : '0'));
      }
      return this.scale.toFixed(4) + '|' + parts.join(',');
    },

    updateJoints(stateObj, opts) {
      const sig = this._jointSignature(stateObj);
      if (sig !== this.jointSig) {
        this.jointSig = sig;
        this.clearGroup(this.jointGroup);
        this.jointMap.clear();
        this._buildJointObjects(stateObj);
      }
      this._applyJointFrames(stateObj, opts);
    },

    _buildJointObjects(stateObj) {
      const frames = stateObj.joint_frames || {};
      const S = this.scale;
      const colors = { revolute: 0xff9f43, prismatic: 0x22d3ee, spherical: 0xf472b6, fixed: 0x94a3b8 };
      const zAxis = new THREE.Vector3(0, 0, 1);
      for (const [jid, jf] of Object.entries(frames)) {
        const type = jf.type || 'fixed';
        if (type === 'fixed') continue;
        const col = colors[type] || 0x94a3b8;
        const isDriver = this.driverSet.has(jid);
        const g = new THREE.Group();
        const orient = new THREE.Group();
        g.add(orient);

        const r = type === 'spherical' ? S * 0.042 : S * (isDriver ? 0.04 : 0.03);
        const sph = new THREE.Mesh(
          new THREE.SphereGeometry(r, 14, 10),
          new THREE.MeshBasicMaterial({ color: col, transparent: true, opacity: 0.95, depthTest: false })
        );
        sph.renderOrder = 8;
        orient.add(sph);

        if (type === 'revolute') {
          const len = S * (isDriver ? 0.44 : 0.36);
          const arrow = new THREE.ArrowHelper(zAxis, new THREE.Vector3(0, 0, 0), len, col, len * 0.24, len * 0.13);
          arrow.traverse((o) => { if (o.material) { o.material.depthTest = false; o.material.transparent = true; o.material.renderOrder = 8; } });
          orient.add(arrow);
          const ringR = S * (isDriver ? 0.078 : 0.062);
          const torus = new THREE.Mesh(
            new THREE.TorusGeometry(ringR, S * 0.011, 8, 28),
            new THREE.MeshBasicMaterial({ color: col, transparent: true, opacity: 0.85, depthTest: false })
          );
          torus.renderOrder = 7;
          orient.add(torus);
        } else if (type === 'prismatic') {
          const len = S * (isDriver ? 0.46 : 0.36);
          const arrow = new THREE.ArrowHelper(zAxis, new THREE.Vector3(0, 0, 0), len, col, len * 0.24, len * 0.13);
          arrow.traverse((o) => { if (o.material) { o.material.depthTest = false; o.material.transparent = true; o.material.renderOrder = 8; } });
          orient.add(arrow);
          const boxS = S * (isDriver ? 0.045 : 0.032);
          const box = new THREE.Mesh(
            new THREE.BoxGeometry(boxS, boxS, boxS),
            new THREE.MeshBasicMaterial({ color: col, wireframe: true, transparent: true, opacity: 0.9, depthTest: false })
          );
          box.renderOrder = 8;
          orient.add(box);
        }
        if (isDriver) {
          const label = this.makeLabel(this.jointNames[jid] || jid, '#ffd9a8', S * 0.082);
          label.position.set(0, 0, S * 0.13);
          orient.add(label);
        }
        this.jointGroup.add(g);
        this.jointMap.set(jid, { group: g, orient: orient, type: type, isDriver: isDriver });
      }
    },

    _applyJointFrames(stateObj, opts) {
      const smooth = !!(opts && opts.smooth);
      const frames = stateObj.joint_frames || {};
      const zAxis = new THREE.Vector3(0, 0, 1);
      const ax = new THREE.Vector3();
      const q = new THREE.Quaternion();
      for (const [jid, obj] of this.jointMap.entries()) {
        const jf = frames[jid];
        if (!jf) { obj.group.visible = false; obj._smHas = false; continue; }
        obj.group.visible = true;
        const px = jf.pos[0], py = jf.pos[1], pz = jf.pos[2];
        ax.set(jf.axis[0], jf.axis[1], jf.axis[2]);
        if (ax.lengthSq() < 1e-12) ax.set(0, 0, 1); else ax.normalize();
        q.setFromUnitVectors(zAxis, ax);
        if (smooth && obj._smReady) {
          if (!obj._smTgtPos) { obj._smTgtPos = new THREE.Vector3(); obj._smTgtQuat = new THREE.Quaternion(); }
          obj._smTgtPos.set(px, py, pz);
          obj._smTgtQuat.copy(q);
          obj._smHas = true;
          this._smoothActive = true;
        } else {
          obj.group.position.set(px, py, pz);
          obj.orient.quaternion.copy(q);
          if (!obj._smTgtPos) { obj._smTgtPos = new THREE.Vector3(); obj._smTgtQuat = new THREE.Quaternion(); }
          obj._smTgtPos.set(px, py, pz);
          obj._smTgtQuat.copy(q);
          obj._smReady = true;
          obj._smHas = false;
        }
      }
    },

    rebuildJoints(stateObj) {
      this.updateJoints(stateObj);
    },

    makeLabel(text, color, height) {
      const canvas = document.createElement('canvas');
      canvas.width = 256; canvas.height = 64;
      const ctx = canvas.getContext('2d');
      ctx.clearRect(0, 0, 256, 64);
      ctx.fillStyle = 'rgba(8, 16, 30, 0.82)';
      const tw = Math.min(236, 24 + String(text).length * 24);
      ctx.fillRect((256 - tw) / 2, 8, tw, 48);
      ctx.strokeStyle = 'rgba(56, 189, 248, 0.45)';
      ctx.lineWidth = 2;
      ctx.strokeRect((256 - tw) / 2, 8, tw, 48);
      ctx.fillStyle = color || '#dbeafe';
      ctx.font = 'bold 30px "Microsoft YaHei", "Segoe UI", sans-serif';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      let txt = String(text);
      if (txt.length > 12) txt = txt.slice(0, 11) + '…';
      ctx.fillText(txt, 128, 34);
      const tex = new THREE.CanvasTexture(canvas);
      tex.minFilter = THREE.LinearFilter;
      const mat = new THREE.SpriteMaterial({ map: tex, transparent: true, depthTest: false, depthWrite: false });
      const sp = new THREE.Sprite(mat);
      sp.scale.set(height * 4, height, 1);
      sp.renderOrder = 10;
      return sp;
    },

    rebuildConstraints(analysis) {
      this.clearGroup(this.constraintGroup);
      if (!analysis || !analysis.platform) return;
      const S = this.scale;
      for (const c of analysis.platform.constraint_basis || []) {
        if (c.kind === 'pure_force' && c.line_point) {
          const q = new THREE.Vector3(c.line_point[0], c.line_point[1], c.line_point[2]);
          const d = new THREE.Vector3(c.direction[0], c.direction[1], c.direction[2]).normalize();
          const L = S * 1.35;
          const pts = [q.clone().addScaledVector(d, -L), q.clone().addScaledVector(d, L)];
          const geom = new THREE.BufferGeometry().setFromPoints(pts);
          const line = new THREE.Line(geom, new THREE.LineBasicMaterial({ color: 0xff4d6d, transparent: true, opacity: 0.9, depthTest: false }));
          line.renderOrder = 5;
          this.constraintGroup.add(line);
          const alen = S * 0.62;
          const arrow = new THREE.ArrowHelper(d, q, alen, 0xff4d6d, alen * 0.24, alen * 0.13);
          arrow.traverse((o) => { if (o.material) { o.material.depthTest = false; o.material.transparent = true; o.material.renderOrder = 6; } });
          this.constraintGroup.add(arrow);
        } else if (c.direction) {
          // 纯力偶或一般力螺旋：画方向箭头（从 EE 位置附近出发），并用短横杠表示力偶
          const d = new THREE.Vector3(c.direction[0], c.direction[1], c.direction[2]).normalize();
          const eePos = this.lastState && this.lastState.ee_pose ? new THREE.Vector3(this.lastState.ee_pose[0][3], this.lastState.ee_pose[1][3], this.lastState.ee_pose[2][3]) : new THREE.Vector3();
          const L = S * 0.72;
          if (c.kind === 'pure_couple') {
            const offset = new THREE.Vector3(0, 0, S * 0.28);
            const a1 = new THREE.ArrowHelper(d, eePos.clone().add(offset), L, 0xfb7185, L * 0.24, L * 0.13);
            const a2 = new THREE.ArrowHelper(d.clone().negate(), eePos.clone().add(offset), L, 0xfb7185, L * 0.24, L * 0.13);
            for (const a of [a1, a2]) {
              a.traverse((o) => { if (o.material) { o.material.depthTest = false; o.material.renderOrder = 6; } });
              this.constraintGroup.add(a);
            }
          } else {
            const arrow = new THREE.ArrowHelper(d, eePos, L, 0xff4d6d, L * 0.24, L * 0.13);
            arrow.traverse((o) => { if (o.material) { o.material.depthTest = false; o.material.renderOrder = 6; } });
            this.constraintGroup.add(arrow);
          }
        }
      }
    },

    rebuildAxes(analysis) {
      this.clearGroup(this.axisGroup);
      if (!analysis || !analysis.platform) return;
      const p = analysis.platform;
      const S = this.scale;
      // 主转动轴（紫色虚线/实线）
      for (const r of p.rotations || []) {
        if (!r.axis_point || !r.direction) continue;
        const q = new THREE.Vector3(r.axis_point[0], r.axis_point[1], r.axis_point[2]);
        const d = new THREE.Vector3(r.direction[0], r.direction[1], r.direction[2]).normalize();
        const L = S * 1.15;
        const geom = new THREE.BufferGeometry().setFromPoints([q.clone().addScaledVector(d, -L), q.clone().addScaledVector(d, L)]);
        const line = new THREE.Line(geom, new THREE.LineBasicMaterial({ color: 0xa78bfa, transparent: true, opacity: 0.9, depthTest: false }));
        line.renderOrder = 4;
        this.axisGroup.add(line);
        // 两端小箭头表明转轴方向
        const alen = S * 0.3;
        const arrow = new THREE.ArrowHelper(d, q.clone().addScaledVector(d, L * 0.82), alen, 0xa78bfa, alen * 0.3, alen * 0.16);
        arrow.traverse((o) => { if (o.material) { o.material.depthTest = false; o.material.renderOrder = 5; } });
        this.axisGroup.add(arrow);
      }
      // 纯移动方向（青色箭头，从动平台中心出发）
      const eePos = this.lastState && this.lastState.ee_pose ? new THREE.Vector3(this.lastState.ee_pose[0][3], this.lastState.ee_pose[1][3], this.lastState.ee_pose[2][3]) : new THREE.Vector3();
      for (const dArr of p.translations || []) {
        const d = new THREE.Vector3(dArr[0], dArr[1], dArr[2]).normalize();
        const L = S * 0.55;
        const arrow = new THREE.ArrowHelper(d, eePos, L, 0x2dd4bf, L * 0.24, L * 0.13);
        arrow.traverse((o) => { if (o.material) { o.material.depthTest = false; o.material.renderOrder = 5; } });
        arrow.position.add(new THREE.Vector3(0, 0, 0));
        arrow.position.copy(eePos);
        arrow.setDirection(d);
        arrow.setLength(L, L * 0.24, L * 0.13);
        this.axisGroup.add(arrow);
      }
    },

    setTrend(trend) {
      this.clearGroup(this.trendGroup);
      if (!trend || !trend.bodies) return;
      const S = this.scale;
      let maxSpeed = 0, maxOmega = 0;
      for (const b of trend.bodies) {
        if (b.is_base) continue;
        if (b.speed > maxSpeed) maxSpeed = b.speed;
        if (b.angular_speed > maxOmega) maxOmega = b.angular_speed;
      }
      if (maxSpeed < 1e-10 && maxOmega < 1e-10) return;
      for (const b of trend.bodies) {
        if (b.is_base) continue;
        const p = new THREE.Vector3(b.position[0], b.position[1], b.position[2]);
        if (b.speed > 1e-9 && maxSpeed > 1e-12) {
          const d = new THREE.Vector3(b.speed_arrow[0], b.speed_arrow[1], b.speed_arrow[2]);
          if (d.lengthSq() > 1e-12) {
            d.normalize();
            const ratio = clamp(b.speed / maxSpeed, 0.12, 1);
            const len = S * (0.18 + 0.55 * ratio);
            const c = b.is_ee ? 0xfbbf24 : 0xfacc15;
            const arrow = new THREE.ArrowHelper(d, p, len, c, len * 0.26, len * 0.14);
            arrow.traverse((o) => { if (o.material) { o.material.depthTest = false; o.material.transparent = true; o.material.renderOrder = 9; } });
            this.trendGroup.add(arrow);
          }
        }
        if (b.angular_speed > 1e-7 && maxOmega > 1e-12) {
          const w = new THREE.Vector3(b.omega[0], b.omega[1], b.omega[2]);
          if (w.lengthSq() > 1e-14) {
            w.normalize();
            const ratio = clamp(b.angular_speed / maxOmega, 0.12, 1);
            const len = S * (0.14 + 0.42 * ratio);
            const arrow = new THREE.ArrowHelper(w, p, len, 0xff7847, len * 0.26, len * 0.14);
            arrow.traverse((o) => { if (o.material) { o.material.depthTest = false; o.material.transparent = true; o.material.renderOrder = 9; } });
            this.trendGroup.add(arrow);
          }
        }
      }
    },

    /** 绘制动平台参考点 P 上的六维外载：力（玫红箭头）与力矩（紫色箭头，右手螺旋轴） */
    setWrench(w) {
      this.clearGroup(this.wrenchGroup);
      if (!w || !w.point) return;
      const S = this.scale;
      const p = new THREE.Vector3(w.point[0], w.point[1], w.point[2]);
      const f = w.force || [0, 0, 0];
      const m = w.moment || [0, 0, 0];
      const fn = Math.hypot(f[0], f[1], f[2]);
      const mn = Math.hypot(m[0], m[1], m[2]);
      // 作用点标记
      const dot = new THREE.Mesh(
        new THREE.SphereGeometry(S * 0.022, 12, 10),
        new THREE.MeshBasicMaterial({ color: 0xfb7185, depthTest: false, transparent: true, opacity: 0.95 })
      );
      dot.position.copy(p);
      dot.renderOrder = 11;
      this.wrenchGroup.add(dot);
      if (fn > 1e-9) {
        const d = new THREE.Vector3(f[0] / fn, f[1] / fn, f[2] / fn);
        const len = S * Math.min(0.95, 0.42 + 0.10 * Math.log10(1 + fn));
        const arrow = new THREE.ArrowHelper(d, p, len, 0xfb7185, len * 0.24, len * 0.12);
        arrow.traverse((o) => { if (o.material) { o.material.depthTest = false; o.material.transparent = true; o.material.renderOrder = 11; } });
        this.wrenchGroup.add(arrow);
      }
      if (mn > 1e-9) {
        const d = new THREE.Vector3(m[0] / mn, m[1] / mn, m[2] / mn);
        const len = S * Math.min(0.8, 0.34 + 0.10 * Math.log10(1 + mn / 0.02));
        const offset = new THREE.Vector3(0, 0, S * 0.05);
        const arrow = new THREE.ArrowHelper(d, p.clone().add(offset), len, 0xc084fc, len * 0.24, len * 0.12);
        arrow.traverse((o) => { if (o.material) { o.material.depthTest = false; o.material.transparent = true; o.material.renderOrder = 11; } });
        this.wrenchGroup.add(arrow);
      }
      this.applyVisibility();
    },

    _ensureTargetHolder() {
      const S = this.scale;
      if (!this.targetHolder || this.targetScale !== S) {
        this.clearGroup(this.targetGroup);
        const boxSize = S * 0.24;
        const box = new THREE.Mesh(
          new THREE.BoxGeometry(boxSize, boxSize, boxSize),
          new THREE.MeshBasicMaterial({ color: 0x4ade80, wireframe: true, transparent: true, opacity: 0.55, depthTest: false })
        );
        box.renderOrder = 6;
        const axes = new THREE.AxesHelper(S * 0.34);
        axes.material.depthTest = false;
        axes.material.transparent = true;
        axes.material.opacity = 0.95;
        axes.renderOrder = 7;
        const holder = new THREE.Group();
        holder.matrixAutoUpdate = false;
        holder.add(box, axes);
        this.targetGroup.add(holder);
        this.targetHolder = holder;
        this.targetScale = S;
      }
      return this.targetHolder;
    },

    setTargetPoseQuat(x, y, z, quat) {
      const holder = this._ensureTargetHolder();
      if (!this._targetPos) this._targetPos = new THREE.Vector3();
      this._targetPos.set(x, y, z);
      if (!this._unitScale) this._unitScale = new THREE.Vector3(1, 1, 1);
      holder.matrix.compose(this._targetPos, quat, this._unitScale);
      holder.matrixWorldNeedsUpdate = true;
      this.targetGroup.updateMatrixWorld(true);
    },

    setTargetPose(xyzMm, rpyDeg) {
      if (!this._tgtQuat) { this._tgtQuat = new THREE.Quaternion(); this._tgtEuler = new THREE.Euler(0, 0, 0, 'ZYX'); }
      this._tgtEuler.set((rpyDeg[0] || 0) * DEG, (rpyDeg[1] || 0) * DEG, (rpyDeg[2] || 0) * DEG, 'ZYX');
      this._tgtQuat.setFromEuler(this._tgtEuler);
      this.setTargetPoseQuat(xyzMm[0] / 1000, xyzMm[1] / 1000, xyzMm[2] / 1000, this._tgtQuat);
      if (this.targetGroup) this.targetGroup.visible = !state.presentation && !!state.show.target;
    },

    _featureShellMeshes(f, color, opacity) {
      const out = [];
      if (!f) return out;
      const addMat = () => new THREE.MeshBasicMaterial({
        color, transparent: true, opacity, side: THREE.DoubleSide, depthWrite: false, depthTest: true,
      });
      const mkCyl = (rad, len, mid, quat) => {
        const geom = new THREE.CylinderGeometry(Math.max(rad, 1e-5), Math.max(rad, 1e-5), Math.max(len, 1e-5), 24, 1, true);
        const m = new THREE.Mesh(geom, addMat());
        m.position.copy(mid);
        m.quaternion.copy(quat);
        m.renderOrder = 17;
        out.push(m);
      };
      if (f.kind === 'cylinder' && f.r > 0 && Array.isArray(f.d) && Array.isArray(f.p)) {
        const d = new THREE.Vector3(f.d[0], f.d[1], f.d[2]);
        if (d.lengthSq() < 1e-14) return out;
        d.normalize();
        const p = new THREE.Vector3(f.p[0], f.p[1], f.p[2]);
        const smin = Math.min(f.s0 || 0, f.s1 || 0), smax = Math.max(f.s0 || 0, f.s1 || 0);
        const len = Math.max(smax - smin, 1e-5);
        const mid = p.clone().addScaledVector(d, 0.5 * (smin + smax));
        const quat = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), d);
        // 外壳略大于真实圆柱面（外圆柱可见）；内壳略小于真实半径（内孔/轴孔内壁可见）
        mkCyl(f.r * 1.035 + 0.00016, len + 0.0003, mid, quat);
        mkCyl(f.r * 0.955 - 0.00016, len + 0.0002, mid, quat);
      } else if (f.kind === 'sphere' && f.r > 0 && Array.isArray(f.c)) {
        const c = new THREE.Vector3(f.c[0], f.c[1], f.c[2]);
        for (const k of [1.04, 0.95]) {
          const rad = Math.max(f.r * k + (k > 1 ? 0.00018 : -0.00018), f.r * 0.5);
          const m = new THREE.Mesh(new THREE.SphereGeometry(rad, 28, 18), addMat());
          m.position.copy(c);
          m.renderOrder = 17;
          out.push(m);
        }
      }
      return out;
    },

    // 特征面高亮 / 悬停壳体挂载点：ready 阶段的特征面坐标在所属刚体局部系（f.frame === 'body'），
    // 直接挂到对应刚体网格下 → 随 body_poses 一起运动（拖动 / IK / 动画帧都保持贴合）。
    _featureHost(f, fallback) {
      if (f && f.frame === 'body') {
        const bid = String(f.body || f.link || '');
        const m = this.meshById && this.meshById.get(bid);
        if (m) return m;
      }
      return fallback;
    },

    _removeFx(list) {
      if (!list) return;
      for (const m of list) {
        if (m.parent) m.parent.remove(m);
        if (m.geometry) { try { m.geometry.dispose(); } catch (e) { /* ignore */ } }
        if (m.material) { try { m.material.dispose(); } catch (e) { /* ignore */ } }
      }
      list.length = 0;
    },

    // 刚体网格重建后（clearGroup(bodyGroup) 会连带销毁挂在刚体下的拾取网格与高亮壳）重置缓存，
    // 让下一次 setFeaturePickables / setFeatureHighlight 重新挂载。
    _resetAttachedFeatureCaches() {
      this._pickMeshes = [];
      this._pickSig = '';
      this._hoverFeat = null;
      this._hoverFeatId = '';
      this._hoverFx = [];
      this._featSig = '';
      this._featFx = [];
    },

    setHoverFeature(f) {
      if (!this.featureHoverGroup) return;
      const fid = f ? (f.fid || '') : '';
      if (fid === this._hoverFeatId) return;
      this._hoverFeatId = fid;
      if (this._hoverFx) this._removeFx(this._hoverFx); else this._hoverFx = [];
      this.clearGroup(this.featureHoverGroup);
      if (!f) return;
      const host = this._featureHost(f, this.featureHoverGroup);
      for (const m of this._featureShellMeshes(f, 0x4ade80, 0.5)) {
        host.add(m);
        this._hoverFx.push(m);
      }
    },

    setFeatureHighlight(feats) {
      if (!this.featureGroup) return;
      const raw = Array.isArray(feats) ? feats : (feats ? [feats] : []);
      const list = raw.map((item, idx) => {
        const o = item && item.f ? item : { f: item, role: 'selected' };
        if (!o.role) o.role = idx === 0 ? 'parent' : 'child';
        return o;
      }).filter((o) => o.f && o.f.fid);
      const sig = list.map((o) => (o.f.fid || '') + ':' + (o.role || '') + ':' + (o.f.frame || '') + ':' + (o.f.body || '')).join('|');
      if (this._featSig === sig) return;
      this._featSig = sig;
      if (this._featFx) this._removeFx(this._featFx); else this._featFx = [];
      this.clearGroup(this.featureGroup);
      if (!list.length) return;
      const S = this.scale || 0.1;
      const styles = {
        parent: { color: 0x38bdf8, op: 0.5 },
        child: { color: 0xfbbf24, op: 0.5 },
        selected: { color: 0xf472b6, op: 0.55 },
      };
      list.forEach(({ f, role }) => {
        const st = styles[role] || styles.selected;
        const col = st.color;
        const host = this._featureHost(f, this.featureGroup);
        const push = (m) => { host.add(m); this._featFx.push(m); return m; };
        // 贴合真实 B-rep 面的半透明高亮壳（外圆柱/内孔均可见）
        for (const m of this._featureShellMeshes(f, col, st.op)) push(m);
        if (f.kind === 'cylinder' && Array.isArray(f.d) && Array.isArray(f.p)) {
          const d = new THREE.Vector3(f.d[0], f.d[1], f.d[2]);
          if (d.lengthSq() < 1e-14) return;
          d.normalize();
          const p = new THREE.Vector3(f.p[0], f.p[1], f.p[2]);
          const smin = Math.min(f.s0 || 0, f.s1 || 0), smax = Math.max(f.s0 || 0, f.s1 || 0);
          const len = smax - smin;
          const ext = Math.max(S * 0.14, len * 0.22, 0.004);
          const a = p.clone().addScaledVector(d, smin - ext);
          const b = p.clone().addScaledVector(d, smax + ext);
          const line = new THREE.Line(
            new THREE.BufferGeometry().setFromPoints([a, b]),
            new THREE.LineBasicMaterial({ color: col, depthTest: false, transparent: true, opacity: 0.95 })
          );
          line.renderOrder = 20;
          push(line);
          const mid = p.clone().addScaledVector(d, 0.5 * (smin + smax));
          const ringR = Math.max(f.r || 0, S * 0.018);
          const ring = new THREE.Mesh(
            new THREE.TorusGeometry(ringR, Math.max(ringR * 0.055, S * 0.007), 8, 36),
            new THREE.MeshBasicMaterial({ color: col, transparent: true, opacity: 0.9, depthTest: false })
          );
          ring.position.copy(mid);
          ring.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), d);
          ring.renderOrder = 20;
          push(ring);
        } else if (f.kind === 'sphere' && Array.isArray(f.c)) {
          const c = new THREE.Vector3(f.c[0], f.c[1], f.c[2]);
          const r = Math.max(f.r || 0, S * 0.012);
          const sph = new THREE.Mesh(
            new THREE.SphereGeometry(r * 1.06, 24, 16),
            new THREE.MeshBasicMaterial({ color: col, wireframe: true, transparent: true, opacity: 0.7, depthTest: false })
          );
          sph.position.copy(c);
          sph.renderOrder = 20;
          push(sph);
          const dot = new THREE.Mesh(
            new THREE.OctahedronGeometry(Math.max(S * 0.022, r * 0.18)),
            new THREE.MeshBasicMaterial({ color: col, depthTest: false })
          );
          dot.position.copy(c);
          dot.renderOrder = 21;
          push(dot);
        }
      });
    },

    // ---------- 第二步：特征面 / 零件拾取与选中高亮 ----------
    _ndcFromClient(clientX, clientY) {
      const rect = this.renderer.domElement.getBoundingClientRect();
      return new THREE.Vector2(
        ((clientX - rect.left) / Math.max(rect.width, 1)) * 2 - 1,
        -((clientY - rect.top) / Math.max(rect.height, 1)) * 2 + 1
      );
    },

    setFeaturePickables(features) {
      const list = Array.isArray(features) ? features : [];
      // 刚体局部系（ready 阶段）特征面需要挂到对应刚体网格；网格是否就绪也纳入签名，
      // 保证刚体网格重建后能重新挂载（否则仍停留在“无宿主”状态）。
      const hostSig = list.map((f) => (f.frame === 'body' ? ((this.meshById && this.meshById.has(String(f.body || f.link))) ? '1' : '0') : '-')).join('');
      const sig = list.map((f) => f.fid + ':' + (f.frame || '') + ':' + (f.kind === 'cylinder' ? (f.r + ':' + f.s0 + ':' + f.s1) : (f.r + ':' + (f.c || []).join(',')))).join('|') + '|H' + hostSig;
      if (sig === this._pickSig) return;
      this._pickSig = sig;
      for (const m of this._pickMeshes) {
        if (m.parent) m.parent.remove(m);
        if (m.geometry) m.geometry.dispose();
      }
      this._pickMeshes = [];
      this._hoverFeat = null;
      if (!list.length) return;
      if (!this._pickMat) {
        this._pickMat = new THREE.MeshBasicMaterial({
          side: THREE.DoubleSide, transparent: true, opacity: 0, depthWrite: false, colorWrite: false,
        });
      }
      const Y = new THREE.Vector3(0, 1, 0);
      for (const f of list) {
        const isBodyFrame = f.frame === 'body';
        const host = isBodyFrame ? (this.meshById && this.meshById.get(String(f.body || f.link))) : null;
        if (isBodyFrame && !host) continue; // 刚体网格尚未就绪：等网格重建后按新签名再挂
        const attach = (mesh, pos, quat) => {
          mesh.position.copy(pos);
          if (quat) mesh.quaternion.copy(quat);
          if (host) {
            // 局部坐标：挂到刚体网格下，随 body_poses 自动变换
            host.add(mesh);
          } else {
            mesh.updateMatrix();
            mesh.matrixAutoUpdate = false;
            mesh.matrixWorld.copy(mesh.matrix);
          }
          mesh.userData.feature = f;
          this._pickMeshes.push(mesh);
        };
        if (f.kind === 'cylinder' && f.r > 0 && Array.isArray(f.d) && Array.isArray(f.p)) {
          const len = Math.abs((f.s1 || 0) - (f.s0 || 0));
          if (len < 1e-9) continue;
          const d = new THREE.Vector3(f.d[0], f.d[1], f.d[2]);
          if (d.lengthSq() < 1e-14) continue;
          d.normalize();
          const p = new THREE.Vector3(f.p[0], f.p[1], f.p[2]);
          const mid = p.clone().addScaledVector(d, 0.5 * ((f.s0 || 0) + (f.s1 || 0)));
          const rad = f.r * 1.12 + 0.0004;
          const geom = new THREE.CylinderGeometry(rad, rad, len, 14, 1, true);
          const mesh = new THREE.Mesh(geom, this._pickMat);
          attach(mesh, mid, new THREE.Quaternion().setFromUnitVectors(Y, d));
        } else if (f.kind === 'sphere' && f.r > 0 && Array.isArray(f.c)) {
          const rad = Math.max(f.r * 1.10, f.r + 0.0005);
          const geom = new THREE.SphereGeometry(rad, 16, 12);
          const mesh = new THREE.Mesh(geom, this._pickMat);
          attach(mesh, new THREE.Vector3(f.c[0], f.c[1], f.c[2]), null);
        }
      }
    },

    pickFeatureAt(clientX, clientY) {
      if (!this._pickMeshes.length) return null;
      const rc = new THREE.Raycaster();
      rc.setFromCamera(this._ndcFromClient(clientX, clientY), this.camera);
      let hits = rc.intersectObjects(this._pickMeshes, false);
      if (!hits.length) return null;
      // 点选模式：只接受目标 Link 上、且符合当前运动副类型的特征面（其余面不响应）
      const pm = state.step && state.step.pick;
      if (pm) {
        const cfg = state.step.cfg;
        const j = cfg && cfg.joints ? cfg.joints[pm.jointIdx] : null;
        if (j) {
          const allowed = stepFeatureKindAllowed(j.type);
          hits = hits.filter((h) => {
            const f = h.object.userData.feature;
            return f && String(f.link) === String(pm.linkId) && allowed.includes(f.kind);
          });
          if (!hits.length) return null;
        }
      }
      // 同一条射线可能穿过多个同心/相邻面：选命中点最贴近其真实半径的特征面
      // hiddenBody：ready 阶段按刚体隐藏；step_config 阶段特征面位于 world 系，按所属 Link（组件整组隐藏）过滤
      const hiddenBody = (f) => {
        if (!f) return false;
        if (f.frame === 'body') return !!(this._hiddenBodyIds && this._hiddenBodyIds.has(String(f.body || f.link)));
        return !!(this._hiddenFeatLinks && this._hiddenFeatLinks.has(String(f.link)));
      };
      let best = null;
      let bestErr = Infinity;
      for (const h of hits.slice(0, 16)) {
        const f = h.object.userData.feature;
        if (!f) continue;
        // ready 阶段特征面挂在刚体网格下（局部坐标）：隐藏刚体的面不响应
        if (hiddenBody(f)) continue;
        let pt = h.point;
        if (f.frame === 'body' && h.object.parent) pt = h.object.parent.worldToLocal(h.point.clone());
        let err = 0;
        if (f.kind === 'cylinder' && Array.isArray(f.d) && Array.isArray(f.p)) {
          const d = f.d;
          const vx = pt.x - f.p[0], vy = pt.y - f.p[1], vz = pt.z - f.p[2];
          const proj = vx * d[0] + vy * d[1] + vz * d[2];
          const radial = Math.sqrt(Math.max(0, vx * vx + vy * vy + vz * vz - proj * proj));
          err = Math.abs(radial - f.r) / Math.max(f.r, 1e-4);
        } else if (f.kind === 'sphere' && Array.isArray(f.c)) {
          const rr = Math.hypot(pt.x - f.c[0], pt.y - f.c[1], pt.z - f.c[2]);
          err = Math.abs(rr - f.r) / Math.max(f.r, 1e-4);
        }
        if (err < bestErr - 0.02) {
          bestErr = err;
          best = f;
        }
      }
      if (best) return best;
      for (const h of hits) {
        const f = h.object.userData.feature;
        if (f && !hiddenBody(f)) return f;
      }
      return null;
    },

    pickBodyAt(clientX, clientY) {
      const meshes = [];
      for (const m of this.compMeshById.values()) if (m.visible) meshes.push(m);
      for (const m of this.meshById.values()) if (m.visible) meshes.push(m);
      if (!meshes.length) return null;
      const rc = new THREE.Raycaster();
      rc.setFromCamera(this._ndcFromClient(clientX, clientY), this.camera);
      const hits = rc.intersectObjects(meshes, false);
      return hits.length ? hits[0].object : null;
    },

    _onCanvasClick(ev) {
      const st = state.env && state.env.session;
      if (!st || (st.stage !== 'step_config' && st.stage !== 'ready')) return;
      if (state.presentation) return;
      // 3D 选平台（静平台 / 动平台）：只接受刚体 / Link 实体
      if (state.targetPick) {
        const hitPart = this.pickBodyAt(ev.clientX, ev.clientY);
        if (hitPart && typeof handleViewportTargetPickClick === 'function') handleViewportTargetPickClick(hitPart);
        else if (typeof notifyTargetPickMiss === 'function') notifyTargetPickMiss();
        return;
      }
      // 左键单击：零件（父/子 Link 或刚体）3D 点选模式优先
      if (state.pickPart) {
        const hitPart = this.pickBodyAt(ev.clientX, ev.clientY);
        if (hitPart && typeof handleViewportPartPickModeClick === 'function') handleViewportPartPickModeClick(hitPart);
        else if (typeof notifyPartPickMiss === 'function') notifyPartPickMiss();
        return;
      }
      const pm = state.step && state.step.pick;
      if (pm) {
        const feat = this.pickFeatureAt(ev.clientX, ev.clientY);
        if (feat && typeof handleViewportPickModeClick === 'function') handleViewportPickModeClick(feat);
        else if (typeof notifyPickModeMiss === 'function') notifyPickModeMiss();
        return;
      }
      const filt = state.pickFilter || 'any';
      if (filt === 'face') {
        // 仅面：只允许点选 BRep 特征面，不拾取实体
        const feat = this.pickFeatureAt(ev.clientX, ev.clientY);
        if (feat && typeof handleViewportFeaturePick === 'function') handleViewportFeaturePick(feat);
        else showToast('当前过滤器为「仅面」：未点中圆柱面 / 球面特征面（可切换为「仅体」或「无过滤器」）', 'err');
        return;
      }
      if (filt === 'body') {
        // 仅体：只允许点选 Link / 刚体，不拾取特征面
        const hit = this.pickBodyAt(ev.clientX, ev.clientY);
        if (hit && typeof handleViewportPartPick === 'function') handleViewportPartPick(hit);
        else showToast('当前过滤器为「仅体」：未点中模型实体（可切换过滤器或在模型树中选择）', 'err');
        return;
      }
      // 无过滤器：特征面优先，若未命中则选中实体
      const feat = this.pickFeatureAt(ev.clientX, ev.clientY);
      if (feat && typeof handleViewportFeaturePick === 'function') {
        if (handleViewportFeaturePick(feat)) return;
      }
      const hit = this.pickBodyAt(ev.clientX, ev.clientY);
      if (hit && typeof handleViewportPartPick === 'function') handleViewportPartPick(hit);
    },

    _onCanvasHover(ev) {
      const st = state.env && state.env.session;
      if (!st || (st.stage !== 'step_config' && st.stage !== 'ready') || state.presentation) {
        if (this._hoverFeat) {
          this._hoverFeat = null;
          this.setHoverFeature(null);
          this.renderer.domElement.style.cursor = '';
          if (typeof handleViewportFeatureHover === 'function') handleViewportFeatureHover(null, ev);
        }
        if (typeof bodyHoverContext === 'function' && bodyHoverContext()) handleViewportPartHover(null, null);
        return;
      }
      if (ev.buttons) return;
      const now = performance.now();
      if (now - this._lastHoverAt < 40) return;
      this._lastHoverAt = now;
      const filt = state.pickFilter || 'any';
      // 3D 选平台 / 父·子零件点选模式：悬停预高亮整块实体，不参与特征面拾取
      if (state.targetPick || state.pickPart) {
        if (this._hoverFeat) {
          this._hoverFeat = null;
          this.setHoverFeature(null);
        }
        const hitPart = this.pickBodyAt(ev.clientX, ev.clientY);
        this.renderer.domElement.style.cursor = hitPart ? 'pointer' : 'crosshair';
        if (typeof handleViewportPartHover === 'function') handleViewportPartHover(hitPart, ev);
        return;
      }
      // 仅体过滤器：只悬停高亮实体
      if (filt === 'body') {
        if (this._hoverFeat) {
          this._hoverFeat = null;
          this.setHoverFeature(null);
        }
        const hitPart = this.pickBodyAt(ev.clientX, ev.clientY);
        this.renderer.domElement.style.cursor = hitPart ? 'pointer' : 'crosshair';
        if (typeof handleViewportPartHover === 'function') handleViewportPartHover(hitPart, ev);
        return;
      }
      // 仅面 / 无过滤器：先拾取特征面
      const f = this._pickMeshes.length ? this.pickFeatureAt(ev.clientX, ev.clientY) : null;
      if (f !== this._hoverFeat) {
        this._hoverFeat = f;
        this.setHoverFeature(f);
      }
      if (f) {
        if (lastPartHoverKey && typeof handleViewportPartHover === 'function') handleViewportPartHover(null, null);
        this.renderer.domElement.style.cursor = 'pointer';
        if (typeof handleViewportFeatureHover === 'function') handleViewportFeatureHover(f, ev);
        return;
      }
      if (filt === 'face') {
        this.renderer.domElement.style.cursor = 'crosshair';
        if (typeof handleViewportFeatureHover === 'function') handleViewportFeatureHover(null, ev);
        if (typeof handleViewportPartHover === 'function') handleViewportPartHover(null, null);
        return;
      }
      // 无过滤器且未命中特征面：回退到实体悬停预高亮
      if (typeof handleViewportFeatureHover === 'function') handleViewportFeatureHover(null, ev);
      const hitPart = this.pickBodyAt(ev.clientX, ev.clientY);
      this.renderer.domElement.style.cursor = hitPart ? 'pointer' : 'crosshair';
      if (typeof handleViewportPartHover === 'function') handleViewportPartHover(hitPart, ev);
    },

    setHiddenComponents(ids) {
      this._hiddenCompIds = new Set(ids || []);
      this.applyVisibility();
    },

    setHiddenBodies(ids) {
      this._hiddenBodyIds = new Set(ids || []);
      this.applyVisibility();
    },

    // step_config 阶段：整组隐藏的 Link id 集合（其特征面不再响应拾取与悬停）
    setHiddenFeatureLinks(ids) {
      this._hiddenFeatLinks = new Set(ids || []);
    },

    setSelectionHighlight(opts) {
      const o = opts || {};
      this._selCompIds = new Set(o.compIds || []);
      this._selBodyIds = new Set(o.bodyIds || []);
      this._selColor = o.color || 0x38bdf8;
      this._selIntensity = o.intensity === undefined ? 0.55 : o.intensity;
      this._applySelectionGlow();
    },

    _applySelectionGlow() {
      for (const [cid, mesh] of this.compMeshById.entries()) {
        const mat = mesh.material;
        if (!mat || !mat.emissive) continue;
        const on = this._selCompIds.has(cid);
        mat.emissive.setHex(on ? this._selColor : 0x000000);
        mat.emissiveIntensity = on ? this._selIntensity : 1;
      }
      for (const [bid, mesh] of this.meshById.entries()) {
        const mat = mesh.material;
        if (!mat || !mat.emissive) continue;
        const on = this._selBodyIds.has(bid);
        mat.emissive.setHex(on ? this._selColor : 0x000000);
        mat.emissiveIntensity = on ? this._selIntensity : 1;
      }
    },

    buildFromStep(stepInfo) {
      this.sessionKey = 'step';
      this.bodyKey = '';
      this.meshById.clear();
      this.compMeshById.clear();
      this.clearGroup(this.bodyGroup);
      this._resetAttachedFeatureCaches();
      this.setFeatureHighlight([]);
      this.setHoverFeature(null);
      this.clearGroup(this.jointGroup);
      this.clearGroup(this.constraintGroup);
      this.clearGroup(this.axisGroup);
      this.clearGroup(this.trendGroup);
      this.clearGroup(this.wrenchGroup);
      this.clearGroup(this.targetGroup);
      this.jointMap.clear();
      this.jointSig = '';
      this.targetHolder = null;
      this.targetScale = 0;
      const comps = (stepInfo && stepInfo.components) || [];
      for (const c of comps) {
        const geom = this.buildGeometryFromPack(c);
        const col = new THREE.Color((c.color && c.color[0]) || 0.55, (c.color && c.color[1]) || 0.68, (c.color && c.color[2]) || 0.82);
        const mat = makeModelMaterial(col);
        const mesh = new THREE.Mesh(geom, mat);
        mesh.matrixAutoUpdate = false;
        mesh.frustumCulled = false;
        mesh.userData.compId = c.id;
        mesh.userData.compName = c.name || c.id;
        this.bodyGroup.add(mesh);
        this.compMeshById.set(c.id, mesh);
      }
      // 世界坐标已在顶点中：用单位 pose 计算包围盒
      const fakePoses = {};
      for (const c of comps) fakePoses[c.id] = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]];
      const tmpMap = new Map();
      for (let i = 0; i < comps.length; i++) tmpMap.set(comps[i].id, this.bodyGroup.children[i]);
      this.computeBoundsFromGeometries(tmpMap, fakePoses);
      this.setView('iso');
      this.lastState = null;
      this.lastAnalysis = null;
      this.applyVisibility();
      this._applySelectionGlow();
    },

    updateFromEnvelope(env) {
      const st = env.session;
      const an = env.analysis;
      this.lastState = st;
      this.lastAnalysis = an;
      if (this.featureGroup) this.setFeatureHighlight([]);
      if (this.featureHoverGroup) this.setHoverFeature(null);
      this.driverSet = new Set(st.drivers || []);
      this.jointNames = {};
      for (const j of st.joints || []) this.jointNames[j.id] = j.name;
      const key = st.session_id + '|' + st.bodies.map((b) => b.id + ':' + (b.mesh ? b.mesh.n_verts : 0)).join(',');
      if (this.sessionKey !== key) {
        this.sessionKey = key;
        this.bodyKey = key;
        this.rebuildBodies(st);
        this.targetHolder = null;
        this.targetScale = 0;
        this.clearGroup(this.targetGroup);
      }
      this.applyBodyPoses(st.body_poses);
      this.rebuildJoints(st);
      this.rebuildConstraints(an);
      this.rebuildAxes(an);
      this.setTrend(env.trend || null);
      this.setWrench(null);  // 位形/会话变化后外载箭头失效，需重新求解力矩
      this.applyVisibility();
      this._applySelectionGlow();
    },

    updateFromKinematics(st, opts) {
      // 实时拖动轻量刷新：仅更新刚体位姿与关节标记，不重建网格/约束/转轴
      this.lastState = st;
      if (this.wrenchGroup && this.wrenchGroup.children.length) this.clearGroup(this.wrenchGroup);
      this.applyBodyPoses(st.body_poses, opts);
      this.updateJoints(st, opts);
    },

    applyVisibility() {
      const s = state.show;
      if (!this.gridGroup) return;
      const pres = !!state.presentation;
      if (pres) {
        // 演示视图：只保留机构本体与淡网格，隐藏力线/关节箭头/转轴/标签/目标/趋势等叠加层
        this.gridGroup.visible = true;
        if (this.grid) this.grid.visible = true;
        if (this.axisOrigin) this.axisOrigin.visible = false;
        if (this.grid && this.grid.material) this.grid.material.opacity = 0.24;
      } else {
        this.gridGroup.visible = !!s.grid;
        if (this.grid) this.grid.visible = !!s.grid;
        if (this.axisOrigin) this.axisOrigin.visible = !!s.grid;
        if (this.grid && this.grid.material) this.grid.material.opacity = 0.55;
      }
      this.jointGroup.visible = !pres && !!s.joints;
      this.constraintGroup.visible = !pres && !!s.constraints;
      this.axisGroup.visible = !pres && !!s.axes;
      this.targetGroup.visible = !pres && !!s.target;
      this.trendGroup.visible = !pres && !!s.trend && !!($('chk-show-trend') && $('chk-show-trend').checked);
      this.wrenchGroup.visible = !pres && !!s.wrench;
      // 第二步：按 Link 可见性隐藏/显示组件或刚体（不干扰后续步骤）
      for (const [cid, mesh] of this.compMeshById.entries()) {
        mesh.visible = !this._hiddenCompIds.has(cid);
      }
      for (const [bid, mesh] of this.meshById.entries()) {
        const hasPose = !this.lastState || !this.lastState.body_poses || !!this.lastState.body_poses[bid];
        mesh.visible = hasPose && !this._hiddenBodyIds.has(bid);
      }
    },
  };

  // 按需渲染配套：任何会改动 3D 场景/位姿/可见性/高亮的 viewer 方法执行完毕后，自动置 _dirty=true，
  // 由主循环在下一帧统一重绘（无需在每个方法里逐个手写 requestRender，避免漏改导致画面不刷新）。
  (function installViewerDirtyHooks(v) {
    const NAMES = [
      'applyTheme', 'resize', 'setView', 'clearGroup', 'rebuildBodies', 'applyBodyPoses', '_stepSmooth',
      'updateJoints', '_buildJointObjects', '_applyJointFrames', 'rebuildJoints', 'rebuildConstraints',
      'rebuildAxes', 'setTrend', 'setWrench', 'setTargetPoseQuat', 'setTargetPose', 'setHoverFeature',
      'setFeatureHighlight', 'setFeaturePickables', 'setHiddenComponents', 'setHiddenBodies', 'setHiddenFeatureLinks',
      'setSelectionHighlight', '_applySelectionGlow', 'buildFromStep', 'updateFromEnvelope',
      'updateFromKinematics', 'applyVisibility',
    ];
    for (const n of NAMES) {
      const orig = v[n];
      if (typeof orig !== 'function') continue;
      v[n] = function dirtyHook(...args) {
        const r = orig.apply(this, args);
        this._dirty = true;
        return r;
      };
    }
  })(viewer);

  // ===========================================================================
  // 2. STEP 配置工作流
  // ===========================================================================
  function builderFromConfig(cfg) {
    // SI config -> 显示单位 builder
    const b = {
      name: cfg.name || '',
      template: cfg.template || '',
      links: (cfg.links || []).map((l) => ({
        id: String(l.id || ''), name: String(l.name || l.id || ''), components: (l.components || []).slice(),
        material: String(l.material || 'aluminum'), density: isNum(l.density_kg_m3) ? Number(l.density_kg_m3) : 2700,
        mass: isNum(l.mass_kg) && Number(l.mass_kg) > 0 ? Number(l.mass_kg) : null,
        collision_enabled: l.collision_enabled !== false,
        collision_approximation: String(l.collision_approximation || ''),
      })),
      joints: [],
      base: cfg.base || '',
      ee: cfg.ee || '',
      drivers: (cfg.drivers || []).slice(),
      physics: {
        collision_approximation: (cfg.physics && cfg.physics.collision_approximation) || 'convexHull',
        self_collision: !!(cfg.physics && cfg.physics.self_collision),
      },
    };
    for (const j of cfg.joints || []) {
      const type = j.type || 'revolute';
      const anchor = j.anchor || [0, 0, 0];
      const axis = j.axis || [0, 0, 1];
      let lo = null, hi = null;
      if (type === 'revolute') {
        if (isNum(j.lower)) lo = Number(j.lower) / DEG;
        if (isNum(j.upper)) hi = Number(j.upper) / DEG;
      } else if (type === 'prismatic') {
        if (isNum(j.lower)) lo = Number(j.lower) * 1000;
        if (isNum(j.upper)) hi = Number(j.upper) * 1000;
      }
      b.joints.push({
        id: String(j.id || ''),
        name: String(j.name || j.id || ''),
        type: type,
        parent: j.parent || '__world__',
        child: j.child || '',
        anchor_mm: [Number(anchor[0]) * 1000, Number(anchor[1]) * 1000, Number(anchor[2]) * 1000],
        axis: [Number(axis[0]), Number(axis[1]), Number(axis[2])],
        parent_fid: String(j.parent_fid || ''),
        child_fid: String(j.child_fid || ''),
        resolve_summary: String(j.resolve_summary || ''),
        resolve_error: '',
        lower: lo, upper: hi,
      });
    }
    return b;
  }

  function configFromBuilder(b) {
    const cfg = {
      name: b.name || 'step_model',
      links: (b.links || []).map((l) => {
        const lc = {
          id: l.id, name: l.name || l.id, components: (l.components || []).slice(),
          material: l.material || 'aluminum',
          density_kg_m3: isNum(l.density) && Number(l.density) > 0 ? Number(l.density) : (MATERIAL_DENSITY[l.material] || 2700),
          collision_enabled: l.collision_enabled !== false,
          collision_approximation: String(l.collision_approximation || ''),
        };
        // 质量覆盖：留空则按 体积×密度 自动计算；填写则显式覆盖质量并按比例缩放惯量
        if (l.mass !== null && l.mass !== undefined && String(l.mass).trim() !== '' && isNum(l.mass) && Number(l.mass) > 0) {
          lc.mass_kg = Number(l.mass);
        }
        return lc;
      }),
      joints: [],
      base: b.base || '',
      ee: b.ee || '',
      drivers: (b.drivers || []).slice(),
    };
    if (b.physics) {
      cfg.physics = {
        collision_approximation: b.physics.collision_approximation || 'convexHull',
        self_collision: !!b.physics.self_collision,
      };
    }
    if (b.template) cfg.template = b.template;
    for (const j of b.joints || []) {
      const type = j.type;
      const hasAnchor = Array.isArray(j.anchor_mm) && j.anchor_mm.length === 3 && j.anchor_mm.every((x) => isNum(x));
      const hasAxis = Array.isArray(j.axis) && j.axis.length === 3 && j.axis.every((x) => isNum(x));
      const jc = {
        id: j.id,
        name: j.name || j.id,
        type: type,
        parent: j.parent,
        child: j.child,
      };
      if (type === 'fixed') {
        jc.anchor = hasAnchor ? j.anchor_mm.map((x) => Number(x) / 1000) : [0, 0, 0];
        jc.axis = [0, 0, 1];
      } else if (hasAnchor) {
        jc.anchor = j.anchor_mm.map((x) => Number(x) / 1000);
        jc.axis = hasAxis ? j.axis.map((x) => Number(x)) : [0, 0, 1];
      } else {
        // 尚未通过特征面解析出几何：不伪造坐标，交给后端校验并提示选面
        jc.axis = hasAxis ? j.axis.map((x) => Number(x)) : [0, 0, 1];
      }
      if (type === 'fixed' || type === 'spherical') jc.axis = [0, 0, 1];
      if (type !== 'fixed' && Math.hypot(jc.axis[0], jc.axis[1], jc.axis[2]) < 1e-12) jc.axis = [0, 0, 1];
      if (j.parent_fid) jc.parent_fid = j.parent_fid;
      if (j.child_fid) jc.child_fid = j.child_fid;
      if (j.resolve_summary) jc.resolve_summary = j.resolve_summary;
      if (type === 'revolute') {
        jc.lower = isNum(j.lower) ? j.lower * DEG : null;
        jc.upper = isNum(j.upper) ? j.upper * DEG : null;
      } else if (type === 'prismatic') {
        jc.lower = isNum(j.lower) ? j.lower / 1000 : null;
        jc.upper = isNum(j.upper) ? j.upper / 1000 : null;
      }
      cfg.joints.push(jc);
    }
    return cfg;
  }

  function getStepCfg() {
    if (!state.step.cfg) {
      const info = state.step.info || {};
      state.step.cfg = {
        name: info.name || 'step_model', template: '', links: [], joints: [], base: '', ee: '', drivers: [],
        physics: { collision_approximation: 'convexHull', self_collision: false },
      };
    }
    return state.step.cfg;
  }

  function stepLinkOptions(cfg, selected, includeWorld) {
    const cur = selected === null || selected === undefined ? '' : String(selected);
    let html = `<option value="" ${cur === '' ? 'selected' : ''}>（请选择）</option>`;
    if (includeWorld) html += `<option value="__world__" ${cur === '__world__' ? 'selected' : ''}>__world__（固定到世界）</option>`;
    for (const l of cfg.links || []) {
      html += `<option value="${esc(l.id)}" ${String(l.id) === cur ? 'selected' : ''}>${esc(l.name || l.id)} [${esc(l.id)}]</option>`;
    }
    return html;
  }

  // ---------- 特征识别 · 运动副建议 ----------
  function stepLinkSig(cfg) {
    return (cfg.links || []).map((l) => l.id + '=' + (l.components || []).slice().sort().join('.')).join('|');
  }

  function stepFeatureById(fid) {
    if (!fid) return null;
    return (state.step.features || []).find((f) => f.fid === fid) || null;
  }

  function stepFeatureShort(f) {
    if (!f) return '';
    const comp = f.comp_name || f.comp_id || '?';
    // ready 阶段特征面坐标在所属刚体局部系（f.frame === 'body'），不显示装配系中点 / 球心，避免误读
    const bodyFrame = f.frame === 'body';
    if (f.kind === 'cylinder') {
      const base = `${comp} · 圆柱面 r=${fmtTrim(f.r_mm, 2)}mm · 长${fmtTrim(f.len_mm, 1)}mm`;
      if (bodyFrame) return base;
      const mid = (f.mid_mm || [0, 0, 0]).map((x) => fmtTrim(x, 1)).join(', ');
      return `${base} · 中点(${mid})mm`;
    }
    const base = `${comp} · 球面 R=${fmtTrim(f.r_mm, 2)}mm`;
    if (bodyFrame) return base;
    const ctr = (f.center_mm || [0, 0, 0]).map((x) => fmtTrim(x, 1)).join(', ');
    return `${base} · 球心(${ctr})mm`;
  }

  function stepFeatureKindAllowed(jtype) {
    if (jtype === 'revolute' || jtype === 'prismatic') return ['cylinder'];
    if (jtype === 'spherical') return ['sphere', 'cylinder'];
    return [];
  }

  function stepJointFeatureSelect(cfg, j, idx, role) {
    const linkId = role === 'parent' ? j.parent : j.child;
    const fid = (role === 'parent' ? j.parent_fid : j.child_fid) || '';
    const title = role === 'parent' ? '父 Link 面' : '子 Link 面';
    const pick = state.step.pick;
    const picking = !!(pick && pick.jointIdx === idx && pick.role === role);
    if (!linkId || linkId === '__world__') {
      return `<div class="face-box disabled">
        <div class="fb-head"><span class="fb-title">${title}</span></div>
        <div class="fb-val">${linkId === '__world__' ? '世界固定侧无需选面' : '请先选择 Link'}</div>
      </div>`;
    }
    const allowed = stepFeatureKindAllowed(j.type);
    const feats = (state.step.features || []).filter((f) => f.link === linkId && allowed.includes(f.kind));
    const f = stepFeatureById(fid);
    const valid = !!(f && feats.some((x) => x.fid === fid));
    const kindWord = j.type === 'spherical' ? '球面/圆柱面' : '圆柱面';
    let val = '';
    if (valid) val = `${f.kind === 'sphere' ? '球面' : '圆柱面'} · ${stepFeatureShort(f)}`;
    else if (fid) val = '⚠ 已选特征失效（Link 分组或运动副类型变化），请重新在模型上选面';
    else if (!state.step.featMeta) val = '正在识别特征面…';
    else if (!feats.length) val = `该 Link 未识别到可用${kindWord}（可调整 Link 分组后重新识别）`;
    else val = `未选择 · 共 ${feats.length} 个可用${kindWord}`;
    const canPick = feats.length > 0;
    const btnLabel = picking ? `点击模型上的${kindWord}…（取消）` : (valid ? `重新在模型上选${kindWord}` : `在模型上选${kindWord}`);
    return `<div class="face-box ${picking ? 'picking' : ''} ${valid ? 'ok' : ''}" data-face-box="${idx}:${role}">
      <div class="fb-head">
        <span class="fb-title">${title} · ${esc(linkNameOf(linkId))}</span>
        <button type="button" class="btn tiny ${picking ? 'primary' : ''}" data-face-pick="${idx}" data-face-role="${role}" ${canPick ? '' : 'disabled'} title="点击后进入点选模式，直接在 3D 模型上点击${kindWord}">${esc(btnLabel)}</button>
      </div>
      <div class="fb-val">${esc(val)}</div>
    </div>`;
  }

  function renderSuggestionUI() {
    const cfg = getStepCfg();
    const meta = state.step.featMeta;
    const sugs = state.step.suggestions || [];
    const badge = $('feat-badge');
    const summary = $('step-feature-summary');
    const host = $('step-suggestions');
    if (!host) return;
    if (!meta) {
      badge.textContent = '—';
      badge.className = 'badge gray';
      summary.textContent = '';
      host.innerHTML = '<div class="muted">尚未识别。上传 STEP 后会自动识别；调整组件→Link 分组后可点击「重新识别」。</div>';
      return;
    }
    const st = meta.stats || {};
    const linkName = (id) => {
      const l = (cfg.links || []).find((x) => x.id === id);
      return l ? (l.name || l.id) : id;
    };
    badge.textContent = sugs.length ? `${sugs.length} 条建议` : '无匹配';
    badge.className = 'badge ' + (sugs.length ? 'ok' : 'gray');
    let sum = `识别 <b>${st.n_links || 0}</b> 个 Link · 圆柱面组 <b>${st.n_cylinders || 0}</b> · 球面组 <b>${st.n_spheres || 0}</b> → 跨 Link 候选 <b>${st.n_matches || 0}</b> 条`;
    sum += `<br>上方关节卡片也可点击对应侧的「<b>在模型上选…</b>」按钮后，直接在 3D 模型上点击<b>圆柱面 / 球面</b>来定义运动副（无需输入坐标）。`;
    if (meta.suggested_base) sum += `<br>建议静平台：<b>${esc(linkName(meta.suggested_base))}</b>；建议动平台：<b>${esc(linkName(meta.suggested_ee || ''))}</b>`;
    summary.innerHTML = sum;

    if (!sugs.length) {
      host.innerHTML = '<div class="note-box">当前 Link 分组下没有找到共轴圆柱面 / 同心球面 / 球心-轴线匹配。仍可在上方关节卡片中点击「在模型上选…」按钮，直接在 3D 模型上选面定义运动副。</div>';
      return;
    }
    const typeOpts = [['revolute', '转动 revolute'], ['prismatic', '移动 prismatic'], ['spherical', '球副 spherical'], ['fixed', '固定 fixed']];
    const sugTypeShort = { revolute: '转动', prismatic: '移动', spherical: '球副', fixed: '固定' };
    const ui = stepUi();
    if (!(ui.sug >= 0 && ui.sug < sugs.length)) ui.sug = -1;
    let html = `<div class="pick-head"><span class="pick-title">匹配建议（${sugs.length}）</span><span class="pick-sub">勾选=待应用 · 点按钮看详情</span></div><div class="pick-list sug-list">`;
    sugs.forEach((sg, i) => {
      let ch = state.step.sugChoices[i];
      if (!ch) {
        ch = { checked: false, type: sg.type || 'revolute' };
        state.step.sugChoices[i] = ch;
      }
      const confPct = Math.round((sg.confidence || 0) * 100);
      const active = ui.sug === i;
      html += `<div class="sug-pick-row ${ch.checked ? '' : 'off'}">
        <input type="checkbox" data-sug-check="${i}" ${ch.checked ? 'checked' : ''} title="勾选后点击上方「应用勾选建议」">
        <button type="button" class="pick-btn ${active ? 'active' : ''}" data-pick-sug="${i}">
          <span class="pb-main">${esc(linkName(sg.parent))} ⇄ ${esc(linkName(sg.child))}</span>
          <span class="pb-meta">${esc(sugTypeShort[ch.type] || ch.type)} · ${confPct}%</span>
        </button>
      </div>`;
    });
    html += '</div>';
    if (ui.sug >= 0) {
      const i = ui.sug;
      const sg = sugs[i];
      const ch = state.step.sugChoices[i] || { checked: false, type: sg.type || 'revolute' };
      let sel = '';
      for (const [val, label] of typeOpts) sel += `<option value="${val}" ${ch.type === val ? 'selected' : ''}>${label}</option>`;
      const ev = sg.evidence || {};
      const confPct = Math.round((sg.confidence || 0) * 100);
      const confCls = (sg.confidence || 0) < 0.75 ? 'mid' : '';
      const pf = stepFeatureById(sg.parent_fid), cf = stepFeatureById(sg.child_fid);
      const faceTxt = (pf || cf)
        ? `${pf ? stepFeatureShort(pf) : '（无）'} ↔ ${cf ? stepFeatureShort(cf) : '（无）'}`
        : `${ev.comp_a_name || ev.comp_a || '?'} ↔ ${ev.comp_b_name || ev.comp_b || '?'}`;
      html += `<div class="pick-detail"><div class="sug-card ${ch.checked ? '' : 'off'}" data-sug-card="${i}">
        <div class="sug-head">
          <select data-sug-type="${i}">${sel}</select>
          <span class="sug-conf ${confCls}">置信度 ${confPct}%</span>
        </div>
        <div class="sug-title">${esc(linkName(sg.parent))} ⇄ ${esc(linkName(sg.child))}</div>
        <div class="sug-evidence">${esc(ev.label || '几何特征匹配')}</div>
        <div class="sug-meta">匹配面：${esc(faceTxt)}<br>坐标由所选面自动解析（只读，无需手填）</div>
      </div></div>`;
    } else {
      html += `<div class="pick-empty">点击上方建议按钮展开详情（可改运动副类型、查看匹配证据与面）。</div>`;
    }
    host.innerHTML = html;
  }

  let suggestTimer = null;
  function scheduleFeatureSuggest() {
    clearTimeout(suggestTimer);
    suggestTimer = setTimeout(() => { runFeatureSuggest(true); }, 240);
  }

  async function runFeatureSuggest(silent) {
    const s = sid();
    if (!s || !state.env || state.env.session.stage !== 'step_config') return;
    const cfg = configFromBuilder(getStepCfg());
    const seq = ++state.step.sugSeq;
    const btn = $('btn-detect-features');
    if (!silent) setBtnLoading(btn, true);
    try {
      const res = await apiPost('/api/step/suggest', { session_id: s, config: cfg });
      if (seq !== state.step.sugSeq || s !== sid()) return;
      state.step.suggestions = res.suggestions || [];
      state.step.sugChoices = {};
      stepUi().sug = -1;
      state.step.features = res.features || [];
      state.step.featMeta = {
        stats: res.stats || {}, suggested_base: res.suggested_base || '', suggested_ee: res.suggested_ee || '',
        link_names: res.link_names || {},
      };
      renderStepUI();
      if (!silent) {
        const n = state.step.suggestions.length;
        showToast(n ? `特征识别完成：${n} 条运动副建议` : '特征识别完成：当前分组下无匹配', n ? 'ok' : '');
      }
    } catch (err) {
      if (seq !== state.step.sugSeq) return;
      if (!silent) {
        setStepMsg('特征识别失败：' + esc(err.message), 'err');
        showToast('特征识别失败：' + err.message, 'err');
      }
    } finally {
      if (!silent) setBtnLoading(btn, false);
    }
  }

  async function resolveJointGeometry(idx, opts) {
    const cfg = getStepCfg();
    const j = cfg.joints[idx];
    const s = sid();
    if (!j || !s) return false;
    const quiet = !!(opts && opts.quiet);
    if (j.type === 'fixed') {
      j.resolve_error = '';
      j.resolve_summary = '固定副：无需选择圆柱面/球面。';
      return true;
    }
    const hasP = !!j.parent_fid, hasC = !!j.child_fid;
    if (!hasP && !hasC) {
      const hasAnchor = Array.isArray(j.anchor_mm) && j.anchor_mm.length === 3 && j.anchor_mm.every((x) => isNum(x));
      if (!hasAnchor) {
        j.resolve_summary = '';
        j.resolve_error = j.type === 'spherical' ? '请选择球面（或球面 + 圆柱面校验）' : '请选择圆柱面';
      } else {
        j.resolve_error = '';
        j.resolve_summary = '';
      }
      return false;
    }
    const seq = (j._resolveSeq = (j._resolveSeq || 0) + 1);
    j.resolve_error = '';
    j.anchor_mm = null;
    j.resolve_summary = '';
    try {
      const res = await apiPost('/api/step/resolve_joint', {
        session_id: s,
        config: configFromBuilder(cfg),
        joint: { type: j.type, parent: j.parent, child: j.child, parent_fid: j.parent_fid || '', child_fid: j.child_fid || '' },
      });
      if (seq !== (j._resolveSeq || 0) || cfg.joints[idx] !== j) return false;
      j.anchor_mm = (res.anchor || [0, 0, 0]).map((x) => Number(x) * 1000);
      j.axis = (res.axis || [0, 0, 1]).map((x) => Number(x));
      j.resolve_summary = String(res.summary || '');
      j.resolve_error = '';
      return true;
    } catch (err) {
      if (seq !== (j._resolveSeq || 0) || cfg.joints[idx] !== j) return false;
      j.resolve_error = err && err.message ? err.message : '面解析失败';
      if (!quiet) showToast('面解析失败：' + j.resolve_error, 'err');
      return false;
    }
  }

  function highlightJointFeatures(j) {
    if (!j || !viewer || !viewer.setFeatureHighlight) return;
    const feats = [];
    const pf = stepFeatureById(j.parent_fid), cf = stepFeatureById(j.child_fid);
    if (pf) feats.push({ f: pf, role: 'parent' });
    if (cf) feats.push({ f: cf, role: 'child' });
    viewer.setFeatureHighlight(feats);
  }

  // ===========================================================================
  // 2.5 第二步模型导航：模型树（Link→Joint）/ 特征面库 / 3D 直接选面
  // ===========================================================================
  const JOINT_TYPE_LABEL = { revolute: '转动副', prismatic: '移动副', spherical: '球副', fixed: '固定副' };
  const JOINT_TYPE_ICON = { revolute: '↻', prismatic: '⇄', spherical: '◉', fixed: '▣' };

  function cssEsc(v) {
    if (window.CSS && typeof window.CSS.escape === 'function') return window.CSS.escape(String(v));
    return String(v).replace(/["\\]/g, '\\$&');
  }
  function navNow() {
    if (!state.nav) state.nav = blankNav();
    return state.nav;
  }
  function stepJointNavId(j, idx) {
    return String((j && j.id) ? j.id : ('__idx_' + idx));
  }
  function activeStepJoint() {
    const nav = navNow();
    const cfg = getStepCfg();
    const aid = nav.activeJointId;
    if (!aid) return null;
    const idx = cfg.joints.findIndex((j, i) => stepJointNavId(j, i) === String(aid));
    if (idx < 0) return null;
    return { idx, raw: cfg.joints[idx], nid: stepJointNavId(cfg.joints[idx], idx), name: cfg.joints[idx].name || cfg.joints[idx].id || '运动副' };
  }
  function navModel(st) {
    if (!st) return { isStep: false, links: [], joints: [], base: '', ee: '', features: [], cfg: null };
    if (st.stage === 'step_config') {
      const cfg = getStepCfg();
      const links = (cfg.links || []).map((l) => ({ id: String(l.id), name: l.name || l.id, components: (l.components || []).slice(), raw: l }));
      const joints = (cfg.joints || []).map((j, idx) => ({
        idx, nid: stepJointNavId(j, idx), id: j.id || '', name: j.name || j.id || ('运动副 ' + (idx + 1)),
        type: j.type || 'revolute', parent: j.parent || '', child: j.child || '',
        isDriver: (cfg.drivers || []).includes(j.id),
        ok: j.type === 'fixed' ? (!!j.parent && !!j.child) : (Array.isArray(j.anchor_mm) && j.anchor_mm.length === 3 && !j.resolve_error),
        err: j.resolve_error || '', raw: j,
      }));
      return { isStep: true, links, joints, base: cfg.base || '', ee: cfg.ee || '', features: state.step.features || [], cfg };
    }
    const links = (st.bodies || []).map((b) => ({ id: String(b.id), name: b.name || b.id, components: [], raw: b }));
    const drivers = new Set(st.drivers || []);
    const joints = (st.joints || []).map((j, idx) => ({
      idx, nid: String(j.id), id: j.id, name: j.name || j.id, type: j.type || 'fixed',
      parent: j.body0 || '', child: j.body1 || '', isDriver: !!j.is_driver || drivers.has(j.id),
      ok: j.active !== false, err: j.active === false ? '未激活' : '', raw: j,
    }));
    // STEP 来源的模型进入 ready 阶段后仍保留 BRep 特征面（坐标已换算到所属刚体局部系，f.frame === 'body'）
    const readyFeats = (st.source_type === 'step' && Array.isArray(st.features)) ? st.features : [];
    return { isStep: false, isReadyFeats: readyFeats.length > 0, links, joints, base: st.base || '', ee: st.ee || '', features: readyFeats, cfg: null };
  }
  function validateNavSel(model) {
    const nav = navNow();
    if (nav.sel) {
      const kind = nav.sel.kind, id = String(nav.sel.id);
      let ok = false;
      if (kind === 'link') ok = model.links.some((l) => l.id === id);
      else if (kind === 'joint') ok = model.joints.some((j) => j.nid === id);
      else if (kind === 'feature') ok = (model.features || []).some((f) => f.fid === id);
      if (!ok) nav.sel = null;
    }
    if (model.isStep && nav.activeJointId && !model.joints.some((j) => j.nid === String(nav.activeJointId))) nav.activeJointId = '';
    if (!model.isStep && nav.activeJointId) nav.activeJointId = '';
  }
  function buildNavTree(model) {
    const map = new Map(model.links.map((l) => [l.id, l]));
    const inc = new Map();
    for (const l of model.links) inc.set(l.id, []);
    model.joints.forEach((j, ji) => {
      if (map.has(j.parent)) inc.get(j.parent).push(ji);
      if (map.has(j.child) && j.child !== j.parent) inc.get(j.child).push(ji);
    });
    const visited = new Set(), used = new Set(), roots = [];
    const makeJointNode = (j, depth, closure, target) => ({ kind: 'joint', joint: j, depth, closure, target, children: [] });
    function dfs(linkId, depth) {
      const node = { kind: 'link', link: map.get(linkId), depth, children: [] };
      for (const ji of inc.get(linkId) || []) {
        if (used.has(ji)) continue;
        const j = model.joints[ji];
        const other = j.parent === linkId ? j.child : j.parent;
        used.add(ji);
        if (!other || other === '__world__' || !map.has(other)) {
          node.children.push(makeJointNode(j, depth + 1, other === '__world__' ? 'world' : true, other));
        } else if (other === linkId) {
          node.children.push(makeJointNode(j, depth + 1, true, other));
        } else if (!visited.has(other)) {
          visited.add(other);
          const child = dfs(other, depth + 2);
          const jn = makeJointNode(j, depth + 1, false, other);
          jn.children.push(child);
          node.children.push(jn);
        } else {
          node.children.push(makeJointNode(j, depth + 1, true, other));
        }
      }
      return node;
    }
    let rootIds = [];
    if (map.has(model.base)) rootIds = [model.base];
    if (!rootIds.length && model.links.length) {
      const incoming = new Set();
      for (const j of model.joints) {
        if (map.has(j.parent) && map.has(j.child) && j.parent !== j.child) incoming.add(j.child);
      }
      const cand = model.links.filter((l) => !incoming.has(l.id)).map((l) => l.id);
      rootIds = cand.length ? cand : [model.links[0].id];
    }
    for (const rid of rootIds) {
      if (visited.has(rid)) continue;
      visited.add(rid);
      roots.push(dfs(rid, 0));
    }
    for (const l of model.links) {
      if (visited.has(l.id)) continue;
      visited.add(l.id);
      roots.push(dfs(l.id, 0));
    }
    const orphans = [];
    model.joints.forEach((j, ji) => { if (!used.has(ji)) orphans.push(makeJointNode(j, 0, true, '')); });
    return { roots, orphans };
  }

  function applyCardSelectionClasses() {
    const nav = navNow();
    const sel = nav.sel;
    document.querySelectorAll('#left-step .link-card, #left-step .joint-card, #left-configure-ready .rj-card').forEach((el) => el.classList.remove('selected'));
    document.querySelectorAll('#left-step .pick-btn[data-pick-link], #left-step .pick-btn[data-pick-joint]').forEach((el) => el.classList.remove('active'));
    if (!sel) return;
    if (sel.kind === 'link') {
      const c = document.querySelector(`#left-step .link-card[data-lid="${cssEsc(sel.id)}"]`);
      if (c) c.classList.add('selected');
      const bt = document.querySelector(`#left-step .pick-btn[data-pick-link="${cssEsc(sel.id)}"]`);
      if (bt) bt.classList.add('active');
    } else if (sel.kind === 'joint') {
      const c1 = document.querySelector(`#left-step .joint-card[data-jid="${cssEsc(sel.id)}"]`);
      if (c1) c1.classList.add('selected');
      const c2 = document.querySelector(`#left-configure-ready .rj-card[data-rj-id="${cssEsc(sel.id)}"]`);
      if (c2) c2.classList.add('selected');
      const bt = document.querySelector(`#left-step .pick-btn[data-pick-joint="${cssEsc(sel.id)}"]`);
      if (bt) bt.classList.add('active');
    }
  }

  function scrollLeftCard(kind, id, opts) {
    const st = state.env && state.env.session;
    if (!st) return;
    const o = opts || {};
    let el = null;
    if (st.stage === 'step_config') {
      if (kind === 'link') el = document.querySelector(`#left-step .link-card[data-lid="${cssEsc(id)}"]`);
      else if (kind === 'joint') el = document.querySelector(`#left-step .joint-card[data-jid="${cssEsc(id)}"]`);
    } else if (st.stage === 'ready' && kind === 'joint') {
      el = document.querySelector(`#left-configure-ready .rj-card[data-rj-id="${cssEsc(id)}"]`);
    }
    if (!el) return;
    try { el.scrollIntoView({ behavior: o.smooth === false ? 'auto' : 'smooth', block: 'center' }); }
    catch (_) { try { el.scrollIntoView(); } catch (__) {} }
    if (o.focus) {
      setTimeout(() => {
        const inp = el.querySelector('input[type="text"], input:not([type])');
        if (inp) { inp.focus(); if (inp.select) inp.select(); }
      }, 160);
    }
  }

  function applyNavHighlightToViewer() {
    const st = state.env && state.env.session;
    if (!st || !viewer || !viewer.setSelectionHighlight) return;
    const nav = navNow();
    const sel = nav.sel;
    if (st.stage === 'step_config') {
      const cfg = getStepCfg();
      if (!sel) {
        viewer.setSelectionHighlight({ compIds: [] });
        viewer.setFeatureHighlight([]);
        return;
      }
      if (sel.kind === 'link') {
        const l = cfg.links.find((x) => String(x.id) === String(sel.id));
        viewer.setFeatureHighlight([]);
        viewer.setSelectionHighlight({ compIds: l ? (l.components || []) : [], color: 0x38bdf8, intensity: 0.58 });
      } else if (sel.kind === 'joint') {
        const idx = cfg.joints.findIndex((j, i) => stepJointNavId(j, i) === String(sel.id));
        if (idx < 0) { viewer.setSelectionHighlight({ compIds: [] }); viewer.setFeatureHighlight([]); return; }
        const j = cfg.joints[idx];
        const pl = cfg.links.find((l) => String(l.id) === String(j.parent));
        const cl = cfg.links.find((l) => String(l.id) === String(j.child));
        viewer.setSelectionHighlight({ compIds: [...(pl ? pl.components || [] : []), ...(cl ? cl.components || [] : [])], color: 0xf59e0b, intensity: 0.42 });
        highlightJointFeatures(j);
      } else if (sel.kind === 'feature') {
        const f = stepFeatureById(sel.id);
        viewer.setFeatureHighlight(f ? [{ f, role: 'selected' }] : []);
        const l = f ? cfg.links.find((x) => String(x.id) === String(f.link)) : null;
        viewer.setSelectionHighlight({ compIds: l ? (l.components || []) : [], color: 0x38bdf8, intensity: 0.28 });
      }
    } else if (st.stage === 'ready') {
      if (!sel) { viewer.setSelectionHighlight({ bodyIds: [] }); viewer.setFeatureHighlight([]); return; }
      if (sel.kind === 'link') {
        viewer.setFeatureHighlight([]);
        viewer.setSelectionHighlight({ bodyIds: [sel.id], color: 0x38bdf8, intensity: 0.58 });
      } else if (sel.kind === 'joint') {
        viewer.setFeatureHighlight([]);
        const j = (st.joints || []).find((x) => String(x.id) === String(sel.id));
        const ids = j ? [j.body0, j.body1].filter((x) => x && x !== '__world__') : [];
        viewer.setSelectionHighlight({ bodyIds: ids, color: 0xf59e0b, intensity: 0.48 });
      } else if (sel.kind === 'feature') {
        const f = stepFeatureById(sel.id);
        viewer.setFeatureHighlight(f ? [{ f, role: 'selected' }] : []);
        const bid = f ? String(f.body || f.link || '') : '';
        viewer.setSelectionHighlight({ bodyIds: bid ? [bid] : [], color: 0x38bdf8, intensity: 0.28 });
      }
    }
  }

  function selectNavItem(kind, id, opts) {
    const o = opts || {};
    const nav = navNow();
    const idStr = id === undefined || id === null ? '' : String(id);
    if (state.step.pick && !(kind === 'joint' && idStr === state.step.pick.navId)) {
      state.step.pick = null;
      updatePickModeUI();
      if (viewer && viewer.setHoverFeature) viewer.setHoverFeature(null);
      if (viewer && viewer.renderer) viewer.renderer.domElement.style.cursor = '';
      hidePickTip();
    }
    if (state.pickPart && !(kind === 'joint' && idStr === String(state.pickPart.navId))) {
      cancelPartPick(true);
    }
    // STEP 配置阶段：左侧 Link / 运动副详情与模型树选择双向同步（树/3D 选中哪项，左侧按钮列表就展开哪项详情）
    const stStep = state.env && state.env.session && state.env.session.stage === 'step_config';
    const ui = stStep ? stepUi() : null;
    let uiChanged = false;
    if (ui && kind === 'link' && idStr && ui.link !== idStr) { ui.link = idStr; uiChanged = true; }
    if (ui && kind === 'joint' && idStr && ui.joint !== idStr) { ui.joint = idStr; uiChanged = true; }
    if (!kind || !idStr) {
      nav.sel = null;
    } else {
      if (nav.sel && nav.sel.kind === kind && nav.sel.id === idStr && !o.force) {
        if (kind === 'joint') nav.activeJointId = idStr;
        if (uiChanged) { renderStepUI(); applyCardSelectionClasses(); }
        return;
      }
      nav.sel = { kind, id: idStr };
      if (kind === 'joint') nav.activeJointId = idStr;
    }
    if (uiChanged) renderStepUI();
    renderTreePanel();
    applyCardSelectionClasses();
    // 第三 / 第四步时右侧导航面板隐藏（renderTreePanel 提前返回）→ 这里直接同步 3D 选中高亮
    if (state.wizard.step !== 'configure' && typeof applyNavHighlightToViewer === 'function') applyNavHighlightToViewer();
    if (o.scrollLeft && nav.sel) scrollLeftCard(nav.sel.kind, nav.sel.id, { focus: !!o.focus, smooth: o.smooth });
  }

  function featureBindCheck(j, f, role) {
    if (!j) return { ok: false, reason: '请先在模型树中选择一个运动副' };
    if (j.type === 'fixed') return { ok: false, reason: '固定副无需选择面' };
    const allowed = stepFeatureKindAllowed(j.type);
    if (!allowed.includes(f.kind)) {
      return { ok: false, reason: j.type === 'spherical' ? '球副需要选择球面（或圆柱面作轴线校验）' : '转动/移动副只能选择圆柱面' };
    }
    const lid = role === 'parent' ? j.parent : j.child;
    if (!lid) {
      return { ok: false, reason: role === 'parent' ? '尚未设置父 Link' : '尚未设置子 Link' };
    }
    if (lid === '__world__') {
      return { ok: false, reason: '父侧固定到世界，无需选面' };
    }
    if (String(f.link) !== String(lid)) {
      return { ok: false, reason: `该面属于「${f.link_name || f.link}」，不是${role === 'parent' ? '父' : '子'} Link` };
    }
    return { ok: true };
  }

  async function bindFeatureToStepJoint(j, role, f) {
    const cfg = getStepCfg();
    const idx = cfg.joints.indexOf(j);
    if (idx < 0) return;
    if (state.step.pick) {
      state.step.pick = null;
      if (typeof updatePickModeUI === 'function') updatePickModeUI();
      if (viewer && viewer.renderer) viewer.renderer.domElement.style.cursor = '';
    }
    const chk = featureBindCheck(j, f, role);
    if (!chk.ok) { showToast(chk.reason, 'err'); return; }
    const nav = navNow();
    const nid = stepJointNavId(j, idx);
    j[role + '_fid'] = f.fid;
    j.anchor_mm = null;
    j.axis = [0, 0, 1];
    j.resolve_summary = '';
    j.resolve_error = '';
    nav.sel = { kind: 'joint', id: nid };
    nav.activeJointId = nid;
    stepUi().joint = nid;
    renderStepUI();
    const ok = await resolveJointGeometry(idx, { quiet: true });
    if (getStepCfg().joints[idx] !== j) return;
    renderStepUI();
    applyCardSelectionClasses();
    scrollLeftCard('joint', nid, { smooth: false });
    if (ok && !j.resolve_error) showToast(`已绑定${role === 'parent' ? '父' : '子'}侧面到「${j.name || j.id}」：${stepFeatureShort(f)}`, 'ok');
    else showToast('面解析失败：' + (j.resolve_error || '请检查所选面'), 'err');
  }

  function linkNameOf(id) {
    if (!id) return '（未设置）';
    if (id === '__world__') return '世界 __world__';
    const cfg = getStepCfg();
    const l = (cfg.links || []).find((x) => String(x.id) === String(id));
    return l ? `${l.name || l.id} [${l.id}]` : String(id);
  }

  // ---------- 第二步：点选模式 / 悬停高亮同步 ----------
  let lastTreeHoverFid = '';
  let lastPartHoverKey = '';

  function clearTreeHoverClasses() {
    document.querySelectorAll('#tree-body .tree-row.hovering').forEach((el) => el.classList.remove('hovering'));
    lastTreeHoverFid = '';
  }

  function highlightTreeForFeature(f) {
    const fid = f ? f.fid : '';
    const linkId = f ? f.link : '';
    if (fid === lastTreeHoverFid) return;
    clearTreeHoverClasses();
    lastTreeHoverFid = fid;
    if (!fid) return;
    // 特征面页签中的对应特征行（若已展开）
    document.querySelectorAll('#tree-body .tree-row.t-feature').forEach((r) => {
      if (r.dataset.treeId === fid) r.classList.add('hovering');
    });
    // 结构树中的所属 Link 行（若当前打开模型树页签）
    if (linkId) {
      document.querySelectorAll('#tree-body .tree-row.t-link').forEach((r) => {
        if (String(r.dataset.treeId) === String(linkId)) r.classList.add('hovering');
      });
      // 特征面页签中的 Link 分组头（分组折叠时也能看到所属位置）
      document.querySelectorAll('#tree-body .tree-row.t-fgroup').forEach((r) => {
        if (r.dataset.treeToggle === 'F:' + linkId) r.classList.add('hovering');
      });
    }
  }

  function clearTreeHoverForList() {
    lastTreeHoverFid = '';
    clearTreeHoverClasses();
    if (viewer && viewer.setHoverFeature) viewer.setHoverFeature(null);
  }

  function updatePickModeUI() {
    const bar = $('pick-mode-bar'), txt = $('pick-mode-text');
    const p = state.step.pick;
    const pp = state.pickPart;
    const tp = state.targetPick;
    if (bar && txt) {
      if (tp) {
        const label = tp.target === 'base' ? '静平台' : '动平台';
        const stageWord = tp.stage === 'step_config' ? 'Link 零件' : '刚体';
        txt.innerHTML = `3D 选 <b>${label}</b>：点击 3D 模型上的 <b>${stageWord}</b>（绿色悬停高亮） · Esc/右键取消`;
        bar.classList.remove('hidden');
      } else if (pp) {
        const stageWord = pp.stage === 'step_config' ? '零件（Link）' : '刚体';
        const roleText = pp.role === 'parent'
          ? (pp.stage === 'step_config' ? '父 Link' : '父刚体')
          : (pp.stage === 'step_config' ? '子 Link' : '子刚体');
        txt.innerHTML = `<b>${esc(pp.jointName)}</b> · ${roleText}：点击 3D 模型上的 <b>${stageWord}</b>（绿色高亮） · Esc/右键取消`;
        bar.classList.remove('hidden');
      } else if (p) {
        const j = (getStepCfg().joints || [])[p.jointIdx];
        const kindWord = j && j.type === 'spherical' ? '球面/圆柱面' : '圆柱面';
        const roleText = p.role === 'parent' ? '父侧面' : '子侧面';
        txt.innerHTML = `<b>${esc(p.jointName)}</b> · ${roleText}：点击「${esc(linkNameOf(p.linkId))}」的 <b>${kindWord}</b>（绿色悬停） · Esc/右键取消`;
        bar.classList.remove('hidden');
      } else if (state.readyDraft && state.readyDraft.pickRole) {
        const d = state.readyDraft;
        const kindWord = d.type === 'spherical' ? '球面/圆柱面' : '圆柱面';
        const roleText = d.pickRole === 'parent' ? '父侧面' : '子侧面';
        const bid = d.pickRole === 'parent' ? d.parent : d.child;
        txt.innerHTML = `<b>新建运动副</b> · ${roleText}：点击「${esc(readyBodyName(state.env && state.env.session, bid))}」的 <b>${kindWord}</b>（绿色悬停） · Esc/右键取消`;
        bar.classList.remove('hidden');
      } else {
        bar.classList.add('hidden');
        txt.textContent = '';
      }
    }
    // 3D 零件点选按钮（STEP 父/子 Link）
    document.querySelectorAll('#left-step [data-part-pick]').forEach((btn) => {
      const idx = Number(btn.dataset.partPick);
      const role = btn.dataset.partRole;
      const on = !!(pp && pp.stage === 'step_config' && pp.jointIdx === idx && pp.role === role);
      btn.classList.toggle('primary', on);
      btn.textContent = on ? '点击模型中的零件…（取消）' : (role === 'parent' ? '在 3D 中选父 Link' : '在 3D 中选子 Link');
    });
    // 3D 零件点选按钮（ready 父/子刚体）
    document.querySelectorAll('#ready-joints-list [data-rj-part-pick]').forEach((btn) => {
      const card = btn.closest('[data-rj-card]');
      const jid = card ? card.dataset.rjId : '';
      const on = !!(pp && pp.stage === 'ready' && String(pp.jointId) === String(jid) && pp.role === btn.dataset.rjPartPick);
      btn.classList.toggle('primary', on);
      btn.textContent = on ? '点击模型中的刚体…（取消）' : (btn.dataset.rjPartPick === 'parent' ? '在 3D 中选父刚体' : '在 3D 中选子刚体');
    });
    // 3D 选择静平台 / 动平台按钮（STEP 与 ready 两套）
    const stNow = state.env && state.env.session;
    document.querySelectorAll('[data-target-pick]').forEach((btn) => {
      const target = btn.dataset.targetPick;
      const stage = btn.dataset.targetStage;
      const on = !!(tp && tp.stage === stage && tp.target === target);
      const label = target === 'base' ? '静平台' : '动平台';
      btn.classList.toggle('primary', on);
      btn.textContent = on ? `点击模型选${label}…（取消）` : `在 3D 中选${label}`;
      let hasCandidates = false;
      if (stNow && stNow.stage === stage) {
        hasCandidates = stage === 'step_config'
          ? !!((state.step.cfg && state.step.cfg.links) || []).some((l) => (l.components || []).length)
          : (stNow.bodies || []).length > 0;
      }
      btn.disabled = !hasCandidates;
    });
    // ready 阶段「新建运动副」草稿卡：选面 / 选刚体按钮状态
    const dNow = state.readyDraft;
    document.querySelectorAll('#ready-joints-list [data-rjd-face-pick]').forEach((btn) => {
      const role = btn.dataset.rjdFacePick;
      const on = !!(dNow && dNow.pickRole === role);
      btn.classList.toggle('primary', on);
      const box = btn.closest('.face-box');
      if (box) box.classList.toggle('picking', on);
      if (!dNow) return;
      const kindWord = dNow.type === 'spherical' ? '球面/圆柱面' : '圆柱面';
      const bid = role === 'parent' ? dNow.parent : dNow.child;
      const feats = readyBodyFeatures(stNow, bid, dNow.type);
      const fid = role === 'parent' ? dNow.parent_fid : dNow.child_fid;
      const has = !!(fid && feats.some((x) => String(x.fid) === String(fid)));
      btn.textContent = on ? `点击模型上的${kindWord}…（取消）` : (has ? `重新在模型上选${kindWord}` : `在模型上选${kindWord}`);
    });
    document.querySelectorAll('#ready-joints-list [data-rjd-part-pick]').forEach((btn) => {
      const on = !!(pp && pp.stage === 'ready' && String(pp.jointId) === '__draft__' && pp.role === btn.dataset.rjdPartPick);
      btn.classList.toggle('primary', on);
      btn.textContent = on ? '点击模型中的刚体…（取消）' : (btn.dataset.rjdPartPick === 'parent' ? '在 3D 中选父刚体' : '在 3D 中选子刚体');
    });
    const cfg = state.step.cfg;
    if (!cfg) return;
    document.querySelectorAll('#left-step [data-face-pick]').forEach((btn) => {
      const idx = Number(btn.dataset.facePick);
      const role = btn.dataset.faceRole;
      const j = (cfg.joints || [])[idx];
      const on = !!(p && p.jointIdx === idx && p.role === role);
      btn.classList.toggle('primary', on);
      const box = btn.closest('.face-box');
      if (box) box.classList.toggle('picking', on);
      if (!j) return;
      const fid = role === 'parent' ? j.parent_fid : j.child_fid;
      const has = !!(fid && stepFeatureById(fid));
      const kindWord = j.type === 'spherical' ? '球面/圆柱面' : '圆柱面';
      btn.textContent = on ? `点击模型上的${kindWord}…（取消）` : (has ? `重新在模型上选${kindWord}` : `在模型上选${kindWord}`);
    });
  }

  // ---------- 3D 选择过滤器（体 / 面）与静/动平台 3D 点选 ----------
  function normalizePickFilter(v) {
    return (v === 'body' || v === 'face') ? v : 'any';
  }

  // 当前阶段可拾取的 BRep 特征面：STEP 配置阶段 & ready 阶段（STEP 来源在 ready 保留特征面，坐标在刚体局部系）
  function pickableFeatures(st) {
    if (!st) return [];
    if (st.stage === 'step_config') return (state.step && state.step.features) || [];
    if (st.stage === 'ready') {
      if (Array.isArray(st.features) && st.features.length) return st.features;
      const sf = (state.step && state.step.features) || [];
      return sf.filter((f) => f && f.frame === 'body');
    }
    return [];
  }

  function updateSelFilterUI() {
    const sel = $('sel-filter');
    if (!sel) return;
    const st = state.env && state.env.session;
    const stage = st ? st.stage : '';
    const canPick = !!(st && (stage === 'step_config' || stage === 'ready'));
    // 仅面：STEP 配置阶段（特征面尚未识别也允许预选，与既有行为一致）；ready 阶段需该会话确实保留了特征面
    const canFace = !!(canPick && (stage === 'step_config' || pickableFeatures(st).length > 0));
    if (!canFace && (state.pickFilter || 'any') === 'face') state.pickFilter = 'any';
    if (!canPick && state.step && state.step.pick) cancelFacePick(true);
    sel.disabled = !canPick;
    const faceOpt = sel.querySelector('option[value="face"]');
    if (faceOpt) faceOpt.disabled = !canFace;
    if (sel.value !== state.pickFilter) sel.value = state.pickFilter;
    const row = $('sel-filter-row');
    if (row) {
      const f = state.pickFilter || 'any';
      row.dataset.filter = f;
      row.classList.toggle('active', f !== 'any');
      row.title = !canPick
        ? '导入模型后可启用选择过滤器'
        : (f === 'body' ? '当前过滤器：仅体 — 点击模型只选中 Link / 刚体并高亮'
          : f === 'face' ? '当前过滤器：仅面 — 点击模型只选中 BRep 特征面并高亮'
            : (canFace ? '选择过滤器：限制 3D 视口中可点击拾取的对象类型'
              : '选择过滤器：当前模型没有可拾取的 BRep 特征面（仅 STEP 导入的模型带圆柱面 / 球面特征）'));
    }
  }

  function setPickFilter(value, opts) {
    const o = opts || {};
    let v = normalizePickFilter(value);
    const st = state.env && state.env.session;
    const stage = st ? st.stage : '';
    const canFace = !!(st && (stage === 'step_config' || (stage === 'ready' && pickableFeatures(st).length > 0)));
    if (v === 'face' && !canFace) {
      if (!o.silent) {
        showToast(stage === 'ready'
          ? '当前模型没有可拾取的 BRep 特征面（仅 STEP 导入的模型保留圆柱面 / 球面特征）'
          : '当前阶段没有可拾取的 BRep 特征面（请先导入 STEP 模型）', 'err');
      }
      v = 'any';
    }
    state.pickFilter = v;
    if (v === 'face') {
      if (state.pickPart) cancelPartPick(true);
      if (state.targetPick) cancelTargetPick(true);
    } else if (v === 'body') {
      if (state.step && state.step.pick) cancelFacePick(true);
      if (state.readyDraft && state.readyDraft.pickRole) clearReadyDraftPick();
    } else if (state.readyDraft && state.readyDraft.pickRole) {
      clearReadyDraftPick();
    }
    lastPartHoverKey = '';
    if (viewer) {
      viewer._hoverFeat = null;
      if (viewer.setHoverFeature) viewer.setHoverFeature(null);
      if (viewer.renderer) viewer.renderer.domElement.style.cursor = '';
    }
    hidePickTip();
    if (!o.keepHighlight && typeof applyNavHighlightToViewer === 'function') applyNavHighlightToViewer();
    updateSelFilterUI();
    if (typeof updatePickModeUI === 'function') updatePickModeUI();
    if (!o.silent) {
      if (v === 'body') showToast('选择过滤器：仅体（Link / 刚体）— 3D 中点击只选中体并高亮', 'ok');
      else if (v === 'face') showToast('选择过滤器：仅面（圆柱面 / 球面）— 3D 中点击只选中特征面并高亮', 'ok');
      else showToast('选择过滤器：已关闭（体和面均可选择）');
    }
  }

  function bodyHoverContext() {
    const st = state.env && state.env.session;
    if (!st || (st.stage !== 'step_config' && st.stage !== 'ready')) return null;
    if (state.wizard.step === 'import' || state.presentation) return null;
    const pp = state.pickPart;
    if (pp) {
      const roleText = pp.role === 'parent'
        ? (pp.stage === 'step_config' ? '父 Link' : '父刚体')
        : (pp.stage === 'step_config' ? '子 Link' : '子刚体');
      return { mode: 'pickPart', roleText, action: `点击设为「${pp.jointName}」的${roleText}` };
    }
    const tp = state.targetPick;
    if (tp) {
      const label = tp.target === 'base' ? '静平台' : '动平台';
      return { mode: 'target', roleText: label, action: `点击设为${label}` };
    }
    const filt = state.pickFilter || 'any';
    if (filt === 'body') return { mode: 'select', roleText: '', action: '点击选中并高亮（过滤器：仅体）' };
    if (filt === 'any') return { mode: 'select', roleText: '', action: '点击选中并高亮' };
    return null;
  }

  function startTargetPick(stage, target) {
    const st = state.env && state.env.session;
    if (!st || st.stage !== stage || (stage !== 'step_config' && stage !== 'ready')) return;
    const tpNow = state.targetPick;
    if (tpNow && tpNow.stage === stage && tpNow.target === target) { cancelTargetPick(); return; }
    if (state.step && state.step.pick) cancelFacePick(true);
    if (state.pickPart) cancelPartPick(true);
    if (state.readyDraft && state.readyDraft.pickRole) clearReadyDraftPick();
    setPickFilter('body', { silent: true, keepHighlight: true });
    const label = target === 'base' ? '静平台' : '动平台';
    state.targetPick = { stage, target, label };
    lastPartHoverKey = '';
    updatePickModeUI();
    if (viewer && viewer.renderer && viewer.renderer.domElement) viewer.renderer.domElement.style.cursor = 'crosshair';
    const kindWord = stage === 'step_config' ? 'Link 零件' : '刚体';
    showToast(`3D 选${label}：请点击模型上的${kindWord}（绿色悬停高亮），Esc 或右键取消`, 'ok');
  }

  function cancelTargetPick(quiet) {
    if (!state.targetPick) return;
    state.targetPick = null;
    lastPartHoverKey = '';
    if (viewer && viewer.setHoverFeature) viewer.setHoverFeature(null);
    if (viewer && viewer.renderer) viewer.renderer.domElement.style.cursor = '';
    hidePickTip();
    if (typeof applyNavHighlightToViewer === 'function') applyNavHighlightToViewer();
    if (typeof updatePickModeUI === 'function') updatePickModeUI();
    if (!quiet) showToast('已取消 3D 选平台');
  }

  function notifyTargetPickMiss() {
    const tp = state.targetPick;
    if (!tp) return;
    const word = tp.stage === 'step_config' ? 'Link 零件' : '刚体';
    showToast(`未点中${word}：请点击 3D 模型实体（绿色悬停高亮）；Esc 或右键取消`, 'err');
  }

  function handleViewportTargetPickClick(mesh) {
    const tp = state.targetPick;
    if (!tp) return;
    const info = partInfoFromMesh(mesh);
    if (!info || info.stage !== tp.stage) { notifyTargetPickMiss(); return; }
    const label = tp.target === 'base' ? '静平台' : '动平台';
    if (tp.stage === 'step_config') {
      const cfg = getStepCfg();
      if (!info.link) {
        showToast(`组件「${info.compName}」尚未分配到 Link，请先在左侧「组件 → Link」分组`, 'err');
        return;
      }
      const lid = String(info.link.id);
      const otherKey = tp.target === 'base' ? 'ee' : 'base';
      if (cfg[otherKey] && String(cfg[otherKey]) === lid) {
        showToast('静平台与动平台不能是同一个 Link，请选择另一个零件', 'err');
        return;
      }
      state.targetPick = null;
      lastPartHoverKey = '';
      hidePickTip();
      if (viewer && viewer.renderer) viewer.renderer.domElement.style.cursor = '';
      cfg[tp.target] = info.link.id;
      const nav = navNow();
      nav.sel = { kind: 'link', id: lid };
      stepUi().link = lid;
      renderStepUI();
      const lname = info.link.name || info.link.id;
      showToast(`已通过 3D 选择将「${lname}」设为${label}`, 'ok');
    } else if (tp.stage === 'ready') {
      const st = state.env && state.env.session;
      if (!st || st.stage !== 'ready') { cancelTargetPick(true); return; }
      const bid = info.bodyId;
      if (!bid) { notifyTargetPickMiss(); return; }
      const otherId = tp.target === 'base' ? $('sel-ee').value : $('sel-base').value;
      if (String(otherId) === String(bid)) {
        showToast('静平台与动平台不能是同一个刚体，请选择另一个零件', 'err');
        return;
      }
      const sel = $(tp.target === 'base' ? 'sel-base' : 'sel-ee');
      if (!sel) { cancelTargetPick(true); return; }
      sel.value = String(bid);
      if (String(sel.value) !== String(bid)) {
        showToast('该刚体不在当前平台可选列表中', 'err');
        return;
      }
      const bname = info.name || bid;
      state.targetPick = null;
      lastPartHoverKey = '';
      hidePickTip();
      if (viewer && viewer.renderer) viewer.renderer.domElement.style.cursor = '';
      // 选中该刚体：模型蓝色高亮 + 模型树同步选中；随后自动重新映射平台
      selectNavItem('link', bid, { scrollLeft: false, force: true });
      showToast(`已通过 3D 选择将「${bname}」设为${label}，正在重新映射…`, 'ok');
      applyPlatforms($('btn-apply-platforms'));
    }
  }

  function startFacePick(idx, role) {
    const cfg = getStepCfg();
    const j = cfg.joints[idx];
    if (!j || j.type === 'fixed') return;
    if (state.pickPart) cancelPartPick(true);
    if (state.targetPick) cancelTargetPick(true);
    if (state.step.pick && state.step.pick.jointIdx === idx && state.step.pick.role === role) {
      cancelFacePick();
      return;
    }
    const linkId = role === 'parent' ? j.parent : j.child;
    if (!linkId || linkId === '__world__') {
      showToast('该侧是固定到世界的 Link，无需选面', 'err');
      return;
    }
    const allowed = stepFeatureKindAllowed(j.type);
    const cnt = (state.step.features || []).filter((f) => String(f.link) === String(linkId) && allowed.includes(f.kind)).length;
    if (!cnt) {
      showToast(`Link「${linkNameOf(linkId)}」上暂无可用的${j.type === 'spherical' ? '球面/圆柱面' : '圆柱面'}（请先重新识别特征面）`, 'err');
      return;
    }
    const nav = navNow();
    const nid = stepJointNavId(j, idx);
    // 面点选模式自动切到「仅面」过滤器，保证 3D 点击只拾取特征面
    setPickFilter('face', { silent: true, keepHighlight: true });
    state.step.pick = { jointIdx: idx, role, jointId: j.id || '', linkId, jointName: j.name || j.id || ('运动副 ' + (idx + 1)), navId: nid };
    // 选中该运动副（保留当前右侧页签，方便同时看特征面库/模型树）
    if (!(nav.sel && nav.sel.kind === 'joint' && nav.sel.id === nid)) nav.sel = { kind: 'joint', id: nid };
    nav.activeJointId = nid;
    stepUi().joint = nid;
    renderStepUI();
    scrollLeftCard('joint', nid, { smooth: false });
    viewer.setHoverFeature(null);
    const el = viewer.renderer && viewer.renderer.domElement;
    if (el) el.style.cursor = 'crosshair';
    showToast(`点选模式：请在 3D 模型上点击「${linkNameOf(linkId)}」的${j.type === 'spherical' ? '球面/圆柱面' : '圆柱面'}`, 'ok');
  }

  function cancelFacePick(quiet) {
    if (!state.step.pick) return;
    state.step.pick = null;
    updatePickModeUI();
    if (viewer && viewer.setHoverFeature) viewer.setHoverFeature(null);
    if (viewer && viewer.renderer) viewer.renderer.domElement.style.cursor = '';
    hidePickTip();
    if (!quiet) showToast('已取消点选');
  }

  function notifyPickModeMiss() {
    const p = state.step.pick;
    if (!p) return;
    const j = (getStepCfg().joints || [])[p.jointIdx];
    const kindWord = j && j.type === 'spherical' ? '球面/圆柱面' : '圆柱面';
    showToast(`未命中可绑定的面：请点击「${linkNameOf(p.linkId)}」上高亮的${kindWord}（Esc 取消点选）`, 'err');
  }

  function handleViewportPickModeClick(f) {
    const p = state.step.pick;
    if (!p || !f) return;
    const cfg = getStepCfg();
    const j = cfg.joints[p.jointIdx];
    if (!j) { cancelFacePick(true); return; }
    const linkId = p.role === 'parent' ? j.parent : j.child;
    if (String(f.link) !== String(linkId) || !stepFeatureKindAllowed(j.type).includes(f.kind)) {
      notifyPickModeMiss();
      return;
    }
    const role = p.role;
    state.step.pick = null;
    updatePickModeUI();
    if (viewer && viewer.setHoverFeature) viewer.setHoverFeature(null);
    highlightTreeForFeature(null);
    hidePickTip();
    bindFeatureToStepJoint(j, role, f);
  }

  function clearFacePickOnJointChange(idx) {
    if (state.step.pick && state.step.pick.jointIdx === idx) {
      state.step.pick = null;
      updatePickModeUI();
      if (viewer && viewer.setHoverFeature) viewer.setHoverFeature(null);
    }
  }

  function handleViewportFeaturePick(f) {
    const st = state.env && state.env.session;
    if (!st || !f) return false;
    if (st.stage === 'ready') {
      // ready 阶段「新建运动副」草稿：点选模式 —— 把点击的圆柱面 / 球面绑定为父/子侧面
      const d = state.readyDraft;
      if (d && d.pickRole) {
        const role = d.pickRole;
        const bodyId = role === 'parent' ? d.parent : d.child;
        const allowed = stepFeatureKindAllowed(d.type);
        if (String(f.body || f.link) !== String(bodyId) || !allowed.includes(f.kind)) {
          const kindWord = d.type === 'spherical' ? '球面/圆柱面' : '圆柱面';
          showToast(`未命中可绑定的面：请点击「${readyBodyName(st, bodyId)}」上的${kindWord}（Esc 取消点选）`, 'err');
          return true;
        }
        if (role === 'parent') d.parent_fid = f.fid; else d.child_fid = f.fid;
        d.pickRole = null;
        d.resolve = null;
        updatePickModeUI();
        if (viewer && viewer.setHoverFeature) viewer.setHoverFeature(null);
        if (viewer && viewer.renderer && viewer.renderer.domElement) viewer.renderer.domElement.style.cursor = '';
        hidePickTip();
        renderReadyJoints(st);
        resolveReadyDraft();
        const kindLabel = f.kind === 'sphere' ? '球面' : '圆柱面';
        showToast(`已选择${role === 'parent' ? '父' : '子'}侧面：${kindLabel} · ${stepFeatureShort(f)}`, 'ok');
        return true;
      }
      // ready（建模 / 仿真）阶段：选中并高亮特征面（坐标在所属刚体局部系，随刚体运动），不做运动副绑定
      selectNavItem('feature', f.fid, { scrollLeft: false });
      const kindLabel = f.kind === 'sphere' ? '球面' : '圆柱面';
      showToast(`已选中${kindLabel}：${stepFeatureShort(f)} · 所属刚体：${f.link_name || f.link}`, 'ok');
      return true;
    }
    if (st.stage !== 'step_config') return false;
    // 显式「仅面」过滤器：点击只选中并高亮特征面，不自动绑定到当前运动副（绑定请用「在模型上选…」）
    if ((state.pickFilter || 'any') === 'face' && !(state.step && state.step.pick)) {
      selectNavItem('feature', f.fid, { scrollLeft: false });
      return true;
    }
    const nav = navNow();
    const selJoint = (nav.sel && nav.sel.kind === 'joint') ? activeStepJoint() : null;
    if (selJoint && selJoint.raw.type !== 'fixed') {
      const j = selJoint.raw;
      const allowed = stepFeatureKindAllowed(j.type);
      if (!allowed.includes(f.kind)) {
        showToast(`当前「${selJoint.name}」是${JOINT_TYPE_LABEL[j.type] || j.type}，只能选择${j.type === 'spherical' ? '球面（或圆柱面作轴线校验）' : '圆柱面'}`, 'err');
        return true;
      }
      let role = '';
      if (String(f.link) === String(j.parent)) role = 'parent';
      else if (String(f.link) === String(j.child)) role = 'child';
      if (!role) {
        showToast(`所选面属于 Link「${f.link_name || f.link}」，不属于当前运动副的父/子 Link`, 'err');
        return true;
      }
      bindFeatureToStepJoint(j, role, f);
      if (viewer && viewer.setHoverFeature) viewer.setHoverFeature(null);
      highlightTreeForFeature(null);
      return true;
    }
    selectNavItem('feature', f.fid, { scrollLeft: false });
    return true;
  }

  function handleViewportPartPick(mesh) {
    const st = state.env && state.env.session;
    if (!st || !mesh) return;
    if (st.stage === 'step_config') {
      const cid = mesh.userData.compId;
      if (!cid) return;
      const cfg = getStepCfg();
      const l = (cfg.links || []).find((x) => (x.components || []).includes(cid));
      if (!l) { showToast(`组件「${mesh.userData.compName || cid}」尚未分配到 Link`, 'err'); return; }
      selectNavItem('link', l.id, { scrollLeft: true });
    } else if (st.stage === 'ready') {
      const bid = mesh.userData.bodyId;
      if (bid) selectNavItem('link', bid, { scrollLeft: false });
    }
  }

  // ===========================================================================
  // 第二步：父/子零件 3D 直接点选（STEP Link / ready 刚体）
  // ===========================================================================
  function partInfoFromMesh(mesh) {
    const st = state.env && state.env.session;
    if (!st || !mesh || !mesh.userData) return null;
    if (st.stage === 'step_config') {
      const cid = mesh.userData.compId;
      if (!cid) return null;
      const cfg = getStepCfg();
      const link = ((cfg && cfg.links) || []).find((x) => (x.components || []).includes(cid)) || null;
      return { stage: 'step_config', compId: cid, compName: mesh.userData.compName || cid, link };
    }
    if (st.stage === 'ready') {
      const bid = mesh.userData.bodyId;
      if (!bid) return null;
      const body = (st.bodies || []).find((x) => x.id === bid) || null;
      return { stage: 'ready', bodyId: bid, body, name: body ? (body.name || body.id) : bid };
    }
    return null;
  }

  function afterJointGeomEdit(idx) {
    const cur = getStepCfg().joints[idx];
    if (!cur) return;
    renderStepUI();
    resolveJointGeometry(idx, { quiet: true }).then(() => {
      if (getStepCfg().joints[idx] !== cur) return;
      renderStepUI();
      highlightJointFeatures(cur);
    }).catch(() => { renderStepUI(); });
  }

  function applyStepJointLinkChange(idx, role, value) {
    const cfg = getStepCfg();
    const j = cfg && cfg.joints ? cfg.joints[idx] : null;
    if (!j) return;
    j[role] = value;
    clearFacePickOnJointChange(idx);
    const key = role + '_fid';
    const fid = j[key];
    const feat = stepFeatureById(fid);
    if (fid && (!feat || String(feat.link) !== String(value))) j[key] = '';
    j.anchor_mm = null; j.resolve_summary = ''; j.resolve_error = '';
    const linkHint = stepJointLinkHint(j);
    if (linkHint) {
      j.resolve_error = linkHint;
      renderStepUI();
      viewer.setFeatureHighlight([]);
      return;
    }
    if (!j.parent_fid && !j.child_fid) {
      j.resolve_error = j.type === 'fixed' ? '' : stepJointFaceHint(j);
      renderStepUI();
      viewer.setFeatureHighlight([]);
      return;
    }
    afterJointGeomEdit(idx);
  }

  function startPartPickStep(idx, role) {
    const cfg = getStepCfg();
    const j = cfg && cfg.joints ? cfg.joints[idx] : null;
    if (!j) return;
    if (state.pickPart && state.pickPart.stage === 'step_config' && state.pickPart.jointIdx === idx && state.pickPart.role === role) {
      cancelPartPick();
      return;
    }
    if (state.step.pick) cancelFacePick(true);
    if (state.pickPart) cancelPartPick(true);
    if (state.targetPick) cancelTargetPick(true);
    setPickFilter('body', { silent: true, keepHighlight: true });
    const nav = navNow();
    const nid = stepJointNavId(j, idx);
    if (!(nav.sel && nav.sel.kind === 'joint' && nav.sel.id === nid)) nav.sel = { kind: 'joint', id: nid };
    nav.activeJointId = nid;
    stepUi().joint = nid;
    renderStepUI();
    scrollLeftCard('joint', nid, { smooth: false });
    state.pickPart = { stage: 'step_config', jointIdx: idx, role, jointName: j.name || j.id || ('运动副 ' + (idx + 1)), navId: nid };
    updatePickModeUI();
    if (viewer && viewer.setHoverFeature) viewer.setHoverFeature(null);
    if (viewer && viewer.renderer && viewer.renderer.domElement) viewer.renderer.domElement.style.cursor = 'crosshair';
    const roleText = role === 'parent' ? '父 Link' : '子 Link';
    showToast(`3D 选零件：请点击模型上的零件，设为「${state.pickPart.jointName}」的${roleText}`, 'ok');
  }

  function startReadyPartPick(jointId, role) {
    const st = state.env && state.env.session;
    if (!st || st.stage !== 'ready') return;
    const j = (st.joints || []).find((x) => String(x.id) === String(jointId));
    if (!j) return;
    if (state.pickPart && state.pickPart.stage === 'ready' && String(state.pickPart.jointId) === String(jointId) && state.pickPart.role === role) {
      cancelPartPick();
      return;
    }
    if (state.step.pick) cancelFacePick(true);
    if (state.pickPart) cancelPartPick(true);
    if (state.targetPick) cancelTargetPick(true);
    if (state.readyDraft && state.readyDraft.pickRole) clearReadyDraftPick();
    setPickFilter('body', { silent: true, keepHighlight: true });
    selectNavItem('joint', jointId, { scrollLeft: false });
    state.pickPart = { stage: 'ready', jointId: String(jointId), role, jointName: j.name || j.id, navId: String(jointId) };
    updatePickModeUI();
    if (viewer && viewer.setHoverFeature) viewer.setHoverFeature(null);
    if (viewer && viewer.renderer && viewer.renderer.domElement) viewer.renderer.domElement.style.cursor = 'crosshair';
    const roleText = role === 'parent' ? '父刚体' : '子刚体';
    showToast(`3D 选零件：请点击模型上的刚体，设为「${state.pickPart.jointName}」的${roleText}`, 'ok');
  }

  // ---------- ready 阶段：按特征面（圆柱面 / 球面）新建运动副 · 点选辅助 ----------
  function clearReadyDraftPick() {
    const d = state.readyDraft;
    if (!d || !d.pickRole) return;
    d.pickRole = null;
    if (viewer && viewer.setHoverFeature) viewer.setHoverFeature(null);
    if (viewer && viewer.renderer && viewer.renderer.domElement) viewer.renderer.domElement.style.cursor = '';
    hidePickTip();
  }

  function cancelReadyDraftFacePick(quiet) {
    const d = state.readyDraft;
    if (!d || !d.pickRole) return;
    clearReadyDraftPick();
    updatePickModeUI();
    const st = state.env && state.env.session;
    if (st && st.stage === 'ready') renderReadyJoints(st);
    if (!quiet) showToast('已取消点选');
  }

  function startReadyDraftFacePick(role) {
    const d = state.readyDraft;
    const st = state.env && state.env.session;
    if (!d || !st || st.stage !== 'ready') return;
    if (d.type === 'fixed') return;
    if (d.pickRole === role) { cancelReadyDraftFacePick(); return; }
    if (state.step.pick) cancelFacePick(true);
    if (state.pickPart) cancelPartPick(true);
    if (state.targetPick) cancelTargetPick(true);
    const bodyId = role === 'parent' ? d.parent : d.child;
    if (!bodyId || bodyId === '__world__') {
      showToast(bodyId === '__world__' ? '世界固定侧无需选面' : `请先选择${role === 'parent' ? '父' : '子'}刚体`, 'err');
      return;
    }
    const feats = readyBodyFeatures(st, bodyId, d.type);
    const kindWord = d.type === 'spherical' ? '球面/圆柱面' : '圆柱面';
    if (!feats.length) {
      showToast(`刚体「${readyBodyName(st, bodyId)}」上暂无可用的${kindWord}特征面`, 'err');
      return;
    }
    setPickFilter('face', { silent: true, keepHighlight: true });
    d.pickRole = role;
    renderReadyJoints(st);
    updatePickModeUI();
    if (viewer && viewer.setHoverFeature) viewer.setHoverFeature(null);
    if (viewer && viewer.renderer && viewer.renderer.domElement) viewer.renderer.domElement.style.cursor = 'crosshair';
    showToast(`点选模式：请在 3D 模型上点击「${readyBodyName(st, bodyId)}」的${kindWord}`, 'ok');
  }

  function startReadyDraftPartPick(role) {
    const st = state.env && state.env.session;
    const d = state.readyDraft;
    if (!st || st.stage !== 'ready' || !d) return;
    if (state.pickPart && state.pickPart.stage === 'ready' && String(state.pickPart.jointId) === '__draft__' && state.pickPart.role === role) {
      cancelPartPick();
      return;
    }
    if (state.step.pick) cancelFacePick(true);
    if (state.pickPart) cancelPartPick(true);
    if (state.targetPick) cancelTargetPick(true);
    if (d.pickRole) clearReadyDraftPick();
    setPickFilter('body', { silent: true, keepHighlight: true });
    state.pickPart = { stage: 'ready', jointId: '__draft__', role, jointName: '新建运动副', navId: '' };
    updatePickModeUI();
    if (viewer && viewer.setHoverFeature) viewer.setHoverFeature(null);
    if (viewer && viewer.renderer && viewer.renderer.domElement) viewer.renderer.domElement.style.cursor = 'crosshair';
    const roleText = role === 'parent' ? '父刚体' : '子刚体';
    showToast(`3D 选刚体：请点击模型上的刚体，设为「新建运动副」的${roleText}`, 'ok');
  }

  function cancelPartPick(quiet) {
    if (!state.pickPart) return;
    state.pickPart = null;
    lastPartHoverKey = '';
    if (viewer && viewer.setHoverFeature) viewer.setHoverFeature(null);
    if (viewer && viewer.renderer) viewer.renderer.domElement.style.cursor = '';
    hidePickTip();
    document.querySelectorAll('#tree-body .tree-row.hovering').forEach((r) => r.classList.remove('hovering'));
    if (typeof applyNavHighlightToViewer === 'function') applyNavHighlightToViewer();
    if (typeof updatePickModeUI === 'function') updatePickModeUI();
    if (!quiet) showToast('已取消 3D 选零件');
  }

  function notifyPartPickMiss() {
    const pp = state.pickPart;
    if (!pp) return;
    const roleText = pp.role === 'parent'
      ? (pp.stage === 'step_config' ? '父 Link' : '父刚体')
      : (pp.stage === 'step_config' ? '子 Link' : '子刚体');
    showToast(`未点中零件：请点击 3D 模型实体（绿色高亮）来选择${roleText}；Esc 或右键取消`, 'err');
  }

  function handleViewportPartHover(mesh, ev) {
    const ctx = bodyHoverContext();
    const tip = $('pick-tip');
    if (!ctx) return;
    if (!mesh || !ev) {
      if (lastPartHoverKey) {
        lastPartHoverKey = '';
        document.querySelectorAll('#tree-body .tree-row.hovering').forEach((r) => r.classList.remove('hovering'));
        if (typeof applyNavHighlightToViewer === 'function') applyNavHighlightToViewer();
      }
      if (tip) tip.classList.add('hidden');
      return;
    }
    const info = partInfoFromMesh(mesh);
    const key = info ? (info.stage === 'step_config' ? ('S:' + (info.link ? info.link.id : ('C:' + info.compId))) : ('R:' + info.bodyId)) : '';
    if (key !== lastPartHoverKey) {
      lastPartHoverKey = key;
      document.querySelectorAll('#tree-body .tree-row.hovering').forEach((r) => r.classList.remove('hovering'));
      if (info && info.stage === 'step_config' && info.link) {
        viewer.setSelectionHighlight({ compIds: info.link.components || [], color: 0x4ade80, intensity: 0.46 });
        document.querySelectorAll('#tree-body .tree-row.t-link').forEach((r) => {
          if (String(r.dataset.treeId) === String(info.link.id)) r.classList.add('hovering');
        });
      } else if (info && info.stage === 'ready' && info.bodyId) {
        viewer.setSelectionHighlight({ bodyIds: [info.bodyId], color: 0x4ade80, intensity: 0.46 });
        document.querySelectorAll('#tree-body .tree-row.t-link').forEach((r) => {
          if (String(r.dataset.treeId) === String(info.bodyId)) r.classList.add('hovering');
        });
      } else if (typeof applyNavHighlightToViewer === 'function') {
        applyNavHighlightToViewer();
      }
    }
    if (!tip) return;
    if (!info) { tip.classList.add('hidden'); return; }
    if (info.stage === 'step_config') {
      if (info.link) {
        const l = info.link;
        tip.innerHTML = `<div><b>Link</b> · ${esc(l.name || l.id)} <small>[${esc(l.id)}]</small></div><div class="pt-sub">组件：${esc(info.compName)} · ${esc(ctx.action)}</div>`;
      } else {
        tip.innerHTML = `<div><b>组件</b> · ${esc(info.compName)}</div><div class="pt-sub">尚未分配到 Link（请先在左侧「组件 → Link」分组）</div>`;
      }
    } else {
      const b = info.body || {};
      tip.innerHTML = `<div><b>刚体</b> · ${esc(b.name || info.bodyId)} <small>[${esc(String(info.bodyId).split('/').pop())}]</small></div><div class="pt-sub">${esc(ctx.action)}</div>`;
    }
    tip.classList.remove('hidden');
    const wrap = $('viewport-wrap');
    if (!wrap) return;
    const rect = wrap.getBoundingClientRect();
    const w = tip.offsetWidth || 240, h = tip.offsetHeight || 44;
    let left = ev.clientX - rect.left + 14;
    let top = ev.clientY - rect.top + 14;
    if (left + w > rect.width - 8) left = Math.max(8, rect.width - w - 8);
    if (top + h > rect.height - 8) top = Math.max(8, ev.clientY - rect.top - h - 10);
    tip.style.left = left + 'px';
    tip.style.top = top + 'px';
  }

  function handleViewportPartPickModeClick(mesh) {
    const pp = state.pickPart;
    if (!pp) return;
    const info = partInfoFromMesh(mesh);
    if (!info) { notifyPartPickMiss(); return; }
    if (pp.stage === 'step_config') {
      const cfg = getStepCfg();
      const j = cfg && cfg.joints ? cfg.joints[pp.jointIdx] : null;
      if (!j) { cancelPartPick(true); return; }
      if (!info.link) {
        showToast(`组件「${info.compName}」尚未分配到 Link，请先在左侧「组件 → Link」分组`, 'err');
        return;
      }
      const other = pp.role === 'parent' ? j.child : j.parent;
      if (String(other) === String(info.link.id)) {
        showToast('父 Link 与子 Link 不能是同一个零件，请选择另一个零件', 'err');
        return;
      }
      const jname = j.name || j.id || ('运动副 ' + (pp.jointIdx + 1));
      const roleText = pp.role === 'parent' ? '父 Link' : '子 Link';
      state.pickPart = null;
      lastPartHoverKey = '';
      document.querySelectorAll('#tree-body .tree-row.hovering').forEach((r) => r.classList.remove('hovering'));
      hidePickTip();
      if (viewer && viewer.renderer) viewer.renderer.domElement.style.cursor = '';
      const lname = info.link.name || info.link.id;
      applyStepJointLinkChange(pp.jointIdx, pp.role, info.link.id);
      updatePickModeUI();
      showToast(`已将「${jname}」的${roleText} 设为「${lname}」`, 'ok');
    } else if (pp.stage === 'ready') {
      const st = state.env && state.env.session;
      if (String(pp.jointId) === '__draft__') {
        const d = state.readyDraft;
        if (!st || !d) { cancelPartPick(true); return; }
        const bid = info.bodyId;
        if (!bid) { notifyPartPickMiss(); return; }
        const other = pp.role === 'parent' ? d.child : d.parent;
        if (String(other) === String(bid)) {
          showToast('父刚体与子刚体不能是同一个刚体，请选择另一个零件', 'err');
          return;
        }
        if (pp.role === 'parent') {
          if (String(d.parent) !== String(bid)) d.parent_fid = '';
          d.parent = String(bid);
        } else {
          if (String(d.child) !== String(bid)) d.child_fid = '';
          d.child = String(bid);
        }
        d.pickRole = null;
        d.resolve = null;
        state.pickPart = null;
        lastPartHoverKey = '';
        document.querySelectorAll('#tree-body .tree-row.hovering').forEach((r) => r.classList.remove('hovering'));
        hidePickTip();
        if (viewer && viewer.renderer) viewer.renderer.domElement.style.cursor = '';
        if (typeof applyNavHighlightToViewer === 'function') applyNavHighlightToViewer();
        updatePickModeUI();
        renderReadyJoints(st);
        resolveReadyDraft();
        const bname = info.body ? (info.body.name || info.body.id) : bid;
        showToast(`已将「新建运动副」的${pp.role === 'parent' ? '父刚体' : '子刚体'} 设为「${bname}」`, 'ok');
        return;
      }
      const j = st ? (st.joints || []).find((x) => String(x.id) === String(pp.jointId)) : null;
      if (!j) { cancelPartPick(true); return; }
      const bid = info.bodyId;
      if (!bid) { notifyPartPickMiss(); return; }
      const card = Array.from(document.querySelectorAll('#ready-joints-list [data-rj-card]')).find((c) => String(c.dataset.rjId) === String(pp.jointId));
      if (!card) { cancelPartPick(true); return; }
      const sel = card.querySelector(pp.role === 'parent' ? 'select[data-rj-parent]' : 'select[data-rj-child]');
      const otherSel = card.querySelector(pp.role === 'parent' ? 'select[data-rj-child]' : 'select[data-rj-parent]');
      if (!sel) { cancelPartPick(true); return; }
      if (otherSel && String(otherSel.value) === String(bid)) {
        showToast('父刚体与子刚体不能是同一个刚体，请选择另一个零件', 'err');
        return;
      }
      sel.value = String(bid);
      if (String(sel.value) !== String(bid)) {
        showToast('该刚体不在当前运动副可选列表中', 'err');
        return;
      }
      const body = info.body;
      const bname = body ? (body.name || body.id) : bid;
      const roleText = pp.role === 'parent' ? '父刚体' : '子刚体';
      const jname = pp.jointName || j.name || j.id;
      state.pickPart = null;
      lastPartHoverKey = '';
      document.querySelectorAll('#tree-body .tree-row.hovering').forEach((r) => r.classList.remove('hovering'));
      hidePickTip();
      if (viewer && viewer.renderer) viewer.renderer.domElement.style.cursor = '';
      if (typeof applyNavHighlightToViewer === 'function') applyNavHighlightToViewer();
      updatePickModeUI();
      showToast(`已将「${jname}」的${roleText} 设为「${bname}」（点击「应用运动副修改」后生效）`, 'ok');
    }
  }

  function hidePickTip() {
    const tip = $('pick-tip');
    if (tip) tip.classList.add('hidden');
    lastTreeHoverFid = '';
    clearTreeHoverClasses();
  }

  function handleViewportFeatureHover(f, ev) {
    const tip = $('pick-tip');
    if (!tip) return;
    const st = state.env && state.env.session;
    if (!f || !ev || !st || (st.stage !== 'step_config' && st.stage !== 'ready')) {
      tip.classList.add('hidden');
      highlightTreeForFeature(null);
      return;
    }
    // 3D 悬停 → 右侧特征面列表行 / 模型树 Link 行同步高亮
    highlightTreeForFeature(f);
    if (st.stage === 'ready') {
      // ready（建模 / 仿真）阶段：特征面属于某个刚体（局部坐标随刚体运动），只做选中 / 高亮说明
      const kindLabelR = f.kind === 'sphere' ? '球面' : '圆柱面';
      let extraR = (state.pickFilter || 'any') === 'face'
        ? '点击选中并高亮该特征面（过滤器：仅面）'
        : '点击选中并高亮该特征面';
      const d = state.readyDraft;
      if (d && d.pickRole) {
        const bodyId = d.pickRole === 'parent' ? d.parent : d.child;
        const okKindR = stepFeatureKindAllowed(d.type).includes(f.kind);
        const okBodyR = String(f.body || f.link) === String(bodyId);
        if (!okBodyR) extraR = `该面不属于「${readyBodyName(st, bodyId)}」`;
        else if (!okKindR) extraR = `当前需要${d.type === 'spherical' ? '球面或圆柱面（校验）' : '圆柱面'}`;
        else extraR = `点击绑定为「新建运动副」的${d.pickRole === 'parent' ? '父侧面' : '子侧面'}`;
      }
      tip.innerHTML = `<div><b>${esc(kindLabelR)}</b> · ${esc(stepFeatureShort(f))}</div><div class="pt-sub">刚体：${esc(f.link_name || f.link)} · ${esc(extraR)}</div>`;
    } else {
      const nav = navNow();
      let extra = '点击选中特征面查看几何；先在模型树选中运动副后可直接在 3D 绑定';
      const pm = state.step.pick;
      const selJoint = (nav.sel && nav.sel.kind === 'joint') ? activeStepJoint() : null;
      if (pm) {
        const roleText = pm.role === 'parent' ? '父侧面' : '子侧面';
        const j = (getStepCfg().joints || [])[pm.jointIdx];
        if (j && !stepFeatureKindAllowed(j.type).includes(f.kind)) extra = `当前需要${j.type === 'spherical' ? '球面或圆柱面（校验）' : '圆柱面'}`;
        else extra = `点击绑定为「${pm.jointName}」的${roleText}`;
      } else if ((state.pickFilter || 'any') === 'face') {
        extra = '点击选中并高亮该特征面（过滤器：仅面）';
      } else if (selJoint) {
        const j = selJoint.raw;
        if (j.type === 'fixed') extra = '固定副无需选择面';
        else if (!stepFeatureKindAllowed(j.type).includes(f.kind)) extra = `当前「${selJoint.name}」需要${j.type === 'spherical' ? '球面或圆柱面（校验）' : '圆柱面'}`;
        else if (String(f.link) === String(j.parent)) extra = `点击绑定为「${selJoint.name}」的父侧面`;
        else if (String(f.link) === String(j.child)) extra = `点击绑定为「${selJoint.name}」的子侧面`;
        else extra = '该面不属于当前运动副的父/子 Link';
      }
      const kindLabel = f.kind === 'sphere' ? '球面' : '圆柱面';
      tip.innerHTML = `<div><b>${esc(kindLabel)}</b> · ${esc(stepFeatureShort(f))}</div><div class="pt-sub">Link：${esc(f.link_name || f.link)} · ${esc(extra)}</div>`;
    }
    tip.classList.remove('hidden');
    const wrap = $('viewport-wrap');
    const rect = wrap.getBoundingClientRect();
    const w = tip.offsetWidth || 240, h = tip.offsetHeight || 44;
    let left = ev.clientX - rect.left + 14;
    let top = ev.clientY - rect.top + 14;
    if (left + w > rect.width - 8) left = Math.max(8, rect.width - w - 8);
    if (top + h > rect.height - 8) top = Math.max(8, ev.clientY - rect.top - h - 10);
    tip.style.left = left + 'px';
    tip.style.top = top + 'px';
  }

  function renderNavLinkRow(node, model, nav, filter, linkName) {
    const l = node.link;
    const hasKids = node.children && node.children.length;
    const key = 'L:' + l.id;
    const col = !filter && !!nav.collapsed[key];
    const hidden = model.isStep
      ? (l.components.length > 0 && l.components.every((cid) => nav.hiddenComps.has(cid)))
      : nav.hiddenBodies.has(l.id);
    const selFeat = (nav.sel && nav.sel.kind === 'feature') ? stepFeatureById(nav.sel.id) : null;
    const active = (nav.sel && nav.sel.kind === 'link' && nav.sel.id === l.id) || !!(selFeat && String(selFeat.link) === String(l.id));
    let badges = '';
    if (model.base === l.id) badges += '<span class="tbadge base">静</span>';
    if (model.ee === l.id) badges += '<span class="tbadge ee">动</span>';
    if (model.isStep) badges += `<span class="tbadge">${l.components.length}件</span>`;
    const eye = model.isStep
      ? `<button class="tree-eye" data-tree-eye-link="${esc(l.id)}" title="${hidden ? '显示' : '隐藏'}该 Link">${hidden ? '◌' : '◉'}</button>`
      : `<button class="tree-eye" data-tree-eye-body="${esc(l.id)}" title="${hidden ? '显示' : '隐藏'}该刚体">${hidden ? '◌' : '◉'}</button>`;
    let html = `<div class="tree-row t-link ${active ? 'active' : ''} ${hidden ? 'off' : ''}" data-tree-kind="link" data-tree-id="${esc(l.id)}" style="--d:${node.depth}">
      ${hasKids ? `<button class="tree-tw" data-tree-toggle="${esc(key)}" title="折叠/展开">${col ? '▸' : '▾'}</button>` : '<span class="tree-tw"></span>'}
      <span class="tree-ico link-ico">▣</span>
      <span class="tree-label" title="${esc(l.name)} [${esc(l.id)}]">${esc(l.name)}<small>[${esc(l.id)}]</small></span>
      <span class="tree-badges">${badges}</span>
      ${eye}
    </div>`;
    if (!col) {
      for (const ch of node.children || []) html += renderNavJointRow(ch, model, nav, filter);
    }
    return html;
  }

  function renderNavJointRow(node, model, nav, filter, linkNameFn) {
    const j = node.joint;
    const active = nav.sel && nav.sel.kind === 'joint' && nav.sel.id === j.nid;
    const typeLabel = JOINT_TYPE_LABEL[j.type] || j.type;
    const ln = linkNameFn || linkNameOf;
    let sub = typeLabel;
    if (node.closure === 'world') sub += ' · 接世界';
    else if (node.closure && node.target) sub += ' · 闭环→' + shortName(node.target, ln);
    let badges = '';
    if (j.isDriver) badges += '<span class="tbadge drv">驱动</span>';
    if (node.closure === 'world') badges += '<span class="tbadge">世界</span>';
    else if (node.closure) badges += '<span class="tbadge loop">闭环</span>';
    badges += j.ok
      ? '<span class="tbadge okmark" title="几何已解析">✓</span>'
      : `<span class="tbadge warnmark" title="${esc(j.err || '未完成解析')}">⚠</span>`;
    let html = `<div class="tree-row t-joint type-${esc(j.type)} ${active ? 'active' : ''}" data-tree-kind="joint" data-tree-id="${esc(j.nid)}" style="--d:${node.depth}" title="${esc(j.name)} [${esc(j.id)}] · ${esc(typeLabel)}">
      <span class="tree-tw"></span>
      <span class="tree-ico joint-ico type-${esc(j.type)}">${JOINT_TYPE_ICON[j.type] || '●'}</span>
      <span class="tree-label">${esc(j.name)}<span class="tree-sub">${esc(sub)}</span></span>
      <span class="tree-badges">${badges}</span>
    </div>`;
    for (const ch of node.children || []) {
      if (ch.kind === 'link') html += renderNavLinkRow(ch, model, nav, filter, linkNameFn);
    }
    return html;
  }
  function shortName(id, fn) {
    const s = fn ? fn(id) : linkNameOf(id);
    return s.length > 18 ? s.slice(0, 17) + '…' : s;
  }

  function renderNavStructure(model, filter) {
    const nav = navNow();
    const tree = buildNavTree(model);
    const linkMap = new Map(model.links.map((l) => [l.id, l]));
    const ln = (id) => {
      if (id === '__world__') return '世界 __world__';
      const l = linkMap.get(String(id));
      return l ? `${l.name} [${l.id}]` : String(id || '');
    };
    const qt = filter.trim().toLowerCase();
    const has = (s) => String(s || '').toLowerCase().includes(qt);
    function jointNodeMatches(node) {
      if (!qt) return true;
      const j = node.joint;
      if (has(j.name) || has(j.id) || has(j.type) || has(JOINT_TYPE_LABEL[j.type])) return true;
      return node.children.some((c) => (c.kind === 'link' ? linkNodeMatches(c) : false));
    }
    function linkNodeMatches(node) {
      if (!qt) return true;
      if (has(node.link.name) || has(node.link.id)) return true;
      return node.children.some((c) => jointNodeMatches(c));
    }
    function filterJoint(node) {
      if (!jointNodeMatches(node)) return null;
      const kids = [];
      for (const c of node.children || []) {
        if (c.kind === 'link') {
          const f = filterLink(c);
          if (f) kids.push(f);
        } else kids.push(c);
      }
      return Object.assign({}, node, { children: kids });
    }
    function filterLink(node) {
      if (!linkNodeMatches(node)) return null;
      const kids = [];
      for (const c of node.children || []) {
        const f = filterJoint(c);
        if (f) kids.push(f);
      }
      return Object.assign({}, node, { children: kids });
    }
    if (!model.links.length) return '<div class="tree-empty">还没有 Link。上传 STEP 后默认每个实体一个 Link；可点击上方「+ Link」新建，或把多个实体合并到同一 Link。</div>';
    let html = '';
    for (const root of tree.roots) {
      const fr = qt ? filterLink(root) : root;
      if (!fr) continue;
      html += renderNavLinkRow(fr, model, nav, filter, ln);
    }
    if (tree.orphans.length) {
      const orph = qt ? tree.orphans.filter((o) => jointNodeMatches(o)) : tree.orphans;
      if (orph.length) {
        html += '<div class="tree-sep"></div><div class="tree-section-label">未归属运动副</div>';
        for (const o of orph) html += renderNavJointRow(o, model, nav, filter, ln);
      }
    }
    if (!html) html = `<div class="tree-empty">没有匹配「${esc(filter)}」的 Link 或运动副。</div>`;
    return html + `<div class="tree-note">单击选中并与 3D 高亮联动 · 双击节点定位编辑 · 点击 ◉ 隐藏/显示</div>`;
  }

  function featureGroupOpen(linkId, model) {
    const key = 'F:' + linkId;
    const nav = navNow();
    if (Object.prototype.hasOwnProperty.call(nav.featFold, key)) return !!nav.featFold[key];
    if (nav.sel) {
      if (nav.sel.kind === 'link' && String(nav.sel.id) === String(linkId)) return true;
      if (nav.sel.kind === 'joint') {
        const j = model.joints.find((x) => x.nid === String(nav.sel.id));
        if (j && (String(j.parent) === String(linkId) || String(j.child) === String(linkId))) return true;
      }
      if (nav.sel.kind === 'feature') {
        const f = model.features.find((x) => x.fid === nav.sel.id);
        if (f && String(f.link) === String(linkId)) return true;
      }
    }
    if (nav.activeJointId) {
      const j = model.joints.find((x) => x.nid === String(nav.activeJointId));
      if (j && (String(j.parent) === String(linkId) || String(j.child) === String(linkId))) return true;
    }
    return false;
  }

  function renderNavFeatures(model, filter) {
    const nav = navNow();
    const feats = model.features || [];
    if (!feats.length) {
      if (!model.isStep) return '<div class="tree-empty">当前模型没有 BRep 特征面（仅 STEP 导入的模型带圆柱面 / 球面特征）。</div>';
      return `<div class="tree-empty">${state.step.featMeta ? '当前 Link 分组下未识别到圆柱面 / 球面。' : '正在识别特征面… 上传 STEP 完成后会自动列出全部圆柱面与球面。'}</div>`;
    }
    const qt = filter.trim().toLowerCase();
    const has = (s) => String(s || '').toLowerCase().includes(qt);
    const aj = activeStepJoint();
    const ajr = aj ? aj.raw : null;
    let html = '';
    for (const l of model.links) {
      const all = feats.filter((f) => String(f.link) === l.id);
      if (!all.length) continue;
      const list = all.filter((f) => !qt || has(stepFeatureShort(f)) || has(f.comp_name) || has(f.comp_id) || has(l.name) || has(l.id) || has(f.kind === 'sphere' ? '球面' : '圆柱面') || has(f.fid));
      if (!list.length) continue;
      list.sort((a, b) => {
        if (a.kind !== b.kind) return a.kind === 'sphere' ? -1 : 1;
        const ca = (a.comp_name || '') + (a.comp_id || ''), cb = (b.comp_name || '') + (b.comp_id || '');
        if (ca !== cb) return ca < cb ? -1 : 1;
        return String(a.fid) < String(b.fid) ? -1 : 1;
      });
      const nCyl = all.filter((f) => f.kind === 'cylinder').length;
      const nSph = all.filter((f) => f.kind === 'sphere').length;
      const key = 'F:' + l.id;
      const open = qt ? true : featureGroupOpen(l.id, model);
      const cnt = [nCyl ? `柱${nCyl}` : '', nSph ? `球${nSph}` : ''].filter(Boolean).join(' · ');
      html += `<div class="tree-row t-fgroup" data-tree-toggle="${esc(key)}" style="--d:0" title="展开/折叠该 Link 的特征面">
        <span class="tree-tw">${open ? '▾' : '▸'}</span>
        <span class="tree-ico link-ico">▣</span>
        <span class="tree-label">${esc(l.name)}<small>[${esc(l.id)}]</small></span>
        <span class="tree-badges"><span class="tbadge">${esc(cnt)}</span></span>
      </div>`;
      if (!open) continue;
      for (const f of list) {
        const isSphere = f.kind === 'sphere';
        const active = nav.sel && nav.sel.kind === 'feature' && nav.sel.id === f.fid;
        const label = isSphere
          ? `球面 R=${fmtTrim(f.r_mm, 2)}mm`
          : `圆柱面 r=${fmtTrim(f.r_mm, 2)}mm · 长${fmtTrim(f.len_mm, 1)}mm`;
        let badges = '';
        if (ajr && ajr.parent_fid === f.fid) badges += '<span class="tbadge base">父面</span>';
        if (ajr && ajr.child_fid === f.fid) badges += '<span class="tbadge drv">子面</span>';
        const title = stepFeatureShort(f);
        html += `<div class="tree-row t-feature ${active ? 'active' : ''}" data-tree-kind="feature" data-tree-id="${esc(f.fid)}" style="--d:1" title="${esc(title)}">
          <span class="tree-tw"></span>
          <span class="tree-ico feat-ico ${isSphere ? 'sph' : 'cyl'}">${isSphere ? '◉' : '▭'}</span>
          <span class="tree-label">${esc(label)}<span class="tree-sub">${esc(f.comp_name || f.comp_id || '')}</span></span>
          <span class="tree-badges">${badges}</span>
        </div>`;
      }
    }
    if (!html) html = `<div class="tree-empty">没有匹配「${esc(filter)}」的特征面。</div>`;
    if (!model.isStep) return html + '<div class="tree-note">单击特征面 → 3D 高亮（随所属刚体运动）并在下方属性中查看几何；悬停可预览。</div>';
    return html + '<div class="tree-note">单击特征面 → 3D 高亮并在下方属性中查看；选中运动副后可在此「设为父/子侧面」。</div>';
  }

  function renderNavJoints(model, filter) {
    const nav = navNow();
    if (!model.joints.length) return '<div class="tree-empty">尚未定义运动副。点击上方「+ 运动副」新建，然后在左侧卡片或「特征面」页签中选择圆柱面/球面。</div>';
    const qt = filter.trim().toLowerCase();
    const has = (s) => String(s || '').toLowerCase().includes(qt);
    const ln = (id) => linkNameOf(id);
    let html = '';
    for (const j of model.joints) {
      if (qt && !(has(j.name) || has(j.id) || has(j.type) || has(JOINT_TYPE_LABEL[j.type]) || has(ln(j.parent)) || has(ln(j.child)))) continue;
      const active = nav.sel && nav.sel.kind === 'joint' && nav.sel.id === j.nid;
      const typeLabel = JOINT_TYPE_LABEL[j.type] || j.type;
      let badges = '';
      if (j.isDriver) badges += '<span class="tbadge drv">驱动</span>';
      badges += j.ok
        ? '<span class="tbadge okmark" title="几何已解析">✓</span>'
        : `<span class="tbadge warnmark" title="${esc(j.err || '未完成解析')}">⚠</span>`;
      html += `<div class="tree-row t-joint type-${esc(j.type)} ${active ? 'active' : ''}" data-tree-kind="joint" data-tree-id="${esc(j.nid)}" style="--d:0" title="${esc(j.name)} [${esc(j.id)}]">
        <span class="tree-tw"></span>
        <span class="tree-ico joint-ico type-${esc(j.type)}">${JOINT_TYPE_ICON[j.type] || '●'}</span>
        <span class="tree-label">${esc(j.name)}<span class="tree-sub">${esc(shortName(j.parent, ln))} → ${esc(shortName(j.child, ln))}</span></span>
        <span class="tree-badges">${badges}</span>
      </div>`;
    }
    if (!html) html = `<div class="tree-empty">没有匹配「${esc(filter)}」的运动副。</div>`;
    return html + '<div class="tree-note">单击运动副 → 选中并定位左侧卡片；选中后可直接在 3D 视口点击圆柱面/球面绑定父/子侧面。</div>';
  }

  function renderTreeProps(model) {
    const host = $('tree-props');
    if (!host) return;
    const nav = navNow();
    const sel = nav.sel;
    const linkMap = new Map(model.links.map((l) => [l.id, l]));
    const ln = (id) => {
      if (!id) return '（未设置）';
      if (id === '__world__') return '世界 __world__';
      const l = linkMap.get(String(id));
      return l ? `${l.name} [${l.id}]` : String(id);
    };
    if (!sel) {
      host.innerHTML = `<div class="tp-empty">在右侧模型树或 3D 视口中单击选择：<br>· 单击 <b>Link / 零件</b> → 高亮该 Link 全部组件并定位左侧卡片；<br>· 单击 <b>运动副</b> → 高亮父子 Link 与已选特征面（蓝=父侧面，黄=子侧面）；<br>· 选中运动副后，直接在 3D 视口点击 <b>圆柱面 / 球面</b> 即可绑定对应侧面；<br>· 双击树节点 → 跳到左侧输入框编辑；点击 ◉ 可隐藏/显示 Link。</div>`;
      return;
    }
    if (sel.kind === 'link') {
      const l = linkMap.get(String(sel.id));
      if (!l) { host.innerHTML = '<div class="tp-empty">该 Link 已不存在。</div>'; return; }
      const isBase = model.base === l.id, isEe = model.ee === l.id;
      const hidden = model.isStep
        ? (l.components.length > 0 && l.components.every((cid) => nav.hiddenComps.has(cid)))
        : nav.hiddenBodies.has(l.id);
      let kv = '';
      if (model.isStep) {
        const allComps = (state.step.info && state.step.info.components) || [];
        const cmap = new Map(allComps.map((c) => [c.id, c]));
        const compTxt = l.components.length
          ? l.components.map((cid) => `${(cmap.get(cid) || {}).name || cid} [${cid}]`).join('、')
          : '无（可在左侧「组件 → Link 分组」中分配组件）';
        kv += `<div class="tp-kv"><b>组件 ${l.components.length} 个：</b>${esc(compTxt)}</div>`;
        kv += `<div class="tp-kv"><b>材料：</b>${esc(l.raw.material || 'aluminum')} · <b>密度：</b>${fmtTrim(l.raw.density, 2)} kg/m³${isNum(l.raw.mass) && String(l.raw.mass).trim() !== '' ? ` · <b>质量覆盖：</b>${fmtTrim(Number(l.raw.mass), 5)} kg` : ' · 质量：默认按体积×密度'}</div>`;
      }
      host.innerHTML = `<div class="tp-title"><span class="tree-ico link-ico">▣</span>${esc(l.name)}<span class="tp-sub">[${esc(l.id)}]</span></div>
        <div class="tp-tags">
          ${isBase ? '<span class="badge ok">静平台</span>' : ''}${isEe ? '<span class="badge">动平台</span>' : ''}
          ${hidden ? '<span class="badge warn">已隐藏</span>' : ''}
          <span class="badge gray">Link</span>
        </div>
        ${kv}
        <div class="tp-actions">
          ${model.isStep ? `<button class="btn tiny" data-prop-act="set-base" data-id="${esc(l.id)}" ${isBase ? 'disabled' : ''}>设为静平台</button>
          <button class="btn tiny" data-prop-act="set-ee" data-id="${esc(l.id)}" ${isEe ? 'disabled' : ''}>设为动平台</button>
          <button class="btn tiny accent" data-prop-act="add-joint-from-link" data-id="${esc(l.id)}">+ 从此 Link 新建运动副</button>` : ''}
          ${model.isStep ? `<button class="btn tiny" data-prop-act="focus-left" data-kind="link" data-id="${esc(l.id)}" data-focus="1">编辑 Link</button>` : ''}
        </div>`;
      return;
    }
    if (sel.kind === 'joint') {
      const j = model.joints.find((x) => x.nid === String(sel.id));
      if (!j) { host.innerHTML = '<div class="tp-empty">该运动副已不存在。</div>'; return; }
      const typeLabel = JOINT_TYPE_LABEL[j.type] || j.type;
      let body = '';
      if (model.isStep) {
        const raw = j.raw;
        const pf = stepFeatureById(raw.parent_fid), cf = stepFeatureById(raw.child_fid);
        if (j.type === 'fixed') {
          body += `<div class="feat-geo">固定副：无需选择圆柱面/球面，父子 Link 按初始装配相对位姿锁定。</div>`;
        } else {
          let stMsg = '', stCls = 'feat-geo';
          if (raw.resolve_error) { stMsg = '⚠ ' + raw.resolve_error; stCls += ' err'; }
          else if (raw.resolve_summary) { stMsg = '✓ ' + raw.resolve_summary; stCls += ' ok'; }
          else if (j.ok) { stMsg = '✓ 几何已解析（只读）'; stCls += ' ok'; }
          else { stMsg = '尚未选择面：点击上方父面 / 子面的「在模型上选…」，再直接在 3D 模型上点击' + (j.type === 'spherical' ? '球面' : '圆柱面'); }
          body += `<div class="feat-geo ${stCls}" style="margin-bottom:5px">${esc(stMsg)}</div>`;
          body += `<div class="tp-face"><span class="sw p"></span><div><b>父侧面：</b>${pf ? esc(stepFeatureShort(pf)) : '<span class="muted">未选</span>'}</div></div>`;
          body += `<div class="tp-face"><span class="sw c"></span><div><b>子侧面：</b>${cf ? esc(stepFeatureShort(cf)) : '<span class="muted">未选</span>'}</div></div>`;
        }
        const lo = isNum(raw.lower) ? fmtTrim(raw.lower, 3) : '不限';
        const hi = isNum(raw.upper) ? fmtTrim(raw.upper, 3) : '不限';
        const unit = raw.type === 'prismatic' ? 'mm' : '°';
        body += `<div class="tp-kv"><b>限位：</b>${j.type === 'revolute' || j.type === 'prismatic' ? `[${lo}, ${hi}] ${unit}` : '—'}</div>`;
        if (j.type !== 'fixed') {
          body += `<div class="tp-hint">在 3D 视口直接单击父/子 Link 上的<b>圆柱面/球面</b>即可绑定到该运动副（点到父 Link 的面=父侧面，点到子 Link 的面=子侧面）；也可切到「特征面」页签选择特征面后点「设为父/子侧面」。</div>`;
        }
      } else {
        const raw = j.raw;
        const anchors = raw.anchor_mm || [];
        body += `<div class="tp-kv"><b>类型：</b>${esc(typeLabel)} ${j.ok ? '<span class="badge ok">参与求解</span>' : '<span class="badge warn">未激活</span>'}</div>`;
        body += `<div class="tp-kv"><b>锚点：</b>${esc(anchors.map((x) => fmtTrim(x, 2)).join(', ') || '—')} mm</div>`;
      }
      host.innerHTML = `<div class="tp-title"><span class="tree-ico joint-ico type-${esc(j.type)}">${JOINT_TYPE_ICON[j.type] || '●'}</span>${esc(j.name)}<span class="tp-sub">[${esc(j.id || '—')}]</span></div>
        <div class="tp-tags">
          <span class="badge ${j.type === 'revolute' ? 'warn' : (j.type === 'spherical' ? 'gray' : '')}">${esc(typeLabel)}</span>
          ${j.isDriver ? '<span class="badge ok">驱动件</span>' : ''}
          ${j.ok ? '<span class="badge ok">✓ 已解析</span>' : '<span class="badge warn">⚠ 需选面</span>'}
        </div>
        <div class="tp-kv"><b>连接：</b>${esc(ln(j.parent))} → ${esc(ln(j.child))}</div>
        ${body}
        <div class="tp-actions">
          <button class="btn tiny" data-prop-act="focus-left" data-kind="joint" data-id="${esc(j.nid)}" data-focus="1">编辑运动副</button>
          ${model.isStep ? `<button class="btn tiny" data-prop-act="focus-parent" data-id="${esc(j.parent)}">定位父 Link</button>
          <button class="btn tiny" data-prop-act="focus-child" data-id="${esc(j.child)}">定位子 Link</button>` : ''}
          <button class="btn tiny" data-prop-act="del-joint" data-id="${esc(j.nid)}">删除</button>
        </div>`;
      return;
    }
    if (sel.kind === 'feature') {
      const f = stepFeatureById(sel.id);
      if (!f) { host.innerHTML = '<div class="tp-empty">该特征面已失效（Link 分组可能已变化或会话已切换），请重新识别 / 重新导入模型。</div>'; return; }
      const isSphere = f.kind === 'sphere';
      const readyFeat = !model.isStep;
      const aj = readyFeat ? null : activeStepJoint();
      const akv = readyFeat
        ? `<div class="tp-hint">ready 阶段的特征面随所属刚体一起运动：仅用于查看 / 3D 高亮，不再用于绑定运动副（可在第二步重新配置 Link 分组后调整）。</div>`
        : (aj ? `<div class="tp-kv"><b>当前编辑运动副：</b>${esc(aj.name)}（${esc(JOINT_TYPE_LABEL[aj.raw.type] || aj.raw.type)}）</div>` : `<div class="tp-hint">先在「模型树」或「运动副」页签中选中一个运动副，再回来设置父/子侧面；或直接选中运动副后在 3D 中点击该特征面。</div>`);
      let geoKv = '';
      if (isSphere) {
        geoKv = `<div class="tp-kv"><b>半径：</b>R = ${fmtTrim(f.r_mm, 3)} mm · <b>面积：</b>${fmtTrim(f.area_mm2, 1)} mm² · <b>覆盖度：</b>${fmtTrim(f.coverage, 2)}</div>
          <div class="tp-kv"><b>球心${readyFeat ? '（刚体局部）' : ''}：</b>(${(f.center_mm || []).map((x) => fmtTrim(x, 2)).join(', ')}) mm</div>`;
      } else {
        const d = (f.d || []).map((x) => fmtTrim(x, 3)).join(', ');
        const mid = (f.mid_mm || []).map((x) => fmtTrim(x, 2)).join(', ');
        geoKv = `<div class="tp-kv"><b>半径：</b>r = ${fmtTrim(f.r_mm, 3)} mm · <b>长度：</b>${fmtTrim(f.len_mm, 2)} mm · <b>面积：</b>${fmtTrim(f.area_mm2, 1)} mm²</div>
          <div class="tp-kv"><b>轴线方向：</b>[${esc(d)}] · <b>中点${readyFeat ? '（刚体局部）' : ''}：</b>(${esc(mid)}) mm</div>`;
      }
      let btns = '';
      if (aj) {
        for (const role of ['parent', 'child']) {
          const chk = featureBindCheck(aj.raw, f, role);
          btns += `<button class="btn tiny ${role === 'parent' ? '' : 'accent'}" data-prop-act="bind-feature" data-role="${role}" data-id="${esc(f.fid)}" ${chk.ok ? '' : `disabled title="${esc(chk.reason)}"`}>设为${role === 'parent' ? '父' : '子'}侧面</button>`;
        }
        if (!featureBindCheck(aj.raw, f, 'parent').ok && !featureBindCheck(aj.raw, f, 'child').ok) {
          const why = featureBindCheck(aj.raw, f, f.link === aj.raw.parent ? 'parent' : 'child').reason || featureBindCheck(aj.raw, f, 'parent').reason;
          btns += `<span class="tp-sub">${esc(why)}</span>`;
        }
      }
      const ownerId = readyFeat ? (f.body || f.link) : f.link;
      const ownerBadge = readyFeat
        ? `<span class="badge">刚体：${esc(f.link_name || f.link)} [${esc(f.body || f.link)}]</span>`
        : `<span class="badge">Link：${esc(f.link_name || f.link)} [${esc(f.link)}]</span>`;
      host.innerHTML = `<div class="tp-title"><span class="tree-ico feat-ico ${isSphere ? 'sph' : 'cyl'}">${isSphere ? '◉' : '▭'}</span>${esc(isSphere ? '球面' : '圆柱面')}<span class="tp-sub">${esc(f.fid)}</span></div>
        <div class="tp-tags">
          ${ownerBadge}
          <span class="badge gray">${esc(f.comp_name || f.comp_id || '')}</span>
        </div>
        ${geoKv}
        ${akv}
        <div class="tp-actions">${btns}<button class="btn tiny" data-prop-act="focus-parent" data-id="${esc(ownerId)}">${readyFeat ? '选中所属刚体' : '选中所属 Link'}</button></div>`;
      return;
    }
    host.innerHTML = '<div class="tp-empty">未知选择。</div>';
  }

  function renderTreeBody(model) {
    const body = $('tree-body');
    if (!body) return;
    const st = state.env && state.env.session;
    if (!st) { body.innerHTML = ''; return; }
    const m = model || navModel(st);
    const nav = navNow();
    const filter = nav.filter || '';
    if (nav.tab === 'features') body.innerHTML = renderNavFeatures(m, filter);
    else if (nav.tab === 'joints') body.innerHTML = renderNavJoints(m, filter);
    else body.innerHTML = renderNavStructure(m, filter);
    renderTreeProps(m);
  }

  // ===========================================================================
  // 零件显隐（右键菜单 / 隐藏提示条）
  //   统一「显隐单元」：
  //     step_config 阶段：已分配 Link 的组件整组为一个单元（key L:<linkId>），未分组的组件各自成单元（key C:<compId>）
  //     ready 阶段：每个刚体为一个单元（key B:<bodyId>）
  //   隐藏集合沿用 nav.hiddenComps（组件 id）/ nav.hiddenBodies（刚体 id），与模型树 ◉ 按钮共用同一数据源。
  // ===========================================================================
  let visCtxMenuTarget = null;
  let visCtxMenuBound = false;
  let visPillSig = '';

  function visCtxNow() {
    const st = state.env && state.env.session;
    if (!st || (st.stage !== 'step_config' && st.stage !== 'ready')) return null;
    const nav = navNow();
    const isStep = st.stage === 'step_config';
    const units = [];
    const byKey = new Map();
    const add = (u) => { units.push(u); byKey.set(u.key, u); };
    if (isStep) {
      const cfg = getStepCfg();
      const comps = (st.step && st.step.components) || [];
      const compStr = new Set(comps.map((c) => String(c.id)));
      const seen = new Set();
      for (const l of (cfg && cfg.links) || []) {
        const ids = (l.components || []).filter((cid) => compStr.has(String(cid)));
        if (!ids.length) continue;
        ids.forEach((cid) => seen.add(String(cid)));
        add({ key: 'L:' + String(l.id), kind: 'link', id: String(l.id), ids, name: l.name || ('Link ' + l.id) });
      }
      for (const c of comps) {
        const idStr = String(c.id);
        if (seen.has(idStr)) continue;
        add({ key: 'C:' + idStr, kind: 'comp', id: idStr, ids: [c.id], name: c.name || idStr });
      }
      return { st, nav, isStep, hidden: nav.hiddenComps, units, byKey };
    }
    for (const b of (st.bodies || [])) {
      const idStr = String(b.id);
      add({ key: 'B:' + idStr, kind: 'body', id: idStr, ids: [idStr], name: b.name || idStr });
    }
    return { st, nav, isStep, hidden: nav.hiddenBodies, units, byKey };
  }

  function visUnitVisible(ctx, u) {
    return u.ids.every((id) => !ctx.hidden.has(id));
  }

  function visHiddenCount(ctx) {
    let n = 0;
    for (const u of ctx.units) if (!visUnitVisible(ctx, u)) n++;
    return n;
  }

  function visUnitSub(ctx, u) {
    if (u.kind === 'link') return `Link [${u.id}] · ${u.ids.length} 个组件`;
    if (u.kind === 'comp') return `组件 [${u.id}] · 未分配 Link`;
    return `刚体 [${u.id}]`;
  }

  // step_config 世界系特征面：所属 Link 整组隐藏时，其特征面也不再响应 3D 拾取 / 悬停
  function visSyncFeatureLinks() {
    if (!viewer || !viewer.setHiddenFeatureLinks) return;
    const st = state.env && state.env.session;
    const out = new Set();
    if (st && st.stage === 'step_config') {
      const nav = navNow();
      const cfg = getStepCfg();
      for (const l of (cfg && cfg.links) || []) {
        const comps = l.components || [];
        if (comps.length && comps.every((cid) => nav.hiddenComps.has(cid))) out.add(String(l.id));
      }
    }
    viewer.setHiddenFeatureLinks(out);
  }

  function visSyncViewer(ctx) {
    if (!viewer) return;
    if (ctx.isStep) {
      viewer.setHiddenComponents(new Set(ctx.nav.hiddenComps));
      viewer.setHiddenBodies(new Set());
    } else {
      viewer.setHiddenComponents(new Set());
      viewer.setHiddenBodies(new Set(ctx.nav.hiddenBodies));
    }
    visSyncFeatureLinks();
    if (viewer._hoverFeat) {
      viewer._hoverFeat = null;
      if (viewer.setHoverFeature) viewer.setHoverFeature(null);
    }
    if (viewer.applyVisibility) viewer.applyVisibility();
  }

  function visCommit(ctx, msg, toastType) {
    visSyncViewer(ctx);
    if (state.wizard.step === 'configure') {
      renderTreePanel(); // 内部会重新下发显隐、同步特征面拾取并刷新提示条
    } else {
      updateHiddenPill();
    }
    if (msg) showToast(msg, toastType || 'ok');
  }

  function updateHiddenPill() {
    const el = $('hidden-pill');
    if (!el) return;
    const st = state.env && state.env.session;
    let show = false, hiddenN = 0, total = 0;
    if (st && (st.stage === 'step_config' || st.stage === 'ready') && state.wizard.step !== 'import') {
      const ctx = visCtxNow();
      if (ctx && ctx.units.length) {
        total = ctx.units.length;
        hiddenN = visHiddenCount(ctx);
        show = hiddenN > 0;
      }
    }
    const sig = show ? `${hiddenN}/${total}` : 'off';
    if (sig === visPillSig) return;
    visPillSig = sig;
    if (!show) {
      el.classList.add('hidden');
      el.innerHTML = '';
      return;
    }
    el.classList.remove('hidden');
    el.innerHTML = `<span class="hp-ico">◌</span><span class="hp-txt">已隐藏 <b>${hiddenN}</b> / ${total} 个零件</span>` +
      `<button type="button" class="hp-btn" data-hidden-act="invert" title="反转隐藏：已隐藏的显示出来，原本显示的全部隐藏">⇄ 反转隐藏</button>` +
      `<button type="button" class="hp-btn" data-hidden-act="show-all" title="显示全部零件">显示全部</button>`;
  }

  function initHiddenPill() {
    const pill = $('hidden-pill');
    if (!pill) return;
    pill.addEventListener('click', (ev) => {
      const btn = ev.target && ev.target.closest ? ev.target.closest('[data-hidden-act]') : null;
      if (!btn) return;
      visDoAction(btn.dataset.hiddenAct, '');
    });
  }

  function visMenuHtml(ctx, unitKey) {
    const u = unitKey ? ctx.byKey.get(unitKey) : null;
    const total = ctx.units.length;
    const hiddenN = visHiddenCount(ctx);
    const visN = total - hiddenN;
    const items = [];
    const item = (act, ico, label, opt) => {
      const o = opt || {};
      items.push(`<button type="button" class="ctx-item${o.danger ? ' ctx-danger' : ''}" role="menuitem" data-ctx-act="${act}"${o.disabled ? ' disabled' : ''}${o.title ? ` title="${esc(o.title)}"` : ''}>` +
        `<span class="ctx-ico">${ico}</span><span class="ctx-label">${esc(label)}</span>${o.key ? `<span class="ctx-key">${esc(o.key)}</span>` : ''}</button>`);
    };
    if (u) {
      const vis = visUnitVisible(ctx, u);
      if (vis) item('hide-unit', '◌', '隐藏此零件', { title: '隐藏后可在空白处右键「反转隐藏」或「显示全部」找回' });
      else item('show-unit', '◉', '显示此零件', { key: '已隐藏' });
      item('isolate-unit', '◎', '仅显示此零件（隔离）', { title: '隐藏其余全部零件，只保留当前零件' });
      items.push('<div class="ctx-sep"></div>');
    }
    item('invert', '⇄', '反转隐藏', { key: `${visN} ⇄ ${hiddenN}`, title: '已显示的零件全部隐藏，已隐藏的全部显示' });
    item('show-all', '◉', hiddenN ? `显示全部（${hiddenN}）` : '显示全部', { disabled: hiddenN === 0 });
    item('hide-all', '◌', `隐藏全部（${total}）`, { danger: true, disabled: visN === 0 });
    items.push('<div class="ctx-sep"></div>');
    items.push(`<div class="ctx-hint">${u ? '右键单击零件可随时显隐；右键拖动仍用于平移视图。' : '右键单击视口内的零件，可单独隐藏或隔离它。'}</div>`);
    const head = u
      ? `<div class="ctx-head"><span class="ctx-head-ico">${u.kind === 'body' ? '⬢' : (u.kind === 'link' ? '▣' : '◇')}</span>` +
        `<div class="ctx-head-txt"><div class="ctx-head-name">${esc(u.name)}</div>` +
        `<div class="ctx-head-sub">${esc(visUnitSub(ctx, u))} · ${visUnitVisible(ctx, u) ? '当前显示' : '已隐藏'}</div></div></div>`
      : `<div class="ctx-head"><span class="ctx-head-ico">◫</span><div class="ctx-head-txt">` +
        `<div class="ctx-head-name">视口空白处</div>` +
        `<div class="ctx-head-sub">共 ${total} 个零件 · 显示 ${visN} · 已隐藏 ${hiddenN}</div></div></div>`;
    return head + items.join('');
  }

  function closeVisCtxMenu() {
    const menu = $('vp-ctx-menu');
    if (!menu || menu.classList.contains('hidden')) return;
    menu.classList.add('hidden');
    menu.innerHTML = '';
    menu.dataset.visUnit = '';
    visCtxMenuTarget = null;
  }

  function bindVisCtxMenuOnce() {
    if (visCtxMenuBound) return;
    visCtxMenuBound = true;
    const menu = $('vp-ctx-menu');
    if (!menu) return;
    // 挂到 body 下：fixed 定位不受 #viewport-wrap 的 overflow:hidden 裁剪
    if (menu.parentElement !== document.body) document.body.appendChild(menu);
    menu.addEventListener('click', (ev) => {
      const btn = ev.target && ev.target.closest ? ev.target.closest('[data-ctx-act]') : null;
      if (!btn || btn.disabled) return;
      visDoAction(btn.dataset.ctxAct, menu.dataset.visUnit || '');
    });
    menu.addEventListener('keydown', (ev) => {
      if (ev.key !== 'ArrowDown' && ev.key !== 'ArrowUp') return;
      ev.preventDefault();
      const list = [...menu.querySelectorAll('.ctx-item:not([disabled])')];
      if (!list.length) return;
      const i = list.indexOf(document.activeElement);
      const n = ev.key === 'ArrowDown' ? (i + 1) % list.length : (i - 1 + list.length) % list.length;
      list[n].focus({ preventScroll: true });
    });
    document.addEventListener('pointerdown', (ev) => {
      if (menu.classList.contains('hidden')) return;
      if (ev.target && ev.target.closest && ev.target.closest('#vp-ctx-menu')) return;
      closeVisCtxMenu();
    }, true);
    window.addEventListener('keydown', (ev) => {
      if (ev.key === 'Escape' && !menu.classList.contains('hidden')) {
        ev.preventDefault();
        ev.stopPropagation();
        closeVisCtxMenu();
      }
    }, true);
    window.addEventListener('wheel', () => closeVisCtxMenu(), { capture: true, passive: true });
    window.addEventListener('resize', () => closeVisCtxMenu());
    window.addEventListener('blur', () => closeVisCtxMenu());
  }

  // 打开右键显隐菜单：opts.unitKey 为空 = 空白处 / 全局操作；返回是否成功打开
  function openVisCtxMenuAt(clientX, clientY, opts) {
    const o = opts || {};
    const ctx = visCtxNow();
    const menu = $('vp-ctx-menu');
    if (!menu || !ctx || !ctx.units.length) return false;
    let unitKey = '';
    if (o.unitKey) {
      unitKey = String(o.unitKey);
      if (!ctx.byKey.has(unitKey)) return false;
    }
    bindVisCtxMenuOnce();
    visCtxMenuTarget = unitKey || null;
    menu.dataset.visUnit = unitKey;
    menu.innerHTML = visMenuHtml(ctx, unitKey);
    menu.classList.remove('hidden');
    menu.style.left = '0px';
    menu.style.top = '0px';
    const rect = menu.getBoundingClientRect();
    const vw = window.innerWidth, vh = window.innerHeight;
    let x = clientX + 2, y = clientY + 2;
    if (x + rect.width > vw - 8) x = clientX - rect.width - 2;
    if (y + rect.height > vh - 8) y = clientY - rect.height - 2;
    x = Math.min(Math.max(8, x), Math.max(8, vw - rect.width - 8));
    y = Math.min(Math.max(8, y), Math.max(8, vh - rect.height - 8));
    menu.style.left = Math.round(x) + 'px';
    menu.style.top = Math.round(y) + 'px';
    const first = menu.querySelector('.ctx-item:not([disabled])');
    if (first && first.focus) first.focus({ preventScroll: true });
    return true;
  }

  // 3D 视口右键短按：命中的零件 → 该零件所在显隐单元；否则 = 空白处
  function openViewportCtxMenu(ev) {
    if (state.presentation) return;
    const st = state.env && state.env.session;
    if (!st || (st.stage !== 'step_config' && st.stage !== 'ready')) return;
    if (state.targetPick || state.pickPart || (state.step && state.step.pick) || (state.readyDraft && state.readyDraft.pickRole)) return;
    const ctx = visCtxNow();
    if (!ctx || !ctx.units.length) return;
    let unitKey = '';
    const mesh = viewer.pickBodyAt ? viewer.pickBodyAt(ev.clientX, ev.clientY) : null;
    if (mesh) {
      if (ctx.isStep) {
        const cid = mesh.userData && mesh.userData.compId;
        if (cid !== undefined && cid !== null) {
          const cidStr = String(cid);
          for (const u of ctx.units) {
            if (u.ids.some((id) => String(id) === cidStr)) { unitKey = u.key; break; }
          }
        }
      } else {
        const bid = mesh.userData && mesh.userData.bodyId;
        if (bid !== undefined && bid !== null) {
          const k = 'B:' + String(bid);
          if (ctx.byKey.has(k)) unitKey = k;
        }
      }
    }
    openVisCtxMenuAt(ev.clientX, ev.clientY, { unitKey });
  }

  function visDoAction(act, unitKey) {
    const ctx = visCtxNow();
    if (!ctx || !ctx.units.length) return;
    const hidden = ctx.hidden;
    const u = unitKey ? ctx.byKey.get(String(unitKey)) : null;
    let msg = '';
    let toastType = 'ok';
    if (act === 'hide-unit' && u) {
      u.ids.forEach((id) => hidden.add(id));
      msg = `已隐藏「${u.name}」`;
    } else if (act === 'show-unit' && u) {
      u.ids.forEach((id) => hidden.delete(id));
      msg = `已显示「${u.name}」`;
    } else if (act === 'toggle-unit' && u) {
      const vis = visUnitVisible(ctx, u);
      u.ids.forEach((id) => { if (vis) hidden.add(id); else hidden.delete(id); });
      msg = vis ? `已隐藏「${u.name}」` : `已显示「${u.name}」`;
    } else if (act === 'isolate-unit' && u) {
      hidden.clear();
      for (const o of ctx.units) {
        if (o.key === u.key) continue;
        o.ids.forEach((id) => hidden.add(id));
      }
      msg = ctx.units.length > 1 ? `仅显示「${u.name}」，其余 ${ctx.units.length - 1} 个已隐藏` : `当前仅有一个零件「${u.name}」`;
    } else if (act === 'invert') {
      const before = visHiddenCount(ctx);
      for (const o of ctx.units) {
        const vis = visUnitVisible(ctx, o);
        o.ids.forEach((id) => { if (vis) hidden.add(id); else hidden.delete(id); });
      }
      const after = visHiddenCount(ctx);
      msg = `已反转隐藏：隐藏 ${before} → ${after} 个零件`;
    } else if (act === 'show-all') {
      if (!hidden.size) return;
      hidden.clear();
      msg = '已显示全部零件';
    } else if (act === 'hide-all') {
      for (const o of ctx.units) o.ids.forEach((id) => hidden.add(id));
      msg = `已隐藏全部 ${ctx.units.length} 个零件（右键空白处可「反转隐藏」找回）`;
    } else {
      return;
    }
    closeVisCtxMenu();
    visCommit(ctx, msg, toastType);
  }

  function renderTreePanel() {
    const st = state.env && state.env.session;
    const panel = $('step-nav-panel');
    if (!st || !panel) return;
    if (state.wizard.step !== 'configure') return;
    const model = navModel(st);
    validateNavSel(model);
    const nav = navNow();
    // 特征面页签：STEP 配置阶段 + ready 阶段（STEP 来源保留了 BRep 特征面）都可用
    const featAvail = !!(model.isStep || (model.features && model.features.length));
    if (!featAvail && nav.tab === 'features') nav.tab = 'structure';
    if ($('tree-counts')) $('tree-counts').textContent = `${model.links.length} Link · ${model.joints.length} 运动副`;
    if ($('tree-tab-joint-n')) $('tree-tab-joint-n').textContent = model.joints.length ? `(${model.joints.length})` : '';
    if ($('tree-tab-feat-n')) $('tree-tab-feat-n').textContent = featAvail && model.features.length ? `(${model.features.length})` : '';
    document.querySelectorAll('#tree-nav-tabs [data-tree-tab]').forEach((b) => {
      const t = b.dataset.treeTab;
      b.classList.toggle('active', t === nav.tab);
      if (t === 'features') b.disabled = !featAvail;
    });
    document.querySelectorAll('#tree-toolbar [data-tree-act]').forEach((b) => {
      const act = b.dataset.treeAct;
      const isEdit = act === 'add-link' || act === 'add-joint' || act === 'detect';
      b.disabled = !model.isStep && isEdit;
      b.style.display = (!model.isStep && isEdit) ? 'none' : '';
    });
    const search = $('tree-search');
    if (search && document.activeElement !== search && search.value !== nav.filter) search.value = nav.filter;
    renderTreeBody(model);
    // STEP 配置阶段：世界系特征面；ready 阶段：刚体局部系特征面（自动挂到刚体网格下随运动）
    viewer.setFeaturePickables(model.features || []);
    if (model.isStep) {
      viewer.setHiddenComponents(nav.hiddenComps);
      viewer.setHiddenBodies(new Set());
    } else {
      viewer.setHiddenComponents(new Set());
      viewer.setHiddenBodies(nav.hiddenBodies);
    }
    visSyncFeatureLinks();
    applyNavHighlightToViewer();
    updateHiddenPill();
  }

  async function applySuggestions() {
    const s = sid();
    const cfg = getStepCfg();
    const sugs = state.step.suggestions || [];
    if (!sugs.length) {
      showToast('没有可应用的特征建议', 'err');
      return;
    }
    const btn = $('btn-apply-suggestions');
    setBtnLoading(btn, true);
    let added = 0;
    const failed = [];
    try {
      for (let i = 0; i < sugs.length; i++) {
        const ch = state.step.sugChoices[i] || {};
        if (!ch.checked) continue;
        const sg = sugs[i];
        const type = ch.type || sg.type || 'revolute';
        const hasP = cfg.links.some((l) => l.id === sg.parent);
        const hasC = cfg.links.some((l) => l.id === sg.child);
        if (!hasP || !hasC || sg.parent === sg.child) continue;
        const parent_fid = sg.parent_fid || '', child_fid = sg.child_fid || '';
        let anchor_mm = null, axis = [0, 0, 1], resolve_summary = '';
        if (type === 'fixed') {
          anchor_mm = [0, 0, 0];
        } else if (parent_fid || child_fid) {
          // 以所选面为准重新解析（用户可能改了运动副类型）
          try {
            const res = await apiPost('/api/step/resolve_joint', {
              session_id: s,
              config: configFromBuilder(cfg),
              joint: { type, parent: sg.parent, child: sg.child, parent_fid, child_fid },
            });
            anchor_mm = (res.anchor || [0, 0, 0]).map((x) => Number(x) * 1000);
            axis = (res.axis || [0, 0, 1]).map((x) => Number(x));
            resolve_summary = String(res.summary || '');
            if (type === 'spherical') axis = [0, 0, 1];
          } catch (err) {
            failed.push(`${sg.name || '建议 ' + (i + 1)}（${type}）：${err.message || '面解析失败'}`);
            continue;
          }
        } else {
          // 兼容没有特征 fid 的旧候选
          anchor_mm = (sg.anchor || [0, 0, 0]).map((x) => Number(x) * 1000);
          axis = type === 'spherical' ? [0, 0, 1] : (sg.axis || [0, 0, 1]).slice();
        }
        const sameGeom = (ja, axa, jb, axb) => {
          if (!Array.isArray(ja) || !Array.isArray(jb)) return false;
          if (Math.hypot(ja[0] - jb[0], ja[1] - jb[1], ja[2] - jb[2]) < 1.0) return true;
          if (type !== 'revolute' && type !== 'prismatic') return false;
          if (!Array.isArray(axa) || !Array.isArray(axb)) return false;
          const na = Math.hypot(axa[0], axa[1], axa[2]), nb = Math.hypot(axb[0], axb[1], axb[2]);
          if (na < 1e-9 || nb < 1e-9) return false;
          const dot = Math.abs((axa[0] * axb[0] + axa[1] * axb[1] + axa[2] * axb[2]) / (na * nb));
          if (dot < 0.999) return false;
          const d = [jb[0] - ja[0], jb[1] - ja[1], jb[2] - ja[2]];
          const u = [axa[0] / na, axa[1] / na, axa[2] / na];
          const proj = d[0] * u[0] + d[1] * u[1] + d[2] * u[2];
          const perp = [d[0] - proj * u[0], d[1] - proj * u[1], d[2] - proj * u[2]];
          return Math.hypot(perp[0], perp[1], perp[2]) < 0.5;
        };
        const dup = cfg.joints.some((j) => {
          const samePair = (j.parent === sg.parent && j.child === sg.child) || (j.parent === sg.child && j.child === sg.parent);
          if (!samePair || j.type !== type) return false;
          return sameGeom(j.anchor_mm, j.axis, anchor_mm, axis);
        });
        if (dup) continue;
        let n = cfg.joints.length + 1;
        while (cfg.joints.some((j) => j.id === 'J_auto_' + n)) n++;
        const joint = {
          id: 'J_auto_' + n,
          name: (type === 'revolute' ? '自动转动副 ' : type === 'prismatic' ? '自动移动副 ' : type === 'spherical' ? '自动球副 ' : '自动固定副 ') + n,
          type: type,
          parent: sg.parent,
          child: sg.child,
          anchor_mm: anchor_mm,
          axis: axis,
          parent_fid: type === 'fixed' ? '' : parent_fid,
          child_fid: type === 'fixed' ? '' : child_fid,
          resolve_summary: resolve_summary,
          resolve_error: '',
          lower: type === 'revolute' ? -150 : (type === 'prismatic' ? -100 : null),
          upper: type === 'revolute' ? 150 : (type === 'prismatic' ? 100 : null),
        };
        cfg.joints.push(joint);
        added++;
      }
    } finally {
      if (btn && btn.isConnected) setBtnLoading(btn, false);
    }
    if (!added && !failed.length) {
      showToast('没有新增运动副（可能全部未勾选或与已有重复）', 'err');
      return;
    }
    // 按用户口径：静平台 / 动平台由用户自己选择，不在这里自动填建议值
    renderStepUI();
    if (failed.length) {
      const msg = `已应用 ${added} 条建议；${failed.length} 条无法按所选面解析：${failed.join('；')}`;
      setStepMsg(msg, added ? 'warn' : 'err');
      showToast(added ? `已应用 ${added} 条，${failed.length} 条面不匹配` : '所选面无法解析为所设运动副类型', 'err');
    } else {
      setStepMsg(`已应用 ${added} 条勾选的特征建议到关节列表（几何由所选圆柱面/球面自动解析）；仍可逐项修改或改用其他面，并由你手动选择静平台、动平台和驱动件。`, 'ok');
      showToast(`已应用 ${added} 条勾选的运动副建议`, 'ok');
    }
  }

  function renderStepUI() {
    const st = state.env && state.env.session ? state.env.session : null;
    if (!st || st.stage !== 'step_config') return;
    const info = state.step.info || st.step || {};
    const comps = info.components || [];
    const cfg = getStepCfg();

    $('left-step').classList.remove('hidden');
    $('left-configure-ready').classList.add('hidden');
    $('left-ready').classList.add('hidden');

    $('step-summary').innerHTML =
      `文件：<b>${esc(st.name || info.name || 'STEP')}</b> · 组件 <b>${comps.length}</b> 个 · ` +
      `三角网格与 B-rep 特征已提取${info.meta && info.meta.read_seconds ? '（读取 ' + esc(info.meta.read_seconds) + ' s）' : ''}。`;

    // 主从式配置：每一栏只渲染「可选按钮列表 + 当前选中项详情」，避免十余张卡片全部展开
    const ui = stepUi();
    if (ui.comp && !comps.some((c) => String(c.id) === String(ui.comp))) ui.comp = '';
    if (ui.link && !cfg.links.some((l) => String(l.id) === String(ui.link))) ui.link = '';
    const allJointIds = cfg.joints.map((j, i) => stepJointNavId(j, i));
    if (ui.joint && !allJointIds.includes(String(ui.joint))) ui.joint = '';
    if (ui.col !== '' && ui.col !== null && ui.col !== undefined && !cfg.links[Number(ui.col)]) ui.col = '';
    const linkDisplay = (id) => {
      if (!id) return '（未选）';
      if (id === '__world__') return '世界';
      const l = cfg.links.find((x) => String(x.id) === String(id));
      return l ? (l.name || l.id) : String(id);
    };

    // ① 组件 → Link 归属：组件按钮列表 + 当前组件归属编辑器
    const compOwner = {};
    for (const l of cfg.links) for (const cid of l.components) compOwner[cid] = l.id;
    let compHtml = '';
    if (!comps.length) {
      compHtml = '<div class="muted">没有可显示的组件</div>';
    } else {
      const selComp = comps.find((c) => String(c.id) === String(ui.comp));
      let rows = '';
      for (const c of comps) {
        const col = c.color ? `rgb(${Math.round(c.color[0] * 255)},${Math.round(c.color[1] * 255)},${Math.round(c.color[2] * 255)})` : '#8fa8c8';
        const ownerId = compOwner[c.id];
        const owner = ownerId ? cfg.links.find((l) => l.id === ownerId) : null;
        const active = selComp && String(selComp.id) === String(c.id);
        rows += `<button type="button" class="pick-btn ${active ? 'active' : ''}" data-pick-comp="${esc(c.id)}" title="${esc(c.name)} [#${esc(c.id)}] → ${owner ? esc(owner.name || owner.id) + ' [' + esc(owner.id) + ']' : '未分配'}">
          <span class="dot" style="background:${col}"></span>
          <span class="pb-main">${esc(c.name)}</span>
          <span class="pb-meta">#${esc(c.id)}</span>
          <span class="pb-tail ${owner ? '' : 'warn'}">${owner ? '→ ' + esc(owner.name || owner.id) : '未分配'}</span>
        </button>`;
      }
      let detail = '';
      if (selComp) {
        let opts = `<option value="" ${!compOwner[selComp.id] ? 'selected' : ''}>（未分配）</option>`;
        for (const l of cfg.links) {
          opts += `<option value="${esc(l.id)}" ${compOwner[selComp.id] === l.id ? 'selected' : ''}>${esc(l.id)} · ${esc(l.name || '')}</option>`;
        }
        detail = `<div class="pick-detail"><div class="comp-row">
          <div class="cname" title="${esc(selComp.name)} [${esc(selComp.id)}]">${esc(selComp.name)} <small>#${esc(selComp.id)}</small></div>
          <select data-comp-select="${esc(selComp.id)}">${opts}</select>
        </div></div>`;
      } else {
        detail = `<div class="pick-empty">点击上方组件按钮，选择它归属的 Link（多个组件可归入同一 Link）。</div>`;
      }
      compHtml = `<div class="pick-head"><span class="pick-title">组件（${comps.length}）</span><span class="pick-sub">点按钮选归属</span></div>
        <div class="pick-list">${rows}</div>${detail}`;
    }
    $('step-components').innerHTML = compHtml;

    // ② Link 按钮列表 + 当前 Link 编辑卡片
    let linkRows = '';
    cfg.links.forEach((l, idx) => {
      const active = String(ui.link || '') === String(l.id);
      const hasMass = l.mass !== null && l.mass !== undefined && String(l.mass).trim() !== '';
      const meta = hasMass
        ? `[${esc(l.id)}] · ${l.components.length}组件 · 覆盖 ${fmtTrim(Number(l.mass), 5)}kg`
        : `[${esc(l.id)}] · ${l.components.length}组件 · ${esc(l.material || 'aluminum')}`;
      linkRows += `<button type="button" class="pick-btn ${active ? 'active' : ''}" data-pick-link="${esc(l.id)}" title="${esc(l.name || l.id)} [${esc(l.id)}]">
        <span class="pb-main">${esc(l.name || l.id)}</span>
        <span class="pb-meta">${meta}</span>
      </button>`;
    });
    let linksHtml = `<div class="pick-head"><span class="pick-title">Link（${cfg.links.length}）</span><button id="btn-add-link" type="button" class="btn tiny">+ 新建 Link</button></div>`;
    if (!cfg.links.length) {
      linksHtml += '<div class="muted" style="margin-top:6px">尚未创建 Link。点击上方「+ 新建 Link」或载入示例配置。</div>';
    } else {
      linksHtml += `<div class="pick-list">${linkRows}</div>`;
      const alIdx = cfg.links.findIndex((l) => String(l.id) === String(ui.link || ''));
      if (alIdx >= 0) {
        const idx = alIdx;
        const l = cfg.links[idx];
        linksHtml += `<div class="pick-detail"><div class="link-card" data-lid="${esc(l.id)}" data-lidx="${idx}">
          <div class="grid2">
            <label>Link id<input type="text" data-link-idx="${idx}" data-link-field="id" value="${esc(l.id)}"></label>
            <label>显示名称<input type="text" data-link-idx="${idx}" data-link-field="name" value="${esc(l.name)}"></label>
          </div>
          <div class="line c3">
            <label>材料<select data-link-idx="${idx}" data-link-field="material">${MATERIAL_OPTIONS.map(([v, lb]) => `<option value="${v}" ${(l.material || 'aluminum') === v ? 'selected' : ''}>${lb}</option>`).join('')}</select></label>
            <label>密度 (kg/m³)<input type="number" step="10" min="1" data-link-idx="${idx}" data-link-field="density" value="${fmtTrim(isNum(l.density) ? l.density : 2700, 2)}"></label>
            <label>质量覆盖 (kg，可选)<input type="number" step="0.001" min="0.00001" data-link-idx="${idx}" data-link-field="mass" value="${isNum(l.mass) && String(l.mass).trim() !== '' ? fmtTrim(Number(l.mass), 5) : ''}" placeholder="默认 体积×密度"></label>
          </div>
          <div class="hint tiny">质量默认 = B-rep 体积 × 密度（材料/密度可自选）；如需指定实际质量，填「质量覆盖」并留空即恢复默认。</div>
          <div style="display:flex;justify-content:space-between;align-items:center;margin-top:5px">
            <span class="muted">组件 ${l.components.length} 个：${esc(l.components.join(', ') || '无')}</span>
            <button class="btn tiny" data-remove-link="${idx}">删除</button>
          </div>
        </div></div>`;
      } else {
        linksHtml += `<div class="pick-empty">点击上方 Link 按钮展开编辑（名称 / 材料 / 密度 / 质量覆盖 / 组件 / 删除）。</div>`;
      }
    }
    $('step-links').innerHTML = linksHtml;

    // ③ 运动副按钮列表 + 当前运动副编辑卡片
    const typeOpts = [['revolute', 'revolute 转动副'], ['prismatic', 'prismatic 移动副'], ['spherical', 'spherical 球副'], ['fixed', 'fixed 固定副']];
    const typeShort = { revolute: '转动', prismatic: '移动', spherical: '球副', fixed: '固定' };
    let jointRows = '';
    cfg.joints.forEach((j, idx) => {
      const jid = stepJointNavId(j, idx);
      const active = String(ui.joint || '') === jid;
      const hasAnchor = Array.isArray(j.anchor_mm) && j.anchor_mm.length === 3 && j.anchor_mm.every((x) => isNum(x));
      const ok = j.type === 'fixed'
        ? (!!j.parent && !!j.child && !j.resolve_error)
        : (!j.resolve_error && hasAnchor);
      jointRows += `<div class="pick-row">
        <button type="button" class="pick-btn ${active ? 'active' : ''}" data-pick-joint="${esc(jid)}" title="${esc(j.name || j.id)} · ${esc(JOINT_TYPE_LABEL[j.type] || j.type)} · ${esc(linkDisplay(j.parent))} → ${esc(linkDisplay(j.child))}">
          <span class="pb-main">${esc(j.name || j.id)}</span>
          <span class="pb-meta">${esc(typeShort[j.type] || j.type)} · ${esc(linkDisplay(j.parent))} → ${esc(linkDisplay(j.child))}</span>
          <span class="pb-flag ${ok ? 'ok' : 'warn'}" title="${ok ? '已解析 / 配置完整' : '待补全'}">${ok ? '✓' : '⚠'}</span>
        </button>
        <button type="button" class="pick-del-btn" data-remove-joint="${idx}" title="删除该运动副" aria-label="删除运动副 ${esc(j.name || j.id)}">×</button>
      </div>`;
    });
    let jointsHtml = `<div class="pick-head"><span class="pick-title">运动副（${cfg.joints.length}）</span><button id="btn-add-joint" type="button" class="btn tiny">+ 新建运动副</button></div>`;
    if (!cfg.joints.length) {
      jointsHtml += '<div class="muted" style="margin-top:6px">尚未定义运动副。点击上方「+ 新建运动副」，然后在卡片里选择父/子 Link 及对应的圆柱面或球面；也可从下方特征建议中勾选应用或载入示例配置。</div>';
    } else {
      jointsHtml += `<div class="pick-list">${jointRows}</div>`;
      const ajIdx = cfg.joints.findIndex((j, i) => stepJointNavId(j, i) === String(ui.joint || ''));
      if (ajIdx >= 0) {
        const idx = ajIdx;
        const j = cfg.joints[idx];
        let typeSel = '';
        for (const [val, label] of typeOpts) typeSel += `<option value="${val}" ${j.type === val ? 'selected' : ''}>${label}</option>`;
        const is1 = j.type === 'revolute' || j.type === 'prismatic';
        const dis = is1 ? '' : 'disabled';
        const unit = j.type === 'prismatic' ? 'mm' : '°';
        const lo = isNum(j.lower) ? fmtTrim(j.lower, 4) : '';
        const hi = isNum(j.upper) ? fmtTrim(j.upper, 4) : '';
        const hasAnchor = Array.isArray(j.anchor_mm) && j.anchor_mm.length === 3 && j.anchor_mm.every((x) => isNum(x));
        let geoHtml = '';
        if (j.type === 'fixed') {
          geoHtml = `<div class="feat-geo">固定副无需选面：父子 Link 按初始装配相对位姿锁定。</div>`;
        } else {
          const picks = `<div class="line c2 feat-pick">${stepJointFeatureSelect(cfg, j, idx, 'parent')}${stepJointFeatureSelect(cfg, j, idx, 'child')}</div>`;
          let msg = '', cls = 'feat-geo';
          if (j.resolve_error) {
            msg = '⚠ ' + j.resolve_error;
            cls += ' err';
          } else if (j.resolve_summary) {
            msg = '✓ ' + j.resolve_summary;
            cls += ' ok';
          } else if (hasAnchor) {
            const a = j.anchor_mm.map((x) => fmtTrim(x, 2)).join(', ');
            if (j.type === 'spherical') {
              msg = `✓ 已解析球心 (${a}) mm（只读；可在上方重新选面）`;
            } else {
              const ax = (j.axis || []).map((x) => fmtTrim(x, 3)).join(', ');
              msg = `✓ 已解析：轴方向 [${ax}]，轴上点 (${a}) mm（只读；可在上方重新选面）`;
            }
            if (j.parent_fid || j.child_fid) cls += ' ok';
          } else {
            msg = '尚未选择面：请点击上方父面 / 子面的「在模型上选…」按钮，然后直接在 3D 模型中点击' + (j.type === 'spherical' ? '球面（可另选圆柱面校验）' : '圆柱面') + '，平台将自动提取轴线/球心。';
          }
          geoHtml = picks + `<div class="${cls}">${esc(msg)}</div>`;
        }
        jointsHtml += `<div class="pick-detail"><div class="joint-card" data-jidx="${idx}" data-jid="${esc(stepJointNavId(j, idx))}">
          <div class="jhead">
            <input type="text" data-jidx="${idx}" data-jfield="name" value="${esc(j.name)}" placeholder="名称">
            <input type="text" data-jidx="${idx}" data-jfield="id" value="${esc(j.id)}" placeholder="id" style="max-width:92px">
            <button class="btn tiny" data-remove-joint="${idx}">删除</button>
          </div>
          <div class="line c3">
            <label>类型<select data-jidx="${idx}" data-jfield="type">${typeSel}</select></label>
            <label>父 Link<select data-jidx="${idx}" data-jfield="parent">${stepLinkOptions(cfg, j.parent, true)}</select></label>
            <label>子 Link<select data-jidx="${idx}" data-jfield="child">${stepLinkOptions(cfg, j.child, false)}</select></label>
          </div>
          <div class="line part-pick-line">
            <button type="button" class="btn tiny part-pick-btn" data-part-pick="${idx}" data-part-role="parent" title="在 3D 模型上点击零件，设为父 Link（世界固定请用上方下拉选择）" ${cfg.links.length ? '' : 'disabled'}>在 3D 中选父 Link</button>
            <button type="button" class="btn tiny part-pick-btn" data-part-pick="${idx}" data-part-role="child" title="在 3D 模型上点击零件，设为子 Link" ${cfg.links.length ? '' : 'disabled'}>在 3D 中选子 Link</button>
          </div>
          ${geoHtml}
          <div class="line c2">
            <label>下限 (${unit})<input type="text" data-jidx="${idx}" data-jfield="lower" value="${lo}" placeholder="留空=不限" ${dis}></label>
            <label>上限 (${unit})<input type="text" data-jidx="${idx}" data-jfield="upper" value="${hi}" placeholder="留空=不限" ${dis}></label>
          </div>
        </div></div>`;
      } else {
        jointsHtml += `<div class="pick-empty">点击上方运动副按钮展开编辑（类型 / 父·子 Link / 选面 / 限位 / 删除）。</div>`;
      }
    }
    $('step-joints').innerHTML = jointsHtml;

    // 静/动平台、驱动件
    let baseOpts = '<option value="">（请选择）</option>';
    let eeOpts = '<option value="">（请选择）</option>';
    for (const l of cfg.links) {
      baseOpts += `<option value="${esc(l.id)}" ${cfg.base === l.id ? 'selected' : ''}>${esc(l.name || l.id)} [${esc(l.id)}]</option>`;
      eeOpts += `<option value="${esc(l.id)}" ${cfg.ee === l.id ? 'selected' : ''}>${esc(l.name || l.id)} [${esc(l.id)}]</option>`;
    }
    $('step-base').innerHTML = baseOpts;
    $('step-ee').innerHTML = eeOpts;
    let drvHtml = '';
    const cands = cfg.joints.filter((j) => j.type === 'revolute' || j.type === 'prismatic');
    for (const j of cands) {
      const checked = (cfg.drivers || []).includes(j.id);
      drvHtml += `<label class="check-row"><input type="checkbox" data-step-driver="${esc(j.id)}" ${checked ? 'checked' : ''}><span class="jname">${esc(j.name || j.id)}</span><span class="jtype">${esc(j.type)}</span></label>`;
    }
    $('step-drivers').innerHTML = drvHtml || '<div class="muted">配置转动/移动副后可在此勾选驱动件</div>';
    renderSuggestionUI();
    renderStepCollisionUI();
    applyCardSelectionClasses();
    renderTreePanel();
    if (typeof updatePickModeUI === 'function') updatePickModeUI();
  }

  function setStepMsg(text, cls) {
    const el = $('step-msg');
    el.className = 'result-box ' + (cls || '');
    el.innerHTML = text;
  }

  function stepAddLink() {
    const cfg = getStepCfg();
    let n = cfg.links.length + 1;
    while (cfg.links.some((l) => l.id === 'link_' + n)) n++;
    const l = { id: 'link_' + n, name: 'Link ' + n, components: [], material: 'aluminum', density: 2700, mass: null, collision_enabled: true, collision_approximation: '' };
    cfg.links.push(l);
    return l;
  }

  function stepJointLinkHint(j) {
    const miss = [];
    if (!j || !j.parent) miss.push('父 Link');
    if (!j || !j.child) miss.push('子 Link');
    if (!miss.length) return '';
    return '请选择' + miss.join(' 与 ');
  }

  function stepJointFaceHint(j) {
    return j && j.type === 'spherical' ? '请选择球面（可另选圆柱面校验）' : '请选择圆柱面';
  }

  function stepAddJoint(parentId, childId) {
    const cfg = getStepCfg();
    let n = cfg.joints.length + 1;
    while (cfg.joints.some((j) => j.id === 'J' + n)) n++;
    // 新建运动副不自动猜父/子 Link：父/子由用户显式选择（从某个 Link 的「从此 Link 新建」入口进入时才预填该父 Link）
    const parent = parentId || '';
    const child = childId || '';
    const linkHint = stepJointLinkHint({ parent, child });
    const j = {
      id: 'J' + n, name: '运动副 ' + n, type: 'revolute', parent: parent,
      child: child,
      anchor_mm: null, axis: [0, 0, 1], parent_fid: '', child_fid: '',
      resolve_summary: '', resolve_error: (linkHint ? linkHint + '，再在模型上' : '') + '请选择圆柱面', lower: -150, upper: 150,
    };
    cfg.joints.push(j);
    return j;
  }

  function removeStepJoint(idx) {
    const cfg = getStepCfg();
    const j = cfg && cfg.joints ? cfg.joints[idx] : null;
    if (!j) return false;
    if (state.step.pick) cancelFacePick(true);
    if (state.pickPart) cancelPartPick(true);
    if (state.targetPick) cancelTargetPick(true);
    const jid = stepJointNavId(j, idx);
    cfg.drivers = (cfg.drivers || []).filter((d) => d !== j.id);
    cfg.joints.splice(idx, 1);
    const uiJ = stepUi();
    if (String(uiJ.joint || '') === String(jid)) uiJ.joint = '';
    const nav = navNow();
    if (nav.sel && nav.sel.kind === 'joint' && String(nav.sel.id) === String(jid)) nav.sel = null;
    if (String(nav.activeJointId || '') === String(jid)) nav.activeJointId = '';
    renderStepUI();
    if (viewer && viewer.setFeatureHighlight) viewer.setFeatureHighlight([]);
    showToast(`已删除运动副「${j.name || j.id}」`, 'ok');
    return true;
  }

  function initNavEvents() {
    const panel = $('step-nav-panel');
    if (!panel) return;

    const navModelNow = () => {
      const st = state.env && state.env.session;
      return st ? navModel(st) : null;
    };

    panel.addEventListener('click', (ev) => {
      const st = state.env && state.env.session;
      if (!st || state.wizard.step !== 'configure') return;
      const nav = navNow();
      const cfg = st.stage === 'step_config' ? getStepCfg() : null;

      const tabBtn = ev.target.closest('[data-tree-tab]');
      if (tabBtn) {
        if (tabBtn.disabled) return;
        const t = tabBtn.dataset.treeTab;
        if (nav.tab !== t) { nav.tab = t; renderTreePanel(); }
        return;
      }
      const actBtn = ev.target.closest('[data-tree-act]');
      if (actBtn) {
        if (actBtn.disabled) return;
        handleNavToolbarAct(actBtn.dataset.treeAct);
        return;
      }
      const toggle = ev.target.closest('[data-tree-toggle]');
      if (toggle) {
        const key = toggle.dataset.treeToggle || '';
        if (key.startsWith('F:')) {
          const openNow = featureGroupOpen(key.slice(2), navModel(st));
          nav.featFold[key] = !openNow;
        } else {
          nav.collapsed[key] = !nav.collapsed[key];
        }
        renderTreeBody(navModel(st));
        return;
      }
      const eyeL = ev.target.closest('[data-tree-eye-link]');
      if (eyeL) {
        const id = eyeL.dataset.treeEyeLink;
        const l = cfg ? cfg.links.find((x) => String(x.id) === String(id)) : null;
        if (l) {
          const comps = l.components || [];
          const allHidden = comps.length > 0 && comps.every((cid) => nav.hiddenComps.has(cid));
          for (const cid of comps) { if (allHidden) nav.hiddenComps.delete(cid); else nav.hiddenComps.add(cid); }
          renderTreePanel();
        }
        return;
      }
      const eyeB = ev.target.closest('[data-tree-eye-body]');
      if (eyeB) {
        const id = eyeB.dataset.treeEyeBody;
        if (nav.hiddenBodies.has(id)) nav.hiddenBodies.delete(id); else nav.hiddenBodies.add(id);
        renderTreePanel();
        return;
      }
      const propBtn = ev.target.closest('[data-prop-act]');
      if (propBtn) {
        handleNavPropAct(propBtn.dataset.propAct, propBtn.dataset);
        return;
      }
      const row = ev.target.closest('[data-tree-kind]');
      if (row) {
        clearNavHover(false);
        const kind = row.dataset.treeKind;
        const id = row.dataset.treeId;
        if (kind) selectNavItem(kind, id, { scrollLeft: kind === 'link' || kind === 'joint' });
      }
    });

    // 模型树行右键：与 3D 视口共用同一显隐菜单（已隐藏的 Link 行也可在此重新显示）
    panel.addEventListener('contextmenu', (ev) => {
      const st = state.env && state.env.session;
      if (!st || state.wizard.step !== 'configure') return;
      if (st.stage !== 'step_config' && st.stage !== 'ready') return;
      const row = ev.target.closest('[data-tree-kind="link"]');
      if (!row) return;
      const ctx = visCtxNow();
      if (!ctx) return;
      const id = String(row.dataset.treeId || '');
      const key = ctx.isStep ? ('L:' + id) : ('B:' + id);
      if (!ctx.byKey.has(key)) return;
      ev.preventDefault();
      openVisCtxMenuAt(ev.clientX, ev.clientY, { unitKey: key });
    });

    panel.addEventListener('dblclick', (ev) => {
      const st = state.env && state.env.session;
      if (!st || state.wizard.step !== 'configure') return;
      const row = ev.target.closest('[data-tree-kind]');
      if (!row) return;
      const kind = row.dataset.treeKind;
      if (!kind || kind === 'feature') return;
      selectNavItem(kind, row.dataset.treeId, { scrollLeft: true, focus: true, force: true });
    });

    const search = $('tree-search');
    if (search) {
      search.addEventListener('input', () => {
        navNow().filter = search.value || '';
        const st = state.env && state.env.session;
        if (st && state.wizard.step === 'configure') renderTreeBody(navModel(st));
      });
    }

    // ---------- 右侧树/特征列表 ↔ 3D 视口悬停联动（CAD 风格预高亮） ----------
    let navHoverKey = '';
    const clearNavHover = (restore) => {
      if (!navHoverKey) return;
      navHoverKey = '';
      clearTreeHoverClasses();
      if (viewer && viewer.setHoverFeature) viewer.setHoverFeature(null);
      if (restore && typeof applyNavHighlightToViewer === 'function') applyNavHighlightToViewer();
    };
    panel.addEventListener('mouseover', (ev) => {
      const st = state.env && state.env.session;
      if (!st || state.wizard.step !== 'configure') return;
      const tb = $('tree-body');
      if (!tb || !tb.contains(ev.target)) { clearNavHover(false); return; }
      // 特征面行：悬停 → 3D 表面绿色高亮 + 所属 Link 行/分组也标记
      const frow = ev.target.closest('#tree-body .tree-row.t-feature');
      if (frow) {
        const fid = frow.dataset.treeId || '';
        if (navHoverKey === 'F:' + fid) return;
        clearTreeHoverClasses();
        if (viewer && viewer.setHoverFeature) viewer.setHoverFeature(null);
        // 已选中的特征面保持粉色选中态，不再叠加绿色悬停壳
        const navNow0 = navNow();
        if (navNow0.sel && navNow0.sel.kind === 'feature' && navNow0.sel.id === fid) {
          navHoverKey = '';
          return;
        }
        navHoverKey = 'F:' + fid;
        const f = stepFeatureById(fid);
        if (f) {
          if (viewer && viewer.setHoverFeature) viewer.setHoverFeature(f);
          const linkId = f.link;
          document.querySelectorAll('#tree-body .tree-row.t-link').forEach((r) => {
            if (String(r.dataset.treeId) === String(linkId)) r.classList.add('hovering');
          });
          document.querySelectorAll('#tree-body .tree-row.t-fgroup').forEach((r) => {
            if (r.dataset.treeToggle === 'F:' + linkId) r.classList.add('hovering');
          });
          frow.classList.add('hovering');
        }
        return;
      }
      // 结构树 Link 行：悬停 → 3D 预高亮该 Link（不改选中态）
      const lrow = ev.target.closest('#tree-body .tree-row.t-link');
      if (lrow) {
        const lid = lrow.dataset.treeId || '';
        if (navHoverKey === 'L:' + lid) return;
        clearTreeHoverClasses();
        if (viewer && viewer.setHoverFeature) viewer.setHoverFeature(null);
        const navNow1 = navNow();
        const selFeat1 = (navNow1.sel && navNow1.sel.kind === 'feature') ? stepFeatureById(navNow1.sel.id) : null;
        if ((navNow1.sel && navNow1.sel.kind === 'link' && String(navNow1.sel.id) === String(lid)) ||
            (selFeat1 && String(selFeat1.link) === String(lid))) {
          navHoverKey = '';
          return;
        }
        navHoverKey = 'L:' + lid;
        const cfg = st.stage === 'step_config' ? getStepCfg() : null;
        const l = cfg ? (cfg.links || []).find((x) => String(x.id) === String(lid)) : null;
        if (l && viewer && viewer.setSelectionHighlight) {
          viewer.setSelectionHighlight({ compIds: l.components || [], color: 0x38bdf8, intensity: 0.26 });
        }
        lrow.classList.add('hovering');
        return;
      }
      if (navHoverKey) {
        const other = ev.target.closest('#tree-body .tree-row');
        if (other) {
          navHoverKey = '';
          clearTreeHoverClasses();
          if (viewer && viewer.setHoverFeature) viewer.setHoverFeature(null);
        }
      }
    });
    panel.addEventListener('mouseleave', () => clearNavHover(true));
    const tbEl = $('tree-body');
    if (tbEl) tbEl.addEventListener('mouseleave', () => clearNavHover(true));
  }

  function handleNavToolbarAct(act) {
    const st = state.env && state.env.session;
    if (!st) return;
    const nav = navNow();
    if (act === 'add-link') {
      const l = stepAddLink();
      renderStepUI();
      selectNavItem('link', l.id, { scrollLeft: true });
    } else if (act === 'add-joint') {
      const j = stepAddJoint();
      const cfg = getStepCfg();
      const idx = cfg.joints.indexOf(j);
      renderStepUI();
      selectNavItem('joint', stepJointNavId(j, idx), { scrollLeft: true });
    } else if (act === 'detect') {
      runFeatureSuggest(false);
    } else if (act === 'collapse') {
      nav.collapsed = {};
      for (const l of navModel(st).links) nav.collapsed['L:' + l.id] = true;
      nav.featFold = {};
      for (const l of navModel(st).links) nav.featFold['F:' + l.id] = false;
      renderTreePanel();
    } else if (act === 'expand') {
      nav.collapsed = {};
      nav.featFold = {};
      renderTreePanel();
    } else if (act === 'show-all') {
      nav.hiddenComps.clear();
      nav.hiddenBodies.clear();
      renderTreePanel();
    } else if (act === 'fit') {
      viewer.setView('iso');
    }
  }

  function handleNavPropAct(act, data) {
    const st = state.env && state.env.session;
    if (!st) return;
    const nav = navNow();
    const cfg = st.stage === 'step_config' ? getStepCfg() : null;
    const id = data.id || '';
    if (act === 'set-base' && cfg) {
      cfg.base = id;
      renderStepUI();
      showToast(`静平台已设为 ${linkNameOf(id)}`, 'ok');
    } else if (act === 'set-ee' && cfg) {
      cfg.ee = id;
      renderStepUI();
      showToast(`动平台已设为 ${linkNameOf(id)}`, 'ok');
    } else if (act === 'add-joint-from-link' && cfg) {
      const j = stepAddJoint(id);
      const idx = cfg.joints.indexOf(j);
      renderStepUI();
      selectNavItem('joint', stepJointNavId(j, idx), { scrollLeft: true });
    } else if (act === 'focus-left') {
      selectNavItem(data.kind, id, { scrollLeft: true, focus: data.focus === '1', smooth: false });
    } else if (act === 'focus-parent' || act === 'focus-child') {
      if (id && id !== '__world__') selectNavItem('link', id, { scrollLeft: true });
    } else if (act === 'del-joint') {
      if (cfg) {
        const idx = cfg.joints.findIndex((j, i) => stepJointNavId(j, i) === String(id));
        if (idx >= 0) removeStepJoint(idx);
      } else if (st.stage === 'ready') {
        deleteReadyJoint(id);
      }
    } else if (act === 'bind-feature' && cfg) {
      const f = stepFeatureById(id);
      const aj = activeStepJoint();
      if (f && aj) bindFeatureToStepJoint(aj.raw, data.role || 'parent', f);
    }
  }

  function initStepEvents() {
    const root = $('left-step');

    root.addEventListener('input', (ev) => {
      const t = ev.target;
      const cfg = getStepCfg();
      if (t.dataset.linkIdx !== undefined && t.dataset.linkField) {
        const idx = Number(t.dataset.linkIdx);
        const l = cfg.links[idx];
        if (!l) return;
        const f = t.dataset.linkField;
        if (f === 'density') {
          const v = parseFloat(t.value);
          l.density = isFinite(v) && v > 0 ? v : 2700;
        } else if (f === 'mass') {
          l.mass = String(t.value).trim() === '' ? null : String(t.value).trim();
        } else {
          l[f] = t.value;
          if (f === 'material') {
            const rho = MATERIAL_DENSITY[t.value] || 2700;
            l.density = rho;
            const card = t.closest('.link-card');
            const din = card ? card.querySelector('input[data-link-field="density"]') : null;
            if (din) din.value = rho;
          }
        }
      } else if (t.dataset.jidx !== undefined) {
        const idx = Number(t.dataset.jidx);
        const j = cfg.joints[idx];
        if (!j) return;
        if (t.dataset.jarr) {
          const arr = t.dataset.jarr;
          const ai = Number(t.dataset.aidx);
          const v = parseFloat(t.value);
          j[arr][ai] = isFinite(v) ? v : 0;
        } else if (t.dataset.jfield === 'lower' || t.dataset.jfield === 'upper') {
          const v = parseFloat(t.value);
          j[t.dataset.jfield] = t.value.trim() === '' || !isFinite(v) ? null : v;
        } else if (t.dataset.jfield === 'name' || t.dataset.jfield === 'id') {
          j[t.dataset.jfield] = t.value;
        }
      }
    });

    root.addEventListener('change', (ev) => {
      const t = ev.target;
      const cfg = getStepCfg();
      if (t.dataset.stepColLink !== undefined) {
        const idx = Number(t.dataset.stepColLink);
        const l = cfg.links[idx];
        if (l) l.collision_enabled = !!t.checked;
        renderStepCollisionUI();
        return;
      }
      if (t.dataset.stepColApprox !== undefined) {
        const idx = Number(t.dataset.stepColApprox);
        const l = cfg.links[idx];
        if (l) l.collision_approximation = t.value || '';
        renderStepCollisionUI();
        return;
      }
      if (t.id === 'step-col-approx') {
        if (!cfg.physics) cfg.physics = { collision_approximation: 'convexHull', self_collision: false };
        cfg.physics.collision_approximation = t.value || 'convexHull';
        return;
      }
      if (t.id === 'step-col-self') {
        if (!cfg.physics) cfg.physics = { collision_approximation: 'convexHull', self_collision: false };
        cfg.physics.self_collision = !!t.checked;
        return;
      }
      if (t.dataset.sugCheck !== undefined) {
        const idx = Number(t.dataset.sugCheck);
        const ch = state.step.sugChoices[idx] || { checked: false, type: (state.step.suggestions[idx] || {}).type || 'revolute' };
        ch.checked = !!t.checked;
        state.step.sugChoices[idx] = ch;
        const row = t.closest('.sug-pick-row');
        if (row) row.classList.toggle('off', !ch.checked);
        const card = document.querySelector(`#step-suggestions .sug-card[data-sug-card="${idx}"]`);
        if (card) card.classList.toggle('off', !ch.checked);
        return;
      }
      if (t.dataset.sugType !== undefined) {
        const idx = Number(t.dataset.sugType);
        const ch = state.step.sugChoices[idx] || { checked: false, type: 'revolute' };
        ch.type = t.value;
        state.step.sugChoices[idx] = ch;
        renderSuggestionUI();
        return;
      }
      if (t.dataset.compSelect !== undefined) {
        const cid = t.dataset.compSelect;
        const lid = t.value;
        for (const l of cfg.links) {
          l.components = l.components.filter((x) => x !== cid);
        }
        if (lid) {
          const l = cfg.links.find((x) => x.id === lid);
          if (l) l.components.push(cid);
        }
        renderStepUI();
        setStepMsg('组件归属已更新，正在按新 Link 分组重新识别…', '');
        scheduleFeatureSuggest();
      } else if (t.dataset.linkIdx !== undefined && t.dataset.linkField === 'id') {
        // 重命名 link id 后，同步关节/平台/驱动引用
        const idx = Number(t.dataset.linkIdx);
        const oldId = t.dataset._oldId;
        const newId = t.value.trim();
        const l = cfg.links[idx];
        if (!l) return;
        if (!newId) { l.id = oldId || l.id; renderStepUI(); return; }
        // 找重名
        if (cfg.links.some((x, i) => i !== idx && x.id === newId)) {
          showToast('Link id 已存在：' + newId, 'err');
          l.id = oldId || l.id;
          renderStepUI();
          return;
        }
        if (oldId && oldId !== newId) {
          for (const j of cfg.joints) {
            if (j.parent === oldId) j.parent = newId;
            if (j.child === oldId) j.child = newId;
          }
          if (cfg.base === oldId) cfg.base = newId;
          if (cfg.ee === oldId) cfg.ee = newId;
        }
        const prevLid = String(l.id);
        l.id = newId;
        // 保持当前展开的 Link 详情/模型树选中跟随新 id，避免重命名后详情被收起
        const uiL = stepUi();
        if (String(uiL.link || '') === prevLid) uiL.link = newId;
        const navL = navNow();
        if (navL.sel && navL.sel.kind === 'link' && String(navL.sel.id) === prevLid) navL.sel.id = newId;
        renderStepUI();
        scheduleFeatureSuggest();
      } else if (t.dataset.linkIdx !== undefined && t.dataset.linkField === 'name') {
        renderSuggestionUI();
        renderTreePanel();
      } else if (t.dataset.linkIdx !== undefined && (t.dataset.linkField === 'material' || t.dataset.linkField === 'density')) {
        renderTreePanel();
      } else if (t.dataset.jidx !== undefined && t.dataset.jfield) {
        const idx = Number(t.dataset.jidx);
        const j = cfg.joints[idx];
        if (!j) return;
        const f = t.dataset.jfield;
        if (f === 'type') {
          j.type = t.value;
          clearFacePickOnJointChange(idx);
          if (j.type === 'revolute' && !isNum(j.lower) && !isNum(j.upper)) { j.lower = -180; j.upper = 180; }
          if (j.type === 'prismatic' && !isNum(j.lower) && !isNum(j.upper)) { j.lower = -100; j.upper = 100; }
          if (j.type === 'fixed') {
            j.parent_fid = ''; j.child_fid = ''; j.anchor_mm = [0, 0, 0]; j.axis = [0, 0, 1];
            const lh = stepJointLinkHint(j);
            j.resolve_error = lh; j.resolve_summary = lh ? '' : '固定副：无需选择圆柱面/球面。';
            renderStepUI();
            viewer.setFeatureHighlight([]);
            return;
          }
          // 切换类型后，剔除新类型不接受的已选面（例如转动副不接受球面）
          const allowed = stepFeatureKindAllowed(j.type);
          for (const role of ['parent', 'child']) {
            const key = role + '_fid';
            if (!j[key]) continue;
            const feat = stepFeatureById(j[key]);
            const linkId = role === 'parent' ? j.parent : j.child;
            if (!feat || !allowed.includes(feat.kind) || feat.link !== linkId) j[key] = '';
          }
          j.anchor_mm = null; j.resolve_summary = ''; j.resolve_error = '';
          const linkHint = stepJointLinkHint(j);
          if (linkHint) {
            j.resolve_error = linkHint;
            renderStepUI();
            viewer.setFeatureHighlight([]);
            return;
          }
          if (!j.parent_fid && !j.child_fid) {
            j.resolve_error = stepJointFaceHint(j);
            renderStepUI();
            viewer.setFeatureHighlight([]);
            return;
          }
          afterJointGeomEdit(idx);
          return;
        } else if (f === 'parent' || f === 'child') {
          applyStepJointLinkChange(idx, f, t.value);
          return;
        } else if (f === 'id') {
          clearFacePickOnJointChange(idx);
          const old = t.dataset._oldId;
          const newId = t.value.trim() || old;
          const prevJid = String(j.id);
          if (old && old !== newId) {
            cfg.drivers = (cfg.drivers || []).map((d) => d === old ? newId : d);
          }
          j.id = newId;
          // 保持当前展开的运动副详情/模型树选中跟随新 id
          const uiJ = stepUi();
          if (String(uiJ.joint || '') === prevJid) uiJ.joint = newId;
          const navJ = navNow();
          if (navJ.sel && navJ.sel.kind === 'joint' && String(navJ.sel.id) === prevJid) navJ.sel.id = newId;
          if (String(navJ.activeJointId || '') === prevJid) navJ.activeJointId = newId;
          renderStepUI();
        } else if (f === 'name') {
          j.name = t.value;
          renderTreePanel();
        } else if (f === 'lower' || f === 'upper') {
          const v = parseFloat(t.value);
          j[f] = t.value.trim() === '' || !isFinite(v) ? null : v;
          renderTreePanel();
        }
      } else if (t.id === 'step-base') {
        cfg.base = t.value;
        renderTreePanel();
      } else if (t.id === 'step-ee') {
        cfg.ee = t.value;
        renderTreePanel();
      } else if (t.dataset.stepDriver !== undefined) {
        const did = t.dataset.stepDriver;
        cfg.drivers = cfg.drivers || [];
        if (t.checked) { if (!cfg.drivers.includes(did)) cfg.drivers.push(did); }
        else cfg.drivers = cfg.drivers.filter((x) => x !== did);
        renderTreePanel();
      }
    });

    // 记录旧 Link/Joint id（focus 时）
    root.addEventListener('focusin', (ev) => {
      const t = ev.target;
      if (t.dataset && t.dataset.jfield === 'id' && t.dataset.jidx !== undefined) {
        t.dataset._oldId = getStepCfg().joints[Number(t.dataset.jidx)].id;
      }
      if (t.dataset && t.dataset.linkField === 'id' && t.dataset.linkIdx !== undefined) {
        t.dataset._oldId = getStepCfg().links[Number(t.dataset.linkIdx)].id;
      }
      // 左侧卡片与右侧模型树选择双向同步
      const fcard = t.closest ? t.closest('#left-step .joint-card') : null;
      if (fcard) {
        selectNavItem('joint', fcard.dataset.jid, { scrollLeft: false });
      } else {
        const lcard = t.closest ? t.closest('#left-step .link-card') : null;
        if (lcard) selectNavItem('link', lcard.dataset.lid, { scrollLeft: false });
      }
    });

    // 点击左侧卡片空白区域也同步选中模型树（不抢按钮/输入框事件）
    root.addEventListener('click', (ev) => {
      if (ev.target.closest('button')) return;
      const card = ev.target.closest('.joint-card, .link-card');
      if (!card) return;
      if (card.classList.contains('joint-card')) {
        const idx = Number(card.dataset.jidx);
        const j = getStepCfg().joints[idx];
        if (j) selectNavItem('joint', stepJointNavId(j, idx), { scrollLeft: false });
      } else {
        selectNavItem('link', card.dataset.lid, { scrollLeft: false });
      }
    });

    root.addEventListener('click', (ev) => {
      const t = ev.target.closest('button');
      if (!t) return;
      const cfg = getStepCfg();
      if (t.dataset.pickComp !== undefined) {
        const ui = stepUi();
        const cid = String(t.dataset.pickComp);
        ui.comp = String(ui.comp) === cid ? '' : cid;
        renderStepUI();
        return;
      }
      if (t.dataset.pickLink !== undefined) {
        selectNavItem('link', t.dataset.pickLink, { scrollLeft: false });
        return;
      }
      if (t.dataset.pickJoint !== undefined) {
        selectNavItem('joint', t.dataset.pickJoint, { scrollLeft: false });
        return;
      }
      if (t.dataset.pickCol !== undefined) {
        const ui = stepUi();
        const idxStr = String(t.dataset.pickCol);
        ui.col = String(ui.col) === idxStr ? '' : Number(idxStr);
        renderStepCollisionUI();
        return;
      }
      if (t.dataset.pickSug !== undefined) {
        const ui = stepUi();
        const idx = Number(t.dataset.pickSug);
        ui.sug = ui.sug === idx ? -1 : idx;
        renderSuggestionUI();
        return;
      }
      if (t.dataset.partPick !== undefined) {
        startPartPickStep(Number(t.dataset.partPick), t.dataset.partRole);
        return;
      }
      if (t.dataset.facePick !== undefined) {
        startFacePick(Number(t.dataset.facePick), t.dataset.faceRole);
        return;
      }
      if (t.id === 'btn-add-link') {
        const l = stepAddLink();
        renderStepUI();
        selectNavItem('link', l.id, { scrollLeft: true });
      } else if (t.dataset.removeLink !== undefined) {
        const idx = Number(t.dataset.removeLink);
        const l = cfg.links[idx];
        if (!l) return;
        if (state.step.pick) cancelFacePick(true);
        if (state.pickPart) cancelPartPick(true);
        cfg.links.splice(idx, 1);
        if (cfg.base === l.id) cfg.base = '';
        if (cfg.ee === l.id) cfg.ee = '';
        for (const j of cfg.joints) {
          if (j.parent === l.id) {
            j.parent = '__world__';
            j.parent_fid = ''; j.anchor_mm = null; j.resolve_summary = ''; j.resolve_error = '父 Link 已删除，请重新选择父/子 Link 与面';
          }
          if (j.child === l.id) {
            j.child = '';
            j.child_fid = ''; j.anchor_mm = null; j.resolve_summary = ''; j.resolve_error = '子 Link 已删除，请重新选择父/子 Link 与面';
          }
        }
        renderStepUI();
        scheduleFeatureSuggest();
      } else if (t.id === 'btn-add-joint') {
        const j = stepAddJoint();
        const idx = cfg.joints.indexOf(j);
        renderStepUI();
        selectNavItem('joint', stepJointNavId(j, idx), { scrollLeft: true });
      } else if (t.dataset.removeJoint !== undefined) {
        const idx = Number(t.dataset.removeJoint);
        removeStepJoint(idx);
      } else if (t.id === 'btn-step-demo') {
        onStepDemo();
      } else if (t.id === 'btn-step-build') {
        onStepBuild();
      } else if (t.id === 'btn-detect-features') {
        runFeatureSuggest(false);
      } else if (t.id === 'btn-apply-suggestions') {
        applySuggestions();
      }
    });

    const pickCancel = $('pick-mode-cancel');
    if (pickCancel) pickCancel.addEventListener('click', () => {
      if (state.targetPick) cancelTargetPick();
      else if (state.pickPart) cancelPartPick();
      else cancelFacePick();
    });
  }

  async function onStepDemo() {
    const sid0 = sid();
    if (!sid0) return;
    const btn = $('btn-step-demo');
    setBtnLoading(btn, true);
    try {
      const res = await apiPost('/api/step/demo_config', { session_id: sid0 });
      if (!res.config) {
        setStepMsg(esc(res.message || '该 STEP 不符合内置示例模板，请手动配置。'), 'warn');
        showToast('无内置示例配置', 'err');
        return;
      }
      state.step.cfg = builderFromConfig(res.config);
      state.step.suggestions = [];
      state.step.sugChoices = {};
      state.step.featMeta = null;
      state.step.features = [];
      state.step.sugSeq++;
      state.step.ui = { comp: '', link: '', joint: '', col: '', sug: -1 };
      state.nav = blankNav();
      viewer.setFeatureHighlight([]);
      viewer.setSelectionHighlight({ compIds: [], bodyIds: [] });
      renderStepUI();
      await runFeatureSuggest(true);
      setStepMsg('已载入 3-RRS 示例配置（由圆柱面/球面特征识别生成，关节卡片可直接查看/改选圆柱面与球面）：8 个 Link、9 个运动副、驱动 R1×3；可继续修改后点击「生成 USD 并进入建模」。', 'ok');
      showToast('示例配置已载入');
    } catch (err) {
      setStepMsg('载入失败：' + esc(err.message), 'err');
      showToast(err.message, 'err');
    } finally {
      setBtnLoading(btn, false);
    }
  }

  async function onStepBuild() {
    const sid0 = sid();
    if (!sid0) return;
    const btn = $('btn-step-build');
    const bcfg = getStepCfg();
    // 若还有已选面但尚未完成解析/被改过 Link 的运动副，先补解析一次
    for (let i = 0; i < bcfg.joints.length; i++) {
      const j = bcfg.joints[i];
      if (!j || j.type === 'fixed') continue;
      const hasAnchor = Array.isArray(j.anchor_mm) && j.anchor_mm.length === 3 && j.anchor_mm.every((x) => isNum(x));
      if ((j.parent_fid || j.child_fid) && !hasAnchor) await resolveJointGeometry(i, { quiet: true });
    }
    renderStepUI();
    for (const l of bcfg.links) {
      const raw = l.mass;
      if (raw !== null && raw !== undefined && String(raw).trim() !== '') {
        const m = Number(raw);
        if (!isFinite(m) || m <= 0) {
          const msg = `Link「${l.name || l.id}」质量覆盖无效：需为 > 0 的数字（留空则按体积×密度自动计算）`;
          setStepMsg(esc(msg), 'warn');
          showToast(msg, 'err');
          return;
        }
      }
    }
    for (const j of bcfg.joints) {
      const linkHint = stepJointLinkHint(j);
      if (linkHint) {
        const msg = `运动副「${j.name || j.id}」${linkHint}`;
        setStepMsg(esc(msg), 'warn');
        showToast(msg, 'err');
        return;
      }
      if (j.parent === j.child) {
        const msg = `运动副「${j.name || j.id}」父 Link 与子 Link 不能相同`;
        setStepMsg(esc(msg), 'warn');
        showToast(msg, 'err');
        return;
      }
      if (j.type === 'fixed') continue;
      if (j.resolve_error) {
        const msg = `运动副「${j.name || j.id}」面解析未通过：${j.resolve_error}`;
        setStepMsg(esc(msg), 'warn');
        showToast(msg, 'err');
        return;
      }
      const hasAnchor = Array.isArray(j.anchor_mm) && j.anchor_mm.length === 3 && j.anchor_mm.every((x) => isNum(x));
      if (!hasAnchor) {
        const msg = `请为运动副「${j.name || j.id}」选择${j.type === 'spherical' ? '球面' : '圆柱面'}（不需要输入坐标）`;
        setStepMsg(esc(msg), 'warn');
        showToast(msg, 'err');
        return;
      }
    }
    if (!bcfg.base || !bcfg.ee) {
      setStepMsg('请先选择静平台 base 与动平台 ee。', 'warn');
      showToast('请选择静平台和动平台', 'err');
      return;
    }
    const cfg = configFromBuilder(bcfg);
    const savedCfg = JSON.parse(JSON.stringify(cfg));
    setBtnLoading(btn, true);
    setStepMsg('正在构建 Mechanism、进行螺旋理论建模并导出 UsdPhysics 文件…', '');
    try {
      let res;
      let recovered = false;
      try {
        res = await apiPost('/api/step/build', { session_id: sid0, config: cfg });
      } catch (err0) {
        const emsg0 = (err0 && err0.message) ? err0.message : String(err0);
        // 会话失效自动恢复：本机后端若被重启/升级过，旧 session_id 会失效（「会话不存在或已过期」）。
        // STEP 配置全在前端 state.step.cfg 里，仍保留着上传的 File → 自动重传同一文件拿到新会话，
        // 再把保存的配置原样重放给 /api/step/build，用户无需重新选文件、重新配 Link/运动副。
        if (!/会话不存在|已过期/.test(emsg0) || !state.lastStepFile) throw err0;
        setStepMsg('检测到本机会话已失效（本机计算服务可能刚重启），正在自动重新导入 STEP 并恢复 Link / 运动副配置后重试生成…', 'warn');
        showToast('会话已失效，正在自动重新导入并恢复配置…');
        const b64 = await fileToBase64(state.lastStepFile);
        const up = await apiPost('/api/upload', { filename: state.lastStepFile.name || 'model.step', data_base64: b64 });
        if (!up.session || up.session.stage !== 'step_config') throw new Error('自动重新导入后未回到 STEP 配置阶段');
        clearTimeout(suggestTimer);
        handleEnvelope(up);
        // handleEnvelope 会按新会话重置 builder；把刚才校验通过的配置填回去并标记为当前会话
        state.step.cfg = builderFromConfig(savedCfg);
        state.step.initializedSession = up.session.session_id;
        state.step.info = up.session.step || null;
        renderStepUI();
        clearTimeout(suggestTimer);
        setStepMsg('已自动恢复会话与配置，正在重新生成 USD…', '');
        res = await apiPost('/api/step/build', { session_id: sid(), config: savedCfg });
        recovered = true;
      }
      viewer.setFeatureHighlight([]);
      handleEnvelope(res);
      if (recovered) setStepMsg('USD 已生成（已自动恢复会话并保留原 Link / 运动副配置）。', 'ok');
      const linkHtml = res.usd_url ? `<a href="${esc(res.usd_url)}" download="${esc(res.file_name || '')}">下载生成的 USD：${esc(res.file_name || '')}</a>` : '';
      if ($('export-links')) $('export-links').innerHTML = linkHtml;
      if ($('export-links-main')) $('export-links-main').innerHTML = linkHtml;
      resetWizardModeling();
      setWizardStep('model', true);
      renderModelingResult();
      showToast('USD 已生成，已进入运动学建模与计算', 'ok');
    } catch (err) {
      setStepMsg('生成失败：' + esc(err.message), 'err');
      showToast('生成 USD 失败：' + err.message, 'err');
    } finally {
      setBtnLoading(btn, false);
      refreshWizardGating();
    }
  }

  // ===========================================================================
  // 3. 主界面（ready 阶段）渲染
  // ===========================================================================
  function updateHeader(env) {
    const st = env.session;
    const chip = $('session-chip');
    if (!st) return;
    if (st.stage === 'ready') {
      const nB = (st.bodies || []).length, nJ = (st.joints || []).length;
      chip.textContent = `${st.name} · ${nB} 刚体 / ${nJ} 关节`;
      chip.className = 'session-chip ok';
    } else if (st.stage === 'step_config') {
      const nC = (st.step && st.step.components) ? st.step.components.length : 0;
      chip.textContent = `${st.name} · STEP 配置阶段（${nC} 组件）`;
      chip.className = 'session-chip';
    }
    if (typeof updateHiddenPill === 'function') updateHiddenPill();
  }

  function updateHud(st, an) {
    if (!st) return;
    const nameEl = $('hud-model-name'), statsEl = $('hud-stats');
    const nameTxt = st.name || '未命名机构';
    nameEl.textContent = nameTxt;
    nameEl.title = nameTxt;
    let statsTxt = '';
    if (st.stage === 'ready' && an) {
      const p = an.platform;
      statsTxt = `${(st.source_type || '').toUpperCase()} · 刚体 ${st.bodies.length} · 关节 ${st.joints.length} · 驱动 ${st.drivers.length} · 平台 ${p.dof_screw} DOF (${p.type}) · 支链 ${an.limbs.length}`;
    } else if (st.stage === 'step_config') {
      const nC = st.step && st.step.components ? st.step.components.length : 0;
      statsTxt = `STEP 配置阶段 · 组件 ${nC} 个 · 等待生成 USD`;
    }
    statsEl.textContent = statsTxt;
    statsEl.title = statsTxt;
  }

  function renderReadyStatic(env) {
    const st = env.session;
    $('left-step').classList.add('hidden');
    $('left-configure-ready').classList.remove('hidden');
    $('left-ready').classList.remove('hidden');
    $('right-empty').classList.add('hidden');
    $('right-content').classList.remove('hidden');

    // 下拉：静/动平台
    const selBase = $('sel-base'), selEe = $('sel-ee');
    let ob = '', oe = '';
    for (const b of st.bodies) {
      const label = `${b.name} [${b.id.split('/').pop()}]`;
      ob += `<option value="${esc(b.id)}" ${b.id === st.base ? 'selected' : ''}>${esc(label)}</option>`;
      oe += `<option value="${esc(b.id)}" ${b.id === st.ee ? 'selected' : ''}>${esc(label)}</option>`;
    }
    selBase.innerHTML = ob;
    selEe.innerHTML = oe;
    renderDiagnostics(st);
    renderReadyJoints(st);
    renderCollisionUI(st);
    const jr = $('joints-result');
    if (jr) {
      jr.className = 'result-box';
      const d = st.diagnostics || {};
      jr.innerHTML = `当前 ${ (st.joints || []).length } 个运动副 · 螺旋自由度 <b>${d.dof_screw !== undefined ? d.dof_screw : '—'}</b> · 驱动 <b>${d.drivers_count !== undefined ? d.drivers_count : '—'}</b>。修改运动副后点击上方按钮应用。`;
    }
    if (state.wizard.step === 'configure') renderTreePanel();
  }

  function renderDiagnostics(st) {
    const el = $('diag-summary');
    if (!el) return;
    const d = st && st.diagnostics;
    if (!d) { el.innerHTML = ''; return; }
    const types = (d.supported_joint_types || []).join(' / ') || '—';
    let html = `<div><b>通用建模诊断</b>：活跃刚体 ${d.active_bodies}/${d.total_bodies} · 关节类型 [${esc(types)}] · 螺旋自由度 <b>${d.dof_screw}</b> · 驱动 <b>${d.drivers_count}</b> ` +
      (d.driver_match ? '<span class="badge ok">驱动完备</span>' : (d.issues && d.issues.length ? '<span class="badge warn">需检查</span>' : '<span class="badge gray">—</span>')) + '</div>';
    if (d.issues && d.issues.length) {
      html += '<ul class="diag-issues">' + d.issues.map((x) => `<li>${esc(x)}</li>`).join('') + '</ul>';
    } else {
      html += `<div class="muted tiny">${esc(d.solver || '')} · 当前配置通过连通性 / 驱动完备性检查。</div>`;
    }
    el.innerHTML = html;
  }

  // ---------- 第二步：运动副确认 / 编辑（USD / URDF ready 阶段） ----------
  function jointLimitDisplay(j, key) {
    const v = j[key];
    if (!isNum(v)) return '';
    if (j.type === 'revolute') return fmtTrim(Number(v) / DEG, 3);
    if (j.type === 'prismatic') return fmtTrim(Number(v) * 1000, 3);
    return '';
  }

  function jointLimitSummary(type, loRaw, hiRaw) {
    if (type !== 'revolute' && type !== 'prismatic') return `无限位（${type}）`;
    const unit = type === 'prismatic' ? 'mm' : '°';
    const lo = String(loRaw || '').trim();
    const hi = String(hiRaw || '').trim();
    if (lo === '' && hi === '') return '不限位';
    return `限位 [${lo === '' ? '−∞' : lo}, ${hi === '' ? '+∞' : hi}] ${unit}`;
  }

  function updateReadyJointCardControls(card) {
    if (!card) return;
    const typeSel = card.querySelector('select[data-rj-type]');
    if (!typeSel) return;
    const t = typeSel.value;
    const is1 = t === 'revolute' || t === 'prismatic';
    const unit = t === 'prismatic' ? 'mm' : '°';
    card.querySelectorAll('input[data-rj-axis]').forEach((inp) => { inp.disabled = !is1; });
    const lo = card.querySelector('input[data-rj-lower]');
    const hi = card.querySelector('input[data-rj-upper]');
    const loLb = card.querySelector('[data-rj-limit-label="lower"]');
    const hiLb = card.querySelector('[data-rj-limit-label="upper"]');
    const tag = card.querySelector('[data-rj-limit-tag]');
    if (lo && hi) {
      lo.disabled = !is1; hi.disabled = !is1;
      if (is1) {
        if (loLb) loLb.textContent = `下限 (${unit})`;
        if (hiLb) hiLb.textContent = `上限 (${unit})`;
        if (t === 'revolute') { lo.placeholder = '下限 (°) 留空不限'; hi.placeholder = '上限 (°) 留空不限'; }
        else { lo.placeholder = '下限 (mm) 留空不限'; hi.placeholder = '上限 (mm) 留空不限'; }
      } else {
        if (loLb) loLb.textContent = '下限（不适用）';
        if (hiLb) hiLb.textContent = '上限（不适用）';
      }
    }
    if (tag) {
      tag.textContent = is1 ? jointLimitSummary(t, lo ? lo.value : '', hi ? hi.value : '') : jointLimitSummary(t, '', '');
      tag.className = 'rj-lim' + ((is1 && ((lo && lo.value.trim() === '') || (hi && hi.value.trim() === ''))) ? ' warn' : '');
    }
  }

  // ---------- ready 阶段：按圆柱面 / 球面特征面新建运动副（草稿卡） ----------
  function readyBodyName(st, id) {
    if (id === '__world__') return '世界 __world__';
    const b = ((st && st.bodies) || []).find((x) => String(x.id) === String(id));
    return b ? (b.name || b.id) : String(id || '');
  }

  function readyBodyFeatures(st, bodyId, jtype) {
    if (!bodyId || bodyId === '__world__') return [];
    const allowed = stepFeatureKindAllowed(jtype);
    if (!allowed.length) return [];
    let src = (st && Array.isArray(st.features) && st.features.length) ? st.features : [];
    if (!src.length) src = (state.step && state.step.features) || [];
    return src.filter((f) => f && String(f.body || f.link) === String(bodyId) && allowed.includes(f.kind));
  }

  function readyFeatureById(st, fid) {
    if (!fid) return null;
    let src = (st && Array.isArray(st.features) && st.features.length) ? st.features : [];
    if (!src.length) src = (state.step && state.step.features) || [];
    return src.find((f) => String(f.fid) === String(fid)) || null;
  }

  function readyDraftJointPayload(d, forAdd) {
    const out = {
      type: d.type,
      parent: d.parent,
      child: d.child,
      parent_fid: d.type === 'fixed' ? '' : (d.parent_fid || ''),
      child_fid: d.type === 'fixed' ? '' : (d.child_fid || ''),
    };
    if (forAdd) {
      const nm = String(d.name == null ? '' : d.name).trim();
      if (nm) out.name = nm;
      if (d.type === 'revolute' || d.type === 'prismatic') {
        const parseLim = (raw) => {
          const txt = String(raw == null ? '' : raw).trim();
          if (txt === '') return null;
          const v = parseFloat(txt);
          return isFinite(v) ? v : NaN;
        };
        out.lower = parseLim(d.lower);
        out.upper = parseLim(d.upper);
      }
    }
    return out;
  }

  function updateReadyDraftResolveUI() {
    const d = state.readyDraft;
    const card = document.querySelector('#ready-joints-list [data-rj-draft]');
    if (!d || !card) return;
    const box = card.querySelector('[data-rjd-resolve]');
    if (box) {
      const r = d.resolve;
      if (!r) {
        box.className = 'feat-geo';
        box.textContent = '选择父/子刚体与圆柱面 / 球面后自动解析锚点与轴向（无需手输坐标）。';
      } else if (r.resolving) {
        box.className = 'feat-geo';
        box.textContent = '正在解析特征面几何…';
      } else if (r.ok) {
        box.className = 'feat-geo ok';
        box.textContent = '✓ ' + (r.summary || '');
      } else {
        box.className = 'feat-geo' + (r.pending ? '' : ' err');
        box.textContent = (r.pending ? '' : '⚠ ') + (r.error || '');
      }
    }
    const addBtn = card.querySelector('[data-rjd-add]');
    if (addBtn) {
      const ok = !!(d.resolve && d.resolve.ok);
      addBtn.disabled = !ok || !!d.resolve.resolving;
      addBtn.title = ok ? '按所选特征面新建运动副并原子重建闭环模型' : '请先选择父/子刚体并选定圆柱面 / 球面特征面，等待几何解析通过';
    }
    const tag = card.querySelector('[data-rjd-limit-tag]');
    if (tag) {
      const is1 = d.type === 'revolute' || d.type === 'prismatic';
      const sum = is1 ? jointLimitSummary(d.type, d.lower, d.upper) : jointLimitSummary(d.type, '', '');
      tag.textContent = sum;
      tag.className = 'rj-lim' + ((is1 && ((String(d.lower == null ? '' : d.lower).trim() === '') || (String(d.upper == null ? '' : d.upper).trim() === ''))) ? ' warn' : '');
    }
  }

  function readyDraftFaceBox(st, d, role) {
    const isParent = role === 'parent';
    const bodyId = isParent ? d.parent : d.child;
    const fid = (isParent ? d.parent_fid : d.child_fid) || '';
    const title = isParent ? '父侧面' : '子侧面';
    if (!bodyId || bodyId === '__world__') {
      return `<div class="face-box disabled" data-rjd-face-box="${role}">
        <div class="fb-head"><span class="fb-title">${title}</span></div>
        <div class="fb-val">${bodyId === '__world__' ? '世界固定侧无需选面' : '请先选择刚体'}</div>
      </div>`;
    }
    const kindWord = d.type === 'spherical' ? '球面/圆柱面' : '圆柱面';
    const feats = readyBodyFeatures(st, bodyId, d.type);
    const f = feats.find((x) => String(x.fid) === String(fid)) || (fid ? readyFeatureById(st, fid) : null);
    const valid = !!(f && feats.some((x) => String(x.fid) === String(fid)));
    const picking = d.pickRole === role;
    let opts = `<option value="">${valid ? '重新选择…' : `未选择 · 共 ${feats.length} 个可用${kindWord}`}</option>`;
    feats.forEach((x) => {
      const label = `${x.kind === 'sphere' ? '球面' : '圆柱面'} · ${stepFeatureShort(x)}`;
      opts += `<option value="${esc(x.fid)}" ${valid && String(x.fid) === String(fid) ? 'selected' : ''}>${esc(label)}</option>`;
    });
    let val = '';
    if (fid && !valid) val = '⚠ 已选特征面失效（刚体或类型已变化），请重新选择';
    else if (!feats.length) val = `该刚体未识别到可用${kindWord}`;
    else if (valid) val = `已选：${f.kind === 'sphere' ? '球面' : '圆柱面'} · ${stepFeatureShort(f)}`;
    else val = `未选择 · 共 ${feats.length} 个可用${kindWord}`;
    const btnLabel = picking ? `点击模型上的${kindWord}…（取消）` : (valid ? `重新在模型上选${kindWord}` : `在模型上选${kindWord}`);
    return `<div class="face-box ${picking ? 'picking' : ''} ${valid ? 'ok' : ''}" data-rjd-face-box="${role}">
      <div class="fb-head">
        <span class="fb-title" title="${esc(title)} · ${esc(readyBodyName(st, bodyId))}">${title} · ${esc(readyBodyName(st, bodyId))}</span>
        <button type="button" class="btn tiny ${picking ? 'primary' : ''}" data-rjd-face-pick="${role}" ${feats.length ? '' : 'disabled'} title="进入点选模式：在 3D 模型上点击${kindWord}（也可直接在上方下拉列表选择）">${esc(btnLabel)}</button>
      </div>
      <select class="rjd-face-sel" data-rjd-face="${role}" aria-label="${title}特征面" ${feats.length ? '' : 'disabled'}>${opts}</select>
      <div class="fb-val">${esc(val)}</div>
    </div>`;
  }

  function renderReadyDraftCard(st) {
    const d = state.readyDraft;
    if (!d) return '';
    const typeOpts = [['revolute', '转动副'], ['prismatic', '移动副'], ['spherical', '球副'], ['fixed', '固定副']];
    const optsType = typeOpts.map(([v, lb]) => `<option value="${v}" ${d.type === v ? 'selected' : ''}>${lb}</option>`).join('');
    let parentOpts = `<option value="" ${!d.parent ? 'selected' : ''}>（请选择）</option><option value="__world__" ${d.parent === '__world__' ? 'selected' : ''}>固定世界 __world__</option>`;
    let childOpts = `<option value="" ${!d.child ? 'selected' : ''}>（请选择）</option>`;
    for (const b of (st.bodies || [])) {
      const label = `${b.name || b.id} [${String(b.id).split('/').pop()}]`;
      parentOpts += `<option value="${esc(b.id)}" ${String(b.id) === String(d.parent) ? 'selected' : ''}>${esc(label)}</option>`;
      childOpts += `<option value="${esc(b.id)}" ${String(b.id) === String(d.child) ? 'selected' : ''}>${esc(label)}</option>`;
    }
    const is1 = d.type === 'revolute' || d.type === 'prismatic';
    const unit = d.type === 'prismatic' ? 'mm' : '°';
    const dis = is1 ? '' : 'disabled';
    const faceHtml = d.type === 'fixed'
      ? `<div class="feat-geo">固定副无需选面：父子刚体按初始装配相对位姿锁定。</div>`
      : `<div class="line c2 feat-pick">${readyDraftFaceBox(st, d, 'parent')}${readyDraftFaceBox(st, d, 'child')}</div>`;
    return `<div class="rj-card rj-draft" data-rj-draft="1" data-rj-type="${esc(d.type)}">
      <div class="rj-head">
        <div class="rj-head-left"><span class="rj-name">新建运动副</span><span class="rj-lim" data-rjd-limit-tag></span></div>
        <div class="rj-head-right">
          <span class="badge gray">草稿</span>
          <button type="button" class="rj-del-btn" data-rjd-cancel title="取消新建运动副" aria-label="取消新建运动副">取消</button>
        </div>
      </div>
      <div class="line">
        <label>名称<input type="text" data-rjd-field="name" value="${esc(d.name || '')}" placeholder="运动副名称"></label>
      </div>
      <div class="line c3">
        <label>类型<select data-rjd-field="type">${optsType}</select></label>
        <label>父刚体<select data-rjd-field="parent">${parentOpts}</select></label>
        <label>子刚体<select data-rjd-field="child">${childOpts}</select></label>
      </div>
      <div class="line part-pick-line">
        <button type="button" class="btn tiny part-pick-btn" data-rjd-part-pick="parent" title="在 3D 模型上点击刚体，设为父刚体">在 3D 中选父刚体</button>
        <button type="button" class="btn tiny part-pick-btn" data-rjd-part-pick="child" title="在 3D 模型上点击刚体，设为子刚体">在 3D 中选子刚体</button>
      </div>
      ${faceHtml}
      <div class="feat-geo" data-rjd-resolve></div>
      <div class="line c2">
        <label>下限 (${unit})<input type="text" data-rjd-field="lower" value="${esc(d.lower == null ? '' : d.lower)}" placeholder="留空=不限" ${dis}></label>
        <label>上限 (${unit})<input type="text" data-rjd-field="upper" value="${esc(d.upper == null ? '' : d.upper)}" placeholder="留空=不限" ${dis}></label>
      </div>
      <div class="btn-row wrap" style="margin-top:8px">
        <button type="button" class="btn primary small" data-rjd-add title="按所选特征面新建运动副并原子重建闭环模型">添加运动副</button>
      </div>
      <div class="hint tiny">由所选圆柱面 / 球面特征面自动解析锚点与轴向（不接收手填坐标），后端原子重建闭环模型；添加后可继续调整限位或删除。</div>
    </div>`;
  }

  async function resolveReadyDraft() {
    const d = state.readyDraft;
    const st = state.env && state.env.session;
    if (!d || !st || st.stage !== 'ready') return;
    const seq = (d.resolveSeq || 0) + 1;
    d.resolveSeq = seq;
    const s = sid();
    if (d.type === 'fixed') {
      d.resolve = { ok: true, summary: '固定副无需选面：父子刚体在初始装配相对位姿下锁定。', anchor_mm: [0, 0, 0], axis: [0, 0, 1] };
      updateReadyDraftResolveUI();
      return;
    }
    if (!d.parent) {
      d.resolve = { ok: false, pending: true, error: '请选择父刚体' };
      updateReadyDraftResolveUI();
      return;
    }
    if (!d.child) {
      d.resolve = { ok: false, pending: true, error: '请选择子刚体' };
      updateReadyDraftResolveUI();
      return;
    }
    if (String(d.parent) === String(d.child)) {
      d.resolve = { ok: false, pending: true, error: '父刚体与子刚体不能相同' };
      updateReadyDraftResolveUI();
      return;
    }
    if (!d.parent_fid && !d.child_fid) {
      d.resolve = { ok: false, pending: true, error: `请选择${d.type === 'spherical' ? '球面' : '圆柱面'}特征面（下拉选择，或点「在模型上选」在 3D 中点击）` };
      updateReadyDraftResolveUI();
      return;
    }
    d.resolve = { resolving: true };
    updateReadyDraftResolveUI();
    try {
      const res = await apiPost('/api/joints/resolve', { session_id: s, joint: readyDraftJointPayload(d, false) });
      if (!state.readyDraft || state.readyDraft !== d || d.resolveSeq !== seq || sid() !== s) return;
      const r = res.resolved || {};
      d.resolve = { ok: true, summary: r.summary || '', anchor_mm: r.anchor_mm || null, axis: r.axis || null };
    } catch (err) {
      if (!state.readyDraft || state.readyDraft !== d || d.resolveSeq !== seq || sid() !== s) return;
      d.resolve = { ok: false, error: err.message || String(err) };
    }
    updateReadyDraftResolveUI();
  }

  function newReadyDraftJoint() {
    const st = state.env && state.env.session;
    if (!st || st.stage !== 'ready') return;
    const feats = pickableFeatures(st);
    if (!feats.length) {
      showToast('当前模型没有可用的圆柱面 / 球面特征面（仅 STEP 导入的模型支持按特征面新建运动副）', 'err');
      return;
    }
    if (state.step && state.step.pick) cancelFacePick(true);
    if (state.pickPart) cancelPartPick(true);
    if (state.targetPick) cancelTargetPick(true);
    let n = 1;
    const ids = new Set((st.joints || []).map((j) => String(j.id)));
    while (ids.has('J' + n)) n++;
    const bodies = st.bodies || [];
    const baseId = (st.base && bodies.some((b) => String(b.id) === String(st.base))) ? String(st.base) : '';
    state.readyDraft = {
      name: `运动副 ${n}`,
      type: 'revolute',
      parent: baseId,
      child: '',
      parent_fid: '',
      child_fid: '',
      lower: '-150',
      upper: '150',
      resolve: null,
      resolveSeq: 0,
      pickRole: null,
    };
    renderReadyJoints(st);
    updatePickModeUI();
    if (state.readyDraft) resolveReadyDraft();
    const card = document.querySelector('#ready-joints-list [data-rj-draft]');
    if (card && card.scrollIntoView) { try { card.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); } catch (e) { /* ignore */ } }
    showToast('新建运动副：选择父/子刚体，再选圆柱面 / 球面特征面（无需输入坐标）', 'ok');
  }

  function cancelReadyDraft(quiet) {
    if (!state.readyDraft) return;
    if (state.readyDraft.pickRole) clearReadyDraftPick();
    if (state.pickPart && state.pickPart.stage === 'ready' && String(state.pickPart.jointId) === '__draft__') cancelPartPick(true);
    state.readyDraft = null;
    const st = state.env && state.env.session;
    if (st && st.stage === 'ready') renderReadyJoints(st);
    updatePickModeUI();
    if (!quiet) showToast('已取消新建运动副');
  }

  async function addReadyDraftJoint(btn) {
    const s = sid();
    const d = state.readyDraft;
    const st = state.env && state.env.session;
    if (!s || !d || !st || st.stage !== 'ready') return;
    const resBox = $('joints-result');
    if (!d.parent) { showToast('请选择父刚体', 'err'); return; }
    if (!d.child) { showToast('请选择子刚体', 'err'); return; }
    if (String(d.parent) === String(d.child)) { showToast('父刚体与子刚体不能相同', 'err'); return; }
    if (d.type !== 'fixed' && !d.parent_fid && !d.child_fid) {
      showToast(`请选择${d.type === 'spherical' ? '球面' : '圆柱面'}特征面（可从下拉列表选或点「在模型上选」）`, 'err');
      return;
    }
    if (d.type === 'revolute' || d.type === 'prismatic') {
      const parseLim = (raw) => {
        const txt = String(raw == null ? '' : raw).trim();
        if (txt === '') return null;
        const v = parseFloat(txt);
        return isFinite(v) ? v : NaN;
      };
      const lo = parseLim(d.lower), hi = parseLim(d.upper);
      const u = d.type === 'prismatic' ? 'mm' : '°';
      if (Number.isNaN(lo) || Number.isNaN(hi)) { showToast('限位不是有效数字', 'err'); return; }
      if (lo !== null && hi !== null && lo > hi) { showToast(`限位无效：下限 ${lo}${u} 大于上限 ${hi}${u}`, 'err'); return; }
    }
    if (state.step && state.step.pick) cancelFacePick(true);
    if (state.pickPart) cancelPartPick(true);
    if (d.pickRole) clearReadyDraftPick();
    if (d.resolve && d.resolve.resolving) { showToast('正在解析特征面几何，请稍候…', 'err'); return; }
    if (!d.resolve || !d.resolve.ok) {
      await resolveReadyDraft();
      if (!state.readyDraft || state.readyDraft !== d || !d.resolve || !d.resolve.ok) {
        showToast('请先完成特征面选择并通过几何解析', 'err');
        return;
      }
    }
    setBtnLoading(btn, true);
    try {
      const res = await apiPost('/api/joints/add', { session_id: s, joints: [readyDraftJointPayload(d, true)] });
      if (sid() !== s) return;
      const added = (res.added_joints && res.added_joints[0]) || null;
      const addedName = added ? (added.name || added.id) : (String(d.name || '').trim() || '运动副');
      const addedId = added ? added.id : '';
      state.readyDraft = null;
      state.wizard.modelDone = false;
      state.wizard.modelKey = '';
      handleEnvelope(res);
      const dg = (res.session && res.session.diagnostics) || {};
      renderJointResult(dg, `已新建运动副「<b>${esc(addedName)}</b>」${addedId ? `（${esc(addedId)}）` : ''}${added && added.summary ? `<br>${esc(added.summary)}` : ''}<br>统一闭环模型已重建，请重新执行建模计算。`);
      showToast(`已新建运动副「${addedName}」：闭环模型已重建`, 'ok');
    } catch (err) {
      if (resBox) { resBox.className = 'result-box err'; resBox.innerHTML = '新建失败：' + esc(err.message); }
      showToast('新建运动副失败：' + err.message, 'err');
    } finally {
      if (btn && btn.isConnected) setBtnLoading(btn, false);
    }
  }

  function renderReadyJoints(st) {
    const host = $('ready-joints-list');
    if (!host || !st) return;
    const bodies = st.bodies || [];
    const joints = st.joints || [];
    const countEl = $('ready-joints-count');
    if (countEl) countEl.textContent = `运动副（${joints.length}）`;
    const addBtn = $('btn-add-ready-joint');
    const feats = pickableFeatures(st);
    if (addBtn) {
      addBtn.disabled = !feats.length;
      addBtn.title = feats.length
        ? '新建运动副：选择父/子刚体与圆柱面 / 球面特征面，自动解析锚点与轴向'
        : '当前模型没有圆柱面 / 球面特征面（仅 STEP 导入的模型支持按特征面新建运动副）';
    }
    // 重渲染前记录草稿卡内焦点，避免下拉切换后丢焦点
    const active = document.activeElement;
    let focusSel = '';
    if (active && host.contains(active) && active.dataset) {
      if (active.dataset.rjdField) focusSel = `[data-rjd-field="${active.dataset.rjdField}"]`;
      else if (active.dataset.rjdFace) focusSel = `[data-rjd-face="${active.dataset.rjdFace}"]`;
      else if (active.dataset.rjdFacePick) focusSel = `[data-rjd-face-pick="${active.dataset.rjdFacePick}"]`;
      else if (active.dataset.rjdPartPick) focusSel = `[data-rjd-part-pick="${active.dataset.rjdPartPick}"]`;
    }
    const typeOpts = [['revolute', '转动副 revolute'], ['prismatic', '移动副 prismatic'], ['spherical', '球副 spherical'], ['fixed', '固定副 fixed']];
    let html = '';
    if (!joints.length) html += '<div class="muted">当前模型没有关节</div>';
    joints.forEach((j) => {
      const is1 = j.type === 'revolute' || j.type === 'prismatic';
      const optsType = typeOpts.map(([v, lb]) => `<option value="${v}" ${j.type === v ? 'selected' : ''}>${lb}</option>`).join('');
      let parentOpts = '';
      if (j.body0 === '__world__') parentOpts += `<option value="__world__" selected>固定世界 __world__</option>`;
      for (const b of bodies) {
        const label = `${b.name || b.id} [${String(b.id).split('/').pop()}]`;
        parentOpts += `<option value="${esc(b.id)}" ${b.id === j.body0 ? 'selected' : ''}>${esc(label)}</option>`;
      }
      let childOpts = '';
      for (const b of bodies) {
        const label = `${b.name || b.id} [${String(b.id).split('/').pop()}]`;
        childOpts += `<option value="${esc(b.id)}" ${b.id === j.body1 ? 'selected' : ''}>${esc(label)}</option>`;
      }
      const anchor = j.anchor_mm || [0, 0, 0];
      const axw = j.axis_world || [0, 0, 1];
      const dis = is1 ? '' : 'disabled';
      const limSummary = is1
        ? jointLimitSummary(j.type, jointLimitDisplay(j, 'lower'), jointLimitDisplay(j, 'upper'))
        : jointLimitSummary(j.type, '', '');
      const limUnit = j.type === 'prismatic' ? 'mm' : '°';
      html += `<div class="rj-card" data-rj-card data-rj-id="${esc(j.id)}" data-rj-type="${esc(j.type)}">
        <div class="rj-head">
          <div><span class="rj-name">${esc(j.name || j.id)}</span><span class="rj-id">${esc(j.id)}</span><span class="rj-lim" data-rj-limit-tag>${esc(limSummary)}</span></div>
          <div class="rj-head-right">
            <span class="badge ${j.is_driver ? 'ok' : (j.active ? 'gray' : 'warn')}">${j.is_driver ? '驱动件' : (j.active ? '参与求解' : '未激活')}</span>
            <button type="button" class="rj-del-btn" data-rj-delete="${esc(j.id)}" title="删除该运动副并重建闭环模型" aria-label="删除运动副 ${esc(j.name || j.id)}">删除</button>
          </div>
        </div>
        <div class="line c3">
          <label>类型<select data-rj-type>${optsType}</select></label>
          <label>父刚体<select data-rj-parent>${parentOpts}</select></label>
          <label>子刚体<select data-rj-child>${childOpts}</select></label>
        </div>
        <div class="line part-pick-line">
          <button type="button" class="btn tiny part-pick-btn" data-rj-part-pick="parent" title="在 3D 模型上点击刚体，设为父刚体">在 3D 中选父刚体</button>
          <button type="button" class="btn tiny part-pick-btn" data-rj-part-pick="child" title="在 3D 模型上点击刚体，设为子刚体">在 3D 中选子刚体</button>
        </div>
        <div class="line c3">
          <label>锚点 x (mm)<input type="number" step="0.1" data-rj-anchor="0" value="${fmtTrim(anchor[0], 4)}"></label>
          <label>锚点 y (mm)<input type="number" step="0.1" data-rj-anchor="1" value="${fmtTrim(anchor[1], 4)}"></label>
          <label>锚点 z (mm)<input type="number" step="0.1" data-rj-anchor="2" value="${fmtTrim(anchor[2], 4)}"></label>
        </div>
        <div class="line c3">
          <label>轴向 x<input type="number" step="0.01" data-rj-axis="0" value="${fmtTrim(axw[0], 5)}" ${dis}></label>
          <label>轴向 y<input type="number" step="0.01" data-rj-axis="1" value="${fmtTrim(axw[1], 5)}" ${dis}></label>
          <label>轴向 z<input type="number" step="0.01" data-rj-axis="2" value="${fmtTrim(axw[2], 5)}" ${dis}></label>
        </div>
        <div class="line c2">
          <label><span data-rj-limit-label="lower">下限 (${limUnit})</span><input type="text" data-rj-lower value="${esc(jointLimitDisplay(j, 'lower'))}" placeholder="${j.type === 'prismatic' ? '下限 (mm) 留空不限' : '下限 (°) 留空不限'}" ${dis}></label>
          <label><span data-rj-limit-label="upper">上限 (${limUnit})</span><input type="text" data-rj-upper value="${esc(jointLimitDisplay(j, 'upper'))}" placeholder="${j.type === 'prismatic' ? '上限 (mm) 留空不限' : '上限 (°) 留空不限'}" ${dis}></label>
        </div>
      </div>`;
    });
    if (state.readyDraft) html += renderReadyDraftCard(st);
    host.innerHTML = html;
    if (focusSel) { const fe = host.querySelector(focusSel); if (fe && typeof fe.focus === 'function') { try { fe.focus(); } catch (e) { /* ignore */ } } }
    if (state.readyDraft) updateReadyDraftResolveUI();
    if (typeof updatePickModeUI === 'function') updatePickModeUI();
  }

  function collectReadyJoints(skipId) {
    const host = $('ready-joints-list');
    if (!host) return { joints: [], errMsg: '未找到运动副编辑区域' };
    const cards = host.querySelectorAll('[data-rj-card]:not([data-rj-draft])');
    const joints = [];
    let errMsg = '';
    cards.forEach((card) => {
      const id = card.dataset.rjId;
      if (!id) return;
      if (skipId && String(id) === String(skipId)) return;
      const type = card.querySelector('select[data-rj-type]').value;
      const parent = card.querySelector('select[data-rj-parent]').value;
      const child = card.querySelector('select[data-rj-child]').value;
      const vals = (sel) => Array.from(card.querySelectorAll(sel)).map((inp) => parseFloat(inp.value));
      const anchor = vals('input[data-rj-anchor]');
      const axis = vals('input[data-rj-axis]');
      if (anchor.length !== 3 || anchor.some((x) => !isFinite(x))) { errMsg = `关节 ${id} 锚点无效（需 3 个数字，单位 mm）`; return; }
      if (type === 'revolute' || type === 'prismatic') {
        if (axis.length !== 3 || axis.some((x) => !isFinite(x)) || Math.hypot(axis[0], axis[1], axis[2]) < 1e-9) {
          errMsg = `关节 ${id} 轴向无效（需非零三维向量）`; return;
        }
      }
      const parseLim = (sel) => {
        const inp = card.querySelector(sel);
        if (!inp || inp.disabled) return null;
        const raw = inp.value.trim();
        if (raw === '') return null;
        const v = parseFloat(raw);
        return isFinite(v) ? v : NaN;
      };
      let lower = null, upper = null;
      if (type === 'revolute' || type === 'prismatic') {
        lower = parseLim('input[data-rj-lower]');
        upper = parseLim('input[data-rj-upper]');
        if (Number.isNaN(lower) || Number.isNaN(upper)) { errMsg = `关节 ${id} 限位不是有效数字`; return; }
        if (lower !== null && upper !== null && lower > upper) {
          const u = type === 'prismatic' ? 'mm' : '°';
          errMsg = `关节 ${id} 限位无效：下限 ${lower}${u} 大于上限 ${upper}${u}`; return;
        }
      }
      const item = { id, type, parent, child, anchor_mm: anchor, lower, upper };
      if (type === 'revolute' || type === 'prismatic') item.axis = axis;
      joints.push(item);
    });
    return { joints, errMsg };
  }

  function renderJointResult(d, htmlPrefix) {
    const rb = $('joints-result');
    if (!rb) return;
    const cls = d.driver_match ? 'ok' : ((d.issues || []).length ? 'warn' : '');
    rb.className = 'result-box ' + cls;
    rb.innerHTML = htmlPrefix +
      `螺旋自由度 <b>${d.dof_screw}</b> · 驱动 <b>${d.drivers_count}</b> ` + (d.driver_match ? '<span class="badge ok">驱动完备</span>' : '<span class="badge warn">需检查驱动</span>') +
      ((d.issues || []).length ? '<ul class="diag-issues">' + d.issues.map((x) => `<li>${esc(x)}</li>`).join('') + '</ul>' : '');
  }

  async function applyJoints(btn) {
    const s = sid();
    if (!s || !state.ready) { showToast('机构尚未就绪', 'err'); return; }
    if (state.pickPart) cancelPartPick(true);
    if (state.readyDraft && state.readyDraft.pickRole) clearReadyDraftPick();
    const { joints, errMsg } = collectReadyJoints(null);
    const resBox = $('joints-result');
    if (errMsg) {
      if (resBox) { resBox.className = 'result-box err'; resBox.textContent = errMsg; }
      showToast(errMsg, 'err');
      return;
    }
    setBtnLoading(btn, true);
    try {
      const res = await apiPost('/api/joints', { session_id: s, joints });
      if (sid() !== s) return;
      state.wizard.modelDone = false;
      state.wizard.modelKey = '';
      handleEnvelope(res);
      const d = (res.session && res.session.diagnostics) || {};
      renderJointResult(d, `已应用 <b>${res.joints_updated !== undefined ? res.joints_updated : joints.length}</b> 项运动副修改；统一闭环模型已重建。<br>`);
      showToast('运动副修改已应用：闭环模型已重建，请重新执行建模计算', 'ok');
    } catch (err) {
      const rb = $('joints-result');
      if (rb) { rb.className = 'result-box err'; rb.innerHTML = '应用失败：' + esc(err.message); }
      showToast('应用运动副失败：' + err.message, 'err');
    } finally {
      setBtnLoading(btn, false);
    }
  }

  async function deleteReadyJoint(jid) {
    const s = sid();
    const st = state.env && state.env.session;
    if (!s || !state.ready || !st || st.stage !== 'ready') return;
    const target = (st.joints || []).find((j) => String(j.id) === String(jid));
    if (!target) { showToast('运动副不存在或已删除', 'err'); return; }
    if ((st.joints || []).length <= 1) {
      showToast('不能删除全部运动副，至少保留一个运动副', 'err');
      return;
    }
    if (state.pickPart) cancelPartPick(true);
    if (state.targetPick) cancelTargetPick(true);
    if (state.readyDraft && state.readyDraft.pickRole) clearReadyDraftPick();
    const { joints, errMsg } = collectReadyJoints(jid);
    const resBox = $('joints-result');
    if (errMsg) {
      if (resBox) { resBox.className = 'result-box err'; resBox.textContent = errMsg; }
      showToast(errMsg, 'err');
      return;
    }
    const card = Array.from(document.querySelectorAll('#ready-joints-list [data-rj-card]')).find((c) => String(c.dataset.rjId) === String(jid));
    const btn = card ? card.querySelector('[data-rj-delete]') : null;
    if (btn) setBtnLoading(btn, true);
    try {
      const res = await apiPost('/api/joints', { session_id: s, joints, deleted_ids: [String(jid)] });
      if (sid() !== s) return;
      const nav = navNow();
      if (nav.sel && nav.sel.kind === 'joint' && String(nav.sel.id) === String(jid)) nav.sel = null;
      state.wizard.modelDone = false;
      state.wizard.modelKey = '';
      handleEnvelope(res);
      const d = (res.session && res.session.diagnostics) || {};
      renderJointResult(d, `已删除运动副「${esc(target.name || target.id)}」并重建闭环模型。<br>`);
      showToast(`已删除运动副「${target.name || target.id}」，闭环模型已重建`, 'ok');
    } catch (err) {
      const rb = $('joints-result');
      if (rb) { rb.className = 'result-box err'; rb.innerHTML = '删除失败：' + esc(err.message); }
      showToast('删除运动副失败：' + err.message, 'err');
    } finally {
      if (btn && btn.isConnected) setBtnLoading(btn, false);
    }
  }

  // ---------- 第二步：碰撞设置（STEP / ready 通用渲染） ----------
  const COLLISION_APPROX_OPTIONS = [['', '跟随全局'], ['convexHull', 'convexHull'], ['convexDecomposition', 'convexDecomposition'], ['boundingCube', 'boundingCube'], ['mesh', 'mesh']];

  function renderStepCollisionUI() {
    const cfg = getStepCfg();
    if (!cfg.physics) cfg.physics = { collision_approximation: 'convexHull', self_collision: false };
    const selA = $('step-col-approx'), chkSelf = $('step-col-self');
    if (selA) selA.value = cfg.physics.collision_approximation || 'convexHull';
    if (chkSelf) chkSelf.checked = !!cfg.physics.self_collision;
    const host = $('step-collision-list');
    if (!host) return;
    if (!cfg.links.length) { host.innerHTML = '<div class="muted tiny">尚无 Link。</div>'; return; }
    const ui = stepUi();
    if (ui.col !== '' && ui.col !== null && ui.col !== undefined && !cfg.links[Number(ui.col)]) ui.col = '';
    let rows = '';
    cfg.links.forEach((l, idx) => {
      const enabled = l.collision_enabled !== false;
      const cur = l.collision_approximation || '';
      const active = ui.col !== '' && String(ui.col) === String(idx);
      rows += `<button type="button" class="pick-btn ${active ? 'active' : ''}" data-pick-col="${idx}" title="${esc(l.name || l.id)} [${esc(l.id)}]">
        <span class="pb-main">${esc(l.name || l.id)}</span>
        <span class="pb-meta">${enabled ? '碰撞 开' : '碰撞 关'} · ${esc(cur || '跟随全局')}</span>
        <span class="pb-flag ${enabled ? 'ok' : 'warn'}">${enabled ? '✓' : '✕'}</span>
      </button>`;
    });
    let html = `<div class="pick-head"><span class="pick-title">逐 Link 碰撞（${cfg.links.length}）</span><span class="pick-sub">点按钮编辑开关 / 近似</span></div><div class="pick-list">${rows}</div>`;
    if (ui.col !== '' && cfg.links[Number(ui.col)]) {
      const idx = Number(ui.col);
      const l = cfg.links[idx];
      const enabled = l.collision_enabled !== false;
      const cur = l.collision_approximation || '';
      const opts = COLLISION_APPROX_OPTIONS.map(([v, lb]) => `<option value="${v}" ${cur === v ? 'selected' : ''}>${lb}</option>`).join('');
      html += `<div class="pick-detail"><div class="col-row" data-step-col-row="${idx}">
        <input type="checkbox" data-step-col-link="${idx}" ${enabled ? 'checked' : ''}>
        <span class="col-name" title="${esc(l.id)}">${esc(l.name || l.id)} <small class="muted">[${esc(l.id)}]</small></span>
        <select data-step-col-approx="${idx}" ${enabled ? '' : 'disabled'}>${opts}</select>
      </div></div>`;
    } else {
      html += `<div class="pick-empty">点击上方 Link 按钮，设置该刚体的碰撞开关与近似方式。</div>`;
    }
    host.innerHTML = html;
  }

  function renderCollisionUI(st) {
    const phys = st && st.physics;
    const host = $('collision-bodies');
    if (!host || !phys) return;
    const cfg = phys.config || {};
    const selA = $('col-approximation'), chkSelf = $('col-self-collision');
    if (selA) selA.value = cfg.collision_approximation || 'convexHull';
    if (chkSelf) chkSelf.checked = !!cfg.self_collision;
    const rows = phys.bodies || [];
    let html = '';
    rows.forEach((b) => {
      const enabled = b.collision_enabled !== false;
      const cur = b.collision_approximation || '';
      const opts = COLLISION_APPROX_OPTIONS.map(([v, lb]) => `<option value="${v}" ${cur === v ? 'selected' : ''}>${lb}</option>`).join('');
      html += `<div class="col-row" data-col-row="${esc(b.id)}">
        <input type="checkbox" data-col-enabled ${enabled ? 'checked' : ''}>
        <span class="col-name" title="${esc(b.id)}">${esc(b.name)}${b.is_base ? '（静）' : (b.is_ee ? '（动）' : '')}</span>
        <select data-col-approx ${enabled ? '' : 'disabled'}>${opts}</select>
      </div>`;
    });
    host.innerHTML = html || '<div class="muted">无刚体</div>';
    const rb = $('collision-result');
    if (rb) {
      rb.className = 'result-box';
      const en = (phys.usd_physics && phys.usd_physics.collision_enabled_bodies !== undefined) ? phys.usd_physics.collision_enabled_bodies : rows.filter((b) => b.collision_enabled !== false).length;
      rb.innerHTML = `当前启用碰撞刚体 <b>${en}/${rows.length}</b> · 全局近似 <b>${esc(cfg.collision_approximation || 'convexHull')}</b> · 自碰撞 <b>${cfg.self_collision ? '开' : '关'}</b>。修改后点击「应用碰撞设置」，导出 USD 时写入。`;
    }
  }

  async function applyCollision(btn) {
    const s = sid();
    if (!s || !state.ready) { showToast('机构尚未就绪', 'err'); return; }
    const bodies = [];
    document.querySelectorAll('#collision-bodies .col-row').forEach((row) => {
      bodies.push({
        id: row.dataset.colRow,
        collision_enabled: !!row.querySelector('[data-col-enabled]').checked,
        collision_approximation: row.querySelector('[data-col-approx]').value || '',
      });
    });
    const config = {
      collision_approximation: $('col-approximation') ? $('col-approximation').value : 'convexHull',
      self_collision: $('col-self-collision') ? !!$('col-self-collision').checked : false,
    };
    setBtnLoading(btn, true);
    try {
      const res = await apiPost('/api/physics', { session_id: s, bodies, config });
      if (sid() !== s) return;
      if (res.ok) {
        state.env.session.physics = res.physics;
        state.physSig = '';
        renderPhysicsUI(state.env.session);
        renderCollisionUI(state.env.session);
        showToast('碰撞设置已应用（导出 USD 时写入 CollisionAPI）', 'ok');
      }
    } catch (err) {
      const rb = $('collision-result');
      if (rb) { rb.className = 'result-box err'; rb.textContent = '应用失败：' + err.message; }
      showToast('应用碰撞设置失败：' + err.message, 'err');
    } finally {
      setBtnLoading(btn, false);
    }
  }

  function updateDriverList(st) {
    const driverSet = new Set(st.drivers || []);
    const cands = st.driver_candidates || [];
    let html = '';
    for (const c of cands) {
      html += `<label class="check-row" title="${esc(c.id)}">
        <input type="checkbox" data-driver-id="${esc(c.id)}" ${driverSet.has(c.id) ? 'checked' : ''}>
        <span class="jname">${esc(c.name)}</span><span class="jtype">${esc(c.type_cn || c.type)}${c.lower !== null && c.upper !== null ? ' ' + fmt(c.lower, 0) + '…' + fmt(c.upper, 0) + esc(c.unit) : ''}</span>
      </label>`;
    }
    $('driver-list').innerHTML = html || '<div class="muted">没有可用的 1-DOF 关节</div>';
    const d = st.drivers || [];
    const badge = $('driver-badge');
    badge.textContent = d.length ? `${d.length} 个已选` : '未选择';
    badge.className = 'badge ' + (d.length ? 'ok' : 'gray');
  }

  // ---------- IK / FK 结果 & 滑杆 ----------
  // ---------- 实时螺旋约束降秩 / 欠约束告警 ----------
  function constraintCheckOf(st) {
    if (st && st.constraint_check) return st.constraint_check;
    return (state.env && state.env.session && state.env.session.constraint_check) || null;
  }

  function constraintMetricsText(chk) {
    const cur = (chk && chk.current) || {};
    const nom = (chk && chk.baseline) || {};
    const parts = [];
    if (isNum(nom.constraint_rank) && isNum(cur.constraint_rank) && Number(nom.constraint_rank) !== Number(cur.constraint_rank)) {
      parts.push(`rank(W) ${nom.constraint_rank} → ${cur.constraint_rank}`);
    }
    if (isNum(nom.dof_screw) && isNum(cur.dof_screw) && Number(nom.dof_screw) !== Number(cur.dof_screw)) {
      parts.push(`平台瞬时自由度 ${nom.dof_screw} → ${cur.dof_screw}`);
    }
    if (isNum(nom.closure_rank) && isNum(cur.closure_rank) && Number(nom.closure_rank) !== Number(cur.closure_rank)) {
      parts.push(`rank(J_closure) ${nom.closure_rank} → ${cur.closure_rank}`);
    }
    if (isNum(nom.graph_dof) && isNum(cur.graph_dof) && Number(nom.graph_dof) !== Number(cur.graph_dof)) {
      parts.push(`机构瞬时自由度 ${nom.graph_dof} → ${cur.graph_dof}`);
    }
    if (isNum(nom.driver_rank) && isNum(cur.driver_rank) && Number(nom.driver_rank) !== Number(cur.driver_rank)) {
      parts.push(`rank(G) ${nom.driver_rank} → ${cur.driver_rank}`);
    }
    return parts.join(' · ');
  }

  function renderConstraintGuard(chk) {
    const el = $('constraint-guard');
    if (!el) return;
    if (!chk || chk.ok !== false) {
      if (renderConstraintGuard._sig === 'ok' && el.classList.contains('hidden')) return;
      renderConstraintGuard._sig = 'ok';
      el.classList.add('hidden');
      el.innerHTML = '';
      return;
    }
    const issues = Array.isArray(chk.issues) ? chk.issues : [];
    const sig = chk.status + '|' + (chk.title || '') + '|' + (chk.message || '') + '|' +
      issues.map((it) => (it.message || it.title || '')).join(';') + '|' + constraintMetricsText(chk);
    if (sig === renderConstraintGuard._sig && !el.classList.contains('hidden')) return;
    renderConstraintGuard._sig = sig;
    const isUnder = !!chk.under_constrained;
    const tag = chk.status === 'check_failed' ? 'CHECK FAILED' : (isUnder ? 'UNDER-CONSTRAINED' : 'RANK ANOMALY');
    const head = chk.title || (isUnder ? '欠约束：螺旋约束降秩' : '约束秩异常');
    let html = `<div class="cg-head"><span class="cg-tag">${esc(tag)}</span><span>${esc(head)}</span></div>`;
    if (issues.length) {
      for (const it of issues) {
        html += `<div class="cg-line">• <span class="cg-lead">${esc(it.message || it.title || '')}</span></div>`;
      }
    } else {
      html += `<div class="cg-line cg-lead">${esc(chk.message || '当前位形约束秩异常')}</div>`;
    }
    const metrics = constraintMetricsText(chk);
    if (metrics) html += `<div class="cg-metrics">${esc(metrics)}</div>`;
    html += '<div class="cg-hint">当前位形已停止 IK 螺旋通道积分；拖动 FK 回到满秩位形或点击「回装配零位」恢复。</div>';
    el.innerHTML = html;
    el.classList.remove('hidden');
  }

  function syncConstraintStatus(chk, opts) {
    renderConstraintGuard(chk);
    const isErr = !!(chk && chk.ok === false);
    const prev = !!state.lastConstraintError;
    state.lastConstraintError = isErr;
    if (opts && opts.toast) {
      if (isErr && !prev) {
        showToast((chk && chk.message) || '欠约束：当前位形螺旋约束降秩', 'err');
      } else if (!isErr && prev) {
        showToast('已离开降秩位形：螺旋约束恢复满秩', 'ok');
      }
    }
  }

  function applyConstraintBlockToIkControls(chk) {
    const host = $('ik-dof-panel');
    const blocked = !!(chk && chk.ok === false);
    if (host) {
      host.classList.toggle('rank-blocked', blocked);
      host.querySelectorAll('[data-dof-idx], [data-dof-jog]').forEach((el) => {
        if (blocked) {
          if (el.dataset.rankDisabled === undefined) el.dataset.rankDisabled = el.disabled ? '1' : '0';
          el.disabled = true;
        } else if (el.dataset.rankDisabled !== undefined) {
          el.disabled = el.dataset.rankDisabled === '1';
          delete el.dataset.rankDisabled;
        }
      });
    }
    const btn = $('btn-solve-ik');
    if (btn) {
      if (blocked) {
        if (btn.dataset.rankDisabled === undefined) btn.dataset.rankDisabled = btn.disabled ? '1' : '0';
        btn.disabled = true;
      } else if (btn.dataset.rankDisabled !== undefined) {
        btn.disabled = btn.dataset.rankDisabled === '1';
        delete btn.dataset.rankDisabled;
      }
    }
  }

  function renderIkResult(ik, st) {
    const el = $('ik-result');
    if (!ik) {
      el.className = 'result-box';
      el.innerHTML = '尚未求解。上方只列出螺旋理论允许的自由度；拖动对应滑块或输入增量后会自动沿该螺旋增量逆解，驱动值显示在此处。';
      return;
    }
    const ok = ik.status === 'ok';
    const chk = ik.constraint || constraintCheckOf(st);
    const rankErr = !!(ik.constraint_error || (chk && chk.ok === false));
    const warnStatus = ik.status === 'ok_limit' || ik.status === 'branch_blocked';
    const cls = ok ? 'ok' : (warnStatus ? 'warn' : 'err');
    let html = '';
    if (rankErr) {
      html += `<div class="rank-err-lead">⛔ ${esc((chk && chk.title) || '欠约束：当前位形螺旋约束降秩')} — 当前位形不可用于逆解</div>`;
    }
    html += `<div><b>${esc(ik.message || ik.status)}</b></div>`;
    html += `<div class="result-line"><span class="k">状态</span><span class="v ${ok ? 'good' : (rankErr ? 'err' : (warnStatus ? 'warn' : ''))}">${esc(ik.status)}</span></div>`;
    const br = state.env && state.env.ikBranches;
    if (br && br.supported) {
      const bit = ((br.items || []).find((x) => x.id === br.active)) || null;
      const bitName = bit ? (br.elbow && bit.tag ? `${bit.label}（${bit.tag}）` : bit.label) : ('构型 ' + (Number(br.active) + 1));
      const brTxt = `${bitName} · ${br.mode === 'lock' ? '已锁定' : '自动跟随'}`;
      html += `<div class="result-line"><span class="k">装配构型</span><span class="v">${esc(brTxt)}</span></div>`;
    }
    html += `<div class="result-line"><span class="k">位置误差 / 姿态误差</span><span class="v">${fmt(ik.pos_error_mm, 4)} mm / ${fmt(ik.rot_error_deg, 4)}°</span></div>`;
    html += `<div class="result-line"><span class="k">闭环残差</span><span class="v">${fmt(ik.closure_pos_max_mm, 4)} mm / ${fmt(ik.closure_rot_max_deg, 4)}°</span></div>`;
    const subNote = ik.substeps ? `（${ik.substeps} 子步积分）` : '';
    html += `<div class="result-line"><span class="k">迭代次数</span><span class="v">${ik.iterations}${subNote}</span></div>`;
    if (state.lastIkMs > 0) html += `<div class="result-line"><span class="k">实时响应</span><span class="v">${fmt(state.lastIkMs, 1)} ms（lite 链路）</span></div>`;
    if (ik.drivers && ik.drivers.length) {
      html += '<div class="sep"></div>';
      for (const d of ik.drivers) {
        html += `<div class="result-line"><span class="k">${esc(d.name)}</span><span class="v ${ok ? 'good' : ''}">${fmt(d.value, 4)} ${esc(d.unit)}</span></div>`;
      }
    }
    if (ik.limits_hit && ik.limits_hit.length) {
      const hits = ik.limits_hit.map((h) => {
        if (h && typeof h === 'object') {
          const nm = h.name || h.joint_id || '关节';
          const sd = h.side === 'upper' ? '上限' : (h.side === 'lower' ? '下限' : '');
          return sd ? `${nm}（${sd}）` : nm;
        }
        return String(h);
      });
      html += `<div class="result-line"><span class="k">触达限位</span><span class="v err">${esc(hits.join('、'))}</span></div>`;
    }
    el.className = 'result-box ' + cls;
    el.innerHTML = html;
  }

  // ---------------------------------------------------------------------------
  // IK 装配构型（肘部装配支路）选择器：每个末端位姿通常有 2 组逆解（构型 1 / 构型 2）
  // ---------------------------------------------------------------------------
  function ikShortDriverName(d) {
    let s = String((d && d.name) || (d && d.joint_id) || '')
      .replace(/（[^）]*）|\([^)]*\)/g, '')
      .trim();
    const parts = s.split(/\s+/);
    if (parts.length > 1) s = parts[parts.length - 1];
    return s.slice(0, 14) || '驱动';
  }

  function ikBranchDriversText(it) {
    const ds = (it && it.drivers) || [];
    if (!ds.length) return '—';
    return ds.map((d) => {
      const unit = d.unit === 'deg' ? '°' : (d.unit === 'mm' ? ' mm' : '');
      return `${ikShortDriverName(d)} ${fmt(d.value, 2)}${unit}`;
    }).join(' · ');
  }

  function ikBranchStatusText(br, it) {
    if (!it) return '—';
    if (it.reachable) {
      if (it.active && it.locked) return '● 当前构型 · 已锁定';
      if (it.active) return '● 当前构型';
      return br && br.mode === 'lock' ? '点击切换并锁定' : '点击翻转并锁定';
    }
    if (it.limited) return it.active ? '● 当前构型 · 超限位' : '超限位 · 点击放宽并锁定';
    const why = {
      singular: '肘部共线奇异（两解合并）',
      elbow_unreachable: '肘部几何无解',
      solve_failed: 'IK 未收敛',
      mode_mismatch: '根落在其它模式',
      residual: '残差超限',
    };
    return (it.reason && why[it.reason]) ? why[it.reason] : '当前位姿不可达';
  }

  // 越限位明细文本：`驱动 R1-1 171.5°（上限 150.0°，超出 21.5°）`，多条以 `；` 连接
  function ikViolationsText(viols, maxN) {
    const arr = Array.isArray(viols) ? viols : [];
    if (!arr.length) return '';
    const limit = Math.max(1, maxN || 6);
    const unitOf = (u) => (u === 'deg' ? '°' : (u === 'mm' ? ' mm' : (u || '')));
    const parts = arr.slice(0, limit).map((v) => {
      const u = unitOf(v.unit);
      const sd = v.side === 'lower' ? '下限' : '上限';
      return `${ikShortDriverName(v)} ${fmt(v.value, 1)}${u}（${sd} ${fmt(v.bound, 1)}${u}，超出 ${fmt(v.excess, 1)}${u}）`;
    });
    if (arr.length > limit) parts.push(`等 ${arr.length} 项`);
    return parts.join('；');
  }

  // 越限位明细的紧凑版（超限位卡片小方框用）：若全部越限项同值同界（如 3-RRS 三条对称支链），合并写成
  // `R1-1、R1-2、R1-3 171.5°（上限 150.0°，超出 21.5°）`；否则回退到逐项简写。
  function ikViolationsCompact(viols) {
    const arr = Array.isArray(viols) ? viols : [];
    if (!arr.length) return '';
    const unitOf = (u) => (u === 'deg' ? '°' : (u === 'mm' ? ' mm' : (u || '')));
    const sdOf = (v) => (v.side === 'lower' ? '下限' : '上限');
    const v0 = arr[0];
    const same = arr.every((v) => v.side === v0.side && (v.unit || '') === (v0.unit || '')
      && Math.abs(v.bound - v0.bound) < 0.05 && Math.abs(v.excess - v0.excess) < 0.05 && Math.abs(v.value - v0.value) < 0.05);
    if (same) {
      const u = unitOf(v0.unit);
      if (arr.length > 3) return `${arr.length} 项越限（${sdOf(v0)} ${fmt(v0.bound, 1)}${u}，超出 ${fmt(v0.excess, 1)}${u}）`;
      const names = arr.map((v) => ikShortDriverName(v)).join('、');
      return `${names} ${fmt(v0.value, 1)}${u}（${sdOf(v0)} ${fmt(v0.bound, 1)}${u}，超出 ${fmt(v0.excess, 1)}${u}）`;
    }
    const arrS = arr.slice().sort((a, b) => (Number(b.excess) || 0) - (Number(a.excess) || 0));
    if (arrS.length > 2) {
      // 多项越限且数值各不相同：紧凑框显示最严重的一项 + 其余项数（完整明细在卡片悬停 title 里）
      const w = arrS[0];
      const u = unitOf(w.unit);
      return `${ikShortDriverName(w)} ${fmt(w.value, 1)}${u}（${sdOf(w)} ${fmt(w.bound, 1)}${u}）等 ${arrS.length} 项越限`;
    }
    return arrS.map((v) => {
      const u = unitOf(v.unit);
      return `${ikShortDriverName(v)} ${fmt(v.value, 1)}${u}（${sdOf(v)} ${fmt(v.bound, 1)}${u}）`;
    }).join('；');
  }

  // 由后端 schematic（关节铰点/连杆/末端，单位 mm）生成小尺寸机构示意 SVG
  function ikBranchSvg(sch) {
    if (!sch || !Array.isArray(sch.joints) || !sch.joints.length) return '';
    const W = 156, H = 104, PAD = 11;
    const pts = sch.joints.map((j) => [Number(j.x) || 0, Number(j.y) || 0]);
    if (sch.ee && isNum(sch.ee.x) && isNum(sch.ee.y)) pts.push([Number(sch.ee.x), Number(sch.ee.y)]);
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    for (const p of pts) {
      minX = Math.min(minX, p[0]); maxX = Math.max(maxX, p[0]);
      minY = Math.min(minY, p[1]); maxY = Math.max(maxY, p[1]);
    }
    const bw = Math.max(maxX - minX, 1e-3);
    const bh = Math.max(maxY - minY, 1e-3);
    const sc = Math.min((W - 2 * PAD) / bw, (H - 2 * PAD) / bh);
    const ox = (W - bw * sc) / 2 - minX * sc;
    const oy = (H - bh * sc) / 2 + maxY * sc;
    const X = (x) => +(x * sc + ox).toFixed(2);
    const Y = (y) => +(oy - y * sc).toFixed(2);
    let body = '';
    const links = Array.isArray(sch.links) ? sch.links : [];
    const ordered = links.slice().sort((a, b) => ((b && b.base) ? 1 : 0) - ((a && a.base) ? 1 : 0));
    for (const lk of ordered) {
      if (!lk || !Array.isArray(lk.idx)) continue;
      let idx = lk.idx.filter((i) => i >= 0 && i < sch.joints.length);
      if (idx.length < 2) continue;
      const cls = 'ib-link' + (lk.base ? ' ib-link-base' : '');
      if (lk.poly && idx.length > 2) {
        const cx = idx.reduce((a, i) => a + Number(sch.joints[i].x), 0) / idx.length;
        const cy = idx.reduce((a, i) => a + Number(sch.joints[i].y), 0) / idx.length;
        idx = idx.slice().sort((a, b) => Math.atan2(sch.joints[a].y - cy, sch.joints[a].x - cx) - Math.atan2(sch.joints[b].y - cy, sch.joints[b].x - cx));
        const ps = idx.map((i) => `${X(sch.joints[i].x)},${Y(sch.joints[i].y)}`).join(' ');
        body += `<polygon class="${cls} ib-link-poly" points="${ps}"/>`;
      } else {
        for (let k = 0; k + 1 < idx.length; k++) {
          const a = sch.joints[idx[k]], b = sch.joints[idx[k + 1]];
          body += `<line class="${cls}" x1="${X(a.x)}" y1="${Y(a.y)}" x2="${X(b.x)}" y2="${Y(b.y)}"/>`;
        }
      }
    }
    for (const j of sch.joints) {
      const isDrv = !!j.driver;
      body += `<circle class="ib-joint${isDrv ? ' ib-joint-driver' : ''}" cx="${X(j.x)}" cy="${Y(j.y)}" r="${isDrv ? 3.5 : 2.6}"/>`;
      if (isDrv) body += `<circle class="ib-joint-ring" cx="${X(j.x)}" cy="${Y(j.y)}" r="5.3"/>`;
    }
    if (sch.ee && isNum(sch.ee.x) && isNum(sch.ee.y)) {
      const ex = X(sch.ee.x), ey = Y(sch.ee.y);
      body += `<rect class="ib-ee" x="${(ex - 3.2).toFixed(2)}" y="${(ey - 3.2).toFixed(2)}" width="6.4" height="6.4" rx="1.2"/>`;
    }
    return `<svg class="ib-svg" viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid meet" aria-hidden="true">${body}</svg>`;
  }

  function renderIkBranches(br) {
    const panel = $('ik-branch-panel');
    if (!panel) return;
    const supported = !!(br && br.supported);
    panel.classList.toggle('hidden', !supported);
    if (!supported) { state.ikBranch.renderSig = ''; return; }
    const elbow = !!(br && br.elbow);
    const sig = [sid() || '', br.seq, br.mode, br.locked, br.active, br.count, br.enumerated ? 1 : 0, state.ikBranch.busy ? 'b' : 'i',
      elbow ? 1 : 0, br.mode_count || 0, elbow ? (br.geometry_count || 0) : 0].join('|');
    if (state.ikBranch.renderSig === sig) return;
    state.ikBranch.renderSig = sig;
    // 肘部 2R+S 机构（如 3-RRS）：每条支链肘部 2 个解 → 共 2^k 种装配模式，全部渲染；
    // 其余机构（五杆/四杆等）：最多 2 组逆解（构型 1 / 构型 2）。
    const allItems = br.items || [];
    const items = elbow ? allItems : allItems.slice(0, 2);
    const limbs = Number(br.elbow_limbs) || 3;
    const modeCount = Number(br.mode_count) || items.length;
    const cnt = $('ik-branch-count');
    if (cnt) {
      if (!br.enumerated) {
        cnt.textContent = state.ikBranch.busy ? '枚举中…' : '待枚举';
        cnt.title = elbow
          ? `每条 RRS 支链的肘部有 2 个装配解，${limbs} 条支链共 2^${limbs} = ${modeCount} 种肘部装配模式，正在枚举…`
          : '同一末端位姿下的逆解根数（最多登记 2 组：构型 1 / 构型 2）';
      } else if (elbow) {
        cnt.textContent = `可用 ${br.count} / ${modeCount} 种装配模式`;
        cnt.title = `每条 RRS 支链的肘部有 2 个装配解（实线 / 镜像），${limbs} 条支链共 2^${limbs} = ${modeCount} 种肘部装配模式；当前位姿 ${br.count} 种不越限位可用，标「超限位」的卡片可点击放宽对应关节限位后切换`;
      } else {
        cnt.textContent = `当前位姿 ${br.count} 组逆解`;
        cnt.title = '同一末端位姿下的逆解根数（最多登记 2 组：构型 1 / 构型 2）';
      }
    }
    let html = '';
    for (const it of items) {
      const reachable = !!it.reachable;
      const limited = !reachable && !!it.limited;
      const cls = ['ik-branch-card'];
      if (it.active) cls.push('active');
      if (it.locked) cls.push('locked');
      if (!reachable) cls.push(limited ? 'limited compact' : 'ghost');
      const drvTxt = ikBranchDriversText(it);
      const fullDrv = (it.drivers || []).map((d) => {
        const unit = d.unit === 'deg' ? '°' : (d.unit === 'mm' ? ' mm' : '');
        return `${d.name} = ${fmt(d.value, 3)}${unit}`;
      }).join('；');
      const stateTxt = ikBranchStatusText(br, it);
      let svg = '';
      let cardTitle = '该构型在当前位姿几何不存在（肘部两圆无交点或与另一构型在奇异位形合并）';
      if (reachable) {
        svg = ikBranchSvg(it.schematic);
        cardTitle = fullDrv || '该构型在当前位姿可用';
      } else if (limited) {
        const violTxt = ikViolationsCompact(it.limit_violations);
        svg = `<span class="ibc-limit">${esc(violTxt || '超出关节限位')}</span>`;
        cardTitle = `当前位姿超出关节限位：${ikViolationsText(it.limit_violations, 6)}${fullDrv ? '。该模式驱动：' + fullDrv : ''}。点击将把越限关节限位放宽到刚好覆盖该构型并切换（可在②运动副限位中改回）。`;
      }
      html += `<button type="button" class="${cls.join(' ')}" data-ik-branch="${it.id}" ${(reachable || limited) ? '' : 'disabled'} aria-pressed="${it.active ? 'true' : 'false'}" title="${esc(cardTitle)}">
        <span class="ibc-top"><span class="ibc-name">${esc(it.label || ('构型 ' + (Number(it.id) + 1)))}</span><span class="ibc-tag">${esc(it.tag || '')}</span></span>
        <span class="ibc-svg${limited ? ' ibc-svg-compact' : ''}">${svg || '<span class="ibc-no-svg">当前位姿不可达</span>'}</span>
        <span class="ibc-drv">${esc((reachable || limited) ? drvTxt : '—')}</span>
        <span class="ibc-state${it.active ? ' on' : ''}${it.locked ? ' locked' : ''}">${esc(stateTxt)}</span>
      </button>`;
    }
    const host = $('ik-branch-cards');
    if (host) {
      host.classList.toggle('elbow', elbow);
      host.innerHTML = html;
    }
    const autoBtn = $('btn-ik-branch-auto');
    if (autoBtn) {
      const auto = br.mode !== 'lock';
      autoBtn.classList.toggle('active', auto);
      autoBtn.setAttribute('aria-pressed', auto ? 'true' : 'false');
      autoBtn.disabled = false;
      autoBtn.title = auto ? '当前为自动跟随：IK 从当前位形连续延拓，不强制停留某条支路' : '点击解除构型锁定，IK 恢复自动跟随当前位形';
    }
    const refreshBtn = $('btn-ik-branch-refresh');
    if (refreshBtn) refreshBtn.disabled = !!state.ikBranch.busy;
    const note = $('ik-branch-note');
    if (note) {
      const locked = br.mode === 'lock' && br.locked !== null && br.locked !== undefined;
      if (elbow) {
        if (locked) {
          const lk = items.find((x) => x.id === br.locked);
          const lkTxt = lk ? `${lk.label}（${lk.tag || ''}）` : `构型 ${Number(br.locked) + 1}`;
          note.textContent = `已锁定「${lkTxt}」：拖动自由度滑块时 IK 保持在该肘部装配模式；到达工作空间边界、或肘部共线奇异（两解合并）时会停在最后一个有效位形并提示，不会跨模式跳变。`;
        } else {
          note.textContent = `每条 RRS 支链的肘部有 2 个装配解（实线 / 镜像），${limbs} 条支链共 2^${limbs} = ${modeCount} 种肘部装配模式。点选卡片可保持末端位姿不变、翻转肘部装配并锁定；标「超限位」的卡片点击后会先放宽对应关节限位再切换（可在②运动副限位改回）。`;
        }
      } else {
        note.textContent = locked
          ? `已锁定「构型 ${Number(br.locked) + 1}」：拖动自由度滑块时 IK 保持在该装配支路；若该方向到达工作空间边界、或两构型在奇异位形合并，会停在最后一个有效位形并提示，不会跨支路跳变。`
          : '同一末端位姿通常对应两组逆解（装配支路）。点选卡片可保持末端位姿不变、翻转肘部构型并锁定；锁定后拖动自由度滑块，IK 会留在该支路内。';
      }
    }
  }

  function updateIkBranches(br) {
    if (br === undefined) return;
    if (state.env) state.env.ikBranches = br || null;
    renderIkBranches(state.env && state.env.ikBranches);
  }

  function ensureIkBranchesEnumerated() {
    const s = sid();
    const br = state.env && state.env.ikBranches;
    if (!s || !state.ready || !br || !br.supported || !br.pending) return;
    if (state.ikBranch.busy) return;
    if (state.ikDrag.holding || state.ikDrag.active || state.ikDrag.inflight || state.ikDrag.dirty) return;
    if (state.fkDrag.active || state.fkDrag.inflight || state.fkDrag.dirty) return;
    const sig = `${s}|${br.seq}|${br.enumerated ? 1 : 0}|${br.count}`;
    if (state.ikBranch.autoTried === sig) return;
    // 节流 + 退避：拖动间隙里每次停顿都触发补枚举会反复占用会话锁，拖慢下一步交互。
    //  - 两次自动补枚举至少间隔 900 ms；
    //  - 若补完另一支路仍不存在（如 3-RRS 在当前位形只有唯一实根），退避 2.5 s 再试；
    //  - 自动补枚举走 fast 模式（只延拓廉价种子，毫秒级），手动「重新枚举」才做完整随机勘探。
    const now = performance.now();
    const nextAt = Math.max(state.ikBranch.lastAutoAt + 900, state.ikBranch.autoFailUntil);
    if (now < nextAt) {
      if (!state.ikBranch.retryTimer) {
        state.ikBranch.retryTimer = setTimeout(() => {
          state.ikBranch.retryTimer = null;
          ensureIkBranchesEnumerated();
        }, Math.max(60, nextAt - now + 20));
      }
      return;
    }
    state.ikBranch.autoTried = sig;
    state.ikBranch.lastAutoAt = now;
    refreshIkBranches({ silent: true, auto: true });
  }

  async function refreshIkBranches(opts) {
    const o = opts || {};
    const s = sid();
    if (!s || !state.ready) return;
    if (state.ikBranch.busy) return;
    const btn = $('btn-ik-branch-refresh');
    state.ikBranch.busy = true;
    if (btn) { btn.classList.add('loading'); btn.disabled = true; }
    try {
      const res = await apiPost('/api/ik/branches', { session_id: s, action: 'refresh', lite: true, fast: !!o.auto });
      if (s !== sid() || !state.ready) return;
      handleKinematicsLite(res);
      if (!o.silent) {
        const brNow = res.ik_branches || {};
        if (brNow.elbow) {
          showToast(`已重新枚举：${brNow.mode_count} 种肘部装配模式中 ${brNow.count} 种在当前位姿可用（其余超限位或几何无解）`, 'ok');
        } else {
          const n = brNow.count || 0;
          showToast(`已重新枚举：当前位姿共 ${n} 组逆解`, 'ok');
        }
      }
    } catch (err) {
      console.warn('重新枚举装配构型失败:', err.message);
      if (!o.silent) showToast('重新枚举构型失败：' + err.message, 'err');
    } finally {
      state.ikBranch.busy = false;
      if (btn) { btn.classList.remove('loading'); btn.disabled = false; }
      state.ikBranch.renderSig = '';
      renderIkBranches(state.env && state.env.ikBranches);
      if (o.auto) {
        // 仍未完成枚举 → 退避，避免拖动间隙反复自动重试（已枚举完成则 pending=false，无需退避）
        const brNow = state.env && state.env.ikBranches;
        const stillMissing = !!(brNow && brNow.pending);
        state.ikBranch.autoFailUntil = stillMissing ? performance.now() + 2500 : 0;
      }
    }
  }

  async function selectIkBranch(bid) {
    const s = sid();
    if (!s || !state.ready || state.ikBranch.busy) return;
    const br = state.env && state.env.ikBranches;
    const it = ((br && br.items) || []).find((x) => x.id === bid);
    const reachable = !!(it && it.reachable);
    const limited = !!(it && !it.reachable && it.limited);
    if (!it || (!reachable && !limited)) { showToast('该构型在当前位姿不可达（超出限位或与另一构型合并）', 'err'); return; }
    const wasActive = !!it.active;
    if (state.ikDrag.inflight || state.ikDrag.dirty || state.ikDrag.active) cancelIkDrag();
    if (state.fkDrag.inflight || state.fkDrag.dirty || state.fkDrag.active) cancelFkDrag();
    state.ikDrag = blankDragState();
    state.fkDrag = blankDragState();
    state.ikBranch.busy = true;
    state.ikBranch.renderSig = '';
    renderIkBranches(br);
    try {
      // 超限位的肘部装配模式：这一次请求直接带 relax_limits=true（后端把越限关节限位放宽到刚好覆盖该构型），
      // 并走非 lite 完整响应，让 ②运动副限位 面板同步显示放宽后的限位值。
      const payload = { session_id: s, action: 'select', branch: bid, lock: true, lite: !limited };
      if (limited) payload.relax_limits = true;
      const res = await apiPost('/api/ik/branches', payload);
      if (s !== sid() || !state.ready) return;
      if (limited) handleEnvelope(res); else handleKinematicsLite(res);
      resetIkDofValues(false);
      state.ikBranch.renderSig = '';
      renderIkBranches(state.env && state.env.ikBranches);
      renderIkResult(state.env.ik, state.env.session);
      const nm = it.label ? `${it.label}${it.tag ? '（' + it.tag + '）' : ''}` : `构型 ${bid + 1}`;
      if (limited) {
        const violTxt = ikViolationsCompact(it.limit_violations);
        showToast(`已切换到${nm}并锁定：已放宽关节限位（${violTxt} → 已覆盖该构型，可在②运动副限位中改回）`, 'ok');
      } else {
        showToast(
          wasActive
            ? `已锁定装配构型 ${bid + 1}：拖动自由度滑块时 IK 将保持在该支路`
            : `已切换到构型 ${bid + 1} 并锁定：末端位姿保持不变，肘部装配支路已翻转`,
          'ok'
        );
      }
      scheduleAnalysisRefresh(140);
    } catch (err) {
      showToast((limited ? '放宽限位切换失败：' : '切换装配构型失败：') + err.message, 'err');
    } finally {
      state.ikBranch.busy = false;
      state.ikBranch.renderSig = '';
      const btn = $('btn-ik-branch-refresh');
      if (btn) { btn.classList.remove('loading'); btn.disabled = false; }
      renderIkBranches(state.env && state.env.ikBranches);
    }
  }

  async function setIkBranchAuto() {
    const s = sid();
    if (!s || !state.ready) return;
    const br = state.env && state.env.ikBranches;
    if (!br || br.mode !== 'lock') { showToast('当前已是「自动跟随当前位形」模式'); return; }
    if (state.ikBranch.busy) return;
    state.ikBranch.busy = true;
    state.ikBranch.renderSig = '';
    renderIkBranches(br);
    try {
      const res = await apiPost('/api/ik/branches', { session_id: s, action: 'auto', lite: true });
      if (s !== sid() || !state.ready) return;
      handleKinematicsLite(res);
      state.ikBranch.renderSig = '';
      renderIkBranches(state.env && state.env.ikBranches);
      renderIkResult(state.env.ik, state.env.session);
      showToast('已解除构型锁定：IK 将自动跟随当前位形连续求解', 'ok');
    } catch (err) {
      showToast('解除构型锁定失败：' + err.message, 'err');
    } finally {
      state.ikBranch.busy = false;
      state.ikBranch.renderSig = '';
      renderIkBranches(state.env && state.env.ikBranches);
    }
  }

  function renderFkResult(fk, st) {
    const el = $('fk-result');
    if (!fk) {
      el.className = 'result-box';
      if (st && st.stage === 'ready') {
        el.innerHTML = `当前动平台：<b>${esc(st.ee_name)}</b><br>` +
          `位置 ${vecText(st.ee_pos_mm, 3)} mm · ZYX 姿态 ${vecText(st.ee_rpy_deg, 3)}°<br>` +
          `拖动上方滑块或点击「按滑块值求解 FK」可得被动关节与动平台正解。`;
      } else el.textContent = '—';
      return;
    }
    const ok = fk.status === 'ok';
    const chk = fk.constraint || constraintCheckOf(st);
    const rankErr = !!(fk.constraint_error || (chk && chk.ok === false));
    const cls = ok ? 'ok' : 'err';
    let html = '';
    if (rankErr) {
      html += `<div class="rank-err-lead">⛔ ${esc((chk && chk.title) || '欠约束：当前位形螺旋约束降秩')} — 当前位形不可用</div>`;
    }
    html += `<div><b>${esc(fk.message || fk.status)}</b></div>`;
    html += `<div class="result-line"><span class="k">状态</span><span class="v ${ok ? 'good' : (rankErr ? 'err' : '')}">${esc(fk.status)}</span></div>`;
    html += `<div class="result-line"><span class="k">迭代次数</span><span class="v">${fk.iterations}</span></div>`;
    html += `<div class="result-line"><span class="k">闭环残差</span><span class="v">${fmt(fk.closure_pos_max_mm, 4)} mm / ${fmt(fk.closure_rot_max_deg, 4)}°</span></div>`;
    if (state.lastFkMs > 0) html += `<div class="result-line"><span class="k">实时响应</span><span class="v">${fmt(state.lastFkMs, 1)} ms（lite 链路）</span></div>`;
    html += `<div class="result-line"><span class="k">动平台位置</span><span class="v">${vecText(fk.ee_pos_mm, 3)} mm</span></div>`;
    html += `<div class="result-line"><span class="k">动平台姿态</span><span class="v">${vecText(fk.ee_rpy_deg, 3)}°</span></div>`;
    el.className = 'result-box ' + cls;
    el.innerHTML = html;
  }

  function renderFkSliders(st) {
    const drivers = st.drivers || [];
    const vals = st.driver_values || [];
    const sig = drivers.join('|');
    const host = $('fk-sliders');
    if (sig !== state.fkSig) {
      state.fkSig = sig;
      state.fkRows = [];
      host.innerHTML = '';
      if (!drivers.length) {
        host.innerHTML = '<div class="muted">尚未设置驱动件：请在上方「① 平台与驱动」中勾选并应用。</div>';
        return;
      }
      for (let i = 0; i < vals.length; i++) {
        const d = vals[i];
        const type = d.type;
        let lo = isNum(d.lower) ? Number(d.lower) : (type === 'revolute' ? -180 : -200);
        let hi = isNum(d.upper) ? Number(d.upper) : (type === 'revolute' ? 180 : 200);
        if (!(hi > lo)) { lo = type === 'revolute' ? -180 : -200; hi = type === 'revolute' ? 180 : 200; }
        lo = Math.round(lo * 100) / 100;
        hi = Math.round(hi * 100) / 100;
        const span = hi - lo;
        const step = type === 'revolute' ? (span > 200 ? 0.5 : 0.1) : (span > 200 ? 1 : 0.2);
        const row = document.createElement('div');
        row.className = 'fk-row';
        row.innerHTML = `<span class="fname" title="${esc(d.name)}">${esc(d.name)}</span>` +
          `<input type="range" min="${lo}" max="${hi}" step="${step}">` +
          `<input type="number" step="0.01">` +
          `<span class="funit">${esc(d.unit || '')}</span>`;
        const rangeEl = row.querySelector('input[type="range"]');
        const numEl = row.querySelector('input[type="number"]');
        rangeEl.value = clamp(Number(d.value), lo, hi);
        numEl.value = fmtTrim(d.value, 3);
        rangeEl.addEventListener('input', () => {
          numEl.value = fmtTrim(parseFloat(rangeEl.value), 2);
          queueFkDrag();
        });
        rangeEl.addEventListener('change', () => {
          numEl.value = fmtTrim(parseFloat(rangeEl.value), 2);
          queueFkDrag(true);
        });
        numEl.addEventListener('change', () => {
          const v = parseFloat(numEl.value);
          if (!isFinite(v)) return;
          rangeEl.value = clamp(v, lo, hi);
          solveFk(false);
        });
        numEl.addEventListener('keydown', (e) => {
          if (e.key === 'Enter') { e.preventDefault(); numEl.dispatchEvent(new Event('change')); }
        });
        host.appendChild(row);
        state.fkRows.push({ id: d.joint_id, type: type, lo: lo, hi: hi, rangeEl: rangeEl, numEl: numEl });
      }
    }
    syncFkSlidersFromState(st);
  }

  function syncFkSlidersFromState(st) {
    const vals = st.driver_values || [];
    for (let i = 0; i < state.fkRows.length && i < vals.length; i++) {
      const row = state.fkRows[i];
      const v = Number(vals[i].value);
      row.rangeEl.value = clamp(v, row.lo, row.hi);
      row.numEl.value = fmtTrim(v, 3);
    }
  }

  function cancelFkDrag() {
    const d = state.fkDrag;
    if (d.controller) { try { d.controller.abort(); } catch (e) { /* ignore */ } }
    d.seq++;
    d.inflight = false; d.running = false; d.dirty = false; d.active = false; d.controller = null;
    const rec = state.anim && state.anim.pathRec;
    if (rec) { rec.fkQueue = []; rec.stopPending = false; }
  }

  function readFkValues() {
    return state.fkRows.map((r) => {
      const v = parseFloat(r.numEl.value);
      return isFinite(v) ? v : 0;
    });
  }

  // 录制路点时：拖动中每一次滑块输入都入队快照（FIFO），由 sendFkDrag 按顺序逐个求解并采集，
  // 避免「请求在途时只发最新值」把中间动作丢掉（快速甩动时尤其明显）。
  // 队列上限 36：超出时对半抽稀（保留首尾与先后顺序），把拖动显示滞后限制在可感知范围内。
  const FK_REC_QUEUE_CAP = 36;
  function enqueueFkRecSnapshot(values) {
    const rec = state.anim && state.anim.pathRec;
    if (!rec || !rec.active || !values || !values.length) return;
    const q = rec.fkQueue || (rec.fkQueue = []);
    const last = q.length ? q[q.length - 1] : null;
    if (last && last.length === values.length) {
      let same = true;
      for (let i = 0; i < values.length; i++) { if (Math.abs(last[i] - values[i]) > 1e-9) { same = false; break; } }
      if (same) return;
    }
    q.push(values.slice());
    if (q.length > FK_REC_QUEUE_CAP) {
      const thinned = [];
      for (let i = 0; i < q.length; i++) {
        if (i % 2 === 0 || i === q.length - 1) thinned.push(q[i]);
      }
      rec.fkQueue = thinned;
    }
  }

  function queueFkDrag(immediate) {
    if (!state.ready) return;
    if (state.ikDrag.inflight || state.ikDrag.dirty || state.ikDrag.active) {
      cancelIkDrag();
    }
    const d = state.fkDrag;
    d.dirty = true;
    d.active = true;
    if (immediate) d.lastSend = 0;
    // 录制路径点期间把每次输入都排进 FIFO 队列（只发最新值会丢中间动作）
    if (state.anim && state.anim.pathRec && state.anim.pathRec.active) enqueueFkRecSnapshot(readFkValues());
    // 不等固定间隔/下一帧：空闲时立即发；请求在途时输入先累积，响应回来马上续发下一帧
    if (!d.inflight) sendFkDrag();
  }

  async function sendFkDrag() {
    const s = sid();
    if (!s || !state.ready || !state.fkRows.length) return;
    const d = state.fkDrag;
    // 录制中优先按队列顺序回放每次输入快照；队列为空则取当前滑块值（实时拖动）
    const recNow = state.anim && state.anim.pathRec;
    let values;
    const fromQueue = !!(recNow && recNow.active && Array.isArray(recNow.fkQueue) && recNow.fkQueue.length);
    if (fromQueue) {
      values = recNow.fkQueue.shift();
    } else {
      values = readFkValues();
    }
    if (!values.length) return;
    const seq = ++d.seq;
    d.inflight = true;
    d.dirty = false;
    const ctrl = new AbortController();
    d.controller = ctrl;
    const t0 = performance.now();
    try {
      const res = await apiPost('/api/solve_fk', { session_id: s, driver_values: values, lite: true }, { signal: ctrl.signal });
      if (seq !== d.seq || s !== sid() || !state.ready) return;
      state.lastFkMs = performance.now() - t0;
      handleKinematicsLite(res);
    } catch (err) {
      if (err && err.name === 'AbortError') return;
      if (seq === d.seq) {
        console.warn('FK 拖动失败:', err.message);
        d.dirty = false;
      }
    } finally {
      if (seq === d.seq) {
        d.inflight = false; d.controller = null;
        const rec2 = state.anim && state.anim.pathRec;
        const hasRecQueue = !!(rec2 && rec2.active && Array.isArray(rec2.fkQueue) && rec2.fkQueue.length);
        if (d.dirty || hasRecQueue) {
          sendFkDrag();
        } else {
          d.active = false;
          refreshDragResults();
          scheduleAnalysisRefresh(160);
          // 用户已点「停止录制」但还在补采队列里剩余的快照：队列排空后再真正结束录制
          if (rec2 && rec2.active && rec2.stopPending) finishAnimPathRecording(false);
        }
      }
    }
  }

  async function solveFk(showResultToast) {
    const s = sid();
    if (!s || !state.ready) return;
    if (!state.fkRows.length) {
      if (showResultToast) showToast('尚未设置驱动件', 'err');
      return;
    }
    const values = state.fkRows.map((r) => {
      const v = parseFloat(r.numEl.value);
      return isFinite(v) ? v : 0;
    });
    if (state.ikDrag.inflight || state.ikDrag.dirty || state.ikDrag.active) cancelIkDrag();
    cancelFkDrag();
    const seq = ++state.fkDrag.seq;
    const t0 = performance.now();
    try {
      const res = await apiPost('/api/solve_fk', { session_id: s, driver_values: values, lite: true });
      if (seq !== state.fkDrag.seq || s !== sid()) return;
      state.lastFkMs = performance.now() - t0;
      handleKinematicsLite(res);
      if (showResultToast) {
        const fkRes = res.fk;
        const ok = fkRes && fkRes.ok;
        if (fkRes && fkRes.constraint_error) showToast(fkRes.message || '欠约束：当前位形螺旋约束降秩', 'err');
        else showToast(ok ? '正解收敛' : '正解未完全收敛', ok ? 'ok' : 'err');
      } else if (res.fk && !res.fk.ok) {
        console.warn('FK:', res.fk.message);
      }
    } catch (err) {
      if (seq === state.fkDrag.seq) {
        showToast('正解失败：' + err.message, 'err');
      }
    }
  }

  // ---------- 螺旋允许自由度 → 实时增量 IK ----------
  function ikDofKey(st, analysis) {
    const plat = (analysis && analysis.platform) || {};
    const ctrls = plat.dof_controls || [];
    return [
      st.session_id, st.base, st.ee, (st.drivers || []).join(','),
      plat.dof_screw, plat.type,
      ctrls.map((c) => `${c.id}:${c.unit}`).join('|'),
    ].join('/');
  }

  function updateIkDofSummary(plat, ctrls) {
    const el = $('ik-dof-summary');
    if (!el) return;
    if (!plat) { el.textContent = '等待螺旋理论分析结果…'; return; }
    const nRot = ctrls.filter((c) => c.unit === 'deg').length;
    const nTrans = ctrls.length - nRot;
    el.innerHTML = `螺旋理论允许自由度 <b>${plat.dof_screw ?? 0} DOF</b> · 类型 <b>${esc(plat.type || '—')}</b>` +
      ` · IK 可用控件 <b>${ctrls.length}</b> 个（转动 ${nRot} · 移动 ${nTrans}）`;
  }

  function resetIkDofValues(showToastMsg) {
    const d = state.ikDof;
    if (!d.controls.length) return;
    d.vals = new Array(d.controls.length).fill(0);
    d.pending = new Array(d.controls.length).fill(0);
    d.flushFull = false;
    const host = $('ik-dof-panel');
    if (host) {
      host.querySelectorAll('input[type="range"]').forEach((el) => { el.value = '0'; });
      host.querySelectorAll('input[type="number"]').forEach((el) => { el.value = '0'; });
    }
    if (showToastMsg) showToast('自由度滑杆已归零（后续拖动从当前位姿继续）');
  }

  function ensureIkDofRow(i, v) {
    const d = state.ikDof;
    const host = $('ik-dof-panel');
    if (!host) return;
    const row = host.querySelector(`[data-dof-row="${i}"]`);
    if (!row) return;
    let neg = Math.max(0, Number(d.limNeg[i]) || 0);
    let pos = Math.max(0, Number(d.limPos[i]) || 0);
    let changed = false;
    if (v > pos + 1e-9) { pos = Math.max(10, Math.ceil((v + 10) / 10) * 10); d.limPos[i] = pos; changed = true; }
    if (-v > neg + 1e-9) { neg = Math.max(10, Math.ceil((-v + 10) / 10) * 10); d.limNeg[i] = neg; changed = true; }
    const sld = row.querySelector('input[type="range"]');
    if (sld && changed) { sld.min = String(-Math.max(neg, 0.01)); sld.max = String(Math.max(pos, 0.01)); }
    // 滑块位置按关节限位允许范围钳制；超出估计范围的数值仍可由后端求解并按实际限位判定
    if (sld) sld.value = fmtTrim(clamp(v, -neg, pos), 4);
    const num = row.querySelector('input[type="number"]');
    if (num) num.value = fmtTrim(v, 3);
  }

  function setIkDofValue(i, v, immediate) {
    const d = state.ikDof;
    const c = d.controls[i];
    if (!c || !isFinite(v)) return;
    const prev = Number(d.vals[i]) || 0;
    const nv = Number(v);
    const delta = nv - prev;
    d.vals[i] = nv;
    d.pending[i] = (Number(d.pending[i]) || 0) + delta;
    ensureIkDofRow(i, nv);
    const hasPending = d.pending.some((x) => Math.abs(Number(x) || 0) > 1e-12);
    if (!hasPending) return;
    if (immediate) d.flushFull = true;
    queueIkDrag(immediate);
  }

  function bindIkDofInputs() {
    const host = $('ik-dof-panel');
    if (!host) return;
    // 「按住拖动中」标记：指针按住滑块期间不发起空闲 /api/analyze（它要拿会话锁，
    // 会阻塞后续 solve_ik 分片）。仅靠 pending 是否排空判断不可靠：往返快时 pending 瞬间排空，
    // 但指针仍按着、随时会继续拖。
    if (!host.dataset.holdBound) {
      host.dataset.holdBound = '1';
      const release = () => {
        if (!state.ikDrag || !state.ikDrag.holding) return;
        state.ikDrag.holding = false;
        if (!state.ikDrag.inflight && !state.ikDrag.dirty) scheduleAnalysisRefresh(150);
      };
      host.addEventListener('pointerdown', () => {
        if (state.ikDrag) state.ikDrag.holding = true;
      });
      window.addEventListener('pointerup', release, true);
      window.addEventListener('pointercancel', release, true);
      host.addEventListener('lostpointercapture', release, true);
    }
    host.querySelectorAll('input[type="range"]').forEach((el) => {
      const i = Number(el.dataset.dofIdx);
      el.addEventListener('input', () => {
        const v = parseFloat(el.value);
        if (!isFinite(v)) return;
        setIkDofValue(i, v, false);
      });
      el.addEventListener('change', () => {
        queueIkDrag(true);
      });
    });
    host.querySelectorAll('input[type="number"]').forEach((el) => {
      const i = Number(el.dataset.dofIdx);
      el.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') { e.preventDefault(); el.blur(); }
      });
      el.addEventListener('change', () => {
        const v = parseFloat(el.value);
        if (!isFinite(v)) {
          el.value = fmtTrim(Number(state.ikDof.vals[i]) || 0, 3);
          return;
        }
        setIkDofValue(i, v, true);
      });
    });
    host.querySelectorAll('[data-dof-jog]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const i = Number(btn.dataset.dofIdx);
        const dir = Number(btn.dataset.dofJog) || 1;
        const c = state.ikDof.controls[i];
        if (!c) return;
        const step = Number(c.jog_step) || Number(c.step) || (c.unit === 'deg' ? 0.5 : 1);
        const nv = (Number(state.ikDof.vals[i]) || 0) + dir * step;
        setIkDofValue(i, nv, true);
      });
    });
  }

  function rebuildIkDofPanel(st, analysis, resetVals) {
    const host = $('ik-dof-panel');
    if (!host) return;
    const plat = (analysis && analysis.platform) || null;
    const ctrls = (plat && plat.dof_controls) || [];
    const cc = st && st.constraint_check;
    if (cc && cc.ok === false) {
      state.ikDof = blankIkDof();
      updateIkDofSummary(plat, ctrls);
      host.innerHTML = '<div class="hint tiny">当前位形螺旋约束降秩（欠约束），IK 自由度通道已锁定；请拖动 FK 回到满秩位形或点击「回装配零位」恢复。</div>';
      applyConstraintBlockToIkControls(cc);
      return;
    }
    if (!plat) {
      state.ikDof = blankIkDof();
      updateIkDofSummary(null, []);
      host.innerHTML = '<div class="hint tiny">尚无螺旋理论分析结果，无法生成 IK 自由度控件。</div>';
      applyConstraintBlockToIkControls(cc);
      return;
    }
    if (!ctrls.length) {
      state.ikDof = blankIkDof();
      state.ikDof.analysisKey = ikDofKey(st, analysis);
      updateIkDofSummary(plat, []);
      host.innerHTML = '<div class="hint tiny">当前机构螺旋自由度为 0（完全约束），没有可拖动/逆解的自由度。</div>';
      applyConstraintBlockToIkControls(cc);
      return;
    }
    const key = ikDofKey(st, analysis);
    const same = state.ikDof.key === key && state.ikDof.controls.length === ctrls.length;
    if (same && !resetVals) {
      updateIkDofSummary(plat, ctrls);
      applyConstraintBlockToIkControls(st && st.constraint_check);
      return;
    }
    const vals = new Array(ctrls.length).fill(0);
    const pending = new Array(ctrls.length).fill(0);
    // 关节限位驱动的非对称滑块范围（后端按当前位形 + 各 1-DOF 关节限位一阶估计）
    const limPos = ctrls.map((c) => {
      if (isNum(c.range_pos)) return Math.max(0, Number(c.range_pos));
      return Math.max(10, Number(c.range_limit) || 60);
    });
    const limNeg = ctrls.map((c) => {
      if (isNum(c.range_neg)) return Math.max(0, Number(c.range_neg));
      return Math.max(10, Number(c.range_limit) || 60);
    });
    let html = '';
    ctrls.forEach((c, i) => {
      const isRot = c.unit === 'deg';
      const step = Number(c.step) || (isRot ? 0.25 : 0.1);
      const pos = limPos[i], neg = limNeg[i];
      const blocked = !(pos > 1e-6 || neg > 1e-6);
      const sliderMin = blocked ? -0.01 : -neg;
      const sliderMax = blocked ? 0.01 : pos;
      const tagText = isRot ? (c.kind === 'screw' ? '螺旋' : '转动') : '移动';
      const tagCls = isRot ? 'rot' : 'trans';
      const unit = isRot ? '°' : 'mm';
      const detail = c.detail || (isRot
        ? `轴 ω=(${vecText(c.direction, 3)})`
        : `方向 v=(${vecText(c.direction, 3)})`);
      const rangeTxt = blocked
        ? '当前位形已触达关节限位（此方向不可继续移动）'
        : `关节限位估计行程：+${fmtTrim(pos, 2)} / −${fmtTrim(neg, 2)} ${unit}`;
      html += `<div class="ik-dof-row" data-dof-row="${i}">
        <div class="ik-dof-head"><span class="dof-tag ${tagCls}">${tagText} ${esc(c.id)}</span><span class="ik-dof-label">${esc(c.label || c.id)}</span></div>
        <div class="ik-dof-detail">${esc(detail)}</div>
        <div class="ik-dof-detail ik-dof-limit">${esc(rangeTxt)}</div>
        <div class="ik-dof-controls">
          <button type="button" class="btn tiny" data-dof-jog="-1" data-dof-idx="${i}" title="负方向点动" ${blocked ? 'disabled' : ''}>−</button>
          <input type="range" data-dof-idx="${i}" min="${sliderMin}" max="${sliderMax}" step="${step}" value="0" ${blocked ? 'disabled' : ''}>
          <button type="button" class="btn tiny" data-dof-jog="1" data-dof-idx="${i}" title="正方向点动" ${blocked ? 'disabled' : ''}>+</button>
          <input type="number" data-dof-idx="${i}" step="${step}" value="0">
          <span class="ik-dof-unit">${unit}</span>
        </div>
      </div>`;
    });
    host.innerHTML = html;
    state.ikDof = {
      key: key,
      controls: ctrls.map((c) => JSON.parse(JSON.stringify(c))),
      vals: vals, pending: pending, limNeg: limNeg, limPos: limPos, flushFull: false,
    };
    updateIkDofSummary(plat, ctrls);
    bindIkDofInputs();
    applyConstraintBlockToIkControls(cc);
  }

  function clearIkDofPending() {
    if (state.ikDof) {
      state.ikDof.pending = new Array(state.ikDof.controls.length || 0).fill(0);
      state.ikDof.flushFull = false;
    }
  }

  function cancelIkDrag() {
    const d = state.ikDrag;
    if (d.controller) { try { d.controller.abort(); } catch (e) { /* ignore */ } }
    d.seq++;
    d.inflight = false; d.running = false; d.dirty = false; d.active = false; d.controller = null;
    clearIkDofPending();
  }

  // 交互拖动分片上限：单次 /api/solve_ik 请求最多应用的增量（转动 ° / 移动 mm）。
  // 取值依据：3-RRS 样例 2°≈11 ms、4°≈22 ms、8°≈53 ms（纯求解，不含 HTTP 往返），
  // 3° 片长可把单步往返压在 ~40 ms 内，同时甩动大行程时仍能在数片内追完。
  const IK_DRAG_CHUNK_ROT_DEG = 3.0;
  const IK_DRAG_CHUNK_TRANS_MM = 6.0;

  function queueIkDrag(immediate) {
    if (!state.ready) return;
    // 非显式（滑块拖动）输入会取消尚未发出的「显式一步到位」标记：否则上次点动/输入残留的
    // flushFull 会把随后的大累积增量当成显式求解（不分片 + 严格容差 + 小步长细分），单次拖成秒级卡顿。
    if (!immediate && state.ikDof) state.ikDof.flushFull = false;
    if (state.fkDrag.inflight || state.fkDrag.dirty || state.fkDrag.active) {
      cancelFkDrag();
    }
    const d = state.ikDrag;
    d.dirty = true;
    d.active = true;
    if (immediate) d.lastSend = 0;
    if (!d.inflight) sendIkDrag();
  }

  async function sendIkDrag() {
    const s = sid();
    if (!s || !state.ready) return;
    const d = state.ikDrag;
    const dd = state.ikDof;
    const n = dd.controls.length;
    if (!n) {
      d.active = false; d.dirty = false;
      return;
    }
    const pending = dd.pending.map((x) => Number(x) || 0);
    if (!pending.some((x) => Math.abs(x) > 1e-12)) {
      d.active = false; d.dirty = false;
      scheduleAnalysisRefresh(140);
      return;
    }
    const explicit = !!dd.flushFull;
    dd.flushFull = false;
    // 交互拖动分片（chunking）：一次请求只应用有界增量（转动 ≤ 3°、移动 ≤ 6 mm）。
    // 滑块快速甩动时 pending 可能瞬间累积 20°+，一次整步求解要 200~1000 ms（明显卡顿）；
    // 拆成多片依次发送后每片仅 ~20~40 ms，配合 3D 平滑追随呈现沿滑块轨迹的连续运动；
    // 剩余增量留在 pending 中，本片返回后由 finally 的 d.dirty 自动续发（总位移不变）。
    // 显式求解（「求解」按钮 / 数值输入确认）不分片，一次到位。
    let deltas = pending;
    if (!explicit) {
      // 自适应分片：甩动导致积压（pending 超过分片上限 1.5 倍）时，把单次分片上限按积压比例放大
      // （最多翻倍：转动 6° / 移动 12mm），让大积压更快排空；慢拖仍是 3°/6mm 细分片（单请求 ~11 ms）。
      let boost = 1;
      for (let i = 0; i < n; i++) {
        const c = dd.controls[i];
        const cap = (c && c.unit === 'mm') ? IK_DRAG_CHUNK_TRANS_MM : IK_DRAG_CHUNK_ROT_DEG;
        const ratio = Math.abs(pending[i]) / cap;
        if (ratio > 1.5) boost = Math.max(boost, Math.min(2, ratio));
      }
      deltas = pending.map((x, i) => {
        const c = dd.controls[i];
        const cap = ((c && c.unit === 'mm') ? IK_DRAG_CHUNK_TRANS_MM : IK_DRAG_CHUNK_ROT_DEG) * boost;
        return Math.max(-cap, Math.min(cap, x));
      });
      dd.pending = pending.map((x, i) => {
        const r = x - deltas[i];
        return Math.abs(r) > 1e-9 ? r : 0;
      });
    } else {
      dd.pending = new Array(n).fill(0);
    }
    const hasMore = !explicit && dd.pending.some((x) => Math.abs(x) > 1e-12);
    const seq = ++d.seq;
    d.inflight = true;
    d.dirty = hasMore;
    const ctrl = new AbortController();
    d.controller = ctrl;
    const t0 = performance.now();
    try {
      const res = await apiPost('/api/solve_ik', {
        session_id: s,
        dof_delta: deltas,
        lite: true,
        interactive: !explicit,
        max_iter: explicit ? 100 : 60,
      }, { signal: ctrl.signal });
      if (seq !== d.seq || s !== sid() || !state.ready) return;
      state.lastIkMs = performance.now() - t0;
      handleKinematicsLite(res);
      if (explicit) {
        const ik = res.ik;
        if (ik && ik.status === 'ok') showToast('逆解收敛（已应用自由度增量）', 'ok');
        else if (ik && ik.status === 'ok_limit') showToast('逆解收敛（触达限位）', 'err');
        else if (ik && ik.status === 'branch_blocked') showToast(ik.message || '锁定构型已到达工作空间边界（两支路合并），已停在最后一个有效位形', 'err');
        else if (ik && ik.constraint_error) showToast(ik.message || '欠约束：当前位形螺旋约束降秩', 'err');
        else if (ik) showToast('逆解未完全到达：' + (ik.message || ik.status), 'err');
      }
    } catch (err) {
      if (err && err.name === 'AbortError') return;
      if (seq === d.seq) {
        console.warn('自由度增量逆解失败:', err.message);
        showToast('自由度增量逆解失败：' + err.message, 'err');
        d.dirty = false;
      }
    } finally {
      if (seq === d.seq) {
        d.inflight = false; d.controller = null;
        if (d.dirty) {
          sendIkDrag();
        } else {
          d.active = false;
          refreshDragResults();
          scheduleAnalysisRefresh(150);
        }
      }
    }
  }

  function solveIkNow() {
    const s = sid();
    if (!s || !state.ready) return;
    const dd = state.ikDof;
    if (!dd.controls.length) {
      showToast('当前机构没有可用自由度控件', 'err');
      return;
    }
    const hasPending = dd.pending.some((x) => Math.abs(Number(x) || 0) > 1e-12);
    if (!hasPending) {
      if (state.ikDrag.inflight || state.ikDrag.dirty) showToast('正在实时逆解中…');
      else showToast('当前没有待应用的增量：拖动自由度滑块或输入数值后会自动实时逆解', 'err');
      return;
    }
    dd.flushFull = true;
    queueIkDrag(true);
  }

  // ---------- 运动趋势 ----------
  // ==================== 运动动画（初始→目标·平均速度·插补） ====================
  function animSigOf(st) {
    return [st.session_id || '', st.base || '', st.ee || '', (st.drivers || []).join(','), st.nq].join('|');
  }

  function stopRecorderIfAny() {
    const rec = state.anim.recorder;
    if (rec && rec.state !== 'inactive') {
      try { rec.stop(); } catch (e) { /* ignore */ }
    }
  }

  function fmtAnimPose(p) {
    if (!p) return '<span class="muted">未捕获</span>';
    const pos = (p.ee_pos_mm || []).map((x) => fmt(x, 3)).join(', ');
    const rpy = (p.ee_rpy_deg || []).map((x) => fmt(x, 2)).join(', ');
    const drv = (p.drivers || []).map((d) => `${esc(d.name)}=${fmt(d.value, 2)}${esc(d.unit || '')}`).join(' · ') || '—';
    return `<div>位置 [${pos}] mm</div><div>姿态 [${rpy}] °</div><div class="muted tiny">驱动：${drv}</div>`;
  }

  function renderAnimationInfo() {
    const a = state.anim;
    const es = $('anim-start-info'), ee = $('anim-end-info');
    if (es) { es.innerHTML = fmtAnimPose(a.start); es.classList.toggle('muted', !a.start); }
    if (ee) { ee.innerHTML = fmtAnimPose(a.end); ee.classList.toggle('muted', !a.end); }
  }

  function renderAnimationResult(html, isErr) {
    const el = $('anim-result');
    if (!el) return;
    el.innerHTML = html || '尚未生成动画。请先捕获起点与终点位姿。';
    el.classList.toggle('err', !!isErr);
  }

  function updateAnimControls() {
    const a = state.anim;
    const pathRecOn = !!(a.pathRec && a.pathRec.active);
    const hasPlan = !!(a.plan && a.plan.frames && a.plan.frames.length);
    const playBtn = $('btn-anim-play');
    if (playBtn) {
      playBtn.disabled = !hasPlan || a.recording || pathRecOn;
      playBtn.textContent = a.recording ? '● 录制播放中…' : (a.playing ? '⏸ 暂停' : (hasPlan && a.frameIdx > 0 && a.frameIdx < a.plan.frame_count - 1 ? '▶ 继续' : '▶ 播放'));
    }
    const stopBtn = $('btn-anim-stop');
    if (stopBtn) stopBtn.disabled = !hasPlan && !a.playing && !a.recording;
    const prog = $('anim-progress');
    if (prog) prog.disabled = !hasPlan || a.playing || a.recording;
    const recBtn = $('btn-anim-record');
    if (recBtn) { recBtn.disabled = !hasPlan || a.recording; recBtn.textContent = a.recording ? '录制中…' : '录制 WebM'; }
    const jsonBtn = $('btn-anim-json');
    if (jsonBtn) jsonBtn.disabled = !hasPlan;
  }

  // ---------- 演示视图 / 动画位姿缓存与插值 ----------
  function setPresentationView(on, fromAuto) {
    state.presentation = !!on;
    if (!state.presentation) state.anim.autoPresentation = false;
    const btn = $('btn-present');
    if (btn) btn.classList.toggle('active', state.presentation);
    const wrap = $('viewport-wrap');
    if (wrap) wrap.classList.toggle('presenting', state.presentation);
    layoutHudBottom();
    const hint = $('hud-hint-text');
    if (hint) {
      const t = state.presentation
        ? '演示视图：已隐藏关节/力线/转轴/标签等叠加层 · 点击「演示」恢复'
        : mouseNavHint();
      hint.textContent = t;
      hint.title = t;
    }
    viewer.applyVisibility();
  }

  function togglePresentationView() {
    const next = !state.presentation;
    state.anim.autoPresentation = false;
    setPresentationView(next, false);
    showToast(next ? '演示视图：已隐藏叠加层，突出机构本体' : '已恢复叠加层显示');
  }

  function enterAutoPresentation() {
    const a = state.anim;
    if (!state.presentation) {
      a.autoPresentation = true;
      setPresentationView(true, true);
    }
  }

  function exitAutoPresentation() {
    const a = state.anim;
    if (a.autoPresentation) {
      a.autoPresentation = false;
      setPresentationView(false, true);
    }
  }

  const _animScratch = {
    mat: new THREE.Matrix4(),
    vec: new THREE.Vector3(),
    quat: new THREE.Quaternion(),
    ax: new THREE.Vector3(),
    zAxis: new THREE.Vector3(0, 0, 1),
    euler: new THREE.Euler(0, 0, 0, 'ZYX'),
    unit: new THREE.Vector3(1, 1, 1),
    q0: new THREE.Quaternion(),
    q1: new THREE.Quaternion(),
  };

  // 把整条动画预览解算成连续数组（位置+四元数），播放时在任意相邻两帧间插值到显示刷新率
  function buildAnimationCache(plan) {
    const frames = (plan && plan.frames) || [];
    const n = frames.length;
    const cache = {
      n: n, frames: frames,
      bodies: Object.create(null), joints: Object.create(null),
      bodyIds: [], jointIds: [],
      eePos: new Float32Array(n * 3), eeQuat: new Float32Array(n * 4),
      times: new Float32Array(n),
    };
    const bset = new Set(), jset = new Set();
    for (const fr of frames) {
      for (const id in (fr.body_poses || {})) bset.add(id);
      for (const jid in (fr.joint_frames || {})) jset.add(jid);
    }
    cache.bodyIds = Array.from(bset);
    cache.jointIds = Array.from(jset);
    for (const id of cache.bodyIds) {
      cache.bodies[id] = { pos: new Float32Array(n * 3), quat: new Float32Array(n * 4), vis: new Uint8Array(n) };
    }
    for (const jid of cache.jointIds) {
      cache.joints[jid] = { pos: new Float32Array(n * 3), axis: new Float32Array(n * 3), vis: new Uint8Array(n) };
    }
    const mat = _animScratch.mat, q = _animScratch.quat, euler = _animScratch.euler;
    for (let i = 0; i < n; i++) {
      const fr = frames[i];
      cache.times[i] = Number(fr.t) || 0;
      const bp = fr.body_poses || {};
      for (const id of cache.bodyIds) {
        const T = bp[id];
        if (!T) continue;
        const b = cache.bodies[id], o = i * 3, qo = i * 4;
        b.pos[o] = T[0][3]; b.pos[o + 1] = T[1][3]; b.pos[o + 2] = T[2][3];
        setMatrixFromPose(T, mat);
        q.setFromRotationMatrix(mat);
        b.quat[qo] = q.x; b.quat[qo + 1] = q.y; b.quat[qo + 2] = q.z; b.quat[qo + 3] = q.w;
        b.vis[i] = 1;
      }
      const jf = fr.joint_frames || {};
      for (const jid of cache.jointIds) {
        const j = jf[jid];
        if (!j) continue;
        const c = cache.joints[jid], o = i * 3;
        c.pos[o] = j.pos[0]; c.pos[o + 1] = j.pos[1]; c.pos[o + 2] = j.pos[2];
        c.axis[o] = j.axis[0]; c.axis[o + 1] = j.axis[1]; c.axis[o + 2] = j.axis[2];
        c.vis[i] = 1;
      }
      const ep = fr.ee_pos_mm || [0, 0, 0], er = fr.ee_rpy_deg || [0, 0, 0];
      cache.eePos[i * 3] = ep[0] / 1000; cache.eePos[i * 3 + 1] = ep[1] / 1000; cache.eePos[i * 3 + 2] = ep[2] / 1000;
      euler.set((er[0] || 0) * DEG, (er[1] || 0) * DEG, (er[2] || 0) * DEG, 'ZYX');
      q.setFromEuler(euler);
      const eq = i * 4;
      cache.eeQuat[eq] = q.x; cache.eeQuat[eq + 1] = q.y; cache.eeQuat[eq + 2] = q.z; cache.eeQuat[eq + 3] = q.w;
    }
    return cache;
  }

  function applyAnimSample(fRaw) {
    const a = state.anim;
    const cache = a.animCache;
    if (!cache || !cache.n) return;
    const n = cache.n;
    const f = Math.max(0, Math.min(n - 1, Number(fRaw) || 0));
    const i0 = Math.floor(f);
    const i1 = Math.min(n - 1, i0 + 1);
    const alpha = f - i0;
    const sc = _animScratch;
    // 动画逐帧写入期间关闭拖拽平滑追随，避免两条更新链路互相覆盖
    viewer._smoothActive = false;
    for (const [id, mesh] of viewer.meshById.entries()) {
      const b = cache.bodies[id];
      if (!b || !b.vis[i0] || !b.vis[i1]) { mesh.visible = false; continue; }
      const o0 = i0 * 3, o1 = i1 * 3, q0 = i0 * 4, q1 = i1 * 4;
      sc.vec.set(
        b.pos[o0] + (b.pos[o1] - b.pos[o0]) * alpha,
        b.pos[o0 + 1] + (b.pos[o1 + 1] - b.pos[o0 + 1]) * alpha,
        b.pos[o0 + 2] + (b.pos[o1 + 2] - b.pos[o0 + 2]) * alpha
      );
      if (alpha < 1e-7) sc.quat.set(b.quat[q0], b.quat[q0 + 1], b.quat[q0 + 2], b.quat[q0 + 3]);
      else quatSlerpArrays(b.quat, q0, b.quat, q1, alpha, sc.quat);
      mesh.matrix.compose(sc.vec, sc.quat, sc.unit);
      mesh.matrixWorldNeedsUpdate = true;
      mesh.visible = !viewer._hiddenBodyIds.has(id);
    }
    viewer.bodyGroup.updateMatrixWorld(true);
    for (const [jid, obj] of viewer.jointMap.entries()) {
      const j = cache.joints[jid];
      if (!j || !j.vis[i0] || !j.vis[i1]) { obj.group.visible = false; obj._smHas = false; continue; }
      obj.group.visible = true;
      const o0 = i0 * 3, o1 = i1 * 3;
      obj.group.position.set(
        j.pos[o0] + (j.pos[o1] - j.pos[o0]) * alpha,
        j.pos[o0 + 1] + (j.pos[o1 + 1] - j.pos[o0 + 1]) * alpha,
        j.pos[o0 + 2] + (j.pos[o1 + 2] - j.pos[o0 + 2]) * alpha
      );
      sc.ax.set(
        j.axis[o0] + (j.axis[o1] - j.axis[o0]) * alpha,
        j.axis[o0 + 1] + (j.axis[o1 + 1] - j.axis[o0 + 1]) * alpha,
        j.axis[o0 + 2] + (j.axis[o1 + 2] - j.axis[o0 + 2]) * alpha
      );
      if (sc.ax.lengthSq() < 1e-12) sc.ax.set(0, 0, 1); else sc.ax.normalize();
      sc.quat.setFromUnitVectors(sc.zAxis, sc.ax);
      obj.orient.quaternion.copy(sc.quat);
      obj._smHas = false;
    }
    const eo0 = i0 * 3, eo1 = i1 * 3, eq0 = i0 * 4, eq1 = i1 * 4;
    sc.vec.set(
      cache.eePos[eo0] + (cache.eePos[eo1] - cache.eePos[eo0]) * alpha,
      cache.eePos[eo0 + 1] + (cache.eePos[eo1 + 1] - cache.eePos[eo0 + 1]) * alpha,
      cache.eePos[eo0 + 2] + (cache.eePos[eo1 + 2] - cache.eePos[eo0 + 2]) * alpha
    );
    if (alpha < 1e-7) sc.quat.set(cache.eeQuat[eq0], cache.eeQuat[eq0 + 1], cache.eeQuat[eq0 + 2], cache.eeQuat[eq0 + 3]);
    else quatSlerpArrays(cache.eeQuat, eq0, cache.eeQuat, eq1, alpha, sc.quat);
    viewer.setTargetPoseQuat(sc.vec.x, sc.vec.y, sc.vec.z, sc.quat);
    a.framePos = f;
    a.frameIdx = Math.max(0, Math.min(n - 1, Math.round(f)));
  }

  function updateAnimLiveAt(i) {
    const a = state.anim, plan = a.plan, cache = a.animCache;
    const el = $('anim-live');
    if (!el || !plan || !cache) return;
    const fr = plan.frames[i];
    if (!fr) return;
    const drv = (fr.driver_values || []).map((d) => `${esc(d.name)}=${fmt(d.value, 3)}${esc(d.unit || '')}`).join(' · ') || '—';
    el.innerHTML = `t = ${fmt(fr.t, 3)} s · 末端 [${(fr.ee_pos_mm || []).map((x) => fmt(x, 2)).join(', ')}] mm · 驱动：${drv} · 闭环 ${fmt((fr.closure && fr.closure.pos_max_mm) || 0, 5)} mm`;
  }

  function updateAnimProgressUI(f, force) {
    const a = state.anim, cache = a.animCache;
    if (!cache || !cache.n) return;
    const n = cache.n;
    const fClamped = Math.max(0, Math.min(n - 1, Number(f) || 0));
    const prog = $('anim-progress');
    if (prog) prog.value = String(fClamped);
    const idx = Math.max(0, Math.min(n - 1, Math.round(fClamped)));
    if (force || idx !== a.lastUiFrame) {
      a.lastUiFrame = idx;
      const lb = $('anim-frame-label');
      if (lb) lb.textContent = `${idx + 1} / ${n}`;
    }
    const now = performance.now();
    if (force || now - (a.lastUiAt || 0) >= 80) {
      a.lastUiAt = now;
      updateAnimLiveAt(idx);
    }
  }

  function invalidateAnimationPlan(msg) {
    const a = state.anim;
    if (a.pathRec && a.pathRec.active) { a.pathRec.active = false; updateAnimRecUI(); }
    if (a.raf) cancelAnimationFrame(a.raf);
    a.raf = 0; a.playing = false;
    if (a.recorder && a.recorder.state !== 'inactive') { try { a.recorder.stop(); } catch (e) { /* ignore */ } }
    a.plan = null; a.animCache = null; a.frameIdx = 0; a.framePos = 0;
    a.lastUiFrame = -1; a.lastUiAt = 0;
    if (a.autoPresentation) exitAutoPresentation();
    const prog = $('anim-progress');
    if (prog) { prog.max = 0; prog.value = 0; }
    if ($('anim-frame-label')) $('anim-frame-label').textContent = '0 / 0';
    if ($('anim-live')) $('anim-live').textContent = '—';
    if (msg) renderAnimationResult(msg, false);
    updateAnimControls();
  }

  function pauseAnimation() {
    const a = state.anim;
    if (a.raf) cancelAnimationFrame(a.raf);
    a.raf = 0; a.playing = false;
    if (a.recording) stopRecorderIfAny();
    exitAutoPresentation();
    updateAnimControls();
  }

  function stopAnimation(restoreTarget, silent) {
    const a = state.anim;
    if (a.raf) cancelAnimationFrame(a.raf);
    a.raf = 0; a.playing = false;
    if (a.recorder && a.recorder.state !== 'inactive') stopRecorderIfAny();
    if (a.plan && restoreTarget) {
      applyAnimFrame(a.plan.frame_count - 1, true);
    }
    exitAutoPresentation();
    updateAnimControls();
    if (!silent) showToast('已停止动画', 'ok');
  }

  function captureAnimPose(which, silent) {
    if (!state.ready || !state.env || !state.env.session) {
      if (!silent) showToast('机构尚未就绪', 'err');
      return false;
    }
    const st = state.env.session;
    if (!st.q || !st.ee_pos_mm) {
      if (!silent) showToast('当前位姿尚未求解完成', 'err');
      return false;
    }
    stopAnimation(false, true);
    const pose = {
      q: st.q.slice(),
      ee_pos_mm: (st.ee_pos_mm || [0, 0, 0]).slice(),
      ee_rpy_deg: (st.ee_rpy_deg || [0, 0, 0]).slice(),
      drivers: (st.driver_values || []).map((d) => ({ joint_id: d.joint_id, name: d.name, value: d.value, unit: d.unit })),
    };
    state.anim[which] = pose;
    const msg = which === 'start'
      ? (silent ? '已自动把当前位姿记为初始位姿。请用 IK / FK 移动到目标位姿后点击「终点←当前位姿」，再生成动画。' : '已更新初始位姿，请重新生成动画。')
      : '已更新目标位姿，请重新生成动画。';
    invalidateAnimationPlan(msg);
    renderAnimationInfo();
    if (!silent) showToast(which === 'start' ? '已捕获初始位姿' : '已捕获目标位姿', 'ok');
    return true;
  }

  function syncAnimationForState(st) {
    const sig = animSigOf(st);
    if (state.anim.sig !== sig) {
      stopAnimation(false, true);
      state.anim = blankAnimState();
      state.anim.sig = sig;
      renderAnimationInfo();
      invalidateAnimationPlan('机构拓扑/平台/驱动已变化，已重置动画。请先捕获起点位姿（当前位姿已自动记为初始位姿）。');
      updateAnimRecUI();
      captureAnimPose('start', true);
    }
  }

  function resetAnimationForSession() {
    stopAnimation(false, true);
    state.anim = blankAnimState();
    renderAnimationInfo();
    invalidateAnimationPlan('尚未生成动画。方式 A 请先捕获起点与终点位姿；方式 B 请先录制路径点。');
    updateAnimRecUI();
  }

  // ==================== 方式 B：录制路径（滑块采集路点）+ 多项式速度时间律 ====================
  const ANIM_REC_MAX = 1200;
  const ANIM_LAW_INFO = {
    const: 'v(t)=v̄（常数）；s(τ)=τ（τ=t/T）。时长 T = 路径长 / 平均速度，全程匀速。',
    cubic: 's(τ)=3τ²−2τ³；v(τ)=6v̄·τ(1−τ)，峰值 1.5v̄，起停速度为 0（平滑启停，推荐）。',
    quintic: 's(τ)=10τ³−15τ⁴+6τ⁵；v(τ)=30v̄·τ²(1−τ)²，峰值 1.875v̄，起停速度与加速度均为 0（最平滑）。',
    linear: '',
    custom: '',
  };
  function animLaw() { const el = $('anim-poly-law'); return el ? el.value : 'cubic'; }
  function animPathMode() {
    const el = $('anim-poly-mode');
    return (el && el.value === 'global') ? 'global' : 'spline';
  }
  function refreshAnimPathModeUI() {
    const wrap = $('anim-poly-degree-wrap');
    if (wrap) wrap.classList.toggle('hidden', animPathMode() !== 'global');
  }
  function refreshAnimLawUI() {
    const law = animLaw();
    const info = $('anim-poly-info'), lin = $('anim-poly-params-linear'), cus = $('anim-poly-params-custom');
    const isStd = law === 'const' || law === 'cubic' || law === 'quintic';
    if (info) { info.textContent = ANIM_LAW_INFO[law] || ''; info.classList.toggle('hidden', !isStd); }
    if (lin) lin.classList.toggle('hidden', law !== 'linear');
    if (cus) cus.classList.toggle('hidden', law !== 'custom');
  }
  function activateAnimMode(key) {
    if (key !== 'record') key = 'interp';
    state.anim.animMode = key;
    const tabs = Array.prototype.slice.call(document.querySelectorAll('#anim-mode-tabs .anim-mode-tab'));
    tabs.forEach((t) => {
      const on = t.dataset.animMode === key;
      t.classList.toggle('active', on);
      t.setAttribute('aria-selected', on ? 'true' : 'false');
      t.tabIndex = on ? 0 : -1;
    });
    document.querySelectorAll('#anim-card .anim-pane').forEach((p) => {
      const on = p.dataset.animPane === key;
      p.classList.toggle('hidden', !on);
      if (on) p.removeAttribute('hidden'); else p.setAttribute('hidden', '');
    });
  }
  function animRecState() {
    const a = state.anim;
    if (!a.pathRec) a.pathRec = { active: false, t0: 0, samples: [], _lastUi: 0, fkQueue: [], stopPending: false };
    if (!Array.isArray(a.pathRec.samples)) a.pathRec.samples = [];
    if (!Array.isArray(a.pathRec.fkQueue)) a.pathRec.fkQueue = [];
    return a.pathRec;
  }
  function animPathLengthMm(samples) {
    let L = 0;
    for (let i = 1; i < samples.length; i++) {
      const p0 = samples[i - 1].ee_pos_mm || [0, 0, 0], p1 = samples[i].ee_pos_mm || [0, 0, 0];
      L += Math.hypot(p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]);
    }
    return L;
  }
  function updateAnimRecBadge() {
    const rec = animRecState();
    const badge = $('anim-rec-badge');
    if (!badge) return;
    const n = rec.samples.length;
    badge.textContent = rec.active ? ('● 录制中 · ' + n + ' 点') : (n ? ('已采集 ' + n + ' 点') : '未录制');
    badge.classList.toggle('rec', !!rec.active);
    badge.classList.toggle('has', !rec.active && n > 0);
    badge.classList.toggle('idle', !rec.active && n === 0);
  }
  function updateAnimRecUI() {
    const a = state.anim, rec = animRecState();
    const startBtn = $('btn-anim-rec-start'), stopBtn = $('btn-anim-rec-stop'), clearBtn = $('btn-anim-rec-clear');
    const status = $('anim-rec-status'), gen = $('btn-anim-gen-poly');
    const n = rec.samples.length;
    if (startBtn) {
      startBtn.disabled = !!rec.active;
      startBtn.textContent = rec.active ? '● 录制中…' : (n ? '● 继续录制' : '● 开始录制');
      startBtn.classList.toggle('rec-on', !!rec.active);
    }
    if (stopBtn) stopBtn.disabled = !rec.active;
    if (clearBtn) clearBtn.disabled = !n && !rec.active;
    updateAnimRecBadge();
    if (status) {
      if (rec.active) {
        if (rec.stopPending) {
          const left = (rec.fkQueue ? rec.fkQueue.length : 0) + (state.fkDrag.inflight ? 1 : 0);
          status.innerHTML = `<b class="rec-ink">● 正在收尾</b>：补采排队中的 <b>${left}</b> 个滑块快照后停止录制（已采集 <b>${n}</b> 点）…`;
        } else {
          const dur = (performance.now() - rec.t0) / 1000;
          status.innerHTML = `<b class="rec-ink">● 正在录制</b>：已采集 <b>${n}</b> 个路点 · 采集 ${fmt(dur, 1)} s · 现在拖动「驱动正解 FK」滑块 / IK 滑杆 / 3D 拖拽移动机构；到位后点「■ 停止录制」。`;
        }
        status.classList.remove('muted');
      } else if (n) {
        const dur = rec.samples[n - 1].t || 0;
        status.innerHTML = `已采集 <b>${n}</b> 个路点（采集用时 ${fmt(dur, 1)} s，末端折线长约 ${fmt(animPathLengthMm(rec.samples), 2)} mm）。可点「继续录制」追加路点，或选好多项式阶数与速度时间律后点「生成多项式动画」。`;
        status.classList.remove('muted');
      } else {
        status.innerHTML = '尚未录制：先点「开始录制」，再拖动上方「驱动正解 FK」滑块移动机构（也可用 IK 滑杆或 3D 视口拖拽），系统实时采集路点。录制时长只决定路点先后顺序，<b>最终运动快慢由下方多项式速度时间律决定</b>。';
        status.classList.add('muted');
      }
    }
    if (gen) gen.disabled = !!rec.active || n < 2;
  }
  function pushAnimPathSample(st, opts) {
    const rec = animRecState();
    if (!rec.active || !st || !st.q) return;
    const q = st.q;
    const last = rec.samples[rec.samples.length - 1];
    if (last && last.q && last.q.length === q.length) {
      let dmax = 0;
      for (let i = 0; i < q.length; i++) { const d = Math.abs(q[i] - last.q[i]); if (d > dmax) dmax = d; }
      if (dmax < 1e-6) return; // 位形未变：跳过重复点
    }
    if (rec.samples.length >= ANIM_REC_MAX) {
      stopAnimPathRecording(true);
      showToast(`路点已达上限 ${ANIM_REC_MAX} 个，已自动停止录制`, 'ok');
      return;
    }
    rec.samples.push({
      t: (performance.now() - rec.t0) / 1000,
      q: Array.from(q),
      ee_pos_mm: (st.ee_pos_mm || [0, 0, 0]).slice(0, 3),
    });
    const now = performance.now();
    if (!rec._lastUi || now - rec._lastUi > 100 || (opts && opts.force)) {
      rec._lastUi = now;
      updateAnimRecUI();
    } else {
      // 徽标路点数即时刷新（只改 textContent，开销可忽略）；状态栏整段 innerHTML 仍按 100 ms 节流，
      // 保证任何时刻徽标点数都等于实际采集数（高频滑块响应下不再出现徽标落后 1~2 点）。
      updateAnimRecBadge();
    }
  }
  function startAnimPathRecording() {
    const a = state.anim, rec = animRecState();
    if (!state.ready || !state.env || !state.env.session || state.env.session.stage !== 'ready') {
      showToast('机构尚未就绪', 'err'); return;
    }
    if (a.recording) { showToast('WebM 播放录制进行中，请先停止', 'err'); return; }
    if (rec.active) return;
    stopAnimation(false, true);
    if (state.ikDrag.inflight || state.ikDrag.dirty || state.ikDrag.active) cancelIkDrag();
    if (state.fkDrag.inflight || state.fkDrag.dirty || state.fkDrag.active) cancelFkDrag();
    rec.active = true;
    rec.fkQueue = [];
    rec.stopPending = false;
    // 续录：沿用上次路点的时间基，保证 t 单调递增（采集用时 = 累计采集时长，不会从 0 重算）
    const lastS = rec.samples.length ? rec.samples[rec.samples.length - 1] : null;
    const baseT = (lastS && isFinite(lastS.t) && lastS.t > 0) ? lastS.t * 1000 : 0;
    rec.t0 = performance.now() - baseT;
    rec._lastUi = 0;
    pushAnimPathSample(state.env.session, { force: true });
    updateAnimRecUI();
    updateAnimControls();
    showToast('开始录制路径点：请拖动上方「驱动正解 FK」滑块（或 IK 滑杆 / 3D 拖拽）移动机构', 'ok');
  }
  function stopAnimPathRecording(silent) {
    const rec = animRecState();
    if (!rec.active) return;
    // 若录制中还有 FK 输入快照在排队补采（队列/请求在途），先等它们全部采集完再结束（最多 ~1 s）
    const busy = (rec.fkQueue && rec.fkQueue.length) || state.fkDrag.inflight;
    if (busy) {
      rec.stopPending = true;
      const status = $('anim-rec-status');
      if (status) {
        const left = (rec.fkQueue ? rec.fkQueue.length : 0) + (state.fkDrag.inflight ? 1 : 0);
        status.innerHTML = `<b class="rec-ink">● 正在收尾</b>：补采排队中的 <b>${left}</b> 个滑块快照后停止录制（已采集 <b>${rec.samples.length}</b> 点）…`;
      }
      return;
    }
    finishAnimPathRecording(silent);
  }
  function finishAnimPathRecording(silent) {
    const rec = animRecState();
    if (!rec.active) return;
    rec.active = false;
    rec.stopPending = false;
    if (rec.fkQueue) rec.fkQueue = [];
    updateAnimRecUI();
    updateAnimControls();
    if (!silent) {
      const ok = rec.samples.length >= 2;
      showToast(ok ? `录制停止：已采集 ${rec.samples.length} 个路点` : '录制停止：路点不足 2 个，请重新录制并拖动滑块改变位形', ok ? 'ok' : 'err');
    }
  }
  function clearAnimPathRecording(silent) {
    const rec = animRecState();
    rec.active = false;
    rec.samples = [];
    rec.t0 = 0;
    rec._lastUi = 0;
    rec.fkQueue = [];
    rec.stopPending = false;
    updateAnimRecUI();
    updateAnimControls();
    if (!silent) showToast('已清空录制的路点');
  }
  async function generatePolyAnimation() {
    const a = state.anim, rec = animRecState();
    if (rec.active) { showToast('请先点「■ 停止录制」', 'err'); return; }
    if (rec.samples.length < 2) { showToast('录制路点不足 2 个：请点「开始录制」并拖动滑块采集路径', 'err'); return; }
    const s = sid();
    if (!s) return;
    const speed = parseFloat($('anim-speed').value);
    const fps = Number($('anim-fps').value) || 30;
    const durRaw = parseFloat($('anim-duration').value);
    const duration_s = isFinite(durRaw) && durRaw > 0 ? durRaw : null;
    const law = animLaw();
    const degree = Number($('anim-poly-degree').value) || 5;
    const pathMode = animPathMode();
    if (!isFinite(speed) || speed <= 0) { showToast('平均速度必须 > 0 mm/s', 'err'); return; }
    const law_params = {};
    if (law === 'linear') {
      const v0 = parseFloat($('anim-poly-v0').value), v1 = parseFloat($('anim-poly-v1').value);
      if (!isFinite(v0) || !isFinite(v1) || v0 < 0 || v1 < 0 || v0 + v1 <= 0) {
        showToast('线性速度多项式：起速 v₀、末速 v₁ 须 ≥ 0 且不同时为 0', 'err'); return;
      }
      law_params.v0_mm_s = v0; law_params.v1_mm_s = v1;
    } else if (law === 'custom') {
      const coeffs = ['anim-poly-c0', 'anim-poly-c1', 'anim-poly-c2', 'anim-poly-c3'].map((id) => {
        const v = parseFloat($(id).value); return isFinite(v) ? v : 0;
      });
      const integral = coeffs[0] + coeffs[1] / 2 + coeffs[2] / 3 + coeffs[3] / 4;
      if (!(integral > 1e-9)) { showToast('自定义速度多项式 ∫₀¹v dτ 必须 > 0（检查 c₀..c₃）', 'err'); return; }
      law_params.coeffs = coeffs;
    }
    stopAnimation(false, true);
    a.loop = !!$('chk-anim-loop').checked;
    const btn = $('btn-anim-gen-poly');
    setBtnLoading(btn, true);
    clearTimeout(state.analysisTimer);
    state.analysisTimer = null;
    renderAnimationResult('正在把录制路点拟合为多项式路径并逐帧闭环正解（方式 B）…', false);
    try {
      const res = await apiPost('/api/animation', {
        session_id: s, kind: 'recorded',
        waypoints: rec.samples.map((x) => ({ q: x.q })),
        fps, poly_degree: degree, path_mode: pathMode, max_frames: 720,
        speed_law: law, law_params,
        speed_mm_s: speed, duration_s,
      });
      if (sid() !== s) return;
      if (res.ok) {
        const plan = res.plan;
        a.plan = plan;
        a.animCache = buildAnimationCache(plan);
        a.frameIdx = 0; a.framePos = 0; a.lastUiFrame = -1; a.lastUiAt = 0;
        const prog = $('anim-progress');
        prog.max = Math.max(0, plan.frame_count - 1); prog.value = 0;
        const sl = plan.speed_law || {};
        const vr = sl.v_ratio || {};
        const fr = plan.fit_residual || {};
        const isSpline = plan.path_mode !== 'global';
        const modeTxt = isSpline
          ? `分段三次多项式（PCHIP 保形样条 · <b>${plan.poly_segments || Math.max(1, (plan.waypoint_count || 1) - 1)}</b> 段逐点通过全部路点）`
          : `全局 <b>${plan.poly_degree}</b> 阶多项式`;
        const perDrv = isSpline ? '' : (fr.per_driver || []).map((d) => {
          const polyTxt = Array.isArray(d.coeffs)
            ? `（P(u)=${d.coeffs.map((c, i) => `${fmtTrim(c, 3)}${i === 0 ? '' : (i === 1 ? '·u' : '·u^' + i)}`).join(' + ')}）`
            : '';
          return `${esc(d.name || d.joint_id)} 最大残差 ${fmt(d.max_err, 3)} ${esc(d.unit || '')}${polyTxt}`;
        }).join('；');
        const fitTxt = isSpline
          ? '路径拟合残差：分段三次多项式逐点插值，录制路点处残差 0'
          : `路径拟合残差（录制路点处最大偏差）：${perDrv || '—'}`;
        const warnHtml = (plan.warnings || []).length ? `<ul class="diag-issues">${plan.warnings.map((w) => `<li>${esc(w)}</li>`).join('')}</ul>` : '';
        renderAnimationResult(
          `<div><b>已生成多项式动画</b>（方式 B · 录制路径）：路点 <b>${plan.waypoint_count}</b> 个（原始 ${plan.recorded_count}）· 路径 <b>${modeTxt}</b> · 时长 <b>${fmt(plan.duration_s, 3)} s</b> · 帧数 <b>${plan.frame_count}</b>（${fmt(plan.fps, 0)} fps）· 末端路径 <b>${fmt(plan.path_length_mm, 3)} mm</b> · 实际平均速度 <b>${fmt(plan.avg_speed_mm_s, 2)} mm/s</b></div>` +
          `<div class="muted tiny">速度时间律：<b>${esc(sl.label || sl.type || '—')}</b> · ${esc(sl.formula || '')} · 速度倍率（相对 v̄）：起 ${fmt(vr.start, 3)} / 峰 ${fmt(vr.peak, 3)} / 末 ${fmt(vr.end, 3)} · 路径参数：${plan.param_source === 'driver_chord' ? '驱动空间归一化弧长（纯转动）' : '末端参考点弧长'}</div>` +
          `<div class="muted tiny">录制折线 <b>${fmt(plan.recorded_polyline_mm || 0, 2)} mm</b> → 生成轨迹末端路径 <b>${fmt(plan.path_length_mm, 2)} mm</b>；${fitTxt}；全轨迹最大闭环误差 ${fmt(plan.max_closure_pos_mm || 0, 5)} mm / ${fmt(plan.max_closure_rot_deg || 0, 5)}°</div>` + warnHtml,
          false
        );
        applyAnimFrame(0, true);
        updateAnimControls();
        showToast(`多项式动画已生成：${plan.frame_count} 帧 / ${fmt(plan.duration_s, 2)} s，点击 ▶ 播放`, 'ok');
      } else {
        renderAnimationResult(`<span class="err">生成失败：${esc(res.message || '未知错误')}</span>`, true);
        showToast(res.message || '生成多项式动画失败', 'err');
      }
    } catch (e) {
      if (sid() === s) renderAnimationResult(`<span class="err">请求失败：${esc(e.message || e)}</span>`, true);
      showToast('生成多项式动画失败：' + (e.message || e), 'err');
    } finally {
      setBtnLoading(btn, false);
      updateAnimControls();
    }
  }

  async function generateAnimation() {
    const a = state.anim;
    if (!a.start) { showToast('请先捕获起点位姿（起点←当前位姿）', 'err'); return; }
    if (!a.end) { showToast('请先捕获终点位姿（终点←当前位姿）', 'err'); return; }
    if (JSON.stringify(a.start.q) === JSON.stringify(a.end.q)) {
      showToast('起点与终点位形相同，请先用 IK/FK 移动机构后重新捕获终点', 'err');
      return;
    }
    const s = sid();
    if (!s) return;
    const speed = parseFloat($('anim-speed').value);
    const fps = Number($('anim-fps').value) || 30;
    const mode = $('anim-mode').value || 'joint';
    const durRaw = parseFloat($('anim-duration').value);
    const duration_s = isFinite(durRaw) && durRaw > 0 ? durRaw : null;
    if (!isFinite(speed) || speed <= 0) { showToast('平均速度必须 > 0 mm/s', 'err'); return; }
    stopAnimation(false, true);
    a.loop = !!$('chk-anim-loop').checked;
    const btn = $('btn-anim-generate');
    setBtnLoading(btn, true);
    clearTimeout(state.analysisTimer);
    state.analysisTimer = null;
    renderAnimationResult('正在对起点→终点逐帧闭环插补…', false);
    try {
      const res = await apiPost('/api/animation', {
        session_id: s, q_start: a.start.q, q_target: a.end.q,
        speed_mm_s: speed, fps, mode, duration_s,
      });
      if (sid() !== s) return;
      if (res.ok) {
        const plan = res.plan;
        a.plan = plan;
        a.animCache = buildAnimationCache(plan);
        a.frameIdx = 0; a.framePos = 0; a.lastUiFrame = -1; a.lastUiAt = 0;
        const prog = $('anim-progress');
        prog.max = Math.max(0, plan.frame_count - 1); prog.value = 0;
        const warnHtml = (plan.warnings || []).length ? `<ul class="diag-issues">${plan.warnings.map((w) => `<li>${esc(w)}</li>`).join('')}</ul>` : '';
        renderAnimationResult(
          `<div><b>已生成动画</b>：时长 <b>${fmt(plan.duration_s, 3)} s</b> · 帧数 <b>${plan.frame_count}</b> · ${fmt(plan.fps, 0)} fps · 末端路径 <b>${fmt(plan.path_length_mm, 3)} mm</b> · 实际平均速度 <b>${fmt(plan.avg_speed_mm_s, 2)} mm/s</b></div>` +
          `<div class="muted tiny">驱动平均速度：${(plan.driver_speed || []).map((d) => `${esc(d.name || d.joint_id)} 总变化 ${fmt(d.delta, 3)} · 平均 ${fmt(d.avg_speed, 3)} ${esc(d.unit_per_s || '')}`).join(' · ') || '—'} · 最大闭环误差 ${fmt(plan.max_closure_pos_mm || 0, 5)} mm / ${fmt(plan.max_closure_rot_deg || 0, 5)}°</div>` + warnHtml,
          false
        );
        applyAnimFrame(0, true);
        updateAnimControls();
        showToast(`动画已生成：${plan.frame_count} 帧 / ${fmt(plan.duration_s, 2)} s，点击 ▶ 播放`, 'ok');
      } else {
        renderAnimationResult(`<span class="err">生成失败：${esc(res.message || '未知错误')}</span>`, true);
        showToast(res.message || '生成动画失败', 'err');
      }
    } catch (e) {
      if (sid() === s) renderAnimationResult(`<span class="err">请求失败：${esc(e.message || e)}</span>`, true);
      showToast('生成动画失败：' + (e.message || e), 'err');
    } finally {
      setBtnLoading(btn, false);
      updateAnimControls();
    }
  }

  function applyAnimFrame(fRaw, silent) {
    const a = state.anim;
    const plan = a.plan;
    if (!plan || !plan.frames || !plan.frames.length) return;
    if (!a.animCache) a.animCache = buildAnimationCache(plan);
    const f = Math.max(0, Math.min(plan.frame_count - 1, Number(fRaw) || 0));
    applyAnimSample(f);
    updateAnimProgressUI(f, true);
    if (!silent) updateAnimControls();
  }

  function playAnimation() {
    const a = state.anim;
    const plan = a.plan;
    if (!plan || !plan.frames || !plan.frames.length) return;
    if (a.playing) { pauseAnimation(); return; }
    if (!a.animCache) a.animCache = buildAnimationCache(plan);
    a.loop = !!$('chk-anim-loop').checked;
    let startPos = Number.isFinite(a.framePos) ? a.framePos : a.frameIdx;
    if (startPos >= plan.frame_count - 1 - 1e-9) startPos = 0;
    applyAnimSample(startPos);
    updateAnimProgressUI(startPos, true);
    a.playing = true;
    enterAutoPresentation();
    const denom = Math.max(1, plan.frame_count - 1);
    a.playStartPerf = performance.now() - (startPos / denom) * plan.duration_s * 1000;
    updateAnimControls();
    const tick = () => {
      if (!a.playing) return;
      const p = a.plan;
      const cache = a.animCache;
      if (!p || !cache) { a.playing = false; exitAutoPresentation(); updateAnimControls(); return; }
      let elapsed = (performance.now() - a.playStartPerf) / 1000;
      const dur = Math.max(1e-6, p.duration_s);
      if (elapsed >= dur) {
        if (a.loop && !a.recording) {
          a.playStartPerf = performance.now();
          elapsed = 0;
        } else {
          applyAnimSample(cache.n - 1);
          updateAnimProgressUI(cache.n - 1, true);
          a.playing = false; a.raf = 0;
          updateAnimControls();
          if (a.recording) setTimeout(() => { if (a.recording) stopRecorderIfAny(); }, 220);
          else exitAutoPresentation();
          return;
        }
      }
      const u = Math.max(0, Math.min(1, elapsed / dur));
      // 关键：按连续帧位置在相邻两帧间插值，60 Hz 显示刷新下仍是连续运动（不再 30 fps 跳帧）
      applyAnimSample(u * (cache.n - 1));
      updateAnimProgressUI(a.framePos, false);
      a.raf = requestAnimationFrame(tick);
    };
    a.raf = requestAnimationFrame(tick);
  }

  function recordAnimation() {
    const a = state.anim;
    if (!a.plan || a.recording) return;
    const canvas = viewer.renderer && viewer.renderer.domElement;
    if (!canvas || typeof canvas.captureStream !== 'function' || typeof MediaRecorder === 'undefined') {
      showToast('当前浏览器不支持 Canvas/WebM 录制，可改用「导出轨迹 JSON」', 'err');
      return;
    }
    stopAnimation(false, true);
    applyAnimFrame(0, true);
    let mime = '';
    for (const m of ['video/webm;codecs=vp9', 'video/webm;codecs=vp8', 'video/webm']) {
      if (typeof MediaRecorder.isTypeSupported === 'function' && MediaRecorder.isTypeSupported(m)) { mime = m; break; }
    }
    let rec;
    try {
      const fps = Number($('anim-fps').value) || 30;
      const stream = canvas.captureStream(fps);
      rec = mime ? new MediaRecorder(stream, { mimeType: mime, videoBitsPerSecond: 8000000 }) : new MediaRecorder(stream);
    } catch (e) {
      showToast('录制初始化失败：' + (e.message || e), 'err');
      return;
    }
    a.recording = true;
    a.recorder = rec;
    a.recordChunks = [];
    rec.ondataavailable = (ev) => { if (ev.data && ev.data.size > 0) a.recordChunks.push(ev.data); };
    rec.onstop = () => {
      const chunks = a.recordChunks || [];
      const usedMime = rec.mimeType || 'video/webm';
      a.recording = false; a.recorder = null; a.recordChunks = [];
      exitAutoPresentation();
      updateAnimControls();
      if (!chunks.length) { showToast('WebM 录制结果为空，请重试', 'err'); return; }
      const blob = new Blob(chunks, { type: usedMime });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      const bname = ((state.env && state.env.session && state.env.session.name) || 'mechanism').replace(/[^\w\u4e00-\u9fff-]+/g, '_');
      link.href = url; link.download = `${bname}_animation.webm`;
      document.body.appendChild(link); link.click(); link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 6000);
      showToast('WebM 动画已生成并开始下载', 'ok');
    };
    rec.start();
    updateAnimControls();
    playAnimation();
  }

  function exportAnimationJSON() {
    const a = state.anim;
    if (!a.plan) return;
    const meta = {
      mechanism: (state.env && state.env.session && state.env.session.name) || '',
      start: a.start, target: a.end, plan: a.plan,
    };
    if (a.plan && a.plan.mode === 'poly' && a.pathRec && a.pathRec.samples && a.pathRec.samples.length) {
      meta.recorded_waypoints = a.pathRec.samples.map((x) => ({ t: x.t, q: x.q }));
    }
    const blob = new Blob([JSON.stringify(meta, null, 1)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    const bname = (meta.mechanism || 'mechanism').replace(/[^\w\u4e00-\u9fff-]+/g, '_');
    link.href = url; link.download = `${bname}_trajectory.json`;
    document.body.appendChild(link); link.click(); link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 4000);
    showToast('轨迹 JSON 已导出', 'ok');
  }

  // ==================== 质量参数与 USD 物理 ====================
  const MASS_SOURCE_LABEL = {
    cad_brep: 'CAD B-rep 精确积分', mesh_polyhedron: '封闭网格积分', usd_mass_api: 'USD MassAPI',
    urdf_inertial: 'URDF inertial', bbox_estimate: '包围盒估算', user_override_mass: '用户质量覆盖', placeholder_no_mesh: '占位几何',
  };
  const PHYS_SOURCE_LABEL = {
    cad_brep: 'CAD B-rep 精确积分', mesh_polyhedron: '封闭网格积分', usd_mass_api: 'USD MassAPI',
    urdf_inertial: 'URDF inertial', bbox_estimate: '包围盒估算', user_override_mass: '用户质量覆盖', placeholder_no_mesh: '占位几何',
  };

  // 材料下拉：STEP 导入参数（默认）+ 常见工程材料（分组）+ 自定义
  function materialSelectHtml(cur, baseline, selAttr) {
    const eps = 0.5;
    const curMat = String((cur && cur.material) || 'aluminum').toLowerCase();
    const curRho = Number(cur && cur.density) || 0;
    const baseMat = String((baseline && baseline.material) || curMat).toLowerCase();
    const baseRho = Number(baseline && baseline.density_kg_m3) || curRho;
    let mode = 'custom';
    if (curMat === baseMat && Math.abs(curRho - baseRho) < eps) mode = 'step';
    else if (MATERIAL_DENSITY[curMat] !== undefined && Math.abs(curRho - MATERIAL_DENSITY[curMat]) < eps) mode = 'preset';
    const selectedKey = mode === 'step' ? '__step__' : (mode === 'preset' ? curMat : '__custom__');
    const baseCn = (baseline && baseline.material_cn) || MATERIAL_CN[baseMat] || baseMat;
    const curCn = MATERIAL_CN[curMat] || curMat;
    const stepLabel = `STEP 导入参数（${baseCn} · ${fmt(baseRho, 0)} kg/m³）`;
    const customLabel = `自定义（${curCn} · ${fmt(curRho, 0)} kg/m³）`;
    let opts = `<option value="__step__"${selectedKey === '__step__' ? ' selected' : ''}>${esc(stepLabel)}</option>`;
    MATERIAL_GROUPS.forEach(([g, items]) => {
      opts += `<optgroup label="${esc(g)}">`;
      items.forEach(([k, lb, d]) => {
        opts += `<option value="${esc(k)}"${selectedKey === k ? ' selected' : ''}>${esc(lb)} (${d})</option>`;
      });
      opts += '</optgroup>';
    });
    opts += `<option value="__custom__"${selectedKey === '__custom__' ? ' selected' : ''}>${esc(customLabel)}</option>`;
    return `<select ${selAttr || ''} data-mat-mode="${mode}" data-mat-key="${esc(curMat)}" data-base-mat="${esc(baseMat)}" data-base-rho="${baseRho}">${opts}</select>`;
  }

  // 材料下拉切换：STEP 参数 / 常见材料 / 自定义
  function onMaterialSelectChange(sel) {
    const v = sel.value;
    const row = sel.closest('.phys-row') || sel.closest('.ux-row');
    if (!row) return;
    const din = row.querySelector('[data-phys-field="density"], [data-ux-field="density"]');
    const min = row.querySelector('[data-phys-field="mass"], [data-ux-field="mass"]');
    const customOpt = sel.querySelector('option[value="__custom__"]');
    if (v === '__step__') {
      sel.dataset.matMode = 'step';
      sel.dataset.matKey = sel.dataset.baseMat;
      if (din) din.value = fmtTrim(Number(sel.dataset.baseRho) || 0, 2);
      if (min) min.value = '';
      if (customOpt) customOpt.textContent = `自定义（${MATERIAL_CN[sel.dataset.baseMat] || sel.dataset.baseMat} · ${fmt(Number(sel.dataset.baseRho) || 0, 0)} kg/m³）`;
    } else if (v === '__custom__') {
      sel.dataset.matMode = 'custom';
      const rho = din ? (parseFloat(din.value) || 0) : 0;
      if (customOpt) customOpt.textContent = `自定义（${MATERIAL_CN[sel.dataset.matKey] || sel.dataset.matKey} · ${fmt(rho, 0)} kg/m³）`;
    } else {
      sel.dataset.matMode = 'preset';
      sel.dataset.matKey = v;
      const rho = MATERIAL_DENSITY[v];
      if (din && rho) din.value = rho;
      if (min) min.value = '';
      const cn = MATERIAL_CN[v] || v;
      if (customOpt) customOpt.textContent = `自定义（${cn} · ${fmt(rho || 0, 0)} kg/m³）`;
    }
  }

  // 手动改密度 / 质量 → 下拉自动切到「自定义（保留材料名）」
  function onRowManualEdit(sel, rho) {
    if (!sel) return;
    const customOpt = sel.querySelector('option[value="__custom__"]');
    const matKey = sel.dataset.matKey || sel.dataset.baseMat;
    sel.value = '__custom__';
    sel.dataset.matMode = 'custom';
    if (customOpt) customOpt.textContent = `自定义（${MATERIAL_CN[matKey] || matKey} · ${fmt(Number(rho) || 0, 0)} kg/m³）`;
  }

  function refreshPhysicsSummaryText(phys) {
    const sum = $('physics-summary');
    if (!sum || !phys) return;
    const rows = phys.bodies || [];
    const ue = phys.usd_export || {};
    const srcLabel = ue.reuse === false ? '自定义 USD 导出参数' : '复用本卡力学参数';
    sum.innerHTML = `刚体 <b>${rows.length}</b> 个 · 总质量 <b>${fmt(phys.total_mass_kg, 4)} kg</b> · 当前 USD 导出来源：<b>${esc(srcLabel)}</b> · 写入 USD 的物理内容：逐刚体 MassAPI（质量 / 质心 / 主惯量）+ CollisionAPI + 全局 PhysicsMaterial（摩擦 / 恢复系数）+ PhysicsScene 重力 + 驱动件 DriveAPI + <code>parIK:rl:*</code>`;
  }

  function updateUsdReuseUI(phys) {
    const btn = $('btn-usd-reuse');
    if (!btn) return;
    const ue = (phys && phys.usd_export) || {};
    const reuse = ue.reuse !== false;
    btn.setAttribute('aria-checked', reuse ? 'true' : 'false');
    btn.classList.toggle('on', reuse);
    btn.classList.toggle('off', !reuse);
    const st = $('usd-reuse-state');
    if (st) st.textContent = reuse ? '复用中' : '已关闭';
    const desc = $('usd-reuse-desc');
    if (desc) desc.textContent = reuse
      ? '开：下方「导出 USD」直接使用本卡「应用质量 / 物理参数」后的材料、密度、质量覆盖与全局物理配置。'
      : '关：下方「导出 USD」改用「导出」卡里的自定义 USD 参数，本卡与逆动力学质量属性保持不变。';
  }

  function renderPhysicsUI(st) {
    const phys = st && st.physics;
    if (!phys) return;
    const sig = JSON.stringify(phys);
    if (sig === state.physSig) return;
    state.physSig = sig;
    const rows = phys.bodies || [];
    state.physRows = rows;
    refreshPhysicsSummaryText(phys);
    const box = $('physics-bodies');
    if (box) {
      let html = '';
      rows.forEach((b, i) => {
        const base = b.baseline || { material: b.material, density_kg_m3: b.density_kg_m3, material_cn: b.material_cn };
        const matSel = materialSelectHtml({ material: b.material, density: b.density_kg_m3 }, base, 'data-phys-field="material"');
        const tags = (b.is_base ? '<span class="badge">静平台</span> ' : '') + (b.is_ee ? '<span class="badge accent">动平台</span> ' : '');
        const src = MASS_SOURCE_LABEL[b.mass_source] || b.mass_source || '—';
        const ip = b.inertia_principal_kg_m2 || [];
        const comMm = b.com_mm || [];
        // 主惯量量级常在 1e-4 ~ 1e-7 kg·m²（CAD 精确积分真值），用科学计数法避免被定点格式吞成 0.000
        const ipTxt = ip.length ? `[${ip.map((x) => fmtSci(x, 3)).join(', ')}] kg·m²` : '—';
        const comTxt = comMm.length ? ` · 质心 [${comMm.map((x) => fmt(x, 2)).join(', ')}] mm` : '';
        const baseTxt = `导入参数：${esc((b.baseline && b.baseline.material_cn) || b.material_cn || '—')} ρ=${fmt((b.baseline && b.baseline.density_kg_m3) || b.density_kg_m3, 0)} kg/m³ · ${fmt((b.baseline && b.baseline.mass_kg) || b.mass_kg, 5)} kg`;
        html += `<div class="phys-row" data-phys-row="${i}">
          <div class="phys-head"><span class="phys-name">${tags}${esc(b.name)}</span><span class="phys-mass">${fmt(b.mass_kg, 5)} kg</span></div>
          <div class="muted tiny">体积 ${fmt(b.volume_cm3, 3)} cm³ · 来源 ${esc(src)} · ${esc(b.material_cn || b.material || '—')} ρ=${fmt(b.density_kg_m3, 0)} kg/m³${comTxt}</div>
          <div class="muted tiny phys-inertia" title="体坐标系下关于质心的主惯量（升序），由导入的 STEP/网格质量属性精确积分得到">主惯量 ${ipTxt} · ${baseTxt}</div>
          <div class="line c3 phys-line">
            <label>材料（STEP 导入参数 / 常见材料 / 自定义）${matSel}</label>
            <label>密度 (kg/m³)<input type="number" step="10" min="1" data-phys-field="density" value="${fmtTrim(b.density_kg_m3, 2)}"></label>
            <label>质量覆盖 (kg，可选)<input type="number" step="0.001" min="0.00001" data-phys-field="mass" placeholder="自动 ${fmt(b.mass_kg, 5)}"></label>
          </div>
        </div>`;
      });
      box.innerHTML = html || '<div class="muted">无刚体</div>';
    }
    const cfg = phys.config || {};
    const setVal = (id, v) => { const el = $(id); if (el) el.value = v; };
    setVal('phys-static-friction', cfg.static_friction ?? 0.6);
    setVal('phys-dynamic-friction', cfg.dynamic_friction ?? 0.45);
    setVal('phys-restitution', cfg.restitution ?? 0.02);
    setVal('phys-rev-stiffness', cfg.revolute_stiffness ?? 20);
    setVal('phys-rev-damping', cfg.revolute_damping ?? 2);
    setVal('phys-rev-force', cfg.revolute_max_force ?? 100);
    setVal('phys-pris-stiffness', cfg.prismatic_stiffness ?? 2000);
    setVal('phys-pris-damping', cfg.prismatic_damping ?? 100);
    setVal('phys-pris-force', cfg.prismatic_max_force ?? 500);
    const g = cfg.gravity || [0, 0, -9.81];
    setVal('phys-gx', g[0]); setVal('phys-gy', g[1]); setVal('phys-gz', g[2]);
    if ($('phys-collision')) $('phys-collision').value = cfg.collision_approximation || 'convexHull';
    setVal('phys-rl-fps', cfg.rl_fps ?? 60);
    if ($('phys-self-collision')) $('phys-self-collision').checked = !!cfg.self_collision;
    if ($('physics-result')) {
      const ue = phys.usd_export || {};
      const reuse = ue.reuse !== false;
      $('physics-result').innerHTML = `物理参数已同步：静/动摩擦 <b>${fmt(cfg.static_friction ?? 0.6, 3)}/${fmt(cfg.dynamic_friction ?? 0.45, 3)}</b>，恢复系数 <b>${fmt(cfg.restitution ?? 0.02, 3)}</b>，重力 <b>[${g.map((x) => fmt(x, 2)).join(', ')}] m/s²</b>，RL <b>${fmt(cfg.rl_fps ?? 60, 0)} Hz</b>。修改后点「应用质量 / 物理参数」写入模型（逆动力学质量属性随之更新）；` +
        (reuse
          ? '当前<b>复用本卡参数到 USD 导出</b> —— 导出时写入以上值；关闭上方开关可在「导出」卡单独自定义 USD 参数。'
          : '当前<b>已关闭复用</b> —— USD 导出使用「导出」卡中的自定义参数，本卡改动只影响逆动力学。');
    }
    updateUsdReuseUI(phys);
    renderUsdExportUI(phys);
  }

  async function applyPhysics() {
    const s = sid();
    if (!sid() || !state.ready || !state.env || !state.env.session || !state.env.session.physics) {
      showToast('机构尚未就绪', 'err'); return;
    }
    const rows = state.physRows || [];
    const bodies = [];
    for (let i = 0; i < rows.length; i++) {
      const row = document.querySelector(`[data-phys-row="${i}"]`);
      if (!row) continue;
      const b = rows[i];
      const sel = row.querySelector('[data-phys-field="material"]');
      const mode = sel ? (sel.dataset.matMode || 'preset') : 'preset';
      const item = { id: b.id };
      const mv = row.querySelector('[data-phys-field="mass"]').value.trim();
      if (mode === 'step' && mv === '') {
        // 选择「STEP 导入参数」：由后端整项恢复导入时的材料 / 密度 / 质量 / 惯量
        item.use_import_baseline = true;
      } else {
        const mat = sel ? (mode === 'custom' ? (sel.dataset.matKey || b.material) : sel.value) : b.material;
        const rho = parseFloat(row.querySelector('[data-phys-field="density"]').value);
        item.material = mat;
        item.density_kg_m3 = (isFinite(rho) && rho > 0) ? rho : (MATERIAL_DENSITY[mat] || 2700);
        if (mv !== '') {
          const m = parseFloat(mv);
          if (isFinite(m) && m > 0) item.mass_kg = m;
        }
      }
      bodies.push(item);
    }
    const num = (id, fb) => { const v = parseFloat($(id).value); return isFinite(v) ? v : fb; };
    const config = {
      static_friction: Math.max(0, num('phys-static-friction', 0.6)),
      dynamic_friction: Math.max(0, num('phys-dynamic-friction', 0.45)),
      restitution: Math.max(0, Math.min(1, num('phys-restitution', 0.02))),
      revolute_stiffness: Math.max(0, num('phys-rev-stiffness', 20)),
      revolute_damping: Math.max(0, num('phys-rev-damping', 2)),
      revolute_max_force: Math.max(0, num('phys-rev-force', 100)),
      prismatic_stiffness: Math.max(0, num('phys-pris-stiffness', 2000)),
      prismatic_damping: Math.max(0, num('phys-pris-damping', 100)),
      prismatic_max_force: Math.max(0, num('phys-pris-force', 500)),
      gravity: [num('phys-gx', 0), num('phys-gy', 0), num('phys-gz', -9.81)],
      collision_approximation: $('phys-collision').value || 'convexHull',
      rl_fps: Math.max(1, num('phys-rl-fps', 60)),
      self_collision: !!$('phys-self-collision').checked,
    };
    const btn = $('btn-physics-apply');
    setBtnLoading(btn, true);
    try {
      const res = await apiPost('/api/physics', { session_id: s, bodies, config });
      if (sid() !== s) return;
      if (res.ok) {
        state.env.session.physics = res.physics;
        state.physSig = '';
        renderPhysicsUI(state.env.session);
        renderCollisionUI(state.env.session);
        const ph2 = state.env.session.physics || {};
        const ue2 = ph2.usd_export || {};
        showToast(ue2.reuse === false
          ? '质量 / 物理参数已更新（影响逆动力学；USD 导出当前使用「导出」卡自定义参数）'
          : '质量 / 物理参数已更新（逆动力学与 USD 导出生效）', 'ok');
      } else {
        showToast(res.message || '更新失败', 'err');
      }
    } catch (e) {
      showToast('更新失败：' + (e.message || e), 'err');
    } finally {
      setBtnLoading(btn, false);
    }
  }

  // ---------- USD 导出卡：参数来源提示 + 可展开的自定义 USD 导出物理参数面板 ----------
  function renderUsdCustomPanelHtml(phys, reuse) {
    const ue = phys.usd_export || {};
    const custom = ue.custom || {};
    const cbodies = custom.bodies || [];
    const c = custom.config || {};
    let rowsHtml = '';
    cbodies.forEach((b, i) => {
      const tags = (b.is_base ? '<span class="badge">静平台</span> ' : '') + (b.is_ee ? '<span class="badge accent">动平台</span> ' : '');
      const base = b.baseline || { material: b.material, density_kg_m3: b.density_kg_m3, material_cn: b.material_cn };
      const din = (b.density_input_kg_m3 !== undefined && b.density_input_kg_m3 !== null) ? b.density_input_kg_m3 : b.density_kg_m3;
      const matSel = materialSelectHtml({ material: b.material, density: din }, base, 'data-ux-field="material"');
      rowsHtml += `<div class="phys-row ux-row" data-ux-row="${i}">
        <div class="phys-head"><span class="phys-name">${tags}${esc(b.name)}</span><span class="phys-mass">${fmt(b.mass_kg, 5)} kg</span></div>
        <div class="muted tiny">体积 ${fmt(b.volume_cm3, 3)} cm³ · 自定义导出值 · ${esc(b.material_cn || b.material || '—')} ρ=${fmt(b.density_kg_m3, 0)} kg/m³${b.mass_override_kg != null ? ` · 质量覆盖 ${fmt(b.mass_override_kg, 5)} kg` : ''}</div>
        <div class="line c3 phys-line">
          <label>材料（STEP 导入参数 / 常见材料 / 自定义）${matSel}</label>
          <label>密度 (kg/m³)<input type="number" step="10" min="1" data-ux-field="density" value="${fmtTrim(din, 2)}"></label>
          <label>质量覆盖 (kg，可选)<input type="number" step="0.001" min="0.00001" data-ux-field="mass" placeholder="自动 ${fmt(b.mass_kg, 5)}" value="${b.mass_override_kg != null ? fmtTrim(b.mass_override_kg, 5) : ''}"></label>
        </div>
      </div>`;
    });
    const g = c.gravity || [0, 0, -9.81];
    const globals = `<details class="phys-advanced ux-adv">
      <summary>全局物理 / 驱动参数（USD 导出版 · 摩擦 ${fmt(c.static_friction ?? 0.6, 2)}/${fmt(c.dynamic_friction ?? 0.45, 2)} · 恢复 ${fmt(c.restitution ?? 0.02, 3)} · 重力 [${g.map((x) => fmt(x, 2)).join(', ')}] · 碰撞 ${esc(c.collision_approximation || 'convexHull')}）</summary>
      <div class="grid3">
        <label>静摩擦系数<input id="ux-static-friction" type="number" step="0.05" min="0" value="${fmtTrim(c.static_friction ?? 0.6, 4)}"></label>
        <label>动摩擦系数<input id="ux-dynamic-friction" type="number" step="0.05" min="0" value="${fmtTrim(c.dynamic_friction ?? 0.45, 4)}"></label>
        <label>恢复系数<input id="ux-restitution" type="number" step="0.01" min="0" max="1" value="${fmtTrim(c.restitution ?? 0.02, 4)}"></label>
        <label>转动驱动刚度 N·m/rad<input id="ux-rev-stiffness" type="number" step="1" min="0" value="${fmtTrim(c.revolute_stiffness ?? 20, 4)}"></label>
        <label>转动驱动阻尼<input id="ux-rev-damping" type="number" step="0.1" min="0" value="${fmtTrim(c.revolute_damping ?? 2, 4)}"></label>
        <label>转动最大力矩 N·m<input id="ux-rev-force" type="number" step="1" min="0" value="${fmtTrim(c.revolute_max_force ?? 100, 4)}"></label>
        <label>移动驱动刚度 N/m<input id="ux-pris-stiffness" type="number" step="10" min="0" value="${fmtTrim(c.prismatic_stiffness ?? 2000, 4)}"></label>
        <label>移动驱动阻尼<input id="ux-pris-damping" type="number" step="1" min="0" value="${fmtTrim(c.prismatic_damping ?? 100, 4)}"></label>
        <label>移动最大推力 N<input id="ux-pris-force" type="number" step="10" min="0" value="${fmtTrim(c.prismatic_max_force ?? 500, 4)}"></label>
        <label>重力 x (m/s²)<input id="ux-gx" type="number" step="0.1" value="${fmtTrim(g[0], 4)}"></label>
        <label>重力 y (m/s²)<input id="ux-gy" type="number" step="0.1" value="${fmtTrim(g[1], 4)}"></label>
        <label>重力 z (m/s²)<input id="ux-gz" type="number" step="0.1" value="${fmtTrim(g[2], 4)}"></label>
        <label>碰撞近似<select id="ux-collision">${['convexHull', 'convexDecomposition', 'boundingCube', 'mesh'].map((v) => `<option value="${v}"${(c.collision_approximation || 'convexHull') === v ? ' selected' : ''}>${v}</option>`).join('')}</select></label>
        <label>RL 控制频率 Hz<input id="ux-rl-fps" type="number" step="10" min="1" value="${fmtTrim(c.rl_fps ?? 60, 4)}"></label>
        <label class="check-inline ux-check"><input id="ux-self-collision" type="checkbox"${c.self_collision ? ' checked' : ''}> 允许自碰撞</label>
      </div>
    </details>`;
    const note = reuse
      ? '上方「复用到下方「导出 USD」」开关处于<b>开启</b>状态：可先在这里修改并保存，关闭开关后立即用于 USD 导出；开启期间导出仍使用上方物理卡参数。'
      : '当前<b>已关闭复用</b>：下方「保存当前 USD」将写入以上自定义参数（逐刚体 MassAPI / 碰撞、全局 PhysicsMaterial、PhysicsScene、DriveAPI），不改变物理卡与逆动力学质量属性。';
    return `<div class="ux-head">USD 导出专用参数（独立于上方「质量参数与 USD 物理」）</div>
      <div class="hint tiny ux-note">${note}</div>
      <div class="ux-bodies">${rowsHtml || '<div class="muted">无刚体</div>'}</div>
      ${globals}
      <div class="btn-row wrap ux-actions">
        <button id="btn-usd-custom-apply" class="btn primary small" type="button">保存 USD 自定义参数</button>
        <button id="btn-usd-custom-copy" class="btn small" type="button" title="用当前物理卡已应用的力学参数覆盖下面的自定义集合">从上方力学参数复制</button>
      </div>`;
  }

  function renderUsdExportUI(phys) {
    if (!phys) return;
    const ue = phys.usd_export || {};
    const reuse = ue.reuse !== false;
    const custom = ue.custom || {};
    const cbodies = custom.bodies || [];
    const ccfg = custom.config || {};
    const bar = $('usd-src-bar');
    if (bar) {
      if (reuse) {
        bar.className = 'usd-src-bar is-reuse';
        bar.innerHTML = `<span class="usb-tag">当前来源 · 复用上方力学参数</span><span class="usb-txt">USD 导出使用物理卡「应用质量 / 物理参数」后的值：总质量 <b>${fmt(phys.total_mass_kg, 4)} kg</b>，静/动摩擦 <b>${fmt((phys.config || {}).static_friction ?? 0.6, 3)}/${fmt((phys.config || {}).dynamic_friction ?? 0.45, 3)}</b>，恢复系数 <b>${fmt((phys.config || {}).restitution ?? 0.02, 3)}</b>。要单独改导出参数：关闭上方「复用到下方「导出 USD」」开关，或在此自定义后关闭开关。</span>`;
      } else {
        const tm = cbodies.reduce((s, b) => s + (Number(b.mass_kg) || 0), 0);
        bar.className = 'usd-src-bar is-custom';
        bar.innerHTML = `<span class="usb-tag">当前来源 · 自定义 USD 导出参数</span><span class="usb-txt">仅用于 USD 导出，不改逆动力学质量属性：导出总质量 <b>${fmt(tm, 4)} kg</b>，静/动摩擦 <b>${fmt(ccfg.static_friction ?? 0.6, 3)}/${fmt(ccfg.dynamic_friction ?? 0.45, 3)}</b>，恢复系数 <b>${fmt(ccfg.restitution ?? 0.02, 3)}</b>。</span>`;
      }
    }
    const panel = $('usd-custom-panel');
    if (panel) {
      const adv = panel.querySelector('.ux-adv');
      const wasOpen = !!(adv && adv.open);
      const wasAdvOpen = panel.dataset.advOpen === '1';
      panel.innerHTML = renderUsdCustomPanelHtml(phys, reuse);
      const adv2 = panel.querySelector('.ux-adv');
      if (adv2) adv2.open = wasOpen || wasAdvOpen;
      panel.dataset.advOpen = (adv2 && adv2.open) ? '1' : '';
    }
    const tbtn = $('btn-usd-custom-toggle');
    if (tbtn) tbtn.classList.toggle('attn', !reuse);
    updateUsdReuseUI(phys);
  }

  function setUsdCustomPanelOpen(open) {
    const panel = $('usd-custom-panel');
    const btn = $('btn-usd-custom-toggle');
    if (!panel || !btn) return;
    panel.classList.toggle('hidden', !open);
    btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    btn.classList.toggle('open', open);
    btn.textContent = open ? '收起自定义 USD 导出参数 ▴' : '自定义 USD 导出物理参数…';
  }

  async function toggleUsdReuse() {
    const s = sid();
    if (!s || !state.ready || !state.env || !state.env.session || !state.env.session.physics) {
      showToast('机构尚未就绪', 'err'); return;
    }
    const phys = state.env.session.physics;
    const ue = phys.usd_export || {};
    const want = ue.reuse === false; // 当前关闭 → 开启；当前开启 → 关闭
    const btn = $('btn-usd-reuse');
    if (btn) btn.disabled = true;
    try {
      const res = await apiPost('/api/physics', { session_id: s, usd_reuse: want });
      if (sid() !== s) return;
      if (res.ok) {
        state.env.session.physics = res.physics;
        state.physSig = JSON.stringify(res.physics);
        updateUsdReuseUI(res.physics);
        refreshPhysicsSummaryText(res.physics);
        renderUsdExportUI(res.physics);
        const pr = $('physics-result');
        if (pr && res.physics.config) {
          const cfg = res.physics.config;
          const g = cfg.gravity || [0, 0, -9.81];
          pr.innerHTML = `物理参数已同步：静/动摩擦 <b>${fmt(cfg.static_friction ?? 0.6, 3)}/${fmt(cfg.dynamic_friction ?? 0.45, 3)}</b>，恢复系数 <b>${fmt(cfg.restitution ?? 0.02, 3)}</b>，重力 <b>[${g.map((x) => fmt(x, 2)).join(', ')}] m/s²</b>，RL <b>${fmt(cfg.rl_fps ?? 60, 0)} Hz</b>。` +
            (want
              ? '当前<b>复用本卡参数到 USD 导出</b> —— 导出时写入以上值；关闭上方开关可在「导出」卡单独自定义 USD 参数。'
              : '当前<b>已关闭复用</b> —— USD 导出使用「导出」卡中的自定义参数，本卡改动只影响逆动力学。');
        }
        showToast(want ? '已开启复用：USD 导出使用本卡已应用的力学参数' : '已关闭复用：USD 导出改用导出卡的自定义参数（已自动展开）', 'ok');
        if (!want) {
          const grp = document.querySelector('[data-acc-group="sim:export"]');
          if (grp && !grp.classList.contains('open')) { const h = $('acc-h-sim-export'); if (h) h.click(); }
          setUsdCustomPanelOpen(true);
          const ex = $('export-card');
          if (ex && ex.scrollIntoView) setTimeout(() => { try { ex.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); } catch (e) { /* ignore */ } }, 90);
        }
      } else {
        showToast(res.message || '切换失败', 'err');
      }
    } catch (e) {
      showToast('切换失败：' + (e.message || e), 'err');
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function applyUsdCustom(btn) {
    const s = sid();
    if (!s || !state.ready || !state.env || !state.env.session || !state.env.session.physics) {
      showToast('机构尚未就绪', 'err'); return;
    }
    const custom = (state.env.session.physics.usd_export && state.env.session.physics.usd_export.custom) || {};
    const cbodies = custom.bodies || [];
    const bodies = [];
    let bad = '';
    for (let i = 0; i < cbodies.length; i++) {
      const row = document.querySelector(`[data-ux-row="${i}"]`);
      if (!row) continue;
      const b = cbodies[i];
      const sel = row.querySelector('[data-ux-field="material"]');
      const mode = sel ? (sel.dataset.matMode || 'preset') : 'preset';
      const mv = row.querySelector('[data-ux-field="mass"]').value.trim();
      const item = { id: b.id };
      if (mode === 'step' && mv === '') {
        item.use_import_baseline = true;
      } else {
        const mat = sel ? (mode === 'custom' ? (sel.dataset.matKey || b.material) : sel.value) : b.material;
        const rhoRaw = row.querySelector('[data-ux-field="density"]').value;
        const rho = parseFloat(rhoRaw);
        if (!isFinite(rho) || rho <= 0) { bad = `「${b.name}」密度需为 > 0 的数字`; break; }
        item.material = mat;
        item.density_kg_m3 = rho;
        if (mv !== '') {
          const m = parseFloat(mv);
          if (!isFinite(m) || m <= 0) { bad = `「${b.name}」质量覆盖需为 > 0 的数字（留空 = 自动按体积×密度）`; break; }
          item.mass_kg = m;
        }
      }
      bodies.push(item);
    }
    if (bad) { showToast(bad, 'err'); return; }
    const num = (id, fb) => { const el = $(id); const v = el ? parseFloat(el.value) : NaN; return isFinite(v) ? v : fb; };
    const config = {
      static_friction: Math.max(0, num('ux-static-friction', 0.6)),
      dynamic_friction: Math.max(0, num('ux-dynamic-friction', 0.45)),
      restitution: Math.max(0, Math.min(1, num('ux-restitution', 0.02))),
      revolute_stiffness: Math.max(0, num('ux-rev-stiffness', 20)),
      revolute_damping: Math.max(0, num('ux-rev-damping', 2)),
      revolute_max_force: Math.max(0, num('ux-rev-force', 100)),
      prismatic_stiffness: Math.max(0, num('ux-pris-stiffness', 2000)),
      prismatic_damping: Math.max(0, num('ux-pris-damping', 100)),
      prismatic_max_force: Math.max(0, num('ux-pris-force', 500)),
      gravity: [num('ux-gx', 0), num('ux-gy', 0), num('ux-gz', -9.81)],
      collision_approximation: ($('ux-collision') && $('ux-collision').value) || 'convexHull',
      rl_fps: Math.max(1, num('ux-rl-fps', 60)),
      self_collision: !!($('ux-self-collision') && $('ux-self-collision').checked),
    };
    setBtnLoading(btn, true);
    try {
      const res = await apiPost('/api/physics', { session_id: s, usd_custom: { bodies, config } });
      if (sid() !== s) return;
      if (res.ok) {
        state.env.session.physics = res.physics;
        state.physSig = JSON.stringify(res.physics);
        refreshPhysicsSummaryText(res.physics);
        renderUsdExportUI(res.physics);
        showToast('USD 导出物理参数已保存（仅用于 USD 导出，不改动力学参数）', 'ok');
      } else {
        showToast(res.message || '保存失败', 'err');
      }
    } catch (e) {
      showToast('保存失败：' + (e.message || e), 'err');
    } finally {
      setBtnLoading(btn, false);
    }
  }

  async function copyUsdCustomFromPhysics(btn) {
    const s = sid();
    if (!s || !state.ready) return;
    setBtnLoading(btn, true);
    try {
      const res = await apiPost('/api/physics', { session_id: s, usd_custom_copy: true });
      if (sid() !== s) return;
      if (res.ok) {
        state.env.session.physics = res.physics;
        state.physSig = JSON.stringify(res.physics);
        refreshPhysicsSummaryText(res.physics);
        renderUsdExportUI(res.physics);
        showToast('已用上方力学参数覆盖 USD 自定义导出参数', 'ok');
      } else {
        showToast(res.message || '复制失败', 'err');
      }
    } catch (e) {
      showToast('复制失败：' + (e.message || e), 'err');
    } finally {
      setBtnLoading(btn, false);
    }
  }

  function bindPhysicsEvents() {
    const box = $('physics-bodies');
    if (box) {
      box.addEventListener('change', (ev) => {
        const t = ev.target;
        if (t && t.dataset && t.dataset.physField === 'material') onMaterialSelectChange(t);
      });
      box.addEventListener('input', (ev) => {
        const t = ev.target;
        if (!t || !t.dataset) return;
        if (t.dataset.physField === 'density' || t.dataset.physField === 'mass') {
          const row = t.closest('.phys-row');
          const sel = row ? row.querySelector('[data-phys-field="material"]') : null;
          const din = row ? row.querySelector('[data-phys-field="density"]') : null;
          if (sel) onRowManualEdit(sel, din ? (parseFloat(din.value) || 0) : 0);
        }
      });
    }
    const apply = $('btn-physics-apply');
    if (apply) apply.addEventListener('click', applyPhysics);
    const reset = $('btn-physics-reset');
    if (reset) reset.addEventListener('click', () => {
      if (!state.env || !state.env.session) return;
      state.physSig = '';
      renderPhysicsUI(state.env.session);
      showToast('已恢复为服务器当前参数', 'ok');
    });
    const uxReuse = $('btn-usd-reuse');
    if (uxReuse) uxReuse.addEventListener('click', toggleUsdReuse);
    const uxToggle = $('btn-usd-custom-toggle');
    if (uxToggle) uxToggle.addEventListener('click', () => {
      const panel = $('usd-custom-panel');
      if (panel) setUsdCustomPanelOpen(panel.classList.contains('hidden'));
    });
    const panel = $('usd-custom-panel');
    if (panel) {
      panel.addEventListener('change', (ev) => {
        const t = ev.target;
        if (t && t.dataset && t.dataset.uxField === 'material') onMaterialSelectChange(t);
      });
      panel.addEventListener('input', (ev) => {
        const t = ev.target;
        if (!t || !t.dataset) return;
        if (t.dataset.uxField === 'density' || t.dataset.uxField === 'mass') {
          const row = t.closest('.ux-row');
          const sel = row ? row.querySelector('[data-ux-field="material"]') : null;
          const din = row ? row.querySelector('[data-ux-field="density"]') : null;
          if (sel) onRowManualEdit(sel, din ? (parseFloat(din.value) || 0) : 0);
        }
      });
      panel.addEventListener('click', (ev) => {
        const t = ev.target && ev.target.closest ? ev.target.closest('button') : null;
        if (!t) return;
        if (t.id === 'btn-usd-custom-apply') applyUsdCustom(t);
        else if (t.id === 'btn-usd-custom-copy') copyUsdCustomFromPhysics(t);
      });
      panel.addEventListener('toggle', (ev) => {
        const t = ev.target;
        if (t && t.classList && t.classList.contains('ux-adv')) panel.dataset.advOpen = t.open ? '1' : '';
      }, true);
    }
  }

  function bindAnimEvents() {
    const bind = (id, evName, fn) => { const el = $(id); if (el) el.addEventListener(evName, fn); };
    bind('btn-anim-capture-start', 'click', () => captureAnimPose('start'));
    bind('btn-anim-capture-end', 'click', () => captureAnimPose('end'));
    bind('btn-anim-generate', 'click', generateAnimation);
    bind('btn-anim-play', 'click', playAnimation);
    bind('btn-anim-stop', 'click', () => stopAnimation(true));
    bind('btn-anim-record', 'click', recordAnimation);
    bind('btn-anim-json', 'click', exportAnimationJSON);
    bind('chk-anim-loop', 'change', (ev) => { state.anim.loop = !!ev.target.checked; });
    bind('anim-progress', 'input', (ev) => {
      const a = state.anim;
      if (!a.plan) return;
      if (a.playing) pauseAnimation();
      applyAnimFrame(Number(ev.target.value) || 0);
      updateAnimControls();
    });
    // 方式 B：录制路径 + 多项式速度
    bind('btn-anim-rec-start', 'click', startAnimPathRecording);
    bind('btn-anim-rec-stop', 'click', () => stopAnimPathRecording(false));
    bind('btn-anim-rec-clear', 'click', () => clearAnimPathRecording(false));
    bind('btn-anim-gen-poly', 'click', generatePolyAnimation);
    bind('anim-poly-law', 'change', refreshAnimLawUI);
    bind('anim-poly-mode', 'change', refreshAnimPathModeUI);
    bind('anim-mode', 'change', () => {
      const el = $('anim-mode-info');
      if (!el) return;
      el.textContent = $('anim-mode').value === 'cartesian'
        ? '末端位置直线 + 姿态球面插值（SLERP），每帧 IK；仅适合末端可达全 6 维任务空间的机构。'
        : '驱动量按归一化参数 s 线性插值，每帧闭环 FK（最稳健）。';
    });
    // 双模式大标签（A 起终点插补 / B 录制路径·多项式速度）
    const tabBox = $('anim-mode-tabs');
    if (tabBox) {
      tabBox.addEventListener('click', (ev) => {
        const t = ev.target.closest ? ev.target.closest('.anim-mode-tab') : null;
        if (t && tabBox.contains(t)) activateAnimMode(t.dataset.animMode);
      });
      tabBox.addEventListener('keydown', (ev) => {
        if (ev.key !== 'ArrowRight' && ev.key !== 'ArrowLeft' && ev.key !== 'Home' && ev.key !== 'End') return;
        const tabs = Array.prototype.slice.call(tabBox.querySelectorAll('.anim-mode-tab'));
        const i = tabs.findIndex((t) => t.classList.contains('active'));
        if (i < 0) return;
        ev.preventDefault();
        let ni = i;
        if (ev.key === 'ArrowRight') ni = (i + 1) % tabs.length;
        else if (ev.key === 'ArrowLeft') ni = (i + tabs.length - 1) % tabs.length;
        else if (ev.key === 'Home') ni = 0;
        else ni = tabs.length - 1;
        activateAnimMode(tabs[ni].dataset.animMode);
        tabs[ni].focus();
      });
    }
    refreshAnimLawUI();
    refreshAnimPathModeUI();
    activateAnimMode(state.anim.animMode || 'interp');
    updateAnimRecUI();
  }

  function renderTrendInputs(st) {
    const drivers = st.drivers || [];
    const vals = st.driver_values || [];
    const sig = drivers.join('|');
    const host = $('trend-driver-inputs');
    if (sig !== state.trendSig) {
      state.trendSig = sig;
      host.innerHTML = '';
      let html = '';
      for (let i = 0; i < vals.length; i++) {
        const d = vals[i];
        const unit = d.type === 'revolute' ? 'rad/s' : 'm/s';
        if (state.trendVals[d.joint_id] === undefined) {
          state.trendVals[d.joint_id] = (i === 0 && drivers.length) ? (d.type === 'revolute' ? 0.1 : 0.01) : 0;
        }
        html += `<div class="trend-input-row"><span title="${esc(d.name)}">${esc(d.name)}</span>` +
          `<input type="number" step="0.01" data-trend-driver="${esc(d.joint_id)}" value="${fmtTrim(state.trendVals[d.joint_id], 3)}">` +
          `<span>${unit}</span></div>`;
      }
      host.innerHTML = html || '<div class="muted">尚未设置驱动件</div>';
      host.querySelectorAll('input[data-trend-driver]').forEach((inp) => {
        inp.addEventListener('input', () => {
          const v = parseFloat(inp.value);
          state.trendVals[inp.dataset.trendDriver] = isFinite(v) ? v : 0;
        });
      });
    } else {
      // 保持输入值同步（不重建 DOM，避免丢失焦点）
      for (const d of vals) {
        const inp = host.querySelector(`input[data-trend-driver="${CSS.escape(d.joint_id)}"]`);
        if (inp && document.activeElement !== inp) {
          inp.value = fmtTrim(state.trendVals[d.joint_id] !== undefined ? state.trendVals[d.joint_id] : 0, 3);
        }
      }
    }
  }

  async function computeTrend(btn) {
    const s = sid();
    if (!s || !state.ready) return;
    const st = state.env.session;
    if (!st.drivers || !st.drivers.length) {
      showToast('请先设置驱动件', 'err');
      return;
    }
    const mode = $('sel-trend-mode').value;
    const body = { session_id: s, mode: mode };
    if (mode === 'drivers') {
      const rates = st.drivers.map((jid) => {
        const v = state.trendVals[jid];
        return isFinite(v) ? Number(v) : 0;
      });
      if (rates.every((x) => Math.abs(x) < 1e-15)) {
        showToast('请至少给一个驱动件输入非零速率', 'err');
        return;
      }
      body.driver_rates = rates;
    } else {
      const g = (id) => { const v = parseFloat($(id).value); return isFinite(v) ? v : 0; };
      body.ee_twist = [g('tw-wx'), g('tw-wy'), g('tw-wz'), g('tw-vx'), g('tw-vy'), g('tw-vz')];
    }
    setBtnLoading(btn, true);
    try {
      const res = await apiPost('/api/motion_trend', body);
      const tr = res.trend || {};
      const twv = tr.ee_twist || [];
      const box = $('trend-result');
      if (box && twv.length >= 6) {
        const rt = tr.driver_rates || [];
        box.innerHTML = `<span class="good">运动趋势已更新</span> · 平台 Twist ω = [${twv.slice(0, 3).map((x) => fmt(x, 4)).join(', ')}] rad/s · v<sub>O</sub> = [${twv.slice(3, 6).map((x) => fmt(x, 4)).join(', ')}] m/s` +
          `${rt.length ? ` · 驱动速率 [${rt.map((x) => fmt(x, 4)).join(', ')}]` : ''}${tr.residual_norm > 1e-6 ? ` · 不可达残差 ${fmt(tr.residual_norm, 4)}` : ''}。全部连杆速度见右栏「运动趋势」卡，3D 视口同步绘制趋势箭头。`;
        box.classList.remove('warn', 'err'); box.classList.add('ok');
      }
      handleEnvelope(res);
      showToast('运动趋势已更新', 'ok');
    } catch (err) {
      showToast('运动趋势计算失败：' + err.message, 'err');
    } finally {
      setBtnLoading(btn, false);
    }
  }

  // ===========================================================================
  // 3.5 六维外载 · 逆运动学关节力矩（逆动力学）
  // ===========================================================================
  const DYN_IDS = {
    omega: ['dyn-wx', 'dyn-wy', 'dyn-wz'],
    vel: ['dyn-vx', 'dyn-vy', 'dyn-vz'],
    alpha: ['dyn-alx', 'dyn-aly', 'dyn-alz'],
    acc: ['dyn-ax', 'dyn-ay', 'dyn-az'],
    wrench: ['dyn-mx', 'dyn-my', 'dyn-mz', 'dyn-fx', 'dyn-fy', 'dyn-fz'], // [M; F] 作用于 P
  };
  function readDynInputs() {
    const g = (id) => { const el = $(id); const v = el ? parseFloat(el.value) : 0; return isFinite(v) ? v : 0; };
    const out = {};
    for (const k in DYN_IDS) out[k] = DYN_IDS[k].map(g);
    return out;
  }
  function clearDynInputs() {
    for (const k in DYN_IDS) DYN_IDS[k].forEach((id) => { const el = $(id); if (el) el.value = 0; });
    updateDynTabSummaries();
  }
  // 输入分组标签（力/力矩 · 速度 · 加速度）摘要：只看非零分量，最多显示 2 个 + 其余计数
  const DYN_TAB_SUMS = {
    wrench: { sumId: 'dyn-sum-wrench', empty: '空载', items: [['Fx', 'dyn-fx'], ['Fy', 'dyn-fy'], ['Fz', 'dyn-fz'], ['Mx', 'dyn-mx'], ['My', 'dyn-my'], ['Mz', 'dyn-mz']] },
    vel: { sumId: 'dyn-sum-vel', empty: '静止', items: [['ωx', 'dyn-wx'], ['ωy', 'dyn-wy'], ['ωz', 'dyn-wz'], ['vPx', 'dyn-vx'], ['vPy', 'dyn-vy'], ['vPz', 'dyn-vz']] },
    acc: { sumId: 'dyn-sum-acc', empty: '为零', items: [['αx', 'dyn-alx'], ['αy', 'dyn-aly'], ['αz', 'dyn-alz'], ['aPx', 'dyn-ax'], ['aPy', 'dyn-ay'], ['aPz', 'dyn-az']] },
  };
  function updateDynTabSummaries() {
    for (const key in DYN_TAB_SUMS) {
      const def = DYN_TAB_SUMS[key];
      const nz = [];
      def.items.forEach(([lbl, id]) => {
        const el = $(id); const v = el ? parseFloat(el.value) : 0;
        if (isFinite(v) && Math.abs(v) > 1e-12) nz.push([lbl, v]);
      });
      const sumEl = $(def.sumId);
      if (sumEl) {
        // 标签宽度约 100px：副标题只显示「首个非零分量 + 其余计数」，完整清单放 title 悬停提示
        sumEl.textContent = nz.length
          ? (`${nz[0][0]} ${fmtTrim(nz[0][1], 4)}` + (nz.length > 1 ? ` +${nz.length - 1}` : ''))
          : def.empty;
        sumEl.title = nz.length ? nz.map(([lbl, v]) => `${lbl} ${fmtTrim(v, 4)}`).join(' · ') : def.empty;
      }
      const tab = document.querySelector(`.dyn-tab[data-dyn-tab="${key}"]`);
      if (tab) tab.classList.toggle('has-val', nz.length > 0);
    }
  }
  function activateDynTab(key) {
    const tabs = Array.prototype.slice.call(document.querySelectorAll('#dyn-tabs .dyn-tab'));
    if (!tabs.length) return;
    if (!tabs.some((t) => t.dataset.dynTab === key)) key = 'wrench';
    tabs.forEach((t) => {
      const on = t.dataset.dynTab === key;
      t.classList.toggle('active', on);
      t.setAttribute('aria-selected', on ? 'true' : 'false');
      t.tabIndex = on ? 0 : -1;
    });
    document.querySelectorAll('#dyn-card .dyn-pane').forEach((p) => {
      const on = p.dataset.dynPane === key;
      p.classList.toggle('hidden', !on);
      if (on) p.removeAttribute('hidden'); else p.setAttribute('hidden', '');
    });
  }
  function initDynTabs() {
    const box = $('dyn-tabs');
    if (!box) return;
    box.addEventListener('click', (ev) => {
      const t = ev.target.closest ? ev.target.closest('.dyn-tab') : null;
      if (t && box.contains(t)) activateDynTab(t.dataset.dynTab);
    });
    box.addEventListener('keydown', (ev) => {
      if (ev.key !== 'ArrowRight' && ev.key !== 'ArrowLeft' && ev.key !== 'Home' && ev.key !== 'End') return;
      const tabs = Array.prototype.slice.call(box.querySelectorAll('.dyn-tab'));
      const i = tabs.findIndex((t) => t.classList.contains('active'));
      if (i < 0) return;
      ev.preventDefault();
      let ni = i;
      if (ev.key === 'ArrowRight') ni = (i + 1) % tabs.length;
      else if (ev.key === 'ArrowLeft') ni = (i + tabs.length - 1) % tabs.length;
      else if (ev.key === 'Home') ni = 0;
      else if (ev.key === 'End') ni = tabs.length - 1;
      activateDynTab(tabs[ni].dataset.dynTab);
      tabs[ni].focus();
    });
    for (const key in DYN_TAB_SUMS) {
      DYN_TAB_SUMS[key].items.forEach(([, id]) => {
        const el = $(id);
        if (el) el.addEventListener('input', updateDynTabSummaries);
      });
    }
    activateDynTab('wrench');
    updateDynTabSummaries();
  }
  function vec3Txt(v, d) {
    if (!v) return '—';
    return '[' + v.map((x) => fmt(x, d === undefined ? 4 : d)).join(', ') + ']';
  }
  function renderDynResult(d) {
    const box = $('dyn-result');
    if (!box || !d) return;
    const rows = d.drivers || [];
    const pPmm = (d.platform_point || [0, 0, 0]).map((x) => x * 1000);
    const chk = d.checks || {};
    const tw = d.twist || {};
    const ac = d.accel || {};
    const wp = d.wrench_P || {};
    const unit = rows.length && rows[0].unit ? String(rows[0].unit) : 'N·m';
    let html = '';
    html += `<div class="dyn-head"><span class="dyn-badge">τ 驱动关节力矩 · ${esc(unit)}</span>` +
      `<span class="muted tiny">P = [${pPmm.map((x) => fmt(x, 2)).join(', ')}] mm · 参算刚体 ${fmt(d.moving_body_count, 0)} 个 / ${fmt(d.moving_mass_kg, 5)} kg` +
      `${d.include_gravity ? ` · g = [${(d.gravity || []).map((x) => fmt(x, 2)).join(', ')}] m/s²` : ' · 不计重力'}${d.include_inertia ? '' : ' · 不计惯性'}</span></div>`;
    html += `<table class="data-table dyn-table"><thead><tr><th>驱动</th>` +
      `<th class="num">τ 总</th><th class="num">惯性</th><th class="num">重力</th><th class="num">外载</th><th class="num">q̈ (1/s²)</th></tr></thead><tbody>`;
    rows.forEach((r) => {
      const cls = r.within_limit === false ? ' class="dyn-over"' : '';
      const short = String(r.name || r.joint_id || '').replace(/^(驱动|驱动器)\s*/, '');
      html += `<tr${cls}><td class="name-cell" title="${esc(r.name)}（${esc(r.joint_id)}）">${esc(short)}</td>` +
        `<td class="num dyn-tau" title="τ 总 = 惯性 + 重力 + 外载"><b>${fmtTau(r.tau)}</b></td>` +
        `<td class="num">${fmtTau(r.tau_inertia)}</td>` +
        `<td class="num">${fmtTau(r.tau_gravity)}</td>` +
        `<td class="num">${fmtTau(r.tau_external)}</td>` +
        `<td class="num">${fmtTau(r.accel)}</td></tr>`;
    });
    html += '</tbody></table>';
    const qddTxt = Array.isArray(d.driver_accels) ? '[' + d.driver_accels.map((x) => fmtTau(x)).join(', ') + ']' : '—';
    html += `<div class="muted tiny dyn-req">输入：ω ${vec3Txt(tw.omega_target)} · v<sub>P</sub> ${vec3Txt(tw.vel_P_target)} m/s · α ${vec3Txt(ac.alpha_target)} rad/s² · a<sub>P</sub> ${vec3Txt(ac.acc_P_target)} m/s²<br>外载：F ${vec3Txt(wp.force)} N · M<sub>P</sub> ${vec3Txt(wp.moment)} N·m · 驱动加速度 q̈<sub>a</sub> = ${qddTxt}</div>`;
    const resV = tw.residual_norm || 0;
    const resA = ac.residual_norm || 0;
    const okV = resV <= 1e-6;
    const okA = resA <= 1e-5;
    html += '<div class="dyn-checks">';
    html += `<div class="result-line"><span class="k">速度残差 |ΔV|（目标旋量中的不可达分量）</span><span class="v ${okV ? 'good' : 'warn'}">${fmtSci(resV, 2)} ${okV ? '✓ 可达' : '⚠ 已最小二乘投影'}</span></div>`;
    html += `<div class="result-line"><span class="k">加速度残差 |ΔA|（超出驱动加速度空间，由约束反力承担）</span><span class="v ${okA ? 'good' : 'warn'}">${fmtSci(resA, 2)} ${okA ? '✓ 可达' : '⚠ 目标含不可达分量'}</span></div>`;
    const pbOk = !!chk.power_balance_ok;
    const pAct = chk.power_actuator || 0;
    html += `<div class="result-line"><span class="k">虚功率恒等式 τ·q̇ = ΣP<sub>惯性</sub> − ΣP<sub>重力</sub> − P<sub>外载</sub></span><span class="v ${pbOk ? 'good' : 'err'}">${fmtTau(pAct)} W · 差 ${fmtSci(chk.power_balance_diff, 2)} ${pbOk ? '✓' : '✗'}</span></div>`;
    if (rows.length && rows[0].max_force !== undefined) {
      const over = rows.filter((r) => r.within_limit === false);
      const limTxt = rows.map((r) => fmtTrim(r.max_force, 2)).join(' / ');
      html += `<div class="result-line"><span class="k">配置驱动上限校核（物理卡 revolute/prismatic_max_force）</span><span class="v ${over.length ? 'err' : 'good'}">${over.length ? ('⚠ 超限 ' + over.length + ' 个：' + over.map((r) => esc(r.name)).join('、')) : ('全部在限内 ≤ ' + limTxt)}</span></div>`;
    }
    html += '</div>';
    (d.warnings || []).forEach((w) => { html += `<div class="dyn-warn">⚠ ${esc(w)}</div>`; });
    box.innerHTML = html;
    box.classList.remove('ok', 'warn', 'err');
    box.classList.add(rows.some((r) => r.within_limit === false) ? 'warn' : 'ok');
  }
  function updateWrenchVisual() {
    const d = state.dyn;
    if (!viewer || !viewer.setWrench) return;
    if (!d || !d.platform_point) { viewer.setWrench(null); return; }
    viewer.setWrench({
      point: d.platform_point,
      force: (d.wrench_P && d.wrench_P.force) || [0, 0, 0],
      moment: (d.wrench_P && d.wrench_P.moment) || [0, 0, 0],
    });
  }
  async function solveDynamics(btn) {
    const s = sid();
    if (!s || !state.ready || !state.env || !state.env.session || state.env.session.stage !== 'ready') {
      showToast('机构尚未就绪', 'err'); return;
    }
    const st = state.env.session;
    if (!st.drivers || !st.drivers.length) { showToast('请先设置驱动件', 'err'); return; }
    const inp = readDynInputs();
    const body = {
      session_id: s, omega: inp.omega, vel_P: inp.vel, alpha: inp.alpha, acc_P: inp.acc, wrench: inp.wrench,
      include_gravity: !!($('dyn-inc-gravity') && $('dyn-inc-gravity').checked),
      include_inertia: !!($('dyn-inc-inertia') && $('dyn-inc-inertia').checked),
    };
    setBtnLoading(btn, true);
    try {
      const res = await apiPost('/api/inverse_dynamics', body);
      if (sid() !== s) return;
      state.dyn = res.inverse_dynamics || null;
      renderDynResult(state.dyn);
      updateWrenchVisual();
      showToast('逆动力学关节力矩求解完成', 'ok');
    } catch (err) {
      if ($('dyn-result')) $('dyn-result').innerHTML = `<span class="err">力矩求解失败：${esc(err.message || err)}</span>`;
      showToast('力矩求解失败：' + (err.message || err), 'err');
    } finally {
      setBtnLoading(btn, false);
    }
  }
  function bindDynEvents() {
    initDynTabs();
    const b = $('btn-dyn-solve');
    if (b) b.addEventListener('click', () => solveDynamics(b));
    const z = $('btn-dyn-zero');
    if (z) z.addEventListener('click', () => { clearDynInputs(); showToast('六维外载与运动输入已清零'); });
    const g = $('btn-dyn-gravity');
    if (g) g.addEventListener('click', () => {
      clearDynInputs();
      if ($('dyn-inc-gravity')) $('dyn-inc-gravity').checked = true;
      if ($('dyn-inc-inertia')) $('dyn-inc-inertia').checked = true;
      solveDynamics(g);
    });
  }

  // ===========================================================================
  // 4. 右栏分析面板渲染
  // ===========================================================================
  function renderRight(env) {
    if (!env || !env.analysis) {
      $('right-empty').classList.remove('hidden');
      $('right-content').classList.add('hidden');
      return;
    }
    $('right-empty').classList.add('hidden');
    $('right-content').classList.remove('hidden');
    const st = env.session;
    const an = env.analysis;
    renderConstraintGuard(st && st.constraint_check);
    renderDofCard(st, an);
    renderPlatformCard(an);
    renderConstraintsCard(an);
    renderLimbsCard(an);
    renderDriversCard(an);
    renderPosesCard(st, an);
    renderTrendCard(env.trend, st);
  }

  function renderDofCard(st, an) {
    const p = an.platform, g = an.graph, d = an.drivers;
    const warnings = [].concat(an.warnings || [], st.warnings || []);
    const typeMeaning = p.pure_translation_dof === p.dof_screw && p.dof_screw > 0
      ? '纯移动机构：仅能平移，不能转动'
      : (p.rotational_dof === p.dof_screw && p.dof_screw > 0
        ? '纯转动机构：所有允许运动均可由转动生成'
        : (p.dof_screw === 6 ? '空间全自由度：瞬时可实现任意 3R3T 运动' : `含 ${p.rotational_dof} 个转动自由度 + ${p.pure_translation_dof} 个纯移动方向`));
    let html = `<div class="hero-top">
      <div class="hero-dof">${p.dof_screw}<small>DOF</small></div>
      <div class="hero-info">
        <div class="hero-type">${esc(p.type)} · 平台瞬时自由度</div>
        <div class="hero-sub">螺旋理论：F = 6 − rank(W) = 6 − ${p.constraint_rank} = <b>${p.dof_screw}</b><br>${esc(typeMeaning)}</div>
      </div>
    </div>
    <div class="badge-row">
      <span class="badge ${p.match_numeric ? 'ok' : 'err'}">${p.match_numeric ? '✓ 螺旋理论 = 数值自由度' : '✗ 与数值自由度不一致'}</span>
      <span class="badge ${d.adequate ? 'ok' : 'err'}">${d.adequate ? '✓ 驱动完备' : '✗ 驱动不完备'}</span>
      <span class="badge gray">${an.limbs.length} 条支链</span>
    </div>
    <div class="stat-grid">
      <div class="stat-cell"><div class="num">${g.graph_dof}</div><div class="lbl">图论总自由度</div></div>
      <div class="stat-cell"><div class="num">${p.constraint_rank}</div><div class="lbl">独立约束数</div></div>
      <div class="stat-cell"><div class="num">${g.internal_passive_dof}</div><div class="lbl">内部被动DOF</div></div>
      <div class="stat-cell"><div class="num">${d.count}</div><div class="lbl">驱动件数</div></div>
    </div>`;
    const cc = st && st.constraint_check;
    if (cc && cc.ok === false) {
      html += `<div class="warn-box"><b>⛔ 实时螺旋约束检测</b><br>${esc(cc.message || '当前位形约束降秩 / 欠约束')}</div>`;
    }
    if (warnings.length) {
      html += `<div class="warn-box"><b>警告</b><br>` + warnings.map((w) => '• ' + esc(w)).join('<br>') + `</div>`;
    } else {
      html += `<div class="ok-box">闭环残差 ${fmt(g.closure_pos_max_mm, 4)} mm / ${fmt(g.closure_rot_max_deg, 4)}° · 驱动秩 ${d.rank}/${p.dof_screw} · 条件数 ${fmt(d.condition_number, 2)}</div>`;
    }
    // 建模方程速览
    html += `<div class="an-section-title" style="margin-top:9px">运动学建模方程 <span class="tag">统一闭环约束</span></div>
      <div class="an-row"><span class="k">单关节约束</span><span class="v">T_b0·T0·M(q) = T_b1·T1</span></div>
      <div class="an-row"><span class="k">闭环残差</span><span class="v">${fmt(g.closure_pos_max_mm, 4)} mm / ${fmt(g.closure_rot_max_deg, 4)}°</span></div>
      <div class="an-row"><span class="k">广义坐标 n_q / 闭环秩</span><span class="v">${g.n_q} / ${g.rank_closure}</span></div>
      <div class="an-row"><span class="k">平台自由度（雅可比零空间）</span><span class="v">${p.dof_numeric !== null && p.dof_numeric !== undefined ? p.dof_numeric : '—'}</span></div>`;
    $('dof-card').innerHTML = html;
  }

  function renderPlatformCard(an) {
    const p = an.platform;
    let html = `<h2>允许运动空间与自由度分解</h2>`;
    html += `<div class="an-section-title">纯移动方向 <span class="tag">维数 ${p.pure_translation_dof}</span></div>`;
    if (p.translations && p.translations.length) {
      for (const t of p.translations) html += `<div class="an-row"><span class="k">方向</span><span class="v">${vecChip(t, 4)}</span></div>`;
    } else html += `<div class="muted">无纯移动方向</div>`;

    html += `<div class="an-section-title">主转动螺旋 <span class="tag">r_R = rank(Vω) = ${p.rotational_dof}</span></div>`;
    if (p.rotations && p.rotations.length) {
      for (const r of p.rotations) {
        const qMm = r.axis_point ? r.axis_point.map((x) => x * 1000) : null;
        html += `<div class="an-row"><span class="k">ω̂</span><span class="v">${vecChip(r.direction, 4)}</span></div>
          <div class="an-row"><span class="k">${esc(r.label || '')} · 节距 h</span><span class="v">${fmt(r.pitch, 5)} m</span></div>
          <div class="an-row"><span class="k">轴上点 q（基座系）</span><span class="v">${qMm ? vecText(qMm, 2) + ' mm' : '—'}</span></div>`;
      }
    } else html += `<div class="muted">无转动自由度（纯移动机构）</div>`;

    html += `<div class="an-section-title">允许 Twist 基 V = null(Wᵀ) <span class="tag">dim = ${p.allowed_twist_basis.length}</span></div>`;
    for (let i = 0; i < p.allowed_twist_basis.length; i++) {
      const t = p.allowed_twist_basis[i];
      html += `<div class="allowed-item">
        <div class="a-title"><span>V${i + 1} · ${esc(t.label)}</span><span class="a-pitch">pitch=${t.pitch === null ? '—' : fmt(t.pitch, 4)}</span></div>
        <div class="a-body">ω = ${vecText(t.omega, 4)}<br>v_O = ${vecText(t.velocity, 4)}</div>
      </div>`;
    }
    html += `<div class="an-row"><span class="k">线速度秩 / 约束秩 / 冗余约束</span><span class="v">${p.linear_velocity_rank} / ${p.constraint_rank} / ${p.redundant_constraints}</span></div>`;
    $('platform-card').innerHTML = html;
  }

  function renderConstraintsCard(an) {
    const p = an.platform;
    let html = `<h2>约束螺旋 W <span class="badge ${p.constraint_rank ? 'warn' : 'ok'}">rank = ${p.constraint_rank}</span></h2>`;
    html += `<div class="hint">互易条件 ξᵀζ = ω·m_O + v_O·f = 0；每条约束螺旋限制平台的一个瞬时运动方向。约束螺旋与作用线均在静平台基座系下描述。</div>`;
    if (!p.constraint_basis || !p.constraint_basis.length) {
      html += `<div class="ok-box">无独立约束螺旋（rank(W)=0）：平台瞬时保留全部 6 个自由度。总约束列数 ${p.total_constraint_columns}，冗余 ${p.redundant_constraints}。</div>`;
    } else {
      for (let i = 0; i < p.constraint_basis.length; i++) {
        const c = p.constraint_basis[i];
        const qMm = c.line_point ? c.line_point.map((x) => x * 1000) : null;
        html += `<div class="constraint-item">
          <div class="c-title"><span>#${i + 1} · ${esc(c.label)}</span><span class="mono" style="font-weight:400">h=${c.pitch === null ? '—' : fmt(c.pitch, 4)} m</span></div>
          <div class="c-body">
            <b>f</b> = ${vecText(c.direction, 4)} &nbsp; |f|=${fmt(c.force_norm, 3)}<br>
            <b>m_O</b> = ${vecText(c.moment, 4)}<br>
            ${qMm ? `<b>作用线过点 q</b> = ${vecText(qMm, 2)} mm` : '<b>纯力偶约束</b>（无作用线）'}
          </div>
        </div>`;
      }
      html += `<div class="an-row"><span class="k">独立约束 / 总约束列 / 冗余</span><span class="v">${p.constraint_rank} / ${p.total_constraint_columns} / ${p.redundant_constraints}</span></div>`;
    }
    $('constraints-card').innerHTML = html;
  }

  function renderLimbsCard(an) {
    let html = `<h2>支链螺旋系 <span class="badge gray">${an.limbs.length} 条</span></h2>`;
    html += `<div class="hint">每条支链的瞬时 Twist 系 T_l 的秩即支链自由度；约束螺旋 N = null(T_lᵀ)。</div>`;
    if (!an.limbs.length) {
      html += '<div class="muted">未识别到 base→ee 的支链路径</div>';
    }
    for (const l of an.limbs) {
      html += `<div class="limb-item">
        <div class="l-head"><span class="l-name">${esc(l.name)}</span><span class="badge ${l.constraint_dim ? 'warn' : 'ok'}">秩 ${l.twist_rank} · 约束 ${l.constraint_dim}</span></div>
        <div class="l-chain">${l.joints.map((x) => esc(x)).join(' → ')}</div>
        <div class="l-meta">Σf = ${l.dof_sum} · twist_rank = ${l.twist_rank} · constraint_dim = ${l.constraint_dim} · bodies ${l.bodies.length}</div>`;
      if (l.constraints && l.constraints.length) {
        for (const c of l.constraints) {
          const qMm = c.line_point ? c.line_point.map((x) => x * 1000) : null;
          html += `<div class="l-constraint">↳ ${esc(c.label)} · f=${vecText(c.direction, 3)}${qMm ? ' · q=' + vecText(qMm, 1) + ' mm' : ''}</div>`;
        }
      } else {
        html += `<div class="l-meta l-ok">无约束（该支链不限制平台运动）</div>`;
      }
      html += `</div>`;
    }
    $('limbs-card').innerHTML = html;
  }

  function renderDriversCard(an) {
    const d = an.drivers;
    let html = `<h2>驱动完备性分析 <span class="badge ${d.adequate ? 'ok' : 'err'}">${d.adequate ? '✓ 完备' : '✗ 不完备'}</span></h2>`;
    html += `<div class="hint">G = ∂ξ_ee/∂q̇_driver（6×d，满足闭环速度约束）；当 rank(G) = 平台自由度且 d ≥ F 时驱动完备。</div>`;
    if (!d.count) {
      html += `<div class="warn-box">尚未指定驱动件。请在左栏「① 平台与驱动」勾选 1-DOF 关节并应用。</div>`;
      $('drivers-analysis-card').innerHTML = html;
      return;
    }
    const svals = (d.singular_values || []).map((x) => fmt(x, 4)).join(', ');
    html += `<div class="an-row"><span class="k">rank(G) / 平台自由度</span><span class="v">${d.rank} / ${d.platform_dof}</span></div>
      <div class="an-row"><span class="k">驱动数 / 类型</span><span class="v">${d.count}（${d.over_actuated ? '冗余驱动' : (d.under_actuated ? '欠驱动' : '恰驱动')}）</span></div>
      <div class="an-row"><span class="k">奇异值 σ</span><span class="v">${svals || '—'}</span></div>
      <div class="an-row"><span class="k">条件数 κ(G)</span><span class="v">${fmt(d.condition_number, 3)}</span></div>`;
    if (d.warnings && d.warnings.length) {
      html += `<div class="warn-box">${d.warnings.map((w) => '• ' + esc(w)).join('<br>')}</div>`;
    }
    html += `<div class="an-section-title">驱动列 → 末端 Twist（单位驱动速率）</div><div class="table-wrap"><table class="data-table"><thead><tr>
      <th>驱动件</th><th>Twist 类型</th><th class="num">pitch(m)</th><th>方向 / 轴</th></tr></thead><tbody>`;
    for (const c of d.columns || []) {
      const pitch = c.pitch === null || c.pitch === undefined ? '—' : fmt(c.pitch, 3);
      const dir = c.kind === 'pure_translation' ? vecText(c.direction, 3) : vecText(c.axis_direction || c.direction, 3);
      html += `<tr><td class="name-cell">${esc(c.name)}<div class="muted" style="font-size:10px">${esc(c.type_cn || c.joint_type || '')} · ${esc(c.unit)}</div></td>
        <td>${esc(c.label)}</td><td class="num">${pitch}</td><td class="mono" style="font-size:10.2px">${dir}</td></tr>`;
    }
    html += `</tbody></table></div>`;
    $('drivers-analysis-card').innerHTML = html;
  }

  function renderPosesCard(st, an) {
    const jv = st.joint_values || {};
    const joints = st.joints || [];
    const drivers = new Set(st.drivers || []);
    let html = `<h2>连杆位姿与关节状态</h2>`;
    html += `<div class="an-row"><span class="k">动平台 ${esc(st.ee_name)} 位置</span><span class="v">${vecText(st.ee_pos_mm, 3)} mm</span></div>
      <div class="an-row"><span class="k">ZYX 姿态 (Roll, Pitch, Yaw)</span><span class="v">${vecText(st.ee_rpy_deg, 3)}°</span></div>`;
    // 刚体位姿表
    html += `<div class="an-section-title">刚体位姿 <span class="tag">基座系 · 体原点</span></div><div class="table-wrap"><table class="data-table"><thead>
      <tr><th>刚体</th><th class="num">X</th><th class="num">Y</th><th class="num">Z(mm)</th><th class="num">R°</th><th class="num">P°</th><th class="num">Y°</th></tr></thead><tbody>`;
    for (const b of st.bodies) {
      const T = st.body_poses[b.id];
      if (!T) continue;
      const pr = poseToPosRpy(T);
      const tags = (b.id === st.base ? ' [静]' : '') + (b.id === st.ee ? ' [动]' : '');
      html += `<tr><td class="name-cell" title="${esc(b.name)}">${esc(b.name)}${tags}</td>
        <td class="num">${fmt(pr.pos[0] * 1000, 2)}</td><td class="num">${fmt(pr.pos[1] * 1000, 2)}</td><td class="num">${fmt(pr.pos[2] * 1000, 2)}</td>
        <td class="num">${fmt(pr.rpy[0], 2)}</td><td class="num">${fmt(pr.rpy[1], 2)}</td><td class="num">${fmt(pr.rpy[2], 2)}</td></tr>`;
    }
    html += `</tbody></table></div>`;
    // 关节状态表
    html += `<div class="an-section-title">关节当前值 <span class="tag">驱动 ★</span></div><div class="table-wrap"><table class="data-table"><thead>
      <tr><th>关节</th><th>类型</th><th class="num">当前值</th><th class="num">限位</th></tr></thead><tbody>`;
    for (const j of joints) {
      const v = jv[j.id] || {};
      let valStr = '—', limStr = '—';
      if (j.type === 'spherical') {
        valStr = '3 维旋转';
        limStr = '—';
      } else if (j.type === 'fixed') {
        valStr = '固定';
      } else {
        valStr = `${fmt(v.display, 3)} ${v.unit || ''}`;
        const lo = isNum(v.lower) ? fmt(v.lower, 1) : (j.type === 'fixed' ? '—' : '—∞');
        const hi = isNum(v.upper) ? fmt(v.upper, 1) : '+∞';
        limStr = `${lo} … ${hi}`;
      }
      const isD = drivers.has(j.id);
      html += `<tr><td class="name-cell" title="${esc(j.id)}">${isD ? '★ ' : ''}${esc(j.name)}</td>
        <td>${esc(j.type_cn || j.type)}</td><td class="num">${valStr}</td><td class="num">${limStr}</td></tr>`;
    }
    html += `</tbody></table></div>`;
    $('poses-card').innerHTML = html;
  }

  function renderTrendCard(trend, st) {
    const el = $('trend-table-card');
    if (!trend) {
      el.innerHTML = `<h2>运动趋势（瞬时速度场）</h2><div class="muted">尚未计算。在左栏「④ 运动趋势」输入驱动速率或末端目标 Twist，点击计算后显示全部刚体速度/角速度与关节速率。</div>`;
      return;
    }
    const desc = trend.ee_twist_description || {};
    let html = `<h2>运动趋势（瞬时速度场） <span class="badge ${trend.mode === 'drivers' ? 'ok' : ''}">${trend.mode === 'drivers' ? '驱动速率输入' : '末端 Twist 输入'}</span></h2>`;
    html += `<div class="an-section-title">末端 Twist（空间系）</div>
      <div class="an-row"><span class="k">类型</span><span class="v txt">${esc(desc.label || '—')}</span></div>
      <div class="an-row"><span class="k">ω（角速度）</span><span class="v">${vecText(trend.ee_twist.slice(0, 3), 4)} rad/s</span></div>
      <div class="an-row"><span class="k">v_O（基座原点速度）</span><span class="v">${vecText(trend.ee_twist.slice(3, 6), 4)} m/s</span></div>`;
    if (desc.axis_point && desc.kind !== 'pure_translation') {
      html += `<div class="an-row"><span class="k">转轴过点 q / 节距 h</span><span class="v">${vecText(desc.axis_point.map((x) => x * 1000), 2)} mm / ${fmt(desc.pitch, 4)} m</span></div>`;
    }
    html += `<div class="an-section-title">驱动速率</div>`;
    const rates = trend.driver_rates || [];
    const dnames = [];
    for (const id of trend.driver_ids || []) {
      const j = (st.joints || []).find((x) => x.id === id);
      dnames.push(j ? j.name : id);
    }
    for (let i = 0; i < rates.length; i++) {
      html += `<div class="an-row"><span class="k">${esc(dnames[i] || ('驱动 ' + (i + 1)))}</span><span class="v">${fmt(rates[i], 5)}</span></div>`;
    }
    if (trend.residual_norm > 1e-6) {
      html += `<div class="warn-box">目标 Twist 有 ${fmt(trend.residual_norm, 5)} 的分量不在允许运动空间（残差向量 ${vecText(trend.residual_twist, 3)}）。</div>`;
    }
    if (trend.warnings && trend.warnings.length) {
      html += `<div class="warn-box">${trend.warnings.map((w) => '• ' + esc(w)).join('<br>')}</div>`;
    }
    // 刚体速度表
    html += `<div class="an-section-title">各连杆速度 / 角速度 <span class="tag">瞬时 · 基座系</span></div><div class="table-wrap"><table class="data-table"><thead>
      <tr><th>刚体</th><th>运动类型</th><th class="num">|v| mm/s</th><th class="num">|ω| rad/s</th><th>v̂ 方向</th></tr></thead><tbody>`;
    for (const b of trend.bodies || []) {
      html += `<tr><td class="name-cell" title="${esc(b.name)}">${esc(b.name)}${b.is_ee ? ' [动]' : (b.is_base ? ' [静]' : '')}</td>
        <td>${esc(b.motion_type)}</td>
        <td class="num">${fmt(b.speed * 1000, 2)}</td>
        <td class="num">${fmt(b.angular_speed, 3)}</td>
        <td class="mono" style="font-size:10.2px">${b.speed > 1e-9 ? vecText(b.speed_arrow, 2) : '—'}</td></tr>`;
    }
    html += `</tbody></table></div>`;
    // 关节速率表（1-DOF）
    const jlist = (trend.joints || []).filter((j) => j.type !== 'spherical');
    if (jlist.length) {
      html += `<div class="an-section-title">关节速率 <span class="tag">球副相对角速度略</span></div><div class="table-wrap"><table class="data-table"><thead>
        <tr><th>关节</th><th>类型</th><th>驱动</th><th class="num">速率</th><th>单位</th></tr></thead><tbody>`;
      for (const j of jlist) {
        html += `<tr><td class="name-cell" title="${esc(j.name)}">${esc(j.name)}</td><td>${esc(j.type)}</td>
          <td>${j.is_driver ? '★' : ''}</td><td class="num">${fmt(j.value, 4)}</td><td>${esc(j.unit)}</td></tr>`;
      }
      html += `</tbody></table></div>`;
    }
    el.innerHTML = html;
  }

  // ===========================================================================
  // 5. Envelope 主入口
  // ===========================================================================
  function mergeDynamicSession(stLite) {
    const full = state.env && state.env.session;
    if (!full || !stLite) return full;
    const keys = ['q', 'driver_values', 'joint_values', 'body_poses', 'joint_frames', 'ee_pose', 'ee_pos_mm', 'ee_rpy_deg', 'closure', 'target', 'constraint_check'];
    for (const k of keys) {
      if (stLite[k] !== undefined) full[k] = stLite[k];
    }
    return full;
  }

  function refreshDragResults() {
    if (!state.ready || !state.env || !state.env.session) return;
    if (state.anim.playing || state.anim.recording) return;
    const full = state.env.session;
    renderIkBranches(state.env.ikBranches);
    renderIkResult(state.env.ik, full);
    renderFkResult(state.env.fk, full);
    if (!state.fkDrag.active && !state.fkDrag.dirty && !state.fkDrag.inflight) syncFkSlidersFromState(full);
    ensureIkBranchesEnumerated();
    state.lastLiteUiAt = performance.now();
  }

  function handleKinematicsLite(env) {
    if (!env || !env.lite || !env.session) return;
    if (env.session.session_id !== state.sessionId) return;
    const full = mergeDynamicSession(env.session);
    if (!full || full.stage !== 'ready' || !state.ready) return;
    // 方式 B 路径录制：任何滑块 / IK / 3D 拖拽产生的轻量运动学更新都采集为路点
    if (state.anim.pathRec && state.anim.pathRec.active) pushAnimPathSample(full);
    state.env.ik = env.ik !== undefined ? env.ik : null;
    state.env.fk = env.fk !== undefined ? env.fk : null;
    if (env.trend !== undefined) state.env.trend = env.trend;
    if (env.ik_branches !== undefined) state.env.ikBranches = env.ik_branches || null;
    const chk = full.constraint_check || null;
    // 动画播放/录制期间 3D 位姿由播放器逐帧驱动，忽略 lite 更新，避免画面被拽回目标
    if (state.anim.playing || state.anim.recording) {
      syncConstraintStatus(chk, { toast: false });
      renderIkBranches(state.env.ikBranches);
      renderIkResult(state.env.ik, full);
      renderFkResult(state.env.fk, full);
      return;
    }
    const dragActive = !!(
      state.ikDrag.active || state.ikDrag.inflight || state.ikDrag.dirty ||
      state.fkDrag.active || state.fkDrag.inflight || state.fkDrag.dirty
    );
    // 拖动中：3D 立即写入平滑目标位姿（渲染循环 60fps 追随）；结果面板最多 ~12Hz 刷新，避免频繁重排
    viewer.updateFromKinematics(full, { smooth: dragActive });
    if (full.target) viewer.setTargetPose(full.target.pos_mm, full.target.rpy_deg);
    else viewer.setTargetPose(full.ee_pos_mm, full.ee_rpy_deg);
    syncConstraintStatus(chk, { toast: true });
    applyConstraintBlockToIkControls(chk);
    const now = performance.now();
    if (!dragActive || now - (state.lastLiteUiAt || 0) >= 75) {
      renderIkBranches(state.env.ikBranches);
      renderIkResult(state.env.ik, full);
      renderFkResult(state.env.fk, full);
      state.lastLiteUiAt = now;
    }
    if (!state.fkDrag.active && !state.fkDrag.dirty && !state.fkDrag.inflight) syncFkSlidersFromState(full);
    // FK 改变了位姿基准：把 IK 增量滑杆归零（滑杆表示相对当前位姿的增量）
    if (!state.ikDrag.active && !state.ikDrag.dirty && !state.ikDrag.inflight && !env.ik && env.fk) {
      resetIkDofValues(false);
    }
    ensureIkBranchesEnumerated();
    scheduleAnalysisRefresh(150);
  }

  function scheduleAnalysisRefresh(delay) {
    if (!state.ready) return;
    clearTimeout(state.analysisTimer);
    state.analysisTimer = setTimeout(() => {
      state.analysisTimer = null;
      refreshAnalysis();
    }, delay === undefined ? 180 : delay);
  }

  async function refreshAnalysis() {
    if (!state.ready || !state.env || state.env.session.stage !== 'ready') return;
    if (state.ikDrag.holding || state.ikDrag.active || state.ikDrag.dirty || state.ikDrag.inflight || state.fkDrag.active || state.fkDrag.dirty || state.fkDrag.inflight) {
      scheduleAnalysisRefresh(160);
      return;
    }
    const s = sid();
    if (!s) return;
    const seq = ++state.analysisSeq;
    try {
      const res = await apiPost('/api/analyze', { session_id: s });
      if (seq !== state.analysisSeq || s !== sid() || !state.ready) return;
      if (res.session) mergeDynamicSession(res.session);
      state.env.analysis = res.analysis || null;
      state.env.ik = res.ik !== undefined ? res.ik : state.env.ik;
      state.env.fk = res.fk !== undefined ? res.fk : state.env.fk;
      if (res.trend !== undefined) state.env.trend = res.trend;
      if (res.ik_branches !== undefined) state.env.ikBranches = res.ik_branches || null;
      const st = state.env.session;
      viewer.lastState = st;
      viewer.lastAnalysis = state.env.analysis;
      viewer.rebuildConstraints(state.env.analysis);
      viewer.rebuildAxes(state.env.analysis);
      viewer.applyVisibility();
      renderRight(state.env);
      updateHud(st, state.env.analysis);
      syncConstraintStatus(st.constraint_check, { toast: false });
      rebuildIkDofPanel(st, state.env.analysis, false);
      renderIkBranches(state.env.ikBranches);
      renderIkResult(state.env.ik, st);
      renderFkResult(state.env.fk, st);
      ensureIkBranchesEnumerated();
    } catch (err) {
      console.warn('螺旋分析刷新失败:', err.message);
    }
  }

  function handleEnvelope(env) {
    if (!env || !env.session) return;
    if (env.lite) { handleKinematicsLite(env); return; }
    const prevSession = state.sessionId;
    const prevStage = state.env && state.env.session ? state.env.session.stage : null;
    state.env = env;
    // IK 装配构型载荷统一挂在 state.env.ikBranches（与后端 env.ik_branches 对应）
    state.env.ikBranches = env.ik_branches || null;
    const st = env.session;
    if (state.targetPick && state.targetPick.stage !== st.stage) state.targetPick = null;
    state.sessionId = st.session_id;
    const isNewSession = prevSession !== st.session_id;
    if (isNewSession) {
      cancelIkDrag();
      cancelFkDrag();
      state.ikDrag = blankDragState();
      state.fkDrag = blankDragState();
      state.ikDof = blankIkDof();
      state.ikBranch = { busy: false, renderSig: '', autoTried: '' };
      state.lastIkMs = 0;
      state.lastFkMs = 0;
      state.lastConstraintError = false;
      state.analysisSeq++;
      clearTimeout(state.analysisTimer);
      state.analysisTimer = null;
      state.physSig = '';
      state.physRows = [];
      state.nav = blankNav();
      state.pickFilter = 'any';
      state.targetPick = null;
      state.pickPart = null;
      state.readyDraft = null;
      viewer.setFeaturePickables([]);
      viewer.setSelectionHighlight({ compIds: [], bodyIds: [] });
      viewer.setHiddenComponents(new Set());
      viewer.setHiddenBodies(new Set());
      hidePickTip();
      resetAnimationForSession();
      resetWizardModeling();
      if ($('export-links')) $('export-links').innerHTML = '';
      if ($('export-links-main')) $('export-links-main').innerHTML = '';
    }
    if (st.stage === 'ready' && state.wizard.modelDone && state.wizard.modelKey !== modelingSignature()) {
      resetWizardModeling();
    }
    updateHeader(env);
    // 完整响应优先：取消未完成的轻量拖动请求，避免过期 lite 覆盖
    cancelIkDrag();
    cancelFkDrag();
    state.ikDrag = blankDragState();
    state.fkDrag = blankDragState();
    state.analysisSeq++;
    clearTimeout(state.analysisTimer);
    state.analysisTimer = null;

    if (st.stage === 'step_config') {
      state.ready = false;
      state.readyDraft = null;
      state.fkSig = '';
      state.trendSig = '';
      const comps = (st.step && st.step.components) || [];
      let needAutoSuggest = false;
      // 仅在首次进入 STEP 阶段时初始化 builder；后续不覆盖用户编辑
      if (!state.step.cfg || !state.step.initializedSession || state.step.initializedSession !== st.session_id) {
        state.step = blankStepState();
        state.step.info = st.step || null;
        state.step.cfg = {
          name: (st.step && st.step.name) || 'step_model', template: '',
          links: comps.map((c) => ({ id: c.id, name: c.name, components: [c.id], material: 'aluminum', density: 2700, mass: null, collision_enabled: true, collision_approximation: '' })),
          joints: [], base: '', ee: '', drivers: [],
          physics: { collision_approximation: 'convexHull', self_collision: false },
        };
        state.step.initializedSession = st.session_id;
        needAutoSuggest = true;
      } else {
        state.step.info = st.step || null;
      }
      renderStepUI();
      viewer.buildFromStep(st.step);
      updateHud(st, null);
      viewer.applyVisibility();
      if (state.wizard.step === 'configure') {
        $('step-nav-panel').classList.remove('hidden');
        $('right-empty').classList.add('hidden');
        $('right-content').classList.add('hidden');
        renderTreePanel();
      }
      if (needAutoSuggest) setTimeout(() => { runFeatureSuggest(true); }, 30);
      if (isNewSession) setWizardStep('configure', true);
      else { renderWizard(true); refreshWizardGating(); }
      return;
    }

    if (st.stage === 'ready') {
      state.ready = true;
      if (env.analysis || isNewSession) state.step = blankStepState();
      // STEP 来源的模型进入 ready 后仍保留 BRep 特征面（后端已换算到所属刚体局部坐标系 f.frame === 'body'），
      // 供「选择过滤器 → 仅面」、3D 拾取/高亮与右侧「特征面」页签在建模 / 仿真阶段继续使用。
      if (st.source_type === 'step' && Array.isArray(st.features)) {
        state.step.features = st.features;
        state.step.featMeta = {
          stats: st.feature_stats || {}, suggested_base: '', suggested_ee: '', link_names: {},
        };
      }
      renderReadyStatic(env);
      renderFkSliders(st);
      updateDriverList(st);
      renderTrendInputs(st);
      renderIkBranches(state.env.ikBranches);
      renderIkResult(env.ik, st);
      renderFkResult(env.fk, st);
      syncConstraintStatus(st.constraint_check, { toast: false });
      viewer.updateFromEnvelope(env);
      // 刚体网格就绪后再挂特征面拾取网格（挂到刚体网格下，随运动学位姿一起运动）
      viewer.setFeaturePickables((state.step && state.step.features && state.step.features.length) ? state.step.features : []);
      if (state.wizard.step !== 'configure' && typeof applyNavHighlightToViewer === 'function') applyNavHighlightToViewer();
      rebuildIkDofPanel(st, env.analysis, true);
      renderRight(env);
      updateHud(st, env.analysis);
      viewer.applyVisibility();
      syncAnimationForState(st);
      renderPhysicsUI(st);
      renderCollisionUI(st);
      if (typeof updateSelFilterUI === 'function') updateSelFilterUI();
      if (isNewSession) setWizardStep('configure', true);
      else { renderWizard(true); refreshWizardGating(); }
      ensureIkBranchesEnumerated();
      return;
    }
  }

  // ===========================================================================
  // 6. 配置 / 导出 / 文件操作
  // ===========================================================================
  async function applyPlatforms(btn) {
    const s = sid();
    if (!s || !state.ready) return;
    setBtnLoading(btn, true);
    try {
      const res = await apiPost('/api/configure', {
        session_id: s,
        base: $('sel-base').value,
        ee: $('sel-ee').value,
      });
      handleEnvelope(res);
      showToast('平台映射已更新：已重新建立闭环运动学模型与螺旋分析', 'ok');
    } catch (err) {
      showToast('重新映射失败：' + err.message, 'err');
    } finally {
      setBtnLoading(btn, false);
    }
  }

  async function applyDrivers(btn) {
    const s = sid();
    if (!s || !state.ready) return;
    const ids = [];
    document.querySelectorAll('#driver-list input[data-driver-id]').forEach((inp) => {
      if (inp.checked) ids.push(inp.dataset.driverId);
    });
    setBtnLoading(btn, true);
    try {
      const res = await apiPost('/api/configure', { session_id: s, drivers: ids });
      handleEnvelope(res);
      showToast(`驱动件已更新（${ids.length} 个），已重算驱动雅可比与完备性`, 'ok');
    } catch (err) {
      showToast('应用驱动件失败：' + err.message, 'err');
    } finally {
      setBtnLoading(btn, false);
    }
  }

  async function resetQ() {
    const s = sid();
    if (!s || !state.ready) return;
    try {
      const res = await apiPost('/api/reset', { session_id: s });
      handleEnvelope(res);
      showToast('已回到装配零位', 'ok');
    } catch (err) {
      showToast('复位失败：' + err.message, 'err');
    }
  }

  function usdFileStem() {
    const nm = (state.env && state.env.session && state.env.session.name) || 'parallel_ik';
    return String(nm).replace(/[\\/:*?"<>|\s]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 60) || 'parallel_ik';
  }

  function usdSuggestedName() {
    const s = sid();
    return `${usdFileStem()}${s ? '_' + s : ''}.usda`;
  }

  function renderUsdExportLinks(res, savedName) {
    const serverLink = res.usd_url
      ? ` <a href="${esc(res.usd_url)}" download="${esc(res.file_name || '')}">再次下载服务端副本：${esc(res.file_name || '')}</a>`
      : '';
    const html = savedName
      ? `✅ 已保存到你选择的位置：<b>${esc(savedName)}</b>${serverLink}`
      : (res.usd_url ? `<a href="${esc(res.usd_url)}" download="${esc(res.file_name || '')}">下载当前 USD（含 UsdPhysics / RL 元数据）：${esc(res.file_name || '')}</a>` : '');
    if ($('export-links')) $('export-links').innerHTML = html;
    if ($('export-links-main')) $('export-links-main').innerHTML = html;
  }

  async function exportUsd(btn) {
    const s = sid();
    if (!s || !state.ready) return;
    if (state.exportingUsd) return;
    state.exportingUsd = true;
    setBtnLoading(btn, true);
    try {
      const canPick = typeof window.showSaveFilePicker === 'function';
      let fileHandle = null;
      if (canPick) {
        try {
          fileHandle = await window.showSaveFilePicker({
            suggestedName: usdSuggestedName(),
            types: [{ description: 'USD ASCII (*.usda)', accept: { 'text/plain': ['.usda'] } }],
          });
        } catch (err) {
          if (err && (err.name === 'AbortError' || /abort|cancel/i.test(String(err.message || '')))) {
            showToast('已取消导出 USD（未选择保存位置）');
            return;
          }
          // 浏览器策略禁止文件系统访问：回退到默认下载，并明确提示
          if (!(err && (err.name === 'SecurityError' || err.name === 'NotAllowedError' || err.name === 'TypeError'))) throw err;
          fileHandle = null;
        }
      }
      const res = await apiPost('/api/export_usd', { session_id: s });
      handleEnvelope(res);
      if (fileHandle) {
        const dl = await fetch(res.usd_url, { cache: 'no-store' });
        if (!dl.ok) throw new Error(`读取导出的 USD 失败（HTTP ${dl.status}）`);
        const blob = await dl.blob();
        let writable = null;
        try {
          writable = await fileHandle.createWritable();
          await writable.write(blob);
          await writable.close();
          writable = null;
        } catch (writeErr) {
          try { if (writable) await writable.abort(); } catch (_) { /* ignore */ }
          throw writeErr;
        }
        renderUsdExportLinks(res, fileHandle.name);
        const extWarn = /\.usda$/i.test(fileHandle.name) ? '' : '（提示：文件名未带 .usda 扩展名）';
        showToast(`USD 已保存到所选位置：${fileHandle.name}${extWarn}`, extWarn ? '' : 'ok');
      } else {
        // 回退：浏览器不支持 File System Access API 或策略禁止，走传统下载
        renderUsdExportLinks(res, '');
        showToast('当前浏览器不支持另存为对话框，已生成默认下载链接（下载时会保存到浏览器默认目录）');
      }
    } catch (err) {
      showToast('保存 USD 失败：' + err.message, 'err');
    } finally {
      state.exportingUsd = false;
      setBtnLoading(btn, false);
    }
  }

  async function exportReport(btn) {
    const s = sid();
    if (!s || !state.ready) return;
    setBtnLoading(btn, true);
    try {
      const res = await apiPost('/api/export_report', { session_id: s });
      const html = `<a href="${esc(res.report_url)}" download="${esc(res.file_name || '')}">下载分析报告：${esc(res.file_name || '')}</a>` +
        ` <a href="${esc(res.report_url)}" target="_blank" rel="noopener">在线查看</a>`;
      if ($('export-links')) $('export-links').innerHTML = html;
      if ($('export-links-main')) $('export-links-main').innerHTML = html;
      showToast('Markdown 分析报告已生成', 'ok');
    } catch (err) {
      showToast('导出报告失败：' + err.message, 'err');
    } finally {
      setBtnLoading(btn, false);
    }
  }

  function fileToBase64(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => {
        const r = String(reader.result || '');
        const idx = r.indexOf(',');
        resolve(idx >= 0 ? r.slice(idx + 1) : r);
      };
      reader.onerror = () => reject(new Error('读取本地文件失败'));
      reader.readAsDataURL(file);
    });
  }

  async function uploadFile(file) {
    if (!file) return;
    const btn = $('btn-open-file');
    setBtnLoading(btn, true);
    showToast('正在上传并解析 ' + file.name + '（STEP 三角化可能需要数秒）…');
    try {
      const b64 = await fileToBase64(file);
      const res = await apiPost('/api/upload', { filename: file.name, data_base64: b64 });
      // 新文件重置 STEP builder 记忆
      clearTimeout(suggestTimer);
      state.step = blankStepState();
      state.fkSig = '';
      state.trendSig = '';
      state.trendVals = {};
      handleEnvelope(res);
      if (res.session && res.session.stage === 'step_config') {
        state.lastStepFile = file;
        showToast('STEP 已解析：进入第二步配置 Link / 运动副 / 碰撞', 'ok');
      } else {
        state.lastStepFile = null;
        const tp = (res.session && res.session.source_type || 'file').toUpperCase();
        showToast(`${tp} 已导入：进入第二步确认 / 修改运动副与碰撞`, 'ok');
      }
    } catch (err) {
      showToast('导入失败：' + err.message, 'err');
    } finally {
      setBtnLoading(btn, false);
      $('file-input').value = '';
    }
  }

  async function loadSample(sampleId, btn) {
    const all = document.querySelectorAll('#sample-buttons .btn');
    all.forEach((b) => b.classList.remove('active-sample'));
    if (btn) btn.classList.add('active-sample');
    setBtnLoading(btn, true);
    try {
      const res = await apiPost('/api/open', { sample: sampleId });
      clearTimeout(suggestTimer);
      state.lastStepFile = null;
      state.step = blankStepState();
      state.fkSig = '';
      state.trendSig = '';
      state.trendVals = {};
      state.fkReqSeq++;
      handleEnvelope(res);
      showToast('已加载：' + res.session.name + '（进入第二步确认运动副与碰撞）', 'ok');
    } catch (err) {
      showToast('加载示例失败：' + err.message, 'err');
      if (btn) btn.classList.remove('active-sample');
    } finally {
      setBtnLoading(btn, false);
    }
  }

  async function loadSamplesCatalog() {
    try {
      const res = await api('/api/samples');
      state.samples = res.samples || [];
      const host = $('sample-buttons');
      host.innerHTML = '';
      for (const s of state.samples) {
        const b = document.createElement('button');
        b.type = 'button';
        b.className = 'btn sample-card';
        const kind = String(s.kind || '').toUpperCase();
        b.innerHTML = `<span class="sc-top"><span class="sc-name">${esc(s.name || s.id)}</span>${kind ? `<span class="sc-kind">${esc(kind)}</span>` : ''}</span>` +
          (s.description ? `<span class="sc-desc">${esc(s.description)}</span>` : '');
        b.title = s.description || '';
        if (!s.available) { b.disabled = true; b.title = '示例文件缺失，请先运行 scripts/make_samples.py'; }
        b.addEventListener('click', () => loadSample(s.id, b));
        host.appendChild(b);
      }
      // 向导式流程：不自动加载示例，停留在第一步由用户点击选择
      renderWizard(true);
    } catch (err) {
      console.error(err);
      showToast('读取示例列表失败：' + err.message, 'err');
    }
  }

  // ===========================================================================
  // 7. 事件绑定 & 初始化
  // ===========================================================================
  // ==========================================================================
  // 鼠标键位方案：按 UG/NX · SolidWorks · Creo · FreeCAD · Fusion 360 的原生导航习惯
  // 重映射鼠标按键（旋转 / 平移 / 缩放），并支持自定义。
  // 原理：老版 OrbitControls 在 onMouseDown 时按 event.button 读取 controls.mouseButtons，
  // 且对 ROTATE / PAN 遇 ctrl|meta|shift 会自动互换。这里在捕获阶段（capture）先按所选方案
  // 解析出「用户想要的动作」，再按互换规则做反变换写入 mouseButtons，使 OrbitControls
  // 最终执行的动作恰好等于键位方案要求的动作。
  // ==========================================================================
  const MOUSE_NAV_STORE_KEY = 'parik-ui-mouse';
  const NAV_BTN_NAME = { 0: '左键', 1: '中键', 2: '右键' };
  // MouseEvent.buttons 位掩码：左键=1，中键=4，右键=2（与 event.button 的 0/1/2 不同）
  const NAV_BTN_BIT = { 0: 1, 1: 4, 2: 2 };
  const NAV_ACTION_ORDER = ['rotate', 'pan', 'zoom'];
  const NAV_ACTION_META = {
    rotate: { name: '旋转', ico: '↻' },
    pan: { name: '平移', ico: '✥' },
    zoom: { name: '缩放', ico: '⤢' },
  };
  // 修饰键组合：规范键按字母序拼接 alt < ctrl < shift（Mac 上 meta 并入 ctrl）
  const NAV_MOD_OPTIONS = [
    { value: '', label: '无修饰键' },
    { value: 'shift', label: 'Shift' },
    { value: 'ctrl', label: 'Ctrl' },
    { value: 'ctrl+shift', label: 'Ctrl + Shift' },
    { value: 'alt', label: 'Alt' },
    { value: 'alt+shift', label: 'Alt + Shift' },
    { value: 'alt+ctrl', label: 'Alt + Ctrl' },
  ];
  // 触发器：{ btn: 0|1|2, mods?: 规范修饰键串, hold?: 0|1|2 }；hold = 需先按住的另一键（和弦手势）
  const MOUSE_NAV_PRESETS = {
    default: {
      name: '本软件默认', short: '默认', tag: '',
      desc: '左键旋转 · 右键平移 · 滚轮缩放',
      hint: '左键旋转 · 右键平移 · 滚轮缩放',
      primary: { rotate: { btn: 0, mods: '' }, pan: { btn: 2, mods: '' }, zoom: { btn: 1, mods: '' } },
      bindings: { rotate: [{ btn: 0 }], pan: [{ btn: 2 }], zoom: [{ btn: 1 }] },
    },
    nx: {
      name: 'UG / NX', short: 'UG/NX', tag: 'Siemens',
      desc: '中键旋转 · Shift+中键平移 · Ctrl+中键缩放',
      hint: '中键旋转 · Shift+中键平移 · Ctrl+中键缩放 · 滚轮缩放',
      primary: { rotate: { btn: 1, mods: '' }, pan: { btn: 1, mods: 'shift' }, zoom: { btn: 1, mods: 'ctrl' } },
      bindings: {
        rotate: [{ btn: 1 }],
        pan: [{ btn: 1, mods: 'shift' }, { btn: 2, hold: 1 }],
        zoom: [{ btn: 1, mods: 'ctrl' }, { btn: 0, hold: 1 }],
      },
    },
    sw: {
      name: 'SolidWorks', short: 'SolidWorks', tag: 'Dassault',
      desc: '中键旋转 · Ctrl+中键平移 · Shift+中键缩放',
      hint: '中键旋转 · Ctrl+中键平移 · Shift+中键缩放 · 滚轮缩放',
      primary: { rotate: { btn: 1, mods: '' }, pan: { btn: 1, mods: 'ctrl' }, zoom: { btn: 1, mods: 'shift' } },
      bindings: { rotate: [{ btn: 1 }], pan: [{ btn: 1, mods: 'ctrl' }], zoom: [{ btn: 1, mods: 'shift' }] },
    },
    creo: {
      name: 'Creo', short: 'Creo', tag: 'PTC',
      desc: '中键自旋 · Shift+中键平移 · Ctrl+中键缩放',
      hint: '中键自旋 · Shift+中键平移 · Ctrl+中键缩放 · 滚轮缩放',
      primary: { rotate: { btn: 1, mods: '' }, pan: { btn: 1, mods: 'shift' }, zoom: { btn: 1, mods: 'ctrl' } },
      bindings: { rotate: [{ btn: 1 }], pan: [{ btn: 1, mods: 'shift' }], zoom: [{ btn: 1, mods: 'ctrl' }] },
    },
    freecad: {
      name: 'FreeCAD', short: 'FreeCAD', tag: '开源',
      desc: '中键平移 · 中键+左键拖动旋转 · Shift+右键旋转',
      hint: '中键平移 · 中键+左键拖动旋转 · Shift+右键旋转 · 滚轮缩放',
      primary: { rotate: { btn: 2, mods: 'shift' }, pan: { btn: 1, mods: '' }, zoom: { btn: 2, mods: 'ctrl+shift' } },
      bindings: {
        rotate: [{ btn: 0, hold: 1 }, { btn: 2, hold: 1 }, { btn: 2, mods: 'shift' }],
        pan: [{ btn: 1 }, { btn: 2, mods: 'ctrl' }],
        zoom: [{ btn: 2, mods: 'ctrl+shift' }],
      },
    },
    fusion: {
      name: 'Fusion 360', short: 'Fusion 360', tag: 'Autodesk',
      desc: '中键平移 · Shift+中键旋转 · Ctrl+Shift+中键缩放',
      hint: '中键平移 · Shift+中键旋转 · 滚轮缩放 · Ctrl+Shift+中键缩放',
      primary: { rotate: { btn: 1, mods: 'shift' }, pan: { btn: 1, mods: '' }, zoom: { btn: 1, mods: 'ctrl+shift' } },
      bindings: { rotate: [{ btn: 1, mods: 'shift' }], pan: [{ btn: 1 }], zoom: [{ btn: 1, mods: 'ctrl+shift' }] },
    },
    custom: {
      name: '自定义', short: '自定义', tag: '',
      desc: '自由指定 旋转 / 平移 / 缩放 的鼠标键与修饰键',
      hint: '', primary: null, bindings: null,
    },
  };
  const mouseNav = {
    preset: 'default',
    custom: {
      rotate: { btn: 0, mods: '' },
      pan: { btn: 2, mods: '' },
      zoom: { btn: 1, mods: '' },
    },
  };
  // 当前按住的鼠标键位掩码（MouseEvent.buttons 同款：左=1 右=2 中=4），用于识别和弦手势里「新按下的键」
  const navPtr = { mask: 0 };

  function navModsLabel(mods) {
    if (!mods) return '';
    const parts = [];
    if (mods.indexOf('shift') >= 0) parts.push('Shift');
    if (mods.indexOf('ctrl') >= 0) parts.push('Ctrl');
    if (mods.indexOf('alt') >= 0) parts.push('Alt');
    return parts.join('+');
  }

  // 触发器 → 键帽 token 序列：如 Shift+中键 → ['Shift', '中键']；和弦 中键+左键 → ['中键', '左键']
  function navTriggerTokens(t) {
    const toks = [];
    const ml = navModsLabel(t.mods || '');
    if (ml) ml.split('+').forEach((k) => toks.push(k));
    if (t.hold !== undefined && t.hold !== null) {
      toks.push(NAV_BTN_NAME[t.hold]);
      toks.push(NAV_BTN_NAME[t.btn]);
    } else {
      toks.push(NAV_BTN_NAME[t.btn]);
    }
    return toks;
  }
  function navTriggerPlain(t) { return navTriggerTokens(t).join('+'); }

  function navCustomToBindings() {
    const c = mouseNav.custom;
    return {
      rotate: [{ btn: c.rotate.btn, mods: c.rotate.mods }],
      pan: [{ btn: c.pan.btn, mods: c.pan.mods }],
      zoom: [{ btn: c.zoom.btn, mods: c.zoom.mods }],
    };
  }
  function navCurrentBindings() {
    if (mouseNav.preset === 'custom') return navCustomToBindings();
    const p = MOUSE_NAV_PRESETS[mouseNav.preset] || MOUSE_NAV_PRESETS.default;
    return p.bindings;
  }
  function mouseNavHint() {
    if (mouseNav.preset !== 'custom') {
      const p = MOUSE_NAV_PRESETS[mouseNav.preset] || MOUSE_NAV_PRESETS.default;
      return p.hint;
    }
    const b = navCustomToBindings();
    const part = (key) => b[key].map(navTriggerPlain).join(' / ');
    return part('rotate') + '旋转 · ' + part('pan') + '平移 · ' + part('zoom') + '缩放 · 滚轮缩放';
  }

  // 事件修饰键 → 规范键串（alt < ctrl < shift）
  function navModsFromEvent(ev) {
    let s = '';
    if (ev.altKey) s += 'alt';
    if (ev.ctrlKey || ev.metaKey) s += (s ? '+' : '') + 'ctrl';
    if (ev.shiftKey) s += (s ? '+' : '') + 'shift';
    return s;
  }
  function navTriggerMatches(t, btn, mods, buttonsMask) {
    if (t.btn !== btn) return false;
    if ((t.mods || '') !== mods) return false;
    if (t.hold !== undefined && t.hold !== null) return !!(buttonsMask & NAV_BTN_BIT[t.hold]);
    return true;
  }
  // 按优先级 旋转 → 平移 → 缩放 解析按下 btn 时的动作；未命中返回 null（该拖动不做任何导航）
  function navResolveAction(btn, mods, buttonsMask) {
    const b = navCurrentBindings();
    for (let i = 0; i < NAV_ACTION_ORDER.length; i++) {
      const act = NAV_ACTION_ORDER[i];
      const list = b[act] || [];
      for (let j = 0; j < list.length; j++) {
        if (navTriggerMatches(list[j], btn, mods, buttonsMask)) return act;
      }
    }
    return null;
  }
  // 期望动作 → 写入 controls.mouseButtons 的 OrbitControls 动作码（对旧版修饰键互换做反变换）
  function navOrbitCode(desired, hasOrbitMod) {
    const M = THREE.MOUSE;
    if (desired === 'rotate') return hasOrbitMod ? M.PAN : M.ROTATE;
    if (desired === 'pan') return hasOrbitMod ? M.ROTATE : M.PAN;
    if (desired === 'zoom') return M.DOLLY;
    return -1;
  }
  // 捕获阶段先于 OrbitControls 的 pointerdown（冒泡）执行
  function onNavPointerDown(ev) {
    const controls = viewer.controls;
    if (!controls) return;
    if (ev.pointerType && ev.pointerType !== 'mouse' && ev.pointerType !== 'pen') return;
    const btn = ev.button;
    const key = btn === 0 ? 'LEFT' : btn === 1 ? 'MIDDLE' : btn === 2 ? 'RIGHT' : '';
    if (!key) return;
    const act = navResolveAction(btn, navModsFromEvent(ev), ev.buttons || 0);
    const hasOrbitMod = !!(ev.ctrlKey || ev.metaKey || ev.shiftKey);
    controls.mouseButtons[key] = navOrbitCode(act, hasOrbitMod);
  }
  // 和弦手势：Pointer Events 规范下，按住某键时再按下另一键不会再触发 pointerdown，
  // 而是触发 pointermove（buttons 新增一位，button 指向新按下的键）。这里检测新增按键，
  // 按当前方案解析为导航动作后合成一次 pointerdown 交给 OrbitControls 切换状态。
  function onNavPointerMove(ev) {
    const prev = navPtr.mask;
    const cur = ev.buttons || 0;
    navPtr.mask = cur;
    const added = cur & ~prev;
    if (!added) return;
    const controls = viewer.controls;
    const cv = viewer.renderer && viewer.renderer.domElement;
    if (!controls || !cv) return;
    for (let b = 0; b < 3; b++) {
      if (!(added & NAV_BTN_BIT[b])) continue;
      const act = navResolveAction(b, navModsFromEvent(ev), cur);
      if (!act) continue;
      const key = b === 0 ? 'LEFT' : b === 1 ? 'MIDDLE' : 'RIGHT';
      controls.mouseButtons[key] = navOrbitCode(act, !!(ev.ctrlKey || ev.metaKey || ev.shiftKey));
      let pe = null;
      try {
        pe = new PointerEvent('pointerdown', {
          bubbles: true, cancelable: true, composed: true,
          pointerId: ev.pointerId, pointerType: 'mouse', isPrimary: true,
          button: b, buttons: cur,
          clientX: ev.clientX, clientY: ev.clientY, screenX: ev.screenX, screenY: ev.screenY,
          ctrlKey: ev.ctrlKey, shiftKey: ev.shiftKey, altKey: ev.altKey, metaKey: ev.metaKey,
        });
      } catch (e) { pe = null; }
      if (pe) cv.dispatchEvent(pe);
    }
  }

  function navSaveState() {
    try {
      localStorage.setItem(MOUSE_NAV_STORE_KEY, JSON.stringify({ preset: mouseNav.preset, custom: mouseNav.custom }));
    } catch (e) { /* ignore */ }
  }
  function navLoadState() {
    try {
      const raw = localStorage.getItem(MOUSE_NAV_STORE_KEY);
      if (!raw) return;
      const o = JSON.parse(raw);
      if (!o || typeof o !== 'object') return;
      const isBtn = (v) => v === 0 || v === 1 || v === 2;
      const isMod = (v) => NAV_MOD_OPTIONS.some((m) => m.value === (v || ''));
      NAV_ACTION_ORDER.forEach((k) => {
        const it = o.custom && o.custom[k];
        if (it && isBtn(it.btn) && isMod(it.mods)) mouseNav.custom[k] = { btn: it.btn, mods: it.mods || '' };
      });
      if (typeof o.preset === 'string' && MOUSE_NAV_PRESETS[o.preset]) mouseNav.preset = o.preset;
    } catch (e) { /* ignore */ }
  }

  // 同步 HUD 底部提示文字 + 按钮标签 + 弹层角标
  function navSyncChrome() {
    const p = MOUSE_NAV_PRESETS[mouseNav.preset] || MOUSE_NAV_PRESETS.default;
    const label = $('btn-mouse-nav-label');
    if (label) label.textContent = p.short || p.name;
    const hint = $('hud-hint-text');
    if (hint) {
      const t = state.presentation
        ? '演示视图：已隐藏关节/力线/转轴/标签等叠加层 · 点击「演示」恢复'
        : mouseNavHint();
      hint.textContent = t;
      hint.title = t;
    }
    const badge = $('mn-cur-badge');
    if (badge) badge.textContent = p.name;
    layoutHudBottom();
  }

  // HUD 底部布局：窄视口（3D 视口 < 1000px）下，右下角键位提示条与左下角图例放不进同一行时，
  // 把提示条叠放到图例上方，避免长键位提示遮挡图例文字
  function layoutHudBottom() {
    const wrap = $('viewport-wrap');
    const legend = $('hud-legend');
    const hud = $('hud-bottom');
    if (!wrap || !legend || !hud) return;
    if (state.presentation || wrap.clientWidth >= 1000) {
      hud.style.bottom = '';
      wrap.classList.remove('hud-stack');
    } else {
      wrap.classList.add('hud-stack');
      hud.style.bottom = '';
      const wr = wrap.getBoundingClientRect();
      const lr = legend.getBoundingClientRect();
      if (lr.height > 0) hud.style.bottom = Math.max(46, Math.round(wr.bottom - lr.top + 8)) + 'px';
    }
    const pop = $('mouse-nav-pop');
    if (pop && !pop.classList.contains('hidden')) navPlacePopover();
  }
  // 弹层底边对齐到键位提示条上方（提示条叠放到图例上方时动态跟随）
  function navPlacePopover() {
    const pop = $('mouse-nav-pop');
    const wrap = $('viewport-wrap');
    const hud = $('hud-bottom');
    if (!pop || !wrap || !hud) return;
    const wr = wrap.getBoundingClientRect();
    const hr = hud.getBoundingClientRect();
    const bottom = Math.max(48, Math.round(wr.bottom - hr.top + 8));
    pop.style.bottom = bottom + 'px';
    // 上方剩余空间不足时内部滚动，保证弹层顶部不越出视口
    const avail = Math.round(wr.height - bottom - 10);
    pop.style.maxHeight = Math.max(240, avail) + 'px';
  }

  function navPopOpen() {
    const pop = $('mouse-nav-pop');
    return !!(pop && !pop.classList.contains('hidden'));
  }
  function navPopSet(open) {
    const pop = $('mouse-nav-pop');
    const btn = $('btn-mouse-nav');
    if (!pop) return;
    pop.classList.toggle('hidden', !open);
    if (btn) btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    if (open) {
      navPlacePopover();
      navRenderPop();
    }
  }
  function navSetPreset(id) {
    if (!MOUSE_NAV_PRESETS[id]) id = 'default';
    mouseNav.preset = id;
    navSaveState();
    navSyncChrome();
    if (navPopOpen()) navRenderPop();
  }

  function navKeyChip(key) { return '<span class="mn-key">' + esc(key) + '</span>'; }
  function navTriggerChips(t) {
    return navTriggerTokens(t).map(navKeyChip).join('<span class="mn-plus">+</span>');
  }
  // 非和弦主触发之间的冲突（和弦手势独立占位，不参与冲突判定）
  function navFindConflicts(bindings) {
    const seen = new Map();
    const conflicts = [];
    NAV_ACTION_ORDER.forEach((act) => {
      (bindings[act] || []).forEach((t) => {
        if (t.hold !== undefined && t.hold !== null) return;
        const k = (t.mods || '') + '|' + t.btn;
        if (seen.has(k)) conflicts.push({ a: seen.get(k), b: act, mods: t.mods || '', btn: t.btn });
        else seen.set(k, act);
      });
    });
    return conflicts;
  }
  function navRenderConflict() {
    const box = $('mn-conflict');
    if (!box) return;
    const list = navFindConflicts(navCurrentBindings());
    if (!list.length) { box.classList.add('hidden'); box.textContent = ''; return; }
    const txt = list.map((c) => {
      const k = navTriggerPlain({ btn: c.btn, mods: c.mods });
      return '「' + k + '」同时绑定了' + NAV_ACTION_META[c.a].name + '与' + NAV_ACTION_META[c.b].name +
        '，按 旋转 → 平移 → 缩放 优先级生效（' + NAV_ACTION_META[c.a].name + '）';
    }).join('；');
    box.textContent = '⚠ 键位冲突：' + txt + '。';
    box.classList.remove('hidden');
  }

  function navRenderPop() {
    const presetBox = $('mn-presets');
    const detailBox = $('mn-detail');
    const rowsBox = $('mn-rows');
    if (!presetBox || !detailBox || !rowsBox) return;
    const cur = mouseNav.preset;
    const curP = MOUSE_NAV_PRESETS[cur] || MOUSE_NAV_PRESETS.default;

    // 1) 预设卡片
    const order = ['default', 'nx', 'sw', 'creo', 'freecad', 'fusion', 'custom'];
    presetBox.innerHTML = order.map((id) => {
      const p = MOUSE_NAV_PRESETS[id];
      const on = id === cur;
      const tag = p.tag ? '<span class="mn-item-tag">' + esc(p.tag) + '</span>' : '';
      return '<button type="button" class="mn-item' + (on ? ' active' : '') + '" role="radio" aria-checked="' + (on ? 'true' : 'false') + '" data-nav-preset="' + id + '">' +
          '<span class="mn-radio" aria-hidden="true"></span>' +
          '<span class="mn-item-txt"><span class="mn-item-name">' + esc(p.name) + tag + '</span>' +
          '<span class="mn-item-desc">' + esc(p.desc) + '</span></span>' +
        '</button>';
    }).join('');

    // 2) 当前方案完整绑定（含和弦触发）；滚轮缩放恒定生效
    const bindings = navCurrentBindings();
    let html = '';
    NAV_ACTION_ORDER.forEach((act) => {
      html += '<span class="mn-bind" data-nav-bind="' + act + '"><span class="mn-bind-act">' + NAV_ACTION_META[act].name + '</span>' +
        bindings[act].map(navTriggerChips).join('<span class="mn-or">或</span>') + '</span>';
    });
    html += '<span class="mn-wheel-note" title="滚轮缩放不受方案影响，始终可用">滚轮 ↕ 缩放</span>';
    detailBox.innerHTML = html;

    // 3) 自定义编辑器：显示当前方案的 3 项主绑定；改动任一即切「自定义」
    const curSel = cur === 'custom' ? mouseNav.custom : curP.primary;
    rowsBox.innerHTML = NAV_ACTION_ORDER.map((act) => {
      const sel = { btn: curSel[act].btn, mods: curSel[act].mods || '' };
      const btnOpts = [0, 1, 2].map((b) => '<option value="' + b + '"' + (b === sel.btn ? ' selected' : '') + '>' + NAV_BTN_NAME[b] + '</option>').join('');
      const modOpts = NAV_MOD_OPTIONS.map((m) => '<option value="' + m.value + '"' + (m.value === sel.mods ? ' selected' : '') + '>' + m.label + '</option>').join('');
      return '<div class="mn-row" data-nav-row="' + act + '">' +
          '<span class="mn-row-act"><span class="mn-row-ico" aria-hidden="true">' + NAV_ACTION_META[act].ico + '</span>' + NAV_ACTION_META[act].name + '</span>' +
          '<select data-nav-act="' + act + '" data-nav-kind="btn" aria-label="' + NAV_ACTION_META[act].name + '：鼠标按键">' + btnOpts + '</select>' +
          '<select data-nav-act="' + act + '" data-nav-kind="mod" aria-label="' + NAV_ACTION_META[act].name + '：修饰键">' + modOpts + '</select>' +
        '</div>';
    }).join('');

    const editSub = $('mn-edit-sub');
    if (editSub) {
      if (cur === 'custom') {
        editSub.textContent = '正在编辑自定义方案 · 立即生效';
      } else {
        const hasExtra = NAV_ACTION_ORDER.some((a) => (bindings[a] || []).length > 1 || (bindings[a] || []).some((t) => t.hold !== undefined && t.hold !== null));
        editSub.textContent = hasExtra
          ? '改动任一即切到「自定义」（仅保留主绑定，不含和弦附加手势）'
          : '修改任意一项即切到「自定义」';
      }
    }
    navRenderConflict();
  }

  function onNavRowChange(ev) {
    const sel = ev.target && ev.target.closest ? ev.target.closest('select[data-nav-act]') : null;
    if (!sel) return;
    const act = sel.dataset.navAct;
    const kind = sel.dataset.navKind;
    // 以当前显示的三项主绑定为草稿，再改其中一项 → 切到「自定义」
    const cur = mouseNav.preset === 'custom' ? mouseNav.custom : MOUSE_NAV_PRESETS[mouseNav.preset].primary;
    const draft = {
      rotate: { btn: cur.rotate.btn, mods: cur.rotate.mods || '' },
      pan: { btn: cur.pan.btn, mods: cur.pan.mods || '' },
      zoom: { btn: cur.zoom.btn, mods: cur.zoom.mods || '' },
    };
    if (kind === 'btn') draft[act].btn = parseInt(sel.value, 10);
    else draft[act].mods = sel.value;
    mouseNav.custom = draft;
    mouseNav.preset = 'custom';
    navSaveState();
    navSyncChrome();
    navRenderPop();
  }

  function initMouseNav() {
    navLoadState();
    const cv = viewer.renderer && viewer.renderer.domElement;
    if (cv) {
      cv.addEventListener('pointerdown', onNavPointerDown, true);
      cv.addEventListener('pointermove', onNavPointerMove, true);
    }
    // 全程维护「当前按住的键位掩码」（含在画布外按下 / 松开的情况）
    navPtr.mask = 0;
    document.addEventListener('pointerdown', (ev) => { navPtr.mask = ev.buttons || 0; }, true);
    document.addEventListener('pointerup', (ev) => { navPtr.mask = ev.buttons || 0; }, true);
    document.addEventListener('pointercancel', () => { navPtr.mask = 0; }, true);
    // HUD 底部提示条随视口宽度 / 图例换行自动避让
    window.addEventListener('resize', layoutHudBottom);
    if (window.ResizeObserver) {
      const ro = new ResizeObserver(() => layoutHudBottom());
      const wrapEl = $('viewport-wrap');
      const legendEl = $('hud-legend');
      if (wrapEl) ro.observe(wrapEl);
      if (legendEl) ro.observe(legendEl);
    }
    navSyncChrome();
    const btn = $('btn-mouse-nav');
    const pop = $('mouse-nav-pop');
    if (!btn || !pop) return;
    btn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      navPopSet(!navPopOpen());
    });
    const closeBtn = $('mn-close');
    if (closeBtn) closeBtn.addEventListener('click', () => navPopSet(false));
    const resetBtn = $('mn-reset');
    if (resetBtn) {
      resetBtn.addEventListener('click', () => {
        mouseNav.custom = {
          rotate: { btn: 0, mods: '' },
          pan: { btn: 2, mods: '' },
          zoom: { btn: 1, mods: '' },
        };
        mouseNav.preset = 'default';
        navSaveState();
        navSyncChrome();
        navRenderPop();
      });
    }
    const presetBox = $('mn-presets');
    if (presetBox) {
      presetBox.addEventListener('click', (ev) => {
        const it = ev.target && ev.target.closest ? ev.target.closest('[data-nav-preset]') : null;
        if (!it) return;
        const id = it.dataset.navPreset;
        if (id === mouseNav.preset) return;
        navSetPreset(id);
      });
    }
    const rowsBox = $('mn-rows');
    if (rowsBox) rowsBox.addEventListener('change', onNavRowChange);
    // 点击弹层外部 / Esc 关闭
    document.addEventListener('pointerdown', (ev) => {
      if (!navPopOpen()) return;
      const t = ev.target;
      if (pop.contains(t) || btn.contains(t)) return;
      navPopSet(false);
    }, true);
    document.addEventListener('keydown', (ev) => {
      if (ev.key === 'Escape' && navPopOpen()) {
        ev.stopPropagation();
        navPopSet(false);
      }
    }, true);
  }

  function bindReadyEvents() {
    const selFilter = $('sel-filter');
    if (selFilter) selFilter.addEventListener('change', (e) => setPickFilter(e.target.value));
    document.querySelectorAll('[data-target-pick]').forEach((btn) => {
      btn.addEventListener('click', () => startTargetPick(btn.dataset.targetStage, btn.dataset.targetPick));
    });
    $('btn-apply-platforms').addEventListener('click', (e) => applyPlatforms(e.currentTarget));
    $('btn-apply-drivers').addEventListener('click', (e) => applyDrivers(e.currentTarget));
    $('btn-solve-ik').addEventListener('click', () => solveIkNow());
    $('btn-reset-q').addEventListener('click', resetQ);
    // IK 装配构型（肘部装配支路）选择器：卡片点击 / 自动跟随 / 重新枚举
    const ikBranchCards = $('ik-branch-cards');
    if (ikBranchCards) {
      ikBranchCards.addEventListener('click', (ev) => {
        const card = ev.target && ev.target.closest ? ev.target.closest('[data-ik-branch]') : null;
        if (!card || card.disabled) return;
        selectIkBranch(Number(card.dataset.ikBranch));
      });
    }
    const btnIkBranchAuto = $('btn-ik-branch-auto');
    if (btnIkBranchAuto) btnIkBranchAuto.addEventListener('click', () => setIkBranchAuto());
    const btnIkBranchRefresh = $('btn-ik-branch-refresh');
    if (btnIkBranchRefresh) btnIkBranchRefresh.addEventListener('click', () => refreshIkBranches({ silent: false }));
    $('btn-target-reset').addEventListener('click', () => {
      const st = state.env && state.env.session;
      if (!st || st.stage !== 'ready') return;
      cancelIkDrag();
      state.ikDrag = blankDragState();
      resetIkDofValues(true);
    });

    // FK 按钮
    $('btn-sync-fk').addEventListener('click', () => {
      if (state.env && state.env.session && state.ready) {
        syncFkSlidersFromState(state.env.session);
        showToast('滑块已同步到当前驱动值');
      }
    });
    $('btn-solve-fk').addEventListener('click', () => {
      solveFk(true);
    });

    // 趋势
    $('sel-trend-mode').addEventListener('change', (e) => {
      const drv = e.target.value === 'drivers';
      $('trend-driver-inputs').classList.toggle('hidden', !drv);
      $('trend-ee-inputs').classList.toggle('hidden', drv);
    });
    $('btn-trend').addEventListener('click', (e) => computeTrend(e.currentTarget));
    $('chk-show-trend').addEventListener('change', () => viewer.applyVisibility());

    // 导出
    $('btn-export-usd').addEventListener('click', (e) => exportUsd(e.currentTarget));
    $('btn-export-report').addEventListener('click', (e) => exportReport(e.currentTarget));

    bindAnimEvents();
    bindPhysicsEvents();
    bindDynEvents();

    // 视图切换
    document.querySelectorAll('.toggle-btn').forEach((b) => {
      b.addEventListener('click', () => {
        const key = b.dataset.toggle;
        state.show[key] = !state.show[key];
        b.classList.toggle('active', state.show[key]);
        viewer.applyVisibility();
      });
    });
    $('btn-view-fit').addEventListener('click', () => viewer.setView('iso'));
    const presBtn = $('btn-present');
    if (presBtn) presBtn.addEventListener('click', togglePresentationView);
    $('btn-view-iso').addEventListener('click', () => viewer.setView('iso'));
    $('btn-view-top').addEventListener('click', () => viewer.setView('top'));
    $('btn-view-front').addEventListener('click', () => viewer.setView('front'));

    // 鼠标键位方案（UG/NX · SolidWorks · Creo · FreeCAD · Fusion 360 · 自定义）
    initMouseNav();
  }

  function bindWizardEvents() {
    document.querySelectorAll('#wizard-steps .wstep').forEach((b) => {
      b.addEventListener('click', () => {
        const target = b.dataset.wstep;
        if (target === 'import') { setWizardStep('import'); return; }
        if (target === 'configure') {
          if (!hasSession()) { showToast('请先导入模型（STEP / USD / URDF）', 'err'); return; }
          setWizardStep('configure');
          return;
        }
        if (target === 'model') {
          if (!hasSession()) { showToast('请先导入模型（STEP / USD / URDF）', 'err'); return; }
          const st = state.env && state.env.session;
          if (!st || st.stage !== 'ready') { showToast('请先在第二步完成配置并点击「下一步：生成 USD 并进入建模计算」', 'err'); return; }
          setWizardStep('model');
          return;
        }
        if (target === 'simulate') { setWizardStep('simulate'); return; }
      });
    });
    const on = (id, ev, fn) => { const el = $(id); if (el) el.addEventListener(ev, fn); };
    on('btn-to-configure', 'click', () => setWizardStep('configure'));
    on('btn-back-import', 'click', () => setWizardStep('import'));
    on('btn-to-model', 'click', (e) => proceedToModeling(e.currentTarget));
    on('btn-model-back', 'click', () => setWizardStep('configure'));
    on('btn-run-modeling', 'click', (e) => runModeling(e.currentTarget));
    on('btn-to-simulate', 'click', () => setWizardStep('simulate'));
    on('btn-back-model', 'click', () => setWizardStep('model'));
    on('btn-top-export-usd', 'click', (e) => exportUsd(e.currentTarget));
    on('btn-export-usd-main', 'click', (e) => exportUsd(e.currentTarget));
    on('btn-export-report-main', 'click', (e) => exportReport(e.currentTarget));

    // 运动副编辑卡：类型变化时切换轴向/限位可编辑状态
    const jhost = $('ready-joints-list');
    if (jhost) {
      jhost.addEventListener('change', (ev) => {
        const t = ev.target;
        // ---- 新建运动副草稿卡：类型 / 父·子刚体 / 特征面选择 ----
        if (t && t.matches && t.matches('select[data-rjd-field]')) {
          const d = state.readyDraft;
          if (!d) return;
          const st = state.env && state.env.session;
          const field = t.dataset.rjdField;
          if (field === 'type') {
            const prev = d.type;
            d.type = t.value;
            clearReadyDraftPick();
            if (d.type === 'fixed') {
              d.parent_fid = ''; d.child_fid = '';
            } else {
              const okFace = (bid, fid) => {
                if (!fid) return '';
                const feats = readyBodyFeatures(st, bid, d.type);
                return feats.some((x) => String(x.fid) === String(fid)) ? fid : '';
              };
              d.parent_fid = okFace(d.parent, d.parent_fid);
              d.child_fid = okFace(d.child, d.child_fid);
            }
            if (prev !== d.type) {
              if (d.type === 'revolute') { d.lower = '-150'; d.upper = '150'; }
              else if (d.type === 'prismatic') { d.lower = '-100'; d.upper = '100'; }
              else { d.lower = ''; d.upper = ''; }
            }
            d.resolve = null;
            if (st) renderReadyJoints(st);
            resolveReadyDraft();
            return;
          }
          if (field === 'parent' || field === 'child') {
            const key = field;
            const fkey = field === 'parent' ? 'parent_fid' : 'child_fid';
            if (String(d[key]) !== String(t.value)) d[fkey] = '';
            d[key] = t.value;
            clearReadyDraftPick();
            d.resolve = null;
            if (st) renderReadyJoints(st);
            resolveReadyDraft();
            return;
          }
        }
        if (t && t.matches && t.matches('select[data-rjd-face]')) {
          const d = state.readyDraft;
          if (!d) return;
          const st = state.env && state.env.session;
          const role = t.dataset.rjdFace;
          if (role === 'parent') d.parent_fid = t.value || '';
          else d.child_fid = t.value || '';
          clearReadyDraftPick();
          d.resolve = null;
          if (st) renderReadyJoints(st);
          resolveReadyDraft();
          return;
        }
        if (t && t.matches && t.matches('select[data-rj-parent], select[data-rj-child]') && state.pickPart) cancelPartPick(true);
        if (t && t.matches && t.matches('select[data-rj-type]')) {
          if (state.pickPart) cancelPartPick(true);
          const card = t.closest('[data-rj-card]');
          const prev = card ? (card.dataset.rjType || '') : '';
          const lo = card ? card.querySelector('input[data-rj-lower]') : null;
          const hi = card ? card.querySelector('input[data-rj-upper]') : null;
          if (lo && hi) {
            if (!prev || prev === t.value) {
              if (t.value === 'revolute') {
                if (lo.value.trim() === '') lo.value = '-180';
                if (hi.value.trim() === '') hi.value = '180';
              } else if (t.value === 'prismatic') {
                if (lo.value.trim() === '') lo.value = '-100';
                if (hi.value.trim() === '') hi.value = '100';
              }
            } else if (t.value === 'revolute') {
              lo.value = '-180'; hi.value = '180';
            } else if (t.value === 'prismatic') {
              lo.value = '-100'; hi.value = '100';
            } else {
              lo.value = ''; hi.value = '';
            }
          }
          if (card) card.dataset.rjType = t.value;
          updateReadyJointCardControls(card);
        }
      });
      jhost.addEventListener('input', (ev) => {
        const t = ev.target;
        if (t && t.matches && t.matches('input[data-rjd-field]')) {
          const d = state.readyDraft;
          if (!d) return;
          const field = t.dataset.rjdField;
          if (field === 'name' || field === 'lower' || field === 'upper') {
            d[field] = t.value;
            updateReadyDraftResolveUI();
          }
        }
        if (t && t.matches && t.matches('input[data-rj-lower], input[data-rj-upper]')) {
          const card = t.closest('[data-rj-card]');
          if (card) updateReadyJointCardControls(card);
        }
      });
    }
    on('btn-add-ready-joint', 'click', () => newReadyDraftJoint());
    on('btn-apply-joints', 'click', (e) => applyJoints(e.currentTarget));

    // ready 阶段：左侧关节卡片与右侧模型树选择同步
    const readyRoot = $('left-configure-ready');
    if (readyRoot) {
      readyRoot.addEventListener('focusin', (ev) => {
        const card = ev.target.closest ? ev.target.closest('.rj-card') : null;
        if (card && card.dataset.rjId) selectNavItem('joint', card.dataset.rjId, { scrollLeft: false });
      });
      readyRoot.addEventListener('click', (ev) => {
        const cancelD = ev.target.closest('[data-rjd-cancel]');
        if (cancelD) { cancelReadyDraft(); return; }
        const addD = ev.target.closest('[data-rjd-add]');
        if (addD) { addReadyDraftJoint(addD); return; }
        const dfp = ev.target.closest('[data-rjd-face-pick]');
        if (dfp) { startReadyDraftFacePick(dfp.dataset.rjdFacePick); return; }
        const dpp = ev.target.closest('[data-rjd-part-pick]');
        if (dpp) { startReadyDraftPartPick(dpp.dataset.rjdPartPick); return; }
        const pb = ev.target.closest('[data-rj-part-pick]');
        if (pb) {
          const card = pb.closest('[data-rj-card]');
          if (card && card.dataset.rjId) startReadyPartPick(card.dataset.rjId, pb.dataset.rjPartPick);
          return;
        }
        const db = ev.target.closest('[data-rj-delete]');
        if (db) {
          const card = db.closest('[data-rj-card]');
          if (card && card.dataset.rjId) deleteReadyJoint(card.dataset.rjId);
          return;
        }
        if (ev.target.closest('button')) return;
        const card = ev.target.closest('.rj-card');
        if (card && card.dataset.rjId) selectNavItem('joint', card.dataset.rjId, { scrollLeft: false });
      });
    }

    // 碰撞卡：取消启用时禁用近似下拉
    const chost = $('collision-bodies');
    if (chost) {
      chost.addEventListener('change', (ev) => {
        const t = ev.target;
        if (t && t.matches && t.matches('input[data-col-enabled]')) {
          const row = t.closest('.col-row');
          const sel = row ? row.querySelector('select[data-col-approx]') : null;
          if (sel) sel.disabled = !t.checked;
        }
      });
    }
    on('btn-collision-apply', 'click', (e) => applyCollision(e.currentTarget));
  }

  // ============ 界面整体色调：明亮 / 昏暗 ============
  const THEME_STORAGE_KEY = 'parik-ui-theme';

  function normalizeTheme(v) {
    return v === 'light' ? 'light' : 'dark';
  }

  function applyTheme(theme, opts) {
    const th = normalizeTheme(theme);
    const options = opts || {};
    document.documentElement.dataset.theme = th;
    if (!options.noSave) {
      try { localStorage.setItem(THEME_STORAGE_KEY, th); } catch (e) { /* ignore */ }
    }
    const sw = $('theme-switch');
    if (sw) {
      sw.dataset.theme = th;
      sw.querySelectorAll('[data-theme-opt]').forEach((b) => {
        const on = b.dataset.themeOpt === th;
        b.classList.toggle('active', on);
        b.setAttribute('aria-pressed', on ? 'true' : 'false');
      });
    }
    if (typeof viewer !== 'undefined' && viewer && typeof viewer.applyTheme === 'function') {
      viewer.applyTheme(th);
    }
    if (!options.silent) {
      showToast(th === 'light' ? '已切换为明亮色调' : '已切换为昏暗色调', 'ok');
    }
  }

  function initTheme() {
    let saved = 'dark';
    try {
      const v = localStorage.getItem(THEME_STORAGE_KEY);
      if (v === 'light' || v === 'dark') saved = v;
    } catch (e) { /* ignore */ }
    applyTheme(saved, { noSave: true, silent: true });
    const sw = $('theme-switch');
    if (sw) {
      sw.addEventListener('click', (ev) => {
        const btn = ev.target && ev.target.closest && ev.target.closest('[data-theme-opt]');
        if (!btn) return;
        applyTheme(btn.dataset.themeOpt);
      });
    }
  }

  function init() {
    viewer.init();
    initTheme();
    // 删除按钮按下时不让输入框失焦触发的重渲染把按钮替换掉，避免 click 被吞掉
    document.addEventListener('pointerdown', (ev) => {
      const t = ev.target && ev.target.closest && ev.target.closest('button[data-remove-joint], button[data-prop-act="del-joint"], button[data-rj-delete]');
      if (t) ev.preventDefault();
    }, true);

    // 顶栏文件
    $('btn-open-file').addEventListener('click', () => $('file-input').click());
    $('file-input').addEventListener('change', (e) => {
      const f = e.target.files && e.target.files[0];
      if (f) uploadFile(f);
    });

    // 第一步导入区：点击 / 拖拽
    const drop = $('import-drop');
    if (drop) {
      drop.addEventListener('click', () => $('file-input').click());
      drop.addEventListener('dragover', (e) => { e.preventDefault(); drop.classList.add('dragover'); });
      drop.addEventListener('dragleave', () => { drop.classList.remove('dragover'); });
      drop.addEventListener('drop', (e) => {
        e.preventDefault();
        drop.classList.remove('dragover');
        const f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
        if (f) uploadFile(f);
      });
    }

    // 拖拽上传（3D 视口）
    const vp = $('viewport-wrap');
    vp.addEventListener('dragover', (e) => { e.preventDefault(); vp.style.outline = '2px dashed rgba(56,189,248,.6)'; vp.style.outlineOffset = '-6px'; });
    vp.addEventListener('dragleave', () => { vp.style.outline = 'none'; });
    vp.addEventListener('drop', (e) => {
      e.preventDefault();
      vp.style.outline = 'none';
      const f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
      if (f) uploadFile(f);
    });

    initStepEvents();
    initNavEvents();
    initHiddenPill();
    bindReadyEvents();
    bindWizardEvents();
    setWizardStep('import', true);
    loadSamplesCatalog();

    window.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && state.targetPick) {
        e.preventDefault();
        cancelTargetPick();
        return;
      }
      if (e.key === 'Escape' && state.readyDraft && state.readyDraft.pickRole) {
        e.preventDefault();
        cancelReadyDraftFacePick();
        return;
      }
      if (e.key === 'Escape' && state.pickPart) {
        e.preventDefault();
        cancelPartPick();
        return;
      }
      if (e.key === 'Escape' && state.step && state.step.pick) {
        e.preventDefault();
        cancelFacePick();
        return;
      }
      if (e.key === 'f' && (e.metaKey || e.ctrlKey)) return;
      if (e.key === 'f' && !/INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName)) viewer.setView('iso');
    });
  }

  // 只读调试句柄（自动化回归用：读取相机姿态与当前键位方案；不暴露可写对象）
  window.__parikDebug = {
    // 零件显隐状态快照（只读，自动化回归用）
    vis() {
      const st = state.env && state.env.session;
      const menu = $('vp-ctx-menu');
      const pill = $('hidden-pill');
      const out = {
        stage: st ? st.stage : null,
        wizard: state.wizard.step,
        unitCount: 0, hiddenCount: 0, visibleCount: 0,
        hiddenComps: [], hiddenBodies: [], hiddenFeatLinks: [],
        units: [],
        pillVisible: !!(pill && !pill.classList.contains('hidden')),
        pillText: pill ? pill.innerText.replace(/\s+/g, ' ').trim() : '',
        menuOpen: !!(menu && !menu.classList.contains('hidden')),
        menuUnit: menu ? (menu.dataset.visUnit || '') : '',
        menuHead: '', menuSub: '', menuItems: [], menuRect: null,
      };
      const ctx = visCtxNow();
      if (ctx) {
        out.unitCount = ctx.units.length;
        out.hiddenCount = visHiddenCount(ctx);
        out.visibleCount = out.unitCount - out.hiddenCount;
        out.units = ctx.units.map((u) => ({
          key: u.key, kind: u.kind, id: u.id, name: u.name,
          ids: u.ids.map(String), visible: visUnitVisible(ctx, u),
        }));
        out.hiddenComps = [...navNow().hiddenComps].map(String);
        out.hiddenBodies = [...navNow().hiddenBodies].map(String);
      }
      out.hiddenFeatLinks = [...(viewer._hiddenFeatLinks || [])].map(String);
      if (out.menuOpen && menu) {
        const head = menu.querySelector('.ctx-head-name');
        const sub = menu.querySelector('.ctx-head-sub');
        out.menuHead = head ? head.textContent : '';
        out.menuSub = sub ? sub.textContent : '';
        out.menuItems = [...menu.querySelectorAll('.ctx-item')].map((b) => ({
          act: b.dataset.ctxAct, label: (b.querySelector('.ctx-label') || b).textContent,
          key: (b.querySelector('.ctx-key') || {}).textContent || '',
          disabled: !!b.disabled,
        }));
        const r = menu.getBoundingClientRect();
        out.menuRect = { x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height) };
      }
      return out;
    },
    // 零件包围盒中心投影到页面坐标（kind: 'comp' | 'body'；只读，自动化回归用）
    projectPart(kind, id) {
      const map = kind === 'body' ? viewer.meshById : viewer.compMeshById;
      let m = map && map.get(id);
      if (!m && map) m = map.get(String(id));
      if (!m) return null;
      m.updateWorldMatrix(true, false);
      const box = new THREE.Box3().setFromObject(m);
      if (box.isEmpty()) return null;
      const c = box.getCenter(new THREE.Vector3());
      const v = c.clone().project(viewer.camera);
      const rect = viewer.renderer.domElement.getBoundingClientRect();
      return {
        x: rect.left + (v.x * 0.5 + 0.5) * rect.width,
        y: rect.top + (-v.y * 0.5 + 0.5) * rect.height,
        ndc: [v.x, v.y, v.z],
        visible: !!m.visible && (!m.parent || m.parent.visible !== false),
        center: [c.x, c.y, c.z],
        rect: { left: rect.left, top: rect.top, w: rect.width, h: rect.height },
      };
    },
    // 页面坐标处命中的零件（只读，自动化回归用）
    hitAt(x, y) {
      const m = viewer.pickBodyAt ? viewer.pickBodyAt(x, y) : null;
      if (!m) return null;
      const pi = partInfoFromMesh(m);
      if (!pi) return null;
      return {
        stage: pi.stage,
        compId: pi.compId != null ? String(pi.compId) : null,
        compName: pi.compName || null,
        linkId: pi.link ? String(pi.link.id) : null,
        linkName: pi.link ? pi.link.name : null,
        bodyId: pi.bodyId != null ? String(pi.bodyId) : null,
        name: pi.name || null,
      };
    },
    // 页面坐标处命中的特征面（只读，自动化回归用）
    featAt(x, y) {
      const f = viewer.pickFeatureAt ? viewer.pickFeatureAt(x, y) : null;
      if (!f) return null;
      return { fid: f.fid, kind: f.kind, link: String(f.link), frame: f.frame || null, body: f.body != null ? String(f.body) : null };
    },
    // 运动动画计划快照（方式 A 插补 / 方式 B 录制+多项式；只读，自动化回归用）
    animPlan() {
      const p = state.anim.plan;
      if (!p) return null;
      return {
        mode: p.mode, frame_count: p.frame_count, duration_s: p.duration_s, fps: p.fps,
        path_length_mm: p.path_length_mm, avg_speed_mm_s: p.avg_speed_mm_s,
        waypoint_count: p.waypoint_count, recorded_count: p.recorded_count, poly_degree: p.poly_degree,
        path_mode: p.path_mode, path_mode_label: p.path_mode_label, poly_segments: p.poly_segments,
        recorded_polyline_mm: p.recorded_polyline_mm,
        param_source: p.param_source, fit_residual: p.fit_residual, speed_law: p.speed_law, warnings: p.warnings,
        max_closure_pos_mm: p.max_closure_pos_mm, max_closure_rot_deg: p.max_closure_rot_deg,
        frames: (p.frames || []).map((f) => ({
          t: f.t, s: f.s, u: f.u, ee: f.ee_pos_mm,
          drv: (f.driver_values || []).map((d) => d.value),
          closure: f.closure_pos_max_mm,
        })),
      };
    },
    animRec() {
      const rec = state.anim.pathRec || { active: false, samples: [] };
      const lawEl = $('anim-poly-law');
      return { active: !!rec.active, count: (rec.samples || []).length, tab: state.anim.animMode || 'interp', law: lawEl ? lawEl.value : '', queue: (rec.fkQueue || []).length, stopPending: !!rec.stopPending, pathMode: (() => { const m = $('anim-poly-mode'); return m ? m.value : ''; })() };
    },
    cam() {
      const c = viewer.camera;
      const t = viewer.controls && viewer.controls.target;
      if (!c) return null;
      return {
        pos: c.position.toArray(),
        quat: c.quaternion.toArray(),
        target: t ? t.toArray() : null,
        dist: t ? c.position.distanceTo(t) : null,
      };
    },
    nav() {
      return { preset: mouseNav.preset, hint: mouseNavHint(), bindings: navCurrentBindings() };
    },
    mb() {
      return viewer.controls ? Object.assign({}, viewer.controls.mouseButtons) : null;
    },
    // 选择过滤器 / 特征面拾取状态快照（只读，自动化回归用）
    pick() {
      const st = state.env && state.env.session;
      const sel = $('sel-filter');
      const faceOpt = sel ? sel.querySelector('option[value="face"]') : null;
      const tip = $('pick-tip');
      const toastEl = $('toast');
      const tabBtn = document.querySelector('#tree-nav-tabs [data-tree-tab="features"]');
      const fx0 = (viewer._featFx && viewer._featFx.length) ? viewer._featFx[0] : null;
      let fxWorld = null;
      if (fx0 && fx0.matrixWorld) {
        const p = new THREE.Vector3().setFromMatrixPosition(fx0.matrixWorld);
        fxWorld = [Math.round(p.x * 1e5) / 1e5, Math.round(p.y * 1e5) / 1e5, Math.round(p.z * 1e5) / 1e5];
      }
      return {
        sid: st ? st.session_id : null,
        stage: st ? st.stage : null,
        sourceType: st ? st.source_type : null,
        wizard: state.wizard.step,
        filter: state.pickFilter,
        filterDisabled: sel ? sel.disabled : null,
        faceDisabled: faceOpt ? faceOpt.disabled : null,
        features: (state.step && state.step.features) ? state.step.features.length : 0,
        pickMeshes: (viewer._pickMeshes || []).length,
        pickAttached: (viewer._pickMeshes || []).filter((m) => !!m.parent).length,
        hoverFx: (viewer._hoverFx || []).length,
        featFx: (viewer._featFx || []).length,
        fxWorld,
        hoverFeat: viewer._hoverFeat ? viewer._hoverFeat.fid : null,
        navSel: navNow().sel,
        tipShown: tip ? !tip.classList.contains('hidden') : null,
        tipText: tip ? tip.innerText.replace(/\s+/g, ' ').trim() : '',
        toast: toastEl ? toastEl.innerText.replace(/\s+/g, ' ').trim() : '',
        treeTabFeatDisabled: tabBtn ? tabBtn.disabled : null,
        featRows: document.querySelectorAll('#tree-body .tree-row.t-feature').length,
      };
    },
    features() {
      return ((state.step && state.step.features) || []).map((f) => ({
        fid: f.fid, kind: f.kind, link: f.link, body: f.body || null, frame: f.frame || null,
        r_mm: f.r_mm, len_mm: f.len_mm, link_name: f.link_name, comp_name: f.comp_name,
      }));
    },
    // ready 阶段「新建运动副」草稿状态快照（只读，自动化回归用）
    readyDraft() {
      const d = state.readyDraft;
      const btn = $('btn-add-ready-joint');
      const addBtn = document.querySelector('#ready-joints-list [data-rjd-add]');
      const pick = (sel) => {
        const el = document.querySelector(sel);
        return el ? { value: el.value, disabled: !!el.disabled, options: [...el.options].map((o) => o.value) } : null;
      };
      const card = document.querySelector('#ready-joints-list [data-rj-draft]');
      const box = card ? card.querySelector('[data-rjd-resolve]') : null;
      const toastEl = $('toast');
      return {
        open: !!d,
        cardExists: !!card,
        addButtonDisabled: btn ? !!btn.disabled : null,
        addButtonTitle: btn ? btn.title : '',
        type: d ? d.type : null,
        parent: d ? d.parent : null,
        child: d ? d.child : null,
        parent_fid: d ? d.parent_fid : null,
        child_fid: d ? d.child_fid : null,
        name: d ? d.name : null,
        lower: d ? d.lower : null,
        upper: d ? d.upper : null,
        pickRole: d ? d.pickRole : null,
        resolve: d && d.resolve ? Object.assign({}, d.resolve) : null,
        resolveText: box ? box.textContent : '',
        resolveCls: box ? box.className : '',
        draftAddDisabled: addBtn ? !!addBtn.disabled : null,
        parentSel: pick('#ready-joints-list [data-rjd-field="parent"]'),
        childSel: pick('#ready-joints-list [data-rjd-field="child"]'),
        parentFaceSel: pick('#ready-joints-list [data-rjd-face="parent"]'),
        childFaceSel: pick('#ready-joints-list [data-rjd-face="child"]'),
        count: (state.env && state.env.session && state.env.session.joints || []).map((j) => j.name || j.id),
        filter: state.pickFilter,
        toast: toastEl ? toastEl.innerText.replace(/\s+/g, ' ').trim() : '',
      };
    },
    // 模型本体材质参数快照（只读，外观回归用）：type / metalness / roughness / emissive
    modelMats() {
      const out = [];
      for (const [id, mesh] of (viewer.compMeshById || new Map()).entries()) {
        const m = mesh && mesh.material;
        if (!m) continue;
        out.push({ id: String(id), kind: 'comp', type: m.type, metalness: m.metalness, roughness: m.roughness, emissive: m.emissive ? m.emissive.getHex() : null });
      }
      for (const [id, mesh] of (viewer.meshById || new Map()).entries()) {
        const m = mesh && mesh.material;
        if (!m) continue;
        out.push({ id: String(id), kind: 'body', type: m.type, metalness: m.metalness, roughness: m.roughness, emissive: m.emissive ? m.emissive.getHex() : null });
      }
      return out;
    },
    // IK 装配构型（肘部装配支路）状态快照（只读，自动化回归用）
    ikBranches() {
      const br = state.env && state.env.ikBranches;
      if (!br) return null;
      const cardEls = [...document.querySelectorAll('#ik-branch-cards .ik-branch-card')];
      const activeEl = document.querySelector('#ik-branch-cards .ik-branch-card.active');
      const autoBtn = $('btn-ik-branch-auto');
      const panel = $('ik-branch-panel');
      const note = $('ik-branch-note');
      const cnt = $('ik-branch-count');
      const toastEl = $('toast');
      return {
        seq: br.seq, supported: br.supported, multi_possible: br.multi_possible, count: br.count,
        elbow: !!br.elbow, elbow_limbs: br.elbow_limbs || 0, mode_count: br.mode_count || 0, geometry_count: br.geometry_count || 0,
        mode: br.mode, locked: br.locked, active: br.active, enumerated: br.enumerated, pending: br.pending,
        items: (br.items || []).map((it) => ({
          id: it.id, label: it.label, tag: it.tag, reachable: it.reachable, active: it.active, locked: it.locked,
          limited: !!it.limited, geometry_ok: !!it.geometry_ok, reason: it.reason || null,
          limit_violations: (it.limit_violations || []).map((v) => ({
            name: v.name, joint_id: v.joint_id, side: v.side, unit: v.unit,
            value: v.value, bound: v.bound, excess: v.excess,
          })),
          drivers: (it.drivers || []).map((d) => ({ name: d.name, value: d.value, unit: d.unit })),
          q: it.q, hasSvg: !!(it.schematic && it.schematic.joints && it.schematic.joints.length),
          svgJoints: (it.schematic && it.schematic.joints) ? it.schematic.joints.length : 0,
          svgLinks: (it.schematic && it.schematic.links) ? it.schematic.links.length : 0,
          plane: (it.schematic && it.schematic.plane) || null,
        })),
        domCards: cardEls.length,
        domActive: activeEl ? Number(activeEl.dataset.ikBranch) : null,
        domDisabled: cardEls.map((c) => !!c.disabled),
        domLimitedCount: document.querySelectorAll('#ik-branch-cards .ik-branch-card.limited').length,
        domGhostCount: document.querySelectorAll('#ik-branch-cards .ik-branch-card.ghost').length,
        domLimitTexts: [...document.querySelectorAll('#ik-branch-cards .ik-branch-card.limited .ibc-limit')].map((e) => e.textContent),
        domStateTexts: cardEls.map((c) => { const e = c.querySelector('.ibc-state'); return e ? e.textContent : ''; }),
        domSvgCount: document.querySelectorAll('#ik-branch-cards svg.ib-svg').length,
        domLinkCount: document.querySelectorAll('#ik-branch-cards .ib-link').length,
        panelHidden: panel ? panel.classList.contains('hidden') : null,
        countText: cnt ? cnt.textContent : '',
        autoBtnActive: autoBtn ? autoBtn.classList.contains('active') : null,
        note: note ? note.textContent : '',
        busy: !!state.ikBranch.busy,
        toast: toastEl ? toastEl.innerText.replace(/\s+/g, ' ').trim() : '',
      };
    },
    ikState() {
      const st = state.env && state.env.session;
      const ik = state.env && state.env.ik;
      if (!st) return null;
      return {
        sid: st.session_id, stage: st.stage,
        q: st.q, ee_pos_mm: st.ee_pos_mm, ee_rpy_deg: st.ee_rpy_deg,
        drivers: (st.driver_values || []).map((d) => ({ name: d.name, value: d.value, unit: d.unit })),
        target_desc: st.target ? st.target.desc : '',
        ik: ik ? {
          status: ik.status, ok: ik.ok, message: ik.message,
          branch_active: ik.branch_active, branch_locked: ik.branch_locked,
          pos_error_mm: ik.pos_error_mm, rot_error_deg: ik.rot_error_deg,
        } : null,
      };
    },
    ikResultText() {
      const el = $('ik-result');
      return el ? el.innerText.replace(/\s+/g, ' ').trim() : '';
    },
    // 把特征面中点 / 球心投影到页面坐标（机身局部系特征面先经所属刚体 matrixWorld 变换）
    projectFeature(fid) {
      const f = stepFeatureById(fid);
      if (!f) return null;
      let local;
      if (f.kind === 'cylinder') {
        const d = new THREE.Vector3(f.d[0], f.d[1], f.d[2]);
        const p = new THREE.Vector3(f.p[0], f.p[1], f.p[2]);
        local = p.clone().addScaledVector(d, 0.5 * ((f.s0 || 0) + (f.s1 || 0)));
      } else {
        local = new THREE.Vector3(f.c[0], f.c[1], f.c[2]);
      }
      if (f.frame === 'body') {
        const m = viewer.meshById && viewer.meshById.get(String(f.body || f.link));
        if (!m) return null;
        m.updateWorldMatrix(true, false);
        local.applyMatrix4(m.matrixWorld);
      }
      const v = local.clone().project(viewer.camera);
      const rect = viewer.renderer.domElement.getBoundingClientRect();
      return {
        x: rect.left + (v.x * 0.5 + 0.5) * rect.width,
        y: rect.top + (-v.y * 0.5 + 0.5) * rect.height,
        ndc: [v.x, v.y, v.z],
      };
    },
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();