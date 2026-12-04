"""Secrets sealed in the browser (sealbox.py): sealed here the way WebCrypto does it, opened by the box."""
import base64
import json
import os
import unittest

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from runner import sealbox


def seal_like_a_browser(spki_b64: str, text: str) -> dict:
    """What AgentHub.seal (core.js) does: AES-256-GCM, the key wrapped with RSA-OAEP SHA-256 to the public key."""
    public = serialization.load_der_public_key(base64.b64decode(spki_b64))
    aes, iv = AESGCM.generate_key(bit_length=256), os.urandom(12)
    wrapped = public.encrypt(aes, padding.OAEP(mgf=padding.MGF1(algorithm=hashes.SHA256()), algorithm=hashes.SHA256(), label=None))
    box = AESGCM(aes).encrypt(iv, text.encode("utf-8"), None)
    return {"k": base64.b64encode(wrapped).decode(), "iv": base64.b64encode(iv).decode(), "c": base64.b64encode(box).decode()}


class SealboxTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.box = sealbox.Box()          # one key pair for all tests: making one takes a few seconds on a Pi

    def test_what_the_browser_seals_the_box_opens(self):
        wrapped = seal_like_a_browser(self.box.public_spki(), "A1b2C3d4E5f6G7h8I9j0 ü ✓")
        self.assertEqual(self.box.open(wrapped), "A1b2C3d4E5f6G7h8I9j0 ü ✓")

    def test_a_box_for_another_key_or_a_damaged_one_does_not_open(self):
        other = sealbox.Box()
        wrapped = seal_like_a_browser(other.public_spki(), "geheim")
        with self.assertRaises(sealbox.SealError):
            self.box.open(wrapped)                                       # made for somebody else
        good = seal_like_a_browser(self.box.public_spki(), "geheim")
        for name in ("k", "iv", "c"):
            broken = dict(good, **{name: base64.b64encode(b"x" * 20).decode()})
            with self.assertRaises(sealbox.SealError):
                self.box.open(broken)
        for junk in ({}, {"k": 1}, {"k": "!!", "iv": "", "c": ""}):
            with self.assertRaises(sealbox.SealError):
                self.box.open(junk)

    def test_the_public_key_is_the_one_the_browser_imports(self):
        spki = self.box.public_spki()
        self.assertEqual(spki, self.box.public_spki())                   # the same key every time
        self.assertGreater(len(spki), 500)
        self.assertIsNotNone(serialization.load_der_public_key(base64.b64decode(spki)))


if __name__ == "__main__":
    unittest.main()
