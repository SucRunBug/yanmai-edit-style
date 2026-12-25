"""Offline Canvas compositor for the approved silent motion styles."""

import base64
import io
from fractions import Fraction
from pathlib import Path

import av
import numpy as np
from PIL import Image
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

ASSETS = Path(__file__).resolve().parents[1] / "assets"


def draw(track, plates, indices=None):
    w, h, fps = (track[k] for k in ("width", "height", "fps"))
    count = len(track["frames"])
    if indices is None:
        indices = range(count)
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(channel="chrome", headless=True)
        except PlaywrightError:
            browser = pw.chromium.launch(headless=True)
        try:
            page = browser.new_page(offline=True)
            page.set_content(
                f'<div id="stage" data-fps="{fps}" data-duration="{count / fps}">'
                f'<canvas id="frame" width="{w}" height="{h}"></canvas></div>'
            )
            page.evaluate("cfg=>{window.TRACK=cfg;window.PLATES={}}", track)
            for name, path in plates.items():
                data = base64.b64encode(Path(path).read_bytes()).decode("ascii")
                page.evaluate(
                    "([k,b])=>{window.PLATES[k]='data:image/png;base64,'+b}",
                    [name, data],
                )
            engine = (
                "outline-v1.js" if track.get("style") == "outline" else "mark-v1.js"
            )
            if track.get("style") == "equation":
                engine = "equation-v1.js"
            page.add_script_tag(
                content=(ASSETS / engine).read_text(encoding="utf-8-sig")
            )
            page.evaluate("window.paperReady")
            for n in indices:
                data = page.evaluate(
                    """n=>{
                  const f=document.getElementById('frame');
                  if(window.drawFrame(n)!==n)throw Error('frame seek');
                  return f.toDataURL('image/png').split(',')[1]
                }""",
                    n,
                )
                yield Image.open(io.BytesIO(base64.b64decode(data))).convert("RGB")
        finally:
            browser.close()


def write(track, out, checks, plates=None):
    name = "outline" if track.get("style") == "outline" else "mark"
    if track.get("style") == "equation":
        name = "equation"
    w, h, fps = (track[k] for k in ("width", "height", "fps"))
    expected = []
    tmp = out / f"{name}.tmp.mp4"
    with av.open(str(tmp), "w", options={"movflags": "+faststart"}) as movie:
        v = movie.add_stream("libx264", rate=fps)
        v.width, v.height, v.pix_fmt = w, h, "yuv420p"
        v.options = {
            "crf": "12",
            "preset": "fast",
            "g": "12",
            "bf": "0",
            "tune": "animation",
        }
        for n, img in enumerate(
            draw(track, plates or {"source.png": out / "source.png"})
        ):
            expected.append(np.asarray(img.resize((120, 68)), dtype="i2"))
            # Match the accepted limited-range paper white in a decoded round trip.
            if name in ("outline", "equation"):
                rgb = np.asarray(
                    img.point(
                        [
                            min(x + offset, 255)
                            for offset in (2, 1, 1)
                            for x in range(256)
                        ]
                    )
                )
            else:
                rgb = np.minimum(np.asarray(img), 253) + np.uint8(2)
            f = av.VideoFrame.from_ndarray(rgb, format="rgb24")
            f.pts, f.time_base = n, Fraction(1, fps)
            for p in v.encode(f):
                movie.mux(p)
        for p in v.encode():
            movie.mux(p)
    errors = []
    tw, th = (480, round(480 * h / w)) if w >= h else (270, round(270 * h / w))
    sheet = Image.new("RGB", (3 * tw + 8, 2 * th + 4), "#131821")
    with av.open(str(tmp)) as movie:
        s = movie.streams.video[0]
        if (
            len(movie.streams) != 1
            or s.width != w
            or s.height != h
            or s.average_rate != fps
        ):
            raise RuntimeError("声轨或画面规格异常")
        for n, f in enumerate(movie.decode(s)):
            if f.pts * f.time_base != Fraction(n, fps):
                raise RuntimeError(f"第 {n} 帧时间戳异常")
            decoded = Image.fromarray(f.to_ndarray(format="rgb24"))
            errors.append(
                float(
                    np.abs(np.asarray(decoded.resize((120, 68))) - expected[n]).mean()
                )
            )
            for i, j in enumerate(checks):
                if n == j:
                    sheet.paste(
                        decoded.resize((tw, th), Image.Resampling.LANCZOS),
                        (i % 3 * (tw + 4), i // 3 * (th + 4)),
                    )
    if len(errors) != len(track["frames"]) or max(errors) > 5:
        raise RuntimeError("成片回读异常，未发布。检查解码帧数、编码色差及时间基准。")
    sheet.save(out / "proof.jpg", quality=94)
    tmp.rename(out / f"{name}.mp4")
    return {
        "frames": len(errors),
        "fps": fps,
        "size": [w, h],
        "audio": False,
        "captions": False,
        "sample_frames": checks,
        "encode_thumbnail_mae_max": round(max(errors), 3),
    }
