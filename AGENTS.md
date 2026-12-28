# NovelStudio 仓库开发规则

所有 Agent 开工先读 ARCHITECTURE.md、UI_SPEC.md、PROMPT_SPEC.md 和 backend/app/db/schema.sql。以作者全量规格为唯一依据，字段、枚举、目录与协议不得自行改名、删减或扩表。发现矛盾列明影响请作者裁决。Phase 0 仅文档、模板与 SQL，获批后才能开发 Phase 1。

## 六条红线

1. AI 只交候选。正文显式采纳，重写先对比。审计只产 pending，勾选后一个事务回写，失败全回滚。
2. 开场快照实时关联 chapter_id，NULL 为初始，严格 effective_order < target_chapter_order。覆盖插章、调序、本章及未来隔离测试。
3. 只按显式人物、地点、伏笔编译五层上下文，目标 4000–6000 Token。局部重写限定前后各 400 字，禁止全书检索注入。
4. 写入、生成、审计及提交均在服务端校验锁，锁定返回 423。删除二次确认、deleted_at 软删、30 天可还原。缺字段不得以硬删替代。
5. 离线灵感 UUID + client_updated_at 幂等重放，草稿版本分叉强制三选一。测试断网重试、并发编辑和锁定。
6. 禁止直接在 main 开发。每个里程碑切 feat/phaseN-主题 分支，单一目的小步提交，提交说明写明范围与行为。先查 git status 和 diff，不覆盖他人工作。每次提交前在 backend 执行 `pytest`，在 frontend 执行 `npx tsc --noEmit` 和 `npx vite build`。三项全通过才提交，缺工程、零测试、跳过或失败不得冒充通过。

## 边界

前端只通过 /api 操作服务端，Dexie 保存离线队列、细纲草稿和只读缓存，Zustand 管 UI。不得直连模型、SQLite 或把密钥放入 Vite。后端独占 .env、JWT、模型路由、Pydantic 校验、权限、事务与时间轴。仅绑定 127.0.0.1:8000。每连接启用外键，检查 WAL 和 FTS5。测试使用隔离临时库和模拟模型，禁止触碰真实书稿、凭据或产生意外模型费用。交付说明实际检查、未运行项和风险。
