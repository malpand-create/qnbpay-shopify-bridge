# QNBpay ↔ Shopify Ara Yazılımı (Prototip)

Shopify'ın kapalı checkout mimarisi nedeniyle QNBpay doğrudan ödeme sayfasına
eklenemez. Bu prototip, **"manuel ödeme yöntemi + harici tahsilat"** mimarisiyle
(Seçenek A) QNBpay sanal POS tahsilatını Shopify siparişlerine bağlar.

## Akış

```
Müşteri (Shopify Checkout)
  └─ "Kredi Kartı — QNBpay" manuel ödeme yöntemi → sipariş PENDING oluşur
       └─ /pay/<order_id>?sig=... (bu uygulama) → ödeme formu
            └─ Form, müşteri tarayıcısından DOĞRUDAN QNBpay paySmart3D'ye gider
                 (kart verisi bu sunucuya uğramaz → PCI kapsamı daralır)
                 └─ 3D Secure (banka)
                      ├─ return_url → hash doğrula + checkstatus teyidi
                      │     └─ Shopify orderMarkAsPaid + sipariş notu
                      └─ cancel_url → hata sayfası
QNBpay Satış WebHook → /qnbpay/webhook (yedek/idempotent teyit)
```

## Dosyalar

| Dosya | Görev |
|---|---|
| `qnbpay.py` | Hash üretim/doğrulama (AES-256-CBC, resmi PHP örneğiyle birebir) + API istemcisi (token, getpos, checkstatus, refund) |
| `shopify_client.py` | Shopify Admin GraphQL (sipariş okuma, `orderMarkAsPaid`, not ekleme) |
| `app.py` | Flask uygulaması: `/pay/<order_id>`, `/qnbpay/return`, `/qnbpay/cancel`, `/qnbpay/webhook` |
| `templates/` | Ödeme formu ve sonuç sayfaları |
| `tests/test_hash.py` | Hash birim testleri (dokümandaki örnek hash dahil) |

## Kurulum (Test)

1. `pip install -r requirements.txt`
2. `.env.example` → `.env` kopyalayın. Test kimlik bilgileri hazır yazılıdır.
3. Shopify yönetici panelinde **Settings → Apps → Develop apps** ile custom app
   oluşturun; `read_orders`, `write_orders` kapsamlarını verin; Admin API
   token'ını `.env` içine yazın.
4. Uygulamayı internete açık bir adreste çalıştırın (test için ngrok/cloudflared
   tüneli yeterli) ve `PUBLIC_BASE_URL` değerini bu adres yapın.
5. Shopify **Settings → Payments → Manual payment methods** altında
   "Kredi Kartı — QNBpay" adında manuel yöntem ekleyin.
6. Test siparişi oluşturun; `/pay/<order_id>?sig=<imza>` linkini açın
   (imza: `sign_order()` — teşekkür sayfası scripti veya e-posta şablonuna
   eklenebilir).
7. Dokümandaki test kartlarıyla (örn. Visa `4022 7805 2066 9303`, 01/50) ödeyin.

## Doğrulananlar (27.07.2026)

- Hash üretimi/çözümü, QNBpay dokümanındaki örnek hash ile birebir uyumlu.
- Test ortamında `token` (status 100), `getpos` (taksit listesi) ve
  `checkstatus` (hash kabul edildi) çağrıları başarılı.
- 3D form gönderimi ve webhook, tarayıcı + tünel gerektirdiğinden canlı
  test kullanıcı ortamında yapılmalıdır.

## Canlıya Geçiş Kontrol Listesi

- [ ] **Anahtar rotasyonu:** Canlı anahtarlar Word dosyasında açık paylaşıldığı
      için QNBpay panelinden yenilenmeli, `.env`'e öyle yazılmalı.
- [ ] `QNBPAY_BASE_URL=https://portal.qnbpay.com.tr/ccpayment`
- [ ] QNBpay paneli → Ayarlar → Entegrasyon & API'de **Satış Web Hook** anahtarı
      oluşturulup URL olarak `https://<alan>/qnbpay/webhook` girilmeli;
      **QNBpay Operasyon ekibinden firewall izni istenmelidir** (dokümandaki şart).
- [ ] `INVOICES` bellek içi sözlüğü kalıcı veritabanına (SQLite/Postgres) taşınmalı.
- [ ] `PAY_LINK_SECRET` güçlü rastgele değerle değiştirilmeli.
- [ ] Teşekkür sayfasına / sipariş e-postasına ödeme linki yerleştirilmeli
      (Checkout → Additional scripts veya e-posta şablonu).
- [ ] Ödenmeyen PENDING siparişler için otomatik iptal/hatırlatma kurgusu.
- [ ] İade akışı: Shopify'da iade → `refund` API çağrısı (manuel veya otomatik).
- [ ] KVKK/PCI değerlendirmesi: kart verisi sunucuya uğramıyor; yine de SSL,
      log hijyeni ve erişim kontrolü gözden geçirilmeli.

## Bilinen Sınırlamalar

- Ödeme, Shopify checkout'un **içinde değil**, sipariş sonrası ayrı sayfada
  alınır (Shopify'ın onaylı Payments App zorunluluğu nedeniyle mimari sınır).
- Taksit şu an tek çekim (`installments_number=1`); taksit seçtirme için
  `getpos` sonuçlarıyla form genişletilebilir (komisyon/vade farkı kuralları
  netleştirilmeli).
- Yarım kalan ödemeler PENDING sipariş bırakır; operasyonel takip gerekir.
