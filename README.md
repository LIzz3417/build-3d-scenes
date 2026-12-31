# Build 3D Scenes

简体中文 · [English](README.en.md) · [MIT](LICENSE)

**一个帮助 Codex 搭建和修复三维场景的 Skill。** 可以从一句描述、几张照片、一份平面图或已有工程开始。它帮你找参考、定尺度、搭灰模、做材质，再用交付时的镜头或漫游路线检查结果。

比如，同一扇门在正面渲染里看起来完全正常，走过去却会撞墙。这个 Skill 会让 Codex 先复现受阻的位置，对照门洞、地面、碰撞体和相机，再从两侧走一遍，确认问题出在哪一层。

## 在 Codex 中使用

把仓库克隆到个人 Skill 目录。以下命令适用于 PowerShell、Bash 和 Zsh，需要已安装 Git。

```sh
git clone https://github.com/LIzz3417/build-3d-scenes.git "$HOME/.agents/skills/build-3d-scenes"
```

在场景工程中打开 Codex，输入 `$build-3d-scenes` 和你的需求。如果列表尚未刷新，重启 Codex。也可以直接阅读 [SKILL.md](SKILL.md)，按需要使用下方的独立工具。

> $build-3d-scenes 按现有平面图和现场照片搭一间旧书店。先把入口到窗边阅读区的路走通，保留可编辑的 Blender 文件，再导出 GLB。把估算的尺寸标出来。

可以只说场景用途。若有必须保留的布局、交付格式、最近观看距离或目标设备，写进同一条需求里。模型制作和实际渲染会用到当前环境可用的三维工具。

## 从哪一步开始

| 遇到的问题 | 对应指南 |
| --- | --- |
| 手上只有几张照片，还缺背面和尺寸 | [补齐参考，核对素材许可](references/sourcing.md) |
| 平面图能对上两个角，第三个角却偏了 | [校准坐标、尺度和相机](references/blockout.md) |
| 立面很像，转到侧面就显得单薄 | [处理构造、材质和灯光](references/production.md) |
| 在 Blender 里正常，导出后少了物件 | [比较源件、求值网格和 GLB](references/inspection.md) |
| 入口被挡，或经过转角时掉帧 | [复现动线，比较帧耗时](references/runtime.md) |
| 走近后树形跳变，或镜面反射错位 | [按症状排查并复验](references/review.md) |

## 单独运行检查工具

在仓库根目录运行，路径换成自己的输入。前三个脚本只依赖 Python 3.9 及以上版本的标准库，向标准输出写入 JSON。

```sh
python -B scripts/inventory.py "references-folder" --hash
python -B scripts/align_plan.py "anchors.json" --image-y-down
python -B scripts/inspect_glb.py --details --strict "scene.glb"
```

- [inventory.py](scripts/inventory.py) 按类型清点素材。`--hash` 会读完整文件，用来识别内容完全相同的副本。
- [align_plan.py](scripts/align_plan.py) 用至少两个对应点求比例、旋转和平移，另留一个点检查误差。见[控制点格式](references/blockout.md)。只有源图纵轴向下、目标纵轴向上时才加 `--image-y-down`。
- [inspect_glb.py](scripts/inspect_glb.py) 检查普通未压缩 GLB 的默认场景。对照 `meshPrototypes` 和 `meshNodes` 可判断网格复用情况。`--strict` 下，退出码 1 表示无法完整读取，2 表示发现退化三角面、非单位法线或材质采样的零面积 UV。

[inspect_blend.py](scripts/inspect_blend.py) 在独立 Blender 后台进程中读取可信的源文件，报告修改器前后的网格、世界范围和缺失依赖。输出文件必须使用新路径。

```sh
blender --background --factory-startup --disable-autoexec --python-exit-code 7 --python scripts/inspect_blend.py -- --out "inspection.json" "scene.blend"
```

几何检查通过后，还要在交付端打开文件，确认实际比例、材质和遮挡。工具报告可能含文件名、对象名和相对路径，分享前请先检查。

## 许可

仓库内的指南和脚本采用 [MIT 许可证](LICENSE)。项目所用照片、模型和纹理遵循各自的许可条款。
