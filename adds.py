"""링크로 새 작품 만들기: 붙여 넣은 영상 링크를 백그라운드 Claude Code 세션에 넘겨 zh-drama-subs 스킬로 자막 세트를 만든다.

세션은 권한을 묻지 않고 돌기 때문에, 붙여 넣은 글은 넘기지 않고 거기서 뽑은 영상 id 로 다시 만든 주소만 넘긴다.
"""
import json, os, re, time
from urllib.parse import parse_qs, urlsplit

import sessions, store as S, video

MODE = os.environ.get("ZH_ADD_PERMISSION", "bypassPermissions")   # 중간에 권한을 물으면 아무도 답하지 못해 멈춘다
MAX = 10
KEEP = 86400                            # 다 된 것을 목록에 남겨 두는 시간
TOKEN = re.compile(r"(?:https?://)?(?:[\w-]+\.)+[a-z]{2,}/[^\s,<>\"'，。、）)】》]*", re.I | re.A)
STAGES = (("done", "자막 완성"), ("vocabulary", "어휘·문장구조 만드는 중"), ("study notes", "학습 노트 만드는 중"), ("hardsub", "화면 자막 확인하는 중"),
          ("Sino-Korean", "직역 만드는 중"), ("natural Korean", "한국어로 번역하는 중"), ("official ko", "한국어 자막 품질 보는 중"), ("glossary", "용어집 만드는 중"),
          ("video download", "영상 받는 중"), ("downloading video", "영상 받는 중"), ("whisper", "대사 받아쓰는 중"))


def parse(text):
    """붙여 넣은 글에서 ([(영상 id, 주소)], [못 쓰는 링크])."""
    good, bad = {}, []
    for t in TOKEN.findall(text):
        try:
            u = urlsplit(t if "://" in t else "https://" + t)
            host, q = (u.hostname or "").lower(), parse_qs(u.query)
        except ValueError:
            bad.append(t)
            continue
        vid = ""
        if host == "youtu.be":
            vid = u.path[1:].split("/")[0]
        elif host in ("youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"):
            m = re.match(r"/(?:shorts|live|embed)/([^/]+)", u.path)
            vid = m[1] if m else q.get("v", [""])[0] if u.path == "/watch" else ""
        elif host in ("bilibili.com", "www.bilibili.com", "m.bilibili.com"):
            m, p = re.match(r"/video/(BV[0-9A-Za-z]{10})(?:/|$)", u.path), q.get("p", ["1"])[0]
            if m and re.fullmatch(r"[1-9][0-9]{0,3}", p):
                good[m[1] + (f"_p{p}" if p != "1" else "")] = f"https://www.bilibili.com/video/{m[1]}" + (f"?p={p}" if p != "1" else "")
                continue
        if re.fullmatch(r"[0-9A-Za-z_-]{11}", vid):
            good[vid] = "https://www.youtube.com/watch?v=" + vid
        else:
            bad.append(t)
    return list(good.items()), bad


def folder(vid):
    """folders.tsv 에 적힌 작품 폴더. 아직 없으면 ''."""
    try:
        with open(os.path.join(S.ROOT, "folders.tsv"), encoding="utf-8") as f:
            path = next((r[1] for r in (l.rstrip("\n").split("\t") for l in f) if len(r) > 1 and r[0] == vid), "")
    except OSError:
        return ""
    return path if path and os.path.isdir(os.path.join(S.ROOT, path)) else ""


def stage(path):
    """pipeline.log 의 마지막 단계 (없으면 '')."""
    try:
        with open(os.path.join(S.ROOT, path, "pipeline.log"), encoding="utf-8", errors="replace") as f:
            last = [l for l in f if re.match(r"\[\d\d:\d\d:\d\d\] ", l)][-1].split(": ", 1)[1].strip()
    except (OSError, IndexError):
        return ""
    return next((ko for k, ko in STAGES if (last == k if k == "done" else k in last)), "준비하는 중")


def made(path):
    """자막 세트가 끝까지 만들어졌나. 예전 작품에는 pipeline.log 가 없을 수 있다."""
    return bool(path) and os.path.exists(os.path.join(S.ROOT, path, "study.ass")) and stage(path) in ("", STAGES[0][1])


def live():
    """세션 id → 상태 (working, blocked, done …). 못 읽으면 None."""
    try:
        code, out = sessions.run("agents", "--json", "--all")
        return None if code else {s.get("id"): "working" if s.get("status") == "busy" else s.get("state") or "" for s in json.loads(out)}
    except (OSError, ValueError, sessions.subprocess.TimeoutExpired):
        return None


def prompt(urls):
    return ("학습 화면에서 링크를 넣고 ‘자막 만들기’를 눌렀습니다. zh-drama-subs 스킬로 아래 영상의 학습용 자막 세트를 끝까지 만들어 주세요.\n\n"
            + "\n".join(urls) + "\n\n"
            "사람이 지켜보지 않으니 묻지 말고 스킬의 기준대로 정해서 합니다. 이미 있는 작품의 다음 시즌·이어지는 편이면 스킬의 시리즈 절차대로 그 작품 아래에 묶습니다. "
            "스킬의 '끝낼 때' 검사와 기록까지 하고, 다음 편은 찾아서 보고만 합니다.")


def start(store, text):
    vids, bad = parse(text)
    if not vids:
        raise ValueError("유튜브나 B站 영상 링크를 찾지 못했습니다. 재생목록이 아니라 영상 하나의 주소를 넣으세요")
    if len(vids) > MAX:
        raise ValueError(f"한 번에 {MAX}편까지 넣을 수 있습니다")
    with sessions.lock:
        st, todo, have, busy = live(), [], [], []
        if st is None:
            raise RuntimeError("Claude Code 세션 목록을 읽지 못했습니다")
        for vid, url in vids:
            old = store.q("select sid from adds where vid=?", vid)
            if video.busy(url) or old and st.get(old[0]["sid"]) in ("working", "blocked"):
                busy.append(vid)
            elif made(folder(vid)):
                have.append({"vid": vid, "path": folder(vid)})
            else:
                todo.append((vid, url))
        if todo:
            sid = sessions.spawn("--bg", "-n", f"자막 만들기 {todo[0][0]}" + (f" 외 {len(todo) - 1}편" if len(todo) > 1 else ""),
                                 "--permission-mode", MODE, prompt([u for _, u in todo]), cwd=sessions.HOMES[-1])
            for vid, url in todo:
                store.run("insert or replace into adds values(?,?,?,?)", vid, url, sid, time.time())
    return {"started": len(todo), "have": have, "busy": busy, "bad": bad}


def status(store):
    """최근에 넣은 링크마다 지금 어디까지 됐는지. state: run · ask(답을 기다림) · done · stop."""
    rows = store.q("select * from adds where ts>? order by ts desc, rowid", time.time() - 7 * KEEP)
    st = (live() or {}) if rows else {}
    out = []
    for r in rows:
        path, s = folder(r["vid"]), st.get(r["sid"], "")
        ok = made(path)
        if ok and s != "working" and time.time() - r["ts"] > KEEP:
            continue
        if s == "blocked":
            state, text = "ask", "세션이 답을 기다리고 있습니다"
        elif s == "working" or not ok and video.busy(r["url"]):
            state, text = "run", "자막 완성, 마무리하는 중" if ok else path and stage(path) or "준비하는 중"
        elif ok:
            state, text = "done", STAGES[0][1]
        else:
            state, text = "stop", "끝나지 않고 멈췄습니다. 링크를 다시 넣으면 이어서 합니다"
        out.append({"vid": r["vid"], "url": r["url"], "path": path, "state": state, "text": text})
    return out


def attach(store, vid):
    r = store.q("select sid from adds where vid=?", vid)
    return sessions.terminal(r[0]["sid"] if r else "")
