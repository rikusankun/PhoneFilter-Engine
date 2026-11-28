#!/usr/bin/env python3
"""按业务优先级「触达已开客 > 触达有效 > 触达无效」把 touch_results 重建成严格互斥的三类。

背景
----
现有分类是「后写覆盖」：同一个号码出现在多个源文件时，最终类别由上传先后决定，
而不是业务优先级。本脚本以 data_delete/ 下三个源文件为准，重新做互斥归类：

    opened  = 开客文件
    valid   = 有效文件 - 开客文件          （从开客中剔除）
    invalid = 无效文件 - 有效文件 - 开客文件 （从有效、开客中剔除）

三类两两交集为空，并集 = 所有源文件号码。

安全设计
--------
* 默认 **dry-run**：只打印现状与重建后的对比数字，绝不写库。
* 必须显式加 `--apply` 才会执行。
* 执行时新建一张影子表写入并校验，校验全部通过后用原子 RENAME 交换；
  原表重命名为备份表保留，不删除任何数据。
* 任何一步失败，原表都保持原样。

用法
----
    python rebuild_touch_results.py                 # 预演（默认，安全）
    python rebuild_touch_results.py --apply        # 真正重建
    python rebuild_touch_results.py --apply --source-dir D:/some/dir

回滚（万一需要）
----------------
    docker exec PhoneFilter_Engine clickhouse-client --query \
      "DROP TABLE phone_filter_engine.touch_results; \
       RENAME TABLE phone_filter_engine.<备份表名> TO phone_filter_engine.touch_results"
"""

from __future__ import annotations

import argparse
import io
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from import_data import CONTAINER, DATABASE, _CREATE_NO_WINDOW, escape_tsv

TABLE = "touch_results"
PHONE_MIN_DIGITS = 7
PHONE_MAX_DIGITS = 15

# 与 server.py 的 CATEGORY_RANK 保持一致：数值越大越优先
CATEGORY_RANK = {
    "触达无效": 0,
    "触达有效": 1,
    "触达已开客": 2,
}
SOURCE_FILES = {
    "触达无效": "invalid_customers.txt",
    "触达有效": "valid_customers.txt",
    "触达已开客": "opened_customers.txt",
}


def ch(sql: str, data: bytes | None = None) -> str:
    """在容器内执行 clickhouse-client，返回 stdout。"""
    proc = subprocess.run(
        ["docker", "exec", "-i", CONTAINER, "clickhouse-client", "--query", sql],
        input=data,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=_CREATE_NO_WINDOW,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            proc.stderr.decode("utf-8", "replace").strip()
            or f"clickhouse-client 退出码 {proc.returncode}"
        )
    return proc.stdout.decode("utf-8", "replace")


def digits_only(value: str) -> str | None:
    """与 server.digits_only 完全一致的清洗规则。"""
    text = value.strip().lstrip("\ufeff")
    if re.fullmatch(r"\d+\.0+", text):
        text = text.split(".", 1)[0]
    digits = re.sub(r"\D", "", text)
    if PHONE_MIN_DIGITS <= len(digits) <= PHONE_MAX_DIGITS:
        return digits
    return None


def collect_phones(path: Path) -> set[str]:
    """逐行按逗号切分抽取号码并去重，与 server.collect_phones_text 一致。"""
    found: set[str] = set()
    with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as f:
        for line in f:
            for part in line.split(","):
                phone = digits_only(part)
                if phone:
                    found.add(phone)
    return found


def load_sources(folder: Path) -> dict[str, set[str]]:
    result: dict[str, set[str]] = {}
    for label, filename in SOURCE_FILES.items():
        path = folder / filename
        if not path.is_file():
            raise FileNotFoundError(f"找不到源文件：{path}")
        result[label] = collect_phones(path)
    return result


def exclusive_sets(sources: dict[str, set[str]]) -> dict[str, set[str]]:
    """按优先级互斥归类：高优先级号码从所有低优先级集合里彻底剔除。"""
    opened = set(sources["触达已开客"])
    valid = set(sources["触达有效"]) - opened
    invalid = set(sources["触达无效"]) - sources["触达有效"] - opened
    return {
        "触达已开客": opened,
        "触达有效": valid,
        "触达无效": invalid,
    }


def assert_exclusive(sets: dict[str, set[str]]) -> None:
    labels = list(sets)
    for i, a in enumerate(labels):
        for b in labels[i + 1:]:
            overlap = sets[a] & sets[b]
            if overlap:
                raise AssertionError(f"{a} 与 {b} 仍有 {len(overlap)} 个交集")
    union: set[str] = set()
    for values in sets.values():
        union |= values
    if len(union) != sum(len(v) for v in sets.values()):
        raise AssertionError("并集大小与三类之和不一致")


def current_db_stats() -> dict[str, int]:
    """读取库内每个号码当前生效类别（argMax 口径）的分布。"""
    sql = (
        f"SELECT state, count() FROM ("
        f"SELECT phone, argMax(category, updated_at) AS state "
        f"FROM {DATABASE}.{TABLE} GROUP BY phone"
        f") GROUP BY state FORMAT TabSeparated"
    )
    result: dict[str, int] = {}
    for line in ch(sql).splitlines():
        parts = line.split("\t")
        if len(parts) == 2:
            result[parts[0]] = int(parts[1])
    return result


def render_tsv(label: str, phones: set[str], moment: datetime) -> bytes:
    stamp = moment.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
    buffer = io.StringIO()
    for phone in sorted(phones):
        buffer.write(f"{escape_tsv(phone)}\t{escape_tsv(label)}\t{stamp}\n")
    return buffer.getvalue().encode("utf-8")


def apply_rebuild(sets: dict[str, set[str]], batch_size: int) -> str:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    shadow = f"{TABLE}_new_{stamp}"
    backup = f"{TABLE}_bak_{stamp}"

    exists = ch(
        f"SELECT count() FROM system.tables "
        f"WHERE database = '{DATABASE}' AND name = '{TABLE}' FORMAT TabSeparated"
    ).strip()
    if exists != "1":
        raise RuntimeError(f"{DATABASE}.{TABLE} 不存在，无法重建")

    # 1) 影子表：完全复制原表结构（含 ReplacingMergeTree 引擎），先不碰原表
    ch(f"CREATE TABLE {DATABASE}.{shadow} AS {DATABASE}.{TABLE}")
    print(f"  影子表已创建：{DATABASE}.{shadow}")

    try:
        # 2) 写入时间严格递增，且三类按优先级从低到高写，保证 argMax 结果确定
        raw_max = ch(f"SELECT max(updated_at) FROM {DATABASE}.{TABLE}").strip()
        moment = datetime.now(timezone.utc).replace(tzinfo=None)
        try:
            old_max = datetime.strptime(raw_max[:23], "%Y-%m-%d %H:%M:%S.%f")
            if moment <= old_max:
                moment = old_max + timedelta(seconds=1)
        except ValueError:
            pass

        for label in sorted(sets, key=lambda k: CATEGORY_RANK[k]):
            phones = sorted(sets[label])
            for start in range(0, len(phones), batch_size):
                chunk = set(phones[start:start + batch_size])
                payload = render_tsv(label, chunk, moment)
                ch(
                    f"INSERT INTO {DATABASE}.{shadow} "
                    f"(phone, category, updated_at) FORMAT TabSeparated",
                    data=payload,
                )
            moment += timedelta(seconds=1)
            print(f"  {label}: 写入 {len(phones):,} 个")

        ch(f"OPTIMIZE TABLE {DATABASE}.{shadow} FINAL")

        # 3) 影子表自检：三类互斥、总数吻合、无重复号码
        check_sql = (
            f"SELECT state, count() FROM ("
            f"SELECT phone, argMax(category, updated_at) AS state "
            f"FROM {DATABASE}.{shadow} GROUP BY phone"
            f") GROUP BY state FORMAT TabSeparated"
        )
        got: dict[str, int] = {}
        for line in ch(check_sql).splitlines():
            parts = line.split("\t")
            if len(parts) == 2:
                got[parts[0]] = int(parts[1])
        expected = {label: len(phones) for label, phones in sets.items()}
        if got != expected:
            raise AssertionError(f"影子表校验失败：期望 {expected}，实际 {got}")
        dup = ch(
            f"SELECT count() FROM (SELECT phone FROM {DATABASE}.{shadow} "
            f"GROUP BY phone HAVING count() > 1) FORMAT TabSeparated"
        ).strip()
        if dup != "0":
            raise AssertionError(f"影子表存在 {dup} 个重复号码")
        print("  影子表校验通过：三类互斥、数量吻合、无重复")

        # 4) 原子交换：原表改名保留为备份，影子表上位
        ch(
            f"RENAME TABLE {DATABASE}.{TABLE} TO {DATABASE}.{backup}, "
            f"{DATABASE}.{shadow} TO {DATABASE}.{TABLE}"
        )
        print(f"  原表已保留为备份：{DATABASE}.{backup}")
        return backup
    except Exception:
        # 出错时清理影子表，原表从未被改动
        try:
            ch(f"DROP TABLE IF EXISTS {DATABASE}.{shadow}")
            print("  已清理未启用的影子表；原表保持原样")
        except Exception:
            pass
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="按业务优先级重建互斥触达分类")
    parser.add_argument("--apply", action="store_true", help="真正写库；省略则只预演")
    parser.add_argument("--source-dir", default="data_delete", help="三个源 TXT 所在目录")
    parser.add_argument("--batch-size", type=int, default=100_000, help="每批 INSERT 行数")
    args = parser.parse_args(argv)

    folder = Path(args.source_dir)
    try:
        sources = load_sources(folder)
    except (FileNotFoundError, OSError) as exc:
        print(f"读取源文件失败：{exc}", file=sys.stderr)
        return 2

    sets = exclusive_sets(sources)
    assert_exclusive(sets)

    print("=" * 72)
    print(f"源文件目录：{folder.resolve()}")
    print("- 源文件号码数（未互斥）")
    for label, phones in sources.items():
        print(f"    {label}: {len(phones):,}")
    print("- 按优先级互斥归类后（本脚本将写入的数字）")
    for label in ("触达已开客", "触达有效", "触达无效"):
        print(f"    {label}: {len(sets[label]):,}")
    total = sum(len(v) for v in sets.values())
    print(f"    合计      : {total:,}（三类无交集）")

    try:
        before = current_db_stats()
        print("- 库内现状（每个号码取最新类别）")
        for label, count in sorted(before.items(), key=lambda kv: -kv[1]):
            print(f"    {label}: {count:,}")
        print(f"    合计      : {sum(before.values()):,}")
        print(f"- 重建后净变化：{total - sum(before.values()):+,} 个号码")
    except Exception as exc:
        print(f"- 库内现状读取失败（不影响预演）：{exc}")

    if not args.apply:
        print("=" * 72)
        print("DRY-RUN：未对数据库做任何改动。确认无误后加 --apply 执行。")
        return 0

    print("=" * 72)
    print("开始重建（原表会先被复制为备份，校验通过才原子交换）…")
    try:
        backup = apply_rebuild(sets, args.batch_size)
    except Exception as exc:
        print(f"重建失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        print("原表未被修改，数据完好。", file=sys.stderr)
        return 1

    print("=" * 72)
    print(f"重建完成。备份表：{DATABASE}.{backup}")
    print("请刷新看板（点「刷新」按钮）核对数字。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
