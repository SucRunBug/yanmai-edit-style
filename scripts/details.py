"""Adapt the approved S22 beats to measured source regions. No reference media needed."""

import argparse
import csv
import itertools
import json
import math
from fractions import Fraction
from pathlib import Path

import av
import numpy as np
from fonts import typeface
from PIL import Image, ImageDraw, ImageFont, ImageOps

HERE = Path(__file__).resolve().parents[1]
REF = json.loads((HERE / "assets/details-v1.json").read_text(encoding="utf-8-sig"))


def save(file, x):
    file.write_text(
        json.dumps(x, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def near(a, b, p):
    dx, dy = b[0] - a[0], b[1] - a[1]
    u = max(
        0,
        min(
            1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / max(0.001, dx * dx + dy * dy)
        ),
    )
    return math.hypot(p[0] - a[0] - u * dx, p[1] - a[1] - u * dy)


def side(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def crosses(a, b, c, d):
    return side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0


def slots(points, ends):
    # Preserve the spoken order of arrivals, independently assign physical slots.
    def cost(order):
        overlaps = 0
        crossings = 0
        length = 0
        for i, p in enumerate(points):
            q = ends[order[i]]
            length += math.dist(p[:2], q)
            for j, s in enumerate(points):
                if i != j and near(p, q, s) < s[2] + 3:
                    overlaps += 1
                if i < j and crosses(p, q, s, ends[order[j]]):
                    crossings += 1
        return crossings + overlaps, overlaps, crossings, length

    best = min(itertools.permutations(range(len(points))), key=cost)
    return best, cost(best)


def plan(job, size):
    W, H = map(int, job.get("canvas", [1920, 1080]))
    fps = job.get("fps", 30)
    require(
        W % 2 == H % 2 == 0
        and min(W, H) >= 320
        and isinstance(fps, int)
        and 1 <= fps <= 120,
        "画布用偶数宽高，fps 用整数",
    )
    total = round(float(job.get("seconds", 220 / 30)) * fps)
    items = job["targets"]
    n = len(items)
    require(1 <= n <= 5, "本模板一次处理 1–5 项，更多请按口播分组")
    require(total >= 8, "时长过短")
    zmax = float(job.get("zoom", 1 / REF["camera"][0][0]))
    require(1 <= zmax <= 1.55, "缩放倍率用 1–1.55，或先调整底图")
    sw, sh = size
    scale = min(W * 0.90 / sw, H * 0.52 / sh)
    ox = (W - sw * scale) / 2
    oy = 0.068 * H + (0.52 * H - sh * scale) / 2
    step = min(0.223 * H, W * 0.89 / n)
    rad = min(0.084 * H, 0.387 * step)
    dest = [[W / 2 + (k - (n - 1) / 2) * step, 0.767 * H] for k in range(n)]
    notes = []
    points = []
    explicit = ["cue" in a for a in items]
    require(all(explicit) or not any(explicit), "请给每项 cue，或统一省略")
    for a in items:
        x, y, r = map(float, a["circle"])
        require(r > 0 and r <= x <= sw - r and r <= y <= sh - r, "取样超出原图边界")
        require(a["label"].strip() and "\n" not in a["label"], "用一行短名称")
        require(
            all(
                math.hypot(x * scale + ox - u, y * scale + oy - v) > 0.01
                for u, v, _ in points
            ),
            "两个落点重复",
        )
        points.append([ox + x * scale, oy + y * scale, r * scale])
        if r * scale >= rad:
            notes.append(a["label"] + " 的圆片未比原位更大，确认是否仅需描边")
        if r * 1.6 < rad:
            notes.append(a["label"] + " 的裁片像素少于显示尺寸，需看原始细节是否足够")
    order, cost = slots(points, dest)
    if cost[0]:
        notes.append("连线可能交叉或穿过其他目标，请看小图，必要时分镜")
    default = np.interp(np.arange(n), np.arange(5), REF["pops"])
    if n != 5:
        default = np.linspace(REF["pops"][0], REF["pops"][-1], n)
    cues = (
        [round(float(it["cue"]) * fps) for it in items]
        if all(explicit)
        else [round(t * (total - 1) / 219) for t in default]
    )
    require(
        all(a < b for a, b in zip(cues, cues[1:])),
        "样本到达顺序应与口播相符，过密时分组或提前铺开",
    )
    require(cues[0] >= 3 and cues[-1] < total - 1, "首项需留画圈引线时间，末项需留读")
    layers = []
    for i, (a, f) in enumerate(zip(items, cues)):
        ref = REF["layers"][i]
        before = REF["pops"][i] - ref["first"]
        factor = fps / 30 if all(explicit) else (total - 1) / 219
        pre = min(f, max(2, round(before * factor)))
        start = f - pre
        fade = max(1, round((len(ref["keys"]) - 1 - before) * factor))
        require(start >= 0 and f + fade < total, "请提前放样本，让最后一个名称能显全")
        if i and f - cues[i - 1] < 0.38 * fps:
            notes.append("相邻项较密，可从上句提前开始")
        layers.append(
            dict(
                label=a["label"],
                circle=a["circle"],
                at=points[i],
                slot=order[i],
                dest=dest[order[i]],
                start=start,
                pop=f,
                solid=f + fade,
                referencePop=before,
            )
        )
    if (total - 1 - layers[-1]["solid"]) / fps < 0.58:
        notes.append("末尾停读较短，考虑提前出样本")
    if layers[0]["start"] / fps < 0.2:
        notes.append("全貌停留较短，确认上一镜已认清对象")
    return dict(
        canvas=[W, H],
        fps=fps,
        count=total,
        sourceSize=size,
        offset=[ox, oy],
        scale=scale,
        step=step,
        radius=rad,
        zoom=zmax,
        targets=layers,
        warnings=sorted(set(notes)),
    )


def states(p):
    n = p["count"]
    cam = np.array(REF["camera"])
    k = np.interp(np.linspace(0, 219, n), np.arange(220), cam[:, 0])
    z = (1 + (p["zoom"] - 1) * (k - k[0]) / (k[-1] - k[0])) / p["zoom"]
    rows = []
    for i, item in enumerate(p["targets"]):
        data = np.asarray(REF["layers"][i]["keys"])
        f = item["pop"]
        b = item["referencePop"]
        t = np.interp(
            np.arange(n), [item["start"] - 1, f, item["solid"]], [-1, b, len(data) - 1]
        )
        xy = np.arange(-1, len(data))
        curve = np.vstack([np.zeros(4), data])
        out = np.stack([np.interp(t, xy, a) for a in curve.T], 1)
        out[:, 2] = (np.arange(n) >= f).astype(float)
        rows.append(out)
    return z, np.stack(rows, 1)


def build(job, src, p, out, parent):
    W, H = p["canvas"]
    k = 2
    w, h = W * k, H * k
    font = typeface(job, parent)

    def pos(x, y):
        return round(x * k), round(y * k)

    base = Image.new("RGB", (w, h), tuple(job.get("background", [37, 37, 37])))
    base.paste(
        src.resize(
            pos(src.width * p["scale"], src.height * p["scale"]),
            Image.Resampling.LANCZOS,
        ),
        pos(*p["offset"]),
    )
    assets = []
    R = round(p["radius"] * k)
    S = 2 * R
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, S - 1, S - 1), fill=255)
    for i, it in enumerate(p["targets"]):
        x, y, r = it["circle"]
        detail = src.resize(
            (S, S), Image.Resampling.LANCZOS, box=(x - r, y - r, x + r, y + r)
        )
        detail.putalpha(mask)
        detail.save(out / f"sample-{i + 1}.png")
        cap = it["label"]
        size = round(h * 0.048)
        f = ImageFont.truetype(font, size)
        while f.getlength(cap) > p["step"] * k * 0.92 and size > 1:
            size -= 1
            f = ImageFont.truetype(font, size)
        require(size >= 0.027 * h, "标签过长，使用短名或拆组")
        assets.append((detail, f))
    return base, assets


def compose(base, assets, p, values, z):
    W, H = p["canvas"]
    w, h = base.size
    ink = (255, 255, 255)
    width = max(2, round(0.0042 * h))

    def pos(x, y):
        return round(x * 2), round(y * 2)

    im = base.copy()
    d = ImageDraw.Draw(im)

    def circ(cx, cy, r):
        return (cx - r, cy - r, cx + r, cy + r)

    for item, (ring, line, _, _) in zip(p["targets"], values):
        x, y, r = item["at"]
        u, v = item["dest"]
        R = p["radius"]
        if ring > 0:
            d.arc(
                circ(2 * x, 2 * y, 2 * r + width / 2),
                -90 - 360 * ring,
                -90,
                fill=ink,
                width=width,
            )
        if line > 0:
            dist = math.hypot(u - x, v - y)

            def q(t):
                return pos(x + (u - x) * t / dist, y + (v - y) * t / dist)

            end = r + (dist - r - R) * line
            for t in np.arange(r, end, 0.021 * h / 2):
                d.line([q(t), q(min(t + 0.0105 * h / 2, end))], fill=ink, width=width)
    for item, asset, (_, _, shown, alpha) in zip(p["targets"], assets, values):
        u, v = pos(*item["dest"])
        pic, f = asset
        R = pic.width // 2
        if shown:
            im.paste(pic, (u - R, v - R), pic)
            d.ellipse(circ(u, v, R), outline=ink, width=width)
        if alpha > 0:
            bg = base.getpixel((u, round(h * 0.916)))
            d.text(
                (u, h * 0.915),
                item["label"],
                font=f,
                anchor="mm",
                fill=tuple(round(a * (1 - alpha) + 255 * alpha) for a in bg),
            )
    # Scale around one shared pivot in the full composition, including labels.
    q = round(w * z)
    b = round(h * z)
    full = Image.new("RGB", (w, h), base.getpixel((0, 0)))
    full.paste(
        im.resize((q, b), Image.Resampling.BILINEAR), ((w - q) // 2, (h - b) // 2)
    )
    return full.resize((W, H), Image.Resampling.LANCZOS)


def run(path, dest, dry):
    job = json.loads(path.read_text(encoding="utf-8-sig"))
    with Image.open(path.parent / job["source"]) as im:
        src = ImageOps.exif_transpose(im).convert("RGB")
    p = plan(job, src.size)
    z, val = states(p)
    if dry:
        print(json.dumps(p, ensure_ascii=False))
        return
    require(not dest.exists() or not any(dest.iterdir()), "请用新目录保留旧版")
    dest.mkdir(parents=True, exist_ok=True)
    src.save(dest / "source.png")
    save(dest / "job.json", {**job, "source": "source.png"})
    save(dest / "plan.json", p)
    with (dest / "timeline.csv").open("w", newline="", encoding="utf-8") as f:
        wr = csv.writer(f)
        wr.writerow(
            ["frame", "scale"]
            + [
                f"{s}{i + 1}"
                for i in range(len(p["targets"]))
                for s in ["ring", "line", "sample", "label"]
            ]
        )
        for i, v in enumerate(val):
            wr.writerow([i, round(z[i], 7), *v.ravel().round(6)])
    base, parts = build(job, src, p, dest, path.parent)
    W, H = p["canvas"]
    fps = p["fps"]
    mp4 = dest / "details.mp4"
    with av.open(str(mp4), "w", options={"movflags": "+faststart"}) as o:
        st = o.add_stream("libx264", rate=fps)
        st.width = W
        st.height = H
        st.pix_fmt = "yuv420p"
        st.options = {"crf": "14", "preset": "fast"}
        for i, v in enumerate(val):
            fr = av.VideoFrame.from_ndarray(
                np.asarray(compose(base, parts, p, v, z[i])), format="rgb24"
            )
            fr.time_base = Fraction(1, fps)
            fr.pts = i
            for pkt in st.encode(fr):
                o.mux(pkt)
        for pkt in st.encode():
            o.mux(pkt)
    ts = p["targets"]
    marks = [
        0,
        ts[0]["start"] + 1,
        ts[0]["pop"],
        ts[len(ts) // 2]["pop"],
        ts[-1]["solid"],
        p["count"] - 1,
    ]
    tw = min(360, round(300 * W / H))
    th = round(tw * H / W)
    proof = Image.new("RGB", (3 * tw, 2 * (th + 22)), "#171818")
    d = ImageDraw.Draw(proof)
    count = 0
    with av.open(str(mp4)) as a:
        require(len(a.streams.video) == len(a.streams) == 1, "输出应只有视频轨")
        for i, f in enumerate(a.decode(video=0)):
            require(
                (f.width, f.height) == (W, H)
                and f.pts * f.time_base == Fraction(i, fps),
                "画幅或时间异常",
            )
            count += 1
            for j, t in enumerate(marks):
                if t != i:
                    continue
                x = j % 3 * tw
                y = j // 3 * (th + 22)
                proof.paste(
                    f.to_image().resize((tw, th), Image.Resampling.LANCZOS), (x, y)
                )
                d.text(
                    (x + 5, y + th + 2),
                    f"F{i:03d}     {i / fps:.2f} s",
                    fill="white",
                    font_size=13,
                )
    require(count == p["count"], "帧数异常")
    proof.save(dest / "proof.jpg", quality=92)
    result = dict(
        frames=count,
        fps=fps,
        audio=0,
        marks=marks,
        onsets=[t["pop"] for t in ts],
        warnings=p["warnings"],
    )
    save(dest / "check.json", result)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("job", type=Path)
    ap.add_argument("dest", nargs="?", type=Path)
    ap.add_argument("--plan", action="store_true")
    a = ap.parse_args()
    if a.dest is None and not a.plan:
        ap.error("请指定输出目录")
    try:
        run(a.job, a.dest, a.plan)
    except (KeyError, ValueError, OSError) as e:
        ap.error(str(e))
