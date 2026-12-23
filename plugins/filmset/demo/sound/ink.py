"""The small practice renderer implements the same drawing contract as a native film."""
from bisect import bisect_right
from functools import lru_cache
import json
import os
from pathlib import Path
from types import SimpleNamespace

from PIL import Image, ImageDraw, ImageFont

source = json.loads(Path(__file__).with_name('时间线.json').read_text(encoding="utf8"))
rows = source["shots"]
times = [row["start"] for row in rows]
cues = source["cues"]
cueTimes = [cue["a"] for cue in cues]
state = SimpleNamespace(sub=True)
missing_chars = set()
sk = SimpleNamespace(kJPEG="JPEG")


class Surface:
    def makeImageSnapshot(self):
        return self

    def save(self, name, fmt, quality):
        state.image.save(name, fmt, quality=quality)


def setup(width):
    state.w = width
    state.k = width / 1920
    state.surface = Surface()
    font.cache_clear()
    if rows[0]['group']=='曲线实验室':
        from objects import paper
        state.paper = paper(width)
        return
    state.paper = Image.new("RGB", (width, round(width * 9/16)), "#0B1727")
    pen = ImageDraw.Draw(state.paper)
    for y in range(state.paper.height):
        f = y/state.paper.height
        pen.line((0, y, width, y), (round(15-7*f), round(29-12*f), round(47-17*f)))
    # A quiet grid and a fixed ten-millisecond window.
    k = state.k
    for x in range(130, 1331, 120):
        pen.line((x*k, 280*k, x*k, 800*k), "#20374B", max(1,round(k)))
    for y in range(300, 781, 60):
        pen.line((130*k, y*k, 1330*k, y*k), "#24384A", max(1,round(k)))


@lru_cache(maxsize=48)
def font(size):
    custom = os.environ.get("FILMSET_FONT")
    options = [custom, str(Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/msyh.ttc"),
               "/System/Library/Fonts/PingFang.ttc",
               "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"]
    for path in options:
        if path and Path(path).is_file():
            return ImageFont.truetype(path, max(8, round(size*state.k)))
    raise ValueError("请设置 FILMSET_FONT 中文字体")


def background():
    state.image = state.paper.copy()
    state.draw = ImageDraw.Draw(state.image, "RGBA")


def begin(t):
    row = rows[max(0, bisect_right(times, t)-1)]
    state.n = row["n"]
    state.t = t
    state.dt = t - row["start"]
    state.d = row["end"] - row["start"]
    state.p = min(1, max(0, state.dt / state.d))
    background()
    return state.n, state.p, state.dt


def subtitle():
    if not state.sub:
        return
    i = bisect_right(cueTimes, state.t)-1
    if i >= 0 and state.t < cues[i]["b"]:
        k = state.k
        state.draw.text((960*k, 976*k), cues[i]["text"], "#F7F8FB", font=font(42), anchor="mm")


def finish():
    return state.image
