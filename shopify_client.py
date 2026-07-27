# -*- coding: utf-8 -*-
"""
Shopify Admin API (GraphQL) istemcisi — Dev Dashboard "client credentials" akışı.

Yeni Shopify Dev Dashboard uygulamaları (1 Ocak 2026'dan sonra) eski tip
tek seferlik 'shpat_' token vermez. Bunun yerine Client ID + Client Secret ile
token endpoint'ten programatik olarak token alınır (client_credentials grant).
Token 24 saat geçerlidir; süresi dolunca otomatik yenilenir.

Gerekli .env değerleri:
  SHOPIFY_SHOP_DOMAIN=mavruka.myshopify.com
  SHOPIFY_CLIENT_ID=...        (Dev Dashboard -> Ayarlar -> İstemci Kimliği)
  SHOPIFY_CLIENT_SECRET=...    (Dev Dashboard -> Ayarlar -> Gizli anahtar)

Ön koşul: uygulama mağazaya yüklenmiş ve read_orders + write_orders
kapsamları verilmiş olmalı.
"""

import time
import requests

CLIENT_VERSION = "2.1"
API_VERSION = "2026-07"


class ShopifyClient:
    def __init__(self, shop_domain, client_id, client_secret, timeout=30):
        # shop_domain örn: "mavruka.myshopify.com"
        self.shop_domain = shop_domain
        self.client_id = client_id
        self.client_secret = client_secret
        self.timeout = timeout
        self.endpoint = f"https://{shop_domain}/admin/api/{API_VERSION}/graphql.json"
        self._token = None
        self._token_expiry = 0  # epoch saniye

    # --- Token yönetimi (client_credentials grant) ---
    def _fetch_token(self):
        resp = requests.post(
            f"https://{self.shop_domain}/admin/oauth/access_token",
            data={
                "grant_type": "client_credentials",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
            },
            headers={"Accept": "application/json"},
            timeout=self.timeout,
        )
        resp.raise_for_status()
        body = resp.json()
        self._token = body["access_token"]
        # expires_in genelde 86399 (24 saat). 5 dk pay bırakıyoruz.
        self._token_expiry = time.time() + int(body.get("expires_in", 86399)) - 300
        return self._token

    def _get_token(self):
        if not self._token or time.time() >= self._token_expiry:
            self._fetch_token()
        return self._token

    def _headers(self):
        return {
            "X-Shopify-Access-Token": self._get_token(),
            "Content-Type": "application/json",
        }

    def _gql(self, query, variables=None):
        resp = requests.post(
            self.endpoint,
            json={"query": query, "variables": variables or {}},
            headers=self._headers(),
            timeout=self.timeout,
        )
        # Token bir şekilde geçersizse bir kez yenileyip tekrar dene
        if resp.status_code == 401:
            self._fetch_token()
            resp = requests.post(
                self.endpoint,
                json={"query": query, "variables": variables or {}},
                headers=self._headers(),
                timeout=self.timeout,
            )
        resp.raise_for_status()
        body = resp.json()
        if body.get("errors"):
            raise RuntimeError(f"Shopify GraphQL hatası: {body['errors']}")
        return body["data"]

    # --- Sipariş işlemleri ---
    def get_order(self, order_gid):
        """Sipariş özetini getirir. order_gid: gid://shopify/Order/123456

        Not: customer alanı bilerek istenmiyor — read_customers kapsamı
        gerektirmemek için (en az yetki ilkesi). QNBpay formundaki ad/soyad
        sipariş numarasından türetilir; kartla doğrulamayı etkilemez.
        """
        query = """
        query($id: ID!) {
          order(id: $id) {
            id
            name
            displayFinancialStatus
            totalOutstandingSet { presentmentMoney { amount currencyCode } }
            totalPriceSet { presentmentMoney { amount currencyCode } }
          }
        }"""
        return self._gql(query, {"id": order_gid})["order"]

    def mark_order_as_paid(self, order_gid):
        """Manuel ödeme yöntemli, ödemesi bekleyen siparişi 'ödendi' işaretler."""
        mutation = """
        mutation($input: OrderMarkAsPaidInput!) {
          orderMarkAsPaid(input: $input) {
            order { id displayFinancialStatus }
            userErrors { field message }
          }
        }"""
        data = self._gql(mutation, {"input": {"id": order_gid}})
        errors = data["orderMarkAsPaid"]["userErrors"]
        if errors:
            raise RuntimeError(f"orderMarkAsPaid hatası: {errors}")
        return data["orderMarkAsPaid"]["order"]

    def add_order_note(self, order_gid, note):
        mutation = """
        mutation($input: OrderInput!) {
          orderUpdate(input: $input) {
            order { id }
            userErrors { field message }
          }
        }"""
        return self._gql(mutation, {"input": {"id": order_gid, "note": note}})
