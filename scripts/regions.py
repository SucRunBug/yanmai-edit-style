"""Render user-measured fixed areas of a single image. No subject recognition or audio."""

import argparse
import csv
import json
import math
from pathlib import Path

import numpy as np
from fonts import typeface
from PIL import Image, ImageColor, ImageDraw, ImageFilter, ImageFont, ImageOps
from scipy.ndimage import distance_transform_edt

REF = json.loads(
    (Path(__file__).resolve().parents[1] / "assets/regions-v1.json").read_text(
        encoding="utf-8-sig"
    )
)


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def save(path, doc):
    path.write_text(
        json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def ease(k, t):
    a = REF["curves"][k]
    return float(np.interp(np.clip(t, 0, 1) * (len(a) - 1), np.arange(len(a)), a))


def inside(v, size):
    return len(v) == 2 and all(0 <= x < n for x, n in zip(v, size))


def polygon(coords, size):
    require(
        len(coords) >= 3 and all(inside(p, size) for p in coords),
        "多边形需至少三个原图内的顶点",
    )
    return [tuple(p) for p in coords]


def getmask(z, size, parent):
    m = Image.new("L", size)
    d = ImageDraw.Draw(m)
    require(
        sum(k in z for k in ["mask", "rect", "polygon"]) == 1,
        "每区指定 rect、polygon 或 mask 中的一种",
    )
    if "mask" in z:
        m = ImageOps.exif_transpose(Image.open(parent / z["mask"])).convert("L")
        require(m.size == size, "黑白蒙版尺寸必须与底图一致")
        d = ImageDraw.Draw(m)
    elif "rect" in z:
        l, t, r, b = z["rect"]
        require(0 <= l < r <= size[0] and 0 <= t < b <= size[1], "矩形超出底图")
        d.rectangle((l, t, r - 1, b - 1), fill=255)
    else:
        d.polygon(polygon(z["polygon"], size), fill=255)
    for hole in z.get("holes", []):
        d.polygon(polygon(hole, size), fill=0)
    require(m.getbbox() is not None, "空蒙版")
    return m


def word(label, px, path):
    f = ImageFont.truetype(path, px)
    l, t, r, b = f.getbbox(label)
    pad = round(px * 0.26)
    m = Image.new("L", (r - l + 2 * pad, b - t + 2 * pad))
    ImageDraw.Draw(m).text(
        (pad - l, pad - t),
        label,
        font=f,
        fill=255,
        stroke_width=max(1, round(px * 0.016)),
    )
    a = Image.new("L", m.size)
    a.paste(m, (0, max(1, round(px * 0.066))))
    ink = Image.new("RGBA", m.size, (3, 9, 14, 255))
    ink.putalpha(a.filter(ImageFilter.GaussianBlur(px * 0.085)))
    ink.paste("white", (0, 0, *m.size), m)
    return ink


def measure(z, mask, used):
    name = z["label"].strip()
    require(name, "缺少区域短名")
    box = mask.getbbox()
    l, t, r, b = box
    wi = r - l
    hi = b - t
    cut = mask.crop(box)
    a = np.asarray(cut) > 127
    require(a.any(), f"{name} 缺可见区域")
    conflict = used[t:b, l:r] & a
    require(not conflict.any(), f"{name} 与已讲区域重叠，请扣掉空洞或合并同区")
    used[t:b, l:r] |= a
    dist = distance_transform_edt(np.pad(a, 1))[1:-1, 1:-1].astype("f")
    iy, ix = np.where(dist >= dist.max() * 0.98)
    best = ((iy - hi / 2) ** 2 + (ix - wi / 2) ** 2).argmin()
    y, x = iy[best], ix[best]
    return dict(name=name, box=box, cut=cut, dist=dist, point=[int(x + l), int(y + t)])


class Scene:
    def __init__(self, j, parent):
        self.job = j
        self.w, self.h = j.get("canvas", [1920, 1080])
        self.size = (self.w, self.h)
        self.fps = int(j.get("fps", 30))
        self.n = round(self.fps * j["seconds"])
        require(
            self.w >= self.h >= 240
            and not self.w % 2
            and not self.h % 2
            and self.fps > 0
            and self.n > 1,
            "请检查横版画布、帧率和秒数",
        )
        pix = ImageOps.exif_transpose(Image.open(parent / j["image"])).convert("RGBA")
        self.src = Image.new("RGB", pix.size, "#161c20")
        self.src.paste(pix, mask=pix.getchannel("A"))
        self.W, self.H = pix.size
        self.fit = min(self.w / self.W, self.h / self.H)
        face = typeface(j, parent)
        self.zones = []
        self.boxes = []
        self.warn = []
        used = np.zeros((self.H, self.W), dtype=bool)
        self.home = [self.W / 2, self.H / 2, 1.0]
        self.open = j.get("start", self.home)
        self.returnAt = round(j["returnAt"] * self.fps)
        require(len(j["zones"]) >= 2, "不足两个分区，先考虑局部指认")
        palette = ["#138c50", "#185fb2", "#b0632b", "#8a4390"]
        for i, z in enumerate(j["zones"]):
            mask = getmask(z, pix.size, parent)
            v = measure(z, mask, used)
            l, t, r, b = v["box"]
            w, h = r - l, b - t
            name = v["name"]
            cue = round(self.fps * z["cue"])
            require(
                0 <= cue < self.returnAt and (not i or cue > self.zones[-1]["cue"]),
                "按口播顺序给各区不同的词点，回全景放在最后",
            )
            point = z.get("anchor", v["point"])
            require(
                inside(point, pix.size) and mask.getpixel(tuple(point)) > 127,
                f"{name} 锚点不在该区或落入空洞",
            )
            default = min(
                1.70,
                max(1.04, 0.82 / max(w * self.fit / self.w, h * self.fit / self.h)),
            )
            focus = z.get("focus", [(l + r) / 2, (t + b) / 2])
            zoom = float(z.get("zoom", default))
            require(inside(focus, pix.size) and zoom >= 1, "请检查镜头落点和倍率")
            rgb = z.get("color", palette[i % len(palette)])
            base = self.src.crop(v["box"])
            if rgb == "keep":
                layer = base
            else:
                hue = ImageColor.getrgb(rgb)
                require(len(hue) == 3, "用 #rrggbb 颜色或 keep")
                gray = ImageOps.grayscale(base)
                toned = ImageOps.colorize(
                    gray,
                    black=tuple(int(a * 0.18) for a in hue),
                    white=tuple(min(255, int(a * 1.53 + 24)) for a in hue),
                    mid=hue,
                )
                layer = Image.blend(base, toned, float(z.get("strength", 0.83)))
            kind = z.get(
                "style",
                "track"
                if "holes" in z
                else "sand"
                if max(w, h) > min(w, h) * 3
                else "grass",
            )
            require(kind in REF["profiles"], "style 取 grass、track 或 sand")
            dist = v.pop("dist")
            index = np.minimum(
                11, (12 * dist / max(1.0, float(dist.max()))).astype("u1")
            )
            v.update(
                cue=cue,
                point=point,
                goal=[*focus, zoom],
                ink=self.place(name, point, face, z, mask),
                style=kind,
                keep=rgb == "keep",
                index=index,
                layer=layer,
            )
            self.zones.append(v)
        self.title = None
        if j.get("title"):
            title = j["title"]
            cue = round(title["cue"] * self.fps)
            require(0 <= cue < self.zones[0]["cue"], "整体名称应在首个区域前出现")
            self.title = (
                cue,
                self.place(title["label"], title["anchor"], face, title, None),
            )
        self.plan()
        self.rest = {v["cue"] for v in self.zones} | {self.n - 1}
        self.last = None

    def place(self, name, point, face, z, mask):
        px = round(z.get("fontPx", self.h * 0.041) / self.fit)
        for size in range(
            max(px, 10), max(8, round(self.h * 0.023 / self.fit)) - 1, -1
        ):
            ink = word(name, size, face)
            l, t = round(point[0] - ink.width / 2), round(point[1] - ink.height / 2)
            r, b = l + ink.width, t + ink.height
            if not (l >= 0 and t >= 0 and r <= self.W and b <= self.H):
                continue
            if any(
                min(r, x) > max(l, a) and min(b, y) > max(t, c)
                for a, c, x, y in self.boxes
            ):
                continue
            if mask and np.mean(np.asarray(mask.crop((l, t, r, b))) > 127) < 0.97:
                continue
            self.boxes.append((l, t, r, b))
            return ink, (l, t)
        raise ValueError(
            f"{name} 放不下，请在区域内移动 anchor、压缩短名或改用指向标注"
        )

    def plan(self):
        f = self.fps
        z = self.zones
        require(
            self.n - self.returnAt >= math.ceil(0.65 * f)
            and self.returnAt - z[-1]["cue"] >= round(0.24 * f),
            "请为最后一处和全图留读",
        )
        self.end = min(
            self.n - 1 - round(0.50 * f),
            self.returnAt
            + max(1, round(min(3.1, (self.n - self.returnAt) / f * 0.62) * f)),
        )
        self.moves = []

        def move(a, b, p, q, kind):
            if p != q and b > a:
                self.moves.append((a, b, np.array(p, float), np.array(q, float), kind))

        self.open_end = max(
            0,
            min(
                round(2.13 * f),
                z[0]["cue"] - round(0.52 * f),
                self.title[0] if self.title else self.n,
            ),
        )
        if self.open != self.home:
            require(
                inside(self.open[:2], self.src.size)
                and self.open[2] >= 1
                and self.open_end > 0,
                "开场太短，移除 start 或推迟首词",
            )
            move(0, self.open_end, self.open, self.home, "open")
        # Short consecutive mentions share a wide view rather than chasing several targets.
        for i, v in enumerate(z[1:], 1):
            if v["cue"] - z[i - 1]["cue"] < 0.45 * f:
                v["goal"] = z[i - 1]["goal"] = self.home
        prev = self.home
        last = self.open_end
        for i, v in enumerate(z):
            n = v["cue"]
            k = (
                "first"
                if not i
                else "widen"
                if v["goal"][2] < prev[2]
                else "across"
                if np.linalg.norm(np.subtract(v["goal"][:2], prev[:2])) > 0.32 * self.W
                else "near"
            )
            start = max(last, n - round((0.58 if not i else 0.44) * f))
            end = n
            if start >= end and prev != v["goal"]:
                v["goal"] = prev
            move(start, end, prev, v["goal"], k)
            v.update(
                begin=max(0, n - round(0.33 * f)),
                finish=n + round((0.22 if not v["keep"] else 0.08) * f),
            )
            prev = v["goal"]
            last = n + max(1, round(0.18 * f))
        move(self.returnAt, self.end, prev, self.home, "return")
        self.fadeStart = z[0]["begin"]
        self.fadeEnd = min(z[1]["cue"], self.fadeStart + round(1.96 * f))
        self.blink = bool(self.job.get("blink", True))
        self.tilt = float(self.job.get("tilt", 0.055))
        require(0 <= self.tilt <= 0.12, "tilt 建议 0 至 0.12")
        self.tone = ImageOps.grayscale(self.src).convert("RGB")
        self.tone = self.tone.point(lambda x: round(x * 0.77))
        self.tone = Image.blend(self.src, self.tone, float(self.job.get("fade", 0.93)))

    def camera(self, n):
        pos = np.array(self.home, float)
        for a, b, p, q, k in self.moves:
            if n < a:
                break
            pos = p + (q - p) * ease(k, (n - a) / (b - a))
        x, y, z = pos
        w, h = self.size
        tilt = min(self.tilt * (z - 1) * 2, 0.8 * (1 - 1 / z))
        D = np.array([tilt * (self.W / 2 - x) / self.W / w, -tilt / h, 1.0])
        D[2] -= D[0] * w / 2 + D[1] * h / 2
        corners = np.array([[0, 0, 1], [w, 0, 1], [w, h, 1], [0, h, 1]])
        offset = (corners[:, :2] - [w / 2, h / 2]) / (
            self.fit * z * (corners @ D)[:, None]
        )
        lo = -offset.min(0)
        hi = np.array(self.src.size) - offset.max(0)
        cx, cy = np.where(lo > hi, (lo + hi) * 0.5, np.clip([x, y], lo, hi))
        mat = np.array(
            [
                cx * D + np.array([1, 0, -w / 2]) / (self.fit * z),
                cy * D + np.array([0, 1, -h / 2]) / (self.fit * z),
                D,
            ]
        )
        return mat / mat[2, 2]

    def visible(self, n, on):
        if n < on:
            return 0
        d = (n - on) // max(1, round(self.fps / 30))
        return REF["flash"][d] if self.blink and d < len(REF["flash"]) else 1

    def state(self, n):
        fade = ease(
            "fade", (n - self.fadeStart) / max(1, self.fadeEnd - self.fadeStart)
        )
        title = self.visible(n, self.title[0]) if self.title else 0
        steps = []
        for z in self.zones:
            u = np.clip((n - z["begin"]) / max(1, z["finish"] - z["begin"]), 0, 1)
            steps.extend([float(u), self.visible(n, z["cue"])])
        return (fade, title, *steps)

    def composite(self, state):
        if self.last == state:
            return self.plate
        fade, title, *steps = state
        plate = Image.blend(self.src, self.tone, fade)
        for i, v in enumerate(self.zones):
            u = steps[2 * i]
            if u <= 0:
                continue
            alpha = v["cut"]
            if u < 1:
                if v["keep"]:
                    alpha = alpha.point(lambda a: round(u * a))
                else:
                    profile = REF["profiles"][v["style"]]
                    f = (len(profile) - 1) * u
                    k = math.floor(f)
                    lut = (1 - f + k) * np.asarray(profile[k]) + (f - k) * np.asarray(
                        profile[k + 1]
                    )
                    alpha = Image.fromarray(
                        np.rint(np.asarray(alpha) * lut[v["index"]]).astype("u1")
                    )
            plate.paste(v["layer"], v["box"], alpha)
        for i, z in enumerate(self.zones):
            if steps[i * 2 + 1]:
                ink, loc = z["ink"]
                plate.paste(ink, loc, ink)
        if title:
            ink, loc = self.title[1]
            plate.paste(ink, loc, ink)
        self.last = state
        self.plate = plate
        return plate

    def frame(self, n):
        return self.composite(self.state(n)).transform(
            self.size,
            Image.Transform.PERSPECTIVE,
            tuple(self.camera(n).ravel()[:8]),
            Image.Resampling.BICUBIC,
            fillcolor="#141b21",
        )

    def check(self, n):
        m = np.linalg.inv(self.camera(n))
        for i, z in enumerate(self.zones):
            if n < z["cue"] or n not in self.rest:
                continue
            l, t, r, b = self.boxes[i]
            q = m @ np.array([[l, r, l, r], [t, t, b, b], [1] * 4])
            xy = q[:2] / q[2]
            ok = np.all(xy >= 0) and np.all(xy <= [[self.w], [self.h]])
            if n in (z["cue"], self.n - 1):
                require(ok, z["name"] + " 在点名时或全景越界，请调小 zoom 或调整 focus")
            elif (
                not ok
                and (xy.max(1) > 0).all()
                and (xy.min(1) < [self.w, self.h]).all()
            ):
                self.warn.append(
                    f"F{n} 旧标注 {z['name']} 在画面边缘，建议移动 focus 或调小倍率"
                )


def render(job, out, plan):
    data = json.loads(job.read_text(encoding="utf-8-sig"))
    s = Scene(data, job.parent)
    require(
        not out.exists() or (out.is_dir() and not any(out.iterdir())),
        "请用一个新的输出目录",
    )
    out.mkdir(exist_ok=True, parents=True)
    for n in range(s.n):
        s.check(n)
    with (out / "timeline.csv").open("w", encoding="utf-8-sig", newline="") as f:
        tab = csv.writer(f)
        tab.writerow(
            [
                "frame",
                "seconds",
                *[f"inv{i}{j}" for i in range(3) for j in range(3)],
                "fade",
                "title",
                *[
                    f"{i + 1}_{field}"
                    for i in range(len(s.zones))
                    for field in ("fill", "ink")
                ],
            ]
        )
        for n in range(s.n):
            tab.writerow(
                [n, round(n / s.fps, 6), *s.camera(n).ravel().round(11), *s.state(n)]
            )
    keys = [
        0,
        *[min(s.n - 1, v["cue"] + math.ceil(0.15 * s.fps)) for v in s.zones],
        s.returnAt,
        s.n - 1,
    ]
    proof = Image.new("RGB", (1152, 240 * math.ceil(len(keys) / 3)), "#111b21")
    draw = ImageDraw.Draw(proof)
    for i, n in enumerate(keys):
        x = i % 3 * 384
        y = i // 3 * 240
        im = ImageOps.contain(s.frame(n), (384, 216), Image.Resampling.LANCZOS)
        proof.paste(im, (x + (384 - im.width) // 2, y + (216 - im.height) // 2))
        draw.text(
            (x + 10, y + 218),
            f"F{n:03}   /   {n / s.fps:.2f} s",
            fill="white",
            font_size=14,
        )
    proof.save(out / "proof.jpg", quality=93)
    summary = dict(
        mode="plan" if plan else "render",
        canvas=s.size,
        fps=s.fps,
        frames=s.n,
        audio=0,
        proofFrames=keys,
        warnings=s.warn,
        returnAt=s.returnAt,
        wideHold=s.end,
        viewMoves=[[a, b, k] for a, b, p, q, k in s.moves],
        zones=[
            {
                k: v[k]
                for k in (
                    "name",
                    "cue",
                    "point",
                    "box",
                    "begin",
                    "finish",
                    "style",
                    "keep",
                    "goal",
                )
            }
            for v in s.zones
        ],
    )
    if not plan:
        from fractions import Fraction

        import av

        with av.open(
            str(out / "regions.mp4"), "w", options={"movflags": "+faststart"}
        ) as mux:
            stream = mux.add_stream("libx264", rate=s.fps)
            stream.width, stream.height = s.size
            stream.pix_fmt = "yuv420p"
            stream.options = {"crf": "14", "preset": "fast"}
            key = None
            for n in range(s.n):
                q = (s.state(n), s.camera(n).tobytes())
                if key != q:
                    img = s.frame(n)
                    key = q
                pic = av.VideoFrame.from_image(img)
                pic.pts = n
                pic.time_base = Fraction(1, s.fps)
                for pkt in stream.encode(pic):
                    mux.mux(pkt)
            for pkt in stream.encode():
                mux.mux(pkt)
    save(out / "check.json", summary)
    print("OK", summary["mode"], len(s.zones), "areas", s.n, "frames")


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("job", type=Path)
    a.add_argument("out", type=Path)
    a.add_argument("--plan", action="store_true")
    opts = a.parse_args()
    render(opts.job, opts.out, opts.plan)
