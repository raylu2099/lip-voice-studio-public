# 改口型 + 克隆音色

把本人或明确获授权的出镜片段，换成新台词。默认用 **dots.tts SOAR** 在 Apple Silicon 本地克隆普通话，用 **LatentSync 1.6** 在 NVIDIA CUDA 上改口型。可以分别跑，也可以在已配置 GPU 后一条命令跑完。成片只替换音频和口型，不负责撰稿、剪辑、发布或自动审核人物授权。

## 从这里开始

需要 Python 3.10+、FFmpeg（含 libx264）、ffprobe。先检查：

```sh
python3 studio.py doctor
python3 -m unittest discover -s tests -v
```

1. 按 [音色后端](backends/voice.md) 在 Mac 上准备独立的 MLX 环境。
2. 按 [口型后端](backends/lip.md) 配置 CUDA，或明确选择一个已获授权的 Modal GPU 入口。不会默认启用云端或自动购买服务。
3. 准备面对镜头的单人连续底片、干净的参考录音及逐字稿，再写一两句新台词。先做 2–5 秒的小样；长稿按出镜镜头分段，旁白不用过口型模型。

### 分步跑：Mac 先配音，再交给 CUDA 主机

```sh
python3 studio.py clone \
  --reference reference.wav --reference-text reference.txt \
  --text line.txt --voice-python .venv-dots/bin/python \
  --output speech.wav

# 在已有 CUDA（或已配置 Modal 入口）的环境中：
python3 studio.py sync --video original.mp4 --audio speech.wav --output synced.mp4
```

`reference.txt` 必须是那段参考音的文字，不是要念的新稿。`line.txt` 是新台词。Mac 之间按现有 iCloud 流程交换授权的媒体，不把录音、原片、成片或权重推到 GitHub。

### 一次跑完

在可访问两个推理后端的环境，设置好模型路径及授权，再运行：

```sh
python3 studio.py run --video original.mp4 \
  --reference reference.wav --reference-text reference.txt --text line.txt \
  --voice-python .venv-dots/bin/python --output synced.mp4
```

默认单镜头最多 60 秒，但模型长句可能提早停，最好一到两句一段。没有足够长的底片会报错；只有明确加 `--loop-video` 才循环画面。已有输出不覆盖；任一阶段失败不留下成片。内部口型音轨用 16 kHz，成片保留 48 kHz 旁白，原片自带的声音不会混进去。导出为 25 fps H.264/AAC MP4，并检查音画时长及完整解码。

## 测试和发布边界

- GitHub Actions 跑的是用程序生成测试声音、测试画面的自动化回归，不用 GPU、没有密钥，也不上传用户文件。用它验证裁切、换轨、拒绝覆盖、失败留空等流程，不能代替真实推理验收。
- 模型、权重许可与人物授权是三件不同的事。仅用于本人或明确授权的人物和声音；公开发布前听完整音轨、看完整口型，按平台规则标注合成内容。机器能解码不表示音色相似或每句口型都自然。
- 仓库只存代码、文档和测试，不包含原片、录音、克隆结果、私有微调权重、模型缓存或云凭据。不要把鉴权信息写进配置、示例或 issue。
