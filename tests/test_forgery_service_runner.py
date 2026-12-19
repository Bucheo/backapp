import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from app.service import forgery_service_runner as runner


class ForgeryServiceRunnerTest(unittest.TestCase):
    def start(self, env, in_use=False, has_code=True):
        with patch.dict(os.environ, env, clear=True), \
                patch.object(runner, "_port_in_use", return_value=in_use), \
                patch.object(Path, "is_file", return_value=has_code), \
                patch.object(runner.subprocess, "Popen") as popen:
            runner.start_forgery_service()
        return popen

    def test_starts_on_default_port_with_configured_python(self):
        popen = self.start({"FORGERY_API_KEY": "k", "FORGERY_PYTHON": "py"})
        self.assertEqual(popen.call_args.args[0],
                         ["py", "-m", "uvicorn", "api:app", "--host", "127.0.0.1", "--port", "8765"])

    def test_skips_when_it_cannot_or_need_not_start(self):
        self.start({}).assert_not_called()
        self.start({"FORGERY_API_KEY": "k"}, in_use=True).assert_not_called()
        self.start({"FORGERY_API_KEY": "k"}, has_code=False).assert_not_called()
        self.start({"FORGERY_API_KEY": "k", "FORGERY_SERVICE_URL": "http://10.0.0.5:8765"}).assert_not_called()


if __name__ == "__main__":
    unittest.main()
