# 制作 Windows x64 免安装包

使用本目录的 build.py 生成 ZIP。只打包公开工作台代码、列出的依赖及资源。不要从使用中的工作台文件夹直接压缩，那里可能已经存有个人连接配置和动作库。

## 构建环境

使用含 Tcl/Tk 的 64 位 Python 3.10、Visual Studio C++ x64 工具集与 Windows SDK。requirements-build.txt 列出经过验证的组件版本。脚本读取实际安装的 wheel 文件清单并核验每个文件的 SHA-256。请在独立的构建环境中安装这些组件，避免两个 OpenCV 发行包写入同一个 cv2 目录。此版本用 opencv-python 提供 cv2，构建依赖按清单安装。

按上一级 README 的源码安装说明单独取得 MediaPipe 手部模型。构建时必须提供该文件，脚本会检查预期摘要。模型、构建产物与本地数据不进入 Git。发布前保留相应组件的来源和许可说明。

在公开桌面工作台项目根目录执行以下 PowerShell 命令。工具集和 SDK 目录按本机情况替换。输出目录放在项目之外。

~~~powershell
py -3.10 -m pip install --no-deps --only-binary=:all: -r packaging_windows\requirements-build.txt
$vs = 'C:\Program Files\Microsoft Visual Studio\2022\Community\VC'
py -3.10 -B -X utf8 packaging_windows\build.py --version 2026.12.14.1 --model models\hand_landmarker.task --out "$env:TEMP\Revo2-Win64" --vc "$vs\Tools\MSVC\14.44.35207" --sdk 'C:\Program Files (x86)\Windows Kits\10\Include\10.0.26100.0' --crt "$vs\Redist\MSVC\14.44.35112\x64\Microsoft.VC143.CRT"
~~~

## 验收

脚本编译带工作台图标的 Windows 程序，使用隔离的 Python 搜索路径。先启动离线自检，再压缩，从含中文和空格的空路径重新解压并重复自检。自检会创建 Tk 窗口、以合成图像运行一次手部识别、加载右手三维几何和检查桥接文件。自检不会开启真实相机、连接机器人或写入个人配置。

交付时还要在干净目录双击 EXE，检查窗口标题、图标和离线状态。选择可用摄像头，确认预览连续更新、关闭后可再次打开。无需开启模仿或启用电机。只发布经过核验的 ZIP 并记录文件散列。
