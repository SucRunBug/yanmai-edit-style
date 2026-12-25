"""S19. Validate one multiplicative chain and render a silent cue-aligned clip."""

import argparse
import json
import math
import re
import shutil
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path

from draw import ASSETS, write
from PIL import Image, ImageOps


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def number(item):
    try:
        v = Decimal(str(item))
    except InvalidOperation:
        raise ValueError("数字另填，不带计量单位") from None
    require(
        v.is_finite() and 0 < v < 10**10 and v.as_tuple().exponent >= -8,
        "需要正数，过长请先统一计量口径",
    )
    s = format(v.normalize(), "f")
    require(len(s) <= 10, "数字过长，请换计量口径")
    return v, s


def unit(item):
    u = str(item).strip()
    require(
        re.fullmatch(r"[\w¥￥$€·]{1,8}(/[\w¥￥$€·]{1,8})?", u) and len(u) <= 11,
        "每项单位用单个量或分子/分母",
    )
    a, _, b = u.partition("/")
    return a, b


def plan(job):
    fps = job.get("fps", 25)
    w, h = job.get("canvas", [1920, 1080])
    require(type(fps) == int and 12 <= fps <= 60, "帧率需为 12–60 的整数")
    require(
        all(type(x) == int and x % 2 == 0 for x in [w, h])
        and w * 9 == h * 16
        and 960 <= w <= 3840,
        "需 16:9 横屏偶数尺寸，宽 960–3840",
    )
    terms = job["terms"]
    require(isinstance(terms, list) and 2 <= len(terms) <= 4, "需要起始量和 1–3 个乘数")
    labels = job["labels"]
    require(
        isinstance(labels, list)
        and 1 <= len(labels) <= 2
        and all(
            isinstance(t, str) and t.strip() and len(t) <= 14 and "\n" not in t
            for t in labels
        ),
        "提供 1–2 条简短条件",
    )
    seconds = float(job["seconds"])
    require(0 < seconds <= 120, "检查镜头长度")
    n = round(seconds * fps)
    parts = []
    product = Decimal(1)
    denom = None
    for i, term in enumerate(terms):
        require(
            term.get("op", "×") in ("×", "*") and "operator" not in term,
            "本模板只处理逐项相乘",
        )
        require(type(term.get("show", False)) == bool, "show 应为布尔值")
        v, s = number(term["value"])
        a, b = unit(term["unit"])
        if i == 0:
            numerator = a
        else:
            require(denom == a, f"第 {i + 1} 项无法消去前项单位，请核对计价口径和换算")
        denom = b
        product *= v
        result = number(product)[1]
        outunit = numerator + ("/" + b if b else "")
        cue = float(term["cue"])
        gap = cue - parts[-1]["cue"] if i else cue
        minimum = (
            (0.60 + 0.26 * len(labels))
            if not i
            else 2.04
            if i == 1
            else (1.6 if parts[-1]["show"] else 1.05)
        )
        require(
            math.isfinite(cue) and gap + 1e-6 >= minimum,
            f"第 {i + 1} 项时间不足，至少留 {minimum:g} 秒。可拆镜或只展示结论",
        )
        show = i > 0 and (i == len(terms) - 1 or term.get("show") is True)
        parts.append(
            dict(
                value=s,
                unit=a + ("/" + b if b else ""),
                cue=cue,
                show=show,
                total=result,
                totalUnit=outunit,
            )
        )
    result = job["expect"]
    require(
        product == number(result["value"])[0]
        and parts[-1]["totalUnit"] == str(result["unit"]).strip(),
        f"实际为 {parts[-1]['total']} {parts[-1]['totalUnit']}，请核对原始依据与口播",
    )
    require(
        n / fps - parts[-1]["cue"] >= 2.04, "最后一个乘数后至少留 2.04 秒，含计数和停读"
    )
    curves = json.loads((ASSETS / "equation-v1.json").read_text(encoding="utf-8-sig"))
    checks = [
        0.4,
        parts[0]["cue"] + 0.27,
        parts[0]["cue"] + 0.88,
        parts[1]["cue"] + 0.3,
        parts[-1]["cue"] + 0.52,
        (n - 1) / fps,
    ]
    return dict(
        style="equation",
        version="v1",
        width=w,
        height=h,
        fps=fps,
        labels=labels,
        terms=parts,
        frames=list(range(n)),
        samples=[round(t * fps) for t in checks],
        curves=curves,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--plan", action="store_true")
    args = parser.parse_args()
    job = json.loads(args.job.read_text(encoding="utf-8-sig"))
    with localcontext() as context:
        context.prec = 56
        cfg = plan(job)
    src = (args.job.parent / job["source"]).resolve()
    out = args.out
    with Image.open(src) as im:
        require(getattr(im, "n_frames", 1) == 1, "请从动图选取可读静帧")
        still = ImageOps.exif_transpose(im).convert("RGBA")
    box = job.get("box", [0, 0, *still.size])
    x, y, r, b = box
    require(
        all(type(t) == int for t in box)
        and 0 <= x < r <= still.width
        and 0 <= y < b <= still.height,
        "检查原图裁切范围",
    )
    cfg["box"] = box
    summary = dict(
        total=cfg["terms"][-1]["total"],
        unit=cfg["terms"][-1]["totalUnit"],
        expression=" × ".join(t["value"] + " " + t["unit"] for t in cfg["terms"]),
        cue_frames=[round(t["cue"] * cfg["fps"]) for t in cfg["terms"]],
        seconds=len(cfg["frames"]) / cfg["fps"],
        box=box,
    )
    if args.plan:
        print(json.dumps(summary, ensure_ascii=False))
        return
    require(not out.exists() or not any(out.iterdir()), "请使用新的输出目录")
    out.mkdir(parents=True, exist_ok=True)
    still.save(out / "source.png")
    job["source"] = "source.png"
    (out / "recipe.json").write_text(
        json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out / "track.json").write_text(
        json.dumps(cfg, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    shutil.copy2(ASSETS / "equation-v1.js", out / "equation-v1.js")
    summary.update(write(cfg, out, cfg["samples"]))
    (out / "check.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError) as err:
        raise SystemExit(str(err))
