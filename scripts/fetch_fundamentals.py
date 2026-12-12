#!/usr/bin/env python3
"""Preços-alvo dos analistas e indicadores fundamentais das ações do S&P 500 e Nasdaq 100.

Grava data/universe.json (lista de ações) e data/fundamentals.json.
Só usa a biblioteca padrão do Python.

- Lista de ações: tabelas "constituents" da Wikipedia. Se falhar, usa o último data/universe.json.
- Dados: API quoteSummary da Yahoo Finance (precisa de cookie + "crumb", obtidos automaticamente).
Se menos de metade das ações tiver dados, termina com erro e NÃO substitui o ficheiro anterior.
"""
import concurrent.futures as cf
import datetime as dt
import http.cookiejar
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
UNIV = os.path.join(ROOT, "data", "universe.json")
OUT = os.path.join(ROOT, "data", "fundamentals.json")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"

jar = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
opener.addheaders = [("User-Agent", UA), ("Accept", "*/*"), ("Accept-Language", "en-US,en;q=0.9")]


def get(url, timeout=30):
    with opener.open(url, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


# ---------- Lista de ações (Wikipedia) ----------
class TablesParser(HTMLParser):
    """Extrai todas as tabelas de topo da página: id, classes e linhas (texto das células)."""

    def __init__(self):
        super().__init__()
        self.tables, self.cur, self.depth = [], None, 0
        self.row, self.cell = None, None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            if self.cur is not None:
                self.depth += 1
            else:
                a = dict(attrs)
                self.cur, self.depth = {"id": a.get("id") or "", "cls": a.get("class") or "", "rows": []}, 0
            return
        if self.cur is None or self.depth:
            return
        if tag == "tr":
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []
        elif tag in ("sup", "style") and self.cell is not None:
            self.cell.append("\x00")  # marca para ignorar notas de rodapé [1]

    def handle_endtag(self, tag):
        if self.cur is None:
            return
        if tag == "table":
            if self.depth == 0:
                self.tables.append(self.cur)
                self.cur = None
            else:
                self.depth -= 1
        elif self.depth:
            return
        elif tag in ("td", "th") and self.cell is not None and self.row is not None:
            txt = "".join(self.cell).split("\x00")[0]
            self.row.append(" ".join(txt.split()))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            if self.row:
                self.cur["rows"].append(self.row)
            self.row = None

    def handle_data(self, data):
        if self.cur is not None and self.cell is not None and not self.depth:
            self.cell.append(data)


def wiki_table(page, min_rows):
    """Devolve {ticker: {n, sec}} da tabela de componentes de uma página da Wikipedia.
    Escolhe a tabela com id "constituents" ou, se não existir, a maior tabela com uma coluna de tickers."""
    p = TablesParser()
    p.feed(get("https://en.wikipedia.org/wiki/" + page))

    def ticker_col(head):
        for i, h in enumerate(head):
            if h in ("symbol", "ticker", "ticker symbol") or h.startswith("ticker") or h.startswith("symbol"):
                return i
        return None

    cands = []
    for t in p.tables:
        for hi, row in enumerate(t["rows"][:3]):
            head = [h.lower() for h in row]
            ci = ticker_col(head)
            if ci is not None:
                body = t["rows"][hi + 1:]
                cands.append(((t["id"] == "constituents", len(body)), body, head, ci))
                break
    if not cands:
        resumo = [" | ".join(t["rows"][0])[:80] for t in p.tables if t["rows"]][:12]
        raise RuntimeError(f"nenhuma tabela com coluna de tickers em {page}. Cabeçalhos encontrados: {resumo}")
    cands.sort(key=lambda c: c[0], reverse=True)
    _, body, head, ci_sym = cands[0]

    def col(*names):
        for i, h in enumerate(head):
            if any(n in h for n in names):
                return i
        return None

    ci_name, ci_sec = col("security", "company"), col("gics sector", "sector", "industry")
    out = {}
    for r in body:
        if len(r) <= ci_sym:
            continue
        sym = r[ci_sym].strip().upper().replace(".", "-")
        if not sym or len(sym) > 8 or not sym.replace("-", "").isalnum():
            continue
        out[sym] = {
            "n": r[ci_name] if ci_name is not None and ci_name < len(r) else sym,
            "sec": r[ci_sec] if ci_sec is not None and ci_sec < len(r) else "",
        }
    if len(out) < min_rows:
        raise RuntimeError(f"{page}: só {len(out)} tickers lidos (cabeçalho: {head})")
    return out


def nasdaq_official():
    """Lista oficial do Nasdaq-100 na API pública da Nasdaq (sem setor)."""
    req = urllib.request.Request("https://api.nasdaq.com/api/quote/list-type/nasdaq100",
                                 headers={"User-Agent": UA, "Accept": "application/json, text/plain, */*",
                                          "Origin": "https://www.nasdaq.com", "Referer": "https://www.nasdaq.com/"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.loads(r.read().decode("utf-8"))

    def find_rows(o):  # procura a primeira lista de objetos com "symbol"
        if isinstance(o, list) and o and isinstance(o[0], dict) and "symbol" in o[0]:
            return o
        if isinstance(o, dict):
            for v in o.values():
                f = find_rows(v)
                if f:
                    return f
        if isinstance(o, list):
            for v in o:
                f = find_rows(v)
                if f:
                    return f
        return None

    rows = find_rows(data) or []
    out = {}
    for r in rows:
        sym = str(r.get("symbol", "")).strip().upper().replace(".", "-")
        if sym:
            name = str(r.get("companyName") or r.get("name") or sym)
            for suf in (" Class A Common Stock", " Class C Capital Stock", " Common Stock", " Ordinary Shares", " American Depositary Shares"):
                name = name.replace(suf, "")
            out[sym] = {"n": name.strip(), "sec": ""}
    if len(out) < 80:
        raise RuntimeError(f"API da Nasdaq: só {len(out)} ações")
    return out


ICB_TO_GICS = {
    "Technology": "Information Technology", "Telecommunications": "Communication Services",
    "Basic Materials": "Materials", "Health Care": "Health Care", "Financials": "Financials",
    "Industrials": "Industrials", "Consumer Discretionary": "Consumer Discretionary",
    "Consumer Staples": "Consumer Staples", "Energy": "Energy", "Utilities": "Utilities", "Real Estate": "Real Estate",
}


def load_universe():
    prev = {}
    if os.path.exists(UNIV):
        with open(UNIV, encoding="utf-8") as f:
            prev = json.load(f)
    try:
        spx = wiki_table("List_of_S%26P_500_companies", 400)
    except Exception as e:
        print("Aviso: S&P 500 da Wikipedia falhou:", e)
        if prev:
            print("A usar a lista anterior (data/universe.json).")
            return prev
        raise
    ndx = {}
    for nome, fn in (("API da Nasdaq", nasdaq_official), ("Wikipedia", lambda: wiki_table("Nasdaq-100", 80))):
        try:
            ndx = fn()
            print(f"Nasdaq-100 via {nome}: {len(ndx)} ações")
            break
        except Exception as e:
            print(f"Aviso: Nasdaq-100 via {nome} falhou:", e)
    if not ndx:
        # mantém as ações do Nasdaq da lista anterior, se houver; senão continua só com o S&P 500
        ndx = {k: v for k, v in prev.items() if "NDX" in v.get("idx", [])}
    uni = {}
    for sym, v in spx.items():
        uni[sym] = {**v, "idx": ["SPX"]}
    for sym, v in ndx.items():
        v = {"n": v.get("n", sym), "sec": v.get("sec", "")}
        if sym in uni:
            uni[sym]["idx"].append("NDX")
        else:
            # o Nasdaq na Wikipedia usa a classificação ICB; converter para os nomes GICS do S&P 500
            v["sec"] = ICB_TO_GICS.get(v["sec"], v["sec"])
            uni[sym] = {**v, "idx": ["NDX"]}
    os.makedirs(os.path.dirname(UNIV), exist_ok=True)
    with open(UNIV, "w", encoding="utf-8") as f:
        json.dump(uni, f, ensure_ascii=False, separators=(",", ":"))
    print(f"Lista: {len(spx)} S&P 500, {len(ndx)} Nasdaq 100, {len(uni)} únicas")
    return uni


# ---------- Yahoo quoteSummary ----------
_crumb = {"v": None}
_lock = threading.Lock()


def refresh_crumb():
    with _lock:
        try:
            get("https://fc.yahoo.com", timeout=15)  # só serve para receber o cookie (dá 404)
        except Exception:
            pass
        c = get("https://query2.finance.yahoo.com/v1/test/getcrumb", timeout=15).strip()
        if not c or "<" in c or " " in c:
            raise RuntimeError("não consegui obter o crumb da Yahoo")
        _crumb["v"] = c


def raw(d, *keys):
    for k in keys:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    if isinstance(d, dict):
        d = d.get("raw")
    return d if isinstance(d, (int, float)) else None


MODULES = "price,financialData,defaultKeyStatistics,summaryDetail,earningsTrend,assetProfile"
YAHOO_TO_GICS = {
    "Technology": "Information Technology", "Communication Services": "Communication Services",
    "Consumer Cyclical": "Consumer Discretionary", "Consumer Defensive": "Consumer Staples", "Healthcare": "Health Care",
    "Financial Services": "Financials", "Industrials": "Industrials", "Energy": "Energy", "Utilities": "Utilities",
    "Real Estate": "Real Estate", "Basic Materials": "Materials",
}


def fetch_one(sym):
    time.sleep(0.4)  # ritmo moderado para não provocar bloqueios (429)
    for attempt in range(3):
        try:
            url = (f"https://query2.finance.yahoo.com/v10/finance/quoteSummary/{urllib.parse.quote(sym)}"
                   f"?modules={MODULES}&crumb={urllib.parse.quote(_crumb['v'])}")
            res = json.loads(get(url))["quoteSummary"]["result"][0]
            break
        except urllib.error.HTTPError as e:
            if e.code in (401, 403) and attempt == 0:
                refresh_crumb()
                continue
            if e.code == 404:
                return None
            time.sleep((8 if e.code == 429 else 1.5) * (attempt + 1))
        except Exception:
            time.sleep(1.5 * (attempt + 1))
    else:
        return None

    fd, sd, ks, pr = res.get("financialData", {}), res.get("summaryDetail", {}), res.get("defaultKeyStatistics", {}), res.get("price", {})
    p = raw(fd, "currentPrice") or raw(pr, "regularMarketPrice")
    mc = raw(pr, "marketCap") or raw(sd, "marketCap")
    fcf, debt, cash, ebitda = raw(fd, "freeCashflow"), raw(fd, "totalDebt"), raw(fd, "totalCash"), raw(fd, "ebitda")
    # revisão do EPS esperado para o próximo ano (agora vs há 90 dias)
    rev = None
    trend = {t.get("period"): t for t in (res.get("earningsTrend", {}) or {}).get("trend", []) or []}
    for period in ("+1y", "0y"):
        t = trend.get(period)
        if t:
            cur, ago = raw(t, "epsTrend", "current"), raw(t, "epsTrend", "90daysAgo")
            if cur is not None and ago:
                rev = cur / ago - 1 if ago > 0 else None
                break

    def r(v, n=4):
        return None if v is None else round(v, n)

    ysec = (res.get("assetProfile") or {}).get("sector")
    return {
        "ysec": YAHOO_TO_GICS.get(ysec, ysec),
        "p": r(p, 2),
        "cur": pr.get("currency"),
        "t": r(raw(fd, "targetMeanPrice"), 2),
        "th": r(raw(fd, "targetHighPrice"), 2),
        "tl": r(raw(fd, "targetLowPrice"), 2),
        "na": raw(fd, "numberOfAnalystOpinions"),
        "rm": r(raw(fd, "recommendationMean"), 2),
        "mc": mc,
        "fpe": r(raw(sd, "forwardPE") or raw(ks, "forwardPE"), 2),
        "fcfy": r(fcf / mc) if fcf is not None and mc else None,
        # dívida líquida / EBITDA (negativo = mais caixa do que dívida)
        "nde": r(((debt or 0) - (cash or 0)) / ebitda, 2) if ebitda and ebitda > 0 and debt is not None else None,
        "rg": r(raw(fd, "revenueGrowth")),
        "eg": r(raw(fd, "earningsGrowth")),
        "pm": r(raw(fd, "profitMargins")),
        "h52": r(raw(sd, "fiftyTwoWeekHigh"), 2),
        "rev": r(rev),
    }


def main():
    uni = load_universe()
    refresh_crumb()
    syms = sorted(uni)
    # teste rápido: se a Yahoo estiver a bloquear este servidor, desistir já em vez de gastar 20 minutos
    probe = [s for s in ("AAPL", "MSFT", "JNJ", "XOM", "JPM") if s in uni] or syms[:5]
    if not any(fetch_one(s) for s in probe):
        print("ERRO: a Yahoo está a recusar os pedidos deste servidor (provavelmente erro 429).")
        print("Alternativa: corre `python scripts/fetch_fundamentals.py` no teu computador e faz commit de data/.")
        sys.exit(1)
    stocks, done = [], 0
    with cf.ThreadPoolExecutor(max_workers=2) as ex:
        for sym, d in zip(syms, ex.map(fetch_one, syms)):
            done += 1
            if d and d.get("p"):
                ysec = d.pop("ysec", None)
                row = {"s": sym, **uni[sym], **d}
                if not row.get("sec") and ysec:
                    row["sec"] = ysec  # ações só do Nasdaq: setor vindo da Yahoo
                stocks.append(row)
            if done % 100 == 0:
                print(f"  {done}/{len(syms)}")
    ok = len(stocks)
    print(f"Com dados: {ok}/{len(syms)}")
    if ok < len(syms) * 0.5:
        print("ERRO: demasiadas falhas, ficheiro anterior mantido.")
        sys.exit(1)
    out = {"updated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "source": "Yahoo Finance (consenso de analistas) / Wikipedia (composição dos índices)",
           "stocks": stocks}
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))


if __name__ == "__main__":
    main()
