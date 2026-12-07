# Revo2 灵巧手工作台

面向 BrainCo Revo2 右手的 Windows 桌面工作台：通过 SSH 连接机器人，编辑和播放六轴动作，使用三维模型预览目标姿态，也支持摄像头视觉示教。

![Revo2 手部模型多姿态预览](official_review_grid.png)

## 主要功能

- 六轴姿态调节、手势库与多关键帧动作编辑。
- **模拟后应用**：拖动滑块先调整软件中的目标姿态，点击“应用新姿态”后才向已启用的实机发送目标。
- **实时控制**：拖动滑块时模型同步变化，并向已连接且已启用实机输出的手发送当前六轴目标。切换到此模式本身不会发送目标；进入实时模式时会对齐最近的设备读数或已发送目标，拖动时其他轴保持已发送目标。切回模拟时会取消尚未完成的轨迹。
- 视觉示教、校准与动作录制；视觉识别结果是估计值，不是设备传感器读数。
- 设备只读检查、最近读取位置、连接错误提示及停止／保持。

三维模型按目标百分比展示，未经实机角度标定，**不代表实际位置或实时反馈**。实际设备位置以只读检查结果为准，读取值也只是读取时刻的快照。

## 安装与启动

需要 Windows、Python 3.10（含 Tkinter）及可用的 OpenSSH 客户端。安装依赖并启动：

1. 运行 `install_dependencies.bat` 安装 Python 依赖。
2. 要显示厂家几何模型，在同一 Python 环境运行 `py -3.10 -m pip install "mujoco>=3.3.7,<4"`。未安装或图形环境不可用时，程序会提示并使用备用示意模型。
3. 双击 `start_hand_studio.bat`。默认进入离线预览，不自动连接、开摄像头或启用实机输出。

## 连接和控制

1. 将电脑连接到机器人网络，将示例地址 `192.0.2.1` 改成实际机器人地址，点击连接并读取。程序使用 Windows OpenSSH 的现有认证和主机密钥配置，不保存 SSH 密码。
2. 确认只读检查成功和六轴位置；开启“启用实机输出”后才能发送动作。
3. 在右侧选择“模拟后应用”或“实时控制”。滑块依次对应拇指横向、拇指弯曲、食指、中指、无名指和小指。

实机操作时请确保手周围无障碍，并关闭其他同时控制同一只手的程序。“停止／保持”或 Esc 停止后续发送并保留最后目标，**不是断电或硬件急停**；手可能继续运动到已发送的目标。

连接失败时查看界面提示及 `data/connection_errors.log`。该日志记录错误类别和时间，不记录原始 SSH 输出或凭据。连接程序依赖机器人端现有的右手 CAN FD 和 ROS 2 环境，并在用户目录部署适配器；仅适用于相应设备和配置。

## 数据和测试

用户手势、视觉校准、连接设置和日志保存在本地 `data/`；这些数据可能包含个人配置，应避免提交到公开仓库。视觉示教还需要 [MediaPipe 手部识别模型](https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task)：下载后放在 `models/hand_landmarker.task`。模型文件不随公开仓库分发。

离线回归测试：

```powershell
py -3.10 -X utf8 tests\offline_runner.py
py -3.10 -X utf8 -m unittest test_hand_view test_official_lifecycle -v
```

离线测试使用模拟连接，不能替代实际手部运动和视觉跟随验收。变更记录见 [CHANGELOG.md](CHANGELOG.md)。

## 模型来源

右手三维几何来自 [BrainCoTech/revo2_description](https://github.com/BrainCoTech/revo2_description)，使用提交 `92cc697c7fa691db59404ce52344f3969a5ef7a6`，其 Apache 2.0 许可证保留在 [assets/revo2/LICENSE](assets/revo2/LICENSE)。显示材质和目标姿态映射由本项目调整。该许可说明仅适用于对应厂家模型文件，不代表本项目其他文件均采用相同许可证。