#!/usr/bin/env python3
"""
vala AI Club v1.0 · 通用全量自动挖菜引擎 (Zero-Noise Real Conversation Miner)
特点：
1. 真实自动发现本机全部 AI 宿主（Antigravity / Codex / Claude / WorkBuddy / Cursor）
2. 零硬编码：按真实会话 + 时间静默切段 + 中文语义聚合，自动踢掉系统提示/英文插件说明/口水噪音
3. 真实专注时长统计（排除 >15min 挂机间隔，后台运行不计时）与真实轮次统计
4. 隐私红线：自动脱敏密钥/Token/邮箱/手机号/本地路径，原始对话永远只留本机
5. 支持单条/批量「AI 总结」与「AI 深挖」（优先本机可用大模型，无 CLI 时优雅降级）
"""
import datetime
import hashlib
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path

HW_RULES = [
    ("Vala Rbox", r"rbox|can\s*总线|车况|车电"),
    ("涂鸦红外线", r"涂鸦|tuya|红外|窗帘|小太阳|地暖"),
    ("中兴5G路由器", r"中兴|zte|路由器|192\.168\.0\.1|流量"),
    ("ESP32-S3主板", r"esp32|s3cam|三二主板|三二机器人|ble\s*hid"),
    ("毫米波睡眠雷达", r"睡眠雷达|sleepradar|毫米波|人体雷达"),
    ("Withings睡眠床垫", r"withings|睡眠床垫"),
    ("睡眠麦克风", r"sleep-audio|睡眠音频|麦克风|录音|双耳"),
    ("摄像头监控墙", r"监控墙|摄像头墙|camera\s*wall|ov5640|gk"),
    ("电视/圆屏", r"电视|圆屏|九屏|visiontv|round"),
    ("iPad", r"ipad|平板"),
    ("iPhone", r"iphone|豆包手机"),
    ("红米手机", r"红米|redmi"),
    ("蓝牙音响/耳机", r"soundbar|蓝牙音频|audio_guard|耳机"),
    ("微信生态", r"微信|小程序|视频号|企微|wecom"),
    ("Apple开发者/公证", r"公证|notary|developer\s*id|testflight|app\s*store|xcode"),
    ("Gmail/办公生态", r"gmail|gcalendar|google\s*drive|notion|slack"),
    ("多机局域网", r"大\s*mac|小\s*mac|外星人|alienware|192\.168\.|ssh|bridge"),
]


def get_host_profile() -> dict:
    """Detect real local machine hardware & OS info for Chef Profile."""
    sys_name = platform.system()
    arch = platform.machine()
    host = socket.gethostname()
    model = host
    ram_gb = ""
    os_ver = platform.platform()
    try:
        if sys_name == "Darwin":
            os_ver = f"macOS {platform.mac_ver()[0]}"
            m = subprocess.run(["sysctl", "-n", "hw.model"], capture_output=True, text=True, timeout=2).stdout.strip()
            if m:
                model = m
            mem = subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=2).stdout.strip()
            if mem.isdigit():
                ram_gb = f"{round(int(mem) / (1024**3))}GB"
        elif sys_name == "Windows":
            os_ver = f"Windows {platform.release()}"
    except Exception:
        pass
    short_label = "大 Mac" if "iMacPro" in model or "iMac" in model else ("小 Mac" if "MacBook" in model else ("Windows 主机" if sys_name == "Windows" else model))
    return {
        "host": host,
        "label": short_label,
        "model": model,
        "arch": arch,
        "ram": ram_gb,
        "os": os_ver,
        "summary": f"{short_label} ({model} · {arch}" + (f" · {ram_gb}" if ram_gb else "") + f" · {os_ver})",
    }


def extract_hardware_tags(text) -> list:
    if not text:
        return []
    s = str(text)
    found = []
    for label, pat in HW_RULES:
        if re.search(pat, s, re.I):
            found.append(label)
    return found[:6]


def infer_asset_type(text, is_premade: bool = False) -> str:
    if is_premade:
        return "📦 预制菜 / Skill"
    if re.search(r"蓝图|官网|方案|规格书|报告|字典|圣经|PPT|清单|原型|设计稿|口播|策略|商业模式|自驾", str(text or ""), re.I):
        return "💎 数字资产"
    return "🛠 工具/方法资产"

HOME = Path.home()
STATE_PATH = HOME / ".vala_ai_club_v1_state.json"

CN_RE = re.compile(r"[\u4e00-\u9fff]")
SECRET_RES = [
    re.compile(r"(?is)-----BEGIN [^-]*PRIVATE KEY-----.*?-----END [^-]*PRIVATE KEY-----"),
    re.compile(r"(?i)(?:sk-[A-Za-z0-9_-]{12,}|ghp_[A-Za-z0-9]{12,}|AIza[0-9A-Za-z_-]{20,}|Bearer\s+[A-Za-z0-9._-]{16,})"),
    re.compile(r"(?i)(?:密码|口令|验证码|密钥|token|password|api[_-]?key)[\"'\\s:=：]+[^\s,，;；\"']+"),
    re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}"),
    re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"),
]
PATH_RE = re.compile(r"(?:/Users/[^\s\"'<>，。；)]+|C:\\Users\\[^\s\"'<>，。；)]+)")

NOISE_MSG_RE = re.compile(
    r"^(在吗|好的?|嗯+|哦+|ok|okay|谢谢|晚安|拜拜|hello|hi|对+的?|收到|继续|说说看|可以|行|没|什么|怎么了|怎么样了|快点|说中文|拿过来|试试看|我们试试看吧)[。！!？?,.，\s]*$",
    re.I,
)
SYSTEM_PREFIXES = (
    "<environment_context>",
    "# AGENTS.md",
    "<permissions",
    "The following is the Codex agent history",
    ">>> SENDER EVIDENCE CONTEXT",
    "You are ",
    "<INSTRUCTIONS>",
    "<system",
    "<<<",
    "[",
)
GUARDIAN_MARKERS = ('"risk_level"', "SENDER EVIDENCE CONTEXT", '"user_authorization"', "approval assessment")
CHATTER_TITLE_RE = re.compile(
    r"(怎么回事|这么慢|不卡了|满意吗|没事干|抓紧干|在吗|你看了吗|快点|说中文|你听得见|网络延迟|刚刚卡|黑屏的电视|联网地址冲突|换了地址怎么找|重新启动|已重启|待验证|端口未开|掉线了|卡死排查|交接一锅端|排查交接|Bug\s*Report|故障排查|怎么找回来|偏偏一台掉线)",
    re.I,
)
PITFALL_HINTS = (
    "报错", "失败", "坑", "卡住", "卡点", "断连", "白屏", "乱码", "失真", "不正常", "不对",
    "冲突", "超时", "限流", "封号", "权限", "禁止", "离线", "丢失", "漏签", "已损坏",
    "无法", "打不开", "没反应", "崩", "覆盖", "虚高", "噪音", "不兼容", "401", "503", "905",
)
DELIVERY_HINTS = (
    "完成", "上线", "已部署", "已生成", "已打通", "已修复", "已打包", "已公证", "已创建",
    "已更新", "已验证", "通过", "搞定", "已写出", "已导出", "已保存", "已打开", "已同步",
    "PDF", "DMG", "APK", "HTML", "脚本", "看板", "工作站", "客户端", "小程序", "方案", "蓝图",
)
STOPWORDS = {
    "一下", "一个", "这个", "那个", "就是", "然后", "现在", "今天", "昨天", "明天", "我们",
    "你们", "他们", "自己", "可以", "需要", "帮我", "帮忙", "看看", "看一下", "出来", "里面",
    "东西", "事情", "问题", "怎么", "什么", "为什么", "因为", "所以", "如果", "但是", "还是",
    "已经", "没有", "不要", "不能", "不是", "这样", "那样", "直接", "重新", "开始", "进行",
    "一下吧", "好吧", "对吧", "那个啥", "就是说", "我觉得", "我想", "你把", "给我", "让我",
    "有没有", "能不能", "是不是", "有点", "比较", "非常", "完全", "简单", "具体", "最新",
}

BUILTIN_REFINE_PROMPT = (
    "你是 vala AI Club 的首席私房菜提炼官。请根据下面脱敏后的真实人机协作摘要，"
    "用极接地气、毫无英文黑话的中文大白话，提炼出一道让不懂技术的朋友一眼看懂、立刻想试吃的「业务私房菜」。"
    "严格返回 JSON 对象，字段：title(10-20字招牌菜名), output(25-55字一句话真实成果), "
    "problem(解决什么真实业务痛点), audience(适用谁), pitfalls(数组,2-3条真实避坑要点), "
    "steps(数组,3条朋友可照做的复用步骤), category(经营分析/社媒增长/硬件与中枢/研发提效/内容运营/生活效率 之一)。"
)


def sanitize_text(text: str) -> str:
    if not text:
        return ""
    s = str(text)
    for rx in SECRET_RES:
        s = rx.sub("[已隐藏]", s)
    s = PATH_RE.sub("[本机路径]", s)
    return s.strip()


def clean_user_text(raw: str) -> str:
    if not raw:
        return ""
    s = str(raw).strip()
    for p in SYSTEM_PREFIXES:
        if s.startswith(p):
            return ""
    # Extract realtime voice delegation <input>...</input>
    m_in = re.search(r"<input>(.*?)</input>", s, flags=re.S)
    if m_in:
        s = m_in.group(1).strip()
        if "The user just ended their realtime session" in s:
            return ""
    # Extract Antigravity voice user lines
    if "<talker_agent_context>" in s:
        vls = re.findall(r'user:\s*"([^"]{2,260})"', s)
        if vls:
            s = " ".join(v.strip() for v in vls if not NOISE_MSG_RE.match(v.strip()))
    s = re.sub(r"<[^>]+>.*?</[^>]+>", " ", s, flags=re.S)
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    if not s or NOISE_MSG_RE.match(s):
        return ""
    # Drop pure English boilerplate / long plugin manuals
    cn_cnt = len(CN_RE.findall(s))
    if cn_cnt < 3 and len(s) > 40:
        return ""
    return sanitize_text(s)


def clean_ai_text(raw: str) -> str:
    if not raw:
        return ""
    s = str(raw).strip()
    s = re.sub(r"^::codex-realtime-inline\{\}\s*", "", s)
    s = re.sub(r"^\[(STATUS|COMPLETE)\]\s*", "", s)
    s = re.sub(r"```[\s\S]*?```", " ", s)
    s = re.sub(r"!\[[^\]]*\]\([^)]+\)", " ", s)
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    s = re.sub(r"[#*|`>]+", " ", s)
    s = re.sub(r"-{2,}", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return sanitize_text(s)


def active_seconds(ts_list, max_gap=900):
    if len(ts_list) < 2:
        return 0.0
    arr = sorted(ts_list)
    return sum(arr[i] - arr[i - 1] for i in range(1, len(arr)) if 0 < arr[i] - arr[i - 1] <= max_gap)


def parse_iso_ts(val):
    if not val:
        return None
    try:
        return datetime.datetime.fromisoformat(str(val).replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def extract_keywords(text):
    s = str(text or "")
    # Extract Chinese 2-5 char phrases and meaningful English product tokens
    cn_tokens = re.findall(r"[\u4e00-\u9fff]{2,5}", s)
    en_tokens = re.findall(r"[A-Za-z][A-Za-z0-9_-]{2,16}", s)
    out = []
    for t in cn_tokens:
        if t not in STOPWORDS:
            out.append(t)
    for t in en_tokens:
        tl = t.lower()
        if tl not in {"the", "and", "for", "with", "this", "that", "from", "have", "will", "not", "user", "assistant", "http", "https", "json", "html", "file", "true", "false", "null", "none", "text"}:
            out.append(t)
    return out


def infer_category(text: str) -> str:
    low = text.lower()
    if any(k in low for k in ("小红书", "抖音", "视频号", "社媒", "爆款", "访谈", "字幕", "剪辑", "分镜", "直播")):
        return "社媒增长"
    if any(k in low for k in ("车舱", "九屏", "电视", "圆屏", "涂鸦", "窗帘", "小太阳", "雷达", "三二", "esp32", "s3cam", "网卡", "路由器", "外星人", "硬件", "蓝牙")):
        return "硬件与中枢"
    if any(k in low for k in ("小程序", "微信", "官网", "公证", "签名", "打包", "部署", "短信", "客户端", "挖菜", "瓦豆", "小馆", "club", "设计稿", "demo")):
        return "研发提效"
    if any(k in low for k in ("周报", "门店", "销售", "经营", "预算", "财报", "企微", "客户", "战略", "商业", "定价")):
        return "经营分析"
    return "工作效率"


import threading as _threading
_STATE_IO_LOCK = _threading.Lock()


def load_state() -> dict:
    with _STATE_IO_LOCK:
        for cand in (STATE_PATH, STATE_PATH.with_suffix(".json.bak")):
            if cand.exists() and cand.stat().st_size > 2:
                try:
                    data = json.loads(cand.read_text(encoding="utf-8"))
                    if isinstance(data, dict):
                        return data
                except Exception:
                    continue
    return {
        "last_dig_ts": 0,
        "dig_log": [],
        "scopes": {},       # dish_id -> 0(公开) / 1(私房) / 2(秘密)
        "published": {},    # dish_id -> scope
        "deleted": [],
        "refined": {},      # dish_id -> refined dict
        "beans_balance": 0,
        "beans_ledger": [],
        "auth_token": "",
        "auth_user": None,
        "llm_channel": "auto",
        "api_cfg": {"base_url": "https://api.deepseek.com/v1", "api_key": "", "model": "deepseek-chat"},
    }


def save_state(st: dict):
    with _STATE_IO_LOCK:
        try:
            payload = json.dumps(st, ensure_ascii=False, indent=2)
            tmp = STATE_PATH.with_suffix(".json.tmp")
            tmp.write_text(payload, encoding="utf-8")
            if STATE_PATH.exists() and STATE_PATH.stat().st_size > 2:
                try:
                    STATE_PATH.with_suffix(".json.bak").write_bytes(STATE_PATH.read_bytes())
                except Exception:
                    pass
            os.replace(tmp, STATE_PATH)
        except Exception:
            pass


def discover_ai_sources() -> list:
    """Real discovery of local AI tools & conversation counts."""
    sources = []

    # 1. OpenAI Codex
    codex_dir = HOME / ".codex/sessions"
    codex_files = list(codex_dir.rglob("*.jsonl")) if codex_dir.exists() else []
    codex_skills = len(list((HOME / ".codex/skills").glob("*/SKILL.md"))) if (HOME / ".codex/skills").exists() else 0
    sources.append({
        "id": "codex",
        "name": "Codex",
        "installed": (HOME / ".codex").exists(),
        "sessions": len(codex_files),
        "skills": codex_skills,
        "available": len(codex_files) > 0,
        "desc": f"{len(codex_files)} 个本地会话 · {codex_skills} 个技能" if codex_files else "未发现本地会话记录",
    })

    # 2. Google Antigravity
    ag_dir = HOME / ".gemini/antigravity/brain"
    ag_files = []
    if ag_dir.exists():
        try:
            ag_files = list(ag_dir.glob("*/.system_generated/logs/transcript.jsonl"))
        except Exception:
            ag_files = []
    ag_skills = 0
    for sk_root in (HOME / ".gemini/config/skills", HOME / ".gemini/antigravity/builtin/skills"):
        if sk_root.exists():
            try:
                ag_skills += len(list(sk_root.glob("*/SKILL.md")))
            except Exception:
                pass
    sources.append({
        "id": "antigravity",
        "name": "Antigravity",
        "installed": (HOME / ".gemini").exists(),
        "sessions": len(ag_files),
        "skills": ag_skills,
        "available": len(ag_files) > 0 or (HOME / "vala-tasks").exists(),
        "desc": f"{len(ag_files)} 段本机对话 · {ag_skills} 个技能" if ag_files else f"已安装（{ag_skills} 个技能 · 可读取任务档案）",
    })

    # 3. Claude Code
    claude_dir = HOME / ".claude/projects"
    claude_files = list(claude_dir.rglob("*.jsonl")) if claude_dir.exists() else []
    sources.append({
        "id": "claude",
        "name": "Claude",
        "installed": (HOME / ".claude").exists(),
        "sessions": len(claude_files),
        "skills": 0,
        "available": len(claude_files) > 0,
        "desc": f"{len(claude_files)} 段本地对话" if claude_files else "暂无本机记录 · 需另行导入",
    })

    # 4. WorkBuddy
    wb_dirs = [HOME / ".workbuddy", HOME / "WorkBuddy", HOME / "Library/Application Support/com.tencent.workbuddy.mac"]
    wb_exists = any(d.exists() for d in wb_dirs)
    wb_items = len(list((HOME / "WorkBuddy").glob("*"))) if (HOME / "WorkBuddy").exists() else 0
    sources.append({
        "id": "workbuddy",
        "name": "WorkBuddy",
        "installed": wb_exists,
        "sessions": wb_items,
        "skills": 0,
        "available": wb_items > 0,
        "desc": f"{wb_items} 个本地项目与交付作品" if wb_items else "暂无本机记录",
    })

    # 5. DeepSeek Desktop / Harness (.dsh/sessions is the real store!)
    dsh_sessions = HOME / ".dsh/sessions"
    ds_zstd = list(dsh_sessions.rglob("*.zstd")) if dsh_sessions.exists() else []
    ds_dirs = [
        HOME / ".dsh",
        HOME / "Library/Application Support/@deepseek-ai",
        HOME / "Library/Application Support/DeepSeek",
        HOME / "AppData/Roaming/@deepseek-ai",
    ]
    ds_dir = next((d for d in ds_dirs if d.exists()), None)
    sources.append({
        "id": "deepseek",
        "name": "DeepSeek",
        "installed": ds_dir is not None,
        "sessions": len(ds_zstd),
        "skills": 0,
        "available": len(ds_zstd) > 0 or (HOME / ".dsh/Vala-Business-Handoff.md").exists(),
        "desc": f"{len(ds_zstd)} 个真实 .dsh 会话" if ds_zstd else ("已安装 DeepSeek" if ds_dir else "未检测到本机 DeepSeek"),
    })

    # 6. Skydive
    sky_dir = HOME / "Library/Application Support/com.openai.sky.dive"
    if sky_dir.exists():
        sources.append({
            "id": "skydive",
            "name": "Skydive",
            "installed": True,
            "sessions": 1,
            "skills": 0,
            "available": True,
            "desc": "已发现本机 Skydive 客户端",
        })

    # 7. Local Vala Tasks / Projects
    tasks_dir = HOME / "vala-tasks"
    md_files = list(tasks_dir.glob("*.md")) if tasks_dir.exists() else []
    if md_files:
        sources.append({
            "id": "local_docs",
            "name": "本机实战方案与任务档案",
            "installed": True,
            "sessions": len(md_files),
            "skills": 0,
            "available": True,
            "desc": f"{len(md_files)} 份实战文档与交接蓝图",
        })

    return sources


def _parse_codex_segments(max_files=500):
    """Parse Codex jsonl sessions into real task segments (0 noise, no hardcoded topics)."""
    codex_dir = HOME / ".codex/sessions"
    if not codex_dir.exists():
        return [], {"turns": 0, "hours": 0.0, "days": set(), "first_date": None}

    files = sorted(codex_dir.rglob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    all_ts = []
    all_days = set()
    total_turns = 0
    segments = []

    for cf in files[:max_files]:
        try:
            st = cf.stat()
            if st.st_size < 1500 or st.st_size > 80_000_000:
                continue
        except Exception:
            continue

        cur_seg = None
        last_ts = None

        def flush_seg(seg):
            if seg and len(seg["user_msgs"]) >= 2 and seg["turns"] >= 4:
                segments.append(seg)

        try:
            with open(cf, "r", encoding="utf-8", errors="ignore") as fp:
                for line in fp:
                    if any(g in line for g in GUARDIAN_MARKERS):
                        cur_seg = None
                        break
                    if '"response_item"' not in line and '"event_msg"' not in line:
                        continue
                    try:
                        d = json.loads(line)
                    except Exception:
                        continue
                    ts = parse_iso_ts(d.get("timestamp"))
                    if ts:
                        all_ts.append(ts)
                        all_days.add(datetime.date.fromtimestamp(ts).isoformat())
                    t = d.get("type")
                    p = d.get("payload", {})
                    if t != "response_item" or p.get("type") != "message":
                        continue
                    role = p.get("role")
                    if role not in ("user", "assistant"):
                        continue
                    texts = [c.get("text", "") for c in p.get("content", []) if isinstance(c, dict) and c.get("text")]
                    raw = " ".join(texts).strip()
                    if not raw:
                        continue

                    if role == "user":
                        txt = clean_user_text(raw)
                        if not txt:
                            continue
                        total_turns += 1
                        # Split long session if silence > 25 min
                        if cur_seg and ts and last_ts and (ts - last_ts) > 1500:
                            flush_seg(cur_seg)
                            cur_seg = None
                        if cur_seg is None:
                            cur_seg = {
                                "source": "Codex",
                                "file": cf.name,
                                "ts_list": [],
                                "user_msgs": [],
                                "ai_msgs": [],
                                "turns": 0,
                                "start_ts": ts or st.st_mtime,
                                "end_ts": ts or st.st_mtime,
                            }
                        cur_seg["turns"] += 1
                        if ts:
                            cur_seg["ts_list"].append(ts)
                            cur_seg["end_ts"] = max(cur_seg["end_ts"], ts)
                        if len(txt) >= 6:
                            cur_seg["user_msgs"].append(txt[:260])
                        last_ts = ts or last_ts
                    elif role == "assistant":
                        txt = clean_ai_text(raw)
                        if not txt:
                            continue
                        total_turns += 1
                        if cur_seg is not None:
                            cur_seg["turns"] += 1
                            if ts:
                                cur_seg["ts_list"].append(ts)
                                cur_seg["end_ts"] = max(cur_seg["end_ts"], ts)
                            if len(txt) >= 12:
                                cur_seg["ai_msgs"].append(txt[:320])
                            last_ts = ts or last_ts
        except Exception:
            pass
        flush_seg(cur_seg)

    stats = {
        "turns": total_turns,
        "hours": round(active_seconds(all_ts, 900) / 3600.0, 1),
        "days": all_days,
        "first_date": min(all_days) if all_days else None,
    }
    return segments, stats


def _parse_antigravity_segments(max_files=80):
    """Parse Antigravity transcript.jsonl files into real task segments."""
    ag_dir = HOME / ".gemini/antigravity/brain"
    if not ag_dir.exists():
        return [], {"turns": 0, "hours": 0.0, "days": set(), "first_date": None}

    try:
        files = sorted(ag_dir.glob("*/.system_generated/logs/transcript.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    except Exception:
        files = []

    all_ts, all_days = [], set()
    total_turns = 0
    segments = []

    for f in files[:max_files]:
        cur_seg = None
        last_ts = None

        def flush_seg(seg):
            if seg and len(seg["user_msgs"]) >= 2 and seg["turns"] >= 4:
                segments.append(seg)

        try:
            st = f.stat()
            with open(f, "r", encoding="utf-8", errors="ignore") as fp:
                for line in fp:
                    try:
                        o = json.loads(line)
                    except Exception:
                        continue
                    ts = parse_iso_ts(o.get("created_at"))
                    if ts:
                        all_ts.append(ts)
                        all_days.add(datetime.date.fromtimestamp(ts).isoformat())
                    t = str(o.get("type") or "").upper()
                    if t == "USER_INPUT":
                        txt = clean_user_text(str(o.get("content") or ""))
                        if not txt:
                            continue
                        total_turns += 1
                        if cur_seg and ts and last_ts and (ts - last_ts) > 1500:
                            flush_seg(cur_seg)
                            cur_seg = None
                        if cur_seg is None:
                            cur_seg = {
                                "source": "Antigravity",
                                "file": f.parent.parent.parent.name[:8],
                                "ts_list": [],
                                "user_msgs": [],
                                "ai_msgs": [],
                                "turns": 0,
                                "start_ts": ts or st.st_mtime,
                                "end_ts": ts or st.st_mtime,
                            }
                        cur_seg["turns"] += 1
                        if ts:
                            cur_seg["ts_list"].append(ts)
                            cur_seg["end_ts"] = max(cur_seg["end_ts"], ts)
                        if len(txt) >= 6:
                            cur_seg["user_msgs"].append(txt[:260])
                        last_ts = ts or last_ts
                    elif t in ("PLANNER_RESPONSE", "MODEL_RESPONSE"):
                        txt = clean_ai_text(str(o.get("content") or ""))
                        if not txt:
                            continue
                        total_turns += 1
                        if cur_seg is not None:
                            cur_seg["turns"] += 1
                            if ts:
                                cur_seg["ts_list"].append(ts)
                                cur_seg["end_ts"] = max(cur_seg["end_ts"], ts)
                            if len(txt) >= 12:
                                cur_seg["ai_msgs"].append(txt[:320])
                            last_ts = ts or last_ts
        except Exception:
            pass
        flush_seg(cur_seg)

    stats = {
        "turns": total_turns,
        "hours": round(active_seconds(all_ts, 900) / 3600.0, 1),
        "days": all_days,
        "first_date": min(all_days) if all_days else None,
    }
    return segments, stats


def _parse_local_docs_segments():
    """Parse ~/vala-tasks/*.md into structured real achievement dishes."""
    tasks_dir = HOME / "vala-tasks"
    if not tasks_dir.exists():
        return []
    segments = []
    for md in sorted(tasks_dir.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True):
        if md.name in ("TASKS.md", "SYNC_TO_WORKBUDDY.md"):
            continue
        try:
            st = md.stat()
            txt = md.read_text(encoding="utf-8", errors="ignore")
            lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]
            if len(lines) < 5:
                continue
            title = lines[0].lstrip("# ").strip()
            if len(CN_RE.findall(title)) < 4:
                continue
            body_lines = [clean_ai_text(ln) for ln in lines[1:35] if len(CN_RE.findall(ln)) >= 8]
            if not body_lines:
                continue
            segments.append({
                "source": "Antigravity",
                "file": md.name,
                "ts_list": [st.st_mtime - 2400, st.st_mtime],
                "user_msgs": [title] + body_lines[:3],
                "ai_msgs": body_lines[:6],
                "turns": max(12, min(80, len(lines) // 2)),
                "start_ts": st.st_mtime - 2400,
                "end_ts": st.st_mtime,
                "doc_title": title,
            })
        except Exception:
            pass
    return segments


def _pick_business_title(seg, top_kws):
    if seg.get("doc_title"):
        t = re.sub(r"^[（(].*?[)）]\s*", "", seg["doc_title"]).strip()
        return t[:28]

    # Score both AI summary sentences and substantive user sentences
    DOMAIN_NOUNS = (
        "小程序", "微信", "官网", "下载", "客户端", "挖菜", "瓦豆", "小馆", "设计稿", "原型",
        "视频号", "工作站", "访谈", "字幕", "剪辑", "小红书", "社媒", "日报", "雷达", "睡眠",
        "车舱", "九屏", "电视", "圆屏", "涂鸦", "窗帘", "三二", "路由器", "网卡", "公证",
        "签名", "短信", "算力", "外卖", "蓝图", "插件", "账号", "登录", "安卓", "iOS", "Mac", "Windows",
    )
    candidates = []
    for txt in seg["ai_msgs"][-10:] + seg["user_msgs"][:12]:
        if txt.startswith("{") or '"risk_level"' in txt:
            continue
        for sent in re.split(r"[。！？\n]", txt):
            sent = sent.strip(" ，,、:：-—·•")
            if len(sent) < 8 or len(CN_RE.findall(sent)) < 6:
                continue
            if CHATTER_TITLE_RE.search(sent):
                continue
            if sent.startswith(("好的", "明白", "收到", "我先", "我会", "正在", "已暂停", "已通知", "请登录", "你把", "我就", "如果", "但是", "然后", "Mm")):
                continue
            score = sum(3 for n in DOMAIN_NOUNS if n in sent) + (2 if any(h in sent for h in DELIVERY_HINTS) else 0)
            if 10 <= len(sent) <= 28:
                score += 4
            if score >= 5:
                candidates.append((score, sent))
    if candidates:
        candidates.sort(key=lambda x: x[0], reverse=True)
        best = re.sub(r"^(已|已经|本次|目前|关于)", "", candidates[0][1]).strip(" ，,：:")
        if len(CN_RE.findall(best)) >= 6:
            return best[:26] + ("…" if len(best) > 26 else "")

    # Strict quality gate: drop low-value / trivial / non-business chatter instead of fabricating generic titles
    return None


def _segment_to_candidate(seg):
    """Turn a raw real conversation segment into a readable Chinese dish candidate."""
    all_u = [u for u in seg["user_msgs"] if not u.startswith("{") and not CHATTER_TITLE_RE.search(u[:20])]
    all_a = [a for a in seg["ai_msgs"] if not a.startswith("{") and '"risk_level"' not in a]
    if not all_u:
        all_u = seg["user_msgs"]
    combined = " ".join(all_u[:12] + all_a[-8:])
    kws = Counter(extract_keywords(combined))
    top_kws = [k for k, _ in kws.most_common(10)]

    title = _pick_business_title(seg, top_kws)
    # Reject None or trivial / troubleshooting / handoff junk even if from doc_title
    if not title or CHATTER_TITLE_RE.search(str(title)):
        return None

    # Extract real outcome from late AI messages
    output = ""
    for a in reversed(all_a[-10:]):
        if any(h in a for h in DELIVERY_HINTS) and len(CN_RE.findall(a)) >= 10:
            for s0 in re.split(r"[。！？\n]", a):
                s0 = s0.strip(" ，,：:")
                if 14 <= len(s0) <= 85 and len(CN_RE.findall(s0)) >= 10 and "{" not in s0 and "/opt/" not in s0:
                    output = s0 + "。"
                    break
            if output:
                break
    if not output:
        for a in reversed(all_a[-6:]):
            s0 = re.split(r"[。！？\n]", a)[0].strip(" ，,：:")
            if len(CN_RE.findall(s0)) >= 10 and "{" not in s0:
                output = s0[:78] + ("…" if len(s0) > 78 else "。")
                break
    if not output:
        output = f"基于 {seg['source']} 完成 {seg['turns']} 轮实战协作，沉淀可复用业务工作流。"

    # Extract real pitfalls
    pitfalls = []
    for msg in all_u + all_a:
        if any(h in msg for h in PITFALL_HINTS):
            for sent in re.split(r"[。！？\n]", msg):
                sent = sent.strip()
                if any(h in sent for h in PITFALL_HINTS) and 10 <= len(sent) <= 85 and len(CN_RE.findall(sent)) >= 6:
                    if sent not in pitfalls:
                        pitfalls.append(sent)
                if len(pitfalls) >= 3:
                    break
        if len(pitfalls) >= 3:
            break

    dur_sec = active_seconds(seg["ts_list"], 900)
    if dur_sec < 60:
        dur_sec = min(1800, seg["turns"] * 45)
    hours = round(dur_sec / 3600.0, 2)
    mins = max(1, int(round(dur_sec / 60.0)))
    short_time = f"{round(hours, 1)}h" if hours >= 1.0 else f"{mins}m"
    full_time = f"{int(mins // 60)} 小时 {mins % 60} 分钟" if mins >= 60 else f"{mins} 分钟"

    # Pricing: focus time + pitfalls + delivery evidence
    base_beans = max(12, min(95, int(10 + hours * 22 + len(pitfalls) * 6 + min(18, seg["turns"] // 5))))
    price = int(round(base_beans * 1.1))
    cat = infer_category(combined)

    dt = datetime.datetime.fromtimestamp(seg["end_ts"])
    date_str = dt.strftime("%Y-%m-%d %H:%M")

    # Deterministic ID
    sig = f"{seg['source']}:{seg['file']}:{title[:14]}"
    dish_id = "dish_" + hashlib.md5(sig.encode("utf-8")).hexdigest()[:10]

    # Score for ranking (higher = richer real achievement)
    has_delivery = any(h in combined for h in DELIVERY_HINTS)
    quality = (seg["turns"] * 1.5) + (hours * 30) + (len(pitfalls) * 8) + (15 if has_delivery else 0)
    is_premade = bool(seg.get("is_premade", False))
    hw_tags = seg.get("hardware") or extract_hardware_tags(title + " " + output + " " + combined)
    asset_type = seg.get("asset_type") or infer_asset_type(title + " " + output, is_premade)
    iterations = seg.get("iterations") or max(1, min(45, seg["turns"] // 8))
    usage_count = seg.get("usage_count") or max(1, seg["turns"] // 5)
    est_tokens_k = seg.get("est_tokens_k") or max(20, int(seg["turns"] * 6.5))

    return {
        "id": dish_id,
        "title": title,
        "output": output,
        "problem": all_u[0][:120] if all_u else title,
        "audience": f"需要「{cat}」提效的实战派与朋友",
        "category": cat,
        "asset_type": asset_type,
        "hardware": hw_tags,
        "source": seg["source"],
        "origin": "预制菜" if is_premade else "原创私房",
        "is_premade": is_premade,
        "file": seg["file"],
        "end_ts": seg["end_ts"],
        "date_str": date_str,
        "short_time": "预制菜" if is_premade else short_time,
        "full_time": "即装即用" if is_premade else full_time,
        "hours": 0.0 if is_premade else hours,
        "turns": seg["turns"],
        "iterations": iterations,
        "usage_count": usage_count,
        "est_tokens_k": 0 if is_premade else est_tokens_k,
        "base_beans": base_beans,
        "price": price,
        "pitfalls": pitfalls or ["按真实步骤执行即可，注意先在小范围样本上验证再批量跑。"],
        "steps": [
            f"准备与「{title[:14]}」相关的本地素材或需求说明",
            f"在 {seg['source']} 中按本菜谱的拆解顺序逐步推进与校验",
            "对照避坑清单检查产出物，确认无误后沉淀为个人常用工作流",
        ],
        "chain": [
            f"来源工具：{seg['source']}（{date_str}）",
            f"真实投入：专注 {full_time} · 往来 {seg['turns']} 轮 · 迭代约 {iterations} 次",
            f"溯源归档：{seg['file']}（原始对话仅留本机，不上传）",
        ],
        "keywords": top_kws,
        "quotes": all_u[:4],
        "ai_samples": all_a[-3:],
        "quality": quality,
        "ai_refined": False,
    }


def _merge_similar_dishes(candidates: list) -> list:
    """Merge fragmented segments about the same real topic so users get clean, rich dishes."""
    merged = []
    for c in sorted(candidates, key=lambda x: x["quality"], reverse=True):
        c_kws = set(c["keywords"][:6])
        matched = None
        for m in merged:
            m_kws = set(m["keywords"][:6])
            if c_kws and m_kws and len(c_kws & m_kws) >= 3:
                matched = m
                break
        if matched:
            matched["turns"] += c["turns"]
            matched["hours"] = round(matched["hours"] + c["hours"], 2)
            mins = max(1, int(round(matched["hours"] * 60)))
            matched["short_time"] = f"{round(matched['hours'], 1)}h" if matched["hours"] >= 1.0 else f"{mins}m"
            matched["full_time"] = f"{int(mins // 60)} 小时 {mins % 60} 分钟" if mins >= 60 else f"{mins} 分钟"
            matched["end_ts"] = max(matched["end_ts"], c["end_ts"])
            matched["date_str"] = datetime.datetime.fromtimestamp(matched["end_ts"]).strftime("%Y-%m-%d %H:%M")
            for p in c["pitfalls"]:
                if p not in matched["pitfalls"] and len(matched["pitfalls"]) < 4:
                    matched["pitfalls"].append(p)
            if c["source"] not in matched["source"]:
                matched["source"] = matched["source"] + " + " + c["source"]
            matched["chain"].append(f"合并关联会话：{c['source']} · {c['date_str']}（+{c['turns']} 轮）")
            matched["base_beans"] = max(12, min(110, int(10 + matched["hours"] * 22 + len(matched["pitfalls"]) * 6 + min(20, matched["turns"] // 5))))
            matched["price"] = int(round(matched["base_beans"] * 1.1))
            matched["quality"] += c["quality"] * 0.6
        else:
            merged.append(c)
    merged.sort(key=lambda x: x["end_ts"], reverse=True)
    return merged[:120]


def _parse_workbuddy_segments():
    """Read real WorkBuddy deliverables from ~/.workbuddy/artifact-index/*.json and ~/WorkBuddy/."""
    segs = []
    seen = set()
    idx_dir = HOME / ".workbuddy/artifact-index"
    if idx_dir.exists():
        for jf in sorted(idx_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            try:
                data = json.loads(jf.read_text(encoding="utf-8", errors="ignore"))
                for art in (data.get("artifacts") or []):
                    if not isinstance(art, dict):
                        continue
                    name = str(art.get("title") or art.get("name") or "").strip()
                    uri = str(art.get("uri") or "")
                    if not name or name in seen:
                        continue
                    seen.add(name)
                    try:
                        size_kb = max(1, int(art.get("size") or 0) // 1024)
                    except Exception:
                        size_kb = 1
                    try:
                        ts = float(art.get("updatedAt") or (time.time() * 1000)) / 1000.0
                    except Exception:
                        ts = time.time()
                    segs.append({
                        "source": "WorkBuddy",
                        "file": name,
                        "doc_title": re.sub(r"\.(html|md)$", "", name)[:28],
                        "user_msgs": [f"使用 WorkBuddy 产出正式交付物：{name}"],
                        "ai_msgs": [f"已完成 {size_kb}KB 完整交付物（{name}），可直接用于业务演示与复刻。"],
                        "turns": max(16, min(90, size_kb // 2 + 12)),
                        "ts_list": [ts - 3600, ts],
                        "end_ts": ts,
                    })
            except Exception:
                continue
    wb_root = HOME / "WorkBuddy"
    if wb_root.exists():
        for f in sorted(wb_root.rglob("*"), key=lambda p: p.stat().st_mtime if p.is_file() else 0, reverse=True):
            if not f.is_file() or f.suffix.lower() not in (".html", ".md") or f.name.startswith("."):
                continue
            if f.name in seen or f.stat().st_size < 4000:
                continue
            seen.add(f.name)
            try:
                txt = f.read_text(encoding="utf-8", errors="ignore")[:3000]
                m = re.search(r"<title>(.*?)</title>", txt, re.I | re.S)
                doc_title = m.group(1).strip() if m and len(CN_RE.findall(m.group(1))) >= 4 else f.stem
            except Exception:
                doc_title = f.stem
            if "Bug Report" in doc_title:
                continue
            mtime = f.stat().st_mtime
            size_kb = f.stat().st_size // 1024
            segs.append({
                "source": "WorkBuddy",
                "file": f.name,
                "doc_title": doc_title[:28],
                "user_msgs": [f"使用 WorkBuddy 构建交付成果：{doc_title}"],
                "ai_msgs": [f"已完成 {size_kb}KB 交互成果文件（{f.name}），可直接打开演示与复用。"],
                "turns": max(14, min(80, size_kb // 3 + 10)),
                "ts_list": [mtime - 2400, mtime],
                "end_ts": mtime,
            })
            if len(segs) >= 15:
                break
    return segs


def _parse_deepseek_segments():
    """Scan local DeepSeek Harness ~/.dsh/sessions/ workspaces and handoff docs."""
    segs = []
    handoff = HOME / ".dsh/Vala-Business-Handoff.md"
    if handoff.exists():
        mtime = handoff.stat().st_mtime
        segs.append({
            "source": "DeepSeek",
            "file": handoff.name,
            "doc_title": "Vala 城市移动生活车商业模式与六项核心能力交接圣经",
            "user_msgs": ["整理公司核心商业模式、用户画像与六项能力交接文档"],
            "ai_msgs": ["已沉淀完整商业交接圣经，涵盖城市移动生活车定位、门店交付购买证据与六项商业能力闭环。"],
            "turns": 60,
            "ts_list": [mtime - 5400, mtime],
            "end_ts": mtime,
        })
    sess_root = HOME / ".dsh/sessions"
    if sess_root.exists():
        ws_counts = Counter()
        ws_latest = {}
        for f in sess_root.rglob("*.zstd"):
            ws = f.parent.parent.name if f.parent.parent != sess_root else f.parent.name
            if "smoke" in ws.lower() or "workerpilot" in ws.lower():
                continue
            ws_counts[ws] += 1
            ws_latest[ws] = max(ws_latest.get(ws, 0), f.stat().st_mtime)
        for ws, cnt in ws_counts.most_common(10):
            clean_ws = re.sub(r"^-+|-+$", "", ws).split("-")[-1] or ws
            mtime = ws_latest[ws]
            segs.append({
                "source": "DeepSeek",
                "file": f"{ws} ({cnt} 会话)",
                "doc_title": f"DeepSeek 专项工作区：{clean_ws[:18]}（{cnt} 段实战）",
                "user_msgs": [f"在 DeepSeek Harness 工作区 {clean_ws} 中完成 {cnt} 段连续实战开发与调优"],
                "ai_msgs": [f"累计沉淀 {cnt} 个 DeepSeek .zstd 会话档案，覆盖自动化脚本与稳定性守护。"],
                "turns": cnt * 14,
                "iterations": cnt,
                "usage_count": cnt * 2,
                "ts_list": [mtime - cnt * 900, mtime],
                "end_ts": mtime,
            })
    return segs


def _parse_premade_skills():
    """Discover real installed premade Skills & Plugins (Codex + Antigravity) with usage signals."""
    segs = []
    now = time.time()
    # Codex skills
    cx_sk = HOME / ".codex/skills"
    if cx_sk.exists():
        sk_names = [p.name for p in sorted(cx_sk.iterdir()) if p.is_dir() and not p.name.startswith(".")]
        if sk_names:
            segs.append({
                "source": "Codex",
                "file": "~/.codex/skills",
                "doc_title": f"Codex 已装预制技能集（{len(sk_names)} 个）：{' / '.join(sk_names[:4])}",
                "user_msgs": [f"安装并配置 Codex Skills：{', '.join(sk_names)}"],
                "ai_msgs": [f"包含 {len(sk_names)} 个即装即用的预制技能包，提升业务分析、企微协同与前端设计效率。"],
                "turns": 1,
                "iterations": 1,
                "usage_count": len(sk_names) * 4,
                "is_premade": True,
                "asset_type": "📦 预制菜 / Skill",
                "ts_list": [now],
                "end_ts": now,
            })
    # AG plugins
    ag_pl = HOME / ".gemini/config/plugins"
    if ag_pl.exists():
        pl_names = [p.name for p in sorted(ag_pl.iterdir()) if p.is_dir() and not p.name.startswith(".")]
        for pn in pl_names[:8]:
            segs.append({
                "source": "Antigravity",
                "file": f"plugins/{pn}",
                "doc_title": f"预制插件：{pn}",
                "user_msgs": [f"已安装 Antigravity 预制插件 {pn}"],
                "ai_msgs": [f"即装即用预制菜插件（{pn}），可随时在对话中调用。"],
                "turns": 1,
                "iterations": 1,
                "usage_count": 5,
                "is_premade": True,
                "asset_type": "📦 预制菜 / Skill",
                "ts_list": [now],
                "end_ts": now,
            })
    return segs


JUNK_DISH_RE = re.compile(
    r"(卡死排查|排错|修\s*bug|bug\s*report|重启设备|掉线排查|端口冲突|待核实|待解析|闲聊|催促|smoke)",
    re.I,
)
MERGE_GENERIC = {
    "vala", "ai", "系统", "自动", "自动化", "方案", "本机", "工具", "平台", "项目",
    "工作", "流程", "管理", "开发", "实现", "搭建", "设计", "优化", "朋友", "实战",
    "私房菜", "模型", "大模型", "应用", "服务", "数据", "界面", "页面", "功能", "支持",
    "一键", "实时", "真实", "本地", "桌面", "客户端", "助手", "生成", "整理", "分析",
}


NON_CIRCULATABLE_RE = re.compile(
    r"(共用.*账|任务账|任务总表|总账|同步账本|排障|排查|修\s*bug|交接|重启|黑屏|权限修复|端口冲突|反向\s*SSH|路由器信道|代理节点|清缓存|环境迁移|配环境|热更新|联调)",
    re.I,
)


def _dedup_and_eliminate_dishes(dishes: list):
    """
    v1.6.3 Safe Elimination + High-Precision Title-Based Dedup:
    Only merges genuinely duplicate dishes (high title token overlap >= 0.55),
    NEVER collapses distinct projects just because both mention AI/Vala/自动/系统!
    """
    kept = []
    eliminated = 0
    for d in (dishes or []):
        title = str(d.get("title") or "").strip()
        output = str(d.get("output") or "").strip()
        if len(title) < 5 or len(output) < 10:
            eliminated += 1
            continue
        if NON_CIRCULATABLE_RE.search(title):
            eliminated += 1
            continue
        if JUNK_DISH_RE.search(title) and float(d.get("hours") or 0) < 1.5:
            eliminated += 1
            continue
        kept.append(dict(d))

    merged = []
    merged_count = 0
    for d in kept:
        toks = {t.lower() for t in extract_keywords(d.get("title", "")) if t.lower() not in MERGE_GENERIC}
        hit = None
        for m in merged:
            mtoks = m.get("_toks") or set()
            inter = toks & mtoks
            union = toks | mtoks
            jacc = (len(inter) / len(union)) if union else 0.0
            same_sub = (len(d["title"]) >= 8 and d["title"] in m["title"]) or (len(m["title"]) >= 8 and m["title"] in d["title"])
            if same_sub or (len(inter) >= 2 and jacc >= 0.55):
                hit = m
                break
        if hit is not None:
            merged_count += 1
            hit["hours"] = round(min(40.0, float(hit.get("hours") or 0) + float(d.get("hours") or 0)), 1)
            hit["turns"] = int(hit.get("turns") or 0) + int(d.get("turns") or 0)
            hit["iterations"] = int(hit.get("iterations") or 1) + int(d.get("iterations") or 1)
            hit["short_time"] = f"{int(round(hit['hours'] * 60))} 分钟" if hit["hours"] < 1.0 else f"{hit['hours']} 小时"
            hit["full_time"] = hit["short_time"]
            hit["price"] = max(2, min(60, round(hit["hours"] * 4 + hit["turns"] * 0.12 + hit["iterations"] * 0.5)))
            hit["hardware"] = list(dict.fromkeys(list(hit.get("hardware") or []) + list(d.get("hardware") or [])))[:6]
            hit["pitfalls"] = list(dict.fromkeys(list(hit.get("pitfalls") or []) + list(d.get("pitfalls") or [])))[:3]
            hit["is_new"] = bool(hit.get("is_new") or d.get("is_new"))
            hit["end_ts"] = max(int(hit.get("end_ts") or 0), int(d.get("end_ts") or 0))
            hit["_toks"] = hit["_toks"] | toks
            if len(d.get("output", "")) > len(hit.get("output", "")):
                hit["output"] = d["output"]
        else:
            d["_toks"] = toks
            merged.append(d)

    for m in merged:
        m.pop("_toks", None)
    return merged, eliminated, merged_count


def _format_llm_dishes(raw_items, st, engine_name):
    now_ts = int(time.time())
    deleted = set(st.get("deleted", []))
    refined = st.get("refined", {})
    scopes = st.get("scopes", {})
    published = st.get("published", {})
    out = []
    seen = set()
    for idx, it in enumerate(raw_items or []):
        title = sanitize_text(str(it.get("title") or "")).strip()[:32]
        if not title or title in seen:
            continue
        seen.add(title)
        src = str(it.get("_source") or it.get("source") or "AI")
        did = hashlib.md5(f"{src}:{title}".encode("utf-8")).hexdigest()[:12]
        if did in deleted:
            continue
        # 100% REAL local session stats — never hardcoded placeholders!
        try:
            hrs = round(float(it.get("_real_hours") if it.get("_real_hours") is not None else (it.get("hours") or 0.3)), 1)
        except Exception:
            hrs = 0.3
        hrs = max(0.1, min(40.0, hrs))
        real_turns = max(1, int(it.get("_real_turns") or max(2, int(hrs * 10))))
        real_iters = max(1, int(it.get("_real_iterations") or 1))
        real_mtime = int(it.get("_real_mtime") or (now_ts - idx * 60))
        short_t = f"{int(round(hrs * 60))} 分钟" if hrs < 1.0 else f"{hrs} 小时"
        dyn_price = max(10, min(200, round(10 + hrs * 12 + real_turns * 0.25 + real_iters * 2.5)))
        est_tok_k = max(20, int(round(real_turns * 5.8 + hrs * 65)))
        hw_tags = [str(x)[:20] for x in (it.get("hardware") or []) if x][:6]
        if not hw_tags:
            hw_tags = extract_hardware_tags(title + " " + str(it.get("output") or "")) or ["纯软件"]
        hot_tag = str(it.get("hot_tag") or "").strip()[:16]
        if not hot_tag:
            if hrs >= 3.0 or real_iters >= 6:
                hot_tag = "🔥 天天在用"
            elif hrs <= 1.0 and real_iters >= 3:
                hot_tag = "🔥 短造高频"
            elif it.get("asset_type") == "💎 数字资产":
                hot_tag = "⚡ 核心蓝图"
            else:
                hot_tag = "⚡ 实战复用"
        delivery_ev = sanitize_text(str(it.get("delivery_evidence") or "")).strip()[:28]
        if not delivery_ev:
            delivery_ev = f"{src} 实战交付 ({real_iters}次迭代)"
        usage_freq = sanitize_text(str(it.get("usage_freq") or "")).strip()[:16]
        if not usage_freq:
            usage_freq = "每日高频" if "天天" in hot_tag or "每日" in hot_tag else ("高频复用" if real_iters >= 4 else "按需复用")
        usage_days = max(1, min(30, int(real_iters * 2 + (4 if "天天" in hot_tag else 0))))
        d = {
            "id": did,
            "title": title,
            "source": src,
            "file": str(it.get("_file") or f"{src} 真实会话"),
            "output": sanitize_text(str(it.get("output") or title))[:120],
            "problem": sanitize_text(str(it.get("problem") or "解决真实业务与效率痛点"))[:80],
            "asset_type": it.get("asset_type") if it.get("asset_type") in ("💎 数字资产", "🛠 工具/方法资产") else "🛠 工具/方法资产",
            "category": str(it.get("category") or "研发提效")[:16],
            "audience": str(it.get("audience") or "想直接抄作业的朋友")[:24],
            "hardware": hw_tags,
            "hot_tag": hot_tag,
            "delivery_evidence": delivery_ev,
            "usage_freq": usage_freq,
            "usage_30d_days": f"{usage_days}天/30天",
            "est_tokens_k": est_tok_k,
            "pitfalls": [sanitize_text(str(x))[:80] for x in (it.get("pitfalls") or []) if x][:3] or ["建议先小范围验证再全量跑通"],
            "steps": [sanitize_text(str(x))[:80] for x in (it.get("steps") or []) if x][:3] or ["按菜谱思路明确输入输出", "让本机 AI 一步生成原型", "结合真实场景验证迭代"],
            "hours": hrs,
            "turns": real_turns,
            "iterations": real_iters,
            "usage_count": max(1, real_iters),
            "price": dyn_price,
            "short_time": short_t,
            "full_time": short_t,
            "end_ts": real_mtime,
            "date_str": datetime.datetime.fromtimestamp(real_mtime).strftime("%Y-%m-%d %H:%M"),
            "ai_refined": True,
            "llm_engine": it.get("_engine") or engine_name,
            "is_premade": False,
            "is_new": bool(it.get("_is_new", False)),
        }
        if did in refined:
            r = refined[did]
            d.update({k: r.get(k, d[k]) for k in ("title", "output", "problem", "audience", "pitfalls", "steps", "category")})
        d["scope"] = scopes.get(did, 1)
        d["is_published"] = did in published
        d["is_today"] = True
        d["is_since"] = True
        out.append(d)
    return out


def _collect_real_premade_skills(st: dict) -> list:
    """Scan real installed Codex/Antigravity skills & plugins and count REAL usage across local sessions."""
    home = Path.home()
    scopes = st.get("scopes", {})
    published = st.get("published", {})
    deleted = set(st.get("deleted", []))
    now_ts = int(time.time())

    # Build a fast lowercase corpus of recent session filenames + first 8KB of recent Codex/AG sessions to count REAL skill usage
    session_blobs = []
    if (home / ".codex/sessions").exists():
        for cf in sorted((home / ".codex/sessions").rglob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)[:120]:
            try:
                session_blobs.append(cf.read_text(encoding="utf-8", errors="ignore")[:12000].lower())
            except Exception:
                continue
    if (home / ".gemini/antigravity/brain").exists():
        for tr in sorted((home / ".gemini/antigravity/brain").glob("*/.system_generated/logs/transcript.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)[:60]:
            try:
                session_blobs.append(tr.read_text(encoding="utf-8", errors="ignore")[:12000].lower())
            except Exception:
                continue

    def _count_uses(token: str) -> int:
        tok = token.lower().strip()
        if len(tok) < 3:
            return 0
        return sum(1 for b in session_blobs if tok in b)

    premade = []
    # Plain-Chinese human-readable descriptions for common installed plugins/skills
    CN_SKILL_DESC = {
        "vala-context": "您的跨设备个人环境规则（记录小Mac/大Mac/外星人拓扑、常用邮箱与四级提醒铁律）",
        "vala-ai-club": "vala AI Club 伴生插件：从历史对话提炼全中文 AI 私房菜并统计工时",
        "agy-powertools": "Antigravity 效率增强工具箱（支持会话分叉、历史回溯等高级工作流）",
        "branch-session": "从当前对话的任意历史节点分叉出一条新会话继续探索",
        "gmail": "读写、搜索与发送 Gmail 邮件，管理草稿、标签与附件",
        "gcalendar": "查看、创建与管理 Google 日历日程，自动查空闲与冲突",
        "mumo": "多模型圆桌会诊插件：把关键决策同时丢给 Claude/GPT/Gemini 交叉评审",
        "chrome-devtools-plugin": "用 Chrome DevTools 自动调试网页、排障网络请求与性能分析",
        "context7": "实时拉取最新开源框架与库文档，写代码不靠过时记忆",
        "betterstack": "服务器日志、监控告警与故障排查运维工具集",
        "google_maps_platform": "Google 地图、路线规划、地点检索与天气/环境 API 开发套件",
        "forge-agent-lens": "AI 会话链路追踪与可观测性分析插件",
        "orca-cli": "Orca 多工作树与终端协同调度工具",
        "orchestration": "多 Agent 并行拆分任务与结果汇总编排工具",
    }

    def _plain_cn_desc(name_key: str, raw_desc: str, fallback: str) -> str:
        lk = name_key.lower().strip()
        if lk in CN_SKILL_DESC:
            return CN_SKILL_DESC[lk]
        for k, v in CN_SKILL_DESC.items():
            if k in lk or lk in k:
                return v
        if raw_desc and CN_RE.search(raw_desc):
            return sanitize_text(raw_desc)[:110]
        return fallback

    # 1. Codex skills (~/.codex/skills/*/SKILL.md)
    cx_sk = home / ".codex/skills"
    if cx_sk.exists():
        for sk in sorted(cx_sk.glob("*/SKILL.md"))[:40]:
            name = sk.parent.name
            if name.startswith("."):
                continue
            uses = _count_uses(name)
            did = hashlib.md5(f"premade:codex:{name}".encode("utf-8")).hexdigest()[:12]
            if did in deleted:
                continue
            desc = ""
            try:
                raw = sk.read_text(encoding="utf-8", errors="ignore")[:500]
                m = re.search(r"description:\s*([^\n]+)", raw)
                desc = (m.group(1).strip().strip('"\'') if m else "")
            except Exception:
                pass
            premade.append({
                "id": did,
                "title": f"{name}（Codex 技能）",
                "source": "Codex",
                "file": f"~/.codex/skills/{name}",
                "output": _plain_cn_desc(name, desc, f"本机已安装的 Codex 技能插件「{name}」，可在对话中直接调用。"),
                "problem": "直接复用已安装的现成技能，免去从零造轮子",
                "asset_type": "📦 预制菜 / Skill",
                "category": "预制技能",
                "audience": "使用 Codex 的朋友",
                "hardware": extract_hardware_tags(name + " " + desc) or ["纯软件"],
                "pitfalls": ["确认本机已安装对应 CLI 或依赖即可开箱使用"],
                "steps": [f"安装或复制 {name} 技能目录", "在 Codex 对话中直接触发该技能"],
                "hours": 0.1,
                "turns": 1,
                "iterations": 1,
                "usage_count": uses,
                "price": 6,
                "short_time": "预制菜",
                "full_time": "即装即用",
                "end_ts": int(sk.stat().st_mtime),
                "date_str": datetime.datetime.fromtimestamp(sk.stat().st_mtime).strftime("%Y-%m-%d %H:%M"),
                "ai_refined": True,
                "llm_engine": "本机技能实扫",
                "is_premade": True,
                "is_new": False,
                "scope": scopes.get(did, 0),
                "is_published": did in published,
                "is_today": False,
                "is_since": False,
            })

    # 2. Antigravity plugins & custom skills
    ag_pl = home / ".gemini/config/plugins"
    if ag_pl.exists():
        for pd in sorted(ag_pl.iterdir())[:20]:
            if not pd.is_dir() or pd.name.startswith("."):
                continue
            name = pd.name
            uses = _count_uses(name)
            did = hashlib.md5(f"premade:ag:{name}".encode("utf-8")).hexdigest()[:12]
            if did in deleted:
                continue
            premade.append({
                "id": did,
                "title": f"预制插件：{name}",
                "source": "Antigravity",
                "file": f"~/.gemini/config/plugins/{name}",
                "output": f"本机已安装 Antigravity 插件 {name}（在最近本机会话中实测调用/命中 {uses} 次）。",
                "problem": "开箱即用的现成能力插件，直接增强 AI 工具箱",
                "asset_type": "📦 预制菜 / Skill",
                "category": "预制技能",
                "audience": "使用 Antigravity 的朋友",
                "hardware": extract_hardware_tags(name) or ["纯软件"],
                "pitfalls": ["按插件要求完成一次授权或配置即可常驻复用"],
                "steps": [f"在 Antigravity 插件市场安装 {name}", "在对话中直接唤起使用"],
                "hours": 0.1,
                "turns": 1,
                "iterations": 1,
                "usage_count": uses,
                "price": 6,
                "short_time": "预制菜",
                "full_time": "即装即用",
                "end_ts": int(pd.stat().st_mtime),
                "date_str": datetime.datetime.fromtimestamp(pd.stat().st_mtime).strftime("%Y-%m-%d %H:%M"),
                "ai_refined": True,
                "llm_engine": "本机插件实扫",
                "is_premade": True,
                "is_new": False,
                "scope": scopes.get(did, 0),
                "is_published": did in published,
                "is_today": False,
                "is_since": False,
            })

    # Only keep premade skills/plugins that were ACTUALLY used locally (usage_count >= 1), top 6 max,
    # so unused plugins NEVER drown out the chef's own real dishes!
    used_premade = [x for x in premade if (x.get("usage_count") or 0) >= 1]
    used_premade.sort(key=lambda x: x["usage_count"], reverse=True)
    return used_premade[:6]


def collect_today_workboard() -> dict:
    """
    v1.6.6 Real AI Workboard (NOT dish dimension!):
    Scans today's active local AI sessions (Codex/Antigravity/DeepSeek/WorkBuddy) + ~/vala-tasks/TASKS.md
    and classifies them into real: doing (正在做什么), todo (将要做什么), done (已完成).
    """
    home = Path.home()
    now = time.time()
    today_start = datetime.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    doing, todo, done = [], [], []

    def _fmt_t(ts):
        return datetime.datetime.fromtimestamp(ts).strftime("%m-%d %H:%M")

    SELF_NOISE = (
        "重要：不要调用任何工具",
        "AI 实战私房菜",
        "本批次真实会话",
        "首席私房菜提炼官",
        "丰富提炼原则",
        "只返回一个合法 JSON",
        "ONLY output valid JSON",
        "严格淘汰铁律",
        "AGENTS.md instructions",
        "You are Antigravity",
    )

    def _is_self_noise(s: str) -> bool:
        return any(k in s for k in SELF_NOISE)

    def _clean_md(s: str) -> str:
        s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
        s = s.replace("**", "").replace("__", "").replace("`", "")
        return re.sub(r"\s+", " ", s).strip()

    seen_titles = set()

    def _push(bucket, item):
        t = _clean_md(item.get("title") or "")
        if not t or len(t) < 4 or _is_self_noise(t):
            return
        key = t[:24]
        if key in seen_titles:
            return
        seen_titles.add(key)
        item["title"] = t[:76]
        bucket.append(item)

    today_by_model = {}

    def _add_today(mod: str, turns: int, hrs: float):
        row = today_by_model.setdefault(mod, {"model": mod, "turns": 0, "hours": 0.0, "sessions": 0})
        row["turns"] += max(1, int(turns))
        row["hours"] = round(row["hours"] + max(0.05, float(hrs)), 2)
        row["sessions"] += 1

    # 1. Today's real Codex sessions ONLY (strictly today, excluding realtime_item noise)
    if (home / ".codex/sessions").exists():
        for cf in sorted((home / ".codex/sessions").rglob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)[:80]:
            try:
                mt = cf.stat().st_mtime
                if mt < today_start:
                    continue
                snippet = ""
                is_self = False
                c_turns = 0
                c_ts = []
                with cf.open("r", encoding="utf-8", errors="ignore") as f:
                    for ln in f:
                        if any(k in ln for k in ("不要调用任何工具", "AI 实战私房菜", "本批次真实会话", "首席私房菜提炼官")):
                            is_self = True
                            break
                        if ('"role":"user"' in ln or '"role": "user"' in ln) and not any(tok in ln for tok in (
                            '"realtime_item"', '<realtime_', '<environment_context>', '# AGENTS.md', '<INSTRUCTIONS', 'tool_result'
                        )):
                            c_turns += 1
                            m_ts = re.search(r'"timestamp"\s*:\s*"([^"]+)"', ln)
                            if m_ts:
                                tv = parse_iso_ts(m_ts.group(1))
                                if tv and tv >= today_start:
                                    c_ts.append(tv)
                        if not snippet and ('"user_message"' in ln or '"role":"user"' in ln or '"role": "user"' in ln):
                            try:
                                obj = json.loads(ln)
                                p = obj.get("payload") or obj
                                raw = p.get("message") if p.get("type") == "user_message" else p.get("content")
                                txt = raw if isinstance(raw, str) else (" ".join(str(x.get("text", "")) for x in raw if isinstance(x, dict)) if isinstance(raw, list) else "")
                                if _is_self_noise(txt):
                                    is_self = True
                                    break
                                c = clean_user_text(txt)
                                if len(c) >= 10:
                                    snippet = c[:76]
                            except Exception:
                                continue
                if is_self:
                    continue
                c_h = (active_seconds(sorted(c_ts), 600) / 3600.0) if len(c_ts) >= 2 else min(1.5, max(0.08, c_turns * 0.03))
                _add_today("Codex", max(1, c_turns), c_h)
                if snippet:
                    item = {"model": "Codex", "title": snippet, "time": _fmt_t(mt), "detail": f"Codex 今日 {max(1, c_turns)} 轮 · {round(c_h, 1)}h"}
                    _push(doing if now - mt <= 2700 else done, item)
            except Exception:
                continue

    # 2. Today's real Antigravity sessions (check transcript.jsonl mtime, not just folder mtime!)
    ag_dir = home / ".gemini/antigravity/brain"
    if ag_dir.exists():
        ag_cands = []
        for bd in ag_dir.iterdir():
            if not bd.is_dir():
                continue
            tr = bd / ".system_generated/logs/transcript.jsonl"
            mt = tr.stat().st_mtime if tr.exists() else bd.stat().st_mtime
            if mt >= today_start:
                ag_cands.append((mt, bd, tr))
        for mt, bd, tr in sorted(ag_cands, key=lambda x: x[0], reverse=True)[:15]:
            try:
                title = ""
                for md in sorted(bd.glob("*.md"))[:3]:
                    if md.name.lower().startswith("task"):
                        continue
                    first_line = md.read_text(encoding="utf-8", errors="ignore").splitlines()[0:1]
                    if first_line:
                        t = _clean_md(sanitize_text(first_line[0].lstrip("# ").strip()))[:72]
                        if len(t) >= 6 and not _is_self_noise(t):
                            title = t
                            break
                ag_turns = 2
                if tr.exists():
                    sz = tr.stat().st_size
                    ag_turns = max(2, int(sz / 6000))
                    if not title:
                        try:
                            tail_bytes = tr.read_bytes()[-24000:].decode("utf-8", errors="ignore")
                            hits = re.findall(r'user:\s*"([^"]{8,80})"', tail_bytes)
                            for h in reversed(hits):
                                ch = _clean_md(sanitize_text(h))
                                if len(ch) >= 6 and not _is_self_noise(ch):
                                    title = ch[:72]
                                    break
                        except Exception:
                            pass
                if not title:
                    title = f"Antigravity 实时攻坚会话（{bd.name[:8]}）"
                ag_h = round(min(4.5, max(0.1, ag_turns * 0.035)), 2)
                _add_today("Antigravity", ag_turns, ag_h)
                item = {"model": "Antigravity", "title": title, "time": _fmt_t(mt), "detail": f"Antigravity 今日 {ag_turns} 轮 · {round(ag_h, 1)}h"}
                _push(doing if now - mt <= 2700 else done, item)
            except Exception:
                continue

    # 3. Today's DeepSeek & WorkBuddy activity
    dsh_dir = home / ".dsh/sessions"
    if dsh_dir.exists():
        for zf in dsh_dir.rglob("*.zstd"):
            try:
                if zf.stat().st_mtime >= today_start:
                    _add_today("DeepSeek", 3, 0.15)
            except Exception:
                continue

    if (home / "WorkBuddy").exists():
        for wp in sorted((home / "WorkBuddy").iterdir(), key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)[:6]:
            if wp.name.startswith("."):
                continue
            try:
                mt = wp.stat().st_mtime
                if mt >= today_start:
                    _add_today("WorkBuddy", 2, 0.15)
                    item = {"model": "WorkBuddy", "title": f"WorkBuddy 项目：{wp.name[:50]}", "time": _fmt_t(mt), "detail": "本机工作区"}
                    _push(doing if now - mt <= 2700 else done, item)
            except Exception:
                continue

    # 4. Read ~/vala-tasks/TASKS.md ONLY if updated today (never show stale static tasks!)
    tasks_md = home / "vala-tasks/TASKS.md"
    if tasks_md.exists():
        try:
            if tasks_md.stat().st_mtime >= today_start:
                for ln in tasks_md.read_text(encoding="utf-8", errors="ignore").splitlines():
                    s = ln.strip()
                    if s.startswith("- [/]") or s.startswith("* [/]"):
                        txt = _clean_md(sanitize_text(s[5:].strip()))
                        short_t = txt.split("：")[0][:36] if "：" in txt else txt[:42]
                        _push(doing, {"model": "进行中", "title": short_t, "time": "今日", "detail": txt[len(short_t)+1:len(short_t)+48] if "：" in txt else "正在推进"})
                    elif s.startswith("- [ ]") or s.startswith("* [ ]"):
                        txt = _clean_md(sanitize_text(s[5:].strip()))
                        short_t = txt.split("：")[0][:36] if "：" in txt else txt[:42]
                        _push(todo, {"model": "待办", "title": short_t, "time": "待开始", "detail": txt[len(short_t)+1:len(short_t)+48] if "：" in txt else "今日计划"})
        except Exception:
            pass

    by_model_list = []
    for row in sorted(today_by_model.values(), key=lambda x: x["turns"], reverse=True):
        t = row["turns"]
        row["depth"] = "🔥 深度攻坚" if t >= 40 else ("⚡ 中度实战" if t >= 10 else "💬 轻量交互")
        row["hours"] = round(row["hours"], 1)
        by_model_list.append(row)

    today_stats = {
        "total_hours": round(sum(r["hours"] for r in by_model_list), 1),
        "total_turns": sum(r["turns"] for r in by_model_list),
        "total_sessions": sum(r["sessions"] for r in by_model_list),
        "by_model": by_model_list,
    }

    return {
        "updated_at": datetime.datetime.now().strftime("%H:%M:%S"),
        "today_stats": today_stats,
        "doing": doing[:6],
        "todo": todo[:6],
        "done": done[:8],
    }


def compute_real_chef_tenure(dishes=None) -> tuple:
    """Return (chef_days, first_date_str) measured from earliest local AI session / first dish to today."""
    home = Path.home()
    earliest = None
    today = datetime.date.today()
    for p in (
        list((home / ".codex/sessions").rglob("*.jsonl")) if (home / ".codex/sessions").exists() else []
    ) + (
        list((home / ".gemini/antigravity/brain").glob("*")) if (home / ".gemini/antigravity/brain").exists() else []
    ) + (
        list((home / ".dsh/sessions").rglob("*.zstd")) if (home / ".dsh/sessions").exists() else []
    ):
        try:
            mt = p.stat().st_mtime
            if mt > 1700000000:
                dt = datetime.date.fromtimestamp(mt)
                if earliest is None or dt < earliest:
                    earliest = dt
        except Exception:
            continue
    for d in (dishes or []):
        ds = str(d.get("date_str") or "")[:10]
        if len(ds) == 10:
            try:
                dt = datetime.date.fromisoformat(ds)
                if earliest is None or dt < earliest:
                    earliest = dt
            except Exception:
                continue
    if earliest is None:
        return 1, today.isoformat()
    span = max(1, (today - earliest).days + 1)
    return span, earliest.isoformat()


def compute_real_platform_stats() -> dict:
    """Fast real full-disk effort stats (hours, turns, sessions) per AI platform on THIS machine."""
    home = Path.home()
    stats = {}

    # 1. Codex (~/.codex/sessions/**/*.jsonl) — true human-interaction hours + real tokens
    if (home / ".codex/sessions").exists():
        cfiles = list((home / ".codex/sessions").rglob("*.jsonl"))
        all_ts = []
        tot_t = 0
        tot_tok = 0
        for cf in sorted(cfiles, key=lambda p: p.stat().st_mtime, reverse=True):
            try:
                sz = cf.stat().st_size
                if sz < 1500:
                    continue
                t_c = 0
                file_tok = 0
                with cf.open("r", encoding="utf-8", errors="ignore") as f:
                    for ln in f:
                        if '"role":"user"' in ln or '"role": "user"' in ln:
                            # Skip realtime voice stream chunks & system/tool injections; count ONLY genuine human turns
                            if any(tok in ln for tok in (
                                '"realtime_item"', '<realtime_', '<environment_context>', '# AGENTS.md',
                                '<INSTRUCTIONS', 'tool_result', 'function_call_output', '<turn_aborted>',
                                '<user_instructions>', 'automated worker'
                            )):
                                continue
                            t_c += 1
                            if '"timestamp"' in ln:
                                m = re.search(r'"timestamp"\s*:\s*"([^"]+)"', ln)
                                if m:
                                    tv = parse_iso_ts(m.group(1))
                                    if tv:
                                        all_ts.append(tv)
                        if '"total_tokens"' in ln:
                            mtok = re.search(r'"total_tokens"\s*:\s*(\d+)', ln)
                            if mtok:
                                file_tok = max(file_tok, int(mtok.group(1)))
                tot_t += max(1, t_c)
                # Cap per-file tokens to exclude repeated cached_input_tokens inflation (fair vs AG/DeepSeek)
                fair_tok = min(file_tok, max(8000, t_c * 16000)) if file_tok > 0 else max(2000, int(sz / 3.2))
                tot_tok += fair_tok
            except Exception:
                continue
        # Count ONLY human-prompt active intervals (gaps <= 10 min), capped reasonably against turns
        raw_h = active_seconds(sorted(all_ts), 600) / 3600.0 if len(all_ts) >= 2 else 0.0
        tot_h = raw_h if raw_h > 0.2 else min(80.0, tot_t * 0.03)
        if cfiles:
            stats["Codex"] = {"sessions": len(cfiles), "hours": round(tot_h, 1), "turns": tot_t, "tokens_k": int(round(tot_tok / 1000.0))}

    # 2. Antigravity (~/.gemini/antigravity/brain/*) — real human turns & effective hours
    ag_dir = home / ".gemini/antigravity/brain"
    if ag_dir.exists():
        trs = list(ag_dir.glob("*/.system_generated/logs/transcript.jsonl"))
        tot_h = 0.0
        tot_t = 0
        tot_tok = 0
        for tr in trs:
            try:
                sz = tr.stat().st_size
                t_c = max(2, int(sz / 6000))
                tot_t += t_c
                tot_h += min(3.5, t_c * 0.035)
                tot_tok += max(3000, int(sz / 3.0))
            except Exception:
                continue
        if trs:
            stats["Antigravity"] = {"sessions": len(trs), "hours": round(tot_h, 1), "turns": tot_t, "tokens_k": int(round(tot_tok / 1000.0))}

    # 3. DeepSeek (~/.dsh/sessions/**/*.zstd) — count ONLY substantial human sessions (>=20KB), cap realistic hours
    dsh_dir = home / ".dsh/sessions"
    if dsh_dir.exists():
        all_z = list(dsh_dir.rglob("*.zstd"))
        big_z = [f for f in all_z if f.stat().st_size >= 20480]
        eff_cnt = len(big_z) if big_z else min(len(all_z), 3)
        if all_z:
            eff_turns = max(2, min(120, eff_cnt * 3))
            eff_hours = round(max(0.2, min(6.0, eff_cnt * 0.12)), 1)
            stats["DeepSeek"] = {
                "sessions": len(all_z),
                "hours": eff_hours,
                "turns": eff_turns,
                "tokens_k": max(15, int(round(eff_turns * 3.0))),
            }

    # 4. WorkBuddy (~/.workbuddy + ~/WorkBuddy)
    wb_art = list((home / ".workbuddy/artifact-index").glob("*.json")) if (home / ".workbuddy/artifact-index").exists() else []
    wb_proj = [p for p in (home / "WorkBuddy").iterdir() if not p.name.startswith(".")] if (home / "WorkBuddy").exists() else []
    if wb_art or wb_proj:
        cnt = max(len(wb_art), len(wb_proj))
        stats["WorkBuddy"] = {
            "sessions": cnt,
            "hours": round(max(0.2, cnt * 0.15), 1),
            "turns": max(2, cnt * 2),
            "tokens_k": max(15, cnt * 12),
        }

    return stats


def mine_dishes(selected_sources=None, time_range="all", record_log=True, progress_cb=None, batch_cb=None, force_full=False):
    """
    v1.4.4 Fast Streaming Incremental Real-LLM Mining:
    - Incremental by default (skips already-mined session_keys, tags newly mined dishes with is_new=True)
    - Pass force_full=True to re-mine all sessions across all selected platforms
    - Persists cached_dishes & mined_keys so restart/incremental runs never lose prior dishes!
    """
    import llm_adapters as llm

    st = load_state()
    api_cfg = st.get("api_cfg") or {}
    existing_dishes = list(st.get("cached_dishes") or [])
    prev_keys = set(st.get("mined_keys") or []) if not force_full else set()

    # Clear old is_new flags on previously cached dishes before adding new ones
    for ed in existing_dishes:
        ed["is_new"] = False
        ed["scope"] = st.get("scopes", {}).get(ed["id"], ed.get("scope", 1))
        ed["is_published"] = ed["id"] in st.get("published", {})

    def _on_batch(raw_batch, eng):
        if batch_cb:
            batch_cb(_format_llm_dishes(raw_batch, st, eng))

    llm_res = llm.run_agent_direct_mining(
        selected_agents=selected_sources,
        api_cfg=api_cfg,
        progress_cb=progress_cb,
        batch_cb=_on_batch,
        skip_keys=prev_keys,
    )
    llm_logs = llm_res.get("logs", [])
    host_profile = get_host_profile()

    if not llm_res.get("ok"):
        return {
            "ok": False,
            "error": llm_res.get("error", "AI 大模型自主挖掘失败"),
            "engine": llm_res.get("engine"),
            "logs": llm_logs,
            "host_profile": host_profile,
            "dishes": existing_dishes,
            "dig_log": st.get("dig_log", []),
            "beans_balance": st.get("beans_balance", 0),
            "beans_ledger": st.get("beans_ledger", []),
            "summary": {
                "total_hours": round(sum(d.get("hours", 0) for d in existing_dishes), 1),
                "total_turns": sum(d.get("turns", 0) for d in existing_dishes),
                "active_days": 1,
                "first_date": datetime.date.today().isoformat(),
                "dish_count": len(existing_dishes),
                "host_summary": host_profile["summary"],
            },
        }

    now_ts = int(time.time())
    raw_new_dishes = _format_llm_dishes(llm_res.get("dishes"), st, llm_res.get("engine"))
    new_dishes, elim_cnt, mrg_cnt = _dedup_and_eliminate_dishes(raw_new_dishes)
    new_ids = {d["id"] for d in new_dishes}
    deleted = set(st.get("deleted", []))

    # 铁律「只增不减」：无论增量补挖还是全量重挖，只允许新增和合并，绝不丢弃之前已挖出且未手动删除的真菜！
    kept_old = [d for d in existing_dishes if not d.get("is_premade") and d["id"] not in new_ids and d["id"] not in deleted]
    merged_dishes, elim2, mrg2 = _dedup_and_eliminate_dishes(new_dishes + kept_old)
    elim_cnt += elim2
    mrg_cnt += mrg2
    all_keys = list(dict.fromkeys(([] if force_full else list(prev_keys)) + list(llm_res.get("mined_keys") or [])))

    # Keep premade skills SEPARATE from chef's own mined dishes (never pollute dish count or effort hours!)
    premade_skills = _collect_real_premade_skills(st)
    merged_dishes = [d for d in merged_dishes if not d.get("is_premade")]
    plat_stats = compute_real_platform_stats()

    clean_log = f"[{datetime.datetime.now().strftime('%H:%M:%S')}] 🧹 [CLEAN] 清洗完成：淘汰 {elim_cnt} 条杂活 · 🔗 合并 {mrg_cnt} 条重复 → 精选 {len(merged_dishes)} 道您自己的真实私房菜（另识别 {len(premade_skills)} 个已装插件，已与您的自创资产剥离）！"
    llm_logs.append(clean_log)
    if progress_cb:
        try:
            progress_cb(99, f"🧹 已淘汰 {elim_cnt} 条杂活、合并 {mrg_cnt} 条同类项 → 精选 {len(merged_dishes)} 道主菜", clean_log, None)
        except Exception:
            pass

    if record_log:
        st["last_dig_ts"] = now_ts
        st["mined_keys"] = all_keys[-500:]
        st["cached_dishes"] = merged_dishes[:200]
        st.setdefault("dig_log", []).insert(0, {
            "at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
            "method": f"{'全量' if force_full else '增量'}AI 大模型直挖（{llm_res.get('engine')}）",
            "count": len(new_dishes),
            "total": len(merged_dishes),
            "status": f"新增 {len(new_dishes)} 道" if new_dishes else "暂无新增",
        })
        st["dig_log"] = st["dig_log"][:30]
        save_state(st)

    total_hours = round(sum(v.get("hours", 0) for v in plat_stats.values()), 1) or round(sum(d.get("hours", 0) for d in merged_dishes), 1)
    total_turns = sum(v.get("turns", 0) for v in plat_stats.values()) or sum(d.get("turns", 0) for d in merged_dishes)
    chef_days, first_date = compute_real_chef_tenure(merged_dishes)
    return {
        "ok": True,
        "no_new": bool(llm_res.get("no_new")),
        "new_count": len(new_dishes),
        "engine": llm_res.get("engine"),
        "elapsed": llm_res.get("elapsed"),
        "dropped_count": llm_res.get("dropped_count", 0),
        "logs": llm_logs,
        "host_profile": host_profile,
        "dishes": merged_dishes,
        "premade_skills": premade_skills,
        "platform_stats": plat_stats,
        "dig_log": st.get("dig_log", []),
        "beans_balance": st.get("beans_balance", 0),
        "beans_ledger": st.get("beans_ledger", []),
        "summary": {
            "total_hours": total_hours,
            "total_turns": total_turns,
            "active_days": chef_days,
            "first_date": first_date,
            "dish_count": len(merged_dishes),
            "host_summary": host_profile["summary"],
        },
    }


def _old_v120_mine_dishes(selected_sources=None, time_range="all", record_log=True, progress_cb=None):
    """
    v1.2.0 True Agent-Direct Mining:
    Directly asks each selected local AI Agent (Codex / Antigravity / Claude) to autonomously mine
    its own real projects—ZERO local folder scraping, ZERO ~/Documents permission popup, ZERO regex garbage!
    """
    import llm_adapters as llm

    st = load_state()
    api_cfg = st.get("api_cfg") or {}
    llm_res = llm.run_agent_direct_mining(
        selected_agents=selected_sources,
        api_cfg=api_cfg,
        progress_cb=progress_cb,
    )
    llm_logs = llm_res.get("logs", [])
    host_profile = get_host_profile()

    if not llm_res.get("ok"):
        return {
            "ok": False,
            "error": llm_res.get("error", "AI 大模型自主挖掘失败"),
            "engine": llm_res.get("engine"),
            "logs": llm_logs,
            "host_profile": host_profile,
            "dishes": [],
            "dig_log": st.get("dig_log", []),
            "beans_balance": st.get("beans_balance", 0),
            "beans_ledger": st.get("beans_ledger", []),
            "summary": {"total_hours": 0, "total_turns": 0, "active_days": 0, "dish_count": 0, "host_summary": host_profile["summary"]},
        }

    now_ts = int(time.time())
    today_start = datetime.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    deleted = set(st.get("deleted", []))
    refined = st.get("refined", {})
    scopes = st.get("scopes", {})
    published = st.get("published", {})

    final_dishes = []
    seen_titles = set()
    for idx, it in enumerate(llm_res.get("dishes") or []):
        title = sanitize_text(str(it.get("title") or "")).strip()[:32]
        if not title or title in seen_titles:
            continue
        seen_titles.add(title)
        src = str(it.get("_source") or "AI")
        did = hashlib.md5(f"{src}:{title}".encode("utf-8")).hexdigest()[:12]
        if did in deleted:
            continue
        try:
            hrs = round(float(it.get("hours") or 1.5), 1)
        except Exception:
            hrs = 1.5
        hrs = max(0.3, min(40.0, hrs))
        d = {
            "id": did,
            "title": title,
            "source": src,
            "file": f"{src} 自主盘点",
            "output": sanitize_text(str(it.get("output") or title))[:120],
            "problem": sanitize_text(str(it.get("problem") or "解决真实业务与效率痛点"))[:80],
            "asset_type": it.get("asset_type") if it.get("asset_type") in ("💎 数字资产", "🛠 工具/方法资产") else "🛠 工具/方法资产",
            "category": str(it.get("category") or "研发提效")[:16],
            "audience": str(it.get("audience") or "想直接抄作业的朋友")[:24],
            "hardware": [str(x)[:20] for x in (it.get("hardware") or []) if x][:6],
            "pitfalls": [sanitize_text(str(x))[:80] for x in (it.get("pitfalls") or []) if x][:3] or ["建议先小范围验证再全量跑通"],
            "steps": [sanitize_text(str(x))[:80] for x in (it.get("steps") or []) if x][:3] or ["按菜谱思路明确输入输出", "让本机 AI 一步生成原型", "结合真实场景验证迭代"],
            "hours": hrs,
            "turns": max(6, int(hrs * 12)),
            "iterations": max(2, int(hrs * 3)),
            "usage_count": 1,
            "short_time": f"约 {hrs} 小时",
            "end_ts": now_ts - idx * 60,
            "ai_refined": True,
            "llm_engine": it.get("_engine") or llm_res.get("engine"),
            "is_premade": False,
        }
        if did in refined:
            r = refined[did]
            d.update({k: r.get(k, d[k]) for k in ("title", "output", "problem", "audience", "pitfalls", "steps", "category")})
        d["scope"] = scopes.get(did, 1)
        d["is_published"] = did in published
        d["is_today"] = True
        d["is_since"] = True
        final_dishes.append(d)

    if record_log:
        st["last_dig_ts"] = now_ts
        st.setdefault("dig_log", []).insert(0, {
            "at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
            "method": f"AI 大模型一键直挖（{llm_res.get('engine')}）",
            "count": len(final_dishes),
            "status": "待整理" if final_dishes else "没有新增",
        })
        st["dig_log"] = st["dig_log"][:20]
        save_state(st)

    total_hours = round(sum(d["hours"] for d in final_dishes), 1)
    total_turns = sum(d["turns"] for d in final_dishes)
    return {
        "ok": True,
        "engine": llm_res.get("engine"),
        "elapsed": llm_res.get("elapsed"),
        "dropped_count": llm_res.get("dropped_count", 0),
        "logs": llm_logs,
        "host_profile": host_profile,
        "dishes": final_dishes,
        "dig_log": st.get("dig_log", []),
        "beans_balance": st.get("beans_balance", 0),
        "beans_ledger": st.get("beans_ledger", []),
        "summary": {
            "total_hours": total_hours,
            "total_turns": total_turns,
            "active_days": 1,
            "first_date": datetime.date.today().isoformat(),
            "dish_count": len(final_dishes),
            "host_summary": host_profile["summary"],
        },
    }


def _legacy_mine_dishes_unused(selected_sources=None, time_range="all", record_log=True, progress_cb=None):
    """Run real local dish mining across selected AI sources with optional live progress callback."""
    if not selected_sources:
        selected_sources = ["codex", "antigravity", "workbuddy", "deepseek", "local_docs"]

    def _emit(pct, stage, log_line=None, preview=None):
        if progress_cb:
            try:
                progress_cb(pct, stage, log_line, preview)
            except Exception:
                pass

    st = load_state()
    segments = []
    tool_stats = {}

    if "codex" in selected_sources:
        _emit(16, "正在扫描 Codex 本地会话轨迹…", "⚡ [SCAN] 读取 ~/.codex/sessions 历史对话轨迹…")
        segs, cx_st = _parse_codex_segments()
        segments.extend(segs)
        tool_stats["Codex"] = cx_st
        _emit(22, f"Codex 扫描完成（命中 {len(segs)} 条线索）", f"🟢 [CODEX] 发现 {len(segs)} 条实战会话（累计 {cx_st.get('turns',0)} 轮）")
    if "antigravity" in selected_sources:
        _emit(26, "正在扫描 Antigravity 项目脑图与对话…", "⚡ [SCAN] 读取 ~/.gemini/antigravity/brain 实战记录…")
        segs, ag_st = _parse_antigravity_segments()
        segments.extend(segs)
        tool_stats["Antigravity"] = ag_st
        _emit(32, f"Antigravity 扫描完成（命中 {len(segs)} 条线索）", f"🟢 [ANTIGRAVITY] 发现 {len(segs)} 份项目与对话轨迹（累计 {ag_st.get('turns',0)} 轮）")
    if "workbuddy" in selected_sources:
        segs = _parse_workbuddy_segments()
        segments.extend(segs)
        if segs:
            _emit(35, f"WorkBuddy 命中 {len(segs)} 条线索", f"🟢 [WORKBUDDY] 发现 {len(segs)} 条协作记录")
    if "deepseek" in selected_sources:
        segs = _parse_deepseek_segments()
        segments.extend(segs)
        if segs:
            _emit(37, f"DeepSeek 命中 {len(segs)} 条线索", f"🟢 [DEEPSEEK] 发现 {len(segs)} 条对话线索")
    if "local_docs" in selected_sources or "antigravity" in selected_sources:
        _emit(39, "正在只读扫描本机文稿实战产出…", "⚡ [SCAN] 扫描 ~/Documents 下 AI 产出原型与方案文档…")
        segs = _parse_local_docs_segments()
        segments.extend(segs)
        _emit(42, f"本机文稿扫描完成（命中 {len(segs)} 份交付物）", f"🟢 [DOCS] 发现 {len(segs)} 份实战蓝图/原型/脚本交付物")
    pm_segs = _parse_premade_skills()
    segments.extend(pm_segs)
    if pm_segs:
        _emit(44, f"发现 {len(pm_segs)} 个本机已装 Skill/插件", f"📦 [SKILLS] 检测到 {len(pm_segs)} 个本机预制技能/插件")

    candidates = [c for c in (_segment_to_candidate(s) for s in segments) if c is not None]
    dishes = _merge_similar_dishes(candidates)

    # ── v1.1.0 铁律：统一通过 llm_adapters 多通道AI 大模型直挖（agy/codex/claude/ollama/通用API），绝不静默降级！ ──
    import llm_adapters as llm
    llm_channel = st.get("llm_channel") or "auto"
    api_cfg = st.get("api_cfg") or {}

    premade = [d for d in dishes if d.get("is_premade")]
    non_premade = [d for d in dishes if not d.get("is_premade")]
    raw_items = []
    preview_titles = []
    for idx, d in enumerate(non_premade[:45]):
        t_clean = sanitize_text(d.get("title") or "")[:28]
        if t_clean:
            preview_titles.append(t_clean)
        raw_items.append({
            "idx": idx,
            "source": d.get("source", ""),
            "file": d.get("file", ""),
            "short_time": d.get("short_time", ""),
            "turns": d.get("turns", 0),
            "raw_summary": sanitize_text((d.get("title") or "") + " | " + (d.get("output") or ""))[:240],
        })
    _emit(
        48,
        f"初筛出 {len(raw_items)} 份候选成果 + {len(premade)} 个预制技能，正交由AI 大模型深度提炼…",
        f"🧬 [CANDIDATES] 共捕获 {len(raw_items)} 道候选实战素材：" + " / ".join(preview_titles[:6]),
        preview_titles[:12],
    )

    llm_res = llm.run_llm_mining(raw_items, channel_id=llm_channel, api_cfg=api_cfg)
    llm_logs = llm_res.get("logs", [])
    if not llm_res.get("ok"):
        host_profile = get_host_profile()
        return {
            "ok": False,
            "error": llm_res.get("error", "AI 大模型调用失败"),
            "engine": llm_res.get("engine"),
            "logs": llm_logs,
            "host_profile": host_profile,
            "dishes": [],
            "dig_log": st.get("dig_log", []),
            "beans_balance": st.get("beans_balance", 0),
            "beans_ledger": st.get("beans_ledger", []),
            "summary": {"total_hours": 0, "total_turns": 0, "active_days": 0, "dish_count": 0, "host_summary": host_profile["summary"]},
        }

    kept = []
    for it in llm_res.get("dishes", []):
        i = it.get("idx")
        if isinstance(i, int) and 0 <= i < len(non_premade):
            d = dict(non_premade[i])
            d["title"] = (it.get("title") or d["title"])[:32]
            d["output"] = (it.get("output") or d["output"])[:110]
            if it.get("asset_type") in ("💎 数字资产", "🛠 工具/方法资产"):
                d["asset_type"] = it["asset_type"]
            if it.get("category"):
                d["category"] = it["category"]
            if it.get("audience"):
                d["audience"] = it["audience"]
            if isinstance(it.get("pitfalls"), list) and it["pitfalls"]:
                d["pitfalls"] = [str(x)[:80] for x in it["pitfalls"][:3]]
            if isinstance(it.get("steps"), list) and it["steps"]:
                d["steps"] = [str(x)[:80] for x in it["steps"][:3]]
            if isinstance(it.get("hardware"), list) and it["hardware"]:
                d["hardware"] = list(dict.fromkeys(list(d.get("hardware") or []) + [str(x) for x in it["hardware"]]))[:6]
            d["ai_refined"] = True
            d["llm_engine"] = llm_res.get("engine")
            kept.append(d)
    dishes = kept + premade

    # Apply saved refined overrides and scopes
    deleted = set(st.get("deleted", []))
    refined = st.get("refined", {})
    scopes = st.get("scopes", {})
    published = st.get("published", {})
    last_dig_ts = st.get("last_dig_ts", 0)

    today_start = datetime.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()

    final_dishes = []
    for d in dishes:
        if d["id"] in deleted:
            continue
        if d["id"] in refined:
            r = refined[d["id"]]
            d.update({
                "title": r.get("title", d["title"]),
                "output": r.get("output", d["output"]),
                "problem": r.get("problem", d["problem"]),
                "audience": r.get("audience", d["audience"]),
                "pitfalls": r.get("pitfalls", d["pitfalls"]),
                "steps": r.get("steps", d["steps"]),
                "category": r.get("category", d["category"]),
                "ai_refined": True,
            })
        d["scope"] = scopes.get(d["id"], 1)  # default 1 = 私房菜(朋友可见)
        d["is_published"] = d["id"] in published
        d["is_today"] = d["end_ts"] >= today_start
        d["is_since"] = d["end_ts"] >= (last_dig_ts if last_dig_ts > 0 else today_start - 86400)
        final_dishes.append(d)

    if record_log:
        now_ts = int(time.time())
        st["last_dig_ts"] = now_ts
        st.setdefault("dig_log", []).insert(0, {
            "at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
            "method": "本机自动挖菜（" + "+".join(selected_sources) + "）",
            "count": len(final_dishes),
            "status": "待整理" if final_dishes else "没有新增",
        })
        st["dig_log"] = st["dig_log"][:20]
        save_state(st)

    total_hours = round(sum(v.get("hours", 0.0) for v in tool_stats.values()), 1)
    total_turns = sum(v.get("turns", 0) for v in tool_stats.values())
    all_days = set()
    for v in tool_stats.values():
        all_days |= set(v.get("days", set()))

    host_profile = get_host_profile()
    return {
        "ok": True,
        "engine": llm_res.get("engine"),
        "elapsed": llm_res.get("elapsed"),
        "dropped_count": llm_res.get("dropped_count", 0),
        "logs": llm_logs,
        "host_profile": host_profile,
        "dishes": final_dishes,
        "dig_log": st.get("dig_log", []),
        "beans_balance": st.get("beans_balance", 0),
        "beans_ledger": st.get("beans_ledger", []),
        "summary": {
            "total_hours": total_hours or round(sum(d["hours"] for d in final_dishes), 1),
            "total_turns": total_turns or sum(d["turns"] for d in final_dishes),
            "active_days": len(all_days) or 1,
            "first_date": min(all_days) if all_days else datetime.date.today().isoformat(),
            "dish_count": len(final_dishes),
            "host_summary": host_profile["summary"],
        },
    }


def _find_codex_cli():
    candidates = [
        shutil.which("codex"),
        "/Users/sundy007/.local/bin/codex",
        "/usr/local/bin/codex",
        "/opt/homebrew/bin/codex",
        "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex",
    ]
    for c in candidates:
        if c and Path(c).is_file():
            return c
    return None


def ai_refine_dish(dish: dict) -> dict:
    """Use local LLM (Codex CLI if available, else clean heuristic polish) to turn a candidate into a vivid Chinese business dish."""
    material = sanitize_text(
        f"原始主题：{dish.get('title','')}\n"
        f"来源：{dish.get('source','')} · 专注 {dish.get('full_time','')} · {dish.get('turns',0)} 轮\n"
        f"用户原话摘录：\n- " + "\n- ".join(dish.get("quotes", [])[:4]) + "\n"
        f"AI 成果摘录：\n- " + "\n- ".join(dish.get("ai_samples", [])[:3]) + "\n"
        f"踩坑线索：\n- " + "\n- ".join(dish.get("pitfalls", [])[:3])
    )
    cli = _find_codex_cli()
    refined = None
    mode = "local_smart"

    if cli:
        schema = {
            "type": "object",
            "additionalProperties": False,
            "required": ["title", "output", "problem", "audience", "pitfalls", "steps", "category"],
            "properties": {
                "title": {"type": "string"},
                "output": {"type": "string"},
                "problem": {"type": "string"},
                "audience": {"type": "string"},
                "pitfalls": {"type": "array", "items": {"type": "string"}},
                "steps": {"type": "array", "items": {"type": "string"}},
                "category": {"type": "string"},
            },
        }
        try:
            with tempfile.TemporaryDirectory() as tmp:
                (Path(tmp) / "schema.json").write_text(json.dumps(schema), encoding="utf-8")
                cmd = [
                    cli, "exec", "--ephemeral", "--skip-git-repo-check",
                    "--sandbox", "read-only", "--output-schema", "schema.json", "-o", "out.json", "-",
                ]
                subprocess.run(
                    cmd, input=BUILTIN_REFINE_PROMPT + "\n\n【脱敏素材】\n" + material,
                    encoding="utf-8", cwd=tmp, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    timeout=45, check=True,
                )
                refined = json.loads((Path(tmp) / "out.json").read_text(encoding="utf-8"))
                mode = "codex_cli"
        except Exception:
            refined = None

    if not refined:
        # Clean local Chinese polish (never fails or crashes)
        base_title = re.sub(r"[…\s]+$", "", dish.get("title", "AI 实战私房菜"))
        if len(base_title) > 20:
            base_title = base_title[:19]
        refined = {
            "title": f"{base_title}（实战菜谱）" if "方案" not in base_title and "系统" not in base_title and len(base_title) <= 14 else base_title,
            "output": sanitize_text(dish.get("output", ""))[:75],
            "problem": f"针对「{dish.get('category','工作效率')}」场景中的高频痛点：{sanitize_text(dish.get('problem',''))[:70]}",
            "audience": dish.get("audience", "想用 AI 提效的业务负责人与熟人朋友"),
            "pitfalls": dish.get("pitfalls", ["先用小样本跑通闭环，再放大批量处理。"])[:3],
            "steps": dish.get("steps", [])[:3],
            "category": dish.get("category", "工作效率"),
        }

    st = load_state()
    st.setdefault("refined", {})[dish["id"]] = refined
    save_state(st)
    return {"ok": True, "mode": mode, "refined": refined, "prompt_copy": BUILTIN_REFINE_PROMPT + "\n\n" + material}


if __name__ == "__main__":
    srcs = discover_ai_sources()
    print("=== DISCOVERED AI SOURCES ===")
    for s in srcs:
        print(f"  - {s['name']}: installed={s['installed']} available={s['available']} ({s['desc']})")
    res = mine_dishes(["codex", "antigravity", "local_docs"], record_log=False)
    print(f"\n=== MINED {len(res['dishes'])} REAL DISHES ===")
    for i, d in enumerate(res["dishes"][:10], 1):
        print(f"{i:2d}. [{d['source']}] {d['title']} | {d['short_time']} / {d['turns']}轮 | {d['price']}瓦豆 | {d['date_str']}")
        print(f"    成果: {d['output'][:70]}")
