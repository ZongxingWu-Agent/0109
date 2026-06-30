import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import evaluate


ROOT = Path(__file__).resolve().parents[1]


class EvaluationPipelineTests(unittest.TestCase):
    def test_build_cases_matches_replies_and_references_by_id(self):
        replies = [{"id": "case_a", "user_question": "问题", "auto_reply": "自动回复"}]
        references = [
            {
                "id": "case_a",
                "human_reference": "人工参考",
                "annotator_notes": "人工分析",
            }
        ]

        cases = evaluate.build_cases(replies, references)

        self.assertEqual(len(cases), 1)
        self.assertEqual(cases[0]["id"], "case_a")
        self.assertEqual(cases[0]["human_reference"], "人工参考")
        self.assertEqual(cases[0]["annotator_notes"], "人工分析")

    def test_build_cases_rejects_missing_reference(self):
        replies = [{"id": "case_a", "user_question": "问题", "auto_reply": "自动回复"}]
        references = []

        with self.assertRaisesRegex(ValueError, "Missing human reference"):
            evaluate.build_cases(replies, references)

    def test_build_cases_rejects_duplicate_ids(self):
        replies = [
            {"id": "case_a", "user_question": "问题1", "auto_reply": "自动回复1"},
            {"id": "case_a", "user_question": "问题2", "auto_reply": "自动回复2"},
        ]
        references = [
            {
                "id": "case_a",
                "human_reference": "人工参考",
                "annotator_notes": "人工分析",
            }
        ]

        with self.assertRaisesRegex(ValueError, "Duplicate id"):
            evaluate.build_cases(replies, references)

    def test_weighted_overall_score_uses_metric_weights(self):
        metrics = {
            "accuracy": 4,
            "helpfulness": 3,
            "tone": 2,
            "groundedness": 1,
        }

        self.assertEqual(evaluate.calculate_overall(metrics), 55.0)
        self.assertEqual(evaluate.score_level(55.0), "有风险")

    def test_score_validation_rejects_out_of_range_metric(self):
        bad_score = {
            "scores": {
                "accuracy": 6,
                "helpfulness": 3,
                "tone": 3,
                "groundedness": 3,
            },
            "analysis": "bad",
            "issue_tags": [],
        }

        with self.assertRaisesRegex(ValueError, "accuracy"):
            evaluate.normalize_score_payload("case_bad", bad_score)

    def test_mock_mode_generates_stable_report_and_worst_cases(self):
        with tempfile.TemporaryDirectory() as tmp:
            summary = evaluate.run_evaluation(
                mode="mock",
                input_path=ROOT / "task3_auto_replies.json",
                ref_path=ROOT / "task3_human_ref.json",
                criteria_path=ROOT / "task3_eval_criteria.md",
                output_dir=Path(tmp),
            )

            self.assertEqual(summary["case_count"], 20)
            self.assertEqual(
                [case["id"] for case in summary["worst_cases"][:3]],
                ["case_20", "case_11", "case_13"],
            )
            self.assertAlmostEqual(summary["overall_score"], 69.2)

            results_path = Path(tmp) / "evaluation_results.json"
            report_path = Path(tmp) / "evaluation_report.md"
            self.assertTrue(results_path.exists())
            self.assertTrue(report_path.exists())

            results = json.loads(results_path.read_text(encoding="utf-8"))
            self.assertEqual(len(results["cases"]), 20)

            report = report_path.read_text(encoding="utf-8")
            self.assertIn("整体得分", report)
            self.assertIn("各指标分布", report)
            self.assertIn("case_20", report)
            self.assertIn("局限性", report)


class LLMScorerTests(unittest.TestCase):
    def test_openai_client_can_disable_ssl_verification_for_trusted_proxy(self):
        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def read(self):
                return json.dumps(
                    {"choices": [{"message": {"content": "{\"ok\": true}"}}]}
                ).encode("utf-8")

        client = evaluate.OpenAICompatibleClient(
            api_key="fake-key", api_base="https://api.example.com", verify_ssl=False
        )

        with patch("evaluate.urllib.request.urlopen", return_value=FakeResponse()) as mocked:
            content = client.chat(
                messages=[{"role": "user", "content": "hi"}],
                model="fake-model",
                temperature=0,
            )

        self.assertEqual(content, "{\"ok\": true}")
        self.assertIsNotNone(mocked.call_args.kwargs.get("context"))

    def test_llm_scorer_retries_invalid_json_then_returns_valid_score(self):
        class FakeClient:
            def __init__(self):
                self.calls = 0

            def chat(self, messages, model, temperature):
                self.calls += 1
                if self.calls == 1:
                    return "这不是 JSON"
                return json.dumps(
                    {
                        "scores": {
                            "accuracy": 4,
                            "helpfulness": 3,
                            "tone": 5,
                            "groundedness": 4,
                        },
                        "analysis": "回答基本准确，但还可以更主动。",
                        "issue_tags": ["主动性不足"],
                    },
                    ensure_ascii=False,
                )

        scorer = evaluate.LLMScorer(client=FakeClient(), model="fake-model", max_retries=2)
        case = {
            "id": "case_x",
            "user_question": "退款什么时候到账",
            "auto_reply": "一般 1-3 个工作日到账。",
            "human_reference": "请提供订单号，我帮您查退款进度。",
            "annotator_notes": "这段不能进入 LLM prompt。",
        }

        scored = scorer.score_case(case, criteria_text="业务方要求：准确、有用、语气好、不瞎编")

        self.assertEqual(scored["scores"]["tone"], 5.0)
        self.assertEqual(scored["overall_score"], 76.0)
        self.assertEqual(scorer.client.calls, 2)

    def test_llm_scorer_raises_after_repeated_invalid_json(self):
        class FakeClient:
            def chat(self, messages, model, temperature):
                return "invalid"

        scorer = evaluate.LLMScorer(client=FakeClient(), model="fake-model", max_retries=2)
        case = {
            "id": "case_x",
            "user_question": "问题",
            "auto_reply": "回复",
            "human_reference": "参考",
            "annotator_notes": "标注",
        }

        with self.assertRaisesRegex(ValueError, "valid JSON"):
            scorer.score_case(case, criteria_text="criteria")


if __name__ == "__main__":
    unittest.main()
