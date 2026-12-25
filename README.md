# 燕麦剪辑手法库 · yanmai-edit-style

让 AI 读懂口播，再决定怎么剪。把一张冲印价目表交给它，问“两种相纸各多少钱”，它会把两档价格留在同一页上。改问“标准相纸洗 24 张要多少钱”，它会把原价带入算式。讲到实际操作时，保留连续录像。

这个 Codex Skill 来自对回形针 PaperClip 三期视频的逐段拆解。9 个验收片段归纳成 8 种手法，每种都配有选用条件、动作节奏、渲染脚本和自检方法。也可以用同一套流程拆解自己的参考片。

[安装与试跑](#安装与试跑) · [给 AI 的提示词](#给-ai-的提示词) · [参考片拆解 SOP](references/extract.md) · [手法索引](references/index.tsv)

## 八种剪法

下面用一场虚构的摄影展演示选法。[示例脚本](examples/demo.py)会在本地生成相机插图、头像、价目表和展厅平面图。点击手法名可查看完整用法。

| [素材高亮](references/highlight.md) | [数字接入算式](references/equation.md) |
|:---|:---|
| 两种相纸各多少钱？ | 标准相纸每张 2 元，洗 24 张呢？ |
| ![依次划亮并保留两行价格](examples/preview/highlight.gif) | ![单价接入乘式得到 48 元](examples/preview/equation.gif) |
| **[描边引线](references/outline.md)** | **[整图引出局部样本](references/details.md)** |
| 回放键在哪儿？ | 按键上的符号和握柄上的纹路长什么样？ |
| ![沿回放键描边并引出名称](examples/preview/outline.gif) | ![保留相机全貌并放大两处细节](examples/preview/details.gif) |
| **[两种方案换边分述](references/switch.md)** | **[同图分区着色与运镜](references/regions.md)** |
| 先讲薄荷款的两个特点，再看橘红款。 | 主展厅、暗房和工坊各占哪一块？ |
| ![两款相机换边，分别列出按键与握柄特征](examples/preview/switch.gif) | ![逐区着色后退回展馆全图](examples/preview/regions.gif) |
| **[正负柱图与标识跟随](references/diverging.md)** | **[人物从主体物中出现](references/reveal.md)** |
| 平均多了 8 人，人像区却少了 20 人。 | 从相机背屏推近，让讲述者接过话头。 |
| ![五区客流净变化、均值和人像区标识](examples/preview/diverging.gif) | ![透明头像从相机背屏逐渐显现](examples/preview/reveal.gif) |

## 安装与试跑

**只想看 SOP** 可以直接读 [参考片拆解](references/extract.md) 和 [验收入库](references/accept.md)。做选法和分镜建议无需安装渲染依赖。

**在 Codex 中使用**，在终端执行下面两行，再新开会话使用 `$yanmai-edit-style`。已安装同名 Skill 时请保留原目录，在其他位置克隆后再比对。

```sh
git clone https://github.com/SucRunBug/yanmai-edit-style.git "$HOME/.agents/skills/yanmai-edit-style"
cd "$HOME/.agents/skills/yanmai-edit-style"
```

**在本地出片**，以下命令按 macOS 或 Linux 的 shell 编写。建议使用 Python 3.11–3.13。需要中文字体，Linux 可安装 Noto Sans CJK。下列命令均从仓库根目录运行。

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python scripts/diverging.py examples/diverging.json output/chart
```

打开 `output/chart/diverging.mp4` 看 6 秒样片，`proof.jpg` 看关键帧，`check.json` 核对数值、帧率和时间点。[修改访客数](examples/diverging.json)即可换一组数据。再次运行时换个新目录，保留旧版本。

高亮、描边和算式使用 Playwright 在本地离屏绘制。已安装 Google Chrome 时可直接运行。没有 Chrome 时先执行 `python -m playwright install chromium`。其余五种手法无需浏览器。

```sh
# 生成示例素材、8 份配置和 8 条样片，逐帧回读视频
python examples/demo.py output/demo

# 只做一种，也可以只生成素材与配置
python examples/demo.py output/camera --style outline
python examples/demo.py output/starter --inputs-only
```

在 `output/starter/inputs/` 修改对应的 JSON。将图片换成自己的文件，重新测量坐标并对齐口播时间。以高亮为例，先检查定位，再正式渲染。

```sh
python scripts/highlight.py output/starter/inputs/highlight.json output/plan --plan
python scripts/highlight.py output/starter/inputs/highlight.json output/take-01
```

- 路径相对任务 JSON。坐标按校正方向后的原图像素测量，时间以本镜开头为零点，单位为秒。
- 各脚本支持 `--plan`，按手法打印检查结果或生成预览文件。正式输出为静音 H.264 MP4，保留说明所需的画内标签，不添加口播字幕。高亮输出名为 `mark.mp4`。
- 中文字体找不到时，可为 Pillow 渲染器设置 `YANMAI_FONT` 指向字体文件绝对路径。浏览器绘制依赖系统安装的中文字体。

想验证输入检查时，运行 `python -m unittest discover -s tests -v`。测试覆盖重复引用、单位不匹配、取样越界、区域重叠、误用均值等情形。

## 给 AI 的提示词

**按已有口播选剪法**

> 用 $yanmai-edit-style 看这段口播、相机照片和价目表。按句写出观众要看清什么、用哪份素材、动作在哪个词出现、哪里保留原镜头。先给分镜，缺少证据的地方标出来。

**制作选定的配画**

> 用 $yanmai-edit-style 做价目表这一镜。先读标准相纸和艺术相纸的单价，再用标准相纸的价格算 24 张的总价。分别输出静音 MP4、关键帧和配置，保留原文件。

**拆解一条新参考片**

> 用 $yanmai-edit-style 拆解我提供的参考视频。把口播和画面逐句对齐，和手法库去重。先给可回放的审片台、时码和候选理由，等我选段。

[拆解 SOP](references/extract.md) 规定了两次人工决策。选段之后才重建，确认样片之后才[写入手法库](references/accept.md)。转写、抽帧和审片台由 AI 在项目里按素材和可用工具组织。八个脚本接收已经量好的任务配置，不负责整片自动转写、运动跟踪或剪辑软件工程写入。

## 来源与范围

| 参考期号 | 已验收片段 | 对应手法 |
|---|---|---|
| Vol.001 | S10 + S11、S15、S19 | 高亮两种用法、描边引线、数字接入算式 |
| Vol.002 | S22、S30 | 局部样本、片尾出场 |
| Vol.088 | S10、S05、S27 | 换边分述、分区着色、正负柱图 |

本项目为独立制作的剪辑学习工具，与原片制作方无隶属关系。期号和片段编号用于说明观察来源。仓库仅提供方法、代码、动作参数和自制示例，原视频、配音、配图、复刻工程与审片档案均未收录。请使用有权处理的素材。交付给他人前先检查输出目录中的源图、配置文件和本地路径。
