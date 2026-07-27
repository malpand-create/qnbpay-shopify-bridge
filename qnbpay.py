# -*- coding: utf-8 -*-
"""
QNBpay API istemcisi ve hash yardımcıları.

Hash algoritması, QNBpay resmi dokümantasyonundaki PHP örneğinin
(apidocs.qnbpay.com.tr -> "Hash Key Oluşturma Kod Örnekleri") birebir
Python karşılığıdır:

  generateHashKey:
    iv   = sha1(rastgele)[:16]
    salt = sha1(rastgele)[:4]
    password = sha1(app_secret)  (hex)
    key  = sha256(password + salt) (hex)  -> AES anahtarı ilk 32 bayt
    ciphertext = AES-256-CBC(data, key[:32], iv) -> base64
    bundle = "iv:salt:base64", '/' karakteri '__' ile değiştirilir

  validateHashKey (QNBpay'den gelen hash'in çözümü):
    çözülen metin: status|total|invoice_id|order_id|currency_code
"""

import base64
import hashlib
import json
import secrets

import requests
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad


class QNBpayConfig:
    def __init__(self, base_url, app_id, app_secret, merchant_key, merchant_id=None):
        # base_url örn: https://test.qnbpay.com.tr/ccpayment
        self.base_url = base_url.rstrip("/")
        self.app_id = app_id
        self.app_secret = app_secret
        self.merchant_key = merchant_key
        self.merchant_id = merchant_id


# ---------------------------------------------------------------------------
# Hash yardımcıları
# ---------------------------------------------------------------------------

def _derive_key(app_secret: str, salt: str) -> bytes:
    password = hashlib.sha1(app_secret.encode("utf-8")).hexdigest()
    salt_with_password = hashlib.sha256((password + salt).encode("utf-8")).hexdigest()
    # PHP openssl_encrypt anahtarı 32 bayta keser
    return salt_with_password[:32].encode("utf-8")


def generate_hash_key(data: str, app_secret: str) -> str:
    """QNBpay isteklerinde kullanılacak hash_key üretir (PHP örneğiyle birebir)."""
    iv = hashlib.sha1(secrets.token_bytes(16)).hexdigest()[:16]
    salt = hashlib.sha1(secrets.token_bytes(16)).hexdigest()[:4]
    key = _derive_key(app_secret, salt)

    cipher = AES.new(key, AES.MODE_CBC, iv.encode("utf-8"))
    encrypted = base64.b64encode(
        cipher.encrypt(pad(data.encode("utf-8"), AES.block_size))
    ).decode("utf-8")

    bundle = f"{iv}:{salt}:{encrypted}"
    return bundle.replace("/", "__")


def validate_hash_key(hash_key: str, app_secret: str):
    """
    QNBpay'den (3D dönüş / webhook) gelen hash_key'i çözer.
    Dönen değer: (status, total, invoice_id, order_id, currency_code)
    Çözülemezse (None, None, None, None, None) döner.
    """
    empty = (None, None, None, None, None)
    if not hash_key:
        return empty
    try:
        hash_key = hash_key.replace("__", "/")
        components = hash_key.split(":")
        if len(components) < 3:
            return empty
        iv, salt, encrypted = components[0], components[1], ":".join(components[2:])
        key = _derive_key(app_secret, salt)

        cipher = AES.new(key, AES.MODE_CBC, iv.encode("utf-8"))
        decrypted = unpad(
            cipher.decrypt(base64.b64decode(encrypted)), AES.block_size
        ).decode("utf-8")

        if "|" not in decrypted:
            return empty
        parts = decrypted.split("|")
        # status | total | invoice_id | order_id | currency_code
        parts += [None] * (5 - len(parts))
        return tuple(parts[:5])
    except Exception:
        return empty


# İstek tipine göre hash veri dizilimleri (resmi dokümandaki sıralamalar)

def payment_hash(total, installments, currency_code, merchant_key, invoice_id, app_secret):
    data = f"{total}|{installments}|{currency_code}|{merchant_key}|{invoice_id}"
    return generate_hash_key(data, app_secret)


def check_status_hash(invoice_id, merchant_key, app_secret):
    return generate_hash_key(f"{invoice_id}|{merchant_key}", app_secret)


def refund_hash(total, invoice_id, merchant_key, app_secret):
    return generate_hash_key(f"{total}|{invoice_id}|{merchant_key}", app_secret)


def confirm_payment_hash(merchant_key, invoice_id, confirm_status, app_secret):
    return generate_hash_key(f"{merchant_key}|{invoice_id}|{confirm_status}", app_secret)


# ---------------------------------------------------------------------------
# API istemcisi
# ---------------------------------------------------------------------------

class QNBpayClient:
    def __init__(self, config: QNBpayConfig, timeout=30):
        self.config = config
        self.timeout = timeout
        self._token = None

    # --- Token ---
    def get_token(self) -> str:
        resp = requests.post(
            f"{self.config.base_url}/api/token",
            json={"app_id": self.config.app_id, "app_secret": self.config.app_secret},
            timeout=self.timeout,
        )
        resp.raise_for_status()
        body = resp.json()
        # Yanıt formatı: {"status_code":100, "data":{"token":"...", ...}} (doküman)
        token = (body.get("data") or {}).get("token") or body.get("token")
        if not token:
            raise RuntimeError(f"Token alınamadı: {body}")
        self._token = token
        return token

    def _auth_headers(self):
        if not self._token:
            self.get_token()
        return {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/json",
        }

    # --- Taksit / POS sorgulama ---
    def get_pos(self, credit_card_prefix, amount, currency_code="TRY",
                is_comission_from_user="2"):
        payload = {
            "credit_card": credit_card_prefix,
            "amount": str(amount),
            "currency_code": currency_code,
            "merchant_key": self.config.merchant_key,
            "is_comission_from_user": is_comission_from_user,
        }
        resp = requests.post(
            f"{self.config.base_url}/api/getpos",
            json=payload, headers=self._auth_headers(), timeout=self.timeout,
        )
        resp.raise_for_status()
        return resp.json()

    # --- İşlem durumu ---
    def check_status(self, invoice_id, include_pending=True):
        payload = {
            "merchant_key": self.config.merchant_key,
            "invoice_id": str(invoice_id),
            "include_pending_status": include_pending,
            "hash_key": check_status_hash(
                invoice_id, self.config.merchant_key, self.config.app_secret
            ),
        }
        resp = requests.post(
            f"{self.config.base_url}/api/checkstatus",
            json=payload, headers=self._auth_headers(), timeout=self.timeout,
        )
        resp.raise_for_status()
        return resp.json()

    # --- İade ---
    def refund(self, invoice_id, amount):
        payload = {
            "invoice_id": str(invoice_id),
            "merchant_key": self.config.merchant_key,
            "amount": str(amount),
            "hash_key": refund_hash(
                amount, invoice_id, self.config.merchant_key, self.config.app_secret
            ),
        }
        resp = requests.post(
            f"{self.config.base_url}/api/refund",
            json=payload, headers=self._auth_headers(), timeout=self.timeout,
        )
        resp.raise_for_status()
        return resp.json()

    # --- 3D ödeme form alanları ---
    def build_pay_smart_3d_fields(self, *, invoice_id, total, currency_code,
                                  installments_number, name, surname,
                                  invoice_description, items,
                                  return_url, cancel_url,
                                  is_comission_from_user="2",
                                  response_method="POST"):
        """
        paySmart3D için (kart bilgileri HARİÇ) form alanlarını üretir.
        Kart bilgileri müşteri tarayıcısından doğrudan QNBpay'e gönderilir;
        bu sunucuya asla uğramaz (PCI kapsamını daraltır).
        """
        return {
            "merchant_key": self.config.merchant_key,
            "invoice_id": str(invoice_id),
            "invoice_description": invoice_description,
            "total": f"{float(total):.2f}",
            "currency_code": currency_code,
            "installments_number": str(installments_number),
            "name": name,
            "surname": surname,
            "items": json.dumps(items, ensure_ascii=False),
            "return_url": return_url,
            "cancel_url": cancel_url,
            "transaction_type": "Auth",
            "payment_completed_by": "app",
            "is_comission_from_user": str(is_comission_from_user),
            "response_method": response_method,
            "hash_key": payment_hash(
                f"{float(total):.2f}", installments_number, currency_code,
                self.config.merchant_key, invoice_id, self.config.app_secret,
            ),
        }

    @property
    def pay_smart_3d_url(self):
        return f"{self.config.base_url}/api/paySmart3D"
