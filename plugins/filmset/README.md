# 片场 · Film Set

本地动画和审片工作台。Codex 的入口是 [filmset](skills/filmset/SKILL.md)。在新的本地对话中说「用片场打开一条链子的答案」即可开始。

直接运行时，在自己的项目目录里执行以下命令。把第一行改为实际的插件位置。

```powershell
$film = 'D:\应用\filmset\launch.py'
python $film doctor
python $film setup --native
python $film open --demo chain
```

已有依赖可跳过安装。首次环境设置需要网络，工作台和渲染在本机运行。《一条链子的答案》含 5 镜、AI 中文旁白和配乐《弧光》。混音台还可以上传自己的音乐。想调整关键帧颜色，用 `python $film open --demo moon`。

制作真实项目时优先使用实录或已确认的配音，也能按镜号导入生成的旁白。没有录音时会标明待配音，不会调用 Windows 讲述人。点左上角「检查更新」查看 GitHub 正式版，或使用 `python $film update`。确认安装后重启片场生效。

[使用指南](manual/使用指南.md) · [图层动画](manual/图层动画.md) · [原生工程](manual/原生工程.md) · [本机接口](manual/工作台接口.md) · [完整仓库](https://github.com/wjq1234567/computer-intro-project-03)

默认工作区为当前目录的 `.filmset`。启动位置在插件内部时，默认保存到用户目录的 `FilmSet/workspace`。可用 `--workspace` 指定工作区。原生工程会执行绘图代码，请只用可信来源。发送批注和调用模型前请确认范围、接收对话和账号用量。
