"""
AI狼人杀 - Web 界面后端

复用命令行版的完整游戏逻辑（main.py）。做法是把游戏主循环放到后台线程里运行，
并把 main 模块内部使用的 input()/print() 重定向到浏览器：
  - print(...)  -> 追加到本局「实况记录」，前端轮询拉取展示
  - input(...)  -> 阻塞等待，直到前端通过 /api/input 提交人类玩家的操作

这样无需改动 game.py / host.py / main.py 的任何博弈逻辑。
"""

import os
import re
import sys
import queue
import threading

from flask import Flask, request, jsonify, send_from_directory

import main as game_main
from config import ROLE_CONFIGS

# 线程局部存储：每个游戏线程持有自己的 print/input，避免新旧会话串台
_tls = threading.local()


def _thread_print(*args, **kwargs):
    """线程安全的 print：输出到当前线程所属会话，已 abort 的会话静默丢弃。"""
    session = getattr(_tls, "session", None)
    if session is None or session.aborted:
        return
    session.web_print(*args, **kwargs)


def _thread_input(prompt=""):
    """线程安全的 input：从当前线程所属会话读取输入。"""
    session = getattr(_tls, "session", None)
    if session is None or getattr(session, "aborted", False):
        raise SystemExit("aborted")
    return session.web_input(prompt)


# 把 main 模块的 print/input 一次性指向线程局部分发器（不再每次启动覆盖）
game_main.print = _thread_print
game_main.input = _thread_input

app = Flask(__name__, static_folder=None)

WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")


class GameSession:
    """一局游戏的运行时状态，负责线程与人机 I/O 的桥接。"""

    def __init__(self, argv):
        self.argv = argv
        self.transcript = []          # [{"id", "text", "board": "public"|"private"}]
        self._next_id = 0
        self._mode = "public"         # 当前所属看板（按阶段切换）
        self.lock = threading.Lock()
        self.input_q = queue.Queue()
        self.waiting = False          # 是否正在等待人类输入
        self.prompt = ""              # 当前等待的输入提示
        self.input_spec = None        # 结构化的输入需求（供前端渲染按钮）
        self.finished = False
        self.aborted = False
        self.thread = threading.Thread(target=self._run, daemon=True)

    # ---- 看板归类（按阶段状态机 + 私密关键词）----
    def _board_for(self, text):
        t = text
        if "天黑请闭眼" in t or re.search(r"第\s*\d+\s*夜", t):
            self._mode = "private"
        elif ("天亮" in t or re.search(r"第\s*\d+\s*天", t) or "投票阶段" in t
              or "白天" in t or "游戏结束" in t or "赛后复盘" in t or "角色揭晓" in t):
            self._mode = "public"
        # 仅你可见 / 夜晚私密信息强制进入右侧看板
        # 注意：只匹配系统生成的提示格式，避免玩家发言中提到"解药"等词被误判
        if any(k in t for k in ("你的角色", "角色描述", "查验结果", "的身份是：",
                                "你使用", "没有人被袭击",
                                "你的私密信息")):
            return "private"
        # 系统格式的药水/袭击提示（以空格缩进或括号开头，不是玩家发言）
        if re.match(r'\s+（(解药|毒药|今晚)', t) or re.match(r'\s+（没有人被', t):
            return "private"
        if t.lstrip().startswith("（") and any(k in t for k in ("被狼人袭击", "解药：", "毒药：")):
            return "private"
        return self._mode

    # ---- 供 main 模块调用的 I/O ----
    def _add(self, text, board=None):
        board = board or self._board_for(text)
        with self.lock:
            self.transcript.append({"id": self._next_id, "text": text, "board": board})
            self._next_id += 1

    def web_print(self, *args, sep=" ", end="\n"):
        text = sep.join(str(a) for a in args)
        for line in text.split("\n"):
            self._add(line)

    def web_input(self, prompt=""):
        prompt = str(prompt)
        spec = self._build_input_spec(prompt)
        with self.lock:
            self.waiting = True
            self.prompt = prompt
            self.input_spec = spec
        value = self.input_q.get()          # 阻塞，等待前端提交
        if self.aborted:
            raise SystemExit("session aborted")
        with self.lock:
            self.waiting = False
            self.prompt = ""
            self.input_spec = None
        # 注意：不在此回显输入值，避免与 main.py 后续 print 的结果行重复
        return value

    # ---- 把人类输入提示转成结构化按钮规格 ----
    def _ids_from_text(self, text):
        m = re.search(r"\[([\d,\s]+)\]", text or "")
        if not m:
            return []
        return [int(x) for x in re.findall(r"\d+", m.group(1))]

    def _extract_option_ids(self, prompt):
        ids = self._ids_from_text(prompt)
        if ids:
            return ids
        with self.lock:
            recent = self.transcript[-8:]
        for e in reversed(recent):
            ids = self._ids_from_text(e["text"])
            if ids:
                return ids
        return []

    def _recent_texts(self, n=8):
        with self.lock:
            return [e["text"] for e in self.transcript[-n:]]

    def _build_input_spec(self, prompt):
        p = prompt or ""
        opts = lambda: self._extract_option_ids(p)
        if "是否上警" in p:
            return {"kind": "buttons", "label": p,
                    "buttons": [{"text": "✋ 上警竞选", "value": "y", "style": "primary"},
                                {"text": "不上警", "value": "n", "style": "ghost"}]}
        if "发言方向" in p:
            return {"kind": "buttons", "label": p,
                    "buttons": [{"text": "⬅ 警左（编号小→大）", "value": "1", "style": "primary"},
                                {"text": "➡ 警右（编号大→小）", "value": "2", "style": "primary"}]}
        if "遗言" in p or "竞选发言" in p or "你说" in p or "发言" in p:
            return {"kind": "text", "label": p, "placeholder": "输入你的发言…",
                    "skip": "沉默 / 跳过"}
        if "你的行动" in p and ("救" in p or "毒" in p):
            recent = self._recent_texts()
            can_heal = any("解药：可用" in x for x in recent) and \
                       any("被狼人袭击了" in x for x in recent)
            can_poison = any("毒药：可用" in x for x in recent)
            return {"kind": "witch", "label": p,
                    "can_heal": can_heal, "can_poison": can_poison}
        if "移交警徽" in p:
            return {"kind": "choice", "label": p, "options": opts(),
                    "prefix": "移交给玩家", "skip": "撕掉警徽"}
        if "开枪带走" in p:
            return {"kind": "choice", "label": p, "options": opts(),
                    "prefix": "开枪带走玩家", "skip": "放弃开枪"}
        if "投票给谁" in p or ("投" in p and "谁" in p):
            return {"kind": "choice", "label": p, "options": opts(),
                    "prefix": "投玩家", "skip": "弃票"}
        if "查验" in p:
            return {"kind": "choice", "label": p, "options": opts(),
                    "prefix": "查验玩家"}
        if "击杀" in p:
            return {"kind": "choice", "label": p, "options": opts(),
                    "prefix": "击杀玩家", "skip": "空刀（不杀人）"}
        return {"kind": "text", "label": p, "placeholder": "输入…", "skip": "跳过"}

    # ---- 控制 ----
    def start(self):
        self.thread.start()

    def submit(self, value):
        self.input_q.put(value)

    def abort(self):
        self.aborted = True
        self.input_q.put("")

    def _run(self):
        # 把当前线程绑定到本会话，_thread_print/_thread_input 通过 _tls 找到它
        _tls.session = self
        sys.argv = self.argv
        try:
            game_main.main()
        except SystemExit:
            pass
        except Exception as e:  # noqa: BLE001 - 任何异常都回显给前端，方便排查
            self.web_print(f"[游戏发生异常] {type(e).__name__}: {e}")
        finally:
            self.finished = True
            with self.lock:
                self.waiting = False
                self.prompt = ""
                self.input_spec = None

    def snapshot(self, after_id):
        with self.lock:
            events = [e for e in self.transcript if e["id"] > after_id]
            return {
                "events": events,
                "waiting": self.waiting,
                "prompt": self.prompt,
                "input_spec": self.input_spec,
                "finished": self.finished,
                "last_id": self._next_id - 1,
            }


# 单局会话（本地单人游戏，开始新游戏会替换旧会话）
_session = None
_session_lock = threading.Lock()


@app.route("/")
def index():
    response = send_from_directory(WEB_DIR, "index.html")
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


@app.route("/api/config")
def api_config():
    """向前端暴露可选人数与各板子角色配置，供开局界面自动适配。"""
    counts = sorted(ROLE_CONFIGS.keys())
    boards = {str(c): ROLE_CONFIGS[c] for c in counts}
    return jsonify({"player_counts": counts, "boards": boards})


@app.route("/api/start", methods=["POST"])
def api_start():
    global _session
    data = request.get_json(force=True) or {}
    valid_counts = set(ROLE_CONFIGS.keys())
    players = int(data.get("players", 5))
    if players not in valid_counts:
        players = min(valid_counts)
    name = (data.get("name") or "玩家").strip() or "玩家"
    role = data.get("role") or ""
    dry_run = bool(data.get("dry_run", False))
    enable_sheriff = bool(data.get("enable_sheriff", False))

    # 校验：所选角色必须存在于该人数的板子中
    board = ROLE_CONFIGS.get(players, {})
    if role and board.get(role, 0) <= 0:
        return jsonify({"ok": False, "error": f"{players}人板子中没有该角色，请重新选择"}), 400

    argv = ["main.py", "-n", str(players), "-p", name]
    if role in board:
        argv += ["-r", role]
    if dry_run:
        argv += ["--dry-run"]
    argv += ["--sheriff"] if enable_sheriff else ["--no-sheriff"]

    with _session_lock:
        if _session is not None and not _session.finished:
            _session.abort()
        _session = GameSession(argv)
        _session.start()

    return jsonify({"ok": True})


@app.route("/api/state")
def api_state():
    after_id = int(request.args.get("after", -1))
    with _session_lock:
        sess = _session
    if sess is None:
        return jsonify({"events": [], "waiting": False, "prompt": "", "input_spec": None,
                        "finished": False, "started": False, "last_id": -1})
    snap = sess.snapshot(after_id)
    snap["started"] = True
    return jsonify(snap)


@app.route("/api/input", methods=["POST"])
def api_input():
    data = request.get_json(force=True) or {}
    value = str(data.get("value", ""))
    with _session_lock:
        sess = _session
    if sess is None or sess.finished:
        return jsonify({"ok": False, "error": "没有进行中的游戏"}), 400
    if not sess.waiting:
        return jsonify({"ok": False, "error": "当前不需要输入"}), 409
    sess.submit(value)
    return jsonify({"ok": True})


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    print(f"AI狼人杀 Web 界面已启动： http://127.0.0.1:{port}")
    app.run(host="127.0.0.1", port=port, threaded=True)
