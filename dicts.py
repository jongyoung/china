"""공개 사전 자료 → data/dict.db (한자 훈음·자원·번체, 한국 한자어, 중국어 사전).

build_levels: 공개 교육 목록 → data/level.db (단어·글자의 학교 단계와 HSK 급수).

출처: Unicode Unihan · libhangul hanja.txt (BSD) · CC-CEDICT (CC BY-SA) · Make Me a Hanzi · FrequencyWords ko (빈도).
"""
import gzip, io, json, os, re, sqlite3, urllib.parse, urllib.request, zipfile

SRC = {
    "unihan.zip": "https://www.unicode.org/Public/UCD/latest/ucd/Unihan.zip",
    "hanja.txt": "https://raw.githubusercontent.com/libhangul/libhangul/main/data/hanja/hanja.txt",
    "cedict.gz": "https://www.mdbg.net/chinese/export/cedict/cedict_1_0_ts_utf-8_mdbg.txt.gz",
    "mmah.txt": "https://raw.githubusercontent.com/skishore/makemeahanzi/master/dictionary.txt",
    "ko_freq.txt": "https://raw.githubusercontent.com/hermitdave/FrequencyWords/master/content/2018/ko/ko_50k.txt",
}
ZI = "https://raw.githubusercontent.com/zispace/"
LEVEL_SRC = {   # 목록이 바뀌어도 결과가 같게 커밋을 고정한다
    "school_char1.txt": ZI + "hanzi-chars/6970aa7e4030253e22accfa5297d7e292d75a597/data-charlist/《义务教育语文课程》（2022年版）常用字表一.txt",
    "school_char2.txt": ZI + "hanzi-chars/6970aa7e4030253e22accfa5297d7e292d75a597/data-charlist/《义务教育语文课程》（2022年版）常用字表二.txt",
    "school_word.tsv": ZI + "hanzi-words-cycb/712fb0f0c420f6ceca0778ca46eb3cc3cbc5a9d8/义务教育常用词表（草案）.tsv",
    "hsk_word.txt": ZI + "data-hsk/cbeacd60e02e431c8ca9b572dd93669046497ed0/HSK 3/新版HSK考试大纲（2025）/词汇大纲.txt",
    "hsk_char.txt": ZI + "data-hsk/cbeacd60e02e431c8ca9b572dd93669046497ed0/HSK 3/新版HSK考试大纲（2025）/汉字大纲（认读字）.txt",
}
HZ = r"[㐀-䶿一-鿿]"


def fetch(src, srcdir):
    os.makedirs(srcdir, exist_ok=True)
    for name, url in src.items():
        p = os.path.join(srcdir, name)
        if not os.path.exists(p):
            print("사전 내려받기:", name, flush=True)
            data = urllib.request.urlopen(urllib.parse.quote(url, safe=":/"), timeout=120).read()
            open(p + ".part", "wb").write(data)
            os.replace(p + ".part", p)


def tier(school, hsk):
    """1 필수 · 2 중요 · 3 심화. school 1~4 = 초등 1~2·3~4·5~6학년·중학, hsk 7 = 7~9급, 9 = 목록에 없음."""
    return 1 if hsk <= 4 or school == 1 else 2 if hsk <= 6 or school <= 3 else 3


def build_levels(out, srcdir):
    fetch(LEVEL_SRC, srcdir)
    rows = lambda n: [l.split("\t") for l in open(os.path.join(srcdir, n), encoding="utf-8-sig").read().splitlines() if l and l[0] != "#"]
    school, hsk = {}, {}
    for r in rows("school_word.tsv")[1:]:
        school[r[0]] = min(school.get(r[0], 9), int(r[3]))
    for r in rows("hsk_word.txt"):   # 번호, 등급 "1（4）"·"7-9", 단어 "本1"
        w = re.sub(r"[0-9]+$", "", r[2])
        hsk[w] = min(hsk.get(w, 9), int(r[1][0]))
    # 목록의 一点儿·妈妈 로 자막의 一点·妈 도 찾게 한다 (따로 실린 말은 그대로)
    listed = set(school) | set(hsk)
    for w in listed:
        short = w[:-1] if len(w) > 2 and w[-1] == "儿" else w[0] if len(w) == 2 and w[0] == w[1] else ""
        if short and short not in listed:
            for d in (school, hsk):
                if w in d:
                    d[short] = min(d.get(short, 9), d[w])
    cs = {r[0]: i for i in (1, 2) for r in rows(f"school_char{i}.txt") if re.fullmatch(HZ, r[0])}
    ch, now = {}, 0
    for l in open(os.path.join(srcdir, "hsk_char.txt"), encoding="utf-8-sig"):
        m = re.match(r"# HSK（([一二三四五六七])", l)
        if m:
            now = "一二三四五六七".index(m[1]) + 1
        elif now and "\t" in l:
            ch[l.split("\t")[1].strip()] = now
    if os.path.exists(out + ".tmp"):
        os.remove(out + ".tmp")
    db = sqlite3.connect(out + ".tmp")
    db.executescript("create table wl(w text primary key, school int, hsk int, tier int); create table cl(c text primary key, school int, hsk int);")
    db.executemany("insert into wl values(?,?,?,?)", [(w, s, h, tier(s, h)) for w in set(school) | set(hsk) for s, h in [(school.get(w, 9), hsk.get(w, 9))]])
    db.executemany("insert into cl values(?,?,?)", [(c, cs.get(c, 9), ch.get(c, 9)) for c in set(cs) | set(ch)])
    db.commit(); db.close()
    os.replace(out + ".tmp", out)
    print(f"수준: 학교 단어 {len(school):,} · HSK 단어 {len(hsk):,} · 학교 글자 {len(cs):,} · HSK 글자 {len(ch):,}")


def build(out, srcdir):
    fetch(SRC, srcdir)
    path = lambda n: os.path.join(srcdir, n)

    # --- 한국 한자: 훈음 + 한자어 ---
    freq = {}
    for l in open(path("ko_freq.txt"), encoding="utf-8"):
        w, n = l.split()
        freq[w] = int(n)
    hun, words = {}, []
    for l in open(path("hanja.txt"), encoding="utf-8"):
        p = l.rstrip("\n").split(":")
        if l.startswith("#") or len(p) < 3:
            continue
        r, h, g = p[0], p[1], p[2]
        if len(h) == 1:
            hun.setdefault(h, []).append((r, g))
        elif 2 <= len(h) <= 4 and re.fullmatch(HZ + "+", h):
            words.append((h, r, freq.get(r, 0)))

    # --- Unihan ---
    U = {}
    z = zipfile.ZipFile(path("unihan.zip"))
    keep = {"kDefinition", "kMandarin", "kTotalStrokes", "kTraditionalVariant", "kZVariant", "kSemanticVariant", "kJapaneseOldVariant", "kHangul"}
    for n in z.namelist():
        for l in io.TextIOWrapper(z.open(n), encoding="utf-8"):
            p = l.rstrip("\n").split("\t")
            if len(p) == 3 and p[1] in keep:
                U.setdefault(chr(int(p[0][2:], 16)), {})[p[1]] = p[2]
    cps = lambda s: [chr(int(x.split("<")[0][2:], 16)) for x in s.split()]

    rev = {"清": ["淸"], "青": ["靑"], "既": ["旣"]}   # Unihan 에 없는 것. 나머지는 한쪽에만 적힌 관계를 뒤집어 채운다
    for c, u in U.items():
        for k in ("kZVariant", "kSemanticVariant"):
            for v in cps(u.get(k, "")):
                rev.setdefault(v, []).append(c)

    def glossed(c):
        return any(g for _, g in hun.get(c, []))

    def korean_form(c):
        """한국에서 쓰는 글꼴로 (為→爲, 説→說): 훈이 달린 이체자를 찾는다."""
        if glossed(c):
            return c
        u = U.get(c, {})
        for k in ("kZVariant", "kJapaneseOldVariant", "kSemanticVariant"):
            for v in cps(u.get(k, "")):
                if glossed(v):
                    return v
        return next((v for v in rev.get(c, []) if glossed(v)), c)

    M = {}
    for l in open(path("mmah.txt"), encoding="utf-8"):
        d = json.loads(l)
        M[d["character"]] = d

    if os.path.exists(out + ".tmp"):
        os.remove(out + ".tmp")
    db = sqlite3.connect(out + ".tmp")
    db.executescript("""
      create table ch(c text primary key, trad text, pinyin text, strokes int, en text, radical text, decomp text, etym text);
      create table hun(h text, eum text, hun text);
      create table kw(h text, r text, f int);
      create table kwc(c text, h text, r text, f int);
      create table ce(s text, t text, py text, en text);
      create table form(c text primary key, k text);""")
    for c, u in U.items():
        if not re.fullmatch(HZ, c) or not ("kMandarin" in u or c in M or c in hun):
            continue
        m = M.get(c, {})
        trad = []
        for v in cps(u.get("kTraditionalVariant", "")) or [c]:
            k = korean_form(v)
            if k not in trad:
                trad.append(k)
        if not any(glossed(t) for t in trad) and glossed(c):
            trad = [c]
        db.execute("insert into ch values(?,?,?,?,?,?,?,?)", (
            c, "".join(trad), ", ".join(m.get("pinyin") or u.get("kMandarin", "").split()),
            int(u.get("kTotalStrokes", "0").split()[0]), m.get("definition") or u.get("kDefinition", ""),
            m.get("radical", ""), m.get("decomposition", ""), json.dumps(m.get("etymology") or {}, ensure_ascii=False)))
        k = korean_form(c)
        if k != c:
            db.execute("insert into form values(?,?)", (c, k))
        if c not in hun and "kHangul" in u:
            for x in u["kHangul"].split():
                db.execute("insert into hun values(?,?,?)", (c, x.split(":")[0], ""))
    db.executemany("insert into hun values(?,?,?)", [(h, r, g) for h, v in hun.items() for r, g in v])
    db.executemany("insert into kw values(?,?,?)", words)
    db.executemany("insert into kwc values(?,?,?,?)", [(c, h, r, f) for h, r, f in words if f for c in set(h)])
    rows = []
    for l in gzip.open(path("cedict.gz"), "rt", encoding="utf-8"):
        m = re.match(r"(\S+) (\S+) \[([^\]]*)\] /(.*)/", l)
        if m and not l.startswith("#"):
            rows.append((m[2], m[1], m[3], m[4]))
    db.executemany("insert into ce values(?,?,?,?)", rows)
    db.executescript("create index i1 on hun(h); create index i2 on kw(h); create index i3 on kwc(c,f); create index i4 on ce(s); create index i5 on ce(t);")
    db.commit(); db.close()
    os.replace(out + ".tmp", out)
    print(f"사전: 한자 {len(U):,} · 한국 한자어 {len(words):,} · 중국어 {len(rows):,}")
