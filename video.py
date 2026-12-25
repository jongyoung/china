"""영상 파일 지우기와 다시 받기. 자막·노트는 건드리지 않는다.

지우기 전에 링크가 살아 있는지, 직접 편집한 영상인지(링크로는 같은 것을 못 받는다) 확인하고,
주소·길이·크기를 user.db 의 video 표에 남긴다.
"""
import glob, json, os, re, shutil, subprocess, threading, time, traceback

import store as S

VENV = os.path.join(S.ROOT, ".venv", "bin")
FILES = ("video.mp4", "audio.m4a")
NEW = "video.new"                       # 다 받고 확인할 때까지 쓰는 이름
GONE = re.compile(r"unavailable|removed|private video|terminated|not exist|no longer|deleted", re.I)
lock, fetching = threading.Lock(), threading.Lock()   # fetching: 한 번에 한 편만 받는다
RETRY = (30, 30, 0)
jobs, checks = {}, {}                   # path → 받기 상태, path → 지우기 전 확인 결과


def folder(store, path):
    """목록에 있는 작품의 폴더만 돌려준다."""
    if not store.one("select 1 from x.works where path=?", path):
        raise ValueError("없는 작품입니다")
    return os.path.join(S.ROOT, path)


def size(d):
    return sum(os.path.getsize(p) for p in (os.path.join(d, f) for f in FILES) if os.path.exists(p))


def play(store, path):
    """IINA 로 영상을 연다. IINA 는 영상과 이름이 같은 자막을 저절로 붙이므로 video.ass → study.ass 링크를 만들어 둔다."""
    d = folder(store, path)
    p, a = os.path.join(d, "video.mp4"), os.path.join(d, "video.ass")
    if not os.path.exists(p):
        raise ValueError("영상 파일이 없습니다")
    if os.path.exists(os.path.join(d, "study.ass")) and not os.path.lexists(a):
        try:
            os.symlink("study.ass", a)
        except FileExistsError:         # 두 번 누르기
            pass
    r = subprocess.run(["open", "-a", "IINA", p], capture_output=True, text=True, errors="replace", timeout=20)
    if r.returncode:
        raise RuntimeError("IINA 를 열지 못했습니다: " + r.stderr.strip()[:200])
    return {"sub": os.path.exists(a)}


def free():
    return shutil.disk_usage(S.ROOT).free


def meta(d):
    try:
        with open(os.path.join(d, "meta.json"), encoding="utf-8") as f:
            return json.load(f) or {}
    except (OSError, ValueError):
        return {}


def saved(store, path):
    r = store.q("select * from video where work=?", path)
    return dict(r[0]) if r else {}


def link(store, path):
    m = meta(folder(store, path))
    u = m.get("webpage_url") or m.get("source") or saved(store, path).get("url") or ""
    return u if re.match(r"https?://", u) else ""


def ffmpeg():
    """zh-subs 의 .venv 에 든 것. 서비스의 PATH 에는 ffmpeg 가 없을 수 있다."""
    py = os.path.join(VENV, "python")
    if os.path.exists(py):
        r = subprocess.run([py, "-I", "-c", "import imageio_ffmpeg as i;print(i.get_ffmpeg_exe())"],
                           capture_output=True, text=True, timeout=60)
        if r.returncode == 0:
            return r.stdout.strip()
    return shutil.which("ffmpeg") or "ffmpeg"


def probe(p):
    """(길이 초, 세로 픽셀). 못 읽으면 0."""
    t = subprocess.run([ffmpeg(), "-nostdin", "-hide_banner", "-i", p], capture_output=True, text=True, errors="replace", timeout=60).stderr
    a, b = re.search(r"Duration: (\d+):(\d+):([\d.]+)", t), re.search(r"Video: .*?\b\d{2,5}x(\d{2,5})\b", t)
    return (int(a[1]) * 3600 + int(a[2]) * 60 + float(a[3]) if a else 0, int(b[1]) if b else 0)


def edited(m, dur, height, subs_end=0):
    """받은 그대로가 아니라 자르거나 이어 붙이거나 화면을 잘라낸 영상인가."""
    md, mh = m.get("duration") or 0, m.get("height") or 0
    if not m.get("webpage_url") or not md or "cut_from_s" in m:
        return True
    if dur:
        return abs(dur - md) > 3 or bool(height and mh and height != mh)
    return subs_end > md + 3 or subs_end < md * 0.7   # 파일이 이미 없으면 자막 길이로 짐작한다


def is_edited(store, path):
    d = folder(store, path)
    p, m, old = os.path.join(d, "video.mp4"), meta(d), saved(store, path)
    if os.path.exists(p):
        return edited(m, *probe(p))
    if old:
        return bool(old["edited"])
    return edited(m, 0, 0, store.one("select dur from x.works where path=?", path) or 0)


def env():
    return dict(os.environ, PATH=VENV + os.pathsep + os.environ.get("PATH", ""))   # yt-dlp 가 쓰는 deno 가 여기 있다


def online(url):
    """('ok'|'gone'|'unknown', 설명)"""
    if not url:
        return "gone", "저장된 링크가 없습니다"
    try:
        r = subprocess.run([os.path.join(VENV, "yt-dlp"), "--no-warnings", "--simulate", "--no-playlist", "--print", "id", "--", url],
                           capture_output=True, text=True, errors="replace", timeout=90, env=env())
    except (OSError, subprocess.TimeoutExpired) as x:
        return "unknown", str(x)[:200]
    if r.returncode == 0 and r.stdout.strip():
        return "ok", ""
    err = (r.stderr.strip().splitlines() or ["응답 없음"])[-1][:300]
    return ("gone" if GONE.search(err) else "unknown"), err


def busy(url):
    """자막 작업(make_subs.sh·yt-dlp)이 이 영상을 쓰고 있나."""
    m = re.search(r"(?:v=|youtu\.be/|shorts/)([\w-]{11})|(BV\w{10})", url)
    if not m:
        return False
    ps = subprocess.run(["ps", "-axww", "-o", "command="], capture_output=True, text=True, errors="replace").stdout
    return any((m[1] or m[2]) in l and re.search(r"make_subs|batch\.sh|yt-dlp|fetch_bili", l) for l in ps.splitlines())


def guard(path, url):
    if jobs.get(path, {}).get("state") in ("wait", "run"):
        raise ValueError("이 영상을 받는 중입니다")
    if busy(url):
        raise ValueError("다른 작업이 이 영상을 쓰고 있습니다. 끝난 뒤에 하세요")


def check(store, path):
    d, url = folder(store, path), link(store, path)
    guard(path, url)
    n = size(d)
    if not n:
        raise ValueError("지울 영상이 없습니다")
    state, why = online(url)
    c = {"size": n, "url": url, "online": state, "why": why, "edited": is_edited(store, path),
         "watched": bool(store.one("select 1 from watched where work=?", path))}
    c["safe"] = state == "ok" and not c["edited"]
    checks[path] = dict(c, ts=time.time())
    return c


def delete(store, path, force=False):
    d = folder(store, path)
    with lock:
        c = checks.get(path)
        if not c or time.time() - c["ts"] > 600:
            raise ValueError("확인한 지 오래됐습니다. 취소하고 다시 누르세요")
        if not c["safe"] and not force:
            raise ValueError("다시 받지 못할 수 있는 영상입니다")
        guard(path, c["url"])
        n, p = size(d), os.path.join(d, "video.mp4")
        if not n:
            raise ValueError("지울 영상이 없습니다")
        vid = os.path.getsize(p) if os.path.exists(p) else 0
        # 링크를 먼저 적고 나서 지운다
        store.run("insert or replace into video values(?,?,?,?,?,?,?,?)", path, c["url"], meta(d).get("title") or "",
                  probe(p)[0] if vid else 0, vid, int(c["edited"]), c["online"], time.time())
        for f in FILES:
            if os.path.exists(os.path.join(d, f)):
                os.remove(os.path.join(d, f))
        checks.pop(path)
        jobs.pop(path, None)
    return {"freed": n, "free": free()}


def parts(d):
    g = os.path.join(glob.escape(d), NEW)
    out = 0
    for p in glob.glob(g + "*") + glob.glob(os.path.join(g + ".bili", "*")):
        try:
            out += os.path.getsize(p) if os.path.isfile(p) else 0
        except OSError:                 # 합친 뒤 지워지는 조각
            pass
    return out


def command(url, out):
    if "bilibili.com" in url:
        return [os.path.join(S.ROOT, "scripts", "fetch_bili.sh"), url, out]
    # 화질 고르는 규칙은 scripts/make_subs.sh 와 같게 둔다
    return [os.path.join(VENV, "yt-dlp"), "--no-warnings", "--no-progress", "--no-playlist", "--retries", "30", "--fragment-retries", "50",
            "--continue", "--ffmpeg-location", ffmpeg(), "-S", "res:1080", "-f", "bv*+ba/b", "--merge-output-format", "mp4", "-o", out, "--", url]


def fetch(store, path):
    d, url = folder(store, path), link(store, path)
    with lock:
        guard(path, url)
        if os.path.exists(os.path.join(d, "video.mp4")):
            raise ValueError("영상이 이미 있습니다")
        if not url:
            raise ValueError("저장된 링크가 없습니다")
        if is_edited(store, path):
            raise ValueError("편집한 영상이라 링크로는 자막과 맞는 영상을 받을 수 없습니다")
        old = saved(store, path)
        want = old.get("size") or 0
        need = 2 * want + 2 * 10**9     # 영상과 소리를 합칠 때 잠깐 두 배가 든다
        if free() < need:
            raise ValueError(f"남은 공간이 모자랍니다 ({need / 1e9:.0f}GB 필요, {free() / 1e9:.0f}GB 남음)")
        jobs[path] = {"state": "wait", "want": want, "error": ""}
    dur = old.get("dur") or meta(d).get("duration") or 0
    threading.Thread(target=run, args=(path, d, url, dur), daemon=True).start()
    return {}


def run(path, d, url, dur):
    j, new, final = jobs[path], os.path.join(d, NEW + ".mp4"), os.path.join(d, "video.mp4")
    with fetching:
        j["state"] = "run"
        try:
            for wait in RETRY:          # 유튜브는 가끔 403 을 준다. 다시 하면 이어서 받는다 (make_subs.sh 와 같게)
                r = subprocess.run(command(url, new), cwd=d, capture_output=True, text=True, errors="replace", env=env())
                if not r.returncode or not wait:
                    break
                time.sleep(wait)
            if r.returncode or not os.path.exists(new):
                raise RuntimeError(((r.stderr.strip() or r.stdout.strip()).splitlines() or ["알 수 없는 오류"])[-1][:300])
            got = probe(new)[0]
            if dur and abs(got - dur) > 3:
                raise RuntimeError(f"받은 영상의 길이가 다릅니다 ({got:.0f}초, 전에는 {dur:.0f}초). {NEW}.mp4 로 남겨 두었습니다")
            if os.path.exists(final):
                raise RuntimeError(f"그사이 video.mp4 가 생겼습니다. 받은 것은 {NEW}.mp4 로 남겨 두었습니다")
            os.rename(new, final)
            j["state"] = "done"
        except Exception as x:
            traceback.print_exc()
            j.update(error=str(x), state="fail")


def status():
    return {p: {"state": j["state"], "error": j["error"], "got": parts(os.path.join(S.ROOT, p)), "want": j["want"]} for p, j in list(jobs.items())}
