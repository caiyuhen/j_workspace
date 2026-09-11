/* ============================================================
   app.js · 共享行为层（App Shell 行为 / 导航态 / 通用交互）
   所有页面统一引用：<script src="mock.js"></script><script src="app.js"></script>
   ============================================================ */

/* ---------- 页面元信息：顶栏标题与副标题 ---------- */
const PAGE_META = {
  overview: { t:'质控总览', s:'数据质量实时看板 · 中医院肿瘤数据登记系统', crumb:'数据质量控制' },
  pdca:     { t:'PDCA 质控闭环', s:'计划 → 执行 → 检查 → 改进 · 持续迭代', crumb:'数据质量控制' },
  rules:    { t:'校验规则库', s:'7 类质控维度 · 496 条校验规则', crumb:'CHECK 检查验证' },
  check:    { t:'质控执行与异常', s:'规则批次运行 · 异常清单 · SDV 源数据核查', crumb:'CHECK 检查验证' },
  act:      { t:'改进与纠正措施', s:'查询管理 · 数据修正 · 根因分析 · 规则迭代', crumb:'ACT 改进纠正' },
  report:   { t:'质控报告中心', s:'五级报告体系 · 实时看板 / 日报 / 周报 / 月报 / 总结', crumb:'质控报告' }
};

/* ---------- Lucide 风格图标（inline SVG，禁用 emoji） ---------- */
const ICON_PATHS = {
  'layout-dashboard':'<rect x="3" y="3" width="7" height="9" rx="1"/><rect x="14" y="3" width="7" height="5" rx="1"/><rect x="14" y="12" width="7" height="9" rx="1"/><rect x="3" y="16" width="7" height="5" rx="1"/>',
  'refresh-cw':'<path d="M3 12a9 9 0 0 1 15-6.7L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-15 6.7L3 16"/><path d="M3 21v-5h5"/>',
  'shield-check':'<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/>',
  'list-checks':'<path d="m3 5 2 2 3-3"/><path d="m3 13 2 2 3-3"/><path d="M12 6h9"/><path d="M12 14h9"/><path d="M3 20h18"/>',
  'wrench':'<path d="M14.7 6.3a4 4 0 0 0 5 5l-9.2 9.2a2.1 2.1 0 0 1-3-3z"/><path d="M19.7 11.3 22 9a5.5 5.5 0 0 0-7-7l2.3 2.3"/>',
  'file-text':'<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/><path d="M9 13h6"/><path d="M9 17h6"/>',
  'layers':'<path d="m12 2 9 5-9 5-9-5z"/><path d="m3 12 9 5 9-5"/><path d="m3 17 9 5 9-5"/>',
  'target':'<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1.4"/>',
  'git-compare':'<circle cx="6" cy="18" r="3"/><circle cx="18" cy="6" r="3"/><path d="M13 6H8a2 2 0 0 0-2 2v7"/><path d="M11 18h5a2 2 0 0 0 2-2V9"/>',
  'clock':'<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.2 1.9"/>',
  'activity':'<path d="M3 12h4l2.5-7 5 14L17 12h4"/>',
  'alert-triangle':'<path d="M10.3 3.8 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.8a2 2 0 0 0-3.4 0z"/><path d="M12 9v4"/><path d="M12 17h.01"/>',
  'alert-circle':'<circle cx="12" cy="12" r="9"/><path d="M12 8v5"/><path d="M12 16h.01"/>',
  'check-circle':'<circle cx="12" cy="12" r="9"/><path d="m8.5 12.2 2.4 2.4 4.6-4.8"/>',
  'search':'<circle cx="11" cy="11" r="7"/><path d="m20 20-3.2-3.2"/>',
  'filter':'<path d="M3 5h18l-7 8v6l-4 2v-8z"/>',
  'download':'<path d="M12 3v12"/><path d="m7.5 11 4.5 4.5L16.5 11"/><path d="M4 20h16"/>',
  'plus':'<path d="M12 5v14"/><path d="M5 12h14"/>',
  'chevron-right':'<path d="m9 6 6 6-6 6"/>',
  'chevron-down':'<path d="m6 9 6 6 6-6"/>',
  'arrow-right':'<path d="M4 12h15"/><path d="m13 6 6 6-6 6"/>',
  'arrow-up-right':'<path d="M7 17 17 7"/><path d="M8 7h9v9"/>',
  'x':'<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
  'bell':'<path d="M18 9a6 6 0 1 0-12 0c0 6-2 7-2 7h16s-2-1-2-7"/><path d="M10.5 20a2 2 0 0 0 3 0"/>',
  'database':'<ellipse cx="12" cy="5.5" rx="8" ry="3.2"/><path d="M4 5.5v6c0 1.8 3.6 3.2 8 3.2s8-1.4 8-3.2v-6"/><path d="M4 11.5v6c0 1.8 3.6 3.2 8 3.2s8-1.4 8-3.2v-6"/>',
  'users':'<circle cx="9" cy="8" r="3.4"/><path d="M3 20c0-3.3 2.7-5.4 6-5.4s6 2.1 6 5.4"/><path d="M16.5 4.6a3.4 3.4 0 0 1 0 6.6"/><path d="M18 14.9c2 .8 3.3 2.5 3.3 5.1"/>',
  'calendar-days':'<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M8 3v4"/><path d="M16 3v4"/><path d="M3 10h18"/><path d="M8 14h.01"/><path d="M12 14h.01"/><path d="M16 14h.01"/><path d="M8 18h.01"/><path d="M12 18h.01"/>',
  'calendar-range':'<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M8 3v4"/><path d="M16 3v4"/><path d="M3 10h18"/><path d="M7 14h4"/><path d="M13 18h4"/>',
  'file-bar-chart':'<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/><path d="M9 18v-3"/><path d="M12 18v-6"/><path d="M15 18v-4"/>',
  'clipboard-check':'<rect x="7" y="4" width="10" height="4" rx="1"/><path d="M17 6h2a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h2"/><path d="m9 14 2 2 4-4"/>',
  'lock':'<rect x="4" y="10" width="16" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3"/>',
  'settings':'<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.6 1.6 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.6 1.6 0 0 0-2.7 1.1v.3a2 2 0 1 1-4 0v-.2a1.6 1.6 0 0 0-2.8-1.1l-.1.1A2 2 0 1 1 4.5 17l.1-.1A1.6 1.6 0 0 0 3.5 14H3a2 2 0 1 1 0-4h.2a1.6 1.6 0 0 0 1.1-2.8l-.1-.1A2 2 0 1 1 7 4.3l.1.1a1.6 1.6 0 0 0 1.8.3H9a1.6 1.6 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.2a1.6 1.6 0 0 0 2.7 1.1l.1-.1A2 2 0 1 1 19.7 7l-.1.1a1.6 1.6 0 0 0-.3 1.8V9a1.6 1.6 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.2a1.6 1.6 0 0 0-1.4 1z"/>',
  'trending-down':'<path d="m3 7 6.5 6.5 4-4L21 17"/><path d="M21 12v5h-5"/>',
  'trending-up':'<path d="m3 17 6.5-6.5 4 4L21 7"/><path d="M16 7h5v5"/>',
  'git-branch':'<path d="M6 3v12"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="6" r="3"/><path d="M18 9c0 4-6 3-9 6"/>',
  'route':'<circle cx="6" cy="19" r="3"/><circle cx="18" cy="5" r="3"/><path d="M15 5H9a3.5 3.5 0 0 0 0 7h6a3.5 3.5 0 0 1 0 7H9"/>',
  'file-check':'<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/><path d="m9 15 2 2 4-4"/>',
  'eye':'<path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7-10-7-10-7z"/><circle cx="12" cy="12" r="3"/>',
  'send':'<path d="M21 3 3 10.5l7 3 3 7z"/><path d="M21 3 10 14"/>',
  'history':'<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/><path d="M12 7.5V12l3.2 2"/>',
  'pie-chart':'<path d="M21 12A9 9 0 1 1 12 3v9z"/><path d="M16 3.5A9 9 0 0 1 20.5 8H16z"/>',
  'menu':'<path d="M4 7h16"/><path d="M4 12h16"/><path d="M4 17h16"/>',
  'sparkles':'<path d="m12 3 1.9 4.6L18.5 9.5l-4.6 1.9L12 16l-1.9-4.6L5.5 9.5l4.6-1.9z"/><path d="M18 15.5 19 18l2.5 1-2.5 1L18 22.5 17 20l-2.5-1L17 18z"/>',
  'shield-alert':'<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="M12 8v4"/><path d="M12 15h.01"/>',
  'inbox':'<path d="M22 12h-6l-2 3h-4l-2-3H2"/><path d="M5.4 5h13.2a2 2 0 0 1 1.8 1.1L22 12v5a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2v-5l1.6-5.9A2 2 0 0 1 5.4 5z"/>',
  'link':'<path d="M10 13a5 5 0 0 0 7.5.5l2-2A5 5 0 0 0 12.5 4.5l-1.2 1.2"/><path d="M14 11a5 5 0 0 0-7.5-.5l-2 2A5 5 0 0 0 11.5 19.5l1.2-1.2"/>',
  'copy':'<rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
  'printer':'<path d="M6 9V3h12v6"/><rect x="3" y="9" width="18" height="8" rx="2"/><path d="M6 15h12v6H6z"/>',
  'flask':'<path d="M9 3h6"/><path d="M10 3v6.5L4.6 18a2 2 0 0 0 1.7 3h11.4a2 2 0 0 0 1.7-3L14 9.5V3"/><path d="M7 15h10"/>',
  'stethoscope':'<path d="M5 3v5a4 4 0 0 0 8 0V3"/><path d="M9 12v3a5 5 0 0 0 10 0v-1"/><circle cx="19" cy="10" r="2"/>',
  'book-open':'<path d="M12 6.5C10.5 5 8.5 4.5 3 4.5v13c5.5 0 7.5.5 9 2 1.5-1.5 3.5-2 9-2v-13c-5.5 0-7.5.5-9 2z"/><path d="M12 6.5V21"/>'
};
function ico(name, size, cls){
  const p = ICON_PATHS[name] || ICON_PATHS['alert-circle'];
  const s = size || 16;
  return `<svg class="${cls||''}" width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">${p}</svg>`;
}

/* ---------- 导航态：依据 body[data-page] 标记 active ---------- */
function initNav(){
  const key = document.body.dataset.page;
  document.querySelectorAll('.nav-item[data-nav]').forEach(a=>{
    a.classList.remove('active'); a.removeAttribute('aria-current');
    if(a.dataset.nav === key){ a.classList.add('active'); a.setAttribute('aria-current','page'); }
  });
  const meta = PAGE_META[key];
  if(meta){
    const t = document.querySelector('.top-t'); if(t) t.textContent = meta.t;
    const s = document.querySelector('.top-sub'); if(s) s.textContent = meta.s;
    const c = document.querySelector('.crumb .crumb-cur'); if(c) c.textContent = meta.crumb;
    document.title = meta.t + ' · 中医院肿瘤数据登记系统 数据质量控制平台';
  }
  const mb = document.getElementById('navToggle');
  if(mb) mb.addEventListener('click', ()=> document.querySelector('.app-nav').classList.toggle('open'));
}

/* ---------- Toast ---------- */
function toast(msg, type){
  let box = document.getElementById('toast');
  if(!box){ box = document.createElement('div'); box.id='toast'; document.body.appendChild(box); }
  const el = document.createElement('div');
  el.className = 'toast' + (type ? ' ' + type : '');
  el.innerHTML = ico(type==='ok'?'check-circle':(type==='warn'?'alert-triangle':'bell'),15) + '<span>' + msg + '</span>';
  box.appendChild(el);
  setTimeout(()=>{ el.style.transition='opacity .3s,transform .3s'; el.style.opacity='0'; el.style.transform='translateX(18px)';
    setTimeout(()=>el.remove(),300); }, 2600);
}

/* ---------- Modal ---------- */
function openModal(id){
  const m = document.getElementById(id); if(!m) return;
  m.classList.add('show');
}
function closeModal(id){
  const m = document.getElementById(id); if(!m) return;
  m.classList.remove('show');
}
function initModals(){
  document.querySelectorAll('.modal-mask').forEach(mask=>{
    mask.addEventListener('click', e=>{ if(e.target === mask) mask.classList.remove('show'); });
  });
  document.addEventListener('keydown', e=>{
    if(e.key === 'Escape') document.querySelectorAll('.modal-mask.show').forEach(m=>m.classList.remove('show'));
  });
}

/* ---------- 载入动画：为直接子块添加 reveal 延时 ---------- */
function initReveal(){
  const nodes = document.querySelectorAll('.app-content > *');
  nodes.forEach((n,i)=>{
    n.classList.add('reveal');
    n.style.animationDelay = Math.min(i*55, 440) + 'ms';
  });
}

/* ---------- 数字滚动 ---------- */
function countUp(el){
  const target = parseFloat(el.dataset.count);
  if(isNaN(target)) return;
  const dec = (el.dataset.dec !== undefined) ? +el.dataset.dec : ((target % 1) ? 1 : 0);
  const dur = 900, st = performance.now();
  function step(now){
    const p = Math.min((now - st)/dur, 1);
    const e = 1 - Math.pow(1 - p, 3);
    el.textContent = (target * e).toFixed(dec).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    if(p < 1) requestAnimationFrame(step);
  }
  requestAnimationFrame(step);
}
function initCount(){ document.querySelectorAll('[data-count]').forEach(countUp); }

/* ---------- 进度条动画（先 0 后填充） ---------- */
function initBars(){
  document.querySelectorAll('.bar-fill[data-w]').forEach(b=>{
    const w = b.dataset.w; b.style.width = '0%';
    setTimeout(()=>{ b.style.width = w + '%'; }, 120);
  });
}

/* ---------- 通用工具 ---------- */
function levelTag(lv){
  const map = { '严重':'tag-danger', '重要':'tag-warn', '一般':'tag-info',
                '紧急':'tag-danger' };
  return `<span class="tag ${map[lv]||'tag-mute'}">${lv}</span>`;
}
function statusTag(st){
  const map = { '待处理':'tag-danger','处理中':'tag-warn','已修正':'tag-ok','已关闭':'tag-mute',
                '待回复':'tag-danger','已回复待审':'tag-warn','已完成':'tag-ok','运行中':'tag-info',
                '待人工核查':'tag-warn','启用':'tag-ok','灰度':'tag-warn','停用':'tag-mute',
                '已生成':'tag-ok','已审核':'tag-brand','已归档':'tag-mute','编制中':'tag-warn',
                '进行中':'tag-warn','待启动':'tag-mute','生产':'tag-ok','灰度中':'tag-warn' };
  return `<span class="tag ${map[st]||'tag-mute'}">${st}</span>`;
}
function dimName(key){ const d = RULE_DIMS.find(x=>x.key===key); return d ? d.name : key; }
function dimColor(key){ const d = RULE_DIMS.find(x=>x.key===key); return d ? d.color : '#64748B'; }

/* 未实现的演示按钮统一提示 */
function demoTip(text){ toast(text || '演示原型：该操作已模拟执行', 'ok'); }

/* ---------- 启动 ---------- */
document.addEventListener('DOMContentLoaded', ()=>{
  initNav(); initModals(); initReveal(); initCount(); initBars();
  if(typeof pageInit === 'function') pageInit();
});
