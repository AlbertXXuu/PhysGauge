<p align="center">
  <img src="docs/assets/alvenx-wordmark.svg" width="320" alt="AlvenX">
  <br>
  <sub>PHYSICS EVIDENCE</sub>
</p>

# PhysGauge

[English](README.md) · [简体中文](README.zh-CN.md) · [协议说明](docs/protocol.md) · [结论矩阵](docs/research/claims-matrix.md) · [勘误](docs/ERRATA.md) ·
[路线图](docs/ROADMAP.md) · [学习模型实验协议（R2）](docs/r2-protocol.md) ·
v1 报告：[English](docs/evidence/v1.0.0/report.md) / [简体中文](docs/evidence/v1.0.0-report.zh-CN.md) ·
R2 报告：[English](docs/evidence/r2/report.md) / [简体中文](docs/evidence/r2-report.zh-CN.md)

> 版本状态：当前软件是 `v1.1.2` 收尾维护版；校准证据仍是不可变的 `v1.0.0` 公开
> 正式版，`R2` 继续表示独立研究里程碑并保留 `inconclusive-model` 冻结结果。收尾版本
> 只处理展示与维护，不产生新的研究结论；`v1.1.2` 对齐 Studio 页眉，并只对连续指标中
> 有界的跨 NumPy 浮点漂移提供复现兼容。详见
> [维护政策](docs/MAINTENANCE.md)与
> [作品证据页](PORTFOLIO.md)。

PhysGauge 是一个本地、确定性的视频评测指标压力测试工具。它在经过解析验证的二维双圆盘
碰撞世界中注入已知错误，再检查评测指标是否发现错误，以及错误变严重时指标是否单调响应。

它在指标用于解释模型输出前，先用受控物理违例校准指标的响应。

## v1 已经证明什么

- 24 个固定种子的 oracle 轨迹全部守恒能量和动量，并且都发生可观测碰撞。
- 状态真值指标能抓住所有注入的能量、动量、碰撞事件、初始条件和随机状态错误。
- MSE、SSIM error、Pixel Fréchet 和时序梯度 MSE 对非弹性与动量扰动的三级强度均单调响应。
- 不保留帧顺序的 Pixel Fréchet 存在帧顺序盲点：只倒序状态序列而不反转速度时
  （这是帧顺序反转，不是物理时间反演），计算距离为 0 至约 `5.76e-15`，但运动学残差很大。
  具体含义与适用边界见[勘误](docs/ERRATA.md)。

这些结论由测试和带 SHA-256 校验的
[`v1.0.0` 证据包](docs/evidence/v1.0.0/manifest.json)共同约束，适用于冻结的合成碰撞协议及其
包含的指标；学习模型结果单独报告。

## 学习模型研究结果

预注册的研究里程碑 R2 实验在 oracle / persistence / linear 管线 dry-run 通过后，训练并评估了三个小型
状态动力学预测器。三个种子都被分类为 `too-weak`：碰撞后 partial-error 比例为
91.8%–99.6%，因此冻结结果是 `inconclusive-model`。部分视觉指标虽出现分歧，但模型能力门
先失败，因此预注册解释保持为 `inconclusive-model`。详见
[负结果说明](docs/research/negative-result-r2.md)、[学习模型报告（简体中文）](docs/evidence/r2-report.zh-CN.md)和
[实验协议](docs/r2-protocol.md)。这里的 `R2` 是**研究里程碑 2**。

## 快速开始

支持 Python 3.11–3.13。[v1.1.2 发行页](https://github.com/AlbertXXuu/PhysGauge/releases/tag/v1.1.2)
提供用于本地 CLI 和回环地址 Studio 的 wheel 与源码包。下方检出的标签也包含验证命令所用的冻结 v1 证据包。

```powershell
git clone --branch v1.1.2 --depth 1 https://github.com/AlbertXXuu/PhysGauge.git
cd PhysGauge

python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e .
physgauge doctor
physgauge run --output runs\my-calibration
physgauge verify --bundle docs\evidence\v1.0.0
physgauge studio
```

一次运行使用确定性 CPU 碰撞套件，输出完整 JSON、扁平 CSV、Markdown 报告、SVG 灵敏度
矩阵和 SHA-256 清单。

官网可直接打开[固定证据](https://alvenx.com/demos/physgauge/)和[浏览器实算](https://alvenx.com/demos/physgauge/run/)。
要在本机生成浏览器界面，请按[固定源码版本](docs/studio.md#website-export)导出。浏览器导出器是在 v1.1.2 标签之后加入的。

## Python API

```python
from physgauge import SuiteConfig, run_suite, write_bundle

result = run_suite(SuiteConfig(cases=24, frames=48, seed=20260824))
write_bundle(result, "runs/example")
```

如果模型或模拟器能提供相同的八维状态，可直接调用 `physgauge.evaluate_trajectory(...)`。
状态布局、指标定义、阈值和结论边界见[协议说明](docs/protocol.md)。

## 项目边界

- v1 只覆盖等质量、二维刚性圆盘碰撞。
- `pixel_frechet` 使用独立的低维灰度像素特征空间，与 Inception FID 和 FVD 区分。
- 物理定律诊断依赖状态真值；只有视频帧时只能使用视觉指标，不能获得逐定律保证。
- 随机基线为当前指标响应提供尺度参考。

Apache-2.0 许可证。PhysGauge 是 [AlvenX](https://alvenx.com) 开源项目。
