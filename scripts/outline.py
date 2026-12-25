"""S15 object labels for new stills. See references/outline.md. No original project required."""

import argparse
import json
import math
import re
import unicodedata
from pathlib import Path

import numpy as np
from draw import ASSETS, write
from PIL import Image, ImageOps

P = json.loads((ASSETS / "outline-v1.json").read_text(encoding="utf-8-sig"))


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


def box(v, w, h):
    need(
        len(v) == 4 and 0 <= v[0] < v[2] <= w and 0 <= v[1] < v[3] <= h,
        f"框超出素材 {w}×{h} 或面积为零 {v}",
    )
    return np.array(v, float)


def overlap(a, b, g=0):
    return min(a[2], b[2]) + g > max(a[0], b[0]) and min(a[3], b[3]) + g > max(
        a[1], b[1]
    )


def bounds(q):
    return [*np.min(q, axis=0), *np.max(q, axis=0)]


def contour(o, w, h, k):
    # Absolute SVG commands only, with a common coordinate space for labels and plate.
    if "path" in o:
        d = o["path"]
    else:
        x, y, u, v = box(o["box"], w, h)
        r = min(
            float(o.get("radius", 0.12 * min(u - x, v - y))), (u - x) / 2, (v - y) / 2
        )
        need(r >= 0, "圆角不能为负")
        d = f"M {(x + u) / 2} {y} L {x + r} {y} Q {x} {y} {x} {y + r} L {x} {v - r} Q {x} {v} {x + r} {v} L {u - r} {v} Q {u} {v} {u} {v - r} L {u} {y + r} Q {u} {y} {u - r} {y} Z"
    kinds = {"M": 1, "L": 1, "C": 3, "Q": 2, "Z": 0}
    need(
        isinstance(d, str)
        and re.fullmatch(r"[MLCQZ\d.,\s+-]+", d)
        and d.strip().startswith("M")
        and d.strip().endswith("Z")
        and d.count("M") == d.count("Z") == 1,
        "轮廓需单条闭合路径，使用绝对 M L C Q Z",
    )
    seq = re.findall(r"[MLCQZ]|[-+]?(?:\d*\.)?\d+", d)
    path = []
    pts = []
    i = 0
    while i < len(seq):
        op = seq[i]
        need(op in kinds, "每段都要写 SVG 命令")
        end = i + 1 + 2 * kinds[op]
        p = np.asarray(seq[i + 1 : end], float).reshape(-1, 2) * k
        path.append(op + " " + " ".join(f"{v:.3f}" for v in p.ravel()))
        if op == "M":
            pts = [p[0]]
        else:
            part = [pts[-1], *(p if op != "Z" else [pts[0]])]
            n = len(part) - 1
            pts.extend(
                sum(
                    q * math.comb(n, j) * t**j * (1 - t) ** (n - j)
                    for j, q in enumerate(part)
                )
                for t in np.linspace(0.025, 1, 40)
            )
        i = end
    b = box(bounds(pts), w * k + 0.01, h * k + 0.01)
    size = min(b[2] - b[0], b[3] - b[1])
    need(size >= 9, "目标太小，先换清晰构图")
    return " ".join(path), np.asarray(pts), b, size


def length(s):
    return sum(1 if unicodedata.east_asian_width(c) in "FW" else 0.61 for c in s)


def place(i, o, pts, rects, used, gray, unit, ui):
    H, W = gray.shape
    x, y, u, v = rects[i]
    cy = (y + v) / 2
    title = o.get("label", "").strip()
    tag = o.get("tag", "").strip()
    need(
        title and len(title) <= 24 and len(tag) <= 28 and "\n" not in title + tag,
        "名称及用途请用单行短词",
    )
    views = o.get("examples", [])
    need(isinstance(views, list), "examples 用图片路径数组")
    best = None
    cost = math.inf
    # A callout must not cover another target, an exclusion area, or a previous label.
    for scale in [1, 0.86, 0.72]:
        U = unit * scale
        font = (55 if ui else 82) * U
        nw = font * max(1, length(title) * 0.9)
        nh = font * 1.12
        th = font * 0.67 if tag else 0
        tw = font * (0.35 + 0.45 * length(tag)) if tag else 0
        vw, vh = (425 * U, 205 * U) if views else (0, 0)
        for side in [1, -1]:
            if o.get("side", "auto") not in ["auto", "right" if side == 1 else "left"]:
                continue
            # Start on the actual extreme, including tapered or curved objects.
            score = side * pts[:, 0] - 0.7 * abs(pts[:, 1] - cy)
            ax, ay = pts[score.argmax()]
            for sign in [-1, 1]:
                horizontal = sign < 0
                width = max(vw, nw + tw + 12 * U if tag and horizontal else max(nw, tw))
                height = (
                    nh
                    + 20 * U
                    + (th + 12 * U if tag and not horizontal else 0)
                    + (vh + 18 * U if views else 0)
                )
                for reach in [128, 78, 196, 264, 46, 355]:
                    near = (u if side > 0 else x) + side * U * reach
                    left = near if side > 0 else near - width
                    if left < 20 * unit or left + width > W - 20 * unit:
                        continue
                    for offset in [62, 105, 30, 160, 220, -38, -95, -155, 285]:
                        ly = ay + sign * offset * U
                        top = ly if sign > 0 else ly - height
                        b = [left, top, left + width, top + height]
                        if (
                            top < 22 * unit
                            or b[3] > H - 22 * unit
                            or any(overlap(b, q, 12 * unit) for q in rects + used)
                        ):
                            continue
                        # Keep the angled segment clear of unrelated objects and labels.
                        others = rects[:i] + rects[i + 1 :] + used
                        if any(
                            overlap(bounds([(ax, ay), (near, ly)]), q, 4 * unit)
                            for q in others
                        ):
                            continue
                        edge = gray[
                            max(0, int(ly - 4 * U)) : int(ly + 4 * U + 1),
                            int(left) : int(left + width),
                        ]
                        contrast_penalty = float(edge.std()) * 0.28 if edge.size else 0
                        z = gray[int(top) : int(b[3]), int(left) : int(b[2])]
                        texture = float(z.std())
                        c = (
                            contrast_penalty
                            + texture * 0.8
                            + abs(reach - 128) * 0.1
                            + abs(offset - 62) * 0.12
                            + (1 - scale) * 100
                        )
                        c += 0 if horizontal == (cy >= H / 2) else 7
                        if c >= cost:
                            continue
                        cost = c
                        ink = "#182539" if z.mean() > 151 else P["ink"]
                        nx = near if side > 0 else near - nw
                        ny = ly + 16 * U if sign > 0 else ly - 16 * U - nh
                        name = [nx, ny, nw, nh]
                        tx = (
                            nx + nw + 12 * U
                            if horizontal and side > 0
                            else nx - 12 * U - tw
                            if horizontal
                            else near
                            if side > 0
                            else near - tw
                        )
                        ty = ny + 0.05 * nh if horizontal else ny + nh + 9 * U
                        wx = left
                        wy = top if horizontal else b[3] - vh
                        a = dict(
                            title=title,
                            tag=tag,
                            ink=ink,
                            shadow="#ffffffab" if ink != P["ink"] else "#081125a8",
                            lead=[[ax, ay], [near, ly], [near + side * nw, ly]],
                            ref=[nx + nw / 2, ny + nh / 2],
                            name=name,
                            clip=[
                                nx - 4 * U,
                                min(ly, ny - 6 * U) if horizontal else ly,
                                nw + 8 * U,
                                nh + 22 * U,
                            ],
                            horizontal=horizontal,
                            lineWidth=max(1.22, unit * 1.38),
                            join="round",
                        )
                        if tag:
                            a.update(
                                plate=[tx, ty, tw, th],
                                corner=th * 0.12,
                                tagClip=[tx, ty, tw, th],
                                letters=[
                                    tx + th * 0.16,
                                    ty + th * 0.1,
                                    tw - th * 0.32,
                                    th * 0.8,
                                ],
                            )
                        if views:
                            a.update(
                                window=[wx, wy, vw, vh], radius=13 * U, rim=3.6 * U
                            )
                        best = (a, b)
    need(best is not None, "名签放不下或会遮挡，请缩短字样、换侧、重新构图或拆镜头")
    return best


def build(job, source, examples):
    w, h = source.size
    W, H = job.get("canvas", [w + (w % 2), h + (h % 2)])
    fps = job.get("fps", 25)
    ui = job.get("ui", False)
    need(
        all(type(n) == int and n >= 240 and not n % 2 for n in (W, H))
        and type(fps) == int
        and 1 <= fps <= 120,
        "画布要用偶数像素，帧率用整数",
    )
    need(abs((W / H) / (w / h) - 1) < 0.006, "先按目标画幅构图，再量坐标，避免裁掉标注")
    unit = min(W, H) / 1080
    k = W / w
    objects = job["targets"]
    need(1 <= len(objects) <= 2, "每镜处理一到两个对象，更多请按口播拆镜")
    data = [contour(o, w, h, k) for o in objects]
    rects = [c[2] for c in data] + [box(b, w, h) * k for b in job.get("avoid", [])]
    gray = np.asarray(source.convert("L").resize((W, H)))
    frames = lambda t: round(float(t) * fps)
    cue = [frames(o.get("cue", 0.68 + 0.48 * i)) for i, o in enumerate(objects)]
    need(min(cue) >= 0, "起笔不能早于片头")
    mode = job.get("camera", "fixed" if ui else "follow")
    need(mode in ("fixed", "follow"), "camera 取 fixed 或 follow")
    order = job.get("order", list(range(1, len(objects) + 1)))
    need(
        sorted(order) == list(range(1, len(objects) + 1)),
        "解说顺序从 1 开始，包含各目标一次",
    )
    times = [None] * len(objects)
    t = max(cue) + frames(1.38)
    for rank, idx in enumerate(order):
        ob = objects[idx - 1]
        start = frames(ob["explain"]) if "explain" in ob else t
        need(
            start >= max(cue) + frames(1.12) and (rank == 0 or start >= t),
            "解说过早或小窗时长不足，调后 explain",
        )
        times[idx - 1] = start
        t = start + frames(max(1.65, 1.12 + 1.05 * len(ob.get("examples", []))))
    count = frames(job["seconds"]) if "seconds" in job else t
    items = []
    used = []
    regions = []
    samples = [1] * count
    details = []

    def blur(a, b, n):
        for j in range(max(0, a), min(b + 1, count)):
            samples[j] = max(n, samples[j])

    for i, (o, (path, points, b, size)) in enumerate(zip(objects, data)):
        a, block = place(i, o, points, rects, used, gray, unit, ui)
        used.append(block)
        regions.append(bounds(np.array([b, block]).reshape(-1, 2)))
        bottom = a["horizontal"]
        motion = P["dome" if bottom else "bullet"]

        def curve(key, origin=None, factor=1):
            delay, values = motion[key]
            if origin is None:
                origin = cue[i] + frames(delay / 25)
            last = max(1, frames((len(values) - 1) / 25))
            vals = (
                np.interp(
                    np.linspace(0, len(values) - 1, last + 1),
                    np.arange(len(values)),
                    values,
                )
                * factor
            )
            return [origin, vals.tolist()]

        a.update(
            path=path,
            end=count,
            weight=max(1, min(P["weight"] * unit, size * (0.063 if ui else 0.095))),
            outline=curve("outline"),
            draw=curve("draw"),
            dy=curve("dy", factor=(a["name"][3] + 17 * unit) / abs(motion["dy"][1][0])),
        )
        start = times[i]
        pos = order.index(i + 1)
        out = times[order[pos + 1] - 1] if pos + 1 < len(order) else count
        need(cue[i] + frames(1.55) <= count, "起笔后请留出描边和读名时间")
        if mode == "follow":
            need(start + frames(1.05) <= out, "推进后留出停读时间，或用 fixed")
        blur(a["dy"][0], a["dy"][0] + len(a["dy"][1]), 5)
        if a.get("tag"):
            when = start + frames(1.2 if "window" in a else 0.32)
            need(when + frames(0.92) <= out, "用途标签来不及读完，请延长或省去标签")
            dist = a["plate"][2 if bottom else 3]
            for key, lag in [("colorIn", 0), ("typeIn", 1 if bottom else 6)]:
                a[key] = curve(
                    key, when + frames(lag / 25), dist / abs(motion[key][1][0])
                )
            blur(when, when + frames(0.52), 5)
        if "window" in a:
            begin = start + frames(0.3)
            a["border"] = curve("border", begin)
            a["out"] = out
            first = begin + frames(0.52)
            nv = len(o["examples"])
            need(out - first >= nv * frames(0.76), "换图太快，减少例图或增加时长")
            a["views"] = [
                [first + round(j * (out - first) / nv), key]
                for j, key in enumerate(examples[i])
            ]
            blur(begin, begin + frames(0.88), 5)
        items.append(a)
        details.append(
            dict(
                label=a["title"],
                first_mark_frame=cue[i],
                leader=a["draw"][0],
                name=a["dy"][0],
                explain=start
                if (mode == "follow" or a.get("tag") or a.get("views"))
                else None,
                name_box=a["name"],
                anchor=a["lead"][0],
                example_frames=[q[0] for q in a.get("views", [])],
            )
        )
    # Reframe the entire label and contour together. Never reveal the outside of the image.
    poses = [[1.0, 0.0, 0.0] for _ in range(count)]
    if mode == "follow":
        for rank, idx in enumerate(order):
            l, t, r, b = regions[idx - 1]
            pad = 32 * unit
            z = max(1.0, min(1.36, (W - pad * 2) / (r - l), (H - pad * 2) / (b - t)))
            # Retain a nearby companion annotation if a minor zoom adjustment saves its edge.
            if len(regions) == 2:
                other = regions[1 - (idx - 1)]
                for candidate in np.linspace(z, max(1, z - 0.13), 14):
                    u0 = np.clip((W - (l + r) * candidate) / 2, W * (1 - candidate), 0)
                    v0 = np.clip((H - (t + b) * candidate) / 2, H * (1 - candidate), 0)
                    if (
                        other[0] * candidate + u0 >= pad
                        and other[1] * candidate + v0 >= pad
                        and other[2] * candidate + u0 <= W - pad
                        and other[3] * candidate + v0 <= H - pad
                    ):
                        z = float(candidate)
                        break
            goal = [
                z,
                np.clip((W - (l + r) * z) / 2, W * (1 - z), 0),
                np.clip((H - (t + b) * z) / 2, H * (1 - z), 0),
            ]
            start = times[idx - 1]
            prev = poses[start - 1]
            c = P["pan" if rank else "push"]
            dur = frames((len(c) - 1) / 25)
            for n in range(start, count):
                mix = float(np.interp((n - start) * 25 / fps, np.arange(len(c)), c))
                poses[n] = [a + (b - a) * mix for a, b in zip(prev, goal)]
            blur(start, start + dur, 9)
            # A previous close-up can leave a fragment at the edge. Hide other callouts during a new focus.
            for j, a in enumerate(items):
                if j == idx - 1:
                    continue
                box1 = regions[j]
                s, x, y = goal
                if (
                    box1[0] * s + x < pad * 0.55
                    or box1[1] * s + y < pad * 0.55
                    or box1[2] * s + x > W - pad * 0.55
                    or box1[3] * s + y > H - pad * 0.55
                ):
                    a.setdefault("hide", []).append(
                        [
                            start + dur // 2,
                            times[order[rank + 1] - 1]
                            if rank + 1 < len(order)
                            else count,
                        ]
                    )
    track = dict(
        style="outline",
        width=W,
        height=H,
        fps=fps,
        source=[0, 0, W, H],
        frames=poses,
        unit=unit,
        items=items,
        samples=samples,
        flicker=job.get("flicker", True),
        stroke=P["stroke"],
        tag=P["tag"],
        ink=P["ink"],
    )
    picks = [
        max(0, min(cue) - 1),
        min(cue) + frames(0.55),
        max(cue) + frames(1.20),
        min(times) + frames(0.52),
        max(times) + frames(0.32),
        count - 1,
    ]
    picks = sorted(set(min(count - 1, v) for v in picks))
    for v in np.linspace(0, count - 1, 7, dtype=int):
        if len(picks) == 6:
            break
        if v not in picks:
            picks.append(int(v))
    return track, details, sorted(picks)


def load(path):
    with Image.open(path) as im:
        need(
            not getattr(im, "is_animated", False),
            "先取一个静止画面，不能用固定描边代替运动跟踪",
        )
        return ImageOps.exif_transpose(im).convert("RGB")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("job", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument("--plan", action="store_true")
    args = ap.parse_args()
    out = args.output
    job = json.loads(args.job.read_text(encoding="utf-8-sig"))
    src = args.job.parent / job["source"]
    image = load(src)
    copies = {"source": image}
    job["source"] = "source.png"
    keys = []
    for i, a in enumerate(job["targets"]):
        keys.append([])
        for j, p in enumerate(a.get("examples", [])):
            key = f"example-{i + 1}-{j + 1}"
            copies[key] = load(args.job.parent / p)
            a["examples"][j] = key + ".png"
            keys[-1].append(key)
    track, info, checks = build(job, image, keys)
    out.mkdir(parents=True, exist_ok=False)
    plates = {}
    for k, im in copies.items():
        plates[k] = out / (k + ".png")
        im.save(plates[k])

    def save(n, obj):
        (out / n).write_text(
            json.dumps(obj, default=float, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    save("recipe.json", job)
    save("track.json", track)
    report = dict(
        targets=info,
        camera=job.get("camera", "fixed" if job.get("ui") else "follow"),
        planned_frames=len(track["frames"]),
        plan_only=args.plan,
    )
    if not args.plan:
        report.update(write(track, out, checks, plates))
    save("check.json", report)
    print(
        json.dumps(
            {
                "directory": str(out),
                "frames": report["planned_frames"],
                "cue_frames": [r["first_mark_frame"] for r in info],
                "rendered": not args.plan,
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
