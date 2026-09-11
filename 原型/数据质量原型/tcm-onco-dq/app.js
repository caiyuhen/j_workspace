/* ============================================================
   app.js · 共享交互层（Shell 注入 + 通用组件 + 桩 API）
   ============================================================ */

/* ---------- Lucide 内联 SVG 图标库（离线可用，无 CDN） ---------- */
const ICONS = {
  'layout-dashboard': '<rect width="7" height="9" x="3" y="3" rx="1"/><rect width="7" height="5" x="14" y="3" rx="1"/><rect width="7" height="9" x="14" y="12" rx="1"/><rect width="7" height="5" x="3" y="16" rx="1"/>',
  'leaf': '<path d="M11 20A7 7 0 0 1 9.8 6.1C15.5 5 17 4.48 19 2c1 2 2 4.18 2 8 0 5.5-4.78 10-10 10Z"/><path d="M2 21c0-3 1.85-5.36 5.08-6C9.5 14.52 12 13 13 12"/>',
  'activity': '<path d="M22 12h-2.48a2 2 0 0 0-1.93 1.46l-2.35 8.36a.25.25 0 0 1-.48 0L9.24 2.18a.25.25 0 0 0-.48 0l-2.35 8.36A2 2 0 0 1 4.49 12H2"/>',
  'shield-check': '<path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"/><path d="m9 12 2 2 4-4"/>',
  'git-merge': '<circle cx="18" cy="18" r="3"/><circle cx="6" cy="6" r="3"/><path d="M6 21V9a9 9 0 0 0 9 9"/>',
  'badge-check': '<path d="M3.85 8.62a4 4 0 0 1 4.78-4.77 4 4 0 0 1 6.74 0 4 4 0 0 1 4.78 4.78 4 4 0 0 1 0 6.74 4 4 0 0 1-4.77 4.78 4 4 0 0 1-6.75 0 4 4 0 0 1-4.78-4.77 4 4 0 0 1 0-6.76Z"/><path d="m9 12 2 2 4-4"/>',
  'search': '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
  'bell': '<path d="M10.268 21a2 2 0 0 0 3.464 0"/><path d="M3.262 15.326A1 1 0 0 0 4 17h16a1 1 0 0 0 .74-1.673C19.41 13.956 18 12.499 18 8A6 6 0 0 0 6 8c0 4.499-1.411 5.956-2.738 7.326"/>',
  'settings': '<path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"/><circle cx="12" cy="12" r="3"/>',
  'download': '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" x2="12" y1="15" y2="3"/>',
  'refresh-cw': '<path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"/><path d="M8 16H3v5"/>',
  'x': '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
  'chevron-right': '<path d="m9 18 6-6-6-6"/>',
  'arrow-right': '<path d="M5 12h14"/><path d="m12 5 7 7-7 7"/>',
  'corner-down-right': '<polyline points="15 10 20 15 15 20"/><path d="M4 4v7a4 4 0 0 0 4 4h12"/>',
  'arrow-up-right': '<path d="M7 7h10v10"/><path d="M7 17 17 7"/>',
  'trending-up': '<polyline points="22 7 13.5 15.5 8.5 10.5 2 17"/><polyline points="16 7 22 7 22 13"/>',
  'trending-down': '<polyline points="22 17 13.5 8.5 8.5 13.5 2 7"/><polyline points="16 17 22 17 22 11"/>',
  'clipboard-check': '<rect width="8" height="4" x="8" y="2" rx="1" ry="1"/><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/><path d="m9 14 2 2 4-4"/>',
  'ruler': '<path d="M21.3 15.3a2.4 2.4 0 0 1 0 3.4l-2.6 2.6a2.4 2.4 0 0 1-3.4 0L2.7 8.7a2.41 2.41 0 0 1 0-3.4l2.6-2.6a2.41 2.41 0 0 1 3.4 0Z"/><path d="m14.5 12.5 2-2"/><path d="m11.5 9.5 2-2"/><path d="m8.5 6.5 2-2"/><path d="m17.5 15.5 2-2"/>',
  'git-compare': '<circle cx="18" cy="18" r="3"/><circle cx="6" cy="6" r="3"/><path d="M13 6h3a2 2 0 0 1 2 2v7"/><path d="M11 18H8a2 2 0 0 1-2-2V9"/>',
  'clock': '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
  'target': '<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/>',
  'fingerprint': '<path d="M12 10a2 2 0 0 0-2 2c0 1.02-.1 2.51-.26 4"/><path d="M14 13.12c0 2.38 0 6.38-1 8.88"/><path d="M17.29 21.02c.12-.6.43-2.3.5-3.02"/><path d="M2 12a10 10 0 0 1 18-6"/><path d="M2 16h.01"/><path d="M21.8 16c.2-2 .131-5.354 0-6"/><path d="M5 19.5C5.5 18 6 15 6 12a6 6 0 0 1 .34-2"/><path d="M8.65 22c.21-.66.45-1.32.57-2"/><path d="M9 6.8a6 6 0 0 1 9 5.2v2"/>',
  'link': '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
  'check-circle': '<circle cx="12" cy="12" r="10"/><path d="m9 12 2 2 4-4"/>',
  'alert-triangle': '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3"/><path d="M12 9v4"/><path d="M12 17h.01"/>',
  'alert-circle': '<circle cx="12" cy="12" r="10"/><line x1="12" x2="12" y1="8" y2="12"/><line x1="12" x2="12.01" y1="16" y2="16"/>',
  'x-circle': '<circle cx="12" cy="12" r="10"/><path d="m15 9-6 6"/><path d="m9 9 6 6"/>',
  'database': '<ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5V19A9 3 0 0 0 21 19V5"/><path d="M3 12A9 3 0 0 0 21 12"/>',
  'server': '<rect width="20" height="8" x="2" y="2" rx="2" ry="2"/><rect width="20" height="8" x="2" y="14" rx="2" ry="2"/><line x1="6" x2="6.01" y1="6" y2="6"/><line x1="6" x2="6.01" y1="18" y2="18"/>',
  'file-text': '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="M10 9H8"/><path d="M16 13H8"/><path d="M16 17H8"/>',
  'users': '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
  'stethoscope': '<path d="M11 2v2"/><path d="M5 2v2"/><path d="M5 3H4a2 2 0 0 0-2 2v4a6 6 0 0 0 12 0V5a2 2 0 0 0-2-2h-1"/><path d="M8 15a6 6 0 0 0 12 0v-3"/><circle cx="20" cy="10" r="2"/>',
  'flask-conical': '<path d="M14 2v6a2 2 0 0 0 .245.96l5.51 10.08A2 2 0 0 1 18 22H6a2 2 0 0 1-1.755-2.96l5.51-10.08A2 2 0 0 0 10 8V2"/><path d="M6.453 15h11.094"/><path d="M8.5 2h7"/>',
  'scan-line': '<path d="M3 7V5a2 2 0 0 1 2-2h2"/><path d="M17 3h2a2 2 0 0 1 2 2v2"/><path d="M21 17v2a2 2 0 0 1-2 2h-2"/><path d="M7 21H5a2 2 0 0 1-2-2v-2"/><path d="M7 12h10"/>',
  'message-square': '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
  'layers': '<path d="m12.83 2.18a2 2 0 0 0-1.66 0L2.6 6.08a1 1 0 0 0 0 1.83l8.58 3.91a2 2 0 0 0 1.66 0l8.58-3.9a1 1 0 0 0 0-1.83Z"/><path d="m22 17.65-9.17 4.16a2 2 0 0 1-1.66 0L2 17.65"/><path d="m22 12.65-9.17 4.16a2 2 0 0 1-1.66 0L2 12.65"/>',
  'inbox': '<polyline points="22 12 16 12 14 15 10 15 8 12 2 12"/><path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"/>',
  'filter': '<polygon points="22 3 2 3 10 12.46 10 19 14 21 14 12.46 22 3"/>',
  'play': '<polygon points="6 3 20 12 6 21 6 3"/>',
  'pause': '<rect x="14" y="4" width="4" height="16" rx="1"/><rect x="6" y="4" width="4" height="16" rx="1"/>',
  'plus': '<path d="M5 12h14"/><path d="M12 5v14"/>',
  'sliders': '<line x1="4" x2="4" y1="21" y2="14"/><line x1="4" x2="4" y1="10" y2="3"/><line x1="12" x2="12" y1="21" y2="12"/><line x1="12" x2="12" y1="8" y2="3"/><line x1="20" x2="20" y1="21" y2="16"/><line x1="20" x2="20" y1="12" y2="3"/><line x1="2" x2="6" y1="14" y2="14"/><line x1="10" x2="14" y1="8" y2="8"/><line x1="18" x2="22" y1="16" y2="16"/>',
  'shield': '<path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"/>',
  'eye': '<path d="M2.062 12.348a1 1 0 0 1 0-.696 10.75 10.75 0 0 1 19.876 0 1 1 0 0 1 0 .696 10.75 10.75 0 0 1-19.876 0"/><circle cx="12" cy="12" r="3"/>',
  'history': '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l4 2"/>',
  'circle-dot': '<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="1"/>',
  'workflow': '<rect width="8" height="8" x="3" y="3" rx="2"/><path d="M7 11v4a2 2 0 0 0 2 2h4"/><rect width="8" height="8" x="13" y="13" rx="2"/>',
  'book-open': '<path d="M12 7v14"/><path d="M3 18a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h5a4 4 0 0 1 4 4 4 4 0 0 1 4-4h5a1 1 0 0 1 1 1v13a1 1 0 0 1-1 1h-6a3 3 0 0 0-3 3 3 3 0 0 0-3-3z"/>',
  'pie-chart': '<path d="M21.21 15.89A10 10 0 1 1 8 2.83"/><path d="M22 12A10 10 0 0 0 12 2v10z"/>',
  'bar-chart': '<line x1="12" x2="12" y1="20" y2="10"/><line x1="18" x2="18" y1="20" y2="4"/><line x1="6" x2="6" y1="20" y2="16"/>',
  'more-horizontal': '<circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/><circle cx="5" cy="12" r="1"/>'
};

function icon(name, size) {
  const p = ICONS[name] || ICONS['circle-dot'];
  const s = size || 16;
  return `<svg class="ico" xmlns="http://www.w3.org/2000/svg" width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${p}</svg>`;
}

/* ---------- 导航（唯一权威定义，所有页面一致） ---------- */
const NAV = [
  { group: '总览' , items: [
    { key: 'home', label: '平台总览', icon: 'layout-dashboard', href: 'index.html', num: '00' }
  ]},
  { group: '五个定位维度', items: [
    { key: 'tcm', label: '中医特色', icon: 'leaf', href: 'tcm.html', num: '01' },
    { key: 'onco', label: '肿瘤专科', icon: 'activity', href: 'onco.html', num: '02' },
    { key: 'quality', label: '数据质控', icon: 'shield-check', href: 'quality.html', num: '03' },
    { key: 'integration', label: '多源集成', icon: 'git-merge', href: 'integration.html', num: '04' },
    { key: 'compliance', label: '标准合规', icon: 'badge-check', href: 'compliance.html', num: '05' }
  ]},
  { group: '运营', items: [
    { key: 'issues', label: '问题工单', icon: 'inbox', href: 'issues.html', num: '06' }
  ]}
];

/* ---------- Shell 注入（幂等，早挂载） ---------- */
function mountShell() {
  const host = document.getElementById('app-shell');
  if (!host || host.dataset.mounted === '1') return;
  const page = document.body.dataset.page || '';
  const title = document.body.dataset.title || '';
  const crumb = document.body.dataset.crumb || '';

  let navHtml = '';
  NAV.forEach(g => {
    navHtml += `<div class="nav-group">${g.group}</div>`;
    g.items.forEach(it => {
      navHtml += `<a href="${it.href}" data-nav="${it.key}" class="${it.key === page ? 'active' : ''}">
        ${icon(it.icon, 17)}<span class="nav-label">${it.label}</span><span class="nav-num">${it.num}</span></a>`;
    });
  });

  host.innerHTML = `
  <aside class="sidebar">
    <div class="brand">
      <div class="brand-mark">${icon('stethoscope', 19)}</div>
      <div class="brand-text"><b>中医肿瘤数据质量平台</b><span>TCM-ONCO DQ</span></div>
    </div>
    <nav class="nav">${navHtml}</nav>
    <div class="sidebar-foot">
      <div class="sb-user">
        <div class="sb-avatar">质</div>
        <div><b>数据质量管理员</b><span>信息中心 · 张明</span></div>
      </div>
    </div>
  </aside>
  <div class="main">
    <header class="topbar">
      <div class="crumb">
        <span class="crumb-root">数据质量平台</span>
        <span class="sep">${icon('chevron-right', 13)}</span>
        <b>${crumb || title}</b>
      </div>
      <div class="topbar-right">
        <label class="search">${icon('search', 15)}<input type="text" placeholder="搜索规则 / 字段 / 工单编号" data-search></label>
        <button class="icon-btn" data-act="notify" title="质量告警" aria-label="质量告警">${icon('bell', 16)}<i class="dot"></i></button>
        <button class="icon-btn" data-act="refresh" title="刷新数据" aria-label="刷新数据">${icon('refresh-cw', 16)}</button>
        <button class="icon-btn" data-act="settings" title="平台设置" aria-label="平台设置">${icon('settings', 16)}</button>
      </div>
    </header>
    <main class="content" id="page-content"></main>
  </div>`;
  host.dataset.mounted = '1';

  // 把页面自身的内容搬进 main slot
  const slot = document.getElementById('page-slot');
  const target = document.getElementById('page-content');
  if (slot && target) { target.appendChild(slot); slot.style.display = 'block'; }

  // topbar 通用交互
  host.querySelectorAll('[data-act]').forEach(b => {
    b.addEventListener('click', () => {
      const a = b.dataset.act;
      if (a === 'notify') toast('当前有 3 条高优先级质量告警待处理');
      if (a === 'refresh') { toast('已重新拉取最新稽核结果'); animateBars(); }
      if (a === 'settings') toast('平台设置为原型演示，暂未开放');
    });
  });
  const si = host.querySelector('[data-search]');
  if (si) si.addEventListener('keydown', e => {
    if (e.key === 'Enter') toast(e.target.value.trim() ? `正在检索「${e.target.value.trim()}」…` : '请输入检索关键词');
  });
}

/* ---------- Toast ---------- */
function toast(msg) {
  let box = document.querySelector('.toast-box');
  if (!box) { box = document.createElement('div'); box.className = 'toast-box'; document.body.appendChild(box); }
  const t = document.createElement('div');
  t.className = 'toast';
  t.innerHTML = `${icon('check-circle', 16)}<span>${msg}</span>`;
  box.appendChild(t);
  setTimeout(() => { t.style.transition = 'opacity .3s, transform .3s'; t.style.opacity = '0'; t.style.transform = 'translateY(6px)'; setTimeout(() => t.remove(), 320); }, 2600);
}

/* ---------- 弹窗 ---------- */
function openModal(title, bodyHtml, footHtml) {
  let mask = document.getElementById('g-mask');
  if (!mask) {
    mask = document.createElement('div');
    mask.id = 'g-mask'; mask.className = 'mask';
    document.body.appendChild(mask);
    mask.addEventListener('click', e => { if (e.target === mask) closeModal(); });
    document.addEventListener('keydown', e => { if (e.key === 'Escape') closeModal(); });
  }
  mask.innerHTML = `<div class="modal" role="dialog" aria-modal="true">
    <div class="modal-head"><h3>${title}</h3>
      <button class="icon-btn x" data-close aria-label="关闭">${icon('x', 15)}</button></div>
    <div class="modal-body">${bodyHtml}</div>
    ${footHtml ? `<div class="modal-foot">${footHtml}</div>` : ''}
  </div>`;
  mask.classList.add('open');
  mask.querySelectorAll('[data-close]').forEach(b => b.addEventListener('click', closeModal));
}
function closeModal() { const m = document.getElementById('g-mask'); if (m) m.classList.remove('open'); }

/* ---------- 进度条动画 ---------- */
function animateBars() {
  document.querySelectorAll('.bar > i[data-w]').forEach(el => {
    el.style.width = '0%';
    requestAnimationFrame(() => setTimeout(() => { el.style.width = el.dataset.w + '%'; }, 40));
  });
}

/* ---------- 环形图 ---------- */
function donut(pct, label, sub, color) {
  const r = 54, c = 2 * Math.PI * r, off = c * (1 - pct / 100);
  const col = color || 'var(--c-primary)';
  return `<div class="donut">
    <svg width="132" height="132" viewBox="0 0 132 132">
      <circle cx="66" cy="66" r="${r}" fill="none" stroke="#e7eef7" stroke-width="11"/>
      <circle cx="66" cy="66" r="${r}" fill="none" stroke="${col}" stroke-width="11" stroke-linecap="round"
        stroke-dasharray="${c.toFixed(1)}" stroke-dashoffset="${off.toFixed(1)}"/>
    </svg>
    <div class="donut-c"><div><b>${label}</b><span>${sub}</span></div></div>
  </div>`;
}

/* ---------- 折线图（内联 SVG） ---------- */
function lineChart(data, opt) {
  const o = Object.assign({ w: 640, h: 170, min: null, max: null, color: '#1677cf', fill: true, pad: 10 }, opt || {});
  const min = o.min === null ? Math.min(...data) - 2 : o.min;
  const max = o.max === null ? Math.max(...data) + 2 : o.max;
  const span = max - min || 1;
  const step = (o.w - o.pad * 2) / (data.length - 1);
  const pts = data.map((v, i) => [o.pad + i * step, o.h - o.pad - ((v - min) / span) * (o.h - o.pad * 2)]);
  const path = pts.map((p, i) => `${i ? 'L' : 'M'}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(' ');
  const area = `${path} L${pts[pts.length - 1][0].toFixed(1)},${o.h - o.pad} L${pts[0][0].toFixed(1)},${o.h - o.pad} Z`;
  const gid = 'lg' + Math.random().toString(36).slice(2, 8);
  let grid = '';
  for (let i = 0; i <= 3; i++) {
    const y = o.pad + ((o.h - o.pad * 2) / 3) * i;
    grid += `<line x1="${o.pad}" y1="${y.toFixed(1)}" x2="${o.w - o.pad}" y2="${y.toFixed(1)}" stroke="#eef3f9" stroke-width="1"/>`;
  }
  return `<svg viewBox="0 0 ${o.w} ${o.h}" width="100%" height="${o.h}" preserveAspectRatio="none" role="img" aria-label="趋势折线图">
    <defs><linearGradient id="${gid}" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="${o.color}" stop-opacity=".22"/><stop offset="100%" stop-color="${o.color}" stop-opacity="0"/>
    </linearGradient></defs>
    ${grid}
    ${o.fill ? `<path d="${area}" fill="url(#${gid})"/>` : ''}
    <path d="${path}" fill="none" stroke="${o.color}" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/>
    ${pts.filter((_, i) => i === pts.length - 1).map(p => `<circle cx="${p[0].toFixed(1)}" cy="${p[1].toFixed(1)}" r="4" fill="#fff" stroke="${o.color}" stroke-width="2.5"/>`).join('')}
  </svg>`;
}

/* ---------- 水平条形排行 ---------- */
function rankBar(items, opt) {
  const o = Object.assign({ valKey: 'value', nameKey: 'name', suffix: '', cls: '' }, opt || {});
  const max = Math.max(...items.map(i => i[o.valKey]));
  return items.map(it => `
    <div style="margin-bottom:11px">
      <div style="display:flex;align-items:baseline;gap:8px;margin-bottom:5px">
        <span style="font-size:13px">${it[o.nameKey]}</span>
        ${it.sub ? `<span class="faint mono" style="font-size:11px">${it.sub}</span>` : ''}
        <span class="mono" style="margin-left:auto;font-size:12.5px;color:var(--c-primary-700)">${it[o.valKey].toLocaleString()}${o.suffix}</span>
      </div>
      <div class="bar ${o.cls}"><i data-w="${(it[o.valKey] / max * 100).toFixed(1)}" style="width:0"></i></div>
    </div>`).join('');
}

/* ---------- 桩 API（不调用真实服务） ---------- */
const api = {
  _delay: (d, ms) => new Promise(r => setTimeout(() => r(d), ms || 320)),
  getDimensions: () => api._delay(MOCK.dimensions),
  getRules: (cat) => api._delay(cat ? MOCK.rules.filter(r => r.cat === cat) : MOCK.rules),
  getIssues: (st) => api._delay(st && st !== 'all' ? MOCK.issues.filter(i => i.status === st) : MOCK.issues),
  runScan: () => api._delay({ ok: true, scanned: 1284000, found: 317 }, 800)
};

/* ---------- 工具 ---------- */
const LEVEL_TAG = { high: '<span class="tag tag-red">高</span>', mid: '<span class="tag tag-amber">中</span>', low: '<span class="tag tag-gray">低</span>' };
const STATUS_TAG = {
  todo: '<span class="tag tag-gray">待处理</span>',
  doing: '<span class="tag tag-blue">整改中</span>',
  review: '<span class="tag tag-amber">待复核</span>',
  done: '<span class="tag tag-green">已闭环</span>'
};

/* ---------- 锚点定位：卡片跳转后滚动到目标章节并高亮 ---------- */
let _focusTimer = null;
function focusHashSection(opt) {
  const o = opt || {};
  const raw = (location.hash || '').replace(/^#/, '');
  if (!raw) return false;
  let id = raw;
  try { id = decodeURIComponent(raw); } catch (err) { /* 保持原值 */ }
  const el = document.getElementById(id);
  if (!el) return false;

  const reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  try {
    el.scrollIntoView({ behavior: (o.smooth && !reduce) ? 'smooth' : 'auto', block: 'start' });
  } catch (err) {
    el.scrollIntoView(true);
  }

  // 先移除再强制回流，保证重复点击也能重新播放高亮动画
  el.classList.remove('section-focus');
  void el.offsetWidth;
  el.classList.add('section-focus');
  if (_focusTimer) clearTimeout(_focusTimer);
  _focusTimer = setTimeout(() => el.classList.remove('section-focus'), 2000);

  if (!o.silent) {
    const h = el.querySelector('.section-head h2');
    const t = h ? (h.textContent || '').replace(/\s+/g, ' ').trim() : '';
    if (t) toast(`已定位到「${t}」`);
  }
  return true;
}

/* 同页锚点链接拦截 + hash 变化响应 */
function bindAnchorLinks() {
  document.addEventListener('click', e => {
    const t = e.target;
    const a = (t && t.closest) ? t.closest('a[href*="#sec-"]') : null;
    if (!a) return;
    const href = a.getAttribute('href') || '';
    const idx = href.indexOf('#');
    const path = href.slice(0, idx);
    const hash = href.slice(idx + 1);
    const here = location.pathname.split('/').pop() || 'index.html';
    // 仅拦截同页锚点；跨页跳转交给浏览器，由目标页加载后自行定位
    if (path === '' || path === here || path === './' + here) {
      e.preventDefault();
      if (location.hash === '#' + hash) focusHashSection({ smooth: true });
      else location.hash = hash;
    }
  });
  window.addEventListener('hashchange', () => focusHashSection({ smooth: true }));
}

/* ---------- 启动 ---------- */
document.addEventListener('DOMContentLoaded', () => {
  mountShell();
  if (typeof window.initPage === 'function') window.initPage();
  setTimeout(animateBars, 120);
  bindAnchorLinks();
  // 等 initPage 的异步渲染与 reveal 动画落位后再定位
  setTimeout(() => focusHashSection({ smooth: true }), 280);
  // 图表/表格高度变化可能导致偏移，二次校正（静默，不重复提示）
  setTimeout(() => focusHashSection({ smooth: false, silent: true }), 900);
});
