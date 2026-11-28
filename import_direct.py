#!/usr/bin/env python3
# import_direct.py - 直接导入 CSV/TXT 到 ClickHouse (通过 docker exec)
import os
import subprocess
import sys
import chardet
from pathlib import Path

CH_HOST = "localhost"
CH_PORT = 9000
CH_USER = "default"
CH_PASS = ""
CH_DB = "phone_filter_engine"

BASE_DIR = Path(r"D:\开发项目\PhoneFilter-Engine")
DATA_BASE = BASE_DIR / "data_base"
DATA_POOL = BASE_DIR / "data_pool"

DOCKER_CMD = ["docker", "exec", "-i", "PhoneFilter_Engine", "clickhouse-client"]
DOCKER_CMD += [f"--host={CH_HOST}", f"--port={CH_PORT}", f"--user={CH_USER}", f"--password={CH_PASS}"]

def run_ch(query: str, stdin_data: str = None) -> bool:
    cmd = DOCKER_CMD + [f"--query={query}"]
    try:
        if stdin_data:
            r = subprocess.run(cmd, input=stdin_data.encode('utf-8'), capture_output=True, timeout=300)
        else:
            r = subprocess.run(cmd, capture_output=True, timeout=300)
        if r.returncode != 0:
            print(f"  [FAIL] {r.stderr.decode('utf-8', errors='ignore').strip()}")
            return False
        return True
    except subprocess.TimeoutExpired:
        print(f"  [FAIL] Timeout")
        return False
    except Exception as e:
        print(f"  [FAIL] {e}")
        return False

def detect_encoding(file_path):
    """检测文件编码"""
    with open(file_path, 'rb') as f:
        raw = f.read(10000)
    result = chardet.detect(raw)
    return result['encoding'] or 'utf-8'

def read_file_safe(file_path):
    """安全读取文件，自动检测编码"""
    encoding = detect_encoding(file_path)
    try:
        with open(file_path, 'r', encoding=encoding) as f:
            return f.read()
    except UnicodeDecodeError:
        # 尝试常见中文编码
        for enc in ['gbk', 'gb2312', 'utf-8', 'utf-8-sig']:
            try:
                with open(file_path, 'r', encoding=enc) as f:
                    return f.read()
            except UnicodeDecodeError:
                continue
    # 最后兜底：忽略错误
    with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
        return f.read()

def import_csv_files():
    """导入所有 CSV 文件到 phone_records"""
    print("[1/4] 导入底料库...")
    csv_files = list(DATA_BASE.glob("*.csv"))
    print(f"  发现 {len(csv_files)} 个 CSV 文件")
    
    for i, f in enumerate(csv_files, 1):
        print(f"  [{i}/{len(csv_files)}] 导入 {f.name}...", end=" ")
        content = read_file_safe(f)
        if run_ch(f"INSERT INTO {CH_DB}.phone_records FORMAT CSVWithNames", content):
            print("OK")
        else:
            print("FAIL")
    print("  [OK] 底料库导入完成")

def update_states():
    """补全州信息"""
    print("[2/4] 补全州信息...")
    if run_ch(f"ALTER TABLE {CH_DB}.phone_records UPDATE state = dictGet('jubao.npa_us_dict', 'state', toUInt64(substr(phone, 1, 3))) WHERE state = '' OR state IS NULL"):
        print("  [OK] 州信息补全完成")
    else:
        print("  [FAIL] 州信息补全失败")

def import_txt_files():
    """导入所有 TXT 文件到 touch_results"""
    print("[3/4] 导入触达记录...")
    txt_files = list(DATA_POOL.glob("*.txt"))
    print(f"  发现 {len(txt_files)} 个 TXT 文件")
    
    for i, f in enumerate(txt_files, 1):
        print(f"  [{i}/{len(txt_files)}] 导入 {f.name}...", end=" ")
        content = read_file_safe(f)
        lines = content.strip().split('\n')
        new_content = '\n'.join([f"{line}\t触达有效" for line in lines if line.strip().isdigit()])
        if run_ch(f"INSERT INTO {CH_DB}.touch_results FORMAT TabSeparated", new_content):
            print("OK")
        else:
            print("FAIL")
    print("  [OK] 触达记录导入完成")

def update_reach_status():
    """更新触达状态"""
    print("[4/4] 更新触达状态...")
    query = f"""
    ALTER TABLE {CH_DB}.phone_records r
    INNER JOIN (
        SELECT phone, argMax(category, updated_at) AS category
        FROM {CH_DB}.touch_results
        GROUP BY phone
    ) t ON r.phone = t.phone
    SET r.reach_status = t.category
    WHERE r.reach_status = 'new' OR r.reach_status = ''
    """
    if run_ch(query.strip()):
        print("  [OK] 状态更新完成")
    else:
        print("  [FAIL] 状态更新失败")

def verify():
    """验证结果"""
    print("\n验证结果...")
    run_ch(f"SELECT reach_status, count() FROM {CH_DB}.phone_records GROUP BY reach_status ORDER BY count() DESC")

def main():
    print("=" * 50)
    print("PhoneFilter-Engine 直接导入 ClickHouse (via Docker)")
    print("=" * 50)
    
    import_csv_files()
    update_states()
    import_txt_files()
    update_reach_status()
    verify()
    
    print("\n" + "=" * 50)
    print("所有步骤完成！")
    print("=" * 50)

if __name__ == "__main__":
    main()