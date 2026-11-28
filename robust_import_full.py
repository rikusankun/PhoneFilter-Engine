#!/usr/bin/env python3
# robust_import_full.py - 完整列聚合，保留所有字段
import csv
import glob
import os
from pathlib import Path

BASE_DIR = Path(r"D:\开发项目\PhoneFilter-Engine")
DATA_BASE = BASE_DIR / "data_base"
DATA_POOL = BASE_DIR / "data_pool"

# 目标表头 (与 ClickHouse 表结构一致)
TARGET_HEADER = [
    'phone', 'name', 'age', 'gender', 'estimated_value', 'estimated_equity',
    'last_sale_amount', 'last_sale_date', 'email', 'ownership_type', 'occupancy_type'
]

# 源表头到目标表头的映射
HEADER_MAP = {
    'phone': 'phone', 'Phone': 'phone', '手机号': 'phone', '电话': 'phone', '号码': 'phone',
    'name': 'name', 'Name': 'name', '姓名': 'name',
    'age': 'age', 'Age': 'age', '年龄': 'age',
    'gender': 'gender', 'Gender': 'gender', '性别': 'gender', 'sex': 'gender',
    'estimated_value': 'estimated_value', 'Estimated Value': 'estimated_value', 
    'estimated_equity': 'estimated_equity', 'Estimated Equity': 'estimated_equity',
    'last_sale_amount': 'last_sale_amount', 'Last Sale Amount': 'last_sale_amount',
    'last_sale_date': 'last_sale_date', 'Last Sale Date': 'last_sale_date',
    'email': 'email', 'Email': 'email', '邮箱': 'email',
    'ownership_type': 'ownership_type', 'Ownership Type': 'ownership_type',
    'occupancy_type': 'occupancy_type', 'Occupancy Type': 'occupancy_type',
}

def clean_value(val: str, field: str) -> str:
    """清洗字段值"""
    val = val.strip().strip('"').strip("'")
    if field in ['estimated_value', 'estimated_equity', 'last_sale_amount']:
        # 金额字段：只保留数字和小数点
        return ''.join(c for c in val if c.isdigit() or c == '.') or '0'
    elif field == 'age':
        return ''.join(c for c in val if c.isdigit()) or '0'
    elif field == 'last_sale_date':
        return val.replace('/', '-')
    return val

def process_csv_files():
    print("[INFO] 正在聚合底料库 (完整字段)...")
    master_path = BASE_DIR / "data_base" / "master_database.csv"
    
    # 源表头 -> 目标列索引映射
    col_mapping = None
    total_rows = 0
    
    with open(master_path, 'w', encoding='utf-8', newline='') as f_out:
        writer = csv.writer(f_out)
        writer.writerow(TARGET_HEADER)
        
        csv_files = sorted(glob.glob(str(DATA_BASE / "*.csv")))
        print(f"[INFO] 发现 {len(csv_files)} 个 CSV 文件")
        
        for f_path in csv_files:
            try:
                with open(f_path, 'r', encoding='utf-8', errors='ignore') as f_in:
                    # 检测编码
                    sample = f_in.read(10000)
                    f_in.seek(0)
                    
                    reader = csv.reader(f_in)
                    rows = list(reader)
                    if not rows:
                        continue
                    
                    src_header = rows[0]
                    # 建立源列索引到目标列的映射
                    if col_mapping is None:
                        col_mapping = {}
                        for i, col in enumerate(src_header):
                            col_clean = col.strip()
                            if col_clean in HEADER_MAP:
                                col_mapping[i] = HEADER_MAP[col_clean]
                    
                    # 处理数据行
                    for row in rows[1:]:
                        if len(row) < 2:
                            continue
                        
                        out_row = [''] * len(TARGET_HEADER)
                        for src_idx, val in enumerate(row):
                            if src_idx in col_mapping:
                                target_field = col_mapping[src_idx]
                                target_idx = TARGET_HEADER.index(target_field)
                                out_row[target_idx] = clean_value(val, target_field)
                        
                        # 只有有电话号码才写入
                        phone = out_row[0]
                        if phone and len(''.join(filter(str.isdigit, phone))) >= 10:
                            writer.writerow(out_row)
                            total_rows += 1
                            
            except Exception as e:
                print(f"  [WARN] 跳过 {os.path.basename(f_path)}: {e}")
        
        print(f"[OK] 底料聚合完成: {total_rows:,} 条 -> master_database.csv")
    return total_rows

def process_touch_files():
    print("[INFO] 正在聚合触达记录...")
    touch_path = DATA_POOL / "touch_history.csv"
    seen_phones = set()
    count = 0
    
    with open(BASE_DIR / "data_pool" / "touch_history.csv", 'w', encoding='utf-8', newline='') as f_out:
        writer = csv.writer(f_out)
        writer.writerow(['phone', 'category'])
        
        txt_files = sorted(glob.glob(str(DATA_POOL / "*.txt")))
        print(f"[INFO] 发现 {len(txt_files)} 个 TXT 文件")
        
        for f_path in txt_files:
            try:
                with open(f_path, 'r', encoding='utf-8', errors='ignore') as f_in:
                    for line in f_in:
                        phone = line.strip()
                        if phone and phone.isdigit() and phone not in seen_phones:
                            writer.writerow([phone, '触达有效'])
                            seen_phones.add(phone)
                            count += 1
            except Exception as e:
                print(f"  [WARN] 跳过 {os.path.basename(f_path)}: {e}")
    
    print(f"[OK] 触达聚合完成: {count:,} 条 -> touch_history.csv")
    return count

if __name__ == "__main__":
    BASE_DIR = Path(r"D:\开发项目\PhoneFilter-Engine")
    DATA_BASE = BASE_DIR / "data_base"
    DATA_POOL = BASE_DIR / "data_pool"
    
    print("=" * 50)
    print("PhoneFilter-Engine 完整字段聚合")
    print("=" * 50)
    
    process_csv_files()
    process_touch_files()
    
    print("\n[OK] 聚合完毕！现在可以运行 python import_all.py 进行入库")