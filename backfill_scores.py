#!/usr/bin/env python3
"""Backfill lead_score and score_band for existing phone_records.

Run after adding the columns to compute scores for all existing records.
Processes in batches to avoid memory issues.
"""

import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from import_data import connect, DATABASE, TABLE, BATCH_SIZE
from lead_scoring import compute_score


def backfill_scores(batch_size: int = 100_000, dry_run: bool = False) -> None:
    """Backfill lead_score and score_band for all records in phone_records."""
    print(f"Connecting to ClickHouse...")
    db = connect("")

    # Get total count
    total = int(db.command(f"SELECT count() FROM {DATABASE}.{TABLE} WHERE match(phone, '^[0-9]+$')"))
    print(f"Total records to process: {total:,}")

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

        # Fetch batch with needed columns + touch category + line_type
        rows = db.query_rows(
            f"SELECT phone, name, email, age, estimated_value, estimated_equity, line_type "
            f"FROM {DATABASE}.{TABLE} FINAL "
            f"WHERE match(phone, '^[0-9]+$') "
            f"ORDER BY phone LIMIT {batch_size} OFFSET {offset}"
        )

        if not rows:
            break

        # Compute scores and prepare updates
        update_rows = []
        for row in rows:
            phone, name, email, age, estimated_value, estimated_equity, line_type = row
            touch_rows = db.query_rows(
                f"SELECT argMax(category, updated_at) FROM {DATABASE}.touch_results "
                f"WHERE phone = '{phone}'"
            )
            touch_category = touch_rows[0][0] if touch_rows and touch_rows[0][0] else None

            lead_score, score_band = compute_score(
                name=name or "",
                email=email or "",
                age=int(age or 0),
                estimated_value=int(estimated_value or 0),
                estimated_equity=int(estimated_equity or 0),
                touch_category=touch_category,
                line_type=line_type or "unknown",
            )
            update_rows.append((phone, lead_score, score_band))

        # Batch insert updates (ReplacingMergeTree will deduplicate by phone)
        cols = ["phone", "lead_score", "score_band"]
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

    parser = argparse.ArgumentParser(description="Backfill lead scores for existing phone records")
    parser.add_argument("--batch-size", type=int, default=100_000, help="Batch size (default: 100000)")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be done without making changes")
    args = parser.parse_args()

    backfill_scores(batch_size=args.batch_size, dry_run=args.dry_run)