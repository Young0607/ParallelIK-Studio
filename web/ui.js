/* ==========================================================================
   ParallelIK Studio · UI 增强脚本（不改变任何业务逻辑）
   - 左右侧栏宽度可拖拽调整，双击复位；宽度保存在 localStorage
   - 演示/图层按钮的 aria-pressed 状态同步（无障碍）
   ========================================================================== */
(function () {
  'use strict';

  /* ---------- 1. 可拖拽分栏 ---------- */
  var STORE_KEY = 'parik-ui-panels';
  var DEFAULTS = { left: 392, right: 408 };
  var LIMITS = { leftMin: 300, leftMax: 600, rightMin: 320, rightMax: 620, viewportMin: 460 };

  var layout = document.getElementById('layout');
  var root = document.documentElement;
  if (!layout) return;

  function readSaved() {
    try {
      var raw = localStorage.getItem(STORE_KEY);
      if (!raw) return null;
      var v = JSON.parse(raw);
      if (v && typeof v.left === 'number' && typeof v.right === 'number') return v;
    } catch (e) { /* ignore */ }
    return null;
  }

  function clampWidths(left, right) {
    var total = layout.clientWidth || window.innerWidth;
    var maxSum = Math.max(600, total - LIMITS.viewportMin);
    left = Math.max(LIMITS.leftMin, Math.min(LIMITS.leftMax, Math.round(left)));
    right = Math.max(LIMITS.rightMin, Math.min(LIMITS.rightMax, Math.round(right)));
    if (left + right > maxSum) {
      // 优先压缩右栏，其次左栏
      var over = left + right - maxSum;
      var cutR = Math.min(over, right - LIMITS.rightMin);
      right -= cutR; over -= cutR;
      if (over > 0) left = Math.max(LIMITS.leftMin, left - over);
    }
    return { left: left, right: right };
  }

  function applyWidths(w, persist) {
    var c = clampWidths(w.left, w.right);
    layout.style.setProperty('--left-w', c.left + 'px');
    layout.style.setProperty('--right-w', c.right + 'px');
    if (persist) {
      try { localStorage.setItem(STORE_KEY, JSON.stringify(c)); } catch (e) { /* ignore */ }
    }
    if (typeof viewer !== 'undefined' && viewer && typeof viewer.resize === 'function') {
      requestAnimationFrame(function () { viewer.resize(); });
    }
  }

  var current = { left: DEFAULTS.left, right: DEFAULTS.right };
  var saved = readSaved();
  if (saved) current = { left: saved.left, right: saved.right };
  applyWidths(current, false);

  function panelWidth(side) {
    return side === 'left' ? parseFloat(getComputedStyle(layout).getPropertyValue('--left-w')) || current.left
      : parseFloat(getComputedStyle(layout).getPropertyValue('--right-w')) || current.right;
  }

  function bindResizer(el, side) {
    if (!el) return;
    el.tabIndex = 0;
    var drag = null;

    el.addEventListener('pointerdown', function (ev) {
      if (ev.button !== 0) return;
      ev.preventDefault();
      drag = {
        id: ev.pointerId,
        startX: ev.clientX,
        startW: side === 'left' ? current.left : current.right
      };
      try { el.setPointerCapture(ev.pointerId); } catch (e) { /* ignore */ }
      el.classList.add('dragging');
      document.body.classList.add('resizing');
    });

    el.addEventListener('pointermove', function (ev) {
      if (!drag || ev.pointerId !== drag.id) return;
      var dx = ev.clientX - drag.startX;
      if (side === 'left') current.left = drag.startW + dx;
      else current.right = drag.startW - dx;
      current = clampWidths(current.left, current.right);
      applyWidths(current, false);
    });

    function endDrag(ev) {
      if (!drag || (ev && ev.pointerId !== drag.id && ev.type === 'pointerup')) return;
      drag = null;
      el.classList.remove('dragging');
      document.body.classList.remove('resizing');
      applyWidths(current, true);
    }
    el.addEventListener('pointerup', endDrag);
    el.addEventListener('pointercancel', endDrag);
    el.addEventListener('lostpointercapture', function () { if (drag) endDrag(); });

    el.addEventListener('dblclick', function () {
      if (side === 'left') current.left = DEFAULTS.left;
      else current.right = DEFAULTS.right;
      current = clampWidths(current.left, current.right);
      applyWidths(current, true);
    });

    el.addEventListener('keydown', function (ev) {
      if (ev.key !== 'ArrowLeft' && ev.key !== 'ArrowRight') return;
      ev.preventDefault();
      var step = ev.shiftKey ? 32 : 12;
      var delta = ev.key === 'ArrowRight' ? step : -step;
      if (side === 'left') current.left += delta;
      else current.right -= delta;
      current = clampWidths(current.left, current.right);
      applyWidths(current, true);
    });
  }

  bindResizer(document.getElementById('resizer-left'), 'left');
  bindResizer(document.getElementById('resizer-right'), 'right');

  var resizeTimer = null;
  window.addEventListener('resize', function () {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(function () { applyWidths(current, false); }, 120);
  });

  /* ---------- 2. 图层开关按钮的无障碍状态 ---------- */
  function syncToggleAria() {
    document.querySelectorAll('.toggle-btn[data-toggle]').forEach(function (b) {
      b.setAttribute('aria-pressed', b.classList.contains('active') ? 'true' : 'false');
    });
  }
  document.addEventListener('click', function (ev) {
    var t = ev.target && ev.target.closest ? ev.target.closest('.toggle-btn[data-toggle]') : null;
    if (t) setTimeout(syncToggleAria, 0);
  });
  syncToggleAria();

  /* ---------- 3. 功能收纳：大按钮分组折叠（点大按钮才展开组内小功能卡片） ---------- */
  var ACC_STORE_KEY = 'parik-ui-acc';

  // 每套面板的收纳分组定义：cards 为原卡片 id（按顺序收纳进同一个大按钮分组）
  var ACC_SCHEMES = [
    {
      root: 'left-ready',
      key: 'sim',
      groups: [
        { id: 'kin', icon: 'i-linknode', title: '运动学求解', badge: 'IK · FK', sub: '螺旋自由度滑块逆解 · 驱动值正解', cards: ['ik-card', 'fk-card'], open: true },
        { id: 'dyn', icon: 'i-bolt', title: '六维力 · 关节力矩', badge: '逆动力学', sub: '六维外载 + 平台速度 / 加速度 → 各驱动关节力矩 τ', cards: ['dyn-card'] },
        { id: 'trend', icon: 'i-sigma', title: '运动趋势', badge: '瞬时速度场', sub: '驱动速率 / 末端 Twist → 全部连杆速度与角速度', cards: ['trend-card'] },
        { id: 'anim', icon: 'i-play', title: '运动动画', badge: '插补 · 多项式', sub: 'A 起终点插补 / B 滑块录制路径 + 多项式速度 · 播放 / WebM 录制', cards: ['anim-card'] },
        { id: 'phys', icon: 'i-cube', title: '质量参数与 USD 物理', badge: 'STEP 参数 · 复用到导出', sub: '常见材料 / STEP 导入参数（默认）/ 自定义 · 密度 / 质量覆盖 · 摩擦 / 驱动 / 重力 · 一键复用或独立自定义 USD 导出', cards: ['physics-card'] },
        { id: 'export', icon: 'i-download', title: '导出', badge: 'USD · 报告', sub: 'UsdPhysics + parIK:rl:*（来源：复用物理卡 / 自定义 USD 参数）· Markdown 报告', cards: ['export-card'] }
      ]
    },
    {
      root: 'left-configure-ready',
      key: 'cfg',
      groups: [
        { id: 'platform', icon: 'i-linknode', title: '平台与驱动件确认', badge: '静 / 动平台', sub: '静平台 / 动平台 / 驱动件（1-DOF 关节）', cards: ['ready-config-card'], open: true },
        { id: 'joints', icon: 'i-link', title: '运动副确认 / 编辑', badge: '类型 · 锚点 · 限位', sub: '类型 · 父 / 子刚体 · 锚点 / 轴向 / 限位', cards: ['ready-joints-card'] },
        { id: 'collision', icon: 'i-cube', title: '碰撞设置', badge: 'CollisionAPI', sub: '逐刚体碰撞开关与近似方式（写入 USD CollisionAPI）', cards: ['collision-card'] }
      ]
    }
  ];

  var accState = {};
  try {
    var accSaved = JSON.parse(localStorage.getItem(ACC_STORE_KEY) || '{}');
    if (accSaved && typeof accSaved === 'object') accState = accSaved;
  } catch (e) { accState = {}; }

  function accPersist() {
    try { localStorage.setItem(ACC_STORE_KEY, JSON.stringify(accState)); } catch (e) { /* ignore */ }
  }
  function escHtml(s) {
    return String(s === null || s === undefined ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }
  var CHEV_SVG = '<svg viewBox="0 0 12 12" width="13" height="13" aria-hidden="true"><path d="M2.5 4.2 6 7.8l3.5-3.6" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg>';

  function buildAccordion(rootEl, scheme) {
    var frag = document.createDocumentFragment();
    var built = [];
    scheme.groups.forEach(function (def) {
      var cards = [];
      (def.cards || []).forEach(function (id) {
        var el = document.getElementById(id);
        if (el) cards.push(el);
      });
      if (!cards.length) return;
      var key = scheme.key + ':' + def.id;
      var isOpen = Object.prototype.hasOwnProperty.call(accState, key) ? !!accState[key] : !!def.open;
      var group = document.createElement('section');
      group.className = 'acc-group' + (isOpen ? ' open' : '');
      group.setAttribute('data-acc-group', key);
      var headId = 'acc-h-' + scheme.key + '-' + def.id;
      var bodyId = 'acc-b-' + scheme.key + '-' + def.id;
      var head = document.createElement('button');
      head.type = 'button';
      head.className = 'acc-head';
      head.id = headId;
      head.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
      head.setAttribute('aria-controls', bodyId);
      head.innerHTML =
        '<span class="acc-ico"><svg width="17" height="17" aria-hidden="true"><use href="#' + def.icon + '"/></svg></span>' +
        '<span class="acc-titles"><span class="acc-title">' + escHtml(def.title) +
        (def.badge ? '<span class="acc-badge">' + escHtml(def.badge) + '</span>' : '') +
        '</span><span class="acc-sub">' + escHtml(def.sub || '') + '</span></span>' +
        '<span class="acc-chevron" aria-hidden="true">' + CHEV_SVG + '</span>';
      var body = document.createElement('div');
      body.className = 'acc-body';
      body.id = bodyId;
      body.setAttribute('role', 'region');
      body.setAttribute('aria-labelledby', headId);
      cards.forEach(function (c) { body.appendChild(c); });
      group.appendChild(head);
      group.appendChild(body);
      frag.appendChild(group);
      built.push({ key: key, group: group, head: head, body: body });
    });
    rootEl.appendChild(frag);

    built.forEach(function (node) {
      node.head.addEventListener('click', function () {
        var open = !node.group.classList.contains('open');
        node.group.classList.toggle('open', open);
        node.head.setAttribute('aria-expanded', open ? 'true' : 'false');
        accState[node.key] = open;
        accPersist();
        if (!open && node.group.contains(document.activeElement)) {
          try { node.head.focus({ preventScroll: true }); } catch (e) { node.head.focus(); }
        }
        // 展开后若组内有正在编辑/高亮的卡片，滚到可见
        if (open) {
          var sel = node.body.querySelector('.selected, .active');
          if (sel && sel.scrollIntoView) {
            setTimeout(function () { try { sel.scrollIntoView({ block: 'nearest' }); } catch (e) { /* ignore */ } }, 30);
          }
        }
      });
    });

    // 组内聚焦 / 被业务逻辑高亮（.selected / .active）时自动展开所在分组，避免“藏在收纳里看不见”
    function ensureOpen(target) {
      if (!target || !target.closest) return;
      var body = target.closest('.acc-body');
      if (!body || !rootEl.contains(body)) return;
      var group = body.parentElement;
      if (!group || !group.classList.contains('acc-group') || group.classList.contains('open')) return;
      group.classList.add('open');
      var h = group.querySelector('.acc-head');
      if (h) h.setAttribute('aria-expanded', 'true');
      var k = group.getAttribute('data-acc-group');
      if (k) { accState[k] = true; accPersist(); }
      if (target.scrollIntoView) {
        setTimeout(function () { try { target.scrollIntoView({ block: 'nearest' }); } catch (e) { /* ignore */ } }, 30);
      }
    }
    rootEl.addEventListener('focusin', function (ev) { ensureOpen(ev.target); });
    if (window.MutationObserver) {
      var mo = new MutationObserver(function (muts) {
        for (var i = 0; i < muts.length; i++) {
          var m = muts[i];
          if (m.type !== 'attributes' || m.attributeName !== 'class') continue;
          var t = m.target;
          if (t && t.classList && (t.classList.contains('selected') || t.classList.contains('active'))) ensureOpen(t);
        }
      });
      mo.observe(rootEl, { subtree: true, attributes: true, attributeFilter: ['class'] });
    }
  }

  ACC_SCHEMES.forEach(function (scheme) {
    var rootEl = document.getElementById(scheme.root);
    if (rootEl) buildAccordion(rootEl, scheme);
  });
})();