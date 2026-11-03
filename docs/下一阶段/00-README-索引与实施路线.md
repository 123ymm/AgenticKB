# 下一阶段整改：索引与实施路线

> 一张网接入实施交付（2026-09-14）：[48-知识一张网切片接入-实施交付报告](48-知识一张网切片接入-实施交付报告-2026-09-14.md)。worktree-onenet-import 分支（未合并未 push）：M1-M4 全量实现（客户端/摸底/TOC/β还原/适配器/导入编排/引用 UNION 三类口径/重同步/前端三页面）；双路审查（安全 2H2M + 代码 8H5M）整改 12H6M；Python 114/Java 427/前端 360 测试通过，存量失败与 master 逐条一致；M5 内网验收清单在文档 §四。

> 一张网切片接入实施设计（2026-09-14）：[47-知识一张网切片接入-实施设计](47-知识一张网切片接入-实施设计-2026-09-14.md)。切片批次=新文件格式（onenet_jsonl 适配器直入现有挖掘管线）；β 相对规则还原文件级 Document；三层模型（管理员导入向导/域公共库产出一次/KB 引用复用）；引用表+范围 UNION 四接缝；重同步 nid diff 传播；字段三层适应（全字段存证/版本化映射/校验拦截）。基于 kone_connector 内网实测事实，未写代码。

> A2–A4 复审修复（2026-09-10）：[44-A2A3A4-合并前复审与阻塞清单](44-A2A3A4-合并前复审与阻塞清单-2026-09-10.md)。包含全部未提交修复的审计、R1–R12 整改与测试记录；在 worktree-a2-a3-a4 提交，真实 PG/业务放量及依赖治理仍待完成。

> 架构修复交付（2026-09-10）：[43-v1.0.2架构收口-修复交付与验收](43-v1.0.2架构收口-修复交付与验收-2026-09-10.md)。`codex/v1.0.2-architecture-fixes` 的修复提交为 `11cb6b4`，本次与已合入的 A2–A4 集成；未部署，真实 PG 验收仍待完成。

> 新部署架构现状核实（2026-09-10）：[42-v1.0.2新部署-架构现状核实与渐进优化方案](42-v1.0.2新部署-架构现状核实与渐进优化方案-2026-09-10.md)。区分 master 与正在修复的 A2–A4 分支，确认新上传默认对象存储，定位文件移动、加工快照、来源绑定及统计范围的具体不一致；提出小批次优化，不代表代码已整改，不重复旧数据迁移或已实现的 A0–A4 能力。

> 当前业务需求事实源（2026-09-03）：[34-业务演进路线与第一阶段-文档级结构化知识消费闭环](34-业务演进路线与第一阶段-文档级结构化知识消费闭环-2026-09-03.md)。当前逐阶段讨论以该文档为准；33 号保留技术可行性与端到端实施约束。

> 技术调研与备选合同（2026-09-03）：[33-结构化知识挖掘与消费闭环-端到端需求规划](33-结构化知识挖掘与消费闭环-端到端需求规划-2026-09-03.md)。第一阶段顺序已由 34 号业务需求重新冻结；其中 KB Active Build 前置不再直接执行，知识库级版本留到第二阶段讨论。

> 研究与治理基线（2026-09-02）：[32-知识编译图-需求演进与MVP实施规格](32-知识编译图-需求演进与MVP实施规格-2026-09-02.md)。保留其工业调研、安全和 Markdown 治理结论；实施批次以 33 号为准。

> A2/A3/A4 实施（2026-09-08）：[39-A2A3A4-章节范围搜索与表格消费-实施设计](39-A2A3A4-章节范围搜索与表格消费-实施设计-2026-09-07.md)。基于 `master@5e8c6ae`（含 A1）+ 批次一权限修复：1.0.2 admin 全通/前端错误三分型；A2 章节序号路径身份 + section_ref 物理列 + 闭包下推（越界率 0 实证）+ 大纲导航/范围搜索；A3 表格类型化事实 + date 型 + 规范值比较 + 网页精确查询面板；A4 质量报告 API + 评测框架（真实题集=业务缺口）。分支 worktree-a2-a3-a4（7 提交）。

> A1 需求分析（2026-09-06）：[37-A1-搜索到原文-现状盘点与需求分析](37-A1-搜索到原文-现状盘点与需求分析-2026-09-06.md)。基于 `master@5131d3d` 代码实测：位置信息生产端齐全（IR EvidenceSpan 四通道），断点在消费链三处（切片降级为 id 引用/投影无位置列/网页无结构入口+双标识无桥）；A1 第一批格式不需动解析器。拍板后另出实施设计。

> 生成：2026-08-24 · 分支 master @ `5d8d40c`
> 输入：`docs/文档解析平台化-当前问题清单-2026-08-24.md`（P01-P13，共 13 项）
> 性质：**只读审查产物——本目录所有文档不含任何代码改动**；每份方案均已通过独立子代理对抗式审查并回填审查记录（各文档末节）。

---

## 1. 文档索引与分组逻辑

## 1.1 知识制品制作工作台阶段文档

以下文档使用产品阶段编号命名，不再以 66、67、68 等历史文档序号作为文件名前缀。每份文档沿用“目标与边界、关键设计、数据/API、页面、实施顺序、验收和待决策”的实施设计结构，并区分已实现、部分实现和待建设内容。

数据库字段总表：[W00-工作区数据库表字段详解](W00-工作区数据库表字段详解.md)。

| 阶段 | 文档 | 当前范围 |
|---|---|---|
| W01 | [工作区管理](W01-工作区管理-实施设计.md) | 工作区登记、权限、归档和协作扩展 |
| W02 | [工作区资料接入](W02-工作区资料接入-实施设计.md) | Excel/CSV、知识库目录及后续连接器 |
| W03 | [工作区数据集与来源契约](W03-数据集与来源契约-实施设计.md) | 表格、文档、关系数据集及来源契约 |
| W04 | [工作区资料加工算子](W04-工作区资料加工算子-实施设计.md) | 基础表格加工、AI 抽取、人工修正 |
| W05 | [工作区多表多结果](W05-工作区多表多结果-实施设计.md) | 多输入、多输出和步骤结果绑定 |
| W06 | [工作区双视图](W06-工作区双视图-实施设计.md) | 流程画布与内容视图 |
| W07 | [工作区执行与恢复](W07-工作区执行与恢复-实施设计.md) | 试跑、正式执行、取消、重试和恢复 |
| W08 | [工作区依据与问题](W08-工作区依据与问题-实施设计.md) | 来源追溯、问题检查和权限保护 |
| W09 | [工作区 Wiki 制作](W09-工作区Wiki制作-实施设计.md) | 暂缓；保留未来取材、页面、引用和交付的讨论背景 |
| W10 | [来源权限与执行边界](W10-来源权限与执行边界-实施设计.md) | 来源权限、SQL 和脚本执行边界 |

13 个问题按功能模块归并为 8 份方案（同模块联动的问题合并考虑，避免方案间打架）：

| 文档 | 覆盖问题 | 模块 | 核心结论 |
|---|---|---|---|
| [01-上传通道工业化](01-P01-上传通道工业化-审查与整改方案.md) | P01 | 上传/对象存储写入 | 直传通道可用但整读内存+无上限；UploadSessionService 零接线（连 router 都没挂）；multipart 是空壳 |
| [02-解析编排与质量门禁](02-P02+P09-解析编排与质量门禁-审查与整改方案.md) | P02+P09 | 解析计划/质量 | fallback 框架完整但链恒 1；char_coverage 生产恒 None；质量指标连落库都没有（实测 22 run 全空） |
| [03-解析热路径](03-P03+P11-解析热路径-审查与整改方案.md) | P03+P11 | 冻结输入/解析读取 | 生产链"双空转"（手搓 freeze + _no_stale）；源对象四跳路径内存整包；修复素材（materialize_temp）已在库未接 |
| [04-检索就绪与图片资产](04-P04+P10-检索就绪与图片资产-审查与整改方案.md) | P04+P10 | 范式/检索/二进制 | 三 KB 实测 units=0、embeddings=0、binary=0——"validated 但不可检索"；figure 切片结构性为空（caption 无生产者） |
| [05-结构化结果读路径](05-P05+P06-结构化结果读路径-审查与整改方案.md) | P05+P06 | Parse IR 读取/死码 | 一次请求三重全量成本（磁盘 tmp + 内存 bytes + 对象图）；旧路由死码可零风险删除 |
| [06-Run执行模型](06-P07-Run执行模型-审查与整改方案.md) | P07 | 任务执行 | daemon 线程共生，**实测僵尸 Run 已滞留 3 天**；interrupted 有入口无出口；无租约无接管 |
| [07-文档删除与存储GC](07-P08+P12-文档删除与存储GC-审查与整改方案.md) | P08+P12 | 删除/撤回/物理清理 | 硬删借 FK cascade 改写历史 Build；operations 表连生产者都没有；两断头互为等待，顺序必须先语义后 GC |
| [08-API鉴权统一](08-P13-API鉴权统一-审查与整改方案.md) | P13 | 安全边界 | 实测 legacy 族匿名 200；**仓库内 secret 可伪造 admin 头通过 KB 防线**；四个端口全裸 |

## 2. 运行时实测证据（2026-08-24，docker 直连 + 真库只读）

- **P13**：8 个 legacy 路由族直连 8901 全部匿名 200（含 `/api/config` 泄漏 DB 坐标、44 个 Build、工作流定义）；KB 族正确 401；用仓库 auth.yaml 的 secret 伪造 `X-KB-User: admin` **通过了 KB 鉴权**（422=已越过 401 进入参数校验）。
- **P07**：`mining_runs` 有一条 2026-08-21 起 `running`、`finished_at IS NULL` 的**活体僵尸 Run**（3 天无人接管）。
- **P04/P10**：test/test2/test23 三 KB：16 文档 / 216 切片 / **0 检索单元 / 0 向量**；binary bucket **0 对象**（source 10 / parse 24）。
- **P02/P09**：22 条 parse attempt **全部 primary**（fallback 0、多 attempt run 0）；22 条 parse run 含 quality_metrics 的 **0 条**。
- **P03**：21 文档最新快照与当前内容**真实错配 0**（无数据事故）；但 6 个 legacy 文档链接 revision 为 NULL、1 个文档零快照。

## 3. 优先级矩阵（综合风险×成本×依赖）

| 级别 | 事项 | 出处 | 理由 |
|---|---|---|---|
| **P0-立即** | S0 部署止血：四端口回环绑定 + secret/bootstrap 密码轮换 + CORS | 08 | 秘钥在库+端口全裸，是当前唯一"正在漏"的面；纯配置变更 |
| **P0-立即** | S1 全局默认拒绝中间件（白名单含登录端点） | 08 | 机制性堵住第 9 个漏网族 |
| **P0-立即** | S1 启动自愈扫描（interrupted + 按引擎分流 re-enqueue） | 06 | 当天可上，直接清理实测僵尸；多实例前必须先有它 |
| **P0-立即** | S1 真 freeze + 真 check_stale 接线（含 SKIP 语义保持） | 03 | 两处接线消灭一类一致性事故，性价比全卷第一 |
| **P0-下迭代** | S1 质量基准接线（source_text + 指标落库，先 WARN 灰度） | 02 | 质量门禁当前是"结构合法检查器"；灰度防存量行为回归 |
| **P0-下迭代** | S1 软删替代硬删（9 点读面过滤 + Java 过滤） | 07 | 止住"改写历史 Build"的事故面 |
| P1 | 质量档位生效 / S2 租约认领 / P04 范式决策+readiness / P05 前端懒加载 / P06 死码删除 / P08 KB removal Build | 02/06/04/05/07 | 各方案正文 |
| P2 | 契约 v1.2（path 输入 + binaries 引用）/ 独立 worker / P05 后端读模型 / P12 GC 执行器 / P10 caption 闭环 | 03/04/06/05/07/04 | 依赖前置项 |

## 4. 依赖关系图（谁阻塞谁）

```text
08 鉴权 S0/S1 ──────────┐
   │（挂载前必须先有鉴权）│
   ▼                    │
01 上传 S2(挂 file_management router)─┘
01 S1 第0项(MinIO put_stream 适配器重写) ──► 01 S2 multipart / 03 S2（同一适配器）
03 S2 ──同批──► 02 S1（source_text 接口共用读取现场）
03 S2 ──归并──► 05 S2-4（get_to_file 同一改动）
04 P10-S1(契约 v1.2) ──同批定稿──► 03 S2（一次 bump：path 输入 + binaries 引用）
06 S2(租约) ──► 06 S3(worker) ──► 07 P12-S2(GC 可挂同一 worker)
07 P08-S1(软删) ──► 07 P08-S2(KB removal Build) ──► 07 P08-S3(purge) ──► 07 P12-S2(真删)
02 S1(质量基准) ──► 02 S3(fallback 链) ──► 02 S4(第二后端，按质量数据分布决策)
04 S1-A(范式切换) ──前置：处理该 KB 未终态 Run（06 S1 之上）
05 P06(死码删除) ──► 08 S2（路由清单更干净后再逐族处置）
```

**三个"同批定稿"点**（拆开做会返工）：① MinIO 适配器（put_stream 流式 + get_to_file）；② Parser 契约 v1.2（path 输入 × binaries 引用输出一次定稿，fingerprint 契约测试整批过）；③ 租约/worker 基建（06 S2 与 07 P12-S2 共用 SKIP LOCKED + lease 模式）。

## 5. 对抗式审查总账

8 份方案共捕获并已回填修订：**CRITICAL 11 项 / HIGH 14 项 / MEDIUM 25 项**。推翻初稿关键论断的硬伤包括：

- 01："put_stream 已流式"（实现整包 join）、complete 状态机断环、multipart 空壳
- 02：REPAIR 分支是死代码（"接链自动生效"错误）、TIMEOUT 与 DDL 词表矛盾、§6 残留错误 fallback 配对
- 03：freeze 替换丢失 SKIP 语义、S4 补数规则有 file_migration 反例
- 04："增量补 RU 作业"机制不存在（正确路径是签名 auto force_redo）、include_figure_captions 默认值写反（True 非 False）
- 05：删 ParseResult 接口会断编译（它是生产链路类型）、fingerprint 非 IR 内容哈希（ETag 方案重做）
- 06：advisory lock 三重选型错误（xact/session/key 粒度）、re-enqueue 对 legacy 引擎会 400
- 07：选择性挖掘下照抄域级 withdrawal 必失败、parse IR 保留策略初稿反置
- 08：白名单漏登录端点会死锁全站、S0 漏另三个裸奔端口

每份文档末节有完整审查记录表（发现→处置逐项对应）。锚点核验总计 ~150 处 file:line，错误率约 2%（已全部勘误）。

## 6. 实施顺序建议（整合所有依赖）

```text
第一批（立即，配置+小接线）：08-S0 → 08-S1 → 06-S1 → 03-S1 → 05-P06
第二批（下迭代）：02-S1(灰度) → 07-P08-S1 → 01-S1(适配器重写+上限) → 04-S1(范式决策)
第三批：02-S2 → 06-S2 → 05-S1 → 01-S2 → 07-P08-S2
第四批（契约与架构批次）：03-S2 + 04-P10-S1 契约 v1.2 同批 → 06-S3 + 07-P12 → 05-S2 → 02-S3 → 04-S2
```

> 所有方案在实施前需用户对四个产品决策点拍板：① 04-S1-A KB 默认范式是否切 fast_retrieval；② 02-S4 第二解析后端路线（docling/云/暂缓）；③ 07 删除语义（quick/withdraw 默认策略）；④ 08 legacy 各族下线 vs 收编清单。

---

## 7. 决策记录（2026-08-27，用户拍板）

| 决策点 | 结论 |
|---|---|
| ② 第二解析后端 / 扫描件 OCR（02-S4） | **暂缓**——先修确定性 bug，待 P09 质量数据积累后按分布决策（届时在本地 Docling vs 云 VLM 间选） |
| ① KB 挖掘范式（04-S1-A） | **建库默认 `system-full-baseline`**（范式可后改），消除「不选范式无法挖掘」的 UX 陷阱 |
| 新增：批次挖掘通道 | **退役**——挖掘必须基于知识库（整库或部分文档）；`POST /api/runs` 的 `upload_batch_id` 入口及其 UI 路径移除（实测该通道 v2 解析必败 `document_parse_unavailable`，无修复价值） |
| 新增：多实例 / P07-S3 | **暂缓**——单实例 + 租约 + 延迟复扫已自洽，横向扩容需求出现时再做 |
| ③ 删除语义 | 方案既定（软删优先、GC 后置）无需再拍；仅 P12 批次时的「保留期时长」参数届时确认 |
| ④ legacy 路由族 | 维持 P05/P06 批次时按需处置，不单独拍板 |

## 8. 修订后实施顺序（2026-08-27，决策落定版）

```text
批次1 止血+速赢（无需决策，立即可做）
 ├─ P08-S1 软删替代硬删（唯一剩的 P0：硬删改写历史 Build）+ 9 点读面过滤 + Java 侧过滤
 ├─ .md mime 扩展名回落（kb/routes/documents.py:104 盲信 multipart content_type → .md 记为 octet-stream 被 parser 拒收）
 ├─ 失败文档 mining_run_documents 终态回写（卡 processing、document_id=None、run 计数黑洞 total≠committed+failed+skipped）
 ├─ resume 已 finalize Run 的终态回写（runtime.resume() 快速路径 ~4s 内存返回 completed 无人写 DB → 行滞留 running、重启回弹）
 └─ 批次挖掘通道退役（决策：KB 唯一）——/api/runs upload_batch_id 变体 + /api/uploads 消费面 + UI 批次挖掘入口

批次2 上传通道工业化（P01）
 ├─ S1 put_stream 流式适配器（消整读内存）+ 大小上限
 └─ S2 UploadSessionService 接线 router + multipart 真实现（复用 S1 适配器；批次通道退役后按 KB 上传路径收口）

批次3 读路径与加固（P05 + 小项）
 ├─ Parse IR 读路径三重全量成本（磁盘 tmp + 内存 bytes + 对象图）→ 流式/按需 + 前端懒加载
 ├─ KB 认证池加固（每请求 upsert_user_by_username 直查 DB、请求风暴下池耗尽 → 缓存/扩容）
 └─ ParserRouter 接线（has_text_layer 保护进生产链，为 OCR 决策铺路）

批次4 检索就绪（P04+P10，范式默认已定）
 ├─ 范式切换 + readiness 门控（units/embeddings=0 不得称 validated；KB 建库默认范式同批落地）
 ├─ 失败文档重试闭环
 └─ figure/caption 闭环（随 OCR 决策）

批次5 删除链闭环（P08-S2/S3 + P12，依赖批次1）
 └─ KB removal Build → purge → GC 执行器（含保留期参数，届时确认）

批次6 视需求
 ├─ OCR / 第二解析后端（决策已定：暂缓，待质量数据）
 ├─ P07-S3 独立 worker + SKIP LOCKED 队列认领（多实例时）
 └─ legacy 路由族收尾
```

已完成批次对照（截至 2026-08-28，均经真实运行时审查后合并 master）：
08-S0/S1（P13 鉴权）✅ · 06-S1（P07 启动自愈）✅ · 06-S2（P07 租约）✅ · 03-S1（P03 冻结输入）✅ · 05-P06（幽灵路由退役）✅ · 02-S1（质量基准+落库）✅ · 02-S2（质量档位）✅ · 02-S3（fallback 链）✅ · **批次4 检索就绪（P04）✅**（units/embeddings 入库栅栏修复+按能力验收门禁+readiness 四档+建库默认 full-baseline；报告 `15-批次4-检索就绪-测试报告-2026-08-28.md`）· **批次5 阶段A 身份与范围绑定 ✅**（MCP 用户级密钥+开放库+库级检索范式+运行时 kbIds 注入+四层解析+官方默认 seeding+MCP 删 legacy 回落；方案 `16-…`，报告 `17-…`）· **批次6 检索终态 ✅**（KB 检索 tab+独立检索菜单下线+域绑定退役解析三层化；老链路后端保留待批次8 算子化后处置；方案 `18-…`，报告 `19-…`）· **批次7 MCP 工具族 ✅**（六件套+工具开关/描述可编辑+MCP 接入独立页+FastMCP 3.x 升级；initialize 指令注入为已知限制待升级收口；报告 `20-…`）

---

## 9. 检索架构决策（2026-08-28，用户拍板）

| 决策点 | 结论 |
|---|---|
| 检索链路统一 | **只保留范式编排链路**；固定检索链路（SearchService 九步管线）在能力补齐算子化 + 官方默认范式复刻后**彻底删除**（不留冻结兼容期） |
| 范式与 KB 的关系 | **菜谱+运行时范围**两层解耦：范式不含 KB（通用菜谱，可复用分享）；KB 可设默认范式（库级偏好）；搜索时现场指定库组合。scope_resolve 演进为：图内可写死（专属用法）或留空（运行时按 显式指定 > 库级默认 > 领域默认 注入） |
| MCP 用户化 | **单实例 + 用户级接入密钥**：用户在 UI 生成/吊销密钥、管理开放库范围与工具描述；Agent 持钥访问只见该用户的库（复用 KbAccessService 授权模型） |
| MCP 工具族 | list_knowledge_bases / search_knowledge / list_documents / get_document / get_segment_fulltext |
| 实施顺序 | 检索就绪（批次4 原计划）→ A（身份与绑定模型）→ B（MCP 工具族+管理）→ C（链路统一+固定链路删除） |

现状调研报告（双链路/范式模型/KB scope/MCP 全貌）见调研结论存档于本会话；关键锚点：
范式表 `operator_paradigm(_version)`+域绑定 002 DDL；范围算子 kbIds 设计期冻结 ScopeResolveOperator.java:17-22；
MCP 零鉴权匿名（仅 public KB）mcp_server/server.py；固定链路四能力缺口=树导航/语义缓存/多查询扩展/级联重排。

---

## 10. 批次8 挖掘×检索算子重审（2026-08-29，需求定稿）

| 文档 | 定位 | 当前效力 |
|---|---|---|
| [21-批次8-挖掘检索配套范式库-需求说明](21-批次8-挖掘检索配套范式库-需求说明-2026-08-29.md) | 原始需求、背景和历史初案 | 保留需求来源；方案部分不得直接实施 |
| [22-批次8-算子全景与两类配套端到端](22-批次8-算子全景与两类配套端到端-2026-08-29.md) | 第一轮算子盘点和历史讨论稿 | 部分结论已推翻，仅作分析材料 |
| [23-批次8-挖掘检索算子重审-决策与待讨论清单](23-批次8-挖掘检索算子重审-决策与待讨论清单-2026-08-29.md) | 历史决策账本/多轮恢复锚点 | 用于追溯“为什么”；不替代实施契约 |
| [24-批次8-挖掘侧算子与配套范式-需求设计](24-批次8-挖掘侧算子与配套范式-需求设计-2026-08-29.md) | 批次8历史挖掘实施基线（已完成） | 算子总账、逐算子契约、三面资产、4 套预置、clean break 和验收；非当前需求源 |
| [25-批次8-检索侧算子与Agentic工具-需求设计](25-批次8-检索侧算子与Agentic工具-需求设计-2026-08-29.md) | 批次8历史检索实施基线（已完成） | 算子总账、逐算子契约、EvidenceResponse、Agentic MCP、2 套预置和验收；非当前需求源 |

当前已锁定：通用默认挖掘线不含生成式 LLM；`enrich`、`discourse_line`、当前 contextual 算子退出默认正式线；`retrieval_unit_build` 向确定性 `retrieval_unit_project` 重构；不新增独立 `document_profile_build`；查询不逐文件遍历，命中后才按候选文件结构决定全文/父章节/邻段等返回粒度。

最新确认：检索表示与原始证据分层；取消 `document_route` 名称；召回后的 canonical target 解析、原文读取和父章节/邻段/表头扩展由 `evidence_hydrate` 负责，再交给 `assemble` 合并预算。

最新确认：embedding 不是 pipeline 级单一 mode，而是一套可配置 policy；系统为不同 retrieval unit 类型提供固定默认 strategy，用户可在算子参数中覆盖。一个 embedding 节点可按类型执行 `skip/isolated/structural/contextualized/late_chunking`，并冻结每条向量的真实策略和 profile。

最新确认：新增可选 `query_expansion_generate`；按 unit 类型使用固定默认 eligibility 并允许参数覆盖；每个 alias 必须有可验证 answer span、绑定 canonical source target，且只能作为 FTS/dense 搜索入口，命中后由 `evidence_hydrate` 返回源证据。默认不进入零 LLM 基础线。

最新确认：全文/父块/邻窗统一作为 `evidence_hydrate` 的可配置 expansion policy；不写死文档大小。新增可选 `hierarchical_summary_generate`，基于真实标题树生成带 source refs 的 summary alias，仅用于长文档全局增强。真正 RAPTOR 暂不建设，也不得用普通结构摘要冒充。

最新确认：本批不建设 GraphRAG；实体/本体研究代码保留但产品不呈现、不进预置；`discourse_line` 与当前段关系版 `graph_expand` 成对退役并在本次 clean break 中直接删除；确定性结构扩展统一由 `evidence_hydrate` 负责，`assemble` 删除隐藏关系扩展。

最新确认：当前只有一个文本 embedding 模型，query 每次只向量化一次；不同检索单元仅改变知识侧 input strategy，不建设多模型/profile 分路召回。

最新确认：FTS 与 dense 都保留并默认并行，按 eligibility 召回统一检索单元，通道内按 canonical evidence 聚合；融合层收敛为一个带可选静态权重的 RRF，`weighted_rrf` 合并、`identity` 退役；重排保留专用 `model_rerank`，`llm_rerank` 仅留实验代码且产品不呈现，`score_rerank/rerank_post` 不进入正式能力。

最新确认：`evidence_hydrate` 只对 Top-N 按证据类型、确定性结构和 token 预算物化原段/父块/邻窗/表格/全文等内部证据；`assemble` 才是 MCP 最终输出投影。正常 MCP 响应收敛为 `query + evidence[] + has_more`，暴露知识库名、文件名、库内路径、章节/页码及不透明 evidence/document ref，不暴露点、边、切片/检索单元 ID、score chain 和 evidence groups；通过 `get_evidence(ref)` / `get_document(document_ref)` 渐进式获取准确原文或更多文件内容。

最新确认：结构化知识采用“搜索表示、结构化投影、原始证据”三面并存。检索单元用于模糊发现，但不是唯一消费形态；表格等稳定 schema 资产还需通过 `asset_ref + schema-bound DSL` 直接查询。metadata 作为 FTS/dense 的确定性 filter，不另设 `metadata_filter` 算子；`asset_persist` 同时持久化搜索表示、结构索引、typed asset 和 readiness 能力事实。

最新确认：采用用户本地 Agent 驱动的渐进式闭环，不在服务端增加 LLM `query_plan` 或自然语言转 SQL/DSL。Agent 先用 `search_knowledge` 模糊发现，再用 `inspect_knowledge` 获取真实 schema、关系和能力，随后调用 `navigate_structure` 或 `query_structured_asset`，并根据结构化错误继续修正。服务端新增确定性 `structure_navigate` 和 `structured_query`；不新增召回前猜章节的 `tree_navigate`，legacy `TreeNavigator` 随固定链退役；不新增统一 `retrieval_route`。

最新确认：现有 `query_understanding` 直接删除，产品和官方预置不再呈现，也不建设替代算子。基础输入清洗归 API 边界，分词/同义词归 FTS analyzer，query embedding 归 `query_embed`，复杂问题拆解、歧义判断、显式 filters 和工具选择归用户本地 Agent；runtime intent 不再驱动线上隐藏路由。

最新确认：本批检索运行时不承担生成式 LLM。`multi_query`、HyDE、`llm_rerank` 及其提示词/模板/预置直接删除，不建设服务端替代或 fallback；`query_embed` 和专用 `model_rerank` 不属于生成式 LLM，继续保留。本地 Agent 通过多轮 `search_knowledge` 完成问题拆解、改写和反馈式再检索；挖掘侧两个可选离线 LLM 算子不受影响。

最新确认：`collect` 不是多路收集或正式输出算子，只做候选截断，本次 clean break 直接从代码、算子目录和所有范式中删除。评测范式直接声明 FTS/dense/RRF/model rerank 的 candidates slot 为输出，`eval_at_k` 由 evaluation harness 管理；多路融合继续只由 RRF 负责，MCP 分页不属于 `collect`。

最新确认：保留 `assemble` 名称但整体重写为零外部读取、零 LLM 的确定性最终证据投影。输入改为 hydrated evidence，输出改为极简 `EVIDENCE_RESPONSE`；只做 canonical/source-span/父子包含合并、顺序保持、最终条数/token 预算、opaque ref 与授权来源投影。旧 ContextPack、回库、图/RST、意图分类、冲突、suggestions 和字符相关性压缩退出。

最新确认：`search_knowledge` 本批不增加 offset/page/cursor。`evidence.truncated` 表示应按 ref 取完整原文，顶层 `has_more` 只表示有已知其他证据因最终预算未返回；Agent 通过更明确 query、filters、within、get_evidence/get_document 或结构工具继续取证。稳定列表和结构化结果在各自工具中分页。

最新确认：冷启动库收敛为 4 套挖掘范式、2 套检索范式。轻量关键词资产配关键词证据检索；标准混合资产配标准混合证据检索并作为默认；问题别名增强和长文档全局增强复用标准混合检索并标记实验。small-to-big、表格直查、结构导航是通用策略/工具，纯向量等只作评测图，不按资产类型排列组合复制生产范式。具体字段和参数不再逐项要求用户确认，进入最终实施指南。

最新确认：当前尚未生产且测试数据库可清理，P8 不建设正式晋级制度，P9 采用 clean break。无需 deprecated 周期、兼容层、旧 manifest/资产迁移、双链路或旧链 fallback；直接删除退役实现和旧数据，以新 schema、新 seed、4+2 范式全量重建并重新挖掘测试库。entity/ontology/GraphRAG 研究代码按此前决定保留但不呈现、不消费；所有清库操作必须有严格测试环境保护。

下一步：产品级讨论和实施需求定稿已经完成。后续开发按 24（挖掘）与 25（检索）分侧实施；跨侧字段、readiness、public ref 和 4+2 范式必须联调，不得按 21/22 旧方案恢复已退役能力。

### 50 · 删除体系与快照生命周期设计（2026-09-16）

内网实测暴露删除三问题（软删无恢复却挡名/文件夹仅叶子不可用/范式僵尸）后定稿：软删全面退役，统一硬删管线（整库/文件夹级联/文档批量三入口，共享快照与 MinIO 对象引用计数回收），快照 DEPRECATED→7天→物理回收 + 指纹命中复活。删除语义=从所有能看到它的地方同时消失；防误删靠确认门槛（整库输入全名）。详见 `50-删除体系与快照生命周期-设计-2026-09-16.md`。
