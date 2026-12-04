"""A secret sealed in the browser for the one process that holds this key pair. Standard library and `cryptography`.

The browser (WebCrypto) encrypts the text with a fresh AES-256-GCM key and wraps that key with RSA-OAEP (SHA-256) to
this process's public key; the web service and everything in between see only the ciphertext. The key pair lives in
memory, made on first use (a few seconds on a Pi): after a restart the page simply fetches the new public key. The
runner uses it for AI keys, the broker (which gets this file copied into its image) for the keys and passwords of
devices. The wire format: {"k": wrapped AES key, "iv": 12 bytes, "c": ciphertext}, each base64.
"""
import base64


class SealError(Exception):
    """The box could not be opened: not made for this key pair, damaged, or not text."""


class Box:
    def __init__(self):
        self._private = None

    def _key(self):
        if self._private is None:
            from cryptography.hazmat.primitives.asymmetric import rsa
            self._private = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        return self._private

    def public_spki(self) -> str:
        """The public key as base64 (SubjectPublicKeyInfo, DER), what the browser imports."""
        from cryptography.hazmat.primitives import serialization
        der = self._key().public_key().public_bytes(serialization.Encoding.DER,
                                                    serialization.PublicFormat.SubjectPublicKeyInfo)
        return base64.b64encode(der).decode("ascii")

    def open(self, wrapped: dict) -> str:
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        try:
            aes = self._key().decrypt(base64.b64decode(wrapped["k"]), padding.OAEP(
                mgf=padding.MGF1(algorithm=hashes.SHA256()), algorithm=hashes.SHA256(), label=None))
            return AESGCM(aes).decrypt(base64.b64decode(wrapped["iv"]), base64.b64decode(wrapped["c"]), None).decode("utf-8")
        except Exception:
            raise SealError("secret") from None
