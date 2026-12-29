"""Offline checks for the isolated SGs transport. Run with Python 3.12."""

import asyncio
import struct
import unittest
from unittest.mock import Mock, patch

import legacy_smpp as wire
from legacy_555 import FALLBACK, Connection, SelfCare, api

IDENTITY = "999700000000001"
NUMBER = "2348000000001"


def pdu(text="bAl", flags=1, coding=0, destination=b"555", sender=wire.E212):
    data = text.encode("utf-16-be") if coding == 8 else wire.encode(text)
    return (
        b"CMT\0"
        + sender
        + IDENTITY.encode()
        + b"\0"
        + wire.SHORT
        + destination
        + b"\0"
        + bytes([flags, 0, 0, 0, 0, 0, 0, coding, 0, len(data)])
        + data
        + struct.pack("!HHH", wire.USER_REFERENCE, 2, 7)
    )


class Codec(unittest.IsolatedAsyncioTestCase):
    def test_handset_encodings(self):
        for coding in (0, 8):
            sms = wire.parse(pdu(coding=coding))
            self.assertEqual(sms, wire.Incoming(IDENTITY, 7, "bAl"))
            self.assertNotIn(IDENTITY, repr(sms))
            self.assertNotIn("bAl", repr(sms))
        self.assertEqual(wire.encode("₦500\r\n"), b"N500\r\n")
        with self.assertRaises(ValueError):
            wire.encode("a" * 159 + "^")

    def test_reject_non_555_forged_source_udh_and_invalid_references(self):
        valid = pdu()
        for bad in (
            pdu(destination=b"5551"),
            pdu(sender=wire.SHORT),
            pdu(flags=0x41),
            pdu(coding=4),
            valid[:-1],
            valid + valid[-6:],
            valid[:-2] + b"\x01\x00",
            valid.replace(IDENTITY.encode(), b"123"),
            b"",
            pdu(text="B\x0aAL")[:-4],
        ):
            with self.assertRaises(ValueError):
                wire.parse(bad)

    async def test_oversize_fails_before_body_read(self):
        reader = asyncio.StreamReader()
        reader.feed_data(wire.HEADER.pack(wire.MAX_PACKET + 1, wire.DELIVER, 0, 2))
        with self.assertRaises(ValueError):
            await asyncio.wait_for(wire.read_packet(reader), 0.5)

    async def test_busy_sender_rejected_heartbeat_still_works(self):
        reader = asyncio.StreamReader()
        writer = Mock()

        async def drain():
            return None

        writer.drain = drain
        connection = Connection(reader, writer, None)
        for cmd, seq, data in [
            (wire.DELIVER, 2, pdu()),
            (wire.DELIVER, 3, pdu()),
            (wire.PING, 4, b""),
            (wire.UNBIND, 5, b""),
        ]:
            reader.feed_data(wire.packet(cmd, seq, data))
        await connection.receive()
        responses = [wire.HEADER.unpack_from(c.args[0])[2:] for c in writer.write.call_args_list]
        self.assertEqual(responses, [(0, 2), (8, 3), (0, 4), (0, 5)])
        self.assertEqual(connection.work.qsize(), 1)


class Access(unittest.TestCase):
    def setUp(self):
        self.link = Mock()
        self.link._call.return_value = 200, {"status": "active", "msisdn": NUMBER}
        self.pay = Mock()
        self.pay.balance_pages.return_value = ["Airtime N500"]
        self.bridge = SelfCare(self.link, self.pay)

    def test_no_service_for_stock_blocked_or_missing(self):
        for status, data in [
            (200, {"status": x, "msisdn": NUMBER})
            for x in ("barred", "provisioned", "pending", "unknown")
        ] + [
            (200, None),
            (404, {}),
            (503, {}),
            (200, {"status": "active"}),
            (200, {"status": "active", "msisdn": "123"}),
        ]:
            self.link._call.return_value = status, data
            for text in ("BAL", "CARD 0000000000000000", "PLAN 2", "BUNDLE 1"):
                self.assertIsNone(self.bridge.answer(wire.parse(pdu(text))))
        self.assertFalse(self.pay.mock_calls)
        self.assertFalse(self.bridge.seen)

    def test_recheck_even_on_a_retry(self):
        message = wire.parse(pdu(" bAl "))
        self.assertEqual(self.bridge.answer(message), "Airtime N500")
        self.pay.balance_pages.return_value = ["Airtime N1500"]
        self.assertEqual(self.bridge.answer(message), "Airtime N1500")
        self.link._call.return_value = 200, {"status": "barred", "msisdn": NUMBER}
        self.assertIsNone(self.bridge.answer(message))
        self.assertEqual(self.link._call.call_count, 3)
        self.assertEqual(self.pay.balance_pages.call_count, 2)
        self.pay.balance_pages.assert_called_with(NUMBER, sms=True)

    def test_repeat_request_uses_same_result_without_storing_the_pin(self):
        pin = "0000000000000000"
        self.pay.recharge_text.return_value = "Recharge successful"
        for text in ("CARD " + pin, "card  " + pin):
            self.assertEqual(self.bridge.answer(wire.parse(pdu(text))), "Recharge successful")
        self.pay.recharge_text.assert_called_once_with(NUMBER, None, pin)
        self.assertNotIn(pin, repr(self.bridge.seen))

    def test_no_recharge_on_identity_lookup_failure(self):
        self.link._call.side_effect = TimeoutError()
        with self.assertLogs("legacy555", level="WARNING"):
            self.assertIsNone(self.bridge.answer(wire.parse(pdu("CARD 0000000000000000"))))
        self.assertFalse(self.pay.mock_calls)

    def test_uncertain_result_is_redacted(self):
        pin = "0000000000000000"
        self.pay.recharge_text.side_effect = TimeoutError(pin)
        with self.assertLogs("legacy555", level="WARNING") as logs:
            self.assertEqual(self.bridge.answer(wire.parse(pdu(pin))), FALLBACK)
        self.assertNotIn(pin, str(logs.output))
        self.assertNotIn(IDENTITY, str(logs.output))
        self.pay.recharge_text.assert_called_once_with(NUMBER, None, pin)

    def test_reject_plaintext_or_redirectable_origin(self):
        for url in (
            "http://localhost",
            "https://example.invalid/path",
            "https://u@example.invalid",
        ):
            with (
                patch.dict("os.environ", {"RATEL_LINK_URL": url}),
                patch("legacy_555.credential", return_value="test"),
                self.assertRaises(ValueError),
            ):
                api("RATEL_LINK")

    def order(self):
        self.pay.data_offers.return_value = [
            dict(
                bundle_id=71,
                bundle_number=1,
                validity_days=1,
                price_kobo=10000,
                name="Trial",
                data_bytes=500_000_000,
            )
        ]
        self.pay.buy_data_text.return_value = "active"
        text = self.bridge.answer(wire.parse(pdu("bundle 1")))
        self.assertIn("YES ", text)
        return text.partition("YES ")[2].split()[0]

    def test_duplicated_order_and_reused_message_reference(self):
        code = self.order()
        self.assertEqual(self.order(), code)
        self.assertIn("No matching", self.bridge.answer(wire.parse(pdu("AUTO " + code))))
        self.assertIn("No matching", self.bridge.commands.answer("2348000000002", "YES " + code))
        self.pay.buy_data_text.assert_not_called()
        self.assertEqual(self.bridge.answer(wire.parse(pdu("YES " + code))), "active")
        newer = self.order()
        self.assertNotEqual(code, newer)
        self.assertIn("No matching", self.bridge.answer(wire.parse(pdu("YES " + code))))
        self.assertEqual(self.bridge.answer(wire.parse(pdu("yes " + newer))), "active")
        calls = self.pay.buy_data_text.call_args_list
        self.assertEqual(len(calls), 2)
        self.assertNotEqual(calls[0].args[3], calls[1].args[3])

    def test_cancel_expire_or_change_price(self):
        code = self.order()
        self.assertIn("cancelled", self.bridge.answer(wire.parse(pdu("NO"))))
        self.assertIn("No matching", self.bridge.answer(wire.parse(pdu("YES " + code))))
        code = self.order()
        with patch("legacy_555.time.monotonic", return_value=1e20):
            self.assertIn("No matching", self.bridge.answer(wire.parse(pdu("YES " + code))))
        code = self.order()
        self.pay.data_offers.return_value = [
            dict(self.pay.data_offers.return_value[0], price_kobo=20000)
        ]
        self.assertIn("No charge", self.bridge.answer(wire.parse(pdu("YES " + code))))
        self.pay.buy_data_text.assert_not_called()


if __name__ == "__main__":
    unittest.main()
