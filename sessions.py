"""다음 편 찾기: 그 작품을 작업했던 Claude Code 세션을 찾아 백그라운드로 이어서 시킨다.

세션이 크면(BIG 토큰 이상) 그 세션이 handover-bg 로 새 세션에 넘겨 거기서 찾게 하고, 옛 세션이 없으면 새로 시작한다.
"""
import glob, json, os, re, shutil, subprocess, threading, time

import store as S
import video

BIG = int(os.environ.get("CTX_BIG", "200000"))      # ops CLAUDE.md §3: 200k 를 넘으면 끊는다
PROJECTS = os.path.expanduser("~/.claude/projects")
# 자막 작업 세션을 띄우는 폴더들. 작품 폴더마다 있는 것은 번역용 claude -p 라 보지 않는다
HOMES = [S.ROOT] + [os.path.expanduser(p) for p in os.environ.get("ZH_SESSION_DIRS", "~/BNids/git").split(":")]
lock = threading.Lock()


def claude():
    return shutil.which("claude") or os.path.expanduser("~/.local/bin/claude")


def key(url):
    m = re.search(r"(?:v=|youtu\.be/|shorts/)([\w-]{11})|(BV\w{10})", url)
    return (m[1] or m[2]) if m else ""


def score(line, vid):
    """이 줄이 그 영상을 실제로 다룬 흔적인가. 명령 결과에 목록으로 찍힌 것은 세지 않는다."""
    try:
        r = json.loads(line)
    except ValueError:
        return 0
    c = (r.get("message") or {}).get("content")
    if r.get("type") == "user":
        t = c if isinstance(c, str) else " ".join(x.get("text", "") for x in c or [] if x.get("type") == "text")
        return 20 if vid in t else 0                # 사용자가 주소를 직접 준 세션
    if r.get("type") == "assistant" and isinstance(c, list):
        return sum(1 for x in c if vid in json.dumps(x.get("input") or x.get("text") or "", ensure_ascii=False))
    return 0


def find(url, made=0):
    """그 영상을 가장 많이 다룬 세션 {sid, cwd, tokens}. 없으면 None. made: 자막을 처음 만든 시각."""
    vid = key(url)
    if not vid:
        return None
    best = None
    for home in HOMES:
        for p in glob.glob(os.path.join(PROJECTS, re.sub(r"[^A-Za-z0-9]", "-", home), "*.jsonl")):
            n = 0
            with open(p, "rb") as f:
                for l in f:
                    if vid.encode() in l:
                        n += score(l, vid)
            st = os.stat(p)
            if n and getattr(st, "st_birthtime", st.st_ctime) - 60 <= made <= st.st_mtime:
                n += 100                            # 그 작품을 만들 때 돌고 있던 세션
            if n and (best is None or (n, st.st_mtime) > best[0]):
                best = ((n, st.st_mtime), p)
    return about(best[1]) if best else None


def about(p):
    """세션 파일에서 작업 폴더와 지금 컨텍스트 크기 (마지막 응답이 읽은 토큰)."""
    cwd, tok = "", 0
    with open(p, encoding="utf-8", errors="replace") as f:
        for l in f:
            if '"cwd"' not in l and '"usage"' not in l:
                continue
            try:
                r = json.loads(l)
            except ValueError:
                continue
            cwd = cwd or r.get("cwd") or ""
            u = (r.get("message") or {}).get("usage") if r.get("type") == "assistant" and not r.get("isSidechain") else None
            if u:
                tok = sum(u.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")) or tok
    return {"sid": os.path.basename(p)[:-6], "cwd": cwd, "tokens": tok}


def run(*a, cwd=None):
    r = subprocess.run([claude(), *a], cwd=cwd, capture_output=True, text=True, errors="replace", env=env(), timeout=120)
    return r.returncode, re.sub(r"\x1b\[[0-9;]*m", "", r.stdout + ("" if a[0] == "agents" else r.stderr)).strip()


def spawn(*a, cwd):
    """백그라운드 세션을 띄우고 그 id 를 돌려준다."""
    code, out = run(*a, cwd=cwd)
    m = re.search(r"backgrounded · ([0-9a-f]{8})", out)
    if code or not m:
        raise RuntimeError(out[-300:] or "세션을 띄우지 못했습니다")
    return m[1]


def release(sid):
    """켜져 있는 세션이면 쉬고 있을 때만 멈춘다. 안 멈추고 이으면 사본이 생긴다."""
    code, out = run("agents", "--json", "--all")
    if code:
        raise RuntimeError(out[-300:] or "세션 목록을 읽지 못했습니다")
    for s in json.loads(out):
        if s.get("sessionId") != sid or not s.get("pid"):
            continue
        if s.get("status") != "idle" or s.get("kind") != "background":
            raise ValueError(f"그 작품을 다룬 세션 ‘{s.get('name') or sid[:8]}’ 이 지금 열려 있거나 일하는 중입니다. 끝난 뒤에 누르세요")
        code, out = run("stop", s["id"])
        if code:
            raise RuntimeError(out[-300:])


def env():
    # 이 서버를 켠 세션의 식별자가 새 세션에 새지 않게 한다
    return {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE_CODE_") and k not in ("CLAUDECODE", "CLAUDE_JOB_DIR", "CLAUDE_PID", "CLAUDE_EFFORT")}


def task(path, url):
    d = os.path.join(S.ROOT, path)
    return (f"「{path}」({url}) 의 다음 편을 찾아 주세요. 폴더는 {d} 입니다. "
            f"zh-drama-subs 스킬의 '다음 편 찾기'(find_next.py) 절차대로 하고, 전에 찾은 결과({d}/다음편_후보.md, PROGRESS.md)가 있으면 거기서 이어서 합니다. "
            "후보의 첫 대사를 본편 마지막 대사와 견준 뒤 표로 보고하세요. 찾기만 하고 내려받기나 자막 작업은 하지 않습니다.")


def prompt(path, url, big):
    t = task(path, url)
    if not big:
        return "학습 화면에서 '다음 편 찾기'를 눌렀습니다. " + t
    return ("학습 화면에서 '다음 편 찾기'를 눌렀습니다. 이 세션은 컨텍스트가 커서 여기서 찾지 말고 handover-bg 스킬로 새 세션에 넘기세요. "
            f"핸드오버 문서에는 다음 편을 찾는 데 필요한 것만 짧게 적고, '다음' 절의 첫 일과 --note 는 이것입니다: {t} 새 세션을 띄운 뒤 이 세션은 멈춥니다.")


def launch(store, path, title):
    video.folder(store, path)                       # 목록에 있는 작품인지 확인
    url = video.link(store, path)
    with lock:
        last = store.q("select * from finder where work=?", path)
        if last and time.time() - last[0]["ts"] < 120:
            raise ValueError("방금 시작했습니다. ‘세션 열기’로 보세요")
        s = find(url, store.one("select made from x.works where path=?", path) or 0)
        big = bool(s and s["tokens"] >= BIG)
        if s:
            release(s["sid"])
            cmd, cwd = ["--bg", "--resume", s["sid"]], s["cwd"]     # 권한·모델은 그 세션에 저장된 것을 쓴다 (옵션을 주면 사본이 된다)
        else:
            cmd, cwd = ["--bg", "-n", f"{title} 다음 편 찾기"], HOMES[-1]
        sid = spawn(*cmd, prompt(path, url, big), cwd=cwd)
        mode = "handover" if big else "resume" if s else "new"
        store.run("insert or replace into finder values(?,?,?,?)", path, sid, mode, time.time())
    return {"id": sid, "mode": mode, "tokens": s["tokens"] if s else 0}


def attach(store, path):
    r = store.q("select sid from finder where work=?", path)
    return terminal(r[0]["sid"] if r else "")


def terminal(sid):
    """맥 터미널을 열어 그 세션에 붙는다."""
    if not re.fullmatch(r"[0-9a-f]{8}", sid):
        raise ValueError("아직 연 세션이 없습니다")
    p = os.path.join(S.DATA, "attach.command")
    with open(p, "w", encoding="utf-8") as f:
        f.write(f"#!/bin/bash\nexec '{claude()}' attach {sid}\n")
    os.chmod(p, 0o755)
    subprocess.run(["open", p], check=True, timeout=20, env=env())
    return {}
