# vala AI Club — AI 实战私房菜 · SHA-256 链上确权 · 熟人共学社区

🌐 官网与客户端下载：**https://ai.vala.life**  
📱 手机端 H5 秘密小馆：**https://ai.vala.life/h5**

---

## 一、我们在做什么？

**vala AI Club** 是一款面向真实 AI 实战者的跨平台桌面伴生应用（macOS / Windows + H5）：
- **零噪音挖菜**：只读扫描本机 Antigravity / Codex / Claude / WorkBuddy / DeepSeek / Cursor 等对话记录，自动过滤碎屑与口水，沉淀为高价值中文「专属私房菜」。
- **SHA-256 哈希链确权（零隐私上传 · 0 额外算力）**：本机计算不可逆 64 字节 SHA-256 指纹，连同上一区块哈希、账号 ID 与首发时间戳写入链式账本——**源码、对话与隐私永不离本机**，谁最早确权永久归谁。
- **熟人共学与算力互助**：物理好友 0 瓦豆免费互助；非好友可拜师订阅解锁私房菜；缺算力时可发起 SOS 求助，好友可同时支援 2~4 位好友并设定模型与血条上限。

## 二、仓库结构

```text
vala-ai-club/
├── vala_desktop_app.py              # 本地 HTTP 服务、OTA 热更新与云端同步引擎
├── vala_miner.py                    # 跨平台本地对话矿工与真实工时/轮次/Token 核算
├── llm_adapters.py                  # Claude / Codex / WorkBuddy / DeepSeek 等多模型适配器
├── ui.html                          # 桌面端单文件极速交互界面（深浅双模）
├── MacV1.swift                      # macOS 原生通用壳与用户可写热更运行目录引导
└── skills/
    └── vala-club-contributor/
        └── SKILL.md                 # 🌍 开源贡献者 AI 技能插件（适配主流 AI 工具）
```

## 三、三步参与开源共建（无需手写一行代码）

1. **安装贡献者技能插件**：将本仓库 `skills/vala-club-contributor/SKILL.md` 复制到你的 Claude / Codex / Antigravity / Cursor 技能目录。
2. **用自然语言让你的 AI 改代码提 PR**：直接告诉 AI 你想优化哪个界面或新增哪个模型适配器，AI 会自动跑完 `py_compile` + JS 语法检查并提交 Pull Request。
3. **AI 守门人每晚自动安全审计**：官方 AI 每晚对所有 PR 做安全审计（零隐私泄露、零硬编码密钥、语法与兼容性验证）并汇总中文日报，创始人拍板合并后，贡献者获赠瓦豆与荣誉勋章。

## License

MIT License — 欢迎全球 AI 实战大厨一起共建。
