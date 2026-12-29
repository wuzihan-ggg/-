# NovelStudio 架构契约 · Phase 0

面向百万字网文的移动优先、离线可用 PWA。作者掌控大纲、场景细纲、人物地点伏笔绑定、正文精修和入库终审。AI 只提供扩写、局部改写、完稿增量和一致性建议。章节按项目全局排序，单章设计 2–4 场，不随书长增加单次生成输入。

## 本机运行与信任边界

零服务器成本，无常驻 Docker。Python 3.12 + FastAPI + Uvicorn + Pydantic v2。开发期 Vite 热更新并代理 /api，后端 reload，后端始终只监听 127.0.0.1:8000。日常由 start.sh 或 start.bat 从仓库根启动，同端口先挂 /api/* 再托管 frontend/dist，只有页面导航 GET 回退 index.html，缺失资源和未知 API 返回 404。手机通过 `tailscale serve --bg http://127.0.0.1:8000` 在私网 HTTPS 安装 PWA，启用 Service Worker；不开放公网。

React + Vite + TypeScript + Tailwind CSS + vite-plugin-pwa 预缓存应用壳，API 走网络，不缓存认证或生成响应。Zustand 管页面状态，Dexie.js 封装 IndexedDB 持久数据。电脑关机仍可打开已安装的壳、记灵感、写细纲草稿和翻缓存。

根 .env 是 LOCAL_ACCESS_PIN、JWT_SECRET、模型密钥的唯一配置来源。后端校验，禁止返回这些值、写库、记录日志或打入前端包。model_routes.api_key_env 只存允许的模型变量名，拒绝引用认证变量。httpx 异步调用受信任的 OpenAI-Compatible /chat/completions，按 slot 读取 provider_name、base_url、model_name、temperature、max_tokens。drafting 负责扩写及重写，auditing 负责严格 JSON 审计与提取，summarizing 负责摘要和灵感打标，chat 负责构思。流式结果转 SSE；ai_generation_logs 留存模型、编译输入、输出与用量，排除认证信息。正文和设定只按任务最小范围发送给所选模型。

SQLite 3 文件 data/novel.db，首次空库执行 [schema.sql](backend/app/db/schema.sql)，已有库不得重复执行 DDL。每个连接启用 foreign_keys 并核验 WAL。要求 FTS5 可建表和 MATCH；冻结的 16 表未含检索虚表，应用初始化另建可重建的派生全文索引，随正文变更、删除、还原同步，搜索按项目隔离。用 VACUUM INTO 写 data/backups 下独立新文件并检查完整性。一键导出 UTF-8 Markdown ZIP，卷章按序、设定集按类，排除已删内容、凭据、日志和内部路径。

## 目标目录与职责（分阶段交付）

```text
novel-studio/
  ARCHITECTURE.md  AGENTS.md  UI_SPEC.md  PROMPT_SPEC.md
  .gitignore  .env.example  start.bat  start.sh
  data/
    novel.db
    backups/
  backend/
    pyproject.toml 或 requirements.txt
    app/
      main.py                     路由、静态文件、SPA fallback
      core/
        config.py                 .env 隔离
        auth.py                   PIN、JWT Cookie、限流
        db.py                     连接、初始化、事务
      db/schema.sql               16 表与 8 个显式索引
      services/
        snapshot_engine.py        角色和关系时间轴
        preflight_checker.py      R1–R6
        context_compiler.py       五层编译、局部重写
        llm_router.py             模型路由、SSE
        audit_extractor.py        锚定、校验、修复
        exporter.py               热备份、Markdown ZIP
      api/
        auth.py                   登录与会话
        sparks.py                 灵感 CRUD、升格
        sync.py                   离线包、幂等推送
        outline.py                项目卷章场景、调序锁定绑定
        lore.py                   角色账本、关系、地点、伏笔、多线
        generate.py               预览、扩写、重写、审计
        proposals.py              Diff 编辑和事务提交
    tests/
  frontend/
    vite.config.ts                PWA 缓存、开发代理
    src/
      db/localDb.ts               队列、草稿、只读包
      hooks/useSync.ts            心跳、重连、推送
      stores/                     Zustand
      components/
        mobile/                   四 Tab、速记、装配、阅读、Diff
        desktop/                  三栏、透视镜、时间轴、泳道
        shared/                   状态、锁、确认与冲突框
```

## 六条不可绕过的约束

1. 人工闭环。生成只返回候选，重写必须比较确认。AI 不写正文、摘要、状态、关系、伏笔。审计只写 state_change_proposals，作者编辑勾选后单事务落库。
2. 时间截断。事件只存 chapter_id，NULL 代表开书。实时关联章节，开场严格小于目标章序，禁止缓存静态章号。插章、回改、调序后重算。
3. 精准上下文。以场景显式人物、地点、伏笔为骨架，禁止盲目全书向量拼接。目标 4000–6000 Token。
4. 写保护和软删除。锁定章节、实体及受其控制的子写入、扩写和审计回写返回 423；仅显式解锁可解除。删除前二次确认，写 deleted_at，默认读取排除已删及已删父级，30 天内可还原。冻结表中 scenes、绑定和事件等缺 deleted_at，伏笔等缺独立锁位。未经确认扩展存储前，继承已有父锁，缺少保护能力的操作拒绝开放，禁止物理删除、借用业务字段或假称支持。不得物理删章使历史外键变成开书事件。
5. 离线安全。灵感 UUID 幂等 UPSERT，草稿基于版本比较，分叉必须人工三选一。
6. 分里程碑功能分支，小步提交，禁止 main 开发。每次提交前 pytest、tsc --noEmit、Vite build 均须通过，详见 AGENTS.md。

## 快照和事前规则

在同一项目内对 character_state_logs 与 relationship_events 分别 LEFT JOIN chapters，排除关联已删除章节及无效引用，仅保留 `COALESCE(chapters.chapter_order, 0) < target_chapter_order`。按有效章序、created_at、id 升序稳定折叠。life_status、power_level、location_id、affiliation、condition_note 各取最近非 NULL 值。inventory_delta_json 依次并入 add、移除 remove；secrets_delta_json 并入 learned、移除 exposed，保留暴露历史。双向事件同时更新两条有向边，后来的单向事件只替换对应方向。每对保留最新 surface_relation、true_stance、trust_score 及 trigger_event，允许伪装与信息差。

绑定提交、编译前执行零 Token 校验，生成时重新检查。强拦截返回 422 和规则号，锁优先，提醒不阻断。

|规则|判断与结果|
|---|---|
|R1|present 角色开场 dead/sealed/missing 强拦截；仅作者明确勾选回忆/幻境可按人物豁免，mentioned_only 不触发|
|R2|上次地点与本场不同父区域，细纲无赶路或传送说明，软提醒|
|R3|planned 却 resolve 或绑定 resolved/abandoned，强拦截|
|R4|活跃伏笔距 last_touched_chapter_id 对应章序超过可配阈值（默认 20 章），雷达标红，未推进从埋设章计|
|R5|所有写入口及生成、审计、事务提交重新校验锁，命中 423|
|R6|前 3 个有效章节任一缺 summary，软提醒|

伏笔回溯按有效章序读取埋设、推进、回收及已批准历史，禁止以未来终态推断过去。缺历史不能确定时提示作者核对。五层 XML 和严格审计结构见 [PROMPT_SPEC.md](PROMPT_SPEC.md)。审计用显式 ID 白名单，未知引用降为 new_entity。Pydantic v2 严格验证，最多两次附错误的低成本自修复。成功后事务作废同章旧 pending（rejected），插入新 pending，保留 approved；失败保留原批次。

## HTTP 契约

以下路径均以 /api 为前缀，接口细节为本轮约定。除登录与无内容健康检查外均需会话。JSON 字段沿用 SQL 名称，*_json 为经结构校验的 JSON 文本。ID 为字符串，时间对外统一 UTC ISO 8601，写入版本单调推进。错误 `{"detail":"说明","code":"规则或错误码"}`，401 会话失效、404 不存在、409 版本冲突、422 参数或强规则失败、423 锁定、429 登录限流。每次跨表引用检查项目归属，事务内复核锁与版本。

|请求|输入与响应|
|---|---|
|GET /health，POST /auth/login，GET /auth/session，POST /auth/logout|健康检查 204；登录 {pin}，失败限流，成功签发 HttpOnly、SameSite=Strict JWT Cookie，HTTPS 用 Secure；会话返回认证状态，退出清 Cookie。写请求校验来源|
|GET/POST /projects；GET/POST /projects/{pid}/{resource}；GET/POST /chapters/{cid}/scenes|resource 为 volumes、chapters、characters、locations、foreshadowings、plotlines；列表返回数组，创建传可写列，201 返回实体|
|GET/PATCH/DELETE /{resource}/{id}|包括 projects、scenes、sparks。详情或部分更新返回实体，删除 204，遵守软删能力限制。更新传 base_updated_at（有版本列时），正文由作者确认保存，后端重算 word_count|
|POST /projects/{pid}/reorder；PATCH /{resource}/{id}/lock|{resource,ordered_ids} 同级完整排列事务重排，章节项目全局；{is_locked:0或1} 返回新锁态|
|PUT /scenes/{sid}/bindings|{characters:[{character_id,presence_type,scene_goal}],foreshadowings:[{foreshadowing_id,action_type,note}],flashback_character_ids}，地点、多线、POV 在场景列；校验后返回绑定与 warnings|
|GET/POST /projects/{pid}/character_state_logs 或 /projects/{pid}/relationship_events；GET /chapters/{cid}/snapshot|人工追加事件或查历史，快照返回 characters、relationships，严格章前截断|
|GET/POST /sparks；POST /sparks/{id}/promote|按 project_id、status 过滤；升格 {promoted_entity_type,promoted_entity_id} 指定章节备选池或传新角色、地点、伏笔字段，事务关联并标 promoted，避免重复创建|
|POST /scenes/{sid}/context；POST /scenes/{sid}/expand|传 enabled_blocks、flashback_character_ids；预览返回 blocks、warnings、preview_id。确认后扩写携 preview_id，输入变更 409 重新预览|
|POST /scenes/{sid}/rewrite|{target,before,after,instruction}，前后各限 400 字，重写与扩写返回 text/event-stream，事件 delta {text}、done {generation_id} 或 error {detail}，中断不采纳|
|POST /chapters/{cid}/audit；GET /chapters/{cid}/proposals；PATCH /proposals/{id}|审计基于已保存正文，返回提案数组；查询按 status，编辑仅 pending 的 summary_text、payload_json，复验类型、ID、证据|
|POST /chapters/{cid}/proposals/commit|{approved_ids,rejected_ids,base_updated_at}，两组不重叠，仅同章 pending；事务内校验所有目标和审计依据版本，逐项应用、写 reviewed_at 和状态，失败全回滚，未选保留。警告仅确认，未知实体须人工补全映射。返回处理 ID，另行提示锁章|
|GET /projects/{pid}/trash，POST /{resource}/{id}/restore，POST /backups，GET /projects/{pid}/export|回收站列表、恢复实体、生成热备份返回文件名、下载 Markdown ZIP|

## 离线协议

1. useSync 探测本机和会话。GET /projects/{pid}/offline-bundle 返回 {project_id,generated_at,characters,relationships,locations,foreshadowings,summaries}，含最新角色快照、关系和最近 10 章摘要，按项目在 Dexie 原子替换成功包。失败保留旧包，401 要求重登。
2. 新增灵感前端生成 UUID id，编辑沿用，附 project_id、content、tags_json、source、client_device_id、client_updated_at。Dexie 事务先写本地和队列，再报告保存。细纲草稿保存 scene_id、beat_sheet 和首次编辑时服务端 updated_at 作为 base_updated_at。
3. 重连或手动 POST /sync/push，体 `{"sparks":[],"drafts":[]}`。灵感按 id UPSERT，只接受同归属更新的 client_updated_at，仅更新用户可编辑字段，不复活墓碑、不覆盖升格信息。相同版本同内容视为重放，旧版或同版异文报告冲突。草稿同内容重试直接确认，否则事务比较 base_updated_at，相等才更新并返回新版本。
4. 返回 {acked,conflicts,errors}，逐项带 id 或 scene_id、版本；冲突附当前服务端内容和版本。仅移除已确认且本地未再编辑的版本。网络失败保留队列重试，锁定保留草稿并报告 423。分叉显示电脑与手机内容，保留电脑端则确认丢弃本地；手机覆盖以刚展示的服务端版本重试，再分叉再询问；另存则事务生成新 UUID 灵感入队并移除草稿。

## 里程碑

Phase 0 冻结文档、配置模板和 SQL。Phase 1 打通认证、PWA 灵感同步、基础 CRUD、场景装配、上下文和 SSE 扩写重写及双平台启动。Phase 2 完整快照、关系、R1–R6、审计提案事务、三层摘要与手机只读包。Phase 3 泳道、雷达、时间轴、回收站、热备份及导出。未交付的能力不得以绕过保护规则代替。

## 已实现的文风工作流

Python 3.12、Node.js 22.12+ 与 npm 就绪后，在根目录运行 ./start.sh 或 start.bat。首次执行安装依赖、构建页面；不存在 .env 时交互设置至少六位数字 PIN 并生成 JWT_SECRET。访问 http://127.0.0.1:8000。前端修改后在 frontend 执行 npm run build 刷新生产文件。

GET /api/style-template 返回 names 与 sections。POST /api/projects、PATCH /api/projects/{id} 接受 title、style_guide，更新还需 base_updated_at。projects.style_guide 保存 JSON 字符串，结构为 {"sections":[六段字符串]}，旧纯文本读入第一段。模板变更不覆盖已保存的书。GET /api/projects 返回当前作品。POST /api/projects/{id}/style-trial 传 mode（expand 或 rewrite）、material、base_updated_at 返回 prompt，再传 route_version 和 confirmed_prompt 确认后返回 candidate。版本不匹配返回 409。

预览无需模型。实际试写由全局 drafting 路由处理，发送前核对预览时的路由版本。独立试写为单次请求，使用 ai_generation_logs 记录输入输出，未接入章节 SSE 工作流。

## 全局模型路由

启动仅补齐缺失槽位，保留用户更改。方案 A 使用 deepseek、https://api.deepseek.com/v1 和 DEEPSEEK_API_KEY。兼容旧版首次启动同时指定 DRAFTING_BASE_URL 和 DRAFTING_MODEL 的显式覆盖，使用 DRAFTING_API_KEY。

|slot|model_name|temperature|max_tokens|
|---|---|---:|---:|
|drafting|deepseek-v4-pro|0.80|3200|
|auditing|deepseek-v4-pro|0.15|2500|
|summarizing|deepseek-flash|0.20|600|
|chat|deepseek-flash|0.70|2048|

登录后 GET /api/model-routes 返回各槽位、configured 布尔值和 default 预设。PUT /api/model-routes/{slot} 提交 provider_name、base_url、model_name、api_key_env、temperature、max_tokens 与 updated_at，版本过期返回 409。POST /api/model-routes/{slot}/test?updated_at=版本 经用户确认后发固定短请求，输出上限 64 Token，不发送作品。测试成功表示收到有效响应，不保证复杂任务质量。

服务端限制内置密钥的目的地址。自定义 HTTPS 网关在 .env 配对 MY_GATEWAY_BASE_URL 和 MY_GATEWAY_API_KEY，应用中填相同地址及变量名 MY_GATEWAY_API_KEY。配置密钥后重启服务。应用内路由编辑无需重启。

## 经作者确认的故事树扩展

保留原 16 张表与所有字段。独立脚本 backend/app/db/story_tree.sql 增加四张表。旧库首次安装前先用 VACUUM INTO 生成本机快照，验证完整性和外键，再在事务内建表与补齐书目。备份失败立即中止，检测到部分扩展表时拒绝猜测修复。后续启动仅为缺失故事树记录的作品补空条目。

|表|职责|
|---|---|
|story_trees|按作品存储全书大纲及树修订号。大纲随项目读写，以项目 updated_at 检测分叉，未传 outline 时保留原值|
|story_nodes|项目内的父子引用与同级位置。主干 arc、下级 story、可插入任一级的 daily，均有独立设定、稿件、锁和软删除时间|
|story_versions|更换独立稿前保留旧的非空文本，历史只读。载入后由作者决定是否保存|
|story_placements|按故事点、目标章、去首尾空白的稿件摘要防重。实际写入保留完整格式|

接口统一使用已登录的 /api/projects/{p}/tree。列表只含可见节点元数据。已删除的分支从根隐藏，子节点不能通过直接 ID 绕过。父锁约束整个分支。标记删除时如有锁定后代整笔拒绝。操作使用 BEGIN IMMEDIATE 校验当前 revision，成功后递增，过期返回 409。创作预览和生成不递增版本。

|方法与后缀|操作|
|---|---|
|GET 空路径或 ?focus={id}|返回 revision、nodes、trash。指定焦点时附本点稿件、历史索引与追加记录|
|POST 空路径|传 revision、title、kind、parent_id，日常另传同级 before_id|
|PUT /{id}|提交 revision、title、plot、characters、environment、equipment、skills、cultivation、notes、target_words、draft_text|
|POST /{id}/action|传 revision 与 action，支持 up、down、lock、unlock、trash、restore。回收期 30 天，单独删除的子分支不会随上级复活|
|GET /{id}/versions/{vid}|读取当前项目内对应节点的单版稿件|
|POST /{id}/preview 和 /generate|传 revision、mode、instruction、include_previous，可带 candidate。生成再传 preview_id 并用 SSE 返回，详见 PROMPT_SPEC.md|
|POST /{id}/place|传 revision、chapter_id 和对应的 base_updated_at。复核作品、目标章所属卷、锁和版本，原子追加并更新字数及全文索引|

故事稿不参与章前时间轴。放入章节不会自动建立状态事件或审核提案。已有章节与独立稿在追加后各自编辑。Markdown ZIP 增加故事树.md，按可见路径导出当前稿与设定，历史和回收站由数据库备份保留。
