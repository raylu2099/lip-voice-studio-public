# 验收记录

## 自动回归

```sh
python3 studio.py doctor
python3 -m unittest discover -s tests -v
```

8 项。FFmpeg 在临时目录生成单色短片和不同频率的音轨；轻量替身只验证入口、后端交接和封装，不冒充模型。覆盖换轨、配音输出、拒绝覆盖、后端错误、底片过短和显式循环、拒绝远程输入、截短输出、超时。抽查最终音轨波形，确认不是视频原声。

## 真实模型试验（2026-12-21）

- 音色：Apple Silicon，离线缓存中的 dots.tts SOAR MLX int8；用系统合成普通话作参考，让模型念另一句。没有用个人录音，也没有把参考音发给 GPU 做克隆。
- 口型：Modal NVIDIA L40S、官方 LatentSync 1.6 权重、512 推理配置。用 [LatentSync 官方 demo2 视频](https://github.com/bytedance/LatentSync/blob/a229c3948406bc2cf6eaf4873e662e70c6a04746/assets/demo2_video.mp4) 从 0.5 秒起截出的连续正面片段，搭配系统合成语音。收到 JOB_OK，成功返回 MP4 后应用退出。第一批演示片有人脸检测失败；换成合格的正面镜头再做，不忽略失败或回填原片。
- 这只验证入口和合适的短输入能实际推理、正常合成。不是本人音色相似度、任意角度的人脸、长稿或生产环境的质量保证。上游演示素材及产生的文件不进 Git。

同日从项目的 `studio.py run` 真跑一次完整链路：系统合成参考音 → dots.tts 念新句 → LatentSync 官方权重改口型 → 换轨封装。输出 2.08 秒；512×640、25 fps H.264 与 48 kHz AAC 两条流各为 2.080 秒；FFmpeg 完整解码通过。与输入画面并行比较确认输出画面有变化；该检查不是主观自然度评分。
