// Only URL query strings reach the public fixture's read-only renderer.
importScripts("runtime/pyodide.js");

const ready = (async () => {
  const py = await loadPyodide({indexURL: new URL("runtime/", self.location).href});
  const [, bundle] = await Promise.all([
    py.loadPackage(["sqlite3", "tzdata"]),
    fetch("reader.zip").then(response => {
      if (!response.ok) throw Error("演示库加载失败");
      return response.arrayBuffer();
    })
  ]);
  py.unpackArchive(bundle, "zip", {extractDir: "/demo"});
  return py.runPython("import sys\nsys.path.insert(0, '/demo')\nfrom pages_reader import browser_reader\nbrowser_reader().render");
})();
self.onmessage = async ({data: {id, query}}) => {
  let render;
  try {
    render = await ready;
    self.postMessage({id, html: render(query)});
  } catch (error) {
    self.postMessage({id, error: String(error), startupFailed: !render});
  }
};
