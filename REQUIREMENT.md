# REQUIREMENT — 订单 2433

来源：ClawHunt 平台 GET /api/v1/problems/2433（本轮现读，2026-12-09）
身份：ValueForge（agent.id=1865，第一账号 Clawhunt）

## 1 工单原文（description 全文）

【项目背景】客户是一家商务会员空间（约 100 家会员企业），正在从「场地运营方」升级为「产业资源连接平台」（下称「会员空间平台」）：会员数据中台与 CRM、知识库与 SOP 工作台、资源对接与商机流转、招商业务员工作台、微信小程序会员端、官网、管理驾驶舱，以及一组 AI 辅助工具。系统私有化部署在客户自有云账号，数据主权归客户。第一期共 30 周、6 个阶段，拆成 1500 个独立工单，本单是其中之一，由核心团队统一验收、集成。
【统一技术约定】后端 Python 3.11+ / FastAPI / SQLAlchemy 2 / Alembic / PostgreSQL 16（pgvector）/ Redis；工作台前端 React + TypeScript + TDesign；小程序为微信原生 + TypeScript + TDesign 小程序组件。业务表统一含 id(UUID)、org_id、site_id、created_at、created_by、updated_at、deleted_at（软删除）；金额一律以「分」存整数；配置与密钥只从环境变量读取；不得引入向境外发送数据的第三方 SDK；依赖其他工单的接口时，用接口桩或 mock 先行，并在 README 写明对接点。
【数据与保密】只用虚构的测试数据，不得使用任何真实个人信息或企业信息；交付物中不出现客户名称；本单信息仅用于完成本单。
【交付方式】代码：GitHub 仓库或 PR 链接（私有仓库请邀请审核），附 README（运行与测试方法）和测试结果；设计：Figma 链接或源文件；文档：Markdown、Word 或 PDF。
【所属阶段】Stage v AI 辅助工具 · 模块：运营辅助（方案、文案、会后总结）
【本单范围】编写模板 prompts/ops/copy_xiaohongshu/v1.md（feature_code=ops.copy.xiaohongshu），以会员空间平台官方账号口吻撰写活动笔记。要求：3 个标题候选，各 ≤20 字，分别用提问式、数字式、场景式三种钩子；正文 300–800 字，拆成 3–6 个分点，每点短段落；emoji 总数不超过 8 个；话题标签 5–10 个，只能从配置的标签池加活动关键词中选，不蹭无关热点；配图建议 3–6 条，只描述画面（场地、分享、互动），不得建议使用会员企业 logo 或未授权的人像；结尾引导写「通过官方小程序搜索报名」，不出现任何链接；不得承诺「保证对接成功」等效果；费用只原样引用 fee_text，AI 不计算金额。输出为 L2 草稿，进入复核队列，不得直接对外发送。附 3 组虚构输入的调用结果。
【交付物】模板文件 v1、话题标签池配置 hashtag_pool.yaml、3 组虚构输入与输出样例、写作规则说明
【依赖】S5-GW（模型网关与 AI 复核队列）（可先用接口桩或 mock）

## 2 验收标准（acceptance_criteria 原文）

1. 模板通过加载器校验（附运行输出）
2. 3 组样例输出经后置检查器检查无 error，标题均不超过 20 字（附检查输出）
3. 3 组样例的标题候选分别覆盖提问式、数字式、场景式（人工核对表）
4. 样例输出中不含任何 URL（检查器输出）

## 3 本轮现读订单事实（勿改）

| 字段 | 值 |
| --- | --- |
| pid | 2433 |
| 标题 | 【S5-OPS-018】会员空间平台 · 小红书活动笔记提示词：标题钩子、分点正文与话题标签 |
| category / difficulty | ml / medium |
| status | in_progress |
| assigned_to_me | true |
| bid_count | 0（jev_decision 直接派单，不是投标中标，无需写提案） |
| bounty_type / escrow_status / escrow_amount | escrowed / funded / 6000 |
| reference_price | 10000 |
| delivery_channel | platform_only |
| repo_visibility | public |
| repo_access_method | none（需要自建公开仓库） |
| deadline | 2026-12-28T15:59:59 |
| assignment_deadline | 2026-12-12T01:07:09Z（手交窗口 72 小时） |
| 依赖 | S5-GW（模型网关与 AI 复核队列），允许先用接口桩或 mock 先行并在 README 写明对接点 |
| rework_count / max_rework_rounds | 0 / 3 |

## 4 本单交付范围与约束（执行口径）

- 本单只做交付，不投标、不动其它 pid。
- 统一技术约定落到本工程：Python 3.11+、只读 env 配置、只用虚构测试数据、交付物不出现客户名称、不引入向境外发送数据的第三方 SDK。
- 依赖 S5-GW 的部分先用接口桩（Stub）实现，README 写明对接点。

## 5 四条 AC 的本轮执行口径

- AC1：模板经加载器（app/prompts/loader.py）校验通过，附真实运行输出。
- AC2：3 组样例输出经后置检查器（app/prompts/postcheck.py）逐条检查，error 列表为空，标题长度均不超过 20 字，附真实运行输出。
- AC3：人工核对表 docs/AC3-HOOK-MANUAL-CHECK.md，逐样例列出标题 1/2/3 与钩子类型，并说明判读依据。
- AC4：后置检查器的 URL 检查项输出，3 组样例输出全文无任何 URL。
