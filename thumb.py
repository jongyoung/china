"""작품 목록의 썸네일. 처음 볼 때 영상 사이트의 그림을 받아 줄여서 data/thumb 에 둔다. 영상을 지운 편에는 없다."""
import hashlib, os, re, subprocess, threading, time, urllib.request

import store as S, video

WIDTH, RETRY = 480, 600                 # 못 받았으면 RETRY 초 뒤에 다시 해 본다
lock, locks, failed = threading.Lock(), {}, {}


def has(path):
    return os.path.exists(os.path.join(S.ROOT, path, "video.mp4"))


def sources(url, m):
    """받아 볼 주소. 유튜브는 번역판(_en)보다 원래 그림을 먼저, 큰 그림이 없으면 작은 것."""
    y = re.search(r"(?:[?&]v=|youtu\.be/)([\w-]{11})", url)
    yt = [f"https://i.ytimg.com/vi/{y[1]}/{f}.jpg" for f in ("maxresdefault", "mqdefault")] if y else []
    t = re.sub(r"^http://", "https://", m.get("thumbnail") or "")
    return yt[:1] + ([t] if t.startswith("https://") else []) + yt[1:]


def fetch(url):
    r = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(r, timeout=8) as f:
        return f.read(10 << 20)


def ff(args, vf, **kw):
    return subprocess.run([video.ffmpeg(), "-loglevel", "error", *args, "-frames:v", "1", "-vf", f"{vf}scale={WIDTH}:-2", "-q:v", "4",
                           "-f", "mjpeg", "pipe:1"], capture_output=True, timeout=30, **kw).stdout


def shrink(raw):
    """jpg·webp → 작은 jpg. 그림이 아니면 빈 값."""
    return ff(["-i", "pipe:0"], "", input=raw)


def scene(mp4):
    """영상 1분쯤에서 장면 하나 (검은 화면을 피해 대표 장면을 고른다). 짧은 영상이면 처음에서."""
    return ff(["-ss", "60", "-i", mp4], "thumbnail=100,", stdin=subprocess.DEVNULL) or ff(["-i", mp4], "", stdin=subprocess.DEVNULL)


def save(p, b):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + ".new", "wb") as f:
        f.write(b)
    os.replace(p + ".new", p)


def get(store, path):
    """(jpg, 오래 둬도 되는가). 사이트에서 못 받으면 영상에서 한 장면을 뽑는다. 그것도 안 되면 None."""
    d = video.folder(store, path)
    if not has(path):
        return None
    srcs = sources(video.link(store, path), video.meta(d))
    p = os.path.join(S.DATA, "thumb", hashlib.sha1("\n".join([path, *srcs]).encode()).hexdigest()[:20] + ".jpg")
    own = p[:-4] + ".scene.jpg"
    with lock:
        mine = locks.setdefault(p, threading.Lock())
    with mine:
        if not os.path.exists(p) and time.time() - failed.get(p, 0) > RETRY:
            for u in srcs:
                try:
                    b = shrink(fetch(u))
                except (OSError, ValueError, subprocess.SubprocessError):
                    continue
                if b:
                    save(p, b)
                    break
            else:
                failed[p] = time.time()
                if not os.path.exists(own):
                    b = scene(os.path.join(d, "video.mp4"))
                    if b:
                        save(own, b)
    for f in (p, own):
        if os.path.exists(f):
            with open(f, "rb") as h:
                return h.read(), f == p
    return None
