"""TİM Excel 解析工具（從土耳其出口儀表板的程式拿來用）：產業對照、國名／省名對照、讀「產業 × 國家／省」Excel。
fetch_import.py 會 import 這個檔。"""
import datetime as dt
import io
import json
import os
import re
import sys
import time
import unicodedata

import requests
from openpyxl import load_workbook

LIST_URL = "https://tim.org.tr/tr/ihracat-rakamlari"
FILE_URL = "https://tim.org.tr/files/downloads/rakamlar/{y}/{m}/{y}-{m:02d}-ulkelere-gore-sektorel-ihracat-rakamlari.xlsx"
IL_URL = "https://tim.org.tr/files/downloads/rakamlar/{y}/{m}/{y}-{m:02d}-il-bazinda-sektor-rakamlari.xlsx"
# 台灣 → 土耳其：借用「台灣出口：賣什麼、賣去哪」雲端抓好的財政部資料
BOOTH = "https://raw.githubusercontent.com/taitraAAH09-sudo/booth/main/exportdata/"
START = (2017, 1)        # 2017-01 的檔案裡有 2016-01 的數字，所以資料從 2016-01 開始
RECENT_FILES = 14        # 平常只重抓最近 14 份檔案（涵蓋最近 26 個月）
OUT_DIR = "docs/import-data"
SLEEP = 2

S = requests.Session()
S.headers["User-Agent"] = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                           "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
S.headers["Accept-Language"] = "tr-TR,tr;q=0.9,en;q=0.8"

AYLAR = ["OCAK", "SUBAT", "MART", "NISAN", "MAYIS", "HAZIRAN", "TEMMUZ",
         "AGUSTOS", "EYLUL", "EKIM", "KASIM", "ARALIK"]


def fold(s):
    """土耳其文大寫、去掉重音和符號，方便比對：'BİRLEŞİK KRALLIK' → 'BIRLESIKKRALLIK'。"""
    s = str(s or "").strip()
    s = s.replace("i", "İ").replace("ı", "I").upper()
    s = s.translate(str.maketrans("ÇĞİIÖŞÜÂÎÛ", "CGIIOSUAIU"))
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"[^A-Z0-9]", "", s)


# ---------- 產業（TİM 26 個產業） ----------
# (中文, 標準土耳其文名, 比對用關鍵字（fold 後）)
SECTORS = [
    ("汽車及零件", "Otomotiv Endüstrisi", "OTOMOTIV"),
    ("化學品", "Kimyevi Maddeler ve Mamulleri", "KIMY"),
    ("成衣", "Hazırgiyim ve Konfeksiyon", "HAZIR"),
    ("電機電子", "Elektrik ve Elektronik", "ELEKTRIK"),
    ("鋼鐵", "Çelik", "CELIK"),
    ("機械及零件", "Makine ve Aksamları", "MAKINE"),
    ("紡織品及原料", "Tekstil ve Hammaddeleri", "TEKSTIL"),
    ("鐵及非鐵金屬", "Demir ve Demir Dışı Metaller", "DEMIR"),
    ("穀物、豆類、油籽及製品", "Hububat, Bakliyat, Yağlı Tohumlar ve Mamulleri", "HUBUBAT"),
    ("家具、紙及林產品", "Mobilya, Kağıt ve Orman Ürünleri", "MOBILYA"),
    ("珠寶", "Mücevher", "MUCEVHER"),
    ("國防航太", "Savunma ve Havacılık Sanayii", "SAVUNMA"),
    ("空調冷凍", "İklimlendirme Sanayii", "IKLIM"),
    ("礦產品", "Madencilik Ürünleri", "MADEN"),
    ("水泥、玻璃、陶瓷", "Çimento Cam Seramik ve Toprak Ürünleri", "CIMENTO"),
    ("生鮮蔬果", "Yaş Meyve ve Sebze", "YASMEYVE"),
    ("水產及畜產品", "Su Ürünleri ve Hayvansal Mamuller", "SUURUN"),
    ("蔬果加工品", "Meyve Sebze Mamulleri", "MEYVESEBZEMAM"),
    ("地毯", "Halı", "HALI"),
    ("榛果及製品", "Fındık ve Mamulleri", "FINDIK"),
    ("船舶遊艇", "Gemi, Yat ve Hizmetleri", "GEMI"),
    ("皮革及皮件", "Deri ve Deri Mamulleri", "DERI"),
    ("乾果及製品", "Kuru Meyve ve Mamulleri", "KURUMEYVE"),
    ("菸草", "Tütün", "TUTUN"),
    ("橄欖及橄欖油", "Zeytin ve Zeytinyağı", "ZEYTIN"),
    ("觀賞植物", "Süs Bitkileri ve Mamulleri", "SUSBITKI"),
]
SECTOR_GROUPS = {"TOPLAM", "GENELTOPLAM", "TARIM", "SANAYI", "MADENCILIK", "TIMTOPLAM"}


def sector_of(raw):
    f = fold(raw)
    if not f or f in SECTOR_GROUPS:
        return None
    for i, (_, _, kw) in enumerate(SECTORS):
        if f.startswith(kw):
            return i
    return -1          # 不認得的產業


# ---------- 國家（土耳其文 → 中文、地區） ----------
# 每行：中文|地區|土耳其文寫法（用 ; 分隔，第一個當標準名）
REGIONS = ["歐盟", "其他歐洲", "中東", "俄羅斯、中亞、高加索", "亞洲", "非洲", "北美洲", "中南美洲", "大洋洲", "土耳其自由區", "其他"]
COUNTRY_TABLE = """
德國|歐盟|ALMANYA
奧地利|歐盟|AVUSTURYA
比利時|歐盟|BELÇİKA
保加利亞|歐盟|BULGARİSTAN
捷克|歐盟|ÇEKYA;ÇEK CUMHURİYETİ;ÇEKYA CUMHURİYETİ
丹麥|歐盟|DANİMARKA
愛沙尼亞|歐盟|ESTONYA
芬蘭|歐盟|FİNLANDİYA
法國|歐盟|FRANSA
克羅埃西亞|歐盟|HIRVATİSTAN
荷蘭|歐盟|HOLLANDA
愛爾蘭|歐盟|İRLANDA
西班牙|歐盟|İSPANYA
瑞典|歐盟|İSVEÇ
義大利|歐盟|İTALYA
賽普勒斯|歐盟|GÜNEY KIBRIS RUM YÖNETİMİ;GÜNEY KIBRIS;GKRY;KIBRIS RUM KESİMİ;GÜNEY KIBRIS RUM YÖN.
拉脫維亞|歐盟|LETONYA
立陶宛|歐盟|LİTVANYA
盧森堡|歐盟|LÜKSEMBURG
匈牙利|歐盟|MACARİSTAN
馬爾他|歐盟|MALTA
波蘭|歐盟|POLONYA
葡萄牙|歐盟|PORTEKİZ
羅馬尼亞|歐盟|ROMANYA
斯洛伐克|歐盟|SLOVAKYA;SLOVAK CUMHURİYETİ
斯洛維尼亞|歐盟|SLOVENYA
希臘|歐盟|YUNANİSTAN
英國|其他歐洲|BİRLEŞİK KRALLIK;İNGİLTERE
瑞士|其他歐洲|İSVİÇRE
挪威|其他歐洲|NORVEÇ
冰島|其他歐洲|İZLANDA
阿爾巴尼亞|其他歐洲|ARNAVUTLUK
波士尼亞與赫塞哥維納|其他歐洲|BOSNA-HERSEK;BOSNA HERSEK
蒙特內哥羅|其他歐洲|KARADAĞ
科索沃|其他歐洲|KOSOVA
北馬其頓|其他歐洲|KUZEY MAKEDONYA;MAKEDONYA
塞爾維亞|其他歐洲|SIRBİSTAN;SIRBİSTAN VE KARADAĞ
烏克蘭|其他歐洲|UKRAYNA
白俄羅斯|其他歐洲|BELARUS;BEYAZ RUSYA
摩爾多瓦|其他歐洲|MOLDOVA
北賽普勒斯|其他歐洲|KUZEY KIBRIS TÜRK CUMHURİYETİ;KKTC;K.K.T.C.;KUZEY KIBRIS
列支敦斯登|其他歐洲|LİHTENŞTAYN
摩納哥|其他歐洲|MONAKO
安道爾|其他歐洲|ANDORRA
聖馬利諾|其他歐洲|SAN MARİNO
梵蒂岡|其他歐洲|VATİKAN
直布羅陀|其他歐洲|CEBELİTARIK
法羅群島|其他歐洲|FAROE ADALARI
澤西島等英屬島嶼|其他歐洲|JERSEY;GUERNSEY;MAN ADASI
俄羅斯|俄羅斯、中亞、高加索|RUSYA FEDERASYONU;RUSYA
亞塞拜然|俄羅斯、中亞、高加索|AZERBAYCAN;AZERBAYCAN-NAHÇİVAN;AZERBAYCAN NAHÇIVAN;NAHÇİVAN
喬治亞|俄羅斯、中亞、高加索|GÜRCİSTAN
亞美尼亞|俄羅斯、中亞、高加索|ERMENİSTAN
哈薩克|俄羅斯、中亞、高加索|KAZAKİSTAN
烏茲別克|俄羅斯、中亞、高加索|ÖZBEKİSTAN
土庫曼|俄羅斯、中亞、高加索|TÜRKMENİSTAN
吉爾吉斯|俄羅斯、中亞、高加索|KIRGIZİSTAN;KIRGIZ CUMHURİYETİ
塔吉克|俄羅斯、中亞、高加索|TACİKİSTAN
伊拉克|中東|IRAK
伊朗|中東|İRAN
敘利亞|中東|SURİYE
黎巴嫩|中東|LÜBNAN
約旦|中東|ÜRDÜN
以色列|中東|İSRAİL
巴勒斯坦|中東|FİLİSTİN DEVLETİ;FİLİSTİN;FİLİSTİN TOPRAKLARI
沙烏地阿拉伯|中東|SUUDİ ARABİSTAN
阿聯|中東|BAE;BİRLEŞİK ARAP EMİRLİKLERİ
卡達|中東|KATAR
科威特|中東|KUVEYT
巴林|中東|BAHREYN
阿曼|中東|UMMAN
葉門|中東|YEMEN
中國大陸|亞洲|ÇİN;ÇİN HALK CUMHURİYETİ
香港|亞洲|HONG KONG;HONG KONG ÇİN;HONGKONG
澳門|亞洲|MAKAO
台灣|亞洲|TAYVAN
日本|亞洲|JAPONYA
南韓|亞洲|GÜNEY KORE;GÜNEY KORE CUMHURİYETİ;KORE CUMHURİYETİ
北韓|亞洲|KUZEY KORE;KORE DEMOKRATİK HALK CUMHURİYETİ
蒙古|亞洲|MOĞOLİSTAN
印度|亞洲|HİNDİSTAN
巴基斯坦|亞洲|PAKİSTAN
孟加拉|亞洲|BANGLADEŞ
斯里蘭卡|亞洲|SRİ LANKA
尼泊爾|亞洲|NEPAL
不丹|亞洲|BUTAN;BUHUTAN
馬爾地夫|亞洲|MALDİVLER
阿富汗|亞洲|AFGANİSTAN
印尼|亞洲|ENDONEZYA
馬來西亞|亞洲|MALEZYA
新加坡|亞洲|SİNGAPUR
泰國|亞洲|TAYLAND
越南|亞洲|VİETNAM
菲律賓|亞洲|FİLİPİNLER
緬甸|亞洲|MYANMAR;BİRMANYA
柬埔寨|亞洲|KAMBOÇYA
寮國|亞洲|LAOS
汶萊|亞洲|BRUNEY;BRUNEI;BRUNEİ
東帝汶|亞洲|DOĞU TİMUR
埃及|非洲|MISIR
利比亞|非洲|LİBYA
突尼西亞|非洲|TUNUS
阿爾及利亞|非洲|CEZAYİR
摩洛哥|非洲|FAS
蘇丹|非洲|SUDAN
南蘇丹|非洲|GÜNEY SUDAN
衣索比亞|非洲|ETİYOPYA
索馬利亞|非洲|SOMALİ
吉布地|非洲|CİBUTİ
厄利垂亞|非洲|ERİTRE
肯亞|非洲|KENYA
坦尚尼亞|非洲|TANZANYA
烏干達|非洲|UGANDA
盧安達|非洲|RUANDA
蒲隆地|非洲|BURUNDİ
奈及利亞|非洲|NİJERYA
迦納|非洲|GANA
塞內加爾|非洲|SENEGAL
象牙海岸|非洲|FİLDİŞİ SAHİLİ
喀麥隆|非洲|KAMERUN
貝南|非洲|BENİN
多哥|非洲|TOGO
幾內亞|非洲|GİNE
幾內亞比索|非洲|GİNE-BİSSAU;GİNE BİSSAU
赤道幾內亞|非洲|EKVATOR GİNESİ
甘比亞|非洲|GAMBİYA
獅子山|非洲|SİERRA LEONE;SİERRA LEONE
賴比瑞亞|非洲|LİBERYA
馬利|非洲|MALİ
尼日|非洲|NİJER
查德|非洲|ÇAD
布吉納法索|非洲|BURKİNA FASO
茅利塔尼亞|非洲|MORİTANYA
加彭|非洲|GABON
剛果共和國|非洲|KONGO;KONGO CUMHURİYETİ
剛果民主共和國|非洲|KONGO DEMOKRATİK CUMHURİYETİ;KONGO DEM.CUM.;DEMOKRATİK KONGO CUMHURİYETİ;ZAİRE
中非共和國|非洲|ORTA AFRİKA CUMHURİYETİ
安哥拉|非洲|ANGOLA
尚比亞|非洲|ZAMBİYA
辛巴威|非洲|ZİMBABVE
莫三比克|非洲|MOZAMBİK
馬拉威|非洲|MALAVİ
馬達加斯加|非洲|MADAGASKAR
模里西斯|非洲|MORİTYUS
塞席爾|非洲|SEYŞELLER
葛摩|非洲|KOMORLAR
維德角|非洲|CABO VERDE;YEŞİL BURUN ADALARI;YEŞİLBURUN ADALARI
聖多美普林西比|非洲|SAO TOME VE PRİNSİPE;SAO TOME VE PRINCIPE
南非|非洲|GÜNEY AFRİKA CUMHURİYETİ;GÜNEY AFRİKA
納米比亞|非洲|NAMİBYA
波札那|非洲|BOTSVANA;BOSTVANA
賴索托|非洲|LESOTO
史瓦帝尼|非洲|ESVATİNİ;SVAZİLAND
西撒哈拉|非洲|BATI SAHRA
美國|北美洲|ABD;BİRLEŞİK DEVLETLER;AMERİKA BİRLEŞİK DEVLETLERİ
加拿大|北美洲|KANADA
格陵蘭|北美洲|GRÖNLAND
百慕達|北美洲|BERMUDA
墨西哥|中南美洲|MEKSİKA
巴西|中南美洲|BREZİLYA
阿根廷|中南美洲|ARJANTİN
智利|中南美洲|ŞİLİ
哥倫比亞|中南美洲|KOLOMBİYA
祕魯|中南美洲|PERU
厄瓜多|中南美洲|EKVATOR
委內瑞拉|中南美洲|VENEZUELA;VENEZUELLA
玻利維亞|中南美洲|BOLİVYA
巴拉圭|中南美洲|PARAGUAY
烏拉圭|中南美洲|URUGUAY
瓜地馬拉|中南美洲|GUATEMALA
宏都拉斯|中南美洲|HONDURAS
薩爾瓦多|中南美洲|EL SALVADOR
尼加拉瓜|中南美洲|NİKARAGUA
哥斯大黎加|中南美洲|KOSTA RİKA
巴拿馬|中南美洲|PANAMA
古巴|中南美洲|KÜBA
多明尼加共和國|中南美洲|DOMİNİK CUMHURİYETİ
多米尼克|中南美洲|DOMİNİK;DOMİNİKA
海地|中南美洲|HAİTİ
牙買加|中南美洲|JAMAİKA
千里達及托巴哥|中南美洲|TRİNİDAD VE TOBAGO
巴哈馬|中南美洲|BAHAMALAR
巴貝多|中南美洲|BARBADOS
蓋亞那|中南美洲|GUYANA
蘇利南|中南美洲|SURİNAM
貝里斯|中南美洲|BELİZE
波多黎各|中南美洲|PORTO RİKO
阿魯巴|中南美洲|ARUBA
古拉索|中南美洲|CURACAO;KURAÇAO;CURAÇAO
安地卡及巴布達|中南美洲|ANTİGUA VE BARBUDA
格瑞那達|中南美洲|GRENADA
聖露西亞|中南美洲|SAİNT LUCİA;ST. LUCİA;ST.LUCİA
聖文森|中南美洲|SAİNT VİNCENT VE GRENADİNLER;ST.VİNCENT VE GRENADİNLER;ST. VİNCENT VE GRENADİNLER
聖克里斯多福及尼維斯|中南美洲|SAİNT KİTTS VE NEVİS;ST.KİTTS VE NEVİS;ST. KİTTS VE NEVİS
開曼群島|中南美洲|CAYMAN ADALARI
英屬維京群島|中南美洲|BRİTANYA VİRJİN AD.;BRİTANYA VİRJİN ADALARI
美屬維京群島|中南美洲|ABD VİRJİN ADALARI
安圭拉|中南美洲|ANGUİLLA
蒙特塞拉特|中南美洲|MONTSERRAT
法屬圭亞那|中南美洲|FRANSIZ GUYANASI
瓜地洛普|中南美洲|GUADELOUPE
馬丁尼克|中南美洲|MARTİNİK
澳洲|大洋洲|AVUSTRALYA
紐西蘭|大洋洲|YENİ ZELANDA
斐濟|大洋洲|FİJİ
巴布亞紐幾內亞|大洋洲|PAPUA YENİ GİNE
新喀里多尼亞|大洋洲|YENİ KALEDONYA;YENİ KALODENYA VE BA;YENİ KALEDONYA VE BAĞLI BÖLGELER
法屬玻里尼西亞|大洋洲|FRANSIZ POLİNEZYASI
薩摩亞|大洋洲|SAMOA
美屬薩摩亞|大洋洲|AMERİKAN SAMOASI
東加|大洋洲|TONGA
萬那杜|大洋洲|VANUATU
索羅門群島|大洋洲|SOLOMON ADALARI
關島|大洋洲|GUAM
馬紹爾群島|大洋洲|MARSHALL ADALARI
密克羅尼西亞|大洋洲|MİKRONEZYA
帛琉|大洋洲|PALAU
吉里巴斯|大洋洲|KİRİBATİ
諾魯|大洋洲|NAURU
吐瓦魯|大洋洲|TUVALU
"""

FREE_ZONE = ("FZ", "土耳其境內自由區", "Serbest Bölgeler（土耳其境內）", "土耳其自由區")
UNKNOWN_DEST = ("UNK", "無法辨識的目的地", "Belirlenemeyen ülke ve bölgeler", "其他")

COUNTRIES = {}      # fold(寫法) → (key, 中文, 標準土耳其文, 地區)
for line in COUNTRY_TABLE.strip().splitlines():
    zh, region, names = line.split("|")
    variants = names.split(";")
    key = fold(variants[0])
    for v in variants:
        COUNTRIES[fold(v)] = (key, zh, variants[0], region)


def country_of(raw):
    f = fold(raw)
    if not f or f in ("TOPLAM", "GENELTOPLAM"):
        return None
    if "SERBEST" in f or "SERBOL" in f or "SERBBOL" in f or ("TEKN" in f and f.endswith("SB")) or "SERBESTB" in f:
        return FREE_ZONE
    if f.startswith("BELIRLENEMEYEN") or f.startswith("BILINMEYEN"):
        return UNKNOWN_DEST
    if f in COUNTRIES:
        return COUNTRIES[f]
    # 舊檔案會把名字截短（例如「YENI KALODENYA VE BA」），用開頭比對，只有唯一一個符合才算
    if len(f) >= 6:
        hits = {v for k, v in COUNTRIES.items() if k.startswith(f) or f.startswith(k) and len(k) >= 6}
        if len(hits) == 1:
            return hits.pop()
    return (f, str(raw).strip().title(), str(raw).strip(), "其他")


# ---------- 省（出口商公司登記地） ----------
SECOND_COL = {"ulke": ("ULKE", "ULKELER"), "il": ("ILLER", "IL", "ILLERI")}
PROVINCE_ZH = {
    "ISTANBUL": "伊斯坦堡", "KOCAELI": "科賈埃利", "BURSA": "布爾薩", "IZMIR": "伊茲密爾", "ANKARA": "安卡拉",
    "GAZIANTEP": "加濟安泰普", "MANISA": "馬尼薩", "SAKARYA": "薩卡里亞", "DENIZLI": "代尼茲利", "HATAY": "哈塔伊",
    "KONYA": "科尼亞", "KAYSERI": "開塞利", "MERSIN": "梅爾辛", "ICEL": "梅爾辛", "ADANA": "阿達納", "TEKIRDAG": "泰基爾達",
    "ANTALYA": "安塔利亞", "KAHRAMANMARAS": "卡赫拉曼馬拉什", "BALIKESIR": "巴勒克埃西爾", "ESKISEHIR": "埃斯基謝希爾",
    "TRABZON": "特拉布宗", "SAMSUN": "薩姆松", "SANLIURFA": "尚勒烏爾法", "ORDU": "奧爾杜", "GIRESUN": "吉雷松",
    "AYDIN": "艾登", "USAK": "烏沙克", "ZONGULDAK": "宗古爾達克", "DUZCE": "迪茲傑", "MARDIN": "馬爾丁",
    "MALATYA": "馬拉蒂亞", "CORUM": "喬魯姆", "KUTAHYA": "屈塔希亞", "AKSARAY": "阿克薩賴", "KARAMAN": "卡拉曼",
    "ISPARTA": "伊斯帕爾塔", "MUGLA": "穆拉", "AFYONKARAHISAR": "阿菲永卡拉希薩爾", "AFYON": "阿菲永卡拉希薩爾",
    "YALOVA": "亞洛瓦", "CANAKKALE": "恰納卡萊", "EDIRNE": "埃迪爾內", "KIRKLARELI": "克爾克拉雷利", "BOLU": "博盧",
    "ERZURUM": "艾斯倫", "VAN": "凡城", "DIYARBAKIR": "迪亞巴克爾", "ELAZIG": "埃拉澤", "RIZE": "里澤", "SIVAS": "錫瓦斯",
    "OSMANIYE": "奧斯曼尼耶", "KARABUK": "卡拉比克", "BILECIK": "比萊吉克", "KIRSEHIR": "克爾謝希爾", "TOKAT": "托卡特",
    "NIGDE": "尼代", "BATMAN": "巴特曼", "KARS": "卡爾斯", "IGDIR": "伊迪爾", "ARTVIN": "阿爾特溫", "SIRNAK": "舍爾納克",
}


def province_of(raw):
    f = fold(raw)
    if not f or f in ("TOPLAM", "GENELTOPLAM"):
        return None
    tr = str(raw).strip()
    return (f, PROVINCE_ZH.get(f, tr.title()), tr, "")


# ---------- 讀一份 Excel ----------
def num(v):
    if v is None:
        return 0.0
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(".", "").replace(",", ".") if re.search(r"\d\.\d{3},", str(v)) else str(v).strip().replace(",", "")
    try:
        return float(s)
    except ValueError:
        return 0.0


def year_of(v):
    if isinstance(v, (int, float)) and 1990 < v < 2100:
        return int(v)
    m = re.fullmatch(r"\s*(\d{4})(?:\.0)?\s*", str(v or ""))
    return int(m.group(1)) if m else None


def parse_file(blob, y, m, kind="ulke"):
    """kind="ulke"：國家 × 產業；kind="il"：省 × 產業。回傳 {'cur': {ckey: [S]}, 'prev': {...}, 'toplam': (prev, cur), 'unknownS': set, 'meta': {ckey: (...)}}。"""
    wb = load_workbook(io.BytesIO(blob), read_only=False, data_only=True)
    ws = wb.worksheets[0]
    rows = [[c.value for c in r] for r in ws.iter_rows(min_row=1, max_row=min(ws.max_row, 12))]
    hdr = None
    for i, r in enumerate(rows):
        f = [fold(x) for x in r]
        if "SEKTOR" in f and any(x in f for x in SECOND_COL[kind]):
            hdr = i
            break
    if hdr is None:
        raise ValueError("找不到「SEKTÖR / " + SECOND_COL[kind][0] + "」表頭")
    fh = [fold(x) for x in rows[hdr]]
    cs = fh.index("SEKTOR")
    cc = next(fh.index(x) for x in SECOND_COL[kind] if x in fh)
    name_of = country_of if kind == "ulke" else province_of
    # 找「1 - 30 KASIM」這種當月區塊（不是「1 OCAK - 30 KASIM」累計，也不是「30 KASIM」單日）
    label_row = rows[hdr - 1] if hdr > 0 else []
    spans = {}
    for rng in ws.merged_cells.ranges:
        if rng.min_row == hdr:          # openpyxl 列號從 1 開始；hdr 是 0 起算，所以 hdr 就是表頭上一列
            spans[rng.min_col - 1] = (rng.min_col - 1, rng.max_col - 1)
    want = AYLAR[m - 1]
    cols = None
    for j, v in enumerate(label_row):
        if v is None:
            continue
        t = re.sub(r"\s+", " ", str(v)).strip()
        tf = t.upper().translate(str.maketrans("ÇĞİIÖŞÜ", "CGIIOSU"))
        mm = re.fullmatch(r"1\s*-\s*\d{1,2}\s+([A-Z]+)", tf)
        if not mm or mm.group(1) != want:
            continue
        a, b = spans.get(j, (max(0, j - 1), j + 2))
        yrs = {}
        for k in range(a, min(b + 1, len(rows[hdr]))):
            yv = year_of(rows[hdr][k])
            if yv and yv not in yrs:
                yrs[yv] = k
        if y in yrs and (y - 1) in yrs:
            cols = (yrs[y - 1], yrs[y])
            break
    if cols is None:
        raise ValueError(f"找不到 {y}-{m:02d} 當月的欄位（表頭：{[x for x in label_row if x]} / {rows[hdr]}）")
    cp, cn = cols
    cur, prev, meta, unknown_s = {}, {}, {}, set()
    toplam = None
    nS = len(SECTORS)
    for r in ws.iter_rows(min_row=hdr + 2, values_only=True):
        if r is None or len(r) <= max(cs, cc, cp, cn):
            continue
        sraw, craw = r[cs], r[cc]
        if sraw is None and craw is None:
            continue
        fs, fc = fold(sraw), fold(craw)
        if fs == "TOPLAM" and fc == "TOPLAM":
            toplam = (num(r[cp]) / 1000, num(r[cn]) / 1000)
            continue
        si = sector_of(sraw)
        if si is None:
            continue
        if si == -1:
            unknown_s.add(str(sraw).strip())
            continue
        c = name_of(craw)
        if c is None:
            continue
        key = c[0]
        meta[key] = c
        for dst, col in ((prev, cp), (cur, cn)):
            v = num(r[col]) / 1000            # 千美元 → 百萬美元
            if v:
                arr = dst.setdefault(key, [0.0] * nS)
                arr[si] += v
    wb.close()
    return {"cur": cur, "prev": prev, "toplam": toplam, "unknownS": unknown_s, "meta": meta}


# ---------- 下載 ----------
def list_links():
    """從 TİM 網頁找出每個月的檔案連結；網頁讀不到就回傳空的，改用固定網址規則。"""
    try:
        r = S.get(LIST_URL, timeout=60)
        r.raise_for_status()
    except Exception as e:  # noqa: BLE001
        print("讀不到 TİM 網頁，改用固定網址規則：", e)
        return {}
    out, il = {}, {}
    for slug, dst in (("ulkelere-gore-sektorel-ihracat-rakamlari", out), ("il-bazinda-sektor-rakamlari", il)):
        for href in re.findall(r'href="([^"]*' + slug + r'\.xlsx?[^"]*)"', r.text):
            mm = re.search(r"/(\d{4})-(\d{2})-" + slug, href)
            if mm:
                url = href if href.startswith("http") else "https://tim.org.tr" + ("" if href.startswith("/") else "/") + href
                dst[(int(mm.group(1)), int(mm.group(2)))] = url.replace("&amp;", "&")
    IL_LINKS.update(il)
    return out


IL_LINKS = {}


def download(url, tries=3):
    for i in range(tries):
        try:
            r = S.get(url, timeout=120)
            if r.status_code == 404:
                return None
            r.raise_for_status()
            if r.content[:2] != b"PK":
                raise RuntimeError("下載到的不是 Excel 檔（可能被網站擋了）")
            return r.content
        except Exception as e:  # noqa: BLE001
            print(f"  第 {i + 1} 次失敗：{e}", file=sys.stderr)
            time.sleep(8 * (i + 1))
    raise RuntimeError("下載一直失敗：" + url)


def ym_add(y, m, k):
    t = y * 12 + (m - 1) + k
    return t // 12, t % 12 + 1


def key(y, m):
    return f"{y}-{m:02d}"


# ---------- 存檔 ----------
def read_json(path, default):
    try:
        with open(path, encoding="utf-8") as fp:
            return json.load(fp)
    except Exception:  # noqa: BLE001
        return default


def write_health(note, full, ok=True, extra=None):
    path = os.path.join(OUT_DIR, "health.json")
    h = read_json(path, {"runs": []})
    run = {"t": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
           "trigger": os.environ.get("GITHUB_EVENT_NAME", "manual"), "full": full, "note": note, "ok": ok}
    if extra:
        run.update(extra)
    h["runs"] = ([run] + h.get("runs", []))[:20]
    with open(path, "w", encoding="utf-8") as fp:
        json.dump(h, fp, ensure_ascii=False, indent=1)


def detect_latest(links):
    """TİM 目前公布到哪個月。"""
    if links:
        return max(links)
    t = dt.date.today()
    y, m = ym_add(t.year, t.month, -1)
    for _ in range(4):
        r = S.head(FILE_URL.format(y=y, m=m), timeout=60, allow_redirects=True)
        if r.status_code == 200:
            return (y, m)
        y, m = ym_add(y, m, -1)
    raise RuntimeError("找不到 TİM 最新一個月的檔案")


