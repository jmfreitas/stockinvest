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
class TableParser(HTMLParser):
    """Extrai as linhas (texto das células) da tabela com um dado id."""

    def __init__(self, table_id):
        super().__init__()
        self.tid, self.inside, self.depth = table_id, False, 0
        self.rows, self.row, self.cell = [], None, None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            if self.inside:
                self.depth += 1
            elif dict(attrs).get("id") == self.tid:
                self.inside, self.depth = True, 0
            return
        if not self.inside or self.depth:
            return
        if tag == "tr":
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []

    def handle_endtag(self, tag):
        if not self.inside:
            return
        if tag == "table":
            if self.depth == 0:
                self.inside = False
            else:
                self.depth -= 1
        elif self.depth:
            return
        elif tag in ("td", "th") and self.cell is not None and self.row is not None:
            self.row.append(" ".join("".join(self.cell).split()))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            if self.row:
                self.rows.append(self.row)
            self.row = None

    def handle_data(self, data):
        if self.inside and self.cell is not None:
            self.cell.append(data)


def wiki_table(page):
    p = TableParser("constituents")
    p.feed(get("https://en.wikipedia.org/wiki/" + page))
    if len(p.rows) < 2:
        raise RuntimeError(f"tabela não encontrada em {page}")
    head = [h.lower() for h in p.rows[0]]

    def col(*names):
        for i, h in enumerate(head):
            if any(n in h for n in names):
                return i
        return None

    ci_sym, ci_name, ci_sec = col("symbol", "ticker"), col("security", "company"), col("gics sector", "sector")
    if ci_sym is None:
        raise RuntimeError(f"coluna do ticker não encontrada em {page}: {head}")
    out = {}
    for r in p.rows[1:]:
        if len(r) <= ci_sym:
            continue
        sym = r[ci_sym].strip().replace(".", "-")
        if not sym or len(sym) > 8:
            continue
        out[sym] = {
            "n": r[ci_name] if ci_name is not None and ci_name < len(r) else sym,
            "sec": r[ci_sec] if ci_sec is not None and ci_sec < len(r) else "",
        }
    return out


def load_universe():
    try:
        spx = wiki_table("List_of_S%26P_500_companies")
        ndx = wiki_table("Nasdaq-100")
        if len(spx) < 400 or len(ndx) < 90:
            raise RuntimeError(f"listas incompletas (S&P {len(spx)}, Nasdaq {len(ndx)})")
        uni = {}
        for sym, v in spx.items():
            uni[sym] = {**v, "idx": ["SPX"]}
        for sym, v in ndx.items():
            if sym in uni:
                uni[sym]["idx"].append("NDX")
            else:
                uni[sym] = {**v, "idx": ["NDX"]}
        os.makedirs(os.path.dirname(UNIV), exist_ok=True)
        with open(UNIV, "w", encoding="utf-8") as f:
            json.dump(uni, f, ensure_ascii=False, separators=(",", ":"))
        print(f"Lista: {len(spx)} S&P 500, {len(ndx)} Nasdaq 100, {len(uni)} únicas")
        return uni
    except Exception as e:
        print("Aviso: Wikipedia falhou:", e)
        if os.path.exists(UNIV):
            with open(UNIV, encoding="utf-8") as f:
                return json.load(f)
        raise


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


MODULES = "price,financialData,defaultKeyStatistics,summaryDetail,earningsTrend"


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

    return {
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
                stocks.append({"s": sym, **uni[sym], **d})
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
