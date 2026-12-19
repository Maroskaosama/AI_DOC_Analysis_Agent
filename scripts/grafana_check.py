"""Check the live monitoring stack: dashboards provisioned, every metric panel returns data, alert states.

    python -m scripts.grafana_check                       # http://localhost:3000, admin/admin
    python -m scripts.grafana_check --wait-firing aidoc-tool-error-rate --timeout 300

Prints one line per dashboard panel (data / NO DATA) and one per alert rule (inactive / pending / firing).
--wait-firing polls until the named alert rules fire, which is how the demo shows an alert firing from a
simulator fault. Exit code 1 if a waited-for alert did not fire in time. Standard library only.
"""
from __future__ import annotations

import argparse
import base64
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

VARS = {"$source": "user|simulator", "$model": ".*", "$__range": "30m", "$__rate_interval": "1m"}


class Grafana:
    def __init__(self, url: str, user: str, password: str):
        self.url = url.rstrip("/")
        self.auth = "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()

    def get(self, path: str, **params) -> dict | list:
        q = ("?" + urllib.parse.urlencode(params)) if params else ""
        req = urllib.request.Request(self.url + path + q, headers={"Authorization": self.auth})
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read())

    def prom(self, expr: str, minutes: int = 30) -> list:
        """Series with at least one value in the last `minutes` (a range query, so traffic that stopped
        a few minutes ago still counts)."""
        for k, v in VARS.items():
            expr = expr.replace(k, v)
        end = time.time()
        res = self.get("/api/datasources/proxy/uid/prometheus/api/v1/query_range", query=expr,
                       start=end - minutes * 60, end=end, step=30)
        return [r for r in res.get("data", {}).get("result", []) if r.get("values")]

    def alert_states(self) -> dict[str, dict]:
        out = {}
        data = self.get("/api/prometheus/grafana/api/v1/rules")
        for g in data.get("data", {}).get("groups", []):
            for r in g.get("rules", []):
                uid = (r.get("labels") or {}).get("__alert_rule_uid__") or r.get("uid") or r["name"]
                out[uid] = {"title": r["name"], "state": r.get("state", "?"), "health": r.get("health", "?")}
        return out


def check_dashboards(g: Grafana) -> int:
    empty = 0
    for d in g.get("/api/search", tag="aidoc"):
        board = g.get(f"/api/dashboards/uid/{d['uid']}")["dashboard"]
        print(f"\n{board['title']}")
        for p in board.get("panels", []):
            for t in p.get("targets", []):
                if (t.get("datasource") or {}).get("uid") != "prometheus":
                    continue
                try:
                    n = len(g.prom(t["expr"]))
                except urllib.error.HTTPError as e:
                    n, err = -1, e.read()[:120]
                status = "data" if n > 0 else "QUERY ERROR " + str(err) if n < 0 else "NO DATA"
                empty += n <= 0
                print(f"  {status:8} {p['title']} [{t['refId']}]")
    return empty


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Check Grafana dashboards and alerts")
    p.add_argument("--url", default="http://localhost:3000")
    p.add_argument("--user", default="admin")
    p.add_argument("--password", default="admin")
    p.add_argument("--wait-firing", nargs="*", default=[], help="alert rule uids to wait for")
    p.add_argument("--timeout", type=int, default=300)
    p.add_argument("--skip-dashboards", action="store_true")
    a = p.parse_args(argv)
    g = Grafana(a.url, a.user, a.password)
    if not a.skip_dashboards:
        empty = check_dashboards(g)
        print(f"\npanels without data: {empty} (expected for alerts/faults that have not happened yet)")
    deadline = time.time() + a.timeout
    while True:
        states = g.alert_states()
        waiting = [u for u in a.wait_firing if states.get(u, {}).get("state") != "firing"]
        if not waiting or time.time() > deadline:
            break
        time.sleep(10)
    print("\nAlerts")
    for uid, s in sorted(states.items()):
        print(f"  {s['state']:9} {s['title']} ({uid}, health {s['health']})")
    if waiting:
        print(f"did not fire within {a.timeout}s: {', '.join(waiting)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
