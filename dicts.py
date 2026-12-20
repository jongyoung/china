"""공개 사전 자료 → data/dict.db (한자 훈음·자원·번체, 한국 한자어, 중국어 사전).

출처: Unicode Unihan · libhangul hanja.txt (BSD) · CC-CEDICT (CC BY-SA) · Make Me a Hanzi · FrequencyWords ko (빈도).
"""
import gzip, io, json, os, re, sqlite3, urllib.request, zipfile

SRC = {
    "unihan.zip": "https://www.unicode.org/Public/UCD/latest/ucd/Unihan.zip",
    "hanja.txt": "https://raw.githubusercontent.com/libhangul/libhangul/main/data/hanja/hanja.txt",
    "cedict.gz": "https://www.mdbg.net/chinese/export/cedict/cedict_1_0_ts_utf-8_mdbg.txt.gz",
    "mmah.txt": "https://raw.githubusercontent.com/skishore/makemeahanzi/master/dictionary.txt",
    "ko_freq.txt": "https://raw.githubusercontent.com/hermitdave/FrequencyWords/master/content/2018/ko/ko_50k.txt",
}
HZ = r"[㐀-䶿一-鿿]"


def build(out, srcdir):
    os.makedirs(srcdir, exist_ok=True)
    for name, url in SRC.items():
        p = os.path.join(srcdir, name)
        if not os.path.exists(p):
            print("사전 내려받기:", name, flush=True)
            data = urllib.request.urlopen(url, timeout=120).read()
            open(p + ".part", "wb").write(data)
            os.replace(p + ".part", p)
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
    db.executescript("create index i1 on hun(h); create index i2 on kw(h); create index i3 on kwc(c,f); create index i4 on ce(s);")
    db.commit(); db.close()
    os.replace(out + ".tmp", out)
    print(f"사전: 한자 {len(U):,} · 한국 한자어 {len(words):,} · 중국어 {len(rows):,}")
