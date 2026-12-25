"""Adapt the approved camera motion to a new flat object and an RGBA subject."""

import argparse
import csv
import hashlib
import json
import math
from fractions import Fraction
from functools import lru_cache
from pathlib import Path

import av
import numpy as np
from PIL import Image, ImageDraw, ImageOps

root = Path(__file__).resolve().parents[1]
preset = root / "assets/reveal-v1.json"


def read(p):
    return json.loads(p.read_text("utf8"))


def save(p, v):
    p.write_text(json.dumps(v, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


def need(c, reason):
    if not c:
        raise ValueError(reason)


def plan(path):
    job = read(path)
    motion = read(preset)
    src = path.parent / job["source"]
    person = path.parent / job["person"]
    rate = job.get("fps", 30)
    duration = float(job.get("seconds", 128 / 30))
    need(type(rate) is int and 1 <= rate <= 120, "fps 请用整数帧率")
    N = round(rate * duration)
    need(N >= 8 and duration > 0, "过渡帧数不足，直接切真人或重新安排时长")
    files = sorted(person.glob("*.png")) if person.is_dir() else [person]
    need(files and all(p.is_file() for p in files), "缺少透明人像")
    if len(files) > N:
        files = files[-N:]
    left = top = 10**9
    right = bottom = 0
    size = None
    for file in files:
        with Image.open(file) as f:
            if size is None:
                size = f.size
            need(
                f.size == size and "A" in f.getbands(),
                "需要同画幅、含 Alpha 通道的人像序列",
            )
            a = f.getchannel("A")
            need(
                a.getextrema()[0] < 10 and a.getextrema()[1] > 128,
                "人像必须有透明背景及可见前景",
            )
            box = a.point(lambda v: 255 if v > 10 else 0).getbbox()
            left = min(left, box[0])
            top = min(top, box[1])
            right = max(right, box[2])
            bottom = max(bottom, box[3])
    with Image.open(src) as im:
        W, H = ImageOps.exif_transpose(im).size
    l, t, r, b = map(float, job["box"])
    need(0 <= l < r <= W and 0 <= t < b <= H, "落点框必须在原图内部")
    w, h = map(int, job.get("canvas", (W - W % 2, H - H % 2)))
    need(
        min(w, h) > 0 and not (w % 2 or h % 2) and abs((w / h) / (W / H) - 1) < 0.005,
        "先按成片比例裁好主体图。输出宽高须为偶数。",
    )
    side = job.get("side", "auto")
    if side == "auto":
        side = (
            "left"
            if (l + r) / 2 < W * 0.43
            else "right"
            if (l + r) / 2 > W * 0.57
            else "center"
        )
    need(side in ("center", "right", "left"), "side 可选 auto、left、right 或 center")
    ar = (right - left) / (bottom - top)
    ph = min(b - t, (r - l) / ar)
    pw = ph * ar
    # Fit the union of all actor mattes once; no per-frame change of basis.
    x = (l + r) / 2
    y = b - ph / 2
    target_x = dict(left=0.33, center=0.5, right=0.67)[side] * W
    goal = float(job.get("endHeight", 0.57))
    need(0 < goal < 0.94, "endHeight 是终幅人像高度相对画面的比例")
    zoom = min(H * goal / ph, 0.82 * W / pw)
    need(zoom > 1.04, "人像初始过大。缩小框或直接切真人")
    tx = min(max(target_x - x * zoom, W - W * zoom), 0)
    ty = min(max(0.5 * H - y * zoom, H - H * zoom), 0)
    end_x = x * zoom + tx
    end_y = y * zoom + ty
    need(
        end_x >= pw * zoom / 2 - 0.01
        and end_x + pw * zoom / 2 <= W + 0.01
        and end_y >= ph * zoom / 2 - 0.01
        and end_y + ph * zoom / 2 <= H + 0.01,
        "出场落点太靠边，改用靠内的区域或降低 endHeight",
    )
    ref = np.array(motion["rows"])
    ref_f = np.linspace(0, len(ref) - 1, N)
    cols = {
        k: np.interp(ref_f, np.arange(len(ref)), ref[:, i])
        for i, k in enumerate(motion["columns"])
    }
    curve = (cols["zoom"] - 1) / (ref[-1, 0] - 1)

    def first(c):
        return int(np.flatnonzero(c)[0])

    head = first(cols["live"] >= 0.09)
    solid = first(cols["live"] >= 0.99)
    rest = first(curve >= 0.99999)
    target_end = float(job.get("endInk", 0.22))
    need(0 <= target_end <= 1, "endInk 应在 0–1 之间")
    ink = (cols["print_r"] + cols["print_g"] + cols["print_b"]) / 3
    ink = 1 - (1 - ink) / (1 - ink[-1]) * (1 - target_end)
    rows = []
    for i, u in enumerate(curve):
        z = 1 + (zoom - 1) * u
        ox = tx * u
        oy = ty * u
        # Preserve real-time cadence. Hold the first pose when pre-roll is short.
        actor = max(0, i - N + len(files))
        rows.append(
            dict(
                frame=i,
                actor=actor,
                zoom=float(z),
                ox=float(ox),
                oy=float(oy),
                left=float((x - pw / 2) * z + ox),
                top=float((y - ph / 2) * z + oy),
                width=float(pw * z),
                height=float(ph * z),
                print=float(ink[i]),
                imprint=float(max(0, min(1 - cols["live"][i], cols["engraving"][i]))),
                opacity=float(cols["live"][i]),
            )
        )
    warnings = []
    if len(files) == 1:
        warnings.append("静照适配，真人接话需另接实拍。")
    if N - len(files) > solid and len(files) > 1:
        warnings.append("开头将定格首张，检查真人开始转动的时机。")
    if bottom - top < ph * zoom * h / H * 0.7:
        warnings.append("人像分辨率偏低，请看眼睛和发丝。")
    if w * zoom / W > 1.65:
        warnings.append("推近幅度较大，留意底图细节。")
    if head / rate < 0.5 or (N - rest) / rate < 0.22:
        warnings.append("认物或落稳时间较短，视口播适当延长。")
    if abs(end_x - target_x) > W * 0.12:
        warnings.append("为避免露出画外，终幅人像位置已约束。检查构图。")
    p = dict(
        version="reveal-v1",
        count=N,
        fps=rate,
        canvas=[w, h],
        source=[W, H],
        box=[l, t, r, b],
        side=side,
        poseCrop=[left, top, right, bottom],
        appear=head,
        solid=solid,
        settle=rest,
        finalZoom=zoom,
        finalCenter=[end_x / W, end_y / H],
        firstVisibleActor=files[rows[head]["actor"]].name,
        lastActor=files[-1].name,
        warnings=warnings,
    )
    return job, p, rows, src, files


def affine(im, w, h, sx, sy, x, y):
    return im.transform(
        (w, h),
        Image.Transform.AFFINE,
        (1 / sx, 0, -x / sx, 0, 1 / sy, -y / sy),
        resample=Image.Resampling.BICUBIC,
    )


def render(path, dest, dry=False):
    job, p, rows, src, files = plan(path)
    if dry:
        print(json.dumps(p, ensure_ascii=False))
        return
    need(
        not dest.exists() or not any(dest.iterdir()),
        "请选择新的输出目录，保留之前的版本",
    )
    dest.mkdir(parents=True, exist_ok=True)
    save(dest / "plan.json", p)
    save(
        dest / "job.json",
        {
            **job,
            "source": str(src.resolve()),
            "person": str((path.parent / job["person"]).resolve()),
        },
    )
    with (dest / "timeline.csv").open("w", newline="", encoding="utf-8") as f:
        wr = csv.DictWriter(f, fieldnames=list(rows[0]))
        wr.writeheader()
        wr.writerows(rows)
    W, H = p["source"]
    w, h = p["canvas"]
    fps = p["fps"]
    p["count"]
    paper = tuple(job.get("backdrop", [250, 249, 246]))
    bg = Image.new("RGB", (W, H), paper)
    with Image.open(src) as f:
        fg = ImageOps.exif_transpose(f).convert("RGBA")
    bg.paste(fg, mask=fg.getchannel("A"))
    base = Image.new("RGB", (w, h), paper)

    @lru_cache(maxsize=2)
    def actor(i):
        with Image.open(files[i]) as a:
            return a.convert("RGBA").crop(p["poseCrop"])

    plate = actor(0)
    imprint = ImageOps.colorize(
        plate.convert("L"), tuple(job.get("tint", [73, 59, 48])), paper
    )
    imprint.putalpha(plate.getchannel("A"))
    name = dest / "reveal.mp4"
    with av.open(str(name), "w", options={"movflags": "+faststart"}) as out:
        st = out.add_stream("libx264", rate=fps)
        st.width = w
        st.height = h
        st.pix_fmt = "yuv420p"
        st.options = {"crf": "15", "preset": "fast"}
        for k in rows:
            z = k["zoom"]
            im = affine(
                bg, w, h, z * w / W, z * h / H, k["ox"] * w / W, k["oy"] * h / H
            )
            im = Image.blend(base, im, k["print"])
            # One composited subject. Fade the initial ink into live footage with no double exposure.
            a = k["opacity"]
            b = k["imprint"] * float(job.get("imprint", 0.17))
            mass = min(1, a + b)
            if mass > 0:
                live = actor(k["actor"])
                overlay = (
                    Image.blend(
                        imprint.convert("RGBa"), live.convert("RGBa"), a / (a + b)
                    )
                    if b
                    else live.convert("RGBa")
                )
                dw = k["width"] * w / W
                dh = k["height"] * h / H
                left = k["left"] * w / W
                top = k["top"] * h / H
                ix = math.floor(left)
                iy = math.floor(top)
                # Filter in premultiplied alpha to avoid a light fringe.
                if overlay.width > dw * 1.25:
                    overlay = overlay.resize(
                        (math.ceil(dw * 1.2), math.ceil(dh * 1.2)),
                        Image.Resampling.LANCZOS,
                    )
                tile = affine(
                    overlay,
                    math.ceil(dw) + 1,
                    math.ceil(dh) + 1,
                    dw / overlay.width,
                    dh / overlay.height,
                    left - ix,
                    top - iy,
                ).convert("RGBA")
                mask = tile.getchannel("A")
                if mass < 1:
                    mask = mask.point(lambda v: v * mass)
                im.paste(tile, (ix, iy), mask)
            fr = av.VideoFrame.from_ndarray(np.asarray(im), format="rgb24")
            fr.pts = k["frame"]
            fr.time_base = Fraction(1, fps)
            for pkt in st.encode(fr):
                out.mux(pkt)
        for pkt in st.encode():
            out.mux(pkt)
    result = inspect(name, p, rows, dest)
    print(json.dumps(result, ensure_ascii=False))


def inspect(name, p, rows, dest):
    n = p["count"]
    w, h = p["canvas"]
    marks = [
        0,
        p["appear"],
        p["solid"],
        (p["settle"] + p["solid"]) // 2,
        p["settle"],
        n - 1,
    ]
    thumb_w = min(380, round(312 * w / h))
    thumb_h = round(thumb_w * h / w)
    pad = 23
    sheet = Image.new("RGB", (3 * thumb_w, 2 * (thumb_h + pad)), (31, 31, 30))
    text = ImageDraw.Draw(sheet)
    count = 0
    with av.open(str(name)) as movie:
        need(
            len(movie.streams) == 1 and len(movie.streams.video) == 1,
            "输出应只有视频轨",
        )
        for i, f in enumerate(movie.decode(video=0)):
            need(
                f.pts * f.time_base == Fraction(i, p["fps"])
                and (f.width, f.height) == (w, h),
                "帧率或画幅异常",
            )
            count += 1
            if i in marks:
                for j, k in enumerate(marks):
                    if i != k:
                        continue
                    x = (j % 3) * thumb_w
                    y = (j // 3) * (thumb_h + pad)
                    sheet.paste(
                        f.to_image().resize(
                            (thumb_w, thumb_h), Image.Resampling.LANCZOS
                        ),
                        (x, y),
                    )
                    text.text(
                        (x + 7, y + thumb_h + 3),
                        f"F{i:03}   {i / p['fps']:.2f} s",
                        fill="white",
                        font_size=13,
                    )
    need(count == n, "输出帧数不符")
    need(
        all(
            k["left"] >= -0.01
            and k["top"] >= -0.01
            and k["left"] + k["width"] <= p["source"][0] + 0.01
            and k["top"] + k["height"] <= p["source"][1] + 0.01
            for k in rows
        ),
        "主体越界",
    )
    sheet.save(dest / "proof.jpg", quality=92)
    result = dict(
        frames=count,
        canvas=p["canvas"],
        fps=p["fps"],
        audio=0,
        subjectInBounds=True,
        keyframes=marks,
        warnings=p["warnings"],
        sha256=hashlib.sha256(name.read_bytes()).hexdigest(),
    )
    save(dest / "check.json", result)
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("job", type=Path)
    ap.add_argument("dest", type=Path, nargs="?")
    ap.add_argument("--plan", action="store_true")
    a = ap.parse_args()
    if a.dest is None and not a.plan:
        ap.error("请指定输出目录")
    try:
        render(a.job, a.dest, a.plan)
    except (ValueError, FileNotFoundError, KeyError) as e:
        ap.error(str(e))
