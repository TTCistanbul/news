#!/usr/bin/env python3
"""土耳其進口儀表板（docs/import.html）的資料抓取。

三個來源，全部自動：
  1. 土耳其貿易部（Ticaret Bakanlığı）每月外貿統計表（xlsx）——數字跟 news 首頁一樣（貿易部／TÜİK）
       02 每月進出口總額、04 進口前 20 大 HS 章、06 進口前 20 大來源國、10 依用途（BEC）分的進口
       「依營運地分省」的各省出口（依實際生產地）
  2. 聯合國 Comtrade（public preview，免金鑰）——土耳其申報的進口，所有國家 × HS 兩位碼，約晚 3–4 個月
  3. 土耳其出口商協會 TİM「İl Bazında Sektör」——各省 × 26 產業（依出口商公司登記地）

輸出（docs/import-data/，網頁直接讀）：
  ministry.json   貿易部：每月總額＋每個月的前 20 國／前 20 章／用途別＋各省
  comtrade.json   聯合國：近 26 個月，所有供應國 × HS 章
  tr_province.json  TİM：各省 × 產業
  meta.json / health.json   更新時間、最近幾次執行紀錄

每次執行都會檢查三個來源；沒有新東西只花幾十秒，有新月份才補抓。
"""
import datetime as dt
import io
import json
import os
import re
import sys
import time
import unicodedata
from urllib.parse import unquote, urljoin

import requests
from openpyxl import load_workbook

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tim_parse as TIM  # noqa: E402

OUT = "docs/import-data"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
S = requests.Session()
S.headers["User-Agent"] = UA
S.headers["Accept-Language"] = "tr-TR,tr;q=0.9,en;q=0.8"
TIM.S.headers.update(S.headers)

AY_SLUG = ["ocak", "subat", "mart", "nisan", "mayis", "haziran", "temmuz", "agustos", "eylul", "ekim", "kasim", "aralik"]
TB_BASE = "https://ticaret.gov.tr/istatistikler/bakanlik-istatistikleri/dis-ticaret-istatistikleri/"
TB_PROV = TB_BASE + "faaliyet-illerine-gore-istatistikler"
CT = "https://comtradeapi.un.org/public/v1"
CT_MONTHS = 26            # 聯合國資料保留幾個月（近 12 個月＋前一年同期＋一點緩衝）
CT_BUDGET = 40 * 60       # 聯合國每次最多花幾秒；沒抓完的下次接著抓（每抓完一個月就存檔）
TIM_FILES = 24            # TİM 省別檔抓最近幾份（每份含今年、去年同月 → 約 3 年）
fold = TIM.fold


def log(*a):
    print(*a, flush=True)


def read_json(name, default):
    try:
        with open(os.path.join(OUT, name), encoding="utf-8") as fp:
            return json.load(fp)
    except Exception:  # noqa: BLE001
        return default


def write_json(name, obj, pretty=False):
    with open(os.path.join(OUT, name), "w", encoding="utf-8") as fp:
        json.dump(obj, fp, ensure_ascii=False, **({"indent": 1} if pretty else {"separators": (",", ":")}))


def get(url, tries=3, binary=False, **kw):
    for i in range(tries):
        try:
            r = S.get(url, timeout=90, **kw)
            if r.status_code == 404:
                return None
            if r.status_code == 429:
                time.sleep(15 * (i + 1))
                continue
            r.raise_for_status()
            return r.content if binary else r
        except Exception as e:  # noqa: BLE001
            log(f"  第 {i + 1} 次失敗：{url}：{e}")
            time.sleep(5 * (i + 1))
    return None


def mkey(y, m):
    return f"{y}-{m:02d}"


def madd(k, n):
    y, m = int(k[:4]), int(k[5:])
    t = y * 12 + m - 1 + n
    return mkey(t // 12, t % 12 + 1)


# ======================================================================
# 1. 貿易部
# ======================================================================
def tb_links():
    """掃 12 個月份頁面＋分省頁，收集所有 xlsx 連結。"""
    links = set()
    pages = [f"{TB_BASE}{s}-ayi-dis-ticaret-istatistikleri/{s}-ayi-dis-ticaret-istatistik-tablolari" for s in AY_SLUG]
    pages.append(TB_PROV)
    for p in pages:
        r = get(p, tries=2)
        if r is None:
            continue
        for h in re.findall(r'href="([^"]+\.xlsx?)"', r.text, flags=re.I):
            links.add(urljoin(p, h.replace("&amp;", "&")))
        time.sleep(1)
    return sorted(links)


def kind_of(url):
    f = fold(unquote(url.rsplit("/", 1)[-1]))
    if "DOLARAYL" in f:
        return "monthly"
    if "FASIL" in f and "ITH" in f:
        return "chapters"
    if "ULKE" in f and "ITH" in f and "GRUP" not in f:
        return "countries"
    if "GEG" in f and "ITH" in f:
        return "bec"
    if "FAALIYET" in f and "IL" in f:
        return "prov"
    return None


def wb_rows(blob):
    wb = load_workbook(io.BytesIO(blob), data_only=True)
    ws = wb.worksheets[0]
    rows = [[c.value for c in r] for r in ws.iter_rows()]
    merged = [(m.min_row - 1, m.min_col - 1, m.max_col - 1) for m in ws.merged_cells.ranges]
    return rows, merged


def num(v):
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace("\xa0", "")
    if re.fullmatch(r"-?[\d.]+,\d+", s):          # 1.234,5
        s = s.replace(".", "").replace(",", ".")
    s = s.replace(",", "")
    try:
        return float(s)
    except ValueError:
        return None


def parse_monthly(blob):
    """02_Dolar_Aylık：年、月、出口、進口（百萬美元）。"""
    rows, _ = wb_rows(blob)
    hdr = next(i for i, r in enumerate(rows) if any(fold(x) == "YIL" for x in r) and any(fold(x) == "AY" for x in r))
    f = [fold(x) for x in rows[hdr]]
    cy, cm = f.index("YIL"), f.index("AY")
    ce = next(i for i, x in enumerate(f) if x.startswith("IHRACAT"))
    ci = next(i for i, x in enumerate(f) if x.startswith("ITHALAT"))
    out = {}
    for r in rows[hdr + 1:]:
        y, m = num(r[cy]) if cy < len(r) else None, num(r[cm]) if cm < len(r) else None
        e, i_ = num(r[ce]), num(r[ci])
        if y and m and e is not None and i_ is not None and 1 <= m <= 12:
            out[mkey(int(y), int(m))] = (round(e, 1), round(i_, 1))
    if not out:
        raise ValueError("每月總額表沒有讀到資料")
    return out


AY_FOLD = [fold(x) for x in ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]]


def group_cols(rows, merged):
    """找出「年份那一列」，回傳 (表頭列, {'year'|'ytd'|'m': (去年欄, 今年欄)}, 今年, 月)。"""
    for h, r in enumerate(rows[:12]):
        yrs = [(j, int(num(x))) for j, x in enumerate(r) if num(x) and 1990 < num(x) < 2100 and float(num(x)).is_integer()]
        if len(yrs) < 4 or h == 0:
            continue
        grp = [None] * len(r)
        top = rows[h - 1]
        for j, x in enumerate(top):
            if x:
                grp[j] = str(x)
        for (rr, a, b) in merged:
            if rr == h - 1 and a < len(top) and top[a]:
                for j in range(a, min(b + 1, len(grp))):
                    grp[j] = str(top[a])
        last = None                      # 沒合併儲存格就往右延伸
        for j in range(len(grp)):
            if grp[j]:
                last = grp[j]
            elif last and j > 0 and any(jj == j for jj, _ in yrs):
                grp[j] = last
        cols, cur_y, month = {}, max(y for _, y in yrs), None
        for name in dict.fromkeys(g for g in grp if g):
            g = fold(name)
            js = [(j, y) for j, y in yrs if grp[j] == name]
            ys = {y: j for j, y in js}
            if cur_y not in ys or cur_y - 1 not in ys:
                continue
            if "YILLIK" in g:
                cols["year"] = (ys[cur_y - 1], ys[cur_y])
            elif "OCAK" in g and len(g) > 4 and any(a in g[4:] for a in AY_FOLD):
                cols["ytd"] = (ys[cur_y - 1], ys[cur_y])
                month = month or next((k + 1 for k, a in enumerate(AY_FOLD) if g.endswith(a)), None)
            elif g in AY_FOLD:
                cols["m"] = (ys[cur_y - 1], ys[cur_y])
                month = AY_FOLD.index(g) + 1
        if "m" in cols:
            if "ytd" not in cols and month == 1:
                cols["ytd"] = cols["m"]
            return h, cols, cur_y, month
    raise ValueError("找不到年份表頭")


SKIP_ROWS = {"LISTETOPLAMI", "DIGER", "TOPLAM", "GENELTOPLAM", "DIGERLERI"}


def parse_group_table(blob, kind):
    """04 章、06 國、10 用途：回傳 (月份, [{label, code, m, mPrev, ytd, ytdPrev}])。"""
    rows, merged = wb_rows(blob)
    h, cols, y, m = group_cols(rows, merged)
    hdr = [fold(x) for x in rows[h]] + [fold(x) for x in rows[h - 1]]
    first_num = min(j for j, x in enumerate(rows[h]) if num(x) and 1990 < num(x) < 2100)
    kod = next((j for j, x in enumerate(rows[h]) if "KOD" in fold(x)), None)
    out = []
    for r in rows[h + 1:]:
        cells = r[:first_num]
        texts = [str(x).strip() for x in cells if x is not None and str(x).strip() and num(x) is None]
        nums_ = [x for x in cells if num(x) is not None]
        if not texts:
            continue
        label = texts[-1] if kind != "chapters" else max(texts, key=len)
        if fold(label) in SKIP_ROWS or fold(label).startswith("TOPLAM"):
            continue
        code = None
        if kind == "chapters":
            v = num(r[kod]) if kod is not None and kod < len(r) else None
            if v is not None and 1 <= v <= 99 and float(v).is_integer():
                code = str(int(v))
            m_ = re.match(r"^\s*(\d{1,2})\b", label)
            if not code and m_:
                code = m_.group(1)
            if not code:
                continue
        rec = {"tr": label}
        if code:
            rec["code"] = code
        ok = False
        for k, (cp, cn) in cols.items():
            a, b = num(r[cp]) if cp < len(r) else None, num(r[cn]) if cn < len(r) else None
            if k == "year":
                continue
            key_ = "m" if k == "m" else "ytd"
            rec[key_] = round(b or 0, 1)
            rec[key_ + "Prev"] = round(a or 0, 1)
            ok = ok or (b is not None)
        if ok:
            out.append(rec)
    if not out:
        raise ValueError(f"{kind} 表沒有讀到資料")
    return mkey(y, m), out


BEC_ZH = [("HAMMADDE", "中間財（原料、零組件）"), ("ARA", "中間財（原料、零組件）"), ("YATIRIM", "資本財（機器設備）"), ("SERMAYE", "資本財（機器設備）"), ("TUKETIM", "消費財")]


def parse_prov(blob):
    """依營運地分省的出口（美元）。表頭每格是「2025 OCAK-KASIM」這種，年份和期間在同一格。"""
    rows, _ = wb_rows(blob)
    h = next(i for i, r in enumerate(rows[:12]) if any(fold(x).startswith("ILADI") or fold(x) == "IL" for x in r))
    hdr = rows[h]
    cols = {}
    y_max, month = 0, None
    for j, x in enumerate(hdr):
        t = str(x or "")
        ym = re.search(r"(\d{4})", t)
        if not ym:
            continue
        y = int(ym.group(1))
        rest = fold(t.replace(ym.group(1), ""))
        if not rest:
            kind = "year"
        elif rest.startswith("OCAK") and len(rest) > 4:
            kind = "ytd"
            month = month or next((k + 1 for k, a in enumerate(AY_FOLD) if rest.endswith(a)), None)
        elif rest in AY_FOLD:
            kind = "m"
            month = AY_FOLD.index(rest) + 1
        else:
            continue
        cols.setdefault(kind, {})[y] = j
        y_max = max(y_max, y)
    if "m" not in cols and "ytd" in cols and month == 1:
        cols["m"] = cols["ytd"]
    ci = next(j for j, x in enumerate(hdr) if fold(x).startswith("ILADI") or fold(x) == "IL")
    out = []
    for r in rows[h + 1:]:
        if ci >= len(r) or not r[ci] or fold(r[ci]) in SKIP_ROWS:
            continue
        rec = {"tr": str(r[ci]).strip()}
        for k in ("m", "ytd"):
            c = cols.get(k, {})
            if y_max in c and y_max - 1 in c:
                rec[k] = round((num(r[c[y_max]]) or 0) / 1e6, 1)      # 美元 → 百萬美元
                rec[k + "Prev"] = round((num(r[c[y_max - 1]]) or 0) / 1e6, 1)
        if "m" in rec or "ytd" in rec:
            out.append(rec)
    if not out or not month:
        raise ValueError("分省表沒有讀到資料")
    return mkey(y_max, month), out


def update_ministry(problems):
    old = read_json("ministry.json", {})
    snaps, prov = old.get("snaps", {}), old.get("prov", {})
    months, imp, exp = old.get("months", []), old.get("imp", []), old.get("exp", [])
    links = tb_links()
    log(f"貿易部：找到 {len(links)} 個 xlsx")
    got = {}
    for u in links:
        k = kind_of(u)
        if not k:
            continue
        blob = get(u, binary=True)
        time.sleep(1)
        if not blob or blob[:2] != b"PK":
            problems.append("貿易部檔案下載失敗：" + unquote(u.rsplit("/", 1)[-1]))
            continue
        try:
            if k == "monthly":
                got.setdefault("monthly", {}).update(parse_monthly(blob))
            elif k == "prov":
                mk, rows = parse_prov(blob)
                prov[mk] = rows
            else:
                mk, rows = parse_group_table(blob, k)
                if k == "countries":
                    for r_ in rows:
                        c = TIM.country_of(r_["tr"])
                        r_["zh"] = c[1] if c else r_["tr"]
                if k == "bec":
                    for r_ in rows:
                        f = fold(r_["tr"])
                        r_["zh"] = next((z for kw, z in BEC_ZH if f.startswith(kw)), r_["tr"])
                snaps.setdefault(mk, {})[k] = rows
        except Exception as e:  # noqa: BLE001
            problems.append(f"貿易部 {unquote(u.rsplit('/', 1)[-1])} 讀不懂：{e}")
    if got.get("monthly"):
        mm = dict(zip(months, zip(exp, imp)))
        mm.update(got["monthly"])
        months = sorted(mm)
        exp = [mm[k][0] for k in months]
        imp = [mm[k][1] for k in months]
    # 只留三張表都有的月份
    snaps = {k: v for k, v in snaps.items() if all(x in v for x in ("chapters", "countries"))}
    if not months:
        raise RuntimeError("貿易部每月總額一筆都沒抓到")
    data = {"updated": now_iso(), "source": "T.C. Ticaret Bakanlığı 外貿統計表（TB & TÜİK）", "unit": "百萬美元",
            "months": months, "imp": imp, "exp": exp, "snaps": dict(sorted(snaps.items())), "prov": dict(sorted(prov.items()))}
    changed = {k: data[k] for k in ("months", "imp", "snaps", "prov")} != {k: old.get(k) for k in ("months", "imp", "snaps", "prov")}
    if changed:
        write_json("ministry.json", data)
    return changed, months[-1]


# ======================================================================
# 2. 聯合國 Comtrade
# ======================================================================
CHAPTERS = [f"{i:02d}" for i in range(1, 98) if i != 77]
WORLD = "0"
# 聯合國國家代碼（M49）→ 中文；沒列到的用聯合國的英文名
M49_ZH = {
    "4": "阿富汗", "8": "阿爾巴尼亞", "12": "阿爾及利亞", "24": "安哥拉", "31": "亞塞拜然", "32": "阿根廷", "36": "澳洲", "40": "奧地利",
    "48": "巴林", "50": "孟加拉", "51": "亞美尼亞", "56": "比利時", "70": "波士尼亞", "76": "巴西", "100": "保加利亞", "104": "緬甸",
    "112": "白俄羅斯", "116": "柬埔寨", "120": "喀麥隆", "124": "加拿大", "144": "斯里蘭卡", "152": "智利", "156": "中國大陸",
    "170": "哥倫比亞", "191": "克羅埃西亞", "196": "賽普勒斯", "203": "捷克", "208": "丹麥", "218": "厄瓜多", "231": "衣索比亞",
    "233": "愛沙尼亞", "246": "芬蘭", "251": "法國", "268": "喬治亞", "275": "巴勒斯坦", "276": "德國", "288": "迦納", "300": "希臘",
    "344": "香港", "348": "匈牙利", "352": "冰島", "360": "印尼", "364": "伊朗", "368": "伊拉克", "372": "愛爾蘭", "376": "以色列",
    "380": "義大利", "381": "義大利", "384": "象牙海岸", "392": "日本", "398": "哈薩克", "400": "約旦", "404": "肯亞", "410": "南韓", "414": "科威特",
    "417": "吉爾吉斯", "422": "黎巴嫩", "428": "拉脫維亞", "434": "利比亞", "440": "立陶宛", "442": "盧森堡", "458": "馬來西亞",
    "470": "馬爾他", "484": "墨西哥", "490": "台灣", "498": "摩爾多瓦", "499": "蒙特內哥羅", "504": "摩洛哥", "512": "阿曼",
    "528": "荷蘭", "554": "紐西蘭", "566": "奈及利亞", "579": "挪威", "586": "巴基斯坦", "591": "巴拿馬", "604": "祕魯",
    "608": "菲律賓", "616": "波蘭", "620": "葡萄牙", "634": "卡達", "642": "羅馬尼亞", "643": "俄羅斯", "682": "沙烏地阿拉伯",
    "686": "塞內加爾", "688": "塞爾維亞", "699": "印度", "702": "新加坡", "703": "斯洛伐克", "704": "越南", "705": "斯洛維尼亞",
    "710": "南非", "724": "西班牙", "729": "蘇丹", "752": "瑞典", "757": "瑞士", "760": "敘利亞", "762": "塔吉克", "764": "泰國",
    "784": "阿聯", "788": "突尼西亞", "795": "土庫曼", "800": "烏干達", "804": "烏克蘭", "807": "北馬其頓", "818": "埃及",
    "826": "英國", "834": "坦尚尼亞", "842": "美國", "858": "烏拉圭", "860": "烏茲別克", "862": "委內瑞拉", "887": "葉門",
    "894": "尚比亞", "496": "蒙古", "531": "古拉索", "92": "英屬維京群島", "136": "開曼群島",
    "214": "多明尼加", "320": "瓜地馬拉", "340": "宏都拉斯", "188": "哥斯大黎加", "600": "巴拉圭", "68": "玻利維亞",
    "450": "馬達加斯加", "480": "模里西斯", "508": "莫三比克", "516": "納米比亞", "716": "辛巴威",
    "418": "寮國", "96": "汶萊", "462": "馬爾地夫", "524": "尼泊爾", "64": "不丹", "626": "東帝汶", "408": "北韓",
    "446": "澳門", "20": "安道爾", "438": "列支敦斯登", "492": "摩納哥", "674": "聖馬利諾", "292": "直布羅陀", "234": "法羅群島",
    "304": "格陵蘭", "60": "百慕達", "84": "貝里斯", "44": "巴哈馬", "52": "巴貝多", "388": "牙買加", "780": "千里達及托巴哥",
    "328": "蓋亞那", "740": "蘇利南", "332": "海地", "192": "古巴", "558": "尼加拉瓜", "222": "薩爾瓦多",
    "706": "索馬利亞", "262": "吉布地", "232": "厄利垂亞", "646": "盧安達", "108": "蒲隆地", "204": "貝南", "768": "多哥",
    "324": "幾內亞", "624": "幾內亞比索", "226": "赤道幾內亞", "270": "甘比亞", "694": "獅子山", "430": "賴比瑞亞", "466": "馬利",
    "562": "尼日", "148": "查德", "854": "布吉納法索", "478": "茅利塔尼亞", "266": "加彭", "178": "剛果共和國",
    "180": "剛果民主共和國", "140": "中非共和國", "454": "馬拉威", "690": "塞席爾", "174": "葛摩", "132": "維德角",
    "72": "波札那", "426": "賴索托", "748": "史瓦帝尼", "728": "南蘇丹", "598": "巴布亞紐幾內亞", "242": "斐濟",
    "540": "新喀里多尼亞", "258": "法屬玻里尼西亞", "882": "薩摩亞", "776": "東加", "548": "萬那杜", "90": "索羅門群島",
    "899": "其他未列明地區", "838": "自由區", "839": "特殊類別（未列明）", "837": "船舶燃料等", "697": "歐洲其他（未列明）",
}


class CtQuota(Exception):
    pass


def ct_get(path, params, tries=4):
    for i in range(tries):
        try:
            r = S.get(CT + path, params=params, timeout=120)
            if r.status_code in (403, 429) and "quota" in r.text.lower():
                raise CtQuota("聯合國今天的查詢額度用完了")
            if r.status_code == 429:
                time.sleep(20 * (i + 1))
                continue
            r.raise_for_status()
            return r.json()
        except CtQuota:
            raise
        except Exception as e:  # noqa: BLE001
            log(f"  聯合國第 {i + 1} 次失敗：{e}")
            time.sleep(6 * (i + 1))
    return None


BASE_Q = {"reporterCode": "792", "flowCode": "M", "customsCode": "C00", "motCode": "0"}


def ct_has(month):
    j = ct_get("/preview/C/M/HS", dict(BASE_Q, period=month.replace("-", ""), cmdCode="TOTAL", partnerCode="0"))
    time.sleep(1.2)
    return bool(j and j.get("data"))


def ct_month(month):
    """抓一個月：所有供應國 × 97 章。一次查幾個章（每次最多 500 筆，超過就拆小）。"""
    out = {}
    todo = [CHAPTERS[i:i + 4] for i in range(0, len(CHAPTERS), 4)]
    while todo:
        grp = todo.pop(0)
        j = ct_get("/preview/C/M/HS", dict(BASE_Q, period=month.replace("-", ""), cmdCode=",".join(grp)))
        time.sleep(1.2)
        if j is None:
            raise RuntimeError(f"聯合國 {month} 第 {grp} 章抓不到")
        data = j.get("data") or []
        if (j.get("count") or len(data)) >= 500 and len(grp) > 1:      # 被截斷 → 拆開重查
            h = len(grp) // 2
            todo[:0] = [grp[:h], grp[h:]]
            continue
        for d in data:
            if d.get("partner2Code") not in (0, None) or str(d.get("customsCode", "C00")) != "C00":
                continue
            p, c = str(d.get("partnerCode")), str(d.get("cmdCode")).lstrip("0")
            v = float(d.get("primaryValue") or 0) / 1e6
            if v:
                out.setdefault(p, {})
                out[p][c] = round(out[p].get(c, 0) + v, 3)
    if WORLD not in out:
        raise RuntimeError(f"聯合國 {month} 沒有「全世界」合計")
    return out


def ct_names():
    try:
        r = S.get("https://comtradeapi.un.org/files/v1/app/reference/partnerAreas.json", timeout=60)
        return {str(x["id"]): x.get("text", "") for x in r.json().get("results", [])}
    except Exception:  # noqa: BLE001
        return {}


def update_comtrade(problems, force_full=False):
    old = {} if force_full else read_json("comtrade.json", {})
    v = dict(old.get("v", {}))
    # 最新有資料的月份：從上個月往回找
    t = dt.date.today()
    cand = [madd(mkey(t.year, t.month), -k) for k in range(1, 10)]
    try:
        latest = next((m for m in cand if ct_has(m)), None)
    except CtQuota:
        problems.append("聯合國今天的查詢額度用完了，明天排程會接著抓")
        return False, max(old["months"]) if old.get("months") else None
    if not latest:
        problems.append("聯合國：最近 9 個月都查不到土耳其的資料")
        return False, old.get("months", [None])[-1] if old.get("months") else None
    want = [madd(latest, -k) for k in range(CT_MONTHS - 1, -1, -1)]
    need = [m for m in want if m not in v] + [m for m in want[-2:] if m in v]     # 缺的＋最近兩個月（會修正）
    need = [m for m in want[::-1] if m in need]          # 新的月份先抓
    log(f"聯合國：最新 {latest}，要抓 {len(need)} 個月")
    names = ct_names()
    t0, changed, left = time.time(), False, []

    def save():
        vv = {m: v[m] for m in want if m in v}
        codes = sorted({p for m in vv for p in vv[m] if p != WORLD}, key=lambda c: int(c) if c.isdigit() else 9999)
        write_json("comtrade.json", {
            "updated": now_iso(), "source": "UN Comtrade（土耳其申報，HS 兩位碼，CIF 美元）", "unit": "百萬美元",
            "months": sorted(vv), "partners": [{"code": c, "zh": M49_ZH.get(c) or names.get(c) or c} for c in codes],
            "chapters": [{"code": c.lstrip("0")} for c in CHAPTERS], "v": vv})

    quota = False
    for m in need:
        if quota or time.time() - t0 > CT_BUDGET:
            left.append(m)
            continue
        if m not in want[-2:] and not ct_has(m):
            continue
        try:
            nv = ct_month(m)
            if v.get(m) != nv:
                v[m] = nv
                changed = True
                save()                      # 每抓完一個月就存，中途被停也不會白抓
            log(f"  {m}：{len(nv)} 個供應國（已用 {int(time.time() - t0)} 秒）")
        except CtQuota:
            quota = True
            left.append(m)
        except Exception as e:  # noqa: BLE001
            problems.append(str(e))
    if left:
        problems.append(f"聯合國還有 {len(left)} 個月沒抓（{'今天的查詢額度用完了' if quota else f'每次最多抓 {CT_BUDGET // 60} 分鐘'}），下次排程會接著抓")
    if not any(m in v for m in want):
        return False, None
    return changed, max(m for m in want if m in v)


# ======================================================================
# 3. TİM 各省 × 產業
# ======================================================================
def update_tim(problems):
    old = read_json("tr_province.json", {})
    pv = {k: dict(x) for k, x in (old.get("v") or {}).items()}
    pmeta = {c["key"]: (c["key"], c["zh"], c["tr"], "") for c in old.get("provinces", [])}
    TIM.list_links()                 # 順便把省別檔連結放進 TIM.IL_LINKS
    links = dict(TIM.IL_LINKS)
    if not links:
        problems.append("TİM 網頁讀不到省別檔連結")
        return False, old.get("months", [None])[-1] if old.get("months") else None
    latest = max(links)
    have_latest = mkey(*latest) in pv and bool(old)
    files = sorted(links)[-TIM_FILES:] if not old else ([latest] if not have_latest else [])
    for (y, m) in files:
        blob = TIM.download(links[(y, m)])
        time.sleep(1.5)
        if not blob:
            problems.append(f"TİM {mkey(y, m)} 省別檔下載失敗")
            continue
        try:
            q = TIM.parse_file(blob, y, m, kind="il")
            pv[mkey(y - 1, m)] = q["prev"]
            pv[mkey(y, m)] = q["cur"]
            pmeta.update(q["meta"])
        except Exception as e:  # noqa: BLE001
            problems.append(f"TİM {mkey(y, m)} 省別檔讀不懂：{e}")
    if not files:
        return False, max(pv) if pv else None
    months = sorted(pv)
    used = sorted({k for mk in months for k in pv[mk]})
    data = {"updated": now_iso(), "unit": "百萬美元",
            "note": "按出口商的公司登記地（kanuni merkez）分省；總公司在伊斯坦堡的大企業會讓伊斯坦堡的數字偏高。",
            "months": months, "sectors": [{"zh": zh, "tr": tr} for zh, tr, _ in TIM.SECTORS],
            "provinces": [{"key": k, "zh": pmeta[k][1], "tr": pmeta[k][2]} for k in used if k in pmeta],
            "v": {mk: {k: [round(x, 3) for x in a] for k, a in pv[mk].items() if any(abs(x) >= 0.0005 for x in a)} for mk in months}}
    write_json("tr_province.json", data)
    return True, months[-1]



# ======================================================================
# 4. 台灣 ↔ 土耳其經貿解析（借用「台灣出口」儀表板雲端抓好的財政部、聯合國、IMF、匯率、WTO 關稅資料）
# ======================================================================
BOOTH = "https://raw.githubusercontent.com/taitraAAH09-sudo/booth/main/exportdata/"
CONTINENTS = ["亞洲", "中東", "歐洲", "北美洲", "中美洲", "南美洲", "大洋洲", "非洲"]
TR_TARIFF_BUILTIN = [34, 48.3, 9.5, 2.1, 6.2, 6.9, 22.6, 49.4, 18.6, 5.9, 6.6, 7.6, 9.9]


def update_tw_market(problems):
    ex = S.get(BOOTH + "export_data.json", timeout=180).json()
    mk = {}
    try:
        mk = S.get(BOOTH + "markets.json", timeout=60).json()
    except Exception as e:  # noqa: BLE001
        problems.append(f"經貿解析：markets.json 讀不到（{e}）")
    tar = {}
    try:
        tar = S.get(BOOTH + "tariffs.json", timeout=60).json()
    except Exception:  # noqa: BLE001
        pass
    # 台灣各出口市場（跟原版一樣：洲別標題不算，「其他地區」算一個）
    names = ex["countries"]["names"]
    keep = []
    for i, n in enumerate(names):
        if i == 0 or n == "總計" or n in CONTINENTS:
            continue
        keep.append(i)
    vals = ex["countries"]["values"]
    c1 = ex["cross"]
    xi = c1["countries"].index("土耳其")
    out = {
        "updated": ex.get("updated"), "months": ex["months"],
        "total": [row[0] for row in ex["goods"]["values"]],
        "markets": [names[i] for i in keep],
        "mv": [[round(row[i] or 0, 2) for i in keep] for row in vals],
        "goods": c1["goods"], "gv": c1["values"][xi],
    }
    if (mk.get("imports") or {}).get("values", {}).get("土耳其"):
        out["imports"] = {"months": mk["imports"]["months"], "values": mk["imports"]["values"]["土耳其"]}
    for k in ("comtrade", "macro", "fx"):
        if (mk.get(k) or {}).get("土耳其"):
            out[k] = mk[k]["土耳其"]
    r = (tar.get("rates") or {}).get("TR")
    out["tariff"] = {"rates": r if isinstance(r, list) and len(r) == 13 else TR_TARIFF_BUILTIN, "avg": 7.0,
                     "checked": (tar.get("checked") or "")[:10] or None}
    old = read_json("tw_market.json", {})
    changed = {k: v for k, v in old.items()} != out
    if changed:
        write_json("tw_market.json", out)
    return changed, out["months"][-1]

# ======================================================================
def now_iso():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def health(note, ok=True, extra=None):
    h = read_json("health.json", {"runs": []})
    run = {"t": now_iso(), "trigger": os.environ.get("GITHUB_EVENT_NAME", "manual"), "note": note, "ok": ok}
    if extra:
        run.update(extra)
    h["runs"] = ([run] + h.get("runs", []))[:20]
    write_json("health.json", h, pretty=True)


def main():
    os.makedirs(OUT, exist_ok=True)
    problems, notes, last = [], [], {}
    for name, fn in (("貿易部", update_ministry), ("TİM", update_tim), ("台土經貿解析", update_tw_market), ("聯合國", lambda p: update_comtrade(p, bool(os.environ.get("FULL"))))):
        try:
            changed, latest = fn(problems)
            last[name] = latest
            notes.append(f"{name}{'更新' if changed else '沒變'}（到 {latest}）")
        except CtQuota:
                        notes.append(f"聯合國沒變（到 {(read_json('comtrade.json', {}).get('months') or ['?'])[-1]}）")
        except Exception as e:  # noqa: BLE001
            problems.append(f"{name}失敗：{e}")
            notes.append(f"{name}失敗")
            log(f"{name} 失敗：{e!r}")
    meta = read_json("meta.json", {})
    meta.update({"updated": now_iso(), "ministry": last.get("貿易部") or meta.get("ministry"),
                 "comtrade": last.get("聯合國") or meta.get("comtrade"), "tim": last.get("TİM") or meta.get("tim")})
    write_json("meta.json", meta, pretty=True)
    bad = sum("失敗" in n for n in notes if not n.startswith("台土"))
    health("；".join(notes), ok=bad < 3, extra={"problems": problems[:30]} if problems else None)
    log("；".join(notes))
    for p in problems:
        log("  ⚠", p)
    if bad == 3:
        sys.exit(1)


if __name__ == "__main__":
    main()
