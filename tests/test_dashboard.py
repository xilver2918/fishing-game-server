import py_compile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class DashboardTest(unittest.TestCase):
    def test_app_compiles(self):
        py_compile.compile(str(ROOT / "dashboard" / "app.py"), doraise=True)

    def test_template_has_one_code_slot(self):
        # scripts/dashboard.py 가 이 자리 하나에만 앱 코드를 넣는다.
        body = (ROOT / "dashboard" / "template.yaml").read_text(encoding="utf-8")
        self.assertEqual(body.count("echo '__APP_GZ_B64__'"), 1)


if __name__ == "__main__":
    unittest.main()
