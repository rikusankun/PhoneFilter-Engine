#!/usr/bin/env python3
# import_robust.py - 更健壮的导入脚本，处理各种CSV异常
import os
import subprocess
import sys
import chardet
import csv
import io
from pathlib import Path

CH_DB = "phone_filter_engine"

DOCKER_CMD = ["docker", "exec", "-i", "PhoneFilter_Engine", "clickhouse-client"]
DOCKER_CMD += ["--host=localhost", "--port=9000", "--user=default", "--password="]

def run_ch(query: str, stdin_data: str = None) -> bool:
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
        print(f"  [FAIL] Timeout")
        return False
    except Exception as e:
        print(f"  [FAIL] {e}")
        return False

def detect_encoding(file_path):
    with open(file_path, 'rb') as f:
        raw = f.read(50000)
    result = chardet.detect(raw)
    return result['encoding'] or 'utf-8'

def read_file_safe(file_path):
    encoding = detect_encoding(file_path)
    for enc in [encoding, 'gbk', 'gb2312', 'utf-8', 'utf-8-sig']:
        try:
            with open(file_path, 'r', encoding=enc) as f:
                return f.read()
        except UnicodeDecodeError:
            continue
    with open(file_path, 'r', encoding='utf-8', errors='replace') as f:
        return f.read()

def normalize_csv_content(content: str) -> str:
    """标准化 CSV 内容，处理各种异常"""
    lines = content.splitlines()
    if not lines:
        return ""
    
    # 解析表头
    reader = csv.reader(io.StringIO(content))
    rows = list(reader)
    if not rows:
        return ""
    
    header = rows[0]
    print(f"  表头: {header}")
    
    # 标准化列名映射
    col_mapping = {}
    for i, col in enumerate(header):
        col_lower = col.strip().lower()
        if col_lower in ['phone', '手机号', '电话', '号码', 'mobile']:
            col_mapping[i] = 'phone'
        elif col_lower in ['gender', '性别', 'sex']:
            col_mapping[i] = 'gender'
        elif col_lower in ['age', '年龄']:
            col_mapping[i] = 'age'
        elif col_lower in ['name', '姓名', 'full_name']:
            col_mapping[i] = 'name'
        elif col_lower in ['email', '邮箱', '邮件']:
            col_mapping[i] = 'email'
        elif col_lower in ['estimated_value', '估值', '房产估值', 'property_value']:
            col_mapping[i] = 'estimated_value'
        elif col_lower in ['estimated_equity', '权益', '净值', 'equity']:
            col_mapping[i] = 'estimated_equity'
        elif col_lower in ['last_sale_amount', '最后成交额', '成交额']:
            col_mapping[i] = 'last_sale_amount'
        elif col_lower in ['last_sale_date', '最后成交日期', '成交日期']:
            col_mapping[i] = 'last_sale_date'
        elif col_lower in ['ownership_type', '产权类型', '所有权类型']:
            col_mapping[i] = 'ownership_type'
        elif col_lower in ['occupancy_type', '入住类型', '居住类型']:
            col_mapping[i] = 'occupancy_type'
    
    # 如果没有识别到关键列，尝试按位置推断
    if not any(v == 'phone' for v in col_mapping.values()) and len(header) > 0:
        col_mapping[0] = 'phone'
    if not any(v == 'gender' for v in col_mapping.values()) and len(header) > 1:
        col_mapping[1] = 'gender'
    
    # 标准输出列顺序
    output_header = ['phone', 'name', 'age', 'gender', 'estimated_value', 'estimated_equity', 
                     'last_sale_amount', 'last_sale_date', 'email', 'ownership_type', 'occupancy_type']
    
    output_lines = [','.join(output_header)]
    
    for row in rows[1:]:
        if len(row) < 2:
            continue
        
        # 提取字段
        phone = ''
        gender = ''
        age = '0'
        name = ''
        email = ''
        est_val = '0'
        est_eq = '0'
        ls_amt = '0'
        ls_date = ''
        own_type = ''
        occ_type = ''
        
        for idx, val in enumerate(row):
            if idx in col_mapping:
                field = col_mapping[idx]
                val = val.strip().strip('"').strip("'")
                if field == 'phone':
                    phone = ''.join(filter(str.isdigit, val))
                elif field == 'gender':
                    gender = val
                elif field == 'age':
                    age = ''.join(filter(str.isdigit, val)) or '0'
                elif field == 'name':
                    name = val
                elif field == 'email':
                    email = val
                elif field == 'estimated_value':
                    est_val = ''.join(filter(lambda c: c.isdigit() or c == '.', val)) or '0'
                elif field == 'estimated_equity':
                    est_eq = ''.join(filter(lambda c: c.isdigit() or c == '.', val)) or '0'
                elif field == 'last_sale_amount':
                    ls_amt = ''.join(filter(lambda c: c.isdigit() or c == '.', val)) or '0'
                elif field == 'last_sale_date':
                    ls_date = val
                elif field == 'ownership_type':
                    own_type = val
                elif field == 'occupancy_type':
                    occ_type = val
        
        if phone and len(phone) >= 10:
            # 转义CSV字段
            def esc(v):
                if ',' in v or '"' in v or '\n' in v:
                    return '"' + v.replace('"', '""') + '"'
                return v
            
            out_row = [
                esc(phone), esc(name), esc(age), esc(gender), esc(est_val), esc(est_eq),
                esc(ls_amt), esc(ls_date), esc(email), esc(own_type), esc(occ_type)
            ]
            output_lines.append(','.join(out_row))
    
    return '\n'.join(output_lines)

def import_csv_files():
    print("[1/4] 导入底料库...")
    csv_files = list(DATA_BASE.glob("*.csv"))
    print(f"  发现 {len(csv_files)} 个 CSV 文件")
    
    success = 0
    fail = 0
    
    for i, f in enumerate(csv_files, 1):
        print(f"  [{i}/{len(csv_files)}] 导入 {f.name}...", end=" ")
        try:
            content = read_file_safe(f)
            normalized = normalize_csv_content(content)
            if run_ch(f"INSERT INTO {CH_DB}.phone_records FORMAT CSVWithNames", normalized):
                print("OK")
                success += 1
            else:
                print("FAIL")
        except Exception as e:
            print(f"FAIL ({e})")
            fail += 1
    
    print(f"  [OK] 底料库导入完成: 成功 {success}, 失败 {fail}")

BASE_DIR = Path(r"D:\开发项目\PhoneFilter-Engine")
DATA_BASE = BASE_DIR / "data_base"
DATA_POOL = BASE_DIR / "data_pool"
CH_DB = "phone_filter_engine"

def run_ch(query: str, stdin_data: str = None) -> bool:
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
        print(f"  [FAIL] Timeout")
        return False
    except Exception as e:
        print(f"  [FAIL] {e}")
        return False

def detect_encoding(file_path):
    with open(file_path, 'rb') as f:
        raw = f.read(50000)
    result = chardet.detect(raw)
    return result['encoding'] or 'utf-8'

def read_file_safe(file_path):
    encoding = detect_encoding(file_path)
    for enc in [detect_encoding(file_path), 'gbk', 'gb2312', 'utf-8', 'utf-8-sig']:
        try:
            with open(file_path, 'r', encoding=enc) as f:
                return f.read()
        except UnicodeDecodeError:
            continue
    with open(file_path, 'r', encoding='utf-8', errors='replace') as f:
        return f.read()

def main():
    print("=" * 50)
    print("PhoneFilter-Engine 修正版导入")
    print("=" * 50)
    
    import_csv_files()
    print("\n完成！")

if __name__ == "__main__":
    main()