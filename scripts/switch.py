"""Two subjects in separate speech blocks. Use the approved motion curves with new, evidenced assets."""

import argparse
import csv
import hashlib
import json
import math
from fractions import Fraction
from pathlib import Path

import av
import numpy as np
from fonts import typeface
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

REF = json.loads(
    (Path(__file__).resolve().parents[1] / "assets/switch-v1.json").read_text(
        encoding="utf-8-sig"
    )
)
L = Image.Resampling.LANCZOS


def save(p, d):
    p.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def require(x, s):
    if not x:
        raise ValueError(s)


def picture(path):
    with Image.open(path) as im:
        return ImageOps.exif_transpose(im).convert("RGBA")


def interp(seq, f):
    a = max(0, min(len(seq) - 1, f))
    k = int(a)
    t = a - k
    return np.asarray(seq[k]) * (1 - t) + np.asarray(seq[min(k + 1, len(seq) - 1)]) * t


def prepare(job, parent, out):
    fps = job.get("fps", 30)
    w, h = job.get("canvas", [1920, 1080])
    groups = job["groups"]
    require(
        isinstance(fps, int)
        and 20 <= fps <= 60
        and min(w, h) >= 360
        and w % 2 == h % 2 == 0
        and w * 9 == 16 * h,
        "使用偶数尺寸 16:9 横画幅，整数帧率 20–60",
    )
    require(
        len(groups) == 2 and len({g["name"].strip() for g in groups}) == 2,
        "需两个不同主体",
    )
    total = round(job["seconds"] * fps)
    cut = float(job["switch"])
    start = cut - 0.48
    p = dict(
        canvas=[w, h],
        fps=fps,
        frames=total,
        switch=cut,
        groups=[],
        font=typeface(job, parent),
    )
    require(1.7 < cut < total / fps - 1.7, "留出两组说明和换边时间")
    for j, g in enumerate(groups):
        src = picture(parent / g["image"])
        key = "AB"[j]
        fn = key + ".png"
        src.save(out / fn)
        items = g["items"]
        n = len(items)
        require(2 <= n <= 4, "适配器每组 2–4 项，过多则分段，单点可直接给实拍")
        name = g["name"].strip()
        require(name and len(name) <= 12, "主体需清楚短名")
        group = dict(name=name, file=fn, items=[], side="left" if j == 0 else "right")
        p["groups"].append(group)
        last = -1
        for k, obj in enumerate(items):
            cue = float(obj["cue"])
            label = obj["label"].strip()
            require(
                label and len(label) <= 8 and "\n" not in label,
                "条目改成可一眼读完的短词",
            )
            require(cue - last >= 0.30 - 1e-6, "按口播顺序给每项独立词点，过密先合并")
            last = cue
            require(
                bool(obj.get("crop")) != bool(obj.get("photo")),
                "每项只给一处有效 crop 或一张对应 photo",
            )
            if obj.get("crop"):
                a, b, c, d = obj["crop"]
                require(
                    0 <= a < c <= src.width
                    and 0 <= b < d <= src.height
                    and c - a == d - b,
                    "crop 为主体原图内的正方形 [左,上,右,下]，勿切掉辨别特征",
                )
                detail = src.crop((a, b, c, d))
            else:
                detail = picture(parent / obj["photo"])
            require(min(detail.size) >= 64, "局部图分辨率太低")
            file = key + str(k + 1) + ".png"
            detail.save(out / file)
            curve = "reverse" if j else ("quick" if k in (0, n - 1) else "standard")
            # cue is the spoken feature, close to where lettering becomes readable.
            lead = 0.34 if j else 0.30
            enter = cue - lead
            settle = enter + (len(REF["curves"][curve]) - 1) / 30
            leave = None if j else start - k * 0.10
            require(
                enter >= (cut + 0.01 if j else 0.50) - 1e-6,
                "第一条太早，向前借引出主体的时间或推迟条目",
            )
            require(
                (leave if j == 0 else total / fps) - settle >= 0.36,
                "列表未读完，请缩短条目或留出停读时间",
            )
            group["items"].append(
                dict(
                    id=key + str(k + 1),
                    label=label,
                    file=file,
                    curve=curve,
                    cue=cue,
                    enter=round(enter, 6),
                    hold=round(settle, 6),
                    exit=None if j else round(leave, 6),
                    index=k,
                )
            )
    return p


def timeline(p):
    for f in range(p["frames"]):
        t = f / p["fps"]
        push = float(interp(REF["push"], 30 * t))
        slide = float(interp(REF["switch"], 30 * (t - p["switch"] + 0.48)))
        state = dict(
            frame=f, time=round(t, 6), push=round(push, 6), slide=round(slide, 6)
        )
        for g in p["groups"]:
            for it in g["items"]:
                v = None
                offset = it["exit"]
                if t >= it["enter"]:
                    v = interp(REF["curves"][it["curve"]], (t - it["enter"]) * 30)
                    if offset is not None and t >= offset:
                        age = (t - offset) * 30
                        seq = REF["curves"]["out"]
                        v = interp(seq, age) if age < len(seq) else None
                for k, col in enumerate(REF["columns"]):
                    state[it["id"] + "_" + col] = (
                        None if v is None else round(float(v[k]), 3)
                    )
        yield state


def ink(s, px, maxw, font, shade=False):
    for size in range(round(px), max(9, round(px * 0.57)), -1):
        ff = ImageFont.truetype(font, size)
        l, t, r, b = ff.getbbox(s)
        if r - l <= maxw:
            break
    else:
        raise ValueError("文字过长，请改短 " + s)
    pad = math.ceil(size * 0.25)
    im = Image.new("RGBA", (r - l + 2 * pad, b - t + 2 * pad))
    if shade:
        ImageDraw.Draw(im).text(
            (pad - l + size * 0.05, pad - t + size * 0.06),
            s,
            font=ff,
            fill=(0, 0, 0, 176),
        )
        im = im.filter(ImageFilter.GaussianBlur(size * 0.062))
    ImageDraw.Draw(im).text((pad - l, pad - t), s, font=ff, fill="white")
    return im


def pill(height, width, light, flip):
    r = height
    im = Image.new("RGBA", (width * 2, r * 2))
    d = ImageDraw.Draw(im)
    color = (138, 193, 136) if light else (101, 165, 109)
    d.ellipse((0, 0, r * 2 - 1, r * 2 - 1), fill=color)
    d.rectangle((r, 0, width * 2, 2 * r - 1), fill=color)
    im = im.resize((width, height), L)
    return ImageOps.mirror(im) if flip else im


def build(p, out):
    w, h = p["canvas"]
    z = w / 1920
    assets = {}
    font = p["font"]
    for j, g in enumerate(p["groups"]):
        main = ImageOps.contain(
            picture(out / g["file"]), (int(0.50 * w), int(0.55 * h)), L
        )
        title = ink(g["name"], h * 0.073, w * 0.46, font)
        art = Image.new("RGBA", (round(0.54 * w), round(0.72 * h)))
        art.alpha_composite(
            main, ((art.width - main.width) // 2, int(0.43 * h - main.height / 2))
        )
        art.alpha_composite(title, ((art.width - title.width) // 2, round(0.04 * h)))
        assets[j] = art
        for it in g["items"]:
            k = it["index"]
            dia = round(244 * z)
            r = round(269.4 * z)
            ic = ImageOps.fit(picture(out / it["file"]), (dia, dia), L)
            mask = Image.new("L", (dia * 3, dia * 3))
            ImageDraw.Draw(mask).ellipse(
                (0, 0, mask.width - 1, mask.height - 1), fill=255
            )
            circ = Image.new("RGBA", ic.size)
            circ.paste(ic, (0, 0), mask.resize(ic.size, L))
            bar = pill(r, round((686 if j else 712) * z), (j + k) % 2 == 0, j)
            assets[it["id"]] = (
                bar,
                circ,
                ink(it["label"], h * 0.066, w * 0.195, font, True),
            )
    return assets


def center(canvas, tile, x, y):
    canvas.alpha_composite(
        tile, (round(x - tile.width / 2), round(y - tile.height / 2))
    )


def compose(p, a, m):
    w, h = p["canvas"]
    z = w / 1920
    bg = Image.new("RGBA", (w, h), "black")
    q = m["push"]
    v = m["slide"]
    for j in range(2):
        im = a[j]
        scale = 0.648 + 0.352 * q
        x = (0.74 + 0.53 * q - 0.572 * v) if j else (0.263 + 0.042 * q - 0.58 * v)
        y = (0.421 + 0.217 * q - 0.153 * v) if j else (0.402 + 0.083 * q)
        if scale < 1:
            im = im.resize((round(im.width * scale), round(im.height * scale)), L)
        center(bg, im, x * w, y * h)
    for j, g in enumerate(p["groups"]):
        items = g["items"]
        sign = 1 if j == 0 else -1
        for k, it in enumerate(items):
            dx, px, tx, blur = [m[it["id"] + "_" + c] for c in REF["columns"]]
            if dx is None:
                continue
            bar, ic, text = a[it["id"]]
            cy = h * 0.5 + (k - (len(items) - 1) / 2) * bar.height
            x = w - bar.width if j == 0 else 0
            bg.alpha_composite(
                bar, (round(x + dx * sign * z), round(cy - bar.height / 2))
            )
            textX = (
                1490 * z + text.width * 0.5 if j == 0 else 391 * z - text.width * 0.5
            )
            center(bg, text, textX + tx * sign * z, cy)
            if blur * z > 2:
                pad = math.ceil(blur * z * 0.5)
                sh = ImageOps.expand(ic, (pad, 0))
                sh = sh.convert("RGBa")
                ic = Image.merge(
                    "RGBa",
                    tuple(
                        ch.filter(ImageFilter.BoxBlur((pad, 0))) for ch in sh.split()
                    ),
                ).convert("RGBA")
            center(bg, ic, (1344 if j == 0 else 548) * z + px * sign * z, cy)
    return bg.convert("RGB")


def run(path, out, dry):
    job = json.loads(path.read_text(encoding="utf-8-sig"))
    require(not out.exists(), "请给一个新的输出目录")
    out.mkdir(parents=True)
    p = prepare(job, path.parent, out)
    save(out / "job.json", job)
    save(out / "plan.json", p)
    states = list(timeline(p))
    arts = build(p, out)
    with (out / "timeline.csv").open("w", newline="", encoding="utf-8") as f:
        d = csv.DictWriter(f, fieldnames=list(states[0]))
        d.writeheader()
        d.writerows(states)
    fps = p["fps"]
    keys = [
        0,
        round(p["groups"][0]["items"][0]["hold"] * fps),
        math.ceil(p["groups"][0]["items"][-1]["hold"] * fps),
        round(p["switch"] * fps),
        math.ceil(p["groups"][1]["items"][0]["hold"] * fps),
        len(states) - 1,
    ]
    proof = Image.new("RGB", (960, 360))
    for i, k in enumerate(keys):
        proof.paste(
            compose(p, arts, states[k]).resize((320, 180), L),
            (320 * (i % 3), 180 * (i // 3)),
        )
    proof.save(out / "proof.jpg", quality=93)
    if dry:
        return
    f = out / "switch.mp4"
    w, h = p["canvas"]
    with av.open(str(f), "w", options={"movflags": "+faststart"}) as mux:
        s = mux.add_stream("libx264", rate=fps)
        s.width = w
        s.height = h
        s.pix_fmt = "yuv420p"
        s.options = {"crf": "15", "preset": "fast"}
        for m in states:
            x = av.VideoFrame.from_image(compose(p, arts, m))
            x.pts = m["frame"]
            x.time_base = Fraction(1, fps)
            for pkt in s.encode(x):
                mux.mux(pkt)
        for pkt in s.encode():
            mux.mux(pkt)
    with av.open(str(f)) as src:
        require(
            len(src.streams) == 1 and len(src.streams.video) == 1, "输出须为单视频轨"
        )
        v = src.streams.video[0]
        require((v.width, v.height, v.average_rate) == (w, h, fps), "尺寸或帧率异常")
        stamps = [x.pts * x.time_base for x in src.decode(v)]
        require(
            stamps == [Fraction(i, fps) for i in range(len(states))], "帧号或时长异常"
        )
    save(
        out / "check.json",
        dict(
            frames=len(stamps),
            fps=fps,
            audioStreams=0,
            proofFrames=keys,
            sha256=hashlib.sha256(f.read_bytes()).hexdigest(),
        ),
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("job", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--plan", action="store_true")
    a = ap.parse_args()
    run(a.job, a.out, a.plan)
