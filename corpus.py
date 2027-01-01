"""자막 폴더 → data/index.db. 바뀐 폴더만 다시 읽는다."""
import collections, html, json, os, re, sqlite3, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
import subs

HZ = r"[㐀-䶿一-鿿]"
VER = "3"   # 색인 형식이 바뀌면 올린다
NOTE_FILES = ("study_notes.html", "study_notes.md", "어휘_문장구조.md")
SCHEMA = """
create table if not exists works(id integer primary key, path text unique, title text, url text, stamp text, nlines int, dur real, made real);
create table if not exists lines(work int, n int, start real, zh text, hg text, py text, ko text, toks text, primary key(work,n));
create table if not exists wc(w text, work int, n int, first int, primary key(w,work)) without rowid;
create table if not exists wt(w text primary key, n int, works int) without rowid;
create table if not exists cc(c text, work int, n int, primary key(c,work)) without rowid;
create table if not exists notes(w text, work int, py text, ko text, primary key(w,work)) without rowid;
create table if not exists names(w text, work int, ko text, primary key(w,work)) without rowid;
create index if not exists wcw on wc(work);
"""


def find(root):
    out = []
    for d, sub, files in os.walk(root):
        rel = os.path.relpath(d, root)
        sub[:] = sorted(s for s in sub if not s.startswith((".", "_")) and s not in ("frames", "data", "scripts", "china", "docs", "logs", "skill"))
        if "zh.srt" in files and "ko.srt" in files:
            out.append(rel)
    return sorted(out)


def stamp(d):
    s = [VER]
    for f in ("zh.srt", "ko.srt", "zh_pinyin.srt", "glossary.tsv", "meta.json") + NOTE_FILES:
        p = os.path.join(d, f)
        s.append(str(os.stat(p).st_mtime_ns) if os.path.exists(p) else "-")
    return "|".join(s)


def made(d):
    """작품을 처음 만든 시각 = 영상 정보를 받은 파일의 생성일 (자막을 고쳐도 안 바뀐다)."""
    ts = [os.stat(p) for p in (os.path.join(d, f) for f in ("meta.json", "zh.srt")) if os.path.exists(p)]
    return min(getattr(s, "st_birthtime", s.st_mtime) for s in ts)


def note_rows(d):
    """노트 표의 (단어, 병음, 뜻). 표현 표는 '실제 의미' 열을 쓴다."""
    out = {}
    for f in NOTE_FILES:
        p = os.path.join(d, f)
        if not os.path.exists(p):
            continue
        t = open(p, encoding="utf-8").read()
        rows = []
        if f.endswith(".html"):
            for r in re.findall(r"<tr>(.*?)</tr>", t, re.S):
                rows.append([html.unescape(re.sub(r"<[^>]+>", "", c)).strip() for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", r, re.S)])
        else:
            for l in t.splitlines():
                rows.append([c.strip().replace("**", "") for c in l.strip().strip("|").split("|")] if l.startswith("|") else [])
        head = None
        for r in rows:
            if not r:
                head = None; continue
            if r[0] in ("한자", "단어", "표현"):
                head = r; continue
            if not head or len(r) != len(head):
                continue
            w = clean(r[0])
            col = lambda *ks: next((r[i] for i, h in enumerate(head) if h.startswith(ks)), "")
            if w:
                out.setdefault(w, (col("병음"), col("실제 의미", "뜻", "의미")))
    return out


def clean(w):
    """표의 첫 칸 → 단어. 괄호·줄임표·기호를 뺀다 (화면 쪽 app.js 의 wordOf 와 같은 규칙)."""
    w = re.sub(r"[（(].*?[）)]", "", w)
    w = re.split(r"[/／、,，]", w)[0]
    return "".join(re.findall(HZ, w))


def glossary(d):
    p = os.path.join(d, "glossary.tsv")
    if not os.path.exists(p):
        return {}
    return dict(l.rstrip("\n").split("\t")[:2] for l in open(p, encoding="utf-8") if "\t" in l and not l.startswith("#"))


def totals(db):
    """단어별 전체 횟수 wt. wc 를 바꾼 트랜잭션 안에서 부른다 (화면마다 wc 33만 줄을 다시 합치지 않게)."""
    db.execute("delete from wt")
    db.execute("insert into wt select w,sum(n),count(*) from wc group by w")


def refresh(root, dbp, log=print):
    """색인을 최신으로. 바뀐 작품 수를 돌려준다."""
    db = sqlite3.connect(dbp)
    if db.execute("select 1 from sqlite_master where name='works'").fetchone() and "made" not in [r[1] for r in db.execute("pragma table_info(works)")]:
        db.execute("alter table works add column made real")
    if db.execute("select 1 from sqlite_master where name='lines'").fetchone() and "hg" not in [r[1] for r in db.execute("pragma table_info(lines)")]:
        db.execute("drop table lines")   # VER 도 올랐으니 아래에서 모두 다시 읽는다
    db.executescript(SCHEMA)
    if not db.execute("select 1 from wt limit 1").fetchone():   # wt 가 없던 때의 색인
        totals(db); db.commit()
    paths = find(root)
    old = {p: (i, s) for i, p, s in db.execute("select id,path,stamp from works")}
    gone = [old[p][0] for p in old if p not in paths]
    todo = [(p, st) for p in paths for st in [stamp(os.path.join(root, p))] if p not in old or old[p][1] != st]
    if not gone and not todo:
        db.close()
        return 0
    import jieba
    jieba.setLogLevel(60)
    for p in paths:
        d = os.path.join(root, p)
        for w in list(note_rows(d)) + list(glossary(d)):
            if re.fullmatch(HZ + "{2,4}", w):
                jieba.add_word(w)

    def wipe(i):
        for t in ("lines", "wc", "cc", "notes", "names"):
            db.execute(f"delete from {t} where work=?", (i,))
    for i in gone:
        wipe(i); db.execute("delete from works where id=?", (i,))
    if gone:
        totals(db)
    for p, st in todo:
        d = os.path.join(root, p)
        zh, ko = subs.read_cues(os.path.join(d, "zh.srt")), subs.read_cues(os.path.join(d, "ko.srt"))
        pyp = os.path.join(d, "zh_pinyin.srt")
        py = {round(s, 2): subs.split_pron(t) for s, _, t in subs.read_cues(pyp)} if os.path.exists(pyp) else {}
        kt = {round(s, 2): t.replace("\n", " ") for s, _, t in ko}
        try:
            meta = json.load(open(os.path.join(d, "meta.json"), encoding="utf-8"))
        except Exception:
            meta = {}
        i = old[p][0] if p in old else db.execute("insert into works(path) values(?)", (p,)).lastrowid
        wipe(i)
        W, C, first, rows = collections.Counter(), collections.Counter(), {}, []
        for n, (s, _, t) in enumerate(zh):
            t = t.replace("\n", " ")
            toks = list(jieba.cut(t))
            for w in toks:
                if re.fullmatch(HZ + "+", w):
                    W[w] += 1; first.setdefault(w, n)
            C.update(re.findall(HZ, t))
            rows.append((i, n, s, t, *py.get(round(s, 2), ("", "")), kt.get(round(s, 2), ""), "\t".join(toks)))
        db.executemany("insert into lines values(?,?,?,?,?,?,?,?)", rows)
        db.executemany("insert into wc values(?,?,?,?)", [(w, i, n, first[w]) for w, n in W.items()])
        db.executemany("insert into cc values(?,?,?)", [(c, i, n) for c, n in C.items()])
        db.executemany("insert into notes values(?,?,?,?)", [(w, i, a, b) for w, (a, b) in note_rows(d).items()])
        db.executemany("insert into names values(?,?,?)", [(w, i, k) for w, k in glossary(d).items()])
        db.execute("update works set title=?,url=?,stamp=?,nlines=?,dur=?,made=? where id=?",
                   (meta.get("title") or p, meta.get("webpage_url") or "", st, len(rows), zh[-1][1] if zh else 0, made(d), i))
        totals(db)
        db.commit()
        log(f"색인: {p} ({len(rows):,}줄)")
    db.commit(); db.close()
    return len(todo) + len(gone)
