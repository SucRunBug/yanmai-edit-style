// 静态文档、选区和投影互不依赖。相机作用于文档，选区已投影到输出画面的像素坐标。
(() => {
  "use strict";
  const { frames, fps, width, height } = window.TRACK;
  const canvas = document.getElementById("frame");
  const stage = document.getElementById("stage");
  const ctxOptions = { alpha: false, willReadFrequently: true };
  const ctx = canvas.getContext("2d", ctxOptions);
  const field = document.createElement("canvas");
  field.width = width;
  field.height = height;
  const mask = field.getContext("2d", ctxOptions);
  const images = new Map();
  const palette = { paper: "rgb(253,253,253)", black: "0,0,0" };

  window.layers = { highlights: true, dimming: true, shadows: true };
  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = "high";

  async function prepare() {
    if (canvas.width !== width || canvas.height !== height ||
        fps !== Number(stage.dataset.fps) ||
        frames.length !== Math.round(fps * Number(stage.dataset.duration))) {
      throw Error("画幅、帧率或总帧数与工程不符");
    }
    const names = new Set(frames.map(f => f.plate));
    await Promise.all(Array.from(names, async name => {
      const image = new Image();
      image.src = window.PLATES[name];
      try { await image.decode(); }
      catch (err) { throw new Error("无法加载图层 " + name, {cause: err}); }
      images.set(name, image);
    }));
    drawFrame(0);
  }

  function drawFrame(n) {
    const { highlights, dimming, shadows } = window.layers;
    const index = Math.min(frames.length - 1, Math.max(0, Math.round(n)));
    const { plate, cam, blue, dim, shadow, boxes } = frames[index];
    const [sx, sy, tx, ty] = cam;
    ctx.fillStyle = palette.paper;
    ctx.fillRect(0, 0, width, height);
    ctx.setTransform(sx, 0, 0, sy, tx, ty);
    ctx.drawImage(images.get(plate), 0, 0);
    ctx.resetTransform();

    const showBlue = highlights && boxes.length;
    if (showBlue || (dimming && dim !== 1)) {
      // 灰色乘数仅作用于选区以外。遮罩在纸面上整体正片叠底一次，使白纸着色、黑字保持原黑。
      const p = Math.round(255 * (dimming ? dim : 1));
      mask.fillStyle = "rgb(" + p + "," + p + "," + p + ")";
      mask.fillRect(0, 0, width, height);
      if (showBlue) {
        mask.save();
        mask.fillStyle = "rgb(" + blue.join(",") + ")";
        if (shadows && shadow > 0) {
          mask.shadowColor = "rgba(" + palette.black + "," + shadow + ")";
          mask.shadowBlur = 10;
        }
        mask.beginPath();
        for (const [x0,y0,x1,y1] of boxes) {
          if (x1 > x0 && y1 > y0) mask.rect(x0, y0, x1 - x0, y1 - y0);
        }
        mask.fill();
        mask.restore();
      }
      ctx.globalCompositeOperation = "multiply";
      ctx.drawImage(field, 0, 0);
      ctx.globalCompositeOperation = "source-over";
    }
    canvas.dataset.frame = String(index);
    return index;
  }
  window.drawFrame = drawFrame;
  window.paperReady = prepare();
})();
