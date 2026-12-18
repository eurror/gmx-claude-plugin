import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

SERVER_PATH = Path(__file__).resolve().parents[1] / "server.py"
spec = importlib.util.spec_from_file_location("gmx_server", SERVER_PATH)
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)


class FakeIMAP:
    def __init__(self):
        self.calls = []
        self.validity = 42
        self.size = 50
        self.store_result = [b"1 (UID 12 FLAGS (\\Seen))"]
        self.literal = None

    def select(self, folder, readonly=True):
        self.calls.append(("select", folder, readonly))
        return "OK", [b"1"]

    def response(self, name):
        return name, [str(self.validity).encode()]

    def list(self):
        return "OK", [b'(\\HasNoChildren) "/" "INBOX"', b'(\\HasNoChildren) "/" "&BB8EPgRHBEIEMA-"']

    def uid(self, command, *args):
        self.calls.append((command, *args))
        if command == "search":
            if self.literal is not None:
                self.calls.append(("literal", self.literal))
                self.literal = None
            return "OK", [b"3 12"]
        if command == "store":
            return "OK", self.store_result
        if "RFC822.SIZE BODY.PEEK" in args[1]:
            return "OK", [(b"1 (UID 12 FLAGS (\\Seen) RFC822.SIZE 50 BODY[HEADER] {30}",
                           b"From: a@example.com\r\nSubject: Hello\r\n\r\n"), b")"]
        if args[1] == "(UID RFC822.SIZE)":
            return "OK", [b"1 (UID 12 RFC822.SIZE " + str(self.size).encode() + b")"]
        return "OK", [(b"1 (UID 12 BODY[] {50}", b"Subject: Hello\r\n\r\nMessage body"), b")"]


class ServerTests(unittest.TestCase):
    def test_folder_names_round_trip_and_quotes(self):
        name = 'Почта & "work"'
        self.assertEqual(server.modified_utf7_decode(server.modified_utf7_encode(name)), name)
        self.assertEqual(server.quoted('a"\\b'), b'"a\\"\\\\b"')
        self.assertEqual(server.list_folders(FakeIMAP())["folders"][1]["name"], "Почта")

    def test_list_search_uses_uid_and_utf8_charset(self):
        client = FakeIMAP()
        result = server.list_messages(client, {"subject": "Привет", "limit": 1})
        self.assertEqual(result["uidvalidity"], 42)
        self.assertEqual(result["total_matches"], 2)
        self.assertEqual(result["messages"][0]["uid"], 12)
        self.assertEqual(client.calls[1], ("search", b"ALL"))
        self.assertEqual(client.calls[2], ("search", "CHARSET", "UTF-8", b"SUBJECT"))
        self.assertEqual(client.calls[3], ("literal", "Привет".encode()))
        self.assertIn("BODY.PEEK", client.calls[4][2])

    def test_read_checks_validity_and_size_and_uses_peek(self):
        client = FakeIMAP()
        args = {"uid": 12, "uidvalidity": 42}
        result = server.read_message(client, args)
        self.assertEqual(result["text"], "Message body")
        self.assertEqual(client.calls[-1], ("fetch", "12", "(BODY.PEEK[])"))
        with self.assertRaisesRegex(server.MailError, "UIDVALIDITY"):
            server.read_message(client, {"uid": 12, "uidvalidity": 41})
        client.size = server.MAX_MESSAGE_SIZE + 1
        with self.assertRaisesRegex(server.MailError, "size limit"):
            server.read_message(client, args)

    def test_read_status_requires_uid_and_server_confirmation(self):
        client = FakeIMAP()
        args = {"uid": 12, "uidvalidity": 42, "read": True}
        self.assertTrue(server.set_read(client, args)["read"])
        self.assertEqual(client.calls[-1], ("store", "12", "+FLAGS", r"(\Seen)"))
        client.store_result = [None]
        with self.assertRaisesRegex(server.MailError, "confirm"):
            server.set_read(client, args)
        client.store_result = [b"1 (UID 12 FLAGS ())"]
        with self.assertRaisesRegex(server.MailError, "read status"):
            server.set_read(client, args)
        self.assertFalse(server.set_read(client, {**args, "read": False})["read"])
        before = len(client.calls)
        with self.assertRaisesRegex(server.MailError, "UIDVALIDITY"):
            server.set_read(client, {**args, "uidvalidity": 41})
        self.assertEqual(len(client.calls), before + 1)

    def test_multipart_and_truncation(self):
        raw = (b'MIME-Version: 1.0\r\nContent-Type: multipart/mixed; boundary="x"\r\n\r\n'
               b'--x\r\nContent-Type: text/plain; charset=utf-8\r\n\r\nHello\r\n'
               b'--x\r\nContent-Type: application/octet-stream\r\n'
               b'Content-Disposition: attachment; filename="a.txt"\r\n\r\ndata\r\n--x--\r\n')
        result = server.message_content(raw)
        self.assertEqual(result["text"], "Hello")
        self.assertEqual(result["attachments"][0]["filename"], "a.txt")
        self.assertTrue(server.message_content(b"\r\n" + b"x" * 30001)["truncated"])

    def test_input_validation_and_errors(self):
        for args in ({"uid": True, "uidvalidity": 42}, {"uid": 0, "uidvalidity": 42},
                     {"uid": 1, "uidvalidity": 42, "folder": "INBOX\r\nLOGOUT"}):
            with self.assertRaises(server.MailError):
                server.validate_arguments("read_message", args)
        with patch.dict(os.environ, {}, clear=True):
            response = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                      "params": {"name": "list_folders"}})
        self.assertTrue(response["result"]["isError"])
        self.assertIn("GMX_EMAIL", response["result"]["content"][0]["text"])

    def test_stdio_protocol(self):
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2025-03-26"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        ]
        process = subprocess.run([sys.executable, str(SERVER_PATH)],
                                 input="".join(json.dumps(r) + "\n" for r in requests),
                                 text=True, capture_output=True, check=True)
        responses = [json.loads(line) for line in process.stdout.splitlines()]
        self.assertEqual(len(responses), 2)
        self.assertEqual(responses[0]["result"]["protocolVersion"], "2025-03-26")
        self.assertEqual(len(responses[1]["result"]["tools"]), 4)
        self.assertEqual(process.stderr, "")


if __name__ == "__main__":
    unittest.main()
