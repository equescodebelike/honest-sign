#!/usr/bin/env python3
"""hs-cli — CLI for Честный Знак (Национальный Каталог) API"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "env.json")


def die(msg):
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(1)


def load_config():
    path = os.environ.get("HS_CONFIG", CONFIG_FILE)
    if not os.path.exists(path):
        die(f"config not found: {path}")
    with open(path) as f:
        return json.load(f)


def request(method, path, params=None, body=None):
    cfg = load_config()
    base = cfg.get("baseUrl", "https://api.nk.sandbox.crptech.ru")
    if params is None:
        params = {}
    params.setdefault("format", "json")
    if "apikey" not in params and "Authorization" not in method:
        params["apikey"] = cfg["apiKey"]

    query = urllib.parse.urlencode(params, safe=":")
    url = f"{base}{path}?{query}"

    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body else None
    req = urllib.request.Request(url, data=data, method=method)
    if body:
        req.add_header("Content-Type", "application/json; charset=utf-8")

    try:
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")
        try:
            pretty = json.dumps(json.loads(detail), indent=2, ensure_ascii=False)
        except Exception:
            pretty = detail
        die(f"HTTP {e.code}:\n{pretty}")


# ── commands ──────────────────────────────────────────────────────────────────


def cmd_list(args):
    params = {}
    if args.limit is not None:
        params["limit"] = args.limit
    if args.offset is not None:
        params["offset"] = args.offset
    if args.status:
        params["good_status"] = args.status
    if args.from_date:
        params["from_date"] = args.from_date
    if args.to_date:
        params["to_date"] = args.to_date

    resp = request("GET", "/v4/product-list", params)
    r = resp.get("result", {})
    goods = r.get("goods", [])
    print(f"total: {r.get('total', 0)}  offset: {r.get('offset', 0)}  limit: {r.get('limit', 0)}")
    print()
    for g in goods:
        print(f"  {g['good_id']:>8}  {g.get('gtin', '?'):14}  {g['good_status']:12}  {g['good_name']}")
    if not goods:
        print("  (empty)")
    print()


def cmd_get(args):
    params = {}
    if args.gtin:
        params["gtin"] = args.gtin
    if args.good_id:
        params["good_id"] = args.good_id

    resp = request("GET", "/v3/feed-product", params)
    for r in resp.get("result", []):
        print(json.dumps(r, indent=2, ensure_ascii=False))


def _parse_attr(raw):
    """Parse 'attr_id=value' or 'attr_id=value::type'."""
    if "=" not in raw:
        die(f"invalid attr format (expected key=value): {raw}")
    k, _, rest = raw.partition("=")
    parts = rest.split("::", 1)
    val = parts[0]
    typ = parts[1] if len(parts) > 1 else None
    a = {"attr_id": int(k), "attr_value": val}
    if typ:
        a["attr_value_type"] = typ
    return a


def cmd_create(args):
    entry = {}
    if args.good_id is not None:
        entry["good_id"] = args.good_id
    if args.gtin:
        entry["gtin"] = args.gtin
    if args.name:
        entry["good_name"] = args.name
    if args.tnved:
        entry["tnved"] = args.tnved
    if args.brand:
        entry["brand"] = args.brand
    if args.categories:
        entry["categories"] = [{"cat_id": c} for c in args.categories]
    if args.set:
        entry["is_set"] = True
        if args.set_gtins:
            entry["set_gtins"] = [{"gtin": g, "quantity": 1} for g in args.set_gtins]
    if args.moderation:
        entry["moderation"] = 1
    if args.tech:
        entry["is_tech_gtin"] = True
    if args.sim:
        entry["is_sim"] = True

    # attributes
    attrs = []
    if args.attr:
        for a in args.attr:
            attrs.append(_parse_attr(a))
    if attrs:
        entry["good_attrs"] = attrs

    # identified_by
    if args.identified:
        entry["identified_by"] = [
            {"value": v, "type": "gtin", "multiplier": 1, "level": "trade-unit", "unit": "шт"}
            for v in args.identified
        ]

    # merge extra JSON from file
    if args.attr_file:
        with open(args.attr_file) as f:
            extra = json.load(f)
            # merge arrays carefully
            for ek, ev in extra.items():
                if ek in entry and isinstance(entry[ek], list) and isinstance(ev, list):
                    entry[ek].extend(ev)
                else:
                    entry[ek] = ev

    resp = request("POST", "/v3/feed", body=entry)
    feed_id = resp.get("result", {}).get("feed_id")
    print(json.dumps(resp, indent=2, ensure_ascii=False))
    if feed_id:
        print(f"\n⏳ Checking feed {feed_id} status...")
        import time
        time.sleep(2)
        fs = request("GET", "/v3/feed-status", {"feed_id": feed_id})
        sr = fs.get("result", {})
        print(f"Status: {sr.get('status', '?')}")
        errs = sr.get("result", {})
        for k, v in errs.items():
            if k != "totalErrors":
                for e in v:
                    print(f"  ⚠ {e}")


def cmd_feed_status(args):
    params = {"feed_id": args.feed_id}
    if args.verbose:
        params["verbose"] = "true"
    resp = request("GET", "/v3/feed-status", params)
    print(json.dumps(resp, indent=2, ensure_ascii=False))


def cmd_moderate(args):
    resp = request("GET", "/v3/feed-moderation", {"good_id": args.good_id})
    print(json.dumps(resp, indent=2, ensure_ascii=False))


def cmd_categories(args):
    params = {}
    if args.parent_id:
        params["parent_id"] = args.parent_id
    resp = request("GET", "/v3/categories", params)
    for c in resp.get("result", []):
        leaf = " 🍃" if c.get("is_leaf") else ""
        print(f"  {c['cat_id']:>8}  {c.get('cat_name', '')}{leaf}")


def cmd_attrs(args):
    params = {}
    if args.cat_id:
        params["cat_id"] = args.cat_id
    if args.tnved:
        params["tnved"] = args.tnved
    resp = request("GET", "/v3/attributes", params)
    for a in resp.get("result", []):
        req = " *" if a.get("required") else ""
        print(f"  {a['attr_id']:>6}  {a.get('attr_name', '')}{req}  [{' | '.join(str(v) for v in a.get('attr_values', []))}]")


# ── main ──────────────────────────────────────────────────────────────────────


def main():
    parser = argparse.ArgumentParser(prog="hs-cli", description="Честный Знак (Национальный Каталог) CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    # list
    p = sub.add_parser("list", help="List own product cards (v4/product-list)")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--status", choices=["draft", "moderation", "errors", "notsigned", "published", "archived"])
    p.add_argument("--from-date")
    p.add_argument("--to-date")
    p.set_defaults(func=cmd_list)

    # get
    p = sub.add_parser("get", help="Get own card by GTIN or good_id (v3/feed-product)")
    p.add_argument("--gtin")
    p.add_argument("--good-id", dest="good_id")
    p.set_defaults(func=cmd_get)

    # create / update
    p = sub.add_parser("create", help="Create/update a product card (POST /v3/feed)")
    p.add_argument("--gtin")
    p.add_argument("--good-id", dest="good_id", type=int, help="Set to update existing card")
    p.add_argument("--name", dest="name")
    p.add_argument("--tnved")
    p.add_argument("--brand")
    p.add_argument("--category", dest="categories", type=int, action="append")
    p.add_argument("--attr", action="append", help="attr_id=value or attr_id=value::type")
    p.add_argument("--attr-file", help="JSON file with extra entry fields (merged)")
    p.add_argument("--identified", action="append", help="GTIN for identified_by array")
    p.add_argument("--moderation", action="store_true", help="Submit for moderation")
    p.add_argument("--set", action="store_true", help="Is a set")
    p.add_argument("--set-gtin", dest="set_gtins", action="append", help="GTIN in set")
    p.add_argument("--tech", action="store_true", help="Technical GTIN (prefix 029)")
    p.add_argument("--sim", action="store_true", help="Industrial marking card (prefix 004)")
    p.set_defaults(func=cmd_create)

    # feed-status
    p = sub.add_parser("feed-status", help="Check feed processing status")
    p.add_argument("feed_id", type=int)
    p.add_argument("--verbose", action="store_true")
    p.set_defaults(func=cmd_feed_status)

    # moderate
    p = sub.add_parser("moderate", help="Force send card to moderation")
    p.add_argument("good_id", type=int)
    p.set_defaults(func=cmd_moderate)

    # categories
    p = sub.add_parser("categories", help="Get category tree")
    p.add_argument("--parent-id", type=int)
    p.set_defaults(func=cmd_categories)

    # attributes
    p = sub.add_parser("attrs", help="Get attribute list by category or TNVED")
    p.add_argument("--cat-id", type=int)
    p.add_argument("--tnved")
    p.set_defaults(func=cmd_attrs)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
