"""직역 자막을 아는 단어에 맞추는 일을 서버 밖에서 한다: 표준 입력으로 {"dirs": [...], "known": [...]}.

몇 초 걸리는 계산이라 서버 안에서 하면 GIL 을 나눠 써서 그동안 화면이 몇십 배 느려진다.
"""
import json, os, sys, traceback

from corpus import subs

if __name__ == "__main__":
    os.nice(10)
    a = json.load(sys.stdin)
    for d in a["dirs"]:
        try:
            subs.apply_known(d, a["known"])
        except Exception:
            traceback.print_exc()
