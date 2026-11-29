import json
import re
import time
from urllib.parse import urljoin, urlparse
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout

# --- SADECE SITELERINI BURAYA EKLE ---
SITELER = [
    {
        "ad": "1. Sitem",
        "url": "https://dizipal1599.com/yabanci-dizi-izle",
        "tmdbId": "101",
        "type": "tv",
        "season": 1
    }
]

MAX_DAKIKA = 5
TEST_LIMITI = 3   # Ilk testte sadece 3 sayfa tarar. Tum site icin 0 yap.
MIN_MP4_MB = 2
# -------------------------------------

PLAY_SECICILERI = [
    "button[aria-label*='Play' i]",
    "button[aria-label*='Oynat' i]",
    ".vjs-big-play-button",
    ".plyr__control--overlaid",
    "[class*='play-button' i]",
    "[class*='play_btn' i]",
    "video"
]

REKLAM_GEC_SECICILERI = [
    "button:has-text('Reklamı Geç')",
    "button:has-text('Reklamı Atla')",
    "button:has-text('Skip Ad')",
    "button:has-text('Skip')",
    "[class*='skip-ad' i]",
    "[class*='skip_ad' i]"
]

SONRAKI_SAYFA_SECICILERI = [
    "a[rel='next']", "a.next", "a.nextpostslink", "li.next a",
    "a:has-text('Sonraki')", "a:has-text('İleri')", "a:has-text('Next')", "a:has-text('»')"
]

REKLAM_DESENI = re.compile(
    r"(doubleclick|googlesyndication|googleadservices|imasdk|2mdn\.net|"
    r"adnxs|pubmatic|rubiconproject|criteo|taboola|outbrain|mgid|"
    r"exoclick|popads|popcash|propellerads|adsterra|juicyads|trafficjunky|"
    r"adserver|preroll|midroll|postroll|vpaid|/vast|/ads/|/reklam|"
    r"reklam|sponsor|banner|teaser|promo[\-_/.])",
    re.IGNORECASE
)

DISLA_KELIMELER = (
    "/iletisim", "/hakkimizda", "/gizlilik", "/kullanim", "/kvkk",
    "/giris", "/kayit", "/login", "/register", "/hesabim", "/sepet",
    "/wp-admin", "/wp-login", "/feed", "/etiket/", "/tag/", "/author/",
    "/yazar/", "/page/", "?page=", "?sayfa=", "mailto:", "tel:",
    ".jpg", ".jpeg", ".png", ".webp", ".gif", ".pdf", ".zip"
)


def reklam_mi(url):
    return bool(url and REKLAM_DESENI.search(url))


def ayni_domain_mi(url1, url2):
    d1 = urlparse(url1).netloc.lower().replace("www.", "")
    d2 = urlparse(url2).netloc.lower().replace("www.", "")
    return d1 == d2 and d1 != ""


def gecerli_icerik_linki_mi(tam_link, gercek_url):
    if not tam_link or not tam_link.startswith("http"):
        return False
    if not ayni_domain_mi(tam_link, gercek_url):
        return False
    kucuk = tam_link.lower()
    if any(k in kucuk for k in DISLA_KELIMELER):
        return False
    yol = urlparse(tam_link).path.strip("/")
    return bool(yol) and tam_link.rstrip("/") != gercek_url.rstrip("/")


def json_kaydet(bulunan_videolar):
    with open("videos.json", "w", encoding="utf-8") as dosya:
        json.dump({"videos": bulunan_videolar}, dosya, ensure_ascii=False, indent=2)


def en_iyi_videoyu_sec(adaylar):
    if not adaylar:
        return None
    hls_listesi = [a for a in adaylar if a["is_hls"]]
    if hls_listesi:
        masterlar = [a for a in hls_listesi if "master" in a["url"].lower() or "index" in a["url"].lower()]
        return (masterlar[-1] if masterlar else hls_listesi[-1])["url"]
    buyukler = sorted(adaylar, key=lambda x: x["boyut"], reverse=True)
    if buyukler[0]["boyut"] > 0:
        return buyukler[0]["url"]
    return adaylar[-1]["url"]


def sayfa_linklerini_oku(sayfa):
    return sayfa.evaluate(
        """() => {
            const icerik = Array.from(document.querySelectorAll("a[href]"))
                .filter(a => !a.closest("header, footer, nav"));
            const hedef = icerik.length > 0 ? icerik : Array.from(document.querySelectorAll("a[href]"));
            return hedef.map(a => ({
                href: a.getAttribute("href") || "",
                text: (a.innerText || a.getAttribute("title") || "").trim()
            }));
        }"""
    )


def guvenli_git(sayfa, url):
    try:
        yanit = sayfa.goto(url, wait_until="domcontentloaded", timeout=25000)
        return yanit.status if yanit else None
    except PlaywrightTimeout:
        print("  [UYARI] Sayfa 25 sn icinde tam yuklenmedi, mevcut hali taraniyor...")
        return None


def sonraki_sayfa_linkini_bul(sayfa, mevcut_url, ziyaret_edilenler):
    for secici in SONRAKI_SAYFA_SECICILERI:
        try:
            buton = sayfa.locator(secici).first
            if buton.count() > 0:
                href = buton.get_attribute("href", timeout=1500)
                if href and not href.startswith("#") and not href.startswith("javascript"):
                    tam = urljoin(mevcut_url, href).split("#")[0]
                    if ayni_domain_mi(tam, mevcut_url) and tam not in ziyaret_edilenler:
                        return tam
        except Exception:
            continue
    return None


def tum_sayfalardan_link_topla(sayfa, baslangic_url, baslangic_zamani):
    toplanan_linkler = []
    gorulen = set()
    ziyaret_edilen_sayfalar = set()
    aktif_url = baslangic_url
    sayfa_no = 1

    while aktif_url:
        if (time.time() - baslangic_zamani) > (MAX_DAKIKA * 60 * 0.4):
            break
        if aktif_url in ziyaret_edilen_sayfalar:
            break

        ziyaret_edilen_sayfalar.add(aktif_url)
        print(f"  Sayfa {sayfa_no} taraniyor: {aktif_url}")

        try:
            status = guvenli_git(sayfa, aktif_url)
            sayfa.wait_for_timeout(4000)

            gercek_url = sayfa.url
            baslik = (sayfa.title() or "").strip()
            print(f"  [DURUM] HTTP: {status} | Baslik: {baslik}")
            if gercek_url.rstrip("/") != aktif_url.rstrip("/"):
                print(f"  [YONLENDIRME] Yeni adres: {gercek_url}")

            ham_linkler = sayfa_linklerini_oku(sayfa)
            print(f"  [HAM LINK] Filtreden once toplam {len(ham_linkler)} link gorundu.")
        except Exception as hata:
            print(f"  Sayfa acilamadi: {hata}")
            break

        yeni_sayi = 0
        for oge in ham_linkler:
            href = oge.get("href", "")
            if not href or href.startswith("#") or href.startswith("javascript"):
                continue
            tam_link = urljoin(gercek_url, href).split("#")[0]
            if gecerli_icerik_linki_mi(tam_link, gercek_url) and tam_link not in gorulen:
                gorulen.add(tam_link)
                toplanan_linkler.append(tam_link)
                yeni_sayi += 1

        print(f"  -> {yeni_sayi} yeni icerik linki bulundu.")

        # 0 link ciktiysa nedenini hemen gormek icin kisa ozet yazdir
        if yeni_sayi == 0:
            if ham_linkler:
                ornekler = [x.get("href", "") for x in ham_linkler[:5]]
                print(f"  [ELENEN ORNEK LINKLER] {ornekler}")
            else:
                metin = (sayfa.evaluate("() => (document.body && document.body.innerText) ? document.body.innerText.slice(0, 250) : ''") or "").replace("\n", " ")
                print(f"  [SAYFA METNI] {metin}")
            break

        if TEST_LIMITI > 0 and len(toplanan_linkler) >= TEST_LIMITI:
            break

        aktif_url = sonraki_sayfa_linkini_bul(sayfa, gercek_url, ziyaret_edilen_sayfalar)
        sayfa_no += 1

    return toplanan_linkler


def domdan_video_tara(sayfa):
    bulunanlar = []
    for frame in sayfa.frames:
        try:
            srcler = frame.evaluate(
                """() => {
                    const liste = [];
                    document.querySelectorAll("video, video source").forEach(el => {
                        const s = el.currentSrc || el.getAttribute("src") || "";
                        if (s && s.startsWith("http")) liste.push(s);
                    });
                    return liste;
                }"""
            )
            for s in srcler:
                if not reklam_mi(s):
                    bulunanlar.append({"url": s, "is_hls": ".m3u8" in s.lower(), "boyut": 0})
        except Exception:
            continue
    return bulunanlar


def reklam_gec_tikla(sayfa):
    for alan in [sayfa] + [f for f in sayfa.frames if f != sayfa.main_frame]:
        for secici in REKLAM_GEC_SECICILERI:
            try:
                btn = alan.locator(secici).first
                if btn.is_visible(timeout=500):
                    btn.click(force=True, timeout=1500)
                    return True
            except Exception:
                continue
    return False


def oynaticiya_tikla(sayfa):
    for alan in [sayfa] + [f for f in sayfa.frames if f != sayfa.main_frame]:
        for secici in PLAY_SECICILERI:
            try:
                hedef = alan.locator(secici).first
                if hedef.is_visible(timeout=700):
                    hedef.click(force=True, timeout=2000)
                    return True
            except Exception:
                continue

    try:
        iframe = sayfa.locator("iframe").first
        if iframe.is_visible(timeout=800):
            kutu = iframe.bounding_box()
            if kutu:
                sayfa.mouse.click(kutu["x"] + kutu["width"] / 2, kutu["y"] + kutu["height"] / 2)
                return True
    except Exception:
        pass
    return False


def sayfayi_tara(sayfa, link, site_adi):
    yakalananlar = []
    kullanilan_urller = set()
    aday_videolar = []

    def yanit_dinle(yanit):
        try:
            adres = yanit.url
            if reklam_mi(adres) or adres in kullanilan_urller:
                return

            kucuk = adres.lower()
            ctype = (yanit.headers.get("content-type") or "").lower()
            is_hls = ".m3u8" in kucuk or "mpegurl" in ctype or "x-mpegurl" in ctype
            is_mp4 = ".mp4" in kucuk or "video/" in ctype

            if not (is_hls or is_mp4):
                return

            try:
                boyut = int(yanit.headers.get("content-length") or 0)
            except ValueError:
                boyut = 0

            if is_mp4 and 0 < boyut < (MIN_MP4_MB * 1024 * 1024):
                return

            print(f"    [MEDYA YAKALANDI] {ctype or '-'} | {adres[:95]}")
            aday_videolar.append({"url": adres, "is_hls": is_hls, "boyut": boyut})
        except Exception:
            pass

    sayfa.on("response", yanit_dinle)
    baslik = site_adi

    try:
        print(f"\n  Aciliyor: {link}")
        status = guvenli_git(sayfa, link)
        sayfa.wait_for_timeout(3000)

        baslik = (sayfa.title() or baslik).strip()
        print(f"  [BASLIK] HTTP: {status} | {baslik}")

        iframeler = [f.url for f in sayfa.frames if f != sayfa.main_frame and f.url and f.url != "about:blank"]
        if iframeler:
            print(f"  [IFRAME SAYISI: {len(iframeler)}] Ilk iframe: {iframeler[0][:90]}")
        else:
            print("  [IFRAME YOK]")

        aday_videolar.extend(domdan_video_tara(sayfa))

        if not aday_videolar:
            oynaticiya_tikla(sayfa)
            sayfa.wait_for_timeout(3000)
            reklam_gec_tikla(sayfa)
            aday_videolar.extend(domdan_video_tara(sayfa))

            if not aday_videolar:
                oynaticiya_tikla(sayfa)
                sayfa.wait_for_timeout(4000)
                reklam_gec_tikla(sayfa)
                aday_videolar.extend(domdan_video_tara(sayfa))

        secilen = en_iyi_videoyu_sec(aday_videolar)
        if secilen:
            kullanilan_urller.add(secilen)
            yakalananlar.append((baslik, secilen))
        else:
            print("  [BOS] Bu sayfadan hic medya akisi yakalanamadi.")

    except Exception as hata:
        print(f"  Hata ({link}): {hata}")
    finally:
        sayfa.remove_listener("response", yanit_dinle)

    return yakalananlar


def videolari_guncelle():
    baslangic_zamani = time.time()
    bulunan_videolar = []

    with sync_playwright() as p:
        tarayici = p.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled"]
        )
        baglam = tarayici.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            locale="tr-TR",
            viewport={"width": 1280, "height": 720}
        )
        baglam.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
        sayfa = baglam.new_page()
        baglam.on("page", lambda yeni: yeni.close() if yeni != sayfa else None)

        for site in SITELER:
            print(f"\n=== Site Taraniyor: {site['ad']} ===")
            kuyruk = tum_sayfalardan_link_topla(sayfa, site["url"], baslangic_zamani)
            if TEST_LIMITI > 0:
                kuyruk = kuyruk[:TEST_LIMITI]

            print(f"Taranacak sayfa sayisi: {len(kuyruk)}")
            bolum_sayaci = 1

            for mevcut_link in kuyruk:
                if (time.time() - baslangic_zamani) > (MAX_DAKIKA * 60):
                    print(f"Sure sinirina ({MAX_DAKIKA} dk) ulasildi. Cikiliyor.")
                    break

                parcalar = sayfayi_tara(sayfa, mevcut_link, site["ad"])
                for video_baslik, video_url in parcalar:
                    bulunan_videolar.append({
                        "tmdbId": str(site["tmdbId"]) if site.get("type", "tv") == "tv" else f"{site['tmdbId']}{bolum_sayaci}",
                        "type": site.get("type", "tv"),
                        "season": site.get("season", 1),
                        "episode": bolum_sayaci,
                        "name": site["ad"],
                        "title": video_baslik,
                        "quality": "Auto",
                        "url": video_url,
                        "referer": mevcut_link
                    })
                    print(f"  [OK #{bolum_sayaci}] {video_baslik}")
                    bolum_sayaci += 1

        tarayici.close()

    json_kaydet(bulunan_videolar)
    print(f"\nTamamlandi: Toplam {len(bulunan_videolar)} video videos.json dosyasina kaydedildi.")


if __name__ == "__main__":
    videolari_guncelle()
