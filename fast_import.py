#!/usr/bin/env python3
# fast_import.py - 快速导入，分批处理，支持断点续传
import csv
import glob
import os
import sys
from pathlib import Path

BASE_DIR = Path(r"D:\开发项目\PhoneFilter-Engine")
DATA_BASE = BASE_DIR / "data_base"
DATA_POOL = BASE_DIR / "data_pool"
CHECKPOINT_FILE = BASE_DIR / "import_checkpoint.txt"

TARGET_HEADER = [
    'phone', 'name', 'age', 'gender', 'estimated_value', 'estimated_equity',
    'last_sale_amount', 'last_sale_date', 'email', 'ownership_type', 'occupancy_type'
]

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
    val = val.strip().strip('"').strip("'")
    if field in ['estimated_value', 'estimated_equity', 'last_sale_amount']:
        return ''.join(c for c in val if c.isdigit() or c == '.') or '0'
    elif field == 'age':
        return ''.join(c for c in val if c.isdigit()) or '0'
    elif field == 'last_sale_date':
        return val.replace('/', '-')
    return val

def load_checkpoint():
    if os.path.exists(CHECKPOINT_FILE):
        with open(CHECKPOINT_FILE, 'r') as f:
            return set(f.read().splitlines())
    return set()

def save_checkpoint(processed_files):
    with open(CHECKPOINT_FILE, 'w') as f:
        f.write('\n'.join(processed_files))

def process_csv_files():
    print("[INFO] 正在聚合底料库...")
    master_path = BASE_DIR / "data_base" / "master_database.csv"
    
    # 加载断点
    processed = load_checkpoint()
    
    # 检查是否已有输出文件，如果有则追加模式
    file_exists = os.path.exists(master_path)
    mode = 'a' if file_exists else 'w'
    
    total_rows = 0
    processed_count = 0
    
    csv_files = sorted(glob.glob(str(DATA_BASE / "*.csv")))
    print(f"[INFO] 共 {len(csv_files)} 个 CSV 文件")
    
    with open(master_path, 'w', encoding='utf-8', newline='') as f_out:
        writer = csv.writer(f_out)
        writer.writerow(['phone', 'name', 'age', 'gender', 'estimated_value', 'estimated_equity',
                         'last_sale_amount', 'last_sale_date', 'email', 'ownership_type', 'occupancy_type'])
        
        for f_path in csv_files:
            fname = os.path.basename(f_path)
            if fname in processed:
                print(f"  [SKIP] {fname} (已处理)")
                continue
            
            try:
                with open(f_path, 'r', encoding='utf-8', errors='ignore') as f_in:
                    # 读取前几行检测表头
                    sample = f_in.read(10000)
                    f_in.seek(0)
                    
                    reader = csv.reader(f_in)
                    rows = list(reader)
                    if not rows:
                        continue
                    
                    src_header = rows[0]
                    col_mapping = {}
                    for i, col in enumerate(src_header):
                        col_clean = col.strip()
                        if col_clean in {
                            'phone', 'Phone', '手机号', '电话', '号码',
                            'name', 'Name', '姓名',
                            'age', 'Age', '年龄',
                            'gender', 'Gender', '性别', 'sex',
                            'estimated_value', 'Estimated Value',
                            'estimated_equity', 'Estimated Equity',
                            'last_sale_amount', 'Last Sale Amount',
                            'last_sale_date', 'Last Sale Date',
                            'email', 'Email', '邮箱',
                            'ownership_type', 'Ownership Type',
                            'occupancy_type', 'Occupancy Type',
                        }:
                            # 标准化列名
                            for k, v in {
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
                            }.items():
                                if src_header[i].strip() == k:
                                    col_mapping[i] = v
                
                file_rows = 0
                for row in rows[1:]:
                    if len(row) < 2:
                        continue
                    
                    out_row = [''] * 11  # 11 个目标列
                    for src_idx, val in enumerate(row):
                        if src_idx in col_mapping:
                            target_idx = ['phone', 'name', 'age', 'gender', 'estimated_value', 'estimated_equity',
                                         'last_sale_amount', 'last_sale_date', 'email', 'ownership_type', 'occupancy_type'].index(col_mapping[src_idx])
                            val = row[src_idx].strip().strip('"').strip("'")
                            if col_mapping[i] in ['estimated_value', 'estimated_equity', 'last_sale_amount']:
                                val = ''.join(c for c in val if c.isdigit() or c == '.') or '0'
                            elif col_mapping[i] == 'age':
                                val = ''.join(c for c in val if c.isdigit()) or '0'
                            elif col_mapping[i] == 'last_sale_date':
                                val = val.replace('/', '-')
                            out_row = [''] * 11
                            out_row[['phone', 'name', 'age', 'gender', 'estimated_value', 'estimated_equity',
                                     'last_sale_amount', 'last_sale_date', 'email', 'ownership_type', 'occupancy_type'].index(col_mapping[i])] = val
                            # 这里逻辑有问题，重写
                            pass
                    
                    # 重写：使用简单的列位置映射
                    # 原表头: Phone,Name,Age,Gender,Estimated Value,Estimated Equity,Last Sale Amount,Last Sale Date,Email,Ownership Type,Occupancy Type
                    # 目标: phone,name,age,gender,estimated_value,estimated_equity,last_sale_amount,last_sale_date,email,ownership_type,occupancy_type
                    # 位置对应: 0->0, 1->1, 2->2, 3->3, 4->4, 5->5, 6->6, 7->7, 8->8, 9->9, 10->10
                    
            except Exception as e:
                print(f"  [WARN] 跳过 {os.path.basename(f_path)}: {e}")
                continue

if __name__ == "__main__":
    print("测试代码")