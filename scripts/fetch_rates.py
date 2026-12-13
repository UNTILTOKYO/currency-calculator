#!/usr/bin/env python3
"""Забирает курс доллара в Т-Банке и пишет rates.json для калькулятора.

Сайты Т-Банка подписаны корневым сертификатом Минцифры (Russian Trusted Root CA),
которому браузеры по умолчанию не доверяют, поэтому калькулятор не может спросить
курс напрямую. Скрипт запускается в GitHub Actions и проверяет TLS по этому корню
(ci/russian_trusted_root_ca.pem). Перед использованием файл сверяется с закреплённым
отпечатком SHA-256, проверка сертификата не отключается.

Запуск: python3 scripts/fetch_rates.py out/rates.json
"""
import datetime
import hashlib
import json
import pathlib
import ssl
import sys
import urllib.request
from decimal import Decimal

ROOT = pathlib.Path(__file__).resolve().parent.parent / "ci" / "russian_trusted_root_ca.pem"
# SHA-256 сертификата в DER. Сверено: файл с gu-st.ru (Госуслуги), корень из цепочки
# api.tbank.ru и MD5 из документации Сбера.
ROOT_SHA256 = "d26d2d0231b7c39f92cc738512ba54103519e4405d68b5bd703e9788ca8ecf31"
URL = "https://api.tbank.ru/v1/currency_rates?from=USD&to=RUB"
# transfers: обмен валюты в приложении между своими счетами; cards: операции по карте
CATEGORIES = {"transfers": "DebitCardsTransfers", "cards": "DebitCardsOperations"}


def utc(ts: datetime.datetime) -> str:
    return ts.astimezone(datetime.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def main(out: str) -> None:
    der = ssl.PEM_cert_to_DER_cert(ROOT.read_text())
    if hashlib.sha256(der).hexdigest() != ROOT_SHA256:
        sys.exit("Отпечаток корневого сертификата не совпадает, курс не обновлён")

    ctx = ssl.create_default_context(cafile=str(ROOT))
    req = urllib.request.Request(URL, headers={"Accept": "application/json", "User-Agent": "currency-calculator-rates/1.0"})
    with urllib.request.urlopen(req, context=ctx, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"), parse_float=Decimal)

    if data.get("resultCode") != "OK":
        sys.exit(f"Т-Банк ответил {data.get('resultCode')!r}")
    payload = data["payload"]

    pairs = {}
    for key, category in CATEGORIES.items():
        for rate in payload.get("rates", []):
            if (rate.get("category") == category
                    and rate["fromCurrency"]["name"] == "USD"
                    and rate["toCurrency"]["name"] == "RUB"):
                buy, sell = Decimal(str(rate["buy"])), Decimal(str(rate["sell"]))
                if not Decimal(10) < buy <= sell < Decimal(1000):
                    sys.exit(f"Неправдоподобный курс {category}: {buy} / {sell}")
                pairs[key] = {"buy": str(buy), "sell": str(sell)}
    if "transfers" not in pairs:
        sys.exit("В ответе нет категории DebitCardsTransfers")

    updated = datetime.datetime.fromtimestamp(int(payload["lastUpdate"]["milliseconds"]) / 1000, datetime.timezone.utc)
    result = {
        "fetched": utc(datetime.datetime.now(datetime.timezone.utc)),
        "tbank": {"updated": utc(updated), "category": CATEGORIES["transfers"], "usd_rub": pairs},
    }
    path = pathlib.Path(out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "out/rates.json")
