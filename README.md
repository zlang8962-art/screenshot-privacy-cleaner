# 净图匣

<img src="assets/jingtuxia.png" width="80" alt="净图匣应用图标">

净图匣（原「截图隐私清理」）是一款离线的 JPEG 和 PNG 附加信息检测与清理工具。它会在副本通过解码和像素校验后保存，支持 Windows 和 Android。

## 安装与使用

从发布页的 **Assets**（附件）下载下表对应的安装包。需要校验下载文件时，可一并下载 `SHA256SUMS.txt`。 [下载最新版本](https://github.com/zlang8962-art/screenshot-privacy-cleaner/releases/latest)

| 平台 | 下载哪个文件 |
| --- | --- |
| Windows 10/11 x64 | 文件名以 `Windows-x64-Setup.exe` 结尾的安装包 |
| Android 7.0 及以上（ARM64、x86-64） | 文件名以 `Android.apk` 结尾的安装包 |

以下双页界面操作适用于 0.2.2 及以上版本。

### Windows 操作流程

1. 双击安装包，按提示完成安装，然后从开始菜单打开 **净图匣**。安装包包含运行所需的组件。
2. 要检查图片，打开 **检测** 页，点击 **选择图片**，再点击 **开始检测**。原图和之前保存的副本都可以用这里检查。两页都支持多选图片，也可以用 **选择文件夹** 处理文件夹第一层的图片。
3. 要生成副本，打开 **清理** 页，重新选择待清理的图片。可用 **输出位置** 选择副本文件夹，默认使用原图旁的 `cleaned` 文件夹。点击 **清理并验证** 后，程序保存通过验证的副本。
4. 在结果表里点击一张图片，查看下方的清理前后详情和校验结果。已保存的文件名显示在 **副本文件** 列。
5. 需要保存这批结果时，点击 **导出报告**，选一个目录并保存为 `.json`。默认文件名为 `screenshot.report.json`。

Windows 安装包供当前用户安装，尚无 Authenticode 签名。

### Android 操作流程

1. 下载 APK，在手机的文件管理器中打开它，按系统提示完成安装，然后打开 **净图匣**。旧版用户可以原位更新。
2. 要检查图片，打开 **检测** 页，点 **选择图片** 并选一张或多张 JPEG / PNG，再点 **开始检测**。
3. 要生成副本，打开 **清理** 页，重新选择待清理的图片，再点 **清理并验证**。首次清理时，选定并确认一个可写的文件夹后会自动开始。也可以先点 **输出文件夹** 选定或更改保存位置。
4. 处理完成后，在下方滚动查看每张图片的结果和副本名，再到选定的文件夹找清理后的图片。
5. 点 **导出报告**，在系统文件选择器中为 `.json` 报告选一个保存位置。

Android APK 使用本项目的发布密钥签名，应用无需网络权限。

### 如何看结果

- 检测页默认打开 **概览**。先显示待清理和保留的文件块数，再按设备与软件、时间与位置、作者、厂商截图信息和文本等类别列出读到的内容。批量检测时，Windows 在列表中选择图片，Android 用结果下拉菜单切换图片。
- 要查看 EXIF 标签原名、完整可读文本或文件块位置，打开 **技术详情**。长字段在概览中只显示开头。
- **已检测**表示完成了只读检查。清理前可在 **检测** 页检查原图，保存副本后回到同一页选中副本再检测一次。每次的结果都来自当次选取的文件。
- Windows 的 **已清理**、**副本已验证**，或 Android 的 **已验证**，表示副本已通过校验并保存。副本使用类似 `image-9f4e42125da146d6.jpg` 的随机文件名，原图保留在原处。
- **未输出**表示该张图片因方向信息、文件结构或校验等原因被跳过，具体原因显示在详情里。
- 详情列出已识别的附加块、待移除或规范化项和保留项。可读取的 EXIF、普通 PNG 文本、JPEG 注释和已识别的 vivo 尾部字段值只在本机窗口显示。XMP、IPTC 和无法解释的私有块会列在附加块中。
- **导出报告**保存当前页面最近一次处理的结果。清理报告含前后检查结果，原图在 JSON 中用 `image-001` 等编号表示。

两端默认保留 ICC 颜色配置。勾选移除 ICC 后，图像在某些查看器里的显示颜色可能变化。关于可见水印和未知隐写，请查看下方的 [清理范围](#清理范围)。

## 从源码运行 Windows 版

源码方式需要 Python 3.14、Pillow 13.0.0 和 Python 自带的 Tk。还可双击 `Launch-Windows.cmd`。预备对应平台的依赖 wheel 后，可以全程离线安装并运行。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --no-index --find-links 'D:\offline-wheels' -r requirements.txt
.\.venv\Scripts\python.exe -m screenshot_cleaner gui
```

## 命令行与复现

在项目目录执行。路径带空格时用引号包住。`inspect` 只检查文件结构，可提示清理阻断项。`clean` 会解码并比对原图和候选副本，验证通过后才保存。每批报告同时输出到终端，`--report` 可额外另存。

```powershell
python -m screenshot_cleaner inspect 'D:\截图\原图.jpg'
python -m screenshot_cleaner clean 'D:\截图\原图.jpg' --report 'D:\截图\单张.report.json'
python -m screenshot_cleaner clean 'D:\截图' --out 'D:\待分享截图' --report 'D:\截图\批量.report.json'
python -m unittest discover -s tests -v
```

终端退出码 `0` 表示所选文件均完成，`1` 表示批处理中至少一张失败，`2` 表示参数、选取或报告另存失败。报告另存失败时，已验证并保存的副本仍可使用。JSON 报告按处理顺序以 `image-001` 等编号标记输入，并记录副本名、尺寸、块类型、偏移、字节数、部分 EXIF 字段名和校验结果。原图名仅在应用窗口中显示。报告省略原始元数据值、绝对路径和指纹哈希。

## 清理范围

| 内容 | 处理规则 |
| --- | --- |
| JPEG | 移除 EXIF、普通和扩展 XMP、Photoshop/IPTC、注释、未知应用段和 EOI 后尾部。规范化 JFIF，移除其中的缩略图和密度，保留需要的 Adobe 颜色变换。 |
| PNG | 移除 EXIF、文本与 XMP、常见附加元数据、未知辅助块及 IEND 后尾部。保留调色板、透明度、颜色和部分显示块。 |
| 颜色配置 | 默认保留 ICC 并列在报告里。可主动移除，可能改变颜色管理后的显示效果。 |
| vivo 截图尾部 | 识别带 vivo 截图字段的 JPEG 尾部 JSON，例如场景、模式、类别和类型。报告仅记录字段名。其他尾部仍会移除，其中的 vivo、OriginOS 或 Funtouch OS 明文只作为线索。 |
| 可见水印 | 属于像素内容，像素无损清理会保留它。 |
| 未知隐写和指纹 | 可能藏在像素、JPEG 编码数据、ICC 或保留块中。工具只核对声明的容器清理范围，无法确认这些信号是否存在或已清除。 |

当前版本针对静态截图。APNG、JPEG MPF 和带可能改变显示方向的 EXIF 或 XMP 的图片会提示原因并停止写入。遇到无法解析、无法完整重组或超过检查上限的 XMP 时也会停止写入。对实测 vivo 截图使用的 EXIF 方向值 0，报告会注明标准没有为它定义旋转或翻转，清理仍会进行解码和像素校验。结构或解码检查失败会停在该文件，批次可继续。单文件上限为 64 MiB、3200 万像素及 16384 个容器段或块。像素完全一致指在同一解码器下比对的原始像素和透明度。PNG 的 IDAT、调色板和透明度数据也核对字节一致，以覆盖桌面解码器可能没有按原位深暴露的样本。 [CIPA EXIF 方向规范](https://www.cipa.jp/std/documents/e/DC-X008-Translation-2019-E.pdf) · [Adobe XMP TIFF 命名空间](https://developer.adobe.com/xmp/docs/xmp-namespaces/tiff/)

## 开发结构

- `screenshot_cleaner/containers.py` 只依赖 Python 标准库，处理文件头、容器边界、PNG CRC 和压缩串流，以及清理候选数据的构造。
- `screenshot_cleaner/xmp.py` 检查 XMP 的方向属性与扩展分段，避免移除元数据后画面改变方向。
- `screenshot_cleaner/verify.py` 用 Pillow 读取 EXIF 字段是否存在，并完整解码比对两份图像。
- `screenshot_cleaner/service.py` 负责批次、报告和副本写入。候选先写到输出目录的临时文件，再以不覆盖现有文件的方式发布。
- `tests/test_cleaner.py` 用程序即时生成测试图片和异常文件，测试可重复运行。真实截图和私有报告保存在仓库外。

Android 使用系统文件选择器、Chaquopy 和 Android 图像解码器。先在应用缓存中验证原图与候选，再创建新的系统文档。Android 对包含多个 EXIF 块的图片采取保守处理，部分设备的可处理图像大小受设备内存限制。 [Android 文件访问框架](https://developer.android.com/training/data-storage/shared/documents-files) · [Chaquopy Android 集成文档](https://chaquo.com/chaquopy/doc/current/android.html)

## 构建安装包

- Windows 在 x64 Windows 上安装 Python 3.14 和 NSIS 3.13 编译器。运行 `python -m pip install -r windows/requirements-build.txt` 后，用 `./windows/build.ps1 -Nsis 'C:\path\to\makensis.exe'` 生成安装包。
- Android 使用 JDK 17 或 21、Android SDK 36、Python 3.14 和 Gradle 8.14.3。进入 `android` 后执行 `./gradlew assembleRelease`（Windows 用 `.\gradlew.bat assembleRelease`）。结果位于 `app/build/outputs/apk/release`。自行分发时，请用 Android SDK 的 `zipalign` 和 `apksigner` 生成签名 APK，并保存好自己的签名密钥。GitHub 发布版的私钥留在发布者本地。

## 规范和参考实现

- JPEG 标记与扫描处理依据 T.81，PNG 块与数据流依据 W3C PNG 规范。 [ITU-T T.81](https://www.w3.org/Graphics/JPEG/itu-t81.pdf) · [PNG 第三版](https://www.w3.org/TR/png-3/)
- XMP 包头与 Photoshop/IPTC 资源依据 Adobe 资料。 [XMP 规范](https://developer.adobe.com/xmp/docs/xmp-specifications/) · [Photoshop 文件格式](https://www.adobe.com/devnet-apps/photoshop/fileformatashtml/)
- 2026-11-28 已核对的现成选项包括 Windows 图形界面 ExifCleaner、Rust 命令行 metascrub 和 Python 离线工具 exifKiller。ExifCleaner 可用于常规清理，metascrub 的 JPEG 尾部和 PNG 未知辅助块策略与本项目接近，exifKiller 提供批量前后验证。本项目依照各格式规范独立实现截图专用流程。 [ExifCleaner](https://github.com/szTheory/exifcleaner) · [metascrub](https://github.com/notzenco/metascrub) · [exifKiller](https://github.com/maliboz/exifKiller)

本项目使用 MIT 许可证。
