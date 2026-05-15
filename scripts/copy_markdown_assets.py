"""Copy vendor assets from markdown插件开发 into src/extensions/markdown_editor/assets."""
import shutil
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "markdown插件开发" / "node_modules"
DST = ROOT / "src" / "extensions" / "markdown_editor" / "assets"
HIGHLIGHT_BUNDLE_URL = "https://cdnjs.cloudflare.com/ajax/libs/highlight.js/11.11.1/highlight.min.js"


def main() -> int:
    if not (SRC / "mathjax" / "tex-svg.js").exists():
        print("missing source:", SRC / "mathjax" / "tex-svg.js", file=sys.stderr)
        return 1
    (DST / "mathjax").mkdir(parents=True, exist_ok=True)
    shutil.copy2(SRC / "mathjax" / "tex-svg.js", DST / "mathjax" / "tex-svg.js")
    hdst = DST / "highlight.js"
    if hdst.exists():
        shutil.rmtree(hdst)
    shutil.copytree(SRC / "highlight.js", hdst)
    vendor = DST / "vendor"
    vendor.mkdir(parents=True, exist_ok=True)
    bundle = vendor / "highlight.min.js"
    if not bundle.exists() or bundle.stat().st_size < 10000:
        urllib.request.urlretrieve(HIGHLIGHT_BUNDLE_URL, bundle)
        print("downloaded", bundle.name)
    print("copied to", DST)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
