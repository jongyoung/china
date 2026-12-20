# china — 중국어 드라마 학습 화면

상위 폴더 `zh-subs` 의 드라마 자막 세트를 읽어 노트·어휘·대본을 보여 준다.
아는 단어 표시, 글자별 훈음·한국 한자어, 전체 빈도, 몇 번째 보는 글자인지.

```sh
./study.sh install     # 서비스 등록 (로그인하면 저절로 켜짐) → http://127.0.0.1:8777
./study.sh             # 브라우저로 열기
./study.sh uninstall   # 서비스 해제
./study.sh fill --words 2000 --chars 1000   # 한국어 풀이를 자주 나오는 것부터 채우기 (claude 사용)
.venv/bin/python test_app.py                # 시험
```

- 코드를 고친 뒤에는 `./study.sh install` 을 다시 실행하면 재시작된다.
- Python 표준 라이브러리 `http.server` + SQLite. `.venv` 는 처음 실행할 때 만들어진다 (uv 필요).
- 이 리포는 `zh-subs` 폴더 바로 아래에 있어야 한다 (`../scripts/subs.py`, `../data/hsk12.txt` 와 작품 폴더를 쓴다). 다른 곳이면 `ZH_ROOT` 로 작품 위치를 준다.
- `data/` 는 git 에 올라가지 않는다. `data/user.db` 가 아는 단어·찾아본 기록·AI 풀이의 원본이고 `data/backup/` 에 하루 한 벌씩 14벌 남는다. `index.db`·`dict.db` 는 지워도 다시 만들어진다. 로그는 `data/server.log`.
- 사전: Unicode Unihan, libhangul hanja.txt(BSD), CC-CEDICT(CC BY-SA), Make Me a Hanzi, FrequencyWords. 내려받아 쓰며 리포에는 넣지 않는다.
