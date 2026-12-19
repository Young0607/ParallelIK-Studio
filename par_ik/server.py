# -*- coding: utf-8 -*-
"""server.py — 零第三方依赖的本地 HTTP 服务（Python 标准库 ThreadingHTTPServer）。

启动：python -m par_ik.cli serve --port 8760
页面：http://127.0.0.1:8760/
"""
from __future__ import annotations

import base64
import contextlib
import gzip
import json
import math
import mimetypes
import os
import re
import socket
import sys
import threading
import time
import traceback
import urllib.parse
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Optional

import numpy as np

from . import __version__
from .math3d import make_T, rpy_to_rot
from .session import (
    OUTPUT_DIR,
    ROOT_DIR,
    SAMPLE_CATALOG,
    SAMPLES_DIR,
    SESSIONS,
    SESSIONS_LOCK,
    UPLOAD_DIR,
    Session,
    safe_slug,
    sanitize,
)

WEB_DIR = os.path.join(ROOT_DIR, "web")
MAX_BODY_BYTES = 120 * 1024 * 1024


def _env_int(name: str, default: int, lo: int, hi: int) -> int:
    try:
        v = int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


def _env_float(name: str, default: float, lo: float, hi: float) -> float:
    try:
        v = float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default
    if not math.isfinite(v):
        return default
    return max(lo, min(hi, v))


# 多人/多会话部署可调参数（环境变量）：
#   PARIK_MAX_SESSIONS   内存中保留的最大会话数（默认 16，超出按最久未用淘汰）
#   PARIK_SESSION_TTL_S  会话空闲过期秒数（默认 21600 = 6 小时；0 关闭空闲过期）
#   PARIK_CORS_ORIGIN    浏览器跨域允许的 Origin（默认 *，公网部署可收紧为指定站点）
MAX_SESSIONS = _env_int("PARIK_MAX_SESSIONS", 16, 1, 4096)
SESSION_TTL_S = _env_float("PARIK_SESSION_TTL_S", 6.0 * 3600.0, 0.0, 365.0 * 86400.0)
CORS_ORIGIN = os.environ.get("PARIK_CORS_ORIGIN", "*").strip() or "*"

MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".usda": "text/plain; charset=utf-8",
    ".usd": "application/octet-stream",
    ".usdc": "application/octet-stream",
    ".stp": "application/octet-stream",
    ".step": "application/octet-stream",
    ".urdf": "application/xml; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
}


def _prune_sessions() -> None:
    """清退过期/超量会话：先按空闲 TTL，再按最久未用（LRU）淘汰；正在使用（刚刷新 last_used）的会话优先保留。"""
    now = time.time()
    if SESSION_TTL_S > 0:
        for sid, s in list(SESSIONS.items()):
            if now - getattr(s, "last_used", s.created_at) > SESSION_TTL_S:
                SESSIONS.pop(sid, None)
    if len(SESSIONS) <= MAX_SESSIONS:
        return
    ordered = sorted(SESSIONS.values(), key=lambda s: getattr(s, "last_used", s.created_at))
    for s in ordered[: len(SESSIONS) - MAX_SESSIONS]:
        SESSIONS.pop(s.id, None)


def _get_session(data: dict) -> Session:
    sid = data.get("session_id")
    if not sid:
        raise ValueError("缺少 session_id")
    s = SESSIONS.get(sid)
    if s is None:
        raise ValueError("会话不存在或已过期（本机计算服务可能刚重启），请重新导入模型")
    return s


@contextlib.contextmanager
def _session_scope(data: dict):
    """取会话并进入该会话的独立可重入锁，同时刷新 last_used（LRU/TTL 依据）。

    全局 SESSIONS_LOCK 只保护字典查找；耗时计算（IK/FK/动画规划/USD 导出/STEP 构建）
    全部在会话自己的锁内进行 —— 不同用户的会话互不阻塞，同一会话内仍严格串行。
    """
    with SESSIONS_LOCK:
        s = _get_session(data)
        s.last_used = time.time()
        lock = s.lock
    with lock:
        s.last_used = time.time()
        try:
            yield s
        finally:
            s.last_used = time.time()


def _parse_target(session: Session, data: dict) -> tuple[np.ndarray, str]:
    model = session.model
    if data.get("target_matrix") is not None:
        T = np.asarray(data["target_matrix"], dtype=float)
        if T.shape != (4, 4):
            raise ValueError("target_matrix 必须是 4×4 矩阵")
        return T, "直接给定 4×4 位姿矩阵"
    if data.get("target") is not None:
        tg = data["target"]
        xyz = [float(x) for x in tg.get("xyz_mm", [0, 0, 0])]
        rpy = [float(x) for x in tg.get("rpy_deg", [0, 0, 0])]
        if len(xyz) != 3 or len(rpy) != 3:
            raise ValueError("target.xyz_mm / rpy_deg 需要 3 个分量")
        R = rpy_to_rot(math.radians(rpy[0]), math.radians(rpy[1]), math.radians(rpy[2]))
        T = make_T(R, np.array(xyz, dtype=float) / 1000.0)
        return T, f"绝对目标：位置 [{xyz[0]:.3f}, {xyz[1]:.3f}, {xyz[2]:.3f}] mm；ZYX 姿态 [{rpy[0]:.3f}, {rpy[1]:.3f}, {rpy[2]:.3f}]°"
    if data.get("delta") is not None:
        d = data["delta"]
        dxyz = [float(x) for x in d.get("xyz_mm", [0, 0, 0])]
        drpy = [float(x) for x in d.get("rpy_deg", [0, 0, 0])]
        if len(dxyz) != 3 or len(drpy) != 3:
            raise ValueError("delta.xyz_mm / rpy_deg 需要 3 个分量")
        poses = model.forward(session.q)
        T_cur = poses[session.ee_id]
        R_delta = rpy_to_rot(math.radians(drpy[0]), math.radians(drpy[1]), math.radians(drpy[2]))
        T = np.eye(4)
        T[:3, :3] = R_delta @ T_cur[:3, :3]
        T[:3, 3] = T_cur[:3, 3] + np.array(dxyz, dtype=float) / 1000.0
        return T, f"相对当前：Δ位置 [{dxyz[0]:.3f}, {dxyz[1]:.3f}, {dxyz[2]:.3f}] mm；Δ姿态 [{drpy[0]:.3f}, {drpy[1]:.3f}, {drpy[2]:.3f}]°（基座轴）"
    raise ValueError("请提供 target（绝对位姿）或 delta（相对当前位姿）")


class Handler(BaseHTTPRequestHandler):
    server_version = "ParallelIKStudio/" + __version__
    protocol_version = "HTTP/1.1"

    # ---------------- helpers ----------------
    def log_message(self, fmt: str, *args) -> None:
        if getattr(self.server, "quiet", False):
            return
        sys.stdout.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), fmt % args))
        sys.stdout.flush()

    def _accepts_gzip(self) -> bool:
        return "gzip" in (self.headers.get("Accept-Encoding") or "").lower()

    def _send_bytes(self, status: int, body: bytes, content_type: str, extra_headers: Optional[dict] = None) -> None:
        # 公网隧道 / 远程访问时文本响应体积可压缩 3~5 倍：静态资源、JSON 与文本文件统一走 gzip
        headers = dict(extra_headers or {})
        enc = (content_type or "").lower()
        compressible = enc.startswith("text/") or "json" in enc or "javascript" in enc or "svg" in enc
        if status == 200 and len(body) >= 1024 and compressible and self._accepts_gzip() and "Content-Encoding" not in headers:
            body = gzip.compress(body, compresslevel=6)
            headers["Content-Encoding"] = "gzip"
            headers["Vary"] = "Accept-Encoding"
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", CORS_ORIGIN)
        # 诊断头：服务端处理耗时（毫秒，自收到请求起至写完响应前）。前端/性能面板可据此把
        # 「排队+网络」与「服务端计算」分开，便于定位卡顿到底出在哪一侧。
        t_req = getattr(self, "_req_t0", None)
        if t_req is not None:
            elapsed_ms = (time.perf_counter() - t_req) * 1000.0
            self.send_header("X-Parik-Elapsed-Ms", "%.1f" % elapsed_ms)
            self.send_header("Access-Control-Expose-Headers", "X-Parik-Elapsed-Ms")
            # 调试开关：设置环境变量 PARIK_TRACE=1 时，把每个请求的 方法 / 路径 / 状态码 / 服务端耗时 打到 stderr
            if os.environ.get("PARIK_TRACE"):
                try:
                    sys.stderr.write("[trace %s] %s %s -> %s  %.1f ms\n" % (
                        time.strftime("%H:%M:%S"), self.command, self.path, status, elapsed_ms))
                    sys.stderr.flush()
                except Exception:
                    pass
        if CORS_ORIGIN != "*" and "Vary" not in headers:
            self.send_header("Vary", "Origin")
        if headers:
            for k, v in headers.items():
                self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _send_json(self, status: int, obj: Any) -> None:
        body = json.dumps(sanitize(obj), ensure_ascii=False, allow_nan=False).encode("utf-8")
        self._send_bytes(status, body, "application/json; charset=utf-8")

    def _error(self, message: str, status: int = 400) -> None:
        self._send_json(status, {"ok": False, "error": str(message)})

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        if length > MAX_BODY_BYTES:
            raise ValueError(f"请求体过大（>{MAX_BODY_BYTES // (1024 * 1024)} MB）")
        raw = self.rfile.read(length)
        ctype = (self.headers.get("Content-Type") or "").lower()
        if "application/json" in ctype or raw.strip().startswith(b"{"):
            return json.loads(raw.decode("utf-8"))
        # 兜底：尝试把 form/其他当 json
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            raise ValueError("请求体不是合法 JSON")

    def _serve_file(self, base_dir: str, rel_path: str) -> None:
        rel = urllib.parse.unquote(rel_path)
        if rel.startswith("/"):
            rel = rel[1:]
        target = os.path.normpath(os.path.join(base_dir, rel))
        base_abs = os.path.normpath(os.path.abspath(base_dir))
        if not (target == base_abs or target.startswith(base_abs + os.sep)):
            self._error("非法路径", 403)
            return
        if not os.path.isfile(target):
            self._error("文件不存在", 404)
            return
        ext = os.path.splitext(target)[1].lower()
        ctype = MIME.get(ext) or mimetypes.guess_type(target)[0] or "application/octet-stream"
        try:
            with open(target, "rb") as f:
                data = f.read()
        except OSError as exc:
            self._error(f"读取文件失败: {exc}", 500)
            return
        if ext in (".md", ".usda", ".txt"):
            ctype = ctype.split(";")[0] + "; charset=utf-8"
        self._send_bytes(200, data, ctype)

    def do_OPTIONS(self) -> None:
        self._req_t0 = time.perf_counter()
        self._send_bytes(204, b"", "text/plain", {
            "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
            "Access-Control-Allow-Headers": "Content-Type",
            "Access-Control-Max-Age": "600",
        })

    def do_HEAD(self) -> None:
        self.do_GET()

    # ---------------- GET ----------------
    def do_GET(self) -> None:
        self._req_t0 = time.perf_counter()
        try:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)
            if path in ("/", "/index.html"):
                self._serve_file(WEB_DIR, "index.html")
            elif path.startswith("/static/"):
                self._serve_file(WEB_DIR, path[len("/static/"):])
            elif path.startswith("/files/"):
                name = path[len("/files/"):]
                # 防止路径穿越
                if "/" in name or "\\" in name or name.startswith("."):
                    self._error("非法文件名", 403)
                    return
                out_path = os.path.join(OUTPUT_DIR, name)
                if os.path.isfile(out_path):
                    self._serve_file(OUTPUT_DIR, name)
                else:
                    self._serve_file(SAMPLES_DIR, name)
            elif path == "/api/health":
                self._send_json(200, {"ok": True, "name": "ParallelIK Studio", "version": __version__, "sessions": len(SESSIONS)})
            elif path == "/api/samples":
                items = []
                for s in SAMPLE_CATALOG:
                    f = os.path.join(SAMPLES_DIR, s["file"])
                    items.append({**s, "available": os.path.isfile(f), "size": os.path.getsize(f) if os.path.isfile(f) else 0})
                self._send_json(200, {"ok": True, "samples": items})
            elif path == "/api/state":
                sid = (qs.get("session_id") or [""])[0]
                with _session_scope({"session_id": sid}) as s:
                    env = s.envelope()
                self._send_json(200, {"ok": True, **env})
            elif path == "/favicon.ico":
                self._send_bytes(204, b"", "image/x-icon")
            else:
                self._error("未知接口: " + path, 404)
        except Exception as exc:
            self._handle_exc(exc)

    # ---------------- POST ----------------
    def do_POST(self) -> None:
        self._req_t0 = time.perf_counter()
        try:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            data = self._read_json()
            if path == "/api/open":
                self._api_open(data)
            elif path == "/api/upload":
                self._api_upload(data)
            elif path == "/api/step/demo_config":
                self._api_step_demo(data)
            elif path == "/api/step/suggest":
                self._api_step_suggest(data)
            elif path == "/api/step/resolve_joint":
                self._api_step_resolve_joint(data)
            elif path == "/api/step/build":
                self._api_step_build(data)
            elif path == "/api/configure":
                self._api_configure(data)
            elif path == "/api/joints":
                with _session_scope(data) as s:
                    env = s.update_joints(data)
                self._send_json(200, {"ok": True, **env})
            elif path == "/api/joints/resolve":
                with _session_scope(data) as s:
                    resolved = s.resolve_ready_joint(data.get("joint") if isinstance(data.get("joint"), dict) else data)
                self._send_json(200, {"ok": True, "resolved": resolved})
            elif path == "/api/joints/add":
                with _session_scope(data) as s:
                    env = s.add_joints(data)
                self._send_json(200, {"ok": True, **env})
            elif path == "/api/solve_ik":
                self._api_solve_ik(data)
            elif path == "/api/ik/branches":
                self._api_ik_branches(data)
            elif path == "/api/solve_fk":
                self._api_solve_fk(data)
            elif path == "/api/motion_trend":
                self._api_trend(data)
            elif path == "/api/inverse_dynamics":
                with _session_scope(data) as s:
                    dyn = s.run_inverse_dynamics(data)
                self._send_json(200, {"ok": True, "inverse_dynamics": dyn})
            elif path == "/api/physics":
                with _session_scope(data) as s:
                    phys = s.update_physics(data)
                self._send_json(200, {"ok": True, "physics": phys})
            elif path == "/api/animation":
                with _session_scope(data) as s:
                    if str(data.get("kind") or "") == "recorded" or data.get("waypoints") is not None:
                        plan = s.plan_recorded_animation(
                            waypoints=data.get("waypoints") or [],
                            fps=data.get("fps", 30),
                            poly_degree=data.get("poly_degree", 5),
                            speed_law=str(data.get("speed_law") or "const"),
                            speed_mm_s=data.get("speed_mm_s", 20.0),
                            duration_s=data.get("duration_s"),
                            law_params=data.get("law_params") or {},
                            max_frames=data.get("max_frames", 720),
                            path_mode=str(data.get("path_mode") or "spline"),
                        )
                    else:
                        plan = s.plan_animation(
                            q_start=data.get("q_start"),
                            q_target=data.get("q_target"),
                            speed_mm_s=data.get("speed_mm_s", 20.0),
                            fps=data.get("fps", 30),
                            mode=str(data.get("mode") or "joint"),
                            duration_s=data.get("duration_s"),
                            max_frames=data.get("max_frames", 360),
                        )
                self._send_json(200, {"ok": True, "plan": plan})
            elif path == "/api/analyze":
                with _session_scope(data) as s:
                    env = s.kinematics_envelope(include_analysis=True)
                self._send_json(200, {"ok": True, **env})
            elif path == "/api/reset":
                with _session_scope(data) as s:
                    s.reset()
                    env = s.envelope()
                self._send_json(200, {"ok": True, **env})
            elif path == "/api/export_usd":
                with _session_scope(data) as s:
                    name = s.export_usd()
                    env = s.envelope()
                self._send_json(200, {"ok": True, **env, "usd_url": "/files/" + name, "file_name": name})
            elif path == "/api/export_report":
                with _session_scope(data) as s:
                    name, md = s.export_report()
                self._send_json(200, {"ok": True, "report_url": "/files/" + name, "file_name": name, "report_markdown": md})
            elif path == "/api/state":
                with _session_scope(data) as s:
                    env = s.envelope()
                self._send_json(200, {"ok": True, **env})
            else:
                self._error("未知接口: " + path, 404)
        except Exception as exc:
            self._handle_exc(exc)

    def _handle_exc(self, exc: Exception) -> None:
        if isinstance(exc, json.JSONDecodeError):
            self._error(f"请求体不是合法 JSON：{exc}", 400)
        elif isinstance(exc, (ValueError, FileNotFoundError, RuntimeError, TypeError, KeyError, IndexError, AttributeError, ZeroDivisionError)):
            msg = f"字段缺失或格式错误（{exc}）" if isinstance(exc, KeyError) else str(exc)
            self._error(msg, 400)
        else:
            tb = traceback.format_exc()
            sys.stderr.write(tb + "\n")
            self._error(f"{type(exc).__name__}: {exc}", 500)

    def _register(self, s: Session) -> None:
        with SESSIONS_LOCK:
            SESSIONS[s.id] = s
            _prune_sessions()

    def _api_open(self, data: dict) -> None:
        sample = data.get("sample")
        path = data.get("path")
        if sample:
            s = Session.open_sample(str(sample))
        elif path:
            req_path = os.path.realpath(str(path))
            allowed_dirs = [os.path.realpath(d) for d in (SAMPLES_DIR, UPLOAD_DIR, OUTPUT_DIR)]
            if not any(req_path == d or req_path.startswith(d + os.sep) for d in allowed_dirs):
                raise ValueError("出于安全考虑，/api/open 的 path 仅允许项目 samples / uploads / outputs 目录内的文件，请改用上传接口")
            ext = os.path.splitext(req_path)[1].lower()
            if ext in (".usd", ".usda", ".usdc"):
                s = Session.open_usd(req_path)
            elif ext in (".stp", ".step"):
                s = Session.open_step(req_path)
            elif ext == ".urdf":
                s = Session.open_urdf(req_path)
            else:
                raise ValueError("仅支持 .usd/.usda/.usdc、.urdf 或 .stp/.step 文件")
        else:
            raise ValueError("请提供 sample 或 path")
        self._register(s)
        env = s.envelope()
        self._send_json(200, {"ok": True, **env})

    def _api_upload(self, data: dict) -> None:
        filename = str(data.get("filename") or "upload.bin")
        b64 = str(data.get("data_base64") or "")
        if not b64:
            raise ValueError("缺少 data_base64")
        if "," in b64 and b64.strip().startswith("data:"):
            b64 = b64.split(",", 1)[1]
        raw = base64.b64decode(b64)
        ext = os.path.splitext(filename)[1].lower()
        if ext not in (".usd", ".usda", ".usdc", ".stp", ".step", ".urdf"):
            raise ValueError("仅支持上传 .usd/.usda/.usdc、.urdf 或 .stp/.step 文件")
        safe_name = safe_slug(os.path.splitext(filename)[0], "upload") + ext
        # 文件名附加短 uuid：避免同一秒内同名并发上传互相覆盖
        saved = os.path.join(UPLOAD_DIR, f"{int(time.time())}_{uuid.uuid4().hex[:8]}_{safe_name}")
        with open(saved, "wb") as f:
            f.write(raw)
        if ext in (".usd", ".usda", ".usdc"):
            s = Session.open_usd(saved)
        elif ext == ".urdf":
            s = Session.open_urdf(saved)
        else:
            s = Session.open_step(saved)
        s.name = filename
        self._register(s)
        env = s.envelope()
        self._send_json(200, {"ok": True, **env, "uploaded_file": os.path.basename(saved)})

    def _api_step_demo(self, data: dict) -> None:
        with _session_scope(data) as s:
            cfg = s.step_demo_config()
        if cfg is None:
            self._send_json(200, {"ok": True, "config": None, "message": "该 STEP 装配不符合内置的 NECK 3-RRS 命名模板，请手动配置 Link 与 Joint。"})
        else:
            self._send_json(200, {"ok": True, "config": cfg, "message": "已根据 STEP 组件几何关系自动生成 3-RRS 颈部示例配置（单位：m / rad）。"})

    def _api_step_suggest(self, data: dict) -> None:
        config = data.get("config")
        with _session_scope(data) as s:
            res = s.step_suggestions(config if isinstance(config, dict) else None)
        self._send_json(200, {"ok": True, **res})

    def _api_step_resolve_joint(self, data: dict) -> None:
        joint = data.get("joint")
        if not isinstance(joint, dict):
            raise ValueError("缺少 joint 对象")
        config = data.get("config")
        with _session_scope(data) as s:
            res = s.step_resolve_joint(joint, config if isinstance(config, dict) else None)
        self._send_json(200, {"ok": True, **res})

    def _api_step_build(self, data: dict) -> None:
        config = data.get("config")
        if not isinstance(config, dict):
            raise ValueError("缺少 config 对象")
        with _session_scope(data) as s:
            usd_name = s.step_build(config)
            env = s.envelope()
        self._send_json(200, {"ok": True, **env, "usd_url": "/files/" + usd_name, "file_name": usd_name})

    def _api_configure(self, data: dict) -> None:
        with _session_scope(data) as s:
            s.set_configuration(base=data.get("base"), ee=data.get("ee"), drivers=data.get("drivers"))
            env = s.envelope()
        self._send_json(200, {"ok": True, **env})

    def _api_solve_ik(self, data: dict) -> None:
        with _session_scope(data) as s:
            s._require_ready()
            respect_limits = bool(data.get("respect_limits", True))
            if data.get("dof_delta") is not None:
                max_iter = int(data.get("max_iter", 60))
                s.solve_ik_dof(
                    data.get("dof_delta"), max_iter=max_iter,
                    interactive=bool(data.get("interactive", False)),
                )
            else:
                T_target, desc = _parse_target(s, data)
                max_iter = int(data.get("max_iter", 120))
                seed = None
                if data.get("seed") == "zeros":
                    seed = np.zeros(s.model.nq)
                s.solve_ik(T_target, seed=seed, respect_limits=respect_limits, max_iter=max_iter, target_desc=desc)
            env = s.kinematics_envelope() if data.get("lite") else s.envelope()
        self._send_json(200, {"ok": True, **env})

    def _api_ik_branches(self, data: dict) -> None:
        """IK 装配构型（肘部装配支路）接口。

        action="refresh"：在当前动平台位姿重新枚举全部 IK 根（五杆/四杆 2 个；肘部 2R+S 机构 2^k 种装配模式）；
        action="select"：branch=构型编号，保持当前末端位姿不变切换到该构型并锁定（可 lock=false 仅切换；
                         relax_limits=true 时，若该构型几何存在但超出关节限位，先把越限关节限位放宽到刚好覆盖该根再切换）；
        action="auto"：解除锁定，IK 自动跟随当前位形连续求解。
        """
        with _session_scope(data) as s:
            s._require_ready()
            action = str(data.get("action") or "refresh").lower()
            if action == "refresh":
                kw: dict = {}
                if data.get("fast"):
                    kw["fast"] = True  # 拖动后的自动刷新：只做廉价种子延拓（毫秒级），随机勘探留给手动重新枚举
                if data.get("seed_budget") is not None:
                    kw["seed_budget"] = max(0, int(data.get("seed_budget")))
                if data.get("time_budget") is not None:
                    kw["time_budget"] = max(0.0, float(data.get("time_budget")))
                s.refresh_ik_branches(**kw)
            elif action == "select":
                if data.get("branch") is None:
                    raise ValueError("缺少 branch（构型编号）")
                s.set_ik_branch(int(data.get("branch")), lock=bool(data.get("lock", True)),
                                relax_limits=bool(data.get("relax_limits", False)))
            elif action == "auto":
                s.set_ik_branch(None)
            else:
                raise ValueError(f"未知构型操作: {action}")
            env = s.kinematics_envelope() if data.get("lite") else s.envelope()
        self._send_json(200, {"ok": True, **env})

    def _api_solve_fk(self, data: dict) -> None:
        with _session_scope(data) as s:
            unit = str(data.get("unit") or "display").lower()
            vals = data.get("driver_values")
            if vals is None:
                raise ValueError("缺少 driver_values")
            if isinstance(vals, dict):
                values = []
                for jid in s.drivers:
                    v = vals.get(jid)
                    if v is None:
                        for k, x in vals.items():
                            if k.split("/")[-1] == jid.split("/")[-1] or k == s.model.joint_map[jid].name:
                                v = x
                                break
                    if v is None:
                        raise ValueError(f"缺少驱动 {jid} 的值")
                    values.append(float(v))
            else:
                values = [float(x) for x in vals]
            if unit != "si":
                j_types = [s.model.joint_map[j].type for j in s.drivers]
                si_vals = []
                for t, v in zip(j_types, values):
                    if t == "revolute":
                        si_vals.append(math.radians(v))
                    elif t == "prismatic":
                        si_vals.append(v / 1000.0)
                    else:
                        si_vals.append(v)
                values = si_vals
            max_iter = int(data.get("max_iter", 150))
            s.solve_fk(values, max_iter=max_iter)
            env = s.kinematics_envelope() if data.get("lite") else s.envelope()
        self._send_json(200, {"ok": True, **env})

    def _api_trend(self, data: dict) -> None:
        with _session_scope(data) as s:
            mode = str(data.get("mode") or "drivers")
            if mode == "drivers":
                s.run_trend(mode="drivers", driver_rates=data.get("driver_rates"))
            else:
                s.run_trend(mode="ee_twist", ee_twist=data.get("ee_twist"))
            env = s.envelope()
        self._send_json(200, {"ok": True, **env})


class StudioHTTPServer(ThreadingHTTPServer):
    # POSIX：SO_REUSEADDR 让重启后能立刻复用端口；
    # Windows：SO_REUSEADDR 语义不同 —— 它允许「两个进程同时监听同一端口」（实测可双绑定！），
    # 一旦桌面端误判离线又拉起第二个后端，请求会在两个进程间乱落，后启动的空实例没有旧会话，
    # 前端表现为「生成失败：会话不存在或已过期」。因此 Windows 上关闭复用并改用 SO_EXCLUSIVEADDRUSE 独占端口。
    allow_reuse_address = (os.name != "nt")
    daemon_threads = True
    request_queue_size = 64

    def server_bind(self) -> None:
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            try:
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            except OSError:
                pass
        super().server_bind()


def _existing_backend_running(host: str, port: int) -> bool:
    """探测端口上是否已有 ParallelIK 后端在运行（防止重复启动第二个后端实例）。"""
    import urllib.request

    probe_host = "127.0.0.1" if host in ("", "0.0.0.0", "::") else host
    try:
        with urllib.request.urlopen(f"http://{probe_host}:{port}/api/health", timeout=6.0) as r:
            data = json.loads(r.read().decode("utf-8"))
        return bool(data.get("ok")) and data.get("name") == "ParallelIK Studio"
    except Exception:
        return False


def make_server(host: str = "127.0.0.1", port: int = 8760, quiet: bool = False) -> StudioHTTPServer:
    srv = StudioHTTPServer((host, port), Handler)
    srv.quiet = quiet  # type: ignore[attr-defined]
    return srv


def serve(host: str = "127.0.0.1", port: int = 8760, open_browser: bool = True, quiet: bool = False) -> None:
    # 单实例保护：端口上已有 ParallelIK 后端在响应（哪怕只是响应得慢）→ 本进程直接退出，
    # 绝不尝试绑定第二个监听（双实例会让会话表分裂，见 StudioHTTPServer 注释）。
    if port and _existing_backend_running(host, port):
        print(f"检测到端口 {port} 上已有 ParallelIK 后端在运行，本进程退出（避免双实例导致会话丢失）")
        sys.stdout.flush()
        return
    try:
        srv = make_server(host, port, quiet=quiet)
    except OSError as exc:
        print(f"端口 {port} 已被占用（{exc}），本进程退出（避免双实例导致会话丢失）")
        sys.stdout.flush()
        return
    url = f"http://{host}:{port}/"
    print("=" * 64)
    print("  ParallelIK Studio · 并联机构设计映射计算平台")
    print(f"  本地地址: {url}")
    print("  提示: 浏览器打开后先选择示例，或上传 USD / STEP 文件")
    print("  按 Ctrl+C 停止服务")
    print("=" * 64)
    sys.stdout.flush()
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n正在停止服务…")
    finally:
        srv.server_close()