# CadAgent — FreeCAD CAD Agent 工作台

**v1.4.1**

[English](README_EN.md)

[![CI](https://github.com/SSSSSia/CadAgent/actions/workflows/ci.yml/badge.svg)](https://github.com/SSSSSia/CadAgent/actions/workflows/ci.yml)

基于 LLM Agent 的 FreeCAD 工作台插件，通过自然语言描述生成和修改 3D 机械模型。

## 功能特性

- **结构化建模** — 特征图在保存后仍可编辑。预检坐标、引用、参数和布尔关系。被拒的草案可在当前轮按字段修复，已提交的实体由 FreeCAD 实测。
- **CadQuery 风格扩展** — 内置 `cq.Workplane` 调用 FreeCAD Part，无需安装 CadQuery。支持阵列、孔、回转、部分抽壳、圆角和倒角。
- **停止与纠错** — 当约束已核实、缺少新证据或达到预算时收尾。已执行、实测符合和未确认分别显示。
- **自然语言设计** — 用中文或英文描述零件，Agent 自动规划并生成 3D 模型
- **8 个 Agent 工具** — 依任务提供建模、实测、视图、导出、撤销及图像工具。
- **参数化重放** — 代码中任意顶层的命名参数（如 `OD = 200`，不要求写在文件开头）被自动提取并注入后续对话上下文；点击输入框上方的 **参数** 编辑参数即可**确定性重建模型**（重放本会话最近的成功代码段，零 LLM 调用，重建前自动快照、可 Undo）。在 **执行记录** 页底部可查看参数摘要。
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
Agent 建模流程
  用户输入 → 约束与覆盖检查 → 特征图 / Python → FreeCAD 实体 → 实测与受保护区域检查
  局部失败 → 当前草案修复或事务回滚 → 重新测量 → 完成或列出未确认项

代码执行流程:
  LLM 生成 cq.Workplane("XY").box(10,20,30).cut(hole)
    → cq 模块翻译: .box() → Part.makeBox(), .cut() → safe_cut()
    → FreeCAD 视口实时显示 3D 模型

可用工具 (8)
  apply_features     — 创建特征图、按参数修改或修复未提交的图
  verify_geometry    — 读取当前实体，核对尺寸、位置、孔和体积
  set_view           — 调整视角和取景，不更改实体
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
3. 点击 **发送**，Agent 会选择特征图或 Python 进行建模。只改变视图时可直接输入“俯视图”或“适合视图”。
4. 对照面板上的实测和未确认项。可以输入“测量当前模型体积”，或“核对当前模型的整体尺寸是否为 40×25×8 mm”。
5. 运行中可点 **追加要求** 补充说明，或点 **停止** 中断本轮。结束后用 **参数** 修改驱动值，用 **撤销** 恢复上一次快照。
6. 点右上角的 **•••** 可以新建、删除会话或打开设置。会话选择框用于切换记录。

### 如何看核对结果

面板顶部显示当前核对状态。**已核验** 只覆盖已识别且有实测依据的要求。改动对象、移动它或切换文档后，旧读数仅供参考。打开历史会话也需要重新测量。

- **对话** 显示原始要求和简短结论，保留偏差、未确认和回滚警示。点「逐项核对」可打开该轮报告。最初的尺寸假设可直接预览。点「完整回复」可查看工具调用附带的过程说明。校验拦截的结论标为「未采纳」，只留在本地会话，不作为成功依据或后续模型输入。旧会话中未保存的文字无法找回。
- **核对** 优先列出偏差和未确认项，标明沿用的要求、保持项和被回滚的候选。当前报告能对应到原文时，可以查看原始要求。补充或修正建议只写入空白草稿，发送前可修改。
- **执行记录** 收纳文本请求、要求提取、工具调用和重试。点 **用量详情** 可看服务返回的输入、输出、合计以及各自的上报次数。本页下方显示最近一次上下文估算。文本请求包含提取，不含视觉请求和 HTTP 重试。缺报用「—」表示。历史会话最多回放最近 200 条工具记录，不推算旧用量。
- **测量** 在本机读取当前实体，保留输入草稿。想比对具体数值时，直接输入第 4 步的核对指令。单项读数只代表这次测量的范围。

### 无尺寸建模和布尔操作

- 对未给定尺寸或涉及空间关系的新建请求，Agent 在首次建模调用中同时提交设计假设和测量条件。**核对** 页分开显示识别出的原文、AI 假设和 FreeCAD 实测值。给定尺寸的常规请求仍可走原有的数值核对流程。
- 方案可以约束实体数、世界坐标范围、局部材料与净空、方向截线、开口、封闭空腔、连通和最小间隙。不带半径的点位仅证明该点的材料状态，不能证明间距或厚度。截线报告沿指定方向穿过材料的总长度。指定半径的开口还要检查起点球、到外部的直通净空和四条横向射线。局部读数不能证明整个物体的功能、强度或外观。
- 先检查方案内部是否矛盾。若明确尺寸能独立确定材料范围，还会对照参考体筛查错误的检查点。此时可复用未执行的特征图，只重交方案。方案通过后会锁定。特征图先在文档外构建，再在提交事务前复测实际输出。Python 扩展也检查输出，失败则回滚。锁定的空间检查有任一失败或未知时，禁止发布。
- 每轮最多尝试一次可独立核实的自动修复。平移需保持材料分布，延长切削需证明只移除了必要的净空。可定位到单一分支时，后续补丁只能改动该范围的数值输入。如果修复失败并丢失之前通过的空间条件，下一轮仍从先前草稿继续。更换文档会使旧草稿失效。复测通过仍显示“方案假设待确认”，AI 自选的参数不会变成用户确认的要求。
- 遇到未绑定参数时，若图已通过基本编译，可以额外做一次内存诊断，同时给出空间偏差。诊断不会修改模型或放宽校验。累计三次方案或空间核对失败后停止自动重试，聊天里保留原因和逐项核对入口。其他错误仍受原有请求预算限制。
- 新提交的单体特征图中，两个独立实体合并后仍然分离，即使后续加料能连起来，也会报告断开的节点。需要桥接时先合并连接件，再加入另一侧。多刀具切削组与旧图回放保留原有语义。
- 本地工作平面支持绘制前的 `.center(u, v)` 和 `.transformed(offset=(u, v, n))`。偏移沿局部基向量累加。现有实体不会随原点移动，非零旋转仍需对实体调用 `.rotate()`。
- 仅在明确要求截图或视觉检查时开放 `capture_view`。视图调整和本地几何测量不依赖视觉服务。

### 自动选点与尺寸联动

在结构化建模中，Agent 可以指明要检查的关系和相关特征，由主机在构建实体前确定内部点。**核对** 页会标出自动选点的来源和实际坐标。空区从刀具与原料的重合区取点，材料从保留的部分取点。两个连接分支各取一个点。选点阶段不读取候选实体的测量结果。重试始终使用同一组世界坐标，修改参数后需要重新核对。

| 结构化输入 | 含义 |
|---|---|
| `{"kind":"opening","at":"auto","axis":"+Z"}` | 选择唯一切除区域的内部点。由 FreeCAD 检查正向通路和四个横向的材料 |
| `{"kind":"connected","at":"@a","to":"@b"}` | 在两个分支各自的材料中取点，检查是否属于同一实体 |
| `{"kind":"filled","at":"@a.min.Z"}` | 在该特征靠近 Z 最小端的中线上寻找留料。阵列可用 `@row[0]` 选取首个实例 |
| `"@a.center.X"` | 在长度或坐标字段中引用上游特征世界包围盒的 X 中点 |
| `{"terms":{"@a.size.Z":1,"t":-1},"offset":1}` | 按特征 a 的 Z 跨度减去参数 t，再加 1 mm |

- `min`、`max`、`center`、`size` 可与 X、Y、Z 组合。求解只使用可以确定的边界。使用引用前，主机会在上游实体上复测。循环、缺失引用以及无法确定的切后范围会阻止发布。角度和阵列数量不能引用长度。
- **执行记录 → 特征依赖图** 用虚线显示尺寸引用。修改上游参数时，相关位置和尺寸随之重算。公式保存在 FCStd 的特征图内。带尺寸引用的图暂不支持 `/native` 转换。
- 结构化建模允许省略检查中的 `at` 和 `to`，效果与 `"auto"` 相同。若识别到的关系均为具有明确世界起点和方向的开口，可以只提交假设和实体数，主机直接使用这些用户要求。显式提交的检查仍须符合用户要求。
- 指定世界坐标时应保留原值。存在多个候选、无法解析附着位置或找不到可靠内部点时，需明确特征或给出 XYZ。没有刀具时仅尝试确定边界的中心空区。Python 扩展仍使用显式坐标。自动选点通过只说明列出的点位和关系已测，不代表完整设计符合用户意图。

### 按两端参照定位

`attach` 始终移动输入的副本。原有的世界坐标 `anchor` 和参照形心仍可使用。也可以用 `source` 在输入上选择几何，用 `reference.node` 指向目标特征。两个选择器都允许使用 `{"kind":"bounds","at":["min","center","max"]}` 表示世界 X 最小、Y 居中、Z 最大。省略 `align` 时只平移。`offset` 为世界 XYZ 偏移。

```json
{"id":"placed","op":"attach","input":"part",
 "source":{"kind":"plane","direction":"-Z"},
 "reference":{"node":"base","kind":"plane","direction":"X"},
 "align":"mate","gap":0}
```

- `mate` 将两个平面的外法向对置。偏移须沿目标平面，`gap` 是非负间距。实际裁剪面投影须有重叠面积，并复核最近距离及实体干涉。
- `coaxial` 将圆边、圆柱面或直边的轴线对齐。两端都给出方向，偏移仅沿目标轴。共轴本身不保证装配间隙。
- 以最小旋转对齐，反向时按固定的垂直轴翻转。当前不指定绕轴扭转角。存在多个匹配时，可补充半径、位置、距离或邻接条件。需要实际曲面才能计算的位置不可用于建模前的自动选点或长度引用。

### 从要求定位到模型

在 **核对** 页点击 **高亮** 可临时标出与读数对应的面，点击 **定位视图** 还会调整相机。反过来，在三维窗口选中面或边，点 **从选择查找** 可将关联的要求排到前面。清除高亮或离开核对页会移除临时标记，原有选区和几何保持不变。相机保留定位后的视角。

只有能在当前单实体上独立复测、唯一归属的项目才可定位。旧报告、被拒绝的候选、未确认的孔和存在歧义的结果不能用于定位。核对均布布局时会同时检查原文、轴向、数量、中心位置、直径、间隔和贯穿范围。读数无法充分覆盖要求时仍保留未确认状态。

- **参数** 支持按参数名和驱动路径查找、分组、对照原值和新值。筛选不会丢掉已编辑的值。单位不明确时显示「—」。应用前可查看重建范围，用三维差异预览检查旧要求的偏差。手动编辑可以有意改变旧要求。
- **执行记录 → 特征依赖图** 显示当前对象保存的结构化图。点击节点可查看上游、下游和直接驱动。切换到「本轮特征提交」可查看被拒绝的操作和后续尝试。图中的解析值来自设计输入。未保存结构化图的脚本结果或外部模型不推断依赖关系。
- **执行记录 → 会话用量** 显示本会话最近 200 个已结束的 Agent 回合，包括自动本地编辑，不含单独执行的本地命令。统计随会话保存在本机，旧记录缺报时不补算。仅在输入和输出上报完整、填写了同一币种的两项单价后试算文本费用。费率仅在当前窗口生效，未考虑缓存、分档、视觉和重试费用。

从 FreeCAD 安装目录的插件根目录可运行 `..\..\bin\python.exe -I -B -X utf8 scripts/verify_workbench.py`，用临时文档和模拟服务验证工作台。追加 `--panel-only --dark` 可单独检查深色窄栏与三维定位。`--intent-only` 单独检查方案预检、局部修复、自动适合视图、历史读数、停止重试和中途替换要求。

### CAD 工具与本地命令

面板右上角的 **CAD 工具** 和下列命令都在本机处理。原生转换和装配需要 FreeCAD 1.1.1 的内置模块。切换前请完成当前草图或特征编辑。

| 命令 | 结果 |
|---|---|
| `/edit width=42`、`/feature base.size[0]=42` | 修改已保存的驱动参数，或通过特征输入反解唯一驱动。先在「参数」中确认参数和影响范围 |
| `/native` | 把当前特征图复制到新文档，生成约束草图、变量集和 PartDesign 特征 |
| `/native verify` | 从原生尺寸读回图，重建并逐项核对放置、有效性及材料。请先重新计算 |
| `/graph` | 核验并导出到新的可编辑特征图，原生文档保留 |
| `/assembly` | 打开装配窗口，选择已保存的源实体并设置位置与刚性配合。成功后在数据目录的 `assemblies` 下独立保存 |
| `/assembly verify` | 检查链接来源、放置、配合残差、实体材料和干涉。相交体积大于 0.000001 mm³ 记为重叠。最多计算 128 次布尔求交，另报未确认数量 |
| `/assembly update` | 依据当前源件重新求解并核验，拒绝覆盖手改约束。请按需保存更新后的装配 |

原生转换支持单实体的矩形、圆、多边形拉伸或旋转，以及依次加料和减料。固定数量的阵列会展开为独立步骤。可编辑变量集和直接尺寸。它只读回由 CadAgent 创建且结构完整的原生副本。任意外部草图、交集、动态阵列数量、复杂布尔树或手工重排特征均可能无法往返。失败时保留源文档。

装配必须保留源文件。选择唯一平面时，配合点取面积重心。XYZ 偏移按世界或上级源文档坐标系，角度单位为度。每个从件只允许一个上级。支持有向无环的刚性配合，未实现运动副求解。原生与装配文档中使用 FreeCAD 自带的撤销。

要把装配另存到其他目录，先保存源零件，再选择 **CAD 工具 → 另存链接装配副本…**。FreeCAD 1.1.1 的普通“另存为”在跨目录时可能保留原来的相对路径。插件会在目标位置新建子目录并重建链接，只写入装配文件。搬迁时请一起复制源文件并保持相对目录结构。重新打开副本后运行 `/assembly verify`。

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
│   ├── tools.py          # 工具实现、执行上下文和 CQ 模块注入
│   ├── feature_model.py  # 特征图求值、增量更新和提交前校验
│   ├── native_features.py # 原生草图和 PartDesign 双向转换
│   ├── assembly_constraints.py # 跨文档刚性配合、更新和干涉检查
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
│   ├── params_dialog.py  # 参数编辑对话框（确定性重建）
│   ├── strings.py        # UI 文案表（en/zh，CADAGENT_LANG 可覆盖）
│   ├── chat_renderer.py  # Markdown → HTML 渲染（含代码高亮）
│   ├── theme.py          # 亮/暗模式主题配色
│   └── settings_dialog.py # 设置对话框（7 个提供商预设、连接测试）
├── scripts/
│   ├── verify_freecad_behavior.py  # FreeCAD 内核回归
│   ├── verify_workbench.py         # 工作台 GUI 回归
│   └── benchmark_cad.py           # 固定回复与可选在线评测
├── tests/                # 不依赖 FreeCAD 的自动化测试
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
- **空间评测** — 在 FreeCAD 的 Python 下用 `-I -B -X utf8 scripts/benchmark_cad.py --suite spatial --output trial.json --geometry-dir trial-brep` 运行三组固定回复。追加 `--online` 会使用当前服务并可能产生费用。随后在新进程中运行 `-I -B -X utf8 scripts/audit_cad_geometry.py --report trial.json --geometry-dir trial-brep --output audit.json`。始终使用新路径。有明确参考体时比较两个方向的材料差，无指定尺寸时只判定题目声明的方向关系。
- **回归测试** — 使用 `python -m pytest tests` 运行逻辑测试。使用 FreeCAD 自带的 Python 执行 [内核测试](scripts/verify_freecad_behavior.py) 和 [工作台测试](scripts/verify_workbench.py)。两者都不调用在线模型。独立材料复核和重复评测分别见 [几何审计](scripts/audit_cad_geometry.py) 与 [重复采样汇总](scripts/summarize_cad_repeats.py)。

## 数据存储位置

用户数据保存在 FreeCAD 用户数据目录下的 `CadAgent/` 中（可用环境变量 `CADAGENT_DATA_DIR` 覆盖，安装目录中的旧数据会在首次运行时自动迁移）：

```
<FreeCAD 用户数据目录>/CadAgent/
├── sessions/    # 会话历史（JSON）
├── snapshots/   # 撤销快照（.FCStd）
├── assemblies/  # 链接装配（.FCStd），请保留对应的源文件
├── uploads/     # 参考图片
└── log/         # 运行日志（5MB 自动轮转，保留 3 份）
```

## 许可证

MIT License — 详见 [LICENSE](LICENSE)。
