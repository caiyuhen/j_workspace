/* 独立菜单页交互：多级展开/折叠、点击选中、面包屑联动、移动端抽屉 */
(function () {
  "use strict";

  const sidebar = document.getElementById("menu-sidebar");
  const drawerBtn = document.getElementById("drawer-btn");
  const mask = document.getElementById("drawer-mask");
  const toggles = Array.from(document.querySelectorAll(".menu-link.toggle"));
  const leaves = Array.from(document.querySelectorAll(".menu-link.leaf"));

  const breadcrumbEl = document.getElementById("breadcrumb");
  const titleEl = document.getElementById("content-title");
  const descEl = document.getElementById("content-desc");
  const badgeEl = document.getElementById("content-badge");
  const routeEl = document.getElementById("content-route");

  /* ---------- 展开 / 折叠 ---------- */
  function setExpanded(btn, open) {
    const subId = btn.getAttribute("aria-controls");
    const sub = subId ? document.getElementById(subId) : null;
    if (!sub) return;
    btn.setAttribute("aria-expanded", String(open));
    sub.classList.toggle("open", open);
    sub.classList.toggle("collapse", !open);
  }

  function isOpen(btn) {
    return btn.getAttribute("aria-expanded") === "true";
  }

  // 手风琴：同级只保留一个展开
  function toggleBranch(btn) {
    const willOpen = !isOpen(btn);
    const parentList = btn.closest(".menu-list");
    parentList.querySelectorAll(":scope > .menu-item.has-children > .menu-link.toggle")
      .forEach((sibling) => {
        if (sibling !== btn) setExpanded(sibling, false);
      });
    setExpanded(btn, willOpen);
  }

  toggles.forEach((btn) => {
    btn.addEventListener("click", () => toggleBranch(btn));
  });

  document.getElementById("expand-all").addEventListener("click", () => {
    toggles.forEach((btn) => setExpanded(btn, true));
  });
  document.getElementById("collapse-all").addEventListener("click", () => {
    toggles.forEach((btn) => setExpanded(btn, false));
  });

  /* ---------- 选中态 + 内容区联动 ---------- */
  function clearActive() {
    leaves.forEach((l) => l.classList.remove("active"));
    document.querySelectorAll(".menu-item.branch-active")
      .forEach((li) => li.classList.remove("branch-active"));
  }

  // 展开叶子菜单的全部祖先并标记 branch-active
  function expandAncestors(leaf) {
    let sub = leaf.closest(".menu-list");
    while (sub && sub.classList.contains("menu-list")) {
      const parentItem = sub.parentElement.closest(".menu-item.has-children");
      if (!parentItem) break;
      parentItem.classList.add("branch-active");
      const parentBtn = parentItem.querySelector(":scope > .menu-link.toggle");
      if (parentBtn) setExpanded(parentBtn, true);
      sub = parentItem.closest(".menu-list");
    }
  }

  function buildBreadcrumb(leaf) {
    const group = leaf.dataset.group;
    const parts = ["功能导航"];
    if (group) parts.push(...group.split("/").map((s) => s.trim()));
    parts.push(leaf.dataset.title || leaf.textContent.trim());
    breadcrumbEl.innerHTML = parts.map((p) => `<li>${p}</li>`).join("");
  }

  function selectLeaf(leaf) {
    clearActive();
    leaf.classList.add("active");
    expandAncestors(leaf);
    buildBreadcrumb(leaf);
    titleEl.textContent = leaf.dataset.title || leaf.textContent.trim();
    descEl.textContent = leaf.dataset.desc || "该功能页面建设中。";
    badgeEl.textContent = leaf.dataset.group || "导航";
    routeEl.textContent = leaf.getAttribute("href");
  }

  // 外部真实路由（/ 与 /plan）直接跳转；# 锚点菜单仅更新内容区
  leaves.forEach((leaf) => {
    leaf.addEventListener("click", (e) => {
      const href = leaf.getAttribute("href") || "";
      if (href.startsWith("#")) {
        e.preventDefault();
        history.replaceState(null, "", href);
        selectLeaf(leaf);
        closeDrawer();
      } else {
        selectLeaf(leaf); // 真实路由：保留选中态后随浏览器跳转
      }
    });
  });

  /* ---------- 移动端抽屉 ---------- */
  function openDrawer() {
    sidebar.classList.add("drawer-open");
    mask.classList.remove("hidden");
    drawerBtn.setAttribute("aria-expanded", "true");
  }
  function closeDrawer() {
    if (window.innerWidth > 960) return;
    sidebar.classList.remove("drawer-open");
    mask.classList.add("hidden");
    drawerBtn.setAttribute("aria-expanded", "false");
    drawerBtn.focus(); // 焦点归还汉堡按钮，避免落在屏幕外的菜单项上
  }
  drawerBtn.addEventListener("click", openDrawer);
  mask.addEventListener("click", closeDrawer);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeDrawer();
  });

  /* ---------- 键盘导航：roving tabindex + 方向键（WAI-ARIA 模式） ----------
     ↓ / ↑   在当前可见菜单项间移动焦点（跳过折叠组内的项）
     →       展开当前分组并移入第一项；叶子项不响应
     ←       折叠当前分组；二级项则回到所属一级分组按钮
     Home/End 跳到首个 / 末个可见项
     Enter/Space  原生触发（分组展开折叠、叶子跳转），无需额外处理
  ---------------------------------------------------------------- */
  const allItems = Array.from(document.querySelectorAll(".menu-link"));

  // 仅当前可见（祖先链上没有折叠子菜单）的项可被方向键访问
  function visibleItems() {
    return allItems.filter((el) => {
      let sub = el.closest(".menu-list");
      while (sub && sub.classList.contains("menu-list")) {
        if (sub.classList.contains("collapse") && !sub.classList.contains("open")) return false;
        sub = sub.parentElement.closest(".menu-list");
      }
      return true;
    });
  }

  // 同一时刻只有一个菜单项可 Tab 聚焦，其余 tabindex=-1
  function syncRoving() {
    const current = document.querySelector(".menu-link.leaf.active") || allItems[0];
    allItems.forEach((el) => { el.tabIndex = el === current ? 0 : -1; });
  }

  function focusItem(el) {
    if (!el) return;
    allItems.forEach((item) => { item.tabIndex = item === el ? 0 : -1; });
    el.focus();
  }

  function isToggle(el) { return el.classList.contains("toggle"); }

  function onMenuKeydown(e) {
    const item = e.target.closest(".menu-link");
    if (!item) return;
    const items = visibleItems();
    const idx = items.indexOf(item);
    let handled = true;

    switch (e.key) {
      case "ArrowDown":
        focusItem(items[idx + 1] || items[0]);
        break;
      case "ArrowUp":
        focusItem(items[idx - 1] || items[items.length - 1]);
        break;
      case "ArrowRight":
        if (isToggle(item)) {
          if (!isOpen(item)) setExpanded(item, true);
          const sub = document.getElementById(item.getAttribute("aria-controls"));
          focusItem(sub && sub.querySelector(".menu-link"));
        }
        break;
      case "ArrowLeft":
        if (isToggle(item) && isOpen(item)) {
          setExpanded(item, false); // 已聚焦在分组按钮上：直接折叠
        } else {
          // 二级项：回到所属一级分组按钮并折叠该组
          const parentBtn = item.closest(".menu-item.has-children")
            && item.closest(".menu-item.has-children").querySelector(":scope > .menu-link.toggle");
          if (parentBtn) {
            setExpanded(parentBtn, false);
            focusItem(parentBtn);
          }
        }
        break;
      case "Home":
        focusItem(items[0]);
        break;
      case "End":
        focusItem(items[items.length - 1]);
        break;
      default:
        handled = false;
    }
    if (handled) e.preventDefault();
  }

  sidebar.addEventListener("keydown", onMenuKeydown);
  // 鼠标点击后同步 roving tabindex，保证下次 Tab 从当前项继续
  sidebar.addEventListener("focusin", (e) => {
    if (e.target.classList && e.target.classList.contains("menu-link")) {
      allItems.forEach((item) => { item.tabIndex = item === e.target ? 0 : -1; });
    }
  });

  /* ---------- 初始状态：按 location.hash 激活对应菜单 ---------- */
  function activateFromHash() {
    const hash = location.hash;
    if (!hash) return;
    const target = leaves.find((l) => l.getAttribute("href") === hash);
    if (target) selectLeaf(target);
  }
  window.addEventListener("hashchange", activateFromHash);
  activateFromHash();
  syncRoving();
})();
