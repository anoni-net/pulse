#!/usr/bin/env python3
"""用 CollecTor 封存的 consensus 回填 2025 年漏收的中繼。

2026-04 以前的收集程式逐筆寫入、自動提交，Onionoo 回傳的中繼只要有一筆超過欄位限制
（platform 40 字元、consensus_weight 32767），同一個國家同一小時後面的中繼就全部沒有
寫進去。原因與回填的範圍見 README 的「資料更正紀錄」。

哪些日子要回填由資料判斷：逐天比對 SCAN_COUNTRIES 每天最後一份快照與同一小時的
consensus，排除國家判斷不同的中繼之後，仍缺 BUG_MIN_MISSING 個以上、而且占 consensus
BUG_MIN_SHARE 以上的日子，就是漏收的日子。國家判斷不同的中繼只用漏收以外的日子認定，
兩者反覆計算到穩定為止。

只補漏收日子最後一份快照（/api/summary 與季報只讀這一份）裡缺的中繼。運作狀態、旗標、
權重、版本、nickname 與三種路徑機率取自同一小時的 consensus，AS、頻寬、platform、
contact、first_seen 借用同一個中繼日期最接近的 Pulse 紀錄，借不到的留 NULL。
consensus_weight_fraction 一律留 NULL，2026-10-10 以前的快照都沒有這個值，只填補進去的
中繼會讓當天的占比失真。

步驟（在有 Python 3.11 以上的工作機執行，產生的檔案放在 backfill/，不進版控）：

    ./tools/backfill_export.sh                       # 從部署主機匯出 Pulse 的紀錄
    python3 -I tools/backfill_consensus.py verify --geoip /usr/share/tor/geoip --cache <封存檔目錄>
    python3 -I tools/backfill_consensus.py plan   --geoip /usr/share/tor/geoip --cache <封存檔目錄>

verify 用同一套算法重算 Pulse 已經存下來的中繼，逐欄比對，對不上就不要執行 plan 的結果。
plan 產生 backfill/backfill.sql，先在部署主機套用遷移 007，再執行它。補進去的每一列都記在
relay_details_backfill，撤回的方法寫在遷移 007 的開頭。
"""

import argparse
import base64
import bisect
import csv
import datetime as dt
import gzip
import ipaddress
import re
import sys
import tarfile
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

ARCHIVE = (
    "https://collector.torproject.org/archive/relay-descriptors/consensuses/consensuses-{}.tar.xz"
)
MEMBER_RE = re.compile(r"(\d{4}-\d{2}-\d{2})-(\d{2})-00-00-consensus$")
SCAN_COUNTRIES = ["tw", "hk", "jp", "kr"]
SCAN_UNTIL = "2026-04-17"  # 2026-04-18 起欄位放寬，之後不會再只存到一部分
FALLBACK_HOURS = 3  # 快照那一小時的 consensus 缺檔時，往前找最多幾個小時
# Pulse 沒記過的中繼，在漏收以外的日子缺了這麼多天，就視為國家判斷不同
EXCLUDE_DAYS = 3
BUG_MIN_MISSING = 3  # 漏收的日子：排除之後至少缺這麼多個中繼
BUG_MIN_SHARE = 0.2  # 而且至少占這一國 consensus 的這個比例
OUT = Path("backfill")
COLUMNS = [
    "created_at",
    "fingerprint",
    "nickname",
    "running",
    "measured",
    "asn",
    "as_name",
    "consensus_weight",
    "platform",
    "version",
    "country",
    "country_name",
    "contact",
    "flags",
    "first_seen",
    "last_seen",
    "last_changed",
    "bandwidth_rate",
    "bandwidth_burst",
    "observed_bandwidth",
    "advertised_bandwidth",
    "guard_probability",
    "middle_probability",
    "exit_probability",
    "consensus_weight_fraction",
]
BORROWED = [
    "asn",
    "as_name",
    "platform",
    "contact",
    "first_seen",
    "last_changed",
    "bandwidth_rate",
    "bandwidth_burst",
    "observed_bandwidth",
    "advertised_bandwidth",
]


def ts(s):
    return dt.datetime.fromisoformat(s)


def load_geoip(path):
    starts, ends, ccs = [], [], []
    with open(path) as fh:
        for line in fh:
            if line.startswith("#") or not line.strip():
                continue
            a, b, cc = line.strip().split(",")
            starts.append(int(a))
            ends.append(int(b))
            ccs.append(cc.lower())
    return starts, ends, ccs


def lookup(geo, ip):
    starts, ends, ccs = geo
    n = int(ipaddress.IPv4Address(ip))
    i = bisect.bisect_right(starts, n) - 1
    return ccs[i] if i >= 0 and n <= ends[i] else ""


def parse_consensus(fh):
    """回傳 (valid_after, bandwidth_weights, relays)，relays 是 dict 的 list。"""
    valid_after, weights, relays, cur = None, {}, [], None
    for raw in fh:
        line = raw.decode("utf-8", "replace").rstrip("\n")
        if line.startswith("valid-after "):
            valid_after = ts(line[len("valid-after ") :])
        elif line.startswith("r "):
            p = line.split(" ")
            ident = p[2] + "=" * (-len(p[2]) % 4)
            cur = {
                "fingerprint": base64.b64decode(ident).hex().upper(),
                "nickname": p[1],
                "ip": p[6],
                "flags": [],
                "version": None,
                "weight": 0,
                "measured": True,
            }
            relays.append(cur)
        elif cur is not None and line.startswith("s "):
            cur["flags"] = line[2:].split(" ") if len(line) > 2 else []
        elif cur is not None and line.startswith("v "):
            m = re.match(r"v Tor (\S+)", line)
            cur["version"] = m.group(1) if m else None
        elif cur is not None and line.startswith("w "):
            kv = dict(x.split("=", 1) for x in line[2:].split(" ") if "=" in x)
            cur["weight"] = int(kv.get("Bandwidth", 0))
            cur["measured"] = kv.get("Unmeasured") != "1"
        elif line.startswith("directory-footer"):
            cur = None
        elif line.startswith("bandwidth-weights "):
            weights = {k: int(v) / 10000 for k, v in (x.split("=") for x in line.split(" ")[1:])}
    return valid_after, weights, relays


def probabilities(weights, relays):
    """照 Onionoo 的算法，用 bandwidth-weights 算出每個中繼當 guard、middle、exit 的機率。"""
    w = defaultdict(float, weights)
    out, tot = {}, [0.0, 0.0, 0.0]
    for r in relays:
        is_exit = "Exit" in r["flags"] and "BadExit" not in r["flags"]
        is_guard = "Guard" in r["flags"]
        x = float(r["weight"])
        if is_guard and is_exit:
            g, m, e = x * w["Wgd"], x * w["Wmd"], x * w["Wed"]
        elif is_guard:
            g, m, e = x * w["Wgg"], x * w["Wmg"], 0.0
        elif is_exit:
            g, m, e = 0.0, x * w["Wme"], x * w["Wee"]
        else:
            g, m, e = 0.0, x * w["Wmm"], 0.0
        out[r["fingerprint"]] = (g, m, e)
        tot[0] += g
        tot[1] += m
        tot[2] += e
    return {fp: tuple(v / t if t else 0.0 for v, t in zip(vals, tot)) for fp, vals in out.items()}


def fetch(month, cache):
    path = cache / f"consensuses-{month}.tar.xz"
    if not path.exists():
        print(f"下載 {path.name}", file=sys.stderr)
        req = urllib.request.Request(
            ARCHIVE.format(month), headers={"User-Agent": "anoni.net pulse backfill"}
        )
        with (
            urllib.request.urlopen(req, timeout=300) as resp,
            open(path.with_suffix(".part"), "wb") as out,
        ):
            while chunk := resp.read(1 << 20):
                out.write(chunk)
        path.with_suffix(".part").rename(path)
    return path


def read_consensuses(wanted_hours, cache):
    """wanted_hours：要讀的整點時間。回傳 {整點時間: (valid_after, weights, relays)}。"""
    found = {}
    for month in sorted({h.strftime("%Y-%m") for h in wanted_hours}):
        with tarfile.open(fetch(month, cache), "r:xz") as tar:
            for member in tar:
                m = MEMBER_RE.search(member.name)
                if not m:
                    continue
                hour = ts(f"{m.group(1)} {m.group(2)}:00:00")
                if hour in wanted_hours:
                    found[hour] = parse_consensus(tar.extractfile(member))
    return found


def load_inputs():
    snaps = {}
    with open(OUT / "snapshots.csv") as fh:
        for r in csv.DictReader(fh):
            snaps[(r["country"], r["day"])] = ts(r["snap"])
    stored = defaultdict(dict)  # (country, snapshot) -> fp -> 紀錄
    history = defaultdict(list)  # fp -> [(created_at, 紀錄)]
    names = defaultdict(Counter)  # country -> country_name 的次數
    with gzip.open(OUT / "records.csv.gz", "rt") as fh:
        for r in csv.DictReader(fh):
            t = ts(r["created_at"])
            history[r["fingerprint"]].append((t, r))
            names[r["country"]][r["country_name"]] += 1
            if snaps.get((r["country"], t.date().isoformat())) == t:
                stored[(r["country"], t)][r["fingerprint"]] = r
    countries = defaultdict(set)
    with open(OUT / "fp_countries.csv") as fh:
        for r in csv.DictReader(fh):
            countries[r["fingerprint"]].add(r["country"])
    return snaps, stored, history, {c: n.most_common(1)[0][0] for c, n in names.items()}, countries


def days(a, b):
    x, end = dt.date.fromisoformat(a), dt.date.fromisoformat(b)
    while x <= end:
        yield x.isoformat()
        x += dt.timedelta(days=1)


def snapshot_time(snaps, cc, day):
    """這一國這一天最後一份快照的時間。整天都沒有快照時，用同一天其他國家最後一份的時間。"""
    if (cc, day) in snaps:
        return snaps[(cc, day)], True
    others = [t for (c, d), t in snaps.items() if d == day]
    return (max(others), False) if others else (None, False)


def pick_consensus(found, snap):
    for back in range(FALLBACK_HOURS + 1):
        h = snap - dt.timedelta(hours=back)
        if h in found:
            return found[h]
    return None


def build_row(cc, snap, r, prob, history, country_name):
    near = min(history.get(r["fingerprint"], []), key=lambda x: abs(x[0] - snap), default=None)
    row = {c: None for c in COLUMNS}
    row.update(
        {
            "created_at": snap,
            "fingerprint": r["fingerprint"],
            "nickname": r["nickname"],
            "running": True,
            "measured": r["measured"],
            "consensus_weight": r["weight"],
            "version": r["version"],
            "country": cc,
            "country_name": country_name,
            "flags": r["flags"],
            "last_seen": snap,
            "guard_probability": prob[0],
            "middle_probability": prob[1],
            "exit_probability": prob[2],
        }
    )
    if near:
        for c in BORROWED:
            row[c] = near[1][c] or None
    return row, (near[0] if near else None)


def lit(v):
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, dt.datetime):
        return f"'{v.isoformat(sep=' ')}'::timestamp"
    if isinstance(v, list):
        return (
            "ARRAY[" + ",".join(lit(x) for x in v) + "]::varchar(20)[]"
            if v
            else "'{}'::varchar(20)[]"
        )
    return "'" + str(v).replace("'", "''") + "'"


def cmd_verify(args, geo, inputs):
    """重算 Pulse 已經存下來的中繼，逐欄比對。"""
    _, stored, _, _, _ = inputs
    targets = {(cc, snap) for (cc, snap) in stored if cc in SCAN_COUNTRIES}
    found = read_consensuses({s for _, s in targets}, args.cache)
    stats = defaultdict(Counter)
    for cc, snap in sorted(targets):
        if snap not in found:
            stats[cc]["no_consensus"] += 1
            continue
        _, weights, relays = found[snap]
        probs = probabilities(weights, [r for r in relays if "Running" in r["flags"]])
        by_fp = {r["fingerprint"]: r for r in relays}
        for fp, s in stored[(cc, snap)].items():
            c = stats[cc]
            c["rows"] += 1
            r = by_fp.get(fp)
            if not r:
                c["not_in_consensus"] += 1
                continue
            c["geoip_same"] += lookup(geo, r["ip"]) == cc
            c["flags"] += set(s["flags"].strip("{}").split(",")) - {""} == set(r["flags"])
            c["weight"] += int(s["consensus_weight"]) == r["weight"]
            c["version"] += (s["version"] or None) == r["version"]
            c["measured"] += (s["measured"] == "t") == r["measured"]
            c["nickname"] += s["nickname"] == r["nickname"]
            for i, col in enumerate(
                ("guard_probability", "middle_probability", "exit_probability")
            ):
                c[col] += abs(float(s[col]) - round(probs.get(fp, (0, 0, 0))[i], 6)) <= 1.5e-6
    for cc, c in sorted(stats.items()):
        n = c["rows"] - c["not_in_consensus"]
        print(
            f"{cc}：比對 {c['rows']} 列，consensus 找不到 {c['not_in_consensus']} 列，"
            f"沒有 consensus 的快照 {c['no_consensus']} 份"
        )
        for k in (
            "geoip_same",
            "flags",
            "weight",
            "version",
            "measured",
            "nickname",
            "guard_probability",
            "middle_probability",
            "exit_probability",
        ):
            print(f"  {k:20s} {c[k]}/{n}（{c[k] / n:.2%}）" if n else f"  {k} -")


def cmd_plan(args, geo, inputs):
    snaps, stored, history, names, countries = inputs
    first_day = {}
    for cc, day in snaps:
        if cc in SCAN_COUNTRIES:
            first_day[cc] = min(first_day.get(cc, day), day)
    scan = []  # (cc, day, snap, have_snapshot)
    for cc in SCAN_COUNTRIES:
        for day in days(first_day[cc], SCAN_UNTIL):
            snap, have = snapshot_time(snaps, cc, day)
            if snap:
                scan.append((cc, day, snap, have))
    found = read_consensuses(
        {snap - dt.timedelta(hours=k) for _, _, snap, _ in scan for k in range(FALLBACK_HOURS + 1)},
        args.cache,
    )
    results, skipped = [], []
    for cc, day, snap, have in scan:
        cons = pick_consensus(found, snap)
        if not cons:
            skipped.append((cc, day))
            continue
        valid_after, weights, relays = cons
        running = [r for r in relays if "Running" in r["flags"]]
        snap_rows = stored.get((cc, snap), {})
        in_cc = [r for r in running if lookup(geo, r["ip"]) == cc]
        missing = [
            r
            for r in in_cc
            if r["fingerprint"] not in snap_rows
            and not countries.get(r["fingerprint"], {cc}) - {cc}
        ]
        results.append(
            {
                "cc": cc,
                "day": day,
                "snap": snap,
                "have": have,
                "valid_after": valid_after,
                "probs": probabilities(weights, running),
                "stored_running": sum(1 for x in snap_rows.values() if x["running"] == "t"),
                "n_cc": len(in_cc),
                "missing": missing,
            }
        )

    def exclusions(bug_days):
        cnt = defaultdict(Counter)
        for x in results:
            if x["have"] and (x["cc"], x["day"]) not in bug_days:
                cnt[x["cc"]].update(r["fingerprint"] for r in x["missing"])
        return defaultdict(
            set,
            {
                cc: {
                    fp
                    for fp, n in c.items()
                    if n >= EXCLUDE_DAYS and cc not in countries.get(fp, set())
                }
                for cc, c in cnt.items()
            },
        )

    # 第一輪不排除任何中繼，先找出明顯漏收的日子，排除的認定才不會被漏收的日子帶偏
    bug_days = {
        (x["cc"], x["day"])
        for x in results
        if len(x["missing"]) >= BUG_MIN_MISSING and len(x["missing"]) >= BUG_MIN_SHARE * x["n_cc"]
    }
    for _ in range(10):
        exclude = exclusions(bug_days)
        nxt = set()
        for x in results:
            keep = [r for r in x["missing"] if r["fingerprint"] not in exclude[x["cc"]]]
            x["keep"] = keep
            if len(keep) >= BUG_MIN_MISSING and len(keep) >= BUG_MIN_SHARE * x["n_cc"]:
                nxt.add((x["cc"], x["day"]))
        if nxt == bug_days:
            break
        bug_days = nxt
    rows, summary = [], []
    for x in results:
        bug = (x["cc"], x["day"]) in bug_days
        if bug:
            for r in x["keep"]:
                row, borrowed = build_row(
                    x["cc"], x["snap"], r, x["probs"][r["fingerprint"]], history, names[x["cc"]]
                )
                rows.append((row, x["valid_after"], borrowed))
        summary.append(
            [
                x["cc"],
                x["day"],
                x["snap"].isoformat(sep=" "),
                "t" if x["have"] else "f",
                "t" if bug else "f",
                x["valid_after"].isoformat(sep=" "),
                x["stored_running"],
                x["n_cc"],
                len(x["missing"]),
                len(x["keep"]),
                len(x["keep"]) if bug else 0,
            ]
        )
    OUT.mkdir(exist_ok=True)
    with open(OUT / "backfill.sql", "w") as fh:
        fh.write(
            "-- 由 tools/backfill_consensus.py plan 產生，"
            "含中繼的 fingerprint 與 contact，不進版控\n"
        )
        fh.write("\\set ON_ERROR_STOP on\nBEGIN;\n")
        for row, valid_after, borrowed in rows:
            fh.write(
                f"WITH ins AS (INSERT INTO relay_details ({', '.join(COLUMNS)}) VALUES "
                f"({', '.join(lit(row[c]) for c in COLUMNS)}) "
                "ON CONFLICT (created_at, fingerprint) DO NOTHING "
                "RETURNING created_at, fingerprint) "
                "INSERT INTO relay_details_backfill "
                "(created_at, fingerprint, consensus_valid_after, borrowed_from) "
                f"SELECT created_at, fingerprint, {lit(valid_after)}, {lit(borrowed)} FROM ins;\n"
            )
        fh.write("COMMIT;\n")
    with open(OUT / "plan_summary.csv", "w", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(
            [
                "country",
                "day",
                "snapshot",
                "had_snapshot",
                "backfilled",
                "consensus_valid_after",
                "stored_running",
                "consensus_in_country",
                "missing",
                "missing_after_exclusion",
                "added",
            ]
        )
        w.writerows(summary)
    per = Counter(r[0]["country"] for r in rows)
    print(f"回填 {len(rows)} 列：{dict(per)}，略過沒有 consensus 的 {len(skipped)} 天")
    for cc in SCAN_COUNTRIES:
        ds = sorted(d for c, d in bug_days if c == cc)
        runs = []
        for d in ds:
            prev = (dt.date.fromisoformat(d) - dt.timedelta(days=1)).isoformat()
            if runs and runs[-1][1] == prev:
                runs[-1][1] = d
            else:
                runs.append([d, d])
        text = ", ".join(a if a == b else f"{a} 到 {b}" for a, b in runs) or "無"
        print(f"  {cc} 漏收的日子：{text}")
    print(f"排除的中繼（正常的日子也不在快照裡）：{ {c: len(v) for c, v in exclude.items()} }")
    print(f"借不到 Pulse 紀錄的列：{sum(1 for _, _, b in rows if b is None)}")
    print(f"寫到 {OUT / 'backfill.sql'} 與 {OUT / 'plan_summary.csv'}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", choices=["verify", "plan"])
    ap.add_argument("--geoip", required=True, help="tor 附帶的 IPv4 GeoIP 檔")
    ap.add_argument(
        "--cache", type=Path, required=True, help="consensus 封存檔的目錄，沒有的月份會下載"
    )
    args = ap.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)
    geo = load_geoip(args.geoip)
    inputs = load_inputs()
    {"verify": cmd_verify, "plan": cmd_plan}[args.command](args, geo, inputs)


if __name__ == "__main__":
    main()
