# merge_data.py - 自动聚合分散的底料和触达记录
import os
import pandas as pd
from pathlib import Path

BASE_DIR = Path(r"D:\开发项目\PhoneFilter-Engine")
DATA_BASE = BASE_DIR / "data_base"
DATA_POOL = BASE_DIR / "data_pool"

print("[INFO] 正在聚合数据...")

# === 1. 聚合底料库 (所有CSV合并) ===
print(f"[INFO] 扫描 {DATA_BASE} ...")
all_leads = []
for f in DATA_BASE.glob("*.csv"):
    try:
        # 尝试读取，假设第一列是号码，第二列是性别(或包含gender列)
        df = pd.read_csv(f, dtype=str, on_bad_lines='skip')
        # 标准化列名 (根据你的实际CSV结构调整)
        if 'phone' not in df.columns and len(df.columns) > 0:
            df.rename(columns={df.columns[0]: 'phone'}, inplace=True)
        if 'gender' not in df.columns and len(df.columns) > 1:
            df.rename(columns={df.columns[1]: 'gender'}, inplace=True)
        
        # 只保留必要列
        if 'phone' in df.columns and 'gender' in df.columns:
            all_leads.append(df[['phone', 'gender']])
    except Exception as e:
        print(f"  [WARN] 跳过 {f.name}: {e}")

if all_leads:
    master_df = pd.concat(all_leads, ignore_index=True)
    master_df.to_csv(BASE_DIR / "data_base" / "master_database.csv", index=False)
    print(f"[OK] 底料聚合完成: {len(master_df)} 条 -> master_database.csv")
else:
    print("[ERROR] 未找到有效底料数据，请检查CSV列名！")

# === 2. 聚合触达记录 (从TXT文件名或内容提取) ===
print(f"[INFO] 扫描 {DATA_POOL} ...")
touch_records = []
for f in DATA_POOL.glob("*.txt"):
    try:
        # 假设TXT里每行一个号码，状态需要从文件名或外部逻辑推断
        # 这里先默认标记为"触达有效"，后续可用剔除文件覆盖
        with open(f, 'r', encoding='utf-8', errors='ignore') as fh:
            phones = [line.strip() for line in fh if line.strip().isdigit()]
        
        if phones:
            temp_df = pd.DataFrame({'phone': phones, 'category': '触达有效'})
            touch_records.append(temp_df)
    except Exception as e:
        print(f"  [WARN] 跳过 {f.name}: {e}")

if touch_records:
    touch_df = pd.concat(touch_records, ignore_index=True).drop_duplicates(subset=['phone'])
    touch_df.to_csv(BASE_DIR / "data_pool" / "touch_history.csv", index=False)
    print(f"[OK] 触达聚合完成: {len(touch_df)} 条 -> touch_history.csv")
else:
    print("[ERROR] 未找到有效触达数据！")

print("\n[OK] 聚合完毕！现在可以运行 python import_all.py 了")