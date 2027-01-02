"""데이터 접근. dict.db·level.db·index.db 는 언제든 다시 만들 수 있고, user.db(아는 단어·조회 기록·AI 풀이)만 원본이다."""
import collections, datetime, glob, json, os, re, sqlite3, threading, time

import corpus, dicts
from corpus import HZ, subs

hangul = subs.hangul   # ../scripts/hangul.py

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.environ.get("ZH_ROOT") or os.path.join(HERE, ".."))   # 자막 작품들이 있는 곳
DATA = os.path.abspath(os.environ.get("ZH_DATA") or os.path.join(HERE, "data"))
USER = """
create table if not exists known(w text primary key, ts real, work text);
create table if not exists seen(kind text, k text, ts real, work text, n int);
create index if not exists seen_k on seen(kind,k);
create table if not exists watched(work text primary key, ts real);
create table if not exists video(work text primary key, url text, title text, dur real, size int, edited int, online text, ts real);
create table if not exists adds(vid text primary key, url text, sid text, ts real);
create table if not exists finder(work text primary key, sid text, mode text, ts real);
create table if not exists ai(kind text, k text, body text, model text, ts real, primary key(kind,k));
"""
# 부수 변형 → 훈음을 찾을 본글자
RAD = dict(zip("扌氵亻忄讠饣钅纟艹辶犭礻衤刂灬攵爫罒冫丬⺮疒宀冖彳彡勹囗廴夂卩亠厂广阝⺼",
               "手水人心言食金糸艸辵犬示衣刀火攴爪网冰爿竹疒宀冖彳彡勹囗廴夂卩亠厂广阜肉"))

SCHOOL = {1: "초등 1~2학년", 2: "초등 3~4학년", 3: "초등 5~6학년", 4: "중학"}
TIERS = {1: "필수", 2: "중요", 3: "심화", 4: "드라마말", 5: "목록 밖"}
DRAMA = 1000   # 공식 목록에 없어도 전체 빈도가 이 안이면 '드라마말'


def hsk_name(h):
    return "HSK\u00a07~9급" if h == 7 else f"HSK\u00a0{h}급"   # 줄이 가운데서 안 끊기게


def season(path):
    """시즌 번호순 (01 → 01_빠진부분 → 01.5 → 02), 번호 없는 것은 맨 뒤."""
    m = re.search(r"/시즌(\d+(?:\.\d+)?)", path)
    return (float(m[1]) if m else float("inf"), path)


class Store:
    def __init__(self):
        os.makedirs(DATA, exist_ok=True)
        self.dictp, self.idxp, self.userp = (os.path.join(DATA, x) for x in ("dict.db", "index.db", "user.db"))
        self.loc, self.lock = threading.local(), threading.Lock()
        if not os.path.exists(self.dictp):
            dicts.build(self.dictp, os.path.join(DATA, "src"))
        self.levelp = os.path.join(DATA, "level.db")
        if not os.path.exists(self.levelp):
            dicts.build_levels(self.levelp, os.path.join(DATA, "src"))
        db = sqlite3.connect(self.userp)
        db.executescript(USER); db.close()
        db = sqlite3.connect(self.dictp, timeout=30)
        db.execute("create index if not exists i5 on ce(t)"); db.close()   # 이 색인이 없던 때 만든 사전
        self.backup()
        self.text = {}

    def backup(self):
        """하루 한 벌, 최근 14벌."""
        d = os.path.join(DATA, "backup")
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, f"user-{datetime.date.today()}.db")
        if not os.path.exists(p):
            a, b = sqlite3.connect(self.userp), sqlite3.connect(p)
            a.backup(b); a.close(); b.close()
        for old in sorted(glob.glob(os.path.join(d, "user-*.db")))[:-14]:
            os.remove(old)

    @property
    def db(self):
        c = getattr(self.loc, "db", None)
        if c is None:
            c = self.loc.db = sqlite3.connect(self.userp, timeout=30)
            c.execute("pragma journal_mode=wal")
            c.execute("attach ? as d", (self.dictp,))
            c.execute("attach ? as x", (self.idxp,))
            c.execute("attach ? as l", (self.levelp,))
            c.row_factory = sqlite3.Row
        return c

    def q(self, sql, *a):
        return self.db.execute(sql, a).fetchall()

    def one(self, sql, *a):
        r = self.db.execute(sql, a).fetchone()
        return r[0] if r else None

    def run(self, sql, *a):
        with self.db:
            self.db.execute(sql, a)

    def refresh(self):
        with self.lock:
            n = corpus.refresh(ROOT, self.idxp)
            if n or not self.text:
                t = collections.defaultdict(list)
                for r in self.q("select work,zh from x.lines order by work,n"):
                    t[r["work"]].append(r["zh"])
                self.text = {k: "\n".join(v) for k, v in t.items()}
                self.rank = {r["w"]: i for i, r in enumerate(self.q("select w from x.wt order by n desc, w"), 1)}
                self.crank = {r["c"]: i for i, r in enumerate(self.q("select c from x.cc group by c order by sum(n) desc"), 1)}

                self.drama = {r["w"] for r in self.q("select distinct s w from d.ce where substr(py,1,1)=lower(substr(py,1,1)) and s not in (select w from l.wl)")
                              if self.rank.get(r["w"], DRAMA + 1) <= DRAMA}

    # ---------- 수준 ----------
    def char_level(self, c):
        """{t: 1 초등 · 2 중학 · 9 밖, text}"""
        r = self.q("select school,hsk from l.cl where c=?", c)
        s, h = (r[0]["school"], r[0]["hsk"]) if r else (9, 9)
        return {"t": s, "name": {1: "초등", 2: "중학"}.get(s, "상용 밖"),
                "text": {1: "초등 상용자 2,500자", 2: "중학 상용자 1,000자"}.get(s, "학교 상용자 3,500자 밖") + (f" · {hsk_name(h)} 글자" if h < 9 else " · HSK 글자 밖")}

    def level(self, w):
        """단어 수준. 공식 목록에 없으면 어떤 글자로 된 말인지 알려 준다."""
        r, h = self.q("select * from l.wl where w=?", w), 9
        if r:
            h = r[0]["hsk"]
            t = r[0]["tier"]
            text = " · ".join(x for x in (SCHOOL.get(r[0]["school"]), hsk_name(h) if h < 9 else "") if x)
        else:
            t = 4 if w in self.drama else 5
            worst = max((self.char_level(c)["t"] for c in re.findall(HZ, w)), default=9)
            text = {1: "글자는 모두 초등", 2: "중학 글자 포함"}.get(worst, "상용 밖 글자 포함")
        return {"t": t, "name": TIERS[t], "text": text, "hsk": {7: "7~9", 9: "급외"}.get(h, str(h))}

    # ---------- 작품 ----------
    def works(self):
        known = self.known()
        names = {r["w"] for r in self.q("select distinct w from x.names where w not in (select s from d.ce)")}
        tot, ok = collections.Counter(), collections.Counter()
        for r in self.q("select work,w,n from x.wc"):
            if r["w"] not in names:
                tot[r["work"]] += r["n"]
                if r["w"] in known:
                    ok[r["work"]] += r["n"]
        seen = {r["work"] for r in self.q("select work from watched")}
        return [dict(r, cover=ok[r["id"]] / max(1, tot[r["id"]]), watched=r["path"] in seen)
                for r in self.q("select * from x.works order by path")]

    def groups(self):
        """시즌을 작품으로 묶는다 (첫 폴더 이름 기준). 최근에 만든 작품이 먼저."""
        g = {}
        for w in self.works():
            g.setdefault(w["path"].split("/")[0], []).append(w)
        for ws in g.values():
            ws.sort(key=lambda w: season(w["path"]))
        return sorted(g.items(), key=lambda kv: -max(w["made"] for w in kv[1]))

    def title(self, key):
        return self.ai_get("title", key) or {"ko": "", "desc": ""}

    def untitled(self):
        out, have = [], self.ai_keys("title")
        for r in self.q("select path,title from x.works order by path"):
            k = r["path"].split("/")[0]
            if k in have:
                continue
            have.add(k)
            f = next((p for p in (os.path.join(ROOT, r["path"], n) for n in corpus.NOTE_FILES) if os.path.exists(p)), None)
            t = re.sub(r"<style>.*?</style>|<[^>]+>", " ", open(f, encoding="utf-8").read(), flags=re.S) if f else ""
            i = max(t.rfind("영상 개요", 0, 3000), 0)
            out.append({"k": k, "영상 제목": r["title"], "메모": re.sub(r"\s+", " ", t[i:i + 1200])})
        return out

    def work(self, i):
        r = self.q("select * from x.works where id=?", i)
        return dict(r[0]) if r else None

    def known(self):
        return {r["w"] for r in self.q("select w from known")}

    # ---------- 빈도 ----------
    def count(self, w):
        """{n: 전체 횟수, works: 나온 편 수}. 단어로 끊긴 횟수를 세고, 한 단어로 안 끊기는 표현은 글자 그대로 찾는다."""
        r = self.q("select n,works from x.wt where w=?", w)
        if r:
            return dict(r[0])
        ns = [t.count(w) for t in self.text.values()]
        return {"n": sum(ns), "works": sum(1 for n in ns if n)}

    # ---------- 뜻·한자음 ----------
    def forms(self, c):
        """간체 → 한국에서 쓰는 정자들."""
        t = self.one("select trad from d.ch where c=?", c)
        return list(t) if t else [c]

    def huneum(self, c):
        out = [{"eum": r["eum"], "hun": r["hun"]} for r in self.q("select eum,hun from d.hun where h=?", c)]
        return [x for x in out if x["hun"]] or out

    def eum(self, c):
        """글자의 대표 소리: 한국 한자어에서 가장 많이 쓰는 것 (行 행·항 → 행). 두음법칙을 입기 전 소리로 (료, 량)."""
        es = list(dict.fromkeys(x["eum"] for x in self.huneum(c)))
        if len(es) < 2:
            return es[0] if es else ""
        n = collections.Counter()
        for r in self.q("select h,r,f from d.kwc where c=? and length(h)=length(r)", c):
            n[r["r"][r["h"].index(c)]] += r["f"]
        best = max(es, key=lambda x: n[x])
        first, rest = divmod(ord(best) - 0xAC00, 588)   # 초성, 나머지 (ㄴ=2 ㄹ=5 ㅇ=11)
        for i in {11: (5, 2), 2: (5,)}.get(first, ()):
            if chr(0xAC00 + i * 588 + rest) in es:
                return chr(0xAC00 + i * 588 + rest)
        return best

    def entries(self, w):
        rows = [dict(r) for r in self.q("select t,py,en from d.ce where s=?", w)]
        low = [r for r in rows if not r["py"][:1].isupper() and not r["en"].startswith(("variant of", "old variant"))]
        return low or rows

    def std(self, t):
        return "".join(self.one("select k from d.form where c=?", c) or c for c in t)

    def sino(self, w, entries=None):
        """(정자, 한자음, 한국어에서도 쓰는 말인가)"""
        ts = [self.std(e["t"]) for e in (self.entries(w) if entries is None else entries)]
        ts += [e["t"] for e in entries or []]
        if len(w) == 1:   # 한 글자는 옥편 소리 그대로 (了 료, 两 량)
            for t in ts + self.forms(w):
                r = self.eum(t)
                if r:
                    return t, r, False
        for t in ts:
            r = self.q("select r,f from d.kw where h=? order by f desc", t)
            if r and r[0]["f"]:
                return t, r[0]["r"], True
        import hanja   # 빈도 0 인 표제어에는 북한식 소리(련접)가 섞여 있어 두음법칙을 적용한 글자별 소리를 쓴다
        if ts:
            return ts[0], hanja.translate(ts[0], "substitution"), False
        import opencc
        if not hasattr(self, "cc"):
            self.cc = opencc.OpenCC("s2t")
        t = self.std(self.cc.convert(w))
        return t, hanja.translate(t, "substitution"), False

    def ai_get(self, kind, k):
        b = self.one("select body from ai where kind=? and k=?", kind, k)
        return json.loads(b) if b else None

    def ai_keys(self, kind):
        return {r["k"] for r in self.q("select k from ai where kind=?", kind)}

    def blank_listed(self):
        """공식 목록에 있는데 AI 가 토막으로 보고 뜻을 비워 둔 단어. 다시 만든다."""
        return {r["k"] for r in self.q("select k from ai where kind='word' and body like '{\"ko\": \"\",%' and k in (select w from l.wl)")}

    def save_ai(self, kind, k, body, model):
        self.run("insert or replace into ai values(?,?,?,?,?)", kind, k, json.dumps(body, ensure_ascii=False), model, time.time())

    def meaning(self, w):
        """(뜻, 출처). 노트 → AI 풀이 → 용어집 → 영어 사전 순."""
        r = self.q("select ko from x.notes where w=? and ko<>'' order by length(ko) limit 1", w)
        if r:
            return r[0]["ko"], "노트"
        a = self.ai_get("word", w)
        if a and a["ko"]:
            return a["ko"], "AI"
        r = self.one("select ko from x.names where w=? limit 1", w)
        if r:
            return r, "용어집"
        e = self.entries(w)
        return (e[0]["en"].replace("/", "; "), "영어 사전") if e else ("", "")

    def pron(self, w):
        """(한글 발음, 병음). 노트에 적힌 병음이 있으면 그것으로 (문맥을 보고 적은 것이라 더 맞다)."""
        r = self.one("select py from x.notes where w=? and py<>'' limit 1", w)
        hg, py = hangul.from_pinyin(r, w) if r else ("", "")
        return (hg, py) if hg else tuple(x.replace(" ", "") for x in hangul.say(w))

    def ai_pron(self, kind, k):
        """화면에 보일 AI 풀이: 글 속의 병음에 한글 발음을 붙인다 (저장된 것은 그대로)."""
        a = self.ai_get(kind, k)
        return a and {x: hangul.annotate(v, k) if x in ("ko", "note") and isinstance(v, str) else v for x, v in a.items()}

    def brief(self, w, known):
        """목록 한 줄에 필요한 것."""
        t, r, kr = self.sino(w, self.entries(w))
        m, src = self.meaning(w)
        hg, py = self.pron(w)
        return dict(w=w, hg=hg, py=py, trad=t, sino=r, kr=kr, ko=m, src=src, known=w in known, rank=self.rank.get(w), lv=self.level(w), **self.count(w))

    # ---------- 목록 ----------
    def new_words(self, work, limit, offset, lv=0):
        """모르는 단어를 전체 자막에서 자주 나오는 순으로. 사전·노트에 없는 것(인명·토막)은 뺀다. lv 를 주면 그 수준만."""
        flt = """ and w not in (select w from known) and (w in (select s from d.ce where py<>'' and substr(py,1,1)=lower(substr(py,1,1)))
                  or w in (select w from x.notes)) and (w in (select w from l.wl) or w not in (select k from ai where kind='word' and body like '{"ko": "",%'))"""
        if work:
            flt += " and w in (select w from x.wc where work=%d)" % work
        if lv in (1, 2, 3):
            flt += " and w in (select w from l.wl where tier=%d)" % lv
        elif lv in (4, 5):
            flt += " and w not in (select w from l.wl) and w %s in (%s)" % ("" if lv == 4 else "not", ",".join("'%s'" % w for w in self.drama if re.fullmatch(HZ + "+", w)))
        rows = self.q("select w from x.wt where 1" + flt + " order by n desc, w")   # 개수를 따로 세면 같은 거르기를 두 번 한다
        return [r["w"] for r in rows[offset:offset + limit]], len(rows)

    def example(self, w, work=None, skip=None, limit=1):
        """짧고 번역이 있는 줄을 작품마다 골고루."""
        out, cand = [], []
        ids = [work] if work else [i for i, t in self.text.items() if w in t]
        for i in ids:
            part = "and n in (%s)" % ",".join(map(str, self._line_nos(i, w)[:400])) if not work or w in self.text.get(i, "") else "and 0"
            rows = self.q(f"select l.*, k.title, k.path from x.lines l join x.works k on k.id=l.work where work=? {part}", i)
            rows = [r for r in rows if (r["work"], r["n"]) != skip]
            rows.sort(key=lambda r: (not r["ko"], w not in r["toks"].split("\t"), abs(len(r["zh"]) - 9)))
            if rows:
                cand.append(rows[:limit])
            if len(cand) == limit:   # 작품마다 하나씩이면 다 찼다. 나머지 편은 읽지 않는다
                break
        for k in range(limit):
            out += [c[k] for c in cand if len(c) > k]
        return [dict(r) for r in out[:limit]]

    def _line_nos(self, i, w):
        t, p, last, n, out = self.text[i], 0, 0, 0, []
        while (p := t.find(w, p)) >= 0:
            n += t.count("\n", last, p); last = p
            if not out or out[-1] != n:
                out.append(n)
            p += len(w)
        return out

    # ---------- 글자·단어 카드 ----------
    def touch(self, kind, k, work, n):
        """조회 기록을 남기고 (몇 번째, 지난번 시각) 을 돌려준다. 1분 안에 같은 것을 다시 누르면 세지 않는다."""
        last = self.one("select max(ts) from seen where kind=? and k=?", kind, k)
        if not last or time.time() - last > 60:
            self.run("insert into seen values(?,?,?,?,?)", kind, k, time.time(), work, n)
        times = [r["ts"] for r in self.q("select ts from seen where kind=? and k=? order by ts desc", kind, k)]
        return {"times": len(times), "prev": times[1] if len(times) > 1 else None}

    def nth(self, c, work, n, i):
        """이 글자가 지금 줄에서 몇 번째 등장인가: 이 작품 안에서, 그리고 '봤음' 작품까지 합쳐서."""
        t = self.text.get(work)
        if t is None or n is None:
            return None
        rows = t.split("\n")
        if not 0 <= n < len(rows):
            return None
        here = sum(r.count(c) for r in rows[:n]) + rows[n][:(i or 0) + 1].count(c)
        before = self.one("select coalesce(sum(n),0) from x.cc where c=? and work<>? and work in "
                          "(select id from x.works where path in (select work from watched))", c, work)
        return {"here": max(1, here), "in_work": t.count(c), "cum": before + max(1, here)}

    def radical(self, r):
        h = self.huneum(RAD.get(r, r))
        return f"{h[0]['hun'].split(',')[0].strip() or h[0]['eum']}" if h else ""

    def char(self, c):
        r = self.q("select * from d.ch where c=?", c)
        d = dict(r[0]) if r else dict(c=c, trad=c, pinyin="", strokes=0, en="", radical="", decomp="", etym="{}")
        e = json.loads(d.pop("etym"))
        d["forms"] = [{"h": f, "readings": self.huneum(f)} for f in self.forms(c)]
        d["radical_ko"] = self.radical(d["radical"]) if d["radical"] else ""
        d["parts"] = [{"c": x, "ko": self.radical(x), "role": ("뜻" if x == e.get("semantic") else "") + ("소리" if x == e.get("phonetic") else "")}
                      for x in dict.fromkeys(re.findall(r"[㐀-䶿一-鿿⺀-⻿]", d["decomp"])) if x != c]
        d["etype"] = {"pictophonetic": "형성자 (뜻 부분 + 소리 부분)", "ideographic": "회의자 (뜻을 모은 글자)", "pictographic": "상형자 (모양을 본뜬 글자)"}.get(e.get("type"), "")
        d["hint"] = e.get("hint", "")
        s = self.q("select sum(n) s,count(*) c from x.cc where c=?", c)[0]
        d.update(n=s["s"] or 0, works=s["c"], rank=self.crank.get(c), lv=self.char_level(c), ai=self.ai_pron("char", c))
        d["prons"] = [hangul.from_pinyin(p, c) for p in d["pinyin"].split(", ") if p]
        # 드라마에 나온, 이 글자가 든 단어
        rows = self.q("select w from x.wt where w like ? and length(w)>1 and (w in (select s from d.ce) or w in (select w from x.notes)) "
                      "order by n desc, w limit 10", f"%{c}%")
        known = self.known()
        d["zh_words"] = [self.brief(r["w"], known) for r in rows]
        # 한국 한자어 (같은 소리는 하나만, 중국어 사전에도 있는 표기를 먼저)
        out, seen = [], set()
        fs = set(d["trad"]) | {self.std(c)}
        for r in self.q("select distinct k.h,k.r,k.f,exists(select 1 from d.ce where t=k.h) zh from d.kwc k where k.c in (%s) and length(k.r)>1 "
                        "order by k.f desc, zh desc limit 60" % ",".join("?" * len(fs)), *fs):
            if r["r"] not in seen:
                seen.add(r["r"]); out.append({"h": r["h"], "r": r["r"]})
        d["kr_words"] = out[:12]
        return d

    def word(self, w, work=None, n=None):
        d = self.brief(w, self.known())
        d["en"] = [e["en"].replace("/", "; ") for e in self.entries(w)[:3]]
        d["ai"] = self.ai_pron("word", w)
        d["chars"] = []
        for c in dict.fromkeys(re.findall(HZ, w)):
            a = self.ai_get("char", c)
            h = [x for f in self.forms(c) for x in self.huneum(f)]
            d["chars"].append({"c": c, "lv": self.char_level(c)["name"], "ko": (a or {}).get("hun") or (h[0]["hun"].split(",")[0] or h[0]["eum"] if h else "")})
        d["examples"] = self.example(w, skip=(work, n), limit=5)
        raw = sum(t.count(w) for t in self.text.values())
        d["raw"] = raw if raw > d["n"] else None
        return d

    # ---------- AI 풀이 재료 ----------
    def ai_input(self, kind, k):
        if kind == "word":
            return {"w": k, "공식": bool(self.one("select 1 from l.wl where w=?", k)), "예문": [f"{e['zh']} || {e['ko']}" for e in self.example(k, limit=2)]}
        ws = self.q("select w from x.wt where w like ? and w in (select s from d.ce) order by n desc, w limit 6", f"%{k}%")
        return {"c": k, "정자": "".join(self.forms(k)), "훈음": "; ".join(x["hun"] for f in self.forms(k) for x in self.huneum(f) if x["hun"]),
                "단어": [r["w"] for r in ws]}

    def valid_kw(self, c, h, r):
        """AI 가 든 한국 한자어: 글자가 들어 있고 사전에 있는 표기·소리만 통과."""
        fs = set(self.forms(c)) | {c, self.std(c)}
        return bool(fs & set(h)) and bool(self.q("select 1 from d.kw where h in (?,?) and r=? limit 1", h, self.std(h), r))

    def top_chars(self, n):
        return [r["c"] for r in self.q("select c from x.cc group by c order by sum(n) desc limit ?", n)]

    def top_words(self, n, lv=0):
        """뜻이 영어 사전뿐인, 자주 나오는 모르는 단어."""
        ws, _ = self.new_words(None, n, 0, lv)
        return [w for w in ws if not self.one("select 1 from x.notes where w=? and ko<>''", w)]

    def here(self, w, work):
        """이 작품에서의 횟수 (count 와 같은 기준)."""
        return self.one("select n from x.wc where w=? and work=?", w, work) or self.text[work].count(w)

    def hun_line(self, c):
        xs = [x["hun"] or x["eum"] for f in self.forms(c) for x in self.huneum(f)]
        return " · ".join(dict.fromkeys(xs)) or (self.ai_get("char", c) or {}).get("hun", "")
