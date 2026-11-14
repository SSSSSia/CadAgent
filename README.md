# CadAgent — FreeCAD CAD Agent 工作台

**v1.4.0**

[English](README_EN.md)

[![CI](https://github.com/SSSSSia/CadAgent/actions/workflows/ci.yml/badge.svg)](https://github.com/SSSSSia/CadAgent/actions/workflows/ci.yml)

基于 LLM Agent 的 FreeCAD 工作台插件，通过自然语言描述生成和修改 3D 机械模型。

## 功能特性

- **CadQuery 风格代码生成** — 内置 CQ 风格链式 API（`cq.Workplane("XY").box().cut()`），含阵列（`polarArray`/`rarray`）、孔（`hole`/`cboreHole`）、回转、普通方块/圆柱抽壳、圆角/倒角。LLM 生成代码更准确、更少出错。无需安装 CadQuery，内置运行时翻译层直接调用 FreeCAD Part API
- **ReAct 智能体循环** — LLM 推理 → 生成 CQ 风格代码 → 执行 → 分析结果 → 自纠错，多轮迭代直到设计完成
- **自然语言设计** — 用中文或英文描述零件，Agent 自动规划并生成 3D 模型
- **5 个 Agent 工具** — 代码执行、撤销回滚、STEP/IGES/STL/OBJ 导出（导出前自动质量检查）、视口截图分析、参考图片分析
- **参数化重放** — 代码中任意顶层的命名参数（如 `OD = 200`，不要求写在文件开头）被自动提取并注入后续对话上下文；点击工具栏 **ƒ(x)** 编辑参数即可**确定性重建模型**（重放本会话最近的成功代码段，零 LLM 调用，重建前自动快照、可 Undo）。状态栏实时显示当前参数表
- **多文档零件与装配** — 在多个文档中分别创建零件。`assemble_links(name, links)` 用 `App::Link` 把它们放进一个装配文档，并带位置和转角。多 solid 零件组仍会按装配模式识别放行
- **增强几何分析** — 检测圆柱、圆锥、球面、螺旋面、孔阵列、对称性、壁厚等特征
- **CAD 质量门禁** — 每次代码执行后自动检查几何质量（固体完整性、拓扑有效性、尺寸合理性），质量不达标时阻止 Agent 结束
- **CAD 辅助函数** — 内置 extract_solid、safe_fuse、safe_cut 和 CQ 风格 Workplane API，避免常见布尔运算错误
- **视觉辅助验证** — capture_view 和 analyze_image 提供视觉辅助检查
- **错误自纠正** — 代码执行失败时，Agent 查看错误堆栈并自动修正重试；含 CQ 特有错误提示（参数顺序、import cadquery 等）。重复错误时自动注入定向修复建议
- **渐进式上下文注入** — 根据当前 Agent 状态（首次执行、质量失败、连续出错、接近迭代上限）自动注入对应的参考指导，节省 token 并聚焦 LLM 注意力
- **分类化质量反馈** — 质量门控失败时，根据失败类型（NO_SOLID、MULTI_SOLID、COMPOUND_SHAPE 等）注入具体的修复指令，而非通用的"修复几何"
- **STL/OBJ 导出** — 支持 STEP/IGES/STL/OBJ 四种导出格式，STL 适合 3D 打印。导出前自动运行质量检查
- **智能澄清策略** — 自动假设合理默认值（间隙孔、壁厚、原点位置），仅在缺少关键尺寸时询问用户
- **流式输出** — 实时显示 Agent 思考和代码生成过程。停止会在约一秒内打断网络读取，并保留已经收到的内容
- **界面语言** — 跟随 FreeCAD 语言（中文/英文），也可用环境变量 `CADAGENT_LANG` 覆盖。中文句子在 `resources/translations/cadagent_zh.ts`
- **视口标注** — 在三维视图里点一个面或边，再点 **标注**，选中位置会写进输入框（`[mark]`）
- **撤销/回滚** — 每次代码执行前自动创建文档快照。撤销栈按文档分开，全局默认最多保留 10 份（`MAX_SNAPSHOTS`）
- **会话管理** — 多轮对话历史持久化，支持跨 FreeCAD 会话恢复
- **双模式支持** — 自动适配 Tool Calling 和 ReAct XML 两种 LLM 调用模式
- **Token 预算管理** — 自动裁剪历史消息，防止超出 API 上下文长度限制
- **设置面板** — GUI 配置 API、模型和 Agent 参数，支持 7 个提供商预设和连接测试

## 架构

```
Agent 循环 (ReAct):
  用户输入 → LLM 推理 → 生成 CQ 风格代码 → 执行 → 分析结果 → 自纠错 → ... → 完成

代码执行流程:
  LLM 生成 cq.Workplane("XY").box(10,20,30).cut(hole)
    → cq 模块翻译: .box() → Part.makeBox(), .cut() → safe_cut()
    → FreeCAD 视口实时显示 3D 模型

可用工具 (5):
  execute_code       — 执行 CadQuery 风格代码，创建/修改几何体（含 CAD 质量门禁）
  undo_last          — 撤销上次代码执行，恢复文档快照
  export_step        — 导出为 STEP/IGES/STL/OBJ 文件（导出前自动质量检查）
  capture_view       — 截取 3D 视口并调用视觉模型分析
  analyze_image      — 分析用户上传的参考图片
```

## 安装

1. 将本项目文件夹重命名为 `CadAgent`，复制到 FreeCAD 的 `Mod/` 目录：
   - **Windows**: `%APPDATA%\FreeCAD\Mod\` 或 `<FreeCAD安装目录>\Mod\`
   - **Linux**: `~/.FreeCAD/Mod/`
   - **macOS**: `~/Library/Preferences/FreeCAD/Mod/`

   最终路径示例：`.../Mod/CadAgent/InitGui.py`

2. 复制 `.env.example` 为 `.env` 并填写 API 配置：
   ```bash
   cp .env.example .env
   ```
   编辑 `.env`，填入你使用的模型厂商信息（详见 `.env.example` 中的示例）：
   ```env
   API_BASE_URL=https://api.siliconflow.cn/v1
   API_KEY=sk-your-api-key-here
   MODEL_NAME=Pro/zai-org/GLM-5.1
   ```
   支持所有兼容 OpenAI 接口格式的模型服务，包括但不限于：SiliconFlow、OpenAI、DeepSeek、智谱 AI、Qwen、Moonshot、本地 Ollama 等。

   也可以在 FreeCAD 中通过 **CadAgent Settings** 菜单或面板中的 **Settings** 按钮进行 GUI 配置，支持提供商预设一键切换和连接测试。

3. 重启 FreeCAD，从工作台下拉菜单选择 **CadAgent**。

## 使用方法

1. 切换到 **CadAgent** 工作台 — 右侧自动打开对话面板
2. 在输入框中描述你要设计的零件，例如：
   - "设计一个法兰筒体，外径 200mm，法兰半径 125mm，高度 400mm，带 12 个螺栓孔"
   - "创建一个 100x50x30 的 L 型支架"
3. 点击 **发送** — Agent 将自动推理、生成 CQ 风格代码并迭代执行
4. 3D 模型在视口中实时生成；Agent 可能进行多轮优化和修正
5. 可随时点击 **停止** 中断 Agent 循环；点击 **ƒ(x)** 编辑已提取的参数并确定性重建模型（可 Undo）
6. 点击 **Settings** 按钮或菜单栏 **CadAgent Settings** 可随时修改 API 配置和 Agent 参数

## 安全须知

CadAgent 会把 LLM 生成的 Python 代码直接在你本机的 FreeCAD Python 进程中执行：

- **这不是沙箱。** `execute_code` 的命名空间虽带有白名单内建（`SANDBOX_BUILTINS`），但 `__import__` 不受限——生成的代码可以读写文件、发起网络请求、调用系统命令。该白名单只为把常见笔误变成清晰的报错，**不是安全边界**。
- **提示注入风险固有的。** 模型可能被对话内容、参考图片或文档上下文诱导生成恶意代码（例如伪装成建模指令的文件删除操作）。
- **建议**：仅在信任 LLM 服务与输入来源的环境中使用；不要在含敏感数据的机器上运行来源不明的会话文件；如怀疑密钥泄露，立即在服务商处轮换。
- **API Key 管理**：密钥保存在仓库根目录的 `.env`（已被 `.gitignore` 排除，切勿提交或截图分享）；更换密钥后重启 FreeCAD 生效。

## 环境要求

- FreeCAD >= 1.1（含 PySide6；真机回归门在 1.1.1 上验证）
- 任何兼容 OpenAI Chat Completions API 的 LLM 服务（需支持 function calling 以获得最佳体验）

## 文件结构

```
CadAgent/
├── Init.py               # FreeCAD 模块入口标识
├── InitGui.py            # 工作台注册与面板加载
├── agent/
│   ├── __init__.py
│   ├── controller.py     # Agent 控制器（会话状态、运行结果）
│   ├── loop.py           # 纯逻辑状态机（AgentLoop），返回 LoopAction 指令（含渐进式上下文注入）
│   ├── prompts.py        # 系统提示词（CQ 风格，Tool Calling + ReAct，含规划引导和澄清策略）
│   ├── references.py     # 渐进式参考片段常量（按状态自动注入）
│   ├── react_parser.py   # ReAct XML 标签解析器
│   ├── tool_defs.py      # 工具 JSON Schema 定义（LLM function calling）
│   ├── tool_dispatch.py  # 注册式工具路由分发
│   ├── tools.py          # 5 个工具实现（含 CQ 模块注入沙箱）
│   ├── cq.py             # CadQuery 风格链式 API（Workplane 类，运行时翻译层）
│   ├── cad_helpers.py    # CAD 辅助函数（extract_solid、safe_fuse、safe_cut、cq_show 等）
│   ├── assembly.py       # 装配组合（assemble_links，App::Link + 位姿）
│   ├── annotate.py       # 视口标注（选中面/点写入 [mark]）
│   └── code_fixes.py     # 代码预检、自动修复、错误提示（含 CQ 特有模式）
├── core/
│   ├── __init__.py
│   ├── config.py         # 环境配置与 .env 加载（数据根优先）、运行时 reload
│   ├── paths.py          # 用户数据根目录解析（CADAGENT_DATA_DIR）
│   ├── llm_client.py     # LLM API 客户端（OpenAI 兼容 + 流式输出）
│   ├── logger.py         # 双通道日志（FreeCAD Console + 文件）
│   ├── session.py        # ChatSession 会话管理（含参数表和参数化代码）
│   ├── session_store.py  # 会话磁盘持久化
│   ├── doc_analyzer.py   # 文档几何分析（FreeCAD 层）
│   ├── geometry_analyzer.py # 纯数据几何分析（圆锥/球面/螺旋/孔阵列/对称性/壁厚）
│   ├── quality.py        # CAD 质量门禁（结构化 pass/fail 分析，含"不要声明"护栏）
│   ├── vision_client.py  # 视觉模型 API 客户端（截图和图片分析）
│   ├── text_utils.py     # 文本处理工具
│   ├── snapshot.py       # 文档快照系统（撤销/回滚）
│   └── token_budget.py   # Token 预算管理
├── ui/
│   ├── __init__.py
│   ├── panel.py          # 聊天式 Dock 面板（mixin 组合 + 线程编排）
│   ├── panel_ui.py       # 面板 UI 构建（布局、控件、样式）
│   ├── panel_stream.py   # 流式输出渲染（聊天气泡、80ms 批量更新）
│   ├── panel_session.py  # 会话列表管理（切换、历史恢复）
│   ├── panel_status.py   # 响应式状态栏（耗时、迭代计数、工具名显示）
│   ├── params_dialog.py  # ƒ(x) 参数编辑对话框（确定性重建）
│   ├── strings.py        # UI 文案表（en/zh，CADAGENT_LANG 可覆盖）
│   ├── chat_renderer.py  # Markdown → HTML 渲染（含代码高亮）
│   ├── theme.py          # 亮/暗模式主题配色
│   └── settings_dialog.py # 设置对话框（7 个提供商预设、连接测试）
├── scripts/
│   └── verify_freecad_behavior.py  # 真机行为回归门（Part A–E）
├── tests/                # 单元测试（不依赖 FreeCAD，见 CLAUDE.md 计数）
├── .env.example          # API 配置模板
├── .gitignore
├── LICENSE
├── README.md             # 中文文档
└── README_EN.md          # English documentation
```

## 技术细节

- **CQ 运行时翻译层** — `agent/cq.py` 提供约 1000 行的 `Workplane` 翻译层，每个方法直接调用 FreeCAD Part API。LLM 生成 CadQuery 风格链式代码，`box()`→`Part.makeBox()`，`cut()`→`safe_cut()`，`translate()` 返回新对象（避免 FreeCAD 的 in-place 陷阱）。拉伸沿工作平面法向，`both=True` 为对称双侧。`XY` 的法向是 +Z，`XZ` 是 −Y，`YZ` 是 +X；`origin` 用全局坐标，`.workplane(offset=N)` 沿该法向移动。另有 `polarArray`/`rarray`、`hole`/`cboreHole`、闭合轮廓 `revolve`、仅限普通方块/圆柱的 `shell`，以及按边分类的 `fillet`/`chamfer`。
- **双层架构**：AgentLoop 纯逻辑状态机与 UI 线程编排分离，可独立测试
- **线程安全**：LLM API 调用在后台 QThread 中执行，FreeCAD API 操作（工具执行）通过 Signal/Slot 回到主线程
- **纯标准库**：HTTP 请求使用 `urllib`，无外部 Python 包依赖（不安装 CadQuery）
- **兼容性**：自动检测模型是否支持 Tool Calling，不支持时回退到 ReAct XML 标签模式；代码错误提示同时支持 CQ 风格和 FreeCAD 原生 API
- **792 个自动化测试**：覆盖核心模块（react_parser、token_budget、chat_renderer、config、session、session_store、code_fixes、agent_loop、tool_dispatch、tool_quality_integration、quality、parametric、cq_workplane、snapshot、llm_client、strings、paths 等），另含真实 FreeCAD 运行时行为回归脚本（`scripts/verify_freecad_behavior.py`）

## 数据存储位置

用户数据保存在 FreeCAD 用户数据目录下的 `CadAgent/` 中（可用环境变量 `CADAGENT_DATA_DIR` 覆盖，安装目录中的旧数据会在首次运行时自动迁移）：

```
<FreeCAD 用户数据目录>/CadAgent/
├── sessions/    # 会话历史（JSON）
├── snapshots/   # 撤销快照（.FCStd）
├── uploads/     # 参考图片
└── log/         # 运行日志（5MB 自动轮转，保留 3 份）
```

## 许可证

MIT License — 详见 [LICENSE](LICENSE)。
