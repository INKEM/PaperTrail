// Keep Markdown code and URLs intact when looking for math in plain-text notes.
const readingMathTokens = new RegExp([
  String.raw`^ {0,3}(?<fence>\x60{3,})(?:math|latex|tex)[ \t]*\r?\n(?<fenced>[\s\S]*?)^ {0,3}\k<fence>[ \t]*(?=\r?$)`,
  String.raw`(?<code>(?<ticks>\x60+)[\s\S]*?\k<ticks>(?!\x60))`,
  String.raw`https?:\/\/[^\s，。；、]+`,
  String.raw`(?<!\\)\$\$(?<displayDollars>[\s\S]+?)(?<!\\)\$\$`,
  String.raw`(?<!\\)\\\[(?<displayBrackets>[\s\S]+?)(?<!\\)\\\]`,
  String.raw`(?<!\\)\\\((?<inlineParens>[^\r\n]+?)(?<!\\)\\\)`,
  // A closing dollar next to a digit usually starts another price.
  String.raw`(?<![\\$])\$(?![\s$])(?<inlineDollars>(?:\\[^\r\n]|[^$\\\r\n])+?)(?<!\s)\$(?![\d$])`,
  String.raw`(?<environment>(?<!\\)\\begin\{(?<env>align\*?|aligned|equation\*?|gather\*?|multline\*?|cases)\}[\s\S]*?\\end\{\k<env>\})`,
].join("|"), "gmu");

// Older notes use bare forms such as a^l_i, beta2^t and sum_{i<=t}.
// Limit inference to math symbols with explicit scripts so prose identifiers survive.
const greekNames = "alpha|beta|gamma|delta|theta|lambda|mu|nu|pi|rho|sigma|tau|phi|psi|omega";
const legacyScript = /([_^])(?:\{([^{}\r\n]{1,80})\}|([A-Za-zα-ωΑ-Ω]|\d+))/gu;
const bareMathTokens = new RegExp(String.raw`(?<![A-Za-z0-9_\\])(?<radical>√[ \t]*)?(?<symbol>(?:${greekNames}|sum)\d*|[A-Za-zα-ωΑ-Ω])(?<scripts>(?:${legacyScript.source}){1,2})(?![A-Za-z0-9_^])`, "gu");

function appendEquation(parent, tex, source, display = false) {
  const equation = document.createElement("span");
  if (display) equation.className = "reading-equation";
  try {
    window.katex.render(tex.trim(), equation, {
      displayMode: display,
      output: "mathml",
      trust: false,
      strict: "ignore",
      maxExpand: 500,
      maxSize: 25,
    });
    parent.append(equation);
  } catch {
    parent.append(source);
  }
}

function appendNoteText(parent, text, inferScripts) {
  if (!inferScripts || text.includes("$") || text.includes("\\(") || text.includes("\\[")) {
    parent.append(text);
    return;
  }
  let start = 0;
  for (const match of text.matchAll(bareMathTokens)) {
    parent.append(text.slice(start, match.index));
    const { radical, symbol, scripts } = match.groups;
    let tex = symbol;
    if (symbol.length > 1) {
      const [, name, index] = /^([a-z]+)(\d*)$/.exec(symbol);
      tex = `\\${name}${index ? `_{${index}}` : ""}`;
    }
    tex += scripts.replace(legacyScript, (_, op, group, bare) => {
      const arg = (group ?? bare).replaceAll("<=", "\\le ").replaceAll(">=", "\\ge ");
      return `${op}{${arg}}`;
    });
    appendEquation(parent, radical ? `\\sqrt{${tex}}` : tex, match[0]);
    start = match.index + match[0].length;
  }
  parent.append(text.slice(start));
}

function renderReadingMath(root) {
  if (!root || !window.katex) return;
  for (const element of root.querySelectorAll("[data-reading-math], [data-abstract]")) {
    const source = element.textContent;
    const inferScripts = element.dataset.readingMath === "legacy";
    const content = document.createDocumentFragment();
    let start = 0;
    for (const match of source.matchAll(readingMathTokens)) {
      appendNoteText(content, source.slice(start, match.index), inferScripts);
      const { fenced, displayDollars, displayBrackets, inlineParens, inlineDollars, environment } = match.groups;
      const display = fenced ?? displayDollars ?? displayBrackets ?? environment;
      const tex = display ?? inlineParens ?? inlineDollars;
      if (tex) appendEquation(content, tex, match[0], display !== undefined);
      else content.append(match[0]);
      start = match.index + match[0].length;
    }
    appendNoteText(content, source.slice(start), inferScripts);
    if (content.querySelector("math")) element.replaceChildren(content);
  }
}
