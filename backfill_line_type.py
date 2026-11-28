#!/usr/bin/env python3
"""Backfill line_type for existing phone_records.

Run after adding the line_type column to detect phone types for all existing records.
Processes in batches to avoid memory issues.
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from import_data import connect, DATABASE, TABLE
from line_type import detect_line_type


def backfill_line_type(batch_size: int = 100_000, dry_run: bool = False) -> None:
    """Backfill line_type for all records in phone_records."""
    print(f"Connecting to ClickHouse...")
    db = connect("")

    # Get total count of records with unknown line_type
    total = int(db.command(
        f"SELECT count() FROM {DATABASE}.{TABLE} FINAL "
        f"WHERE match(phone, '^[0-9]+$') AND line_type = 'unknown'"
    ))
    print(f"Records to process (line_type='unknown'): {total:,}")

    if total == 0:
        print("No records to process.")
        return

    if dry_run:
        print("DRY RUN - would process", total, "records in batches of", batch_size)
        return

    processed = 0
    start_time = time.time()

    for offset in range(0, total, batch_size):
        batch_start = time.time()

        # Fetch batch with phone numbers that have unknown line_type
        rows = db.query_rows(
            f"SELECT phone FROM {DATABASE}.{TABLE} FINAL "
            f"WHERE match(phone, '^[0-9]+$') AND line_type = 'unknown' "
            f"ORDER BY phone LIMIT {batch_size} OFFSET {offset}"
        )

        if not rows:
            break

        # Detect line types
        update_rows = []
        for row in rows:
            phone = row[0]
            line_type = detect_line_type(phone)
            update_rows.append((phone, line_type))

        # Batch insert updates (ReplacingMergeTree will deduplicate by phone)
        cols = ["phone", "line_type"]
        try:
            db.insert(TABLE, update_rows, column_names=cols, database=DATABASE)
        except Exception as e:
            print(f"Error inserting batch at offset {offset}: {e}")
            # Fallback to docker exec
            from import_data import render_tsv, CONTAINER
            import subprocess
            col_list = ", ".join(f"`{c}`" for c in cols)
            sql = f"INSERT INTO {DATABASE}.{TABLE} ({col_list}) FORMAT TabSeparated"
            proc = subprocess.run(
                ["docker", "exec", "-i", CONTAINER, "clickhouse-client", "--query", sql],
                input=render_tsv(update_rows),
                capture_output=True,
                check=False,
            )
            if proc.returncode != 0:
                raise RuntimeError(proc.stderr.decode("utf-8", "replace").strip())

        processed += len(rows)
        batch_time = time.time() - batch_start
        elapsed = time.time() - start_time
        rate = processed / elapsed if elapsed > 0 else 0
        eta = (total - processed) / rate if rate > 0 else 0

        print(
            f"  Batch {offset // batch_size + 1}: {len(rows):,} records "
            f"({processed:,}/{total:,} = {processed/total*100:.1f}%) "
            f"in {batch_time:.1f}s | {rate:,.0f}/s | ETA: {eta/60:.1f}min"
        )

    print(f"\nBackfill complete! Processed {processed:,} records in {time.time() - start_time:.1f}s")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Backfill line_type for existing phone records")
    parser.add_argument("--batch-size", type=int, default=100_000, help="Batch size (default: 100000)")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be done without making changes")
    args = parser.parse_args()

    backfill_line_type(batch_size=args.batch_size, dry_run=args.dry_run)