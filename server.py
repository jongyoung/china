"""중국어 드라마 학습 화면. 표준 라이브러리 http.server + SQLite, 화면은 여기서 만들어 보낸다.

실행: ./study.sh              (http://127.0.0.1:8777, PORT·HOST 로 바꿈)
"""
import html, json, os, re, subprocess, sys, threading, time, traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

import adds, ai, sessions, store as S, thumb, video
from corpus import HZ, subs

HERE = os.path.dirname(os.path.abspath(__file__))
HOST, PORT = os.environ.get("HOST", "127.0.0.1"), int(os.environ.get("PORT", "8777"))
PAGE, LINES = 60, 150
VOCAB = "어휘_문장구조.md"
e = html.escape
store = None
ai_lock = threading.Lock()
lit_cv, lit_todo = threading.Condition(), set()   # 직역을 다시 맞출 단어 (None = 전부)
tried = set()


def name(path):
    """화면에 보이는 작품 이름: 한국어 제목이 있으면 그것, 없으면 폴더 이름."""
    k, _, season = path.partition("/")
    return " · ".join(x for x in (store.title(k)["ko"] or k.replace("_", " "), season.replace("_", " ")) if x)


def make_titles():
    """새 작품의 한국어 제목을 뒤에서 만든다. 실패하면 다음에 서버를 켤 때 다시 한다."""
    todo = {t["k"] for t in store.untitled()} - tried
    if todo:
        tried.update(todo)

        def go():
            with ai_lock:
                try:
                    ai.titles(store)
                except Exception:
                    traceback.print_exc()
        threading.Thread(target=go, daemon=True).start()


def relit(w=None):
    """'알아요'가 바뀐 단어가 나오는 편의 직역(ko_literal.srt·study.ass)을 뒤에서 다시 맞춘다."""
    with lit_cv:
        lit_todo.add(w)
        lit_cv.notify()


def relit_once():
    """쌓인 것을 한 번에 처리한다. 연달아 누르면 묶인다."""
    with lit_cv:
        while not lit_todo:
            lit_cv.wait()
        ws = set(lit_todo)
        lit_todo.clear()
    known = store.known()
    dirs = [os.path.join(S.ROOT, r["path"]) for r in store.q("select id,path from x.works order by made desc")
            if None in ws or any(w in store.text.get(r["id"], "") for w in ws)]
    if not dirs:
        return
    subprocess.run([sys.executable, os.path.join(HERE, "relit.py")], text=True, encoding="utf-8", check=True,
                   input=json.dumps({"dirs": dirs, "known": sorted(known)}))


def relit_loop():
    while True:
        try:
            relit_once()
        except Exception:
            traceback.print_exc()


def day(t):
    return time.strftime("%Y-%m-%d", time.localtime(t))


def page(title, body, cls="", here=""):
    nav = "".join(f'<a href="{u}"{" class=on" if u == here else ""}>{t}</a>' for u, t in
                  (("/", "작품"), ("/words", "모르는 단어"), ("/known", "아는 단어"), ("/history", "찾아본 글자"), ("/pron", "발음 표기")))
    ver = int(max(os.stat(os.path.join(HERE, "static", f)).st_mtime for f in ("app.js", "app.css")))
    return f"""<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(title)}</title><link rel="icon" href="data:,"><link rel="stylesheet" href="/static/app.css?{ver}"></head>
<body class="{cls}"><header><nav>{nav}</nav>
<form action="/search"><input name="q" type="search" placeholder="중국어·한국어 찾기" aria-label="찾기"></form>
<div class="fs"><button data-fs="-2" aria-label="글자 작게">가−</button><button data-fs="2" aria-label="글자 크게">가+</button></div></header>
<main>{body}</main><aside id="card" hidden aria-label="글자 설명"></aside><script src="/static/app.js?{ver}"></script></body></html>"""


def tok(text, toks=None):
    """중국어 문장을 단어 span 으로. 글자 단위로 나누는 것은 화면(app.js)이 한다."""
    import jieba
    return "".join(f'<span data-w="{e(w)}">{e(w)}</span>' if re.search(HZ, w) else e(w)
                   for w in (toks.split("\t") if toks is not None else jieba.cut(text)))


def zh(text, toks=None):
    return f'<span class="zh" lang="zh-CN">{tok(text, toks)}</span>'


def pron(r):
    """한글 발음, 그 아래 병음."""
    return (f'<div class="hg">{e(r["hg"])}</div>' if r["hg"] else "") + f'<div class="py">{e(r["py"])}</div>'


def line(r, title=False):
    t = subs.s2ts(r["start"])[:8]
    label = (e(name(r["path"])) + " · " if title else "") + t
    return (f'<li id="n{r["n"]}" data-work="{r["work"]}" data-n="{r["n"]}">{zh(r["zh"], r["toks"])} '
            f'<a class="t" href="/w/{r["work"]}?tab=script&amp;n={r["n"]}#n{r["n"]}">{label}</a>'
            f'{pron(r)}<div class="ko">{e(r["ko"])}</div></li>')


def level(v):
    return f'<div class="lv"><b class="t{v["t"]}">{v["name"]}</b> {v["text"]}</div>'


def level_bar(lv, **kw):
    """수준별로 골라 보기."""
    links = "".join(f'<a href="?{e(urlencode(dict(kw, lv=k)))}"{" class=on" if k == lv else ""}>{t}</a>' for k, t in {0: "전체", **S.TIERS}.items())
    return (f'<div class="tabs lvs">{links}</div><details class="sub"><summary>수준은 이렇게 나눕니다</summary><ul>'
            '<li><b>필수</b> — HSK 1~4급이거나 중국 초등 1~2학년 단어. 먼저 외울 것</li><li><b>중요</b> — HSK 5~6급이거나 초등 3~6학년 단어</li>'
            f'<li><b>심화</b> — HSK 7~9급이거나 중학 단어. 급하지 않음</li><li><b>드라마말</b> — 공식 목록에는 없지만 전체 자막 빈도 {S.DRAMA:,}위 안. 드라마를 보려면 필요</li>'
            '<li><b>목록 밖</b> — 어느 목록에도 없고 자주 나오지도 않음. 짧은 말이 붙은 것도 많음</li></ul>'
            '<p>학교 단계는 중국 《의무교육 상용어휘표(초안)》, 급수는 HSK 2025년 대강 기준입니다.</p></details>')


def word_table(words, work=None):
    known = store.known()
    out = []
    for w in words:
        b = store.brief(w, known)
        ex = store.example(w, work)
        sample = ""
        if ex:
            x = ex[0]
            sample = f'<div data-work="{x["work"]}" data-n="{x["n"]}">{zh(x["zh"], x["toks"])}</div><div class="ko">{e(x["ko"])}</div>'
        here = f'<td class="num">{store.here(w, work):,}</td>' if work else ""
        kr = '<span class="kr" title="한국어에서도 쓰는 한자어">韓</span>' if b["kr"] and len(w) > 1 else ""
        out.append(f'<tr data-word="{e(w)}"{" class=known" if b["known"] else ""}><td>{zh(w, w)}{pron(b)}{level(b["lv"])}</td>'
                   f'<td>{e(b["sino"])}{kr}<div class="sub">{e(b["trad"]) if b["trad"] != w else ""}</div></td>'
                   f'<td{" class=en" if b["src"] == "영어 사전" else ""}>{e(b["ko"])}</td>{here}'
                   f'<td class="num">{b["n"]:,}<div class="sub">{b["works"]}편</div></td><td class="ex">{sample}</td></tr>')
    h = "<th>이 편</th>" if work else ""
    return (f'<div class="tw"><table class="words"><thead><tr><th>단어</th><th>한자음</th><th>뜻</th>{h}<th>전체 횟수</th><th>예문</th></tr></thead>'
            f'<tbody>{"".join(out)}</tbody></table></div>')


def pager(total, off, size, **kw):
    if total <= size:
        return ""

    def link(o, t):
        return f'<a href="?{e(urlencode(dict(kw, off=o)))}">{t}</a>'
    return (f'<p class="pager">{link(max(0, off - size), "← 앞") if off else ""} {off + 1:,}–{min(total, off + size):,} / {total:,} '
            f'{link(off + size, "다음 →") if off + size < total else ""}</p>')


def seed_box():
    if len(store.known()) >= 100:
        return ""
    return ('<p class="box">아직 아는 단어가 적습니다. HSK 1~2급 단어를 한 번에 아는 것으로 표시하면 목록이 훨씬 짧아집니다. '
            '<button data-seed>HSK 1~2급 넣기</button></p>')


def gb(n):
    return f"{n / 1e9:.1f}GB"


def video_box(w):
    """영상 지우기·다시 받기 단추. 받는 중 표시는 화면(app.js)이 이어서 한다."""
    d = os.path.join(S.ROOT, w["path"])
    n, job, old = video.size(d), video.jobs.get(w["path"], {}), video.saved(store, w["path"])
    url = video.link(store, w["path"])
    a = f'<a href="{e(url)}" rel="noreferrer" target="_blank">영상 링크</a>' if url else ""
    if job.get("state") in ("wait", "run"):
        b = "<span data-job>받는 중…</span>"
    elif n:
        b = f"<button data-vcheck>영상 지우기 {gb(n)}</button>"
        if os.path.exists(os.path.join(d, "video.mp4")):
            a = f"<button data-vplay>▶ 영상 보기</button> {a}"
    elif not url:
        b = '<span class="sub">영상 없음</span>'
    elif video.is_edited(store, w["path"]):
        b = '<span class="sub">영상 없음 · 편집본이라 다시 못 받음</span>'
    else:
        b = f'<button data-vfetch>다시 받기{" " + gb(old["size"]) if old.get("size") else ""}</button>'
    return f'<div class="video" data-video="{e(w["path"])}">{a} {b}<div class="vmsg" role="status"></div></div>'


def thumb_box(w):
    """영상이 있는 편만. 옆에 같은 곳으로 가는 글자 링크가 있으므로 키보드·화면 낭독에서는 뺀다."""
    if not thumb.has(w["path"]):
        return ""
    return f'<a class="th" href="/w/{w["id"]}" tabindex="-1" aria-hidden="true"><img src="/thumb?{e(urlencode({"path": w["path"]}))}" alt="" loading="lazy"></a>'


def series_box(ws):
    """시즌이 여럿인 작품의 영상을 한 번에 지운다. 확인과 삭제는 화면이 편마다 부른다."""
    ns = [n for n in (video.size(os.path.join(S.ROOT, w["path"])) for w in ws) if n]
    if len(ws) < 2 or not ns:
        return ""
    return f'<div class="video" data-series><button data-scheck>시리즈 영상 전체 지우기 {len(ns)}편 {gb(sum(ns))}</button><div class="vmsg" role="status"></div></div>'


def folded(ws):
    """목록에서 제목만 보일 작품인가: 모든 편을 봤거나, 영상을 지워 하나도 남지 않았다. 다시 받는 중이면 진행이 보여야 하므로 아니다."""
    if any(video.jobs.get(w["path"], {}).get("state") in ("wait", "run") for w in ws):
        return False
    return (all(w["watched"] for w in ws)
            or not any(video.size(os.path.join(S.ROOT, w["path"])) for w in ws) and any(video.saved(store, w["path"]) for w in ws))


def next_box(ws):
    """다음 편 찾기: 묶음의 마지막 시즌에서 이어 찾는다."""
    w = next((w for w in reversed(ws) if S.season(w["path"])[0] != float("inf")), ws[-1])
    r = store.q("select ts from finder where work=?", w["path"])
    done = f'<button data-nattach>세션 열기</button> <span class="sub">{day(r[0]["ts"])} 에 찾음</span>' if r else ""
    return f'<div class="video" data-next="{e(w["path"])}"><button data-nfind>다음 편 찾기</button> {done}<div class="vmsg" role="status"></div></div>'


ADD = ('<section class="box" data-add><form id="add"><label for="links"><b>링크로 새 작품 만들기</b></label>'
       '<textarea id="links" rows="2" placeholder="유튜브·B站 영상 링크 (여러 개면 한 줄에 하나씩)" spellcheck="false"></textarea>'
       '<button>자막 만들기</button> <span class="sub">Claude Code 가 뒤에서 만듭니다. 이 화면은 닫아도 됩니다.</span></form>'
       '<div class="vmsg" role="status"></div><ul id="adds"></ul></section>')


# ---------- 화면 ----------
def home(q):
    store.refresh()
    make_titles()
    gs = store.groups()
    out = []
    for k, ws in gs:
        t = store.title(k)
        days = sorted(day(w["made"]) for w in ws)
        made = days[0] + (f" ~ {days[-1]}" if days[-1] != days[0] else "")
        rows = "".join(
            f'<li>{thumb_box(w)}<a href="/w/{w["id"]}">{e(w["path"].partition("/")[2].replace("_", " ") or "보기")}</a><span class="sub">{day(w["made"])}</span>'
            f'<span class="num">{w["nlines"]:,}줄</span><span class="num">아는 비율 {w["cover"]:.0%}<span class="bar"><i style="width:{w["cover"]:.0%}"></i></span></span>'
            f'<label><input type="checkbox" data-watched="{e(w["path"])}"{" checked" if w["watched"] else ""}> 봤음</label>{video_box(w)}</li>' for w in ws)
        head = e(t["ko"]) or zh(k.replace("_", " "))
        out.append(f'<section class="show"><details{"" if folded(ws) else " open"}><summary><h2>{head}</h2></summary>' + (f'<p class="orig">{zh(k.replace("_", " "))}</p>' if t["ko"] else "")
                   + (f'<p>{e(t["desc"])}</p>' if t["desc"] else "")
                   + f'<p class="sub">만든 날 {made}{f" · {len(ws)}편" if len(ws) > 1 else ""}</p><ul>{rows}</ul>{series_box(ws)}{next_box(ws)}</details></section>')
    total = sum(video.size(os.path.join(S.ROOT, w["path"])) for _, ws in gs for w in ws)
    return page("중국어 드라마 공부", f'<h1>작품 {len(gs)}개, {sum(len(ws) for _, ws in gs)}편</h1><p>아는 단어 <b>{len(store.known()):,}개</b>. 최근에 만든 작품이 위에 있습니다. '
                f'<b>아는 비율</b>은 대사에서 아는 단어가 차지하는 몫이고, 높을수록 보기 쉽습니다.</p><p>영상 파일 <b>{gb(total)}</b>, 디스크 남은 공간 <b>{gb(video.free())}</b>. '
                f'영상을 지워도 노트·어휘·대본과 아는 단어는 그대로입니다.</p>{ADD}{seed_box()}{"".join(out)}', here="/")


def notes_body(w, fname):
    t = open(os.path.join(S.ROOT, w["path"], fname), encoding="utf-8").read()
    if fname.endswith(".md"):
        t = subs.notes_html(t.replace("<br>", " ").replace("HSK 급수는 추정치입니다.", "HSK 급수는 2025년 대강 기준입니다."), w["title"])
    b = re.search(r"<main>(.*)</main>", t, re.S)[1]
    b = re.sub(r'<span class="zh" lang="zh-CN">([^<]+)</span>', lambda m: zh(html.unescape(m[1])), b)
    starts = {}
    for r in store.q("select n,start from x.lines where work=?", w["id"]):
        starts.setdefault(int(r["start"]), r["n"])

    def tc(m):
        n = starts.get(int(subs.ts2s(m[0])))
        return m[0] if n is None else f'<a data-tc="{n}" href="/w/{w["id"]}?tab=script&amp;n={n}#n{n}">{m[0]}</a>'
    parts = re.split(r"(<[^>]+>)", b)
    for k in range(0, len(parts), 2):
        parts[k] = re.sub(r"\b\d\d:\d\d:\d\d\b", tc, parts[k])
    return f'<div class="notes" data-work="{w["id"]}">{"".join(parts)}</div>'


def work(q, i):
    store.refresh()
    w = store.work(i)
    if not w:
        return None
    exists = lambda f: os.path.exists(os.path.join(S.ROOT, w["path"], f))
    has = {"notes": next((f for f in ("study_notes.html", "study_notes.md") if exists(f)), ""), "vocab": VOCAB if exists(VOCAB) else ""}
    tabs = [(t, n) for t, n in (("notes", "학습 노트"), ("vocab", "어휘·문장구조"), ("new", "모르는 단어"), ("script", "대본")) if has.get(t, True)]
    tab = q.get("tab") if q.get("tab") in dict(tabs) else tabs[0][0]
    off = num(q, "off")
    if tab in has:
        body = '<p class="tools" id="hidebar"></p>' + notes_body(w, has[tab])
    elif tab == "new":
        lv = num(q, "lv")
        ws, total = store.new_words(i, PAGE, off, lv)
        body = (f"<p>이 편에 나오는 모르는 단어 <b>{total:,}개</b>, 전체 자막에서 자주 쓰이는 순입니다. 위에서부터 익히면 다른 편에도 바로 도움이 됩니다.</p>"
                + seed_box() + level_bar(lv, tab="new") + word_table(ws, i) + pager(total, off, PAGE, tab="new", lv=lv))
    else:
        if "n" in q:
            off = num(q, "n") // LINES * LINES
        rows = store.q("select l.*, ? path from x.lines l where work=? and n>=? and n<? order by n", w["path"], i, off, off + LINES)
        pg = pager(w["nlines"], off, LINES, tab="script")
        body = f'{pg}<ol class="script">{"".join(line(r) for r in rows)}</ol>{pg}'
    bar = "".join(f'<a href="?tab={t}"{" class=on" if t == tab else ""}>{n}</a>' for t, n in tabs)
    return page(name(w["path"]), f'<p class="crumb"><span id="work">{e(name(w["path"]))}</span> · 만든 날 {day(w["made"])}</p>{video_box(w)}<div class="tabs">{bar}</div>{body}')


def words(q):
    off = num(q, "off")
    lv = num(q, "lv")
    ws, total = store.new_words(None, PAGE, off, lv)
    return page("모르는 단어", f"<h1>모르는 단어</h1><p>전체 자막에서 자주 나오는 순 {total:,}개. 아는 것을 표시하면 모든 편에서 빠집니다.</p>"
                + seed_box() + level_bar(lv) + word_table(ws) + pager(total, off, PAGE, lv=lv), here="/words")


def known(q):
    off = num(q, "off")
    total = len(store.known())
    ws = [r["w"] for r in store.q("select w from known order by ts desc, rowid desc limit ? offset ?", PAGE, off)]
    return page("아는 단어", f"<h1>아는 단어 {total:,}개</h1><p>최근 표시한 순. 잘못 표시했으면 ‘✓ 아는 단어’를 다시 눌러 되돌립니다.</p>"
                + seed_box() + (word_table(ws) if ws else "") + pager(total, off, PAGE), cls="showknown", here="/known")


def history(q):
    rows = store.q("select k,count(*) c,max(ts) t from seen where kind='char' group by k order by c desc,t desc limit 300")
    li = "".join(f'<tr><td>{zh(r["k"], r["k"])}</td><td>{e(store.hun_line(r["k"]))}</td>'
                 f'<td class="num">{r["c"]}번</td><td class="num">{day(r["t"])}</td></tr>' for r in rows)
    table = f'<div class="tw"><table><thead><tr><th>글자</th><th>훈음</th><th>찾은 횟수</th><th>마지막</th></tr></thead><tbody>{li}</tbody></table></div>'
    return page("찾아본 글자", '<h1>찾아본 글자</h1><p>여러 번 찾은 글자가 위에 있습니다. 자꾸 잊는 글자이니 여기부터 복습하면 좋습니다.</p>'
                + (table if li else "<p>아직 없습니다. 문장에서 글자를 눌러 보세요.</p>"), here="/history")


def search(q):
    s, off = q.get("q", "").strip(), num(q, "off")
    rows, total = [], 0
    if s:
        like = "%" + re.sub(r"([%_\\])", r"\\\1", s) + "%"
        cond = "from x.lines l join x.works k on k.id=l.work where zh like ? escape '\\' or ko like ? escape '\\'"
        total = store.one("select count(*) " + cond, like, like)
        rows = store.q("select l.*,k.path " + cond + " order by l.work,l.n limit 50 offset ?", like, like, off)
    return page(f"찾기 {s}", f'<h1>“{e(s)}” {total:,}줄</h1><ol class="script">{"".join(line(r, True) for r in rows)}</ol>' + pager(total, off, 50, q=s))


def rules(q):
    """한글 발음 표기 규칙 (정본은 상위 리포의 문서)."""
    t = open(os.path.join(HERE, "..", "docs", "한글발음_표기규칙.md"), encoding="utf-8").read()
    return page("발음 표기", '<div class="doc">' + re.search(r"<main>(.*)</main>", subs.notes_html(t, ""), re.S)[1] + "</div>", here="/pron")


def num(q, k):
    v = q.get(k, "")
    return int(v) if re.fullmatch(r"[0-9]{1,9}", v) else 0


# ---------- API ----------
def ctx(q):
    return (num(q, "work") or None, num(q, "n") if "n" in q else None)


def api_char(q):
    c = q.get("c", "")
    if not re.fullmatch(HZ, c):
        raise ValueError("한자 한 글자가 아닙니다")
    work, n = ctx(q)
    i = num(q, "i") if "i" in q else None
    if work in store.text and n is not None and i is None:   # 노트의 타임코드는 초 단위라 근처 줄에서 찾는다
        rows = store.text[work].split("\n")
        near = sorted(range(max(0, n - 3), min(len(rows), n + 8)), key=lambda m: abs(m - n))
        n = next((m for m in near if c in rows[m]), None)
        i = rows[n].index(c) if n is not None else None
    d = store.char(c)
    d["nth"] = store.nth(c, work, n, i)
    d["seen"] = store.touch("char", c, work, n)
    return d


def api_word(q):
    w = q.get("w", "")
    if not re.search(HZ, w) or len(w) > 30:
        raise ValueError("단어가 아닙니다")
    d = store.word(w, *ctx(q))
    for x in d["examples"]:
        x["name"], x["t"] = name(x["path"]), subs.s2ts(x["start"])[:8]
    return d


def post_counts(b):
    k = store.known()
    return {w: store.brief(w, k) for w in b["words"][:400] if isinstance(w, str) and re.search(HZ, w)}


def post_known(b):
    w = str(b["w"])
    if not re.search(HZ, w) or len(w) > 30:
        raise ValueError("단어가 아닙니다")
    if b["on"]:
        store.run("insert or ignore into known values(?,?,?)", w, time.time(), str(b.get("work") or ""))
    else:
        store.run("delete from known where w=?", w)
    relit(w)
    return {"known": len(store.known())}


def post_watched(b):
    if b["on"]:
        store.run("insert or ignore into watched values(?,?)", str(b["path"]), time.time())
    else:
        store.run("delete from watched where work=?", str(b["path"]))
    return {}


def api_video_check(q):
    return video.check(store, q["path"])


def api_video_jobs(q):
    return video.status()


def post_video_delete(b):
    return video.delete(store, str(b["path"]), b.get("force") is True)


def post_video_play(b):
    return video.play(store, str(b["path"]))


def post_video_fetch(b):
    return video.fetch(store, str(b["path"]))


def post_next_find(b):
    return sessions.launch(store, str(b["path"]), name(str(b["path"])))


def post_next_open(b):
    return sessions.attach(store, str(b["path"]))


def api_add_list(q):
    out = adds.status(store)
    if any(x["state"] == "done" and not store.one("select 1 from x.works where path=?", x["path"]) for x in out):
        store.refresh()
    for x in out:
        x["work"] = store.one("select id from x.works where path=?", x["path"])
        x["name"] = name(x["path"]) if x["path"] else x["vid"]
    return out


def post_add_start(b):
    d = adds.start(store, str(b["text"]))
    d["have"] = [{"name": name(x["path"]), "work": store.one("select id from x.works where path=?", x["path"])} for x in d["have"]]
    return d


def post_add_open(b):
    return adds.attach(store, str(b["vid"]))


def post_seed(b):
    for l in open(os.path.join(HERE, "..", "data", "hsk12.txt"), encoding="utf-8"):
        if l.strip() and not l.startswith("#"):
            store.run("insert or ignore into known values(?,0,'hsk12')", l.strip())
    relit()
    return {"known": len(store.known())}


def post_explain(b):
    kind, k = b["kind"], str(b["k"])
    if kind not in ("char", "word") or not re.search(HZ, k) or len(k) > 30:
        raise ValueError("잘못된 요청")
    with ai_lock:
        got = store.ai_get(kind, k) or ai.make(store, kind, [k]).get(k)
    if not got:
        raise RuntimeError("풀이를 받지 못했습니다")
    return got


PAGES = {"/": home, "/words": words, "/known": known, "/history": history, "/search": search, "/pron": rules}
GETS = {"/api/char": api_char, "/api/word": api_word, "/api/video/check": api_video_check, "/api/video/jobs": api_video_jobs,
        "/api/add/list": api_add_list}
POSTS = {"/api/counts": post_counts, "/api/known": post_known, "/api/watched": post_watched, "/api/seed": post_seed, "/api/explain": post_explain,
         "/api/video/delete": post_video_delete, "/api/video/fetch": post_video_fetch, "/api/video/play": post_video_play,
         "/api/next/find": post_next_find, "/api/next/open": post_next_open,
         "/api/add/start": post_add_start, "/api/add/open": post_add_open}
LOCAL = ("/api/video/", "/api/next/", "/api/add/")   # 파일을 지우거나 영상·세션을 여는 일은 이 맥에서만
STATIC = {"/static/app.js": "text/javascript", "/static/app.css": "text/css"}


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def out(self, code, body, ctype="text/html", age=0):
        b = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", f"max-age={age}" if age else "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(b)

    def js(self, code, obj):
        self.out(code, json.dumps(obj, ensure_ascii=False), "application/json")

    def local(self):
        return self.client_address[0] == "127.0.0.1" and self.headers.get("Host", "").split(":")[0] in ("127.0.0.1", "localhost")

    def guard(self, fn):
        # 다른 웹사이트가 이 주소를 부르지 못하게 (DNS rebinding)
        if HOST == "127.0.0.1" and self.headers.get("Host", "").split(":")[0] not in ("127.0.0.1", "localhost"):
            return self.out(403, "forbidden")
        try:
            fn()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except (ValueError, KeyError, TypeError) as x:
            traceback.print_exc()
            self.js(400, {"error": str(x)})
        except Exception as x:
            traceback.print_exc()
            self.js(500, {"error": str(x)[:300]})

    def do_GET(self):
        u = urlsplit(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}

        def go():
            m = re.fullmatch(r"/w/([0-9]{1,9})", u.path)
            if u.path in PAGES:
                self.out(200, PAGES[u.path](q))
            elif m:
                b = work(q, int(m[1]))
                self.out(200 if b else 404, b or page("없음", "<h1>없는 작품입니다</h1>"))
            elif u.path in GETS:
                self.js(200, GETS[u.path](q))
            elif u.path in STATIC:
                self.out(200, open(HERE + u.path, "rb").read(), STATIC[u.path], age=31536000)
            elif u.path == "/thumb":
                t = thumb.get(store, q["path"])
                self.out(200 if t else 404, t[0] if t else "", "image/jpeg", age=86400 if t and t[1] else 0)
            else:
                self.out(404, page("없음", "<h1>없는 화면입니다</h1>"))
        self.guard(go)
    do_HEAD = do_GET

    def do_POST(self):
        raw = self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 1 << 20))

        def go():
            # JSON 만 받는다: 다른 사이트의 form 전송은 이 헤더를 붙일 수 없다
            if self.path.startswith(LOCAL) and not self.local():
                return self.js(403, {"error": "이 맥에서 연 화면에서만 할 수 있습니다"})
            if self.headers.get("Content-Type", "").split(";")[0] != "application/json" or self.path not in POSTS:
                return self.js(400, {"error": "잘못된 요청"})
            self.js(200, POSTS[self.path](json.loads(raw)))
        self.guard(go)

    def log_message(self, *a):
        pass


def main():
    global store
    store = S.Store()
    store.refresh()
    srv = ThreadingHTTPServer((HOST, PORT), H)
    srv.daemon_threads = True
    relit()   # 꺼져 있던 동안 새로 생긴 편까지 맞춘다
    threading.Thread(target=relit_loop, daemon=True).start()
    print(f"http://{HOST}:{PORT}  (끝내기 Ctrl+C)", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
