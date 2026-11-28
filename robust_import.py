# robust_import.py - 高鲁棒性聚合导入脚本
import os
import glob
from pathlib import Path

BASE_DIR = Path(r"D:\开发项目\PhoneFilter-Engine")
DATA_BASE = BASE_DIR / "data_base"
DATA_POOL = BASE_DIR / "data_pool"

# 1. 聚合底料 (流式读取，不占内存)
print("[INFO] 正在聚合底料库...")
master_path = DATA_BASE / "master_database.csv"
with open(master_path, 'w', encoding='utf-8') as f_out:
    f_out.write("phone,gender\n")  # 写入表头
    count = 0
    for f in sorted(DATA_BASE.glob("*.csv")):
        try:
            with open(f, 'r', encoding='utf-8', errors='ignore') as f_in:
                lines = f_in.readlines()
                # 跳过每个子文件的表头(如果有)，只取数据行
                start_idx = 1 if lines and ('phone' in lines[0].lower() or '号码' in lines[0]) else 0
                for line in lines[start_idx:]:
                    if line.strip():
                        f_out.write(line)
                        count += 1
        except Exception as e:
            print(f"  [WARN] 跳过 {f.name}: {e}")
print(f"[OK] 底料聚合完成: {count} 条 -> {master_path.name}")

# 2. 聚合触达记录
print("[INFO] 正在聚合触达记录...")
touch_path = DATA_POOL / "touch_history.csv"
seen_phones = set() # 简单去重
with open(touch_path, 'w', encoding='utf-8') as f_out:
    f_out.write("phone,category\n")
    count = 0
    for f in sorted(DATA_POOL.glob("*.txt")):
        try:
            with open(f, 'r', encoding='utf-8', errors='ignore') as f_in:
                for line in f_in:
                    phone = line.strip()
                    if phone and phone.isdigit() and phone not in seen_phones:
                        f_out.write(f"{phone},触达有效\n")
                        seen_phones.add(phone)
                        count += 1
        except Exception as e:
            print(f"  [WARN] 跳过 {f.name}: {e}")
print(f"[OK] 触达聚合完成: {count} 条 -> {touch_path.name}")

print("\n[OK] 聚合完毕！现在可以运行 python import_all.py 进行入库")