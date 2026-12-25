"""Generate a fictional photography exhibition, render selected clips and decode every frame."""

import argparse
import json
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

import av
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from fonts import typeface  # noqa: E402

STYLES = (
    "highlight",
    "equation",
    "outline",
    "details",
    "switch",
    "regions",
    "diverging",
    "reveal",
)
NAVY, MINT, ORANGE, PAPER = "#152436", "#64d5ba", "#ff7951", "#f5f2e8"


def camera(blue):
    im = Image.new("RGBA", (720, 440))
    d = ImageDraw.Draw(im)
    shell = MINT if blue else ORANGE
    d.rounded_rectangle((60, 20, 194, 62), 9, "#394657")
    d.rounded_rectangle((525, 26, 640, 66), 11, "#394657")
    d.rounded_rectangle((12, 50, 708, 426), 46, shell)
    d.rounded_rectangle((36, 80, 495, 396), 28, NAVY)
    d.rounded_rectangle((52, 96, 479, 380), 16, "#344a5e")
    d.ellipse((102, 128, 167, 193), PAPER)
    d.polygon(
        [
            (54, 340),
            (207, 201),
            (257, 251),
            (331, 158),
            (478, 317),
            (478, 364),
            (54, 364),
        ],
        fill="#36847b",
    )
    d.polygon(
        [(54, 282), (177, 240), (377, 359), (478, 330), (478, 363), (54, 363)],
        fill=MINT,
    )
    d.rounded_rectangle((523, 88, 659, 224), 32 if blue else 68, NAVY)
    d.polygon([(575, 124), (575, 188), (624, 156)], fill=PAPER)
    d.rounded_rectangle((516, 250, 680, 393), 16, "#293645")
    for x in range(529, 672, 12):
        if blue:
            for y in range(264, 387, 12):
                d.ellipse((x - 3, y - 3, x + 3, y + 3), fill="#a8bbc7")
        else:
            d.line((x, 263, x, 380), fill="#a8bbc7", width=4)
    return im


def make_jobs(root):
    face = typeface({}, root)

    def font(n):
        return ImageFont.truetype(face, n)

    ticket = Image.new("RGB", (960, 540), PAPER)
    pen = ImageDraw.Draw(ticket)
    pen.rectangle((0, 0, 25, 540), ORANGE)
    pen.text((90, 70), "光影展    /    冲印价目表", font=font(44), fill=NAVY)
    for y in [168, 290, 412]:
        pen.line((92, y, 865, y), fill="#acb4b9", width=2)
    for y, title, price in [
        (230, "标准相纸", "每张  2 元"),
        (352, "艺术相纸", "每张  5 元"),
    ]:
        pen.text((96, y), title, font=font(39), fill=NAVY, anchor="lm")
        pen.text((852, y), price, font=font(39), fill=NAVY, anchor="rm")
    pen.text((95, 452), "样例数据     /     按张计费", font=font(22), fill="#476076")
    ticket.save(root / "prices.png")

    first, second = camera(True), camera(False)
    first.save(root / "mint.png")
    second.save(root / "orange.png")
    desk = Image.new("RGB", (1280, 720), "#142332")
    desk.paste(first, (280, 140), first)
    desk.save(root / "desk.png")

    person = Image.new("RGBA", (384, 450))
    pen = ImageDraw.Draw(person)
    pen.ellipse((17, 306, 367, 640), fill=ORANGE)
    pen.ellipse((72, 15, 310, 253), fill="#182238")
    pen.rounded_rectangle((99, 77, 285, 315), 82, "#ffcf99")
    pen.ellipse((64, 52, 203, 140), fill="#182238")
    for x in (148, 236):
        pen.ellipse((x - 8, 170, x + 8, 191), fill=NAVY)
        pen.ellipse((x - 39, 140, x + 39, 218), outline=NAVY, width=6)
    pen.line((185, 178, 199, 178), fill=NAVY, width=6)
    pen.arc((159, 210, 225, 264), 0, 180, fill=NAVY, width=6)
    person.save(root / "avatar.png")

    floor = Image.new("RGB", (960, 540), "#192735")
    pen = ImageDraw.Draw(floor)
    rooms = [(70, 75, 508, 461), (534, 75, 890, 254), (534, 280, 890, 461)]
    for x, y, r, b in rooms:
        pen.rectangle((x, y, r - 1, b - 1), fill="#c9d1d5", outline="white", width=5)
        for k in range(x + 26, r - 50, 65):
            pen.rectangle((k, y + 12, k + 38, y + 23), fill="#607784")
            pen.rectangle((k, b - 24, k + 38, b - 13), fill="#607784")
    floor.save(root / "rooms.png")

    def group(color, title, labels, times):
        crops = [[495, 60, 687, 252], [526, 252, 665, 391]]
        return dict(
            name=title,
            image=color + ".png",
            items=[
                dict(label=text, crop=crop, cue=cue)
                for text, crop, cue in zip(labels, crops, times)
            ],
        )

    jobs = {
        "highlight": dict(
            source="prices.png",
            seconds=3,
            camera="fixed",
            targets=[[650, 198, 865, 262], [650, 320, 865, 384]],
        ),
        "equation": dict(
            source="prices.png",
            labels=["标准相纸"],
            seconds=5.6,
            terms=[
                dict(value=2, unit="元/张", cue=1),
                dict(value=24, unit="张", cue=3.2),
            ],
            expect=dict(value=48, unit="元"),
        ),
        "outline": dict(
            source="desk.png",
            seconds=3,
            camera="fixed",
            targets=[
                dict(label="回放键", box=[803, 228, 939, 364], radius=32, cue=0.5)
            ],
        ),
        "details": dict(
            source="desk.png",
            seconds=3.8,
            targets=[
                dict(label="回放标记", circle=[871, 296, 82], cue=1.25),
                dict(label="点纹", circle=[880, 460, 50], cue=2.4),
            ],
        ),
        "switch": dict(
            seconds=7.6,
            switch=3.7,
            groups=[
                group("mint", "薄荷款", ["圆角方键", "点纹握柄"], [1.1, 2.15]),
                group("orange", "橘红款", ["圆形按键", "条纹握柄"], [4.55, 5.9]),
            ],
        ),
        "regions": dict(
            image="rooms.png",
            seconds=5.6,
            returnAt=4.1,
            blink=False,
            zones=[
                dict(label=name, rect=room, cue=cue)
                for name, room, cue in zip(
                    ["主展厅", "暗房", "工坊"], rooms, [1, 2.2, 3.35]
                )
            ],
        ),
        "diverging": json.loads(
            (ROOT / "examples/diverging.json").read_text(encoding="utf-8")
        ),
        "reveal": dict(
            source="desk.png",
            box=[460, 262, 657, 495],
            person="avatar.png",
            seconds=3.6,
        ),
    }
    for name, job in jobs.items():
        config = dict(canvas=[960, 540], fps=25) | job
        (root / f"{name}.json").write_text(
            json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )


def check(movie, job):
    rate = job["fps"]
    total = round(job["seconds"] * rate)
    with av.open(str(movie)) as container:
        if len(container.streams) != 1 or len(container.streams.video) != 1:
            raise ValueError(f"{movie} 只应有一条视频轨")
        frames = 0
        snapshots = set()
        for i, frame in enumerate(container.decode(video=0)):
            if (
                frame.pts * frame.time_base != Fraction(i, rate)
                or [frame.width, frame.height] != job["canvas"]
            ):
                raise ValueError(f"{movie} 第 {i} 帧时码或尺寸异常")
            if i % 5 == 0:
                snapshots.add(frame.to_image().resize((32, 18)).tobytes())
            frames += 1
        if frames != total or len(snapshots) < 3:
            raise ValueError(f"{movie} 帧数或动态检查未通过")
    return frames


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="新的输出目录")
    parser.add_argument("--style", choices=STYLES, help="只渲染指定手法，默认全跑")
    parser.add_argument(
        "--inputs-only", action="store_true", help="仅生成示例素材与配置"
    )
    args = parser.parse_args()
    folder = args.output.resolve()
    if folder.exists():
        parser.error("请指定尚不存在的目录，以免覆盖旧样片。")
    inputs = folder / "inputs"
    inputs.mkdir(parents=True)
    make_jobs(inputs)
    if args.inputs_only:
        print(inputs)
        return
    for name in [args.style] if args.style else STYLES:
        out = folder / name
        config = inputs / f"{name}.json"
        cmd = [
            sys.executable,
            "-B",
            str(ROOT / "scripts" / f"{name}.py"),
            str(config),
            str(out),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if result.returncode:
            raise SystemExit(f"{name} 渲染失败\n{result.stdout}{result.stderr}")
        movie = out / ("mark.mp4" if name == "highlight" else f"{name}.mp4")
        frames = check(movie, json.loads(config.read_text(encoding="utf-8")))
        if not (out / "proof.jpg").is_file() or not (out / "check.json").is_file():
            raise ValueError(f"{name} 缺少检查结果")
        print(f"✓ {name}   {frames} 帧   {movie}", flush=True)


if __name__ == "__main__":
    main()
