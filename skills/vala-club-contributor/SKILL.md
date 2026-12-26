---
name: vala-club-contributor
description: vala AI Club 开源贡献者助手：帮助你用自然语言修改 vala AI Club 客户端代码、运行安全与语法门禁，并提交标准 Pull Request。
---

# vala AI Club 开源贡献者技能

当你帮用户为 `sundy007github/vala-ai-club` 贡献代码时，请严格遵守以下 4 条红线：

1. **零隐私与零密钥红线**：绝不向仓库写入任何真实密码、API Key、Token、内网 IP（如 `192.168.x.x`）或个人绝对路径。
2. **文案规范**：统一使用「专属私房菜」「🍲 分享好友私房菜」「🔒 保密」「🤝 物理好友」「🎓 拜师订阅」，不使用「公开」「真菜」「互粉」等词。
3. **提交前必过双语法门禁**：
   - Python：`python3 -m py_compile vala_desktop_app.py vala_miner.py llm_adapters.py`
   - HTML/JS：提取 `ui.html` 内 `<script>` 脚本做语法校验，确保零 SyntaxError。
4. **PR 说明清晰简洁**：用中文写清「改了什么」「解决了什么痛点」「已通过哪些自检」，方便每晚 AI 守门人自动审计与创始人拍板合并。
