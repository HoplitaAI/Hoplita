#!/usr/bin/env python3

import configparser
import json
import html as _h
import re

import threading

from PyQt6 import sip
from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QFont, QKeySequence, QShortcut

import kit
import settings_parts as SP
from side_nav import NavRow, icon_url
from PyQt6.QtWidgets import (QMessageBox, QCheckBox, QComboBox, QDialog,
                             QFormLayout, QFrame, QHBoxLayout, QLabel,
                             QLineEdit, QPlainTextEdit, QPushButton, QScrollArea,
                             QSpinBox, QStackedWidget, QTabWidget, QVBoxLayout, QWidget)

CHAT_TAB = [
    ("CHAT", "agentic_max_iterations", "int", (1, 5000)),
    ("CHAT", "client_tool_timeout", "int", (60, 21600)),
    ("CHAT", "max_threads", "int", (1, 64)),
    ("CHAT", "fence_by_default", "bool", None),
    ("CHAT", "fence_hide", "str", None),
    ("CHAT", "timeout", "int", (5, 36000)),
    ("CHAT", "max_tokens", "int", (256, 400000)),
    ("CHAT", "context_length", "int", (0, 4000000)),
    ("CHAT", "history_transcript", "bool", None),
    ("CHAT", "session_inject_context", "bool", None),
    ("CHAT", "compact_threshold", "float", (0.1, 0.99)),
    ("CHAT", "compact_keep_recent", "int", (1, 100)),
    ("CHAT", "compact_ahead", "bool", None),
    ("CHAT", "compact_timeout", "int", (0, 86400)),
    ("AGENTIC", "tool_result_max_chars", "int", (1000, 400000)),
    ("AGENTIC", "defer_tool_schemas", "bool", None),
    ("AGENTIC", "hot_tools", "int", (0, 200)),
    ("CHAT", "qa_review", "choice", ["auto", "always", "off"]),
    ("CHAT", "qa_max_rounds", "int", (1, 5)),
    ("CHAT", "qa_budget_chars", "int", (2000, 400000)),
]

PLANS_TAB = [
    ("CHAT", "plan_approval", "choice", ["always", "auto", "off"]),
    ("CHAT", "plan_auto_limit", "int", (0, 50)),
    ("CHAT", "plan_ack_timeout", "int", (30, 86400)),
    ("CHAT", "plan_max_expansions", "int", (0, 10)),
    ("CHAT", "plan_max_subtasks", "int", (1, 60)),
    ("CHAT", "subtask_timeout", "int", (0, 86400)),
    ("CHAT", "multi_max_parallel", "int", (1, 32)),
    ("CHAT", "multi_max_retries", "int", (0, 10)),
    ("CHAT", "escalate_on_stall", "bool", None),
    ("CHAT", "council_max_rounds", "int", (1, 10)),
    ("CHAT", "council_gate_timeout", "int", (30, 86400)),
]

WEB_TAB = [
    ("BROWSER", "headless", "bool", None),
    ("BROWSER", "use_vision", "choice", ["auto", "true", "false"]),
    ("BROWSER", "structured_output", "choice", ["auto", "force", "off"]),
    ("BROWSER", "flash_mode", "choice", ["auto", "true", "false"]),
    ("BROWSER", "max_steps_default", "int", (1, 200)),
    ("BROWSER", "use_thinking", "choice", ["", "true", "false"]),
    ("BROWSER", "user_agent", "str", None),
    ("CRAWL4AI", "max_depth", "int", (0, 5)),
    ("CRAWL4AI", "max_pages", "int", (1, 500)),
    ("CRAWL4AI", "max_urls", "int", (0, 500)),
    ("CRAWL4AI", "timeout", "int", (5, 600)),
    ("RAG", "search_k", "int", (1, 50)),
    ("RAG", "min_similarity_score", "float", (0.0, 1.0)),
    ("RAG", "chunk_size", "int", (5, 2000)),
    ("RAG", "chunk_overlap", "int", (0, 500)),
    ("RAG", "max_chunk_chars", "int", (200, 32000)),
]

HANDS_TAB = [
    ("HANDS", "remote_model", "choice", ["ask", "allow", "deny"]),
    ("HANDS", "local_hosts", "str", None),
    ("HANDS", "verify", "bool", None),
    ("HANDS", "action_delay", "float", (0.0, 10.0)),
    ("HANDS", "screenshot_max_width", "int", (320, 4096)),
    ("HANDS", "consent_timeout", "int", (10, 3600)),
    ("HANDS", "op_timeout", "int", (5, 600)),
    ("HANDS", "pixel_backend", "choice", ["auto", "x11", "portal", "wayland"]),
]

MEMORY_TAB = [
    ("LESSONS", "enabled", "bool", None),
    ("LESSONS", "extract_on_feedback", "bool", None),
    ("LESSONS", "inject_on_chat", "bool", None),
    ("SKILLS", "ask_which", "bool", None),
    ("REVIEW", "enabled", "bool", None),
    ("REVIEW", "max_iterations", "int", (1, 200)),
    ("MEMORY", "auto_review", "bool", None),
    ("MEMORY", "review_every_hours", "int", (1, 8760)),
    ("MEMORY", "review_facts", "int", (0, 1000)),
]

APP_TAB = [
    ("APP", "language", "choice", ["en", "es"]),
    ("APP", "effects", "bool", None),
    ("APP", "hoplite", "choice", ["alive", "still", "off"]),
    ("APP", "ask_key", "str", None),
    ("APP", "board_key", "str", None),
    ("APP", "log_tools_to_notes", "bool", None),
    ("APP", "quit_stops_mcp", "bool", None),
    ("MCP", "url", "str", None),
    ("MCP", "sync_on_boot", "bool", None),
    ("MCP", "sync_every_min", "int", (0, 1440)),
]

IMAGE_SPEC = [
    ("IMAGE", "base_url", "str", None),
    ("IMAGE", "model", "str", None),
    ("IMAGE", "api_key", "pwd", None),
    ("IMAGE", "size", "str", None),
    ("IMAGE", "timeout", "int", (30, 3600)),
]

SEARCH = [
    ("SEARCH", "provider", "choice",
     ["perplexity", "firecrawl", "exa", "tavily"]),
    ("PERPLEXITY", "api_key", "pwd", None),
    ("PERPLEXITY", "model", "str", None),
    ("PERPLEXITY", "url", "str", None),
    ("FIRECRAWL", "api_key", "pwd", None),
    ("FIRECRAWL", "url", "str", None),
    ("FIRECRAWL", "limit", "int", (1, 100)),
    ("FIRECRAWL", "max_chars", "int", (0, 200000)),
    ("EXA", "api_key", "pwd", None),
    ("EXA", "url", "str", None),
    ("EXA", "mode", "choice", ["search", "answer"]),
    ("EXA", "type", "choice", ["auto", "neural", "keyword", "fast"]),
    ("EXA", "limit", "int", (1, 100)),
    ("EXA", "max_chars", "int", (0, 200000)),
    ("TAVILY", "api_key", "pwd", None),
    ("TAVILY", "url", "str", None),
    ("TAVILY", "depth", "choice", ["basic", "advanced"]),
    ("TAVILY", "limit", "int", (1, 100)),
    ("TAVILY", "include_answer", "bool", None),
]

ALL_SPECS = CHAT_TAB + PLANS_TAB + WEB_TAB + SEARCH + HANDS_TAB + MEMORY_TAB + APP_TAB + IMAGE_SPEC

HIDDEN_KEYS = {("RAG", "base_url"), ("RAG", "api_key"), ("RAG", "model")}
HIDDEN_SECTIONS = ("API",)

TEMPLATE_PLACEHOLDER_MODELS = ("tu-modelo", "your-model")

ROLES = [
    ("BROWSER", "model", "turn"),
    ("BROWSER", "fallback_model", "none"),
    ("MEMORY", "model", "base"),
    ("CHAT", "planner_model", "turn"),
    ("CHAT", "qa_model", "turn"),
    ("CHAT", "escalate_model", "auto"),
    ("CHAT", "vision_model", "seeing"),
    ("REVIEW", "model", "base"),
    ("REVIEW", "rehearse_model", "base"),
]
ROLE_ENDPOINT_SECTIONS = ("BROWSER", "MEMORY")
ROLE_KEYS = ({(sec, opt) for sec, opt, _d in ROLES}
             | {(sec, k) for sec in ROLE_ENDPOINT_SECTIONS for k in ("base_url", "api_key")}
             | {("CHAT", "auto_route_models"), ("CHAT", "vision")} | HIDDEN_KEYS)

OWN_CHAT = ("CHAT", "AGENTIC")
OWN_WEB = ("BROWSER", "CRAWL4AI", "RAG")
OWN_SEARCH = ("SEARCH", "PERPLEXITY", "FIRECRAWL", "EXA", "TAVILY")
OWN_HANDS = ("HANDS",)
OWN_MEMORY = ("LESSONS", "SKILLS", "MEMORY", "REVIEW")
OWN_APP = ("APP", "MCP")
OWN_ALL = (set(OWN_CHAT) | set(OWN_WEB) | set(OWN_SEARCH) | set(OWN_HANDS)
           | set(OWN_MEMORY) | set(OWN_APP) | {"IMAGE"} | set(HIDDEN_SECTIONS))


DEFAULTS = {
    ("APP", "language"): "en",
    ("APP", "effects"): "true",
    ("APP", "hoplite"): "alive",
    ("APP", "ask_key"): "ctrl+alt+j",
    ("APP", "board_key"): "",
    ("APP", "quit_stops_mcp"): "true",
    ("REVIEW", "enabled"): "true",
    ("REVIEW", "max_iterations"): "12",
    ("MEMORY", "auto_review"): "true",
    ("MEMORY", "review_every_hours"): "168",
    ("MEMORY", "review_facts"): "0",
    ("AGENTIC", "defer_tool_schemas"): "true",
    ("AGENTIC", "hot_tools"): "12",
    ("APP", "log_tools_to_notes"): "true",
    ("MCP", "url"): "http://127.0.0.1:9077",
    ("MCP", "sync_on_boot"): "false",
    ("MCP", "sync_every_min"): "15",
    ("SEARCH", "provider"): "perplexity",
    ("PERPLEXITY", "model"): "sonar-pro",
    ("PERPLEXITY", "url"): "https://api.perplexity.ai",
    ("FIRECRAWL", "url"): "https://api.firecrawl.dev",
    ("CHAT", "escalate_on_stall"): "true",
    ("CHAT", "subtask_timeout"): "1800",
    ("RAG", "max_chunk_chars"): "1600",
    ("SKILLS", "ask_which"): "true",
    ("IMAGE", "size"): "1024x1024",
    ("IMAGE", "timeout"): "300",
    ("HANDS", "remote_model"): "ask",
    ("HANDS", "verify"): "true",
    ("HANDS", "action_delay"): "0.4",
    ("HANDS", "screenshot_max_width"): "1280",
    ("HANDS", "consent_timeout"): "300",
    ("HANDS", "op_timeout"): "45",
    ("HANDS", "local_hosts"): "",
    ("HANDS", "pixel_backend"): "auto",
    ("CHAT", "auto_route_models"): "true",
    ("CHAT", "session_inject_context"): "true",
    ("CHAT", "vision"): "false",
    ("CHAT", "max_tokens"): "32768",
    ("CHAT", "client_tool_timeout"): "3600",
    ("CHAT", "max_threads"): "8",
    ("CHAT", "fence_by_default"): "false",
    ("CHAT", "qa_review"): "off",
    ("CHAT", "history_transcript"): "true",
    ("CHAT", "plan_approval"): "always",
    ("CHAT", "plan_auto_limit"): "3",
    ("CHAT", "qa_max_rounds"): "2",
    ("CHAT", "qa_budget_chars"): "40000",
    ("AGENTIC", "tool_result_max_chars"): "8000",
    ("CHAT", "plan_ack_timeout"): "900",
    ("CHAT", "plan_max_expansions"): "2",
    ("CHAT", "plan_max_subtasks"): "12",
    ("CHAT", "agentic_max_iterations"): "8",
    ("CHAT", "compact_threshold"): "0.85",
    ("CHAT", "compact_keep_recent"): "6",
    ("CHAT", "compact_ahead"): "true",
    ("CHAT", "compact_timeout"): "0",
    ("CHAT", "multi_max_parallel"): "4",
    ("CHAT", "multi_max_retries"): "2",
    ("CHAT", "council_max_rounds"): "4",
    ("CHAT", "council_gate_timeout"): "900",
    ("CHAT", "timeout"): "120",
    ("LESSONS", "enabled"): "true",
    ("LESSONS", "extract_on_feedback"): "true",
    ("LESSONS", "inject_on_chat"): "true",
    ("RAG", "search_k"): "5",
    ("RAG", "min_similarity_score"): "0.18",
    ("RAG", "chunk_size"): "200",
    ("RAG", "chunk_overlap"): "50",
    ("BROWSER", "headless"): "false",
    ("BROWSER", "flash_mode"): "auto",
    ("BROWSER", "structured_output"): "auto",
    ("BROWSER", "max_steps_default"): "30",
    ("BROWSER", "use_vision"): "auto",
    ("FIRECRAWL", "limit"): "5",
    ("FIRECRAWL", "max_chars"): "0",
    ("EXA", "url"): "https://api.exa.ai",
    ("EXA", "mode"): "search",
    ("EXA", "type"): "auto",
    ("EXA", "limit"): "5",
    ("EXA", "max_chars"): "0",
    ("TAVILY", "url"): "https://api.tavily.com",
    ("TAVILY", "depth"): "basic",
    ("TAVILY", "limit"): "5",
    ("TAVILY", "include_answer"): "true",
    ("CRAWL4AI", "max_depth"): "0",
    ("CRAWL4AI", "max_pages"): "10",
    ("CRAWL4AI", "max_urls"): "10",
    ("CRAWL4AI", "timeout"): "60",
}

def left_form(form):
    form.setFormAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows)
    return form


MODEL_FIELDS = [("model", "str"), ("base_url", "str"), ("api_key", "pwd"),
                ("context_length", "int"), ("profile", "str"),
                ("vision", "tri"), ("council", "bool"), ("extra_body", "str"),
                ("lend", "flag"), ("via", "ro")]


def _keep_inline_comment(old_line, new_line):
    m = re.search(r"\s+([;#].*)$", old_line)
    return f"{new_line}   {m.group(1)}" if m else new_line


def _REDIRECT():
    import hoplita_mcp_remote as _rm
    return _rm.REDIRECT_URI


from hoplita_llmcfg import (set_value, del_key, del_section,
                            _scan, _is_header, repair_ini, ini_encoding)


def ini_problem(text):
    import hoplita_llmcfg
    return hoplita_llmcfg.ini_problem(text)


_USAGE_COLORS = ("#38bdf8", "#34d399", "#fbbf24", "#a78bfa",
                 "#f87171", "#22d3ee", "#fb923c", "#e879f9")


def _fmt(n):
    return f"{int(n):,}".replace(",", ".")


def _usage_name(r):
    name = (r.get("name") or "").strip()
    sent = (r.get("sent") or "").strip()
    if not sent and "/" not in (r.get("model") or "") and "\\" not in (r.get("model") or ""):
        sent = (r.get("model") or "").strip()
    if name and sent and sent.lower() != name.lower():
        return f"{name} · {sent}"
    if name or sent:
        return name or sent
    m = (r.get("model") or "?").replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
    return re.sub(r"\.(gguf|bin|safetensors)$", "", m, flags=re.I) or "?"


def usage_html(d, t):
    rows = d.get("models") or []
    total = int(d.get("total") or 0)
    since = (d.get("since") or "")[:16].replace("T", " ")
    css = """<!DOCTYPE html><html><head><meta charset="utf-8"><style>
  html,body{margin:0;padding:14px;background:#070c0d;color:#e9efee;
    font-family:-apple-system,'Segoe UI',Roboto,sans-serif;}
  *{box-sizing:border-box;}
  .tiles{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-bottom:12px;}
  .tile{background:#0e171a;border:1px solid #1d2f36;border-radius:12px;
    padding:10px 14px;}
  .tile .v{font-size:20px;font-weight:700;color:#f1f5f9;}
  .tile .k{font-size:12px;color:#e6edf7;margin-top:2px;}
  .grid{display:grid;grid-template-columns:280px 1fr;gap:10px;}
  .card{background:#0e171a;border:1px solid #1d2f36;border-radius:12px;padding:14px;}
  .card h3{margin:0 0 10px;font-size:12px;color:#e6edf7;font-weight:600;
    text-transform:uppercase;letter-spacing:.5px;}
  .donutwrap{display:flex;align-items:center;gap:14px;flex-direction:column;}
  .donut{width:170px;height:170px;border-radius:50%;position:relative;}
  .donut::after{content:attr(data-total);position:absolute;inset:26px;
    background:#0e171a;border-radius:50%;display:flex;align-items:center;
    justify-content:center;font-size:16px;font-weight:700;color:#f1f5f9;}
  .leg{width:100%;font-size:12px;}
  .leg div{display:flex;align-items:center;gap:7px;margin:3px 0;}
  .dot{width:10px;height:10px;border-radius:4px;flex:none;}
  .leg .pc{margin-left:auto;color:#a9b6b5;}
  .bar-row{display:grid;grid-template-columns:150px 1fr 90px;gap:8px;
    align-items:center;margin:7px 0;font-size:12px;}
  .bar-name{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;color:#d3dcdb;}
  .bar{height:16px;border-radius:4px;background:#070c0d;overflow:hidden;
    display:flex;}
  .bar .in{height:100%;}
  .bar .out{height:100%;opacity:.45;}
  .bar-tot{text-align:right;color:#a9b6b5;font-variant-numeric:tabular-nums;}
  table{width:100%;border-collapse:collapse;margin-top:2px;font-size:12px;}
  th,td{padding:6px 10px;text-align:right;border-bottom:1px solid #1d2f36;
    font-variant-numeric:tabular-nums;}
  th:first-child,td:first-child{text-align:left;}
  th{color:#a9b6b5;font-weight:600;}
  .tl-head{display:flex;align-items:center;gap:6px;margin-bottom:10px;}
  .tl-head h3{margin:0;flex:1;}
  .tl-btn{background:#070c0d;color:#a9b6b5;border:1px solid #1d2f36;
    border-radius:8px;padding:3px 12px;font-size:12px;cursor:pointer;}
  .tl-btn.on{background:#2a4049;color:#e9efee;border-color:#eecb88;}
  .tl{display:flex;align-items:flex-end;gap:4px;height:170px;
    padding-top:16px;}
  .tl .col{flex:1;display:flex;flex-direction:column-reverse;min-width:6px;
    height:100%;justify-content:flex-start;position:relative;}
  .tl .seg{width:100%;}
  .tl .col:hover{filter:brightness(1.25);}
  .tl-x{display:flex;gap:4px;font-size:12px;color:#e6edf7;margin-top:4px;}
  .tl-x div{flex:1;text-align:center;overflow:hidden;white-space:nowrap;}
  .tl-top{position:absolute;top:-15px;width:100%;text-align:center;
    font-size:12px;color:#e6edf7;}
  .empty{display:flex;flex-direction:column;align-items:center;
    justify-content:center;height:60vh;color:#8a9898;text-align:center;}
  .empty .big{font-size:44px;margin-bottom:10px;}
  .note{font-size:12px;color:#e6edf7;margin-top:10px;}
  .inkey{display:inline-block;width:9px;height:9px;border-radius:2px;
    background:#38bdf8;margin-right:4px;}
  .outkey{display:inline-block;width:9px;height:9px;border-radius:2px;
    background:#38bdf8;opacity:.45;margin-right:4px;}
</style></head><body>"""
    if not rows:
        return (css + f"""<div class="empty"><div class="big">📊</div>
<h3>{t('cfg.usage_empty')}</h3></div></body></html>""")

    calls = sum(int(r.get("calls") or 0) for r in rows)
    tiles = f"""<div class="tiles">
  <div class="tile"><div class="v">{_fmt(total)}</div><div class="k">{t('cfg.usage_total')} (tokens)</div></div>
  <div class="tile"><div class="v">{_fmt(calls)}</div><div class="k">{t('cfg.usage_calls')}</div></div>
  <div class="tile"><div class="v">{len(rows)}</div><div class="k">{t('cfg.usage_models')}</div></div>
  <div class="tile"><div class="v" style="font-size:16px;">{since or "—"}</div><div class="k">{t('cfg.usage_since_k')}</div></div>
</div>"""

    stops, legend, acc = [], [], 0.0
    for i, r in enumerate(rows):
        c = _USAGE_COLORS[i % len(_USAGE_COLORS)]
        share = (100.0 * int(r.get("total") or 0) / total) if total else 0.0
        stops.append(f"{c} {acc:.2f}% {acc + share:.2f}%")
        acc += share
        legend.append(
            f'<div><span class="dot" style="background:{c}"></span>'
            f'<span title="{_h.escape(r.get("model") or "")}">{_h.escape(_usage_name(r))}</span>'
            f'<span class="pc">{share:.0f}% · {_fmt(r.get("total") or 0)}</span></div>')
    _short = _fmt(total) if total < 1_000_000 else f"{total/1e6:.2f}M"
    donut = f"""<div class="card"><h3>{t('cfg.usage_share')}</h3>
<div class="donutwrap">
  <div class="donut" data-total="{_short}"
       style="background:conic-gradient({', '.join(stops)});"></div>
  <div class="leg">{''.join(legend)}</div>
</div></div>"""

    top = max(int(r.get("total") or 1) for r in rows)
    bars = []
    for i, r in enumerate(rows):
        c = _USAGE_COLORS[i % len(_USAGE_COLORS)]
        w_in = 100.0 * int(r.get("prompt") or 0) / top
        w_out = 100.0 * int(r.get("completion") or 0) / top
        bars.append(
            f'<div class="bar-row"><div class="bar-name" title="{_h.escape(r.get("model") or "")}">{_h.escape(_usage_name(r))}</div>'
            f'<div class="bar"><div class="in" style="width:{w_in:.1f}%;background:{c}"></div>'
            f'<div class="out" style="width:{w_out:.1f}%;background:{c}"></div></div>'
            f'<div class="bar-tot">{_fmt(r.get("total") or 0)}</div></div>')
    barcard = f"""<div class="card"><h3>{t('cfg.usage_inout')}</h3>
{''.join(bars)}
<div class="note"><span class="inkey"></span>{t('cfg.usage_in')} &nbsp;
<span class="outkey"></span>{t('cfg.usage_out')}</div></div>"""

    days = d.get("days") or []
    model_color = {r.get("model"): _USAGE_COLORS[i % len(_USAGE_COLORS)]
                   for i, r in enumerate(rows)}
    timeline = ""
    if days:
        payload = json.dumps({"days": days, "colors": model_color,
                              "names": {r.get("model"): _usage_name(r) for r in rows}},
                             ensure_ascii=False)
        timeline = f"""<div class="card" style="margin-top:10px;">
<div class="tl-head"><h3>{t('cfg.usage_timeline')}</h3>
  <button class="tl-btn on" data-g="day">{t('cfg.usage_by_day')}</button>
  <button class="tl-btn" data-g="week">{t('cfg.usage_by_week')}</button>
  <button class="tl-btn" data-g="month">{t('cfg.usage_by_month')}</button>
</div>
<div class="tl" id="tl"></div><div class="tl-x" id="tlx"></div>
<script>
const DATA = {payload};
const NSHOW = {{day: 31, week: 26, month: 12}};
function keyOf(day, g) {{
  if (g === "day") return day;
  if (g === "month") return day.slice(0, 7);
  const dt = new Date(day + "T00:00:00");
  dt.setDate(dt.getDate() - ((dt.getDay() + 6) % 7));
  return dt.toISOString().slice(0, 10);
}}
function label(k, g) {{
  if (g === "month") return k;
  return k.slice(5);
}}
function fmt(n) {{
  return n.toLocaleString("de-DE");
}}
function draw(g) {{
  const buckets = {{}};
  for (const r of DATA.days) {{
    const k = keyOf(r.day, g);
    (buckets[k] = buckets[k] || {{}})[r.model] =
        (buckets[k][r.model] || 0) + r.total;
  }}
  const keys = Object.keys(buckets).sort().slice(-NSHOW[g]);
  const top = Math.max(1, ...keys.map(
      k => Object.values(buckets[k]).reduce((a, b) => a + b, 0)));
  const tl = document.getElementById("tl"), tlx = document.getElementById("tlx");
  tl.innerHTML = ""; tlx.innerHTML = "";
  for (const k of keys) {{
    const col = document.createElement("div"); col.className = "col";
    let tot = 0;
    for (const [m, v] of Object.entries(buckets[k])) {{
      const seg = document.createElement("div"); seg.className = "seg";
      seg.style.height = (100 * v / top) + "%";
      seg.style.background = DATA.colors[m] || "#8a9898";
      seg.title = (DATA.names[m] || m) + ": " + fmt(v);
      col.appendChild(seg); tot += v;
    }}
    col.title = k + " — " + fmt(tot);
    if (keys.length <= 16) {{
      const cap = document.createElement("div"); cap.className = "tl-top";
      cap.textContent = tot >= 1e6 ? (tot / 1e6).toFixed(1) + "M"
                       : tot >= 1e3 ? Math.round(tot / 1e3) + "k" : tot;
      col.appendChild(cap);
    }}
    tl.appendChild(col);
    const x = document.createElement("div");
    x.textContent = keys.length <= 20 ? label(k, g) : "";
    tlx.appendChild(x);
  }}
}}
for (const b of document.querySelectorAll(".tl-btn")) {{
  b.onclick = () => {{
    document.querySelectorAll(".tl-btn").forEach(x => x.classList.remove("on"));
    b.classList.add("on"); draw(b.dataset.g);
  }};
}}
draw("day");
</script></div>"""

    trs = "".join(
        f"<tr><td title=\"{_h.escape(r.get('model') or '')}\">{_h.escape(_usage_name(r))}</td><td>{_fmt(r.get('calls') or 0)}</td>"
        f"<td>{_fmt(r.get('prompt') or 0)}</td><td>{_fmt(r.get('completion') or 0)}</td>"
        f"<td>{_fmt(r.get('total') or 0)}</td></tr>" for r in rows)
    table = f"""<div class="card" style="margin-top:10px;"><h3>{t('cfg.usage_exact')}</h3>
<table><tr><th>{t('cfg.usage_model')}</th><th>{t('cfg.usage_calls')}</th>
<th>{t('cfg.usage_in')}</th><th>{t('cfg.usage_out')}</th><th>{t('cfg.usage_total')}</th></tr>
{trs}</table>
<div class="note">{t('cfg.usage_since', when=since) if since else t('cfg.usage_never')}</div></div>"""

    return (css + tiles + f'<div class="grid">{donut}{barcard}</div>'
            + timeline + table + "</body></html>")


class UsageWidget(QWidget):

    def __init__(self, t, mcp_url, parent=None):
        super().__init__(parent)
        self._t = t
        self._mcp = (mcp_url or "").rstrip("/")
        self._view = None
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        try:
            from PyQt6.QtWebEngineWidgets import QWebEngineView
            self._view = QWebEngineView()
            self._view.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
            v.addWidget(self._view, 1)
        except Exception:
            self._box = QPlainTextEdit()
            self._box.setReadOnly(True)
            self._box.setFont(QFont("Monospace", 11))
            v.addWidget(self._box, 1)
        row = QHBoxLayout()
        row.setContentsMargins(8, 4, 8, 6)
        b = QPushButton(t("btn.reload"))
        b.clicked.connect(self.load)
        row.addWidget(b)
        rst = QPushButton(t("cfg.usage_reset"))
        rst.setStyleSheet("QPushButton { background:#3f2d1d; color:#fed7aa; "
                          "border:1px solid #b45309; border-radius:8px; "
                          "padding:4px 12px; }")
        rst.clicked.connect(self._reset)
        row.addWidget(rst)
        row.addStretch(1)
        v.addLayout(row)
        self.load()

    def _show(self, data=None, error=""):
        t = self._t
        if self._view is not None:
            if error:
                self._view.setHtml(usage_html({"models": []}, t)
                                   .replace("📊", "❌")
                                   .replace(t("cfg.usage_empty"), error))
            else:
                self._view.setHtml(usage_html(data or {}, t))
            return
        if error:
            self._box.setPlainText(error)
            return
        rows = (data or {}).get("models") or []
        if not rows:
            self._box.setPlainText(t("cfg.usage_empty"))
            return
        head = f"{t('cfg.usage_model'):36} {t('cfg.usage_calls'):>8} " \
               f"{t('cfg.usage_in'):>12} {t('cfg.usage_out'):>12} " \
               f"{t('cfg.usage_total'):>12}"
        lines = [head, "─" * len(head)]
        for r in rows:
            lines.append(f"{_usage_name(r)[:36]:36} "
                         f"{_fmt(r.get('calls') or 0):>8} {_fmt(r.get('prompt') or 0):>12} "
                         f"{_fmt(r.get('completion') or 0):>12} {_fmt(r.get('total') or 0):>12}")
        lines.append(f"{t('cfg.usage_sum'):36} {'':>8} {'':>12} {'':>12} "
                     f"{_fmt((data or {}).get('total') or 0):>12}")
        self._box.setPlainText("\n".join(lines))

    def load(self):
        t = self._t
        if not self._mcp:
            self._show(error=t("tools.mcp_unavailable"))
            return
        try:
            import requests as _rq
            d = _rq.get(f"{self._mcp}/stats/tokens", timeout=5).json()
        except Exception as e:
            self._show(error=t("tools.mcp_unavailable") + f" — {e}")
            return
        self._show(data=d)

    def _reset(self):
        t = self._t
        from PyQt6.QtWidgets import QMessageBox
        if QMessageBox.question(
                self, t("cfg.tab_usage"), t("cfg.usage_reset_confirm"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        if self._mcp:
            try:
                import requests as _rq
                _rq.post(f"{self._mcp}/stats/tokens/reset", timeout=5)
            except Exception:
                pass
        self.load()


class VaultPasswordDialog(QDialog):

    _done = pyqtSignal(dict)

    def __init__(self, parent, t, mcp_url, change_fn=None):
        super().__init__(parent)
        import hoplita_passwd
        self._t = t
        self._mcp = mcp_url
        self._change = change_fn or hoplita_passwd.change
        self._explain = hoplita_passwd.explain
        self._outcome = hoplita_passwd.outcome
        self.result_info = None
        self.setWindowTitle(t("vault.dlg_title"))
        self.setModal(True)
        self.setMinimumWidth(480)
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(10)
        note = QLabel(t("cfg.vault_note"))
        note.setWordWrap(True)
        v.addWidget(note)
        form = QFormLayout()
        form.setSpacing(8)
        self.current = QLineEdit()
        self.new = QLineEdit()
        self.again = QLineEdit()
        for f in (self.current, self.new, self.again):
            f.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow(t("vault.current"), self.current)
        form.addRow(t("vault.new"), self.new)
        form.addRow(t("vault.again"), self.again)
        v.addLayout(form)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        v.addWidget(self.status)
        row = QHBoxLayout()
        row.addStretch(1)
        self.cancel = QPushButton(t("btn.cancel"))
        self.cancel.clicked.connect(self.reject)
        self.go = QPushButton(t("vault.btn_change"))
        self.cancel.setAutoDefault(False)
        self.go.setAutoDefault(False)
        self.go.setDefault(True)
        self.go.clicked.connect(self._go)
        row.addWidget(self.cancel)
        row.addWidget(self.go)
        v.addLayout(row)
        self._done.connect(self._finished)

    def _say(self, text, color="#e6edf7"):
        self.status.setStyleSheet(f"color:{color}; font-size:12px;")
        self.status.setText(text)

    def _go(self):
        current, new = self.current.text(), self.new.text()
        if new != self.again.text():
            self._say(self._t("vault.mismatch"), "#fbbf24")
            return
        if not new:
            self._say(self._t("vault.err_empty"), "#fbbf24")
            return
        if new == current:
            self._say(self._t("vault.err_same"), "#fbbf24")
            return
        for w in (self.current, self.new, self.again, self.go):
            w.setEnabled(False)
        self._say(self._t("vault.working"))
        threading.Thread(target=lambda: self._done.emit(
            self._change(self._mcp, current, new) or {}), daemon=True).start()

    def _finished(self, r):
        self.result_info = r
        if r.get("ok"):
            self._say("\n\n".join(self._outcome(r, self._t)), "#4ade80")
            self.go.hide()
            self.cancel.setText(self._t("btn.close"))
            self.cancel.setDefault(True)
            self.adjustSize()
            return
        self._say(self._explain(r, self._t, self._mcp), "#f87171")
        for w in (self.current, self.new, self.again, self.go):
            w.setEnabled(True)
        self.go.setDefault(True)
        self.adjustSize()


SUBJECTS = [("models", "cfg.tab_models", "model"), ("chat", "cfg.tab_chat", "tab_chat"),
            ("plans", "cfg.tab_plans", "code_board"), ("web", "cfg.tab_web", "globe"),
            ("search", "cfg.tab_search", "search"), ("hands", "cfg.tab_hands", "pointer"),
            ("memory", "cfg.tab_memory", "tab_memory"), ("app", "cfg.tab_app", "config"),
            ("mcp", "cfg.tab_mcpservers", "plug"), ("others", "cfg.tab_others", "strip_more"),
            ("raw", "cfg.tab_raw", "file")]
OWNED = {"chat": OWN_CHAT, "web": OWN_WEB, "search": OWN_SEARCH, "hands": OWN_HANDS,
         "memory": OWN_MEMORY, "app": OWN_APP}
WIDEST = 780


def page_css():
    return f"""
        QWidget {{ background:transparent; }}
        #settingsPage, #setscroll, #setinner {{ background:{kit.BG}; }}
        #setside {{ background:{kit.BG}; border-right:1px solid {kit.LINE}; }}
        QLineEdit, QComboBox, QAbstractSpinBox, QPlainTextEdit {{
            background:{kit.RAISED}; color:{kit.INK}; border:1px solid {kit.LINE2};
            border-radius:8px; padding:0 10px; min-height:30px; font-size:13px;
            selection-background-color:#3a4d3f; }}
        QLineEdit:hover, QComboBox:hover, QAbstractSpinBox:hover {{ border-color:{kit.LINE3}; }}
        QLineEdit:focus, QComboBox:focus, QAbstractSpinBox:focus, QPlainTextEdit:focus {{
            border-color:{kit.ACC}; }}
        QLineEdit:read-only {{ background:transparent; }}
        QComboBox::drop-down {{ border:none; width:26px; }}
        QComboBox::down-arrow {{ image:{icon_url('arrow_down.svg')}; width:12px; height:12px; }}
        QComboBox QAbstractItemView {{ background:#17262b; color:{kit.INK}; border:1px solid {kit.LINE3};
            selection-background-color:#22343a; selection-color:#ffffff; outline:none; padding:4px; }}
        QComboBox QAbstractItemView::item {{ min-height:28px; padding:0 8px; }}
        QCheckBox {{ color:{kit.INK}; font-size:13px; spacing:8px; }}
        QPlainTextEdit {{ padding:10px; background:{kit.PANEL}; border-radius:12px; }}
        QScrollArea {{ border:none; background:transparent; }}
        QTabWidget::pane {{ border:none; }}
    """


class SettingsPage(QWidget):
    leave = pyqtSignal()
    dirty = pyqtSignal(bool)

    def __init__(self, w, config_path, t, on_saved):
        super().__init__()
        self.w, self._t, self._on_saved, self._path = w, t, on_saved, config_path
        self.setObjectName("settingsPage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(page_css())
        self._root = QVBoxLayout(self)
        self._root.setContentsMargins(0, 0, 0, 0)
        self._body = None
        self._was_dirty = False
        self._guard = SP.WheelGuard(self)
        self._count = SP.soon(self, self._counted)
        self.notice = kit.Notice(self)
        for keys, slot in (("Ctrl+S", self._save), ("Ctrl+F", lambda: self.find.setFocus())):
            sc = QShortcut(QKeySequence(keys), self)
            sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            sc.activated.connect(slot)
        self.build()

    def _read_file(self):
        self._widgets = {}
        self._rows = {}
        self._shown_if = []
        self._model_rows = []
        self._removed_models = []
        self._base_alias = ""
        self._base_row = None
        self._kv_sections = {}
        self._initial = {}
        self._mcp_asked = False
        self._g_change_client = False
        with open(self._path, "r", encoding=ini_encoding(self._path)) as f:
            self._raw = f.read()
        self._repaired, self._repair_notes = False, []
        fixed, notes = repair_ini(self._raw)
        if notes:
            self._raw, self._repaired, self._repair_notes = fixed, True, notes
        self._cp = configparser.ConfigParser(inline_comment_prefixes=(";", "#"),
                                             interpolation=None)
        self._parse_ok, self._parse_err = True, ""
        try:
            self._cp.read_string(self._raw)
        except Exception as e:
            self._parse_ok, self._parse_err = False, str(e)

    def build(self):
        with kit.quiet():
            self._build()

    def _build(self):
        keep = self._place() if self._body is not None else None
        self._read_file()
        old, self._body = self._body, QWidget()
        self._body.hide()
        self._root.addWidget(self._body)
        h = QHBoxLayout(self._body)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        t = self._t
        side = QWidget()
        side.setObjectName("setside")
        side.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        side.setFixedWidth(212)
        self._side = side
        h.addWidget(side)
        right = QVBoxLayout()
        right.setSpacing(0)
        h.addLayout(right, 1)
        self.stack = QStackedWidget()
        right.addWidget(self.stack, 1)
        sv = QVBoxLayout(side)
        sv.setContentsMargins(14, 18, 12, 12)
        sv.setSpacing(1)
        sv.addWidget(kit.label(t("ui.config_button"), 20, kit.INK, 600))
        sv.addSpacing(12)
        self.find = kit.SearchField(t("cfg.search"))
        self.find.textChanged.connect(self._look_for)
        self.find.left.connect(self.leave)
        self.find.down.connect(self._first_found)
        sv.addWidget(self.find)
        sv.addSpacing(10)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().hide()
        self.stack.addWidget(self.tabs)
        self._nav, self._names = [], []
        makers = {"models": self._models_tab, "mcp": self._mcp_tab, "raw": self._raw_tab}
        for name, word, icon in SUBJECTS:
            if not self._parse_ok and name != "raw":
                continue
            page = makers[name]() if name in makers else self._subject(name)
            if page is None:
                continue
            i = self.tabs.addTab(page, t(word))
            row = NavRow(t(word), kit.line_icon(icon, kit.INK2, 16, 2.0))
            row.clicked.connect(lambda _=False, n=i: self._go(n))
            sv.addWidget(row)
            self._nav.append(row)
            self._names.append(name)
        sv.addStretch(1)
        self.tabs.currentChanged.connect(self._went)
        self._found = QWidget()
        self.stack.addWidget(self._found)
        self.bar = SP.SaveBar(t("cfg.discard"), t("cfg.save"), self.build, self._save)
        right.addWidget(self.bar)
        if old is not None:
            old.hide()
            old.deleteLater()
        self._body.show()
        for _what, on, _vals in self._shown_if:
            self._listen(self._widgets[on][0], self._hang)
        self._hang()
        self._listen_all(self._body)
        self._start = self._snapshot()
        self._went(self.tabs.currentIndex())
        if keep:
            self._place(keep)
        self._counted()

    def _place(self, keep=None):
        i = self.tabs.currentIndex()
        bars = {n: p.verticalScrollBar() for n, p in zip(self._names, map(self.tabs.widget, range(
            self.tabs.count()))) if isinstance(p, QScrollArea)}
        folds = [p for p in self.tabs.findChildren(SP.Panel) if p.fold is not None]
        if keep is None:
            return {"on": self._names[i], "at": {n: b.value() for n, b in bars.items()},
                    "folds": {p.title.text() for p in folds if p.fold.isChecked()},
                    "open": {r["name"].text() for r in self._model_rows if r["edit"].isChecked()}}
        for p in folds:
            p.fold.setChecked(p.title.text() in keep["folds"])
        for r in self._model_rows:
            if r["name"].text() in keep["open"]:
                r["edit"].setChecked(True)
        if keep["on"] in self._names:
            self.tabs.setCurrentIndex(self._names.index(keep["on"]))

        def back():
            for n, b in bars.items():
                if not sip.isdeleted(b):
                    b.setValue(keep["at"].get(n, 0))
        QTimer.singleShot(0, back)

    def file_changed(self):
        if not self._changes():
            self.build()

    def _go(self, i):
        self.find.clear()
        self.tabs.setCurrentIndex(i)

    def _went(self, i):
        for n, row in enumerate(self._nav):
            row.set_on(n == i)
        if 0 <= i < len(self._names) and self._names[i] == "mcp" and not self._mcp_asked:
            self._mcp_ask()

    def showEvent(self, ev):
        super().showEvent(ev)
        if self.w is not None:
            QTimer.singleShot(0, lambda: None if sip.isdeleted(self) else self.find.setFocus())

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key.Key_Escape:
            self.leave.emit()
            return
        super().keyPressEvent(ev)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._side.setFixedWidth(212 if self.width() > 760 else 176)

    def _look_for(self, text):
        words = text.lower().split()
        for n, row in enumerate(self._nav):
            row.set_on(not words and n == self.tabs.currentIndex())
        if not words:
            self.stack.setCurrentIndex(0)
            return
        old = self._found
        page, col = self._page()
        self._hits = []
        for full, row in self._rows.items():
            i = next((n for n in range(self.tabs.count())
                      if self.tabs.widget(n).isAncestorOf(row)), None)
            if i is None:
                continue
            sec, key = full.split(".", 1)
            helped = self._t(f"cfg.h.{full}")
            hay = f"{row.name} {row.line} {full} {self.tabs.tabText(i)} {helped}".lower()
            if all(x in hay for x in words):
                first = 0 if all(x in row.name.lower() for x in words) else 1
                self._hits.append((first, len(self._hits), i, row, full))
        self._hits.sort(key=lambda h: h[:2])
        if self._hits:
            panel = SP.Panel(self._t("cfg.found", n=len(self._hits), q=text.strip()))
            for _f, _n, i, row, full in self._hits:
                b = QPushButton()
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.setStyleSheet(f"QPushButton {{ background:transparent; border:none; border-radius:0; "
                                f"min-height:58px; max-height:58px; padding:0; }} "
                                f"QPushButton:hover, QPushButton:focus {{ background:{kit.HOVER}; }}")
                bl = QHBoxLayout(b)
                bl.setContentsMargins(18, 0, 18, 0)
                words_ = QVBoxLayout()
                words_.setSpacing(2)
                words_.addStretch(1)
                words_.addWidget(kit.label(row.name, 14, kit.INK, 500))
                line = kit.label(row.line, 13, kit.INK2)
                line.setMinimumWidth(10)
                words_.addWidget(line)
                words_.addStretch(1)
                bl.addLayout(words_, 1)
                bl.addWidget(kit.label(self.tabs.tabText(i), 13, kit.TEAL, 500))
                b.setFixedHeight(58)
                for lb in b.findChildren(QLabel):
                    lb.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                b.clicked.connect(lambda _=False, n=i, r=row: self._show_row(n, r))
                panel.add(b)
            col.addWidget(panel)
        else:
            col.addWidget(kit.label(self._t("cfg.search_none", q=text.strip()), 14, kit.INK, 500))
        col.addStretch(1)
        self._found = page
        self.stack.addWidget(page)
        self.stack.setCurrentWidget(page)
        self.stack.removeWidget(old)
        old.deleteLater()

    def _first_found(self):
        if self.find.text().strip() and getattr(self, "_hits", None):
            self._show_row(*self._hits[0][2:4])

    def _show_row(self, i, row):
        self._go(i)
        up = row.parentWidget()
        while up is not None and up is not self.tabs:
            if isinstance(up, SP.Panel) and up.fine is not None and up.fine.isAncestorOf(row):
                up.fold.setChecked(True)
            up = up.parentWidget()

        def there():
            if sip.isdeleted(row):
                return
            page = self.tabs.widget(i)
            if isinstance(page, QScrollArea):
                y = row.mapTo(page.widget(), row.rect().topLeft()).y()
                page.verticalScrollBar().setValue(max(0, y - page.height() // 3))
            row.flash()
            if row.control is not None:
                row.control.setFocus()
        QTimer.singleShot(30, there)

    def _listen(self, w, slot):
        for name in ("textChanged", "toggled", "currentTextChanged", "valueChanged"):
            sig = getattr(w, name, None)
            if sig is not None:
                sig.connect(lambda *_a: slot())
                return

    def _listen_all(self, root):
        for kind in (QLineEdit, QCheckBox, QComboBox, QPlainTextEdit, kit.Choice, SP.QAbstractSpinBox):
            for w in root.findChildren(kind):
                if isinstance(w, (QSpinBox, SP.QDoubleSpinBox, QComboBox)):
                    w.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
                    w.installEventFilter(self._guard)
                if w is self.find or isinstance(w.parent(), (QComboBox, SP.QAbstractSpinBox)):
                    continue
                self._listen(w, self._count.start)

    def _snapshot(self):
        out = {k: self._value_of(w, kind) for k, (w, kind) in self._widgets.items()}
        if not self._parse_ok:
            return {"raw": self.raw_edit.toPlainText()}
        for n, r in enumerate(self._model_rows):
            for key, (w, kind) in r["fields"].items():
                out[("model", id(r), key)] = self._value_of(w, kind)
            out[("model", id(r), "name")] = r["name"].text().strip()
            out[("model", id(r), "on")] = r["enabled"].isChecked()
        out["removed"] = len(self._removed_models)
        out["base"] = id(self._base_row)
        out["router"] = self._router_chk.isChecked()
        for k, (c, _d) in self._role_combos.items():
            out[("role",) + k] = c.currentData()
        for sec, st in self._kv_sections.items():
            for r in st["rows"]:
                out[("kv", id(r))] = (r["k"].text().strip(), r["v"].text().strip())
            out[("kv", sec)] = len(st["removed"])
        out["raw"] = self.raw_edit.toPlainText()
        return out

    def _changes(self):
        now = self._snapshot()
        blank = {("model", "name"): ""}
        n = 0
        new_rows = set()
        for k in set(now) | set(self._start):
            if now.get(k) == self._start.get(k):
                continue
            if isinstance(k, tuple) and k[0] == "model" and (k not in self._start or k not in now):
                new_rows.add(k[1])
                continue
            if k == "removed" or (isinstance(k, tuple) and k[0] == "kv" and now.get(k) in (
                    ("", ""), None)):
                continue
            n += 1
        del blank
        return n + len(new_rows) + (1 if self._repaired else 0)

    def _counted(self):
        n = self._changes()
        self.bar.show_for("" if not n else self._t("cfg.changes_one") if n == 1
                          else self._t("cfg.changes_n", n=n))
        if bool(n) != self._was_dirty:
            self._was_dirty = bool(n)
            self.dirty.emit(bool(n))

    def _page(self, name=""):
        inner = QWidget()
        inner.setObjectName("setinner")
        out = QHBoxLayout(inner)
        out.setContentsMargins(40, 22, 40, 48)
        colw = QWidget()
        colw.setMaximumWidth(WIDEST)
        out.addWidget(colw, 100)
        out.addStretch(1)
        col = QVBoxLayout(colw)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(24)
        if name:
            word = next(w for n, w, _i in SUBJECTS if n == name)
            head = QVBoxLayout()
            head.setSpacing(4)
            head.addWidget(kit.label(self._t(word), 20, kit.INK, 600))
            head.addWidget(kit.label(self._t(f"cfg.s.{name}"), 13, kit.INK2, 400, True))
            col.addLayout(head)
            if self._repaired and name == "models":
                col.addWidget(kit.label(self._t("cfg.repaired", what="; ".join(
                    self._repair_notes)[:300]), 13, kit.AMBER, 500, True))
        sc = QScrollArea()
        sc.setObjectName("setscroll")
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.Shape.NoFrame)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sc.verticalScrollBar().setSingleStep(24)
        sc.setWidget(inner)
        return sc, col

    def _panel(self, title_key):
        return SP.Panel(self._t(title_key), self._t("cfg.fine"))

    def _in_file(self, section, key):
        return (self._cp.has_section(section) and self._cp.has_option(section, key))

    def _make_widget(self, section, key, kind, extra):
        full = f"{section}.{key}"
        cur = (self._cp.get(section, key, fallback="") if self._in_file(section, key)
               else DEFAULTS.get((section, key), ""))
        cur = str(cur).strip()
        if kind == "bool":
            w = kit.Switch()
            w.setChecked(cur.lower() in ("1", "true", "yes", "on"))
        elif kind == "int":
            lo, hi = extra or (0, 1000000)
            zero = SP.ZERO.get(full, "")
            unit = SP.UNIT.get(full, "")
            w = SP.Number(self._t(f"cfg.z_{zero}") if zero else "",
                          self._t(f"cfg.u_{unit}") if unit else "",
                          1 if full in SP.SECONDS else 60 if full in SP.MINUTES
                          else 3600 if full in SP.HOURS else 0)
            try:
                v = int(float(cur or 0))
            except ValueError:
                v = lo
            w.setRange(min(lo, v), max(hi, v))
            w.setValue(v)
            w.setFixedWidth(170 if unit in ("chars", "tokens") else 130)
        elif kind == "float":
            lo, hi = extra or (0.0, 1.0)
            w = SP.Percent() if full in SP.PERCENT else SP.Decimal("s" if key.endswith("delay") else "")
            w.setRange(lo, hi)
            try:
                w.setValue(float(cur or lo))
            except ValueError:
                pass
            w.setFixedWidth(130)
        elif kind == "choice":
            w = kit.Choice(extra or [], {v: self._choice_name(full, v) for v in extra or []})
            w.setCurrentText(cur)
        else:
            w = QLineEdit(cur)
            if kind == "pwd":
                w.setEchoMode(QLineEdit.EchoMode.Password)
                w.setPlaceholderText(self._t("cfg.no_key"))
        return w

    def _choice_name(self, full, v):
        for k in (f"cfg.v.{full}.{v}", f"cfg.v.{v or 'auto'}"):
            name = self._t(k)
            if name != k:
                return name
        return v

    def _setting(self, section, key, kind, extra):
        full = f"{section}.{key}"
        w = self._make_widget(section, key, kind, extra)
        self._widgets[(section, key)] = (w, kind)
        self._initial[(section, key)] = (self._in_file(section, key), self._value_of(w, kind))
        name, line = self._t(f"cfg.n.{full}"), self._t(f"cfg.d.{full}")
        row = SP.Row(key if name.startswith("cfg.") else name, "" if line.startswith("cfg.") else line,
                     w, wide=isinstance(w, QLineEdit))
        self._rows[full] = row
        self._tip(row, w, section, key)
        if full in SP.NEEDS:
            self._hangs(row, full)
        return row

    def _tip(self, row, w, section, key):
        helped = self._t(f"cfg.h.{section}.{key}")
        bits = [] if helped.startswith("cfg.h.") else [helped]
        bits.append(self._t("cfg.in_file", sec=section, name=key))
        if not self._in_file(section, key):
            bits.append(self._t("cfg.is_default"))
        tip = "<p>" + "</p><p>".join(_h.escape(b) for b in bits) + "</p>"
        w.setToolTip(tip)
        row.title.setToolTip(tip)
        row.under.setToolTip(tip)

    def _hangs(self, what, full):
        on, vals = SP.NEEDS[full]
        self._shown_if.append((what, tuple(on.split(".", 1)), vals))

    def _hang(self):
        for what, on, vals in self._shown_if:
            w, kind = self._widgets[on]
            v = self._value_of(w, kind)
            known = any(v in vs for _w, o, vs in self._shown_if if o == on)
            what.setVisible(v in vals or (kind == "choice" and not known and v not in ("off", "allow", "deny")))

    def _loose(self, section, key):
        cur = str(self._cp.get(section, key, fallback="")).strip()
        kind = ("bool" if cur.lower() in ("true", "false") else
                "int" if re.fullmatch(r"\d+", cur) else "str")
        return self._setting(section, key, kind, (0, 4000000) if kind == "int" else None)

    def _subject(self, name):
        if name == "others":
            return self._others_tab()
        spec = {f"{s}.{k}": (s, k, kind, x) for s, k, kind, x in ALL_SPECS}
        page, col = self._page(name)
        for group, first, fine in SP.LAYOUT[name]:
            panel = self._panel(f"cfg.g.{group}")
            for full in first:
                panel.add(self._setting(*spec[full]))
            for full in fine:
                panel.add_fine(self._setting(*spec[full]))
            if group in SP.NEEDS:
                self._hangs(panel, group)
            col.addWidget(panel)
        known = {(s, k) for s, k, _, _ in ALL_SPECS} | ROLE_KEYS
        loose = [(s, k) for s in OWNED.get(name, ()) if self._cp.has_section(s)
                 for k in self._cp.options(s) if (s, k) not in known and k != "motd_seen"]
        if loose:
            panel = self._panel("cfg.g.more")
            for s, k in loose:
                panel.add(self._loose(s, k))
            col.addWidget(panel)
        if name == "app":
            col.addWidget(self._vault_card())
        col.addStretch(1)
        return page

    def _vault_card(self):
        panel = self._panel("cfg.g.vault")
        btn = kit.button(self._t("cfg.vault_change"), slot=lambda: VaultPasswordDialog(
            self, self._t, self._mcp_url()).exec())
        panel.add(SP.Row(self._t("cfg.vault_name"), self._t("cfg.vault_note"), btn))
        return panel

    def _mcp_url(self):
        url = getattr(self.w, "_mcp_url", None)
        if not url and self._cp.has_section("MCP"):
            url = self._cp.get("MCP", "url", fallback="")
        return (url or "http://127.0.0.1:9077").rstrip("/")

    def _models_tab(self):
        self._base_alias = ((self._cp.get("MODELS", "base", fallback="") or "").strip()
                            if self._cp.has_section("MODELS") else "")
        page, col = self._page("models")
        models = self._panel("cfg.g.models")
        self._pool_panel = models
        self._pool_notes = QVBoxLayout()
        col.addLayout(self._pool_notes)
        col.addWidget(models)
        self._pool_box = QVBoxLayout()
        self._pool_box.setSpacing(0)
        holder = QWidget()
        holder.setLayout(self._pool_box)
        self._pool_box.setContentsMargins(0, 0, 0, 0)
        models.add(holder)
        add = kit.button(self._t("cfg.add_model"), "quiet", icon="plus")
        add.clicked.connect(lambda: self._new_model())
        self._pool_add_btn = add
        foot = QWidget()
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(6, 6, 6, 6)
        fl.addWidget(add)
        fl.addStretch(1)
        models.add(foot)
        roles = self._panel("cfg.g.roles")
        col.addWidget(roles)

        def role(name, combo):
            row = SP.Row(self._t(f"cfg.n.{name}"), self._t(f"cfg.d.{name}"), combo)
            if isinstance(combo, QComboBox):
                combo.setFixedWidth(230)
                row._need = 480
            self._rows[name] = row
            helped = self._t(f"cfg.h.{name}")
            if name == "MODELS.base":
                combo.setToolTip("<p>" + _h.escape(self._t("cfg.model_is_base_hint")) + "</p>")
            elif not helped.startswith("cfg.h."):
                self._tip(row, combo, *name.split(".", 1))
            return row
        self._base_combo = QComboBox()
        self._base_combo.currentIndexChanged.connect(lambda _i: self._on_base_picked())
        roles.add(role("MODELS.base", self._base_combo))
        self._router_chk = kit.Switch()
        self._router_chk.setChecked((self._role_value("CHAT", "auto_route_models") or "true").lower()
                                    in ("1", "true", "yes", "on"))
        self._router_initial = self._router_chk.isChecked()
        roles.add(role("CHAT.auto_route_models", self._router_chk))
        self._role_combos = {}
        for sec, opt, dflt in ROLES:
            c = QComboBox()
            self._role_combos[(sec, opt)] = (c, dflt)
            roles.add(role(f"{sec}.{opt}", c))
        roles.add_fine(self._setting("CHAT", "vision", "bool", None))
        pics = self._panel("cfg.g.pictures")
        for s, k, kind, x in IMAGE_SPEC:
            (pics.add if k in ("base_url", "model", "api_key") else pics.add_fine)(
                self._setting(s, k, kind, x))
        col.addWidget(pics)
        col.addStretch(1)
        self._role_initial = {}
        if self._cp.has_section("MODELS"):
            for name, val in self._cp.items("MODELS"):
                if name.strip().lower() == "base":
                    continue
                sec = self._model_section(name)
                self._add_model_row(name, str(val).strip().lower() in ("1", "true", "yes", "on"),
                                    dict(self._cp.items(sec)) if sec else {}, section=sec)
        self._fill_inherited()
        self._seed_pool_from_api()
        self._seed_roles()
        self._refresh_base_combo()
        self._base_row = self._row_named(self._base_combo.currentData())
        return page

    def _new_model(self):
        row = self._add_model_row("", True, {}, expanded=True)
        self._listen_all(row["widget"])
        self._refresh_base_combo()
        self._count.start()
        row["name"].setFocus()

    def _fill_inherited(self):
        import hoplita_llmcfg
        lit = (self._role_value("API", "base_url"), self._role_value("API", "api_key"))
        try:
            b_url, b_key, _m = hoplita_llmcfg.resolve_endpoint(self._cp, "API")
        except Exception:
            b_url, b_key = lit
        b_url = b_url if self._role_value("API", "base_url") or self._base_alias else ""
        for row in self._model_rows:
            is_base = row["name"].text().strip().lower() == (self._base_alias or "").lower()
            url, key = (lit if is_base else (b_url, b_key))
            f = row["fields"]
            if f["via"][0].text().strip():
                continue
            if not f["base_url"][0].text().strip() and url:
                f["base_url"][0].setText(url)
            if not f["api_key"][0].text().strip() and key:
                f["api_key"][0].setText(key)
            _eb = self._role_value("API", "extra_body")
            if _eb and not f["extra_body"][0].text().strip() \
                    and f["model"][0].text().strip() == self._role_value("API", "model") \
                    and f["base_url"][0].text().strip().rstrip("/") == lit[0].rstrip("/"):
                f["extra_body"][0].setText(_eb)

    def _role_value(self, sec, opt):
        return ((self._cp.get(sec, opt, fallback="") or "").strip()
                if self._cp.has_section(sec) else "")

    def _row_alias_for(self, model, url):
        for row in self._model_rows:
            r_url = row["fields"]["base_url"][0].text().strip()
            r_model = row["fields"]["model"][0].text().strip()
            if r_model == model and (not r_url or not url
                                     or r_url.rstrip("/") == url.rstrip("/")):
                return row["name"].text().strip()
        return None

    def _seed_roles(self):
        aliases = {r["name"].text().strip().lower(): r["name"].text().strip()
                   for r in self._model_rows if r["name"].text().strip()}
        for sec, opt, _dflt in ROLES:
            val = self._role_value(sec, opt)
            state = val
            if sec in ROLE_ENDPOINT_SECTIONS:
                url = self._role_value(sec, "base_url")
                key = self._role_value(sec, "api_key")
                if val and val.lower() in aliases:
                    state = aliases[val.lower()]
                elif val:
                    import hoplita_llmcfg
                    _bu, _bk, _bm = hoplita_llmcfg.resolve_endpoint(self._cp, "API")
                    _api_url = _bu
                    alias = self._row_alias_for(val, url or _api_url)
                    if not alias:
                        alias = self._new_alias(val)
                        data = {"model": val, "base_url": url or _api_url,
                                "api_key": key or _bk}
                        self._add_model_row(alias, False, data)
                    state = "__seeded__:" + alias
                elif url or key:
                    state = "__keep__"
            elif val.lower() == "none":
                state = "none"
            elif val and val.lower() != "auto" and val.lower() in aliases:
                state = aliases[val.lower()]
            elif val and val.lower() != "auto":
                state = "__missing__:" + val
            self._role_initial[(sec, opt)] = state

    def _new_alias(self, model):
        _base_id = model.rsplit("/", 1)[-1].rsplit(".gguf", 1)[0]
        _fam = re.match(r"[A-Za-z]+", _base_id)
        taken = {r["name"].text().strip().lower() for r in self._model_rows}
        alias = (_fam.group(0).lower() if _fam and _fam.group(0).lower() not in taken
                 else re.sub(r"[^A-Za-z0-9._-]+", "-", _base_id).strip("-")) or "model"
        base_alias, n = alias, 2
        while alias.lower() in taken or alias.lower() == "base":
            alias = f"{base_alias}-{n}"; n += 1
        return alias

    def _refresh_role_combos(self):
        combos = getattr(self, "_role_combos", None)
        if not combos:
            return
        base = (self._base_combo.currentData() or "").strip() if self._base_combo.count() else ""
        self._refresh_badges()
        rows = [r["name"].text().strip() for r in self._model_rows if r["name"].text().strip()]
        for (sec, opt), (c, dflt) in combos.items():
            init = self._role_initial.get((sec, opt), "")
            prev = c.currentData() if c.count() else (
                init.split(":", 1)[1] if init.startswith("__seeded__:") else init)
            c.blockSignals(True)
            c.clear()
            if dflt == "auto":
                c.addItem(self._t("cfg.role_auto"), "")
            elif dflt == "none":
                c.addItem(self._t("cfg.role_none"), "")
            elif dflt == "seeing":
                c.addItem(self._t("cfg.role_vision_auto"), "")
            elif dflt == "turn":
                c.addItem(self._t("cfg.role_follow_turn"), "")
            else:
                c.addItem(self._t("cfg.role_follow_base", base=base) if base
                          else self._t("cfg.n.MODELS.base"), "")
            for a in rows:
                c.addItem(a, a)
            if dflt == "seeing":
                c.addItem(self._t("cfg.role_vision_none"), "none")
            if init == "__keep__":
                c.addItem(self._t("cfg.role_custom"), "__keep__")
            elif init.startswith("__missing__:"):
                c.addItem(self._t("cfg.role_missing", v=init.split(":", 1)[1]), init)
            i = c.findData(prev)
            c.setCurrentIndex(i if i >= 0 else 0)
            c.blockSignals(False)

    def _save_roles(self, base):
        _rc = getattr(self, "_router_chk", None)
        if _rc is not None and _rc.isChecked() != self._router_initial:
            base = set_value(base, "CHAT", "auto_route_models",
                             "true" if _rc.isChecked() else "false")
        for (sec, opt), (c, _dflt) in (getattr(self, "_role_combos", None) or {}).items():
            choice = c.currentData() or ""
            init = self._role_initial.get((sec, opt), "")
            if choice == init and not init.startswith("__seeded__:"):
                continue
            if choice in ("__keep__",) or choice.startswith("__missing__:"):
                continue
            if choice:
                base = set_value(base, sec, opt, choice)
            else:
                base = del_key(base, sec, opt)
            if sec in ROLE_ENDPOINT_SECTIONS:
                base = del_key(base, sec, "base_url")
                base = del_key(base, sec, "api_key")
        return base

    def _seed_pool_from_api(self):
        if not self._cp.has_section("API"):
            return
        url = (self._cp.get("API", "base_url", fallback="") or "").strip()
        model = (self._cp.get("API", "model", fallback="") or "").strip()
        if not url or not model:
            return
        if model.lower() in TEMPLATE_PLACEHOLDER_MODELS:
            return
        for row in self._model_rows:
            r_url = row["fields"]["base_url"][0].text().strip()
            r_model = row["fields"]["model"][0].text().strip()
            if r_model == model and (not r_url or r_url.rstrip("/") == url.rstrip("/")):
                return
        alias = self._new_alias(model)
        data = {"model": model, "base_url": url,
                "api_key": (self._cp.get("API", "api_key", fallback="") or "").strip()}
        for k in ("context_length", "extra_body"):
            v = (self._cp.get("API", k, fallback="") or "").strip()
            if v:
                data[k] = v
        _had_base = bool(self._base_alias)
        self._add_model_row(alias, not _had_base, data)
        if not _had_base:
            self._base_alias = alias
        self._seeded_alias = alias
        self._pool_notes.addWidget(kit.label(
            self._t("cfg.pool_seeded_other", alias=alias, base=self._base_alias)
            if _had_base else self._t("cfg.pool_seeded", alias=alias), 13, kit.AMBER, 500, True))

    def _model_section(self, name):
        if not name:
            return None
        want = f"MODEL:{name}"
        if self._cp.has_section(want):
            return want
        low = want.lower()
        for sec in self._cp.sections():
            if sec.lower() == low:
                return sec
        return None

    def _row_named(self, alias):
        alias = (alias or "").strip()
        return next((r for r in self._model_rows
                     if alias and r["name"].text().strip() == alias), None)

    def _on_base_picked(self):
        self._base_row = self._row_named(self._base_combo.currentData())
        self._refresh_role_combos()

    def _refresh_base_combo(self):
        combo = getattr(self, "_base_combo", None)
        if combo is None:
            return
        row = self._base_row if self._base_row in self._model_rows else None
        self._base_row = row
        prev = row["name"].text().strip() if row and row["enabled"].isChecked() else ""
        if not prev:
            prev = (combo.currentData() or "") if combo.count() else self._base_alias
        combo.blockSignals(True)
        combo.clear()
        active = [r["name"].text().strip() for r in self._model_rows
                  if r["name"].text().strip() and r["enabled"].isChecked()]
        if not active:
            combo.addItem(self._t("cfg.base_model_none"), "")
        for alias in active:
            combo.addItem(alias, alias)
        i = combo.findData(prev)
        combo.setCurrentIndex(i if i >= 0 else 0)
        combo.blockSignals(False)
        self._refresh_role_combos()

    def _elect_row(self, row):
        if row["enabled"].isChecked():
            self._base_row = row
        self._refresh_base_combo()

    def _refresh_badges(self):
        base = (self._base_combo.currentData() or "") if getattr(self, "_base_combo", None) else ""
        for row in self._model_rows:
            b = row.get("badge")
            if b is not None:
                b.blockSignals(True)
                on = bool(base) and row["name"].text().strip() == base
                b.setChecked(on)
                b.setText(self._t("cfg.is_base") if on else self._t("cfg.make_base"))
                b.setEnabled(row["enabled"].isChecked())
                b.blockSignals(False)

    @staticmethod
    def _host_of(url):
        from urllib.parse import urlparse
        u = (url or "").strip()
        if not u:
            return "?"
        p = urlparse(u if "://" in u else "http://" + u)
        return f"{p.hostname}:{p.port}" if p.port else (p.hostname or u)

    def _row_summary(self, fields):
        model = fields["model"][0].text().strip()
        url = fields["base_url"][0].text().strip()
        vis = fields["vision"][0].currentIndex()
        via = fields["via"][0].text().strip()
        bits = [model or self._t("cfg.row_no_model"),
                self._t("cfg.row_lent_by", handle=via) if via
                else self._host_of(url) if url else self._t("cfg.row_default_server")]
        if vis == 1:
            bits.append(self._t("cfg.row_sees"))
        elif vis == 2:
            bits.append(self._t("cfg.row_blind"))
        if not fields["council"][0].isChecked():
            bits.append(self._t("cfg.row_no_council"))
        if not via and fields["lend"][0].isChecked():
            bits.append(self._t("cfg.row_lends"))
        return "  ·  ".join(bits)

    def _add_model_row(self, name, enabled, data, section=None, expanded=False):
        box = SP.Lined()
        box.lay.setContentsMargins(18, 12, 18, 12)
        top = QHBoxLayout()
        top.setSpacing(10)
        words = QVBoxLayout()
        words.setSpacing(1)
        first = QHBoxLayout()
        first.setSpacing(6)
        nm = QLineEdit(name)
        nm.setPlaceholderText(self._t("cfg.model_alias"))
        nm.setStyleSheet(
            f"QLineEdit {{ background:transparent; border:none; border-radius:0; "
            f"border-bottom:1px solid transparent; padding:0; min-height:24px; font-size:14px; "
            f"font-weight:600; color:{kit.INK}; }} "
            f"QLineEdit:hover {{ border-bottom-color:{kit.LINE3}; }} "
            f"QLineEdit:focus {{ border-bottom-color:{kit.ACC}; }}")

        def _fit(_t=""):
            nm.setFixedWidth(min(260, max(50, nm.fontMetrics().horizontalAdvance(
                nm.text() or nm.placeholderText()) + 22)))
        nm.textChanged.connect(_fit)
        _fit()
        badge = QPushButton(self._t("cfg.make_base"))
        badge.setCheckable(True)
        badge.setCursor(Qt.CursorShape.PointingHandCursor)
        badge.setToolTip("<p>" + _h.escape(self._t("cfg.model_is_base_hint")) + "</p>")
        badge.setStyleSheet(
            f"QPushButton {{ background:transparent; color:{kit.INK2}; border:1px solid transparent; "
            f"border-radius:10px; padding:0 8px; min-height:19px; max-height:19px; font-size:12px; "
            f"font-weight:500; }} QPushButton:hover {{ color:{kit.INK}; border-color:{kit.LINE3}; }} "
            f"QPushButton:checked {{ background:#3a3322; color:{kit.ACC}; border-color:#5a4c2c; "
            f"font-weight:600; }} QPushButton:disabled {{ color:transparent; border-color:transparent; }}")
        first.addWidget(nm)
        first.addWidget(badge)
        first.addStretch(1)
        words.addLayout(first)
        summary = kit.label("", 13, kit.INK2)
        summary.setMinimumWidth(10)
        words.addWidget(summary)
        top.addLayout(words, 1)
        chk = kit.Switch()
        chk.setChecked(enabled)
        chk.setToolTip("<p>" + _h.escape(self._t("cfg.row_enabled_tip")) + "</p>")
        chk.toggled.connect(lambda _=None: self._refresh_base_combo())
        nm.textChanged.connect(lambda _=None: self._refresh_base_combo())
        ed = kit.button(self._t("cfg.details"), "quiet", px=30, tip=self._t("cfg.row_edit"))
        ed.setCheckable(True)
        top.addWidget(ed)
        top.addWidget(chk)
        box.lay.addLayout(top)
        details = QWidget()
        dv = QVBoxLayout(details)
        dv.setContentsMargins(0, 12, 0, 4)
        dv.setSpacing(12)
        form = left_form(QFormLayout())
        dv.addLayout(form)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        form.setHorizontalSpacing(20)
        form.setVerticalSpacing(8)
        fields, labels = {}, {}
        for key, kind in MODEL_FIELDS:
            cur = str(data.get(key, "")).strip()
            if kind == "pwd":
                w = QLineEdit(cur)
                w.setEchoMode(QLineEdit.EchoMode.Password)
            elif kind == "int":
                w = SP.Number(self._t("cfg.z_auto"), self._t("cfg.u_tokens"))
                w.setAlignment(Qt.AlignmentFlag.AlignLeft)
                w.setRange(0, 4000000)
                try:
                    w.setValue(int(float(cur or 0)))
                except Exception:
                    pass
            elif kind == "tri":
                w = QComboBox()
                w.addItems([self._t("cfg.tri_unset"), self._t("cfg.tri_yes"),
                            self._t("cfg.tri_no")])
                w.setCurrentIndex(0 if cur == "" else
                                  1 if cur.lower() in ("true", "1", "yes", "on")
                                  else 2)
            elif kind in ("bool", "flag"):
                w = kit.Switch()
                w.setChecked(cur.lower() not in ("false", "0", "no", "off") if kind == "bool"
                             else cur.lower() in ("true", "1", "yes", "on"))
                w.setToolTip("<p>" + _h.escape(self._t(f"cfg.h.MODEL.{key}")) + "</p>")
            elif kind == "ro":
                w = QLineEdit(cur)
                w.setReadOnly(True)
                w.setToolTip(self._t(f"cfg.h.MODEL.{key}"))
            else:
                w = QLineEdit(cur)
            if key == "profile":
                w.setPlaceholderText(self._t("cfg.profile_hint"))
            elif key == "extra_body":
                w.setPlaceholderText(self._t("cfg.extra_body_hint"))
                w.setToolTip(self._t("cfg.h.API.extra_body"))
            _lbl = kit.label(self._t(f"cfg.mf.{key}"), 13, kit.INK2)
            _lbl.setToolTip(key)
            _lbl.setMinimumWidth(170)
            form.addRow(_lbl, w)
            fields[key] = (w, kind)
            labels[key] = _lbl
        foot = QHBoxLayout()
        foot.setSpacing(8)
        tst = kit.button(self._t("cfg.test"), icon="plug", px=30, tip=self._t("cfg.test_conn"))
        rm = kit.button(self._t("cfg.row_remove"), "danger", px=30)
        said = kit.label("", 13, kit.INK, 400, True)
        said.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        foot.addWidget(tst)
        foot.addWidget(said, 1)
        foot.addWidget(rm)
        dv.addLayout(foot)
        box.lay.addWidget(details)
        _via = str(data.get("via", "")).strip()
        for key in (("base_url", "api_key", "extra_body", "lend") if _via else ("via",)):
            labels[key].hide()
            fields[key][0].hide()

        def _resum(*_a):
            summary.setText(self._row_summary(fields))
        for key in ("model", "base_url"):
            fields[key][0].textChanged.connect(_resum)
        fields["vision"][0].currentIndexChanged.connect(_resum)
        fields["council"][0].toggled.connect(_resum)
        fields["lend"][0].toggled.connect(_resum)
        _resum()
        open_ = expanded or not fields["model"][0].text().strip()
        details.setVisible(open_)
        ed.setChecked(open_)
        ed.toggled.connect(details.setVisible)
        ed.toggled.connect(lambda on: ed.setText(self._t("cfg.details_close" if on else "cfg.details")))
        ed.setText(self._t("cfg.details_close" if open_ else "cfg.details"))
        self._pool_box.addWidget(box)
        row = {"widget": box, "name": nm, "enabled": chk, "fields": fields,
               "orig": name, "orig_section": section, "test": tst,
               "badge": badge, "summary": summary, "details": details, "edit": ed, "said": said}
        tst.clicked.connect(lambda _=False, r=row: self._test_model_row(r))
        badge.clicked.connect(lambda _=False, r=row: self._elect_row(r))

        def _remove():
            if row["orig"]:
                self._removed_models.append(row["orig"])
            box.setParent(None)
            self._model_rows.remove(row)
            self._refresh_base_combo()
            self._count.start()
        rm.clicked.connect(_remove)
        self._model_rows.append(row)
        return row

    def _kv_box(self, section, note_key):
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(8)
        lay.addWidget(kit.label(self._t(note_key), 13, kit.INK2, 400, True))
        rows_box = QVBoxLayout()
        rows_box.setSpacing(6)
        lay.addLayout(rows_box)
        rows = []
        self._kv_sections[section] = {"rows": rows, "removed": []}

        def add_row(k="", val=""):
            w = QWidget()
            h = QHBoxLayout(w)
            h.setContentsMargins(0, 0, 0, 0)
            ke = QLineEdit(k)
            ke.setPlaceholderText(self._t("cfg.kv_key"))
            ke.setMaximumWidth(220)
            ve = QLineEdit(val)
            ve.setPlaceholderText(self._t("cfg.kv_value"))
            rm = kit.button("", "danger", icon="trash", tip=self._t("cfg.mcp_remove"))
            h.addWidget(ke)
            h.addWidget(ve, 1)
            h.addWidget(rm)
            rows_box.addWidget(w)
            row = {"w": w, "k": ke, "v": ve, "orig": k}
            rows.append(row)

            def _rm():
                if row["orig"]:
                    self._kv_sections[section]["removed"].append(row["orig"])
                w.setParent(None)
                rows.remove(row)
                self._count.start()
            rm.clicked.connect(_rm)
            self._listen_all(w)

        if self._cp.has_section(section):
            for k, val in self._cp.items(section):
                add_row(k, str(val))
        btn = kit.button(self._t("cfg.add_entry"), "quiet", icon="plus", slot=add_row)
        lay.addWidget(btn, 0, Qt.AlignmentFlag.AlignLeft)
        return inner

    def _mcp_tab(self):
        page, col = self._page("mcp")
        col.addWidget(self._mcp_panel())
        adv = self._panel("cfg.mcp_advanced")
        adv.add(self._kv_box("MCP_SERVERS", "cfg.mcpservers_note"))
        col.addWidget(adv)
        col.addStretch(1)
        return page

    def _run(self, work, done):
        def back(res):
            if not sip.isdeleted(self):
                done(res)
        if self.w is not None and hasattr(self.w, "_bg"):
            self.w._bg(work, back)
        else:
            back(work())

    def _mcp_api(self, path, body=None, timeout=60):
        import requests
        url = f"{self._mcp_url()}{path}"
        try:
            r = (requests.get(url, timeout=timeout) if body is None
                 else requests.post(url, json=body, timeout=timeout))
            return r.json()
        except Exception as e:
            return {"ok": False, "error": str(e)[:200]}

    def _mcp_ask(self):
        self._mcp_asked = True
        self._google_refresh()
        self._mcp_refresh()

    def _mcp_panel(self):
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(24)
        v.addWidget(self._google_panel())
        servers = SP.Panel(self._t("cfg.mcp_servers"))
        self._mcp_list = QVBoxLayout()
        self._mcp_list.setSpacing(0)
        holder = QWidget()
        self._mcp_list.setContentsMargins(0, 0, 0, 0)
        holder.setLayout(self._mcp_list)
        servers.add(holder)
        v.addWidget(servers)
        self._mcp_list.addWidget(SP.Row("", self._t("cfg.asking")))
        new = QWidget()
        nv = QVBoxLayout(new)
        nv.setContentsMargins(18, 14, 18, 14)
        nv.setSpacing(8)
        nv.addWidget(kit.label(self._t("cfg.mcp_add"), 14, kit.INK, 500))
        self._mcp_new_name = QLineEdit()
        self._mcp_new_name.setPlaceholderText(self._t("cfg.mcp_add_name"))
        self._mcp_new_value = QLineEdit()
        self._mcp_new_value.setPlaceholderText(self._t("cfg.mcp_add_value"))
        self._mcp_new_key = QLineEdit()
        self._mcp_new_key.setPlaceholderText(self._t("cfg.mcp_add_key"))
        self._mcp_new_key.setEchoMode(QLineEdit.EchoMode.Password)
        go = kit.button(self._t("cfg.mcp_connect"), slot=self._mcp_add_connect)
        self._mcp_new_value.returnPressed.connect(self._mcp_add_connect)
        one, two = QHBoxLayout(), QHBoxLayout()
        for r in (one, two):
            r.setSpacing(8)
            nv.addLayout(r)
        one.addWidget(self._mcp_new_name, 2)
        one.addWidget(self._mcp_new_value, 5)
        two.addWidget(self._mcp_new_key, 1)
        self._mcp_new_insecure = QCheckBox(self._t("cfg.mcp_insecure"))
        self._mcp_new_insecure.setToolTip(self._t("cfg.mcp_insecure_tip"))
        two.addWidget(self._mcp_new_insecure)
        two.addWidget(go)
        own = kit.button(self._t("cfg.mcp_own_client"), "quiet", px=28)
        nv.addWidget(own, 0, Qt.AlignmentFlag.AlignLeft)
        self._mcp_own_row = QWidget()
        ov = QVBoxLayout(self._mcp_own_row)
        ov.setContentsMargins(0, 0, 0, 0)
        ov.setSpacing(8)
        orow = QHBoxLayout()
        orow.setSpacing(8)
        self._mcp_new_cid = QLineEdit()
        self._mcp_new_cid.setPlaceholderText(self._t("cfg.mcp_client_id"))
        self._mcp_new_csecret = QLineEdit()
        self._mcp_new_csecret.setPlaceholderText(self._t("cfg.mcp_client_secret"))
        self._mcp_new_csecret.setEchoMode(QLineEdit.EchoMode.Password)
        orow.addWidget(self._mcp_new_cid, 1)
        orow.addWidget(self._mcp_new_csecret, 1)
        ov.addLayout(orow)
        import hoplita_mcp_remote as _rm
        hint = kit.label(self._t("cfg.mcp_own_client_hint", redirect=_rm.REDIRECT_URI),
                         13, kit.INK2, 400, True)
        hint.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        ov.addWidget(hint)
        self._mcp_own_row.setVisible(False)
        own.clicked.connect(lambda: self._mcp_own_row.setVisible(self._mcp_own_row.isHidden()))
        nv.addWidget(self._mcp_own_row)
        self._mcp_msg = kit.label("", 13, kit.INK, 400, True)
        nv.addWidget(self._mcp_msg)
        servers.add(SP.Lined(new))
        if self.w is None:
            self._mcp_ask()
        return box

    def _google_panel(self):
        panel = SP.Panel("Google")
        box = QWidget()
        self._g_box = QVBoxLayout(box)
        self._g_box.setContentsMargins(18, 14, 18, 14)
        self._g_box.setSpacing(10)
        self._g_msg = kit.label("", 13, kit.INK, 400, True)
        self._g_box.addWidget(kit.label(self._t("cfg.asking"), 13, kit.INK2))
        panel.add(box)
        return panel

    def _g_label(self, text, colour=kit.INK):
        return kit.label(text, 13, colour, 400, True)

    def _google_refresh(self, st=None):
        if st is None:
            self._run(lambda: self._mcp_api("/agent/google", timeout=8),
                      lambda r: self._google_refresh(r or {}))
            return
        lay = self._g_box
        while lay.count():
            it = lay.takeAt(0)
            w = it.widget()
            if w is not None and w is not self._g_msg:
                w.setParent(None)
            elif it.layout() is not None:
                _clear = it.layout()
                while _clear.count():
                    c = _clear.takeAt(0)
                    if c.widget() is not None:
                        c.widget().setParent(None)
        if "products" not in st:
            lay.addWidget(self._g_label(self._t("cfg.mcp_no_mcp")))
            return
        self._g_state = st
        if not st.get("client") or getattr(self, "_g_change_client", False):
            lay.addWidget(self._g_label(self._t("cfg.g_client_hint", redirect=_REDIRECT()),
                                        kit.INK2))
            row = QHBoxLayout()
            self._g_cid = QLineEdit()
            self._g_cid.setPlaceholderText(self._t("cfg.mcp_client_id"))
            self._g_csec = QLineEdit()
            self._g_csec.setPlaceholderText(self._t("cfg.mcp_client_secret"))
            self._g_csec.setEchoMode(QLineEdit.EchoMode.Password)
            go = kit.button(self._t("cfg.g_save_client"), px=30)
            go.clicked.connect(self._google_save_client)
            row.addWidget(self._g_cid, 1)
            row.addWidget(self._g_csec, 1)
            row.addWidget(go)
            lay.addLayout(row)
        else:
            row = QHBoxLayout()
            cid = st.get("client_id", "")
            row.addWidget(self._g_label(self._t("cfg.g_client_is", id=cid[:12] + "…" + cid[-28:]
                                                if len(cid) > 44 else cid),
                                        kit.INK2), 1)
            ch = kit.button(self._t("cfg.g_change_client"), px=30)
            ch.clicked.connect(lambda: (setattr(self, "_g_change_client", True),
                                        self._google_refresh(self._g_state)))
            row.addWidget(ch)
            lay.addLayout(row)
        row = QHBoxLayout()
        row.setSpacing(14)
        self._g_checks = {}
        for p, d in st["products"].items():
            txt = d.get("label", p)
            if d.get("on") and d.get("state") == "connected":
                txt += " · " + self._t("cfg.g_tools", n=d.get("tools", 0))
            elif d.get("on") and d.get("state") == "failed":
                txt += " · " + self._t("cfg.mcp_state_failed")
            cb = QCheckBox(txt)
            cb.setChecked(bool(d.get("on")))
            if d.get("taken"):
                cb.setEnabled(False)
                cb.setToolTip(self._t("cfg.g_taken", name=p))
            elif d.get("error"):
                cb.setToolTip(d["error"])
            cb.toggled.connect(lambda _=False: self._google_save_products())
            self._g_checks[p] = cb
            row.addWidget(cb)
        row.addStretch(1)
        lay.addLayout(row)
        bad = {}
        for p, d in st["products"].items():
            for e, a in (d.get("accounts") or {}).items():
                if a.get("state") != "connected":
                    bad[e] = a.get("error") or a.get("state")
        for i, email in enumerate(st.get("accounts") or []):
            row = QHBoxLayout()
            n = kit.label(email, 14, kit.INK, 500)
            row.addWidget(n)
            if i == 0 and len(st["accounts"]) > 1:
                row.addWidget(self._g_label(self._t("cfg.g_default"), kit.INK2))
            row.addStretch(1)
            if email in bad:
                why = str(bad[email] or "")
                auth = any(w in why.lower() for w in ("sign in again", "not signed in",
                                                      "401", "invalid_grant"))
                warn = self._g_label(self._t("cfg.g_needs_sign_in") if auth
                                     else self._t("cfg.g_account_error", e=why[:160]),
                                     kit.AMBER)
                warn.setToolTip(why)
                warn.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                row.addWidget(warn, 1)
                if auth:
                    b = kit.button(self._t("cfg.mcp_sign_in"), px=30)
                    b.clicked.connect(self._google_add_account)
                    row.addWidget(b)
            if i > 0:
                b = kit.button(self._t("cfg.g_make_default"), px=30)
                b.clicked.connect(lambda _=False, e=email: self._google_post("/agent/google/default", {"email": e}))
                row.addWidget(b)
            b = kit.button(self._t("cfg.mcp_remove"), px=30)
            b.clicked.connect(lambda _=False, e=email: self._google_post("/agent/google/remove", {"email": e}))
            row.addWidget(b)
            lay.addLayout(row)
        row = QHBoxLayout()
        add = kit.button(self._t("cfg.g_add_account"), px=30)
        add.setEnabled(bool(st.get("client")) and any(d.get("on") for d in st["products"].values()))
        add.clicked.connect(self._google_add_account)
        row.addWidget(add)
        if not st.get("accounts"):
            row.addWidget(self._g_label(self._t("cfg.g_no_accounts"), kit.INK2), 1)
        else:
            row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(self._g_msg)

    def _google_post(self, path, body, wait_text=None, then=None):
        if wait_text:
            self._g_msg.setText(wait_text)

        def done(r):
            if not r.get("ok"):
                self._g_msg.setText(self._t("cfg.mcp_sign_in_failed", e=str(r.get("error", "?"))[:240]))
                return
            self._g_msg.setText("")
            self._google_refresh(r)
            if then is not None:
                then(r)
        self._run(lambda: self._mcp_api(path, body, timeout=120), done)

    def _google_save_client(self):
        cid, sec = self._g_cid.text().strip(), self._g_csec.text().strip()
        if not cid or not sec:
            self._g_msg.setText(self._t("cfg.g_client_need"))
            return
        self._g_change_client = False
        self._google_post("/agent/google/client", {"client_id": cid, "client_secret": sec},
                          self._t("cfg.g_connecting"))

    def _google_save_products(self):
        on = [p for p, cb in self._g_checks.items() if cb.isChecked()]
        self._google_post("/agent/google/products", {"products": on}, self._t("cfg.g_connecting"))

    def _google_add_account(self):
        r = self._mcp_api("/agent/google/sign_in", {}, timeout=60)
        if not r.get("ok"):
            self._g_msg.setText(self._t("cfg.mcp_sign_in_failed", e=str(r.get("error", "?"))[:240]))
            return
        import hoplita_mcp_remote as _rm
        from web_sign_in import WebSignIn
        dlg = WebSignIn(self, r["url"], lambda u: _rm.code_from_url(u) is not None,
                        self._t("cfg.mcp_sign_in_title", name="Google"), {
                            "where": self._t("cfg.mcp_sign_in_where", name="Google"),
                            "external": self._t("web.open_external"),
                            "copy": self._t("web.copy_address"),
                            "paste": self._t("web.paste_end"),
                            "paste_go": self._t("web.paste_go"),
                            "not_end": self._t("web.not_end")})
        if not dlg.exec() or not dlg.end_url:
            return
        self._google_post("/agent/google/code", {"url": dlg.end_url}, self._t("cfg.g_connecting"),
                          lambda r: self._g_msg.setText(self._t("cfg.g_added", email=r.get("email", ""))))

    def _mcp_state_text(self, info):
        state = info.get("state") or ("connected" if info.get("connected") else "failed")
        if info.get("connected"):
            state = "connected"
        txt = self._t("cfg.mcp_state_" + state, n=info.get("tools", 0)) \
            if state in ("connected", "sign_in", "failed", "connecting") else state
        return state, txt

    def _mcp_refresh(self):
        self._run(lambda: (self._mcp_api("/agent/mcp_ext", timeout=6) or {}).get("servers"),
                  self._mcp_show)

    def _mcp_show(self, st):
        while self._mcp_list.count():
            it = self._mcp_list.takeAt(0)
            if it.widget():
                it.widget().setParent(None)
        if not st:
            self._mcp_list.addWidget(SP.Row("", self._t("cfg.mcp_no_mcp" if st is None else "cfg.mcp_none")))
            return
        for name, info in sorted(st.items()):
            val = ""
            try:
                val = self._cp.get("MCP_SERVERS", name, fallback="") or ""
            except Exception:
                pass
            if val.startswith(("http:http", "sse:http")):
                val = val.split(":", 1)[1] + ("  (SSE)" if val.startswith("sse:") else "")
            state, txt = self._mcp_state_text(info)
            if info.get("own_client"):
                txt += " · " + self._t("cfg.mcp_own_client_tag")
            if info.get("insecure"):
                txt += " · " + self._t("cfg.mcp_insecure_tag")
            side = QWidget()
            h = QHBoxLayout(side)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(8)
            lab = kit.label(txt, 13, {"connected": kit.GREEN, "sign_in": kit.AMBER,
                                      "failed": kit.RED}.get(state, kit.INK2), 500)
            if info.get("error"):
                lab.setToolTip(info["error"])
            h.addWidget(lab)
            if state in ("sign_in", "failed") and info.get("state"):
                b = kit.button(self._t("cfg.mcp_sign_in"), px=30)
                b.clicked.connect(lambda _=False, nm=name, l=lab: self._mcp_sign_in(nm, l))
                h.addWidget(b)
            if info.get("state") == "connected":
                b = kit.button(self._t("cfg.mcp_sign_out"), px=30)
                b.clicked.connect(lambda _=False, nm=name: self._mcp_sign_out(nm))
                h.addWidget(b)
            rm = kit.button(self._t("cfg.mcp_remove"), "danger", px=30)
            rm.clicked.connect(lambda _=False, nm=name: self._mcp_remove(nm))
            h.addWidget(rm)
            self._mcp_list.addWidget(SP.Row(name, val or info.get("transport", ""), side))

    def _mcp_add_connect(self):
        name = self._mcp_new_name.text().strip()
        value = self._mcp_new_value.text().strip()
        if not name or not value:
            self._mcp_msg.setText(self._t("cfg.mcp_add_need"))
            return
        self._mcp_msg.setText(self._t("cfg.mcp_connecting", name=name))
        body = {"name": name, "value": value, "key": self._mcp_new_key.text(),
                "client_id": self._mcp_new_cid.text().strip(),
                "client_secret": self._mcp_new_csecret.text().strip(),
                "insecure": self._mcp_new_insecure.isChecked()}
        self._run(lambda: self._mcp_api("/agent/mcp_ext/save", body, timeout=90),
                  lambda r: self._mcp_added(r, name, value))

    def _mcp_added(self, r, name, value):
        if not r.get("ok"):
            self._mcp_msg.setText(self._t("cfg.mcp_sign_in_failed", e=str(r.get("error", "?"))[:200]))
            return
        name = r.get("name", name)
        try:
            if not self._cp.has_section("MCP_SERVERS"):
                self._cp.add_section("MCP_SERVERS")
            self._cp.set("MCP_SERVERS", name, value if value.startswith(("stdio:", "http:", "sse:"))
                         else "http:" + value)
        except Exception:
            pass
        if r.get("bad_certificate"):
            self._mcp_msg.setText(self._t("cfg.mcp_bad_certificate", name=name))
            self._mcp_refresh()
            return
        self._mcp_new_insecure.setChecked(False)
        for f in (self._mcp_new_name, self._mcp_new_value, self._mcp_new_key, self._mcp_new_cid,
                  self._mcp_new_csecret):
            f.clear()
        state, txt = self._mcp_state_text(r)
        self._mcp_msg.setText(f"{name}: {txt}")
        self._mcp_refresh()
        if r.get("state") == "sign_in":
            self._mcp_sign_in(name, self._mcp_msg)

    def _mcp_sign_out(self, name):
        self._mcp_api("/agent/mcp_ext/sign_out", {"name": name})
        self._mcp_refresh()

    def _mcp_remove(self, name):
        r = self._mcp_api("/agent/mcp_ext/remove", {"name": name})
        if not r.get("ok"):
            self._mcp_msg.setText(self._t("cfg.mcp_sign_in_failed", e=str(r.get("error", "?"))[:200]))
        try:
            self._cp.remove_option("MCP_SERVERS", name)
        except Exception:
            pass
        sec = self._kv_sections.get("MCP_SERVERS") or {}
        for row in list(sec.get("rows") or []):
            if row["k"].text().strip().lower() in (name, f"{name}_key", f"{name}_insecure"):
                row["w"].setParent(None)
                sec["rows"].remove(row)
        self._mcp_refresh()

    def _mcp_sign_in(self, name, lab):
        import requests
        base = self._mcp_url()
        try:
            r = requests.post(f"{base}/agent/mcp_ext/sign_in", json={"name": name},
                              timeout=60).json()
        except Exception as e:
            lab.setText(self._t("cfg.mcp_sign_in_failed", e=str(e)[:200]))
            return
        if r.get("connected"):
            lab.setText(self._t("cfg.mcp_state_connected", n=r.get("tools", 0)))
            return
        if not r.get("ok"):
            lab.setText(self._t("cfg.mcp_sign_in_failed", e=str(r.get("error", "?"))[:200]))
            return
        import hoplita_mcp_remote as _rm
        from web_sign_in import WebSignIn
        redirect = r.get("redirect") or _rm.REDIRECT_URI
        dlg = WebSignIn(self, r["url"], lambda u: _rm.code_from_url(u, redirect) is not None,
                        self._t("cfg.mcp_sign_in_title", name=name), {
                            "where": self._t("cfg.mcp_sign_in_where", name=name),
                            "external": self._t("web.open_external"),
                            "copy": self._t("web.copy_address"),
                            "paste": self._t("web.paste_end"),
                            "paste_go": self._t("web.paste_go"),
                            "not_end": self._t("web.not_end")})
        if not dlg.exec() or not dlg.end_url:
            return
        try:
            d = requests.post(f"{base}/agent/mcp_ext/code",
                              json={"name": name, "url": dlg.end_url}, timeout=60).json()
        except Exception as e:
            d = {"ok": False, "error": str(e)}
        lab.setText(self._t("cfg.mcp_state_connected", n=d.get("tools", 0)) if d.get("ok")
                    else self._t("cfg.mcp_sign_in_failed", e=str(d.get("error") or d.get("state"))[:200]))
        if getattr(self, "_mcp_list", None) is not None:
            self._mcp_refresh()

    def _others_tab(self):
        covered_keys = {(s, k) for s, k, _, _ in ALL_SPECS} | ROLE_KEYS
        skip_sections = {"MODELS", "MCP_SERVERS", "GOOGLE"} | OWN_ALL
        page, col = self._page("others")
        n = 0
        for section in self._cp.sections():
            if section in skip_sections or section.upper().startswith("MODEL:"):
                continue
            pend = [k for k in self._cp.options(section) if (section, k) not in covered_keys]
            if not pend:
                continue
            panel = SP.Panel(section)
            for k in pend:
                panel.add(self._loose(section, k))
                n += 1
            col.addWidget(panel)
        col.addStretch(1)
        return page if n else None

    def _raw_tab(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(40, 22, 40, 24)
        v.setSpacing(4)
        v.addWidget(kit.label(self._t("cfg.tab_raw"), 20, kit.INK, 600))
        v.addWidget(kit.label(self._t("cfg.s.raw"), 13, kit.INK2, 400, True))
        where = kit.label(self._path, 13, kit.INK2)
        where.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        v.addWidget(where)
        if not self._parse_ok:
            v.addSpacing(8)
            v.addWidget(kit.label(self._t("cfg.parse_error", err=self._parse_err), 13, kit.RED, 500, True))
        v.addSpacing(12)
        self.raw_edit = QPlainTextEdit()
        self.raw_edit.setPlainText(self._raw)
        self.raw_edit.setFont(kit.font(13, mono=True))
        self.raw_edit.setStyleSheet("QPlainTextEdit { font-family:'JetBrains Mono','DejaVu Sans Mono',"
                                    "Menlo,Consolas,monospace; font-size:13px; }")
        self.raw_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        v.addWidget(self.raw_edit, 1)
        return page

    def _test_model_row(self, row):
        _via = row["fields"]["via"][0].text().strip()
        if _via:
            import hoplita_llmcfg
            _alias = row["fields"]["model"][0].text().strip() or row["name"].text().strip()
            self._test_endpoint(hoplita_llmcfg.lend_url(self._cp, _via, _alias), "", _alias, row["said"])
            return
        url = row["fields"]["base_url"][0].text().strip() \
            or (self._cp.get("API", "base_url", fallback="").strip())
        key = row["fields"]["api_key"][0].text().strip() \
            or (self._cp.get("API", "api_key", fallback="").strip())
        self._test_endpoint(url, key, row["fields"]["model"][0].text().strip(), row["said"])

    def _test_endpoint(self, url, key, model, said):
        import requests

        def say(text, colour=kit.INK):
            if not sip.isdeleted(said):
                said.setText(text)
                said.setStyleSheet(f"color:{colour}; font-size:13px; background:transparent;")
        if not url:
            say(self._t("cfg.test_no_url"), kit.AMBER)
            return
        say(self._t("cfg.testing", url=url), kit.INK2)
        headers = {"Authorization": f"Bearer {key}"} if key else {}

        def work():
            try:
                r = requests.get(url.rstrip("/") + "/models", headers=headers, timeout=8)
                if r.status_code != 200:
                    why = {401: "cfg.test_key", 403: "cfg.test_key",
                           404: "cfg.test_path"}.get(r.status_code)
                    return {"ok": False, "why": why, "msg": f"HTTP {r.status_code}"}
                names = [m.get("id", "") for m in (r.json().get("data") or [])]
                return {"ok": True, "n": len(names), "has": (model in names) if model else None,
                        "sample": ", ".join(names[:6])}
            except requests.exceptions.SSLError as e:
                return {"ok": False, "msg": str(e)[:120]}
            except requests.exceptions.Timeout:
                return {"ok": False, "why": "cfg.test_silent"}
            except requests.exceptions.ConnectionError as e:
                gone = "resolve" in str(e).lower() or "getaddrinfo" in str(e).lower()
                return {"ok": False, "why": "cfg.test_no_host" if gone else "cfg.test_nobody"}
            except Exception as e:
                return {"ok": False, "msg": str(e)[:120]}

        def done(res):
            if isinstance(res, dict) and res.get("why"):
                from urllib.parse import urlsplit
                say(self._t(res["why"], host=urlsplit(url).netloc or url), kit.RED)
            elif not isinstance(res, dict) or not res.get("ok"):
                say(self._t("cfg.test_fail", err=(res or {}).get("msg", "?")), kit.RED)
            elif res.get("has") is False:
                say(self._t("cfg.test_model_missing", model=model)
                    + (f" {res['sample']}" if res.get("sample") else ""), kit.AMBER)
            elif res.get("has"):
                say(self._t("cfg.test_model_ok", model=model), kit.GREEN)
            else:
                say(self._t("cfg.test_ok", n=res["n"]), kit.GREEN)
        self._run(work, done)

    def _value_of(self, w, kind):
        if kind in ("bool", "flag"):
            return "true" if w.isChecked() else "false"
        if kind == "int":
            return str(w.value())
        if kind == "float":
            return str(round(w.value(), 4))
        if kind == "choice":
            return w.currentText().strip()
        if kind == "tri":
            return {0: "", 1: "true", 2: "false"}.get(w.currentIndex(), "")
        return w.text().strip()

    def _bad_extra_body(self):
        import json as _json
        bad = []

        def _check(where, raw):
            raw = (raw or "").strip()
            if not raw:
                return
            try:
                val = _json.loads(raw)
            except Exception as e:
                bad.append((where, str(e)))
                return
            if not isinstance(val, dict):
                bad.append((where, self._t("cfg.extra_body_not_object")))

        for (section, key), (w, kind) in self._widgets.items():
            if key == "extra_body":
                _check("[%s]" % section, self._value_of(w, kind))
        for row in self._model_rows:
            _w = row["fields"].get("extra_body")
            if _w:
                _check("[MODEL:%s]" % (row["name"].text().strip() or "?"),
                       self._value_of(_w[0], _w[1]))
        return bad

    def _warn_bad_extra_body(self, bad):
        from PyQt6.QtWidgets import QMessageBox
        QMessageBox.warning(
            self, self._t("cfg.extra_body_bad_title"),
            self._t("cfg.extra_body_bad_body") + "\n\n"
            + "\n".join("%s → %s" % (w, why) for w, why in bad))

    def _save(self):
        text = self.raw_edit.toPlainText()
        if self.w is not None and not self._changes():
            return
        if text.strip() != self._raw.strip():
            base = text
        else:
            base = self._raw
            try:
                with open(self._path, "r", encoding=ini_encoding(self._path)) as f:
                    base = repair_ini(f.read())[0]
            except Exception:
                pass
        for (section, key), (w, kind) in self._widgets.items():
            val = self._value_of(w, kind)
            present, initial = self._initial.get((section, key), (True, None))
            if val == initial:
                continue
            base = set_value(base, section, key, val)
        for section, st in self._kv_sections.items():
            for k in st["removed"]:
                base = del_key(base, section, k)
            for row in st["rows"]:
                k = row["k"].text().strip()
                if not k:
                    continue
                if row["orig"] and row["orig"] != k:
                    base = del_key(base, section, row["orig"])
                base = set_value(base, section, k, row["v"].text().strip())
        _bad = self._bad_extra_body()
        if _bad:
            self._warn_bad_extra_body(_bad)
            return
        for name in self._removed_models:
            base = del_section(base, self._model_section(name) or f"MODEL:{name}")
            base = del_key(base, "MODELS", name)
        _chosen_base = (self._base_combo.currentData() or "").strip() \
            if getattr(self, "_base_combo", None) is not None else ""
        if getattr(self, "_base_combo", None) is not None and not _chosen_base:
            QMessageBox.warning(self, self._t("cfg.no_models_title"), self._t("cfg.no_models_body"))
        for row in self._model_rows:
            name = row["name"].text().strip()
            if not name:
                continue
            renamed = bool(row["orig"]) and row["orig"] != name
            if renamed:
                base = del_section(base, row.get("orig_section")
                                   or f"MODEL:{row['orig']}")
                base = del_key(base, "MODELS", row["orig"])
            base = set_value(base, "MODELS", name,
                             "true" if (row["enabled"].isChecked() or name == _chosen_base)
                             else "false")
            target = (f"MODEL:{name}" if renamed
                      else (row.get("orig_section") or f"MODEL:{name}"))
            _via = row["fields"]["via"][0].text().strip()
            for key, (w, kind) in row["fields"].items():
                val = self._value_of(w, kind)
                if key == "via":
                    if _via:
                        base = set_value(base, target, key, _via)
                    continue
                if _via and key in ("base_url", "api_key", "extra_body", "lend"):
                    base = del_key(base, target, key)
                    continue
                if key == "lend":
                    base = (set_value(base, target, key, "true") if val == "true"
                            else del_key(base, target, key))
                    continue
                base = set_value(base, target, key, val)
        if _chosen_base:
            base = set_value(base, "MODELS", "base", _chosen_base)
        else:
            base = del_key(base, "MODELS", "base")
        base = self._save_roles(base)
        _bad = ini_problem(base)
        if _bad:
            QMessageBox.critical(self, self._t("cfg.unreadable_title"),
                                 self._t("cfg.unreadable_body", why=_bad))
            return
        if self._on_saved(base) is False or self.w is None:
            return
        self._repaired = False
        self.build()
        self.notice.say(self._t("cfg.saved"), secs=2.5)
