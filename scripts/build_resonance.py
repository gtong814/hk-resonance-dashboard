import argparse
import glob


def merge_parts(pattern="artifacts/part_*.json"):
    hkt = timezone(timedelta(hours=8))
    now_str = datetime.now(hkt).strftime("%Y-%m-%d %H:%M HKT")
    merged = []

    for path in sorted(glob.glob(pattern)):
        with open(path, "r", encoding="utf-8") as f:
            payload = json.load(f)
        merged.extend(payload.get("data", []))

    # 以 ticker 去重（保留較新或較完整的資料）
    dedup = {}
    for row in merged:
        dedup[row["ticker"]] = row
    results = list(dedup.values())

    if results:
        scores = pd.Series([r["raw_rs_score"] for r in results], dtype=float)
        ranks = scores.rank(pct=True)
        for idx, r in enumerate(results):
            r["rs_rating"] = int(max(1, min(99, round(float(ranks.iloc[idx]) * 99))))

        df_sec = pd.DataFrame([{"sec": r["sector_zh"], "rs": r["rs_rating"]} for r in results])
        sec_means = df_sec.groupby("sec")["rs"].mean()
        sec_ranks = sec_means.rank(pct=True)
        sec_rs_dict = {sec: int(max(1, min(99, round(float(val) * 99)))) for sec, val in sec_ranks.items()}

        for r in results:
            r["sector_rs"] = sec_rs_dict.get(r["sector_zh"], 50)

    save_outputs(results, now_str)
    generate_html(results, now_str)
    print(f"合併完成！共 {len(results)} 隻港股通股票。")


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--shard-index", type=int, default=0)
    parser.add_argument("--num-shards", type=int, default=1)
    parser.add_argument("--part-out", type=str, default="")
    parser.add_argument("--merge-parts", action="store_true")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    if args.merge_parts:
        merge_parts()
    else:
        watchlist = get_ggt_watchlist()
        items = sorted(watchlist.items(), key=lambda x: x[0])
        shard_items = [kv for idx, kv in enumerate(items) if idx % args.num_shards == args.shard_index]
        shard_watchlist = dict(shard_items)

        results = scan_all_stocks(shard_watchlist)
        if args.part_out:
            os.makedirs(os.path.dirname(args.part_out) or ".", exist_ok=True)
            with open(args.part_out, "w", encoding="utf-8") as f:
                json.dump({"shard": args.shard_index, "data": results}, f, ensure_ascii=False)
            print(f"分片 {args.shard_index}/{args.num_shards} 完成，輸出 {len(results)} 筆至 {args.part_out}")
        else:
            hkt = timezone(timedelta(hours=8))
            now_str = datetime.now(hkt).strftime("%Y-%m-%d %H:%M HKT")
            save_outputs(results, now_str)
            generate_html(results, now_str)
