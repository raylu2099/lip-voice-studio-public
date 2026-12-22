# dots.tts SOAR：本地克隆音色

需要 Apple Silicon Mac。安装到独立环境，不改现有剪辑工具：

```sh
uv venv --python 3.13 .venv-dots
uv pip install --python .venv-dots/bin/python \
  'mlx-speech==0.6.0' 'mlx==0.32.5' 'numpy==2.5.5' 'soundfile==0.14.0'
```

驱动传入一个 UTF-8 JSON 文件：`ref` 是本地 WAV 的绝对路径，`ref_text` 是这段录音的逐字稿；`jobs` 列出 `text`、`seed` 和一次性 `out` 绝对路径。输出 mono WAV / PCM16，不覆盖已有文件。建议每个 job 只放一两句；太长可能撞到模型的音频生成上限，发片前要逐句确认有没有漏字和音色漂移。只使用本人或获得授权的参考音，实际发布时标明 AI 配音。

```sh
.venv-dots/bin/python backends/dots_voice.py /absolute/path/task.json
```

首次使用可能下载约 3.2 GiB 权重，请先确保 MLX 缓存盘有足够空间。已有完整缓存可通过 `HF_HOME` 指向缓存根目录，并用 `HF_HUB_OFFLINE=1` 禁网。也可用 `LIP_VOICE_DOTS_MODEL` 指向本地已验证的 `soar/mlx-int8` 目录。默认模型为 MLX SOAR int8，锁定修订 `120f555ed6dfeacdacb93258ddea3bd729c068eb`。程序不上传任何音频。

来源：[dots.tts 官方模型卡](https://huggingface.co/dots-studio/dots.tts-soar)（Apache-2.0）、[供 Apple Silicon 使用的 MLX 权重](https://huggingface.co/appautomaton/dots-tts-mlx)（Apache-2.0）、[mlx-speech 推理实现](https://github.com/appautomaton/mlx-speech)。

验证：Apple Silicon / Python 3.13.18 上，用 macOS 系统普通话语音构造参考录音并以不同文字真实合成，`ffprobe` 验出 2.24 秒、48 kHz、单声道 PCM16。这是模型与管线验收，不是对某个人的主观音色保真度验收。
