"""Adapt Vol.088 S27 to verified, signed category data. No episode files, voice or music required."""

import argparse
import csv
import json
import math
from decimal import ROUND_CEILING, Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path

from fonts import typeface
from PIL import Image, ImageDraw, ImageFont, ImageOps

REF = json.loads(
    (Path(__file__).resolve().parents[1] / "assets/diverging-v1.json").read_text(
        encoding="utf-8-sig"
    )
)
C = REF["curves"]


def require(cond, msg):
    if not cond:
        raise ValueError(msg)


def amount(v):
    try:
        a = Decimal(str(v))
    except InvalidOperation:
        raise ValueError("数值缺失或混入单位，不要用零补齐")
    require(
        a.is_finite()
        and abs(a) < Decimal("1e18")
        and (a == 0 or abs(a) >= Decimal("1e-12")),
        "请换用合适的统一单位",
    )
    return a if a else Decimal(0)


def number(v, signed=False):
    n = format(abs(v), "f")
    if "." in n:
        n = n.rstrip("0").rstrip(".")
    return ("−" if v < 0 else "+" if signed and v > 0 else "") + n


def interp(curve, t):
    x = max(0.0, min(1.0, t)) * (len(curve) - 1)
    i = min(int(x), len(curve) - 2)
    return curve[i] + (curve[i + 1] - curve[i]) * (x - i)


def nice(value):
    unit = Decimal(10) ** value.adjusted()
    return next(
        unit * v
        for v in map(Decimal, ("1", "2", "2.5", "5", "10"))
        if unit * v >= value
    )


def ensure_one(job, rows, key):
    groups = {str(r.get(key, job.get(key, ""))).strip() for r in rows}
    if key in job:
        groups.add(str(job[key]).strip())
    require(len(groups) == 1, "不能混排不同的 " + key)


def reference(j, values):
    m = j.get("mean")
    if m is None:
        return None, None
    require(isinstance(m, dict) and "cue" in m, "均值需给出口播词点")
    if m.get("complete") is True:
        require(m.get("weighted", False) is False, "加权均值需给已核实的数值和来源")
        avg = sum(values, Decimal(0)) / len(values)
        if "value" in m:
            require(amount(m["value"]) == avg, "给出的均值与等权全量明细不符")
    else:
        require(
            "value" in m and str(m.get("source", "")).strip(),
            "没有完整等权明细时，均值需给出已核实的数值及来源",
        )
        avg = amount(m["value"])
    require(min(values) <= avg <= max(values), "均值超出数据范围，核对样本与口径")
    precision = int(m.get("decimals", 2))
    require(0 <= precision <= 8, "请调整均值显示精度")
    rounded = round(avg, precision)
    require(not (avg and not rounded), "均值取整后误为零，请提高精度或换单位")
    return avg, str(m.get("label", "均值")) + ("≈" if rounded != avg else " ") + number(
        rounded, True
    )


class Chart:
    def __init__(self, j, parent):
        self.j = j
        self.root = parent
        self.font = typeface(j, parent)
        self.rows = j.get("rows")
        require(
            isinstance(self.rows, list) and len(self.rows) >= 2,
            "缺正负分项明细，保留可核实的原文或表格",
        )
        self.w, self.h = w, h = j.get("canvas", [1920, 1080])
        self.fps = int(j.get("fps", 30))
        self.n = round(self.fps * float(j["seconds"]))
        require(
            w >= h >= 360
            and w % 2 == h % 2 == 0
            and 15 <= self.fps <= 120
            and self.n > 0,
            "请使用横版偶数画布并检查时长与帧率",
        )
        self.rate = self.fps / 30
        require(
            all(str(j.get(k, "")).strip() for k in ("period", "metric", "unit")),
            "标明指标、时段与单位",
        )
        for key in ("unit", "metric", "period", "basis"):
            ensure_one(j, self.rows, key)
        names = [r["name"].strip() for r in self.rows]
        require(len(set(names)) == len(names) and all(names), "对象名须能逐一对应")
        self.vals = vals = [amount(r.get("value")) for r in self.rows]
        require(
            vals and min(vals) < 0 < max(vals),
            "没有可核实的正负两组，改用原表或普通排序",
        )
        self.avg, self.avgLabel = reference(j, vals)
        self.step = nice((max(vals) - min(vals)) / 6)
        above = int((max(vals) / self.step).to_integral_value(rounding=ROUND_CEILING))
        below = int((-min(vals) / self.step).to_integral_value(rounding=ROUND_CEILING))
        self.grid = [i * self.step for i in range(-below, above + 1)]
        self.top = 0.317 * h
        self.bottom = 0.857 * h
        self.ppu = (self.bottom - self.top) / ((above + below) * float(self.step))
        self.zero = self.top + above * float(self.step) * self.ppu
        self.left = 0.026 * w
        self.right = 0.092 * w
        self.end = 0.964 * w
        self.dx = (0.885 * w - self.right) / len(vals)
        require(self.dx >= 0.060 * h, "横向空间不足，分组展示并保持单位与比例")
        self.barWidth = min(0.042 * h, 0.38 * self.dx)
        self.colors = [
            j.get("positiveColor", "#73a979"),
            j.get("negativeColor", "#b55b71"),
        ]
        self.first = float(j.get("first", 1.8))
        self.ticks = {}
        self.bars = []
        self.warn = []
        self.plan(names)
        self.prepare()

    def py(self, value):
        return self.zero - float(value) * self.ppu

    def plan(self, names):
        j = self.j
        fps = self.fps
        ft = lambda t: round(float(t) * fps)
        gap = float(j.get("gap", min(0.23, 0.99 / max(1, len(names) - 1))))
        for i, (name, r, v) in enumerate(zip(names, self.rows, self.vals)):
            a = ft(r.get("cue", self.first + i * gap))
            cr = C["pos" if v >= 0 else "neg"]
            b = a + max(1, round(self.rate * cr["wireLag"]))
            c = max(b + 1, a + round(self.rate * cr["fillLag"]))
            stop = c + max(1, round(self.rate * (len(cr["fill"]) - 2)))
            x = self.right + (i + 0.5) * self.dx
            self.bars.append(
                dict(
                    name=name,
                    id=i + 1,
                    value=v,
                    sign=int(v > 0) - int(v < 0),
                    cue=a,
                    wire=b,
                    fill=c,
                    settle=stop,
                    x=x,
                    y=self.py(v),
                    curve=cr,
                )
            )
            if v and abs(self.py(v) - self.zero) < 1:
                self.warn.append(
                    name + " 低于一像素，保留真实高度和数值，必要时分镜解释。"
                )
        self.kick = min(b["cue"] for b in self.bars)
        self.rest = max(b["settle"] for b in self.bars)
        require(self.kick >= ft(0.45), "首个标识前给零线留出时间")
        self.bandEnd = max(2, round(self.kick * 19 / 54))
        self.axisStart = max(1, round(self.kick * 8 / 54))
        self.axisEnd = round(self.kick * 44 / 54)
        self.meanAt = None
        self.focusAt = None
        if self.avg is not None:
            self.meanAt = ft(j["mean"]["cue"])
            require(self.meanAt >= self.rest, "柱图还未展开，推迟均值或提前出柱")
            self.meanY = self.py(self.avg)
            self.meanStart = self.meanAt + 4 * max(1, round(self.rate))
            self.rest = self.meanStart + max(1, round(27 * self.rate))
        if j.get("focus"):
            q = j["focus"]
            require(q["name"] in names, "接镜所指对象不在明细里")
            self.selected = names.index(q["name"])
            self.focusAt = ft(q["cue"])
            require(
                self.focusAt >= self.rest + ft(0.35)
                and self.n - self.focusAt >= ft(0.24),
                "请为全图和点名接镜留读",
            )
        else:
            require(self.rest + ft(0.35) <= self.n, "请留出全图阅读时间或拆分镜头")

    def ink(self, s, px, color, maxW, heavy=0.0, floor=0.014):
        # Some Chinese faces map U+2212 to .notdef. Reserve its width, then draw the dash.
        pieces = s.split("−")
        s = "  ".join(pieces)
        size = round(px)
        small = math.ceil(floor * self.h)
        while size >= small:
            font = ImageFont.truetype(self.font, size)
            stroke = round(heavy * size)
            a, b, r, h = font.getbbox(s, stroke_width=stroke)
            if r - a <= maxW:
                break
            size -= 1
        require(size >= small, "文字太挤，请缩短名称、换单位或拆分镜头 " + s)
        art = Image.new("RGBA", (r - a + 4, h - b + 4))
        ImageDraw.Draw(art).text(
            (2 - a, 2 - b), s, font=font, stroke_width=stroke, fill=color
        )
        if len(pieces) > 1:
            draw = ImageDraw.Draw(art)
            for i in range(1, len(pieces)):
                x = 2 - a + font.getlength("  ".join(pieces[:i]))
                length = font.getlength("  ")
                x1, y1, x2, y2 = font.getbbox("0")
                y = round(2 - b + 0.5 * (y1 + y2))
                draw.line(
                    (x + 0.06 * length, y, x + 0.86 * length, y),
                    fill=color,
                    width=max(1, round(size * 0.082)),
                )
        return art

    def mark(self, i):
        b = self.bars[i]
        r = self.rows[i]
        h = self.h
        limit = self.dx * 0.9
        if r.get("icon"):
            art = ImageOps.exif_transpose(Image.open(self.root / r["icon"])).convert(
                "RGBA"
            )
            box = art.getbbox()
            require(box is not None, "标识为空 " + b["name"])
            label = ImageOps.contain(
                art.crop(box),
                (round(min(limit, h * 0.070)), round(h * 0.070)),
                Image.Resampling.LANCZOS,
            )
        else:
            label = self.ink(b["name"], h * 0.036, "white", limit, 0.03, 0.019)
        value = self.ink(
            number(b["value"], True), h * 0.025, "#f6f7f9", limit, 0.016, 0.016
        )
        badge = Image.new(
            "RGBA",
            (
                max(label.width, value.width),
                label.height + value.height + round(0.004 * h),
            ),
        )
        badge.alpha_composite(label, ((badge.width - label.width) // 2, 0))
        badge.alpha_composite(
            value, ((badge.width - value.width) // 2, badge.height - value.height)
        )
        return badge, label

    @staticmethod
    def put(canvas, what, x, y):
        canvas.paste(
            what, (round(x - what.width / 2), round(y - what.height / 2)), what
        )

    def prepare(self):
        j = self.j
        w, h = self.w, self.h
        self.back = Image.new("RGB", (w, h), "#030607")
        g = ImageDraw.Draw(self.back)
        period = self.ink(j["period"], 0.092 * h, "#ececec", 0.378 * w, 0.045)
        title = self.ink(j["metric"], 0.040 * h, "#f7f8fa", 0.382 * w, 0.025)
        tx = 0.957 * w - max(title.width, period.width) * 0.5
        self.put(self.back, title, tx, 0.061 * h)
        self.put(self.back, period, tx, 0.135 * h)
        g.line(
            (
                int(2 * tx - 0.957 * w),
                round(0.191 * h),
                round(0.957 * w),
                round(0.191 * h),
            ),
            fill="#e8ecee",
            width=max(1, round(h * 0.0025)),
        )
        for label, top, bot, col in [
            (j.get("positive", "正值"), 0.21 * h, self.zero, "#062b1d"),
            (j.get("negative", "负值"), self.zero, 0.998 * h, "#381923"),
        ]:
            art = self.ink(
                label, min(0.258 * h, 0.74 * (bot - top)), col, 0.34 * w, 0.016
            )
            self.put(self.back, art, 0.943 * w - art.width / 2, (top + bot) / 2)
        for v in self.grid:
            ink = "#165c43" if v > 0 else "#832938" if v < 0 else "#ffffff"
            self.ticks[v] = self.ink(
                number(v),
                h * (0.029 if v else 0.051),
                ink,
                (self.right - self.left) * 0.86,
                0.042,
            )
        self.unit = self.ink(
            j["unit"], h * 0.028, "#14201e", (self.right - self.left) * 0.82, 0.026
        )
        if self.avg is not None:
            self.tag = self.ink(
                self.avgLabel, h * 0.028, "#ffda46", 0.096 * w, 0.025, 0.016
            )
        self.badges = [self.mark(i) for i in range(len(self.bars))]
        self.spacing = max(3, h * 0.013)
        if self.focusAt is not None:
            b = self.bars[self.selected]
            mark, icon = self.badges[self.selected]
            y = b["y"] - (b["sign"] or 1) * (self.spacing + mark.height / 2)
            self.fromXY = [b["x"], y - (mark.height - icon.height) / 2]
            q = j["focus"]
            self.factor = float(q.get("scale", REF["leadScale"]))
            require(1 <= self.factor <= 3, "请检查接镜的放大倍率")
            fx = b["x"] + (0.12 if b["x"] < w * 0.5 else -0.12) * w
            self.toXY = q.get("target", [fx, y * 0.82 + h * 0.09])
            require(
                len(self.toXY) == 2
                and all(
                    size * self.factor / 2 <= v <= bound - size * self.factor / 2
                    for v, size, bound in zip(self.toXY, icon.size, (w, h))
                ),
                "接镜图标越界，请调整 target",
            )
        self.cx = (self.left + self.right) / 2

    def entry(self, n, b):
        a = n - b["cue"]
        k = b["curve"]
        if a < 0:
            return None
        t = interp(k["mark"], (a + 1) / max(1, round(self.rate * len(k["mark"]))))
        v = interp(
            k["wire"],
            (n - b["wire"] + 1) / max(1, round((len(k["wire"]) - 1) * self.rate)),
        )
        u = interp(k["fill"], (n - b["fill"] + 1) / max(1, b["settle"] - b["fill"] + 1))
        sign = b["sign"] or 1
        mark = self.badges[b["id"] - 1][0]
        L = abs(self.zero - b["y"])
        delta = (mark.height + self.spacing + L) * t - mark.height
        exposed = min(L * v, max(0.0, delta))
        return (
            float(self.zero - sign * (delta + mark.height / 2)),
            self.zero - sign * exposed,
            self.zero - sign * min(L * u, exposed),
        )

    def state(self, n):
        z = interp(
            C["axis"], (n - self.axisStart) / max(1, self.axisEnd - self.axisStart)
        )
        gold = interp(C["band"], n / max(1, self.bandEnd))
        base = dict(
            frame=n,
            seconds=round(n / self.fps, 6),
            band=gold,
            baseline=z,
            guide=0.0,
            meanVisible=0,
            opacity=1.0,
            targetX="",
            targetY="",
            targetScale="",
        )
        if self.meanAt is not None and n >= self.meanAt:
            base["meanVisible"] = REF["flash"][
                min(4, (n - self.meanAt) // max(1, round(self.rate)))
            ]
            base["guide"] = interp(
                C["guide"],
                (n - self.meanStart + 1) / max(1, self.rest - self.meanStart + 1),
            )
        if self.focusAt is not None and n >= self.focusAt:
            t = (n - self.focusAt) / max(1, self.n - 1 - self.focusAt)
            u = interp(C["move"], t)
            base["opacity"] = 1 - (1 - REF["endLight"]) * interp(C["dim"], t)
            base["targetX"], base["targetY"] = [
                p + (q - p) * u for p, q in zip(self.fromXY, self.toXY)
            ]
            base["targetScale"] = 1 + (self.factor - 1) * interp(C["grow"], t)
        for b in self.bars:
            triple = self.entry(n, b)
            for k, val in zip(("markY", "wireY", "fillY"), triple or ("", "", "")):
                base["c%d_%s" % (b["id"], k)] = val
        return base

    def frame(self, s):
        w, h = self.w, self.h
        z = self.zero
        L = self.right
        n = s["frame"]
        out = self.back.copy()
        draw = ImageDraw.Draw(out)
        pen = max(1, round(0.0018 * h))
        line = round(0.007 * h)
        if s["band"] > 0:
            top = z * (1 - s["band"])
            bot = z + (h - z) * s["band"]
            draw.rectangle((self.left, top, L, bot), fill="#f6c70b")
            if top < 0.048 * h:
                draw.rounded_rectangle(
                    (self.left + 4, 0.052 * h, L - 4, 0.106 * h),
                    radius=0.009 * h,
                    fill="#f1efe7",
                )
                self.put(out, self.unit, self.cx, 0.078 * h)
            for v, a in self.ticks.items():
                y = self.py(v)
                step = self.grid.index(v) - self.grid.index(0)
                on = round(
                    (
                        0.83
                        if not step
                        else 0.39 + 0.47 * abs(step) / max(1, len(self.grid) - 1)
                    )
                    * self.bandEnd
                )
                if n < on or y - a.height / 2 < top or y + a.height / 2 > bot:
                    continue
                if (n - on) // max(1, round(self.rate)) in (1, 3):
                    continue
                self.put(out, a, self.cx, y)
        active = []
        stroke = "#f4f6f4"
        half = self.barWidth / 2
        for i, b in enumerate(self.bars):
            a = "c%d_" % (i + 1)
            my = s[a + "markY"]
            if my == "":
                continue
            x = b["x"]
            wire = s[a + "wireY"]
            fill = s[a + "fillY"]
            if abs(fill - z) >= 0.5:
                draw.rectangle(
                    (x - half, min(z, fill), x + half, max(fill, z)),
                    fill=self.colors[0 if b["sign"] > 0 else 1],
                )
            if abs(wire - z) >= 0.5:
                draw.line((x, z, x, wire), fill=stroke, width=pen)
                draw.line((x - half, wire, x + half, wire), fill=stroke, width=pen)
            active.append((self.badges[i][0], x, my, b["sign"] or 1))
        if s["guide"] > 0:
            stop = L + (0.887 * w - L) * s["guide"]
            x = L
            if abs(self.meanY - z) > line * 0.66:
                while x < stop:
                    draw.line(
                        (x, self.meanY, min(x + h * 0.016, stop), self.meanY),
                        fill="white",
                        width=pen,
                    )
                    x += h * 0.031
        if s["meanVisible"]:
            self.put(out, self.tag, w * 0.941, self.meanY)
        for img, x, y, sg in active:
            # Reveal each mark from behind the zero line, without leaking into the opposite side.
            start = round(y - img.height / 2)
            cut = max(0, min(img.height, round(z) - start))
            a, b = (0, cut) if sg > 0 else (cut, img.height)
            if a < b:
                piece = img.crop((0, a, img.width, b))
                out.paste(piece, (round(x - img.width / 2), start + a), piece)
        if s["baseline"] > 0:
            end = L + (self.end - L) * s["baseline"]
            r = h * 0.0124
            draw.line((L, z, end, z), fill="white", width=line)
            draw.ellipse((end - r, z - r, end + r, z + r), fill="white")
        if s["targetScale"] != "":
            out = out.point([round(i * s["opacity"]) for i in range(256)] * 3)
            icon = self.badges[self.selected][1]
            icon = icon.resize(
                tuple(max(1, round(v * s["targetScale"])) for v in icon.size),
                Image.Resampling.LANCZOS,
            )
            self.put(out, icon, s["targetX"], s["targetY"])
        return out


def run(src, out, plan):
    j = json.loads(src.read_text(encoding="utf-8-sig"), parse_float=Decimal)
    # Keep business values in Decimal, geometry and times in native scalars.
    for r in j["rows"]:
        if "value" in r:
            r["value"] = str(r["value"])
    if j.get("mean") and "value" in j["mean"]:
        j["mean"]["value"] = str(j["mean"]["value"])
    j = json.loads(json.dumps(j, default=float))
    s = Chart(j, src.parent)
    timeline = [s.state(n) for n in range(s.n)]
    require(
        not out.exists() or out.is_dir() and not any(out.iterdir()),
        "请另用新输出目录，保留旧版",
    )
    out.mkdir(parents=True, exist_ok=True)
    with (out / "timeline.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, list(timeline[0]))
        w.writeheader()
        for t in timeline:
            w.writerow(
                {k: round(v, 7) if isinstance(v, float) else v for k, v in t.items()}
            )
    key = [
        s.axisEnd,
        min(s.n - 1, s.kick + max(2, round(12 * s.rate))),
        max(b["settle"] for b in s.bars),
    ]
    key.extend(
        [
            s.meanStart + round(10 * s.rate) if s.meanAt is not None else s.rest,
            s.focusAt - 1 if s.focusAt is not None else (s.rest + s.n - 1) // 2,
            s.n - 1,
        ]
    )
    proof = Image.new("RGB", (1152, 480), "#101820")
    d = ImageDraw.Draw(proof)
    for i, n in enumerate(key):
        im = ImageOps.contain(
            s.frame(timeline[n]), (384, 216), Image.Resampling.LANCZOS
        )
        x = (i % 3) * 384
        y = (i // 3) * 240
        proof.paste(im, (x + (384 - im.width) // 2, y + (216 - im.height) // 2))
        d.text(
            (x + 11, y + 218),
            f"F{n:03}   /   {n / s.fps:.2f} s",
            fill="white",
            font_size=14,
        )
    proof.save(out / "proof.jpg", quality=94, subsampling=0)
    report = dict(
        mode="plan" if plan else "render",
        canvas=[s.w, s.h],
        fps=s.fps,
        frames=s.n,
        unit=j["unit"],
        metric=j["metric"],
        period=j["period"],
        pixelsPerUnit=s.ppu,
        zeroY=s.zero,
        barWidth=s.barWidth,
        rows=[{k: v for k, v in r.items() if k != "curve"} for r in s.bars],
        mean=s.avg,
        meanLabel=s.avgLabel,
        meanSource=(
            "全量等权"
            if j.get("mean", {}).get("complete")
            else j.get("mean", {}).get("source")
        ),
        meanY=getattr(s, "meanY", None),
        meanAt=s.meanAt,
        settled=s.rest,
        focusAt=s.focusAt,
        focusName=j.get("focus", {}).get("name"),
        proofFrames=key,
        warnings=s.warn,
        audioStreams=0,
    )
    if not plan:
        import av

        with av.open(
            str(out / "diverging.mp4"), "w", options={"movflags": "+faststart"}
        ) as mux:
            stream = mux.add_stream("libx264", rate=s.fps)
            stream.width = s.w
            stream.height = s.h
            stream.pix_fmt = "yuv420p"
            stream.options = {"crf": "14", "preset": "fast"}
            for t in timeline:
                pic = av.VideoFrame.from_image(s.frame(t))
                pic.pts = t["frame"]
                pic.time_base = Fraction(1, s.fps)
                for packet in stream.encode(pic):
                    mux.mux(packet)
            for packet in stream.encode():
                mux.mux(packet)
    (out / "check.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    print("OK", report["mode"], len(s.bars), "rows", s.n, "frames", *s.warn)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("job", type=Path)
    cli.add_argument("out", type=Path)
    cli.add_argument("--plan", action="store_true")
    o = cli.parse_args()
    run(o.job, o.out, o.plan)
