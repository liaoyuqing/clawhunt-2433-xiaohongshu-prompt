# 小红书活动笔记提示词（ops.copy.xiaohongshu）

会员空间平台官方账号的小红书活动笔记提示词模板 v1，外加一个可运行的后置检查器。

- **feature_code**：`ops.copy.xiaohongshu`
- **模板文件**：`prompts/ops/copy_xiaohongshu/v1.md`
- **话题标签池**：`configs/hashtag_pool.yaml`
- **样例（3 组虚构输入 → 输出）**：`samples/inputs/`、`samples/outputs/`
- **写作规则说明**：`docs/WRITING-RULES.md`
- **AC3 人工核对表**：`docs/AC3-HOOK-MANUAL-CHECK.md`

## 一、这个仓库解决什么

工单要求写一篇「会员空间平台官方账号口吻」的活动笔记提示词，并且要在生成侧把硬约束兜住：
标题 3 个且 ≤20 字（三种口径都要满足）、正文 300–800 字且 3–6 个分点、emoji ≤8 个、话题标签 5–10 个且只能来自标签池、
配图 3–6 条且不得涉及企业标识与人像、结尾固定引导语、全文无链接、不承诺效果、费用只原样引用，
输出为 L2 草稿进入复核队列。

本仓库把这套要求做成三件可运行的东西：

1. **模板 + 加载器**：模板把阈值写在自己的 front-matter 里，加载器校验模板自洽并渲染提示词；
2. **生成侧**：模型网关接口桩（对接 S5-GW），本地确定性地产出 L2 草稿；
3. **后置检查器**：对产出的草稿逐条判定，任何一条不满足都记为 error。

**阈值与钩子词表只有一处来源**：模板 front-matter 的 `constraints` 段。加载器校验它，
检查器读它来判定，测试读它来构造反向对照。改阈值或改钩子定义都只改模板一处——
`app/prompts/rules.py` 里没有任何一个具体场景词或疑问词，
`classify_hook()` 完全按模板传进来的 spec 计算分类。

## 二、依赖与运行环境

| 项 | 值 |
| --- | --- |
| Python | 3.11+（本仓库在 3.11 上验证） |
| 运行期依赖 | PyYAML（唯一必需） |
| 开发依赖 | pytest、ruff |
| 操作系统 | 跨平台；Windows / Linux / macOS 均可 |

**不依赖任何数据库、中间件或外部服务**，也不引入任何向境外发送数据的第三方 SDK。
模型网关在未配置时使用本地接口桩，不发起网络请求。

### 安装

`@bash
python -m venv .venv
# Windows:
.venv\Scripts\python.exe -m pip install -r requirements.txt
# Linux / macOS:
.venv/bin/python -m pip install -r requirements.txt
`@

或者用 uv（更快，缓存同盘时依赖可硬链接复用）：

`@bash
uv venv .venv --python 3.11
uv pip install --python .venv/Scripts/python.exe -r requirements.txt
`@

## 三、运行与测试命令

下面的命令都在仓库根目录执行。`.venv\Scripts\python.exe` 换成 `.venv/bin/python` 即 Linux/macOS。

### 1. 模板校验（AC1）

`@bash
python -m app.prompts.loader --check
`@

预期输出：

`@text
OK 模板校验通过: prompts/ops/copy_xiaohongshu/v1.md
   feature_code: ops.copy.xiaohongshu   version: v1
   输入槽位 7 个: activity_name, activity_date, venue, audience, highlights, fee_text, activity_keywords
   必填槽位: activity_name, activity_date, venue, audience, highlights
   约束: 标题 3 个/<= 20 字; 正文 300-800 字/3-6 分点; emoji <= 8; 标签 5-10; 配图 3-6; 结尾引导「通过官方小程序搜索报名」; 等级 L2
`@

模板不合法时退出码为 2，并打印具体是哪个字段、期望什么。

### 2. 重放样例（生成 + 检查 + 固化输出）

`@bash
python scripts/replay_samples.py
`@

预期：3 个样例全部 PASS，退出码 0，`samples/outputs/` 下生成 s01.json / s02.json / s03.json。
同样的输入一定得到同样的输出（桩网关内部是确定性拼装），所以这个命令可以随时重跑复核。

### 3. 后置检查器（AC2 / AC4）

`@bash
python -m app.prompts.postcheck
`@

默认读取 `samples/outputs/` 下固化的样例输出，并**用当前检查器重新跑一遍**（不信任文件里写好的结论）。
预期：3 个样例各 12 项检查全部 OK，汇总行 errors=0，退出码 0。

加 `--run` 则先用桩网关重跑生成再检查：

`@bash
python -m app.prompts.postcheck --run --json docs/checks/postcheck.json
`@

### 4. 测试

`@bash
python -m pytest -v
python -m ruff check .
`@

预期：115 个用例全部通过，ruff 报告 All checks passed。

### 5. 一键跑完（可选）

`@bash
python scripts/run_all_checks.py
`@

依次跑 7 步（加载器校验 / 渲染提示词 / 重放样例 / 后置检查 / pytest / ruff / AC 证据表）
并把每一步的原始输出写到 `docs/checks/`。清单另跑 `python scripts/manifest.py`——它必须在所有日志落盘后执行。

## 四、目录结构

`@text
prompts/ops/copy_xiaohongshu/v1.md   模板 v1（front-matter + 提示词正文）
configs/hashtag_pool.yaml            话题标签池（分组 + 活动关键词来源说明）
app/
  config.py                          只读环境变量配置
  prompts/rules.py                   判定原语：字数/emoji/URL/钩子分类/承诺/金额（纯逻辑，无词表）
  prompts/loader.py                  模板加载器 + front-matter 校验 + 渲染 + CLI
  prompts/postcheck.py               后置检查器（13 项判定）+ 标签池读取 + CLI
  services/gateway.py                模型网关接口桩（对接 S5-GW）
  pipeline.py                        编排：加载 → 渲染 → 生成 → 入队 → 检查
samples/
  inputs/sample-01..03.json          3 组虚构输入
  outputs/s01..03.json               3 组输出样例（含检查器结论）
scripts/
  render_prompt.py                   渲染后的提示词落盘（3 份，可逐字节复现）
  replay_samples.py                  一键重放，固化样例输出
  run_all_checks.py                  一键跑齐所有检查并落日志
  manifest.py                        生成 sha256 清单（LF 换行，可 sha256sum -c）
tests/                               pytest 用例，覆盖 AC1-AC4（含反向对照）
docs/
  WRITING-RULES.md                   写作规则说明
  AC3-HOOK-MANUAL-CHECK.md           AC3 人工核对表
  checks/                            真实运行输出日志
`@

## 四之一、标题字数的三种口径

同一个标题，不同统计方式给出的数不一样，含 ASCII 串时尤其明显。检查器**三种都判**：

| 口径 | 函数（`app/prompts/rules.py`） | 排除 | 计入 |
| --- | --- | --- | --- |
| 码点·含标点 | `count_chars` | 空白字符 | 汉字、字母、数字、emoji、标点 |
| 码点·不含标点 | `count_chars_excluding_punct` | 空白 + Unicode `P*`/`Z*` | 汉字、字母、数字、emoji、非标点符号 |
| 词·不含标点 | `count_words_cjk` | 空白 + `P*`/`Z*`，且连续 ASCII 字母数字串整体算 1 | 汉字、emoji 各算 1；`20`、`AI`、`AIGC` 各算 1 |

- 在 `all_of_with_punct_excl_punct_and_words` 口径下，**任一**口径超 20 即报 error。
- 检查器日志同时给出三个数：`标题长度 [18/17/17, 13/13/13, 13/13/13]（码点含标点/码点不含标点/词）三口径均 <= 20`。
- 口径声明在模板 `constraints.title_count_scope`，取值由加载器校验；
  `with_punct` / `without_punct` / `both_with_and_without_punct` 供将来对接确定的发布端时收窄。
- 三种口径恒有 `词 <= 码点不含标点 <= 码点含标点`，所以合取实际绑定码点含标点这一条；
  另两条的作用是把「按词算只有 14」这类事实一并打出来，避免评审只看一个数产生误读。

## 五、与 S5-GW 的对接点（重要）

本单依赖 **S5-GW（模型网关与 AI 复核队列）**。工单允许先用接口桩或 mock 先行，
因此当前仓库里的网关是**接口桩（Stub）**，不发起任何网络请求、不向境外发送任何数据。

对接点集中在 `app/services/gateway.py` 一个文件，三个位置：

| 对接点 | 当前实现 | 接入真实网关时怎么改 |
| --- | --- | --- |
| 1. 生成调用 | `ModelGateway.generate_draft()` 内部走 `_stub_generate()`，本地确定性拼装草稿 | 换成 POST {gateway_base_url}/v1/generate，请求体见文件头注释 |
| 2. 复核队列 | `ModelGateway.enqueue_review()` 内部走 `_stub_enqueue()`，返回本地稳定队列编号 | 换成 POST {gateway_base_url}/v1/review-queue |
| 3. 连接配置 | `app/config.py` 从环境变量读 `MODEL_GATEWAY_BASE_URL` / `MODEL_GATEWAY_API_KEY` / `MODEL_GATEWAY_MODEL` | 配置真实网关地址与凭据即可，无需改代码 |

配置了 `MODEL_GATEWAY_BASE_URL` 之后，`ModelGateway` 仍会因为没有实现真实分支而抛
`GatewayError`，**不会静默发出请求**——这是刻意的，避免误连外部服务。
真实分支实现后，把 `stub` 参数置为 False 即可切过去，调用方（`app/pipeline.py`）无需改动。

### 只读环境变量

| 变量 | 默认值 | 作用 |
| --- | --- | --- |
| `OPS_XHS_TEMPLATE` | `prompts/ops/copy_xiaohongshu/v1.md` | 模板路径 |
| `OPS_XHS_HASHTAG_POOL` | `configs/hashtag_pool.yaml` | 标签池路径 |
| `OPS_XHS_SAMPLES_DIR` | `samples` | 样例目录 |
| `MODEL_GATEWAY_BASE_URL` | 空 | 网关地址；为空即用接口桩 |
| `MODEL_GATEWAY_API_KEY` | 空 | 网关凭据 |
| `MODEL_GATEWAY_MODEL` | `stub-writer-v1` | 模型名 |

## 六、数据与合规

- 样例内容**全部虚构**：活动名、场地、环节、企业名均为杜撰，不含真实品牌或真实人物；
- 交付物里**不出现客户名称**，统一用「会员空间平台」这一角色名；
- 样例输出里**不含任何 URL 或引流话术**，由检查器的 `AC4-no-url` 项把关；
- 配图建议**不涉及会员企业 logo 与未授权人像**，由 `image-forbidden-terms` 项把关；
- 不承诺效果（无「保证对接成功」类表述），由 `no-effect-promise` 项把关；
- 费用只原样引用输入的 `fee_text`，模型不计算金额，由 `fee-verbatim` 项把关。

## 七、证据文件清单

| 文件 | 内容 | 对应验收标准 |
| --- | --- | --- |
| `docs/checks/loader-check.log` | 模板加载器校验的真实输出 | AC1 |
| `docs/checks/postcheck.log` | 后置检查器对 3 组样例的真实输出 | AC2 / AC4 |
| `docs/checks/replay.log` | 一键重放样例的真实输出 | AC2 |
| `docs/checks/pytest.log` | pytest 全量输出 | AC1–AC4 |
| `docs/checks/ruff.log` | ruff 静态检查输出 | 工程质量 |
| `docs/checks/ac-evidence.log` | 机器可读的 AC / 状态项 / 期望 / 实测 / 证据对照表 | 全部 |
| `docs/AC3-HOOK-MANUAL-CHECK.md` | AC3 人工核对表（样例 × 标题 1/2/3 × 钩子类型） | AC3 |
| `docs/WRITING-RULES.md` | 写作规则说明 | 交付物 |
| `samples/outputs/s01..03.json` | 3 组样例的输入、输出与检查结论 | AC2 / AC3 / AC4 |

## 八、测试覆盖与反向对照

115 个 pytest 用例分四组：

| 文件 | 用例数 | 覆盖 |
| --- | --- | --- |
| `tests/test_ac1_loader.py` | 11 | 模板加载、槽位渲染、必填槽位缺失、front-matter 缺失 / 非法 YAML / 未知字段、钩子 spec 数量不匹配 / 无判定依据 / priority 重复 |
| `tests/test_ac2_postcheck.py` | 49 | 3 组样例 13 项检查全过、标题三口径 ≤20 字、固化结论与现场重跑一致，以及 17 个反向对照 |
| `tests/test_ac3_hook_coverage.py` | 25 | 模板 spec 驱动分类、每个标题唯一归类、声明标签对账、改模板即改结论、代码无硬编码词表、人工核对表与样例同步 |
| `tests/test_ac4_no_url.py` | 30 | 3 组样例全文无 URL、9 种 URL 形态的反向对照（含不在任何白名单里的后缀）、结构式判定与文件名排除、引流话术反向对照 |

**反向对照**是这个仓库的重点之一：安全类需求光有全绿用例证明不了「检查会变红」，
所以每个关键约束都配了故意做坏、且断言检查器必须报 error 的用例：

- 标题改成 22 字 → `AC2-title-length` 报错；
- 标题做成「含标点 21 字、不含标点 20 字」（只在按字符截断的发布端超限） → `AC2-title-length` 报错；
- 标题做成「含标点 23 字、不含标点 22 字」（两种口径都超限） → `AC2-title-length` 报错；
- 删掉一个标题 → `AC2-title-count` 报错；
- 把提问式的 hook 标成 number → `AC3-hook-coverage` 报错；
- 标题改成「会员空间平台年度活动回顾」（零命中任何钩子） → `AC3-hook-coverage` 报错；
- 标题改成「3个环节讲清流程？」（同时像数字式与提问式） → `AC3-hook-coverage` 报错；
- 标题内容不动、只把标签贴错 → `AC3-hook-coverage` 报错（标签不能替代判定）；
- 加一个池外标签「#完全无关的蹭热点标签」 → `hashtag-source` 报错；
- 标签只剩 2 个 → `hashtag-count` 报错；
- 正文塞 9 个 emoji → `emoji-limit` 报错；
- 正文改成一句话 → `body-length` 报错；
- 正文拆成 9 段 → `body-points` 报错；
- 配图写「会员企业的 logo 墙」 → `image-forbidden-terms` 报错；
- 配图写「嘉宾正面人像特写」 → `image-forbidden-terms` 报错；
- 删掉结尾引导语 → `closing-cta` 报错；
- 加一句「本场活动保证对接成功」 → `no-effect-promise` 报错；
- 加一句「合计费用 980 元」 → `fee-verbatim` 报错；
- 把 fee_text 改写成「免费」 → `fee-verbatim` 报错；
- 把状态改成 published → `review-level` 报错；
- 正文塞 5 种形态的 URL → `AC4-no-url` 报错；
- 加一句「扫码进群领取资料」 → `AC4-no-url` 报错。

## 九、许可证与数据声明

- 仓库内所有样例数据均为虚构，仅用于本单的功能验证。
- 未包含任何真实企业信息、真实个人信息、密钥或客户名称。
