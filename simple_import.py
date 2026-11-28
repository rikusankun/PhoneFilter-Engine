#!/usr/bin/env python3
# simple_import.py - 极简版完整字段导入
import csv
import glob
import os

BASE = r"D:\开发项目\PhoneFilter-Engine"
MASTER = os.path.join(BASE, "data_base", "master_database.csv")
TOUCH = os.path.join(BASE, "data_pool", "touch_history.csv")

TARGET = ['phone', 'name', 'age', 'gender', 'estimated_value', 'estimated_equity',
          'last_sale_amount', 'last_sale_date', 'email', 'ownership_type', 'occupancy_type']

def clean(val, idx):
    val = val.strip().strip('"').strip("'")
    if idx in [4,5,6]:  # 金额
        return ''.join(c for c in val if c.isdigit() or c == '.') or '0'
    if idx == 2: return ''.join(c for c in val if c.isdigit()) or '0'  # age
    if idx == 7: return val.replace('/', '-')  # date
    return val

def main():
    files = sorted(glob.glob(r"D:\开发项目\PhoneFilter-Engine\data_base\*.csv"))
    print(f"发现 {len(files)} 个 CSV 文件")
    
    total = 0
    with open(MASTER, 'w', encoding='utf-8', newline='') as out:
        w = csv.writer(out)
        w.writerow(['phone','name','age','gender','estimated_value','estimated_equity',
                    'last_sale_amount','last_sale_date','email','ownership_type','occupancy_type'])
        
        for i, fpath in enumerate(files):
            print(f"[{i+1}/{len(files)}] {os.path.basename(fpath)}...", end=" ")
            rows_written = 0
            try:
                with open(fpath, encoding='utf-8', errors='ignore') as f:
                    reader = csv.reader(f)
                    rows = list(reader)
                    if not rows: 
                        print("空")
                        continue
                    
                    # 假设固定列顺序：Phone,Name,Age,Gender,Estimated Value,Estimated Equity,
                    # Last Sale Amount,Last Sale Date,Email,Ownership Type,Occupancy Type
                    for row in rows[1:]:
                        if len(row) < 2: continue
                        out = [''] * 11
                        for j in range(min(11, len(row))):
                            v = clean(row[j], j)
                            out[j] = v
                        phone = ''.join(c for c in out[0] if c.isdigit())
                        if len(phone) >= 10:
                            out[0] = phone
                            w.writerow(out)
                            total += 1
                            rows_written += 1
                print(f"{rows_written} 行")
            except Exception as e:
                print(f"错误: {e}")
    
    print(f"\n总计: {total:,} 行 -> master_database.csv")
    
    # 触达记录
    print("\n处理触达记录...")
    touch_files = sorted(glob.glob(os.path.join(r"D:\开发项目\PhoneFilter-Engine\data_pool", "*.txt")))
    print(f"发现 {len(touch_files)} 个 TXT 文件")
    
    seen = set()
    with open(TOUCH, 'w', encoding='utf-8', newline='') as out:
        w = csv.writer(out)
        w.writerow(['phone', 'category'])
        count = 0
        for fpath in touch_files:
            try:
                with open(fpath, encoding='utf-8', errors='ignore') as f:
                    for line in f:
                        phone = line.strip()
                        if phone and phone.isdigit() and phone not in seen:
                            w.writerow([phone, '触达有效'])
                            seen.add(phone)
                            count += 1
            except: pass
    print(f"触达: {count} 条 -> touch_history.csv")
    print("\n完成！")

if __name__ == "__main__":
    import os
    main()