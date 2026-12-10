// The picker is shared by note bodies and comparison evidence.
(() => {
  const imageTypes = ["image/png", "image/jpeg", "image/webp"];
  const shortcut = /Mac|iPhone|iPad/.test(navigator.platform) ? "⌘+V" : "Ctrl+V";
  let contextMenuId = 0;

  function element(tag, text) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function labelled(text, input) {
    const label = element("label", text);
    input.setAttribute("aria-label", text);
    label.append(input);
    return label;
  }

  function button(label, action) {
    const node = element("button", label);
    node.type = "button";
    node.addEventListener("click", action);
    return node;
  }

  function encode(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result.split(",")[1]);
      reader.onerror = () => reject(Error("读取图片失败"));
      reader.readAsDataURL(file);
    });
  }

  function imageFromPaste(event) {
    return [...(event.clipboardData?.files ?? [])].find(file => file.type.startsWith("image/"))
      ?? [...(event.clipboardData?.items ?? [])]
        .find(item => item.kind === "file" && item.type.startsWith("image/"))?.getAsFile();
  }

  function picture(figure) {
    const link = element("a");
    link.href = window.paperTrailPath("/images/" + figure.id);
    link.target = "_blank";
    link.rel = "noopener";
    const thumbnail = element("img");
    thumbnail.src = link.href;
    thumbnail.alt = "";
    link.append(thumbnail);
    if (figure.caption) link.append(element("span", figure.caption));
    link.setAttribute("aria-label", "查看原图 · " + (figure.caption || figure.source || "插图"));
    if (figure.source) link.append(element("small", figure.source));
    return link;
  }

  function acceptDrops(node, receive) {
    node.addEventListener("dragover", event => {
      if (!event.dataTransfer.types.includes("Files")) return;
      event.preventDefault();
      event.dataTransfer.dropEffect = "copy";
      node.classList.add("figure-drop-active");
    });
    node.addEventListener("dragleave", event => {
      if (!node.contains(event.relatedTarget)) node.classList.remove("figure-drop-active");
    });
    node.addEventListener("drop", event => {
      node.classList.remove("figure-drop-active");
      const file = event.dataTransfer.files[0];
      if (!file) return;
      event.preventDefault();
      receive(file);
    });
  }

  function contextMenu(editor, triggers, actions) {
    const menu = element("div");
    menu.id = "figure-menu-" + (++contextMenuId);
    menu.className = "figure-context-menu";
    menu.setAttribute("role", "menu");
    menu.setAttribute("aria-label", "插图选项");
    menu.setAttribute("popover", "manual");
    let opener;
    const items = actions.map(([label, action]) => {
      const item = button(label, () => {
        menu.hidePopover();
        action(opener);
      });
      item.setAttribute("role", "menuitem");
      item.tabIndex = -1;
      menu.append(item);
      return item;
    });
    editor.append(menu);
    function open(event, fromKeyboard) {
      if (!fromKeyboard && event.shiftKey) return;
      event.preventDefault();
      opener = event.currentTarget;
      menu.showPopover();
      const rect = opener.getBoundingClientRect();
      const x = fromKeyboard ? rect.left : event.clientX;
      const y = fromKeyboard ? rect.top + 18 : event.clientY;
      menu.style.left = Math.max(0, Math.min(x, innerWidth - menu.offsetWidth)) + "px";
      menu.style.top = Math.max(0, Math.min(y, innerHeight - menu.offsetHeight)) + "px";
      items[0].focus();
    }
    for (const node of triggers) {
      node.setAttribute("aria-haspopup", "menu");
      node.setAttribute("aria-controls", menu.id);
      node.addEventListener("contextmenu", event => open(event, false));
      node.addEventListener("keydown", event => {
        if (event.key === "ContextMenu" || (event.shiftKey && event.key === "F10")) open(event, true);
      });
    }
    editor.addEventListener("pointerdown", event => {
      if (menu.matches(":popover-open") && !menu.contains(event.target)) menu.hidePopover();
    });
    menu.addEventListener("keydown", event => {
      const index = items.indexOf(document.activeElement);
      const step = {ArrowDown:1, ArrowUp:-1}[event.key];
      if (step) {
        event.preventDefault();
        items[(index + step + items.length) % items.length].focus();
      } else if (event.key === "Escape" || event.key === "Tab") {
        event.preventDefault();
        menu.hidePopover();
        opener.focus({preventScroll:true});
      }
    });
  }

  function imageDialog(editor, model, catalogue, getPosition, apply) {
    const dialog = element("dialog");
    dialog.className = "figure-dialog";
    const title = element("h2", "插入图片");
    title.id = "insert-figure-title";
    dialog.setAttribute("aria-labelledby", title.id);
    const fields = element("div");
    fields.className = "figure-dialog-fields";
    const switches = element("div");
    switches.className = "figure-dialog-switch";
    const localTab = button("本地图片", () => pickMode("local"));
    const libraryTab = button("本库图片", () => pickMode("library"));
    switches.append(localTab, libraryTab);

    const local = element("div");
    local.className = "figure-dialog-local";
    const upload = element("input");
    upload.type = "file";
    upload.accept = imageTypes.join(",");
    const paste = button("粘贴剪贴板图片", readClipboard);
    const dropZone = element("div");
    dropZone.className = "figure-drop-zone";
    dropZone.append(element("span", "拖放图片到这里"), labelled("选择本地图片", upload), paste);
    const filePreview = element("div");
    filePreview.className = "figure-file-preview";
    const canvas = element("canvas");
    canvas.setAttribute("aria-hidden", "true");
    const fileName = element("span");
    filePreview.append(canvas, fileName);
    const caption = element("input");
    const source = element("input");
    for (const input of [caption, source]) input.maxLength = 1000;
    source.placeholder = "例如 图 2，第 4 页";
    const metadata = element("div");
    metadata.className = "figure-metadata";
    metadata.append(labelled("图注", caption), labelled("来源", source));
    local.append(dropZone, filePreview, metadata);

    const library = element("div");
    library.className = "figure-dialog-library";
    const existing = element("select");
    const preview = element("div");
    preview.className = "figure-preview";
    const empty = element("p", "本库暂无图片，可以从本地添加。");
    empty.className = "muted";
    const existingLabel = labelled("选择本库图片", existing);
    library.append(existingLabel, preview, empty);
    fields.append(switches, local, library);
    const target = getPosition?.();
    if (target) fields.append(labelled("插图位置", target));
    const footer = element("div");
    footer.className = "figure-dialog-footer";
    const status = element("p");
    status.setAttribute("role", "status");
    const actions = element("div");
    actions.className = "edit-actions";
    const cancel = button("取消", () => dialog.close());
    const insert = button(target ? "引用图片" : "插入图片", submit);
    insert.dataset.primary = "";
    actions.append(cancel, insert);
    footer.append(status, actions);
    dialog.append(title, fields, footer);
    editor.append(dialog);

    let selectedFile, opener;
    let mode, busy = false, decoding = false, generation = 0;
    function refreshControls() {
      local.hidden = mode !== "local";
      library.hidden = mode !== "library";
      localTab.setAttribute("aria-pressed", String(mode === "local"));
      libraryTab.setAttribute("aria-pressed", String(mode === "library"));
      filePreview.hidden = metadata.hidden = !selectedFile;
      existingLabel.hidden = !catalogue.size;
      empty.hidden = Boolean(catalogue.size);
      preview.replaceChildren();
      const figure = catalogue.get(existing.value);
      if (figure) preview.append(picture(figure));
      for (const control of [upload, existing, localTab, libraryTab, paste, cancel, caption, source, target].filter(Boolean)) {
        control.disabled = busy;
      }
      const hasImage = mode === "local" ? selectedFile : figure;
      insert.disabled = busy || decoding || !hasImage || (target && !target.value);
    }
    function pickMode(value) {
      mode = value;
      status.textContent = "";
      refreshControls();
    }

    async function selectFile(file) {
      if (busy || !file) return;
      const revision = ++generation;
      decoding = false;
      selectedFile = null;
      pickMode("local");
      if (!file.size || file.size > 8 * 1024 * 1024) {
        status.textContent = "请选择 8 MiB 以内的图片。";
        return;
      }
      decoding = true;
      status.textContent = "正在读取图片…";
      refreshControls();
      try {
        const pixels = await createImageBitmap(file);
        try {
          if (revision !== generation || !dialog.open) return;
          if (pixels.width * pixels.height > 50_000_000) throw Error("图片尺寸过大，请缩小后重试。");
          const scale = Math.min(1, 420 / pixels.width, 150 / pixels.height);
          canvas.width = Math.max(1, Math.round(pixels.width * scale));
          canvas.height = Math.max(1, Math.round(pixels.height * scale));
          canvas.getContext("2d").drawImage(pixels, 0, 0, canvas.width, canvas.height);
          selectedFile = file;
          fileName.textContent = file.name;
          caption.value = source.value = "";
          status.textContent = "";
        } finally {
          pixels.close();
        }
      } catch (error) {
        if (revision === generation) {
          status.textContent = error instanceof DOMException ? "无法读取图片，请选择 PNG、JPEG 或 WebP。" : error.message;
        }
      } finally {
        if (revision === generation) {
          decoding = false;
          refreshControls();
        }
      }
    }

    async function readClipboard() {
      if (busy) return;
      const revision = ++generation;
      decoding = true;
      pickMode("local");
      try {
        const items = await navigator.clipboard.read();
        const item = items.find(entry => entry.types.some(type => imageTypes.includes(type)));
        if (!item) throw Error();
        const type = item.types.find(value => imageTypes.includes(value));
        const blob = await item.getType(type);
        if (revision !== generation || !dialog.open) return;
        const extension = type === "image/jpeg" ? "jpg" : type.split("/")[1];
        await selectFile(new File([blob], "剪贴板图片." + extension, {type}));
      } catch {
        if (revision === generation) status.textContent = "未能读取图片。请先复制图片，然后在这里按 " + shortcut + "。";
      } finally {
        if (revision === generation) {
          decoding = false;
          refreshControls();
        }
      }
    }

    async function submit() {
      if (insert.disabled) return;
      const file = mode === "local" ? selectedFile : null;
      busy = true;
      refreshControls();
      status.textContent = file ? "正在上传图片…" : "";
      try {
        let figure = catalogue.get(existing.value);
        if (file) {
          const response = await fetch(window.paperTrailPath("/images"), {
            method:"POST",
            headers:{"Content-Type":"application/json","X-PaperTrail-Token":model.token},
            body:JSON.stringify({encoded:await encode(file),filename:file.name,caption:caption.value,source:source.value})
          });
          if (!response.ok) throw Error(response.status===400 ? await response.text() : "上传失败，请重试。");
          figure = await response.json();
          catalogue.set(figure.id, figure);
        }
        apply(figure.id, target?.value);
        dialog.close();
      } catch (error) {
        status.textContent = error.message;
      } finally {
        busy = false;
        refreshControls();
      }
    }

    upload.addEventListener("change", () => selectFile(upload.files[0]));
    existing.addEventListener("change",refreshControls);
    target?.addEventListener("change",refreshControls);
    acceptDrops(fields,selectFile);
    dialog.addEventListener("paste", event => {
      const file = imageFromPaste(event);
      if (!file) return;
      event.preventDefault();
      event.stopPropagation();
      selectFile(file);
    });
    dialog.addEventListener("cancel", event => {
      if (busy) event.preventDefault();
    });
    dialog.addEventListener("close", () => {
      if (dialog.open) return;
      generation++;
      decoding = false;
      opener?.focus({preventScroll:true});
    });

    return function open(value, {from, file, clipboard} = {}) {
      if (dialog.open) return;
      generation++;
      decoding = false;
      opener = from;
      selectedFile = null;
      upload.value = "";
      if (target) target.value = "";
      existing.replaceChildren(new Option("选择一张图片", ""));
      for (const figure of catalogue.values()) {
        existing.add(new Option(figure.caption || figure.filename, figure.id));
      }
      pickMode(value);
      dialog.showModal();
      if (file) selectFile(file);
      else if (clipboard) readClipboard();
      else if (value === "library" && catalogue.size) existing.focus();
      else if (value === "local") upload.focus();
    };
  }

  window.setupImageEditor = (fields, kind, model) => {
    if (!["note", "card"].includes(kind)) return null;
    const editor = fields.closest("dialog");
    const body = fields.querySelector('[name="body"]');
    const pane = element("section");
    pane.className = "figure-picker";
    pane.setAttribute("aria-label", body ? "正文图片" : "维度与证据图片");
    const current = element("div");
    current.className = "figure-editor-list";
    const notice = element("p");
    notice.className = "figure-notice";
    notice.setAttribute("role", "status");
    let placements = model.values.figures ?? [];
    const targets = model.figure_targets ?? [];
    const catalogue = new Map(model.image_catalogue.map(figure => [figure.id, figure]));
    let positionInBody = 0;

    function position(placeholder = "选择插图位置") {
      const select = element("select");
      select.add(new Option(placeholder, ""));
      for (const target of targets) select.add(new Option(target.label, target.key));
      return select;
    }

    const openPicker = imageDialog(editor, model, catalogue, body ? null : position, (id, target) => {
      const marker = "[[figure:" + id + "]]";
      if (body) {
        const before = body.value.slice(0,positionInBody);
        const after = body.value.slice(positionInBody);
        const prefix = before && !before.endsWith("\n") ? "\n\n" : "";
        const suffix = after && !after.startsWith("\n") ? "\n\n" : "\n";
        body.setRangeText(prefix + marker + suffix,positionInBody,positionInBody,"end");
        body.dispatchEvent(new Event("input",{bubbles:true}));
      } else if (!placements.some(item => item.target === target && item.id === id)) {
        placements.push({target,id});
        renderList();
      }
      notice.textContent = "图片已添加，点击「保存」更新详情。";
    });
    function open(mode, from, options = {}) {
      if (body) positionInBody = body.selectionEnd;
      openPicker(mode, {from, ...options});
    }

    const tools = element("div");
    tools.className = "figure-picker-tools";
    const launch = button(body ? "插入图片" : "引用图片", () => open("local", launch));
    launch.setAttribute("aria-haspopup", "dialog");
    const hint = element("small", body
      ? "将图片拖到这里，或在正文按 " + shortcut + " 粘贴截图。"
      : "上传图片或复用本库图片，再选择维度或证据。");
    hint.id = "figure-editor-hint";
    if (body) body.setAttribute("aria-describedby", hint.id);
    tools.append(launch, hint);
    pane.append(tools, current, notice);
    if (body) body.closest("label").before(pane);
    else fields.append(pane);

    let renderedNotes;
    function renderList() {
      const ids = body ? [...new Set([...body.value.matchAll(/\[\[figure:([a-f0-9]{32})\]\]/g)].map(match => match[1]))] : [];
      if (body) {
        const key = ids.join(",");
        if (key === renderedNotes) return;
        renderedNotes = key;
      }
      const rows = body ? ids.map(id => ({id})) : placements;
      const nodes = [];
      for (const placement of rows) {
        const figure = catalogue.get(placement.id);
        if (!figure) continue;
        const row = element("div");
        row.className = "figure-editor-row";
        row.append(picture(figure));
        if (!body) {
          const select = position("待重新定位");
          select.setAttribute("aria-label", "移动插图 · " + (figure.caption || figure.filename));
          const hasTarget = () => targets.some(item => item.key === placement.target);
          select.value = hasTarget() ? placement.target : "";
          select.addEventListener("change", () => {
            if (select.value) placement.target = select.value;
            else select.value = hasTarget() ? placement.target : "";
          });
          row.append(select);
        }
        row.append(button("移除", () => {
          if (body) {
            body.value = body.value.replaceAll("[[figure:" + placement.id + "]]", "");
            body.dispatchEvent(new Event("input", {bubbles:true}));
          } else {
            placements = placements.filter(item => item !== placement);
            renderList();
          }
          launch.focus({preventScroll:true});
        }));
        nodes.push(row);
      }
      current.replaceChildren(...nodes);
      current.hidden = !nodes.length;
    }

    contextMenu(editor, [body, tools].filter(Boolean), [
      ["选择本地图片", from => open("local", from)],
      ["复用本库图片", from => open("library", from)],
      ["粘贴图片", from => open("local", from, {clipboard:true})],
    ]);
    acceptDrops(tools, file => open("local", launch, {file}));
    if (body) {
      body.addEventListener("paste", event => {
        const file = imageFromPaste(event);
        if (!file) return;
        event.preventDefault();
        open("local", body, {file});
      });
      acceptDrops(body, file => open("local", body, {file}));
      body.addEventListener("input",renderList);
    }
    renderList();
    return () => placements;
  };
})();
