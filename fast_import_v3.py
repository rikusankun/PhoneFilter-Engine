#!/usr/bin/env python3
# fast_import_v2.py - 简化高效的完整字段导入
import csv
import glob
import os

BASE_DIR = r"D:\开发项目\PhoneFilter-Engine"
DATA_BASE = os.path.join(r"D:\开发项目\PhoneFilter-Engine", "data_base")
DATA_POOL = os.path.join(r"D:\开发项目\PhoneFilter-Engine", "data_pool")

# 目标列顺序 (与 ClickHouse 表一致)
TARGET_HEADER = [
    'phone', 'name', 'age', 'gender', 'estimated_value', 'estimated_equity',
    'last_sale_amount', 'last_sale_date', 'email', 'ownership_type', 'occupancy_type'
]

# 源列名标准化映射
HEADER_MAP = {
    'phone': 0, 'Phone': 0, '手机号': 0, '电话': 0, '号码': 0,
    'name': 1, 'Name': 1, '姓名': 1,
    'age': 2, 'Age': 2, '年龄': 2,
    'gender': 3, 'Gender': 3, '性别': 3, 'sex': 3,
    'estimated_value': 4, 'Estimated Value': 4, 
    'estimated_equity': 5, 'Estimated Equity': 5,
    'last_sale_amount': 6, 'Last Sale Amount': 6,
    'last_sale_date': 7, 'Last Sale Date': 7,
    'email': 8, 'Email': 8, '邮箱': 8,
    'ownership_type': 9, 'Ownership Type': 9,
    'occupancy_type': 10, 'Occupancy Type': 10,
}

def clean_val(val, field_idx):
    val = val.strip().strip('"').strip("'")
    if field_idx in [4, 5, 6]:  # 金额字段
        return ''.join(c for c in val if c.isdigit() or c == '.') or '0'
    elif field_idx == 2:  # age
        return ''.join(c for c in val if c.isdigit()) or '0'
    elif field_idx == 7:  # last_sale_date
        return val.replace('/', '-')
    return val

def main():
    print("[INFO] 正在聚合底料库 (完整字段)...")
    master_path = os.path.join(r"D:\开发项目\PhoneFilter-Engine", "data_base", "master_database.csv")
    
    csv_files = sorted(glob.glob(os.path.join(r"D:\开发项目\PhoneFilter-Engine\data_base", "*.csv")))
    print(f"[INFO] 发现 {len(csv_files)} 个 CSV 文件")
    
    total_rows = 0
    
    with open(os.path.join(r"D:\开发项目\PhoneFilter-Engine", "data_base", "master_database.csv"), 'w', encoding='utf-8', newline='') as f_out:
        writer = csv.writer(f_out)
        writer.writerow(['phone', 'name', 'age', 'gender', 'estimated_value', 'estimated_equity',
                         'last_sale_amount', 'last_sale_date', 'email', 'ownership_type', 'occupancy_type'])
        
        for f_idx, f_path in enumerate(csv_files):
            fname = os.path.basename(f_path)
            print(f"  [{f_idx+1}/{len(csv_files)}] {fname}...", end=" ")
            
            try:
                with open(f_path, 'r', encoding='utf-8', errors='ignore') as f_in:
                    reader = csv.reader(f_in)
                    rows = list(reader)
                    if not rows:
                        print("空文件")
                        continue
                    
                    src_header = rows[0]
                    # 建立列索引映射
                    col_map = {}
                    for i, col in enumerate(src_header):
                        col_clean = col.strip()
                        if col_clean in HEADER_MAP:
                            col_map[i] = HEADER_MAP[col_clean]
                    
                    file_rows = 0
                    for row in rows[1:]:
                        if len(row) < 2:
                            continue
                        
                        out_row = [''] * 11
                        for src_idx, val in enumerate(row):
                            if src_idx in HEADER_MAP:
                                target_idx = HEADER_MAP[row[src_idx].strip()] if row[src_idx].strip() in HEADER_MAP else -1
                                # 修正：使用列名查找
                                pass
                    
                    # 重写：使用固定列位置 (原表头顺序固定)
                    # 原表头: Phone,Name,Age,Gender,Estimated Value,Estimated Equity,Last Sale Amount,Last Sale Date,Email,Ownership Type,Occupancy Type
                    # 目标:     0,     1,   2,      3,      4,              5,            6,             7,        8,    9,            10
                    
                    file_rows = 0
                    for row in rows[1:]:
                        if len(row) < 2:
                            continue
                        # 直接按位置映射
                        out_row = [''] * 11
                        for i in range(min(11, len(row))):
                            val = row[i].strip().strip('"').strip("'")
                            if i in [4, 5, 6]:  # 金额
                                val = ''.join(c for c in val if c.isdigit() or c == '.') or '0'
                            elif i == 2:  # age
                                val = ''.join(c for c in val if c.isdigit()) or '0'
                            elif i == 7:  # date
                                val = val.replace('/', '-')
                            out_row[i] = val
                        
                        phone = ''.join(c for c in out_row[0] if c.isdigit())
                        if len(phone) >= 10:
                            out_row[0] = phone
                            writer.writerow(out_row)
                            total_rows += 1
                            file_rows += 1
                    
                    print(f" {file_rows} 行")
                
            except Exception as e:
                print(f" 错误: {e}")
                continue
    
    print(f"\n[OK] 底料聚合完成: {total_rows:,} 条")

if __name__ == "__main__":
    main()