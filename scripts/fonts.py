"""Find a local CJK typeface for Pillow. No network calls or bundled fonts."""

import os
from pathlib import Path


def typeface(job, parent):
    if job.get("font"):
        path = parent / job["font"]
        if not path.is_file():
            raise ValueError(f"找不到指定的字体 {path}")
        return str(path)
    candidates = [
        os.environ.get("YANMAI_FONT"),
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/System/Library/Fonts/STHeiti Light.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf",
        "C:/Windows/Fonts/msyh.ttc",
    ]
    for path in candidates:
        if path and Path(path).is_file():
            return str(Path(path).resolve())
    raise ValueError(
        "请在 job.json 中指定中文字体 font，或将 YANMAI_FONT 设为字体文件的绝对路径。"
    )
