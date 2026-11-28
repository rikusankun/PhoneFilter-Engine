#!/usr/bin/env python3
"""号码查询服务。页面在 / ，接口是 /lookup 和 /export。"""

import asyncio
import csv
import io
import re
import subprocess
import sys
import threading
import time
import uuid
import zipfile
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, IO

from ch_pool import get_pool, close_pool
import clickhouse_connect
import openpyxl
import pandas as pd
from fastapi import FastAPI, File, Query, UploadFile
from fastapi.exceptions import HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.concurrency import iterate_in_threadpool

from import_data import (
    BATCH_SIZE,
    CONTAINER,
    DATABASE,
    GENERIC_NULLS,
    HOST,
    INSERT_SQL,
    NAME_NULLS,
    PHONE_NULLS,
    PORT,
    TABLE,
    USER,
    _CREATE_NO_WINDOW,
    cell,
    coerce_record,
    connect,
    dedup_report,
    escape_tsv,
    load_phone_snapshot,
    parse_age,
    parse_money,
    parse_string,
    render_tsv,
    resolve_indexes,
)
from lead_scoring import compute_score, invalidate_weights_cache
from line_type import detect_line_type
from merge_records import merge_records, records_differ, compute_merged_score
from tags import compute_tags, compute_tags_from_record

WEB_DIR = Path(__file__).resolve().parent / "web"
ROW_LIMIT = 100
COLUMNS = (
    "phone",
    "name",
    "age",
    "gender",
    "estimated_value",
    "estimated_equity",
    "last_sale_amount",
    "last_sale_date",
    "email",
    "ownership_type",
    "occupancy_type",
    "lead_score",
    "score_band",
    "line_type",
    "tags",
)
INT_COLUMNS = {"age", "estimated_value", "estimated_equity", "last_sale_amount", "lead_score"}

from contextlib import asynccontextmanager


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Startup
    yield
    # Shutdown
    close_pool()


app = FastAPI(title="Phone Filter Lookup", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")

# HTTP 客户端（用于导出/流式查询加速通道，拿不到就走 docker exec 游标）
# 8123 未监听、认证失败、Docker 尚未就绪都不该让整个服务起不来。
http_client = None
try:
    candidate = clickhouse_connect.get_client(
        host=HOST,
        port=PORT,
        username=USER,
        password="clickhouse",
        connect_timeout=10,
        send_receive_timeout=3600,
    )
    candidate.command("SELECT 1")
    http_client = candidate
except Exception:
    http_client = None

# Get connection pool
db_pool = get_pool()
db = db_pool.get_client()

CSV_BATCH = 1000
_TSV_ESCAPES = {
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "0": "\0",
    "b": "\b",
    "f": "\f",
    "'": "'",
    "\\": "\\",
}


def quote_string(value: str) -> str:
    escaped = (
        value.replace("\\", "\\\\")
        .replace("'", "\\'")
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
        .replace("\0", "")
    )
    return f"'{escaped}'"


# 底库里曾混入极少量 UTF-16/NUL 污染行：phone 以 \x00 开头，最夸张的一行
# 是 8.7 MB 的 NUL 填充。因为查询按 ORDER BY phone 排序，它们永远排在最前，
# 默认首页 100 条会全部变成乱码。所有读 phone_records 的 SQL 统一挂这条过滤，
# 让污染行不再出现在 /lookup、/export、/stats 的任何结果里。
VALID_PHONE_SQL = "match(phone, '^[0-9]+$')"

# ---------------------------------------------------------------------------
# 号码可信度口径（本次修正的核心）
#
# phone_records 是按 NPA-NXX 万号段枚举出来的「号码池」，不是运营商放号清单：
# 4.43 亿里约 2.80 亿是纯号码空壳，区号/局号规则实测 100% 合法，靠格式筛不掉；
# 而「无属性」并不能证明号码未放号，所以也不能把 2.8 亿行直接 DELETE。
# 正确做法是把「库存口径」和「可用线索口径」拆开，且只保留一处定义：
# /lookup、/export、/stats 全部走 profile_clause()，避免各出口分母不一致。
#
#   all       全量号码池（默认，兼容原有看板总量）
#   named     至少带姓名 → 排除纯号码空壳
#   verified  完整档案：姓名 + 邮箱 + 年龄 + 房产估值
#   reachable 在 verified 基础上回洗触达结果：剔除「触达无效」，
#             并强制保留「触达有效 / 已开客」白名单（即使属性不全，
#             真实有效的号码也不能被属性条件误杀）
#   untouched 在 verified 基础上排除所有「已经触达过」的号码（含发过短信
#             但结果未定的那批），专用于生成待呼名单，避免重复外呼
#
# 这样每上传一次触达结果，reachable 口径自动变准，形成闭环，无需改业务数据。
#
# 触达状态分两层，不要混为一谈：
#   number_pool.status = '已触达'  → 触达动作已发生，但结果未定（没聊成，
#                                    不算有效/无效/开客，也没判定是否符合标准）
#   touch_results.category         → 三类明确结果，彼此严格互斥
# 前者是「碰过没」，后者是「碰出什么结果」，所以两者独立、不互斥。
# ---------------------------------------------------------------------------
PROFILE_LABELS = {
    "all": "全量号码池",
    "named": "有姓名线索",
    "verified": "完整档案",
    # reachable 是「质量口径」：只按结果好坏筛，可能包含已经触达过的号码。
    # 要生成待呼名单必须用 untouched，别把两者混用。
    "reachable": "可触达（质量口径·含已触达）",
    "untouched": "未触达（待呼）",
}
PROFILES = tuple(PROFILE_LABELS)
NAMED_SQL = "name != ''"
VERIFIED_SQL = "name != '' AND email != '' AND age > 0 AND estimated_value > 0"
TOUCHED_LABEL = "已触达"


def _marked_phone_tables() -> dict[str, str]:
    """返回当前存在的标记表及状态列，供口径层与联查层共用。"""
    found: dict[str, str] = {}
    for table, column in (("touch_results", "category"), ("number_pool", "status")):
        try:
            if not table_exists(table):
                continue
            names = table_columns(table)
            if "phone" not in names or column not in names:
                continue
        except Exception:
            continue
        found[table] = column
    return found


def _touched_phones_sql(tables: dict[str, str] | None = None) -> str | None:
    """所有「已经触达过」的号码 = 结果表 ∪ 触达池，按号码去重。"""
    tables = tables if tables is not None else _marked_phone_tables()
    parts = [
        f"SELECT phone FROM {DATABASE}.{ident(table)} GROUP BY phone"
        for table in tables
    ]
    if not parts:
        return None
    return " UNION DISTINCT ".join(parts)


def _touch_state_sql() -> str | None:
    """把触达表按号码折叠成唯一状态；表不存在或缺列时返回 None。

    与 touch_snapshot() / lookup_sql() 保持同一 argMax(category, updated_at) 口径，
    保证「一个号码只属于一类」，不会出现既被剔除又被白名单救回的矛盾。
    """
    try:
        if not table_exists("touch_results"):
            return None
        names = table_columns("touch_results")
        if "phone" not in names or "category" not in names:
            return None
    except Exception:
        return None
    picked = "argMax(category, updated_at)" if "updated_at" in names else "any(category)"
    return f"SELECT phone, {picked} AS c FROM {DATABASE}.touch_results GROUP BY phone"


def profile_clause(profile: str) -> str:
    """生成统一的号码口径 WHERE 片段。所有读取链路必须调用这里，禁止各写一套。"""
    if profile == "named":
        return NAMED_SQL
    if profile == "verified":
        return VERIFIED_SQL
    if profile == "reachable":
        marks = _touch_state_sql()
        if marks is None:
            return VERIFIED_SQL  # 触达表尚未建立时退化为纯属性口径
        invalid = f"SELECT phone FROM ({marks}) WHERE c = '触达无效'"
        whitelist = (
            f"SELECT phone FROM ({marks}) "
            "WHERE c IN ('触达有效', '触达已开客')"
        )
        return (
            f"(({VERIFIED_SQL} AND phone NOT IN ({invalid})) "
            f"OR phone IN ({whitelist}))"
        )
    if profile == "untouched":
        # 待呼名单：完整档案且从未触达过。这里刻意不复用 reachable 的白名单，
        # 因为「已判有效/已开客」的号码显然也碰过了，不应出现在待呼池里。
        touched = _touched_phones_sql()
        if touched is None:
            return VERIFIED_SQL
        return f"({VERIFIED_SQL} AND phone NOT IN ({touched}))"
    return ""


def build_where(
    phone: str,
    gender: str,
    age_min: int | None,
    age_max: int | None,
    profile: str = "all",
    score_min: int | None = None,
    score_max: int | None = None,
    score_band: str | None = None,
    tags: str | None = None,
) -> str:
    clauses = [VALID_PHONE_SQL, "dictHas('jubao.npa_us_dict', toUInt16(substr(phone, 2, 3))) = 1"]
    tier = profile_clause(profile)
    if tier:
        clauses.append(tier)
    if phone:
        clauses.append(f"startsWith(phone, {quote_string(phone)})")
    if gender:
        clauses.append(f"lowerUTF8(gender) = lowerUTF8({quote_string(gender)})")
    if age_min is not None:
        clauses.append(f"age >= {age_min}")
    if age_max is not None:
        clauses.append(f"age <= {age_max}")
    if score_min is not None:
        clauses.append(f"lead_score >= {score_min}")
    if score_max is not None:
        clauses.append(f"lead_score <= {score_max}")
    if score_band:
        clauses.append(f"score_band = {quote_string(score_band)}")
    if tags:
        # Filter by tags - array contains all specified tags
        for tag in tags.split(","):
            tag = tag.strip()
            if tag:
                clauses.append(f"has(tags, {quote_string(tag)})")
    return " AND ".join(clauses)


def read_filters(
    phone: str,
    gender: str,
    age_min: int | None,
    age_max: int | None,
    profile: str = "all",
    score_min: int | None = None,
    score_max: int | None = None,
    score_band: str | None = None,
    tags: str | None = None,
) -> tuple[str, str, int | None, int | None, str, int | None, int | None, str | None, str | None]:
    phone = phone.strip()
    gender = gender.strip()
    profile = (profile or "all").strip().lower()
    if profile not in PROFILES:
        raise HTTPException(
            status_code=400,
            detail=f"号码口径只能是: {', '.join(PROFILES)}",
        )
    if len(phone) > 32:
        raise HTTPException(status_code=400, detail="号码最长 32 位")
    if len(gender) > 32:
        raise HTTPException(status_code=400, detail="性别最长 32 位")
    if age_min is not None and age_max is not None and age_min > age_max:
        raise HTTPException(status_code=400, detail="最小年龄不能大于最大年龄")
    if score_min is not None and score_max is not None and score_min > score_max:
        raise HTTPException(status_code=400, detail="最小评分不能大于最大评分")
    if tags:
        tags = tags.strip()
    return phone, gender, age_min, age_max, profile, score_min, score_max, score_band, tags


def select_sql(where: str) -> str:
    return (
        f"SELECT {', '.join(COLUMNS)} FROM {DATABASE}.{TABLE} "
        f"WHERE {where} ORDER BY phone"
    )


def table_columns(table: str) -> set[str]:
    result = db.query(
        "SELECT name FROM system.columns "
        f"WHERE database = {quote_string(DATABASE)} "
        f"AND `table` = {quote_string(table)}"
    )
    rows = result.result_rows
    return {str(row[0]) for row in rows}


def touch_join_sql() -> str | None:
    """生成 (phone, category) 子查询，供 /lookup 显示触达状态。

    touch_results 的三类结果优先；只在 number_pool 里的号码（发过短信、
    没聊成、不算有效/无效/开客）显示「已触达」，不与三类互斥。
    两表都是小表，用号码并集 + 两次 LEFT JOIN，语义比 UNION ALL 聚合更稳。
    """
    try:
        tables = _marked_phone_tables()
        if not tables:
            return None
        has_result = "touch_results" in tables
        has_pool = "number_pool" in tables
        result_pick = (
            "argMax(category, updated_at)"
            if "updated_at" in table_columns("touch_results") else "any(category)"
        ) if has_result else ""
        pool_pick = (
            "argMax(status, updated_at)"
            if "updated_at" in table_columns("number_pool") else "any(status)"
        ) if has_pool else ""
    except Exception:
        return None

    r = f"{DATABASE}.touch_results"
    p = f"{DATABASE}.number_pool"
    if has_result and not has_pool:
        return f"SELECT phone, {result_pick} AS category FROM {r} GROUP BY phone"
    if has_pool and not has_result:
        return (
            f"SELECT phone, '{TOUCHED_LABEL}' AS category FROM ("
            f"SELECT phone, {pool_pick} AS s FROM {p} GROUP BY phone"
            f") WHERE s != ''"
        )
    return (
        f"SELECT u.phone AS phone, "
        f"if(ifNull(rj.category, '') != '', rj.category, "
        f"if(ifNull(pj.s, '') != '', '{TOUCHED_LABEL}', '')) AS category "
        f"FROM ("
        f"SELECT phone FROM {r} GROUP BY phone "
        f"UNION DISTINCT "
        f"SELECT phone FROM {p} GROUP BY phone"
        f") AS u "
        f"LEFT JOIN (SELECT phone, {result_pick} AS category FROM {r} GROUP BY phone) AS rj "
        f"ON u.phone = rj.phone "
        f"LEFT JOIN (SELECT phone, {pool_pick} AS s FROM {p} GROUP BY phone) AS pj "
        f"ON u.phone = pj.phone"
    )


def lookup_sql(where: str) -> str:
    fields = ", ".join(COLUMNS)
    unmatched = quote_string("未触达")
    limited = (
        f"SELECT {fields} FROM {DATABASE}.{TABLE} "
        f"WHERE {where} ORDER BY phone LIMIT {ROW_LIMIT}"
    )
    joined = touch_join_sql()
    if joined is None:
        return f"SELECT {fields}, {unmatched} AS status FROM ({limited})"
    picked = ", ".join(f"p.{column}" for column in COLUMNS)
    return (
        f"SELECT {picked}, "
        f"if(ifNull(t.category, '') = '', {unmatched}, t.category) AS status "
        f"FROM ({limited}) AS p "
        f"LEFT JOIN ({joined}) AS t ON p.phone = t.phone "
        f"ORDER BY p.phone"
    )


def unescape_tsv(value: str) -> str:
    if "\\" not in value:
        return value
    pieces: list[str] = []
    index = 0
    while index < len(value):
        if value[index] == "\\" and index + 1 < len(value):
            pieces.append(_TSV_ESCAPES.get(value[index + 1], value[index + 1]))
            index += 2
            continue
        pieces.append(value[index])
        index += 1
    return "".join(pieces)


def docker_row_cursor(sql: str) -> Iterator[tuple]:
    """容器内 clickhouse-client 的 stdout 游标，读一行吐一行。"""
    proc = subprocess.Popen(
        [
            "docker",
            "exec",
            "-i",
            CONTAINER,
            "clickhouse-client",
            "--query",
            sql + "\nFORMAT TabSeparated",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=_CREATE_NO_WINDOW,
    )
    assert proc.stdout is not None
    assert proc.stderr is not None
    errors: list[bytes] = []

    def drain_stderr() -> None:
        errors.append(proc.stderr.read())  # type: ignore[union-attr]

    thread = threading.Thread(target=drain_stderr, daemon=True)
    thread.start()
    try:
        for raw_line in proc.stdout:
            line = raw_line.decode("utf-8").rstrip("\r\n")
            if not line:
                continue
            yield tuple(unescape_tsv(field) for field in line.split("\t"))
        proc.wait()
        thread.join(timeout=5)
        if proc.returncode != 0:
            message = errors[0].decode("utf-8", "replace").strip() if errors else ""
            raise RuntimeError(message or f"clickhouse-client 退出码 {proc.returncode}")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        if thread.is_alive():
            thread.join(timeout=2)


def stream_rows(sql: str) -> Iterator[tuple]:
    """ClickHouse 流式游标。禁止把整次查询结果装进列表。"""
    if http_client is not None:
        with http_client.query_rows_stream(sql) as cursor:
            yield from cursor
        return
    yield from docker_row_cursor(sql)


def encode_csv(rows: list[tuple]) -> bytes:
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="\n").writerows(rows)
    return buffer.getvalue().encode("utf-8")


def csv_stream(sql: str) -> Iterator[bytes]:
    cursor = stream_rows(sql)
    try:
        batch: list[tuple] = []
        wrote_header = False
        for row in cursor:
            if not wrote_header:
                yield encode_csv([COLUMNS])
                wrote_header = True
            batch.append(tuple("" if value is None else value for value in row))
            if len(batch) >= CSV_BATCH:
                yield encode_csv(batch)
                batch.clear()
        if not wrote_header:
            yield encode_csv([COLUMNS])
        elif batch:
            yield encode_csv(batch)
    finally:
        close = getattr(cursor, "close", None)
        if close is not None:
            close()


def ident(name: str) -> str:
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        raise ValueError(name)
    return f"`{name}`"


def table_exists(name: str) -> bool:
    count = int(db.command(
        "SELECT count() FROM system.tables "
        f"WHERE database = {quote_string(DATABASE)} AND name = {quote_string(name)}"
    ))
    return count > 0


def status_column(table: str) -> str | None:
    result = db.query(
        "SELECT name FROM system.columns "
        f"WHERE database = {quote_string(DATABASE)} AND `table` = {quote_string(table)}"
    )
    rows = result.result_rows
    names = {str(row[0]) for row in rows}
    for candidate in ("status", "state", "pool_status", "touch_status", "result_status", "stage"):
        if candidate in names:
            return candidate
    return None


def count_status(primary: str, fallback: str, label: str) -> int:
    """表不存在就当 0。存在则按 status 字段统计对应状态。"""
    try:
        for table in (primary, fallback):
            if not table_exists(table):
                continue
            column = status_column(table)
            if column is None:
                continue
            return int(db.command(
                f"SELECT count() FROM {DATABASE}.{ident(table)} "
                f"WHERE {ident(column)} = {quote_string(label)}"
            ))
    except Exception:
        return 0
    return 0


def as_record(raw: tuple) -> dict:
    record: dict[str, str | int] = {}
    for column, value in zip(COLUMNS, raw):
        if column in INT_COLUMNS:
            # Ensure we handle empty strings and None for int conversion
            val = value or 0
            record[column] = int(val) if val != "" else 0
        else:
            record[column] = "" if value is None else str(value)
    raw_status = raw[len(COLUMNS)] if len(raw) > len(COLUMNS) else "未触达"
    status = "" if raw_status is None else str(raw_status).strip()
    record["status"] = status or "未触达"
    return record


# ---------------------------------------------------------------------------
# 数据看板统计
#
# phone_records 现在有 4.4 亿行：FINAL 聚合实测约 4.7s，uniqExact(phone) 直接 OOM。
# 所以这里用「一次 countIf 聚合拿齐所有指标 + 后台缓存 + 启动即预热」，
# 页面请求永远读缓存，只有手动刷新才同步重算。
# ---------------------------------------------------------------------------

STATS_TTL_SECONDS = 60.0
AGE_BUCKETS = ("18-30", "31-45", "46-60", "61-75", "76+")

DASHBOARD_AGG_SQL = f"""
SELECT
    count(),
    countIf(phone != ''),
    countIf(name != ''),
    countIf(email != ''),
    countIf(lowerUTF8(gender) = 'female'),
    countIf(lowerUTF8(gender) = 'male'),
    countIf(age = 0),
    countIf(age >= 1 AND age < 18),
    countIf(age >= 18 AND age <= 30),
    countIf(age >= 31 AND age <= 45),
    countIf(age >= 46 AND age <= 60),
    countIf(age >= 61 AND age <= 75),
    countIf(age >= 76),
    countIf(name != '' AND email != '' AND age > 0 AND estimated_value > 0),
    countIf(name = '' AND email = '' AND age = 0)
FROM {{source}}
WHERE {VALID_PHONE_SQL}
"""

_stats_lock = threading.Lock()
_stats_payload: dict | None = None
_stats_updated = 0.0
_stats_refreshing = False


def _agg_row(final: bool, client) -> list[int]:
    source = f"{DATABASE}.{TABLE}"
    sql = DASHBOARD_AGG_SQL.format(source=source)
    result = client.query(sql)
    rows = result.result_rows
    if not rows:
        raise RuntimeError("统计查询没有返回任何行")
    return [int(value) for value in rows[0]]


def touch_snapshot(client) -> dict:
    """触达表还没建时直接全 0，避免为几个字段各发一轮 system.tables 查询。"""
    zeros = {
        "touched": 0,
        "pending_assign": 0,
        "pending_touch": 0,
        "touch_valid": 0,
        "touch_invalid": 0,
        "touch_opened": 0,
        # 发过短信但没聊成、结果未定：在 number_pool 里，不在三类里。
        "touch_undecided": 0,
        "pool_total": 0,
    }
    try:
        present = [name for name in ("touch_results", "number_pool") if table_exists(name)]
    except Exception:
        return zeros
    if not present:
        return zeros

    label_keys = {
        "待分配": "pending_assign",
        "待触达": "pending_touch",
        "触达有效": "touch_valid",
        "触达无效": "touch_invalid",
        "触达已开客": "touch_opened",
    }
    fallback_touched = 0
    for table in present:
        names = table_columns(table)
        if "phone" not in names:
            continue
        column = next(
            (name for name in ("category", "status", "state", "pool_status", "touch_status",
                               "result_status", "stage")
             if name in names),
            None,
        )
        if column is None:
            continue
        # 先按号码折叠成唯一状态，再分组计数。ReplacingMergeTree 在合并前
        # 同一号码会存在多行，直接 GROUP BY category 会把一个号码算进两类。
        # 这里与 /lookup 完全统一用 argMax(状态, updated_at)，保证三类互斥。
        picked = (
            f"argMax({ident(column)}, updated_at)" if "updated_at" in names
            else f"any({ident(column)})"
        )
        try:
            result = client.query(
                f"SELECT state, count() FROM ("
                f"SELECT phone, {picked} AS state "
                f"FROM {DATABASE}.{ident(table)} GROUP BY phone"
                f") GROUP BY state"
            )
            rows = result.result_rows
        except Exception:
            continue
        fallback_touched = max(fallback_touched, sum(int(count) for _, count in rows))
        for label, count in rows:
            key = label_keys.get(str(label))
            if key:
                zeros[key] += int(count)

    # 「已触达」是两表号码的并集，不是 max：结果文件和触达池可能各传了一批
    # 不重叠的号码，取 max 会低估总触达量。
    union = " UNION DISTINCT ".join(
        f"SELECT phone FROM {DATABASE}.{ident(table)} GROUP BY phone"
        for table in present
    )
    try:
        zeros["touched"] = int(client.command(f"SELECT count() FROM ({union})"))
    except Exception:
        zeros["touched"] = fallback_touched

    # 未定性 = 触达池号码数 − 其中已有明确结果的号码数。
    if "number_pool" in present:
        pool = f"{DATABASE}.number_pool"
        try:
            pool_total = int(client.command(
                f"SELECT count() FROM (SELECT phone FROM {pool} GROUP BY phone)"
            ))
            zeros["pool_total"] = pool_total
            with_result = 0
            if "touch_results" in present:
                with_result = int(db.command(
                    f"SELECT count() FROM (SELECT phone FROM {pool} GROUP BY phone) AS a "
                    f"INNER JOIN (SELECT phone FROM {DATABASE}.touch_results GROUP BY phone) AS b "
                    f"ON a.phone = b.phone"
                ))
            zeros["touch_undecided"] = max(0, pool_total - with_result)
        except Exception:
            pass
    return zeros


def compute_dashboard() -> dict:
    started = time.perf_counter()
    # Use a separate client from the pool to avoid concurrent query conflicts
    pool = get_pool()
    db_client = pool.get_client()
    try:
        try:
            values = _agg_row(final=True, client=db_client)
            exact = True
        except Exception:
            # FINAL 在超大表上可能撞内存上限：退回物理行统计，并明确标记 approximate。
            values = _agg_row(final=False, client=db_client)
            exact = False
        (
            total, with_phone, with_name, with_email, female, male,
            age_unknown, age_under18,
            a18_30, a31_45, a46_60, a61_75, a76_plus,
            full_profile, blank_only,
        ) = values
        (
            total, with_phone, with_name, with_email, female, male,
            age_unknown, age_under18,
            a18_30, a31_45, a46_60, a61_75, a76_plus,
            full_profile, blank_only,
        ) = values

        # Score distribution
        try:
            result = db_client.query(
                f"SELECT score_band, count(), min(lead_score), max(lead_score) "
                f"FROM {DATABASE}.{TABLE} "
                f"WHERE {VALID_PHONE_SQL} "
                f"GROUP BY score_band ORDER BY min(lead_score)"
            )
            score_rows = result.result_rows
            score_distribution = [
                {"band": row[0], "count": int(row[1]), "min_score": int(row[2]), "max_score": int(row[3])}
                for row in score_rows
            ]
        except Exception:
            score_distribution = []

        try:
            raw_rows = int(db_client.command(
                f"SELECT count() FROM {DATABASE}.{TABLE} WHERE {VALID_PHONE_SQL}"
            ))
        except Exception:
            raw_rows = total

        payload = {
            "total_records": total,
            "raw_rows": raw_rows,
            "quality": {
                "with_phone": with_phone,
                "with_name": with_name,
                "with_email": with_email,
            },
            # 号码池 ≠ 可用线索。把分层数字一并给前端，避免把 4.43 亿当客户库存看。
            "pool": {
                "all": total,
                "named": with_name,
                "verified": full_profile,
                "blank_only": blank_only,
                "labels": PROFILE_LABELS,
            },
            "gender": {
                "Female": female,
                "Male": male,
                "未知": max(0, total - female - male),
            },
            "age": [
                {"label": label, "value": value}
                for label, value in zip(AGE_BUCKETS, (a18_30, a31_45, a46_60, a61_75, a76_plus))
            ],
            "age_unknown": age_unknown,
            "age_under18": age_under18,
            "score_distribution": score_distribution,
            "exact": exact,
            "query_ms": round((time.perf_counter() - started) * 1000),
            "updated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        }
        payload.update(touch_snapshot(db_client))
        return payload
    finally:
        pool.return_client(db_client)


def _compute_and_store() -> None:
    global _stats_payload, _stats_updated, _stats_refreshing
    try:
        payload = compute_dashboard()
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"[:200]
        with _stats_lock:
            _stats_payload = {**(_stats_payload or {}), "error": message}
            _stats_updated = time.monotonic()
            _stats_refreshing = False
        return
    with _stats_lock:
        _stats_payload = payload
        _stats_updated = time.monotonic()
        _stats_refreshing = False


def _kick_refresh() -> None:
    global _stats_refreshing
    with _stats_lock:
        if _stats_refreshing:
            return
        _stats_refreshing = True
    threading.Thread(target=_compute_and_store, daemon=True, name="dashboard-refresh").start()


def invalidate_stats() -> None:
    """上传落库后让看板缓存立即过期，下次 /stats 自动后台重算。

    刻意不在这里同步重算：批量上传可能一次几十个文件，每个文件都跑一次
    10 秒级全表聚合会把上传拖垮；前端整批结束后会调 /stats?refresh=true
    拿最终结果。这样即使有人直接 curl 调 API 上传，看板也不会一直显示旧数。
    """
    global _stats_updated
    with _stats_lock:
        _stats_updated = 0.0


@app.get("/stats")
def stats(refresh: bool = False) -> dict:
    """默认秒回缓存；?refresh=true 同步重算一次，保证刷新按钮拿到最新值。"""
    if refresh:
        _compute_and_store()
    with _stats_lock:
        payload = _stats_payload
        updated = _stats_updated
        busy = _stats_refreshing
    if payload is None:
        _kick_refresh()
        return {"loading": True, "message": "首次统计中，请稍候…"}
    if not refresh and not busy and (time.monotonic() - updated) > STATS_TTL_SECONDS:
        _kick_refresh()
    result = dict(payload)
    age_seconds = time.monotonic() - updated
    result["stale"] = age_seconds > STATS_TTL_SECONDS
    result["cache_age_seconds"] = round(age_seconds, 1)
    return result


# 服务启动就预热缓存，用户打开看板时通常已经算完。
_kick_refresh()


@app.get("/")
def index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


@app.get("/lookup")
def lookup(
    phone: str = "",
    gender: str = "",
    age_min: int | None = Query(default=None, ge=0, le=65535),
    age_max: int | None = Query(default=None, ge=0, le=65535),
    profile: str = "all",
    score_min: int | None = Query(default=None, ge=0, le=100),
    score_max: int | None = Query(default=None, ge=0, le=100),
    score_band: str | None = Query(default=None, description="评分等级: 优质/良好/一般/较弱"),
    tags: str | None = Query(default=None, description="标签筛选，逗号分隔，如 高净值,首套房"),
) -> dict:
    import logging
    logger = logging.getLogger(__name__)
    
    phone, gender, age_min, age_max, profile, score_min, score_max, score_band, tags = read_filters(
        phone, gender, age_min, age_max, profile, score_min, score_max, score_band, tags
    )
    logger.info(f"lookup: phone={phone}, gender={gender}, age_min={age_min}, age_max={age_max}, profile={profile}, score_min={score_min}, score_max={score_max}, score_band={score_band}, tags={tags}")
    
    where = build_where(phone, gender, age_min, age_max, profile, score_min, score_max, score_band, tags)
    logger.info(f"WHERE clause: {where}")
    
    source = f"{DATABASE}.{TABLE}"
    logger.info("Executing count query...")
    total = int(db.command(f"SELECT count() FROM {source} WHERE {where}"))
    logger.info(f"Total count: {total}")
    
    logger.info("Executing rows query...")
    result = db.query(lookup_sql(where))
    rows = result.result_rows
    logger.info(f"Rows returned: {len(rows)}")
    
    return {
        "total": total,
        "limit": ROW_LIMIT,
        "profile": profile,
        "profile_label": PROFILE_LABELS[profile],
        "rows": [as_record(row) for row in rows],
    }


@app.get("/recommend")
def recommend(
    count: int = Query(default=100, ge=1, le=10000, description="推荐数量，上限 10000"),
    profile: str = Query(default="untouched", description="号码口径: all/named/verified/reachable/untouched"),
    score_min: int = Query(default=60, ge=0, le=100, description="最小评分"),
    score_max: int = Query(default=100, ge=0, le=100, description="最大评分"),
    score_band: str | None = Query(default=None, description="评分等级: 优质/良好/一般/较弱"),
    tags: str | None = Query(default=None, description="标签筛选，逗号分隔，如 高净值,首套房"),
    state: str | None = Query(default=None, min_length=2, max_length=2, description="州代码，如 CA"),
    age_min: int | None = Query(default=None, ge=0, le=65535),
    age_max: int | None = Query(default=None, ge=0, le=65535),
    gender: str | None = Query(default=None, description="性别: Male/Female"),
    offset: int = Query(default=0, ge=0, description="分页偏移量"),
) -> dict:
    """获取推荐待呼名单。

    默认返回 untouched(未触达) 且评分≥60 的号码，按评分降序、电话升序排列。
    """
    # Validate profile
    profile = (profile or "untouched").strip().lower()
    if profile not in PROFILES:
        raise HTTPException(
            status_code=400,
            detail=f"号码口径只能是: {', '.join(PROFILES)}",
        )
    if score_band and score_band not in {"优质", "良好", "一般", "较弱"}:
        raise HTTPException(status_code=400, detail="评分等级只能是: 优质, 良好, 一般, 较弱")
    if score_min > score_max:
        raise HTTPException(status_code=400, detail="最小评分不能大于最大评分")

    # Build where clause
    where = build_where("", gender or "", age_min, age_max, profile, score_min, score_max, score_band, tags)

    # Add state filter if provided
    if state:
        safe_state = state.upper().replace("'", "''")
        where += f" AND dictGet('jubao.npa_us_dict', 'state', toUInt16(substr(phone, 2, 3))) = '{safe_state}'"

    # Get total count for this filter
    total = int(db.command(f"SELECT count() FROM {DATABASE}.{TABLE} WHERE {where}"))

    # Build recommendation query: order by lead_score DESC, phone ASC
    fields = ", ".join(COLUMNS)
    unmatched = quote_string("未触达")
    joined = touch_join_sql()
    if joined is None:
        query = (
            f"SELECT {fields}, {unmatched} AS status, lead_score, score_band "
            f"FROM {DATABASE}.{TABLE} "
            f"WHERE {where} "
            f"ORDER BY lead_score DESC, phone ASC "
            f"LIMIT {count} OFFSET {offset}"
        )
    else:
        picked = ", ".join(f"p.{column}" for column in COLUMNS)
        query = (
            f"SELECT {picked}, p.lead_score, p.score_band, "
            f"if(ifNull(t.category, '') = '', {unmatched}, t.category) AS status "
            f"FROM ("
            f"SELECT {fields}, lead_score, score_band FROM {DATABASE}.{TABLE} "
            f"WHERE {where} "
            f"ORDER BY lead_score DESC, phone ASC "
            f"LIMIT {count} OFFSET {offset}"
            f") AS p "
            f"LEFT JOIN ({joined}) AS t ON p.phone = t.phone "
            f"ORDER BY p.lead_score DESC, p.phone ASC"
        )

    result = db.query(query)
    rows = result.result_rows

    return {
        "total": total,
        "returned": len(rows),
        "offset": offset,
        "limit": count,
        "profile": profile,
        "profile_label": PROFILE_LABELS[profile],
        "filters": {
            "score_min": score_min,
            "score_max": score_max,
            "score_band": score_band,
            "state": state,
            "age_min": age_min,
            "age_max": age_max,
            "gender": gender,
        },
        "rows": [as_record(row) for row in rows],
    }


@app.get("/export")
def export(
    user_id: str = Query(..., min_length=1),
    limit: int = Query(default=10000, ge=1, description="导出行数，无上限"),
    last_phone: str = Query(default="", description="上次导出的最后一个号码，首次传空字符串"),
    profile: str = Query(default="all", description="号码口径: all/named/verified/reachable/untouched"),
    score_min: int | None = Query(default=None, ge=0, le=100),
    score_max: int | None = Query(default=None, ge=0, le=100),
    score_band: str | None = Query(default=None, description="评分等级: 优质/良好/一般/较弱"),
) -> StreamingResponse:
    phone, gender, age_min, age_max, profile, score_min, score_max, score_band, tags = read_filters(
        "", "", None, None, profile, score_min, score_max, score_band, None
    )
    where = build_where(phone, gender, age_min, age_max, profile, score_min, score_max, score_band, tags)
    safe_last = last_phone.replace("'", "''")
    query = (
        "SELECT p.phone, p.name, p.age, p.gender, p.estimated_value, p.estimated_equity, "
        "p.last_sale_amount, p.last_sale_date, p.email, p.ownership_type, p.occupancy_type, "
        "p.lead_score, p.score_band, "
        "dictGet('jubao.npa_us_dict', 'state', toUInt16(substr(p.phone, 2, 3))) AS state "
        "FROM phone_filter_engine.phone_records AS p "
        f"WHERE {where} "
        f"AND p.phone > '{safe_last}' "
        f"ORDER BY p.phone LIMIT {limit}"
    )
    # 执行查询获取最后一行 phone 作为下一页游标
    last_phone_cursor = ""
    try:
        cursor_result = db.query(f"SELECT p.phone FROM phone_filter_engine.phone_records AS p WHERE {where} AND p.phone > '{safe_last}' ORDER BY p.phone LIMIT {limit}")
        cursor_rows = cursor_result.result_rows
        if cursor_rows:
            last_phone_cursor = cursor_rows[-1][0]
    except Exception:
        pass
    
    return StreamingResponse(
        iterate_in_threadpool(csv_stream(query)),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="phone_records_export_{profile}.csv"',
            "X-Fetched-Count": "unknown",
            "X-Profile": profile,
            "X-Next-Cursor": last_phone_cursor,
        },
    )


@app.get("/export/by-state")
def export_by_state(
    user_id: str = Query(..., min_length=1),
    state: str = Query(..., min_length=2, max_length=2, description="两位州代码，如 CA"),
    limit: int = Query(default=10000, ge=1, description="导出行数，无上限"),
    last_phone: str = Query(default="", description="上次导出的最后一个号码，首次传空字符串"),
    profile: str = Query(default="all", description="号码口径: all/named/verified/reachable/untouched"),
    score_min: int | None = Query(default=None, ge=0, le=100),
    score_max: int | None = Query(default=None, ge=0, le=100),
    score_band: str | None = Query(default=None, description="评分等级: 优质/良好/一般/较弱"),
) -> StreamingResponse:
    phone, gender, age_min, age_max, profile, score_min, score_max, score_band, tags = read_filters(
        "", "", None, None, profile, score_min, score_max, score_band, None
    )
    where = build_where(phone, gender, age_min, age_max, profile, score_min, score_max, score_band, tags)
    safe_last = last_phone.replace("'", "''")
    safe_state = state.upper().replace("'", "''")
    query = (
        "SELECT p.phone, p.name, p.age, p.gender, p.estimated_value, p.estimated_equity, "
        "p.last_sale_amount, p.last_sale_date, p.email, p.ownership_type, p.occupancy_type, "
        "p.lead_score, p.score_band, "
        "dictGet('jubao.npa_us_dict', 'state', toUInt16(substr(p.phone, 2, 3))) AS state "
        "FROM phone_filter_engine.phone_records AS p "
        f"WHERE {where} "
        f"AND dictGet('jubao.npa_us_dict', 'state', toUInt16(substr(p.phone, 2, 3))) = '{safe_state}' "
        f"AND p.phone > '{safe_last}' "
        f"ORDER BY p.phone LIMIT {limit}"
    )
    # 执行查询获取最后一行 phone 作为下一页游标
    last_phone_cursor = ""
    try:
        cursor_result = db.query(
            f"SELECT p.phone FROM phone_filter_engine.phone_records AS p "
            f"WHERE {where} "
            f"AND dictGet('jubao.npa_us_dict', 'state', toUInt16(substr(p.phone, 2, 3))) = '{safe_state}' "
            f"AND p.phone > '{safe_last}' "
            f"ORDER BY p.phone LIMIT {limit}"
        )
        cursor_rows = cursor_result.result_rows
        if cursor_rows:
            last_phone_cursor = cursor_rows[-1][0]
    except Exception:
        pass
    
    return StreamingResponse(
        iterate_in_threadpool(csv_stream(query)),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="phone_records_export_{safe_state}_{profile}.csv"',
            "X-Fetched-Count": "unknown",
            "X-State": safe_state,
            "X-Profile": profile,
            "X-Next-Cursor": last_phone_cursor,
        },
    )


@app.get("/export/states")
def export_states() -> dict:
    query = (
        "SELECT dictGet('jubao.npa_us_dict', 'state', npa_code) AS state, count() AS cnt "
        "FROM phone_filter_engine.phone_records_export_optimized "
        "WHERE status = 'valid' "
        "GROUP BY state ORDER BY cnt DESC"
    )
    result = db.query(query)
    rows = result.result_rows
    return {
        "states": [{"code": row[0], "count": int(row[1])} for row in rows],
        "total": sum(int(row[1]) for row in rows),
    }


# ==================== 批量导出切片 API ====================

class BatchExportRequest(BaseModel):
    """批量导出请求参数。"""
    user_id: str
    slice_by: str = Query(default="state", description="切片维度: state, score_band, profile, tag, score_range")
    profile: str = "all"
    score_min: int | None = None
    score_max: int | None = None
    score_band: str | None = None
    tags: str | None = None
    states: str | None = Query(default=None, description="指定州列表，逗号分隔，如 CA,TX,NY")
    chunk_size: int = Query(default=50000, ge=1000, le=1000000, description="每文件行数")
    zip_output: bool = Query(default=True, description="是否打包为 ZIP")
    async_mode: bool = Query(default=False, description="大数据量异步模式")


# In-memory job store (生产环境建议用 Redis)
_export_jobs: dict[str, dict] = {}
_export_jobs_lock = threading.Lock()


def _create_export_job(job_id: str, total_files: int) -> None:
    with _export_jobs_lock:
        _export_jobs[job_id] = {
            "status": "pending",
            "total_files": total_files,
            "completed_files": 0,
            "files": [],
            "created_at": datetime.now(timezone.utc).isoformat(),
            "error": None,
        }


def _update_export_job(job_id: str, **kwargs) -> None:
    with _export_jobs_lock:
        if job_id in _export_jobs:
            _export_jobs[job_id].update(kwargs)


def _get_export_job(job_id: str) -> dict | None:
    with _export_jobs_lock:
        return _export_jobs.get(job_id)


def _build_slice_queries(
    slice_by: str,
    profile: str,
    score_min: int | None,
    score_max: int | None,
    score_band: str | None,
    tags: str | None,
    states: str | None,
) -> list[tuple[str, str]]:
    """构建切片查询列表，返回 [(slice_name, where_clause), ...]"""
    base_where = build_where("", "", None, None, profile, score_min, score_max, score_band, tags)
    slices = []

    if slice_by == "state":
        # 获取所有有数据的州
        state_result = db.query(
            f"SELECT dictGet('jubao.npa_us_dict', 'state', toUInt16(substr(phone, 2, 3))) AS state, count() "
            f"FROM {DATABASE}.{TABLE} WHERE {base_where} "
            f"GROUP BY state ORDER BY count() DESC"
        )
        state_rows = state_result.result_rows
        target_states = [row[0] for row in state_rows]
        if states:
            target_states = [s.strip().upper() for s in states.split(",") if s.strip() in target_states]
        for state in target_states:
            safe_state = state.replace("'", "''")
            slice_where = f"{base_where} AND dictGet('jubao.npa_us_dict', 'state', toUInt16(substr(phone, 2, 3))) = '{safe_state}'"
            slices.append((f"state_{state}", slice_where))

    elif slice_by == "score_band":
        bands = ["优质", "良好", "一般", "较弱"]
        for band in bands:
            slice_where = f"{base_where} AND score_band = {quote_string(band)}"
            slices.append((f"band_{band}", slice_where))

    elif slice_by == "profile":
        profiles = ["all", "named", "verified", "reachable", "untouched"]
        for prof in profiles:
            slice_where = build_where("", "", None, None, prof, score_min, score_max, score_band, tags)
            slices.append((f"profile_{prof}", slice_where))

    elif slice_by == "tag":
        if not tags:
            raise HTTPException(status_code=400, detail="按标签切片需要指定 tags 参数")
        for tag in tags.split(","):
            tag = tag.strip()
            if tag:
                slice_where = f"{base_where} AND has(tags, {quote_string(tag)})"
                slices.append((f"tag_{tag}", slice_where))

    elif slice_by == "score_range":
        # 按分数段切片：0-39, 40-59, 60-79, 80-100
        ranges = [(0, 39, "weak"), (40, 59, "moderate"), (60, 79, "good"), (80, 100, "strong")]
        for min_s, max_s, label in ranges:
            slice_where = f"{base_where} AND lead_score >= {min_s} AND lead_score <= {max_s}"
            slices.append((f"score_{label}", slice_where))

    else:
        # 默认不切片，单文件
        slices.append(("all", base_where))

    return slices


def _run_batch_export(job_id: str, req: BatchExportRequest) -> None:
    """后台执行批量导出任务。"""
    try:
        _update_export_job(job_id, status="running")
        slices = _build_slice_queries(
            req.slice_by, req.profile, req.score_min, req.score_max,
            req.score_band, req.tags, req.states
        )
        _update_export_job(job_id, total_files=len(slices))

        fields = ", ".join(COLUMNS)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        zip_buffer = io.BytesIO()
        file_count = 0

        if req.zip_output:
            zip_file = zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED)
        else:
            zip_file = None

        for slice_name, slice_where in slices:
            # 分批查询并写入
            offset = 0
            file_rows = 0
            csv_buffer = io.StringIO()
            csv_writer = None

            while True:
                query = (
                    f"SELECT {fields} FROM {DATABASE}.{TABLE} "
                    f"WHERE {slice_where} ORDER BY phone LIMIT {req.chunk_size} OFFSET {offset}"
                )
                result = db.query(query)
                rows = result.result_rows
                if not rows:
                    break

                if csv_writer is None:
                    csv_writer = csv.writer(csv_buffer)
                    csv_writer.writerow(list(COLUMNS) + ["status"])

                for row in rows:
                    csv_writer.writerow(list(row) + ["未触达"])  # 简化：不做 touch join
                    file_rows += 1

                offset += req.chunk_size
                if file_rows >= req.chunk_size:
                    break

            if file_rows > 0:
                filename = f"phone_export_{slice_name}_{timestamp}.csv"
                if zip_file:
                    zip_file.writestr(filename, csv_buffer.getvalue().encode("utf-8"))
                else:
                    # 单文件模式：直接返回第一个文件（不常用）
                    pass

                _update_export_job(job_id, completed_files=_export_jobs[job_id]["completed_files"] + 1)
                _export_jobs[job_id]["files"].append({"name": filename, "rows": file_rows})
                file_count += 1

        if zip_file:
            zip_file.close()
            zip_buffer.seek(0)

        _update_export_job(job_id, status="completed", zip_data=zip_buffer.getvalue() if zip_file else None)

    except Exception as exc:
        _update_export_job(job_id, status="failed", error=str(exc))


@app.post("/export/batch", response_model=None)
def create_batch_export(req: BatchExportRequest) -> dict | StreamingResponse:
    """创建批量导出任务。"""
    # Validate profile
    profile = (req.profile or "all").strip().lower()
    if profile not in PROFILES:
        raise HTTPException(status_code=400, detail=f"号码口径只能是: {', '.join(PROFILES)}")

    # Validate slice_by
    valid_slices = ["state", "score_band", "profile", "tag", "score_range"]
    if req.slice_by not in valid_slices:
        raise HTTPException(status_code=400, detail=f"切片维度只能是: {', '.join(valid_slices)}")

    # Estimate total rows first
    base_where = build_where("", "", None, None, profile, req.score_min, req.score_max, req.score_band, req.tags)
    total_rows = int(db.command(f"SELECT count() FROM {DATABASE}.{TABLE} WHERE {base_where}"))

    if total_rows == 0:
        raise HTTPException(status_code=400, detail="筛选条件下无数据")

    # For small exports, run synchronously
    if total_rows <= 100000 and not req.async_mode:
        req.async_mode = False

    job_id = f"export_{uuid.uuid4().hex[:12]}"
    _create_export_job(job_id, total_files=0)

    if req.async_mode or total_rows > 100000:
        # Async mode
        thread = threading.Thread(target=_run_batch_export, args=(job_id, req), daemon=True)
        thread.start()
        return {
            "ok": True,
            "job_id": job_id,
            "mode": "async",
            "estimated_rows": total_rows,
            "message": "任务已提交，请通过 /export/batch/{job_id} 查询进度",
        }
    else:
        # Sync mode
        _run_batch_export(job_id, req)
        job = _get_export_job(job_id)
        if job and job["status"] == "completed":
            # Return ZIP as streaming response
            zip_data = job.get("zip_data")
            if zip_data:
                return StreamingResponse(
                    io.BytesIO(zip_data),
                    media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="batch_export_{datetime.now().strftime("%Y%m%d_%H%M%S")}.zip"'},
                )
        raise HTTPException(status_code=500, detail="导出失败")


@app.get("/export/batch/{job_id}")
def get_batch_export_status(job_id: str) -> dict:
    """查询批量导出任务状态。"""
    job = _get_export_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="任务不存在")
    return {
        "job_id": job_id,
        "status": job["status"],
        "total_files": job["total_files"],
        "completed_files": job["completed_files"],
        "files": job["files"],
        "error": job["error"],
    }


@app.get("/export/batch/{job_id}/download")
def download_batch_export(job_id: str) -> StreamingResponse:
    """下载已完成的批量导出 ZIP。"""
    job = _get_export_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="任务不存在")
    if job["status"] != "completed":
        raise HTTPException(status_code=400, detail=f"任务未完成，当前状态: {job['status']}")
    zip_data = job.get("zip_data")
    if not zip_data:
        raise HTTPException(status_code=500, detail="ZIP 数据丢失")
    return StreamingResponse(
        io.BytesIO(zip_data),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="batch_export_{job_id}.zip"'},
    )


# ==================== 评分权重管理 API ====================

@app.get("/scoring/weights")
def get_scoring_weights() -> dict:
    """获取当前评分权重配置。"""
    try:
        result = db.query(
            f"SELECT name, weight, description FROM {DATABASE}.scoring_config ORDER BY name"
        )
        weights = [
            {"name": row[0], "weight": int(row[1]), "description": row[2]}
            for row in result.result_rows
        ]
        total = sum(w["weight"] for w in weights)
        return {"weights": weights, "total": total}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"读取权重失败: {exc}")


class WeightUpdate(BaseModel):
    name: str
    weight: int


@app.post("/scoring/weights")
def update_scoring_weight(update: WeightUpdate) -> dict:
    """更新单个评分权重。"""
    valid_names = {"profile_complete", "equity", "age_fit", "touch_history", "line_type"}
    if update.name not in valid_names:
        raise HTTPException(status_code=400, detail=f"无效的权重名称: {update.name}")
    if not (0 <= update.weight <= 100):
        raise HTTPException(status_code=400, detail="权重必须在 0-100 之间")

    try:
        # 使用 ReplacingMergeTree，直接插入新行即可覆盖旧值
        db.command(
            f"INSERT INTO {DATABASE}.scoring_config (name, weight, description, updated_at) VALUES "
            f"({quote_string(update.name)}, {update.weight}, '', now())"
        )
        # 使缓存失效，下次计算立即生效
        from lead_scoring import invalidate_weights_cache
        invalidate_weights_cache()
        return {"ok": True, "name": update.name, "weight": update.weight}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"更新权重失败: {exc}")


@app.post("/scoring/weights/reset")
def reset_scoring_weights() -> dict:
    """重置为默认权重。"""
    defaults = {
        "profile_complete": 30,
        "equity": 25,
        "age_fit": 15,
        "touch_history": 20,
        "line_type": 10,
    }
    try:
        for name, weight in defaults.items():
            db.command(
                f"INSERT INTO {DATABASE}.scoring_config (name, weight, description, updated_at) VALUES "
                f"({quote_string(name)}, {weight}, '', now())"
            )
        from lead_scoring import invalidate_weights_cache
        invalidate_weights_cache()
        return {"ok": True, "weights": defaults}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"重置权重失败: {exc}")


@app.get("/scoring/history")
def get_score_history(
    phone: str = Query(..., min_length=7, max_length=15, description="电话号码"),
    limit: int = Query(default=50, ge=1, le=1000, description="返回条数"),
    offset: int = Query(default=0, ge=0, description="分页偏移"),
) -> dict:
    """查询单个号码的评分变更历史。"""
    # Validate phone format
    if not phone.isdigit():
        raise HTTPException(status_code=400, detail="号码必须为纯数字")

    # Get total count
    total = int(db.command(
        f"SELECT count() FROM {DATABASE}.score_history WHERE phone = {quote_string(phone)}"
    ))

    # Get history records
    result = db.query(
        f"SELECT phone, changed_at, reason, old_score, new_score, delta, old_band, new_band, detail "
        f"FROM {DATABASE}.score_history "
        f"WHERE phone = {quote_string(phone)} "
        f"ORDER BY changed_at DESC "
        f"LIMIT {limit} OFFSET {offset}"
    )
    rows = result.result_rows

    history = [
        {
            "phone": row[0],
            "changed_at": row[1],
            "reason": row[2],
            "old_score": row[3],
            "new_score": row[4],
            "delta": row[5],
            "old_band": row[6],
            "new_band": row[7],
            "detail": row[8],
        }
        for row in rows
    ]

    return {
        "phone": phone,
        "total": total,
        "returned": len(history),
        "limit": limit,
        "offset": offset,
        "history": history,
    }


UPLOAD_BATCH = 100_000
PHONE_HEADERS = {
    "phone",
    "phones",
    "phone_number",
    "phonenumber",
    "mobile",
    "tel",
    "telephone",
    "number",
    "号码",
    "手机号",
    "手机号码",
}
MARK_DDL = {
    "number_pool": f"""
        CREATE TABLE IF NOT EXISTS {DATABASE}.number_pool
        (
            phone String,
            status LowCardinality(String),
            updated_at DateTime64(3)
        )
        ENGINE = ReplacingMergeTree(updated_at)
        ORDER BY phone
    """,
    "touch_results": f"""
        CREATE TABLE IF NOT EXISTS {DATABASE}.touch_results
        (
            phone String,
            category LowCardinality(String),
            updated_at DateTime64(3)
        )
        ENGINE = ReplacingMergeTree(updated_at)
        ORDER BY phone
    """,
}
MARK_COLUMNS = {
    "number_pool": {"phone", "status", "updated_at"},
    "touch_results": {"phone", "category", "updated_at"},
}

# 触达结果的业务优先级：数值越大越优先。三类严格互斥 —— 一个号码
# 一旦属于更高类别，就必须从所有低类别里剔除，且不允许被低类别回退覆盖。
CATEGORY_RANK = {
    "触达无效": 0,
    "触达有效": 1,
    "触达已开客": 2,
}


def current_categories(phones: list[str]) -> dict[str, str]:
    """按 argMax 口径取每个号码当前生效的类别，与 /lookup 完全一致。"""
    found: dict[str, str] = {}
    for start in range(0, len(phones), 1000):
        chunk = phones[start:start + 1000]
        listed = ", ".join(quote_string(phone) for phone in chunk)
        result = db.query(
            "SELECT phone, argMax(category, updated_at) "
            f"FROM {DATABASE}.touch_results "
            f"WHERE phone IN ({listed}) GROUP BY phone"
        )
        for phone, category in rows:
            found[str(phone)] = str(category)
    return found


def next_moment(table: str = "touch_results") -> datetime:
    """写入时间戳严格大于表内已有最大值，保证 ReplacingMergeTree 一定保留新行。

    DateTime64(3) 只有毫秒精度：若两次上传落在同一毫秒，旧实现会让
    ReplacingMergeTree 任意保留一条，分类结果变得不可预测。
    """
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        raw = str(db.command(
            f"SELECT max(updated_at) FROM {DATABASE}.{ident(table)}"
        )).strip()
        latest = datetime.strptime(raw[:23], "%Y-%m-%d %H:%M:%S.%f")
        if now <= latest:
            now = latest + timedelta(milliseconds=1)
    except Exception:
        pass
    return now


def table_engine(name: str) -> str:
    return db.command(
        "SELECT engine FROM system.tables "
        f"WHERE database = {quote_string(DATABASE)} AND name = {quote_string(name)}"
    ).strip()


def ensure_mark_table(table: str) -> None:
    """没有表就建可覆盖的 ReplacingMergeTree。旧的测试表行数很少时换掉。"""
    ddl = MARK_DDL[table]
    if not table_exists(table):
        db.command(ddl)
        return
    ready = (
        table_engine(table) == "ReplacingMergeTree"
        and MARK_COLUMNS[table] <= table_columns(table)
    )
    if ready:
        return
    count = int(db.command(f"SELECT count() FROM {DATABASE}.{ident(table)}"))
    if count > 20:
        raise RuntimeError(f"{table} 里已有数据，结构却不能按号码覆盖")
    db.command(f"DROP TABLE {DATABASE}.{ident(table)}")
    db.command(ddl)


PHONE_MIN_DIGITS = 7
PHONE_MAX_DIGITS = 15
PHONE_NAME_HINTS = ("phone", "mobile", "tel", "cell", "号码", "手机")


def digits_only(value: Any) -> str | None:
    """去掉符号和小数尾巴，只留 7 到 15 位纯数字号码。"""
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except TypeError:
        return None
    text = str(value).strip().lstrip("\ufeff")
    if re.fullmatch(r"\d+\.0+", text):
        text = text.split(".", 1)[0]
    digits = re.sub(r"\D", "", text)
    if PHONE_MIN_DIGITS <= len(digits) <= PHONE_MAX_DIGITS:
        return digits
    return None


def remember_phone(seen: dict[str, None], value: object) -> None:
    phone = digits_only(value)
    if phone:
        seen[phone] = None


def collect_phones_text(stream: IO[bytes]) -> list[str]:
    stream.seek(0)
    wrapper = io.TextIOWrapper(stream, encoding="utf-8-sig", errors="replace", newline="")  # type: ignore[arg-type]
    seen: dict[str, None] = {}
    try:
        for line in wrapper:
            for part in line.split(","):
                remember_phone(seen, part)
    finally:
        wrapper.detach()
    return list(seen)


def header_phone_index(header: list[str]) -> int | None:
    for index, label in enumerate(header):
        folded = label.casefold()
        if folded in PHONE_HEADERS or any(hint in folded for hint in PHONE_NAME_HINTS):
            return index
    return None


def looks_like_header(header: list[str]) -> bool:
    if header_phone_index(header) is not None:
        return True
    return bool(header) and all(digits_only(label) is None for label in header)


def busiest_phone_column(frame: pd.DataFrame) -> int:
    best_index = 0
    best_score = -1
    sample = frame.head(50)
    for index in range(sample.shape[1]):
        score = sum(1 for value in sample.iloc[:, index].tolist() if digits_only(value))
        if score > best_score:
            best_index = index
            best_score = score
    return best_index


def collect_phones_xlsx(stream: IO[bytes]) -> list[str]:
    stream.seek(0)
    frame = pd.read_excel(
        io.BytesIO(stream.read()),
        engine="openpyxl",
        header=None,
        dtype=str,
    )
    frame = frame.dropna(axis=0, how="all").dropna(axis=1, how="all")
    if frame.empty:
        return []
    header = ["" if pd.isna(value) else str(value).strip() for value in frame.iloc[0].tolist()]
    body = frame.iloc[1:] if looks_like_header(header) else frame
    if body.empty:
        body = frame
    named = header_phone_index(header)
    index = named if named is not None else busiest_phone_column(body)
    seen: dict[str, None] = {}
    if named is None and digits_only(header[index] if index < len(header) else None):
        remember_phone(seen, header[index])
    for value in body.iloc[:, index].tolist():
        remember_phone(seen, value)
    return list(seen)


def render_mark_tsv(rows: list[tuple]) -> bytes:
    lines = []
    for phone, label, moment in rows:
        stamp = moment.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        lines.append(f"{escape_tsv(str(phone))}\t{escape_tsv(str(label))}\t{stamp}")
    return ("\n".join(lines) + "\n").encode("utf-8")


def write_rows(table: str, columns: list[str], rows: list[tuple]) -> None:
    if http_client is not None:
        http_client.insert(table, rows, column_names=columns, database=DATABASE)
        return
    column_list = ", ".join(ident(column) for column in columns)
    sql = f"INSERT INTO {DATABASE}.{ident(table)} ({column_list}) FORMAT TabSeparated"
    proc = subprocess.run(
        ["docker", "exec", "-i", CONTAINER, "clickhouse-client", "--query", sql],
        input=render_mark_tsv(rows),
        capture_output=True,
        check=False,
        creationflags=_CREATE_NO_WINDOW,
    )
    if proc.returncode != 0:
        message = proc.stderr.decode("utf-8", "replace").strip()
        raise RuntimeError(message or f"clickhouse-client 退出码 {proc.returncode}")


# 串行化「读当前类别 → 按优先级裁决 → 写入 → 物理剔除」整段，
# 否则两个不同类别的文件并发上传时会读到同一份旧快照，裁决结果互相打架。
_MARK_WRITE_LOCK = threading.Lock()


def import_marked(
    stream: IO[bytes],
    suffix: str,
    table: str,
    column: str,
    label: str,
) -> dict:
    if suffix == ".xlsx":
        phones = collect_phones_xlsx(stream)
    else:
        phones = collect_phones_text(stream)
    if not phones:
        raise HTTPException(status_code=400, detail="文件里没有可导入的号码")
    ensure_mark_table(table)

    rank = CATEGORY_RANK.get(label) if table == "touch_results" and column == "category" else None
    columns = ["phone", column, "updated_at"]

    # 非三类标签（例如以后新增的状态）保持原来的直写语义。
    if rank is None:
        moment = datetime.now(timezone.utc).replace(tzinfo=None)
        for start in range(0, len(phones), UPLOAD_BATCH):
            chunk = [(phone, label, moment) for phone in phones[start:start + UPLOAD_BATCH]]
            write_rows(table, columns, chunk)
        return {"ok": True, "accepted": len(phones), "label": label, "ranked": False}

    with _MARK_WRITE_LOCK:
        existing = current_categories(phones)
        writable: list[str] = []
        fresh = upgraded = same = blocked = 0
        for phone in phones:
            old = existing.get(phone)
            if old is None:
                fresh += 1
                writable.append(phone)
                continue
            old_rank = CATEGORY_RANK.get(old, -1)
            if old_rank > rank:
                blocked += 1          # 已属于更高类别，不允许回退覆盖
                continue
            if old_rank == rank:
                same += 1             # 已是本类别，无需重写
                continue
            upgraded += 1            # 从低类别升级，旧类别行必须被剔除
            writable.append(phone)

        moment = next_moment()
        for start in range(0, len(writable), UPLOAD_BATCH):
            chunk = [(phone, label, moment) for phone in writable[start:start + UPLOAD_BATCH]]
            write_rows(table, columns, chunk)

        # 物理剔除：ReplacingMergeTree 只在合并后才丢弃旧行。升级写入后
        # 立即 OPTIMIZE FINAL，让这些号码在低类别里不再有任何物理行，
        # 保证即使有人直接 GROUP BY category 统计也不会出现一个号码两类。
        if upgraded:
            try:
                db.command(f"OPTIMIZE TABLE {DATABASE}.{ident(table)} FINAL")
            except Exception as exc:
                # 逻辑层已由 argMax 保证互斥；合并失败只影响物理行，不能让上传整体失败。
                print(f"OPTIMIZE touch_results 失败（不影响互斥语义）：{exc}", file=sys.stderr, flush=True)

    score_refresh = refresh_scores_for_phones(writable)
    return {
        "ok": True,
        "accepted": len(writable),
        "new": fresh,
        "upgraded": upgraded,
        "unchanged": same,
        "blocked": blocked,
        "removed_from_lower": upgraded,
        "label": label,
        "ranked": True,
        "priority": "触达已开客 > 触达有效 > 触达无效",
        "score_refresh": score_refresh,
    }


def log_score_changes(changes: list[dict]) -> None:
    """Batch insert score change records into score_history table.

    Args:
        changes: List of dicts with keys:
            phone, reason, old_score, new_score, old_band, new_band, detail
    """
    if not changes:
        return
    cols = ["phone", "changed_at", "reason", "old_score", "new_score", "delta", "old_band", "new_band", "detail"]
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    rows = []
    for c in changes:
        delta = c["new_score"] - c["old_score"]
        rows.append((
            c["phone"],
            now,
            c["reason"],
            c["old_score"],
            c["new_score"],
            delta,
            c["old_band"],
            c["new_band"],
            c.get("detail", ""),
        ))
    if http_client is not None:
        http_client.insert("score_history", rows, column_names=cols, database=DATABASE)
    else:
        col_list = ", ".join(ident(c) for c in cols)
        sql = f"INSERT INTO {DATABASE}.score_history ({col_list}) FORMAT TabSeparated"
        proc = subprocess.run(
            ["docker", "exec", "-i", CONTAINER, "clickhouse-client", "--query", sql],
            input=render_tsv(rows),
            capture_output=True,
            check=False,
            creationflags=_CREATE_NO_WINDOW,
        )
        if proc.returncode != 0:
            message = proc.stderr.decode("utf-8", "replace").strip()
            raise RuntimeError(message or f"clickhouse-client 退出码 {proc.returncode}")


def refresh_scores_for_phones(phones: list[str]) -> dict:
    """Recompute and update lead_score/score_band/tags for affected phones after touch update.
    Returns score change statistics.
    """
    if not phones:
        return {"refreshed": 0, "score_changes": {"up": 0, "down": 0, "same": 0}, "total_delta": 0}

    total_refreshed = 0
    score_changes = {"up": 0, "down": 0, "same": 0}
    total_delta = 0
    history_changes = []

    for start in range(0, len(phones), 1000):
        chunk = phones[start:start + 1000]
        listed = ", ".join(quote_string(phone) for phone in chunk)
        # Fetch all fields needed for compute_tags
        result = db.query(
            f"SELECT phone, name, email, age, gender, estimated_value, estimated_equity, "
            f"last_sale_amount, last_sale_date, ownership_type, occupancy_type, "
            f"lead_score, score_band, line_type, status "
            f"FROM {DATABASE}.{TABLE} "
            f"WHERE phone IN ({listed})"
        )
        rows = result.result_rows
        if not rows:
            continue
        update_rows = []
        for row in rows:
            (phone, name, email, age, gender, estimated_value, estimated_equity,
             last_sale_amount, last_sale_date, ownership_type, occupancy_type,
             old_score, old_band, line_type, status) = row
            old_score = int(old_score) if old_score else 0
            touch_result = db.query(
                f"SELECT argMax(category, updated_at) FROM {DATABASE}.touch_results "
                f"WHERE phone = {quote_string(str(phone))}"
            )
            touch_rows = touch_result.result_rows
            touch_category = touch_rows[0][0] if touch_rows and touch_rows[0][0] else None
            # Use touch_category if available, otherwise use existing status
            effective_status = touch_category or (status or "未触达")
            lead_score, score_band = compute_score(
                name=name or "",
                email=email or "",
                age=int(age or 0),
                estimated_value=int(estimated_value or 0),
                estimated_equity=int(estimated_equity or 0),
                touch_category=touch_category,
                line_type=line_type or "unknown",
            )
            delta = lead_score - old_score
            if delta > 0:
                score_changes["up"] += 1
            elif delta < 0:
                score_changes["down"] += 1
            else:
                score_changes["same"] += 1
            total_delta += delta

            # Compute new tags
            new_tags = compute_tags(
                name=name or "",
                email=email or "",
                age=int(age or 0),
                gender=gender or "",
                estimated_value=int(estimated_value or 0),
                estimated_equity=int(estimated_equity or 0),
                last_sale_amount=int(last_sale_amount or 0),
                last_sale_date=last_sale_date or "",
                ownership_type=ownership_type or "",
                occupancy_type=occupancy_type or "",
                lead_score=lead_score,
                score_band=score_band,
                line_type=line_type or "unknown",
                status=effective_status,
            )

            update_rows.append((phone, lead_score, score_band, new_tags))
            total_refreshed += 1

            if delta != 0:
                history_changes.append({
                    "phone": phone,
                    "reason": "touch_result",
                    "old_score": old_score,
                    "new_score": lead_score,
                    "old_band": old_band or "较弱",
                    "new_band": score_band,
                    "detail": f'{{"category": "{touch_category or "未触达"}"}}',
                })

        if update_rows:
            cols = ["phone", "lead_score", "score_band", "tags"]
            if http_client is not None:
                http_client.insert(TABLE, update_rows, column_names=cols, database=DATABASE)
            else:
                col_list = ", ".join(ident(c) for c in cols)
                sql = f"INSERT INTO {DATABASE}.{ident(TABLE)} ({col_list}) FORMAT TabSeparated"
                proc = subprocess.run(
                    ["docker", "exec", "-i", CONTAINER, "clickhouse-client", "--query", sql],
                    input=render_tsv(update_rows),
                    capture_output=True,
                    check=False,
                    creationflags=_CREATE_NO_WINDOW,
                )
                if proc.returncode != 0:
                    message = proc.stderr.decode("utf-8", "replace").strip()
                    raise RuntimeError(message or f"clickhouse-client 退出码 {proc.returncode}")

    if history_changes:
        log_score_changes(history_changes)

    return {
        "refreshed": total_refreshed,
        "score_changes": score_changes,
        "total_delta": total_delta,
    }


async def receive_marked(file: UploadFile, table: str, column: str, label: str) -> dict:
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in {".txt", ".csv", ".xlsx"}:
        raise HTTPException(status_code=400, detail="只接收 TXT、CSV 或 XLSX 文件")
    try:
        result = await asyncio.to_thread(
            import_marked, file.file, suffix, table, column, label
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail="导入失败") from exc
    invalidate_stats()
    return result


def cleaned_record(raw: list[str], indexes: dict[str, int]) -> tuple:
    """和 import_data.clean_row 同一套 11 列清洗，上传时不往终端刷出生年份。"""
    phone, _changed = parse_string(cell(raw, indexes.get("phone")), PHONE_NULLS)
    if "name" in indexes:
        name, _changed = parse_string(cell(raw, indexes.get("name")), NAME_NULLS)
    else:
        first, _changed = parse_string(cell(raw, indexes.get("first_name")), NAME_NULLS)
        last, _changed = parse_string(cell(raw, indexes.get("last_name")), NAME_NULLS)
        name = " ".join(part for part in (first, last) if part)
    age, _changed, _event = parse_age(cell(raw, indexes.get("age")))
    gender, _changed = parse_string(cell(raw, indexes.get("gender")), GENERIC_NULLS)
    estimated_value, _changed = parse_money(cell(raw, indexes.get("estimated_value")))
    estimated_equity, _changed = parse_money(cell(raw, indexes.get("estimated_equity")))
    last_sale_amount, _changed = parse_money(cell(raw, indexes.get("last_sale_amount")))
    last_sale_date, _changed = parse_string(cell(raw, indexes.get("last_sale_date")), GENERIC_NULLS)
    email, _changed = parse_string(cell(raw, indexes.get("email")), GENERIC_NULLS)
    ownership_type, _changed = parse_string(cell(raw, indexes.get("ownership_type")), GENERIC_NULLS)
    occupancy_type, _changed = parse_string(cell(raw, indexes.get("occupancy_type")), GENERIC_NULLS)
    line_type = detect_line_type(phone) if phone else "unknown"
    lead_score, score_band = compute_score(
        name=name,
        email=email,
        age=age,
        estimated_value=estimated_value,
        estimated_equity=estimated_equity,
        touch_category=None,
        line_type=line_type,
    )
    tags = compute_tags(
        name=name,
        email=email,
        age=age,
        gender=gender,
        estimated_value=estimated_value,
        estimated_equity=estimated_equity,
        last_sale_amount=last_sale_amount,
        last_sale_date=last_sale_date,
        ownership_type=ownership_type,
        occupancy_type=occupancy_type,
        lead_score=lead_score,
        score_band=score_band,
        line_type=line_type,
        status="未触达",
    )
    return (
        phone,
        name,
        age,
        gender,
        estimated_value,
        estimated_equity,
        last_sale_amount,
        last_sale_date,
        email,
        ownership_type,
        occupancy_type,
        lead_score,
        score_band,
        line_type,
        tags,
    )


def insert_phone_rows(rows: list[tuple]) -> None:
    if http_client is not None:
        http_client.insert(TABLE, rows, column_names=list(COLUMNS), database=DATABASE)
        return
    proc = subprocess.run(
        ["docker", "exec", "-i", CONTAINER, "clickhouse-client", "--query", INSERT_SQL],
        input=render_tsv(rows),
        capture_output=True,
        check=False,
        creationflags=_CREATE_NO_WINDOW,
    )
    if proc.returncode != 0:
        message = proc.stderr.decode("utf-8", "replace").strip()
        raise RuntimeError(message or f"clickhouse-client 退出码 {proc.returncode}")


def flush_base_batch(
    batch: list[tuple],
    index: dict[str, tuple] | None,
) -> tuple[int, int]:
    """Process batch with smart merge: merge new records with existing DB records."""
    if not batch:
        return 0, 0

    written = 0
    skipped = 0
    merged_count = 0
    history_changes = []

    # Process each record in batch
    for new_row in batch:
        phone = new_row[0]

        # Get existing record from index or DB
        existing = None
        if index is not None:
            existing = index.get(phone)
        else:
            # Query DB for this phone
            result = db.query(
                f"SELECT {', '.join(COLUMNS)} FROM {DATABASE}.{TABLE} "
                f"WHERE phone = {quote_string(phone)}"
            )
            if rows:
                existing = rows[0]

        if existing:
            old_score = int(existing[11]) if existing[11] else 0  # lead_score
            old_band = existing[12]   # score_band
# Smart merge: combine best fields from both records
            merged = merge_records(existing, new_row)

            # Recompute score with merged data (including line_type from merged)
            lead_score, score_band = compute_merged_score(merged)

            # Replace computed fields - convert to list, modify, then back to tuple
            merged_list = list(merged)
            merged_list[11] = lead_score  # lead_score
            merged_list[12] = score_band  # score_band
            # Compute tags for merged record
            merged_tags = compute_tags_from_record(merged_list, status="未触达")
            merged_list[14] = merged_tags  # tags
            merged = tuple(merged_list)

            # Only write if meaningfully different
            if records_differ(existing, merged):
                insert_phone_rows([merged])
                written += 1
                merged_count += 1

                # Log score change if different
                delta = lead_score - old_score
                if delta != 0:
                    history_changes.append({
                        "phone": phone,
                        "reason": "import_merge",
                        "old_score": old_score,
                        "new_score": lead_score,
                        "old_band": old_band or "较弱",
                        "new_band": score_band,
                        "detail": '{"source": "base_import"}',
                    })
            else:
                skipped += 1
        else:
            # New phone, insert directly (tags already computed in cleaned_record)
            insert_phone_rows([new_row])
            written += 1

    if history_changes:
        log_score_changes(history_changes)

    batch.clear()
    return written, skipped


def import_base(stream: IO[bytes]) -> tuple[int, int, int]:
    """Import base records with smart deduplication.

    Returns:
        (read, written, merged) counts
    """
    stream.seek(0)
    wrapper = io.TextIOWrapper(stream, encoding="utf-8-sig", errors="replace", newline="")  # type: ignore[arg-type]
    reader = csv.reader(wrapper)
    read = 0
    written = 0
    merged = 0
    skipped = 0
    index = load_phone_snapshot(db)
    try:
        try:
            header = next(reader)
        except StopIteration as exc:
            raise HTTPException(status_code=400, detail="文件是空的") from exc
        try:
            indexes = resolve_indexes(header)
        except SystemExit as exc:
            detail = exc.code if isinstance(exc.code, str) else "CSV 表头对不上"
            raise HTTPException(status_code=400, detail=detail) from exc
        batch: list[tuple] = []
        for raw in reader:
            if not any(part.strip() for part in raw):
                continue
            row = coerce_record(cleaned_record(raw, indexes))
            read += 1
            batch.append(row)
            if len(batch) < BATCH_SIZE:
                continue
            batch_written, batch_skipped = flush_base_batch(batch, index)
            written += batch_written
            skipped += batch_skipped
        batch_written, batch_skipped = flush_base_batch(batch, index)
        written += batch_written
        skipped += batch_skipped
    finally:
        wrapper.detach()
    if read == 0:
        raise HTTPException(status_code=400, detail="文件里没有可导入的号码")
    dedup_report(read, written, skipped)
    return written, skipped, 0  # merged count tracked internally


def preview_import_base(stream: IO[bytes], max_sample: int = 5000) -> dict:
    """预览底库导入：解析文件、模拟合并、返回统计预估，不写入 DB。"""
    stream.seek(0)
    wrapper = io.TextIOWrapper(stream, encoding="utf-8-sig", errors="replace", newline="")  # type: ignore[arg-type]
    reader = csv.reader(wrapper)
    try:
        try:
            header = next(reader)
        except StopIteration as exc:
            raise HTTPException(status_code=400, detail="文件是空的") from exc
        try:
            indexes = resolve_indexes(header)
        except SystemExit as exc:
            detail = exc.code if isinstance(exc.code, str) else "CSV 表头对不上"
            raise HTTPException(status_code=400, detail=detail) from exc

        # 只采样前 max_sample 行
        sample_rows = []
        errors = []
        field_presence = {name: 0 for name in ["name", "email", "age", "estimated_value", "estimated_equity", "phone"]}
        total_parsed = 0

        for row_num, raw in enumerate(reader, start=2):  # 行号从 2 开始（1 是表头）
            if total_parsed >= max_sample:
                break
            if not any(part.strip() for part in raw):
                continue

            try:
                row = coerce_record(cleaned_record(raw, indexes))
            except Exception as exc:
                errors.append(f"第 {row_num} 行解析失败: {exc}")
                continue

            total_parsed += 1
            phone = row[0]

            # 字段覆盖率统计
            if row[1]: field_presence["name"] += 1
            if row[8]: field_presence["email"] += 1
            if row[2]: field_presence["age"] += 1
            if row[4]: field_presence["estimated_value"] += 1
            if row[5]: field_presence["estimated_equity"] += 1
            if phone: field_presence["phone"] += 1

            # 查询是否已存在（仅采样查询，避免全表扫描）
            existing = None
            try:
                existing_result = db.query(
                    f"SELECT {', '.join(COLUMNS)} FROM {DATABASE}.{TABLE} "
                    f"WHERE phone = {quote_string(phone)}"
                )
                existing_rows = existing_result.result_rows
                if existing_rows:
                    existing = existing_rows[0]
            except Exception:
                pass  # 查询失败视为新号码

            if existing:
                # 模拟合并
                merged = merge_records(existing, row)
                lead_score, score_band = compute_merged_score(merged)
                delta = lead_score - (existing[11] or 0)
                action = "merged" if delta != 0 else "skipped"
            else:
                # 新号码
                lead_score, score_band = compute_score(
                    name=row[1] or "",
                    email=row[8] or "",
                    age=int(row[2] or 0),
                    estimated_value=int(row[4] or 0),
                    estimated_equity=int(row[5] or 0),
                    touch_category=None,
                    line_type=row[13] or "unknown",
                )
                action = "new"

            sample_rows.append({
                "phone": phone,
                "action": action,
                "lead_score": lead_score,
                "score_band": score_band,
                "delta": delta if existing else 0,
            })

    finally:
        wrapper.detach()

    # 汇总统计
    actions = {"new": 0, "merged": 0, "skipped": 0}
    score_dist = {"优质": 0, "良好": 0, "一般": 0, "较弱": 0}
    for r in sample_rows:
        actions[r["action"]] += 1
        score_dist[r["score_band"]] += 1

    # 按比例外推全量估算
    # 先获取文件总行数（不重新读取，用采样比例估算）
    # 这里简单返回采样统计，前端可根据文件大小自行估算

    field_coverage = {k: (v / total_parsed if total_parsed else 0) for k, v in field_presence.items()}

    return {
        "sample_rows": len(sample_rows),
        "total_parsed": total_parsed,
        "estimates": actions,
        "score_dist": score_dist,
        "field_coverage": field_coverage,
        "warnings": errors[:20],  # 只返回前 20 个错误
        "sample_detail": sample_rows[:10],  # 返回前 10 条详情供前端展示
    }


@app.post("/import/preview")
async def preview_import(file: UploadFile = File(...)) -> dict:
    """预览底库导入效果，不写入数据库。"""
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in {".csv", ".txt"}:
        raise HTTPException(status_code=400, detail="底库只接收 CSV 或 TXT，按行导入")
    try:
        result = await asyncio.to_thread(preview_import_base, file.file)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"预览失败: {exc}") from exc
    return {"ok": True, **result}


@app.post("/upload_base")
async def upload_base(file: UploadFile = File(...)) -> dict:
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in {".csv", ".txt"}:
        raise HTTPException(status_code=400, detail="底库只接收 CSV 或 TXT，按行导入")
    try:
        written, skipped, merged = await asyncio.to_thread(import_base, file.file)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail="底库导入失败") from exc
    invalidate_stats()
    return {"ok": True, "written": written, "skipped": skipped, "merged": merged}


def load_pool_snapshot() -> dict[str, str] | None:
    if not table_exists("number_pool"):
        return {}
    count = int(db.command(f"SELECT count() FROM {DATABASE}.number_pool"))
    if count > 3_000_000:
        return None
    result = db.query(
        "SELECT phone, argMax(status, updated_at) "
        f"FROM {DATABASE}.number_pool GROUP BY phone"
    )
    return {str(phone): str(status) for phone, status in rows}


def pool_statuses(phones: list[str]) -> dict[str, str]:
    found: dict[str, str] = {}
    for start in range(0, len(phones), 1000):
        chunk = phones[start:start + 1000]
        listed = ", ".join(quote_string(phone) for phone in chunk)
        result = db.query(
            "SELECT phone, argMax(status, updated_at) "
            f"FROM {DATABASE}.number_pool "
            f"WHERE phone IN ({listed}) GROUP BY phone"
        )
        for phone, status in rows:
            found[str(phone)] = str(status)
    return found


def iter_uploaded_phones(stream: IO[bytes], suffix: str) -> Iterator[str]:
    if suffix == ".xlsx":
        yield from collect_phones_xlsx(stream)
        return
    stream.seek(0)
    wrapper = io.TextIOWrapper(stream, encoding="utf-8-sig", errors="replace", newline="")  # type: ignore[arg-type]
    try:
        for line in wrapper:
            for part in line.split(","):
                phone = digits_only(part)
                if phone:
                    yield phone
    finally:
        wrapper.detach()


def import_pool(stream: IO[bytes], suffix: str) -> tuple[int, list[str]]:
    label = TOUCHED_LABEL
    ensure_mark_table("number_pool")
    # 与三类上传一致：时间戳严格递增，避免同毫秒下 ReplacingMergeTree
    # 任意保留一条，导致「已触达」记录被旧行盖掉。
    moment = next_moment("number_pool")
    index = load_pool_snapshot()
    read = 0
    written = 0
    skipped = 0
    batch: list[str] = []
    written_phones: list[str] = []

    def flush() -> None:
        nonlocal written, skipped
        if not batch:
            return
        phones = batch
        if index is None:
            current = pool_statuses(batch)
            phones = []
            seen: set[str] = set()
            for phone in batch:
                if phone in seen or current.get(phone) == label:
                    skipped += 1
                    continue
                seen.add(phone)
                phones.append(phone)
        rows = [(phone, label, moment) for phone in phones]
        if rows:
            write_rows("number_pool", ["phone", "status", "updated_at"], rows)
            written += len(rows)
            written_phones.extend(phones)
        batch.clear()

    for phone in iter_uploaded_phones(stream, suffix):
        read += 1
        if index is not None and index.get(phone) == label:
            skipped += 1
            continue
        if index is not None:
            index[phone] = label
        batch.append(phone)
        if len(batch) >= BATCH_SIZE:
            flush()
    flush()
    if read == 0:
        raise HTTPException(status_code=400, detail="文件里没有可导入的号码")
    dedup_report(read, written, skipped)
    return written, written_phones


@app.post("/upload_pool")
async def upload_pool(file: UploadFile = File(...)) -> dict:
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in {".txt", ".csv", ".xlsx"}:
        raise HTTPException(status_code=400, detail="只接收 TXT、CSV 或 XLSX 文件")
    try:
        accepted, written_phones = await asyncio.to_thread(import_pool, file.file, suffix)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail="导入失败") from exc
    invalidate_stats()
    score_refresh = {"refreshed": 0, "score_changes": {"up": 0, "down": 0, "same": 0}, "total_delta": 0}
    if written_phones:
        score_refresh = refresh_scores_for_phones(written_phones)
    return {
        "ok": True,
        "accepted": accepted,
        "label": TOUCHED_LABEL,
        "ranked": False,
        "refresh_stats": True,
        "score_refresh": score_refresh,
    }


@app.post("/upload_invalid")
async def upload_invalid(file: UploadFile = File(...)) -> dict:
    return await receive_marked(file, "touch_results", "category", "触达无效")


@app.post("/upload_valid")
async def upload_valid(file: UploadFile = File(...)) -> dict:
    return await receive_marked(file, "touch_results", "category", "触达有效")


@app.post("/upload_customer")
async def upload_customer(file: UploadFile = File(...)) -> dict:
    return await receive_marked(file, "touch_results", "category", "触达已开客")


# ==================== 管理后台：在线去重 ====================

@app.post("/admin/dedup")
def admin_dedup():
    """在线去重：建新表 → 插入去重数据 → 原子切换。后台执行。"""

    def _run():
        try:
            ch = connect()

            # 1. 建去重目标表
            ch.command("""
                CREATE TABLE IF NOT EXISTS phone_filter_engine.phone_records_dedup
                (
                    phone String,
                    name String,
                    age UInt16,
                    gender LowCardinality(String),
                    estimated_value UInt64,
                    estimated_equity UInt64,
                    last_sale_amount UInt64,
                    last_sale_date String,
                    email String,
                    ownership_type LowCardinality(String),
                    occupancy_type LowCardinality(String),
                    lead_score UInt8 DEFAULT 0,
                    score_band LowCardinality(String) DEFAULT '弱',
                    line_type LowCardinality(String) DEFAULT 'unknown',
                    tags Array(LowCardinality(String)) DEFAULT [],
                    reach_status String DEFAULT '',
                    state String DEFAULT ''
                )
                ENGINE = ReplacingMergeTree()
                ORDER BY (phone)
            """)
            print("[dedup] 目标表已创建")

            # 2. 插入去重数据（带优先级保护）
            print("[dedup] 开始插入去重数据，预计耗时 30-60 分钟...")
            try:
                ch.command("""
                    INSERT INTO phone_filter_engine.phone_records_dedup
                    SELECT
                        phone,
                        argMax(name,             lead_score * 1000000 + if(reach_status != '', 100000, 0) + rowNumberInAllBlocks()),
                        argMax(age,              lead_score * 1000000 + if(reach_status != '', 100000, 0) + rowNumberInAllBlocks()),
                        argMax(gender,           lead_score * 1000000 + if(reach_status != '', 100000, 0) + rowNumberInAllBlocks()),
                        argMax(estimated_value,  lead_score * 1000000 + if(reach_status != '', 100000, 0) + rowNumberInAllBlocks()),
                        argMax(estimated_equity, lead_score * 1000000 + if(reach_status != '', 100000, 0) + rowNumberInAllBlocks()),
                        argMax(last_sale_amount, lead_score * 1000000 + if(reach_status != '', 100000, 0) + rowNumberInAllBlocks()),
                        argMax(last_sale_date,   lead_score * 1000000 + if(reach_status != '', 100000, 0) + rowNumberInAllBlocks()),
                        argMax(email,            lead_score * 1000000 + if(reach_status != '', 100000, 0) + rowNumberInAllBlocks()),
                        argMax(ownership_type,   lead_score * 1000000 + if(reach_status != '', 100000, 0) + rowNumberInAllBlocks()),
                        argMax(occupancy_type,   lead_score * 1000000 + if(reach_status != '', 100000, 0) + rowNumberInAllBlocks()),
                        max(lead_score),
                        argMax(score_band,       lead_score * 1000000 + if(reach_status != '', 100000, 0) + rowNumberInAllBlocks()),
                        argMax(line_type,        lead_score * 1000000 + if(reach_status != '', 100000, 0) + rowNumberInAllBlocks()),
                        argMax(tags,             lead_score * 1000000 + if(reach_status != '', 100000, 0) + rowNumberInAllBlocks()),
                        argMax(reach_status,     lead_score * 1000000 + if(reach_status != '', 100000, 0) + rowNumberInAllBlocks()),
                        argMax(state,            lead_score * 1000000 + if(reach_status != '', 100000, 0) + rowNumberInAllBlocks())
                    FROM phone_filter_engine.phone_records
                    GROUP BY phone
                """)
                print("[dedup] 去重数据已插入")
            except Exception as e:
                print(f"[dedup] ❌ 插入失败: {e}")
                raise

            # 3. 验证
            old_count = ch.query("SELECT count() FROM phone_filter_engine.phone_records").result_rows[0][0]
            new_count = ch.query("SELECT count() FROM phone_filter_engine.phone_records_dedup").result_rows[0][0]
            print(f"[dedup] {old_count} → {new_count} (删除 {old_count - new_count} 重复行)")

            # 4. 原子切换
            ch.command("""
                RENAME TABLE
                    phone_filter_engine.phone_records TO phone_filter_engine.phone_records_before_dedup,
                    phone_filter_engine.phone_records_dedup TO phone_filter_engine.phone_records
            """)
            print("[dedup] ✅ 原子切换完成，旧表保留为 phone_records_before_dedup")

        except Exception as e:
            print(f"[dedup] ❌ 失败: {e}")

    threading.Thread(target=_run, daemon=True).start()
    return {"ok": True, "message": "dedup started in background"}


@app.get("/admin/dedup/status")
def dedup_status():
    """查询去重进度"""
    pool = get_pool()
    db_client = pool.get_client()
    try:
        rows = db.query(
            "SELECT name, total_rows, formatReadableSize(total_bytes) AS size "
            "FROM system.tables "
            "WHERE database='phone_filter_engine' "
            "AND name IN ('phone_records', 'phone_records_dedup', 'phone_records_before_dedup')"
        ).result_rows
        return {"tables": [{"name": r[0], "rows": r[1], "size": r[2]} for r in rows]}
    finally:
        pool.return_client(db_client)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=9001)
