# AC3 人工核对表：标题候选的钩子类型覆盖

核对对象：`samples/outputs/s01.json`、`s02.json`、`s03.json` 里的 `draft.title_candidates`。
每一份样例给 3 个标题候选，按模板要求分别用**提问式 / 数字式 / 场景式**三种钩子，且每种只出现一次。

判定链路是「模板定义 → 机器分类 → 标签对账」：钩子的词表与优先级写在模板
`prompts/ops/copy_xiaohongshu/v1.md` 的 `constraints.hook_types` 里，
`rules.classify_hook()` 按这份 spec 算出每个标题**实际**属于哪种钩子；
生成结果自带的 `hook` 字段只用来和计算结果对账，不参与判定。
本表的「计算分类」列取自 `docs/checks/postcheck.log` 的 `AC3-hook-coverage` 行。

## 一、逐样例核对表

| 样例 | 标题 1 | 标题 2 | 标题 3 | 声明标签 | 计算分类 | 一致 |
| --- | --- | --- | --- | --- | --- | --- |
| S01 | 联合专场分享会怎么报名？流程一次讲清 | 3个环节讲清联合专场分享会 | 下班后来活动现场还能聊什么 | question / number / scene | question / number / scene | 是 |
| S02 | 政策解读专场怎么报名？流程一次讲清 | 3个环节讲清政策解读专场 | 下班后来活动现场还能聊什么 | question / number / scene | question / number / scene | 是 |
| S03 | 跨区域供需对接怎么报名？流程一次讲清 | 3个环节讲清跨区域供需对接 | 下班后来活动现场还能聊什么 | question / number / scene | question / number / scene | 是 |

## 二、判读依据（判据来自模板，不是代码里的词表）

| 钩子类型 | 模板里的判据 | priority | 本次样例命中的字面证据 |
| --- | --- | --- | --- |
| 提问式 question | `ends_with: [？, ?]` 或 `marks: [怎么, 如何, 为什么, …]` | 1 | 标题 1 均含「怎么」，其中「怎么报名？」也命中问号收尾 |
| 数字式 number | `leading_digits: true` 或 `numeral_pattern`（中文数字+量词，中间允许空白） | 2 | 标题 2 均以阿拉伯数字「3」开头 |
| 场景式 scene | `marks: [下班后, 周末, 午后, 午休, 通勤, …]` | 3 | 标题 3 均含「下班后」 |

优先级 question > number > scene：一个标题若同时命中多种，`classify_hook()` 返回全部命中，
检查器看到多于一个就报 error（不按优先级悄悄挑一个），所以「各一种」是被规则保证的结论。

## 三、核对结论

- 三组样例各 3 个候选，共 9 个标题，计算分类分布为：提问式 3 个、数字式 3 个、场景式 3 个，
  每组内部三种钩子各出现且仅出现一次，满足 AC3 的覆盖要求。
- 9 个标题的字数（含标点/不含标点）分别是 18/17、13/13、13/13；17/16、12/12、13/13；
  18/17、13/13、13/13，两种口径全部不超过 20 字上限。
- 每个标题的计算分类都与声明标签一致，且都能给出字面证据，
  所以这不是「我们自己贴的标签」，而是按模板 spec 可复算的判定。

## 四、人工与机器口径的一致性

- 人工看的是「这个标题读起来像不像提问 / 数字 / 场景」，机器看的是「按模板 spec 算出来的分类」；
- 两者在本批样例上一致：人工判读为提问式的 3 个标题都命中疑问词，
  判读为数字式的 3 个标题都以数字开头，判读为场景式的 3 个标题都命中场景词。
- 复核方法：`python -m pytest tests/test_ac3_hook_coverage.py -v`。
  其中 `test_each_title_classifies_to_exactly_one_type` 断言每个标题只归一类，
  `test_editing_template_file_changes_classification` 改模板里的场景词后断言结论随之变化，
  `test_rules_module_has_no_hardcoded_hook_vocabulary` 断言代码里没有硬编码词表，
  `test_manual_check_table_lists_every_title` 验证本表与样例标题文本一致。
