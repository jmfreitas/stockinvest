#!/usr/bin/env python3
"""Descarrega dados diários do S&P 500, Nasdaq 100, VIX e VIX3M e grava data/market.json.

Só usa a biblioteca padrão do Python (sem pip install).
Cada série tenta várias fontes, por ordem, até uma funcionar:
  - Índices: Yahoo Finance -> FRED (Reserva Federal de St. Louis) -> Stooq
  - VIX/VIX3M: CBOE (fonte oficial) -> Yahoo -> FRED
A Yahoo bloqueia muitas vezes os servidores do GitHub (erro 429); o FRED e a CBOE não.
O FRED só tem fechos (sem máximos/mínimos diários) e pode ter um dia de atraso.
Se o S&P 500 ou o Nasdaq 100 falharem em todas as fontes, o script termina com erro e
NÃO substitui o ficheiro existente.
"""
import csv
import datetime as dt
import http.cookiejar
import io
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "market.json")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
KEEP = 520  # ~2 anos de sessões
MIN_ROWS = 260  # precisamos de pelo menos ~1 ano para as médias e máximos

jar = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
opener.addheaders = [("User-Agent", UA), ("Accept", "*/*"), ("Accept-Language", "en-US,en;q=0.9")]


def get(url, timeout=20):
    with opener.open(url, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


# ---------- Yahoo ----------
_yahoo_ready = False


def yahoo(sym):
    global _yahoo_ready
    if not _yahoo_ready:  # receber cookies de sessão reduz os 429
        try:
            get("https://fc.yahoo.com", timeout=10)
        except Exception:
            pass
        _yahoo_ready = True
    q = urllib.parse.quote(sym)
    last = None
    for attempt, host in enumerate(("query1", "query2", "query1")):
        try:
            raw = json.loads(get(f"https://{host}.finance.yahoo.com/v8/finance/chart/{q}?range=2y&interval=1d"))
            res = raw["chart"]["result"][0]
            off = res["meta"].get("gmtoffset", 0)
            qt = res["indicators"]["quote"][0]
            rows = []
            for i, ts in enumerate(res["timestamp"]):
                c, h, l = qt["close"][i], qt["high"][i], qt["low"][i]
                if c is None:
                    continue
                d = dt.datetime.fromtimestamp(ts + off, dt.timezone.utc).date().isoformat()
                rows.append((d, h if h is not None else c, l if l is not None else c, c))
            if rows:
                return rows
        except urllib.error.HTTPError as e:
            last = e
            if e.code == 429:
                time.sleep(5 + attempt * 10)
        except Exception as e:
            last = e
            time.sleep(2)
    raise RuntimeError(f"Yahoo {sym}: {last}")


# ---------- FRED (só fechos) ----------
def fred(series_id):
    start = (dt.date.today() - dt.timedelta(days=1100)).isoformat()
    txt = get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}&cosd={start}", timeout=30)
    rows = []
    for r in csv.reader(io.StringIO(txt)):
        if len(r) < 2:
            continue
        try:
            d = dt.date.fromisoformat(r[0].strip()).isoformat()
            c = float(r[1])
        except ValueError:
            continue  # cabeçalho ou "." (dia sem valor)
        rows.append((d, c, c, c))
    if not rows:
        raise RuntimeError(f"FRED {series_id}: sem dados")
    return rows


# ---------- CBOE (VIX oficial) ----------
def cboe(name):
    txt = get(f"https://cdn.cboe.com/api/global/us_indices/daily_prices/{name}_History.csv", timeout=30)
    rows = []
    for r in csv.DictReader(io.StringIO(txt)):
        r = {k.strip().upper(): v for k, v in r.items() if k}
        try:
            d = dt.datetime.strptime(r["DATE"].strip(), "%m/%d/%Y").date().isoformat()
            c = float(r["CLOSE"])
            h = float(r.get("HIGH") or c)
            l = float(r.get("LOW") or c)
        except (KeyError, ValueError):
            continue
        rows.append((d, h, l, c))
    if not rows:
        raise RuntimeError(f"CBOE {name}: sem dados")
    return rows


# ---------- Stooq ----------
def stooq(sym):
    txt = get(f"https://stooq.com/q/d/l/?s={urllib.parse.quote(sym)}&i=d", timeout=15)
    rows = []
    for r in csv.DictReader(io.StringIO(txt)):
        try:
            rows.append((r["Date"], float(r["High"]), float(r["Low"]), float(r["Close"])))
        except (KeyError, ValueError):
            continue
    if not rows:
        raise RuntimeError(f"Stooq {sym}: sem dados")
    return rows


# chave: (nome, obrigatório, [(nome da fonte, função)])
SERIES = {
    "SPX": ("S&P 500", True, [("Yahoo", lambda: yahoo("^GSPC")), ("FRED", lambda: fred("SP500")), ("Stooq", lambda: stooq("^spx"))]),
    "NDX": ("Nasdaq 100", True, [("Yahoo", lambda: yahoo("^NDX")), ("FRED", lambda: fred("NASDAQ100")), ("Stooq", lambda: stooq("^ndx"))]),
    "VIX": ("VIX", False, [("CBOE", lambda: cboe("VIX")), ("Yahoo", lambda: yahoo("^VIX")), ("FRED", lambda: fred("VIXCLS"))]),
    "VIX3M": ("VIX 3 meses", False, [("CBOE", lambda: cboe("VIX3M")), ("Yahoo", lambda: yahoo("^VIX3M")), ("FRED", lambda: fred("VXVCLS"))]),
}


def main():
    series, used, errors = {}, {}, []
    for key, (name, required, sources) in SERIES.items():
        rows = None
        for src, fn in sources:
            try:
                rows = fn()
                if len(rows) < MIN_ROWS:
                    raise RuntimeError(f"{src}: só {len(rows)} sessões")
                used[key] = src
                break
            except Exception as e:
                errors.append(f"{key} via {src}: {e}")
                rows = None
        if not rows:
            if required:
                print("ERRO: todas as fontes falharam.", *errors, sep="\n  ")
                sys.exit(1)
            continue
        by_date = {r[0]: r for r in rows}
        rows = [by_date[d] for d in sorted(by_date)][-KEEP:]
        series[key] = {
            "name": name,
            "src": used[key],
            "dates": [r[0] for r in rows],
            "high": [round(r[1], 2) for r in rows],
            "low": [round(r[2], 2) for r in rows],
            "close": [round(r[3], 2) for r in rows],
        }
        print(f"{key}: {len(rows)} sessões via {used[key]}, última {rows[-1][0]} = {rows[-1][3]:.2f}")

    srcs = sorted(set(used.values()))
    out = {
        "updated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": " / ".join(srcs),
        "series": series,
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, separators=(",", ":"))
    if errors:
        print("Avisos (fontes alternativas usadas):", *errors, sep="\n  ")


if __name__ == "__main__":
    main()
