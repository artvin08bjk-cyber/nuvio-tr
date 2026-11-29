import json
from urllib.parse import urljoin
from playwright.sync_api import sync_playwright

# --- AYARLAR ---
KATEGORI_URL = "https://siten.com/uretim-videolari"
LINK_FILTRESI = "/video/"          # Sadece içinde bu ifade geçen linkleri toplar
MAX_VIDEO = 30                     # Tek seferde taranacak en fazla video sayısı
KAYNAK_ADI = "Otomatik Depo"
VARSAYILAN_TYPE = "tv"             # "tv" (bölüm sırasıyla) veya "movie"
SERI_TMDB_ID = "101"               # "tv" modunda tüm videoların bağlı olacağı ID
# ----------------

PLAY_SECICILERI = [
    "button[aria-label*='Play' i]",
    "button[aria-label*='Oynat' i]",
    ".vjs-big-play-button",
    ".plyr__control--overlaid",
    "[class*='play-button' i]",
    "[class*='play_btn' i]",
    "video"
]


def linkleri_topla(sayfa):
    sayfa.goto(KATEGORI_URL, wait_until="domcontentloaded", timeout=30000)
    sayfa.wait_for_timeout(3000)

    ham_linkler = sayfa.eval_on_selector_all(
        "a[href]",
        "els => els.map(e => e.getAttribute('href'))"
    )

    temiz_linkler = []
    gorulenler = set()

    for href in ham_linkler:
        if not href:
            continue
        tam_link = urljoin(KATEGORI_URL, href).split("#")[0]
        if LINK_FILTRESI in tam_link and tam_link not in gorulenler:
            gorulenler.add(tam_link)
            temiz_linkler.append(tam_link)
        if len(temiz_linkler) >= MAX_VIDEO:
            break

    return temiz_linkler


def oynaticiya_tikla(sayfa):
    # Önce ana sayfadaki olası play butonlarını dene
    for secici in PLAY_SECICILERI:
        try:
            hedef = sayfa.locator(secici).first
            if hedef.is_visible(timeout=1000):
                hedef.click(force=True, timeout=2000)
                return True
        except Exception:
            continue

    # Video iframe içindeyse tüm frame'lerde dene
    for frame in sayfa.frames:
        if frame == sayfa.main_frame:
            continue
        for secici in PLAY_SECICILERI:
            try:
                hedef = frame.locator(secici).first
                if hedef.is_visible(timeout=800):
                    hedef.click(force=True, timeout=2000)
                    return True
            except Exception:
                continue

    # Hiçbiri eşleşmezse ilk iframe'in ortasına tıkla
    try:
        iframe = sayfa.locator("iframe").first
        if iframe.is_visible(timeout=1000):
            kutu = iframe.bounding_box()
            if kutu:
                sayfa.mouse.click(kutu["x"] + kutu["width"] / 2, kutu["y"] + kutu["height"] / 2)
                return True
    except Exception:
        pass

    return False


def videolari_guncelle():
    bulunan_videolar = []

    with sync_playwright() as p:
        tarayici = p.chromium.launch(headless=True)
        baglam = tarayici.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        )
        sayfa = baglam.new_page()

        sayfa_linkleri = linkleri_topla(sayfa)
        print(f"Kategoride {len(sayfa_linkleri)} sayfa bulundu.")

        for sira, link in enumerate(sayfa_linkleri, start=1):
            yakalanan_video = None

            def trafik_dinle(istek):
                nonlocal yakalanan_video
                adres = istek.url
                if (".m3u8" in adres or ".mp4" in adres) and not yakalanan_video:
                    yakalanan_video = adres

            sayfa.on("request", trafik_dinle)
            baslik = f"Video {sira}"

            try:
                sayfa.goto(link, wait_until="domcontentloaded", timeout=30000)
                sayfa.wait_for_timeout(3000)
                baslik = (sayfa.title() or baslik).strip()

                # Otomatik başlamadıysa oynatıcıya tıkla ve 4 sn daha dinle
                if not yakalanan_video:
                    oynaticiya_tikla(sayfa)
                    sayfa.wait_for_timeout(4000)

            except Exception as hata:
                print(f"Hata ({link}): {hata}")
            finally:
                sayfa.remove_listener("request", trafik_dinle)

            if yakalanan_video:
                bulunan_videolar.append({
                    "tmdbId": SERI_TMDB_ID if VARSAYILAN_TYPE == "tv" else str(100 + sira),
                    "type": VARSAYILAN_TYPE,
                    "season": 1,
                    "episode": sira,
                    "name": KAYNAK_ADI,
                    "title": baslik,
                    "quality": "Auto",
                    "url": yakalanan_video,
                    "referer": link
                })
                print(f"[OK] {baslik}")
            else:
                print(f"[BOS] Video yakalanamadı: {link}")

        tarayici.close()

    with open("videos.json", "w", encoding="utf-8") as dosya:
        json.dump({"videos": bulunan_videolar}, dosya, ensure_ascii=False, indent=2)

    print(f"Tamamlandı: {len(bulunan_videolar)} video kaydedildi.")


if __name__ == "__main__":
    videolari_guncelle()
