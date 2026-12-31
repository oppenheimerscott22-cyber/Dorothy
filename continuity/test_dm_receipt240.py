"""Offline Douyin private-reply protocol checks. The HTTP transport is a double."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.append(str(Path(__file__).resolve().parent))
import operations as ops


class PrivateReceipt(unittest.TestCase):
    def setUp(self):
        self.grant = ops.Grant("demo", "sample_owner", "synthetic_only",
                               frozenset(["im.direct_message"]), 4102444800)
        self.body = json.dumps(dict(to_user_id="sample_peer", conversation_id="thread",
                                    msg_id="incoming")).encode()
        conn = self.enterContext(patch.object(ops, "HTTPSConnection"))
        self.response = conn.return_value.getresponse.return_value.__enter__.return_value
        self.response.status = 200

    def post(self, payload):
        raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.response.read.return_value = raw
        return ops.post("/im/send/msg/", self.grant, "application/json", self.body)

    def test_legacy_and_single_destination_receipts(self):
        for packet in (
            dict(data={"error_code": 0}, msg_id="ok"),
            dict(data={"error_code": "0"}, msg_id="23456", all_send_success=True),
            dict(data={"error_code": 0, "open_id": "sample_owner"}, msg_id="@ack/msg+==",
                 extra={"sub_error_code": 0}, send_msg_status_list=[
                     dict(error_code="0", to_user_id="sample_peer", conversation_id="thread")]),
            dict(msg_id="new-response", data=dict(error_code=0, all_send_success=True,
                 send_msg_status_list=[dict(error_code=0, from_user_id="sample_owner",
                                            conversation_short_id="thread", msg_id="new-response")]))
        ):
            with self.subTest(packet=packet):
                self.assertEqual(self.post(packet), packet)

    def test_failure_or_mismatched_route_in_any_reported_section(self):
        for bad in ({"err_no": 1}, {"err_code": "1"}, {"error_code": 1}, {"sub_error_code": "4"},
                    {"error_code": False}, {"all_send_success": False}, {"send_success": False},
                    {"success": False}, {"open_id": "wrong_owner"}, {"from_user_id": "another"},
                    {"to_user_id": "unrelated"}, {"conversation_id": "other_thread"},
                    {"conversation_short_id": None}, {"msg_id": "different_ack"}):
            for section in ("top", "data", "extra", "status"):
                if section == "top" and "msg_id" in bad:
                    continue
                packet = dict(data={"error_code": 0}, msg_id="ok")
                if section == "top":
                    packet.update(bad)
                elif section == "status":
                    packet["send_msg_status_list"] = [{"error_code": 0, **bad}]
                else:
                    packet[section] = {"error_code": 0, **bad}
                with self.subTest(section=section, bad=bad), self.assertRaises(ValueError):
                    self.post(packet)

    def test_missing_id_ambiguous_destinations_and_bad_shapes(self):
        for mid in (None, True, 0, "0", "", "  ", "<nil>", "null", "false", "a\nb"):
            with self.subTest(mid=mid), self.assertRaises(ValueError):
                self.post(dict(data={"error_code": 0}, msg_id=mid))
        for reports in (None, {}, [], [None], [{}], [{"error_code": 0}, {"error_code": 0}]):
            with self.subTest(reports=reports), self.assertRaises(ValueError):
                self.post(dict(data={"error_code": 0, "send_msg_status_list": reports}, msg_id="ack"))
        for value in ([], {"msg_id": "ack"}, {"data": {"error_code": 0}},
                      {"msg_id": "ack", "data": {}}, {"msg_id": "ack", "data": {"error_code": 0}, "extra": None}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.post(value)

    def test_duplicate_fields_and_non_json_numbers_are_not_last_write_wins(self):
        for raw in (
            b'{"data":{"error_code":1,"error_code":0},"msg_id":"ack"}',
            b'{"data":{"error_code":0},"msg_id":"bad","msg_id":"ack"}',
            b'{"data":{"error_code":0},"msg_id":"ack","extra":{"err_no":1,"err_no":0}}',
            b'{"data":{"error_code":0},"msg_id":"ack","send_msg_status_list":[{"error_code":2,"error_code":0}]}',
            b'{"data":{"error_code":0},"msg_id":"ack","extra":{"unknown":NaN}}',
        ):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                self.post(raw)


if __name__ == "__main__":
    unittest.main()
