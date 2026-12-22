# LatentSync 1.6 改口型

默认走本机 Linux / NVIDIA CUDA。这个后端不下载模型、不选云服务、不创建实例，也不把媒体提交到 GitHub。只有明确选 Modal 并打开上传开关，才会把需要处理的片段交给现有的云端入口。不要对未经本人同意的脸或声音使用此项目。

## Linux / NVIDIA：安装官方后端

代码：[ByteDance / LatentSync](https://github.com/bytedance/LatentSync)，Apache-2.0。
权重：[ByteDance / LatentSync-1.6](https://huggingface.co/ByteDance/LatentSync-1.6)，模型卡单独标识 OpenRAIL++。**代码许可不是权重许可**；对外或商用前请确认适用的权重完整条款和素材使用权。仓库不分发权重和上游演示素材。原版 CUDA 路径还会调用 InsightFace 自带的人脸模型；[上游说明](https://github.com/deepinsight/insightface/blob/master/python-package/docs/model_zoo.md)限非商用研究。商用不要直接沿用这条默认人脸模型路径，应改用另有合适许可的检测器，并独立确认整个模型链的许可。

在已有 NVIDIA 驱动和可用 CUDA 的机器上运行（官方推理最低 18 GB VRAM，建议额外留余量 与足够的模型下载空间）：

```bash
git clone https://github.com/bytedance/LatentSync.git
cd LatentSync
git checkout a229c3948406bc2cf6eaf4873e662e70c6a04746
conda create -n latentsync python=3.10.13
conda activate latentsync
conda install -c conda-forge ffmpeg
python -m pip install -r requirements.txt
# Debian/Ubuntu 按需安装 OpenCV 所用的 libgl1。
huggingface-cli download ByteDance/LatentSync-1.6 whisper/tiny.pt latentsync_unet.pt \
  --revision c42c7e6c8e9c213626389fa7d9a3c444b8536353 --local-dir checkpoints
python -c 'import torch; assert torch.cuda.is_available()'
export LATENTSYNC_ROOT="$PWD"
export LATENTSYNC_PYTHON="$(command -v python)"
```

LatentSync 首次使用还可能拉取上游 VAE／人脸检测依赖，生产主机预热后再设置离线。M 系列 Mac 可本地跑音色克隆；官方 LatentSync 这里不承诺 CPU / MPS 支持。

## 接口

```json
[{
  "id": "clip01",
  "video": "/absolute/face.mp4",
  "audio": "/absolute/replacement.wav",
  "out": "/absolute/synced.mp4"
}]
```

从本项目执行 `python backends/latentsync.py /absolute/jobs.json`。视频使用正面、可辨识的脸，推荐 25 fps；音频 16 kHz 单声道 WAV。两者应匹配时长。进度和出错原因从子进程返回；批次输出准备齐全后才写目标文件，已有目标不会被覆盖。输出编码、音轨、时长和完整解码由上层再验。可通过 `LATENTSYNC_CONFIG`、`LATENTSYNC_CKPT` 指定绝对路径；默认使用官方 512 配置和 1.6 checkpoint；`LATENTSYNC_STEPS` 默认 20，`LATENTSYNC_SEED` 默认 1247，`LATENTSYNC_DEEPCACHE=0` 可关闭 DeepCache。`LATENTSYNC_TIMEOUT` 为单条 CUDA 推理超时秒数，默认 1500。

## 可选：复用已配置的 Modal 入口

这个模式**不**创建或部署 Modal 应用，也不默认启用；必需已有接受 `modal run app.py --jobs /path/to/jobs.json` 的入口。入口自己负责 GPU、模型、额度、超时与停机；本项目既不带账号、不找备用平台，也不修改原脚本或凭据。

```bash
export LATENTSYNC_MODE=modal
export LATENTSYNC_ALLOW_UPLOAD=1   # 确认可上传当前素材且接受该现有服务的 GPU 计费
export LATENTSYNC_MODAL_APP=/absolute/existing/modal_app.py
# 可选，单个 CLI 路径：例如包装已授权凭据注入的可执行脚本
export LATENTSYNC_MODAL_EXECUTABLE=/absolute/bin/modal
python backends/latentsync.py /absolute/jobs.json
```

已有的 `modal_app.py` 如果需要 `DH_LATENTSYNC_LOCAL`、`DH_LANDMARKER_LOCAL`、`DH_LS_CONFIG` 与 `DH_MODAL_CKPT`，在本机环境设置；不要写进项目清单。默认客户端等待上限 600 秒，允许 20–900 秒；这不替代云端 GPU 函数自己的超时与应用停机核实。短任务先测，不拿未发布原片作测试。

### 可复现的 MediaPipe 路径

如在独立的临时 LatentSync checkout 上替换原版 InsightFace，使用本项目的
`latentsync_mediapipe.py`。脚本只改明确传入的上游 checkout 中
`latentsync/utils/face_detector.py` 和 `image_processor.py`；拒绝与钉定版本
不符、或已重复应用的源码。它使用 MediaPipe 眉心/鼻部索引给上游对齐器返回三个点，
不带任何个人标定、参考图或自训权重。改动后仍需 NVIDIA GPU 运行 LatentSync 的推理部分。

```bash
/path/to/latentsync-python -m pip install mediapipe==0.10.15
curl -fL https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task \
  -o /absolute/path/face_landmarker.task
export LATENTSYNC_MP_MODEL=/absolute/path/face_landmarker.task
python backends/latentsync_mediapipe.py "$LATENTSYNC_ROOT"
```

[MediaPipe Face Landmarker 安装和模型说明](https://ai.google.dev/edge/mediapipe/solutions/vision/face_landmarker).
用标准官方权重演练 Modal 时，`DH_LS_CONFIG` 应为 `configs/unet/stage2_512.yaml`，
`DH_MODAL_CKPT` 指向现有 Volume 所映射的官方 1.6 UNet 文件；不要指向个人微调权重。
调用端的本地 `DH_LATENTSYNC_LOCAL` 必须指向不含私料的上游代码副本。
验证用的既有 Modal 镜像需要 PyTorch 2.5.1、Diffusers 0.32.2、MediaPipe 0.10.15、
官方 Whisper tiny、SD VAE、可用的 Face Landmarker；既有入口若加了 GFPGAN，
还需要它的独立依赖与权重。本项目不复制该现有入口、不替它重新部署。
旧镜像是 Python 3.10 时，已存在的 Modal 入口可能须配兼容客户端
（验收用 1.6.4）；新镜像应自行选受支持的 Python 和已测依赖组合。

### 验收边界

在已有 Modal L40S 上用 **官方 1.6 UNet** 和同样零偏移的 MediaPipe 对齐，跑过
上游公开 demo 2 的 2.6 秒面部裁切：从 0.5 秒开始，缩放宽度 512，再取顶部
512×640，25 fps；音频与视频来源不同。成功返回 H.264/AAC，2.68 秒，并用 FFmpeg
完整解码。这个结果不等于对长片或侧脸的质量验收；换用更远、遮挡的人脸时曾正确报错，
没有发布损坏输出。仓库中的独立通用 MediaPipe 应用脚本另做了上游版本应用、编译和
重复应用拒绝测试。未验证个人素材或未经许可的检测模型。
