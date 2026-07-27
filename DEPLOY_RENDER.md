# Render'a Dağıtım (Kalıcı Sunucu)

Hedef: ara yazılımı `https://qnbpay-shopify-bridge.onrender.com` gibi kalıcı,
HTTPS'li bir adreste çalıştırmak. ngrok yerine bu adres kullanılacak.

Şu an QNBpay **TEST** ortamıyla çalışır (canlı para hareketi yok). Canlıya
geçiş en sonda, ayrı bir adımdır.

---

## A) Kodu GitHub'a koyun (bir kez)

Render, kodu bir Git deposundan alır.

1. github.com'da ücretsiz hesap açın / girin → **New repository** →
   ad: `qnbpay-shopify-bridge` → **Private** seçin → Create.
2. Yeni depo sayfasında **"uploading an existing file"** bağlantısına tıklayın.
3. Bu klasördeki **tüm dosyaları** sürükleyip bırakın:
   `app.py, qnbpay.py, shopify_client.py, requirements.txt, Procfile,
   render.yaml, .gitignore, templates/ (pay.html + result.html), VERSION.txt`
   - **`.env` dosyasını YÜKLEMEYİN** (gizli bilgi içerir; `.gitignore` zaten dışlar).
4. **Commit changes**.

---

## B) Render'da servis oluşturun

1. render.com'da hesap açın → GitHub ile bağlanın.
2. **New +** → **Blueprint** → `qnbpay-shopify-bridge` deposunu seçin.
   Render `render.yaml`'ı okuyup servisi kurar.
3. Kurulumda sizden **iki gizli değer** istenecek (env var):
   - `SHOPIFY_CLIENT_SECRET` = Dev Dashboard → QNBpay Bridge → Ayarlar → **Gizli anahtar** (`shpss_...`)
   - `PUBLIC_BASE_URL` = şimdilik boş bırakın veya bir yer tutucu girin; C adımında düzelteceğiz.
4. **Apply** / **Create** → ilk derleme başlar (~2-3 dk).

---

## C) Public adresi bağlayın

1. Servis oluşunca Render size bir URL verir, örn:
   `https://qnbpay-shopify-bridge.onrender.com`
2. Render → servis → **Environment** → `PUBLIC_BASE_URL` değerini bu URL yapın
   (sonunda `/` olmadan).
3. **Save** → servis otomatik yeniden dağıtılır.

---

## D) Doğrulama

Tarayıcıda açın:

- `https://<adresiniz>.onrender.com/healthz` → `{"status":"ok","version":"2.1"}`
- `https://<adresiniz>.onrender.com/version` →
  `{"app_version":"2.1","shopify_mode":"client_credentials","shopify_api_version":"2026-07"}`

Görüyorsanız sunucu yayında ve Shopify'a bağlı demektir.

---

## E) Test ödemesi (kalıcı adreste)

Yeni bir test siparişi için ödeme linki artık şu formatta olur:
`https://<adresiniz>.onrender.com/pay/<order_id>?sig=<imza>`

İmza, Render'ın ürettiği `PAY_LINK_SECRET`'e bağlıdır. Link üretimi ve
teşekkür sayfasına yerleştirme **Madde 4**'te yapılacak.

---

## Notlar / Sınırlamalar

- **Tek worker:** `INVOICES` bellek içi tutulduğu için Procfile/blueprint tek
  worker ile çalışır. Yeniden dağıtımda (deploy) bellekteki bekleyen kayıtlar
  sıfırlanır; devam eden bir ödeme o an etkilenebilir. Yüksek hacim/güvenlik
  için ileride küçük bir veritabanı (Postgres) eklenmeli.
- **Ücretsiz katman uyur:** İlk isteği yavaşlatır ve webhook'u kaçırabilir;
  ödeme için `starter` (ücretli) katman önerilir. `render.yaml`'da `plan: starter`.
- **Canlıya geçiş (sonra):** `QNBPAY_BASE_URL` → `https://portal.qnbpay.com.tr/ccpayment`
  ve QNBpay panelinden alınan CANLI `APP_ID/APP_SECRET/MERCHANT_KEY` değerleri
  Render panelinden girilir (git'e koymayın).
