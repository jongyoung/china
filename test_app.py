"""실행: .venv/bin/python test_app.py   (임시 폴더에 작은 작품 두 편을 만들어 확인한다. 사전은 기존 data/dict.db 사용)"""
import json, os, sys, tempfile, threading, unittest, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp()
os.environ["ZH_ROOT"], os.environ["ZH_DATA"] = TMP, os.path.join(TMP, "data")
sys.path.insert(0, HERE)
import corpus, server, store as S  # noqa: E402


def srt(lines):
    return "".join(f"{i}\n00:00:{i:02},000 --> 00:00:{i:02},900\n{t}\n\n" for i, t in enumerate(lines, 1))


def work(path, zh, ko, note=""):
    d = os.path.join(TMP, path)
    os.makedirs(d)
    for f, t in (("zh.srt", srt(zh)), ("ko.srt", srt(ko)), ("study_notes.md", note)):
        open(os.path.join(d, f), "w", encoding="utf-8").write(t)


NOTE = "# 노트\n\n## 핵심 단어\n\n| 한자 | 병음 | 뜻 | 첫 등장 |\n|---|---|---|---|\n| 任务（rw） | rènwu | 임무 | 00:00:01 |\n"


class T(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.makedirs(os.path.join(TMP, "data"))
        os.symlink(os.path.join(HERE, "data", "dict.db"), os.path.join(TMP, "data", "dict.db"))
        work("甲/시즌01", ["完成任务", "任务失败了", "他接任务"], ["임무 완수", "임무 실패", "임무를 받다"], NOTE)
        work("乙", ["新任务来了", "连接系统"], ["새 임무다", "시스템 연결"], NOTE)
        server.store = cls.s = S.Store()
        cls.s.refresh()
        cls.ids = {w["path"]: w["id"] for w in cls.s.works()}
        cls.srv = server.ThreadingHTTPServer(("127.0.0.1", 0), server.H)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def call(self, path, body=None, **headers):
        h = {"Content-Type": "application/json", **headers}
        r = urllib.request.Request(self.url + path, None if body is None else json.dumps(body).encode(), h)
        return urllib.request.urlopen(r, timeout=10).read().decode()

    def test_clean(self):
        self.assertEqual(corpus.clean("任务（rw）"), "任务")
        self.assertEqual(corpus.clean("动不动就…"), "动不动就")

    def test_counts(self):
        self.assertEqual(self.s.count("任务"), {"n": 4, "works": 2})
        self.assertEqual(self.s.count("任务失败"), {"n": 1, "works": 1})   # 한 단어로 안 끊기는 표현

    def test_korean_readings(self):
        self.assertEqual(self.s.sino("任务"), ("任務", "임무", True))
        self.assertEqual(self.s.sino("连接")[1], "연접")                    # 두음법칙
        self.assertEqual([self.s.sino(c)[1] for c in "了你务行里"], ["료", "니", "무", "행", "리"])
        self.assertIn("맑을 청", self.s.hun_line("清"))                    # 이체자 淸

    def test_nth(self):
        a, b = self.ids["甲/시즌01"], self.ids["乙"]
        self.assertEqual(self.s.nth("务", a, 2, 3), {"here": 3, "in_work": 3, "cum": 3})
        self.call("/api/watched", {"path": "甲/시즌01", "on": True})
        self.assertEqual(self.s.nth("务", b, 0, 2)["cum"], 4)              # 본 작품 3번 + 여기 1번
        self.call("/api/watched", {"path": "甲/시즌01", "on": False})
        self.assertEqual(self.s.nth("务", b, 0, 2)["cum"], 1)

    def test_known_applies_to_every_work(self):
        a, b = self.ids["甲/시즌01"], self.ids["乙"]
        for i in (a, b):
            self.assertIn("任务", self.s.new_words(i, 99, 0)[0])
        self.call("/api/known", {"w": "任务", "on": True})
        for i in (a, b, None):
            self.assertNotIn("任务", self.s.new_words(i, 99, 0)[0])
        self.assertTrue(json.loads(self.call("/api/counts", {"words": ["任务"]}))["任务"]["known"])
        self.assertIn("任务", self.call("/known"))
        self.call("/api/known", {"w": "任务", "on": False})
        self.assertIn("任务", self.s.new_words(b, 99, 0)[0])

    def test_lookup_count(self):
        self.assertEqual(self.s.touch("char", "败", None, None)["times"], 1)
        self.assertEqual(self.s.touch("char", "败", None, None)["times"], 1)   # 연달아 누른 것은 한 번
        self.s.run("update seen set ts=ts-100 where k='败'")
        self.assertEqual(self.s.touch("char", "败", None, None)["times"], 2)

    def test_ai_words_are_checked(self):
        self.assertTrue(self.s.valid_kw("务", "任務", "임무"))
        self.assertFalse(self.s.valid_kw("务", "學校", "학교"))
        self.assertFalse(self.s.valid_kw("务", "任務", "업무"))

    def test_pages_and_guards(self):
        a = self.ids["甲/시즌01"]
        for p in ("/", "/words", "/history", "/search?q=%25", f"/w/{a}", f"/w/{a}?tab=new", f"/w/{a}?tab=script"):
            self.assertIn("<main>", self.call(p))
        self.assertIn('data-tc="0"', self.call(f"/w/{a}"))
        self.assertIn(" 0줄", self.call("/search?q=%25"))                   # % 는 글자 그대로
        for path, body, h in (("/", None, {"Host": "evil.example"}), ("/api/known", {"w": "任务", "on": True}, {"Content-Type": "text/plain"}),
                              ("/api/char?c=ab", None, {})):
            with self.assertRaises(urllib.error.HTTPError):
                self.call(path, body, **h)

    def test_refresh_only_when_changed(self):
        self.assertEqual(corpus.refresh(TMP, self.s.idxp), 0)


if __name__ == "__main__":
    unittest.main()
