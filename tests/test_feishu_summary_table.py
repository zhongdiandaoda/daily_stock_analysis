"""Stock summary cards must stay compact without changing market reviews."""

import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from unittest.mock import MagicMock

from src.analyzer import AnalysisResult
from src.config import Config
from src.notification import NotificationChannel, NotificationService
from src.notification_sender.feishu_sender import build_feishu_summary_card
from src.core.pipeline import StockAnalysisPipeline
from src.enums import ReportType


def result(code="300750", name="宁德时代", **changes):
    values = dict(
        code=code, name=name, sentiment_score=50, trend_prediction="震荡",
        operation_advice="观望", dashboard={
            "core_conclusion": {"one_sentence": "等待支撑确认，不追高"},
        },
    )
    values.update(changes)
    return AnalysisResult(**values)


class TestFeishuSummaryTable(unittest.TestCase):
    def test_card_keeps_all_51_rows_with_one_summary_and_one_footer(self):
        rows = [{"stock": f"股票{i}(600{i:03d})", "summary": "观望"} for i in range(51)]
        card = build_feishu_summary_card(rows, "股票分析", "http://localhost/reports")
        self.assertEqual(card["schema"], "2.0")
        table = card["body"]["elements"][0]
        self.assertEqual(table["tag"], "table")
        self.assertEqual([c["name"] for c in table["columns"]], ["stock", "summary"])
        self.assertEqual(table["rows"], rows)
        self.assertEqual(table["page_size"], 10)
        self.assertEqual(len(card["body"]["elements"]), 2)
        self.assertIn("http://localhost/reports", card["body"]["elements"][1]["content"])

    def test_unsafe_footer_url_is_rejected(self):
        with self.assertRaises(ValueError):
            build_feishu_summary_card([], "股票分析", "javascript:alert(1)")

    def test_service_sends_one_card_without_detailed_report(self):
        config = Config(
            stock_list=["300750", "159949"],
            feishu_webhook_url="https://example.com/hook",
            feishu_stock_report_format="table", feishu_report_web_url="http://localhost/",
        )
        response = SimpleNamespace(status_code=200, json=lambda: {"code": 0})
        with patch("src.notification.get_config", return_value=config), \
                patch("src.notification_sender.feishu_sender.requests.post", return_value=response) as post:
            service = NotificationService()
            self.assertTrue(service.send_feishu_summary_table([
                result(analysis_summary="详细报告内容，不应该出现在推送里"),
                result("159949", "创业板50ETF", success=False),
            ]))
        payload = post.call_args.kwargs["json"]
        self.assertEqual(post.call_count, 1)
        rows = payload["card"]["body"]["elements"][0]["rows"]
        self.assertIn("宁德时代", rows[0]["stock"])
        self.assertEqual(rows[1]["summary"], "分析失败")
        self.assertNotIn("详细报告内容", json.dumps(payload, ensure_ascii=False))

    def test_missing_results_remain_visible_in_requested_order(self):
        config = Config(stock_list=[], feishu_webhook_url="https://example.com/hook")
        with patch("src.notification.get_config", return_value=config), \
                patch.object(NotificationService, "send_feishu_table", return_value=True) as send:
            service = NotificationService()
            self.assertTrue(service.send_feishu_summary_table(
                [result()], expected_codes=["159949", "300750"],
            ))
        rows = send.call_args.args[0]
        self.assertEqual(rows[0], {"stock": "159949", "summary": "分析未完成"})
        self.assertIn("300750", rows[1]["stock"])

    def test_long_conclusion_is_bounded_and_single_line(self):
        config = Config(stock_list=[], feishu_webhook_url="https://example.com/hook")
        with patch("src.notification.get_config", return_value=config), \
                patch.object(NotificationService, "send_feishu_table", return_value=True) as send:
            service = NotificationService()
            service.send_feishu_summary_table([result(dashboard={
                "core_conclusion": {"one_sentence": "等待\n确认" * 200},
            })])
        summary = send.call_args.args[0][0]["summary"]
        self.assertNotIn("\n", summary)
        self.assertLessEqual(len(summary), 72)

    def test_app_bot_sends_native_table_to_configured_group(self):
        config = Config(
            stock_list=[], feishu_app_id="app", feishu_app_secret="secret",
            feishu_chat_id="group", feishu_stock_report_format="table",
        )
        create = MagicMock(return_value=SimpleNamespace(success=lambda: True))
        client = SimpleNamespace(im=SimpleNamespace(v1=SimpleNamespace(
            message=SimpleNamespace(create=create),
        )))
        with patch("src.notification.get_config", return_value=config), \
                patch.object(NotificationService, "_ensure_app_client", return_value=client):
            service = NotificationService()
            self.assertTrue(service.send_feishu_summary_table([result()]))
        request = create.call_args.args[0]
        self.assertEqual(request.request_body.receive_id, "group")
        self.assertEqual(request.request_body.msg_type, "interactive")
        self.assertEqual(json.loads(request.request_body.content)["schema"], "2.0")

    def test_byte_budget_splits_cards_without_dropping_rows(self):
        config = Config(stock_list=[], feishu_webhook_url="https://example.com/hook", feishu_max_bytes=1200)
        rows = [{"stock": f"股票{i}", "summary": "观察条件" * 12} for i in range(15)]
        response = SimpleNamespace(status_code=200, json=lambda: {"code": 0})
        with patch("src.notification.get_config", return_value=config), \
                patch("src.notification_sender.feishu_sender.requests.post", return_value=response) as post, \
                patch("src.notification_sender.feishu_sender.time.sleep"):
            service = NotificationService()
            self.assertTrue(service.send_feishu_table(rows, "股票分析"))
        cards = [call.kwargs["json"]["card"] for call in post.call_args_list]
        self.assertGreater(len(cards), 1)
        self.assertEqual([row for card in cards for row in card["body"]["elements"][0]["rows"]], rows)
        for card in cards:
            self.assertLessEqual(len(json.dumps(card, ensure_ascii=False).encode()), 1200)

    def test_market_review_keeps_original_full_card(self):
        config = Config(
            stock_list=[], feishu_webhook_url="https://example.com/hook",
            feishu_stock_report_format="table",
        )
        response = SimpleNamespace(status_code=200, json=lambda: {"code": 0})
        with patch("src.notification.get_config", return_value=config), \
                patch("src.notification_sender.feishu_sender.requests.post", return_value=response) as post:
            service = NotificationService()
            self.assertTrue(service._send_to_static_channel(
                NotificationChannel.FEISHU, "# 大盘复盘\n\n完整市场分析正文",
                image_bytes=None, email_stock_codes=None, email_send_to_all=False,
                route_type="report", structured_payload={"market": "cn"},
            ))
        payload = post.call_args.kwargs["json"]
        self.assertNotEqual(payload["card"].get("schema"), "2.0")
        self.assertIn("完整市场分析正文", json.dumps(payload, ensure_ascii=False))

    def test_single_stock_notification_uses_table_through_normal_dispatch(self):
        config = Config(
            stock_list=[], feishu_webhook_url="https://example.com/hook",
            feishu_stock_report_format="table",
        )
        response = SimpleNamespace(status_code=200, json=lambda: {"code": 0})
        with patch("src.notification.get_config", return_value=config), \
                patch("src.notification_sender.feishu_sender.requests.post", return_value=response) as post:
            service = NotificationService()
            self.assertTrue(service.send(
                "详细个股正文", route_type="report", structured_payload=result().to_dict(),
            ))
        card = post.call_args.kwargs["json"]["card"]
        self.assertEqual(card["schema"], "2.0")
        self.assertEqual(len(card["body"]["elements"][0]["rows"]), 1)
        self.assertNotIn("详细个股正文", json.dumps(card, ensure_ascii=False))

    def test_merged_notification_sends_full_market_then_stock_table(self):
        config = Config(
            stock_list=[], feishu_webhook_url="https://example.com/hook",
            feishu_stock_report_format="table",
        )
        response = SimpleNamespace(status_code=200, json=lambda: {"code": 0})
        with patch("src.notification.get_config", return_value=config), \
                patch("src.notification_sender.feishu_sender.requests.post", return_value=response) as post:
            service = NotificationService()
            self.assertTrue(service.send(
                "合并的完整正文", route_type="report", structured_payload={
                    "stock_results": [result().to_dict()],
                    "expected_codes": ["300750", "159949"],
                    "market_report": "# 大盘复盘\n\n完整市场分析正文",
                },
            ))
        self.assertEqual(post.call_count, 2)
        market_card, stock_card = [call.kwargs["json"]["card"] for call in post.call_args_list]
        self.assertIn("完整市场分析正文", json.dumps(market_card, ensure_ascii=False))
        self.assertEqual(stock_card["schema"], "2.0")
        self.assertEqual(len(stock_card["body"]["elements"][0]["rows"]), 2)

    def test_aggregate_pipeline_routes_table_and_keeps_failed_target(self):
        config = Config(
            stock_list=["300750", "159949"], feishu_webhook_url="https://example.com/hook",
            feishu_stock_report_format="table",
        )
        response = SimpleNamespace(status_code=200, json=lambda: {"code": 0})
        with patch("src.notification.get_config", return_value=config), \
                patch("src.notification_sender.feishu_sender.requests.post", return_value=response) as post:
            pipeline = StockAnalysisPipeline.__new__(StockAnalysisPipeline)
            pipeline.config = config
            pipeline.notifier = NotificationService()
            pipeline._refresh_saved_diagnostic_snapshot = MagicMock()
            pipeline._send_notifications(
                [result()], ReportType.FULL, expected_codes=["300750", "159949"],
            )
        self.assertEqual(post.call_count, 1)
        rows = post.call_args.kwargs["json"]["card"]["body"]["elements"][0]["rows"]
        self.assertEqual(rows[1], {"stock": "159949", "summary": "分析未完成"})


if __name__ == "__main__":
    unittest.main()
