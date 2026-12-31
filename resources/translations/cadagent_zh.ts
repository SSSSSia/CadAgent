<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE TS>
<TS version="2.1" language="zh_CN">
<context>
<name>CadAgent</name>
<message>
<source>Est. {used}/{budget}{tag}</source>
<translation>估算 {used}/{budget}{tag}</translation>
<!-- key:panel_est -->
</message>
<message>
<source>Solids {n}</source>
<translation>{n} 个实体</translation>
<!-- key:read_n -->
</message>
<message>
<source>Overall dimensions</source>
<translation>整体尺寸</translation>
<!-- key:read_size -->
</message>
<message>
<source>Solid volume</source>
<translation>实体体积</translation>
<!-- key:read_volume -->
</message>
<message>
<source>Bounding box center</source>
<translation>包围盒中心</translation>
<!-- key:read_center -->
</message>
<message>
<source>Number of solids</source>
<translation>实体数量</translation>
<!-- key:read_solids -->
</message>
<message>
<source>This comparison passed</source>
<translation>本项已核对</translation>
<!-- key:read_matches -->
</message>
<message>
<source>Local comparison failed</source>
<translation>本次比对有偏差</translation>
<!-- key:read_mismatch -->
</message>
<message>
<source>{field} · Expected {target} · Measured {actual}</source>
<translation>{field}　要求 {target}　实测 {actual}</translation>
<!-- key:read_deviation -->
</message>
<message>
<source>Show model reply (not verification)</source>
<translation>完整回复（仅供参考）</translation>
<!-- key:read_agent -->
</message>
<message>
<source>Model reply</source>
<translation>模型回复</translation>
<!-- key:read_agent_title -->
</message>
<message>
<source>Some requirements remain unverified. See Checks for details.</source>
<translation>部分要求未能核对。</translation>
<!-- key:read_partial -->
</message>
<message>
<source>Measurements only · no targets compared</source>
<translation>仅测量，未与目标值比对</translation>
<!-- key:read_obs -->
</message>
<message>
<source>Changes since last check</source>
<translation>上次核对后模型已变化</translation>
<!-- key:read_update -->
</message>
<message>
<source>Check your connection or settings before retrying. No reply was confirmed.</source>
<translation>未确认收到完整回复，请检查连接或服务设置后再试。</translation>
<!-- key:request_help -->
</message>
<message>
<source>Compared only the specified values. Other requirements were not checked again.</source>
<translation>本次只比对指定项目，未重新核对其他要求。</translation>
<!-- key:read_only_report -->
</message>
<message>
<source>Could not save the current session. It remains open.</source>
<translation>当前会话未能保存，已保留在面板中。</translation>
<!-- key:session_save_failed -->
</message>
<message>
<source>Feature graph</source>
<translation>特征依赖图</translation>
<!-- key:process_map -->
</message>
<message>
<source>Session usage</source>
<translation>会话用量</translation>
<!-- key:usage_history -->
</message>
<message>
<source>Selected</source>
<translation>选中关联</translation>
<!-- key:view_related -->
</message>
<message>
<source>Highlight</source>
<translation>高亮</translation>
<!-- key:view_highlight -->
</message>
<message>
<source>Zoom to feature</source>
<translation>定位视图</translation>
<!-- key:view_locate -->
</message>
<message>
<source>Find selected geometry</source>
<translation>从选择查找</translation>
<!-- key:view_from_selection -->
</message>
<message>
<source>Clear highlight</source>
<translation>清除高亮</translation>
<!-- key:view_clear -->
</message>
<message>
<source>{count} checks for this selection, listed first.</source>
<translation>当前选择关联 {count} 项，已排在前面。</translation>
<!-- key:view_found -->
</message>
<message>
<source>Clear both the temporary highlight and the selection filter.</source>
<translation>清除临时高亮和选择关联。</translation>
<!-- key:view_clear_tip -->
</message>
<message>
<source>Tool calling is unavailable. Switched to text-based tool requests.</source>
<translation>当前模型不支持工具调用，已改用文本指令。</translation>
<!-- key:chat_mode_fallback -->
</message>
<message>
<source>View checks</source>
<translation>逐项核对</translation>
<!-- key:chat_report -->
</message>
<message>
<source>Modeling notes · Unverified</source>
<translation>建模过程 · 尚未核验</translation>
<!-- key:chat_process -->
</message>
<message>
<source>Work log</source>
<translation>处理过程</translation>
<!-- key:chat_trail -->
</message>
<message>
<source>Scroll to latest message</source>
<translation>跳到最新消息</translation>
<!-- key:chat_latest -->
</message>
<message>
<source>Collapse</source>
<translation>收起</translation>
<!-- key:chat_fold -->
</message>
<message>
<source>Expand</source>
<translation>展开</translation>
<!-- key:chat_unfold -->
</message>
<message>
<source>[Rejected by verification · untrusted model reply]</source>
<translation>【核对未通过 · 以下回复未采纳】</translation>
<!-- key:chat_rejected -->
</message>
<message>
<source>Full reply · {count} progress notes</source>
<translation>完整回复 · {count} 条过程说明</translation>
<!-- key:chat_full_reply -->
</message>
<message>
<source>Edit request</source>
<translation>修改要求</translation>
<!-- key:panel_revise -->
</message>
<message>
<source>What would you like to model?</source>
<translation>想做什么模型？</translation>
<!-- key:panel_start -->
</message>
<message>
<source>Describe its use and shape. You can adjust dimensions after the first draft.</source>
<translation>先说说用途和外形。
尺寸没定，也可以先看初稿。</translation>
<!-- key:panel_start_tip -->
</message>
<message>
<source>Enter to send   Shift+Enter for a new line</source>
<translation>Enter 发送   Shift+Enter 换行</translation>
<!-- key:panel_input_keys -->
</message>
<message>
<source>Add a requirement or correction…</source>
<translation>补充尺寸、位置或其他要求…</translation>
<!-- key:panel_update -->
</message>
<message>
<source>No model created</source>
<translation>已停止，未生成模型</translation>
<!-- key:panel_unpublished -->
</message>
<message>
<source>Session menu</source>
<translation>会话管理</translation>
<!-- key:panel_sessions -->
</message>
<message>
<source>More options</source>
<translation>更多操作</translation>
<!-- key:panel_more -->
</message>
<message>
<source>Precise modeling</source>
<translation>精确建模</translation>
<!-- key:panel_precise -->
</message>
<message>
<source>For open-ended requests, plan and check features before publishing. Leave off to build a draft directly. Dimension checks and protected edits stay active in both modes.</source>
<translation>新建时只描述了大致想法，默认直接生成初稿。勾选后会先规划特征并核对再出图。尺寸核对和受保护的修改始终保留。</translation>
<!-- key:panel_precise_tip -->
</message>
<message>
<source>Precise modeling · Describe a part or edit…</source>
<translation>精确建模 · 描述你想创建或修改的模型…</translation>
<!-- key:panel_precise_input -->
</message>
<message>
<source>‹ Back</source>
<translation>‹ 返回</translation>
<!-- key:panel_back -->
</message>
<message>
<source>View details</source>
<translation>查看详情</translation>
<!-- key:panel_details -->
</message>
<message>
<source>You</source>
<translation>你</translation>
<!-- key:panel_user -->
</message>
<message>
<source>Chat</source>
<translation>对话</translation>
<!-- key:panel_chat -->
</message>
<message>
<source>Checks</source>
<translation>核对</translation>
<!-- key:panel_checks -->
</message>
<message>
<source>Activity</source>
<translation>执行记录</translation>
<!-- key:panel_steps -->
</message>
<message>
<source>Measure</source>
<translation>测量</translation>
<!-- key:panel_meas -->
</message>
<message>
<source>Read the active solid locally. No changes or model request.</source>
<translation>在本机测量当前实体。不会修改模型或调用 AI。</translation>
<!-- key:panel_meas_tip -->
</message>
<message>
<source>Measure dimensions and volume</source>
<translation>测量当前模型的尺寸和体积</translation>
<!-- key:panel_meas_cmd -->
</message>
<message>
<source>Usage</source>
<translation>用量详情</translation>
<!-- key:panel_usage -->
</message>
<message>
<source>No measurements yet</source>
<translation>暂无核对结果</translation>
<!-- key:panel_none -->
</message>
<message>
<source>Open a model or describe a part to start.</source>
<translation>打开文档或输入设计要求即可开始。</translation>
<!-- key:panel_no_doc -->
</message>
<message>
<source>Use Measure for a local reading or send design requirements.</source>
<translation>可在本机测量，或发送设计要求。</translation>
<!-- key:panel_no_evidence -->
</message>
<message>
<source>Previous session · remeasure the current object</source>
<translation>历史记录 · 当前对象需重新测量</translation>
<!-- key:panel_history -->
</message>
<message>
<source>Rev. {n}</source>
<translation>版本 {n}</translation>
<!-- key:panel_rev -->
</message>
<message>
<source>Show request</source>
<translation>查看原始要求</translation>
<!-- key:panel_original -->
</message>
<message>
<source>Original request for these checks</source>
<translation>本次核对对应的要求</translation>
<!-- key:panel_show_request -->
</message>
<message>
<source>Highlighted text lacks coverage. Other gaps may remain.</source>
<translation>标记的文字缺少核对依据，仍可能有其他未确认项。</translation>
<!-- key:panel_request_tip -->
</message>
<message>
<source>Draft clarification</source>
<translation>起草补充说明</translation>
<!-- key:panel_action -->
</message>
<message>
<source>Draft correction</source>
<translation>起草修正要求</translation>
<!-- key:panel_correction -->
</message>
<message>
<source>Adds an editable draft without sending. Your existing text is kept.</source>
<translation>只填入草稿，不会自动发送或覆盖原有输入。</translation>
<!-- key:panel_draft_tip -->
</message>
<message>
<source>Keep the existing model. Before making further changes, clarify which requested checks are still missing.</source>
<translation>保留现有模型，先说明还有哪些要求未能核对，不要改动几何。</translation>
<!-- key:panel_draft_body -->
</message>
<message>
<source>Use the current model as the baseline. Correct only the discrepancies from my previous request and verify the protected dimensions.</source>
<translation>以当前模型为基准，只修正上一轮未通过的项目，并重新核对需要保持不变的尺寸。</translation>
<!-- key:panel_retry_body -->
</message>
<message>
<source>Keep or clear the current draft before inserting a suggestion.</source>
<translation>输入框已有草稿。请先处理草稿，再填入建议。</translation>
<!-- key:panel_draft_busy -->
</message>
<message>
<source>Describe a part or edit…</source>
<translation>描述你想创建或修改的模型…</translation>
<!-- key:panel_input -->
</message>
<message>
<source>No result</source>
<translation>结果未知</translation>
<!-- key:panel_unknown -->
</message>
<message>
<source>Executed</source>
<translation>已执行</translation>
<!-- key:panel_done -->
</message>
<message>
<source>Compared</source>
<translation>已比对</translation>
<!-- key:panel_checked -->
</message>
<message>
<source>Read only</source>
<translation>已测量</translation>
<!-- key:panel_observed -->
</message>
<message>
<source>Failed</source>
<translation>失败</translation>
<!-- key:panel_bad -->
</message>
<message>
<source>Interrupted</source>
<translation>已中断</translation>
<!-- key:panel_cancel -->
</message>
<message>
<source>Running</source>
<translation>进行中</translation>
<!-- key:panel_busy -->
</message>
<message>
<source>No actions recorded yet.</source>
<translation>还没有执行记录。</translation>
<!-- key:panel_ready -->
</message>
<message>
<source>Text request {n}</source>
<translation>文本请求 {n}</translation>
<!-- key:panel_ask -->
</message>
<message>
<source>Extract requirements</source>
<translation>提取设计要求</translation>
<!-- key:panel_extract -->
</message>
<message>
<source>Last {count} actions in this session.</source>
<translation>本会话最近 {count} 条工具记录。</translation>
<!-- key:panel_events -->
</message>
<message>
<source>{n:.1f} s</source>
<translation>{n:.1f} 秒</translation>
<!-- key:panel_sec -->
</message>
<message>
<source>Text {model} · Tools {tools}</source>
<translation>文本请求 {model} · 工具 {tools}</translation>
<!-- key:panel_timing -->
</message>
<message>
<source>Text requests {calls}/{limit} · extractions {extra} · tools {tools}</source>
<translation>文本请求 {calls}/{limit} · 提取 {extra} · 工具调用 {tools}</translation>
<!-- key:panel_calls -->
</message>
<message>
<source>Reported tokens (calls with data / requests)</source>
<translation>服务实报 Token（有记录的请求数 / 总请求数）</translation>
<!-- key:panel_totals -->
</message>
<message>
<source>Input</source>
<translation>输入</translation>
<!-- key:panel_in -->
</message>
<message>
<source>Output</source>
<translation>输出</translation>
<!-- key:panel_out -->
</message>
<message>
<source>Total</source>
<translation>总计</translation>
<!-- key:panel_sum -->
</message>
<message>
<source>Text calls count logical requests. Excludes vision and HTTP retries. Missing usage is not zero. Timings include dispatch and waiting.</source>
<translation>按逻辑文本请求统计，不含视觉请求和 HTTP 重试。缺报不计为零。耗时含调度和等待。</translation>
<!-- key:panel_transport -->
</message>
<message>
<source>Local action · zero model requests</source>
<translation>本地操作 · 0 次模型请求</translation>
<!-- key:panel_local -->
</message>
<message>
<source>Image</source>
<translation>图片</translation>
<!-- key:panel_attach -->
</message>
<message>
<source>Checks incomplete</source>
<translation>本轮未取得完整核对结果。</translation>
<!-- key:panel_no_pass -->
</message>
<message>
<source>This step did not finish</source>
<translation>这一步没有完成</translation>
<!-- key:panel_failure -->
</message>
<message>
<source>Complete the current action before switching sessions.</source>
<translation>请先结束当前操作，再切换会话。</translation>
<!-- key:panel_busy_doc -->
</message>
<message>
<source>Local readings only</source>
<translation>仅测量当前实体</translation>
<!-- key:panel_preview_only -->
</message>
<message>
<source>Tool calls {n}</source>
<translation>工具调用 {n} 次</translation>
<!-- key:panel_tools -->
</message>
<message>
<source>Stop this turn. You can still send a correction with Update.</source>
<translation>停止本轮处理。运行时也可点「追加要求」补充说明。</translation>
<!-- key:panel_stop_hint -->
</message>
<message>
<source>Ready</source>
<translation>就绪</translation>
<!-- key:ready -->
</message>
<message>
<source>Send</source>
<translation>发送</translation>
<!-- key:send -->
</message>
<message>
<source>Update</source>
<translation>追加要求</translation>
<!-- key:send_update -->
</message>
<message>
<source>Stop</source>
<translation>停止</translation>
<!-- key:stop -->
</message>
<message>
<source>Undo</source>
<translation>撤销</translation>
<!-- key:undo -->
</message>
<message>
<source>New</source>
<translation>新建</translation>
<!-- key:new -->
</message>
<message>
<source>Delete</source>
<translation>删除</translation>
<!-- key:delete -->
</message>
<message>
<source>Describe the part you want to design...</source>
<translation>描述你要设计的零件…</translation>
<!-- key:placeholder -->
</message>
<message>
<source>Attach image for vision analysis</source>
<translation>附加图片，供视觉分析</translation>
<!-- key:attach_tip -->
</message>
<message>
<source>Undo last agent operation (restore document snapshot)</source>
<translation>撤销上一次建模（恢复文档快照）</translation>
<!-- key:undo_tip -->
</message>
<message>
<source>Edit parameters and rebuild the model deterministically (no LLM call; previous state stays undoable)</source>
<translation>编辑参数并确定性重建模型（不调用 LLM，之前的状态可以撤销）</translation>
<!-- key:params_tip -->
</message>
<message>
<source>Mark</source>
<translation>标注</translation>
<!-- key:mark -->
</message>
<message>
<source>Insert the selected face or point into the message</source>
<translation>把当前选中的面或点写进输入框</translation>
<!-- key:mark_tip -->
</message>
<message>
<source>Click a face or edge in the 3D view first, then Mark.</source>
<translation>先在三维视图里点一个面或边，再点标注。</translation>
<!-- key:mark_empty -->
</message>
<message>
<source>Delete selected session</source>
<translation>删除选中的会话</translation>
<!-- key:delete_session_tip -->
</message>
<message>
<source>Configure CadAgent API and parameters</source>
<translation>配置 CadAgent 的 API 和参数</translation>
<!-- key:settings_tip -->
</message>
<message>
<source>Named parameters extracted from executed code. They are injected into later turns' context — to change one, tell the Agent the new value.</source>
<translation>从已执行代码里提取的命名参数，会注入后续对话。要改数值，直接告诉 Agent。</translation>
<!-- key:params_label_tip -->
</message>
<message>
<source>Describe a new shape or a change to an open model.</source>
<translation>描述想做的造型，或告诉我怎样修改当前模型。</translation>
<!-- key:welcome -->
</message>
<message>
<source>New chat</source>
<translation>新对话</translation>
<!-- key:current_session -->
</message>
<message>
<source>No summary</source>
<translation>无摘要</translation>
<!-- key:no_summary -->
</message>
<message>
<source>New Session</source>
<translation>新建会话</translation>
<!-- key:new_session_title -->
</message>
<message>
<source>Start a new session? The current conversation is saved and remains in the session list.</source>
<translation>开始新会话？当前对话已保存，仍留在会话列表里。</translation>
<!-- key:new_session_body -->
</message>
<message>
<source>New session started. Describe a part to begin.</source>
<translation>已开始新会话。描述一个零件即可开始。</translation>
<!-- key:new_session_started -->
</message>
<message>
<source>Cannot switch session while the agent is running.</source>
<translation>Agent 正在运行，不能切换会话。</translation>
<!-- key:cannot_switch -->
</message>
<message>
<source>Failed to load session.</source>
<translation>加载会话失败。</translation>
<!-- key:load_failed -->
</message>
<message>
<source>Session loaded | {turns} turns | {msgs} messages</source>
<translation>已加载会话 | {turns} 轮 | {msgs} 条消息</translation>
<!-- key:session_loaded -->
</message>
<message>
<source>Session loaded. History restored.</source>
<translation>会话已加载，历史已恢复。</translation>
<!-- key:history_restored -->
</message>
<message>
<source>Agent is running. Cannot delete session.</source>
<translation>Agent 正在运行，不能删除会话。</translation>
<!-- key:cannot_delete_running -->
</message>
<message>
<source>Delete Session</source>
<translation>删除会话</translation>
<!-- key:delete_title -->
</message>
<message>
<source>Permanently delete this session?

{name}</source>
<translation>永久删除这个会话？

{name}</translation>
<!-- key:delete_body -->
</message>
<message>
<source>Failed to delete session.</source>
<translation>删除会话失败。</translation>
<!-- key:delete_failed -->
</message>
<message>
<source>Session deleted. New session started.</source>
<translation>会话已删除，已开始新会话。</translation>
<!-- key:session_deleted -->
</message>
<message>
<source>Queued — sent to the model at the next step.</source>
<translation>已排队，将在下一步发给模型。</translation>
<!-- key:queued -->
</message>
<message>
<source>Select Image</source>
<translation>选择图片</translation>
<!-- key:select_image -->
</message>
<message>
<source>Images (*.png *.jpg *.jpeg *.bmp);;All Files (*)</source>
<translation>图片 (*.png *.jpg *.jpeg *.bmp);;所有文件 (*)</translation>
<!-- key:image_filter -->
</message>
<message>
<source>Attached image: {name}</source>
<translation>已附加图片：{name}</translation>
<!-- key:attached -->
</message>
<message>
<source>Nothing to undo — no snapshots available.</source>
<translation>没有可撤销的快照。</translation>
<!-- key:nothing_to_undo -->
</message>
<message>
<source>Cannot undo while agent is running.</source>
<translation>Agent 正在运行，不能撤销。</translation>
<!-- key:cannot_undo_running -->
</message>
<message>
<source>Undo successful. {count} snapshot(s) remaining.</source>
<translation>撤销成功。还剩 {count} 个快照。</translation>
<!-- key:undo_ok -->
</message>
<message>
<source>Undo failed: {detail}</source>
<translation>撤销失败：{detail}</translation>
<!-- key:undo_failed -->
</message>
<message>
<source>Cannot rebuild while the agent is running — wait for it to finish.</source>
<translation>Agent 正在运行，请等它结束后再重建。</translation>
<!-- key:cannot_rebuild_running -->
</message>
<message>
<source>Model rebuilt with new parameters. Use Undo to roll back.</source>
<translation>已用新参数重建模型。可以用撤销回退。</translation>
<!-- key:rebuild_ok -->
</message>
<message>
<source>Stopped by user. Partial output above is kept.</source>
<translation>已停止。上面保留了已经收到的内容。</translation>
<!-- key:stopped_by_user -->
</message>
<message>
<source>Compared {fields}</source>
<translation>已核对 {fields}</translation>
<!-- key:tool_checked -->
</message>
<message>
<source>Reading design requirements before modeling…</source>
<translation>正在从原文提取建模要求…</translation>
<!-- key:design_extracting -->
</message>
<message>
<source>Model retained · verification incomplete · {elapsed}</source>
<translation>模型已保留 · 部分要求未确认 · {elapsed}</translation>
<!-- key:status_unverified -->
</message>
<message>
<source>Historical measurements</source>
<translation>历史测量记录</translation>
<!-- key:design_historical -->
</message>
<message>
<source>The change was rolled back to the previous revision.</source>
<translation>修改已回滚，已恢复上一版。</translation>
<!-- key:design_restored -->
</message>
<message>
<source>The current document differs from the previous revision. No changes were made. Specify the target object or start over.</source>
<translation>当前文档与上一版本不一致，未进行修改。请说明目标对象或重新开始。</translation>
<!-- key:design_conflict -->
</message>
<message>
<source>Could not confirm the rollback. Check the model before continuing.</source>
<translation>未能确认模型已恢复，请检查模型后再继续。</translation>
<!-- key:design_restore_failed -->
</message>
<message>
<source>A new request is pending. The earlier conclusion no longer applies.</source>
<translation>有新要求待处理，之前的核对结论已失效。</translation>
<!-- key:design_superseded -->
</message>
<message>
<source>Some requirements remain unverified.</source>
<translation>部分要求未能确认。</translation>
<!-- key:design_unresolved -->
</message>
<message>
<source>Checked {count} geometric requirements.</source>
<translation>已核对 {count} 项几何要求。</translation>
<!-- key:design_measured_complete -->
</message>
<message>
<source>Repeated checks found no new evidence. Retries stopped. See Activity for details.</source>
<translation>重复检查没有取得新证据，已停止重试。详情见执行记录。</translation>
<!-- key:design_stalled -->
</message>
<message>
<source>A candidate was created. Additional checks remain unresolved. See Activity for details.</source>
<translation>已生成候选模型，附加核对未通过。详情见执行记录。</translation>
<!-- key:design_unconfirmed_check -->
</message>
<message>
<source>Local edit unconfirmed. Check the tool result and the current model before continuing.</source>
<translation>本次本地修改未通过完整校验。请核对工具结果和当前模型。</translation>
<!-- key:design_local_unconfirmed -->
</message>
<message>
<source>Some requirements could not be translated into measurable constraints.</source>
<translation>部分要求无法转为可测量的约束。</translation>
<!-- key:gap_unrecognized -->
</message>
<message>
<source>The current measurements cannot establish a unique result.</source>
<translation>现有测量无法确定唯一结果。</translation>
<!-- key:gap_unsupported -->
</message>
<message>
<source>Could not read all required measurements.</source>
<translation>未能读取全部所需测量值。</translation>
<!-- key:gap_unavailable -->
</message>
<message>
<source>The document, request or evidence has changed. Check again.</source>
<translation>文档、请求或测量依据已变化，需重新核对。</translation>
<!-- key:gap_stale -->
</message>
<message>
<source>Measured values differ from the requested values.</source>
<translation>实测结果与要求有偏差。</translation>
<!-- key:gap_mismatch -->
</message>
<message>
<source>Some instructions have no matching check.</source>
<translation>部分指令缺少对应的校验。</translation>
<!-- key:gap_uncovered -->
</message>
<message>
<source>Preservation of the other features is unconfirmed.</source>
<translation>未确认其余特征保持不变。</translation>
<!-- key:gap_unprotected -->
</message>
<message>
<source>The requested change or output is still pending.</source>
<translation>请求的修改或输出尚未完成。</translation>
<!-- key:gap_pending -->
</message>
<message>
<source>A requested comparison is still unresolved.</source>
<translation>仍有未完成的几何比对。</translation>
<!-- key:gap_comparison -->
</message>
<message>
<source>Local parameter edit · no model request</source>
<translation>本地参数修改 · 无需模型请求</translation>
<!-- key:local_command -->
</message>
<message>
<source>Local camera control · no model request</source>
<translation>本地切换视图 · 无需模型请求</translation>
<!-- key:local_view -->
</message>
<message>
<source>View adjusted. Geometry unchanged.</source>
<translation>已调整视图，几何未改变。</translation>
<!-- key:local_view_done -->
</message>
<message>
<source>Local geometry measurement · no model request</source>
<translation>本地几何实测 · 无需模型请求</translation>
<!-- key:local_measure -->
</message>
<message>
<source>CAD tools</source>
<translation>CAD 工具</translation>
<!-- key:model_menu -->
</message>
<message>
<source>Local geometry checks, feature conversion and assembly tools</source>
<translation>在本机验收几何、转换原生特征、创建与校验装配</translation>
<!-- key:model_menu_tip -->
</message>
<message>
<source>Independent geometry check</source>
<translation>独立几何验收</translation>
<!-- key:contract_title -->
</message>
<message>
<source>Review edit</source>
<translation>修改审查</translation>
<!-- key:review_menu -->
</message>
<message>
<source>Export current parameter list…</source>
<translation>导出当前参数清单…</translation>
<!-- key:review_export -->
</message>
<message>
<source>Import proposed values…</source>
<translation>载入参数建议…</translation>
<!-- key:review_import -->
</message>
<message>
<source>Check against final construction…</source>
<translation>按最终建模原文验收…</translation>
<!-- key:review_text -->
</message>
<message>
<source>Check against a JSON specification…</source>
<translation>按 JSON 要求验收…</translation>
<!-- key:review_spec -->
</message>
<message>
<source>Save previous edit report…</source>
<translation>保存上次修改报告…</translation>
<!-- key:review_receipt -->
</message>
<message>
<source>This revision has no reviewed edit report in the current session.</source>
<translation>本次会话中没有对应当前版本的修改报告。</translation>
<!-- key:review_no_receipt -->
</message>
<message>
<source>Edit only changes in a copy of this JSON file. The export contains the original parameter values.</source>
<translation>在 JSON 副本中仅填写 changes 字段。清单记录的是修改前的参数。</translation>
<!-- key:review_template -->
</message>
<message>
<source>Save to a new JSON file…</source>
<translation>另存为新的 JSON 文件…</translation>
<!-- key:review_save -->
</message>
<message>
<source>Unsaved manual values remain. Restore them before importing a different proposal.</source>
<translation>表格中有尚未应用的手动修改。请先还原，再载入其他建议。</translation>
<!-- key:review_existing -->
</message>
<message>
<source>Invalid proposal. Supply only new values for existing parameters in changes.</source>
<translation>参数建议无效。请仅在 changes 中填写已有参数的新数值。</translation>
<!-- key:review_bad -->
</message>
<message>
<source>The document, version or parameter list differs. Export a fresh copy for this version.</source>
<translation>文档、版本或参数清单不一致，请重新导出当前版本。</translation>
<!-- key:review_stale -->
</message>
<message>
<source>Review the 3D difference before applying. No independent checks selected.</source>
<translation>应用前请预览三维差异。尚未指定独立验收条件。</translation>
<!-- key:review_required -->
</message>
<message>
<source>{source} · Preview to check the proposed change against the original solid.</source>
<translation>{source} · 请预览三维差异，按原实体核对修改。</translation>
<!-- key:review_goal -->
</message>
<message>
<source>Preview matched. Only declared checks apply.</source>
<translation>预览符合所列要求。结论仅覆盖这些条件。</translation>
<!-- key:review_scope -->
</message>
<message>
<source>The model is unchanged. Correct the proposal or the acceptance conditions.</source>
<translation>模型未修改，请检查参数建议与验收条件。</translation>
<!-- key:review_off -->
</message>
<message>
<source>Reviewing a draft · No changes applied</source>
<translation>正在审查候选 · 尚未应用修改</translation>
<!-- key:review_draft -->
</message>
<message>
<source>Only the displayed geometry will be applied. No independent checks selected.</source>
<translation>仅对照当前预览，未指定独立验收条件。</translation>
<!-- key:review_visual -->
</message>
<message>
<source>Apply reviewed edit</source>
<translation>应用已审查修改</translation>
<!-- key:review_apply -->
</message>
<message>
<source>Matched the preview and {count} declared checks. Added {add} mm³, removed {remove} mm³. Undo is available.</source>
<translation>实际实体与预览一致，所列 {count} 项实测符合。新增 {add} mm³，移除 {remove} mm³。可撤销。</translation>
<!-- key:review_done -->
</message>
<message>
<source>Matched the preview. Added {add} mm³, removed {remove} mm³. No independent checks. Undo is available.</source>
<translation>实际实体与预览一致。新增 {add} mm³，移除 {remove} mm³。未指定独立验收条件，可撤销。</translation>
<!-- key:review_done_preview -->
</message>
<message>
<source>Through</source>
<translation>贯穿</translation>
<!-- key:contract_through -->
</message>
<message>
<source>Blind</source>
<translation>盲孔</translation>
<!-- key:contract_blind -->
</message>
<message>
<source>Depth {n} mm</source>
<translation>深 {n} mm</translation>
<!-- key:contract_depth -->
</message>
<message>
<source>Reload valid input or reopen the parameter dialog.</source>
<translation>请重新载入有效输入或重新打开参数窗口。</translation>
<!-- key:review_retry -->
</message>
<message>
<source>Checking the solid in a separate local process…</source>
<translation>正在独立进程中核对实体…</translation>
<!-- key:contract_running -->
</message>
<message>
<source>Cancel check</source>
<translation>取消验收</translation>
<!-- key:contract_cancel -->
</message>
<message>
<source>Check cancelled. No result was accepted.</source>
<translation>验收已取消，未采纳结果。</translation>
<!-- key:contract_cancelled -->
</message>
<message>
<source>The local geometry check timed out and was stopped.</source>
<translation>本机几何核对超时，已停止验收。</translation>
<!-- key:contract_timeout -->
</message>
<message>
<source>The separate FreeCAD Python interpreter or checker is unavailable.</source>
<translation>未找到独立的 FreeCAD Python 解释器或验收程序。</translation>
<!-- key:contract_kernel_unavailable -->
</message>
<message>
<source>Open a recomputed document and select one whole solid object in the tree. Finish any active edit first.</source>
<translation>请先结束编辑并重算文档。在模型树中选择一个完整的实体对象。</translation>
<!-- key:contract_select -->
</message>
<message>
<source>The output has changed. Reopen the check for the current object.</source>
<translation>文档、实体或选中对象已变化。请重新打开验收窗口。</translation>
<!-- key:contract_changed -->
</message>
<message>
<source>Load checks or reference…</source>
<translation>载入要求或参照体…</translation>
<!-- key:contract_load -->
</message>
<message>
<source>Check construction text…</source>
<translation>输入建模原文…</translation>
<!-- key:contract_text -->
</message>
<message>
<source>Paste a fully specified construction in Chinese. This stays on this computer.</source>
<translation>粘贴含完整尺寸和定位的中文建模要求。仅在本机解析。</translation>
<!-- key:contract_prompt -->
</message>
<message>
<source>Select the BREP from before the change</source>
<translation>选择修改前的 BREP 实体</translation>
<!-- key:contract_before -->
</message>
<message>
<source>Export BREP…</source>
<translation>导出实体 BREP…</translation>
<!-- key:contract_export -->
</message>
<message>
<source>Save JSON report…</source>
<translation>保存报告 JSON…</translation>
<!-- key:contract_save -->
</message>
<message>
<source>Close</source>
<translation>关闭</translation>
<!-- key:contract_close -->
</message>
<message>
<source>World bounds   {lo} → {hi} mm</source>
<translation>世界坐标范围   {lo} → {hi} mm</translation>
<!-- key:contract_bounds -->
</message>
<message>
<source>{count} solid(s)   ·   {size} mm   ·   {volume} mm³</source>
<translation>{count} 个实体   ·   {size} mm   ·   {volume} mm³</translation>
<!-- key:contract_info -->
</message>
<message>
<source>Choose an independent source</source>
<translation>选择验收依据</translation>
<!-- key:contract_intro -->
</message>
<message>
<source>Load a JSON specification or a reference BREP in the same world coordinates. To check a precise construction, paste the original request. Only the declared conditions are tested.</source>
<translation>载入验收要求 JSON，或选择相同世界坐标下的参考 BREP。也可以粘贴完整的建模原文。仅检查明确列出的条件。</translation>
<!-- key:contract_help -->
</message>
<message>
<source>Declared checks passed</source>
<translation>已声明项符合</translation>
<!-- key:contract_verified -->
</message>
<message>
<source>Measured discrepancy</source>
<translation>实测不符</translation>
<!-- key:contract_mismatch -->
</message>
<message>
<source>Unconfirmed</source>
<translation>无法确认</translation>
<!-- key:contract_unconfirmed -->
</message>
<message>
<source>JSON specification</source>
<translation>验收要求 JSON</translation>
<!-- key:contract_spec -->
</message>
<message>
<source>Construction text</source>
<translation>建模原文</translation>
<!-- key:contract_request -->
</message>
<message>
<source>Reference material</source>
<translation>参照体材料分布</translation>
<!-- key:contract_reference -->
</message>
<message>
<source>Permitted change</source>
<translation>允许修改范围</translation>
<!-- key:contract_change -->
</message>
<message>
<source>Largest missing region, bounds {lo} → {hi} mm</source>
<translation>最大缺料区边界  {lo} → {hi} mm</translation>
<!-- key:contract_missing -->
</message>
<message>
<source>Largest extra region, bounds {lo} → {hi} mm</source>
<translation>最大多料区边界  {lo} → {hi} mm</translation>
<!-- key:contract_extra -->
</message>
<message>
<source>Largest addition, bounds {lo} → {hi} mm</source>
<translation>最大新增区边界  {lo} → {hi} mm</translation>
<!-- key:contract_added -->
</message>
<message>
<source>Largest removal, bounds {lo} → {hi} mm</source>
<translation>最大移除区边界  {lo} → {hi} mm</translation>
<!-- key:contract_removed -->
</message>
<message>
<source>Added {add} mm³, removed {remove} mm³</source>
<translation>新增 {add} mm³，移除 {remove} mm³</translation>
<!-- key:contract_delta -->
</message>
<message>
<source>Missing {missing} mm³, extra {extra} mm³. Expected {count} solid(s).</source>
<translation>缺料 {missing} mm³，多料 {extra} mm³。预期 {count} 个实体。</translation>
<!-- key:contract_diff -->
</message>
<message>
<source>Material changed outside the permitted regions.</source>
<translation>允许范围外的材料发生了变化。</translation>
<!-- key:contract_outside -->
</message>
<message>
<source>Affected addition, bounds {lo} → {hi} mm</source>
<translation>涉及的增材区边界  {lo} → {hi} mm</translation>
<!-- key:contract_component_added -->
</message>
<message>
<source>Affected removal, bounds {lo} → {hi} mm</source>
<translation>涉及的减材区边界  {lo} → {hi} mm</translation>
<!-- key:contract_component_removed -->
</message>
<message>
<source>This is the current export. Choose an independent reference.</source>
<translation>这是当前实体的导出文件，请使用独立参照。</translation>
<!-- key:contract_self -->
</message>
<message>
<source>The full request could not be resolved. Provide explicit checks in JSON.</source>
<translation>未能完整解析建模要求。可改用 JSON 明确列出验收条件。</translation>
<!-- key:contract_bad_request -->
</message>
<message>
<source>Unable to verify. Check the local input, its format and the geometry.</source>
<translation>请核对本地文件、格式与实体有效性。</translation>
<!-- key:contract_bad_file -->
</message>
<message>
<source>Save failed. Choose a new local file with the required extension.</source>
<translation>保存失败，请选择扩展名正确且未使用的本地文件名。</translation>
<!-- key:contract_save_error -->
</message>
<message>
<source>Saved locally</source>
<translation>已保存到本机</translation>
<!-- key:contract_saved -->
</message>
<message>
<source>Only listed checks apply. Strength and manufacturing remain unassessed.</source>
<translation>结论仅覆盖所列条件，未评估强度与制造工艺。</translation>
<!-- key:contract_scope -->
</message>
<message>
<source>Create native feature copy</source>
<translation>转为原生特征副本</translation>
<!-- key:make_native -->
</message>
<message>
<source>Verify native features</source>
<translation>校验原生特征</translation>
<!-- key:check_native -->
</message>
<message>
<source>Create editable graph copy</source>
<translation>转为可编辑特征图副本</translation>
<!-- key:make_graph -->
</message>
<message>
<source>New linked assembly…</source>
<translation>新建链接装配…</translation>
<!-- key:make_assembly -->
</message>
<message>
<source>Verify assembly</source>
<translation>校验装配</translation>
<!-- key:check_assembly -->
</message>
<message>
<source>Update assembly constraints</source>
<translation>更新装配约束</translation>
<!-- key:refresh_assembly -->
</message>
<message>
<source>Save linked assembly copy…</source>
<translation>另存链接装配副本…</translation>
<!-- key:assembly_copy -->
</message>
<message>
<source>Select a folder for a new assembly subfolder. Source files stay in place.</source>
<translation>选择新建装配子目录的位置，源零件文件保留在原处</translation>
<!-- key:assembly_directory -->
</message>
<message>
<source>Activate a CadAgent linked assembly first.</source>
<translation>请先激活 CadAgent 创建的链接装配。</translation>
<!-- key:assembly_select -->
</message>
<message>
<source>Saved {path} with rebased links. When moving the assembly, preserve relative paths to all source files.</source>
<translation>已另存至 {path}，重新计算了链接路径。迁移装配时，请一同迁移源零件文件并保留相对目录结构。</translation>
<!-- key:assembly_copied -->
</message>
<message>
<source>Native feature tools · no model request</source>
<translation>本地原生特征 · 无需模型请求</translation>
<!-- key:local_native -->
</message>
<message>
<source>Assembly tools · no model request</source>
<translation>本地装配 · 无需模型请求</translation>
<!-- key:local_assembly -->
</message>
<message>
<source>Use /native, /native verify, /graph, /assembly, /assembly verify or /assembly update.</source>
<translation>可用命令为 /native、/native verify、/graph、/assembly、/assembly verify 或 /assembly update。</translation>
<!-- key:model_syntax -->
</message>
<message>
<source>Finish the current FreeCAD edit first.</source>
<translation>请先结束 FreeCAD 中尚未完成的编辑。</translation>
<!-- key:model_edit_active -->
</message>
<message>
<source>The model was created. Use Fit all in the new view.</source>
<translation>模型已生成，请在新视图中点「适合视图」。</translation>
<!-- key:model_fit_failed -->
</message>
<message>
<source>Rebuilt {count} graph nodes. Native and computed solids agree. Volume {volume} mm³.</source>
<translation>已重建 {count} 个图节点，原生实体与重建实体一致。实测体积为 {volume} mm³。</translation>
<!-- key:native_check_ok -->
</message>
<message>
<source>Created and verified {name} in a new document. Edit the variable set or sketch and feature dimensions. Run /native verify after recomputing.</source>
<translation>已新建并核验 {name}，保留原图。可在变量集、草图或特征中编辑尺寸。重新计算后，用 /native verify 核对。</translation>
<!-- key:native_ok -->
</message>
<message>
<source>Created and verified {name}. Use Parameters to edit its graph. The native model is unchanged.</source>
<translation>已新建并核验 {name}，可用「参数」编辑特征图。原生文档保持不变。</translation>
<!-- key:graph_ok -->
</message>
<message>
<source>Verified {count} links and {mates} rigid mates. Maximum position error {error} mm.</source>
<translation>已核验 {count} 个链接及 {mates} 个刚性约束，最大位置误差为 {error} mm。</translation>
<!-- key:assembly_check_ok -->
</message>
<message>
<source>Checked {checked} pairs for interference above 0.000001 mm³. Found {overlaps} overlaps. Unchecked pairs remaining {pending}.</source>
<translation>已检查 {checked} 对零件。{overlaps} 对的重叠体积超过 0.000001 mm³，另有 {pending} 对未确认。</translation>
<!-- key:assembly_interference -->
</message>
<message>
<source>Updated the open assembly. Save to keep changes. Use /assembly verify for interference.</source>
<translation>已更新当前装配。请保存以保留更改。可用 /assembly verify 检查干涉。</translation>
<!-- key:assembly_save -->
</message>
<message>
<source>Cancelled. No assembly was created.</source>
<translation>已取消，未创建装配。</translation>
<!-- key:assembly_cancelled -->
</message>
<message>
<source>Created {name} with {count} verified links. Saved to {path}. Interference was not checked.</source>
<translation>已新建 {name}，核验了 {count} 个链接并保存至 {path}。未检查干涉。</translation>
<!-- key:assembly_ok -->
</message>
<message>
<source>Select saved solids. XYZ is in the world or parent frame. Mates use the centroid of a unique planar face. The new file keeps links to the sources.</source>
<translation>选择已保存的实体。XYZ 使用世界或上级坐标系，配合点取唯一匹配平面的面积重心。新文件会保留对源文件的链接。</translation>
<!-- key:assembly_hint -->
</message>
<message>
<source>Open and save a solid part before assembling it.</source>
<translation>请先打开并保存含实体的零件文档。</translation>
<!-- key:assembly_missing -->
</message>
<message>
<source>Assembly name</source>
<translation>装配名称</translation>
<!-- key:assembly_name -->
</message>
<message>
<source>Add</source>
<translation>添加</translation>
<!-- key:assembly_add -->
</message>
<message>
<source>Remove</source>
<translation>移除</translation>
<!-- key:assembly_remove -->
</message>
<message>
<source>Source solid</source>
<translation>源实体</translation>
<!-- key:assembly_source -->
</message>
<message>
<source>Relative to</source>
<translation>相对基准</translation>
<!-- key:assembly_parent -->
</message>
<message>
<source>Member anchor</source>
<translation>本件配合点</translation>
<!-- key:assembly_from -->
</message>
<message>
<source>Parent anchor</source>
<translation>上级配合点</translation>
<!-- key:assembly_at -->
</message>
<message>
<source>Source document origin</source>
<translation>源文档原点</translation>
<!-- key:assembly_origin -->
</message>
<message>
<source>Planar face with normal {axis}</source>
<translation>法向为 {axis} 的平面</translation>
<!-- key:assembly_face -->
</message>
<message>
<source>Euler angles</source>
<translation>指定欧拉角</translation>
<!-- key:assembly_manual -->
</message>
<message>
<source>Opposite normals</source>
<translation>法向相对</translation>
<!-- key:assembly_opposed -->
</message>
<message>
<source>Same normal</source>
<translation>法向同向</translation>
<!-- key:assembly_parallel -->
</message>
<message>
<source>World coordinates</source>
<translation>世界坐标</translation>
<!-- key:assembly_world -->
</message>
<message>
<source>Orientation</source>
<translation>方向</translation>
<!-- key:assembly_rotation -->
</message>
<message>
<source>Offset (mm)</source>
<translation>偏移 (mm)</translation>
<!-- key:assembly_position -->
</message>
<message>
<source>Yaw, pitch, roll (°)</source>
<translation>依次绕轴旋转 (°)</translation>
<!-- key:assembly_angles -->
</message>
<message>
<source>Twist about parent normal (°)</source>
<translation>绕上级法向旋转 (°)</translation>
<!-- key:assembly_twist -->
</message>
<message>
<source>Create and save a copy</source>
<translation>新建并保存装配</translation>
<!-- key:assembly_create -->
</message>
<message>
<source>Detach child members before removing this parent.</source>
<translation>请先解除下级零件的引用，再移除此零件。</translation>
<!-- key:assembly_in_use -->
</message>
<message>
<source>Select both planar faces to align their normals.</source>
<translation>对齐法向时需同时选择两个平面。</translation>
<!-- key:assembly_need_faces -->
</message>
<message>
<source>Edit the variable set, driving sketch dimensions or feature lengths. Use /graph for a new editable graph.</source>
<translation>请在变量集、草图驱动尺寸或特征属性中修改参数。可用 /graph 生成新的可编辑特征图。</translation>
<!-- key:native_inputs -->
</message>
<message>
<source>Use the CAD tools menu to verify or refresh the constraints in this assembly.</source>
<translation>请通过「CAD 工具」菜单校验或更新当前装配约束。</translation>
<!-- key:assembly_inputs -->
</message>
<message>
<source>Build from explicit dimensions and check the result</source>
<translation>按明确尺寸建模并核对实体</translation>
<!-- key:local_construction -->
</message>
<message>
<source>Local · 0 model requests</source>
<translation>本地执行 · 0 次模型请求</translation>
<!-- key:local_usage -->
</message>
<message>
<source>Set one field with a number in the plan's units, e.g. /feature drill.radius=4 or /feature base.size[0]=80. Use /edit for named parameters.</source>
<translation>按特征图的单位为单个字段填写数值，例如 /feature drill.radius=4 或 /feature base.size[0]=80。按参数名修改请用 /edit。</translation>
<!-- key:local_feature_syntax -->
</message>
<message>
<source>This parameter also controls other fields. To change them together, use /edit with the parameter name in Parameters.</source>
<translation>这个参数还控制其他字段。如需一起修改，请用 /edit 指定 「参数」中的参数名。</translation>
<!-- key:local_feature_shared -->
</message>
<message>
<source>This field is constant or depends on several parameters. Check the plan and use /edit to change a named parameter.</source>
<translation>该字段为常量或受多个参数控制。请核对特征图，再用 /edit 指定要修改的参数。</translation>
<!-- key:local_feature_unbound -->
</message>
<message>
<source>The plan cannot use this field value. Check the dimension and its dependencies, or use /edit for named parameters.</source>
<translation>特征图无法使用这个字段值。请核对尺寸和依赖关系，或用 /edit 按参数名修改。</translation>
<!-- key:local_feature_invalid -->
</message>
<message>
<source>Another task is running. This local instruction was not sent. Submit it again when ready.</source>
<translation>已有任务正在运行。这条本地指令未发送，请在任务结束后重新提交。</translation>
<!-- key:local_busy -->
</message>
<message>
<source>Local action failed. {detail}</source>
<translation>本地执行失败。{detail}</translation>
<!-- key:local_failed -->
</message>
<message>
<source>Open a document and activate its 3D view first.</source>
<translation>请先打开文档并激活三维视图。</translation>
<!-- key:local_no_document -->
</message>
<message>
<source>The active document and the target no longer match. Check the active tab.</source>
<translation>活动文档与目标不一致，请核对当前标签页。</translation>
<!-- key:local_target_changed -->
</message>
<message>
<source>Unknown parameter names on the active model: {names}. Check spelling and case in Parameters.</source>
<translation>活动模型中没有参数 {names}。请在「参数」中核对拼写与大小写。</translation>
<!-- key:local_unknown -->
</message>
<message>
<source>Use raw numeric values without units for named parameters. You can add optional world bounds, e.g. /edit d=8; edit bounds (-5,-5,0) to (5,5,12) mm.</source>
<translation>请用「参数」中的参数名和不带单位的数值赋值。可在末尾指定世界坐标范围，例如 /edit d=8；修改范围 (-5,-5,0) 到 (5,5,12) mm。</translation>
<!-- key:local_syntax -->
</message>
<message>
<source>Which width or reference should stay fixed? I left the design unchanged.</source>
<translation>需要一个调整基准。请指定以哪一处为准，或给出目标宽度和要固定的边。原模型未改动。</translation>
<!-- key:section_anchor -->
</message>
<message>
<source>I could not isolate the requested section. Specify the axis and cut to change. No edit made.</source>
<translation>还不能确定允许改动的范围。请说明要改哪一处、沿哪个方向。原模型未改动。</translation>
<!-- key:section_scope -->
</message>
<message>
<source>I could not isolate a parameter that preserves the other geometry. No edit made.</source>
<translation>未找到能单独调整这处截面并保留其余几何的参数。原模型未改动。</translation>
<!-- key:section_driver -->
</message>
<message>
<source>The measured section already meets this condition. No edit made.</source>
<translation>实测截面已满足这项要求，原模型未改动。</translation>
<!-- key:section_satisfied -->
</message>
<message>
<source>A bounded edit requires an active parameterized feature plan and an explicit edit request.</source>
<translation>局部修改需要活动的参数化特征图和明确的修改要求。请先核对活动对象与参数。</translation>
<!-- key:local_requires_plan -->
</message>
<message>
<source>The edit boundary changed during the turn. Check the current model and resubmit the complete request and bounds.</source>
<translation>局部修改过程中收到补充输入，已停止继续修改。请核对当前模型，并重新提交完整要求与修改范围。</translation>
<!-- key:local_restate -->
</message>
<message>
<source>Text requests this turn {calls} (including {extra} extractions). Reported total {total} tokens across {reported} requests. Excludes vision and HTTP retries.</source>
<translation>本轮文本请求 {calls} 次，含约束提取 {extra} 次。服务返回了 {reported} 次用量，合计 {total} token。未计视觉请求和 HTTP 重试。</translation>
<!-- key:turn_usage -->
</message>
<message>
<source>Last input estimate {estimate:,} tokens
Tools {tools:,} · System {system:,} · History {history:,} · Current turn {current:,}</source>
<translation>最近一次输入估算 {estimate:,} token
工具定义 {tools:,} · 系统提示 {system:,} · 历史消息 {history:,} · 当前轮次 {current:,}</translation>
<!-- key:turn_layers -->
</message>
<message>
<source>The current request and required context exceed the input budget. No further request was sent. Shorten the input or start a new session.</source>
<translation>当前要求及必要上下文超出输入预算，已停止发送。请缩短输入或新建会话。</translation>
<!-- key:context_limit -->
</message>
<message>
<source>The text request limit for this turn was reached. Check the current geometry and any unverified items.</source>
<translation>本轮已达文本请求上限。请核对当前几何及尚未确认的项目。</translation>
<!-- key:request_limit -->
</message>
<message>
<source>The measured result differs from the request.</source>
<translation>实测结果与要求有偏差。</translation>
<!-- key:design_discrepancy -->
</message>
<message>
<source>Read only, no comparison to target values</source>
<translation>只读结果，未核对目标值</translation>
<!-- key:tool_observed -->
</message>
<message>
<source>The model comparison failed or remains incomplete.</source>
<translation>当前模型校验未通过或未完成。</translation>
<!-- key:verification_incomplete -->
</message>
<message>
<source>Checked only the supplied constraints on {target} ({fields}).</source>
<translation>仅核对了 {target} 的指定约束（{fields}）。</translation>
<!-- key:verification_checked -->
</message>
<message>
<source>No target values checked on the current model. Execution and printed values cannot certify dimensions.</source>
<translation>本轮未对当前模型核对目标值。执行成功和打印输出不能证明尺寸符合要求。</translation>
<!-- key:verification_unchecked -->
</message>
<message>
<source>Requirement checks</source>
<translation>逐项核对</translation>
<!-- key:design_title -->
</message>
<message>
<source>AI design assumptions</source>
<translation>AI 设计假设</translation>
<!-- key:intent_description -->
</message>
<message>
<source>Measurement locations and operations</source>
<translation>测点与建模记录</translation>
<!-- key:intent_technical -->
</message>
<message>
<source>Draft ready for review</source>
<translation>初稿待确认</translation>
<!-- key:intent_draft -->
</message>
<message>
<source>Tell me which dimensions or shapes to change.</source>
<translation>初稿已生成。你可以继续调整尺寸或造型。</translation>
<!-- key:intent_invite -->
</message>
<message>
<source>Design notes</source>
<translation>方案说明</translation>
<!-- key:intent_notes -->
</message>
<message>
<source>Size  {size} mm</source>
<translation>外形 {size} mm</translation>
<!-- key:intent_observed_size -->
</message>
<message>
<source>Solids  {count}</source>
<translation>{count} 个实体</translation>
<!-- key:intent_body_count -->
</message>
<message>
<source>Below the opening  {size} mm of material on the test line</source>
<translation>凹腔底部此处余料 {size} mm</translation>
<!-- key:intent_base_stock -->
</message>
<message>
<source>Behind the opening  {size} mm of material on the test line</source>
<translation>凹腔背面此处余料 {size} mm</translation>
<!-- key:intent_rear_stock -->
</message>
<message>
<source>Clear along {axis} at the test point</source>
<translation>通道在测点处沿 {axis} 方向贯通</translation>
<!-- key:intent_clear_section -->
</message>
<message>
<source>Elapsed  {elapsed}</source>
<translation>已用时  {elapsed}</translation>
<!-- key:chat_elapsed -->
</message>
<message>
<source>The model service did not return a usable reply. Please try again.</source>
<translation>模型服务没有返回可用的回复，请稍后重试。</translation>
<!-- key:chat_service_error -->
</message>
<message>
<source>The reply was cut short or could not be read. Please try again.</source>
<translation>回复不完整或无法读取，请重试。</translation>
<!-- key:chat_incomplete -->
</message>
<message>
<source>The model service took too long to reply. Please try again.</source>
<translation>等待模型回复超时，请重试。</translation>
<!-- key:chat_timeout -->
</message>
<message>
<source>The model service is busy or its usage limit was reached. Please try later.</source>
<translation>模型服务繁忙或用量已达上限，请稍后重试。</translation>
<!-- key:chat_busy -->
</message>
<message>
<source>The model service denied access. Check your model settings and permissions.</source>
<translation>模型服务拒绝了请求，请检查模型设置和访问权限。</translation>
<!-- key:chat_denied -->
</message>
<message>
<source>This step was interrupted. Check the model before continuing.</source>
<translation>这一步意外中断，请先检查当前模型。</translation>
<!-- key:chat_internal_error -->
</message>
<message>
<source>The feature plan fixed these locations before construction. Measurements test the listed geometry. Intended use and appearance still need review.</source>
<translation>测点在建模前确定。测量只覆盖列出的几何关系，用途和造型仍需确认。</translation>
<!-- key:intent_graph_checks -->
</message>
<message>
<source>Created. {count} checks measured. Review assumptions.</source>
<translation>已生成，实测 {count} 项。请确认假设。</translation>
<!-- key:intent_measured -->
</message>
<message>
<source>These checks cover the listed locations only. Unspecified choices need your review.</source>
<translation>仅核对下列位置与关系。用户未明确的设计选择仍需确认。</translation>
<!-- key:intent_scope -->
</message>
<message>
<source>Recognized user requirements</source>
<translation>已识别的用户明确要求</translation>
<!-- key:intent_sources -->
</message>
<message>
<source>The proposed spatial checks conflict</source>
<translation>方案中的空间条件互相冲突</translation>
<!-- key:intent_conflicting -->
</message>
<message>
<source>The proposal omitted a requested spatial relationship</source>
<translation>方案遗漏了用户要求的空间关系</translation>
<!-- key:intent_relation_missing -->
</message>
<message>
<source>Invalid design brief</source>
<translation>设计方案的字段或数值无效</translation>
<!-- key:intent_format -->
</message>
<message>
<source>Proposed checks conflict with explicit dimensions</source>
<translation>方案检查与明确尺寸冲突</translation>
<!-- key:intent_reference_conflict -->
</message>
<message>
<source>Reference calculated from the request. No model has been built.</source>
<translation>以下参考值由请求中的尺寸计算得出，尚未建模。</translation>
<!-- key:intent_reference_only -->
</message>
<message>
<source>Proposed checks exceed design bounds</source>
<translation>检查范围超出了方案外形</translation>
<!-- key:intent_outside_plan -->
</message>
<message>
<source>The plan was rejected before building. These coordinates are proposed inputs.</source>
<translation>方案在建模前被拒。下列数值来自 AI 方案，尚无实体测量结果。</translation>
<!-- key:intent_not_built -->
</message>
<message>
<source>Allowed center range</source>
<translation>球心允许范围</translation>
<!-- key:intent_allowed -->
</message>
<message>
<source>Unpublished candidate</source>
<translation>未发布的候选结果</translation>
<!-- key:intent_candidate -->
</message>
<message>
<source>Document measurements</source>
<translation>文档实测</translation>
<!-- key:intent_live -->
</message>
<message>
<source>No measured candidate</source>
<translation>尚无实测结果</translation>
<!-- key:intent_pending -->
</message>
<message>
<source>Auto point</source>
<translation>自动选点</translation>
<!-- key:intent_sample -->
</message>
<message>
<source>{source} #{index} · Still empty within cut, XYZ {size} mm · Minimum {origin} mm</source>
<translation>{source} #{index} · 切除区内仍为空的范围 XYZ {size} mm · 起点 {origin} mm</translation>
<!-- key:intent_cut_section -->
</message>
<message>
<source>{source} #{index} · Removed {removed} mm³ · Refilled {volume} mm³</source>
<translation>{source} #{index} · 切除 {removed} mm³ · 回填 {volume} mm³</translation>
<!-- key:intent_protected_cut -->
</message>
<message>
<source>Later material occupies {volume} mm³ of the region removed by {source}. Review this overlap.</source>
<translation>后续特征在 {source} 的原切除区内回填了 {volume} mm³，请核对设计意图。</translation>
<!-- key:intent_refill -->
</message>
<message>
<source>Straight exits</source>
<translation>直通方向</translation>
<!-- key:intent_exits -->
</message>
<message>
<source>Could not identify a unique interior point before modeling</source>
<translation>建模前未能确定可靠的内部测量点</translation>
<!-- key:intent_unlocated -->
</message>
<message>
<source>The plan places material at a requested air point. Check the placement.</source>
<translation>方案预计在指定的空区位置留有材料，需核对特征位置。</translation>
<!-- key:intent_anchor_conflict -->
</message>
<message>
<source>Local correction</source>
<translation>局部修复</translation>
<!-- key:intent_repair -->
</message>
<message>
<source>Solid count</source>
<translation>实体数</translation>
<!-- key:intent_solids -->
</message>
<message>
<source>World bounds</source>
<translation>世界坐标范围</translation>
<!-- key:intent_bounds -->
</message>
<message>
<source>Directional sections</source>
<translation>方向截线</translation>
<!-- key:intent_sections -->
</message>
<message>
<source>Material crossed</source>
<translation>穿过材料总长</translation>
<!-- key:intent_crossed -->
</message>
<message>
<source>Clear</source>
<translation>畅通</translation>
<!-- key:intent_clear -->
</message>
<message>
<source>Mismatched directions</source>
<translation>偏差方向</translation>
<!-- key:intent_conflicts -->
</message>
<message>
<source>Material</source>
<translation>保留材料</translation>
<!-- key:intent_filled -->
</message>
<message>
<source>Empty region</source>
<translation>留空区域</translation>
<!-- key:intent_void -->
</message>
<message>
<source>Opening</source>
<translation>开口</translation>
<!-- key:intent_opening -->
</message>
<message>
<source>Enclosed void</source>
<translation>封闭空腔</translation>
<!-- key:intent_sealed_void -->
</message>
<message>
<source>Air connected to the exterior</source>
<translation>空区与外界连通</translation>
<!-- key:intent_open_void -->
</message>
<message>
<source>Continuous material</source>
<translation>连续材料</translation>
<!-- key:intent_material_path -->
</message>
<message>
<source>Straight clearance</source>
<translation>直线净空</translation>
<!-- key:intent_clear_path -->
</message>
<message>
<source>Minimum distance to surface</source>
<translation>最小表面距离</translation>
<!-- key:intent_path_material -->
</message>
<message>
<source>Material crossing the path</source>
<translation>路径上穿过的材料段</translation>
<!-- key:intent_material_span -->
</message>
<message>
<source>Gap in the material path</source>
<translation>材料路径中的空缺段</translation>
<!-- key:intent_void_span -->
</message>
<message>
<source>The plan obstructs an extra straight opening. Check whether it is required.</source>
<translation>方案预判额外的直线开口被挡住，请核对是否需要直通</translation>
<!-- key:intent_route_conflict -->
</message>
<message>
<source>Segment length</source>
<translation>线段长</translation>
<!-- key:intent_segment -->
</message>
<message>
<source>with rear material</source>
<translation>反向留料</translation>
<!-- key:intent_backed -->
</message>
<message>
<source>Check locations were selected from the user-defined reference solid before modeling.</source>
<translation>测量点在建模前取自用户尺寸确定的参考实体。</translation>
<!-- key:intent_reference_points -->
</message>
<message>
<source>The plan appears open. Check the seal assumption before building.</source>
<translation>方案预判存在出口，请在建模前核对密闭假设</translation>
<!-- key:intent_predicted_open -->
</message>
<message>
<source>The back and sides cannot be attributed to one solid</source>
<translation>无法确认底和侧壁属于同一实体</translation>
<!-- key:intent_disjoint_walls -->
</message>
<message>
<source>Rear material length</source>
<translation>反向截线材料总长</translation>
<!-- key:intent_rear -->
</message>
<message>
<source>Lateral material lengths</source>
<translation>侧向截线材料总长</translation>
<!-- key:intent_lateral -->
</message>
<message>
<source>Same solid</source>
<translation>同一实体</translation>
<!-- key:intent_connected -->
</message>
<message>
<source>Separate solids</source>
<translation>分离实体</translation>
<!-- key:intent_separated -->
</message>
<message>
<source>Gap</source>
<translation>净距</translation>
<!-- key:intent_gap -->
</message>
<message>
<source>Path clearance radius</source>
<translation>通路净空半径</translation>
<!-- key:intent_path -->
</message>
<message>
<source>Boundary distance</source>
<translation>距边界</translation>
<!-- key:intent_clearance -->
</message>
<message>
<source>Missing wall</source>
<translation>缺少壁面</translation>
<!-- key:intent_walls -->
</message>
<message>
<source>Empty</source>
<translation>无材料</translation>
<!-- key:intent_air -->
</message>
<message>
<source>Inside material</source>
<translation>有材料</translation>
<!-- key:intent_solid -->
</message>
<message>
<source>Open to the exterior</source>
<translation>通向外部</translation>
<!-- key:intent_unsealed -->
</message>
<message>
<source>Outside bounds</source>
<translation>超出包围盒</translation>
<!-- key:intent_outside -->
</message>
<message>
<source>Point check only</source>
<translation>仅检查点位</translation>
<!-- key:intent_point_only -->
</message>
<message>
<source>Radius</source>
<translation>半径</translation>
<!-- key:intent_radius -->
</message>
<message>
<source>No reliable reading</source>
<translation>无可靠读数</translation>
<!-- key:intent_unknown -->
</message>
<message>
<source>Checked against AI assumptions. Open the report for limits.</source>
<translation>已按 AI 假设核对，范围见报告。</translation>
<!-- key:intent_hypothesis -->
</message>
<message>
<source>No workable plan passed preflight. No model was published.</source>
<translation>未找到能通过建模前检查的方案，已停止，未发布模型。</translation>
<!-- key:preflight_limit -->
</message>
<message>
<source>Draft created. Measured overall size {size} mm.</source>
<translation>初稿已生成，实测外形 {size} mm。</translation>
<!-- key:draft_ready -->
</message>
<message>
<source>Geometry warnings are available in Activity.</source>
<translation>有几何警告，可在执行记录查看。</translation>
<!-- key:draft_warning -->
</message>
<message>
<source>I couldn’t create a draft this time. Try describing the shape or a key dimension.</source>
<translation>这次没能生成初稿。可以补充一下形状或关键尺寸再试。</translation>
<!-- key:draft_failed -->
</message>
<message>
<source>Design unconfirmed. Stopped without publishing.</source>
<translation>方案未确认，已停止重试，未发布模型。</translation>
<!-- key:intent_limit -->
</message>
<message>
<source>Failed checks include {names}. Retry limit reached. No model published.</source>
<translation>{names}未通过核对。已达重试上限，未发布模型。</translation>
<!-- key:intent_limit_failed -->
</message>
<message>
<source>, </source>
<translation>、</translation>
<!-- key:intent_separator -->
</message>
<message>
<source>Partial results. Some requirements remain uncovered or unconfirmed. The full request is unverified.</source>
<translation>仅为局部结果。仍有要求未覆盖或未确认，整项请求尚未核实。</translation>
<!-- key:design_partial -->
</message>
<message>
<source>All identified requirements have measurement evidence. Other requirements may have been missed.</source>
<translation>已识别的要求均有实测证据，仍可能存在未识别的要求。</translation>
<!-- key:design_covered -->
</message>
<message>
<source>Requested</source>
<translation>要求原文</translation>
<!-- key:design_source -->
</message>
<message>
<source>Measured</source>
<translation>实测结果</translation>
<!-- key:design_measured -->
</message>
<message>
<source>Status</source>
<translation>状态</translation>
<!-- key:design_status -->
</message>
<message>
<source>Checked</source>
<translation>已核对</translation>
<!-- key:design_pass -->
</message>
<message>
<source>Mismatch</source>
<translation>偏差</translation>
<!-- key:design_fail -->
</message>
<message>
<source>Unverified</source>
<translation>未确认</translation>
<!-- key:design_unknown -->
</message>
<message>
<source>The reading alone does not confirm the full requirement.</source>
<translation>已有读数，仍缺少确认这项要求的完整依据。</translation>
<!-- key:design_reading_gap -->
</message>
<message>
<source>Revision {revision}</source>
<translation>版本 {revision}</translation>
<!-- key:design_revision -->
</message>
<message>
<source>Candidate rejected · Previous revision restored</source>
<translation>候选修改已拒绝 · 已恢复上次有效版本</translation>
<!-- key:design_rejected -->
</message>
<message>
<source>Rollback unconfirmed · Check the model</source>
<translation>恢复情况未确认 · 请检查模型</translation>
<!-- key:design_rollback_unknown -->
</message>
<message>
<source>Candidate values</source>
<translation>候选实测</translation>
<!-- key:design_candidate -->
</message>
<message>
<source>Inherited</source>
<translation>沿用上版</translation>
<!-- key:design_inherited -->
</message>
<message>
<source>Protected</source>
<translation>保护项</translation>
<!-- key:design_preserve -->
</message>
<message>
<source>Span</source>
<translation>尺寸</translation>
<!-- key:design_extent -->
</message>
<message>
<source>Minimum</source>
<translation>最小坐标</translation>
<!-- key:design_min -->
</message>
<message>
<source>Maximum</source>
<translation>最大坐标</translation>
<!-- key:design_max -->
</message>
<message>
<source>Center</source>
<translation>中心坐标</translation>
<!-- key:design_center -->
</message>
<message>
<source>Volume</source>
<translation>体积</translation>
<!-- key:design_volume -->
</message>
<message>
<source>Solid count</source>
<translation>实体数</translation>
<!-- key:design_solid_count -->
</message>
<message>
<source>Outer diameter</source>
<translation>外径</translation>
<!-- key:design_outer_diameter -->
</message>
<message>
<source>Spatial relationship</source>
<translation>空间关系</translation>
<!-- key:design_relation -->
</message>
<message>
<source>Measured cut section</source>
<translation>切削截面</translation>
<!-- key:design_cut_section -->
</message>
<message>
<source>Bores</source>
<translation>孔组</translation>
<!-- key:design_bore_group -->
</message>
<message>
<source>Start face and span</source>
<translation>起始端面和长度</translation>
<!-- key:design_face_span -->
</message>
<message>
<source>Material distribution</source>
<translation>材料分布</translation>
<!-- key:design_material -->
</message>
<message>
<source>Material after this edit</source>
<translation>本轮修改后的材料分布</translation>
<!-- key:design_updated_material -->
</message>
<message>
<source>End faces</source>
<translation>两端面中心</translation>
<!-- key:design_end_centers -->
</message>
<message>
<source>Done  {elapsed}</source>
<translation>完成  {elapsed}</translation>
<!-- key:status_done -->
</message>
<message>
<source>Failed  {elapsed}</source>
<translation>失败  {elapsed}</translation>
<!-- key:status_failed -->
</message>
<message>
<source>Interrupted  {elapsed}</source>
<translation>已中断  {elapsed}</translation>
<!-- key:status_interrupted -->
</message>
<message>
<source>Working…  {elapsed}</source>
<translation>正在处理…  {elapsed}</translation>
<!-- key:status_working -->
</message>
<message>
<source>Stopping... {elapsed}</source>
<translation>正在停止… {elapsed}</translation>
<!-- key:status_stopping -->
</message>
<message>
<source>Tokens: {used} / {budget}{tag}</source>
<translation>Tokens: {used} / {budget}{tag}</translation>
<!-- key:tokens -->
</message>
<message>
<source>Applying features</source>
<translation>应用建模特征</translation>
<!-- key:tool_apply_features -->
</message>
<message>
<source>Running code</source>
<translation>运行代码</translation>
<!-- key:tool_execute_code -->
</message>
<message>
<source>Undoing</source>
<translation>撤销</translation>
<!-- key:tool_undo_last -->
</message>
<message>
<source>Capturing viewport</source>
<translation>截取视口</translation>
<!-- key:tool_capture_view -->
</message>
<message>
<source>Analyzing image</source>
<translation>分析图片</translation>
<!-- key:tool_analyze_image -->
</message>
<message>
<source>Exporting</source>
<translation>导出</translation>
<!-- key:tool_export_step -->
</message>
<message>
<source>Parameters</source>
<translation>参数</translation>
<!-- key:params_title -->
</message>
<message>
<source>No rebuildable code history in this session yet — parameters are still injected into the Agent's context.</source>
<translation>本会话还没有可重放的代码。参数仍会注入 Agent 的上下文。</translation>
<!-- key:params_no_history -->
</message>
<message>
<source>This run did not declare named dimensions, so there is nothing to edit. They appear here when the code assigns them at the start of a line, for example OD = 80.</source>
<translation>这次建模没有写出可改的尺寸。需要在代码行首写成 OD = 80 这样的赋值，参数才会出现在这里。</translation>
<!-- key:params_none -->
</message>
<message>
<source>Parameter</source>
<translation>参数</translation>
<!-- key:param_col -->
</message>
<message>
<source>Value</source>
<translation>数值</translation>
<!-- key:value_col -->
</message>
<message>
<source>Feature</source>
<translation>特征</translation>
<!-- key:feature_col -->
</message>
<message>
<source>Operation</source>
<translation>操作</translation>
<!-- key:operation_col -->
</message>
<message>
<source>Depends on</source>
<translation>直接依赖</translation>
<!-- key:dependencies_col -->
</message>
<message>
<source>Impact</source>
<translation>重建影响</translation>
<!-- key:impact_col -->
</message>
<message>
<source>Box</source>
<translation>长方体</translation>
<!-- key:feature_op_box -->
</message>
<message>
<source>Cylinder</source>
<translation>圆柱</translation>
<!-- key:feature_op_cylinder -->
</message>
<message>
<source>Extrude</source>
<translation>拉伸</translation>
<!-- key:feature_op_extrude -->
</message>
<message>
<source>Revolve</source>
<translation>旋转成形</translation>
<!-- key:feature_op_revolve -->
</message>
<message>
<source>Circular arc sweep</source>
<translation>圆弧扫掠</translation>
<!-- key:feature_op_arc_sweep -->
</message>
<message>
<source>Add round arch</source>
<translation>跨接圆杆</translation>
<!-- key:feature_op_add_arch -->
</message>
<message>
<source>Linear pattern</source>
<translation>线性阵列</translation>
<!-- key:feature_op_linear_pattern -->
</message>
<message>
<source>Polar pattern</source>
<translation>圆周阵列</translation>
<!-- key:feature_op_polar_pattern -->
</message>
<message>
<source>Attach by geometry</source>
<translation>参照定位</translation>
<!-- key:feature_op_attach -->
</message>
<message>
<source>Use a point or bounds anchor, mate two planes or align two axes. Only the input moves.</source>
<translation>按点或边界定位、配合两平面或对齐两条轴线。仅移动输入实体。</translation>
<!-- key:feature_hint_attach -->
</message>
<message>
<source>No geometry matches {path}. {detail}</source>
<translation>未找到符合 {path} 的几何参照。{detail}</translation>
<!-- key:feature_missing_reference -->
</message>
<message>
<source>Several geometric references match {path}. {detail}</source>
<translation>存在多个符合 {path} 的几何参照。{detail}</translation>
<!-- key:feature_ambiguous_reference -->
</message>
<message>
<source>Count includes the original solid. Step is the XYZ offset between adjacent members.</source>
<translation>数量包含原始实体。步进向量是相邻实体之间的 XYZ 位移。</translation>
<!-- key:feature_hint_linear_pattern -->
</message>
<message>
<source>Count includes the original solid. A partial turn includes both endpoints. A full turn omits the duplicate endpoint.</source>
<translation>数量包含原始实体。部分圆弧包含首尾两端，整圈不会重复起点。</translation>
<!-- key:feature_hint_polar_pattern -->
</message>
<message>
<source>Use an integer from 2 to 64 for {path}, including the original solid. All patterns together can have up to {limit} members.</source>
<translation>{path} 必须是 2 到 64 的整数，数量包含原始实体。所有阵列合计不能超过 {limit} 个实体。</translation>
<!-- key:feature_invalid_count -->
</message>
<message>
<source>Use a nonzero XYZ step for {path} and keep the total span finite.</source>
<translation>{path} 至少有一个方向的位移必须非零，且阵列总跨度须为有限值。</translation>
<!-- key:feature_invalid_step -->
</message>
<message>
<source>Enter a nonzero angle between -360° and 360° for {path}.</source>
<translation>请为 {path} 输入 −360° 到 360° 之间的非零角度。</translation>
<!-- key:feature_invalid_angle -->
</message>
<message>
<source>Invalid sketch at {path}. Use a simple polygon on one side of the axis. {detail}</source>
<translation>草图 {path} 无效。请在旋转轴一侧绘制不自交的多边形。{detail}</translation>
<!-- key:feature_revolve_profile -->
</message>
<message>
<source>Invalid sketch at {path}. Use a single polygon with nonzero area and no crossings. {detail}</source>
<translation>草图 {path} 无效。请使用单个面积大于零且不自交的多边形。{detail}</translation>
<!-- key:feature_invalid_profile -->
</message>
<message>
<source>Enter a finite nonzero length for {path}. A negative value reverses the extrusion.</source>
<translation>{path} 的拉伸距离必须是非零的有限数值。负值表示反向拉伸。</translation>
<!-- key:feature_invalid_distance -->
</message>
<message>
<source>Translate</source>
<translation>平移</translation>
<!-- key:feature_op_translate -->
</message>
<message>
<source>Rotate</source>
<translation>绕轴旋转</translation>
<!-- key:feature_op_rotate -->
</message>
<message>
<source>Union</source>
<translation>并集</translation>
<!-- key:feature_op_union -->
</message>
<message>
<source>Cut</source>
<translation>切除</translation>
<!-- key:feature_op_cut -->
</message>
<message>
<source>Intersection</source>
<translation>交集</translation>
<!-- key:feature_op_intersect -->
</message>
<message>
<source>Open Parameters to inspect and edit the parameters of {target}.</source>
<translation>点击「参数」查看和编辑 {target} 的参数。</translation>
<!-- key:feature_label_tip -->
</message>
<message>
<source>Double-click a value to preview the affected features. A $ marks a parameter.</source>
<translation>双击数值即可预览受影响的特征。$ 表示参数。</translation>
<!-- key:feature_hint -->
</message>
<message>
<source>This model has no named parameters. Its feature dependencies are shown above.</source>
<translation>此模型没有命名参数。上表列出了特征依赖关系。</translation>
<!-- key:feature_none -->
</message>
<message>
<source>This change affects {count} of {total} features. Only changed parameters will be submitted.</source>
<translation>本次修改影响 {count} 个特征，共 {total} 个。只提交已修改的参数。</translation>
<!-- key:feature_impact -->
</message>
<message>
<source>Preview 3D changes</source>
<translation>预览三维差异</translation>
<!-- key:feature_preview -->
</message>
<message>
<source>Added {volume} mm³</source>
<translation>增材 {volume} mm³</translation>
<!-- key:feature_added -->
</message>
<message>
<source>Removed {volume} mm³</source>
<translation>减材 {volume} mm³</translation>
<!-- key:feature_removed -->
</message>
<message>
<source>Preview against previous requirements · No changes applied</source>
<translation>按上次验收要求复核预览结果 · 尚未应用修改</translation>
<!-- key:feature_preview_report -->
</message>
<message>
<source>After rebuild · Measured against the previous requirements only</source>
<translation>改参后实测 · 仅与上次验收要求对照</translation>
<!-- key:feature_recheck_report -->
</message>
<message>
<source>The model was rebuilt. Its previous requirements could not be rechecked.</source>
<translation>模型已重建，未能复核上次验收要求。</translation>
<!-- key:feature_recheck_failed -->
</message>
<message>
<source>3D preview unavailable. {detail}</source>
<translation>无法预览三维差异。{detail}</translation>
<!-- key:feature_preview_failed -->
</message>
<message>
<source>The difference mesh is empty or too complex to display.</source>
<translation>差异网格为空或过于复杂，无法显示。</translation>
<!-- key:feature_preview_mesh -->
</message>
<message>
<source>The document, model or view changed. Preview cleared. Check the active model.</source>
<translation>文档、模型或视图已切换，预览已清除。请核对当前模型。</translation>
<!-- key:feature_preview_stale -->
</message>
<message>
<source>Open the model in a 3D view.</source>
<translation>请在三维视图中打开模型。</translation>
<!-- key:feature_preview_no_view -->
</message>
<message>
<source>Unchanged</source>
<translation>保持不变</translation>
<!-- key:feature_unchanged -->
</message>
<message>
<source>The edited parameters are not used by any feature.</source>
<translation>没有特征使用改动的参数。</translation>
<!-- key:feature_unused -->
</message>
<message>
<source>Cannot open the feature parameters. {detail}</source>
<translation>无法打开特征参数。{detail}</translation>
<!-- key:feature_unavailable -->
</message>
<message>
<source>Rebuild failed. {detail}</source>
<translation>重建失败。{detail}</translation>
<!-- key:feature_rebuild_failed -->
</message>
<message>
<source>The model was updated, but the session history could not be saved.</source>
<translation>模型已更新，会话历史保存失败。</translation>
<!-- key:feature_save_failed -->
</message>
<message>
<source>Rebuild replays this session's modeling code with the new values (no LLM call). The previous state stays undoable.</source>
<translation>重建会用新数值重放本会话的建模代码（不调用 LLM）。之前的状态可以撤销。</translation>
<!-- key:params_hint -->
</message>
<message>
<source>Rebuild</source>
<translation>重建</translation>
<!-- key:rebuild -->
</message>
<message>
<source>Cancel</source>
<translation>取消</translation>
<!-- key:cancel -->
</message>
<message>
<source>Invalid value</source>
<translation>数值无效</translation>
<!-- key:invalid_value_title -->
</message>
<message>
<source>'{raw}' is not a number. Parameter {name} must be an integer or decimal value.</source>
<translation>「{raw}」不是数字。参数 {name} 必须是整数或小数。</translation>
<!-- key:invalid_value_body -->
</message>
<message>
<source>CadAgent Settings</source>
<translation>CadAgent 设置</translation>
<!-- key:settings_title -->
</message>
<message>
<source>Main LLM</source>
<translation>主模型</translation>
<!-- key:tab_main -->
</message>
<message>
<source>Vision Model</source>
<translation>视觉模型</translation>
<!-- key:tab_vision -->
</message>
<message>
<source>Apply</source>
<translation>应用</translation>
<!-- key:apply -->
</message>
<message>
<source>API Configuration</source>
<translation>API 配置</translation>
<!-- key:api_group -->
</message>
<message>
<source>Provider:</source>
<translation>提供商：</translation>
<!-- key:provider -->
</message>
<message>
<source>API Base URL:</source>
<translation>API 地址：</translation>
<!-- key:api_url -->
</message>
<message>
<source>API Key:</source>
<translation>API 密钥：</translation>
<!-- key:api_key -->
</message>
<message>
<source>Model Name:</source>
<translation>模型名称：</translation>
<!-- key:model_name -->
</message>
<message>
<source>Max Tokens:</source>
<translation>最大 Tokens：</translation>
<!-- key:max_tokens -->
</message>
<message>
<source>Maximum output tokens per LLM request</source>
<translation>每次 LLM 请求的最大输出 token</translation>
<!-- key:max_tokens_tip -->
</message>
<message>
<source>Text request limit</source>
<translation>文本请求上限</translation>
<!-- key:max_iters -->
</message>
<message>
<source>Maximum text requests per turn, including constraint extraction</source>
<translation>每回合文本请求上限，含约束提取</translation>
<!-- key:max_iters_tip -->
</message>
<message>
<source>Show</source>
<translation>显示</translation>
<!-- key:show -->
</message>
<message>
<source>Hide</source>
<translation>隐藏</translation>
<!-- key:hide -->
</message>
<message>
<source>Test Connection</source>
<translation>测试连接</translation>
<!-- key:test_connection -->
</message>
<message>
<source>Enable Vision Model</source>
<translation>启用视觉模型</translation>
<!-- key:vision_enable -->
</message>
<message>
<source>Enable vision tools (capture_view, analyze_image) for visual verification</source>
<translation>启用视觉工具（capture_view、analyze_image）做视觉核对</translation>
<!-- key:vision_enable_tip -->
</message>
<message>
<source>Vision Model Configuration</source>
<translation>视觉模型配置</translation>
<!-- key:vision_group -->
</message>
<message>
<source>Use same API as main model</source>
<translation>使用与主模型相同的 API</translation>
<!-- key:vision_same -->
</message>
<message>
<source>Auto-fill Vision API URL and Key from the main API configuration</source>
<translation>用主 API 的地址和密钥自动填写视觉 API</translation>
<!-- key:vision_same_tip -->
</message>
<message>
<source>Maximum output tokens per vision API request</source>
<translation>每次视觉请求的最大输出 token</translation>
<!-- key:vision_max_tokens_tip -->
</message>
<message>
<source>Temperature:</source>
<translation>温度：</translation>
<!-- key:temperature -->
</message>
<message>
<source>Temperature for vision model responses</source>
<translation>视觉模型回复的温度</translation>
<!-- key:temperature_tip -->
</message>
<message>
<source>Test Vision API</source>
<translation>测试视觉 API</translation>
<!-- key:test_vision -->
</message>
<message>
<source>A connection test is still running. Please wait for it to finish.</source>
<translation>连接测试还在进行，请等它结束。</translation>
<!-- key:test_running -->
</message>
<message>
<source>Testing...</source>
<translation>测试中…</translation>
<!-- key:testing -->
</message>
<message>
<source>Connection successful!

Model: {model}</source>
<translation>连接成功。

模型：{model}</translation>
<!-- key:test_ok -->
</message>
<message>
<source>Connection failed: {detail}</source>
<translation>连接失败：{detail}</translation>
<!-- key:test_fail -->
</message>
<message>
<source>API Base URL is empty.</source>
<translation>API 地址为空。</translation>
<!-- key:url_empty -->
</message>
<message>
<source>Vision API Base URL is empty.</source>
<translation>视觉 API 地址为空。</translation>
<!-- key:vision_url_empty -->
</message>
<message>
<source>Validation</source>
<translation>校验</translation>
<!-- key:validation -->
</message>
<message>
<source>API Base URL cannot be empty.</source>
<translation>API 地址不能为空。</translation>
<!-- key:url_required -->
</message>
<message>
<source>API Key cannot be empty.</source>
<translation>API 密钥不能为空。</translation>
<!-- key:key_required -->
</message>
<message>
<source>Model Name cannot be empty.</source>
<translation>模型名称不能为空。</translation>
<!-- key:model_required -->
</message>
<message>
<source>Vision Model is enabled but fields are incomplete.
Fill all Vision fields or disable Vision Model.</source>
<translation>已启用视觉模型，但字段不完整。
请填全视觉字段，或关闭视觉模型。</translation>
<!-- key:vision_incomplete -->
</message>
</context>
</TS>
