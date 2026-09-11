#!/usr/bin/env python3
"""Monta data/usage.json a partir do summary + detail da API de billing."""

from __future__ import annotations

import argparse
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path


def is_minutes(unit: str) -> bool:
    u = (unit or "").lower().replace(" ", "")
    return "minute" in u or u in {"min", "mins"}


def qty_of(item: dict) -> float:
    if item.get("grossQuantity") is not None:
        return float(item["grossQuantity"])
    return float(item.get("quantity") or 0)


def bucket_for_sku(sku: str) -> str:
    s = (sku or "").lower()
    if "macos" in s or re.search(r"(^|_)mac($|_)", s):
        return "MACOS"
    if "windows" in s:
        return "WINDOWS"
    if "linux" in s or "ubuntu" in s:
        return "UBUNTU"
    return (sku or "OTHER").upper()


def label_sku(sku: str) -> str:
    s = (sku or "").replace("_", " ").strip()
    return s.title() if s else "Outro"


def weekday_name(iso_date: str) -> str:
    d = datetime.fromisoformat(f"{iso_date}T00:00:00+00:00")
    return ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")[d.weekday()]


def classify_pattern(days_active: int, days_in_period: int, minutes: float) -> str:
    if days_in_period <= 0:
        return "burst"
    coverage = days_active / days_in_period
    avg = minutes / max(days_active, 1)
    if coverage >= 0.8 and avg <= 15:
        return "daily"
    if coverage >= 0.4:
        return "weekday"
    return "burst"


def build_payload(
    summary: dict,
    detail: dict,
    org: str,
    included: int,
    now: datetime | None = None,
) -> dict:
    now = now or datetime.now(timezone.utc)
    items = summary.get("usageItems") or []
    detail_items = detail.get("usageItems") or []

    used = 0.0
    paid = 0.0
    discounted = 0.0
    actions_net_amount = 0.0
    breakdown: dict[str, float] = {}
    services: list[dict] = []

    for item in items:
        product = str(item.get("product") or "Other")
        sku = str(item.get("sku") or "unknown")
        unit = str(item.get("unitType") or "")
        q = qty_of(item)
        net_q = float(item.get("netQuantity") or 0)
        disc_q = float(item.get("discountQuantity") or 0)
        net_amt = float(item.get("netAmount") or 0)
        gross_amt = float(item.get("grossAmount") or 0)

        services.append(
            {
                "product": product,
                "sku": sku,
                "label": f"{product} · {label_sku(sku)}",
                "unitType": unit,
                "quantity": round(q, 4),
                "netQuantity": round(net_q, 4),
                "netAmountUsd": round(net_amt, 4),
                "grossAmountUsd": round(gross_amt, 4),
                "isMinutes": product.lower() == "actions" and is_minutes(unit),
            }
        )

        if product.lower() == "actions" and is_minutes(unit):
            used += q
            paid += net_q
            discounted += disc_q
            actions_net_amount += net_amt
            key = bucket_for_sku(sku)
            breakdown[key] = breakdown.get(key, 0.0) + q

    services.sort(key=lambda s: (-s["netAmountUsd"], -s["quantity"]))

    by_product: dict[str, dict] = {}
    for s in services:
        p = s["product"]
        bucket = by_product.setdefault(
            p, {"product": p, "netAmountUsd": 0.0, "skus": 0}
        )
        bucket["netAmountUsd"] += s["netAmountUsd"]
        bucket["skus"] += 1
    products = sorted(
        [
            {
                "product": v["product"],
                "netAmountUsd": round(v["netAmountUsd"], 4),
                "skus": v["skus"],
            }
            for v in by_product.values()
        ],
        key=lambda x: -x["netAmountUsd"],
    )

    by_repo: dict[str, float] = {}
    by_day: dict[str, float] = {}
    by_day_repo: dict[str, dict[str, float]] = {}
    by_day_meta: dict[str, dict[str, dict]] = {}
    repo_days: dict[str, set[str]] = {}

    for item in detail_items:
        if str(item.get("product") or "").lower() != "actions":
            continue
        if not is_minutes(str(item.get("unitType") or "")):
            continue
        repo = str(item.get("repositoryName") or "").strip() or "(sem repositório)"
        q = float(item.get("quantity") or 0)
        recorded_at = str(item.get("date") or "")
        day = recorded_at[:10]
        sku = str(item.get("sku") or "Actions Linux")
        by_repo[repo] = by_repo.get(repo, 0.0) + q
        if day:
            by_day[day] = by_day.get(day, 0.0) + q
            by_day_repo.setdefault(day, {})
            by_day_repo[day][repo] = by_day_repo[day].get(repo, 0.0) + q
            repo_days.setdefault(repo, set()).add(day)
            meta = by_day_meta.setdefault(day, {}).setdefault(
                repo,
                {"minutes": 0.0, "skus": [], "recordedAt": ""},
            )
            meta["minutes"] += q
            if sku and sku not in meta["skus"]:
                meta["skus"].append(sku)
            if recorded_at > meta["recordedAt"]:
                meta["recordedAt"] = recorded_at

    used_i = int(round(used))
    total_repo_minutes = sum(by_repo.values()) or float(used_i) or 1.0
    days_in_period = max(len(by_day), 1)

    top_repos = []
    for name, mins in sorted(by_repo.items(), key=lambda x: -x[1]):
        if mins <= 0:
            continue
        days_active = len(repo_days.get(name, set()))
        top_repos.append(
            {
                "repository": name,
                "minutes": int(round(mins)),
                "percent": round(100.0 * mins / total_repo_minutes, 1),
                "htmlUrl": f"https://github.com/{org}/{name}/actions"
                if name != "(sem repositório)"
                else "",
                "daysActive": days_active,
                "pattern": classify_pattern(days_active, days_in_period, mins),
            }
        )
        if len(top_repos) >= 20:
            break

    daily_minutes = []
    for day in sorted(by_day, reverse=True):
        repos = {
            repo: int(round(val))
            for repo, val in sorted(
                by_day_repo.get(day, {}).items(), key=lambda x: -x[1]
            )
            if val > 0
        }
        day_total = by_day[day] or 1.0
        repositories = []
        for repo, val in sorted(
            by_day_meta.get(day, {}).items(), key=lambda x: -x[1]["minutes"]
        ):
            if val["minutes"] <= 0:
                continue
            repositories.append(
                {
                    "repository": repo,
                    "minutes": int(round(val["minutes"])),
                    "percent": round(100.0 * val["minutes"] / day_total, 1),
                    "htmlUrl": f"https://github.com/{org}/{repo}/actions"
                    if repo != "(sem repositório)"
                    else "",
                    "sku": " · ".join(val["skus"]) or "Actions Linux",
                    "recordedAt": val["recordedAt"] or None,
                }
            )
        daily_minutes.append(
            {
                "date": day,
                "weekday": weekday_name(day),
                "minutes": int(round(by_day[day])),
                "byRepository": repos,
                "repositories": repositories,
            }
        )

    paid_i = int(round(paid))
    discounted_i = int(round(discounted))
    remaining = max(included - used_i, 0)
    percent = (used_i / included * 100) if included else 0.0
    total_spend = round(sum(s["netAmountUsd"] for s in services), 4)

    day = now.day
    if now.month == 12:
        next_month = datetime(now.year + 1, 1, 1, tzinfo=timezone.utc)
    else:
        next_month = datetime(now.year, now.month + 1, 1, tzinfo=timezone.utc)
    month_start = datetime(now.year, now.month, 1, tzinfo=timezone.utc)
    days_in_month = (next_month - month_start).days
    period_end = next_month
    days_until_reset = max((period_end.date() - now.date()).days, 0)
    expected = (day / days_in_month) * 100

    if percent >= 90 or percent > expected * 1.5:
        status = "critical"
    elif percent > expected * 1.2:
        status = "warning"
    else:
        status = "ok"

    return {
        "fetchedAt": now.isoformat(),
        "org": org,
        "totalMinutesUsed": used_i,
        "includedMinutes": included,
        "remainingMinutes": remaining,
        "percentUsed": round(percent, 2),
        "totalPaidMinutesUsed": paid_i,
        "discountedMinutes": discounted_i,
        "netAmountUsd": round(actions_net_amount, 4),
        "totalSpendUsd": total_spend,
        "minutesUsedBreakdown": {
            k: int(round(v)) for k, v in sorted(breakdown.items())
        },
        "productsBySpend": products,
        "servicesBySpend": services,
        "topRepositories": top_repos,
        "dailyMinutes": daily_minutes,
        "period": {
            "start": month_start.date().isoformat(),
            "end": month_start.date().replace(day=days_in_month).isoformat(),
            "resetsAt": period_end.isoformat(),
            "daysUntilReset": days_until_reset,
        },
        "pace": {
            "day": day,
            "daysInMonth": days_in_month,
            "expectedPercent": round(expected, 2),
            "status": status,
        },
        "placeholder": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--summary", required=True)
    parser.add_argument("--detail", required=True)
    parser.add_argument("--org", required=True)
    parser.add_argument("--included", type=int, default=3000)
    parser.add_argument("--out", default="data/usage.json")
    args = parser.parse_args()

    included_raw = (os.environ.get("INCLUDED_MINUTES") or "").strip()
    included = args.included
    if included_raw.isdigit():
        included = int(included_raw)

    def unwrap(raw: dict) -> dict:
        if "usageItems" in raw:
            return raw
        inner = raw.get("response")
        if isinstance(inner, dict) and "usageItems" in inner:
            return inner
        return raw

    summary = unwrap(json.loads(Path(args.summary).read_text(encoding="utf-8")))
    detail = unwrap(json.loads(Path(args.detail).read_text(encoding="utf-8")))
    payload = build_payload(summary, detail, args.org.strip(), included)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
