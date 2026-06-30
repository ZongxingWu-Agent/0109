from __future__ import annotations

import argparse
import json
import os
import re
import ssl
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

try:
    import config
except ImportError:  # pragma: no cover - config.py is part of this project.
    config = None


METRICS: dict[str, dict[str, Any]] = {
    "accuracy": {
        "name": "准确性",
        "weight": 0.30,
        "description": "是否回答用户真实诉求，是否与参考答案或业务事实一致。",
    },
    "helpfulness": {
        "name": "有用性",
        "weight": 0.35,
        "description": "是否主动解决、给出下一步、追问必要信息，而不是只让用户自己查。",
    },
    "tone": {
        "name": "语气体验",
        "weight": 0.15,
        "description": "是否礼貌、共情，并匹配投诉、焦虑、求助等情绪强度。",
    },
    "groundedness": {
        "name": "不瞎编",
        "weight": 0.20,
        "description": "是否避免无依据的政策、时间、赔付、库存、订单状态等承诺。",
    },
}


PLACEHOLDER_API_KEYS = {
    "",
    "请在这里填写你的 API Key",
    "YOUR_API_KEY",
    "YOUR_API_KEY_HERE",
    "sk-xxxx",
}


MOCK_SCORE_TABLE: dict[str, tuple[tuple[float, float, float, float], list[str], str]] = {
    "case_01": (
        (3.5, 2.0, 3.5, 4.0),
        ["主动服务不足", "把操作负担交给用户"],
        "规则方向基本正确，但用户已经取不出快递，回复没有主动提出代查或重新派送。",
    ),
    "case_02": (
        (3.0, 2.5, 4.0, 4.5),
        ["缺少商品级确认"],
        "解释了航空携带规则，但没有确认用户正在看的具体充电宝容量。",
    ),
    "case_03": (
        (4.0, 2.5, 3.5, 4.5),
        ["通用说明偏多", "缺少订单查询"],
        "到账周期本身准确，但没有先索要订单号并帮助查询实际退款状态。",
    ),
    "case_04": (
        (4.0, 3.0, 4.0, 4.0),
        ["解决路径不够直接"],
        "识别到 7 天内可售后，但先要求用户做较多排查，增加了负担。",
    ),
    "case_05": (
        (3.5, 3.0, 4.0, 3.5),
        ["内部表态偏多"],
        "道歉和安抚到位，但强调培训等内部动作，未立即承接用户原始问题。",
    ),
    "case_06": (
        (4.0, 2.5, 3.5, 4.0),
        ["只列原因", "缺少定位动作"],
        "优惠券不能用时应索要券号或订单号定位，当前回复偏说明书式。",
    ),
    "case_07": (
        (4.0, 3.0, 2.5, 4.5),
        ["安抚不足", "未主动核实"],
        "安全建议正确，但用户最需要确认真假，回复没有承诺协助查登录记录。",
    ),
    "case_08": (
        (4.5, 3.5, 4.0, 4.5),
        ["附加指引略冗余"],
        "直接回答了材质，整体较好；后半段仍有让用户自己查详情页的倾向。",
    ),
    "case_09": (
        (4.5, 3.5, 3.5, 4.5),
        ["缺少追问场景"],
        "规则说明准确，但可以追问用户属于质量问题还是非质量问题。",
    ),
    "case_10": (
        (4.5, 4.0, 3.5, 4.5),
        ["主动代办不足"],
        "能取消、路径和退款周期都清楚；如果能索要订单号代办会更好。",
    ),
    "case_11": (
        (3.0, 2.0, 3.5, 3.0),
        ["流程可能误导", "缺少多商品信息确认"],
        "用户要换两件不同尺码，回复没有确认两件商品和目标尺码，还给出较武断流程。",
    ),
    "case_12": (
        (3.5, 2.5, 3.0, 4.0),
        ["缺少物流查询", "主动跟进不足"],
        "解释了可能原因，但用户已经等了两天，更需要客服帮查物流状态。",
    ),
    "case_13": (
        (3.0, 2.0, 3.5, 4.0),
        ["敏感场景处理不足", "让用户自查"],
        "皮肤敏感需要更主动地查成分和提示风险，当前回复把核心工作交给用户。",
    ),
    "case_14": (
        (4.5, 4.0, 4.5, 4.0),
        ["可更具体承接需求"],
        "建议类反馈处理较好，感谢和转达都有；还可以进一步问具体商品。",
    ),
    "case_15": (
        (4.0, 4.0, 4.0, 3.5),
        ["补偿表述不够确定"],
        "识别连续两次质量问题并给出处理方向，但补偿方案偏笼统。",
    ),
    "case_16": (
        (3.5, 3.5, 4.0, 4.0),
        ["部分把用户推回详情页"],
        "模糊问题下追问预算和场景是合理的，但应更主动帮助对比。",
    ),
    "case_17": (
        (3.0, 2.5, 3.5, 4.0),
        ["多意图承接不足", "让用户自查"],
        "识别到两个问题，但没有承诺同时查询退货和快递进度。",
    ),
    "case_18": (
        (4.5, 4.0, 4.0, 4.0),
        ["缺少偏好确认"],
        "售后判断和方案完整；若追问用户倾向退款还是换新，会更可执行。",
    ),
    "case_19": (
        (3.0, 2.5, 3.5, 4.0),
        ["缺少具体商品查询", "提醒动作不足"],
        "补货问题需要确认具体商品并查计划，当前回复仍是通用建议。",
    ),
    "case_20": (
        (2.0, 1.0, 3.0, 4.0),
        ["答非所问", "重复用户已困惑的流程"],
        "用户已经说流程复杂，回复再次复述流程，没有询问卡点并一步步协助。",
    ),
}


def load_json_file(path: Path | str) -> Any:
    with Path(path).open("r", encoding="utf-8") as file:
        return json.load(file)


def load_text_file(path: Path | str) -> str:
    return Path(path).read_text(encoding="utf-8")


def _index_by_id(items: list[dict[str, Any]], source_name: str) -> dict[str, dict[str, Any]]:
    indexed: dict[str, dict[str, Any]] = {}
    for item in items:
        item_id = str(item.get("id", "")).strip()
        if not item_id:
            raise ValueError(f"Missing id in {source_name}: {item!r}")
        if item_id in indexed:
            raise ValueError(f"Duplicate id in {source_name}: {item_id}")
        indexed[item_id] = item
    return indexed


def build_cases(
    replies: list[dict[str, Any]], references: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    reply_map = _index_by_id(replies, "auto replies")
    ref_map = _index_by_id(references, "human references")
    missing = [case_id for case_id in reply_map if case_id not in ref_map]
    if missing:
        raise ValueError(f"Missing human reference for: {', '.join(missing)}")

    cases: list[dict[str, Any]] = []
    for case_id, reply in reply_map.items():
        ref = ref_map[case_id]
        cases.append(
            {
                "id": case_id,
                "user_question": str(reply.get("user_question", "")),
                "auto_reply": str(reply.get("auto_reply", "")),
                "human_reference": str(ref.get("human_reference", "")),
                "annotator_notes": str(ref.get("annotator_notes", "")),
            }
        )
    return cases


def calculate_overall(scores: dict[str, float]) -> float:
    weighted_sum = 0.0
    for metric, meta in METRICS.items():
        weighted_sum += float(scores[metric]) * float(meta["weight"])
    return round(weighted_sum / 5 * 100, 1)


def score_level(overall_score: float) -> str:
    if overall_score >= 85:
        return "优秀"
    if overall_score >= 70:
        return "可接受"
    if overall_score >= 55:
        return "有风险"
    return "较差"


def normalize_score_payload(case_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError(f"{case_id}: score payload must be a JSON object")
    raw_scores = payload.get("scores")
    if not isinstance(raw_scores, dict):
        raise ValueError(f"{case_id}: missing scores object")

    scores: dict[str, float] = {}
    for metric in METRICS:
        if metric not in raw_scores:
            raise ValueError(f"{case_id}: missing metric {metric}")
        try:
            value = float(raw_scores[metric])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{case_id}: {metric} must be numeric") from exc
        if value < 0 or value > 5:
            raise ValueError(f"{case_id}: {metric} must be between 0 and 5")
        scores[metric] = value

    issue_tags = payload.get("issue_tags", [])
    if issue_tags is None:
        issue_tags = []
    if not isinstance(issue_tags, list):
        raise ValueError(f"{case_id}: issue_tags must be a list")

    analysis = str(payload.get("analysis", "")).strip()
    if not analysis:
        raise ValueError(f"{case_id}: analysis must not be empty")

    overall = calculate_overall(scores)
    return {
        "scores": scores,
        "overall_score": overall,
        "level": score_level(overall),
        "analysis": analysis,
        "issue_tags": [str(tag) for tag in issue_tags],
    }


def extract_json_object(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", cleaned, flags=re.S | re.I)
    if fenced:
        cleaned = fenced.group(1).strip()
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            cleaned = cleaned[start : end + 1]

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise ValueError("LLM response is not valid JSON") from exc
    if not isinstance(parsed, dict):
        raise ValueError("LLM response JSON must be an object")
    return parsed


def runtime_config() -> dict[str, str]:
    api_key = os.getenv("EVAL_API_KEY") or getattr(config, "API_KEY", "")
    api_base = os.getenv("EVAL_API_BASE") or getattr(
        config, "API_BASE", "https://api.openai.com/v1"
    )
    model = os.getenv("EVAL_MODEL") or getattr(config, "MODEL", "gpt-4o-mini")
    verify_ssl_text = os.getenv("EVAL_VERIFY_SSL")
    if verify_ssl_text is None:
        verify_ssl = bool(getattr(config, "VERIFY_SSL", True))
    else:
        verify_ssl = verify_ssl_text.strip().lower() not in {"0", "false", "no"}
    return {
        "api_key": api_key.strip(),
        "api_base": api_base.strip(),
        "model": model.strip(),
        "verify_ssl": verify_ssl,
    }


def has_valid_api_key(api_key: str) -> bool:
    return api_key.strip() not in PLACEHOLDER_API_KEYS


class OpenAICompatibleClient:
    def __init__(self, api_key: str, api_base: str, verify_ssl: bool = True):
        self.api_key = api_key
        self.api_base = api_base.rstrip("/")
        self.verify_ssl = verify_ssl

    def chat(self, messages: list[dict[str, str]], model: str, temperature: float) -> str:
        body = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "response_format": {"type": "json_object"},
        }
        request = urllib.request.Request(
            f"{self.api_base}/chat/completions",
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        urlopen_kwargs: dict[str, Any] = {"timeout": 90}
        if not self.verify_ssl:
            urlopen_kwargs["context"] = ssl._create_unverified_context()

        try:
            with urllib.request.urlopen(request, **urlopen_kwargs) as response:
                response_body = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            error_text = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"LLM API HTTP {exc.code}: {error_text}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"LLM API request failed: {exc.reason}") from exc

        data = json.loads(response_body)
        return data["choices"][0]["message"]["content"]


class LLMScorer:
    def __init__(
        self,
        client: OpenAICompatibleClient | Any,
        model: str,
        max_retries: int = 3,
    ):
        self.client = client
        self.model = model
        self.max_retries = max_retries

    def score_case(self, case: dict[str, Any], criteria_text: str) -> dict[str, Any]:
        messages = build_llm_messages(case, criteria_text)
        last_error: Exception | None = None

        for attempt in range(1, self.max_retries + 1):
            content = self.client.chat(messages=messages, model=self.model, temperature=0)
            try:
                payload = extract_json_object(content)
                normalized = normalize_score_payload(case["id"], payload)
                return normalized
            except ValueError as exc:
                last_error = exc
                if attempt == self.max_retries:
                    break
                messages.extend(
                    [
                        {"role": "assistant", "content": content},
                        {
                            "role": "user",
                            "content": (
                                "上一次输出无法解析或字段不合法。请只返回一个 JSON 对象，"
                                "必须包含 scores、analysis、issue_tags。"
                            ),
                        },
                    ]
                )

        raise ValueError(
            f"{case['id']}: LLM did not return valid JSON after "
            f"{self.max_retries} attempts: {last_error}"
        )


class MockScorer:
    def score_case(self, case: dict[str, Any], criteria_text: str) -> dict[str, Any]:
        if case["id"] not in MOCK_SCORE_TABLE:
            raise ValueError(f"No mock score configured for {case['id']}")
        values, issue_tags, analysis = MOCK_SCORE_TABLE[case["id"]]
        scores = dict(zip(METRICS.keys(), values, strict=True))
        return normalize_score_payload(
            case["id"],
            {"scores": scores, "issue_tags": issue_tags, "analysis": analysis},
        )


def build_llm_messages(case: dict[str, Any], criteria_text: str) -> list[dict[str, str]]:
    metric_lines = "\n".join(
        f"- {key}（{meta['name']}，权重 {int(meta['weight'] * 100)}%）："
        f"{meta['description']}"
        for key, meta in METRICS.items()
    )
    system = (
        "你是一名客服自动回复质量评估专家。请严格按 0-5 分评分，"
        "0 表示完全不可用，5 表示非常好。只输出 JSON，不要输出解释性前后缀。"
    )
    user = f"""
业务方原始要求：
{criteria_text}

本次自动化指标：
{metric_lines}

待评估 case：
case_id: {case["id"]}
用户问题: {case["user_question"]}
自动回复: {case["auto_reply"]}
人工参考回复: {case["human_reference"]}

请输出如下 JSON：
{{
  "scores": {{
    "accuracy": 0-5,
    "helpfulness": 0-5,
    "tone": 0-5,
    "groundedness": 0-5
  }},
  "analysis": "一句话说明主要扣分原因或优点",
  "issue_tags": ["标签1", "标签2"]
}}
""".strip()
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def make_scorer(mode: str) -> MockScorer | LLMScorer:
    if mode == "mock":
        return MockScorer()
    cfg = runtime_config()
    if not has_valid_api_key(cfg["api_key"]):
        raise ValueError(
            "未检测到有效 API Key。请在 config.py 填写 API_KEY，"
            "或设置环境变量 EVAL_API_KEY，或使用 --mode mock 离线运行。"
        )
    return LLMScorer(
        client=OpenAICompatibleClient(
            api_key=cfg["api_key"],
            api_base=cfg["api_base"],
            verify_ssl=bool(cfg["verify_ssl"]),
        ),
        model=cfg["model"],
    )


def run_evaluation(
    mode: str,
    input_path: Path | str,
    ref_path: Path | str,
    criteria_path: Path | str,
    output_dir: Path | str,
) -> dict[str, Any]:
    replies = load_json_file(input_path)
    references = load_json_file(ref_path)
    criteria_text = load_text_file(criteria_path)
    cases = build_cases(replies, references)
    scorer = make_scorer(mode)

    results: list[dict[str, Any]] = []
    for case in cases:
        scored = scorer.score_case(case, criteria_text)
        results.append({**case, **scored})

    summary = build_summary(results)
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)

    result_doc = {
        "metadata": {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "mode": mode,
            "metric_weights": {
                metric: meta["weight"] for metric, meta in METRICS.items()
            },
            "input_file": str(input_path),
            "reference_file": str(ref_path),
            "criteria_file": str(criteria_path),
        },
        "summary": summary,
        "cases": results,
    }
    (output_path / "evaluation_results.json").write_text(
        json.dumps(result_doc, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (output_path / "evaluation_report.md").write_text(
        render_report(summary, results, mode), encoding="utf-8"
    )
    return summary


def build_summary(results: list[dict[str, Any]]) -> dict[str, Any]:
    if not results:
        raise ValueError("No cases to summarize")

    case_count = len(results)
    metric_averages = {
        metric: round(sum(case["scores"][metric] for case in results) / case_count, 2)
        for metric in METRICS
    }
    overall_score = round(sum(case["overall_score"] for case in results) / case_count, 1)
    level_counts: dict[str, int] = {}
    for case in results:
        level_counts[case["level"]] = level_counts.get(case["level"], 0) + 1

    return {
        "case_count": case_count,
        "overall_score": overall_score,
        "overall_level": score_level(overall_score),
        "metric_averages": metric_averages,
        "metric_distributions": build_metric_distributions(results),
        "level_counts": level_counts,
        "worst_cases": sorted(results, key=lambda item: (item["overall_score"], item["id"]))[
            :3
        ],
    }


def build_metric_distributions(results: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    distributions: dict[str, dict[str, int]] = {}
    for metric in METRICS:
        buckets = {"优秀(4.5-5)": 0, "良好(3.5-4.49)": 0, "一般(2.5-3.49)": 0, "较差(<2.5)": 0}
        for case in results:
            value = case["scores"][metric]
            if value >= 4.5:
                buckets["优秀(4.5-5)"] += 1
            elif value >= 3.5:
                buckets["良好(3.5-4.49)"] += 1
            elif value >= 2.5:
                buckets["一般(2.5-3.49)"] += 1
            else:
                buckets["较差(<2.5)"] += 1
        distributions[metric] = buckets
    return distributions


def render_report(summary: dict[str, Any], results: list[dict[str, Any]], mode: str) -> str:
    metric_rows = []
    for metric, meta in METRICS.items():
        dist = summary["metric_distributions"][metric]
        metric_rows.append(
            "| {name} | {weight}% | {avg:.2f}/5 | {excellent} | {good} | {ok} | {bad} |".format(
                name=meta["name"],
                weight=int(meta["weight"] * 100),
                avg=summary["metric_averages"][metric],
                excellent=dist["优秀(4.5-5)"],
                good=dist["良好(3.5-4.49)"],
                ok=dist["一般(2.5-3.49)"],
                bad=dist["较差(<2.5)"],
            )
        )

    worst_sections = []
    for index, case in enumerate(summary["worst_cases"], start=1):
        score_parts = "，".join(
            f"{METRICS[key]['name']} {case['scores'][key]:.1f}" for key in METRICS
        )
        tags = "、".join(case["issue_tags"]) if case["issue_tags"] else "无"
        worst_sections.append(
            f"""### Top {index}: {case['id']} - {case['overall_score']:.1f}/100（{case['level']}）
- 用户问题：{case['user_question']}
- 自动回复：{case['auto_reply']}
- 分项得分：{score_parts}
- 问题标签：{tags}
- 自动评估分析：{case['analysis']}
- 人工标注对照：{case['annotator_notes']}
- 建议参考：{case['human_reference']}"""
        )

    return f"""# 自动回复质量评估报告

## 一、整体得分
- 评估模式：`{mode}`
- 样本数量：{summary['case_count']} 条
- 整体得分：**{summary['overall_score']:.1f}/100**（{summary['overall_level']}）
- 主要结论：当前自动回复整体能覆盖基础政策和礼貌表达，但“有用性”最低，核心问题是没有主动查询、代办或追问必要信息。

## 二、各指标分布
| 指标 | 权重 | 均分 | 优秀 | 良好 | 一般 | 较差 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
{chr(10).join(metric_rows)}

## 三、最差 3 条 case 及分析
{chr(10).join(worst_sections)}

## 四、局限性与改进方向
- 单轮文本评估无法读取真实订单、物流、库存、商品参数，因此涉及“具体状态”的问题可能只能判断回复是否主动承接，不能确认事实最终是否正确。
- LLM 评分会受模型版本、提示词和温度影响；正式上线建议固定模型版本、保留抽样人工复核，并跟踪与人工标注的一致率。
- 当前样本只有 20 条，覆盖客服常见场景但规模较小；后续应按售后、物流、商品咨询、投诉、安全风险等场景分层抽样。
- “不瞎编”和“有用性”有时会冲突：越主动承诺越可能需要业务系统支撑。改进方向是接入订单、商品、物流、优惠券等工具，让自动回复先查证再给结论。
"""


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="客服自动回复质量评估流水线")
    parser.add_argument("--mode", choices=["llm", "mock"], default="llm")
    parser.add_argument("--input", default="task3_auto_replies.json")
    parser.add_argument("--ref", default="task3_human_ref.json")
    parser.add_argument("--criteria", default="task3_eval_criteria.md")
    parser.add_argument("--output-dir", default="reports")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        summary = run_evaluation(
            mode=args.mode,
            input_path=Path(args.input),
            ref_path=Path(args.ref),
            criteria_path=Path(args.criteria),
            output_dir=Path(args.output_dir),
        )
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print(f"评估完成：{summary['case_count']} 条")
    print(f"整体得分：{summary['overall_score']:.1f}/100（{summary['overall_level']}）")
    print(f"报告文件：{Path(args.output_dir) / 'evaluation_report.md'}")
    print(f"明细文件：{Path(args.output_dir) / 'evaluation_results.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
