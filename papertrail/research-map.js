function setupResearchMap(openRelation) {
  if (!document.getElementById("map-data")) return;
  const data = JSON.parse(document.querySelector("#map-data").content.textContent);
  const svg = document.querySelector("#map-canvas");
  const pane = document.querySelector("#map-inspector");
  const info = document.querySelector("#map-info");
  const kind = document.querySelector("#map-kind");
  const linkIcon = document.querySelector("#map-link-icon");
  const measure = document.createElement("canvas").getContext("2d");
  const ns = "http://www.w3.org/2000/svg";
  const nodes = new Map(data.nodes.map(n => [n.id, n]));
  const edges = new Map(data.edges.map(e => [e.id, e]));
  const neighbors = new Map(data.nodes.map(n => [n.id, []]));
  for (const e of data.edges) {
    neighbors.get(e.a).push(e);
    neighbors.get(e.b).push(e);
  }
  const scope = data.scope;
  const saved = history.state?.researchMap;
  const previous = saved?.scope === scope ? saved : null;
  let selected = data.selected;
  const work = pane.closest(".map-work");
  const picker = work.querySelector(".map-mobile-tools select");
  const narrow = () => getComputedStyle(picker.parentElement).display !== "none";
  const backToMap = () => {
    work.classList.remove("inspecting");
    picker.value = "";
    const item = visuals.get(selected);
    if (item) {
      const box = svg.getBoundingClientRect();
      const bounds = item.getBoundingClientRect();
      if (bounds.left < box.left || bounds.right > box.right ||
          bounds.top < box.top || bounds.bottom > box.bottom) {
        camera.x += (box.left + box.right - bounds.left - bounds.right) / 2;
        camera.y += (box.top + box.bottom - bounds.top - bounds.bottom) / 2;
        fitted = false;
        applyCamera();
      }
    }
    saveView();
    focusNavigationTarget(picker);
  };
  const tabs = Array.from(pane.querySelectorAll('[role="tab"]'));
  let activeTab = tabs.find(tab => tab.getAttribute("aria-selected") === "true").getAttribute("aria-controls");
  function showTab(id) {
    activeTab = id;
    for (const tab of tabs) {
      const panelId = tab.getAttribute("aria-controls");
      const active = id === panelId;
      tab.setAttribute("aria-selected", String(active));
      tab.tabIndex = active ? 0 : -1;
      document.getElementById(panelId).hidden = !active;
    }
  }
  for (const [index, tab] of tabs.entries()) {
    tab.addEventListener("click", () => {
      showTab(tab.getAttribute("aria-controls"));
      saveView();
    });
    tab.addEventListener("keydown", event => {
      const next = {ArrowRight: 1-index, ArrowLeft: 1-index, Home: 0, End: 1}[event.key];
      if (next === undefined) return;
      event.preventDefault();
      tabs[next].click();
      tabs[next].focus();
    });
  }
  let camera = previous?.camera || null;
  let fitted = previous?.fitted ?? true;
  const positions = new Map();
  const visuals = new Map();
  let world;
  let compact;
  let nodeWidth, nodeHeight, stride, leftX, rightX;
  function sizeLayout() {
    compact = svg.clientWidth <= 720;
    nodeWidth = compact ? 176 : 294;
    nodeHeight = compact ? 84 : 80;
    stride = compact ? 106 : 115;
    leftX = compact ? 7 : 30;
    rightX = compact ? 242 : 426;
    svg.classList.toggle("compact", compact);
    const style = getComputedStyle(svg);
    measure.font = "600 " + style.getPropertyValue("--node-title-size").trim() + " " + style.fontFamily;
  }
  sizeLayout();

  function element(tag, attrs = {}, parent = null, text = "") {
    const el = document.createElementNS(ns, tag);
    for (const [name, value] of Object.entries(attrs)) el.setAttribute(name, value);
    if (text) el.textContent = text;
    parent?.append(el);
    return el;
  }
  function html(tag, text, parent) {
    const el = document.createElement(tag);
    el.textContent = text;
    parent.append(el);
    return el;
  }
  function link(text, url, parent) {
    const a = html("a", text, parent);
    a.href = url.startsWith("/?") ? window.paperTrailPath(url) : url;
    a.append(linkIcon.content.cloneNode(true));
    return a;
  }
  function action(text, fn, parent) {
    const button = html("button", text, parent);
    button.onclick = fn;
    return button;
  }
  function buttonGroup(parent, label, fn, attrs) {
    const g = element("g", {role:"button", tabindex:0, "aria-label":label, ...attrs}, parent);
    element("title", {}, g, label);
    g.addEventListener("click", ev => { ev.stopPropagation(); fn(); });
    g.addEventListener("keydown", ev => {
      if (ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault(); ev.stopPropagation(); fn();
        info.focus({preventScroll:true});
      }
    });
    return g;
  }
  function saveView() {
    const url = new URL(location.href);
    url.searchParams.set("tab", "topics");
    url.searchParams.set("id", scope);
    for (const key of ["scope","view","source","branch"]) url.searchParams.delete(key);
    if (selected) url.searchParams.set("selected", selected);
    else url.searchParams.delete("selected");
    const details = activeTab === "map-details";
    if (narrow() && work.classList.contains("inspecting") && !details) url.searchParams.set("inspector", "summary");
    else if (narrow() && !work.classList.contains("inspecting") && selected) url.searchParams.set("inspector", "map");
    else if (details === Boolean(selected)) url.searchParams.delete("inspector");
    else url.searchParams.set("inspector", details ? "details" : "summary");
    url.hash = "";
    history.replaceState({...history.state, researchMap:{scope,selected,camera,fitted}}, "", url);
  }
  function applyCamera() {
    svg.querySelector(".map-world").setAttribute("transform",
      'translate('+camera.x+' '+camera.y+') scale('+camera.k+')');
  }
  function fit() {
    const {width,height} = svg.getBoundingClientRect();
    const k = Math.max(.001, Math.min((width-26)/world.w, (height-64)/world.h, 1.45));
    camera = {k, x:(width-world.w*k)/2, y:(height-44-world.h*k)/2};
    fitted = true;
    applyCamera();
  }
  function zoom(factor, x = svg.clientWidth/2, y = svg.clientHeight/2) {
    const k = Math.min(5, Math.max(Math.min(.08, camera.k), camera.k*factor));
    camera = {k, x:x-(x-camera.x)*k/camera.k, y:y-(y-camera.y)*k/camera.k};
    fitted = false;
    applyCamera();
  }
  function wrapTitle(title, width, limit) {
    const lines = [];
    let line = "";
    for (const token of title.match(/[A-Za-z0-9’'-]+|\s+|./gu) || []) {
      const parts = measure.measureText(token).width > width ? Array.from(token) : [token];
      for (const part of parts) {
        if (line && measure.measureText(line + part).width > width) {
          lines.push(line.trimEnd());
          line = "";
        }
        line += line ? part : part.trimStart();
      }
      if (lines.length >= limit) break;
    }
    if (line) lines.push(line.trimEnd());
    if (lines.length > limit) {
      const last = Array.from(lines[limit - 1]);
      while (last.length && measure.measureText(last.join("") + "…").width > width) last.pop();
      lines[limit - 1] = last.join("") + "…";
      lines.length = limit;
    }
    return lines;
  }
  function card(parent, n, pos) {
    const g = buttonGroup(parent, n.title, () => select(n.id), {
      class:"map-node "+n.type, "data-node":n.id, transform:'translate('+pos.x+' '+pos.y+')'
    });
    visuals.set(n.id, g);
    element("rect",{width:nodeWidth,height:nodeHeight},g);
    element("text",{x:15,y:20,class:"map-kind"},g,
      n.type==="branch" ? "子问题" : "文献"+(n.year ? "  /  "+n.year : ""));
    const limit = compact && n.type !== "paper" ? 3 : 2, inset = compact ? 8 : 15;
    const lines = wrapTitle(n.title,nodeWidth-2*inset,limit);
    for(let i=0;i<Math.min(limit,lines.length);i++) {
      const label = lines[i];
      element("text",{x:inset,y:(compact?37:44)+i*(compact?17:21),class:"map-title"},g,label);
    }
  }
  function drawEdge(parent, e, lane, parallel) {
    const a = positions.get(e.a), b = positions.get(e.b);
    if (!a || !b) return;
    let path, lx, ly;
    const sameColumn = a.x === b.x;
    if (sameColumn) {
      const right = a.x+nodeWidth, far = right+(compact?31:55)+lane*(compact?25:54);
      const ay=a.y+42, by=b.y+42;
      path = 'M '+right+' '+ay+' C '+far+' '+ay+' '+far+' '+by+' '+right+' '+by;
      lx = right+.75*(far-right); ly=(ay+by)/2;
    } else {
      const left=a.x<b.x?a:b, right=left===a?b:a;
      const start=left.x+nodeWidth, end=right.x, mid=(start+end)/2;
      const ay=left.y+40+parallel,by=right.y+40+parallel;
      path='M '+start+' '+ay+' C '+mid+' '+ay+' '+mid+' '+by+' '+end+' '+by;
      lx=mid; ly=(ay+by)/2;
    }
    const g=buttonGroup(parent,nodes.get(e.a).title+" · "+e.label+" · "+nodes.get(e.b).title,
      ()=>select(e.id),{class:"map-edge "+(sameColumn?"question-edge":""),"data-edge":e.id});
    visuals.set(e.id,g);
    element("path",{d:path,class:"edge-hit"},g);
    const stroke=element("path",{d:path,class:"edge-stroke"},g);
    if(e.kind==="depends" || e.kind==="refines") stroke.setAttribute("marker-end","url(#direction)");
    const label=e.kind==="evidence" ? (e.items.length>1 ? e.items.length+" 条依据" : "") : e.label;
    if(label) {
      const width=label.length*12+12;
      element("rect",{x:lx-width/2,y:ly-11,width,height:22},g);
      element("text",{x:lx,y:ly+4,"text-anchor":"middle"},g,label);
    }
  }
  function render() {
    svg.replaceChildren(); positions.clear(); visuals.clear();
    const defs=element("defs",{},svg);
    const arrow=element("marker",{id:"direction",viewBox:"0 0 10 10",refX:9,refY:5,
      markerWidth:7,markerHeight:7,orient:"auto"},defs);
    element("path",{d:"M0,0 L10,5 L0,10 z",class:"map-arrow"},arrow);
    const canvas=element("g",{class:"map-world"},svg);
    const wires=element("g",{},canvas), cards=element("g",{},canvas);
    const papers=data.nodes.filter(n=>n.type==="paper");
    const questions=data.nodes.filter(n=>n.type==="branch");
    // Place papers near the questions they inform, keeping ties in library order.
    const rank = new Map(questions.map((q,i)=>[q.id,i]));
    function center(p) {
      const ranks=neighbors.get(p.id).map(e=>rank.get(e.a===p.id?e.b:e.a)).filter(Number.isFinite);
      return ranks.length ? ranks.reduce((a,b)=>a+b,0)/ranks.length : questions.length;
    }
    papers.sort((a,b)=>center(a)-center(b));
    const rows=Math.max(1,papers.length,questions.length);
    const lanes=[papers,questions];
    const twoColumns = papers.length && questions.length;
    lanes.forEach((items,column)=>items.forEach((n,i)=>{
      const pos={x:column===1 && twoColumns ? rightX : leftX,y:22+(rows-items.length)*stride/2+i*stride};
      positions.set(n.id,pos); card(cards,n,pos);
    }));
    let maxX=(twoColumns ? rightX : leftX)+nodeWidth+16;
    // Allocate separate outer tracks to overlapping branch-to-branch arcs.
    const tracks=[];
    const bundles=new Map();
    for(const edge of data.edges) {
      const pair=[edge.a,edge.b].sort().join("/");
      if(!bundles.has(pair)) bundles.set(pair,[]);
      bundles.get(pair).push(edge.id);
    }
    for(const e of data.edges) {
      const a=positions.get(e.a), b=positions.get(e.b);
      if(!a || !b) continue;
      let track=0;
      if(a.x===b.x) {
        const lo=Math.min(a.y,b.y), hi=Math.max(a.y,b.y);
        while(tracks[track]?.some(([l,h])=>lo<h && hi>l)) track++;
        (tracks[track]??=[]).push([lo,hi]); maxX=Math.max(maxX,a.x+nodeWidth+(compact?44:82)+(compact?25:54)*track);
      }
      const bundle=bundles.get([e.a,e.b].sort().join("/"));
      const offset=(bundle.indexOf(e.id)-(bundle.length-1)/2)*Math.min(23,62/bundle.length);
      drawEdge(wires,e,track,offset);
    }
    if(!positions.size) element("text",{x:30,y:78},cards,"暂无可显示的记录");
    world={w:maxX+16,h:Math.max(32+rows*stride,145)};
    if(camera) applyCamera();
  }
  function pointList(points, showSources = true) {
    const list = html("ul", "", info);
    list.className = "map-points";
    for(const p of points) {
      const row = html("li", "", list);
      row.className = "map-point";
      row.append(document.getElementById("map-icon-evidence").content.cloneNode(true));
      const byline=[p.label,p.origin,p.where].filter(Boolean).join(" · ");
      if(byline) html("small",byline,row);
      html("p",p.text,row);
      if(p.impact && p.impact!==p.text) html("p",p.impact,row);
      if(showSources && p.url) link(p.link||"查看依据",p.url,row);
    }
  }
  const nodeTypes = {paper:"文献", branch:"子问题"};
  function entityRow(node, caption, url, parent) {
    const row = html("a", "", parent);
    row.className = "map-entity-row";
    row.href = typeof url === "string" && url.startsWith("/?") ? window.paperTrailPath(url) : url;
    row.append(document.getElementById("map-icon-" + node.type).content.cloneNode(true));
    const content = html("span", "", row);
    html("small", caption, content);
    const title = html("strong", node.title, content);
    if (node.type === "paper") {
      title.className = "paper-list-title";
      row.title = node.title;
    }
    row.append(linkIcon.content.cloneNode(true));
    return row;
  }
  function inspect() {
    const node=nodes.get(selected), edge=edges.get(selected);
    const active=new Set([selected]);
    info.replaceChildren();
    pane.querySelector(".inspector-bar").hidden = !selected;
    if (!selected) html("p", "点击任意节点或连线查看详情。", info).className = "map-empty";
    if(node) {
      const incident=neighbors.get(node.id);
      kind.textContent = nodeTypes[node.type] + "详情";
      html("h3",node.title,info);
      for(const [title,value] of [["当前理解",node.understanding],["尚待澄清",node.pending]]) {
        if(value){ html("h4",title,info); html("p",value,info); }
      }
      link("查看" + nodeTypes[node.type],node.url,info).className = "map-detail-link";
      if (incident.length) html("h4", "关联 · " + incident.length, info);
      for (const relation of incident) {
        const outgoing = relation.a === selected;
        const neighbor = nodes.get(outgoing ? relation.b : relation.a);
        active.add(relation.id);
        active.add(neighbor.id);
        const label = !outgoing && relation.kind === "depends" ? "被依赖"
          : !outgoing && relation.kind === "refines" ? "被细化" : relation.label;
        const url = new URL(location.href);
        url.searchParams.set("selected", relation.id);
        url.searchParams.delete("inspector");
        url.hash = "";
        const row = entityRow(neighbor, label + " · " + nodeTypes[neighbor.type], url, info);
        row.addEventListener("click", event => {
          if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
          event.preventDefault();
          openRelation(url);
          select(relation.id);
          info.focus({preventScroll:true});
        });
      }
      if (node.items.length) {
        const paper = node.type === "paper";
        html("h4", paper ? "课题层面的关联" : "补充依据", info);
        pointList(node.items, paper);
      }
    } else if(edge) {
      active.add(edge.a);active.add(edge.b);
      kind.textContent = "关联详情";
      html("h3", edge.label, info);
      if (edge.reason) html("p", edge.reason, info);
      const ends = [nodes.get(edge.a), nodes.get(edge.b)];
      const roles = edge.kind === "depends" ? ["依赖方", "被依赖方"]
        : edge.kind === "refines" ? ["下位问题", "上位问题"] : ends.map(n => nodeTypes[n.type]);
      ends.forEach((end, index) => entityRow(end, roles[index], end.url, info));
      if (edge.items.length) {
        html("h4", "关联依据 · " + edge.items.length, info);
        pointList(edge.items);
      }
    }
    if (selected && !node && !edge) {
      kind.textContent = "关联记录不存在";
      html("p", "该节点或连线已被移除。", info);
      action("返回课题地图", () => { select(""); focusNavigationTarget(svg); }, info);
    }
    for(const [key,el] of visuals) {
      el.classList.toggle("dimmed",Boolean(node || edge) && !active.has(key));
      el.classList.toggle("selected",key===selected);
      el.classList.toggle("adjacent",active.has(key) && key!==selected);
      el.setAttribute("aria-pressed",String(key===selected));
    }
  }
  function select(id) {
    selected=id;
    work.classList.toggle("inspecting", Boolean(id));
    picker.value = nodes.has(id) ? id : "";
    if (id) showTab("map-details");
    inspect();
    info.scrollTop = 0;
    saveView();
  }
  picker.addEventListener("change", () => {
    select(picker.value);
    if (selected) info.focus({preventScroll:true});
  });
  document.querySelector(".map-page").addEventListener("click",ev=>{
    const command=ev.target.closest("[data-command]")?.dataset.command;
    if(!command)return;
    if(command==="back"){backToMap();return;}
    if(command==="summary"){
      work.classList.add("inspecting");
      showTab("map-summary");
      pane.querySelector("#map-summary").focus({preventScroll:true});
    }
    if(command==="clear"){const last=selected;select("");visuals.get(last)?.focus();return;}
    if(command==="fit")fit();
    if(command==="in" || command==="out")zoom(command==="in"?1.25:.8);
    saveView();
  });
  svg.closest(".map-page").addEventListener("keydown",ev=>{
    if(ev.key==="Escape" && narrow() && work.classList.contains("inspecting")){backToMap();return;}
    if(ev.key==="Escape" && selected){const last=selected;select("");visuals.get(last)?.focus();return;}
    if(!svg.contains(document.activeElement))return;
    const step={ArrowLeft:[48,0],ArrowRight:[-48,0],ArrowUp:[0,48],ArrowDown:[0,-48]}[ev.key];
    if(step){ev.preventDefault();camera.x+=step[0];camera.y+=step[1];fitted=false;applyCamera();saveView();}
  });
  svg.addEventListener("wheel",ev=>{
    ev.preventDefault();
    const box=svg.getBoundingClientRect();
    zoom(Math.exp(-Math.sign(ev.deltaY)*.14),ev.clientX-box.left,ev.clientY-box.top);saveView();
  },{passive:false});
  const pointers = new Map();
  let dragged = false;
  function pointerPosition(ev) {
    const box = svg.getBoundingClientRect();
    return {x: ev.clientX - box.left, y: ev.clientY - box.top};
  }
  svg.addEventListener("pointerdown", ev => {
    if (ev.button !== 0 || pointers.size >= 2) return;
    if (!pointers.size) dragged = false;
    pointers.set(ev.pointerId, pointerPosition(ev));
    if (pointers.size === 2) {
      dragged = true;
      for (const id of pointers.keys()) svg.setPointerCapture(id);
    }
  });
  svg.addEventListener("pointermove", ev => {
    const old = pointers.get(ev.pointerId);
    if (!old) return;
    const next = pointerPosition(ev);
    const dx = next.x - old.x, dy = next.y - old.y;
    if (!dragged && Math.hypot(dx, dy) < 5) return;
    dragged = true;
    svg.setPointerCapture(ev.pointerId);
    if (pointers.size === 2) {
      const other = Array.from(pointers.entries()).find(([id]) => id !== ev.pointerId)[1];
      const before = Math.hypot(old.x - other.x, old.y - other.y);
      const after = Math.hypot(next.x - other.x, next.y - other.y);
      if (before > 0 && after > 0) zoom(after / before, (old.x + other.x)/2, (old.y + other.y)/2);
      camera.x += dx/2;
      camera.y += dy/2;
    } else {
      camera.x += dx;
      camera.y += dy;
    }
    pointers.set(ev.pointerId, next);
    fitted = false;
    applyCamera();
  });
  function endDrag(ev) {
    if (pointers.delete(ev.pointerId) && dragged && !pointers.size) saveView();
  }
  svg.addEventListener("pointerup", endDrag);
  svg.addEventListener("pointerleave", ev => {
    if (!svg.hasPointerCapture(ev.pointerId)) endDrag(ev);
  });
  svg.addEventListener("pointercancel", endDrag);
  svg.addEventListener("click",ev=>{
    if(dragged){ev.stopImmediatePropagation();dragged=false;}
  },true);
  svg.addEventListener("click",()=>select(""));
  render();inspect();
  const inspector = new URL(location.href).searchParams.get("inspector");
  work.classList.toggle("inspecting", inspector !== "map" && (Boolean(selected) || Boolean(inspector)));
  picker.value = nodes.has(selected) ? selected : "";
  function initialCamera() {
    fit();
    if (narrow() && camera.k < 1) {
      camera = {k:1, x:8, y:16};
      fitted = false;
      applyCamera();
    }
  }
  if(!camera)initialCamera(); else applyCamera();
  let wasNarrow = narrow();
  const resize = new ResizeObserver(() => {
    const isNarrow = narrow();
    if(compact !== (svg.clientWidth <= 720) || wasNarrow !== isNarrow){
      wasNarrow = isNarrow;
      sizeLayout();render();inspect();initialCamera();
    }
    else if(fitted)fit();
  });
  resize.observe(svg);
  return () => resize.disconnect();
}
