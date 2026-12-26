# MuseFlow Studio

本机运行的双服务视频工作台。一个启动器管理两个应用，浏览器中分别提供服务管理和节点工作流。可只使用 Muse 或只使用 Google Flow。

## 启动

Windows 建议使用 Python 3.11–3.13、Chrome、FFmpeg（含 ffprobe），将 python 和视频工具加入 PATH。解压后双击 start.bat。macOS 或 Linux 可用 sh start.sh，目前只在 Windows 验证。首次启动会联网安装 Python 包。源码版缺少前端构建产物时还需要 Node.js 及 npm，发行 ZIP 已带预构建界面。

启动器优先使用 127.0.0.1 的 18610 和 18625 端口。占用时分别尝试加 10000、20000 或 30000，实际地址见启动终端。启动器正常运行期间，单个子进程退出后会在原端口尝试恢复，另一服务继续运行。启动器自身退出或系统重启后需重新启动。恢复进程不会自动重提交中断的视频任务。请勿在同一目录启动多个实例。在该终端按 Ctrl+C 停止。python launch.py --check 会启动、自检和停止，--no-browser 可仅启动服务。

首次启动自动生成 .runtime/api.key，通过一次性登录凭证打开管理页。手动打开管理页时，可以从本机文件复制密钥。工作流自动连接同一网关。不要向他人分享密钥、浏览器资料、运行目录或本机服务地址。服务只支持可信的单用户本机环境。

## 使用

1. 在服务管理选择 Muse 账号，按页面提示连接自己的账号。只用 Flow 可跳过。
2. 在 Google Flow 标签打开专用浏览器，手动登录并进入一个空闲的独立项目。打开视频编辑器，选择 Omni Flash 1.2，然后在服务管理页点“绑定当前项目”。每次重启需重新绑定。浏览器配置保存在本机。
3. 在工作台上传自备的人物参考图。通过设置选择已经在本机安装、登录并支持视觉输入的 CLI。写词和逐帧验收依赖该工具。测试纯文本生成也可以直接使用管理页的视频测试。
4. 在自动抽卡或工作流的视频生成节点选择模型。旧工作流默认用 Muse。Flow 支持 9:16、16:9 以及 360p、720p，超过 10 秒需检查订阅权限，最长 15 秒。建议先用一条 5 秒短片。批量任务或 QA 重试可能多次消耗额度。
5. Flow 处于实验阶段。默认由浏览器尝试填入提示词、上传素材。请在同一窗口检查视频是否作为编辑源、人物图是否作为参考、片段时长及消耗，再手动点生成并下载本次 MP4。页面无法识别时请保留草稿并按错误提示操作。等待上限 10 分钟，停止本地等待不撤销平台任务。期间不要在该项目下载其他 MP4，同项目、同时长的手动下载无法可靠区分。
6. 可在绑定项目时选择实验性自动提交。仅在界面显示可识别的模型、时长、画幅、分辨率、单条输出和素材时尝试一次提交。检测到带完整相同提示词的唯一新增 MP4 链接才尝试自动取片。其他情况需要人工核对。没有验证真实账号出片、动作保持精度或不同地区界面。此版本未接入 Veo、Nano Banana 或 Gemini 付费开发者 API。

## 每日 Top 10 自动复刻与审片

打开工作台「抖音选片 → 每日审片 · Top 10」或在工作台地址后加 `/#daily`。左侧选条目，中间播放回传的视频，右侧对照原片链接、分镜、方法和 agy 验收意见。支持查看往期。未通过的样片也能查看。自动验收仅供参考，不自动对外发布。

安装并登录 agy、完成 Muse 账号配置并确认项目默认人模已就绪。运行 `.venv\Scripts\python.exe daily_report.py` 会触发当天流程，必要时启动本地双服务。只读取 `workspace/viral-daily/viral-daily-latest.md`，按北京时间核对文件头 date。旧报、缺报或十条内容不完整均不触发。X 当日明确无新增时沿用已学方法。

每天会消耗最多十条 Muse 生成额度。每条用固定人模、日报动作和 agy 重编的逐秒分镜生成一支 5 秒 9:16 样片，不下载原视频或沿用原曲。生成节点串行，验收可以与下一条生成并行。暂停后续提交会持续生效，已受理的任务不撤销。工作台重启后不重复提交已登记的条目，中断项需按任务 ID 核查。请勿删除当天的 queue.json 或在生成期间关闭服务。

本机通过当前用户启动文件夹中的 `MuseFlow-Studio-ViralDaily.lnk` 在登录时运行 `.venv\Scripts\pythonw.exe -X utf8 daily_report.py --watch`，工作目录为项目根目录。复制项目时需另设启动项。北京时间 10:40 首查，失败后在 11:10、11:40、12:10、12:40、13:10、13:40、14:00 补查。需用户已登录、电脑运行且可联网，错过首查时登录或唤醒会补查当天。成功后当天不重复分析。若 agy 失败则复用已校验的当天来源重试。查看 `output/viral-status.json` 了解最近一次状态，`output/viral-watch.json` 记录进程号、心跳和下次检查时间。要停用时移除该启动快捷方式并结束对应的定时进程。

每日输出在 `output/YYYY-MM-DD-viral/`。其中 `viral-daily-latest.md` 为当天合并报，网关只能读取预览时保留 `preview.txt` 并恢复 Markdown 标题和文件头。分析见 `analysis.md` 与 `analysis.json`，首选标记不缩减十条队列。X 方法按原帖 ID 去重，60 分及以上由 agy 复审，结论和经验存入 `output/viral-methods.json`，后续方案参考最近十二条采纳规则。每条五秒分镜见 `production.json`，运行状态见 `queue.json`。视频和验收拼图在 `apps/workflow/data/workflow_runs/运行编号/`。

## 接口

使用启动器给出的服务管理地址，以下接口需要 Authorization Bearer 鉴权。模型列表为 GET /v1/models。POST /v1/videos 接收 JSON，可使用以下示例作为请求体，提交会消耗所选平台额度。

```json
{"model":"gemini-omni-1.2-flash","prompt":"阳光下的海面，镜头缓慢推近","duration":5,"aspect_ratio":"9:16","resolution":"720p"}
```

Muse 模型使用 muse-video-2.0。Flow 的 images 可传最多三张 JPEG、PNG 或 WebP 的 Base64 Data URL。视频编辑传 video_mode 为 edit 及 videos 数组中的一段 MP4 Data URL。通过 GET /v1/videos/{id} 获取状态，完成后用 GET /v1/videos/{id}/content 获取视频。重启时中断的任务只标为失败，请先检查平台项目，避免重复计费。

## 开发及数据隔离

应用目录为 apps/api 和 apps/workflow。前端在 apps/workflow/frontend 中执行 npm ci 和 npm run build。使用项目虚拟环境运行 python -m unittest discover -s tests -v 及 python tests/check_ui.py。离线替身覆盖模型路由与浏览器下载，页面检查会在本机短暂启动两个应用，工作流中的图库和 CLI 检测可能访问外部服务。

运行数据、浏览器资料、个人图片和生成视频不随包分发。在线生成会将素材和提示词提交到所选平台。仅使用有权处理的素材。管理页保留原 Muse 网关的单独授权声明，见 apps/api/LICENSE。整仓发布许可尚未指定。本机打包使用 python package_release.py，请在发布前复查第三方依赖、许可和文件清单。

