# Generated characterization checks. Review expectations and imports before use.
import unittest


class GeneratedChecks(unittest.TestCase):
    def test_1_shipping_1(self):
        from prices import shipping as target
        self.assertEqual(target(-1), 50)

    def test_1_shipping_2(self):
        from prices import shipping as target
        self.assertEqual(target(0), 50)

    def test_1_shipping_3(self):
        from prices import shipping as target
        self.assertEqual(target(1), 50)

    def test_1_shipping_4(self):
        from prices import shipping as target
        self.assertEqual(target(499), 50)

    def test_1_shipping_5(self):
        from prices import shipping as target
        self.assertEqual(target(500), 0)

    def test_1_shipping_6(self):
        from prices import shipping as target
        self.assertEqual(target(501), 0)

    def test_7_double_1(self):
        from units import double as target
        self.assertEqual(target(-1), -2)

    def test_7_double_2(self):
        from units import double as target
        self.assertEqual(target(0), 0)

    def test_7_double_3(self):
        from units import double as target
        self.assertEqual(target(1), 2)


if __name__ == '__main__':
    unittest.main()
