"""Single-page HTML shell for the PyWry Markdown vault (Obsidian-like layout + right rail)."""
from __future__ import annotations

import html
import json
from pathlib import Path
from typing import List, Optional, Tuple

from .preview_md import mathjax_config_script_tag


def _mathjax_head_inline(mathjax_inline_js: str) -> str:
    """Optional: embed full tex-svg.js (large; can freeze WebView — only with OPENLOCAL_MARKDOWN_MATHJAX_EMBED)."""
    if not (mathjax_inline_js or "").strip():
        return ""
    safe = mathjax_inline_js.replace("</script>", "<\\/script>")
    return mathjax_config_script_tag() + "<script>\n" + safe + "\n</script>"


def _mathjax_head_cdn(mathjax_src_url: str) -> str:
    """Load MathJax over HTTPS (same document is not file:// script; avoids huge inline HTML)."""
    u = (mathjax_src_url or "").strip()
    if not u:
        return ""
    esc = html.escape(u, quote=True)
    return mathjax_config_script_tag() + f'<script defer src="{esc}"></script>\n'


def _mathjax_head(mathjax_src_url: str, mathjax_inline_js: str) -> str:
    if (mathjax_inline_js or "").strip():
        return _mathjax_head_inline(mathjax_inline_js)
    return _mathjax_head_cdn(mathjax_src_url)


def build_html(
    vault_root: Path,
    tree_rows: List[Tuple[str, str]],
    active_rel: Optional[str],
    initial_text: str,
    *,
    initial_props_html: str,
    initial_outline_html: str,
    initial_ui_theme: str,
    mathjax_src_url: str,
    mathjax_inline_js: str = "",
    minimal_ui: bool = False,
    initial_user_css: str = "",
    style_help_escaped: str = "",
    default_user_css_js_literal: str = "''",
) -> str:
    """MathJax: prefer HTTPS mathjax_src_url; optional mathjax_inline_js only if explicitly enabled (large)."""
    tree_json = json.dumps([[a, b] for a, b in tree_rows], ensure_ascii=False)
    active_json = json.dumps(active_rel, ensure_ascii=False)
    initial_json = json.dumps(initial_text, ensure_ascii=False)
    props_json = json.dumps(initial_props_html, ensure_ascii=False)
    outline_json = json.dumps(initial_outline_html, ensure_ascii=False)
    vault_name = html.escape(vault_root.name)
    theme0 = "light" if initial_ui_theme == "light" else "dark"
    mj_block = _mathjax_head(mathjax_src_url, mathjax_inline_js)
    body_extra = " vault-minimal-ui" if minimal_ui else ""
    user_css_json = json.dumps(initial_user_css or "", ensure_ascii=False)
    editor_shortcuts_title = html.escape(
        "快捷键：Ctrl+S 保存 · Ctrl+Z / Ctrl+Y / Ctrl+Shift+Z 撤销重做 · Ctrl+B 加粗 · Ctrl+I 斜体 · "
        "Ctrl+K 链接 · Ctrl+` 行内代码 · Ctrl+Shift+L 无序列表 · Ctrl+Shift+O 有序列表 · "
        "Ctrl+1–6 当前行标题 · Ctrl+0 清除标题",
        quote=True,
    )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <style>
    :root {{
      --bg: #1e1e1e;
      --panel: #252526;
      --border: #333;
      --text: #d4d4d4;
      --muted: #858585;
      --accent: #3b82f6;
      --tab-active: #2d2d30;
      --preview-bg: #141414;
      --preview-fg: #e5e5e5;
      --preview-code-bg: #2a2a2a;
      --preview-link: #60a5fa;
      --rail-width: 280px;
    }}
    body[data-ui-theme="light"] {{
      --bg: #f3f3f3;
      --panel: #ececec;
      --border: #ccc;
      --text: #1a1a1a;
      --muted: #666;
      --accent: #2563eb;
      --tab-active: #fff;
      --preview-bg: #fafafa;
      --preview-fg: #111;
      --preview-code-bg: #f3f4f6;
      --preview-link: #2563eb;
    }}
    * {{ box-sizing: border-box; }}
    html, body {{ margin: 0; height: 100%; font-family: "Segoe UI", "Microsoft YaHei", sans-serif;
      background: var(--bg); color: var(--text); }}
    .layout {{ display: flex; height: 100vh; overflow: hidden; align-items: stretch; }}
    .sidebar {{
      width: 240px; min-width: 180px; max-width: 400px; resize: horizontal;
      background: var(--panel); border-right: 1px solid var(--border);
      display: flex; flex-direction: column;
    }}
    .sidebar h2 {{
      margin: 0; padding: 10px 12px; font-size: 13px; color: var(--muted) !important; font-weight: 600;
    }}
    body[data-ui-theme="light"] .sidebar h2 {{ color: #555 !important; }}
    #fileFilter {{ margin: 0 8px 8px; padding: 6px 8px; border: 1px solid var(--border); border-radius: 4px;
      background: var(--bg); color: var(--text); }}
    #fileList {{ flex: 1; overflow: auto; list-style: none; margin: 0; padding: 0 0 8px 0; }}
    .sidebar #fileList li {{
      padding: 4px 12px; cursor: pointer; font-size: 13px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
      color: var(--text) !important;
    }}
    body[data-ui-theme="light"] .sidebar #fileList li {{ color: #111 !important; }}
    .sidebar #fileList li:hover {{ background: rgba(128,128,128,.12); }}
    .sidebar #fileList li.active {{ background: var(--tab-active); border-left: 3px solid var(--accent); padding-left: 9px; }}
    .main-col {{ flex: 1; display: flex; flex-direction: column; min-width: 0; min-height: 0; }}
    .main {{ flex: 1; display: flex; flex-direction: column; min-width: 0; min-height: 0; }}
    .tabs {{ display: flex; align-items: flex-end; background: var(--panel); border-bottom: 1px solid var(--border);
      min-height: 36px; overflow-x: auto; }}
    .tab {{
      padding: 8px 14px; font-size: 12px; cursor: pointer; border: 1px solid transparent;
      border-bottom: none; margin-right: 2px; border-radius: 6px 6px 0 0; max-width: 180px;
      white-space: nowrap; overflow: hidden; text-overflow: ellipsis; color: var(--muted);
    }}
    .tab.active {{ background: var(--bg); color: var(--text); border-color: var(--border); border-bottom-color: var(--bg); }}
    .tab.dirty::after {{ content: " *"; color: var(--accent); }}
    .tab-inner {{ display: inline-flex; align-items: center; gap: 6px; max-width: 100%; }}
    .tab-title {{ overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
    .tab-close {{
      flex-shrink: 0; cursor: pointer; opacity: 0.55; font-weight: bold; padding: 0 2px; line-height: 1; border-radius: 2px;
    }}
    .tab-close:hover {{ opacity: 1; background: rgba(128,128,128,.25); }}
    .split {{ flex: 1; display: flex; min-height: 0; min-width: 0; }}
    .editor-pane {{
      flex: 1; min-width: 140px; max-width: 85%; border-right: 1px solid var(--border); display: flex; flex-direction: column;
      resize: horizontal; overflow: hidden;
    }}
    body.vault-view-edit .preview-pane {{ display: none !important; }}
    body.vault-view-preview .editor-pane {{ display: none !important; }}
    body.vault-view-preview .editor-pane + .preview-pane {{ border-left: none; }}
    .editor-pane label {{ font-size: 11px; color: var(--muted); padding: 4px 8px; }}
    #editor {{
      flex: 1; width: 100%; border: none; resize: none; padding: 12px; font-family: Consolas, monospace;
      font-size: 14px; line-height: 1.5; background: var(--bg); color: var(--text); outline: none;
    }}
    .preview-pane {{
      flex: 1; min-width: 140px; max-width: 85%; overflow: auto; padding: 16px 20px;
      background: var(--preview-bg); color: var(--preview-fg); resize: horizontal;
    }}
    .preview-pane h1, .preview-pane h2, .preview-pane h3 {{ margin-top: 0.8em; }}
    .preview-pane pre {{ background: var(--preview-code-bg); padding: 10px; border-radius: 6px; overflow: auto; }}
    .preview-pane .wikilink {{ color: var(--preview-link); cursor: pointer; text-decoration: underline; }}
    .preview-pane .wikilink-missing {{ color: #f87171; }}
    body[data-ui-theme="light"] .preview-pane .wikilink-missing {{ color: #b91c1c; }}
    .edge-toggle {{
      flex-shrink: 0; width: 12px; min-width: 12px; cursor: pointer; writing-mode: vertical-rl;
      text-orientation: mixed; font-size: 11px; letter-spacing: 1px; padding: 6px 0; color: var(--muted);
      background: var(--panel); border: none; border-right: 1px solid var(--border); user-select: none;
    }}
    .edge-toggle.right {{ border-right: none; border-left: 1px solid var(--border); }}
    .edge-toggle:hover {{ background: var(--tab-active); color: var(--text); }}
    .sidebar.collapsed {{
      width: 0 !important; min-width: 0 !important; max-width: 0 !important; overflow: hidden !important;
      padding: 0 !important; margin: 0 !important; border: none !important; opacity: 0; pointer-events: none;
    }}
    .right-rail.collapsed {{
      width: 0 !important; min-width: 0 !important; max-width: 0 !important; overflow: hidden !important;
      padding: 0 !important; margin: 0 !important; border: none !important; opacity: 0; pointer-events: none;
    }}
    .right-rail {{
      width: var(--rail-width); min-width: 200px; max-width: 50vw; resize: horizontal; overflow: hidden;
      display: flex; flex-direction: column; background: var(--panel); border-left: 1px solid var(--border);
      min-height: 0;
    }}
    .rail-section {{ border-bottom: 1px solid var(--border); display: flex; flex-direction: column; min-height: 0; }}
    .rail-section h3 {{
      margin: 0; padding: 8px 12px; font-size: 12px; color: var(--muted); font-weight: 600; flex-shrink: 0;
    }}
    .rail-props {{ flex: 0 0 auto; min-height: 56px; max-height: 38vh; display: flex; flex-direction: column; }}
    .rail-outline {{ flex: 1 1 0; min-height: 0; display: flex; flex-direction: column; }}
    #propsPanel {{
      padding: 0 12px 10px; font-size: 12px; overflow: auto; flex: 1; min-height: 0; max-height: 32vh;
      color: var(--text);
    }}
    #outlinePanel {{ flex: 1; min-height: 0; padding: 0 12px 12px; font-size: 12px; overflow: auto; color: var(--text); }}
    body[data-ui-theme="light"] #propsPanel .prop-row .v {{ color: #111 !important; }}
    body[data-ui-theme="light"] #propsPanel .props-empty {{ color: #555 !important; }}
    body[data-ui-theme="light"] #propsPanel .prop-row .k {{ color: #555 !important; }}
    body[data-ui-theme="light"] #propsPanel .tags .tag {{
      color: #111 !important;
      border: 1px solid rgba(0, 0, 0, 0.12);
    }}
    body[data-ui-theme="light"] #outlinePanel .outline-empty {{ color: #555 !important; }}
    .css-dock {{ display: none; flex-direction: column; border-bottom: 1px solid var(--border); background: var(--panel);
      flex-shrink: 0; max-height: 40vh; }}
    .css-dock.open {{ display: flex; }}
    .css-dock-head {{ display: flex; align-items: center; justify-content: space-between; padding: 6px 10px; font-size: 12px; font-weight: 600; }}
    .css-dock-body {{ display: flex; gap: 8px; padding: 0 8px; min-height: 0; flex: 1; overflow: hidden; max-height: 28vh; }}
    .css-help {{ flex: 0 0 36%; min-width: 0; overflow: auto; border: 1px solid var(--border); border-radius: 4px; padding: 6px; background: var(--bg); }}
    .css-help pre {{ margin: 0; white-space: pre-wrap; word-break: break-word; font-size: 10px; color: var(--muted); }}
    #customCssEditor {{ flex: 1; min-width: 0; min-height: 100px; font-family: Consolas, monospace; font-size: 12px;
      padding: 8px; border: 1px solid var(--border); border-radius: 4px; background: var(--bg); color: var(--text); resize: vertical; }}
    .css-dock-foot {{ padding: 6px 8px; display: flex; gap: 8px; flex-wrap: wrap; }}
    .css-dock-foot button {{ padding: 5px 12px; cursor: pointer; font-size: 12px; border-radius: 4px; border: 1px solid var(--border);
      background: var(--tab-active); color: var(--text); }}
    .props-empty, .outline-empty {{ color: var(--muted); margin: 0; }}
    .prop-row {{ margin-bottom: 8px; }}
    .prop-row .k {{ display: block; color: var(--muted); font-size: 11px; margin-bottom: 2px; }}
    .prop-row .v {{ word-break: break-all; }}
    .tags {{ display: flex; flex-wrap: wrap; gap: 4px; }}
    .tags .tag {{
      background: rgba(59,130,246,.2); color: var(--text); padding: 2px 8px; border-radius: 4px; font-size: 11px;
    }}
    .outline-list {{ list-style: none; margin: 0; padding: 0; }}
    .outline-list li {{ margin: 2px 0; }}
    .outline-list a {{ color: var(--preview-link); text-decoration: none; display: block; overflow: hidden;
      text-overflow: ellipsis; white-space: nowrap; }}
    .outline-list a:hover {{ text-decoration: underline; }}
    .ol-l1 {{ padding-left: 0; }}
    .ol-l2 {{ padding-left: 10px; }}
    .ol-l3 {{ padding-left: 20px; }}
    .ol-l4 {{ padding-left: 30px; }}
    .ol-l5 {{ padding-left: 40px; }}
    .ol-l6 {{ padding-left: 50px; }}
    .md-preview .arithmatex {{ overflow-x: auto; }}
    .preview-pane .md-preview figure.md-figure {{
      margin: 1em auto; max-width: 100%; text-align: center;
    }}
    .preview-pane .md-preview figure.md-figure img {{
      display: block; margin: 0 auto; max-width: 100%; height: auto;
    }}
    .preview-pane .md-preview figure.md-figure figcaption.md-figcaption {{
      margin-top: 0.5em; font-size: 0.92em; color: var(--muted); line-height: 1.45;
    }}
    body[data-ui-theme="light"] .preview-pane .md-preview figure.md-figure figcaption.md-figcaption {{
      color: #555;
    }}
    body.vault-minimal-ui aside.sidebar {{ display: none !important; }}
    body.vault-minimal-ui #toggleLeft {{ display: none !important; }}
  </style>
  <style id="userMarkdownStyle"></style>
{mj_block}
  <script>window.__USER_CSS_INITIAL = {user_css_json};</script>
</head>
<body data-ui-theme="{theme0}" class="vault-view-split{body_extra}">
  <div class="layout">
    <aside class="sidebar" id="sidebar">
      <h2>库 · {vault_name}</h2>
      <input type="search" id="fileFilter" placeholder="筛选文件…" />
      <ul id="fileList"></ul>
    </aside>
    <button type="button" class="edge-toggle" id="toggleLeft" title="折叠/展开左侧库">⟨</button>
    <div class="main-col">
      <div id="cssDock" class="css-dock">
        <div class="css-dock-head">
          <span>预览自定义 CSS（保存到用户数据）</span>
          <button type="button" id="btnCssClose" title="关闭">×</button>
        </div>
        <div class="css-dock-body">
          <div class="css-help"><pre id="cssHelpStatic">{style_help_escaped}</pre></div>
          <textarea id="customCssEditor" spellcheck="false" placeholder="在此编辑 CSS…"></textarea>
        </div>
        <div class="css-dock-foot">
          <button type="button" id="btnCssSave">保存样式</button>
          <button type="button" id="btnCssResetHelp">重置为模板（含说明）</button>
        </div>
      </div>
      <div class="main">
        <div class="tabs" id="tabBar"></div>
        <div class="split">
          <div class="editor-pane">
            <label>编辑 (Markdown)</label>
            <textarea id="editor" spellcheck="false" title="{editor_shortcuts_title}"></textarea>
          </div>
          <div class="preview-pane" id="preview"></div>
        </div>
      </div>
    </div>
    <button type="button" class="edge-toggle right" id="toggleRight" title="折叠/展开右侧栏">⟩</button>
    <aside class="right-rail" id="rightRail">
      <div class="rail-section rail-props">
        <h3>属性</h3>
        <div id="propsPanel"></div>
      </div>
      <div class="rail-section rail-outline">
        <h3>大纲</h3>
        <div id="outlinePanel"></div>
      </div>
    </aside>
  </div>
  <script>
    window.__VAULT_TREE = {tree_json};
    window.__VAULT_ACTIVE = {active_json};
    window.__TABS = [];
    window.__activeTab = 0;
    window.__VAULT_VIEW = "split";
    window.__DEFAULT_USER_CSS = {default_user_css_js_literal};

    window.__vaultSetUserCssLayer = function(cssText) {{
      var st = document.getElementById("userMarkdownStyle");
      if (st) st.textContent = cssText || "";
      var edc = document.getElementById("customCssEditor");
      if (edc && typeof cssText === "string") edc.value = cssText;
    }};

    window.__vaultToggleCssDock = function() {{
      var d = document.getElementById("cssDock");
      if (d) d.classList.toggle("open");
    }};

    function _lsGet(k) {{ try {{ return localStorage.getItem(k); }} catch (e) {{ return null; }} }}
    function _lsSet(k, v) {{ try {{ localStorage.setItem(k, v); }} catch (e) {{}} }}

    function restoreRailCollapsed() {{
      if (_lsGet("vaultLeftCollapsed") === "1") {{
        var sb = document.getElementById("sidebar");
        if (sb && !document.body.classList.contains("vault-minimal-ui")) sb.classList.add("collapsed");
      }}
      if (_lsGet("vaultRightCollapsed") === "1") {{
        var rr = document.getElementById("rightRail");
        if (rr) rr.classList.add("collapsed");
      }}
    }}

    function toggleLeftRail() {{
      var sb = document.getElementById("sidebar");
      if (!sb || document.body.classList.contains("vault-minimal-ui")) return;
      sb.classList.toggle("collapsed");
      _lsSet("vaultLeftCollapsed", sb.classList.contains("collapsed") ? "1" : "0");
    }}
    function toggleRightRail() {{
      var rr = document.getElementById("rightRail");
      if (!rr) return;
      rr.classList.toggle("collapsed");
      _lsSet("vaultRightCollapsed", rr.classList.contains("collapsed") ? "1" : "0");
    }}

    function scrollPreviewToLine(lineNo) {{
      var ta = document.getElementById("editor");
      var pv = document.getElementById("preview");
      if (!ta || !pv) return;
      var lines = ta.value.split("\\n");
      var total = Math.max(1, lines.length);
      var r = Math.min(1, Math.max(0, lineNo / total));
      var maxP = pv.scrollHeight - pv.clientHeight;
      pv.scrollTop = maxP > 0 ? r * maxP : 0;
    }}

    function relFromAbs(rel) {{
      return (rel || "").replace(/\\\\/g, "/");
    }}

    window.__vaultSetUiTheme = function(mode) {{
      document.body.dataset.uiTheme = mode === "light" ? "light" : "dark";
    }};

    window.__vaultSetRightRail = function(propsHtml, outlineHtml) {{
      var p = document.getElementById("propsPanel");
      var o = document.getElementById("outlinePanel");
      if (p) p.innerHTML = propsHtml || "";
      if (o) o.innerHTML = outlineHtml || "";
    }};

    window.__vaultSetViewMode = function(mode) {{
      var b = document.body;
      b.classList.remove("vault-view-split", "vault-view-edit", "vault-view-preview");
      if (mode === "edit") b.classList.add("vault-view-edit");
      else if (mode === "preview") b.classList.add("vault-view-preview");
      else b.classList.add("vault-view-split");
      window.__VAULT_VIEW = (mode === "edit" || mode === "preview") ? mode : "split";
      if (mode === "preview") {{
        setTimeout(function() {{ window.__vaultTypeset && window.__vaultTypeset(true); }}, 240);
      }}
    }};

    window.__vaultTypeset = function(_force) {{
      function typesetOnce() {{
        var el = document.getElementById("preview");
        if (!el || !window.MathJax) return false;
        var MJ = MathJax;
        function run() {{
          try {{ if (MJ.typesetClear) MJ.typesetClear([el]); }} catch (e1) {{}}
          if (MJ.typesetPromise) {{
            MJ.typesetPromise([el]).catch(function() {{}});
            return true;
          }}
          return false;
        }}
        if (MJ.startup && MJ.startup.promise) {{
          MJ.startup.promise.then(run).catch(function() {{ run(); }});
          return true;
        }}
        return run();
      }}
      if (!typesetOnce()) {{
        var n = 0, t = setInterval(function() {{
          n++;
          if (typesetOnce() || n > 50) clearInterval(t);
        }}, 80);
      }}
      setTimeout(function() {{
        var el = document.getElementById("preview");
        if (el && window.MathJax && window.MathJax.typesetPromise) {{
          try {{ if (window.MathJax.typesetClear) window.MathJax.typesetClear([el]); }} catch (e2) {{}}
          window.MathJax.typesetPromise([el]).catch(function() {{}});
        }}
      }}, _force ? 220 : 120);
    }};

    function buildFileList(filter) {{
      const ul = document.getElementById("fileList");
      const q = (filter || "").toLowerCase().trim();
      ul.innerHTML = "";
      const active = window.__TABS[window.__activeTab] && window.__TABS[window.__activeTab].rel;
      for (const pair of window.__VAULT_TREE) {{
        const rel = pair[0];
        const label = pair[1] || rel;
        if (q && !rel.toLowerCase().includes(q) && !String(label).toLowerCase().includes(q)) continue;
        const li = document.createElement("li");
        li.textContent = label;
        li.title = rel;
        if (rel === active) li.classList.add("active");
        li.onclick = function() {{ openOrFocusTab(rel); }};
        ul.appendChild(li);
      }}
    }}

    function closeTabAt(i) {{
      if (i < 0 || i >= window.__TABS.length) return;
      window.__TABS.splice(i, 1);
      if (window.__TABS.length === 0) {{
        window.__activeTab = 0;
        document.getElementById("editor").value = "";
        document.getElementById("preview").innerHTML = "<p class='props-empty'>从左侧选择 Markdown 文件。</p>";
        window.__vaultSetRightRail(
          "<p class='props-empty'>无打开的文件</p>",
          "<p class='outline-empty'>无大纲</p>"
        );
        if (window.pywry && window.pywry.emit) {{
          window.pywry.emit("vault:preview", {{ relPath: "", text: "" }});
        }}
        buildFileList(document.getElementById("fileFilter").value);
        renderTabs();
        return;
      }}
      if (window.__activeTab >= window.__TABS.length) {{
        window.__activeTab = window.__TABS.length - 1;
      }} else if (window.__activeTab > i) {{
        window.__activeTab -= 1;
      }}
      switchTab(window.__activeTab);
    }}

    function renderTabs() {{
      const bar = document.getElementById("tabBar");
      bar.innerHTML = "";
      window.__TABS.forEach(function(tab, i) {{
        const d = document.createElement("div");
        d.className = "tab" + (i === window.__activeTab ? " active" : "") + (tab.dirty ? " dirty" : "");
        d.title = tab.rel;
        d.onclick = function() {{ switchTab(i); }};
        const inner = document.createElement("span");
        inner.className = "tab-inner";
        const title = document.createElement("span");
        title.className = "tab-title";
        title.textContent = tab.title || tab.rel;
        inner.appendChild(title);
        const x = document.createElement("span");
        x.className = "tab-close";
        x.textContent = "×";
        x.title = "关闭标签";
        x.onclick = function(ev) {{
          ev.stopPropagation();
          closeTabAt(i);
        }};
        inner.appendChild(x);
        d.appendChild(inner);
        bar.appendChild(d);
      }});
    }}

    function switchTab(i) {{
      window.__activeTab = i;
      const t = window.__TABS[i];
      if (!t) return;
      document.getElementById("editor").value = t.text;
      buildFileList(document.getElementById("fileFilter").value);
      renderTabs();
      schedulePreview();
    }}

    function openOrFocusTab(rel) {{
      rel = relFromAbs(rel);
      const idx = window.__TABS.findIndex(function(t) {{ return t.rel === rel; }});
      if (idx >= 0) {{
        window.__activeTab = idx;
        switchTab(idx);
        return;
      }}
      if (window.pywry && window.pywry.emit) {{
        window.pywry.emit("vault:load", {{ relPath: rel }});
      }}
    }}

    function markDirty() {{
      const t = window.__TABS[window.__activeTab];
      if (t) {{
        t.dirty = true;
        t.text = document.getElementById("editor").value;
      }}
      renderTabs();
    }}

    let _pvTimer = null;
    function schedulePreview() {{
      if (_pvTimer) clearTimeout(_pvTimer);
      _pvTimer = setTimeout(function() {{
        const rel = window.__TABS[window.__activeTab] && window.__TABS[window.__activeTab].rel;
        const text = document.getElementById("editor").value;
        if (window.pywry && window.pywry.emit) {{
          window.pywry.emit("vault:preview", {{ relPath: rel, text: text }});
        }}
      }}, 280);
    }}

    const editorEl = document.getElementById("editor");
    editorEl.addEventListener("input", function() {{
      const t = window.__TABS[window.__activeTab];
      if (t) t.text = editorEl.value;
      markDirty();
      schedulePreview();
    }});

    (function bindEditorShortcuts() {{
      const ta = editorEl;
      function isMod(ev) {{ return ev.ctrlKey || ev.metaKey; }}
      function fireAfterEdit() {{
        const t = window.__TABS[window.__activeTab];
        if (t) t.text = ta.value;
        markDirty();
        schedulePreview();
      }}
      function wrapSelection(before, after) {{
        const start = ta.selectionStart, end = ta.selectionEnd;
        const v = ta.value;
        const sel = v.slice(start, end);
        const ins = before + sel + after;
        ta.value = v.slice(0, start) + ins + v.slice(end);
        const innerStart = start + before.length;
        if (sel.length) ta.setSelectionRange(innerStart, innerStart + sel.length);
        else ta.setSelectionRange(innerStart, innerStart);
      }}
      function wrapLineStart(prefix) {{
        const v = ta.value;
        let start = ta.selectionStart;
        let lineStart = v.lastIndexOf("\\n", start - 1) + 1;
        let lineEnd = v.indexOf("\\n", start);
        if (lineEnd < 0) lineEnd = v.length;
        let line = v.slice(lineStart, lineEnd);
        line = line.replace(/^#{{1,6}}\\s+/, "");
        const ins = prefix + line;
        ta.value = v.slice(0, lineStart) + ins + v.slice(lineEnd);
        const np = lineStart + prefix.length + line.length;
        ta.setSelectionRange(np, np);
      }}
      function insertLink() {{
        const start = ta.selectionStart, end = ta.selectionEnd;
        const v = ta.value;
        const sel = v.slice(start, end) || "链接文字";
        const ins = "[" + sel + "](url)";
        ta.value = v.slice(0, start) + ins + v.slice(end);
        const urlStart = start + sel.length + 3;
        ta.setSelectionRange(urlStart, urlStart + 3);
      }}
      function getLineBlockBounds() {{
        const v = ta.value;
        let a = ta.selectionStart, b = ta.selectionEnd;
        if (a > b) {{ const t = a; a = b; b = t; }}
        const ls = v.lastIndexOf("\\n", a - 1) + 1;
        let le = v.indexOf("\\n", b);
        if (le < 0) le = v.length;
        return {{ ls: ls, le: le, text: v.slice(ls, le) }};
      }}
      function applyUnorderedList() {{
        const v = ta.value;
        const {{ ls, le, text }} = getLineBlockBounds();
        const lines = text.split("\\n");
        const bulletRE = /^(\\s*)([-*+]\\s+)/;
        const numRE = /^(\\s*)(\\d+)\\.\\s+/;
        const meaningful = lines.filter(function(l) {{ return l.trim().length > 0; }});
        const allBullet = meaningful.length > 0 && meaningful.every(function(l) {{ return bulletRE.test(l); }});
        const out = lines.map(function(l) {{
          if (!l.trim()) return l;
          if (allBullet) return l.replace(bulletRE, "$1");
          const x1 = l.replace(numRE, "$1");
          if (bulletRE.test(x1)) return x1;
          return x1.replace(/^(\\s*)/, "$1- ");
        }});
        const joined = out.join("\\n");
        ta.value = v.slice(0, ls) + joined + v.slice(le);
        ta.setSelectionRange(ls, ls + joined.length);
      }}
      function applyOrderedList() {{
        const v = ta.value;
        const {{ ls, le, text }} = getLineBlockBounds();
        const lines = text.split("\\n");
        const numRE = /^(\\s*)(\\d+)\\.\\s+/;
        const bulletRE = /^(\\s*)([-*+]\\s+)/;
        const meaningful = lines.filter(function(l) {{ return l.trim().length > 0; }});
        const allNum = meaningful.length > 0 && meaningful.every(function(l) {{ return numRE.test(l); }});
        let n = 0;
        const out = lines.map(function(l) {{
          if (!l.trim()) return l;
          if (allNum) return l.replace(numRE, "$1");
          const stripped = l.replace(numRE, "$1").replace(bulletRE, "$1");
          n += 1;
          const m = /^(\\s*)/.exec(stripped);
          const ind = m ? m[1] : "";
          const body = stripped.slice(ind.length);
          return ind + n + ". " + body;
        }});
        const joined = out.join("\\n");
        ta.value = v.slice(0, ls) + joined + v.slice(le);
        ta.setSelectionRange(ls, ls + joined.length);
      }}
      ta.addEventListener("keydown", function(ev) {{
        if (!isMod(ev) || ev.altKey) return;
        const k = (ev.key || "").toLowerCase();
        const code = ev.code || "";
        if (ev.shiftKey && (k === "l")) {{
          ev.preventDefault();
          applyUnorderedList();
          fireAfterEdit();
          return;
        }}
        if (ev.shiftKey && (k === "o")) {{
          ev.preventDefault();
          applyOrderedList();
          fireAfterEdit();
          return;
        }}
        if (k === "s") {{
          ev.preventDefault();
          if (window.pywry && window.pywry.emit) window.pywry.emit("vault:request-save", {{}});
          return;
        }}
        if (k === "b" && !ev.shiftKey) {{
          ev.preventDefault();
          wrapSelection("**", "**");
          fireAfterEdit();
          return;
        }}
        if (k === "i" && !ev.shiftKey) {{
          ev.preventDefault();
          wrapSelection("_", "_");
          fireAfterEdit();
          return;
        }}
        if (k === "k" && !ev.shiftKey) {{
          ev.preventDefault();
          insertLink();
          fireAfterEdit();
          return;
        }}
        if (code === "Backquote" && !ev.shiftKey) {{
          ev.preventDefault();
          wrapSelection("`", "`");
          fireAfterEdit();
          return;
        }}
        if ((code === "Digit1" || code === "Digit2" || code === "Digit3" ||
            code === "Digit4" || code === "Digit5" || code === "Digit6") && !ev.shiftKey) {{
          ev.preventDefault();
          const n = parseInt(code.replace("Digit", ""), 10);
          wrapLineStart("#".repeat(n) + " ");
          fireAfterEdit();
          return;
        }}
        if (code === "Digit0" && !ev.shiftKey) {{
          ev.preventDefault();
          const v = ta.value;
          let start = ta.selectionStart;
          let lineStart = v.lastIndexOf("\\n", start - 1) + 1;
          let lineEnd = v.indexOf("\\n", start);
          if (lineEnd < 0) lineEnd = v.length;
          let line = v.slice(lineStart, lineEnd);
          const stripped = line.replace(/^#{{1,6}}\\s+/, "");
          ta.value = v.slice(0, lineStart) + stripped + v.slice(lineEnd);
          const np = lineStart + stripped.length;
          ta.setSelectionRange(np, np);
          fireAfterEdit();
          return;
        }}
      }});
    }})();

    document.getElementById("fileFilter").addEventListener("input", function() {{
      buildFileList(this.value);
    }});

    (function bindScrollSync() {{
      let syncLock = false;
      function ratioScroll(src, dst) {{
        const sh = src.scrollHeight - src.clientHeight;
        const dh = dst.scrollHeight - dst.clientHeight;
        if (sh <= 1 || dh <= 1) return;
        dst.scrollTop = (src.scrollTop / sh) * dh;
      }}
      const ed = document.getElementById("editor");
      const pv = document.getElementById("preview");
      ed.addEventListener("scroll", function() {{
        if (syncLock || window.__VAULT_VIEW !== "split") return;
        syncLock = true;
        ratioScroll(ed, pv);
        requestAnimationFrame(function() {{ syncLock = false; }});
      }});
      pv.addEventListener("scroll", function() {{
        if (syncLock || window.__VAULT_VIEW !== "split") return;
        syncLock = true;
        ratioScroll(pv, ed);
        requestAnimationFrame(function() {{ syncLock = false; }});
      }});
    }})();

    document.getElementById("preview").addEventListener("click", function(ev) {{
      const a = ev.target.closest("a");
      if (!a) return;
      if (a.classList && a.classList.contains("wikilink")) {{
        ev.preventDefault();
        const rel = a.getAttribute("data-rel");
        if (rel) openOrFocusTab(rel);
        return;
      }}
      const href = (a.getAttribute("href") || "").trim();
      if (!href) return;
      if (/^https?:\\/\\//i.test(href) || /^mailto:/i.test(href)) {{
        ev.preventDefault();
        if (window.pywry && window.pywry.emit) {{
          window.pywry.emit("vault:open-external", {{ url: href }});
        }}
      }}
    }});

    document.addEventListener("click", function(ev) {{
      const a = ev.target.closest("#outlinePanel a.outline-jump");
      if (!a) return;
      ev.preventDefault();
      const lineNo = parseInt(a.getAttribute("data-line") || "0", 10);
      const ta = document.getElementById("editor");
      const lines = ta.value.split("\\n");
      let pos = 0;
      for (let i = 0; i < lineNo && i < lines.length; i++) pos += lines[i].length + 1;
      ta.focus();
      ta.selectionStart = ta.selectionEnd = pos;
      const lh = 22;
      ta.scrollTop = Math.max(0, (lineNo - 3) * lh);
      scrollPreviewToLine(lineNo);
    }});

    function initFromServer() {{
      restoreRailCollapsed();
      var tglL = document.getElementById("toggleLeft");
      var tglR = document.getElementById("toggleRight");
      if (tglL) tglL.addEventListener("click", toggleLeftRail);
      if (tglR) tglR.addEventListener("click", toggleRightRail);
      var btnCssX = document.getElementById("btnCssClose");
      var btnCssSv = document.getElementById("btnCssSave");
      var btnCssRs = document.getElementById("btnCssResetHelp");
      if (btnCssX) btnCssX.addEventListener("click", function() {{
        var d = document.getElementById("cssDock");
        if (d) d.classList.remove("open");
      }});
      if (btnCssSv) btnCssSv.addEventListener("click", function() {{
        var v = (document.getElementById("customCssEditor") || {{}}).value || "";
        if (window.pywry && window.pywry.emit) window.pywry.emit("vault:save-custom-css", {{ css: v }});
      }});
      if (btnCssRs) btnCssRs.addEventListener("click", function() {{
        var d = typeof window.__DEFAULT_USER_CSS === "string" ? window.__DEFAULT_USER_CSS : "";
        window.__vaultSetUserCssLayer(d);
      }});
      if (typeof window.__USER_CSS_INITIAL === "string") {{
        window.__vaultSetUserCssLayer(window.__USER_CSS_INITIAL);
      }}
      window.__vaultSetRightRail({props_json}, {outline_json});
      const rel = window.__VAULT_ACTIVE;
      const text = {initial_json};
      if (rel) {{
        window.__TABS = [{{ rel: rel, title: rel.split("/").pop(), text: text, dirty: false }}];
        window.__activeTab = 0;
        document.getElementById("editor").value = text;
      }} else {{
        window.__TABS = [];
        document.getElementById("editor").value = "";
        document.getElementById("preview").innerHTML = "<p class='props-empty'>从左侧选择 Markdown 文件。</p>";
      }}
      buildFileList("");
      renderTabs();
      schedulePreview();
    }}
    if (document.readyState === "loading") {{
      document.addEventListener("DOMContentLoaded", initFromServer);
    }} else {{
      initFromServer();
    }}
    window.addEventListener("load", function() {{
      setTimeout(function() {{ window.__vaultTypeset && window.__vaultTypeset(true); }}, 300);
    }});

    window.__vaultApplyLoad = function(rel, text) {{
      rel = relFromAbs(rel);
      let idx = window.__TABS.findIndex(function(t) {{ return t.rel === rel; }});
      if (idx < 0) {{
        window.__TABS.push({{ rel: rel, title: rel.split("/").pop(), text: text, dirty: false }});
        idx = window.__TABS.length - 1;
      }} else {{
        window.__TABS[idx].text = text;
        window.__TABS[idx].dirty = false;
      }}
      window.__activeTab = idx;
      document.getElementById("editor").value = text;
      buildFileList(document.getElementById("fileFilter").value);
      renderTabs();
      schedulePreview();
    }};
  </script>
</body>
</html>"""
