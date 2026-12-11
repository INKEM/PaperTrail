let abstractResize;
function setupAbstractPreview() {
  abstractResize?.disconnect();
  const panel = document.querySelector(".paper-abstract");
  if (!panel) return;
  const toggle = panel.querySelector(".abstract-toggle");
  const body = panel.querySelector("#abstract-text");
  panel.classList.add("preview-ready");
  function render() {
    const shown = body.querySelector("[data-abstract]:not([hidden])");
    const style = getComputedStyle(shown);
    const previewHeight = parseFloat(style.lineHeight) * Number(style.getPropertyValue("--preview-lines"));
    toggle.hidden = shown.scrollHeight <= previewHeight + 1;
    if (toggle.hidden) panel.classList.remove("expanded");
    const expanded = panel.classList.contains("expanded");
    toggle.setAttribute("aria-expanded", String(expanded));
    toggle.textContent = expanded ? "收起" : "展开";
  }
  toggle.addEventListener("click", () => {
    panel.classList.toggle("expanded");
    render();
  });
  for (const choice of panel.querySelectorAll(".languages button")) {
    choice.addEventListener("click", () => {
      for (const button of panel.querySelectorAll(".languages button")) {
        button.setAttribute("aria-pressed", String(choice === button));
      }
      for (const text of body.querySelectorAll("[data-abstract]")) {
        text.hidden = text.dataset.abstract !== choice.dataset.lang;
      }
      render();
    });
  }
  abstractResize = new ResizeObserver(render);
  abstractResize.observe(body);
  render();
}
function setupSettingsTabs(form) {
  const tabs = Array.from(document.querySelectorAll('.settings-tabs [role="tab"]'));
  function activate(tab) {
    for (const item of tabs) {
      const active = item === tab;
      item.setAttribute("aria-selected", String(active));
      item.tabIndex = active ? 0 : -1;
      document.getElementById(item.getAttribute("aria-controls")).hidden = !active;
    }
    const section = new URL(tab.href).searchParams.get("section");
    form.elements.section.value = section;
    form.querySelector(".save").hidden = ["storage","library","about"].includes(section);
  }
  function switchTo(tab) {
    activate(tab);
    history.replaceState(history.state, "", tab.href);
    if (!reducedMotion.matches) document.getElementById(tab.getAttribute("aria-controls")).animate([{opacity: .5}, {opacity: 1}], {duration: 170, easing: "ease-out"});
  }
  for (const [index, tab] of tabs.entries()) {
    tab.addEventListener("click", event => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      switchTo(tab);
    });
    tab.addEventListener("keydown", event => {
      const next = { ArrowDown: index + 1, ArrowUp: index - 1, ArrowRight: index + 1, ArrowLeft: index - 1, Home: 0, End: tabs.length - 1 }[event.key];
      if (next === undefined) return;
      event.preventDefault();
      const target = tabs[(next + tabs.length) % tabs.length];
      switchTo(target);
      target.focus();
    });
  }
  form.addEventListener("invalid", event => {
    const panel = event.target.closest('[role="tabpanel"]');
    if (panel?.hidden) switchTo(document.getElementById(panel.getAttribute("aria-labelledby")));
  }, true);
  form.addEventListener("input", () => document.querySelector(".saved")?.remove());
  activate(tabs.find(tab => tab.getAttribute("aria-selected") === "true"));
}

function setupAppearancePreview(form) {
  const caption = form.querySelector(".palette-name");
  function preview() {
    const palette = form.querySelector('[name="color_palette"]:checked');
    if (!palette) return;
    document.documentElement.dataset.palette = palette.value;
    document.documentElement.dataset.theme = form.elements.color_theme.value;
    caption.textContent = palette.getAttribute("aria-label");
  }
  form.addEventListener("change", event => {
    if (["color_palette", "color_theme"].includes(event.target.name)) preview();
  });
  preview();
}

const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
const article = () => document.querySelector("article");
const aside = () => document.querySelector("main > aside");
const pageScroll = () => document.querySelector(".page-scroll");
const statusBox = document.getElementById("route-status");
const libraryPath = document.documentElement.dataset.libraryPath ?? location.pathname.match(/^\/l\/[a-z][a-z0-9-]*\//)?.[0] ?? "/";
window.paperTrailPath = path => libraryPath + path.slice(1);
const contextPath = url => "/" + cleanRoute(url).slice(url.pathname.length);
const contextURL = path => new URL(window.paperTrailPath(path), location.origin);
const localPath = url => url.pathname + url.search + url.hash;
const currentURL = () => new URL(location.href);
const asset = url => url.searchParams.get("tab") || "papers";
const library = url => ["papers", "topics"].includes(asset(url));
let searchTimer, loadingTimer, pending, transition, disconnectMap, observedLinks;
let revision = 0;
let rendered = currentURL();
let traversing = false;

function cleanRoute(url) {
  const clean = new URL(url);
  clean.searchParams.delete("from");
  clean.searchParams.delete("list");
  clean.searchParams.sort();
  return localPath(clean);
}
// Store each visited source once per history entry. Shared URLs still carry an
// immediate source, while Back, Forward and reload retain the local chain.
function sameSourcePage(first, second) {
  const a = new URL(first, location.origin), b = new URL(second, location.origin);
  a.hash = b.hash = "";
  for (const key of ["journal", "report_view", "report_day", "report_metric", "report_bucket"]) {
    a.searchParams.delete(key);
    b.searchParams.delete(key);
  }
  return contextPath(a) === contextPath(b);
}
function sourceTrail(state, here, target, back) {
  const trail = state.sourceTrail || [];
  if (back) {
    const index = trail.findLastIndex(path => sameSourcePage(path, target));
    if (index !== -1) return trail.slice(0, index);
  }
  const from = target.searchParams.get("from");
  if (from && sameSourcePage(from, here)) return [...trail, localPath(here)];
  return from && from === here.searchParams.get("from") ? trail : [];
}
function restoreSourceLink() {
  const link = article()?.querySelector(".route-bar .source-link");
  const prior = history.state?.sourceTrail?.at(-1);
  if (!link || !prior || !sameSourcePage(link.href, prior)) return;
  const target = new URL(prior, location.origin);
  const anchor = new URL(link.href).hash;
  if (anchor) target.hash = anchor;
  link.href = target;
}
function entity(url) {
  const p = url.searchParams;
  if (asset(url) === "papers") return "p" + p.get("id");
  return p.get("branch") ? "b" + p.get("branch") : p.get("entry") || "t" + p.get("id");
}
function canonicalSelection() {
  const url = currentURL();
  for (const key of ["from", "list"]) {
    if (url.searchParams.has(key) && !url.searchParams.get(key).startsWith("/?")) {
      url.searchParams.delete(key);
      history.replaceState(history.state, "", url);
    }
  }
  const panel = article();
  const id = panel?.dataset.record;
  if (!id || url.searchParams.has("branch")) return;
  if (asset(url) === "map" || url.searchParams.get("view") === "graph") {
    url.searchParams.set("tab", panel.dataset.asset);
    url.searchParams.delete("view");
  }
  const model = panel.querySelector("#map-data");
  if (model) {
    const {selected} = JSON.parse(model.content.textContent);
    if (selected) url.searchParams.set("selected", selected);
    else url.searchParams.delete("selected");
    url.searchParams.delete("source");
    url.searchParams.delete("scope");
  }
  if (!library(url)) return;
  if (asset(url) === "topics" && url.searchParams.get("view") === "text") url.searchParams.delete("view");
  url.searchParams.set("id", id);
  url.searchParams.set("tab", asset(url));
  if (asset(url) === "papers" && panel.dataset.view === "detail") url.searchParams.delete("view");
  if (location.href !== url.href) history.replaceState(history.state, "", url);
}

// Context is always a flat pair of local routes, even after many cross-links.
function prepareLink(link) {
  if (!link.hasAttribute("href") || !link.closest("article") ||
      link.closest(".route-bar") || link.matches("[data-parent],[data-return],[data-session-note],[data-explicit-origin],[download]")) return;
  const source = currentURL();
  const url = new URL(link.href);
  if (url.origin !== location.origin || url.pathname !== libraryPath || !library(source) ||
      !library(url) || url.searchParams.has("export") || link.getAttribute("href").startsWith("#")) return;
  if (!["id", "branch", "entry"].some(key => url.searchParams.has(key))) return;
  const cross = entity(source) !== entity(url);
  const revisionRow = link.closest('[id^="revision-"]');
  if (revisionRow) source.hash = revisionRow.id;
  const leavingCard = source.searchParams.has("card") &&
    source.searchParams.get("card") !== url.searchParams.get("card");
  const leavingSession = source.searchParams.has("source") &&
    source.searchParams.get("source") !== url.searchParams.get("source") &&
    [source.searchParams.get("view"), source.searchParams.get("section")].includes("sessions");
  const leavingNote = source.searchParams.has("note") && source.searchParams.get("note") !== url.searchParams.get("note");
  const from = cross || leavingNote || leavingCard || leavingSession ? contextPath(source) : source.searchParams.get("from");
  let start = source.searchParams.get("list");
  if (!start && cross) {
    if (source.searchParams.has("selected") && aside()?.dataset.filters) {
      const list = new URL(aside().dataset.filters, location.origin);
      const current = aside().querySelector(".result[aria-current]")?.href;
      if (current) list.searchParams.set("id", new URL(current).searchParams.get("id"));
      start = contextPath(list);
    } else start = contextPath(source);
  }
  for (const [key, value] of [["from", from], ["list", start]]) {
    if (value) url.searchParams.set(key, value);
  }
  if (link.href !== url.href) link.href = url.href;
  if (!cross || link.closest("nav") || link.matches(".open-related")) return;
  const kind = entity(url).startsWith("p") ? "papers" : "topics";
  link.classList.add("asset-link", kind);
  if (!link.querySelector("svg") && !link.closest(".relation-heading,.relation-card li") && !link.closest(".backlink-row")) {
    link.prepend(document.getElementById("route-icon-" + kind).content.cloneNode(true));
  }
}

function snapshot() {
  const panel = article();
  const abstract = panel?.querySelector(".paper-abstract");
  return {
    focusLink: panel?.contains(document.activeElement) ? document.activeElement.closest("a[href]")?.href : null,
    list: aside()?.querySelector(".list")?.scrollTop || 0, aside: aside()?.scrollTop || 0,
    article: panel?.scrollTop || 0, page: pageScroll()?.scrollTop || 0,
    inspector: panel?.querySelector("#map-info")?.scrollTop || 0,
    summary: panel?.querySelector("#map-summary")?.scrollTop || 0,
    open: Array.from(panel?.querySelectorAll("details") || [], d => d.open),
    language: abstract?.querySelector("[data-lang][aria-pressed=true]")?.dataset.lang,
    expanded: !!abstract?.classList.contains("expanded"), map: history.state?.researchMap
  };
}
function remember(url = currentURL(), updateHistory = true) {
  if (traversing) return;
  const state = snapshot();
  try { sessionStorage.setItem("pt-view:" + cleanRoute(url), JSON.stringify(state)); } catch {}
  if (updateHistory) history.replaceState({...history.state, viewState: state}, "");
  return state;
}
function previousView(url) {
  try { return JSON.parse(sessionStorage.getItem("pt-view:" + cleanRoute(url))); } catch { return null; }
}
function suppressNavigationOutline(target) {
  if (!target || target === document.body || target.hasAttribute("data-navigation-focus")) return;
  target.setAttribute("data-navigation-focus", "");
  target.addEventListener("blur", () => target.removeAttribute("data-navigation-focus"), {once:true});
}
function focusNavigationTarget(target) {
  if (!target) return;
  if (!target.matches("a[href],button,input,select,textarea,[tabindex]")) target.tabIndex = -1;
  suppressNavigationOutline(target);
  target.focus({preventScroll:true});
  if (document.activeElement !== target) target.removeAttribute("data-navigation-focus");
}
function focusDetail() {
  focusNavigationTarget(article()?.querySelector("h2") || article());
}
function openLegacySession() {
  const legacy = document.getElementById("legacy-" + location.hash.slice(1));
  if (!(legacy instanceof HTMLTemplateElement)) return false;
  const url = contextURL(legacy.content.textContent);
  queueMicrotask(() => navigate(url, {replace: true}));
  return true;
}
function revealReportNote(id, {focus = true} = {}) {
  if (!id?.startsWith("report-note-")) return false;
  const note = document.getElementById(id);
  const row = note?.closest(".drill > li");
  if (!row) return false;
  if (focus) focusNavigationTarget(note);
  row.scrollIntoView({block:"center"});
  return true;
}
function restoreReportNote() {
  const {reportNoteRow, ...state} = history.state || {};
  if (reportNoteRow) {
    history.replaceState(state, "");
    return revealReportNote(reportNoteRow);
  }
  return false;
}
function revealFragment({focus = true} = {}) {
  const id = location.hash.slice(1);
  if (revealReportNote(id, {focus})) return true;
  const scope = /^report-note-(report-list|trend-detail|event)-/.exec(id)?.[1];
  const fragment = scope === "event" ? article()?.querySelector(".event-detail") : document.getElementById(scope || id);
  if (!fragment) return openLegacySession();
  const inlineDetail = fragment.matches(".report-detail--inline");
  let target = inlineDetail ? fragment.querySelector("h3") : fragment;
  if (fragment.dataset.abstract) {
    const panel = fragment.closest(".paper-abstract");
    panel.querySelector(`[data-lang="${fragment.dataset.abstract}"][aria-pressed="false"]`)?.click();
    const toggle = panel.querySelector(".abstract-toggle");
    if (!toggle.hidden && toggle.getAttribute("aria-expanded") === "false") toggle.click();
    target = fragment.querySelector("mark") || fragment;
  }
  if (target.id.startsWith("comparison-")) {
    const fold = target.querySelector("details");
    if (fold) fold.open = true;
  }
  for (let el = target; el; el = el.parentElement) if (el.tagName === "DETAILS") el.open = true;
  if (focus) focusNavigationTarget(target);
  target.scrollIntoView({block: inlineDetail ? "nearest" : "start"});
  return true;
}
function restore(state, {focus = true} = {}) {
  const panel = article();
  if (!state || !panel) return;
  const choice = Array.from(panel.querySelectorAll("[data-lang]")).find(b => b.dataset.lang === state.language);
  if (choice && choice.getAttribute("aria-pressed") !== "true") choice.click();
  const toggle = panel.querySelector(".abstract-toggle");
  if (toggle && !toggle.hidden && (toggle.getAttribute("aria-expanded") === "true") !== state.expanded) toggle.click();
  panel.querySelectorAll("details").forEach((d, i) => { if (i < state.open.length) d.open = state.open[i]; });
  const list = aside()?.querySelector(".list"), inspector = panel.querySelector("#map-info");
  if (focus && state.focusLink) {
    const origin = Array.from(panel.querySelectorAll("a[href]")).find(link => link.href === state.focusLink);
    focusNavigationTarget(origin);
  }
  if (aside()) aside().scrollTop = state.aside;
  if (list) list.scrollTop = state.list;
  panel.scrollTop = state.article;
  if (inspector) inspector.scrollTop = state.inspector;
  const summary = panel.querySelector("#map-summary");
  if (summary) summary.scrollTop = state.summary || 0;
  pageScroll().scrollTop = state.page;
}
function activatePanel() {
  disconnectMap = window.setupResearchMap?.(url => {
    remember();
    const {step = 0, rootView, researchMap} = history.state || {};
    history.pushState({step: step + 1, rootView, researchMap, sourceTrail: history.state?.sourceTrail}, "", url);
    rendered = currentURL();
    lastStep = step + 1;
  });
  restoreSourceLink();
  window.renderReadingMath?.(article());
  setupAbstractPreview();
  article()?.querySelectorAll("a[href]").forEach(prepareLink);
  const info = document.querySelector("#map-info");
  if (info) {
    observedLinks = new MutationObserver(() => info.querySelectorAll("a").forEach(prepareLink));
    observedLinks.observe(info, {childList: true, subtree: true});
  }
  const stage = article()?.querySelector(".reading-progress");
  if (stage) {
    const url = new URL(stage.action);
    for (const key of ["from", "list"]) {
      const value = currentURL().searchParams.get(key);
      if (value) url.searchParams.set(key, value);
    }
    stage.action = url;
  }
}
function endLoading() {
  clearTimeout(loadingTimer);
  statusBox.hidden = true;
  article()?.removeAttribute("aria-busy");
}
function beginLoading() {
  endLoading();
  loadingTimer = setTimeout(() => {
    statusBox.textContent = "正在加载…";
    statusBox.hidden = false;
    article()?.setAttribute("aria-busy", "true");
  }, 300);
}
function cancelRequest() {
  clearTimeout(searchTimer);
  pending?.abort();
  transition?.skipTransition();
  endLoading();
  revision++;
}
async function swap(mode, apply) {
  if (reducedMotion.matches) { apply(); return; }
  if (document.startViewTransition) {
    document.documentElement.dataset.motion = mode;
    const current = document.startViewTransition(apply);
    transition = current;
    // A navigation or hidden document can skip the animation while the update succeeds.
    current.ready.catch(() => {});
    const finish = () => {
      if (transition === current) { transition = null; delete document.documentElement.dataset.motion; }
    };
    current.finished.then(finish, finish);
    await current.updateCallbackDone;
  } else {
    const outgoing = article();
    const end = mode === "back" ? {transform: "translateX(16px)", opacity: 0} : {opacity: .25};
    await outgoing.animate([{opacity: 1}, end], {duration: 80, easing: "ease-out"}).finished;
    apply();
    if (article() === outgoing) return;
    const start = mode === "enter" ? {transform: "translateX(16px)", opacity: .25} : {opacity: .25};
    article().animate([start, {transform: "none", opacity: 1}], {duration: mode === "tab" ? 90 : 140, easing: "ease-out"});
  }
}
function syncSidebar(next, search) {
  const old = aside();
  if (!next || !old) return;
  // Reuse the list DOM, including its scroll container, when only the selection changes.
  const sameLibrary = old.dataset.filters && old.dataset.filters === next.dataset.filters;
  const oldList = old.querySelector(".list");
  const newList = next.querySelector(".list");
  const journal = old.querySelector(".journal-tabs") && next.querySelector(".journal-tabs");
  if ((sameLibrary || journal) && oldList && newList) {
    const before = Array.from(oldList.children);
    const after = Array.from(newList.children);
    const sameRows = before.length === after.length && before.every((row, i) =>
      sameLibrary ? row.title === after[i].title && row.textContent === after[i].textContent : row.href === after[i].href);
    if (sameRows && (sameLibrary || before.length)) {
      before.forEach((row, i) => {
        if (after[i].hasAttribute("aria-current")) row.setAttribute("aria-current", "true");
        else row.removeAttribute("aria-current");
        if (after[i].href && row.href !== after[i].href) row.href = after[i].href;
      });
      const view = old.querySelector('[name="view"]');
      const replacement = next.querySelector('[name="view"]');
      if (replacement && view) view.value = replacement.value;
      else if (replacement) old.querySelector("form")?.prepend(replacement);
      else view?.remove();
      return;
    }
  }
  if (search && old.dataset.library === next.dataset.library && old.querySelector("#search")) {
    old.dataset.filters = next.dataset.filters;
    for (const selector of [":scope > small", ".list"]) old.querySelector(selector).replaceWith(next.querySelector(selector));
  } else old.replaceWith(next);
}
async function navigate(url, {pop = false, replace = false, search = false, back = false, restoreView = null, mode = "tab", form = null, label = ""} = {}) {
  cancelRequest();
  const version = revision;
  const controller = new AbortController();
  pending = controller;
  const oldURL = pop ? rendered : currentURL();
  const prior = pop ? null : remember();
  const state = history.state || {};
  const root = url.searchParams.get("list");
  const rootView = root ? state.rootView || (rootMatches(currentURL(), url) ? prior : previousView(contextURL(root))) : null;
  let saved = restoreView;
  if (back && !saved) saved = (state.rootView && rootMatches(url, oldURL) ? state.rootView : previousView(url));
  traversing = pop;
  beginLoading();
  try {
    const options = {signal: controller.signal};
    if (form) Object.assign(options, {method: "POST", body: form.body});
    const response = !form && window.paperTrailReadPage
      ? await window.paperTrailReadPage(url, options)
      : await fetch(form ? form.action : url, options);
    if (!response.ok) throw Error("HTTP " + response.status);
    if (form) {
      url = new URL(response.url);
      if (url.searchParams.has("marked")) saved = null;
    }
    const doc = new DOMParser().parseFromString(await response.text(), "text/html");
    if (!doc.querySelector("article") || !doc.querySelector("aside")) throw Error("Invalid page");
    if (version !== revision) return;
    await swap(mode, () => {
      if (version !== revision) return;
      observedLinks?.disconnect();
      disconnectMap?.();
      abstractResize?.disconnect();
      if (!pop) {
        const nextState = {step: (state.step || 0) + (replace ? 0 : 1), rootView, sourceTrail: sourceTrail(state, oldURL, url, back)};
        if (saved?.map) nextState.researchMap = saved.map;
        history[replace ? "replaceState" : "pushState"](nextState, "", url);
      }
      if (form && aside()?.dataset.filters) aside().dataset.filters = "";
      syncSidebar(doc.querySelector("aside"), search);
      article().replaceWith(doc.querySelector("article"));
      const links = doc.querySelectorAll("header nav a");
      document.querySelectorAll("header nav a").forEach((a, i) => {
        a.className = links[i].className;
        if (links[i].hasAttribute("aria-current")) a.setAttribute("aria-current", "page");
        else a.removeAttribute("aria-current");
      });
      const menu = doc.querySelector(".library-switcher");
      if (menu) document.querySelector(".library-switcher")?.replaceWith(menu);
      document.documentElement.dataset.theme = doc.documentElement.dataset.theme;
      document.documentElement.dataset.palette = doc.documentElement.dataset.palette;
      document.documentElement.dataset.font = doc.documentElement.dataset.font;
      document.title = doc.title;
      lastStep = history.state?.step || 0;
      canonicalSelection();
      rendered = currentURL();
      activatePanel();
      if (!search) focusDetail();
      if (saved) restore(saved);
      else {
        if (prior && url.hash === "#report-list" && article().querySelector(".report-detail--inline")) {
          article().scrollTop = prior.article;
          pageScroll().scrollTop = prior.page;
        }
        if (!revealFragment() && !search && matchMedia("(max-width:700px)").matches) article().scrollIntoView();
      }
      if (search) showSelectedRow();
      traversing = false;
      endLoading();
    });
  } catch (error) {
    if (controller.signal.aborted || version !== revision) return;
    traversing = false;
    endLoading();
    if (pop) { location.reload(); return; }
    statusBox.textContent = form ? "状态更新未确认，请刷新后查看。" : "未能加载页面，请重试。";
    if (!form) {
      const retry = document.createElement("button");
      retry.type = "button";
      retry.textContent = label ? "重新打开" + label : "重试";
      retry.addEventListener("click", () => navigate(url, {replace, search, back, restoreView, mode, label}), {once:true});
      statusBox.append(" ", retry);
    }
    statusBox.hidden = false;
  } finally {
    if (version === revision) { pending = null; traversing = false; }
  }
}
function rootMatches(url, origin) {
  const root = origin.searchParams.get("list");
  return root && cleanRoute(url) === cleanRoute(contextURL(root));
}

let lastStep = history.state?.step || 0;
document.addEventListener("click", event => {
  const link = event.target.closest?.("a[href]");
  if (!link || event.defaultPrevented) return;
  prepareLink(link);
  if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || link.target === "_blank" || link.hasAttribute("download")) return;
  const url = new URL(link.href);
  if (url.origin !== location.origin || url.pathname !== libraryPath || url.searchParams.has("export")) return;
  if (link.getAttribute("href").startsWith("#")) return;
  const here = currentURL();
  const local = (library(here) && library(url)) || (asset(here) === "journal" && asset(url) === "journal");
  if (!local) {
    if (link.hasAttribute("data-report-return")) {
      try { sessionStorage.setItem("pt-report-return", cleanRoute(url)); } catch {}
    }
    if (link.id.startsWith("report-note-")) {
      history.replaceState({...history.state, reportNoteRow:link.id}, "");
    }
    remember(); beginLoading(); return;
  }
  event.preventDefault();
  const row = link.closest("aside .result");
  if (row && library(here) && !url.searchParams.has("list") && cleanRoute(here) !== cleanRoute(url))
    url.searchParams.set("list", here.searchParams.get("list") || contextPath(here));
  const returning = link.matches("[data-return],[data-parent]");
  const crossAsset = entity(here).startsWith("p") !== entity(url).startsWith("p");
  let mode = "tab";
  if (returning) mode = "back";
  else if (link.closest("header")) mode = "tab";
  else if (crossAsset) mode = "cross";
  else if (row || entity(here) !== entity(url) || ["note", "card", "source"].some(key => here.searchParams.get(key) !== url.searchParams.get(key))) mode = "enter";
  navigate(url, {back: returning, mode, label:link.textContent.trim().slice(0,40)});
});
const copyFeedbackTimers = new WeakMap();
document.addEventListener("click", async event => {
  const button = event.target.closest?.("[data-copy-session]");
  if (!button) return;
  const identifier = button.previousElementSibling;
  const feedback = button.nextElementSibling;
  clearTimeout(copyFeedbackTimers.get(button));
  delete button.dataset.copied;
  feedback.textContent = "";
  feedback.classList.add("visually-hidden");
  try {
    await navigator.clipboard.writeText(identifier.textContent);
    button.dataset.copied = "";
    feedback.textContent = "已复制会话 ID";
    copyFeedbackTimers.set(button, setTimeout(() => {
      delete button.dataset.copied;
      feedback.textContent = "";
    }, 2000));
  } catch {
    const range = document.createRange();
    range.selectNodeContents(identifier);
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    feedback.classList.remove("visually-hidden");
    feedback.textContent = "已选中，可手动复制";
  }
});
function searchURL(form, keep) {
  const url = new URL(libraryPath, location.origin);
  url.search = new URLSearchParams(new FormData(form));
  if (keep) {
    const selected = aside().querySelector(".result[aria-current]");
    if (selected) url.searchParams.set("id", new URL(selected.href).searchParams.get("id"));
    if (article()?.dataset.asset === asset(url) && article().dataset.view) url.searchParams.set("view", article().dataset.view);
  }
  return url;
}
function scheduleSearch(event) {
  const control = event.target;
  cancelRequest();
  if (event.isComposing) return;
  const keep = ["order", "direction"].includes(control.name);
  const url = searchURL(control.form, keep);
  searchTimer = setTimeout(() => navigate(url, {search: true, replace: true}), 180);
}
document.addEventListener("input", e => { if (e.target.id === "search") scheduleSearch(e); });
document.addEventListener("compositionend", e => { if (e.target.id === "search") scheduleSearch(e); });
document.addEventListener("change", e => {
  if (!e.target.matches(".browse-filters select,.sort-direction input")) return;
  if (e.target.name === "order") {
    const wasTitle = new URL(aside().dataset.filters, location.origin).searchParams.get("order") === "title";
    if (wasTitle !== (e.target.value === "title")) e.target.form.elements.direction.value = e.target.value === "title" ? "asc" : "desc";
  }
  scheduleSearch(e);
});
document.addEventListener("submit", event => {
  const form = event.target;
  if (form.matches(".reading-progress") && event.submitter) {
    event.preventDefault();
    const body = new URLSearchParams(new FormData(form));
    body.set(event.submitter.name, event.submitter.value);
    navigate(currentURL(), {replace: true, restoreView: snapshot(), form: {action: form.action, body}});
  } else if (form.querySelector("#search") || form.matches(".filters")) {
    event.preventDefault();
    navigate(searchURL(form, false), {search: !!form.querySelector("#search")});
  }
});
function setupDirtyGuard(form) {
  const signature = () => JSON.stringify(Array.from(new FormData(form)).filter(([k]) => k !== "section" && k !== "token"));
  const initial = signature();
  const hasDraft = Boolean(form.querySelector("#zone-error"));
  const warn = e => { e.preventDefault(); e.returnValue = ""; setTimeout(endLoading, 0); };
  function update() {
    window.removeEventListener("beforeunload", warn);
    if (hasDraft || signature() !== initial) window.addEventListener("beforeunload", warn);
  }
  update();
  form.addEventListener("input", update);
  form.addEventListener("change", update);
  form.addEventListener("submit", () => { window.removeEventListener("beforeunload", warn); beginLoading(); });
}
const explicitPaper = asset(currentURL()) === "papers" && currentURL().searchParams.has("id");
history.scrollRestoration = "manual";
canonicalSelection();
rendered = currentURL();
activatePanel();
// A pre-detail bookmark may be opened from another page or pasted into this list.
function openLegacyNote() {
  const url = currentURL();
  const match = /^#entry-([0-9]+)$/.exec(url.hash);
  if (!match || url.searchParams.has("note") ||
      ![url.searchParams.get("view"), url.searchParams.get("section")].includes("notes")) return false;
  url.searchParams.set("note", match[1]);
  navigate(url, {replace: true});
  return true;
}
const preferences = document.getElementById("preferences");
if (preferences) {
  setupSettingsTabs(preferences);
  setupAppearancePreview(preferences);
  setupDirtyGuard(preferences);
  const error = document.getElementById("zone-error");
  if (error) {
    history.replaceState(history.state, "", document.getElementById("tab-reports").href);
    preferences.elements.timezone.addEventListener("input", () => {
      error.remove();
      preferences.elements.timezone.removeAttribute("aria-invalid");
      preferences.elements.timezone.setAttribute("aria-describedby", "zone-hint");
    }, {once:true});
  }
}
if (!openLegacyNote() && !openLegacySession()) {
  const navigationType = performance.getEntriesByType("navigation")[0]?.type;
  const focus = navigationType !== "reload";
  let saved = history.state?.viewState;
  try {
    if (sessionStorage.getItem("pt-report-return") === cleanRoute(currentURL())) saved ||= previousView(currentURL());
    sessionStorage.removeItem("pt-report-return");
  } catch {}
  const returnedToNote = (navigationType === "back_forward" && restoreReportNote()) ||
    revealReportNote(location.hash.slice(1), {focus});
  if (!returnedToNote && saved) restore(saved, {focus});
  else if (!returnedToNote && !revealFragment({focus})) {
    showSelectedRow();
    if (explicitPaper && matchMedia("(max-width:700px)").matches) {
      article().scrollIntoView({block:"start"});
      if (focus) focusDetail();
    }
  }
}
function showSelectedRow() {
  const selected = aside()?.querySelector(".result[aria-current]");
  if (selected) {
    const list = selected.parentElement;
    const bounds = list.getBoundingClientRect(), row = selected.getBoundingClientRect();
    if (row.top < bounds.top) list.scrollTop += row.top - bounds.top;
    else if (row.bottom > bounds.bottom) list.scrollTop += row.bottom - bounds.bottom;
  }
}
// Browsers may traverse history without a link click (Back, Forward or reload).
// Throttle scroll snapshots, and never write the outgoing DOM into an incoming entry.
let snapshotFrame;
function queueSnapshot() {
  if (snapshotFrame || traversing) return;
  const href = location.href;
  snapshotFrame = setTimeout(() => {
    snapshotFrame = 0;
    if (location.href === href && !traversing) remember();
  }, 400);
}
document.addEventListener("scroll", queueSnapshot, true);
document.addEventListener("toggle", queueSnapshot, true);
document.addEventListener("pointerdown", e => { if (e.target.closest?.("article a")) remember(); }, true);
window.addEventListener("pagehide", () => remember());
window.addEventListener("pageshow", event => {
  endLoading();
  if (event.persisted || ["back_forward", "reload"].includes(performance.getEntriesByType("navigation")[0]?.type)) {
    const active = document.activeElement;
    if (active?.matches("a[href],button,[tabindex='-1']")) suppressNavigationOutline(active);
  }
  if (event.persisted) restoreReportNote();
});
window.addEventListener("hashchange", () => { if (!openLegacyNote()) revealFragment(); });
window.addEventListener("popstate", e => {
  const url = currentURL();
  if (preferences) return;
  if (rendered.search === url.search && rendered.pathname === url.pathname && rendered.hash !== url.hash) {
    rendered = url; revealFragment(); return;
  }
  const step = e.state?.step || 0;
  const saved = e.state?.viewState || previousView(url);
  navigate(url, {pop: true, restoreView: saved, mode: step <= lastStep ? "back" : "enter"});
  lastStep = step;
});
