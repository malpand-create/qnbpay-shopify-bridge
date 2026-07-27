# -*- coding: utf-8 -*-
"""
QNBpay <-> Shopify ara yazılımı (prototip, TEST ortamı).

Akış (Seçenek A):
  1. Müşteri Shopify checkout'ta manuel ödeme yöntemini ("Kredi Kartı - QNBpay")
     seçer; sipariş "payment pending" olarak oluşur.
  2. Müşteri bu uygulamanın /pay/<order_id> sayfasına yönlendirilir
     (teşekkür sayfası scripti veya sipariş e-postasındaki link ile).
  3. Sayfadaki form, kart bilgileriyle birlikte DOĞRUDAN müşteri
     tarayıcısından QNBpay paySmart3D'ye gönderilir (kart bu sunucuya uğramaz).
  4. 3D doğrulama sonrası QNBpay müşteriyi return_url/cancel_url'e yönlendirir;
     hash doğrulanır + checkstatus ile teyit edilir → Shopify siparişi
     "ödendi" işaretlenir.
  5. (Opsiyonel) QNBpay satış webhook'u /qnbpay/webhook adresine POST eder;
     aynı doğrulama idempotent şekilde tekrarlanır.

NOT: Prototiptir. Canlıya almadan önce README'deki "Canlıya Geçiş Kontrol
Listesi" tamamlanmalıdır.
"""

import os
import time
import hmac
import hashlib

from dotenv import load_dotenv
from flask import Flask, abort, redirect, render_template, request

from qnbpay import QNBpayClient, QNBpayConfig, validate_hash_key
from shopify_client import ShopifyClient

load_dotenv()

# Sürüm — çalışan kodun doğru dosyalar olduğunu teyit etmek için.
APP_VERSION = "2.4"

# template_folder="." → pay.html ve result.html uygulama köküyle aynı dizinde
# (GitHub web yüklemesinde alt klasör karışıklığını önlemek için düz yapı).
app = Flask(__name__, template_folder=".")
print(f"\n=== QNBpay-Shopify Ara Yazilim v{APP_VERSION} baslatiliyor ===")
print("    Shopify: client_credentials (Client ID/Secret) | API 2026-07\n")

QNB = QNBpayClient(QNBpayConfig(
    base_url=os.environ["QNBPAY_BASE_URL"],
    app_id=os.environ["QNBPAY_APP_ID"],
    app_secret=os.environ["QNBPAY_APP_SECRET"],
    merchant_key=os.environ["QNBPAY_MERCHANT_KEY"],
    merchant_id=os.environ.get("QNBPAY_MERCHANT_ID"),
))

SHOPIFY = ShopifyClient(
    shop_domain=os.environ["SHOPIFY_SHOP_DOMAIN"],
    client_id=os.environ["SHOPIFY_CLIENT_ID"],
    client_secret=os.environ["SHOPIFY_CLIENT_SECRET"],
)

PUBLIC_BASE_URL = os.environ["PUBLIC_BASE_URL"].rstrip("/")
LINK_SECRET = os.environ["PAY_LINK_SECRET"]

# invoice_id -> sipariş eşlemesi. Prototipte bellek içi; üretimde kalıcı
# bir tablo (ör. SQLite/Postgres) kullanılmalıdır.
INVOICES = {}


# ---------------------------------------------------------------------------
# Yardımcılar
# ---------------------------------------------------------------------------

def sign_order(order_id: str) -> str:
    """Ödeme linkinin tahmin edilememesi için basit HMAC imzası."""
    return hmac.new(LINK_SECRET.encode(), order_id.encode(), hashlib.sha256).hexdigest()[:24]


def order_gid(order_id: str) -> str:
    return f"gid://shopify/Order/{order_id}"


def new_invoice_id(order_id: str) -> str:
    # Her deneme için benzersiz invoice_id (QNBpay şartı)
    return f"SP{order_id}T{int(time.time())}"


# ---------------------------------------------------------------------------
# Rotalar
# ---------------------------------------------------------------------------

@app.get("/start")
def start():
    """Teşekkür sayfasından çağrılan giriş noktası: /start?order_id=<id>

    Siparişi Shopify'dan doğrular; ödenmemişse imzalı /pay linkine yönlendirir.
    İmza (sig) burada SUNUCU tarafında üretildiği için PAY_LINK_SECRET
    teşekkür sayfası JavaScript'ine hiç ifşa edilmez.
    """
    order_id = (request.args.get("order_id") or "").strip()
    if not order_id.isdigit():
        abort(400)
    order = SHOPIFY.get_order(order_gid(order_id))
    if order is None:
        abort(404)
    if order["displayFinancialStatus"] not in ("PENDING", "AUTHORIZED", "PARTIALLY_PAID"):
        return render_template("result.html", success=True,
                               message="Bu siparişin ödemesi zaten alınmış görünüyor.",
                               order_name=order["name"])
    return redirect(f"/pay/{order_id}?sig={sign_order(order_id)}")


@app.get("/pay/<order_id>")
def pay(order_id):
    if request.args.get("sig") != sign_order(order_id):
        abort(403)

    order = SHOPIFY.get_order(order_gid(order_id))
    if order is None:
        abort(404)
    if order["displayFinancialStatus"] not in ("PENDING", "AUTHORIZED", "PARTIALLY_PAID"):
        return render_template("result.html", success=True,
                               message="Bu siparişin ödemesi zaten alınmış görünüyor.",
                               order_name=order["name"])

    money = order["totalOutstandingSet"]["presentmentMoney"]
    total = float(money["amount"])
    currency = money["currencyCode"]
    customer = order.get("customer") or {}

    invoice_id = new_invoice_id(order_id)
    INVOICES[invoice_id] = {"order_id": order_id, "total": total, "currency": currency}

    fields = QNB.build_pay_smart_3d_fields(
        invoice_id=invoice_id,
        total=total,
        currency_code=currency,
        installments_number=1,
        name=customer.get("firstName") or "Musteri",
        surname=customer.get("lastName") or order["name"],
        invoice_description=f"Shopify siparişi {order['name']}",
        items=[{"name": f"Siparis {order['name']}", "price": total,
                "quantity": 1, "description": "Mavruka siparis odemesi"}],
        return_url=f"{PUBLIC_BASE_URL}/qnbpay/return",
        cancel_url=f"{PUBLIC_BASE_URL}/qnbpay/cancel",
        response_method="POST",
    )

    return render_template(
        "pay.html",
        action_url=QNB.pay_smart_3d_url,
        fields=fields,
        order_name=order["name"],
        total=f"{total:.2f}",
        currency=currency,
    )


def _finalize(params):
    """3D dönüşü ve webhook için ortak doğrulama + sipariş güncelleme."""
    hash_key = params.get("hash_key", "")
    invoice_id = params.get("invoice_id") or ""
    status, h_total, h_invoice, h_order_no, h_currency = validate_hash_key(
        hash_key, QNB.config.app_secret
    )

    if status is None or (invoice_id and h_invoice and str(h_invoice) != str(invoice_id)):
        return False, "Hash doğrulanamadı — istek QNBpay kaynaklı olmayabilir."

    inv = INVOICES.get(str(h_invoice or invoice_id))
    if inv is None:
        return False, f"Bilinmeyen invoice_id: {h_invoice or invoice_id}"

    # Tutar kontrolü (taban kuralı: eksik tahsilat kabul edilmez)
    if h_total is not None and abs(float(h_total) - float(inv["total"])) > 0.01:
        return False, "Tutar uyuşmazlığı tespit edildi."

    if str(status) not in ("1", "COMPLETED"):
        return False, "Ödeme başarısız veya tamamlanmadı."

    # Çift teyit: checkstatus
    cs = QNB.check_status(h_invoice or invoice_id)
    cs_row = cs[0] if isinstance(cs, list) else cs
    if str(cs_row.get("transaction_status", "")).lower() not in ("completed", "pending"):
        return False, f"checkstatus teyidi başarısız: {cs_row.get('transaction_status')}"

    # Shopify siparişini ödendi işaretle (idempotent)
    gid = order_gid(inv["order_id"])
    order = SHOPIFY.get_order(gid)
    if order["displayFinancialStatus"] != "PAID":
        SHOPIFY.mark_order_as_paid(gid)
        SHOPIFY.add_order_note(
            gid,
            f"QNBpay tahsilatı: invoice_id={h_invoice or invoice_id}, "
            f"order_no={h_order_no}, tutar={h_total} {h_currency or inv['currency']}",
        )
    return True, order["name"]


@app.route("/qnbpay/return", methods=["GET", "POST"])
def qnbpay_return():
    params = request.form if request.method == "POST" else request.args
    ok, message = _finalize(params)
    if ok:
        return render_template("result.html", success=True,
                               message="Ödemeniz başarıyla alındı. Teşekkür ederiz.",
                               order_name=message)
    return render_template("result.html", success=False, message=message)


@app.route("/qnbpay/cancel", methods=["GET", "POST"])
def qnbpay_cancel():
    return render_template("result.html", success=False,
                           message="Ödeme tamamlanamadı. Kartınızdan tahsilat yapılmadıysa "
                                   "tekrar deneyebilirsiniz.")


@app.post("/qnbpay/webhook")
def qnbpay_webhook():
    ok, message = _finalize(request.form)
    # Webhook'a her durumda 200 dönmek yeniden denemeleri kontrol altında tutar;
    # hata durumu log'a yazılır.
    app.logger.info("Webhook sonucu: ok=%s message=%s", ok, message)
    return {"ok": ok, "message": message}, 200


@app.get("/healthz")
def healthz():
    return {"status": "ok", "version": APP_VERSION}


@app.get("/version")
def version():
    from shopify_client import API_VERSION
    return {
        "app_version": APP_VERSION,
        "shopify_mode": "client_credentials",
        "shopify_api_version": API_VERSION,
    }


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=True)
