# china — 중국어 드라마 학습 화면

상위 폴더 `zh-subs` 의 드라마 자막 세트를 읽어 노트·어휘·대본을 보여 준다.
아는 단어 표시, 단어·글자 수준(초등·중학·HSK·필수 여부), 글자별 훈음·한국 한자어, 전체 빈도, 몇 번째 보는 글자인지.

```sh
./study.sh install     # 서비스 등록 (로그인하면 저절로 켜짐) → http://127.0.0.1:8777
./study.sh             # 브라우저로 열기
./study.sh uninstall   # 서비스 해제
./study.sh fill --words 2000 --chars 1000   # 한국어 풀이를 자주 나오는 것부터 채우기 (claude 사용)
./study.sh fill --lv 1 --words 9999 --chars 0   # 필수 단어만 채우기 (2 중요 · 3 심화 · 4 드라마말 · 5 목록 밖)
.venv/bin/python test_app.py                # 시험
```

- 코드를 고친 뒤에는 `./study.sh install` 을 다시 실행하면 재시작된다.
- Python 표준 라이브러리 `http.server` + SQLite. `.venv` 는 처음 실행할 때 만들어진다 (uv 필요).
- 이 리포는 `zh-subs` 폴더 바로 아래에 있어야 한다 (`../scripts/subs.py`, `../data/hsk12.txt` 와 작품 폴더를 쓴다). 다른 곳이면 `ZH_ROOT` 로 작품 위치를 준다.
- `data/` 는 git 에 올라가지 않는다. `data/user.db` 가 아는 단어·찾아본 기록·AI 풀이의 원본이고 `data/backup/` 에 하루 한 벌씩 14벌 남는다. `index.db`·`dict.db`·`level.db` 는 지워도 다시 만들어진다. 로그는 `data/server.log`.
- **영상 보기**: 작품 목록과 각 편 화면의 ‘▶ 영상 보기’를 누르면 IINA 가 영상과 `study.ass` 를 함께 연다. 폴더에 `video.ass`(→ `study.ass` 링크)를 만들어 두므로, 그 뒤로는 Finder 에서 `video.mp4` 를 열어도 자막이 붙는다.
- **영상 지우기**: 작품 목록과 각 편 화면에서 `video.mp4`·`audio.m4a` 만 지운다. 지우기 전에 링크가 살아 있는지, 직접 편집한 영상인지 알려 준다. 주소·길이·크기는 `user.db` 의 `video` 표에 남고, ‘다시 받기’로 같은 화질을 다시 받는다 (편집본은 링크만 남는다). 시즌이 여럿이면 ‘시리즈 영상 전체 지우기’로 한 번에 지운다. 다시 받을 수 있는 편만 지울지, 모두 지울지 고른다. 모든 편에 ‘봤음’을 표시했거나 영상을 모두 지운 작품은 목록에서 제목만 보이고, 제목을 누르면 펼쳐진다. 지운 편에 `make_subs.sh` 를 다시 돌릴 때는 `SKIP_VIDEO=1` 을 붙인다.
- **다음 편 찾기**: 그 작품을 작업했던 Claude Code 세션을 찾아(`~/.claude/projects` 기록에서 영상 id 로) 백그라운드로 이어서 시킨다. 컨텍스트가 200k 이상이면 그 세션이 `handover-bg` 로 새 세션에 넘기고, 옛 세션이 없으면 새로 시작한다. ‘세션 열기’는 터미널에서 `claude attach` 를 연다. 다른 폴더에서 작업했으면 `ZH_SESSION_DIRS`(`:` 로 구분).
- **아는 단어는 직역에서 한자로**: ‘알아요’를 누르면 그 단어가 나오는 모든 편의 `ko_literal.srt` 와 `study.ass` 직역 줄에서 한글 음역을 한자로 바꾼다 (`방정(연동하다) 성공` → `绑定 성공`). 취소하면 되돌아온다. 바꾸기 전 원본은 `ko_literal.base.srt` 이니 지우지 않는다. 다른 단어의 일부(害怕 속의 害)는 그대로 둔다. 직접 돌리기: `../scripts/subs.py known 폴더...`
- 영상 보기·지우기·다시 받기·다음 편 찾기는 `HOST=0.0.0.0` 으로 켜도 이 맥에서 연 화면에서만 된다.
- **수준 표시**: 단어마다 필수·중요·심화·드라마말·목록 밖 배지와 학교 단계·HSK 급수가 붙고, ‘모르는 단어’에서 수준별로 골라 볼 수 있다. 기준은 `dicts.py` 의 `tier`. 자료는 《义务教育常用词表（草案）》, 《义务教育语文课程标准(2022)》 상용자표(초등 2,500 + 중학 1,000), HSK 2025년 대강(단어 약 11,000·글자 3,088)이고 [zispace](https://github.com/zispace) 의 문자판을 내려받는다.
- 사전: Unicode Unihan, libhangul hanja.txt(BSD), CC-CEDICT(CC BY-SA), Make Me a Hanzi, FrequencyWords. 내려받아 쓰며 리포에는 넣지 않는다.
