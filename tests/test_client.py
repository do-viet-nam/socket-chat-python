from pathlib import Path
import subprocess
import sys
import unittest
from chat_client import parse_input, packet
from test_support import Harness, PASSWORD


class ClientTests(unittest.TestCase):
    def test_cli_registration_login_and_exit(self):
        h = Harness()
        try:
            # Windows getpass reads the console via msvcrt, not the stdin pipe
            # supplied by subprocess.run. Inject only the password reader in
            # this test child; production CLI retains hidden console input.
            runner = """
import getpass
import runpy
import sys
from unittest.mock import patch
sys.argv = sys.argv[1:]
def test_password(prompt=''):
    line = sys.stdin.readline()
    if not line:
        raise EOFError('Missing test password input')
    return line.rstrip('\\r\\n')
with patch.object(getpass, 'getpass', side_effect=test_password):
    runpy.run_path(sys.argv[0], run_name='__main__')
"""
            result = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    runner,
                    str(
                        (
                            Path(__file__).resolve().parents[1] / "chat_client.py"
                        ).resolve()
                    ),
                    "--port",
                    str(h.server.port),
                    "--name",
                    "CliUser",
                    "--register",
                ],
                input=PASSWORD + "\n" + PASSWORD + "\n/quit\n",
                text=True,
                capture_output=True,
                timeout=15,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("[REGISTER_OK]", result.stdout)
            self.assertIn("[LOGIN_OK] CliUser", result.stdout)
            self.assertNotIn(PASSWORD, result.stdout)
            self.assertNotIn(PASSWORD, result.stderr)
            self.assertEqual(
                h.server.store.authenticate_user("CliUser", PASSWORD)["username"],
                "CliUser",
            )
        finally:
            h.stop()

    def test_command_mapping(self):
        self.assertEqual(
            parse_input("/msg Lan Xin chào", "Nam"),
            packet("CHAT", "Nam", "Lan", "Xin chào"),
        )
        self.assertEqual(
            parse_input("/history Lan 50", "Nam"), packet("HISTORY", "Nam", "Lan", "50")
        )
        self.assertEqual(
            parse_input("/history", "Nam"), packet("HISTORY", "Nam", "*", "20")
        )
        self.assertEqual(
            parse_input("/history 50", "Nam"), packet("HISTORY", "Nam", "*", "50")
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
