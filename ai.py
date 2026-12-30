"""한국어 풀이: `claude -p` 로 만들고 user.db 에 저장 (한 번 만든 것은 다시 부르지 않는다).

단독 실행 = 자주 나오는 것부터 미리 채우기:  ./study.sh fill --words 2000 --chars 1000
필수 단어만:  ./study.sh fill --lv 1 --words 9999 --chars 0
"""
import argparse, concurrent.futures as cf, json, os, re, subprocess, sys, time

MODEL = os.environ.get("ZH_STUDY_MODEL", "sonnet")

WORD = """한국인(중국어 HSK 2급, 한자에 관심 많은 성인)을 위한 중국어 단어 풀이를 써라. 각 항목은 단어와 드라마 자막 예문이다.
- ko: 뜻. 짧은 한국어 1~3개를 쉼표로 (예문에서의 뜻을 먼저).
- note: 한 줄(60자 이내). 자주 붙는 말, 어감, 또는 같은 한자의 한국어 단어와 뜻이 다른 점. 쓸 말이 없으면 "".
- 자막 오류나 토막이라 단어가 아니면 ko 를 "" 로. 단, "공식" 이 true 면 교육 목록에 실린 단어이니 반드시 ko 를 써라. 예문이 이름이나 다른 단어의 토막이면 예문은 무시하고 사전의 기본 뜻을 쓴다.
출력은 JSON 하나만: {"items":[{"w":"","ko":"","note":""}]}

"""
CHAR = """한국인(중국어 HSK 2급, 한자에 관심 많은 성인)을 위한 한자 풀이를 써라. 각 항목: 간체자, 한국에서 쓰는 정자(번체), 훈음(사전에서 온 것, 비어 있을 수 있음), 드라마에서 자주 나온 단어.
- hun: 대표 훈음 한 개 (예: "이을 접"). 주어진 훈음이 있으면 그중에서 고르고, 비어 있으면 옥편의 훈음을 써라. 모르면 "".
- ko: 2~3문장. 본래 뜻과 글자의 짜임(확실한 것만. 설이 갈리면 쓰지 마라) → 현대 중국어에서 주로 어떤 뜻·역할로 쓰이는지. 한국어 쓰임과 다르면 그 차이.
- kw: 이 글자가 들어간, 한국어에서 실제로 흔히 쓰는 한자어 4~6개. [정자 한자, 한글, 짧은 뜻]. 그 글자가 안 들어간 단어나 확실하지 않은 단어는 쓰지 마라. 없으면 [].
출력은 JSON 하나만: {"items":[{"c":"","hun":"","ko":"","kw":[["","",""]]}]}

"""


TITLE = """한자를 잘 모르는 한국인이 중국 드라마 목록에서 작품을 알아보게 돕는다. 각 항목은 중국어 제목, 영상 제목, 줄거리 메모다.
- ko: 자연스러운 한국어 제목 (25자 이내, 중국어 제목의 뜻을 살려서. 한자·기호 없이).
- desc: 누가 무엇을 하는 이야기인지 한 줄 (45자 이내, 메모에 있는 내용만).
출력은 JSON 하나만: {"items":[{"k":"중국어 제목 그대로","ko":"","desc":""}]}

"""


def ask(prompt, model=MODEL, timeout=600):
    r = subprocess.run(["claude", "-p", "--model", model, "--output-format", "text"], input=prompt,
                       capture_output=True, text=True, timeout=timeout, cwd=os.path.expanduser("~"))
    m = re.search(r"\{.*\}", r.stdout, re.S)
    if not m:
        raise RuntimeError((r.stdout or r.stderr)[:300] or "claude 응답 없음")
    return json.loads(m.group(0))["items"]


def make(store, kind, keys):
    """keys 의 풀이를 만들어 저장하고 {key: dict} 로 돌려준다."""
    items = [store.ai_input(kind, k) for k in keys]
    got = {}
    for it in ask((WORD if kind == "word" else CHAR) + json.dumps(items, ensure_ascii=False)):
        k = str(it.get("w" if kind == "word" else "c", ""))
        if k not in keys:
            continue
        if kind == "char":
            it["kw"] = [x for x in it.get("kw") or [] if len(x) == 3 and store.valid_kw(k, x[0], x[1])]
            it["hun"] = str(it.get("hun", ""))
        got[k] = {x: it.get(x, "") for x in (("ko", "note") if kind == "word" else ("hun", "ko", "kw"))}
        store.save_ai(kind, k, got[k], MODEL)
    return got


def titles(store):
    """아직 없는 작품의 한국어 제목·한 줄 소개."""
    todo = store.untitled()
    if todo:
        keys = {t["k"] for t in todo}
        for it in ask(TITLE + json.dumps(todo, ensure_ascii=False)):
            if it.get("k") in keys and it.get("ko"):
                store.save_ai("title", it["k"], {"ko": str(it["ko"]), "desc": str(it.get("desc", ""))}, MODEL)


def fill(store, words, chars, jobs, lv=0):
    plan = [("char", k, 20) for k in [store.top_chars(chars)]] + [("word", k, 60) for k in [store.top_words(words, lv)]]
    for kind, keys, size in plan:
        have = store.ai_keys(kind) - (store.blank_listed() if kind == "word" else set())
        todo = [k for k in keys if k not in have]
        chunks = [todo[i:i + size] for i in range(0, len(todo), size)]
        print(f"{kind}: {len(keys)}개 중 {len(todo)}개 만들기 ({len(chunks)}묶음)", flush=True)

        def run(ch):
            for t in range(2):
                try:
                    return len(make(store, kind, ch))
                except Exception as e:
                    err = e; time.sleep(5)
            print("  실패:", str(err)[:200], file=sys.stderr, flush=True)
            return 0
        t0, n = time.time(), 0
        with cf.ThreadPoolExecutor(jobs) as ex:
            for i, k in enumerate(ex.map(run, chunks), 1):
                n += k
                print(f"  {i}/{len(chunks)} · {n}개 · {time.time()-t0:.0f}초", flush=True)


if __name__ == "__main__":
    import store as S
    a = argparse.ArgumentParser()
    a.add_argument("--words", type=int, default=2000)
    a.add_argument("--chars", type=int, default=1000)
    a.add_argument("--lv", type=int, default=0, help="단어 수준: 1 필수 · 2 중요 · 3 심화 · 4 드라마말 · 5 목록 밖 (0 = 전체)")
    a.add_argument("--jobs", type=int, default=4)
    a = a.parse_args()
    s = S.Store()
    s.refresh()
    fill(s, a.words, a.chars, a.jobs, a.lv)
