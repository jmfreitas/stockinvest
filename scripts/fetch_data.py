#!/usr/bin/env python3
"""Descarrega dados diários do S&P 500, Nasdaq 100, VIX e VIX3M e grava data/market.json.

Só usa a biblioteca padrão do Python (sem pip install).
Fonte principal: Yahoo Finance (API de gráficos). Alternativa para os índices: Stooq.
Se o S&P 500 ou o Nasdaq 100 falharem, o script termina com erro e NÃO
substitui o ficheiro existente (a página continua a mostrar os últimos dados bons).
"""
import csv
import datetime as dt
import io
import json
import os
import sys
import time
import urllib.parse
import urllib.request

OUT = os.path.join(os.path.dirname(__file__), "..", "data", "market.json")
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
KEEP = 520  # ~2 anos de sessões

# chave: (símbolo Yahoo, símbolo Stooq, nome, obrigatório)
SYMBOLS = {
    "SPX": ("^GSPC", "^spx", "S&P 500", True),
    "NDX": ("^NDX", "^ndx", "Nasdaq 100", True),
    "VIX": ("^VIX", None, "VIX", False),
    "VIX3M": ("^VIX3M", None, "VIX 3 meses", False),
}


def get(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8")


def yahoo(sym):
    q = urllib.parse.quote(sym)
    last = None
    for host in ("query1", "query2"):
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
                d = dt.datetime.utcfromtimestamp(ts + off).date().isoformat()
                rows.append((d, h if h is not None else c, l if l is not None else c, c))
            if rows:
                return rows
        except Exception as e:  # tenta o host seguinte
            last = e
            time.sleep(2)
    raise RuntimeError(f"Yahoo falhou para {sym}: {last}")


def stooq(sym):
    txt = get(f"https://stooq.com/q/d/l/?s={urllib.parse.quote(sym)}&i=d")
    rows = []
    for r in csv.DictReader(io.StringIO(txt)):
        try:
            rows.append((r["Date"], float(r["High"]), float(r["Low"]), float(r["Close"])))
        except (KeyError, ValueError):
            continue
    if not rows:
        raise RuntimeError(f"Stooq sem dados para {sym}")
    return rows


def main():
    series, errors = {}, []
    for key, (ysym, ssym, name, required) in SYMBOLS.items():
        rows = None
        try:
            rows = yahoo(ysym)
        except Exception as e:
            errors.append(str(e))
            if ssym:
                try:
                    rows = stooq(ssym)
                except Exception as e2:
                    errors.append(str(e2))
        if not rows:
            if required:
                print("ERRO:", *errors, sep="\n  ")
                sys.exit(1)
            continue
        # dedup por data, ordena, mantém as últimas KEEP sessões
        by_date = {r[0]: r for r in rows}
        rows = [by_date[d] for d in sorted(by_date)][-KEEP:]
        series[key] = {
            "name": name,
            "dates": [r[0] for r in rows],
            "high": [round(r[1], 2) for r in rows],
            "low": [round(r[2], 2) for r in rows],
            "close": [round(r[3], 2) for r in rows],
        }
        print(f"{key}: {len(rows)} sessões, última {rows[-1][0]} = {rows[-1][3]:.2f}")

    out = {
        "updated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "Yahoo Finance / Stooq",
        "series": series,
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, separators=(",", ":"))
    if errors:
        print("Avisos:", *errors, sep="\n  ")


if __name__ == "__main__":
    main()
