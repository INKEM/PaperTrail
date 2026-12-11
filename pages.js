(() => {
  const base = new URL("./", document.currentScript.src);
  const config = JSON.parse(document.getElementById("demo-config").textContent);
  const initial = JSON.parse(document.getElementById("initial-view").textContent);
  const pending = new Map();
  let worker, sequence = 0;
  document.documentElement.dataset.libraryPath = base.pathname;
  const entryURL = new URL(location.href);
  if (entryURL.pathname.endsWith("/index.html")) entryURL.pathname = base.pathname;
  const oldNote = /^#note-(\d+)$/.exec(entryURL.hash);
  if (oldNote && !entryURL.search) {
    entryURL.search = "?tab=papers&id=2&view=notes&note=" + oldNote[1];
    entryURL.hash = "#entry-" + oldNote[1];
  }
  if (entryURL.href !== location.href) history.replaceState(history.state, "", entryURL);

  function stopWorker(message) {
    for (const {reject} of pending.values()) reject(Error(message));
    pending.clear();
    worker?.terminate();
    worker = null;
  }

  function queryWorker(query) {
    if (!worker) {
      worker = new Worker(new URL("pages_worker.js", base));
      worker.onmessage = ({data}) => {
        if (data.startupFailed) {
          stopWorker(data.error);
          return;
        }
        const task = pending.get(data.id);
        if (!task) return;
        pending.delete(data.id);
        if (data.error) {
          task.reject(Error(data.error));
        } else {
          task.resolve(data.html);
        }
      };
      worker.onerror = event => stopWorker(event.message);
    }
    return new Promise((resolve, reject) => {
      const id = ++sequence;
      pending.set(id, {resolve, reject});
      worker.postMessage({id, query});
    });
  }

  async function getView(url, signal) {
    const params = new URLSearchParams(url.search);
    params.sort();
    const key = params.toString();
    if (!key) return initial;
    const snapshot = config.views[key];
    if (snapshot) {
      const response = await fetch(new URL(snapshot, base), {signal});
      if (response.ok) return response.json();
    }
    return queryWorker(key);
  }

  function prepare(html) {
    const doc = new DOMParser().parseFromString(html, "text/html");
    doc.querySelectorAll("script, [data-edit], .followup-controls").forEach(node => node.remove());
    for (const form of doc.querySelectorAll('form[method="post" i]')) {
      if (form.classList.contains("reading-progress")) {
        const state = doc.createElement("p");
        state.className = "paper-byline";
        state.textContent = "阅读状态 · " + form.querySelector('[aria-pressed="true"]').textContent;
        form.replaceWith(state);
      } else if (form.id === "preferences") {
        for (const control of form.querySelectorAll("input,select,textarea")) control.disabled = true;
        form.querySelectorAll('button, input[type="hidden"]').forEach(node => node.remove());
        form.replaceWith(...form.childNodes);
      } else {
        form.remove();
      }
    }

    const brand = doc.querySelector(".brand-area");
    if (brand) {
      const label = doc.createElement("a");
      label.href = config.credits;
      label.className = "demo-library";
      label.textContent = "公开演示库 · 只读";
      brand.append(label);
    }
    for (const attr of ["href", "src", "action", "data-filters"]) {
      for (const node of doc.querySelectorAll("[" + attr + "]")) {
        const value = node.getAttribute(attr);
        if (!value.startsWith("/") || value.startsWith("//")) continue;
        let path = value.slice(1);
        if (path === "?export=database" || path === "?export=backup") {
          path = path.endsWith("database") ? "library.sqlite3" : "library-backup.zip";
          node.setAttribute("download", "");
        }
        node.setAttribute(attr, new URL(config.assets[path] || path, base).href);
      }
    }
    return doc;
  }

  window.paperTrailReadPage = async (url, options) => {
    const doc = prepare(await getView(url, options.signal));
    return new Response(doc.documentElement.outerHTML, {headers: {"Content-Type": "text/html"}});
  };

  function appendScript(name) {
    return new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = new URL("assets/" + name, base);
      script.onload = resolve;
      script.onerror = () => reject(Error(name));
      document.head.append(script);
    });
  }

  async function start() {
    const url = new URL(location.href);
    const doc = prepare(await getView(url));
    for (const key of ["font", "theme", "palette"]) {
      if (doc.documentElement.dataset[key]) document.documentElement.dataset[key] = doc.documentElement.dataset[key];
    }
    document.title = (doc.title || "PaperTrail") + " · 只读演示";
    document.body.replaceChildren(...doc.body.childNodes);
    if (url.searchParams.get("export") === "report") return;
    await Promise.all(["research-map.js", "katex-0.19.1.min.js"].map(appendScript));
    await appendScript("reading-math.js");
    await appendScript("navigation.js");
  }

  document.addEventListener("click", async event => {
    const link = event.target.closest("a[href]");
    if (!link || event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    const url = new URL(link.href);
    if (url.origin !== base.origin || url.pathname !== base.pathname || url.searchParams.get("export") !== "report") return;
    event.preventDefault();
    const doc = prepare(await getView(url));
    doc.title = "PaperTrail 阅读报告";
    const blob = new Blob(["<!doctype html>" + doc.documentElement.outerHTML], {type:"text/html;charset=utf-8"});
    const download = document.createElement("a");
    download.download = "papertrail-report.html";
    download.href = URL.createObjectURL(blob);
    download.click();
    setTimeout(() => URL.revokeObjectURL(download.href), 30000);
  });

  start().catch(error => {
    console.error(error);
    document.body.textContent = "演示加载失败。";
    const retry = document.createElement("button");
    retry.textContent = "重新加载";
    retry.onclick = () => location.reload();
    document.body.append(retry);
  });
})();
