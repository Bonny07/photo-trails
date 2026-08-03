# 足迹星图 · Photo Trails

把相册里本来就有的 GPS 元数据，变成一个自包含的 HTML 页面：你去过的每个地方、
每一次旅行，以及从第一张带定位的照片放到最后一张的电影式回放。

**不上传任何东西，生成的页面完全不联网** —— 页内写死了
`default-src 'none'` 的 Content-Security-Policy，即使有代码想联网，浏览器也会直接拒绝。

![Photo Trails](docs/screenshot.png)

*（截图用的是内置合成数据：一个虚构的旅行者，先住里斯本，后搬到柏林。）*

## 快速开始

```bash
git clone https://github.com/Bonny07/photo-trails.git
cd photo-trails
./fetch-assets.sh                   # 底图、地名、字体（约 20 MB，只需一次）

python3 build_trajectory.py --demo  # 先用合成数据试试
open out/demo_trajectory.html
```

然后指向你自己的照片，有哪种用哪种：

```bash
python3 build_trajectory.py                          # macOS 照片图库
python3 build_trajectory.py --dir ~/Pictures         # 任意照片文件夹
python3 build_trajectory.py --takeout ~/Downloads/Takeout   # Google Photos 导出
```

**Python 3.8+，零第三方依赖，全平台可用。** `--dir` 和 `--takeout` 在哪都能跑，
只有读 macOS 照片图库需要 macOS。如果 macOS 拒绝访问相册，
到「系统设置 → 隐私与安全性 → 完全磁盘访问权限」里给终端授权。

### 直接读照片文件

`--dir` 递归扫描目录，用项目自带的小型 EXIF 解析器直接读 GPS ——
不需要 Pillow，不需要 exiftool。支持 **JPEG、HEIC/HEIF、TIFF/DNG、PNG、WebP**。

拍摄时间和坐标一样重要，因为所有分析都按**当地日期**归桶。
时区按可信度依次推导：

1. 相机写了 `OffsetTimeOriginal` 就用它；
2. 否则用本地时间戳与 GPS 时钟（永远是 UTC）的差值，取整到 15 分钟；
3. 都没有就按经度估算。

`--takeout` 不用管这些：Google 的 `.json` sidecar 里坐标和 UTC 时间戳都是现成的。

## 页面上有什么

- **照片星尘** —— 每约 110 米一个琥珀色点，亮度代表照片数量。
- **常驻地** —— 自动聚类；能识别搬家，之后所有距离和「最远足迹」都按
  *当时那个家* 计算，不会拿现在的家去算三年前的旅行。
- **旅行** —— 连续多天离所有常驻地超过 `--away-km`，带往返大圆航弧。
- **时期配色** —— 每个常驻地一种颜色，在地图、旅行列表、时间线上贯通，
  一眼能看出哪些旅行属于人生的哪一章。
- **时间线** —— 一年一行的日历，点任意一天跳过去。

### 放映模式

点「放映」不是匀速拖进度条，是一段有剪辑的回放：

| 行为 | 说明 |
|---|---|
| 按重要性变速 | 旅行日慢放，首访新城市停留更久，搬家是一个长停顿；在家的日子越连续过得越快，没照片的空窗几乎跳过。×1 全程约 165 秒。 |
| 镜头脚本制 | 每个常驻地、每次旅行各有一个固定机位，只在机位之间缓动一次，绝不逐帧追着数据跑。 |
| 事件提示 | 第一次到某座城市时扩散一圈光环，一城一生只触发一次。 |

空格播放/暂停，`Esc` 退出，点时间线可 seek，×1 / ×2 / ×4 / ×½ 变速，
关掉「跟随」就能一边播一边自己拖地图。

## 噪声处理

照片 GPS 很脏，所以分析会主动质疑数据，而不是给什么画什么：

- 隐含时速 **超过 1100 km/h** 且立刻折返的点，判为脏 EXIF 丢弃。
- 一天内照片离当前质心超过 `--seg-km` 就切成新的**停留段**，
  避免「上午在 A 城、傍晚在 B 城」被平均成海里的一个点。
- 一个段要算真实停留，得有 **2 张以上照片或超过 30 分钟**。
- 只有一天、照片寥寥、距离却离谱的旅行会被标为**疑似噪声**：
  虚线暗显，放映时直接跳过。
- 其他你不认同的，点旅行行上的 **×** 忽略（记在 localStorage），
  或者用 `--exclude 2024-11-02` 在构建层面永久去掉。

## 参数

| 参数 | 默认 | 含义 |
|---|---|---|
| `--demo` | 关 | 用内置合成数据，不碰真实照片 |
| `--dir` | — | 读某个照片文件夹的 EXIF（全平台） |
| `--takeout` | — | 读 Google Photos Takeout 导出（全平台） |
| `--lang` | `zh` | 界面语言 `zh` / `en`（也决定地名用中文还是英文） |
| `--db` | Photos 默认路径 | `Photos.sqlite` 位置（默认数据源，macOS） |
| `--out` | `out/…` | 输出路径 |
| `--resident-days` | `45` | 待满多少天算常驻地 |
| `--away-km` | `60` | 离家多远算在旅行 |
| `--seg-km` | `8` | 一天内跳变多远算新的停留段 |
| `--exclude` | — | 逗号分隔的旅行开始日，按噪声排除 |

## 隐私

这是整个项目的立身之本，所以说得具体些：

- **你指向的东西一律不会被修改**。照片图库先复制再读 —— 在 APFS 上走写时复制克隆，
  瞬间完成、不占额外磁盘 —— 读完即删，也避免了 Photos.app 正在运行时读到写了一半的数据。
  `--dir` 只以只读方式打开文件，且只读文件头。
- 只读元数据：经度、纬度、时间戳、时区。不碰像素、文件名、人脸、相簿。
- 输出页面**完全离线**：字体和底图以 data URI 内嵌，CSP 拦掉
  `fetch`、XHR、WebSocket 和远程图片，测试里有实证。
- **`out/` 已在 .gitignore 里，请保持这样**。生成的页面含有你相册里的全部坐标，
  分享它等同于分享你的位置历史 —— 因为它就是。

## 局限

- **是离散采样，不是连续轨迹**。没拍照的日子就是空白，
  地图的疏密既反映你的行程，也反映你的拍照习惯。
- 只有带定位的照片会出现。截图、下载图、被聊天软件转存过的图，EXIF 通常已被剥掉，
  它们会算进总数但无法定位。某个真实的 5.4 万张图库里，69% 可定位，
  且几乎全是相机直出的 HEIC。
- **不读视频**，只读静态图片。
- 读照片图库仅限 macOS，`--dir` 和 `--takeout` 不限。
  不同 macOS 版本的 schema 差异用列探测做了兼容降级，但很老的库仍可能失败 ——
  遇到构建拒绝请带上你的 macOS 版本开 issue。

## 开发

```bash
make demo      # 构建合成数据页面
make en        # 构建英文 demo
make test      # 单元测试：EXIF 解析器 + 分析逻辑（不需要下载资产）
make check     # 上面这些，加占位符、CSP、无外链、注入安全
make clean     # 清掉生成的页面
```

`build_trajectory.py` 负责抽取和分析，`template.html` 是全部前端，
构建时注入一个 JSON。没有打包器，没有要装的依赖。

EXIF 测试用 struct 逐字节合成样本文件，不提交二进制，
所以期望坐标在测试源码里直接可读。分析测试构造「答案由构造方式决定」的合成行程 ——
中途搬家、一天跨两城、一个 GPS 尖刺 —— 并且钉住了
[ROADMAP.md](ROADMAP.md) 里记录的两个已知缺陷：报告出来但不让构建失败。
CI 在 Linux 上跑 Python 3.8 和 3.12。

## 署名与许可

本项目 MIT 许可。站在这些工作之上：

- [Natural Earth](https://www.naturalearthdata.com/) —— 1:50m 国界，公有领域
- [GeoNames](https://www.geonames.org/) —— 地名，CC BY 4.0
- [Fraunces](https://github.com/googlefonts/fraunces) 与
  [Space Mono](https://github.com/googlefonts/spacemono) —— SIL OFL 1.1

详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。生成的页面页脚带有署名，
分享时请保留。
