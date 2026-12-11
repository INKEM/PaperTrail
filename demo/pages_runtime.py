"""Fetch the pinned, same-origin browser runtime used by the Pages reader."""

import base64
import hashlib
import json
import shutil
import tarfile
from urllib.request import urlopen

VERSION = "0.27.7"
DIST = f"https://cdn.jsdelivr.net/pyodide/v{VERSION}/full"
NPM_SHA512 = "RUSVJlhQdfWfgO9hVHCiXoG+nVZQRS5D9FzgpLJ/VcgGBLSAKoPL8kTiOikxbHQm1kRISeWUBdulEgO26qpSRA=="


def cached(url, cache, digest=None, algorithm="sha256"):
    path = cache / url.rsplit("/", 1)[-1]
    if not path.exists():
        with urlopen(url, timeout=60) as response:
            data = response.read()
    else:
        data = path.read_bytes()
    if digest and hashlib.new(algorithm, data).digest() != digest:
        raise ValueError(f"Integrity check failed for {path.name}")
    if not path.exists():
        path.write_bytes(data)
    return path


def install_runtime(destination, cache):
    cache.mkdir(parents=True, exist_ok=True)
    destination.mkdir()
    bundle = cached(
        f"https://registry.npmjs.org/pyodide/-/pyodide-{VERSION}.tgz",
        cache,
        base64.b64decode(NPM_SHA512),
        "sha512",
    )
    with tarfile.open(bundle) as archive:
        for name in (
            "pyodide.js",
            "pyodide.asm.js",
            "pyodide.asm.wasm",
            "python_stdlib.zip",
            "pyodide-lock.json",
        ):
            (destination / name).write_bytes(
                archive.extractfile("package/" + name).read()
            )
    packages = json.loads((destination / "pyodide-lock.json").read_text())["packages"]
    for name in ("sqlite3", "tzdata"):
        item = packages[name]
        file = cached(
            DIST + "/" + item["file_name"], cache, bytes.fromhex(item["sha256"])
        )
        shutil.copyfile(file, destination / file.name)
    licenses = {
        "PYODIDE-LICENSE": f"https://raw.githubusercontent.com/pyodide/pyodide/{VERSION}/LICENSE",
        "PYTHON-LICENSE": "https://raw.githubusercontent.com/python/cpython/v3.12.7/LICENSE",
    }
    for name, url in licenses.items():
        folder = cache / name
        folder.mkdir(exist_ok=True)
        shutil.copyfile(cached(url, folder), destination / name)
