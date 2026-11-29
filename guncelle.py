import json
import re
import time
from urllib.parse import urljoin, urlparse
from playwright.sync_api import sync_playwright

# --- SADECE SITELERINI BURAYA EKLE ---
SITELER = [
    {
        "ad": "1. Sitem",
        "url": "https://dizipal1599.com/yabanci-dizi-izle",
        "tmdbId": "101",
        "type": "tv",
        "season": 1
    },
    {
        "ad": "2. Sitem",
        "url": "https://dizipal1599.com/film-izle",
        "tmdbId": "102",
        "type": "tv",
        "season": 1
    }
]

MAX_DAKIKA = 3
MIN_MP4_MB = 2  # Bu boyuttan kucuk .mp4 dosyalari reklam/onizleme sayilip elenir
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
    "[class*='skip_ad' i]",
    "[class*='vast-skip' i]",
    "[id*='skip' i]"
]

SONRAKI_SAYFA_SECICILERI = [
    "a[rel='next']",
    "a.next",
    "a.nextpostslink",
    "li.next a",
    "a:has-text('Sonraki')",
    "a:has-text('İleri')",
    "a:has-text('Next')",
    "a:has-text('»')",
    "a:has-text('›')"
]

DAHA_FAZLA_SECICILERI = [
    "button:has-text('Daha fazla')",
    "button:has-text('Daha Fazla')",
    "button:has-text('Devamını')",
    "button:has-text('Load More')",
    "a:has-text('Daha fazla')",
    "a:has-text('Load More')"
]

BOLUM_DESENI = re.compile(
    r"(b[oö]l[uü]m|sezon|part|par[cç]a|k[ıi]s[ıi]m|episode|\bep[\s\-_]?\d+|s\d+e\d+)",
    re.IGNORECASE
)

REKLAM_DESENI = re.compile(
    r"(doubleclick|googlesyndication|googleadservices|imasdk|2mdn\.net|"
    r"adnxs|pubmatic|rubiconproject|criteo|taboola|outbrain|mgid|"
    r"exoclick|popads|popcash|propellerads|adsterra|juicyads|trafficjunky|"
    r"adserver|preroll|midroll|postroll|vpaid|/vast|/ads/|/ad/|/reklam|"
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


def gecerli_icerik_linki_mi(tam_link, ana_url):
    if not tam_link or not tam_link.startswith("http"):
        return False
    if not ayni_domain_mi(tam_link, ana_url):
        return False
    kucuk = tam_link.lower()
    if any(k in kucuk for k in DISLA_KELIMELER):
        return False
    yol = urlparse(tam_link).path.strip("/")
    if not yol or tam_link.rstrip("/") == ana_url.rstrip("/"):
        return False
    return True


def json_kaydet(bulunan_videolar):
    with open("videos.json", "w", encoding="utf-8") as dosya:
        json.dump({"videos": bulunan_videolar}, dosya, ensure_ascii=False, indent=2)


def en_iyi_videoyu_sec(adaylar):
    """Adaylar arasindan reklam olma ihtimali en dusuk asil videoyu secer."""
    if not adaylar:
        return None

    # 1) Oncelik HLS (.m3u8) akislarinda (varsa master/playlist, yoksa en son yuklenen)
    hls_listesi = [a for a in adaylar if a["is_hls"]]
    if hls_listesi:
        masterlar = [a for a in hls_listesi if "master" in a["url"].lower() or "index" in a["url"].lower()]
        return (masterlar[-1] if masterlar else hls_listesi[-1])["url"]

    # 2) MP4 varsa dosya boyutu en buyuk olani (asil uzun video) sec
    buyuk_mp4ler = sorted(adaylar, key=lambda x: x["boyut"], reverse=True)
    if buyuk_mp4ler[0]["boyut"] > 0:
        return buyuk_mp4ler[0]["url"]

    # 3) Boyut bilgisi yoksa en son yuklenen akisi sec (reklamdan sonra gelen)
    return adaylar[-1]["url"]


def sayfa_linklerini_oku(sayfa):
    return sayfa.evaluate(
        """() => {
            const icerikLinkleri = Array.from(document.querySelectorAll("a[href]"))
                .filter(a => !a.closest("header, footer, nav"));
            const hedef = icerikLinkleri.length > 0
                ? icerikLinkleri
                : Array.from(document.querySelectorAll("a[href]"));
            return hedef.map(a => ({
                href: a.getAttribute("href") || "",
                text: (a.innerText || a.getAttribute("title") || "").trim()
            }));
        }"""
    )


def daha_fazla_yukle_tara(sayfa):
    for _ in range(12):
        sayfa.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        sayfa.wait_for_timeout(1200)
        tiklandi = False
        for secici in DAHA_FAZLA_SECICILERI:
            try:
                btn = sayfa.locator(secici).first
                if btn.is_visible(timeout=700):
                    btn.click(force=True, timeout=2000)
                    sayfa.wait_for_timeout(2000)
                    tiklandi = True
                    break
            except Exception:
                continue
        if not tiklandi:
            break


def sonraki_sayfa_linkini_bul(sayfa, mevcut_url, sayfa_no, ziyaret_edilenler):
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

    sonraki_no = str(sayfa_no + 1)
    try:
        sayisal_href = sayfa.evaluate(
            """(hedef) => {
                const links = Array.from(document.querySelectorAll("a[href]"));
                for (const a of links) {
                    if ((a.innerText || "").trim() === hedef) {
                        return a.getAttribute("href");
                    }
                }
                return null;
            }""",
            sonraki_no
        )
        if sayisal_href and not sayisal_href.startswith("#") and not sayisal_href.startswith("javascript"):
            tam = urljoin(mevcut_url, sayisal_href).split("#")[0]
            if ayni_domain_mi(tam, mevcut_url) and tam not in ziyaret_edilenler:
                return tam
    except Exception:
        pass

    return None


def tum_sayfalardan_link_topla(sayfa, baslangic_url, baslangic_zamani):
    toplanan_linkler = []
    gorulen_icerikler = set()
    ziyaret_edilen_sayfalar = set()
    aktif_url = baslangic_url
    sayfa_no = 1

    while aktif_url:
        if (time.time() - baslangic_zamani) > (MAX_DAKIKA * 60 * 0.4):
            print("  Link toplama sure sinirina ulasti, video taramasina geciliyor.")
            break
        if aktif_url in ziyaret_edilen_sayfalar:
            break

        ziyaret_edilen_sayfalar.add(aktif_url)
        print(f"  Sayfa {sayfa_no} taranıyor: {aktif_url}")

        try:
            sayfa.goto(aktif_url, wait_until="domcontentloaded", timeout=30000)
            sayfa.wait_for_timeout(2000)
            daha_fazla_yukle_tara(sayfa)
        except Exception as hata:
            print(f"  Sayfa açılamadı ({aktif_url}): {hata}")
            break

        ham_linkler = sayfa_linklerini_oku(sayfa)
        yeni_sayi = 0

        for oge in ham_linkler:
            href = oge.get("href", "")
            if not href or href.startswith("#") or href.startswith("javascript"):
                continue
            tam_link = urljoin(aktif_url, href).split("#")[0]
            if gecerli_icerik_linki_mi(tam_link, baslangic_url) and tam_link not in gorulen_icerikler:
                gorulen_icerikler.add(tam_link)
                toplanan_linkler.append(tam_link)
                yeni_sayi += 1

        print(f"  -> {yeni_sayi} yeni icerik linki bulundu.")
        if yeni_sayi == 0:
            break

        aktif_url = sonraki_sayfa_linkini_bul(sayfa, aktif_url, sayfa_no, ziyaret_edilen_sayfalar)
        sayfa_no += 1

    return toplanan_linkler


def alt_bolum_linklerini_bul(sayfa, mevcut_url):
    alt_linkler = []
    gorulen = {mevcut_url.split("#")[0]}

    try:
        ham_linkler = sayfa_linklerini_oku(sayfa)
        for oge in ham_linkler:
            href = oge.get("href", "")
            metin = oge.get("text", "")
            if not href or href.startswith("#") or href.startswith("javascript"):
                continue
            tam_link = urljoin(mevcut_url, href).split("#")[0]
            if not gecerli_icerik_linki_mi(tam_link, mevcut_url) or tam_link in gorulen:
                continue
            if BOLUM_DESENI.search(metin) or BOLUM_DESENI.search(tam_link):
                gorulen.add(tam_link)
                alt_linkler.append(tam_link)
    except Exception:
        pass

    return alt_linkler


def reklam_gec_tikla(sayfa):
    hedefler = [sayfa] + [f for f in sayfa.frames if f != sayfa.main_frame]
    for alan in hedefler:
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
    for secici in PLAY_SECICILERI:
        try:
            hedef = sayfa.locator(secici).first
            if hedef.is_visible(timeout=800):
                hedef.click(force=True, timeout=2000)
                return True
        except Exception:
            continue

    for frame in sayfa.frames:
        if frame == sayfa.main_frame:
            continue
        for secici in PLAY_SECICILERI:
            try:
                hedef = frame.locator(secici).first
                if hedef.is_visible(timeout=600):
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
    alt_bolumler = []

    def yanit_dinle(yanit):
        try:
            adres = yanit.url
            if reklam_mi(adres) or adres in kullanilan_urller:
                return

            kucuk = adres.lower()
            ctype = (yanit.headers.get("content-type") or "").lower()
            is_hls = ".m3u8" in kucuk or "mpegurl" in ctype
            is_mp4 = ".mp4" in kucuk or "video/mp4" in ctype

            if not (is_hls or is_mp4):
                return

            try:
                boyut = int(yanit.headers.get("content-length") or 0)
            except ValueError:
                boyut = 0

            # Kucuk reklam/intro MP4 dosyalarini ele
            if is_mp4 and 0 < boyut < (MIN_MP4_MB * 1024 * 1024):
                return

            aday_videolar.append({
                "url": adres,
                "is_hls": is_hls,
                "boyut": boyut
            })
        except Exception:
            pass

    sayfa.on("response", yanit_dinle)
    baslik = site_adi

    try:
        sayfa.goto(link, wait_until="domcontentloaded", timeout=30000)
        sayfa.wait_for_timeout(2500)
        baslik = (sayfa.title() or baslik).strip()
        alt_bolumler = alt_bolum_linklerini_bul(sayfa, link)

        # 1) Ana videoyu baslat (ilk tiklama reklam katmanini kapatirsa ikinci tiklama videoyu acar)
        if not aday_videolar:
            oynaticiya_tikla(sayfa)
            sayfa.wait_for_timeout(2500)
            reklam_gec_tikla(sayfa)
            if not aday_videolar:
                oynaticiya_tikla(sayfa)
                sayfa.wait_for_timeout(4000)
                reklam_gec_tikla(sayfa)
                sayfa.wait_for_timeout(2000)

        secilen = en_iyi_videoyu_sec(aday_videolar)
        if secilen:
            kullanilan_urller.add(secilen)
            yakalananlar.append((baslik, secilen))

        # 2) Ayni sayfa icindeki "1. Bolum, Part 2" butonlarini tara
        adaylar = sayfa.locator(
            "button, [role='tab'], a[href='#'], a[href^='javascript'], [class*='part' i], [class*='bolum' i]"
        )
        toplam = min(adaylar.count(), 40)

        for i in range(toplam):
            eleman = adaylar.nth(i)
            try:
                if not eleman.is_visible(timeout=400):
                    continue
                metin = (eleman.inner_text(timeout=400) or "").strip()
                if not metin or len(metin) > 25 or not BOLUM_DESENI.search(metin):
                    continue

                aday_videolar.clear()
                eleman.click(force=True, timeout=2000)
                sayfa.wait_for_timeout(2500)
                reklam_gec_tikla(sayfa)

                if not aday_videolar:
                    oynaticiya_tikla(sayfa)
                    sayfa.wait_for_timeout(3500)
                    reklam_gec_tikla(sayfa)

                secilen_parca = en_iyi_videoyu_sec(aday_videolar)
                if secilen_parca and secilen_parca not in kullanilan_urller:
                    kullanilan_urller.add(secilen_parca)
                    yakalananlar.append((f"{baslik} - {metin}", secilen_parca))
            except Exception:
                continue

    except Exception as hata:
        print(f"  Hata ({link}): {hata}")
    finally:
        sayfa.remove_listener("response", yanit_dinle)

    return yakalananlar, alt_bolumler


def videolari_guncelle():
    baslangic_zamani = time.time()
    bulunan_videolar = []
    sure_doldu = False

    with sync_playwright() as p:
        tarayici = p.chromium.launch(headless=True)
        baglam = tarayici.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        )
        sayfa = baglam.new_page()

        # Acilan reklam pop-up sekmelerini aninda kapat
        def popup_kapat(yeni_sayfa):
            if yeni_sayfa != sayfa:
                try:
                    yeni_sayfa.close()
                except Exception:
                    pass

        baglam.on("page", popup_kapat)

        # Bilinen reklam aglarinin isteklerini daha yuklenmeden kes
        def reklam_engelle(route):
            if reklam_mi(route.request.url):
                route.abort()
            else:
                route.continue_()

        sayfa.route("**/*", reklam_engelle)

        for site in SITELER:
            if sure_doldu:
                break

            print(f"\n=== Site Taraniyor: {site['ad']} ({site['url']}) ===")
            kuyruk = tum_sayfalardan_link_topla(sayfa, site["url"], baslangic_zamani)
            taranan_linkler = set()
            bolum_sayaci = 1

            print(f"Toplam {len(kuyruk)} ana sayfa siraya alindi.")

            while kuyruk:
                if (time.time() - baslangic_zamani) > (MAX_DAKIKA * 60):
                    print("Sure sinirina (45 dk) ulasildi. Bulunanlar kaydedilip cikiliyor.")
                    sure_doldu = True
                    break

                mevcut_link = kuyruk.pop(0)
                if mevcut_link in taranan_linkler:
                    continue
                taranan_linkler.add(mevcut_link)

                parcalar, yeni_bolumler = sayfayi_tara(sayfa, mevcut_link, site["ad"])

                eklenen = [b for b in yeni_bolumler if b not in taranan_linkler and b not in kuyruk]
                if eklenen:
                    print(f"  + {len(eklenen)} alt bolum linki kesfedildi ve siraya eklendi.")
                    kuyruk = eklenen + kuyruk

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

                    if len(bulunan_videolar) % 10 == 0:
                        json_kaydet(bulunan_videolar)

        tarayici.close()

    json_kaydet(bulunan_videolar)
    print(f"\nTamamlandi: Toplam {len(bulunan_videolar)} video/bolum videos.json dosyasina kaydedildi.")


if __name__ == "__main__":
    videolari_guncelle()
