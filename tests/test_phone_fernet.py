import base64
import builtins
import importlib
import sys
import unittest
from unittest import mock

from cryptography import fernet as theirs

from tests.phone_app import _aes
from waypoint.storage import fernet, phone_fernet as ours

KEY = base64.urlsafe_b64encode(bytes(range(32)))
OTHER = base64.urlsafe_b64encode(bytes(range(1, 33)))
SIZES = (0, 1, 15, 16, 17, 31, 32, 5000)


class FernetCase(unittest.TestCase):
    def setUp(self):
        patched = mock.patch.object(ours, "aes_cbc", mock.Mock(side_effect=_aes()))
        self.aes = patched.start()
        self.addCleanup(patched.stop)


class SameFormatTests(FernetCase):
    def test_each_reads_what_the_other_wrote(self):
        for size in SIZES:
            data = bytes(n % 251 for n in range(size))
            with self.subTest(size=size):
                self.assertEqual(theirs.Fernet(KEY).decrypt(ours.Fernet(KEY).encrypt(data)), data)
                self.assertEqual(ours.Fernet(KEY).decrypt(theirs.Fernet(KEY).encrypt(data)), data)

    def test_the_same_time_and_vector_give_the_same_token(self):
        iv = bytes(range(16))
        for size in SIZES:
            with self.subTest(size=size):
                self.assertEqual(ours.Fernet(KEY).seal(b"x" * size, 499162800, iv), theirs.Fernet(KEY)._encrypt_from_parts(b"x" * size, 499162800, iv))

    def test_a_token_may_be_text_and_every_one_is_different(self):
        box = ours.Fernet(KEY)
        first, second = box.encrypt(b"same"), box.encrypt(b"same")
        self.assertNotEqual(first, second)
        self.assertEqual(box.decrypt(first.decode()), b"same")

    def test_a_made_key_works_for_both_and_a_bad_one_for_neither(self):
        key = ours.Fernet.generate_key()
        self.assertEqual(theirs.Fernet(key).decrypt(ours.Fernet(key).encrypt(b"x")), b"x")
        for bad in (b"", b"short", base64.urlsafe_b64encode(bytes(31)), "not base64!"):
            for kind in (ours.Fernet, theirs.Fernet):
                with self.subTest(bad=bad, kind=kind), self.assertRaises(ValueError):
                    kind(bad)


class RefusedTests(FernetCase):
    def test_anything_changed_is_refused_before_it_is_decrypted(self):
        raw = base64.urlsafe_b64decode(theirs.Fernet(KEY).encrypt(b"a made-up secret"))
        self.aes.reset_mock()
        for place in range(len(raw)):
            changed = base64.urlsafe_b64encode(raw[:place] + bytes([raw[place] ^ 1]) + raw[place + 1:])
            with self.subTest(place=place), self.assertRaises(ours.InvalidToken):
                ours.Fernet(KEY).decrypt(changed)
        for cut in range(0, len(raw), 7):
            with self.subTest(cut=cut), self.assertRaises(ours.InvalidToken):
                ours.Fernet(KEY).decrypt(base64.urlsafe_b64encode(raw[:cut]))
        with self.assertRaises(ours.InvalidToken):
            ours.Fernet(OTHER).decrypt(base64.urlsafe_b64encode(raw))
        self.aes.assert_not_called()

    def test_what_is_no_token_at_all_is_refused(self):
        for token in ("", "plain text", "’", b"\xff\xff", None):
            with self.subTest(token=token), self.assertRaises(ours.InvalidToken):
                ours.Fernet(KEY).decrypt(token)

    def test_padding_that_is_wrong_under_the_right_signature_is_refused(self):
        box = ours.Fernet(KEY)
        for last in (bytes(16), b"x" * 15 + b"\x11", b"x" * 14 + b"\x03\x02"):
            signed = b"\x80" + bytes(8) + bytes(16) + self.aes(ours.ENCRYPT, bytes(range(16, 32)), bytes(16), last)
            with self.subTest(last=last), self.assertRaises(ours.InvalidToken):
                box.decrypt(base64.urlsafe_b64encode(signed + box._mac(signed)))


class SeveralKeysTests(FernetCase):
    def test_the_first_key_writes_and_any_of_them_reads(self):
        both = ours.MultiFernet([ours.Fernet(KEY), ours.Fernet(OTHER)])
        self.assertEqual(both.decrypt(theirs.Fernet(OTHER).encrypt(b"old")), b"old")
        self.assertEqual(theirs.Fernet(KEY).decrypt(both.encrypt(b"new")), b"new")
        with self.assertRaises(ours.InvalidToken):
            both.decrypt(theirs.Fernet(theirs.Fernet.generate_key()).encrypt(b"x"))
        with self.assertRaises(ValueError):
            ours.MultiFernet([])

    def test_rotating_moves_a_token_to_the_first_key_and_keeps_its_time(self):
        old = theirs.Fernet(OTHER)._encrypt_from_parts(b"kept", 499162800, bytes(16))
        moved = ours.MultiFernet([ours.Fernet(KEY), ours.Fernet(OTHER)]).rotate(old)
        self.assertEqual((theirs.Fernet(KEY).decrypt(moved), theirs.Fernet(KEY).extract_timestamp(moved)), (b"kept", 499162800))


class ChoiceTests(unittest.TestCase):
    def reloaded(self, error: ModuleNotFoundError, platform: str):
        real = builtins.__import__

        def importing(name, *args, **kwargs):
            if name.startswith("cryptography"):
                raise error
            return real(name, *args, **kwargs)
        with mock.patch.object(builtins, "__import__", importing), mock.patch.object(sys, "platform", platform):
            spec = importlib.util.spec_from_file_location("waypoint.storage.fernet_again", fernet.__file__)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        return module

    def test_a_server_uses_the_cryptography_package(self):
        self.assertIs(fernet.Fernet, theirs.Fernet)
        self.assertIs(fernet.MultiFernet, theirs.MultiFernet)
        self.assertIs(fernet.InvalidToken, theirs.InvalidToken)

    def test_apples_cipher_is_chosen_only_on_an_iphone_where_that_package_is_missing(self):
        self.assertIs(self.reloaded(ModuleNotFoundError("none", name="cryptography"), "ios").Fernet, ours.Fernet)
        with self.assertRaises(ModuleNotFoundError):
            self.reloaded(ModuleNotFoundError("none", name="_cffi_backend"), "ios")

    def test_a_server_whose_cryptography_package_is_broken_does_not_start(self):
        for platform in ("linux", "darwin"):
            for missing in ("cryptography", "cryptography.hazmat.bindings._rust"):
                with self.subTest(platform=platform, missing=missing), self.assertRaises(ModuleNotFoundError) as raised:
                    self.reloaded(ModuleNotFoundError("none", name=missing), platform)
                self.assertEqual(raised.exception.name, missing)

    def test_with_neither_there_it_raises(self):
        ours._common_crypto.cache_clear()
        self.addCleanup(ours._common_crypto.cache_clear)
        with mock.patch.object(ours.ctypes, "CDLL", return_value=object()), self.assertRaisesRegex(ours.NoCipher, "can’t encrypt here"):
            ours.Fernet(KEY).encrypt(b"x")

    def test_a_cipher_that_reports_a_failure_raises(self):
        for status, moved in ((-4300, 0), (0, 0)):
            crypt = mock.Mock(return_value=status)
            with self.subTest(status=status, moved=moved), mock.patch.object(ours, "_common_crypto", return_value=crypt):
                with self.assertRaises(ours.NoCipher):
                    ours.Fernet(KEY).encrypt(b"x")


if __name__ == "__main__":
    unittest.main()
