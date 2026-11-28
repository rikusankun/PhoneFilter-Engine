#!/usr/bin/env python3
# import_all.py - Windows兼容的三步走导入脚本 (通过 docker exec)
import subprocess
import sys
import os

# ============== 配置区 ==============
CH_HOST = "localhost"
CH_PORT = 9000
CH_USER = "default"
CH_PASS = ""
CH_DB = "phone_filter_engine"

BASE_DIR = r"D:\开发项目\PhoneFilter-Engine"
BASE_FILE = os.path.join(BASE_DIR, "data_base", "master_database.csv")
TOUCH_FILE = os.path.join(BASE_DIR, "data_pool", "touch_history.csv")
DEL_DIR = os.path.join(BASE_DIR, "data_delete")
INVALID_FILE = os.path.join(DEL_DIR, "invalid_customers.txt")
VALID_FILE = os.path.join(DEL_DIR, "valid_customers.txt")
OPENED_FILE = os.path.join(DEL_DIR, "opened_customers.txt")

DOCKER_CMD = ["docker", "exec", "-i", "PhoneFilter_Engine", "clickhouse-client"]
DOCKER_CMD += [f"--host=localhost", f"--port=9000", f"--user=default", f"--password="]

def run_ch(query: str, stdin_data: str = None) -> bool:
    """执行ClickHouse查询，返回是否成功"""
    cmd = ["docker", "exec", "-i", "PhoneFilter_Engine", "clickhouse-client"] + [f"--query={query}"]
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
        print(f"  [FAIL] 超时")
        return False
    except Exception as e:
        print(f"  [FAIL] {e}")
        return False

def check_file(path: str, desc: str) -> bool:
    if not os.path.exists(path):
        print(f"[ERROR] {desc}不存在: {path}")
        return False
    print(f"  [OK] 找到 {desc}: {path}")
    return True

def main():
    print("=" * 50)
    print("PhoneFilter-Engine 数据导入三步走")
    print("=" * 50)
    print()

    # 检查文件
    print("检查文件...")
    ok = True
    ok &= check_file(BASE_FILE, "底料CSV")
    ok &= check_file(TOUCH_FILE, "触达CSV")
    ok &= check_file(INVALID_FILE, "invalid_customers")
    ok &= check_file(VALID_FILE, "valid_customers")
    ok &= check_file(OPENED_FILE, "opened_customers")
    if not ok:
        print("\n请先准备好上述文件，再运行脚本。")
        return 1
    print()

    # 步骤1: 导入底料 (流式分块导入，避免内存溢出)
    print("[1/4] 导入底料库...")
    CHUNK_SIZE = 1000000  # 每次导入 100 万行
    with open(BASE_FILE, 'r', encoding='utf-8') as f:
        header = f.readline()
        if not header:
            print("  [ERROR] 文件为空")
            return 1
        
        chunk_lines = [header]
        line_count = 0
        for line in f:
            chunk_lines.append(line)
            line_count += 1
            if line_count >= CHUNK_SIZE:
                chunk = ''.join(chunk_lines)
                if run_ch(f"INSERT INTO {CH_DB}.phone_records FORMAT CSVWithNames", chunk):
                    print(f"  [OK] 已导入 {line_count} 行")
                else:
                    return 1
                chunk_lines = [header]
                line_count = 0
        
        # 处理最后一块
        if len(chunk_lines) > 1:
            chunk = ''.join(chunk_lines)
            if run_ch(f"INSERT INTO {CH_DB}.phone_records FORMAT CSVWithNames", chunk):
                print(f"  [OK] 已导入最后 {line_count} 行")
            else:
                return 1
    
    print("  [OK] 底料导入完成")

    # 步骤2: 补全州信息
    print("[2/4] 补全州信息 (NPA字典)...")
    if run_ch(f"ALTER TABLE {CH_DB}.phone_records UPDATE state = dictGet('jubao.npa_us_dict', 'state', toUInt64(substr(phone, 1, 3))) WHERE state = '' OR state IS NULL"):
        print("  [OK] 州信息补全完成")
    else:
        return 1

    # 步骤3: 导入触达记录 (流式导入)
    print("[3/4] 导入触达记录...")
    CHUNK_SIZE = 500000
    with open(TOUCH_FILE, 'r', encoding='utf-8') as f:
        header = f.readline()
        if not header:
            print("  [ERROR] 文件为空")
            return 1
        
        chunk_lines = [header]
        line_count = 0
        for line in f:
            chunk_lines.append(line)
            line_count += 1
            if line_count >= CHUNK_SIZE:
                chunk = ''.join(chunk_lines)
                if run_ch(f"INSERT INTO {CH_DB}.touch_results FORMAT CSVWithNames", chunk):
                    print(f"  [OK] 已导入 {line_count} 行")
                else:
                    return 1
                chunk_lines = [header]
                line_count = 0
        
        if len(chunk_lines) > 1:
            chunk = ''.join(chunk_lines)
            if run_ch(f"INSERT INTO {CH_DB}.touch_results FORMAT CSVWithNames", chunk):
                print(f"  [OK] 已导入最后 {line_count} 行")
            else:
                return 1
    
    print("  [OK] 触达记录导入完成")

    # 步骤4: 剔除文件更新状态
    print("[4/4] 处理剔除文件更新状态...")
    
    print("  创建临时表...")
    if not run_ch(f"CREATE TABLE IF NOT EXISTS {CH_DB}.delete_list (phone String, type String) ENGINE = MergeTree() ORDER BY phone"):
        return 1
    
    for fname, ftype in [(INVALID_FILE, "invalid_customers"), (VALID_FILE, "valid_customers"), (OPENED_FILE, "opened_customers")]:
        print(f"  导入 {ftype}...")
        with open(fname, 'r', encoding='utf-8') as f:
            content = f.read()
        query = f"INSERT INTO {CH_DB}.delete_list FORMAT TabSeparated"
        # 这里需要处理：文件只有phone列，需要添加type列
        # 简单方式：用shell预处理或用Python拼接
        lines = content.strip().split('\n')
        new_content = '\n'.join([f"{line}\t{ftype}" for line in lines if line.strip()])
        if run_ch(query, new_content):
            print(f"    [OK] {ftype} 导入完成")
        else:
            return 1

    print("  更新 reach_status (核心步骤)...")
    update_sql = f"""
    ALTER TABLE {CH_DB}.phone_records
    UPDATE reach_status = CASE 
        WHEN phone IN (SELECT phone FROM {CH_DB}.delete_list WHERE type = 'invalid_customers') THEN '无效'
        WHEN phone IN (SELECT phone FROM {CH_DB}.delete_list WHERE type = 'valid_customers') THEN '有效'
        WHEN phone IN (SELECT phone FROM {CH_DB}.delete_list WHERE type = 'opened_customers') THEN '开客'
        ELSE reach_status
    END
    WHERE phone IN (SELECT phone FROM {CH_DB}.delete_list)
    """
    if run_ch(update_sql.strip()):
        print("  [OK] 状态更新完成")
    else:
        return 1

    print("  清理临时表...")
    run_ch(f"DROP TABLE IF EXISTS {CH_DB}.delete_list")

    print()
    print("=" * 50)
    print("验证状态分布...")
    run_ch(f"SELECT reach_status, count() FROM {CH_DB}.phone_records GROUP BY reach_status ORDER BY count() DESC")
    print("=" * 50)
    print("所有步骤执行完毕！")
    return 0

if __name__ == "__main__":
    sys.exit(main())