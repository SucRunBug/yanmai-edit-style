"""One clean illustration per invocation. See references/highlight.md."""

import argparse
import json
import math
import statistics
from pathlib import Path

from draw import ASSETS, write
from PIL import Image, ImageOps

CURVE = json.loads((ASSETS / "mark-v1.json").read_text(encoding="utf-8-sig"))


def require(cond, msg):
    if not cond:
        raise ValueError(msg)


def rect(a, size):
    require(
        isinstance(a, (list, tuple))
        and len(a) == 4
        and all(type(x) in (int, float) and math.isfinite(x) for x in a),
        "框用 [左,上,右,下] 四个数",
    )
    l, t, r, b = a
    require(
        0 <= l < r <= size[0] and 0 <= t < b <= size[1],
        f"框 {a} 超出素材 {size} 或面积为零",
    )
    return list(a)


def union(rects):
    return [fn(v) for fn, v in zip([min, min, max, max], zip(*rects))]


def locate(page, target, scale, size):
    letters = []
    for block in page.get_text("rawdict", sort=True).get("blocks", []):
        for line in block.get("lines", []):
            for span in line["spans"]:
                for c in span["chars"]:
                    if not c["c"].isspace():
                        letters.append((c["c"], c["bbox"], id(line)))

    def strip(s):
        return "".join(s.split())

    text = "".join(c[0] for c in letters)
    q = strip(target["text"])
    require(q, "待标注文字不能为空")
    matches = [i for i in range(len(text)) if text.startswith(q, i)]
    require(matches, "没有匹配原文。核对页码或改用截图坐标，禁止猜测位置。")
    occ = target.get("occurrence")
    if occ is None:
        require(
            len(matches) == 1, f"原文匹配 {len(matches)} 次，需指定 occurrence，从 1 计"
        )
        occ = 1
    require(type(occ) == int and 1 <= occ <= len(matches), "occurrence 超出范围")
    start = matches[occ - 1]
    part = letters[start : start + len(q)]
    groups = []
    for i, (_, box, key) in enumerate(part):
        if not i or part[i - 1][2] != key:
            groups.append([])
        groups[-1].append(box)

    def pixels(seq):
        a, b, c, d = union(seq)
        pad = (d - b) * 0.085
        return rect(
            [
                max(0, (a - pad * 0.45) * scale),
                max(0, (b - pad) * scale),
                min(size[0], (c + pad * 0.45) * scale),
                min(size[1], (d + pad) * scale),
            ],
            size,
        )

    focus = None
    if "focus" in target:
        needle = strip(target["focus"])
        require(
            needle and q.count(needle) == 1 and len(groups) == 1,
            "收窄目标须在单行选区中唯一出现。可缩短原文或提供两个像素框。",
        )
        pos = q.index(needle)
        focus = pixels([v[1] for v in part[pos : pos + len(needle)]])
    return [(pixels(g), focus) for g in groups]


def read_source(path, cfg):
    targets = cfg["targets"]
    require(isinstance(targets, list) and targets, "至少给出一个目标")
    pdf = path.suffix.lower() == ".pdf"
    page = None
    if pdf:
        import fitz

        doc = fitz.open(path)
        p = cfg.get("page")
        require(
            type(p) == int and 1 <= p <= len(doc), "PDF 需要指定有效 page，文件首页为 1"
        )
        page = doc[p - 1]
        require(not page.rotation, "旋转 PDF 请先按显示方向转成图像，用像素框标注")
        scale = min(5.0, 5400 / max(page.rect.width, page.rect.height))
        pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csRGB)
        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    else:
        with Image.open(path) as im:
            require(not getattr(im, "is_animated", False), "动态图请先选定静帧")
            src = ImageOps.exif_transpose(im).convert("RGBA")
            img = Image.new("RGB", src.size, "white")
            img.paste(src, mask=src.getchannel("A"))
    result = []
    for e in targets:
        if isinstance(e, str):
            e = {"text": e}
        if isinstance(e, list):
            e = {"box": e}
        require(isinstance(e, dict), "targets 需包含原文或矩形框")
        if pdf:
            require(
                "text" in e and set(e) <= {"text", "occurrence", "focus"},
                "PDF 使用原文匹配，手动框选请先渲染为图片",
            )
            result.extend(locate(page, e, scale, img.size))
        else:
            require("box" in e and set(e) <= {"box", "focus"}, "图片需使用原图像素框")
            outer = rect(e["box"], img.size)
            inner = rect(e["focus"], img.size) if "focus" in e else None
            require(
                not inner or union([inner, outer]) == outer, "收窄后的框必须在原框内"
            )
            result.append((outer, inner))
    if pdf:
        doc.close()
    return img, result


def clip(t):
    return min(1.0, max(0.0, t))


def sample(name, t):
    arr = CURVE[name]
    pos = clip(t) * (len(arr) - 1)
    k = min(len(arr) - 2, int(pos))
    return arr[k] + (pos - k) * (arr[k + 1] - arr[k])


def camera(size, canvas, targets, kind, u, fixed):
    w, h = canvas
    iw, ih = size
    a, b, c, d = union([r for r, _ in targets])
    bw, bh = c - a, d - b
    cx, cy = (a + c) / 2, (b + d) / 2
    cover = max(w / iw, h / ih)
    fit = min(w / iw, h / ih)
    cap = min(0.92 * w / bw, 0.78 * h / bh)
    line = statistics.median(r[3] - r[1] for r, _ in targets)
    z = min(cap, cover * 2.55, max(cover, h * 0.090 / line))
    if fixed:
        z = fit
        return [z, z, (w - iw * z) / 2, (h - ih * z) / 2]
    if kind == "focus":
        z *= sample("push", (u - 11) / 66)
    else:
        z *= sample("creep", (u - 11) / 35)
    z = max(min(cover, cap), z)

    def pan(center, limit, end, which):
        if limit * z <= end:
            return (end - limit * z) * 0.5
        goal = center * z - end / 2
        # Scroll only if there is actual preceding content.
        if which == "y" and u < 11:
            goal -= end * 1.45 * (1 - clip(u / 11)) ** 1.7
        return -min(limit * z - end, max(0, goal))

    return [z, z, pan(cx, iw, w, "x"), pan(cy, ih, h, "y")]


def schedule(targets, mode):
    n = len(targets)
    if mode == "focus":
        return [(21, 34, "sweep")] * n, 50, 53, 78
    if n == 1:
        strokes = [(21, 34, "sweep")]
    elif n == 2:
        strokes = [(21, 33, "line"), (32, 46, "last")]
    else:
        a, b = targets[0][0], targets[1][0]
        tail = a[0] > b[0] and a[2] - a[0] < 0.85 * (b[2] - b[0]) and b[1] > a[3]
        strokes = [(21, 25, "tail")] if tail else []
        for i in range(n - len(strokes)):
            start = (26 if tail else 21) + 11 * i
            last = len(strokes) == n - 1
            strokes.append(
                (start, start + (14 if last else 12), "last" if last else "line")
            )
    dim = max(48, strokes[-1][1] - 3)
    return strokes, dim, dim + 2, dim + 25


def plan(size, targets, cfg):
    require(
        not (
            set(cfg)
            - {
                "source",
                "page",
                "mode",
                "targets",
                "canvas",
                "fps",
                "cue",
                "seconds",
                "camera",
            }
        ),
        "配置包含未知字段，请核对 highlight.md",
    )
    kind = cfg.get("mode", "keep")
    require(kind in ("focus", "keep", "spot"), "mode 必须为 focus、keep、spot")
    require(
        all((f is not None) == (kind == "focus") for _, f in targets),
        "只有 focus 模式需要每个选区都给出收窄目标",
    )
    w, h = cfg.get("canvas", [1920, 1080])
    fps = cfg.get("fps", 25)
    require(
        all(type(k) == int and 240 <= k <= 4096 and not k % 2 for k in [w, h]),
        "画幅尺寸需为 240–4096 内的偶数",
    )
    require(type(fps) == int and 15 <= fps <= 60, "帧率需为 15–60 内的整数")
    require(cfg.get("camera", "auto") in ("auto", "fixed"), "camera 可用 auto 或 fixed")
    strokes, dim, shadow, base = schedule(targets, kind)
    total = round(float(cfg.get("seconds", base / 25)) * fps)
    cue = round(float(cfg.get("cue", 21 * total / (base * fps))) * fps)
    require(
        1 <= cue < total and total - cue >= max(9, math.ceil((base - 21) * fps / 50)),
        "起笔时间或时长不足，需留出展开及停读时间",
    )

    def timing(n):
        if n < cue:
            return 20 * n / max(1, cue - 1)
        return 21 + (base - 22) * (n - cue) / (total - 1 - cue)

    frames = []
    for n in range(total):
        u = timing(n)
        cam = camera(size, (w, h), targets, kind, u, cfg.get("camera") == "fixed")
        sx, sy, tx, ty = cam
        boxes = []
        for j, ((outer, inner), (start, end, name)) in enumerate(zip(targets, strokes)):
            if u + 1e-7 < start:
                continue
            triple = kind == "focus" and len(targets) == 3
            if triple:
                name = f"grow{j}"
            p = sample(name, (u - start + 1) / (end - start + 1))
            x, y, r, b = outer
            bounds = [x, y, x + (r - x) * p, b]
            if inner is not None:
                for side, (v, dest) in enumerate(zip(bounds, inner)):
                    edge = f"edge{j}_{side}"
                    k = sample(
                        edge if triple and edge in CURVE else "collapse", (u - 44) / 9
                    )
                    bounds[side] = v + (dest - v) * k
            x, y, r, b = bounds
            box = [sx * x + tx, sy * y + ty, sx * r + tx, sy * b + ty]
            require(
                -0.02 <= box[0] < box[2] <= w + 0.02
                and -0.02 <= box[1] < box[3] <= h + 0.02,
                f"第 {n} 帧选区超出画幅，检查截图或设置 fixed",
            )
            boxes.append([round(v, 3) for v in box])
        phase = 0 if u < dim else (1 if u < dim + 1 else 2)
        color = [
            [183, 205, 242],
            [173, 195, 232],
            [165 if kind == "focus" else 162, 183, 219],
        ][phase]
        shade = [1, 0.747, 0.494][phase]
        alpha = 0 if u < shadow else (0.48 if u < shadow + 1 else 0.94)
        if kind == "spot":
            # Untinted photo detail uses a moving cutout, visible from the first wipe.
            color = [255] * 3
            shade = 1 if u < 21 else (0.747 if u < 22 else 0.494)
            alpha = 0.94 if u >= strokes[-1][1] else 0
        frames.append(
            dict(
                plate="source.png",
                cam=[round(v, 7) for v in cam],
                boxes=boxes,
                dim=shade,
                blue=color,
                shadow=alpha,
            )
        )

    def nearest(u):
        return min(range(total), key=lambda i: abs(timing(i) - u))

    checks = [
        cue - 1,
        cue,
        nearest(strokes[0][1]),
        nearest(dim),
        nearest(shadow + 1),
        total - 1,
    ]
    return dict(width=w, height=h, fps=fps, frames=frames), checks


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("config", type=Path)
    p.add_argument("output", type=Path, help="新目录，禁止覆盖旧样片")
    p.add_argument("--plan", action="store_true", help="只检查定位和运动，不渲染")
    args = p.parse_args()
    cfg = json.loads(args.config.read_text(encoding="utf-8-sig"))
    source = (args.config.resolve().parent / cfg["source"]).resolve(strict=True)
    img, targets = read_source(source, cfg)
    track, checks = plan(img.size, targets, cfg)
    out = args.output
    out.mkdir(parents=True, exist_ok=False)
    img.save(out / "source.png")
    (out / "track.json").write_text(
        json.dumps(track, separators=(",", ":")), encoding="utf-8"
    )
    recipe = dict(
        cfg,
        source="source.png",
        targets=[dict(box=b, focus=f) if f else b for b, f in targets],
    )
    recipe.pop("page", None)
    (out / "recipe.json").write_text(
        json.dumps(recipe, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    stats = {
        "regions": len(targets),
        "mode": cfg.get("mode", "keep"),
        "output": str(out),
    }
    onset = next(i for i, f in enumerate(track["frames"]) if f["boxes"])
    stats.update(
        first_mark_frame=onset, first_mark_seconds=round(onset / track["fps"], 6)
    )
    if not args.plan:
        stats.update(write(track, out, checks))
    (out / "check.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(stats, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, FileNotFoundError, FileExistsError) as e:
        raise SystemExit(f"高亮未生成 · {e}")
