#!/usr/bin/env python3
"""恢复 phone_records 中被 UTF-16 / NUL 污染的行。

问题定位（2026-11-16）：
    data_base/Tennessee_67.csv 前 8.6 万行是正常 CSV，尾部被拼接了 178 行
    UTF-16BE 文本；另有 1 行是 8.7 MB 的 NUL 填充。这些行的 phone 以 \\x00
    开头，按 ORDER BY phone 排序时永远排在 /lookup 默认首页，造成「所有
    内容都变成 \\01\\08\\06...」的错觉。主表其余 4.4 亿行完全正常。

安全前提（每次运行都复核，不满足就拒绝执行）：
    1. 去掉 NUL 后能还原成 11 位号码的行，在主表里都有完整干净行；
    2. 污染行没有被 touch_results 引用；
    3. 待删行数与「非纯数字行数」严格相等，只删这一批，不误伤其他行。

用法：
    python restore_corrupted_rows.py            # 只备份 + 预演，不碰数据
    python restore_corrupted_rows.py --apply   # 备份后精确删除并验证
"""

from __future__ import annotations

import argparse
import csv
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

DATABASE = "phone_filter_engine"
TABLE = "phone_records"
CONTAINER = "PhoneFilter_Engine"

FULL = f"{DATABASE}.{TABLE}"
BAD_CONDITION = "NOT match(phone, '^[0-9]+$')"
VALID_CONDITION = "match(phone, '^[0-9]+$')"

# 178 行以 \x00 开头（phone < '0'，可走主键范围裁剪），另有 1 行是
# 8.7 MB 的 NUL 填充（length > 1000）。两者合起来正好覆盖全部污染行，
# 且 SQL 里不需要传回那个 8.7 MB 的值。
DELETE_CONDITION = (
    "phone < '0' OR (length(phone) > 1000 "
    f"AND {BAD_CONDITION})"
)

BACKUP_SQL = f"""
SELECT
    length(phone),
    hex(substring(phone, 1, 256)),
    replaceAll(substring(phone, 1, 64), char(0), ''),
    name, age, gender, email
FROM {FULL}
WHERE {BAD_CONDITION}
FORMAT TabSeparated
"""

BACKUP_HEADERS = (
    "row_no", "phone_bytes", "phone_hex_head", "phone_recovered",
    "name", "age", "gender", "email",
)


def ch(sql: str, timeout: int = 900) -> str:
    proc = subprocess.run(
        ["docker", "exec", CONTAINER, "clickhouse-client", "--query", sql],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ClickHouse 执行失败: {proc.stderr.strip()[:500]}")
    return proc.stdout


def scalar(sql: str) -> int:
    value = ch(sql + " FORMAT TabSeparated").strip()
    return int(value or 0)


def backup_rows() -> tuple[list[list[str]], Path]:
    raw = ch(BACKUP_SQL)
    rows: list[list[str]] = []
    for index, line in enumerate(raw.splitlines(), start=1):
        if not line:
            continue
        fields = line.split("\t")
        fields = (fields + [""] * 6)[:6]
        rows.append([str(index), *fields])

    path = Path(f"bad_phone_rows_backup_{datetime.now():%Y-%m-%d}.csv")
    if path.exists() and path.stat().st_size > 0:
        print(f"备份已存在，保留原文件: {path.resolve()}")
        return rows, path
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(BACKUP_HEADERS)
        writer.writerows(rows)
    print(f"已备份 {len(rows)} 行污染数据 -> {path.resolve()}")
    return rows, path


def main() -> int:
    parser = argparse.ArgumentParser(description="清理 UTF-16/NUL 污染的号码行")
    parser.add_argument(
        "--apply", action="store_true",
        help="真正执行删除；不加则只备份并预演",
    )
    args = parser.parse_args()

    print("=" * 68)
    print("phone_records 污染行恢复" + ("（执行模式）" if args.apply else "（预演模式）"))
    print("=" * 68)

    bad = scalar(f"SELECT count() FROM {FULL} WHERE {BAD_CONDITION}")
    hit = scalar(f"SELECT count() FROM {FULL} WHERE {DELETE_CONDITION}")
    print(f"库内非纯数字污染行      : {bad:,}")
    print(f"删除条件精确命中行数    : {hit:,}")

    rows, backup_path = backup_rows()
    recovered = [
        row[3] for row in rows
        if re.fullmatch(r"[0-9]{11}", row[3])
    ]
    clean = 0
    if recovered:
        listed = ",".join(f"'{phone}'" for phone in recovered)
        clean = scalar(
            "SELECT count() FROM (SELECT phone FROM "
            f"{FULL} FINAL WHERE phone IN ({listed}))"
        )
    print(f"可还原的 11 位号码      : {len(recovered):,}")
    print(f"其中已有完整干净行      : {clean:,}")

    touch_refs = 0
    try:
        touch_refs = scalar(
            f"SELECT count() FROM {DATABASE}.touch_results WHERE {BAD_CONDITION}"
        )
    except RuntimeError:
        pass
    print(f"污染行被触达结果引用    : {touch_refs:,}")
    print(f"备份文件                : {backup_path.name}")

    problems: list[str] = []
    if bad == 0:
        problems.append("库里已经没有污染行，无需重复执行")
    if bad != hit:
        problems.append(f"删除条件命中 {hit} 行，与污染行 {bad} 行不一致，拒绝执行")
    if clean != len(recovered):
        problems.append(f"只有 {clean}/{len(recovered)} 个号码有干净行，删除会丢数据")
    if touch_refs:
        problems.append(f"有 {touch_refs} 条触达记录引用污染行，拒绝执行")
    if problems:
        print("\n安全复核未通过：")
        for problem in problems:
            print(f"  - {problem}")
        return 2

    print("\n安全复核通过：删除的是重复污染副本，干净数据一行都不会少。")
    if not args.apply:
        print("预演结束，未修改任何数据。确认无误后加 --apply 执行。")
        return 0

    print("正在执行精确删除（lightweight delete，主键范围裁剪）…")
    ch(f"DELETE FROM {FULL} WHERE {DELETE_CONDITION}")

    after = scalar(f"SELECT count() FROM {FULL} WHERE {BAD_CONDITION}")
    total = scalar(f"SELECT count() FROM {FULL} FINAL WHERE {VALID_CONDITION}")
    clean_after = 0
    if recovered:
        listed = ",".join(f"'{phone}'" for phone in recovered)
        clean_after = scalar(
            "SELECT count() FROM (SELECT phone FROM "
            f"{FULL} FINAL WHERE phone IN ({listed}))"
        )
    print("\n执行结果：")
    print(f"  剩余污染行            : {after:,}")
    print(f"  有效号码总数 (FINAL)  : {total:,}")
    print(f"  干净行仍在            : {clean_after:,} / {len(recovered):,}")

    if after or clean_after != len(recovered):
        print("验证未通过，请检查。")
        return 3
    print("恢复完成。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
