"""Подпись обновлений: настоящая криптография Windows, ключи — свои, одноразовые."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import signature as S  # noqa: E402


class Signature(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key, cls.spare = S.new_key(), S.new_key()
        cls.keys = (cls.key[:64].hex(), cls.spare[:64].hex())
        cls.msg = S.message("1.4.1", 100, "ab" * 32)

    def test_ours(self):
        for key in (self.key, self.spare):
            self.assertTrue(S.verify(self.msg, S.sign(key, self.msg) + "\n", self.keys), "рабочий и запасной")

    def test_not_ours(self):
        good = S.sign(self.key, self.msg)
        self.assertFalse(S.verify(self.msg, S.sign(S.new_key(), self.msg), self.keys), "чужой ключ")
        for other in (S.message("1.4.2", 100, "ab" * 32), S.message("1.4.1", 101, "ab" * 32), S.message("1.4.1", 100, "ac" * 32)):
            self.assertFalse(S.verify(other, good, self.keys), "версия, размер и сумма — всё под подписью")
        for bad in ("", "!", "AAAA", good[:-4], "A" * 88, "<html>404</html>", good + good):
            self.assertFalse(S.verify(self.msg, bad, self.keys), bad)
        self.assertFalse(S.verify(self.msg, good, ()))

    def test_keys_in_the_program(self):
        """Вшиты два ключа, оба годные, и ни один не закрытый."""
        self.assertEqual([len(bytes.fromhex(k)) for k in S.KEYS], [64, 64])
        self.assertEqual(len(set(S.KEYS)), 2)
        self.assertFalse(S.verify(self.msg, S.sign(self.key, self.msg)))


if __name__ == "__main__":
    unittest.main()
