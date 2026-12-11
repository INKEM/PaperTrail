// Editors are loaded on demand so shared and long notes have a single live form.
(() => {
  const labels = {
    title: "标题", body: "正文", category: "分类", locator: "原文位置",
    overview: "综合判断", decision: "课题决定", pending: "待核实",
    topic: "课题", relation: "关系类型", reason: "关联理由", summary: "课题简述",
    question: "问题", scope: "范围", understanding: "当前理解", tags: "标签",
    name: "库名", markdown: "记录偏好（Markdown）"
  };
  const labelOverrides = {
    branch: {pending: "待解问题"},
    report: {body: "正文（Markdown）"}
  };
  const options = {
    category: {method:"方法",conclusion:"结论",limitation:"局限",insight:"启发"},
    relation: {adopt:"采用",compare:"比较",reference:"参考",reject:"放弃"}
  };
  const short = new Set(["title","locator","topic","tags","name"]);
  const wide = new Set(["note", "card", "topic", "branch", "library-rules", "report"]);
  const fieldOrder = {
    note: ["title", "category", "locator", "body", "tags"],
    card: ["overview", "decision", "pending", "tags"],
    branch: ["question", "understanding", "scope", "pending"]
  };
  const pairedFields = {
    note: ["category", "locator"],
    link: ["topic", "relation"],
    card: ["decision", "pending"],
    branch: ["scope", "pending"]
  };
  const writingFields = new Set(["body", "overview", "summary", "understanding", "markdown"]);
  function element(tag, text) {
    const el = document.createElement(tag);
    if (text !== undefined) el.textContent = text;
    return el;
  }
  function field(form, key, value, model, kind) {
    const label = element("label", labelOverrides[kind]?.[key] ?? labels[key]);
    if (pairedFields[kind]?.includes(key)) label.classList.add("edit-paired");
    const input = element(options[key] ? "select" : short.has(key) ? "input" : "textarea");
    if (options[key]) {
      for (const [code, name] of Object.entries(options[key])) input.add(new Option(name, code));
    }
    input.name = key;
    input.value = key === "tags" ? value.join("，") : value;
    input.required = ["title","body","overview","topic","reason","summary","question","name"].includes(key);
    if (kind === "report" && key === "body") {
      input.required = false;
      input.maxLength = 60000;
    }
    if (key === "name") input.maxLength = 80;
    if (key === "markdown") input.maxLength = 12000;
    if (writingFields.has(key)) input.classList.add("edit-writing");
    label.append(input);
    form.append(label);
    if (key === "topic" && model.topics.length) {
      const list = element("datalist");
      list.id = "edit-topic-options";
      for (const name of model.topics) list.append(new Option(name, name));
      input.setAttribute("list",list.id);
      label.append(list);
    }
  }
  function fitTextareas(fields) {
    if (CSS.supports("field-sizing", "content")) return;
    function fit(input) {
      input.style.blockSize = "auto";
      const borders = input.offsetHeight - input.clientHeight;
      input.style.blockSize = (input.scrollHeight + borders) + "px";
    }
    const textareas = [...fields.querySelectorAll("textarea")];
    if (!textareas.length) return;
    let previousWidth = 0;
    const observer = new ResizeObserver(([entry]) => {
      if (entry.contentRect.width === previousWidth) return;
      previousWidth = entry.contentRect.width;
      textareas.forEach(fit);
    });
    fields.addEventListener("input", event => {
      if (event.target.matches("textarea")) fit(event.target);
    });
    observer.observe(fields);
    return () => observer.disconnect();
  }
  document.addEventListener("click", async event => {
    const button = event.target.closest("[data-edit]");
    if (!button || document.querySelector(".content-editor")) return;
    const {edit:kind, object:id} = button.dataset;
    const dialog = element("dialog");
    dialog.className = "content-editor";
    if (wide.has(kind)) dialog.classList.add("content-editor--wide");
    dialog.setAttribute("aria-labelledby","edit-title");
    const heading = element("div");
    heading.className = "edit-heading";
    const title = element("h2",button.getAttribute("aria-label"));
    title.id = "edit-title";
    title.tabIndex = -1;
    title.autofocus = true;
    heading.append(title);
    const form = element("form");
    const fields = element("div");
    fields.className = "edit-fields";
    const footer = element("div");
    footer.className = "edit-footer";
    const status = element("p");
    status.setAttribute("role","status");
    status.textContent = "正在加载…";
    const actions = element("div");
    actions.className = "edit-actions";
    const cancel = element("button","取消");
    cancel.type = "button";
    cancel.onclick = () => dialog.close();
    const save = element("button","保存");
    save.type = "submit";
    save.disabled = true;
    actions.append(cancel,save);
    footer.append(status,actions);
    form.append(fields,footer);
    dialog.append(heading,form);
    document.body.append(dialog);
    const viewport = window.visualViewport;
    function fitViewport() {
      if (!viewport) return;
      dialog.style.setProperty("--editor-viewport-height", viewport.height + "px");
      dialog.style.setProperty("--editor-viewport-top", viewport.offsetTop + "px");
    }
    viewport?.addEventListener("resize",fitViewport);
    viewport?.addEventListener("scroll",fitViewport);
    fitViewport();
    let disconnectFields;
    dialog.addEventListener("close", () => {
      viewport?.removeEventListener("resize",fitViewport);
      viewport?.removeEventListener("scroll",fitViewport);
      disconnectFields?.();
      dialog.remove();
      button.focus({preventScroll:true});
    },{once:true});
    dialog.showModal();
    let model, collectImages;
    try {
      const response = await fetch(window.paperTrailPath("/editor?") + new URLSearchParams({kind,id}),{cache:"no-store"});
      if (!response.ok) throw Error();
      model = await response.json();
      if (!dialog.open) return;
      for (const key of fieldOrder[kind] ?? Object.keys(model.values)) {
        field(fields, key, model.values[key], model, kind);
      }
      const tagsInput = form.elements.namedItem("tags");
      if (tagsInput) {
        const hint = element("small", "多个标签用逗号分隔");
        hint.id = "edit-tags-hint";
        heading.append(hint);
        tagsInput.setAttribute("aria-describedby", hint.id);
      }
      collectImages = window.setupImageEditor?.(fields, kind, model);
      disconnectFields = fitTextareas(fields);
      status.textContent = "";
      save.disabled = false;
      if (!matchMedia("(max-width: 700px)").matches && document.activeElement === title) {
        fields.querySelector("input,select,textarea")?.focus({preventScroll:true});
      }
    } catch {
      status.textContent = "加载失败，请关闭后重试。";
      return;
    }
    form.addEventListener("submit", async e => {
      e.preventDefault();
      if (save.disabled) return;
      save.disabled = true;
      status.textContent = "";
      const data = Object.fromEntries(new FormData(form));
      if (kind === "card" && collectImages) data.figures = collectImages();
      if ("tags" in data) data.tags = data.tags.split(/[,，]/u).map(v=>v.trim()).filter(Boolean);
      try {
        const body = new URLSearchParams({kind,id,version:model.version,token:model.token,data:JSON.stringify(data)});
        const response = await fetch(window.paperTrailPath("/editor"),{method:"POST",body});
        if (!response.ok) throw Error(response.status === 400 || response.status === 409 ? await response.text() : "保存失败，请重试。");
        location.reload();
      } catch (error) {
        status.textContent = error.message || "保存失败，请重试。";
        save.disabled = false;
      }
    });
  });
})();
