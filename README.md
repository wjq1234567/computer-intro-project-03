# 片场 · Film Set

**在 Codex 里做一部能逐镜返工的动画。** 用中文剧本或分镜起步，在本机浏览器里看画面、标出具体的一帧，再对比候选。带独立音轨的原生工程还能逐句录音、调整停顿、混音并导出 MP4。

[安装包与版本说明](https://github.com/wjq1234567/computer-intro-project-03/releases) · [使用指南](plugins/filmset/manual/使用指南.md) · [原生工程与配音](plugins/filmset/manual/原生工程.md) · [开发与验证](docs/开发.md)

**先看一段成片**　[《一条链子的答案》 · 26 秒，1440p，含中文旁白和配乐](https://github.com/wjq1234567/computer-intro-project-03/releases/download/v1.1.0/filmset-chain-demo.mp4)

![片场原生分镜审片，左侧按镜浏览，中间逐帧定位，右侧可添加批注和示意图](docs/images/review.png)

## 安装到 Codex

需要支持 `codex plugin` 的本地 Codex 和 Python 3.10 或更新版本。推荐 Windows、Chrome 或 Edge。

**用 GitHub 安装**。在终端执行以下命令，安装后开始一个新的本地对话。

```powershell
codex plugin marketplace add https://github.com/wjq1234567/computer-intro-project-03.git --ref main
codex plugin add filmset@filmset-tools
```

**用下载包安装**。从 [Releases](https://github.com/wjq1234567/computer-intro-project-03/releases) 下载 `filmset-tools-1.1.0.zip`，把整个文件夹解压到打算保留的位置。Windows 双击 **安装片场.cmd**。也可以在解压后的根目录执行以下命令。以上两种来源任选其一。

```powershell
codex plugin marketplace add .
codex plugin add filmset@filmset-tools
```

安装完成后可以用 `codex plugin list --marketplace filmset-tools` 核对。若当前会话仍看不到片场，重新打开本地 Codex 并新建对话。另一个压缩包 `filmset-1.1.0.zip` 只含插件本体，适合已有插件源或独立运行。

## 第一次打开

在准备做视频的文件夹里新开一个本地对话，输入这句话。

> 用片场检查运行环境，打开《一条链子的答案》。让我先看第 2 镜改前改后的区别，再用自己的音乐试听。

也可以试试编辑关键帧。

> 用片场打开《月影追光》，我想试着改第一镜的颜色，再生成带旁白的预览。

- **安装与运行分开**。安装插件只注册工具。首次渲染还需要 Pillow、NumPy、中文字体，以及支持 libx264 和 AAC 的 FFmpeg。原生工程需要 FFprobe，逐帧校验需要 PyAV。使用预设曲库导入器需要 SciPy。
- **从源码或完整下载包运行**。在本仓库根目录执行下面的命令。已有依赖时可跳过 `setup`。只需要普通动画时可省去 `--native`。安装 Python 依赖会访问软件包索引，写入用户目录的 `.filmset-runtime` 专用环境。FFmpeg、FFprobe 和字体单独配置，见[环境检查](plugins/filmset/manual/使用指南.md#环境检查)。
- **Windows 快捷入口**。依赖就绪后，双击 **启动片场.cmd** 可直接打开链条示例。也可以把自己的稿件拖到它上面。

```powershell
python plugins/filmset/launch.py doctor
python plugins/filmset/launch.py setup --native
python plugins/filmset/launch.py doctor --native
python plugins/filmset/launch.py open --demo chain
```

## 选择工作方式

| 手头的资料 | 能做什么 |
| --- | --- |
| 中文 TXT、Markdown 剧本 | 自动拆镜，调整角色、构图、台词，生成独立分镜稿 |
| JSONL 分镜 | 画关键帧，编辑图层、动效和全片风格，预览、复核、导出 |
| 配有分镜与音频的 `.film.json` | 对齐录音、试听接缝、补回预留片段、导出带字幕的作品 |
| `.review.json` 和匹配的 MP4 | 逐帧确认构图、角色与配色，导出确认单 |
| 可信的 `.native.json` 或原生制作工程 | 跨镜批注、试绘、对比与追评，按句重录、声画对齐、混音和版本管理 |

一个 MP4 无法还原逐镜绘制代码、人声和配乐分轨。体验完整流程用 `open --demo chain`。首开会在本机绘制 5 镜，生成时间取决于电脑性能。进「返工对比」试绘两端的高度差，再到「混音台」选《弧光》、准备混音并导出。也可以用 `open --demo native` 打开 15 秒的《看见声音》，试听波形和振幅变化。

《一条链子的答案》选题致意 [漫士《双曲余弦：三角函数本来就是指数函数》](https://www.bilibili.com/video/BV1iHHs6DEeG/)，原作版权归原权利人。示例重新编写旁白并按[悬链线方程](https://mathworld.wolfram.com/Catenary.html)逐帧绘图，没有摘用原作画面、文稿或声音。演示旁白、链响与器乐曲《弧光》由 AI 生成并剪辑。

### 批注与返工

在播放器暂停，写下要改的地方。可以选相邻镜头、粘贴示意图，把一组意见交给指定的 Codex 聊天。拿回候选后先检查代码和画面，再决定是否采纳。对比时还可继续批注。

![第二镜返工对比，右侧的候选方案在两端标出链条和抛物线的高度差](docs/images/comparison.png)

### 录音与节奏

优先使用你的原声或已经确认的配音。需要合成旁白时，可由 Codex 使用可用的语音生成功能，核对读音后[按镜号导入](plugins/filmset/manual/使用指南.md#逐镜配音)。渲染器不会自动调用 Windows 讲述人、联网制声或复用旧系统朗读缓存。配音不全时会提示缺失镜号。

点句子旁的麦克风录制，也可以导入现成的录音。裁掉两端空白后带上前后句试听，按需修复喷麦、平衡音量或调整句间与镜间停顿。声画对齐在本机完成。

![按字幕试听，导入或重录配音，查看句间和镜间停顿](docs/images/dub.png)

### 三轨混音

有独立旁白的原生工程可以直接点 **上传自己的背景音频** 或拖入一首歌，无需预装曲库。仅保存在当前本机工程。播放中切歌，金线显示人声避让后的配乐音量。可分别调节音乐、人声和音效，另存不同混音或选择无配乐。

![三轨混音台，右上方可上传自己的背景音频，音乐轨上有避让曲线](docs/images/mixer.png)

## 项目与隐私

- 服务只监听 `127.0.0.1`。工作区默认在当前项目的 `.filmset/`，保留稿件和整个工作区即可备份。旧工程可传 `--workspace "以前的工作区"`，不必把素材移到插件目录。请把工作区排除在自己的版本控制和云端同步范围之外。
- 本地渲染、录音、修复、对齐、混音不需要模型。选择 Codex 拆镜、生成、画面检查或发送批注时，相应文字、代码或勾选的图片会交给 Codex，可能产生账号用量。聊天交接依赖支持 `codex queue` 的本机客户端，也可以手动交接。
- 原生工程会运行本机 Python 代码。仅打开来源可信的工程，并在试绘前阅读方案。标准 JSONL 动画只渲染数据。发行包不包含第三方音乐、个人录音、工程缓存、账号配置或 FFmpeg 二进制文件。

## 更新和移除

从 v1.1.0 起，点片场左上角的 **检查更新** 查看 GitHub 最新正式版和说明。点击更新后片场会核对安装包，另存新版。保存草稿、关闭片场服务后再从原入口启动。只刷新网页不会切换程序。也可以在完整包根目录执行 `python plugins/filmset/launch.py update`，加 `--install` 才安装。详见[版本管理](plugins/filmset/manual/使用指南.md#检查与安装更新)。

**从 v1.0.0 升级**。用 GitHub 安装时，关闭工作台，执行以下命令后新建本地对话。

```powershell
codex plugin marketplace upgrade filmset-tools
codex plugin add filmset@filmset-tools
```

以前从本地目录安装时，先备份工作区，单独解压新版。可直接从新版目录启动。若要替换旧的本地插件登记，先执行下列移除命令，再从新版目录安装。移除命令只用于注销插件和插件源。

```powershell
codex plugin remove filmset@filmset-tools
codex plugin marketplace remove filmset-tools
```

发布采用 [OpenAI 插件打包和仓库分发规范](https://developers.openai.com/plugins/build/plugins)。本仓库是可安装的插件源，访问权限取决于仓库设置。
