import json
import os
import pandas as pd
import requests


def load_json_source(path_or_url: str, timeout: int = 25):
    """支援本機路徑或線上 URL 讀取 latest.json"""
    if path_or_url.startswith(("http://", "https://")):
        last_err = None
        for attempt in range(3):
            try:
                resp = requests.get(
                    path_or_url,
                    timeout=timeout,
                    headers={"User-Agent": "Mozilla/5.0"},
                )
                resp.raise_for_status()
                return resp.json()
            except Exception as exc:
                last_err = exc
        raise last_err
    with open(path_or_url, "r", encoding="utf-8") as f:
        return json.load(f)


def normalize_ticker(ticker: str) -> str:
    """統一港股代號格式為 5 位補零（例如 00700），方便跨 repo 對齊"""
    raw = str(ticker).upper().replace(".HK", "").strip()
    return raw.zfill(5) if raw.isdigit() else raw


def extract_records(payload) -> list[dict]:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("data", "stocks", "rows", "items"):
            if isinstance(payload.get(key), list):
                return payload[key]
    return []


def has_stop_signal(row: dict) -> bool:
    """依 hk-daily-stoploss-lab 常見欄位判斷是否有止損/賣出警示"""
    for key in (
        "stop_signal",
        "stoploss_signal",
        "alert",
        "exit_signal",
        "signal",
        "last_signal",
    ):
        val = str(row.get(key, "")).strip().lower()
        if any(
            tag in val
            for tag in ("stop", "sell", "exit", "止損", "賣出", "急升止盈", "trigger")
        ):
            return True
    if isinstance(row.get("triggered_traders"), list) and len(row["triggered_traders"]) > 0:
        return True
    if isinstance(row.get("stop_count"), (int, float)) and row["stop_count"] > 0:
        return True
    return False


def build_resonance_list(
    ma_band_source: str,
    stoploss_source: str,
    rs_min: int = 80,
    exclude_stop_signals: bool = True,
    out_json: str = "data/resonance_latest.json",
    out_csv: str = "data/resonance_latest.csv",
) -> pd.DataFrame:
    ma_payload = load_json_source(ma_band_source)
    sl_payload = load_json_source(stoploss_source)

    ma_rows = extract_records(ma_payload)
    sl_rows = extract_records(sl_payload)

    sl_map = {}
    for row in sl_rows:
        t = row.get("ticker") or row.get("code") or row.get("symbol")
        if t:
            sl_map[normalize_ticker(t)] = row

    matched = []
    for row in ma_rows:
        ticker = row.get("ticker") or row.get("code") or ""
        norm = normalize_ticker(ticker)
        if not norm:
            continue

        is_stage2 = bool(row.get("is_stage2", False))
        rs_rating = float(row.get("rs_rating", 0) or 0)
        trend = row.get("trend", 0)

        if not (is_stage2 and rs_rating >= rs_min):
            continue

        sl_row = sl_map.get(norm, {})
        stop_flag = has_stop_signal(sl_row) if sl_row else False
        if exclude_stop_signals and stop_flag:
            continue

        tags = sl_row.get("tags") or sl_row.get("groups") or []
        tags_str = ", ".join(str(x) for x in tags) if isinstance(tags, list) else str(tags)

        matched.append(
            {
                "ticker": ticker,
                "code5": norm,
                "name": row.get("name") or sl_row.get("name", ""),
                "sector_zh": row.get("sector_zh") or sl_row.get("sector_zh", ""),
                "price": row.get("price"),
                "chg_pct": row.get("chg_pct"),
                "rs_rating": rs_rating,
                "mansfield_rs": row.get("mansfield_rs"),
                "sector_rs": row.get("sector_rs"),
                "trend": trend,
                "last_signal": row.get("last_signal", ""),
                "sl_matched": bool(sl_row),
                "stop_flag": stop_flag,
                "sl_tags": tags_str,
            }
        )

    df = pd.DataFrame(matched)
    if not df.empty:
        df = df.sort_values(
            by=["sl_matched", "rs_rating", "mansfield_rs"],
            ascending=[False, False, False],
            na_position="last",
        ).reset_index(drop=True)

    os.makedirs(os.path.dirname(out_json) or ".", exist_ok=True)
    updated_at = (
        ma_payload.get("updated_at")
        if isinstance(ma_payload, dict) and ma_payload.get("updated_at")
        else pd.Timestamp.now(tz="Asia/Hong_Kong").strftime("%Y-%m-%d %H:%M HKT")
    )

    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(
            {
                "updated_at": updated_at,
                "filters": {
                    "is_stage2": True,
                    "rs_min": rs_min,
                    "exclude_stop_signals": exclude_stop_signals,
                },
                "count": len(df),
                "data": df.to_dict(orient="records") if not df.empty else [],
            },
            f,
            ensure_ascii=False,
            indent=2,
        )

    if not df.empty:
        df.to_csv(out_csv, index=False, encoding="utf-8-sig")

    return df


if __name__ == "__main__":
    MA_BAND_SOURCE = "https://gtong814.github.io/hk-ma-band-dashboard/data/latest.json"
    STOPLOSS_SOURCE = "https://gtong814.github.io/hk-daily-stoploss-lab/data/latest.json"

    df_res = build_resonance_list(
        ma_band_source=MA_BAND_SOURCE,
        stoploss_source=STOPLOSS_SOURCE,
        rs_min=80,
        exclude_stop_signals=True,
    )
    print(f"共篩選出 {len(df_res)} 隻共振股票。")
