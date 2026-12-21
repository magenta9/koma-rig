# koma-rig

AI 视频创作与生成工作站 —— 从本地导演分镜、角色视觉资产锚定，到双轨画面生成与最终剪辑成片。

> **koma**（齣 / コマ）：分镜的一格、胶片的一帧 · **rig**：模块化的摄影套件与算力工作台。

## 项目愿景

`koma-rig` 旨在把分散的 AI 视频制作环节串联为一套本地主导、可复现、可精确迭代的制片工作站，打通从创意到最终成片的四个核心阶段：

1. **本地导演分镜（Local Direction & Storyboarding）**
   在进入高成本生成前，先在本地完成戏剧结构、镜头调度（景别、焦段、机位动机、光影、切点）与节奏规划，产出可审阅的分镜表与模型专属提示词。
2. **角色与视觉资产生成（Character & Visual Assets）**
   生成并锁定角色设定图（Character Sheets）、空间多机位参考与分镜关键帧（Keyframes），解决跨镜头角色变脸、服装漂移与空间不连贯问题。
3. **双轨画面生成（Dual-Engine Generation）**
   根据题材与画面确定性需求，支持两种互补的成片生成路径（也可在同一部片子中混合使用）：
   - **路线 A · 远程算力多模型视频生成**：连接远程 GPU 算力（如 Google Colab / 自建 ComfyUI 节点及多模型网关），按镜头特性调度不同生成式视频模型（如 MiniMax H3、Veo、Seedance、Kling 等）完成实拍感、剧情与复杂动态镜头生成。
   - **路线 B · 代码驱动动态设计（基于 [Cinetic](https://github.com/Leonxlnx/cinetic)）**：集成 `cinetic` 相关 Skill（`cinetic-studio` 等），面向产品发布宣传片、真实软件 UI 演示、动态字体排版（Kinetic Typography）与合成转场，直接用可编辑代码确定性地渲染每一帧。
4. **质检、剪辑与成片交付（QA, Editing & Final Cut）**
   对生成样片（Dailies）进行流畅度、连续性与音画同步筛查，结合配乐卡点、配音音效与字幕封装，在本地组装并导出最终可交付成片。

```mermaid
flowchart LR
    Brief["创意 / Brief"] --> Dir["1. 本地导演分镜"]
    Dir --> Asset["2. 角色与关键帧资产"]
    Asset --> GenModel["3A. 远程算力多模型生成 (Colab / H3 / Veo / Seedance)"]
    Dir --> CodeMotion["3B. 代码驱动动态设计 (Cinetic Skill)"]
    Asset -.-> CodeMotion
    GenModel --> Cut["4. 样片质检与剪辑成片"]
    CodeMotion --> Cut
```

## 已集成的 Agent Skills

项目级技能统一维护在 `.agents/skills/` 下：

- [`video`](.agents/skills/video/SKILL.md)（来自 [`smixs/visual-skills`](https://github.com/smixs/visual-skills)）：本地导演阐述、14 维分镜表、观众留存检查与多模型视频 Prompt 编译。
- [`image`](.agents/skills/image/SKILL.md)（来自 [`smixs/visual-skills`](https://github.com/smixs/visual-skills)）：角色资产表、多宫格故事板、分镜关键帧与参考图视觉风格提取。
- [`cinetic-studio`](.agents/skills/cinetic-studio/SKILL.md)（来自 [`Leonxlnx/cinetic`](https://github.com/Leonxlnx/cinetic)）：代码驱动动态设计、精确排版动画、合成特效与音画节奏质检。

## 工作区规范与标准工具链

- **本地依赖**：需安装 `uv` 与 `ffmpeg`（含 `libx264`、`ffprobe`），执行 `uv sync` 初始化 Python 3.12 工作站环境；如需直连 Google Flow 订阅积分，另装 `uv tool install --python 3.12 gflow-cli`。
- **标准制片命令**（由每个作品目录下的 `manifest.json` 驱动）：
  - 批量渲染样片与可选旁白：`uv run python scripts/render_dailies.py projects/<slug>`（支持 `--dry-run`、`--only 01,03`、断点续跑）
  - 本地响度配平、Skia 字幕/章节落版、严格 `Rec.709` 封装与 `review.py` 终检：`uv run python scripts/assemble.py projects/<slug>`
- **作品隔离**：所有具体视频项目存放在 `projects/<slug>/`（已加入 `.gitignore`，不进入仓库版本控制）；目录结构与多 Skill 产物交接约定见 [`AGENTS.md`](AGENTS.md)。
