#!/usr/bin/env python3
"""Busca samples da API de billing (enhanced) usando .env local.

Uso:
  python3 scripts/fetch-billing-sample.py
  python3 scripts/fetch-billing-sample.py --org appnextil

Não imprime o PAT. Grava JSONs em data/api-samples/ (gitignored).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "data" / "api-samples"


def load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


def get_json(url: str, token: str) -> tuple[int, object]:
    req = Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "github-actions-usage-local-sample",
        },
    )
    try:
        with urlopen(req, timeout=60) as resp:
            body = resp.read().decode("utf-8")
            return resp.status, json.loads(body) if body else {}
    except HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        try:
            data = json.loads(body) if body else {"message": str(e)}
        except json.JSONDecodeError:
            data = {"raw": body, "message": str(e)}
        return e.code, data
    except URLError as e:
        return 0, {"message": str(e.reason)}


def summarize(data: object) -> dict:
    if not isinstance(data, dict):
        return {"type": type(data).__name__}
    items = data.get("usageItems")
    summary: dict = {"topKeys": list(data.keys())}
    if isinstance(items, list):
        summary["usageItemsCount"] = len(items)
        if items and isinstance(items[0], dict):
            summary["itemKeys"] = list(items[0].keys())
            products: dict[str, int] = {}
            skus: dict[str, int] = {}
            units: dict[str, int] = {}
            for it in items:
                if not isinstance(it, dict):
                    continue
                p = str(it.get("product") or "?")
                s = str(it.get("sku") or "?")
                u = str(it.get("unitType") or "?")
                products[p] = products.get(p, 0) + 1
                skus[s] = skus.get(s, 0) + 1
                units[u] = units.get(u, 0) + 1
            summary["products"] = products
            summary["unitTypes"] = units
            summary["skus"] = dict(sorted(skus.items(), key=lambda x: -x[1])[:30])
            # agregados actions/minutes
            actions_min = [
                it
                for it in items
                if isinstance(it, dict)
                and str(it.get("product") or "").lower() == "actions"
                and "minute" in str(it.get("unitType") or "").lower()
            ]
            if actions_min:
                gross = sum(
                    float(
                        it.get("grossQuantity")
                        if it.get("grossQuantity") is not None
                        else it.get("quantity")
                        or 0
                    )
                    for it in actions_min
                )
                net = sum(float(it.get("netQuantity") or 0) for it in actions_min)
                disc = sum(float(it.get("discountQuantity") or 0) for it in actions_min)
                amount = sum(float(it.get("netAmount") or 0) for it in actions_min)
                summary["actionsMinutes"] = {
                    "rows": len(actions_min),
                    "grossQuantity": round(gross, 2),
                    "discountQuantity": round(disc, 2),
                    "netQuantity": round(net, 2),
                    "netAmountUsd": round(amount, 4),
                    "sampleRow": actions_min[0],
                }
    return summary


def main() -> int:
    load_dotenv(ROOT / ".env")
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--org",
        default=os.environ.get("ORG_SLUG") or "appnextil",
        help="Slug da organização",
    )
    args = parser.parse_args()
    token = (os.environ.get("BILLING_PAT") or "").strip()
    if not token:
        print("BILLING_PAT ausente no .env", file=sys.stderr)
        return 1

    now = datetime.now(timezone.utc)
    year, month = now.year, now.month
    org = args.org.strip()

    who_status, who = get_json("https://api.github.com/user", token)
    login = who.get("login") if isinstance(who, dict) else None
    print(f"token user: {login} (HTTP {who_status})")
    print(f"org alvo: {org}")
    print(f"período: {year}-{month:02d}")

    endpoints = [
        (
            "usage_summary_actions",
            f"https://api.github.com/organizations/{org}/settings/billing/usage/summary?"
            + urlencode({"year": year, "month": month, "product": "actions"}),
        ),
        (
            "usage_summary_all",
            f"https://api.github.com/organizations/{org}/settings/billing/usage/summary?"
            + urlencode({"year": year, "month": month}),
        ),
        (
            "usage_detail",
            f"https://api.github.com/organizations/{org}/settings/billing/usage?"
            + urlencode({"year": year, "month": month}),
        ),
        (
            "legacy_actions",
            f"https://api.github.com/orgs/{org}/settings/billing/actions",
        ),
    ]

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    index: list[dict] = []

    for name, url in endpoints:
        status, data = get_json(url, token)
        out = OUT_DIR / f"{org}__{name}.json"
        payload = {
            "_meta": {
                "name": name,
                "org": org,
                "http": status,
                "url": url,
                "fetchedAt": now.isoformat(),
                "tokenUser": login,
            },
            "summary": summarize(data),
            "response": data,
        }
        out.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        index.append(
            {
                "name": name,
                "http": status,
                "file": str(out.relative_to(ROOT)),
                "summary": payload["summary"],
            }
        )
        print(f"\n[{name}] HTTP {status} -> {out.relative_to(ROOT)}")
        print(json.dumps(payload["summary"], indent=2, ensure_ascii=False)[:2000])

    index_path = OUT_DIR / f"{org}__index.json"
    index_path.write_text(json.dumps(index, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\nÍndice: {index_path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
