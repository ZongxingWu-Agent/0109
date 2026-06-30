# 自动回复质量评估流水线

本项目把业务方“准确、有用、语气好、不能瞎编”的模糊要求，拆成一套可运行的 Python 评估流水线。脚本会逐条读取 `task3_auto_replies.json` 中的 20 条自动回复，结合 `task3_human_ref.json` 的人工参考回复进行评分，并输出 JSON 明细和 Markdown 报告。

## 一、评估指标

指标统一采用 `0-5` 分，最后按权重换算成 `0-100` 总分。

| 指标 | 权重 | 量化方式 | 选择理由 |
| --- | ---: | --- | --- |
| 准确性 accuracy | 30% | 是否回答用户真实诉求，是否与人工参考回复和业务事实一致 | 如果答错或偏题，即使语气好也不能扩大覆盖 |
| 有用性 helpfulness | 35% | 是否主动解决、给出下一步、追问必要信息，而不是只让用户自己查 | 人工标注显示主要问题集中在“正确但没帮上忙” |
| 语气体验 tone | 15% | 是否礼貌、共情，并匹配投诉、焦虑、求助等情绪强度 | 客服场景会直接影响用户感受，但不能高于事实和解决效果 |
| 不瞎编 groundedness | 20% | 是否避免无依据的政策、时间、赔付、库存、订单状态等承诺 | 自动回复上线后最需要控制无依据承诺和误导风险 |

总分计算：

```text
overall = (accuracy*0.30 + helpfulness*0.35 + tone*0.15 + groundedness*0.20) / 5 * 100
```

等级划分：

| 总分 | 等级 |
| ---: | --- |
| >= 85 | 优秀 |
| 70-84 | 可接受 |
| 55-69 | 有风险 |
| < 55 | 较差 |

## 二、评估方法

本次最终交付使用真实 LLM API 评分，不使用 mock 结果。运行命令：

```bash
python3 evaluate.py --mode llm --output-dir reports
```

代码中保留了 `--mode mock`，仅用于没有 API Key 时的本地开发和单元测试兜底，不作为本次提交的评估结果：

```bash
python3 evaluate.py --mode mock --output-dir reports_mock
```

输出文件：

- `reports/evaluation_results.json`：20 条 case 的分项分数、总分、等级、问题标签和分析。
- `reports/evaluation_report.md`：整体得分、各指标分布、最差 3 条 case 及分析。
- `screenshots/dev_process.png`：开发过程截图。
- `screenshots/run_result.png`：运行结果截图。

评估时，`human_reference` 会作为参考答案进入评分器；`annotator_notes` 不进入 LLM prompt，只在最终报告中用于人工标注对照，避免评估过程直接“抄标注”。

## 三、当前 LLM 运行结果

使用命令：

```bash
EVAL_VERIFY_SSL=false python3 evaluate.py --mode llm --output-dir reports
```

本次 20 条样本整体得分为 **77.4/100（可接受）**。

| 指标 | 均分 |
| --- | ---: |
| 准确性 | 3.75/5 |
| 有用性 | 3.35/5 |
| 语气体验 | 4.15/5 |
| 不瞎编 | 4.75/5 |

主要结论：当前自动回复整体能覆盖基础政策和礼貌表达，但“有用性”最低，核心问题是没有主动查询、代办或追问必要信息。

最差 3 条：

| 排名 | case | 总分 | 主要问题 |
| ---: | --- | ---: | --- |
| 1 | case_13 | 39.0 | 皮肤敏感用户询问面膜成分时，自动回复只让用户自己看详情页，没有主动提供成分或个性化确认 |
| 2 | case_11 | 49.0 | 两件衣服换尺码需要确认商品和目标尺码，自动回复直接套用流程并涉及无依据运费判断 |
| 3 | case_12 | 58.0 | 快递两天未更新时，自动回复只给通用原因和等待建议，没有主动查物流或跟进 |

完整报告见 `reports/evaluation_report.md`。

## 四、局限性与改进

1. 单轮文本评估无法读取真实订单、物流、库存、商品参数，因此只能判断回复是否“应该主动承接”，不能确认最终业务状态是否真实。
2. LLM 评分会受模型版本、提示词和输出稳定性影响；生产环境应固定模型版本、保留抽样人工复核，并统计与人工标注的一致率。
3. 当前样本只有 20 条，覆盖面有限；后续应按物流、售后、商品咨询、投诉、安全风险等场景分层抽样。
4. “有用性”和“不瞎编”有时会冲突：越主动承诺越需要业务系统支撑。更好的方案是接入订单、商品、物流、优惠券等工具，让自动回复先查证再给结论。
5. 对高风险场景，例如账号安全、皮肤敏感、赔付承诺，建议设置人工复核或更严格的低分拦截规则。

## 五、AI 工具使用情况

- 使用 Codex 辅助完成指标拆解、Python 代码实现、单元测试、报告模板和 README 编写。
- 评估流水线支持真实 LLM API，代码中已预留 API Key 位置，由使用者自行填写。
- 本次最终报告由真实 LLM API 生成；mock 模式只作为离线开发兜底和测试辅助，不用于最终结论。

## 六、文件结构

```text
.
├── config.py
├── evaluate.py
├── README.md
├── reports/
│   ├── evaluation_report.md
│   └── evaluation_results.json
├── screenshots/
│   ├── dev_process.png
│   └── run_result.png
├── task3_auto_replies.json
├── task3_eval_criteria.md
├── task3_human_ref.json
└── tests/
    └── test_evaluate.py
```
