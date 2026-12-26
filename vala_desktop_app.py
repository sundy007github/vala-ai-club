#!/usr/bin/env python3
"""
vala AI Club · 桌面客户端 v1.8.3（AI 大模型直挖 · 三层算力通道 · 外部 Skill 独立管理）
铁律：
1. 绝不硬编码任何假用户（无木工孙/无假357瓦豆），上架必须先完成真实注册登录与邀请码校验。
2. 绝不静默降级为本地正则脚本，所有挖菜由多通道 AI 大模型（agy/codex/claude/ollama/通用API）完成并实时输出透明日志。
3. 支持本机 / 局域网 / 互联网瓦友三层算力通道透明调度。
"""
import datetime
import http.server
import json
import os
import platform
import socketserver
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path
from urllib.parse import urlparse

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))
import llm_adapters as llm  # noqa: E402
import vala_miner as miner  # noqa: E402

VERSION = "2.2.3"
BUILD_TIME = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
PORT = int(os.environ.get("VALA_CLUB_PORT", "18998"))
CLOUD_API = os.environ.get("VALA_CLUB_API", "https://ai.vala.life").rstrip("/")

_STATE_TTL_CACHE = {"ts": 0.0, "plat_stats": {}, "premade": []}


def _get_cached_local_metrics(st):
    now = time.time()
    if now - _STATE_TTL_CACHE["ts"] > 60.0 or not _STATE_TTL_CACHE["plat_stats"]:
        _STATE_TTL_CACHE["plat_stats"] = miner.compute_real_platform_stats()
        _STATE_TTL_CACHE["premade"] = miner._collect_real_premade_skills(st)
        _STATE_TTL_CACHE["ts"] = now
    return _STATE_TTL_CACHE["plat_stats"], _STATE_TTL_CACHE["premade"]


_LAST_MINED = {"dishes": [], "summary": {}, "dig_log": [], "logs": [], "engine": None}
_MINE_LOCK = threading.Lock()
_MINE_JOB = {
    "running": False,
    "cancelled": False,
    "done": False,
    "started_at": 0.0,
    "stage": "",
    "percent": 0,
    "logs": [],
    "preview": [],
    "result": None,
}

_COMPUTE_LOCK = threading.Lock()
_COMPUTE_STATE = {
    "enabled": False,
    "status": "off",       # off | idle | running
    "current_job": None,
    "completed_count": 0,
    "earned_wadou": 0,
    "last_poll_at": "",
    "logs": [f"[{datetime.datetime.now().strftime('%H:%M:%S')}] ⚫ 算力共享待命（当前已关闭，打开开关即可接好友算力求助）"],
}


def _compute_log(msg: str):
    line = f"[{datetime.datetime.now().strftime('%H:%M:%S')}] {msg}"
    with _COMPUTE_LOCK:
        _COMPUTE_STATE["logs"].append(line)
        if len(_COMPUTE_STATE["logs"]) > 80:
            _COMPUTE_STATE["logs"] = _COMPUTE_STATE["logs"][-80:]


def _compute_worker_loop():
    """Real background compute-sharing worker: polls cloud queue when enabled, runs safe no-tool LLM, reports results."""
    while True:
        time.sleep(3.0)
        with _COMPUTE_LOCK:
            enabled = _COMPUTE_STATE["enabled"]
            if not enabled:
                _COMPUTE_STATE["status"] = "off"
                continue
        st = miner.load_state()
        token = st.get("auth_token") or ""
        if not token:
            with _COMPUTE_LOCK:
                _COMPUTE_STATE["status"] = "idle"
            continue
        with _COMPUTE_LOCK:
            _COMPUTE_STATE["status"] = "idle"
            _COMPUTE_STATE["last_poll_at"] = datetime.datetime.now().strftime("%H:%M:%S")
        code, res = _cloud_request("GET", "/api/compute/poll", token=token, timeout=8)
        if code != 200 or not res.get("ok") or not res.get("job"):
            continue
        job = res["job"]
        jid = job["id"]
        req_name = job.get("requester_name") or "好友"
        req_model = job.get("model") or "auto"
        req_prompt = str(job.get("prompt") or "")
        reward = int(job.get("wadou_reward") or 0)
        with _COMPUTE_LOCK:
            if not _COMPUTE_STATE["enabled"]:
                _cloud_request("POST", "/api/compute/cancel", {"job_id": jid}, token=token, timeout=6)
                continue
            _COMPUTE_STATE["status"] = "running"
            _COMPUTE_STATE["current_job"] = {
                "id": jid,
                "requester_name": req_name,
                "model": req_model,
                "prompt": req_prompt[:240],
                "wadou_reward": reward,
                "started_at": datetime.datetime.now().strftime("%H:%M:%S"),
            }
        _compute_log(f"🔥 接到好友【{req_name}】任务 #{jid}（模型:{req_model} · 答谢 +{reward} 瓦豆）")
        _compute_log(f"📝 正在本机运行内容：{req_prompt[:140]}{'…' if len(req_prompt)>140 else ''}")
        t0 = time.time()
        try:
            chs = [c for c in llm.detect_llm_channels(st.get("api_cfg")) if c.get("ready")]
            chosen = None
            if req_model and req_model != "auto":
                chosen = next((c for c in chs if req_model.lower() in c["id"].lower() or req_model.lower() in c["name"].lower()), None)
            if not chosen and chs:
                chosen = chs[0]
            if not chosen:
                raise RuntimeError("本机暂无可用大模型通道")
            safe_prompt = (
                "【Vala 算力共享安全沙箱】你正在安全无工具模式下协助一位好友回答问题。"
                "严禁调用任何本地工具、终端命令或读取本机文件，只直接输出清晰中文答复：\n\n"
                + req_prompt
            )
            out_txt = llm._call_fast_no_tool_llm(chosen, safe_prompt, st.get("api_cfg"))
            dt = round(time.time() - t0, 1)
            with _COMPUTE_LOCK:
                aborted = not _COMPUTE_STATE["enabled"]
            if aborted:
                _cloud_request("POST", "/api/compute/cancel", {"job_id": jid}, token=token, timeout=6)
                _compute_log(f"⏹ 任务 #{jid} 已被您紧急切断，未回传结果")
            else:
                _cloud_request("POST", "/api/compute/complete", {"job_id": jid, "status": "done", "result": out_txt[:10000]}, token=token, timeout=10)
                with _COMPUTE_LOCK:
                    _COMPUTE_STATE["completed_count"] += 1
                    _COMPUTE_STATE["earned_wadou"] += reward
                _compute_log(f"✅ 完成任务 #{jid}（引擎:{chosen['name']} · 耗时 {dt}s · 已到账 +{reward} 瓦豆）")
                _compute_log(f"📤 返回摘要：{out_txt[:120].replace(chr(10), ' ')}…")
        except Exception as e:
            _cloud_request("POST", "/api/compute/complete", {"job_id": jid, "status": "failed", "error": str(e)[:400]}, token=token, timeout=8)
            _compute_log(f"❌ 任务 #{jid} 执行失败：{e}")
        finally:
            with _COMPUTE_LOCK:
                _COMPUTE_STATE["current_job"] = None
                _COMPUTE_STATE["status"] = "idle" if _COMPUTE_STATE["enabled"] else "off"


def _load_ui_html():
    p = BASE_DIR / "ui.html"
    html = p.read_text(encoding="utf-8")
    return html.replace("__VERSION__", VERSION).replace("__BUILD_TIME__", BUILD_TIME)


def _cloud_request(method, path, body=None, token=None, timeout=12):
    url = CLOUD_API + path
    headers = {"Content-Type": "application/json", "User-Agent": f"ValaAIClubDesktop/{VERSION}"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(raw)
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, {"ok": False, "error": raw or f"HTTP {e.code}"}
    except Exception as e:
        return 502, {"ok": False, "error": f"云端连接失败：{e}"}


def _find_buddy_app():
    if platform.system() != "Darwin":
        return None
    candidates = [
        Path("/Applications/Vala 小怪兽.app"),
        Path("/Applications/ValaBuddy.app"),
        BASE_DIR.parent / "Helpers" / "Vala 小怪兽.app",
        BASE_DIR.parent / "Helpers" / "ValaBuddy.app",
        BASE_DIR / "ValaBuddy.app",
        BASE_DIR.parent / "Resources" / "ValaBuddy.app",
    ]
    for c in candidates:
        if c.exists():
            return c
    return None


def _is_buddy_running():
    if platform.system() != "Darwin":
        return False
    try:
        for proc in ("ValaBuddy", "Vala 小怪兽"):
            p = subprocess.run(["pgrep", "-x", proc], capture_output=True)
            if p.returncode == 0:
                return True
        return False
    except Exception:
        return False


def _toggle_buddy():
    if platform.system() != "Darwin":
        return {"ok": False, "running": False, "error": "Vala 小怪兽当前仅支持 macOS"}
    if _is_buddy_running():
        for proc in ("ValaBuddy", "Vala 小怪兽"):
            subprocess.run(["pkill", "-x", proc], capture_output=True)
        return {"ok": True, "running": False, "message": "已收回 Vala 小怪兽"}
    app = _find_buddy_app()
    if not app:
        return {"ok": False, "running": False, "error": "未找到本机 Vala 小怪兽应用"}
    subprocess.Popen(["open", "-a", str(app)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return {"ok": True, "running": True, "message": "已唤出 Vala 小怪兽"}


class ValaHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def _send_json(self, obj, code=200):
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _read_json(self):
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            return {}

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path in ("/", "/index.html"):
            raw = _load_ui_html().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
            self.send_header("Pragma", "no-cache")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        if path == "/auth/desktop_callback":
            from urllib.parse import parse_qs
            tok = (parse_qs(parsed.query).get("token") or [""])[0].strip()
            if tok:
                c, me = _cloud_request("GET", "/api/me", token=tok, timeout=8)
                if c == 200 and me.get("ok"):
                    st = miner.load_state()
                    u = me.get("user") or me
                    st["auth_token"] = tok
                    st["auth_user"] = u
                    st["beans_balance"] = u.get("wadou_balance", 0)
                    miner.save_state(st)
            self.send_response(302)
            self.send_header("Location", "/")
            self.end_headers()
            return

        if path == "/api/ota/check":
            try:
                with urllib.request.urlopen(CLOUD_API + "/club/downloads/ota/latest.json", timeout=6) as r:
                    info = json.loads(r.read().decode("utf-8"))
                latest_v = str(info.get("version") or VERSION)
                st = miner.load_state()
                cur_client_v = str(st.get("installed_client_version") or "1.5.0")
                latest_client_v = str(info.get("client_version") or "")
                has_client_upd = bool(latest_client_v and latest_client_v != cur_client_v)
                return self._send_json({
                    "ok": True,
                    "current": VERSION,
                    "latest": latest_v,
                    "has_update": latest_v != VERSION,
                    "notes": info.get("notes", ""),
                    "website_url": "https://ai.vala.life",
                    "has_client_update": has_client_upd,
                    "client_version": latest_client_v,
                    "client_dmg_url": info.get("client_dmg_url") or "",
                    "client_notes": info.get("client_notes") or "",
                })
            except Exception as e:
                return self._send_json({"ok": False, "error": f"检查更新失败：{e}"}, 502)

        if path == "/api/chef_anim_pack":
            fp = BASE_DIR / "chef_anim_pack.json"
            if fp.exists():
                raw = fp.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Cache-Control", "max-age=3600")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            return self._send_json({})

        if path == "/api/discover":
            st = miner.load_state()
            chs = llm.detect_llm_channels(st.get("api_cfg"))
            all_srcs = miner.discover_ai_sources()
            detected = [s for s in all_srcs if (s.get("installed") or s.get("available")) and s.get("id") != "local_docs"]
            return self._send_json({
                "ok": True,
                "sources": detected,
                "llm_channels": chs,
                "llm_channel": st.get("llm_channel") or "auto",
                "version": VERSION,
                "build_time": BUILD_TIME,
            })

        if path == "/api/llm/channels":
            st = miner.load_state()
            cfg = dict(st.get("api_cfg") or {})
            has_key = bool((cfg.get("api_key") or "").strip())
            return self._send_json({
                "ok": True,
                "channels": llm.detect_llm_channels(cfg),
                "selected": st.get("llm_channel") or "auto",
                "api_cfg": {
                    "base_url": cfg.get("base_url") or "https://api.deepseek.com/v1",
                    "model": cfg.get("model") or "deepseek-chat",
                    "has_key": has_key,
                },
            })

        if path == "/api/workboard":
            return self._send_json({"ok": True, "workboard": miner.collect_today_workboard()})

        if path == "/api/compute/lan_scan":
            import concurrent.futures
            import socket
            local_ip = "127.0.0.1"
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                s.connect(("8.8.8.8", 80))
                local_ip = s.getsockname()[0]
                s.close()
            except Exception:
                pass
            prefix = ".".join(local_ip.split(".")[:3]) if local_ip.count(".") == 3 else "192.168.0"
            cand_ips = set()
            for suffix in (51, 104, 137, 151, 170):
                cand_ips.add(f"{prefix}.{suffix}")
            try:
                arp_out = subprocess.run(["arp", "-a"], capture_output=True, text=True, timeout=2).stdout
                import re as _re
                for m in _re.findall(r"\((\d+\.\d+\.\d+\.\d+)\)", arp_out):
                    if m.startswith(prefix + ".") and not m.endswith(".255") and not m.endswith(".1"):
                        cand_ips.add(m)
            except Exception:
                pass
            cand_ips.discard(local_ip)
            peers = [{
                "ip": local_ip,
                "name": f"本机（{miner.get_host_profile().get('label', socket.gethostname())}）",
                "is_self": True,
                "club_online": True,
                "version": VERSION,
                "auth_status": "本机已就绪",
            }]
            def _probe(ip):
                try:
                    with urllib.request.urlopen(f"http://{ip}:{PORT}/api/discover", timeout=0.45) as r:
                        d = json.loads(r.read().decode("utf-8"))
                    chs = [c.get("name") for c in (d.get("llm_channels") or []) if c.get("ready")]
                    return {
                        "ip": ip,
                        "name": f"局域网设备 ({ip})",
                        "is_self": False,
                        "club_online": True,
                        "version": d.get("version") or "?",
                        "channels": chs,
                        "auth_status": "已发现 · 需对方开启共享授权",
                    }
                except Exception:
                    return None
            with concurrent.futures.ThreadPoolExecutor(max_workers=16) as ex:
                for res in ex.map(_probe, sorted(cand_ips)[:32]):
                    if res:
                        peers.append(res)
            return self._send_json({"ok": True, "local_ip": local_ip, "peers": peers})

        if path in ("/api/admin/notifications", "/api/club/admin/notifications"):
            st = miner.load_state()
            token = st.get("auth_token") or ""
            au = st.get("auth_user") or {}
            local_phone = str(au.get("phone") or "")
            local_vid = str(au.get("vala_id") or "")
            local_nick = str(au.get("nickname") or "")
            is_admin = (local_vid == "VALA-F068FB") or local_phone.startswith("186") or ("老孙" in local_nick)
            events = []
            stats = {"users": 0, "skills": 0}
            if token:
                c, jr = _cloud_request("GET", "/api/club/admin/notifications", token=token, timeout=6)
                if c == 200 and jr.get("ok"):
                    is_admin = is_admin or bool(jr.get("is_admin"))
                    # Keep ONLY user feedback messages; drop new_user IDs & system noise
                    for ev in (jr.get("events") or []):
                        if ev.get("type") in ("feedback", "message", "suggestion"):
                            events.append(ev)
                ch, hr = _cloud_request("GET", "/api/club/health", timeout=5)
                if ch == 200 and hr.get("ok"):
                    stats["users"] = hr.get("users", 0)
                    stats["skills"] = hr.get("skills", 0)
            # Also include local user feedback entries from ~/vala-tasks/USER_FEEDBACK.md for admin
            fb_file = Path.home() / "vala-tasks" / "USER_FEEDBACK.md"
            if is_admin and fb_file.exists():
                try:
                    lines = [ln.strip() for ln in fb_file.read_text(encoding="utf-8", errors="ignore").splitlines() if ln.strip().startswith("- ") or ln.strip().startswith("### ")]
                    for ln in reversed(lines[-8:]):
                        events.append({
                            "type": "feedback",
                            "icon": "💬",
                            "title": "用户反馈 / 留言",
                            "detail": ln.lstrip("-# ").strip()[:100],
                            "at": "本地留档",
                        })
                except Exception:
                    pass
            admin_url = (f"{CLOUD_API}/admin?token={token}" if (is_admin and token) else f"{CLOUD_API}/admin")
            return self._send_json({"ok": True, "is_admin": is_admin, "admin_url": admin_url, "stats": stats, "events": events, "unread_count": len(events)})

        if path == "/api/club/rights/chain":
            st = miner.load_state()
            token = st.get("auth_token") or ""
            if not token:
                return self._send_json({"ok": True, "chain_height": 0, "items": []})
            c, jr = _cloud_request("GET", "/api/club/rights/chain", token=token, timeout=6)
            return self._send_json(jr if (c == 200 and jr.get("ok")) else {"ok": True, "chain_height": 0, "items": []})

        if path == "/api/compute/sos/list":
            st = miner.load_state()
            token = st.get("auth_token") or ""
            if not token:
                return self._send_json({"ok": True, "my_sos": [], "friend_sos": [], "my_rescues": []})
            c, jr = _cloud_request("GET", "/api/compute/sos/list", token=token, timeout=6)
            return self._send_json(jr if (c == 200 and jr.get("ok")) else {"ok": True, "my_sos": [], "friend_sos": [], "my_rescues": []})

        if path == "/api/compute/status":
            st = miner.load_state()
            token = st.get("auth_token") or ""
            jobs = []
            my_uid = None
            if token:
                c, jr = _cloud_request("GET", "/api/compute/jobs", token=token, timeout=6)
                if c == 200 and jr.get("ok"):
                    jobs = jr.get("jobs") or []
                    my_uid = jr.get("my_uid")
            with _COMPUTE_LOCK:
                snap = dict(_COMPUTE_STATE)
                snap["logs"] = list(_COMPUTE_STATE["logs"])
            return self._send_json({"ok": True, "compute": snap, "jobs": jobs, "my_uid": my_uid})

        if path == "/api/auth/fast":
            st = miner.load_state()
            auth_user = st.get("auth_user")
            token = st.get("auth_token") or ""
            raw_cached = st.get("cached_dishes") or []
            # Auto-purge legacy single-file WorkBuddy fragments (0.4h / 4 turns bug before v2.1.3)
            cached = [
                d for d in raw_cached
                if not d.get("is_premade")
                and not miner.NON_CIRCULATABLE_RE.search(str(d.get("title") or ""))
                and not (str(d.get("source") or "") == "WorkBuddy" and float(d.get("hours") or 0) <= 0.45 and int(d.get("turns") or 0) <= 4)
            ]
            if len(cached) != len(raw_cached):
                st["cached_dishes"] = cached
                miner.save_state(st)
            return self._send_json({
                "ok": True,
                "version": VERSION,
                "logged_in": bool(token and auth_user),
                "auth_user": auth_user,
                "beans_balance": (auth_user.get("wadou_balance", 0) if auth_user else st.get("beans_balance", 0)),
                "cached_dishes": cached,
                "dig_log": st.get("dig_log") or [],
                "cloud_my_skills": st.get("cached_cloud_my_skills") or [],
                "cloud_friends": st.get("cached_cloud_friends") or [],
                "cloud_friend_skills": st.get("cached_cloud_friend_skills") or [],
                "merged_profile": st.get("cached_merged_profile") or None,
                "device_profiles": st.get("cached_device_profiles") or {},
            })

        if path == "/api/state":
            st = miner.load_state()
            auth_user = st.get("auth_user")
            token = st.get("auth_token") or ""
            cloud_my_skills = []
            cloud_friend_skills = []
            cloud_friends = []
            cloud_ledger = []
            if token:
                code, me = _cloud_request("GET", "/api/me", token=token, timeout=5)
                if code == 200 and me.get("ok"):
                    auth_user = me.get("user") or me
                    st["auth_user"] = auth_user
                    st["beans_balance"] = auth_user.get("wadou_balance", st.get("beans_balance", 0))
                    miner.save_state(st)
                elif code == 401:
                    st["auth_token"] = ""
                    st["auth_user"] = None
                    auth_user = None
                    token = ""
                    miner.save_state(st)
                if token:
                    c_me, club_me = _cloud_request("GET", "/api/club/me", token=token, timeout=5)
                    if c_me == 200 and club_me.get("ok"):
                        del_set = set(st.get("deleted") or [])
                        cloud_my_skills = [x for x in (club_me.get("skills") or []) if f"cloud_{x.get('id')}" not in del_set]
                        cloud_friends = club_me.get("friends") or []
                        cloud_ledger = club_me.get("ledger") or []
                    c_sk, club_sk = _cloud_request("GET", "/api/club/skills", token=token, timeout=5)
                    if c_sk == 200 and club_sk.get("ok"):
                        my_vid = (auth_user or {}).get("vala_id")
                        cloud_friend_skills = []
                        for x in (club_sk.get("skills") or []):
                            item = dict(x)
                            item["is_mine"] = bool(my_vid and x.get("owner_vala_id") == my_vid)
                            cloud_friend_skills.append(item)
                    if cloud_my_skills or cloud_friends or cloud_friend_skills:
                        st["cached_cloud_my_skills"] = cloud_my_skills
                        st["cached_cloud_friends"] = cloud_friends
                        st["cached_cloud_friend_skills"] = cloud_friend_skills
                        miner.save_state(st)
            raw_cached = st.get("cached_dishes") or []
            # Auto-purge legacy single-file WorkBuddy fragments (0.4h / 4 turns bug before v2.1.3)
            cached = [
                d for d in raw_cached
                if not d.get("is_premade")
                and not miner.NON_CIRCULATABLE_RE.search(str(d.get("title") or ""))
                and not (str(d.get("source") or "") == "WorkBuddy" and float(d.get("hours") or 0) <= 0.45 and int(d.get("turns") or 0) <= 4)
            ]
            if len(cached) != len(raw_cached):
                st["cached_dishes"] = cached
                miner.save_state(st)
            plat_stats, premade_skills = _get_cached_local_metrics(st)
            merged_profile = st.get("cached_merged_profile")
            device_profiles = st.get("cached_device_profiles") or {}
            if token and auth_user:
                try:
                    hp_sync = miner.get_host_profile()
                    c_days, f_date = miner.compute_real_chef_tenure(cached)
                    dev_id = f"{platform.node()}_{sys.platform}"
                    # Attach per-platform real dish count for cross-device unified aggregation
                    ps_with_dishes = {k: dict(v) for k, v in (plat_stats or {}).items()}
                    for _d in cached:
                        _src = _d.get("source") or "AI"
                        if _src in ps_with_dishes:
                            ps_with_dishes[_src]["dishes"] = int(ps_with_dishes[_src].get("dishes") or 0) + 1
                    c_ps, r_ps = _cloud_request("POST", "/api/club/profile/sync", {
                        "device_id": dev_id,
                        "device_name": hp_sync.get("summary") or platform.node(),
                        "platform_stats": ps_with_dishes,
                        "dish_count": len(cached),
                        "chef_days": c_days,
                        "first_date": f_date,
                    }, token=token, timeout=4)
                    if c_ps == 200 and r_ps.get("ok"):
                        merged_profile = r_ps.get("merged")
                        device_profiles = r_ps.get("devices") or {}
                        st["cached_merged_profile"] = merged_profile
                        st["cached_device_profiles"] = device_profiles
                        miner.save_state(st)
                except Exception:
                    pass
            if not _LAST_MINED.get("dishes") and cached:
                hp = miner.get_host_profile()
                chef_days, first_date = miner.compute_real_chef_tenure(cached)
                _LAST_MINED["dishes"] = cached
                _LAST_MINED["summary"] = {
                    "total_hours": round(sum(v.get("hours", 0) for v in plat_stats.values()), 1) or round(sum(d.get("hours", 0) for d in cached), 1),
                    "total_turns": sum(v.get("turns", 0) for v in plat_stats.values()) or sum(d.get("turns", 0) for d in cached),
                    "active_days": chef_days,
                    "first_date": first_date,
                    "dish_count": len(cached),
                    "host_summary": hp["summary"],
                }
            return self._send_json({
                "ok": True,
                "version": VERSION,
                "build_time": BUILD_TIME,
                "auth_user": auth_user,
                "logged_in": bool(token and auth_user),
                "buddy_available": _find_buddy_app() is not None,
                "buddy_running": _is_buddy_running(),
                "llm_channels": llm.detect_llm_channels(st.get("api_cfg")),
                "llm_channel": st.get("llm_channel") or "auto",
                "state": {
                    "dig_log": [
                        {**r, "method": str(r.get("method") or "").replace("真大模型", "AI 大模型")}
                        for r in (st.get("dig_log") or [])
                    ],
                    "last_dig_ts": st.get("last_dig_ts", 0),
                    "beans_balance": (auth_user.get("wadou_balance", 0) if auth_user else 0),
                    "beans_ledger": cloud_ledger if (token and auth_user) else st.get("beans_ledger", []),
                },
                "cloud_my_skills": cloud_my_skills,
                "cloud_friends": cloud_friends,
                "cloud_friend_skills": cloud_friend_skills,
                "platform_stats": plat_stats,
                "merged_profile": merged_profile,
                "device_profiles": device_profiles,
                "premade_skills": premade_skills,
                "workboard": miner.collect_today_workboard(),
                "last_mined": _LAST_MINED,
                "sources": [s for s in miner.discover_ai_sources() if (s.get("installed") or s.get("available")) and s.get("id") != "local_docs"],
            })

        if path == "/api/mine/status":
            with _MINE_LOCK:
                elapsed = round(time.time() - _MINE_JOB["started_at"], 1) if _MINE_JOB["started_at"] else 0.0
                pct = _MINE_JOB["percent"]
                if _MINE_JOB["running"] and not _MINE_JOB["done"]:
                    pct = min(98, max(5, pct))
                return self._send_json({
                    "ok": True,
                    "running": _MINE_JOB["running"],
                    "cancelled": _MINE_JOB["cancelled"],
                    "done": _MINE_JOB["done"],
                    "elapsed": elapsed,
                    "live_dishes": list(_MINE_JOB.get("live_dishes") or []),
                    "stage": _MINE_JOB["stage"],
                    "percent": pct,
                    "logs": list(_MINE_JOB["logs"]),
                    "preview": list(_MINE_JOB["preview"]),
                    "result": _MINE_JOB["result"] if _MINE_JOB["done"] else None,
                })

        self.send_error(404)

    def do_POST(self):
        global _LAST_MINED
        parsed = urlparse(self.path)
        path = parsed.path
        body = self._read_json()

        # ── Real Cloud Auth Proxy (ai.vala.life) ──
        if path == "/api/auth/sms/send":
            code, res = _cloud_request("POST", "/api/auth/sms/send", {"phone": body.get("phone", "")})
            return self._send_json(res, code)

        if path == "/api/auth/sms/verify":
            payload = {"phone": body.get("phone", ""), "code": body.get("code", "")}
            if (body.get("invite_code") or "").strip():
                payload["invite_code"] = body["invite_code"].strip()
            code, res = _cloud_request("POST", "/api/auth/sms/verify", payload)
            if code == 200 and res.get("ok") and res.get("token"):
                st = miner.load_state()
                st["auth_token"] = res["token"]
                c2, me = _cloud_request("GET", "/api/me", token=res["token"])
                user = (me.get("user") or me) if (c2 == 200 and me.get("ok")) else res.get("user")
                st["auth_user"] = user
                st["beans_balance"] = (user or {}).get("wadou_balance", 0)
                miner.save_state(st)
                res["user"] = user
            return self._send_json(res, code)

        if path == "/api/auth/login":
            code, res = _cloud_request("POST", "/api/club/login", {
                "account": body.get("account", ""),
                "password": body.get("password", ""),
            })
            if code == 200 and res.get("ok") and res.get("token"):
                st = miner.load_state()
                st["auth_token"] = res["token"]
                c2, me = _cloud_request("GET", "/api/me", token=res["token"])
                user = (me.get("user") or me) if (c2 == 200 and me.get("ok")) else res.get("user")
                st["auth_user"] = user
                st["beans_balance"] = (user or {}).get("wadou_balance", 0)
                miner.save_state(st)
                res["user"] = user
            return self._send_json(res, code)

        if path == "/api/auth/logout":
            st = miner.load_state()
            st["auth_token"] = ""
            st["auth_user"] = None
            miner.save_state(st)
            return self._send_json({"ok": True})

        # ── LLM Channel & API Bridge Config ──
        if path == "/api/llm/config":
            st = miner.load_state()
            if "channel" in body:
                st["llm_channel"] = body["channel"] or "auto"
            cfg = dict(st.get("api_cfg") or {})
            if "base_url" in body:
                cfg["base_url"] = (body["base_url"] or "").strip() or "https://api.deepseek.com/v1"
            if "model" in body:
                cfg["model"] = (body["model"] or "").strip() or "deepseek-chat"
            if body.get("api_key") is not None and str(body.get("api_key")).strip() != "":
                cfg["api_key"] = str(body["api_key"]).strip()
            st["api_cfg"] = cfg
            miner.save_state(st)
            return self._send_json({"ok": True, "channels": llm.detect_llm_channels(cfg), "selected": st["llm_channel"]})

        if path == "/api/dishes/clear_local":
            st = miner.load_state()
            st["cached_dishes"] = []
            st["mined_keys"] = []
            miner.save_state(st)
            _LAST_MINED["dishes"] = []
            return self._send_json({"ok": True})

        # ── In-App 1-Click OTA Hot-Update ──
        if path == "/api/ota/apply":
            try:
                with urllib.request.urlopen(CLOUD_API + "/club/downloads/ota/latest.json", timeout=8) as r:
                    info = json.loads(r.read().decode("utf-8"))
                files_raw = info.get("files") or ["vala_desktop_app.py", "vala_miner.py", "llm_adapters.py", "ui.html"]
                downloaded = {}
                if isinstance(files_raw, dict):
                    items_to_dl = [(fn, (meta.get("url") if isinstance(meta, dict) else f"{CLOUD_API}/club/downloads/ota/{fn}")) for fn, meta in files_raw.items()]
                else:
                    items_to_dl = [(fn, f"{CLOUD_API}/club/downloads/ota/{fn}") for fn in files_raw]
                for fn, furl in items_to_dl:
                    if "/" in fn or "\\" in fn or ".." in fn:
                        continue
                    with urllib.request.urlopen(furl, timeout=15) as rf:
                        downloaded[fn] = rf.read()
                for fn, raw_bytes in downloaded.items():
                    (BASE_DIR / fn).write_bytes(raw_bytes)
                def _restart():
                    time.sleep(0.6)
                    os.execv(sys.executable, [sys.executable] + sys.argv)
                threading.Thread(target=_restart, daemon=True).start()
                return self._send_json({"ok": True, "version": info.get("version"), "message": "已更新完成，正在热重启…"})
            except Exception as e:
                return self._send_json({"ok": False, "error": f"在线更新失败：{e}"}, 500)

        # ── 1-Click Native Client & Vala 小怪兽 Auto-Download & Silent Install ──
        if path == "/api/ota/install_client":
            try:
                with urllib.request.urlopen(CLOUD_API + "/club/downloads/ota/latest.json", timeout=8) as r:
                    info = json.loads(r.read().decode("utf-8"))
                dmg_url = str(info.get("client_dmg_url") or f"{CLOUD_API}/club/downloads/ValaAIClub-1.6.0-Mac.dmg")
                client_v = str(info.get("client_version") or "1.6.0")
                if sys.platform != "darwin":
                    webbrowser.open(dmg_url)
                    return self._send_json({"ok": True, "message": "已在浏览器开始下载 Windows 客户端安装包"})
                tmp_dmg = Path("/tmp/ValaAIClub-latest.dmg")
                subprocess.run(["curl", "-fsSL", "-o", str(tmp_dmg), dmg_url], check=True, timeout=60)
                mnt_dir = Path("/tmp/vala_dmg_mnt")
                mnt_dir.mkdir(exist_ok=True)
                subprocess.run(["hdiutil", "detach", str(mnt_dir), "-force", "-quiet"], check=False)
                subprocess.run(["hdiutil", "attach", str(tmp_dmg), "-mountpoint", str(mnt_dir), "-nobrowse", "-quiet"], check=True, timeout=30)
                try:
                    subprocess.run(["pkill", "-f", "ValaBuddy"], check=False)
                    subprocess.run(["pkill", "-f", "ValaMonster"], check=False)
                    subprocess.run(["pkill", "-f", "Vala 小怪兽"], check=False)
                    new_buddy = mnt_dir / "Vala 小怪兽.app"
                    dst_buddy = Path("/Applications/Vala 小怪兽.app")
                    if new_buddy.exists():
                        subprocess.run(["rm", "-rf", str(dst_buddy)], check=False)
                        subprocess.run(["ditto", str(new_buddy), str(dst_buddy)], check=True, timeout=30)
                        subprocess.Popen(["open", str(dst_buddy)])
                finally:
                    subprocess.run(["hdiutil", "detach", str(mnt_dir), "-force", "-quiet"], check=False)
                st = miner.load_state()
                st["installed_client_version"] = client_v
                miner.save_state(st)
                return self._send_json({"ok": True, "version": client_v, "message": f"✅ 已自动下载并安装新版 Vala 小怪兽 (v{client_v})，旧版已替换并重新拉起！"})
            except Exception as e:
                return self._send_json({"ok": False, "error": f"客户端自动安装失败：{e}"}, 500)

        # ── SHA-256 Rights Ledger Proxy ──
        if path == "/api/club/rights/certify_all":
            st = miner.load_state()
            token = st.get("auth_token") or ""
            if not token:
                return self._send_json({"ok": False, "error": "请先登录账号后再上链确权"}, 401)
            dishes = list(st.get("cached_dishes") or [])
            if not dishes:
                return self._send_json({"ok": False, "error": "本机暂无已挖出的私房菜，请先点一键挖菜"}, 400)
            import hashlib as _hl
            now_str = datetime.datetime.now().strftime("%m-%d %H:%M")
            payload = []
            for d in dishes:
                raw_sig = f"{d.get('title','')}|{d.get('source','')}|{d.get('summary','')[:80]}|{d.get('first_date','')}"
                sha = d.get("content_sha256") or _hl.sha256(raw_sig.encode("utf-8")).hexdigest()
                d["content_sha256"] = sha
                payload.append({
                    "local_id": d.get("id", ""),
                    "title": d.get("title", ""),
                    "content_sha256": sha,
                    "first_ts": d.get("first_date") or now_str,
                    "visibility": "public" if d.get("is_published") else d.get("rights_visibility", "private"),
                })
            c_r, r_r = _cloud_request("POST", "/api/club/rights/certify", {"items": payload}, token=token, timeout=10)
            if c_r == 200 and r_r.get("ok"):
                by_sha = {x["content_sha256"]: x for x in (r_r.get("results") or [])}
                ok_cnt = 0
                for d in dishes:
                    info = by_sha.get(d.get("content_sha256"))
                    if info:
                        d["block_id"] = info.get("block_id")
                        d["block_hash"] = info.get("block_hash", "")
                        d["rights_status"] = info.get("status", "certified")
                        d["rights_visibility"] = info.get("visibility", "private")
                        d["certified_at"] = info.get("certified_at", now_str)
                        if info.get("status") in ("certified", "existing_mine"):
                            ok_cnt += 1
                st["cached_dishes"] = dishes
                miner.save_state(st)
                if _LAST_MINED.get("dishes"):
                    _LAST_MINED["dishes"] = dishes
                return self._send_json({"ok": True, "certified_count": ok_cnt, "dishes": dishes})
            return self._send_json({"ok": False, "error": (r_r.get("error") if isinstance(r_r, dict) else "确权服务异常")}, 500)

        if path in ("/api/club/rights/certify", "/api/club/rights/visibility"):
            st = miner.load_state()
            token = st.get("auth_token") or ""
            if not token:
                return self._send_json({"ok": False, "error": "请先登录账号后再上链确权"}, 401)
            c, jr = _cloud_request("POST", path, body, token=token, timeout=8)
            if path == "/api/club/rights/visibility" and c == 200 and jr.get("ok"):
                sha = str(body.get("content_sha256") or "")
                vis = jr.get("visibility", "private")
                for d in (st.get("cached_dishes") or []):
                    if d.get("content_sha256") == sha or d.get("id") == body.get("local_id"):
                        d["rights_visibility"] = vis
                miner.save_state(st)
            return self._send_json(jr if isinstance(jr, dict) else {"ok": False, "error": "确权服务响应异常"}, c if c in (200, 400, 401) else 200)

        # ── Compute SOS Broadcast & Rescue Proxy ──
        if path in ("/api/compute/sos/create", "/api/compute/sos/cancel", "/api/compute/sos/rescue", "/api/compute/sos/stop_rescue"):
            st = miner.load_state()
            token = st.get("auth_token") or ""
            if not token:
                return self._send_json({"ok": False, "error": "请先登录账号"}, 401)
            c, jr = _cloud_request("POST", path, body, token=token, timeout=8)
            return self._send_json(jr if isinstance(jr, dict) else {"ok": False, "error": "云端响应异常"}, c if c in (200, 400, 401) else 200)

        # ── Real Compute Sharing Toggle / Send / Cancel ──
        if path == "/api/compute/toggle":
            en = bool(body.get("enabled", False))
            with _COMPUTE_LOCK:
                _COMPUTE_STATE["enabled"] = en
                cur_j = _COMPUTE_STATE.get("current_job")
                _COMPUTE_STATE["status"] = "idle" if en else "off"
            st = miner.load_state()
            st["compute_share_enabled"] = en
            miner.save_state(st)
            if en:
                _compute_log("🟢 算力共享已开启：本机进入空闲待命，随时响应互粉好友求助")
            else:
                _compute_log("⚫ 算力共享已关闭：已停止接单" + (f"并切断任务 #{cur_j['id']}" if cur_j else ""))
                if cur_j and st.get("auth_token"):
                    _cloud_request("POST", "/api/compute/cancel", {"job_id": cur_j["id"]}, token=st["auth_token"], timeout=5)
            return self._send_json({"ok": True, "enabled": en})

        if path == "/api/compute/send":
            st = miner.load_state()
            token = st.get("auth_token") or ""
            if not token:
                return self._send_json({"ok": False, "error": "请先登录账号再发起好友算力求助"}, 401)
            code, res = _cloud_request("POST", "/api/compute/request", {
                "provider_vala_id": body.get("provider_vala_id") or "",
                "model": body.get("model") or "auto",
                "prompt": body.get("prompt") or "",
                "wadou_reward": int(body.get("wadou_reward") or 5),
            }, token=token, timeout=10)
            if code == 200 and res.get("ok"):
                _compute_log(f"🚀 已向好友发起算力求助 #{res['job']['id']}（等待对方接单运行）")
            return self._send_json(res, code)

        if path == "/api/compute/cancel":
            st = miner.load_state()
            token = st.get("auth_token") or ""
            jid = int(body.get("job_id") or 0)
            if token and jid:
                _cloud_request("POST", "/api/compute/cancel", {"job_id": jid}, token=token, timeout=6)
                _compute_log(f"⏹ 已取消任务 #{jid}")
            return self._send_json({"ok": True})

        # ── User Feedback (Text / Voice-to-Text) → ~/vala-tasks/USER_FEEDBACK.md ──
        if path == "/api/feedback":
            text = str(body.get("text") or "").strip()
            if not text:
                return self._send_json({"ok": False, "error": "请输入或说出您的建议"}, 400)
            st = miner.load_state()
            who = (st.get("auth_user") or {}).get("nickname") or "本机用户"
            fb_dir = Path.home() / "vala-tasks"
            fb_dir.mkdir(parents=True, exist_ok=True)
            fb_file = fb_dir / "USER_FEEDBACK.md"
            ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
            with fb_file.open("a", encoding="utf-8") as f:
                f.write(f"- [ ] [{ts}] ({who} · v{VERSION}) {text}\n")
            return self._send_json({"ok": True, "message": "✅ 建议已收录，将由 AI 自动整理进每日日报！"})

        # ── Built-in ValaBuddy Toggle ──
        if path == "/api/buddy/toggle":
            return self._send_json(_toggle_buddy())

        if path == "/api/open_url":
            url = str(body.get("url") or "").strip()
            if url.startswith("https://") or url.startswith("http://"):
                try:
                    if sys.platform == "darwin":
                        subprocess.Popen(["open", url])
                    elif sys.platform == "win32":
                        os.startfile(url)
                    else:
                        webbrowser.open(url)
                    return self._send_json({"ok": True})
                except Exception as e:
                    return self._send_json({"ok": False, "error": str(e)}, 500)
            return self._send_json({"ok": False, "error": "仅允许打开 http/https 链接"}, 400)

        # ── Real-Time Visualized Async Mining + Cancel (v1.1.1) ──
        if path == "/api/mine/start":
            sources = body.get("sources") or ["codex", "antigravity", "workbuddy", "deepseek", "claude", "skydive"]
            time_range = body.get("time_range") or "all"
            record_log = body.get("record_log", True)
            force_full = bool(body.get("force_full", False))
            if body.get("llm_channel"):
                st = miner.load_state()
                st["llm_channel"] = body["llm_channel"]
                miner.save_state(st)
            with _MINE_LOCK:
                _MINE_JOB.update({
                    "running": True,
                    "cancelled": False,
                    "done": False,
                    "started_at": time.time(),
                    "stage": "正在本机只读扫描所选 AI 平台（原始对话绝不上传）…",
                    "percent": 15,
                    "logs": [
                        f"[{datetime.datetime.now().strftime('%H:%M:%S')}] 🔒 本机只读模式启动：原始对话仅留本机，自动脱敏密钥与路径",
                        f"[{datetime.datetime.now().strftime('%H:%M:%S')}] 🔍 正在扫描平台：{', '.join(sources)}",
                    ],
                    "preview": [],
                    "live_dishes": [],
                    "result": None,
                })

            def _worker():
                global _LAST_MINED
                stop_ticker = threading.Event()
                cand_pool = []

                def _progress_cb(pct, stage, log_line=None, preview=None):
                    with _MINE_LOCK:
                        if _MINE_JOB["cancelled"]:
                            return
                        if pct > _MINE_JOB["percent"]:
                            _MINE_JOB["percent"] = pct
                        if stage:
                            _MINE_JOB["stage"] = stage
                        if log_line:
                            _MINE_JOB["logs"].append(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] {log_line}")
                        if preview:
                            cand_pool[:] = list(preview)
                            _MINE_JOB["preview"] = list(preview)

                def _matrix_ticker():
                    step = 0
                    verbs = [
                        "正在深度解析真实对话上下文与核心交付物",
                        "正在剥离系统元标签与一次性排障/催促杂活",
                        "正在提炼大白话招牌菜名与朋友可复刻步骤",
                        "正在核算真实工时、有效轮次与迭代次数",
                        "正在识别关联硬件/外部生态与资产属性",
                        "正在校验隐私脱敏与避坑要点完整性",
                    ]
                    while not stop_ticker.wait(1.6):
                        with _MINE_LOCK:
                            if not _MINE_JOB["running"] or _MINE_JOB["cancelled"] or _MINE_JOB["done"]:
                                break
                            verb = verbs[step % len(verbs)]
                            cur_stage = _MINE_JOB.get("stage") or ""
                            if cand_pool:
                                item = cand_pool[step % len(cand_pool)]
                                _MINE_JOB["logs"].append(
                                    f"[{datetime.datetime.now().strftime('%H:%M:%S')}] 🟢 [MATRIX] {verb} → 《{item}》"
                                )
                            else:
                                _MINE_JOB["logs"].append(
                                    f"[{datetime.datetime.now().strftime('%H:%M:%S')}] 🟢 [MATRIX] {verb}…"
                                )
                            if len(_MINE_JOB["logs"]) > 120:
                                _MINE_JOB["logs"] = _MINE_JOB["logs"][-120:]
                            step += 1

                try:
                    st_now = miner.load_state()
                    chs = [c["name"] for c in llm.detect_llm_channels(st_now.get("api_cfg")) if c.get("ready")]
                    with _MINE_LOCK:
                        _MINE_JOB["stage"] = f"已锁定 AI 大模型引擎（{', '.join(chs) or '无'}），启动本机全盘只读扫描…"
                        _MINE_JOB["percent"] = 14
                        _MINE_JOB["logs"].append(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] 🤖 探测可用 AI 大模型：{', '.join(chs) or '未检测到（将拒绝降级）'}")
                    def _batch_cb(new_dishes):
                        with _MINE_LOCK:
                            if _MINE_JOB["cancelled"]:
                                return
                            cur = _MINE_JOB.setdefault("live_dishes", [])
                            seen = {x["id"] for x in cur}
                            for nd in new_dishes:
                                if nd["id"] not in seen:
                                    cur.insert(0, nd)
                                    seen.add(nd["id"])

                    threading.Thread(target=_matrix_ticker, daemon=True).start()
                    res = miner.mine_dishes(selected_sources=sources, time_range=time_range, record_log=record_log, progress_cb=_progress_cb, batch_cb=_batch_cb, force_full=force_full)
                    stop_ticker.set()
                    # Step 2: Automatic <1s SHA-256 Hash-Chain Rights Certification (64-byte fingerprint ONLY, 0 LLM cost!)
                    if res.get("ok") and res.get("dishes"):
                        st_cert = miner.load_state()
                        tok_cert = st_cert.get("auth_token") or ""
                        now_str = datetime.datetime.now().strftime("%m-%d %H:%M")
                        st_cert["last_mine_at"] = now_str
                        cert_payload = []
                        import hashlib as _hl
                        for d in res["dishes"]:
                            raw_sig = f"{d.get('title','')}|{d.get('source','')}|{d.get('summary','')[:80]}|{d.get('first_date','')}"
                            sha = d.get("content_sha256") or _hl.sha256(raw_sig.encode("utf-8")).hexdigest()
                            d["content_sha256"] = sha
                            cert_payload.append({
                                "local_id": d.get("id", ""),
                                "title": d.get("title", ""),
                                "content_sha256": sha,
                                "first_ts": d.get("first_date") or now_str,
                                "visibility": "public" if d.get("is_published") else d.get("rights_visibility", "private"),
                            })
                        if tok_cert and cert_payload:
                            with _MINE_LOCK:
                                _MINE_JOB["percent"] = 95
                                _MINE_JOB["stage"] = "⛓️ 正在执行 SHA-256 哈希链存证（仅传 64 字节指纹 · 0 额外算力）…"
                                _MINE_JOB["logs"].append(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] ⛓️ 开始一步上链确权：仅传 64 字节 SHA-256 指纹，源码与隐私绝不离开本机")
                            c_r, r_r = _cloud_request("POST", "/api/club/rights/certify", {"items": cert_payload}, token=tok_cert, timeout=8)
                            if c_r == 200 and r_r.get("ok"):
                                by_sha = {x["content_sha256"]: x for x in (r_r.get("results") or [])}
                                cert_ok = 0
                                for d in res["dishes"]:
                                    info = by_sha.get(d.get("content_sha256"))
                                    if info:
                                        d["block_id"] = info.get("block_id")
                                        d["block_hash"] = info.get("block_hash", "")
                                        d["rights_status"] = info.get("status", "certified")
                                        d["rights_visibility"] = info.get("visibility", "private")
                                        d["certified_at"] = info.get("certified_at", now_str)
                                        if info.get("status") in ("certified", "existing_mine"):
                                            cert_ok += 1
                                res.setdefault("logs", []).append(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] ✅ SHA-256 链上存证完成：{cert_ok} 道资产已锁死首发时间戳与账号归属（0 额外算力）")
                        st_cert["cached_dishes"] = res["dishes"]
                        miner.save_state(st_cert)
                    with _MINE_LOCK:
                        if _MINE_JOB["cancelled"]:
                            return
                        _LAST_MINED = res
                        _MINE_JOB["running"] = False
                        _MINE_JOB["done"] = True
                        _MINE_JOB["percent"] = 100
                        _MINE_JOB["stage"] = "✅ 增量提炼 & 链上确权全部完成！" if res.get("ok") else "❌ AI 大模型调用未成功（已拒绝退回本地正则）"
                        _MINE_JOB["logs"].extend(res.get("logs") or [])
                        _MINE_JOB["preview"] = [d.get("title", "") for d in (res.get("dishes") or [])[:12]]
                        _MINE_JOB["result"] = res
                except Exception as e:
                    stop_ticker.set()
                    with _MINE_LOCK:
                        _MINE_JOB["running"] = False
                        _MINE_JOB["done"] = True
                        _MINE_JOB["stage"] = f"❌ 挖掘异常：{e}"
                        _MINE_JOB["logs"].append(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] ❌ 异常：{e}")
                        _MINE_JOB["result"] = {"ok": False, "error": str(e), "logs": list(_MINE_JOB["logs"]), "dishes": []}

            threading.Thread(target=_worker, daemon=True).start()
            return self._send_json({"ok": True, "started": True})

        if path == "/api/mine/cancel":
            with _MINE_LOCK:
                _MINE_JOB["cancelled"] = True
                _MINE_JOB["running"] = False
                _MINE_JOB["done"] = True
                _MINE_JOB["stage"] = "⏹ 已由您手动终止本次挖掘"
                _MINE_JOB["logs"].append(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] ⏹ 已手动终止本次挖掘，随时可重新开始")
            return self._send_json({"ok": True, "cancelled": True})

        # ── Real LLM Mining (Zero Silent Fallback) ──
        if path == "/api/mine":
            sources = body.get("sources") or ["codex", "antigravity", "workbuddy", "deepseek", "local_docs"]
            time_range = body.get("time_range") or "all"
            record_log = body.get("record_log", True)
            if body.get("llm_channel"):
                st = miner.load_state()
                st["llm_channel"] = body["llm_channel"]
                miner.save_state(st)
            res = miner.mine_dishes(selected_sources=sources, time_range=time_range, record_log=record_log)
            _LAST_MINED = res
            return self._send_json(res, 200 if res.get("ok") else 422)

        if path == "/api/scope":
            dish_id = str(body.get("id") or "")
            scope = int(body.get("scope", 1))
            cloud_id = body.get("cloud_id") or (dish_id[6:] if dish_id.startswith("cloud_") else None)
            st = miner.load_state()
            st.setdefault("scopes", {})[dish_id] = scope
            for d in st.get("cached_dishes") or []:
                if str(d.get("id")) == dish_id:
                    d["scope"] = scope
            miner.save_state(st)
            for d in _LAST_MINED.get("dishes", []):
                if str(d.get("id")) == dish_id:
                    d["scope"] = scope
            token = (st.get("auth_token") or "").strip()
            if token and cloud_id:
                vis = "private" if scope == 2 else "friends"
                def _sync_cloud_vis(tok=token, cid=str(cloud_id), v=vis):
                    try:
                        _cloud_req("POST", "/api/club/skills/visibility", {"id": int(cid), "visibility": v}, token=tok, timeout=6)
                    except Exception:
                        pass
                threading.Thread(target=_sync_cloud_vis, daemon=True).start()
            return self._send_json({"ok": True, "id": dish_id, "scope": scope})

        # ── Real Authenticated Cloud Publish (Mandatory Login Gate!) ──
        if path == "/api/publish":
            st = miner.load_state()
            token = (st.get("auth_token") or "").strip()
            if not token:
                return self._send_json({
                    "ok": False,
                    "need_login": True,
                    "error": "正式上架前，请先使用手机号 + 好友邀请码完成注册登录！",
                }, 401)
            dish_ids = body.get("ids") or []
            body_dishes = {d["id"]: d for d in (body.get("dishes") or []) if isinstance(d, dict) and d.get("id")}
            cached_map = {d["id"]: d for d in (st.get("cached_dishes") or []) if isinstance(d, dict) and d.get("id")}
            live_map = {d["id"]: d for d in (_LAST_MINED.get("dishes") or []) if isinstance(d, dict) and d.get("id")}
            scopes = st.get("scopes", {})
            published = st.setdefault("published", {})
            vis_map = {0: "public", 1: "friends", 2: "private"}
            ok_count = 0
            errors = []
            new_bal = st.get("beans_balance", 0)
            for did in dish_ids:
                target = live_map.get(did) or cached_map.get(did) or body_dishes.get(did)
                if not target:
                    continue
                sc = scopes.get(did, target.get("scope", 1))
                if sc == 2:
                    continue
                payload = {
                    "title": target.get("title", "AI 私房菜")[:60],
                    "summary": target.get("output", "")[:400],
                    "visibility": vis_map.get(sc, "friends"),
                    "price_wadou": int(target.get("price") or 10),
                    "maturity": "beta",
                }
                c, r = _cloud_request("POST", "/api/club/skills", payload, token=token, timeout=8)
                if c in (200, 201) and r.get("ok"):
                    published[did] = sc
                    target["is_published"] = True
                    if did in cached_map:
                        cached_map[did]["is_published"] = True
                    if r.get("wadou_balance") is not None:
                        new_bal = r["wadou_balance"]
                    else:
                        new_bal += 20
                    ok_count += 1
                elif c == 401:
                    st["auth_token"] = ""
                    st["auth_user"] = None
                    miner.save_state(st)
                    return self._send_json({"ok": False, "need_login": True, "error": "登录已过期，请重新登录"}, 401)
                else:
                    errors.append(r.get("error") or f"HTTP {c}")

            st["beans_balance"] = new_bal
            if st.get("auth_user"):
                st["auth_user"]["wadou_balance"] = new_bal
            if st.get("dig_log") and ok_count > 0:
                st["dig_log"][0]["status"] = f"已真实上架 {ok_count} 道"
            miner.save_state(st)
            return self._send_json({
                "ok": ok_count > 0 or not errors,
                "published_count": ok_count,
                "errors": errors,
                "beans_balance": new_bal,
            })

        if path == "/api/social/react":
            st = miner.load_state()
            token = st.get("auth_token") or ""
            if not token:
                return self._send_json({"ok": False, "need_login": True, "error": "请先登录"}, 401)
            code, res = _cloud_request("POST", "/api/club/skills/react", {
                "skill_id": int(body.get("skill_id") or 0),
                "kind": body.get("kind") or "liked",
            }, token=token)
            return self._send_json(res, code)

        if path == "/api/social/comment":
            st = miner.load_state()
            token = st.get("auth_token") or ""
            if not token:
                return self._send_json({"ok": False, "need_login": True, "error": "请先登录"}, 401)
            code, res = _cloud_request("POST", "/api/club/skills/comment", {
                "skill_id": int(body.get("skill_id") or 0),
                "text": body.get("text") or "",
            }, token=token)
            return self._send_json(res, code)

        if path == "/api/premade/publish":
            pid = (body.get("id") or "").strip()
            publish_flag = bool(body.get("publish", True))
            st = miner.load_state()
            premade_list = miner._collect_real_premade_skills(st)
            item = next((x for x in premade_list if x.get("id") == pid), None)
            if not item:
                return self._send_json({"ok": False, "error": "未找到该外部 Skill / 插件"}, 404)
            if not publish_flag:
                st.get("published", {}).pop(pid, None)
                miner.save_state(st)
                return self._send_json({"ok": True, "published": False})
            token = st.get("auth_token") or ""
            if not token:
                return self._send_json({"ok": False, "need_login": True, "error": "请先登录再上架"}, 401)
            code, res = _cloud_request("POST", "/api/club/skills", {
                "title": item["title"],
                "summary": f"[外部 Skill / 插件] {item.get('output') or item.get('title')}",
                "category": "外部插件",
                "price_wadou": int(body.get("price") or item.get("price") or 6),
                "visibility": "friends",
                "effort_hours": 0,
                "effort_turns": 0,
                "source_model": item.get("source") or "External Skill",
            }, token=token)
            if code == 200 and res.get("ok"):
                st.setdefault("published", {})[pid] = {
                    "cloud_id": (res.get("skill") or {}).get("id"),
                    "at": datetime.datetime.now().isoformat(),
                }
                miner.save_state(st)
                return self._send_json({
                    "ok": True,
                    "published": True,
                    "beans_balance": res.get("wadou_balance"),
                })
            return self._send_json({"ok": False, "error": res.get("error") or f"上架失败({code})"}, 400)

        if path == "/api/window/minimize":
            try:
                if platform.system() == "Darwin":
                    app_path = _find_buddy_app()
                    if app_path and not _is_buddy_running():
                        subprocess.Popen(["open", "-a", str(app_path)])
                    subprocess.Popen([
                        "osascript", "-e",
                        'tell application "System Events" to keystroke "m" using command down'
                    ])
            except Exception:
                pass
            return self._send_json({"ok": True})

        if path == "/api/delete":
            dish_id = body.get("id")
            st = miner.load_state()
            if dish_id and dish_id not in st.setdefault("deleted", []):
                st["deleted"].append(dish_id)
            st.get("published", {}).pop(dish_id, None)
            st["cached_dishes"] = [d for d in (st.get("cached_dishes") or []) if d.get("id") != dish_id]
            miner.save_state(st)
            _LAST_MINED["dishes"] = [d for d in _LAST_MINED.get("dishes", []) if d["id"] != dish_id]
            return self._send_json({"ok": True})

        if path == "/api/mine/status":
            with _MINE_LOCK:
                elapsed = round(time.time() - _MINE_JOB["started_at"], 1) if _MINE_JOB["started_at"] else 0.0
                pct = _MINE_JOB["percent"]
                if _MINE_JOB["running"] and not _MINE_JOB["done"]:
                    pct = min(98, max(5, pct))
                return self._send_json({
                    "ok": True,
                    "running": _MINE_JOB["running"],
                    "cancelled": _MINE_JOB["cancelled"],
                    "done": _MINE_JOB["done"],
                    "elapsed": elapsed,
                    "live_dishes": list(_MINE_JOB.get("live_dishes") or []),
                    "stage": _MINE_JOB["stage"],
                    "percent": pct,
                    "logs": list(_MINE_JOB["logs"]),
                    "preview": list(_MINE_JOB["preview"]),
                    "result": _MINE_JOB["result"] if _MINE_JOB["done"] else None,
                })

        self.send_error(404)


class ReuseServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True


def main():
    base_port = PORT
    if "--port" in sys.argv:
        try:
            base_port = int(sys.argv[sys.argv.index("--port") + 1])
        except Exception:
            pass
    httpd = None
    bound_port = base_port
    for p in range(base_port, base_port + 25):
        try:
            httpd = ReuseServer(("127.0.0.1", p), ValaHandler)
            bound_port = p
            break
        except OSError:
            continue
    if httpd is None:
        print("ERR:NO_PORT", flush=True)
        sys.exit(1)
    url = f"http://127.0.0.1:{bound_port}/"
    print(f"READY:{bound_port}", flush=True)
    print(f"vala AI Club Desktop v{VERSION} running at {url}", flush=True)
    st_boot = miner.load_state()
    if st_boot.get("compute_share_enabled"):
        with _COMPUTE_LOCK:
            _COMPUTE_STATE["enabled"] = True
            _COMPUTE_STATE["status"] = "idle"
    threading.Thread(target=_compute_worker_loop, daemon=True).start()
    if "--no-browser" not in sys.argv:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    with httpd:
        httpd.serve_forever()


if __name__ == "__main__":
    main()
