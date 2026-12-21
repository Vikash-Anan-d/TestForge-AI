import unittest
from repository import Repository,scan
from example.prices import shipping


class TestRepo(unittest.TestCase):
    def test_scan(self):
        result=scan(Repository(files=[dict(path="prices.py",source=open_source())]))
        self.assertEqual(result["count"],6)
        self.assertIn("target(499), 50",result["script"])
        self.assertIn("target(500), 0",result["script"])
        self.assertEqual(shipping(501),0)

    def test_invalid(self):
        report=scan(Repository(files=[dict(path="broken.py",source="def x(")]))
        self.assertEqual(len(report["errors"]),1)

    def test_skip_calls(self):
        result=scan(Repository(files=[dict(path="stuff.py",source="def f(a): return abs(a)")]))
        self.assertEqual(result["count"],0)


def open_source():
    from pathlib import Path
    return Path(__file__).with_name("example") .joinpath("prices.py").read_text(encoding="utf8")

