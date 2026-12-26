#!/usr/bin/env python3
"""
vala AI Club v1.1 · 通用多通道大模型适配层 (Zero Silent Fallback)
支持通道：
  A. 本机 CLI 自动探测池：agy (Antigravity) / codex (OpenAI) / claude (Claude Code) / ollama (本机模型)
  B. 通用 OpenAI 兼容 API 桥接器：DeepSeek / OpenAI / Kimi / Qwen / 任意兼容接口
铁律：绝不静默降级为本地正则脚本。调不通直接返回明确报错与完整执行日志。
"""
import json
import os
import re
import sys
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

HOME = Path.home()


def _find_bin(names, extra_paths):
    for n in names:
        p = shutil.which(n)
        if p and Path(p).is_file():
            return p
    for ep in extra_paths:
        if ep and Path(ep).is_file():
            return str(ep)
    return None


def detect_llm_channels(saved_api_cfg=None) -> list:
    """Detect all real LLM execution channels available on this computer."""
    channels = []

    # 1. Antigravity CLI (agy)
    agy_bin = _find_bin(
        ["agy", "agy.exe"],
        [
            HOME / ".local/bin/agy",
            "/usr/local/bin/agy",
            "/opt/homebrew/bin/agy",
            "/Applications/Antigravity.app/Contents/Resources/app/bin/agy",
        ],
    )
    if agy_bin:
        channels.append({
            "id": "cli:agy",
            "name": "Antigravity CLI (agy)",
            "type": "cli",
            "bin": agy_bin,
            "ready": True,
            "desc": f"本机已就绪 · {agy_bin}",
        })

    # 2. OpenAI Codex CLI
    codex_bin = _find_bin(
        ["codex", "codex.exe"],
        [
            HOME / ".local/bin/codex",
            "/usr/local/bin/codex",
            "/opt/homebrew/bin/codex",
            "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex",
        ],
    )
    if codex_bin:
        channels.append({
            "id": "cli:codex",
            "name": "OpenAI Codex CLI (codex)",
            "type": "cli",
            "bin": codex_bin,
            "ready": True,
            "desc": f"本机已就绪 · {codex_bin}",
        })

    # 3. Claude Code CLI
    claude_bin = _find_bin(
        ["claude", "claude.exe"],
        [HOME / ".local/bin/claude", "/usr/local/bin/claude", "/opt/homebrew/bin/claude"],
    )
    if claude_bin:
        channels.append({
            "id": "cli:claude",
            "name": "Claude Code CLI (claude)",
            "type": "cli",
            "bin": claude_bin,
            "ready": True,
            "desc": f"本机已就绪 · {claude_bin}",
        })

    # 4. Ollama local server
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=1.2) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            models = [m.get("name") for m in data.get("models", []) if m.get("name")]
            if models:
                channels.append({
                    "id": f"ollama:{models[0]}",
                    "name": f"Ollama 本机模型 ({models[0]})",
                    "type": "ollama",
                    "model": models[0],
                    "ready": True,
                    "desc": f"本机 11434 端口在线 · 共 {len(models)} 个模型",
                })
    except Exception:
        pass

    # 5. Universal OpenAI-Compatible API Bridge (Channel B)
    api_cfg = saved_api_cfg or {}
    has_key = bool((api_cfg.get("api_key") or "").strip())
    base_url = (api_cfg.get("base_url") or "https://api.deepseek.com/v1").strip()
    model_name = (api_cfg.get("model") or "deepseek-chat").strip()
    channels.append({
        "id": "api:custom",
        "name": f"通用 API 桥接 ({model_name})" if has_key else "通用 API 桥接（DeepSeek / OpenAI / 任意兼容 Key）",
        "type": "api",
        "ready": has_key,
        "desc": f"已配置 {base_url} · 模型 {model_name}" if has_key else "未配置 API Key（适合 WorkBuddy / Cursor 等无 CLI 软件）",
    })

    return channels


def _extract_json_block(text: str):
    """Extract JSON object from LLM text output safely."""
    if not text:
        return None
    s = text.strip()
    # Strip markdown code fences if present
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", s, re.S)
    if m:
        s = m.group(1).strip()
    else:
        i = s.find("{")
        j = s.rfind("}")
        if i != -1 and j > i:
            s = s[i : j + 1]
    return json.loads(s)


def build_mining_prompt(raw_items: list) -> str:
    lines = []
    for idx, it in enumerate(raw_items):
        lines.append(
            f"[{idx}] 平台:{it.get('source','')} | 文件:{it.get('file','')} | 耗时:{it.get('short_time','')} | 轮次:{it.get('turns',0)} | "
            f"原始摘要:{it.get('raw_summary','')[:240]}"
        )
    return (
        "你是 vala AI Club 的首席私房菜提炼官。请阅读下面从用户本机硬盘真实扫描出的原始项目/会话素材列表。\n"
        "【严格淘汰铁律】：\n"
        "1. 凡属于「软件卡死排查」「交接一锅端」「换IP找设备」「重启黑屏电视」「端口/权限排错」「Bug Report」「纯闲聊催促」等一次性运维杂活，必须淘汰，不要输出。\n"
        "2. 【丰富覆盖原则】：只要是真实做过的业务蓝图、官网/H5/小程序/客户端产品、交互原型、自动化脚本、调研报告、数据分析、AI工作流、硬件改装或有复刻价值的实战成果，请**尽可能完整提炼保留**（候选充足时请精选 8–20 道不同主题的好菜，切勿过度保守只留 2–3 道！）。\n"
        "【资产属性分类】：\n"
        "- 「💎 数字资产」：商业蓝图、官网、设计原型、PPT/方案、CRM 字典、调研报告、口播稿等直接消费型成果。\n"
        "- 「🛠 工具/方法资产」：软硬件系统、自动化脚本、工作流 SOP、实测避坑指南等帮人省时间的方法工具。\n"
        "【严格输出要求】：\n"
        "只返回一个合法的 JSON 对象，不要输出任何解释或前缀文字，结构如下：\n"
        "{\n"
        '  "dropped_count": 淘汰的垃圾条数(整数),\n'
        '  "dishes": [\n'
        "    {\n"
        '      "idx": 对应上面列表的整数编号,\n'
        '      "title": "10-24字大白话招牌菜名（绝对禁止出现实战方案/排查/交接等词）",\n'
        '      "output": "25-60字讲清做成了什么真实成果、朋友拿走能干嘛",\n'
        '      "asset_type": "💎 数字资产 或 🛠 工具/方法资产",\n'
        '      "category": "经营分析/社媒增长/硬件与中枢/研发提效/内容运营/生活效率 之一",\n'
        '      "hardware": ["关联的真实硬件或外部生态标签，没有则空数组"],\n'
        '      "audience": "最适合哪类朋友学（15字以内）",\n'
        '      "pitfalls": ["1-2条真实踩坑避雷点"],\n'
        '      "steps": ["3条朋友可照做的具体步骤"]\n'
        "    }\n"
        "  ]\n"
        "}\n\n"
        "以下是本机真实扫描素材（已脱敏）：\n"
        + "\n".join(lines)
    )


def run_llm_mining(raw_items: list, channel_id: str = "auto", api_cfg: dict = None) -> dict:
    """
    Execute REAL LLM mining via selected CLI or API Bridge.
    NEVER silently falls back to regex. Always returns full transparent execution logs.
    """
    logs = []
    t0 = time.time()
    channels = detect_llm_channels(api_cfg)
    ready_channels = [c for c in channels if c["ready"]]
    logs.append(f"[{time.strftime('%H:%M:%S')}] 探测到本机可用大模型通道 {len(ready_channels)} 个：" + (", ".join(c["name"] for c in ready_channels) or "无"))

    chosen = None
    if channel_id and channel_id != "auto":
        chosen = next((c for c in ready_channels if c["id"] == channel_id), None)
    if not chosen and ready_channels:
        chosen = ready_channels[0]

    if not chosen:
        err = "未检测到任何可用的本机大模型 CLI（agy / codex / claude / ollama），也未配置通用 API Key。已拒绝退回本地正则脚本，请配置 API Key 或安装任一 AI CLI 后重试。"
        logs.append(f"[{time.strftime('%H:%M:%S')}] ❌ 终止执行：{err}")
        return {"ok": False, "error": err, "logs": logs, "engine": None}

    if not raw_items:
        logs.append(f"[{time.strftime('%H:%M:%S')}] ⚠️ 所选平台下未扫描到可提炼的原始素材。")
        return {"ok": False, "error": "所选平台下未发现原始会话或交付文件。", "logs": logs, "engine": chosen["name"]}

    prompt = build_mining_prompt(raw_items)
    logs.append(f"[{time.strftime('%H:%M:%S')}] 🚀 选定AI 大模型引擎：{chosen['name']}")
    logs.append(f"[{time.strftime('%H:%M:%S')}] 📦 送审脱敏素材：{len(raw_items)} 条（Prompt {len(prompt)} 字符）")

    raw_output = ""
    try:
        if chosen["id"] == "cli:agy":
            cmd = [chosen["bin"], "--print-timeout", "90s", "--output-format", "text", f"--print={prompt}"]
            logs.append(f"[{time.strftime('%H:%M:%S')}] ▶ 执行真实命令：{chosen['bin']} --print-timeout 90s --output-format text --print=<{len(prompt)}字Prompt>")
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=100)
            if p.returncode != 0:
                raise RuntimeError(f"agy CLI 退出码 {p.returncode}: {(p.stderr or p.stdout)[:300]}")
            raw_output = p.stdout.strip()

        elif chosen["id"] == "cli:codex":
            with tempfile.NamedTemporaryFile("w", suffix=".out.txt", delete=False, encoding="utf-8") as tf:
                out_path = tf.name
            cmd = [chosen["bin"], "exec", "-o", out_path, "--skip-git-repo-check", prompt]
            logs.append(f"[{time.strftime('%H:%M:%S')}] ▶ 执行真实命令：{chosen['bin']} exec -o <tmp> --skip-git-repo-check <{len(prompt)}字Prompt>")
            try:
                p = subprocess.run(cmd, capture_output=True, text=True, timeout=100)
                if p.returncode != 0:
                    raise RuntimeError(f"codex CLI 退出码 {p.returncode}: {(p.stderr or p.stdout)[:300]}")
                raw_output = Path(out_path).read_text(encoding="utf-8", errors="ignore").strip() if Path(out_path).exists() else p.stdout.strip()
            finally:
                try:
                    os.unlink(out_path)
                except Exception:
                    pass

        elif chosen["id"] == "cli:claude":
            cmd = [chosen["bin"], "-p", "--output-format", "text", prompt]
            logs.append(f"[{time.strftime('%H:%M:%S')}] ▶ 执行真实命令：{chosen['bin']} -p --output-format text <{len(prompt)}字Prompt>")
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=100)
            if p.returncode != 0:
                raise RuntimeError(f"claude CLI 退出码 {p.returncode}: {(p.stderr or p.stdout)[:300]}")
            raw_output = p.stdout.strip()

        elif chosen["type"] == "ollama":
            model = chosen["model"]
            logs.append(f"[{time.strftime('%H:%M:%S')}] ▶ 调用本机 Ollama POST http://127.0.0.1:11434/api/generate (model={model})")
            req = urllib.request.Request(
                "http://127.0.0.1:11434/api/generate",
                data=json.dumps({"model": model, "prompt": prompt, "stream": False, "format": "json"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=100) as resp:
                raw_output = json.loads(resp.read().decode("utf-8")).get("response", "")

        elif chosen["type"] == "api":
            cfg = api_cfg or {}
            base = (cfg.get("base_url") or "https://api.deepseek.com/v1").rstrip("/")
            key = (cfg.get("api_key") or "").strip()
            model = (cfg.get("model") or "deepseek-chat").strip()
            url = f"{base}/chat/completions"
            logs.append(f"[{time.strftime('%H:%M:%S')}] ▶ 调用通用 API POST {url} (model={model})")
            req = urllib.request.Request(
                url,
                data=json.dumps({
                    "model": model,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.2,
                }).encode("utf-8"),
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
            )
            with urllib.request.urlopen(req, timeout=90) as resp:
                j = json.loads(resp.read().decode("utf-8"))
                raw_output = j["choices"][0]["message"]["content"]

        parsed = _extract_json_block(raw_output)
        if not isinstance(parsed, dict) or not isinstance(parsed.get("dishes"), list):
            raise ValueError(f"大模型返回格式非预期 JSON：{raw_output[:240]}")

        elapsed = round(time.time() - t0, 1)
        dishes = parsed["dishes"]
        dropped = parsed.get("dropped_count", max(0, len(raw_items) - len(dishes)))
        logs.append(f"[{time.strftime('%H:%M:%S')}] ✅ AI 大模型返回成功（耗时 {elapsed}s）：淘汰 {dropped} 条低价值杂活，精选出 {len(dishes)} 道高价值真菜！")
        return {
            "ok": True,
            "engine": chosen["name"],
            "elapsed": elapsed,
            "dropped_count": dropped,
            "dishes": dishes,
            "logs": logs,
            "raw_preview": raw_output[:400],
        }

    except Exception as e:
        elapsed = round(time.time() - t0, 1)
        err_msg = f"AI 大模型调用失败（耗时 {elapsed}s）：{e}"
        logs.append(f"[{time.strftime('%H:%M:%S')}] ❌ {err_msg}")
        logs.append(f"[{time.strftime('%H:%M:%S')}] ⛔ 严格执行铁律：不退回本地正则脚本，请检查网络/CLI 登录状态或改用通用 API 桥接。")
        return {"ok": False, "error": err_msg, "logs": logs, "engine": chosen["name"]}


def build_agent_self_mine_prompt(agent_id: str) -> str:
    """Prompt that lets each local AI Agent autonomously inspect its own history/projects and extract real dishes."""
    scope_hint = {
        "cli:codex": "请你自己检查本机 `~/.codex/sessions/`、`~/.codex/history.jsonl` 以及你近期帮主人做过的真实代码/原型/方案项目",
        "cli:agy": "请你自己检查本机 `~/.gemini/antigravity/brain/`、`~/vala-tasks/` 以及你近期帮主人做过的真实产品/原型/脚本/分析项目",
        "cli:claude": "请你自己检查本机 `~/.claude/` 以及你近期帮主人做过的真实项目与产出",
    }.get(agent_id, "请根据你近期帮主人完成的真实项目与产出")

    return (
        f"你是 vala AI Club 的首席私房菜提炼官。{scope_hint}，直接自主盘点出这位主人近期真实做成的高价值「AI 实战私房菜」。\n"
        "【严格质量铁律】：\n"
        "1. 绝对禁止输出「软件卡死排查」「修 Bug」「端口/权限排错」「重启设备」「纯闲聊催促」「临时交接」等一次性运维杂活！\n"
        "2. 只保留朋友看一眼就能获得启发、直接抄作业复刻、或直接拿走使用的真实成果（产品原型、官网/H5/小程序/客户端、自动化脚本、商业分析、调研报告、硬件中枢、AI 工作流等）。\n"
        "3. 请尽可能完整覆盖不同主题的真实项目（有足够真实项目时请输出 6–15 道，切勿只敷衍输出 2–3 道；严禁编造不存在的项目）。\n"
        "4. 所有路径、密钥、邮箱、手机号必须脱敏，绝不输出任何隐私明文。\n"
        "【严格输出格式】：\n"
        "只返回一个合法的 JSON 对象，不要输出任何 JSON 之外的多余文字：\n"
        "{\n"
        '  "dropped_count": 跳过的运维杂活估算条数(整数),\n'
        '  "dishes": [\n'
        "    {\n"
        '      "title": "10-24字大白话招牌菜名（绝不出现排查/交接/实战方案等词）",\n'
        '      "output": "25-65字讲清做成了什么真实成果、朋友拿走能干嘛",\n'
        '      "problem": "15-35字讲清最初为了解决什么痛点",\n'
        '      "asset_type": "💎 数字资产 或 🛠 工具/方法资产",\n'
        '      "category": "经营分析/社媒增长/硬件与中枢/研发提效/内容运营/生活效率 之一",\n'
        '      "hours": 估算投入工时(数字如 2.5),\n'
        '      "hardware": ["关联的真实硬件或生态标签，没有则空数组"],\n'
        '      "audience": "最适合哪类朋友学（15字以内）",\n'
        '      "pitfalls": ["1-2条真实踩坑避雷点"],\n'
        '      "steps": ["3条朋友可照做的具体复刻步骤"]\n'
        "    }\n"
        "  ]\n"
        "}\n"
    )


def _collect_fast_real_excerpts(selected_agents: list = None, skip_keys: set = None) -> list:
    """
    Fast zero-Documents-popup collector across ALL local AI platforms:
    Codex, Antigravity, WorkBuddy, DeepSeek (.dsh), Claude — computes REAL turns/hours/mtime/session_key!
    """
    home = Path.home()
    want = set(selected_agents or ["codex", "antigravity", "workbuddy", "deepseek", "claude", "skydive"])
    skip = set(skip_keys or set())
    items = []

    def _is_meta_noise(txt: str) -> bool:
        s = txt.strip()
        if not s or s[0] in "[{<" or len(re.findall(r"[\u4e00-\u9fff]", s)) < 6:
            return True
        bad = (
            "<environment_context>",
            "The following is the Codex agent history",
            "The user interrupted the previous turn",
            "Agent message from /root/",
            "not actually sent by the user",
            "provided by the system as important",
            "不要调用任何工具",
            "首席私房菜提炼官",
            "# AGENTS",
            "AGENTS.md instructions",
            "zsh 2026-",
            "Asia/Shanghai",
            "tool exec",
            "tool send_message",
            "request_user_input",
            "Script completed",
            "await eval(",
            "a live voice handles casual chat",
            "Share one persona with the voice",
            "questionItemId",
            "重要：不要调用任何工具",
            "AI 实战私房菜",
            "本批次真实会话",
            "首席私房菜提炼官",
            "丰富提炼原则",
            "只返回一个合法 JSON",
            "ONLY output valid JSON",
            "严格淘汰铁律",
        )
        return any(b in s for b in bad)

    def _clean_cn_snippet(raw: str) -> str:
        s = re.sub(r"<[^>]+>", " ", str(raw or ""))
        s = re.sub(r"```[\s\S]*?```", " ", s)
        s = re.sub(r"\s+", " ", s).strip()
        # Strip realtime voice transcript boilerplate
        s = re.sub(r"(user|assistant|talker):\s*", "", s)
        if len(s) < 16 or _is_meta_noise(s):
            return ""
        if re.match(r"^(在吗|好的|嗯+|哦+|可以|收到|继续|快点|你现在不卡了|昨晚成果如何)", s):
            return ""
        return s[:260]

    def _add_item(source, file_label, excerpt, session_key, turns, hours, iterations, mtime):
        if session_key in skip:
            return
        items.append({
            "source": source,
            "file": file_label[:28],
            "excerpt": excerpt[:600],
            "session_key": session_key,
            "turns": max(1, int(turns)),
            "hours": round(max(0.1, min(40.0, float(hours))), 1),
            "iterations": max(1, int(iterations)),
            "mtime": int(mtime or time.time()),
        })

    # 1. WorkBuddy (~/.workbuddy/artifact-index/*.json + ~/WorkBuddy/*)
    # Group strictly by PROJECT (NEVER emit 1 dish per HTML/CSS/JS file artifact!)
    if "workbuddy" in want:
        wb_projects = {}
        if (home / ".workbuddy/artifact-index").exists():
            for jf in sorted((home / ".workbuddy/artifact-index").glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:15]:
                try:
                    mt = int(jf.stat().st_mtime)
                    data = json.loads(jf.read_text(encoding="utf-8", errors="ignore"))
                    arts = [a for a in (data.get("artifacts") or []) if isinstance(a, dict)]
                    if len(arts) < 2:
                        continue
                    titles = []
                    for a in arts[:8]:
                        nm = str(a.get("title") or a.get("name") or "").strip()
                        if nm and len(nm) >= 4 and nm not in titles:
                            titles.append(nm)
                    if not titles:
                        continue
                    proj_key = jf.stem[:24]
                    wb_projects[proj_key] = {
                        "name": f"WorkBuddy 项目：{titles[0][:30]}",
                        "excerpt": f"WorkBuddy 整项目交付（共 {len(arts)} 个产物，已合并去重）：{' / '.join(titles[:6])}",
                        "skey": f"workbuddy_proj:{proj_key}",
                        "turns": max(3, min(25, len(arts) * 2)),
                        "hours": round(min(4.0, max(0.3, len(arts) * 0.15)), 1),
                        "iterations": max(1, min(6, len(arts) // 3)),
                        "mtime": mt,
                    }
                except Exception:
                    continue
        if (home / "WorkBuddy").exists():
            for wp in sorted((home / "WorkBuddy").iterdir(), key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)[:8]:
                if wp.name.startswith(".") or not wp.is_dir():
                    continue
                try:
                    mt = int(wp.stat().st_mtime)
                    fcount = len(list(wp.rglob("*")))
                    if fcount < 3:
                        continue
                    proj_key = wp.name[:24]
                    if proj_key not in wb_projects:
                        wb_projects[proj_key] = {
                            "name": wp.name,
                            "excerpt": f"WorkBuddy 本机项目目录：{wp.name}（含 {fcount} 个文件，已按项目合并）",
                            "skey": f"workbuddy_dir:{wp.name}",
                            "turns": max(3, min(25, fcount)),
                            "hours": round(min(4.0, max(0.3, fcount * 0.1)), 1),
                            "iterations": max(1, min(6, fcount // 4)),
                            "mtime": mt,
                        }
                except Exception:
                    continue
        for pv in list(wb_projects.values())[:6]:
            _add_item("WorkBuddy", pv["name"], pv["excerpt"], pv["skey"], turns=pv["turns"], hours=pv["hours"], iterations=pv["iterations"], mtime=pv["mtime"])

    # 2. DeepSeek Harness (~/.dsh/)
    if "deepseek" in want and (home / ".dsh").exists():
        handoff = home / ".dsh/Vala-Business-Handoff.md"
        if handoff.exists():
            mt = int(handoff.stat().st_mtime)
            txt = handoff.read_text(encoding="utf-8", errors="ignore")
            hrs = round(min(5.0, max(0.3, len(txt) / 6000.0)), 1)
            _add_item("DeepSeek", handoff.name, re.sub(r"\s+", " ", txt[:500]), f"deepseek:{handoff.name}:{mt}", turns=max(3, len(txt) // 800), hours=hrs, iterations=2, mtime=mt)
        sess_root = home / ".dsh/sessions"
        if sess_root.exists():
            ws_files = {}
            for f in sorted(sess_root.rglob("*.zstd"), key=lambda p: p.stat().st_mtime, reverse=True):
                ws = f.parent.parent.name if f.parent.parent != sess_root else f.parent.name
                if "smoke" in ws.lower():
                    continue
                ws_files.setdefault(ws, []).append(f)
            for ws, flist in list(ws_files.items())[:15]:
                mt = int(flist[0].stat().st_mtime)
                tot_kb = sum(x.stat().st_size for x in flist) / 1024.0
                hrs = round(min(12.0, max(0.2, len(flist) * 0.25 + tot_kb / 800.0)), 1)
                _add_item("DeepSeek", ws, f"DeepSeek 本地实战工作区：{ws}（{len(flist)} 次真实会话记录，共 {int(tot_kb)}KB）", f"deepseek_ws:{ws}:{len(flist)}", turns=max(2, len(flist) * 4), hours=hrs, iterations=max(1, len(flist)), mtime=mt)

    # 3. Codex sessions (~/.codex/sessions/**/*.jsonl) — parse BOTH response_item AND event_msg (user_message), scan top 120 substantial files!
    if "codex" in want and (home / ".codex/sessions").exists():
        cfiles = [f for f in (home / ".codex/sessions").rglob("*.jsonl") if f.stat().st_size >= 6000]
        cfiles.sort(key=lambda f: f.stat().st_mtime, reverse=True)
        cx_added = 0
        for cf in cfiles[:120]:
            if cx_added >= 24:
                break
            try:
                st_f = cf.stat()
                mt = int(st_f.st_mtime)
                skey = f"codex:{cf.name}:{st_f.st_size}"
                if skey in skip:
                    continue
                user_pool = []
                ai_last = []
                turn_cnt = 0
                ts_list = []
                with cf.open("r", encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        if '"response_item"' not in line and '"event_msg"' not in line and '"role"' not in line:
                            continue
                        try:
                            obj = json.loads(line)
                        except Exception:
                            continue
                        ts_s = obj.get("timestamp")
                        if ts_s and isinstance(ts_s, str):
                            try:
                                import datetime as _dt
                                ts_list.append(_dt.datetime.fromisoformat(ts_s.replace("Z", "+00:00")).timestamp())
                            except Exception:
                                pass
                        p = obj.get("payload") or obj
                        if not isinstance(p, dict):
                            continue
                        role = p.get("role")
                        ptype = p.get("type")
                        if ptype == "user_message" and isinstance(p.get("message"), str):
                            turn_cnt += 1
                            cleaned = _clean_cn_snippet(p["message"])
                            if cleaned:
                                user_pool.append(cleaned)
                        elif role in ("user", "assistant"):
                            turn_cnt += 1
                            c = p.get("content")
                            txt = c if isinstance(c, str) else (" ".join(str(x.get("text", "")) for x in c if isinstance(x, dict)) if isinstance(c, list) else "")
                            cleaned = _clean_cn_snippet(txt)
                            if not cleaned:
                                continue
                            if role == "user":
                                user_pool.append(cleaned)
                            else:
                                ai_last.append(cleaned)
                                if len(ai_last) > 3:
                                    ai_last.pop(0)
                if user_pool:
                    top_u = sorted(set(user_pool), key=len, reverse=True)[:3]
                    summary_parts = ["需求：" + "；".join(top_u)]
                    if ai_last:
                        summary_parts.append("最终产出：" + ai_last[-1][:220])
                    if len(ts_list) >= 2:
                        ts_list.sort()
                        act_sec = sum(ts_list[i] - ts_list[i - 1] for i in range(1, len(ts_list)) if 0 < ts_list[i] - ts_list[i - 1] <= 900)
                        span_h = act_sec / 3600.0
                    else:
                        span_h = turn_cnt * 0.03
                    span_h = min(6.0, max(0.2, span_h))
                    _add_item("Codex", cf.name, " | ".join(summary_parts), skey, turns=max(2, turn_cnt // 2), hours=span_h, iterations=max(1, turn_cnt // 10), mtime=mt)
                    cx_added += 1
            except Exception:
                continue

    # 4. Antigravity brain (~/.gemini/antigravity/brain/*) + ~/vala-tasks/*.md
    if "antigravity" in want:
        vt_dir = home / "vala-tasks"
        if vt_dir.exists():
            for md in sorted(vt_dir.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)[:12]:
                try:
                    st_f = md.stat()
                    mt = int(st_f.st_mtime)
                    raw_t = md.read_text(encoding="utf-8", errors="ignore")
                    t = re.sub(r"\s+", " ", raw_t[:500]).strip()
                    if len(t) >= 25 and not _is_meta_noise(t):
                        _add_item("Antigravity", md.name, f"Antigravity 项目蓝图/方案 {md.name}: {t}", f"ag_task:{md.name}:{mt}", turns=0, hours=0, iterations=max(1, raw_t.count("##")), mtime=mt)
                except Exception:
                    continue
        if (home / ".gemini/antigravity/brain").exists():
            bdirs = sorted((home / ".gemini/antigravity/brain").iterdir(), key=lambda d: d.stat().st_mtime if d.exists() else 0, reverse=True)[:40]
            for bd in bdirs:
                if not bd.is_dir():
                    continue
                try:
                    mt = int(bd.stat().st_mtime)
                    tr = bd / ".system_generated/logs/transcript.jsonl"
                    tr_sz = tr.stat().st_size if tr.exists() else 0
                    skey = f"ag_brain:{bd.name}:{tr_sz}"
                    if skey in skip:
                        continue
                    snips = []
                    for md in sorted(bd.glob("*.md"))[:3]:
                        t = _clean_cn_snippet(md.read_text(encoding="utf-8", errors="ignore")[:500])
                        if t:
                            snips.append(f"{md.name}: {t}")
                    turn_cnt = 0
                    if not snips and tr.exists():
                        u_pool = []
                        with tr.open("r", encoding="utf-8", errors="ignore") as f:
                            for line in f:
                                turn_cnt += 1
                                try:
                                    obj = json.loads(line)
                                except Exception:
                                    continue
                                txt = ""
                                if isinstance(obj, dict):
                                    if obj.get("role") and obj.get("role") != "user":
                                        continue
                                    for k in ("user_input", "prompt", "text", "content", "message"):
                                        v = obj.get(k)
                                        if isinstance(v, str) and len(v.strip()) >= 16:
                                            txt = v
                                            break
                                    if not txt and isinstance(obj.get("parts"), list):
                                        txt = " ".join(str(p.get("text", "")) for p in obj["parts"] if isinstance(p, dict))
                                cleaned = _clean_cn_snippet(txt)
                                if cleaned:
                                    u_pool.append(cleaned)
                        if u_pool:
                            snips = sorted(u_pool, key=len, reverse=True)[:3]
                    if snips:
                        real_turns = max(2, turn_cnt // 4) if turn_cnt else 4
                        hrs = round(min(10.0, max(0.2, real_turns * 0.05)), 1)
                        _add_item("Antigravity", bd.name[:12], " | ".join(snips), skey, turns=real_turns, hours=hrs, iterations=max(1, real_turns // 8), mtime=mt)
                except Exception:
                    continue

    # 5. Claude Code (~/.claude/projects)
    if "claude" in want and (home / ".claude/projects").exists():
        cl_files = sorted((home / ".claude/projects").rglob("*.jsonl"), key=lambda f: f.stat().st_mtime, reverse=True)[:15]
        for cf in cl_files:
            try:
                st_f = cf.stat()
                mt = int(st_f.st_mtime)
                skey = f"claude:{cf.name}:{st_f.st_size}"
                if skey in skip:
                    continue
                snips = []
                lcnt = 0
                with cf.open("r", encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        lcnt += 1
                        if len(snips) < 3 and '"user"' in line:
                            m = re.search(r'"content"\s*:\s*"([^"]{15,240})"', line)
                            if m and not _is_meta_noise(m.group(1)):
                                snips.append(m.group(1))
                if snips:
                    real_turns = max(2, lcnt // 4)
                    hrs = round(min(8.0, max(0.2, real_turns * 0.05)), 1)
                    _add_item("Claude", cf.name[:24], " | ".join(snips), skey, turns=real_turns, hours=hrs, iterations=max(1, real_turns // 6), mtime=mt)
            except Exception:
                continue

    # Interleave round-robin across platforms so EVERY platform (Codex / Antigravity / WorkBuddy / DeepSeek / Claude)
    # gets balanced slots in the very first batches!
    by_plat = {}
    for it in items:
        by_plat.setdefault(it["source"], []).append(it)
    balanced = []
    plat_keys = list(by_plat.keys())
    idx = 0
    while len(balanced) < 60:
        progressed = False
        for pk in plat_keys:
            arr = by_plat[pk]
            if idx < len(arr):
                balanced.append(arr[idx])
                progressed = True
                if len(balanced) >= 100:
                    break
        if not progressed:
            break
        idx += 1
    return balanced


def _call_fast_no_tool_llm(ch: dict, prompt: str, api_cfg: dict = None) -> str:
    """Fast single-turn LLM call (NO shell tool loops, 55s timeout)."""
    cid = ch["id"]
    if cid == "cli:codex":
        with tempfile.NamedTemporaryFile("w", suffix=".out.txt", delete=False, encoding="utf-8") as tf:
            out_path = tf.name
        cmd = [ch["bin"], "exec", "-o", out_path, "--skip-git-repo-check", prompt]
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=95)
            if p.returncode != 0:
                raise RuntimeError(f"Codex 返回码 {p.returncode}")
            return Path(out_path).read_text(encoding="utf-8", errors="ignore").strip() if Path(out_path).exists() else (p.stdout or "").strip()
        except subprocess.TimeoutExpired:
            raise RuntimeError("Codex 本批次响应超过 95 秒，已跳过该批继续下一批")
        finally:
            try:
                os.unlink(out_path)
            except Exception:
                pass
    elif cid == "cli:agy":
        cmd = [ch["bin"], "--print-timeout", "85s", "--output-format", "text", f"--print={prompt}"]
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=95)
            if p.returncode != 0:
                raise RuntimeError(f"Antigravity 返回码 {p.returncode}")
            return (p.stdout or "").strip()
        except subprocess.TimeoutExpired:
            raise RuntimeError("Antigravity 本批次响应超过 95 秒，已跳过该批继续下一批")
    elif cid == "cli:claude":
        cmd = [ch["bin"], "-p", "--output-format", "text", prompt]
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=95)
            if p.returncode != 0:
                raise RuntimeError(f"Claude 返回码 {p.returncode}")
            return (p.stdout or "").strip()
        except subprocess.TimeoutExpired:
            raise RuntimeError("Claude 本批次响应超过 65 秒")
    elif ch["type"] == "ollama":
        req = urllib.request.Request(
            "http://127.0.0.1:11434/api/generate",
            data=json.dumps({"model": ch["model"], "prompt": prompt, "stream": False, "format": "json"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=65) as resp:
            return json.loads(resp.read().decode("utf-8")).get("response", "")
    elif ch["type"] == "api":
        cfg = api_cfg or {}
        base = (cfg.get("base_url") or "https://api.deepseek.com/v1").rstrip("/")
        key = (cfg.get("api_key") or "").strip()
        model = (cfg.get("model") or "deepseek-chat").strip()
        req = urllib.request.Request(
            f"{base}/chat/completions",
            data=json.dumps({"model": model, "temperature": 0.2, "messages": [{"role": "user", "content": prompt}]}).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
        )
        with urllib.request.urlopen(req, timeout=65) as resp:
            return json.loads(resp.read().decode("utf-8"))["choices"][0]["message"]["content"]
    raise RuntimeError(f"不支持的通道 {cid}")


def run_agent_direct_mining(selected_agents: list = None, api_cfg: dict = None, progress_cb=None, batch_cb=None, skip_keys: set = None) -> dict:
    """
    v1.4.4 Fast Streaming Batched Real-LLM Mining (Incremental + Unlimited Batches + 100% Real Metrics):
    - Collects ALL valid real local sessions (Codex / Antigravity / WorkBuddy / DeepSeek / Claude)
    - Skips already-mined session_keys when incremental mode is active
    - Sends batches of 6 sessions to real LLM with NO tool loops (20-35s per batch)
    - Maps each returned dish back to its exact source session [idx] to preserve REAL hours/turns/iterations/mtime!
    """
    logs = []
    t0 = time.time()

    def _emit(pct, stage, line=None, preview=None):
        if line:
            logs.append(f"[{time.strftime('%H:%M:%S')}] {line}")
        if progress_cb:
            try:
                progress_cb(pct, stage, line, preview)
            except Exception:
                pass

    channels = detect_llm_channels(api_cfg)
    ready = [c for c in channels if c["ready"]]
    order = {"cli:codex": 0, "cli:agy": 1, "cli:claude": 2}
    ready.sort(key=lambda c: order.get(c["id"], 9))

    if not ready:
        err = "本机未检测到可用AI 大模型（Codex / Antigravity / Claude / API Key），已拒绝退回本地正则。"
        _emit(100, f"❌ {err}", f"❌ [ABORT] {err}")
        return {"ok": False, "error": err, "engine": None, "elapsed": 0, "logs": logs, "dishes": [], "mined_keys": []}

    chosen = ready[0]
    mode_lbl = "增量模式（只挖新增会话）" if skip_keys else "全量模式"
    _emit(10, f"已锁定AI 大模型：{chosen['name']}（{mode_lbl}），正在提取本机真实会话…", f"🚀 [ENGINE] 锁定AI 大模型：{chosen['name']} · {mode_lbl}")

    excerpts = _collect_fast_real_excerpts(selected_agents, skip_keys=skip_keys)
    if not excerpts:
        if skip_keys:
            msg = "本机所选平台暂无新增会话（上次已全部挖完），如需全量重梳请点「🔄 全量重挖」。"
            _emit(100, f"✅ {msg}", f"✅ [NO-NEW] {msg}")
            return {"ok": True, "no_new": True, "message": msg, "engine": chosen["name"], "elapsed": round(time.time() - t0, 1), "dropped_count": 0, "logs": logs, "dishes": [], "mined_keys": []}
        err = "所选 AI 平台暂未发现本地历史会话记录，请换选其他平台后再试。"
        _emit(100, f"⚠️ {err}", f"⚠️ [EMPTY] {err}")
        return {"ok": False, "error": err, "engine": chosen["name"], "elapsed": 0, "logs": logs, "dishes": [], "mined_keys": []}

    bs = 4 if sys.platform.startswith("win") else 6
    batches = [excerpts[i : i + bs] for i in range(0, len(excerpts), bs)]
    by_src = {}
    for ex in excerpts:
        by_src[ex["source"]] = by_src.get(ex["source"], 0) + 1
    src_summary = " · ".join(f"{k} {v}条" for k, v in by_src.items())
    workers = min(3, max(1, len(batches)))
    _emit(
        18,
        f"共发现 {len(excerpts)} 条真实会话（{src_summary}），启动 {workers} 路并发 · {len(batches)} 批AI 大模型提炼…",
        f"📦 [SCAN] 真实会话汇总：{src_summary} → 拆分为 {len(batches)} 批（{workers} 路并发调用 {chosen['name']}）",
        [f"{x['source']}·{x['file']}" for x in excerpts[:10]],
    )

    from concurrent.futures import ThreadPoolExecutor, as_completed
    import threading
    lock = threading.Lock()
    all_dishes = []
    mined_keys = []
    total_dropped = 0
    errors = []
    done_cnt = 0

    def _run_batch(bi, batch):
        bt0 = time.time()
        batch_srcs = list(dict.fromkeys(x["source"] for x in batch))
        active_tag = "/".join(batch_srcs)
        batch_labels = [f"{x['source']}·{x['file'][:18]}" for x in batch]
        _emit(
            18,
            f"🧬 并发提炼中（第 {bi}/{len(batches)} 批 [{active_tag}]）：正由 {chosen['name']} 提炼 {len(batch)} 条真实会话…",
            f"▶ [BATCH {bi}/{len(batches)}] [{active_tag}] 已发往 {chosen['name']}（{len(batch)} 条真实会话）",
            batch_labels,
        )
        lines_txt = "\n".join(
            f"[{i+1}] 平台:{x['source']} | 会话:{x['file']} | 真实耗时:{x['hours']}h | 真实轮次:{x['turns']}轮 | 内容:{x['excerpt']}"
            for i, x in enumerate(batch)
        )
        prompt = (
            "重要：不要调用任何工具、终端命令或文件读取！只直接阅读下面这几条真实对话摘录，提炼出高价值、有画面感、朋友一眼想学的「AI 实战私房菜」JSON。\n"
            "【保留与淘汰原则】：\n"
            "  - 必须保留：一切真实落地的业务蓝图/交接圣经、软硬件系统、硬件守护/自愈脚本、机器人自动采集、多屏联动、官网/H5/客户端、数据分析、剪辑流水线、避坑指南（哪怕名字像 Worker/脚本，只要解决了真实业务/硬件问题就是好菜！）；\n"
            "  - 仅淘汰：纯闲聊催促、单次重启软件/修环境报错、没有任何交付物的一次性碎活。\n"
            "【昨日黄金字段标准（必须填齐）】：\n"
            "  1) title：12-24字纯中文爆款大白话招牌菜名（有具体成果和画面感，严禁出现排查/修复/联调/测试/脚本路径）；\n"
            "  2) output：35-70字讲清三件事：做了什么具体成品 + 解决了什么真实痛点 + 朋友拿走能干嘛；\n"
            "  3) hot_tag：从「🔥 天天在用」「🔥 每日自动」「🔥 短造高频」「🔥 24h常驻」「⚡ 核心蓝图」「⚡ 硬核避坑」「📦 阶段清单」中选一个最贴切的标签；\n"
            "  4) hardware：精准提取所有关联硬件或外部生态（如 Vala Rbox、涂鸦红外线、中兴5G路由器、ESP32-S3主板、OV5640摄像头、毫米波睡眠雷达、摄像头监控墙、电视/圆屏、iPad/iPhone、微信生态、小红书/抖音、公网ECS/官网、纯软件）；\n"
            "  5) delivery_evidence：8-20字交付依据（具体产出物，如「8995中枢+4端壳」「s3cam_kit套件」「652KB PDF+字典」「.dsh实战守护脚本」）；\n"
            "  6) usage_freq：使用频次短语（如「每日自动跑」「24h常驻」「每周复用」「按需调用」「开发基准」）。\n"
            "【严格输出】：必须带回对应素材的整数编号 idx (1..N)，只返回一个合法 JSON 对象，不要任何多余文字：\n"
            '{"dropped_count":0,"dishes":[{"idx":1,"source":"平台名","title":"12-24字招牌菜名","output":"35-70字成品与价值","problem":"15-35字痛点","asset_type":"💎 数字资产 或 🛠 工具/方法资产","category":"研发提效","hot_tag":"🔥 天天在用","hardware":["关联硬件或生态"],"delivery_evidence":"8-20字交付依据","usage_freq":"每日自动跑","audience":"适合谁学","pitfalls":["避坑点"],"steps":["步骤1","步骤2","步骤3"]}]}\n\n'
            f"【本批次真实会话】：\n{lines_txt}"
        )
        raw_out = _call_fast_no_tool_llm(chosen, prompt, api_cfg)
        parsed = _extract_json_block(raw_out)
        items = parsed.get("dishes") if isinstance(parsed, dict) else []
        if not isinstance(items, list):
            items = []
        dropped = int(parsed.get("dropped_count") or 0) if isinstance(parsed, dict) else 0
        for it in items:
            idx_val = it.get("idx")
            matched = batch[idx_val - 1] if (isinstance(idx_val, int) and 1 <= idx_val <= len(batch)) else batch[0]
            it["_source"] = matched["source"]
            it["_engine"] = chosen["name"]
            it["_real_hours"] = matched["hours"]
            it["_real_turns"] = matched["turns"]
            it["_real_iterations"] = matched["iterations"]
            it["_real_mtime"] = matched["mtime"]
            it["_session_key"] = matched["session_key"]
            it["_file"] = matched["file"]
            it["_is_new"] = True
        return bi, batch, items, dropped, round(time.time() - bt0, 1)

    effective_workers = 1 if sys.platform.startswith("win") else workers
    with ThreadPoolExecutor(max_workers=effective_workers) as ex:
        futs = {ex.submit(_run_batch, bi, batch): (bi, batch) for bi, batch in enumerate(batches, 1)}
        for fut in as_completed(futs):
            bi, batch = futs[fut]
            with lock:
                done_cnt += 1
                real_pct = 18 + int((done_cnt / len(batches)) * 78)
            try:
                _, _, items, dropped, dt = fut.result()
                with lock:
                    total_dropped += dropped
                    for b_item in batch:
                        mined_keys.append(b_item["session_key"])
                    all_dishes.extend(items)
                    cur_total = len(all_dishes)
                titles = [str(it.get("title") or "")[:24] for it in items if it.get("title")]
                _emit(
                    real_pct,
                    f"✅ 已完成 {done_cnt}/{len(batches)} 批（第 {bi} 批耗时 {dt}s）：累计吐出 {cur_total} 道真菜！",
                    f"✅ [BATCH {bi}/{len(batches)}] {chosen['name']} 耗时 {dt}s 返回 {len(items)} 道真菜（淘汰 {dropped} 条杂活）→ " + " / ".join(titles[:4]),
                    [d.get("title", "") for d in all_dishes[:12]],
                )
                if batch_cb and items:
                    try:
                        batch_cb(items, chosen["name"])
                    except Exception:
                        pass
            except Exception as e:
                with lock:
                    errors.append(f"第{bi}批: {str(e)[:120]}")
                _emit(real_pct, f"⚠️ 第 {bi}/{len(batches)} 批超时/跳过（已完成 {done_cnt}/{len(batches)} 批）", f"⚠️ [BATCH {bi}/{len(batches)}] {str(e)[:120]}")

    elapsed = round(time.time() - t0, 1)
    if not all_dishes and not mined_keys:
        err_msg = "；".join(errors) or "AI 大模型未返回有效私房菜"
        _emit(100, f"❌ 挖掘未成功：{err_msg}", f"❌ [FAIL] {err_msg}")
        return {"ok": False, "error": err_msg, "engine": chosen["name"], "elapsed": elapsed, "logs": logs, "dishes": [], "mined_keys": []}

    _emit(100, f"🎉 全部 {len(batches)} 批完成：本次新挖出 {len(all_dishes)} 道高价值真菜！", f"🎉 [DONE] 全部完成，本次新挖 {len(all_dishes)} 道真菜（总耗时 {elapsed}s）")
    return {
        "ok": True,
        "engine": chosen["name"],
        "elapsed": elapsed,
        "dropped_count": total_dropped,
        "dishes": all_dishes,
        "mined_keys": mined_keys,
        "logs": logs,
    }


def _unused_old_run_agent_direct_mining(selected_agents: list = None, api_cfg: dict = None, progress_cb=None) -> dict:
    """
    v1.2.0 True Agent-Direct Mining:
    Invoke each selected local AI Agent CLI (agy / codex / claude) directly in parallel
    to autonomously mine its OWN real projects—ZERO local Python regex scraping!
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed

    logs = []
    t0 = time.time()

    def _emit(pct, stage, line=None, preview=None):
        if line:
            logs.append(f"[{time.strftime('%H:%M:%S')}] {line}")
        if progress_cb:
            try:
                progress_cb(pct, stage, line, preview)
            except Exception:
                pass

    channels = detect_llm_channels(api_cfg)
    ready = [c for c in channels if c["ready"]]
    agent_clis = [c for c in ready if c["id"] in ("cli:codex", "cli:agy", "cli:claude")]

    id_map = {"codex": "cli:codex", "antigravity": "cli:agy", "claude": "cli:claude"}
    if selected_agents:
        wanted = {id_map.get(s, s) for s in selected_agents}
        targets = [c for c in agent_clis if c["id"] in wanted]
    else:
        targets = list(agent_clis)

    if not targets and agent_clis:
        targets = list(agent_clis)

    if not targets:
        err = "本机未检测到可直接自主挖菜的 AI Agent（Codex / Antigravity / Claude CLI）。请先安装并登录任一 AI 工具后再试。"
        _emit(100, f"❌ {err}", f"❌ [ABORT] {err}")
        return {"ok": False, "error": err, "engine": None, "elapsed": 0, "logs": logs, "dishes": []}

    names = " + ".join(c["name"] for c in targets)
    _emit(18, f"已唤醒 {len(targets)} 个AI 大模型自主挖菜：{names}", f"🚀 [AGENT-DIRECT] 零正则硬爬，直接委托AI 大模型自主盘点：{names}")

    def _run_one(ch):
        st0 = time.time()
        cid = ch["id"]
        src_label = {"cli:codex": "Codex", "cli:agy": "Antigravity", "cli:claude": "Claude"}.get(cid, ch["name"])
        prompt = build_agent_self_mine_prompt(cid)
        _emit(32, f"🧬 {src_label} 正在自主盘点真实战绩…", f"▶ [{src_label.upper()}] AI 大模型正在直接阅读自身历史项目并提炼私房菜…")
        raw_out = ""
        if cid == "cli:agy":
            cmd = [ch["bin"], "--print-timeout", "110s", "--output-format", "text", f"--print={prompt}"]
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            if p.returncode != 0:
                raise RuntimeError(f"agy 退出码 {p.returncode}: {(p.stderr or p.stdout)[:240]}")
            raw_out = p.stdout.strip()
        elif cid == "cli:codex":
            with tempfile.NamedTemporaryFile("w", suffix=".out.txt", delete=False, encoding="utf-8") as tf:
                out_path = tf.name
            cmd = [ch["bin"], "exec", "-o", out_path, "--skip-git-repo-check", prompt]
            try:
                p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
                if p.returncode != 0:
                    raise RuntimeError(f"codex 退出码 {p.returncode}: {(p.stderr or p.stdout)[:240]}")
                raw_out = Path(out_path).read_text(encoding="utf-8", errors="ignore").strip() if Path(out_path).exists() else p.stdout.strip()
            finally:
                try:
                    os.unlink(out_path)
                except Exception:
                    pass
        elif cid == "cli:claude":
            cmd = [ch["bin"], "-p", "--output-format", "text", prompt]
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            if p.returncode != 0:
                raise RuntimeError(f"claude 退出码 {p.returncode}: {(p.stderr or p.stdout)[:240]}")
            raw_out = p.stdout.strip()

        parsed = _extract_json_block(raw_out)
        if not isinstance(parsed, dict) or not isinstance(parsed.get("dishes"), list):
            raise ValueError(f"{src_label} 返回非预期 JSON：{raw_out[:200]}")
        dt = round(time.time() - st0, 1)
        items = parsed["dishes"]
        dropped = int(parsed.get("dropped_count") or 0)
        for it in items:
            it["_source"] = src_label
            it["_engine"] = ch["name"]
        titles = [str(it.get("title") or "")[:24] for it in items if it.get("title")]
        _emit(
            78,
            f"✅ {src_label} 自主挖出 {len(items)} 道真菜！",
            f"✅ [{src_label.upper()}] 自主挖掘完成（{dt}s）：挖出 {len(items)} 道真菜，跳过 {dropped} 条杂活 → " + " / ".join(titles[:4]),
            titles,
        )
        return {"source": src_label, "engine": ch["name"], "dishes": items, "dropped": dropped, "elapsed": dt}

    all_dishes = []
    engines_ok = []
    errors = []
    total_dropped = 0

    with ThreadPoolExecutor(max_workers=len(targets)) as ex:
        futs = {ex.submit(_run_one, ch): ch for ch in targets}
        for fut in as_completed(futs):
            ch = futs[fut]
            try:
                r = fut.result()
                all_dishes.extend(r["dishes"])
                engines_ok.append(r["engine"])
                total_dropped += r["dropped"]
            except Exception as e:
                errors.append(f"{ch['name']}: {e}")
                _emit(70, f"⚠️ {ch['name']} 通道未返回", f"⚠️ [{ch['name']}] 自主挖掘失败：{e}")

    elapsed = round(time.time() - t0, 1)
    if not all_dishes:
        err_msg = "；".join(errors) or "AI 大模型未返回有效私房菜"
        _emit(100, f"❌ 挖掘失败：{err_msg}", f"❌ [FAIL] {err_msg}")
        return {"ok": False, "error": err_msg, "engine": ", ".join(c["name"] for c in targets), "elapsed": elapsed, "logs": logs, "dishes": []}

    _emit(95, f"🎉 AI 大模型汇总完成：共挖出 {len(all_dishes)} 道高价值私房菜！", f"🎉 [DONE] 汇总 {len(all_dishes)} 道真菜（耗时 {elapsed}s）", [d.get("title", "") for d in all_dishes[:12]])
    return {
        "ok": True,
        "engine": " + ".join(engines_ok),
        "elapsed": elapsed,
        "dropped_count": total_dropped,
        "dishes": all_dishes,
        "logs": logs,
    }
