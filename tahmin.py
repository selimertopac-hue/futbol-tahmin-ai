import streamlit as st
import pandas as pd
import numpy as np
import os
import glob
import json
import re
import difflib
import requests
import io
from datetime import datetime

st.set_page_config(page_title="UltraSkor Pro: Nesine Oran İstihbarat Terminali", page_icon="💰", layout="wide")

ARSIV_DIR = "bulten_arsivleri"
os.makedirs(ARSIV_DIR, exist_ok=True)

# Nesine API Sabitleri
NESINE_URL = "https://cdnbulten.nesine.com/api/bulten/getprebultenfull"
NESINE_HEADERS = {
    "accept": "application/json, text/javascript, */*; q=0.01",
    "accept-language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
    "authorization": "Basic RDQ3MDc4RDMtNjcwQi00OUJBLTgxNUYtM0IyMjI2MTM1MTZCOkI4MzJCQjZGLTQwMjgtNDIwNS05NjFELTg1N0QxRTZEOTk0OA==",
    "content-type": "application/json; charset=utf-8",
    "origin": "https://www.nesine.com",
    "priority": "u=1, i",
    "referer": "https://www.nesine.com/",
    "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/155.0.0.0 Safari/537.36"
}

VARSAYILAN_API_FOOTBALL_KEY = "ca7daa2cfcc7e961d66ba734bd2080d6"

# ==========================================
# 1. NESİNE BÜLTEN ÇÖZÜCÜ MOTORU (TÜM ORANLAR)
# ==========================================
def nesine_tum_oranlari_coz(ham_metin):
    mac_listesi = []
    if not ham_metin:
        return mac_listesi
    try:
        veri = json.loads(ham_metin)
    except Exception:
        return mac_listesi

    events = veri.get("EA") or (veri.get("sg", {}).get("EA", [])) if isinstance(veri, dict) else veri

    for ev_obj in events:
        if not isinstance(ev_obj, dict):
            continue
        if ev_obj.get("TYPE", -1) != 1:
            continue

        ev = ev_obj.get("HN")
        dep = ev_obj.get("AN")
        etkinlik_adi = ev_obj.get("ENN", "")
        tarih = ev_obj.get("D", "-")
        saat = ev_obj.get("T", "-")

        if not (ev and dep) and " - " in etkinlik_adi:
            p = etkinlik_adi.split(" - ", 1)
            ev, dep = p[0].strip(), p[1].strip()

        if ev and dep:
            ms1, msx, ms2, ust, alt, kg_var, kg_yok = 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0
            for m in ev_obj.get("MA", []):
                if not isinstance(m, dict):
                    continue
                mtid = m.get("MTID") or m.get("MT")
                sov = float(str(m.get("SOV", 0.0)).replace(",", "."))
                m_ad = str(m.get("MN") or m.get("N") or "").lower()
                secimler = m.get("OCA", [])

                if mtid == 1 or (len(secimler) == 3 and sov == 0.0 and ms1 == 0.0 and "karşılıklı" not in m_ad):
                    for s in secimler:
                        if not isinstance(s, dict):
                            continue
                        no = s.get("NO") or s.get("N")
                        oran = float(str(s.get("O", 0)).replace(",", "."))
                        if no == 1:
                            ms1 = oran
                        elif no == 2:
                            msx = oran
                        elif no == 3:
                            ms2 = oran

                if sov == 2.50 and len(secimler) >= 2:
                    for s in secimler:
                        if not isinstance(s, dict):
                            continue
                        no = s.get("NO") or s.get("N")
                        oran = float(str(s.get("O", 0)).replace(",", "."))
                        if no == 1:
                            alt = oran
                        elif no == 2:
                            ust = oran

                if mtid == 38 or "karşılıklı" in m_ad or m_ad == "kg":
                    if len(secimler) == 2:
                        for s in secimler:
                            if not isinstance(s, dict):
                                continue
                            no = s.get("NO") or s.get("N")
                            secim_ad = str(s.get("ON") or s.get("N") or "").lower()
                            oran = float(str(s.get("O", 0)).replace(",", "."))
                            if no == 1 or "var" in secim_ad:
                                kg_var = oran
                            elif no == 2 or "yok" in secim_ad:
                                kg_yok = oran

            if ms1 > 1.0:
                mac_listesi.append({
                    "tarih": f"{tarih} {saat}",
                    "mac": f"{ev} - {dep}",
                    "ms1": ms1,
                    "msx": msx,
                    "ms2": ms2,
                    "ust": ust,
                    "alt": alt,
                    "kg_var": kg_var,
                    "kg_yok": kg_yok,
                })
    return mac_listesi


def kuponu_metne_cevir(mac_listesi):
    metin = "=== NESİNE KOMBİNASYON ORAN ANALİZ RAPORU ===\n"
    metin += f"Tarih: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n"
    metin += "-" * 40 + "\n\n"
    for i, m in enumerate(mac_listesi, 1):
        metin += f"{i}. Maç: {m['Maç']}\n"
        metin += f"   MS1: {m['MS1']} | MSX: {m['MSX']} | MS2: {m['MS2']}\n"
        metin += f"   Alt: {m['2.5 Alt']} | Üst: {m['2.5 Üst']} | KG Var: {m['KG Var']} | KG Yok: {m['KG Yok']}\n"
        metin += f"   Sinyal: {m['Piyasa Sinyali']}\n"
        metin += "-" * 40 + "\n"
    return metin


def karma_kuponlar_uret(mac_havuzu, kupon_adedi=10, kupon_basi_mac=5, sira_kriteri="2.5 Üst"):
    if not mac_havuzu:
        return []

    df_pool = pd.DataFrame(mac_havuzu).copy()
    for col in ["MS1", "MSX", "MS2", "2.5 Üst", "2.5 Alt", "KG Var", "KG Yok"]:
        if col in df_pool.columns:
            df_pool[col] = pd.to_numeric(df_pool[col], errors="coerce")

    if sira_kriteri in df_pool.columns:
        df_pool = df_pool.sort_values(by=[sira_kriteri, "Maç"], ascending=[True, True], na_position="last").reset_index(drop=True)
    else:
        df_pool = df_pool.reset_index(drop=True)

    n = len(df_pool)
    hedef_adet = min(kupon_basi_mac, n)
    if hedef_adet == 0:
        return []

    asal_adimlar = [1, 3, 7, 11, 13, 17, 19, 23, 29, 31]
    kuponlar = []

    for c_idx in range(kupon_adedi):
        step = asal_adimlar[c_idx % len(asal_adimlar)] % n
        if step == 0:
            step = 1
        start = (c_idx * max(1, hedef_adet // 2 + 1)) % n

        secilen_indeksler = []
        gorulen = set()

        for i in range(n * 2):
            idx = (start + i * step) % n
            if idx not in gorulen:
                gorulen.add(idx)
                secilen_indeksler.append(idx)
            if len(secilen_indeksler) == hedef_adet:
                break

        c_df = df_pool.iloc[secilen_indeksler].reset_index(drop=True)
        kuponlar.append(c_df)

    return kuponlar


def kupon_paketini_metne_cevir(kupon_listesi, paket_adi):
    metin = f"=== ULTRASKOR PRO - {paket_adi.upper()} ===\n"
    metin += f"Oluşturulma Tarihi: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n"
    metin += "=" * 50 + "\n\n"

    for idx, c_df in enumerate(kupon_listesi, 1):
        ort_ust = c_df["2.5 Üst"].mean() if "2.5 Üst" in c_df.columns and not c_df["2.5 Üst"].isna().all() else 0.0
        metin += f"--- KUPON {idx} ({len(c_df)} Maç | Ort. 2.5 Üst: {ort_ust:.2f}) ---\n"
        for m_idx, r in c_df.iterrows():
            metin += (
                f"{m_idx + 1:2d}. [{r.get('Tarih', '-')}] {r.get('Maç', '-')} | "
                f"MS1: {r.get('MS1', '-')} | MS0: {r.get('MSX', '-')} | MS2: {r.get('MS2', '-')} | "
                f"2.5 Üst: {r.get('2.5 Üst', '-')} | 2.5 Alt: {r.get('2.5 Alt', '-')} | "
                f"KG Var: {r.get('KG Var', '-')} | KG Yok: {r.get('KG Yok', '-')}\n"
            )
        metin += "\n"
    return metin


# ==========================================
# 2. İSİM NORMALİZASYON & API SONUÇ MOTORU
# ==========================================
def takim_adi_temizle(ad):
    tr_map = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")
    s = str(ad).translate(tr_map).lower().strip()
    s = re.sub(r"\b(fc|cf|sc|ac|fk|nk|ud|cd|sd|bk|sk|as|us|ss|ca|cs|al|el|u23|u21|u19|ii|b)\b", " ", s)
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def mac_adi_normalize(ad):
    parcalar = str(ad).split(" - ", 1)
    if len(parcalar) == 2:
        return f"{takim_adi_temizle(parcalar[0])} - {takim_adi_temizle(parcalar[1])}"
    return takim_adi_temizle(ad)


def skor_satirlarini_coz(ham_skor_metni):
    sonuclar = {}
    if not ham_skor_metni:
        return sonuclar
    for satir in ham_skor_metni.splitlines():
        satir = satir.strip()
        if not satir:
            continue
        m = re.search(r"(.+?)\s+(\d+)\s*[-:]\s*(\d+)\s*$", satir)
        if m:
            ev_gol = int(m.group(2))
            dep_gol = int(m.group(3))
            mac_raw = m.group(1).strip().rstrip(":-")
            anahtar = mac_adi_normalize(mac_raw)
            sonuclar[anahtar] = {
                "api_mac": mac_raw,
                "ev_gol": ev_gol,
                "dep_gol": dep_gol,
                "skor": f"{ev_gol}-{dep_gol}",
                "toplam_gol": ev_gol + dep_gol,
                "2.5_sonuc": "ÜST" if (ev_gol + dep_gol) > 2 else "ALT",
                "kg_sonuc": "VAR" if (ev_gol > 0 and dep_gol > 0) else "YOK",
                "ms_sonuc": "1" if ev_gol > dep_gol else ("2" if dep_gol > ev_gol else "X"),
            }
    return sonuclar


def api_mac_sonuclarini_cek(api_key, tarih_listesi):
    """
    API-Football (v3) üzerinden verilen tarih listesindeki ('YYYY-MM-DD') bitmiş maçları çeker.
    """
    sonuclar = {}
    hatalar = []
    if not api_key:
        return sonuclar, ["API anahtarı boş."]

    headers = {"x-apisports-key": api_key.strip()}

    for tarih_str in tarih_listesi:
        url = f"https://v3.football.api-sports.io/fixtures?date={tarih_str}"
        try:
            resp = requests.get(url, headers=headers, timeout=15)
            resp.raise_for_status()
            data = resp.json()

            if data.get("errors"):
                hatalar.append(f"{tarih_str}: {data.get('errors')}")
                continue

            for item in data.get("response", []):
                fixture_st = ((item.get("fixture") or {}).get("status") or {}).get("short", "")
                goals = item.get("goals") or {}
                ev_gol = goals.get("home")
                dep_gol = goals.get("away")
                if fixture_st in ("FT", "AET", "PEN") and ev_gol is not None and dep_gol is not None:
                    ev = ((item.get("teams") or {}).get("home") or {}).get("name", "")
                    dep = ((item.get("teams") or {}).get("away") or {}).get("name", "")
                    ev_g, dep_g = int(ev_gol), int(dep_gol)
                    key = mac_adi_normalize(f"{ev} - {dep}")
                    sonuclar[key] = {
                        "api_mac": f"{ev} - {dep}",
                        "ev_gol": ev_g,
                        "dep_gol": dep_g,
                        "skor": f"{ev_g}-{dep_g}",
                        "toplam_gol": ev_g + dep_g,
                        "2.5_sonuc": "ÜST" if (ev_g + dep_g) > 2 else "ALT",
                        "kg_sonuc": "VAR" if (ev_g > 0 and dep_g > 0) else "YOK",
                        "ms_sonuc": "1" if ev_g > dep_g else ("2" if dep_g > ev_g else "X"),
                    }
        except Exception as e:
            hatalar.append(f"{tarih_str}: {e}")

    return sonuclar, hatalar


def nesine_sonuc_eslestir(nesine_mac_adi, sonuc_sozlugu, esik=0.72):
    """
    Nesine bültenindeki maç adını API sonuç sözlüğünde önce birebir normalize anahtarla,
    bulamazsa ev + deplasman ayrı ayrı bulanık benzerlik skoruyla eşleştirir.
    """
    norm_hedef = mac_adi_normalize(nesine_mac_adi)
    if norm_hedef in sonuc_sozlugu:
        return sonuc_sozlugu[norm_hedef], "Tam Eşleşme"

    parcalar = norm_hedef.split(" - ", 1)
    if len(parcalar) != 2:
        return None, "Eşleşmedi"

    hedef_ev, hedef_dep = parcalar[0], parcalar[1]
    en_iyi_kayit = None
    en_iyi_skor = 0.0

    for api_key_str, veri in sonuc_sozlugu.items():
        api_parca = api_key_str.split(" - ", 1)
        if len(api_parca) != 2:
            continue
        api_ev, api_dep = api_parca[0], api_parca[1]
        ev_benzerlik = difflib.SequenceMatcher(None, hedef_ev, api_ev).ratio()
        dep_benzerlik = difflib.SequenceMatcher(None, hedef_dep, api_dep).ratio()
        ortalama_skor = (ev_benzerlik + dep_benzerlik) / 2.0

        if ev_benzerlik >= 0.65 and dep_benzerlik >= 0.65 and ortalama_skor > en_iyi_skor:
            en_iyi_skor = ortalama_skor
            en_iyi_kayit = veri

    if en_iyi_kayit and en_iyi_skor >= esik:
        return en_iyi_kayit, f"Benzerlik (%{int(en_iyi_skor * 100)})"

    return None, "Bulunamadı / Oynanmadı"


def kupon_tarihlerini_cikar(df_kuponlar):
    tarihler = set()
    if "Tarih" not in df_kuponlar.columns:
        return []
    for t in df_kuponlar["Tarih"].dropna():
        s = str(t).strip()
        m = re.search(r"(\d{2})\.(\d{2})\.(\d{4})", s)
        if m:
            tarihler.add(f"{m.group(3)}-{m.group(2)}-{m.group(1)}")
        else:
            m2 = re.search(r"(\d{4}-\d{2}-\d{2})", s)
            if m2:
                tarihler.add(m2.group(1))
    return sorted(tarihler)


# ==========================================
# 3. ARAYÜZ VE MODÜLLER
# ==========================================
st.title("🌐 UltraSkor Pro: Nesine Oran Analiz & Arşiv Terminali")

st.sidebar.title("🎛️ Operasyon Vizörü")
mod_secimi = st.sidebar.radio(
    "Operasyon Modu Seçin:",
    [
        "📦 Bülten Arşivi & Oto-İndirici",
        "📊 Kombinasyon Panoraması & Filtreleme",
        "🎲 10'lu Karma Kupon Fabrikası",
        "🏆 Kupon Sonuç & Teyit Merkezi",
    ]
)

# --- MOD 1: BÜLTEN ARŞİVİ & OTO İNDİRİCİ ---
if mod_secimi == "📦 Bülten Arşivi & Oto-İndirici":
    st.subheader("📦 Salı & Perşembe Otomatik Bülten Arşivi")
    st.markdown(f"GitHub Actions tarafından otomatik olarak indirilen veya manuel çektiğiniz bültenler `/{ARSIV_DIR}` klasöründe saklanır.")

    if st.button("📥 Nesine Bültenini Şimdi İndir ve Arşivle", use_container_width=True):
        with st.spinner("Bülten indiriliyor ve arşive kaydediliyor..."):
            try:
                resp = requests.get(NESINE_URL, headers=NESINE_HEADERS, timeout=12)
                if resp.status_code == 200 and len(resp.text) > 1000:
                    tarih_etiketi = datetime.now().strftime("%Y-%m-%d_%H-%M")
                    dosya_adi = os.path.join(ARSIV_DIR, f"nesine_bulten_{tarih_etiketi}.json")
                    with open(dosya_adi, "w", encoding="utf-8") as f:
                        f.write(resp.text)
                    st.success(f"✅ Bülten başarıyla indirildi ve arşive kaydedildi!\nDosya: `{dosya_adi}`")
                    st.session_state["nesine_json_hafiza"] = resp.text
                else:
                    st.error("❌ Bülten verisi boş döndü.")
            except Exception as e:
                st.error(f"Bağlantı hatası: {e}")

    mevcut_arsivler = glob.glob(os.path.join(ARSIV_DIR, "*.json"))
    if mevcut_arsivler:
        st.markdown("### 📂 Arşivdeki Bültenler")
        secilen_arsiv = st.selectbox("Arşivden Tekil Bülten Yükle:", sorted(mevcut_arsivler, reverse=True))
        if secilen_arsiv and st.button("📂 Seçilen Arşiv Bültenini Yükle"):
            with open(secilen_arsiv, "r", encoding="utf-8") as f:
                st.session_state["nesine_json_hafiza"] = f.read()
            st.success(f"✅ `{secilen_arsiv}` arşivi belleğe yüklendi!")

# --- MOD 2: KOMBİNASYON PANORAMASI & FİLTRELEME ---
elif mod_secimi == "📊 Kombinasyon Panoraması & Filtreleme":
    st.title("📊 Nesine Çoklu Bülten & Detaylı Kombinasyon Filtreleme Merkezi")
    st.markdown(
        "Arşivden dilediğiniz bültenleri seçip ortak havuz oluşturun. Aşağıdan **istediğiniz oran seçeneklerini tek tek seçip (VE mantığıyla)** çapraz arama yapın!"
    )

    mevcut_arsivler = glob.glob(os.path.join(ARSIV_DIR, "*.json"))

    st.markdown("#### 📂 Veri Kaynağı ve Karma Analiz Modu")
    veri_kaynagi = st.radio(
        "Analiz edilecek bülten kaynağını seçin:",
        ["Aktif Bellekteki / Yüklenen Tek Bülten", "Arşivden Çoklu Bülten Seç (Karma Analiz)", "Tüm Arşivdeki Bültenleri Birleştir (Global Karma Analiz)"],
        horizontal=False
    )

    secilen_maclar_ham = []

    if veri_kaynagi == "Aktif Bellekteki / Yüklenen Tek Bülten":
        with st.expander("📋 Ham JSON / Bülten Verisi Giriş Kutusu", expanded=False):
            manuel_giris = st.text_area("JSON Yanıtı:", value=st.session_state.get("nesine_json_hafiza", ""), height=100)
            if manuel_giris.strip():
                st.session_state["nesine_json_hafiza"] = manuel_giris.strip()
        secilen_maclar_ham = nesine_tum_oranlari_coz(st.session_state.get("nesine_json_hafiza", ""))

    elif veri_kaynagi == "Arşivden Çoklu Bülten Seç (Karma Analiz)":
        if not mevcut_arsivler:
            st.warning("⚠️ Arşiv klasöründe hiç JSON bülteni bulunamadı.")
        else:
            secilen_dosyalar = st.multiselect(
                "Analize dahil etmek istediğiniz bültenleri seçin:",
                sorted(mevcut_arsivler, reverse=True)
            )
            for dosya in secilen_dosyalar:
                with open(dosya, "r", encoding="utf-8") as f:
                    secilen_maclar_ham.extend(nesine_tum_oranlari_coz(f.read()))

    elif veri_kaynagi == "Tüm Arşivdeki Bültenleri Birleştir (Global Karma Analiz)":
        if not mevcut_arsivler:
            st.warning("⚠️ Arşivde bülten bulunamadı.")
        else:
            for dosya in mevcut_arsivler:
                with open(dosya, "r", encoding="utf-8") as f:
                    secilen_maclar_ham.extend(nesine_tum_oranlari_coz(f.read()))

    gorulen_maclar = set()
    benzersiz_maclar = []
    for m in secilen_maclar_ham:
        kimlik = (m["mac"], m["ms1"], m["ms2"])
        if kimlik not in gorulen_maclar:
            gorulen_maclar.add(kimlik)
            benzersiz_maclar.append(m)

    st.divider()
    st.markdown(f"📊 **Toplam Havuzdaki Benzersiz Maç Sayısı:** {len(benzersiz_maclar)}")

    st.markdown("### 🎛️ Bağımsız Seçenekli Kombinasyon Filtre Paneli")
    st.markdown("İstediğiniz oran türünü ayrı ayrı işaretleyin. İşaretlenen tüm filtreler **birlikte (VE / AND)** aranacaktır.")

    with st.expander("🏠 Maç Sonucu (1X2) Filtreleri", expanded=True):
        f_ms1 = st.checkbox("MS 1 Filtrele", key="chk_ms1")
        ms1_min, ms1_max = st.slider("MS 1 Aralığı:", 1.01, 10.0, (1.30, 3.00), disabled=not f_ms1, key="sld_ms1")

        f_msx = st.checkbox("MS X Filtrele", key="chk_msx")
        msx_min, msx_max = st.slider("MS X Aralığı:", 2.00, 6.0, (2.80, 3.60), disabled=not f_msx, key="sld_msx")

        f_ms2 = st.checkbox("MS 2 Filtrele", key="chk_ms2")
        ms2_min, ms2_max = st.slider("MS 2 Aralığı:", 1.01, 10.0, (1.50, 4.50), disabled=not f_ms2, key="sld_ms2")

    with st.expander("⚽ Gol Alt / Üst Filtreleri", expanded=True):
        f_ust = st.checkbox("2.5 Üst Filtrele", key="chk_ust")
        ust_min, ust_max = st.slider("2.5 Üst Aralığı:", 1.10, 5.0, (1.40, 2.30), disabled=not f_ust, key="sld_ust")

        f_alt = st.checkbox("2.5 Alt Filtrele", key="chk_alt")
        alt_min, alt_max = st.slider("2.5 Alt Aralığı:", 1.10, 5.0, (1.40, 2.30), disabled=not f_alt, key="sld_alt")

    with st.expander("🥅 Karşılıklı Gol (KG) Filtreleri", expanded=True):
        f_kgv = st.checkbox("KG Var Filtrele", key="chk_kgv")
        kgv_min, kgv_max = st.slider("KG Var Aralığı:", 1.20, 3.5, (1.50, 2.10), disabled=not f_kgv, key="sld_kgv")

        f_kgy = st.checkbox("KG Yok Filtrele", key="chk_kgy")
        kgy_min, kgy_max = st.slider("KG Yok Aralığı:", 1.20, 3.5, (1.50, 2.10), disabled=not f_kgy, key="sld_kgy")

    if st.button("🚀 Kombinasyon Filtresini Çalıştır ve Eşleşenleri Listele", use_container_width=True):
        if not benzersiz_maclar:
            st.error("❌ Analiz edilecek bülten verisi veya maçı bulunamadı.")
        else:
            filtrelenmis = []
            for m in benzersiz_maclar:
                match_uyuyor = True
                if f_ms1 and not (ms1_min <= m["ms1"] <= ms1_max):
                    match_uyuyor = False
                if f_msx and not (msx_min <= m["msx"] <= msx_max):
                    match_uyuyor = False
                if f_ms2 and not (ms2_min <= m["ms2"] <= ms2_max):
                    match_uyuyor = False
                if f_ust and (m["ust"] == 0 or not (ust_min <= m["ust"] <= ust_max)):
                    match_uyuyor = False
                if f_alt and (m["alt"] == 0 or not (alt_min <= m["alt"] <= alt_max)):
                    match_uyuyor = False
                if f_kgv and (m["kg_var"] == 0 or not (kgv_min <= m["kg_var"] <= kgv_max)):
                    match_uyuyor = False
                if f_kgy and (m["kg_yok"] == 0 or not (kgy_min <= m["kg_yok"] <= kgy_max)):
                    match_uyuyor = False

                if match_uyuyor:
                    if m["ust"] > 0 and m["ust"] < 1.65:
                        egilim = "🔥 Piyasa Beklentisi: YÜKSEK ÜST"
                    elif m["ms1"] > 1.0 and m["ms1"] < 1.55:
                        egilim = "🏠 Piyasa Beklentisi: NET FAVORİ (MS1)"
                    elif m["ms2"] > 1.0 and m["ms2"] < 1.85:
                        egilim = "✈️ Piyasa Beklentisi: DEPLASMAN FAVORİ"
                    else:
                        egilim = "⚖️ Denge / Sürpriz Oran Seti"

                    filtrelenmis.append({
                        "Tarih": m["tarih"],
                        "Maç": m["mac"],
                        "MS1": m["ms1"],
                        "MSX": m["msx"],
                        "MS2": m["ms2"],
                        "2.5 Üst": m["ust"],
                        "2.5 Alt": m["alt"] if m["alt"] > 0 else "-",
                        "KG Var": m["kg_var"] if m["kg_var"] > 0 else "-",
                        "KG Yok": m["kg_yok"] if m["kg_yok"] > 0 else "-",
                        "Piyasa Sinyali": egilim
                    })

            if filtrelenmis:
                df_filt = pd.DataFrame(filtrelenmis)
                st.success(f"🎯 Kombinasyon kriterlerinize uyan **{len(df_filt)}** maç bulundu!")
                st.dataframe(df_filt, use_container_width=True, hide_index=True)

                st.divider()
                st.subheader("📤 Filtrelenen Sonuçları Dışa Aktar")
                txt_ciktisi = kuponu_metne_cevir(filtrelenmis)

                col_d1, col_d2 = st.columns(2)
                with col_d1:
                    st.download_button(
                        label="📄 Liste Olarak (.txt) İndir",
                        data=txt_ciktisi,
                        file_name="kombinasyon_oran_analiz.txt",
                        mime="text/plain",
                        use_container_width=True
                    )
                with col_d2:
                    buffer = io.BytesIO()
                    with pd.ExcelWriter(buffer, engine="xlsxwriter") as writer:
                        df_filt.to_excel(writer, sheet_name="KombinasyonAnaliz", index=False)
                    st.download_button(
                        label="📊 Excel Olarak (.xlsx) İndir",
                        data=buffer.getvalue(),
                        file_name="kombinasyon_oran_analiz.xlsx",
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        use_container_width=True
                    )
            else:
                st.warning("Seçtiğiniz kriterlerin tamamını aynı anda sağlayan maç bulunamadı. Kriterleri veya oran aralıklarını esnetebilirsiniz.")

# --- MOD 3: 10'LU KARMA KUPON FABRİKASI ---
elif mod_secimi == "🎲 10'lu Karma Kupon Fabrikası":
    st.title("🎲 10'lu Karma Kupon Fabrikası (Sinyal Seviyesi & Çoklu Oran Filtreli)")
    st.markdown(
        "Üst sinyal seviyesini (**Yüksek / Orta / Düşük Üst**) seçip sınırlarını belirleyin, "
        "ardından **MS1, MSX, MS2, 2.5 Üst, 2.5 Alt, KG Var, KG Yok** aralıklarını daraltarak **10 adet karma kupon** üretin."
    )

    mevcut_arsivler = glob.glob(os.path.join(ARSIV_DIR, "*.json"))

    kaynak_secimi = st.radio(
        "Kupon havuzu için bülten kaynağı seçin:",
        [
            "Aktif Bellekteki / Yüklenen Tek Bülten",
            "Arşivden Çoklu Bülten Seç (Karma Havuz)",
            "Tüm Arşivdeki Bültenleri Birleştir"
        ],
        key="fab_kaynak"
    )

    ham_havuz = []
    if kaynak_secimi == "Aktif Bellekteki / Yüklenen Tek Bülten":
        ham_havuz = nesine_tum_oranlari_coz(st.session_state.get("nesine_json_hafiza", ""))
    elif kaynak_secimi == "Arşivden Çoklu Bülten Seç (Karma Havuz)":
        if mevcut_arsivler:
            secili_arsivler = st.multiselect("Bültenleri seçin:", sorted(mevcut_arsivler, reverse=True), key="fab_arsiv_multi")
            for d in secili_arsivler:
                with open(d, "r", encoding="utf-8") as f:
                    ham_havuz.extend(nesine_tum_oranlari_coz(f.read()))
    elif kaynak_secimi == "Tüm Arşivdeki Bültenleri Birleştir":
        for d in mevcut_arsivler:
            with open(d, "r", encoding="utf-8") as f:
                ham_havuz.extend(nesine_tum_oranlari_coz(f.read()))

    st.divider()
    st.subheader("🎯 1. Üst Sinyal Seviyesi ve Oran Sınırları")

    col_s1, col_s2 = st.columns(2)
    with col_s1:
        yuksek_ust_sinir = st.number_input(
            "🔥 Yüksek Üst Üst Sınırı (2.5 Üst < bu değer):",
            min_value=1.10, max_value=3.00, value=1.65, step=0.05, key="fab_yuksek_sinir"
        )
    with col_s2:
        orta_ust_sinir = st.number_input(
            "⚡ Orta Üst Üst Sınırı (Yüksek Üst sınırı ile bu değer arası):",
            min_value=1.20, max_value=4.00, value=1.95, step=0.05, key="fab_orta_sinir"
        )

    if orta_ust_sinir <= yuksek_ust_sinir:
        st.warning("⚠️ Orta Üst sınırı, Yüksek Üst sınırından büyük olmalıdır.")

    ust_sinyal_secimi = st.radio(
        "Hangi üst sinyalli maçlar havuza alınsın?",
        [
            "🌐 Tümü (Sinyal Sınırı Yok)",
            "🔥 Yüksek Üst Sinyalli Maçlar",
            "⚡ Orta Üst Sinyalli Maçlar",
            "❄️ Düşük Üst Sinyalli Maçlar",
        ],
        horizontal=True,
        key="fab_ust_sinyal_btn"
    )

    gorulen = set()
    temiz_havuz = []
    for m in ham_havuz:
        anahtar = (m["mac"], m["ms1"], m["msx"], m["ms2"], m["ust"])
        if anahtar not in gorulen:
            gorulen.add(anahtar)
            ust_val = m["ust"]
            if ust_val > 0 and ust_val < yuksek_ust_sinir:
                ust_kategori = "Yüksek Üst"
                sinyal = f"🔥 Yüksek Üst (< {yuksek_ust_sinir:.2f})"
            elif ust_val >= yuksek_ust_sinir and ust_val < orta_ust_sinir:
                ust_kategori = "Orta Üst"
                sinyal = f"⚡ Orta Üst ({yuksek_ust_sinir:.2f} - {orta_ust_sinir:.2f})"
            elif ust_val >= orta_ust_sinir:
                ust_kategori = "Düşük Üst"
                sinyal = f"❄️ Düşük Üst (>= {orta_ust_sinir:.2f})"
            else:
                ust_kategori = "Belirsiz"
                sinyal = "⚪ 2.5 Üst Oranı Yok"

            temiz_havuz.append({
                "Tarih": m["tarih"],
                "Maç": m["mac"],
                "MS1": m["ms1"],
                "MSX": m["msx"],
                "MS2": m["ms2"],
                "2.5 Üst": m["ust"],
                "2.5 Alt": m["alt"] if m["alt"] > 0 else np.nan,
                "KG Var": m["kg_var"] if m["kg_var"] > 0 else np.nan,
                "KG Yok": m["kg_yok"] if m["kg_yok"] > 0 else np.nan,
                "Üst Kategori": ust_kategori,
                "Piyasa Sinyali": sinyal
            })

    st.subheader("🎛️ 2. Detaylı Oran Filtreleri (İsteğe Bağlı)")
    st.caption("Kutucuğunu işaretlediğiniz her oran türü kendi aralığıyla havuza VE (AND) mantığıyla uygulanır.")

    with st.expander("🏠 Maç Sonucu (MS1 / MSX / MS2) Sınırları", expanded=False):
        fab_f_ms1 = st.checkbox("MS 1 Filtrele", key="fab_chk_ms1")
        if fab_f_ms1:
            fab_ms1_min, fab_ms1_max = st.slider("MS 1 Oran Aralığı:", 1.01, 15.0, (1.20, 3.00), key="fab_sld_ms1")

        fab_f_msx = st.checkbox("MS X Filtrele", key="fab_chk_msx")
        if fab_f_msx:
            fab_msx_min, fab_msx_max = st.slider("MS X Oran Aralığı:", 2.00, 8.0, (2.75, 3.60), key="fab_sld_msx")

        fab_f_ms2 = st.checkbox("MS 2 Filtrele", key="fab_chk_ms2")
        if fab_f_ms2:
            fab_ms2_min, fab_ms2_max = st.slider("MS 2 Oran Aralığı:", 1.01, 15.0, (1.30, 4.50), key="fab_sld_ms2")

    with st.expander("⚽ Gol Alt / Üst (2.5 Üst / 2.5 Alt) Sınırları", expanded=False):
        fab_f_ust = st.checkbox("2.5 Üst Özel Aralık Filtrele", key="fab_chk_ust")
        if fab_f_ust:
            fab_ust_min, fab_ust_max = st.slider("2.5 Üst Oran Aralığı:", 1.05, 5.0, (1.25, 2.10), key="fab_sld_ust")

        fab_f_alt = st.checkbox("2.5 Alt Özel Aralık Filtrele", key="fab_chk_alt")
        if fab_f_alt:
            fab_alt_min, fab_alt_max = st.slider("2.5 Alt Oran Aralığı:", 1.05, 5.0, (1.30, 2.30), key="fab_sld_alt")

    with st.expander("🥅 Karşılıklı Gol (KG Var / KG Yok) Sınırları", expanded=False):
        fab_f_kgv = st.checkbox("KG Var Filtrele", key="fab_chk_kgv")
        if fab_f_kgv:
            fab_kgv_min, fab_kgv_max = st.slider("KG Var Oran Aralığı:", 1.10, 4.0, (1.35, 2.00), key="fab_sld_kgv")

        fab_f_kgy = st.checkbox("KG Yok Filtrele", key="fab_chk_kgy")
        if fab_f_kgy:
            fab_kgy_min, fab_kgy_max = st.slider("KG Yok Oran Aralığı:", 1.10, 4.0, (1.40, 2.20), key="fab_sld_kgy")

    calisma_havuzu = []
    for item in temiz_havuz:
        if ust_sinyal_secimi == "🔥 Yüksek Üst Sinyalli Maçlar" and item["Üst Kategori"] != "Yüksek Üst":
            continue
        if ust_sinyal_secimi == "⚡ Orta Üst Sinyalli Maçlar" and item["Üst Kategori"] != "Orta Üst":
            continue
        if ust_sinyal_secimi == "❄️ Düşük Üst Sinyalli Maçlar" and item["Üst Kategori"] != "Düşük Üst":
            continue

        if fab_f_ms1 and not (fab_ms1_min <= item["MS1"] <= fab_ms1_max):
            continue
        if fab_f_msx and not (fab_msx_min <= item["MSX"] <= fab_msx_max):
            continue
        if fab_f_ms2 and not (fab_ms2_min <= item["MS2"] <= fab_ms2_max):
            continue

        if fab_f_ust and (pd.isna(item["2.5 Üst"]) or item["2.5 Üst"] <= 0 or not (fab_ust_min <= item["2.5 Üst"] <= fab_ust_max)):
            continue
        if fab_f_alt and (pd.isna(item["2.5 Alt"]) or item["2.5 Alt"] <= 0 or not (fab_alt_min <= item["2.5 Alt"] <= fab_alt_max)):
            continue

        if fab_f_kgv and (pd.isna(item["KG Var"]) or item["KG Var"] <= 0 or not (fab_kgv_min <= item["KG Var"] <= fab_kgv_max)):
            continue
        if fab_f_kgy and (pd.isna(item["KG Yok"]) or item["KG Yok"] <= 0 or not (fab_kgy_min <= item["KG Yok"] <= fab_kgy_max)):
            continue

        calisma_havuzu.append(item)

    st.info(
        f"📊 Toplam Benzersiz Maç: **{len(temiz_havuz)}**  |  🎯 Seçili Sinyal ve Oran Sınırlarına Uyan Havuz: **{len(calisma_havuzu)}** maç"
    )

    st.subheader("📦 3. Kupon Paket Ayarları")
    col_k1, col_k2, col_k3 = st.columns(3)
    with col_k1:
        kupon_sayisi = st.number_input("🎟️ Üretilecek Kupon Sayısı:", min_value=1, max_value=30, value=10, step=1, key="fab_kupon_adet")
    with col_k2:
        paket_boyutu = st.selectbox("📋 Kupon Başına Maç Sayısı:", [5, 10, 15, 20], index=0, key="fab_paket_boyut")
    with col_k3:
        sira_secimi = st.selectbox("📉 Sıralama Önceliği:", ["2.5 Üst", "2.5 Alt", "MS1", "MSX", "MS2", "KG Var", "KG Yok"], key="fab_sira")

    if st.button("🚀 Karma Kuponları Üret", use_container_width=True, key="fab_uret_btn"):
        if not calisma_havuzu:
            st.warning("⚠️ Seçilen sinyal ve oran sınırlarına uyan maç bulunamadı. Sınırları esneterek tekrar deneyebilirsiniz.")
        else:
            uret_kuponlar = karma_kuponlar_uret(
                calisma_havuzu,
                kupon_adedi=int(kupon_sayisi),
                kupon_basi_mac=int(paket_boyutu),
                sira_kriteri=sira_secimi
            )
            st.session_state["son_uretilen_kuponlar"] = uret_kuponlar
            st.session_state["son_paket_basligi"] = f"{paket_boyutu}'şer Maçlık {int(kupon_sayisi)} Karma Kupon ({ust_sinyal_secimi})"

    if st.session_state.get("son_uretilen_kuponlar"):
        uret_kuponlar = st.session_state["son_uretilen_kuponlar"]
        paket_basligi = st.session_state.get("son_paket_basligi", "Karma Kupon Paketi")
        st.success(f"✅ **{paket_basligi}** hazır! Kuponları seçip **🏆 Kupon Sonuç & Teyit Merkezi** sekmesine aktarabilirsin.")

        goster_cols = [
            c for c in ["Tarih", "Maç", "MS1", "MSX", "MS2", "2.5 Üst", "2.5 Alt", "KG Var", "KG Yok", "Piyasa Sinyali"]
            if c in uret_kuponlar[0].columns
        ]

        for idx, c_df in enumerate(uret_kuponlar, 1):
            ort_ust = c_df["2.5 Üst"].mean() if "2.5 Üst" in c_df.columns and not c_df["2.5 Üst"].isna().all() else 0.0
            with st.expander(f"🎟️ Kupon {idx} ({len(c_df)} Maç | Ort. 2.5 Üst: {ort_ust:.2f})", expanded=(idx <= 3)):
                st.dataframe(c_df[goster_cols], use_container_width=True, hide_index=True)

        st.divider()
        st.subheader("🎯 Teyit Merkezine Kupon Aktar")
        kupon_secenekleri = [f"Kupon {i}" for i in range(1, len(uret_kuponlar) + 1)]
        secili_kupon_adlari = st.multiselect(
            "Sonuç kontrolüne göndermek istediğiniz kuponları seçin:",
            kupon_secenekleri,
            default=kupon_secenekleri,
            key="fab_teyit_sec"
        )
        if st.button("📤 Seçili Kuponları Sonuç & Teyit Merkezine Aktar", use_container_width=True, key="fab_teyit_aktar"):
            aktarilan_paket = {}
            for k_ad in secili_kupon_adlari:
                k_idx = int(k_ad.split(" ")[1]) - 1
                aktarilan_paket[k_ad] = uret_kuponlar[k_idx].copy()
            st.session_state["teyit_edilecek_kuponlar"] = aktarilan_paket
            st.success(f"✅ {len(aktarilan_paket)} kupon **🏆 Kupon Sonuç & Teyit Merkezi** sekmesine aktarıldı! Sol menüden o sekmeye geçebilirsin.")

        st.divider()
        txt_paket = kupon_paketini_metne_cevir(uret_kuponlar, paket_basligi)
        birlesik_df = pd.concat(
            [c_df.assign(Kupon_No=f"Kupon {i}") for i, c_df in enumerate(uret_kuponlar, 1)],
            ignore_index=True
        )

        col_e1, col_e2 = st.columns(2)
        with col_e1:
            st.download_button(
                label="📄 Kupon Paketini (.txt) İndir",
                data=txt_paket,
                file_name="karma_kupon_paketi.txt",
                mime="text/plain",
                use_container_width=True,
                key="fab_dl_txt"
            )
        with col_e2:
            excel_buf = io.BytesIO()
            with pd.ExcelWriter(excel_buf, engine="xlsxwriter") as writer:
                birlesik_df.to_excel(writer, sheet_name="KarmaKuponlar", index=False)
            st.download_button(
                label="📊 Kupon Paketini (.xlsx) İndir",
                data=excel_buf.getvalue(),
                file_name="karma_kupon_paketi.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True,
                key="fab_dl_xlsx"
            )

# --- MOD 4: KUPON SONUÇ & TEYİT MERKEZİ ---
elif mod_secimi == "🏆 Kupon Sonuç & Teyit Merkezi":
    st.title("🏆 Kupon Sonuç & Teyit Merkezi")
    st.markdown(
        "Kupon Fabrikası'ndan aktardığınız veya dışarıdan CSV/Excel olarak yüklediğiniz kuponların "
        "**API-Football** üzerinden bitmiş skorlarını çekip **Nesine maç isimleriyle** eşleştirerek tutup tutmadığını kontrol edin."
    )

    # 1. Kontrol Edilecek Kupon Kaynağı
    st.subheader("1️⃣ Kontrol Edilecek Kuponları Seçin veya Yükleyin")
    teyit_kaynak = st.radio(
        "Kupon kaynağı:",
        [
            "🎲 Kupon Fabrikasından Aktarılan Kuponlar",
            "📂 Dışarıdan CSV / Excel Kupon Dosyası Yükle",
        ],
        horizontal=True,
        key="teyit_kaynak_sec"
    )

    kontrol_kuponlari = {}

    if teyit_kaynak == "🎲 Kupon Fabrikasından Aktarılan Kuponlar":
        aktarilan = st.session_state.get("teyit_edilecek_kuponlar", {})
        if not aktarilan:
            st.warning("⚠️ Henüz Kupon Fabrikası'ndan aktarılmış kupon yok. Önce **🎲 10'lu Karma Kupon Fabrikası** sekmesinde kupon üretip 'Sonuç & Teyit Merkezine Aktar' butonuna basın.")
        else:
            secilen_k_isimleri = st.multiselect(
                "Teyit edilecek kuponları seçin:",
                list(aktarilan.keys()),
                default=list(aktarilan.keys()),
                key="teyit_aktif_sec"
            )
            for k in secilen_k_isimleri:
                kontrol_kuponlari[k] = aktarilan[k]

    else:
        yuklenen_dosya = st.file_uploader("Kupon CSV veya XLSX dosyasını yükleyin:", type=["csv", "xlsx"], key="teyit_file_up")
        if yuklenen_dosya is not None:
            if yuklenen_dosya.name.endswith(".csv"):
                df_up = pd.read_csv(yuklenen_dosya)
            else:
                df_up = pd.read_excel(yuklenen_dosya)

            if "Kupon_No" in df_up.columns:
                for k_no, grp in df_up.groupby("Kupon_No", sort=False):
                    kontrol_kuponlari[str(k_no)] = grp.reset_index(drop=True)
            else:
                kontrol_kuponlari["Yüklenen Kupon"] = df_up.reset_index(drop=True)

    # 2. API Ayarları ve Bahis Türü Seçimi
    if kontrol_kuponlari:
        tum_teyit_df = pd.concat(list(kontrol_kuponlari.values()), ignore_index=True)
        otomatik_tarihler = kupon_tarihlerini_cikar(tum_teyit_df)

        st.divider()
        st.subheader("2️⃣ API-Football Bağlantısı & Teyit Kriteri")

        c_api1, c_api2, c_api3 = st.columns(3)
        with c_api1:
            api_key_input = st.text_input(
                "🔑 API-Football Anahtarı:",
                value=VARSAYILAN_API_FOOTBALL_KEY,
                type="password",
                key="teyit_api_key"
            )
        with c_api2:
            hedef_bahis = st.selectbox(
                "🎯 Kupon Tercihi (Neyin Tutup Tutmadığına Bakılsın?):",
                ["2.5 Üst", "2.5 Alt", "KG Var", "KG Yok", "MS 1", "MS X", "MS 2"],
                index=0,
                key="teyit_bahis_turu"
            )
        with c_api3:
            benzerlik_esigi = st.slider(
                "🔤 İsim Eşleşme Hassasiyeti (%):",
                min_value=60, max_value=95, value=72, step=2,
                key="teyit_benzerlik"
            )

        tarih_metni = st.text_input(
            "📅 Sonuçları Çekilecek Tarihler (YYYY-MM-DD, virgülle ayırın):",
            value=", ".join(otomatik_tarihler) if otomatik_tarihler else datetime.now().strftime("%Y-%m-%d"),
            key="teyit_tarihler_str"
        )

        with st.expander("📋 İsteğe Bağlı: Manuel Skor Yapıştır (API'de Bulunamayan Alt Ligler İçin)", expanded=False):
            manuel_skorlar = st.text_area(
                "Her satıra 'Takım A - Takım B 2-1' formatında skor girebilirsiniz:",
                height=100,
                key="teyit_manuel_skor"
            )

        if st.button("🔍 Maç Sonuçlarını Çek ve Kuponları Teyit Et", use_container_width=True, key="teyit_calistir_btn"):
            tarih_listesi = [t.strip() for t in tarih_metni.split(",") if t.strip()]
            with st.spinner(f"{len(tarih_listesi)} tarih için API-Football üzerinden maç sonuçları çekiliyor..."):
                api_sonuc_sozlugu, api_hatalar = api_mac_sonuclarini_cek(api_key_input, tarih_listesi)

            # Varsa manuel skorları üzerine ekle
            manuel_sozluk = skor_satirlarini_coz(manuel_skorlar)
            api_sonuc_sozlugu.update(manuel_sozluk)

            if api_hatalar:
                for h in api_hatalar:
                    st.error(f"API Uyarısı: {h}")

            st.info(f"📡 API ve manuel kayıtlardan toplam **{len(api_sonuc_sozlugu)}** bitmiş maç sonucu alındı.")

            tutan_kupon_sayisi = 0
            toplam_kupon_sayisi = len(kontrol_kuponlari)

            for kupon_adi, k_df in kontrol_kuponlari.items():
                satir_sonuclari = []
                tutan_mac = 0
                yatan_mac = 0
                bekleyen_mac = 0

                for _, row in k_df.iterrows():
                    nesine_mac = str(row.get("Maç", ""))
                    eslesen, eslesme_tipi = nesine_sonuc_eslestir(nesine_mac, api_sonuc_sozlugu, esik=benzerlik_esigi / 100.0)

                    if eslesen is None:
                        durum = "⏳ Sonuç Yok / Oynanmadı"
                        skor_str = "-"
                        api_isim = "-"
                        ust_alt_gercek = "-"
                        kg_gercek = "-"
                        bekleyen_mac += 1
                    else:
                        skor_str = eslesen["skor"]
                        api_isim = eslesen["api_mac"]
                        ust_alt_gercek = f"2.5 {eslesen['2.5_sonuc']}"
                        kg_gercek = f"KG {eslesen['kg_sonuc']}"

                        tuttu_mu = False
                        if hedef_bahis == "2.5 Üst" and eslesen["2.5_sonuc"] == "ÜST":
                            tuttu_mu = True
                        elif hedef_bahis == "2.5 Alt" and eslesen["2.5_sonuc"] == "ALT":
                            tuttu_mu = True
                        elif hedef_bahis == "KG Var" and eslesen["kg_sonuc"] == "VAR":
                            tuttu_mu = True
                        elif hedef_bahis == "KG Yok" and eslesen["kg_sonuc"] == "YOK":
                            tuttu_mu = True
                        elif hedef_bahis == "MS 1" and eslesen["ms_sonuc"] == "1":
                            tuttu_mu = True
                        elif hedef_bahis == "MS X" and eslesen["ms_sonuc"] == "X":
                            tuttu_mu = True
                        elif hedef_bahis == "MS 2" and eslesen["ms_sonuc"] == "2":
                            tuttu_mu = True

                        if tuttu_mu:
                            durum = "✅ TUTTU"
                            tutan_mac += 1
                        else:
                            durum = "❌ YATTI"
                            yatan_mac += 1

                    satir_sonuclari.append({
                        "Tarih": row.get("Tarih", "-"),
                        "Nesine Maç": nesine_mac,
                        "API Eşleşen Maç": api_isim,
                        "Eşleşme": eslesme_tipi,
                        "Skor": skor_str,
                        "2.5 Sonuç": ust_alt_gercek,
                        "KG Sonuç": kg_gercek,
                        f"Tercih ({hedef_bahis})": durum,
                    })

                if yatan_mac == 0 and bekleyen_mac == 0 and tutan_mac > 0:
                    kupon_rozet = "🏆 KUPON TUTTU"
                    tutan_kupon_sayisi += 1
                elif yatan_mac > 0:
                    kupon_rozet = f"❌ YATTI ({yatan_mac} Maç Kayıp)"
                else:
                    kupon_rozet = f"⏳ DEVAM EDİYOR ({tutan_mac}/{len(k_df)} Tuttu)"

                with st.expander(
                    f"{kupon_rozet} — {kupon_adi} | Tuttu: {tutan_mac} | Yattı: {yatan_mac} | Sonuçsuz: {bekleyen_mac}",
                    expanded=True
                ):
                    st.dataframe(pd.DataFrame(satir_sonuclari), use_container_width=True, hide_index=True)

            st.divider()
            st.success(f"📊 Özet: Kontrol edilen **{toplam_kupon_sayisi}** kupondan **{tutan_kupon_sayisi}** tanesi eksiksiz tuttu.")
