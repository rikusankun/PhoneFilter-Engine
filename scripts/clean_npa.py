import pandas as pd
from pathlib import Path

csv_path = Path("scripts/npa_report.csv")
if not csv_path.exists():
    raise FileNotFoundError(f"未找到 {csv_path}")

df = pd.read_csv(csv_path, dtype=str, skiprows=1)
print(f"📊 原始行数: {len(df)}")

us_general = df[
    (df['COUNTRY'] == 'US') &
    (df['type_of_code'] == 'General Purpose Code')
].copy()

print(f"🇺🇸 美国通用区号: {len(us_general)} 行")

clean = us_general[['NPA_ID', 'LOCATION']].drop_duplicates(subset=['NPA_ID'])
clean.columns = ['area_code', 'state']
clean['area_code'] = clean['area_code'].astype(int)
clean = clean.sort_values('area_code').reset_index(drop=True)

output = Path("data_base/us_npa_valid.csv")
output.parent.mkdir(exist_ok=True)
clean.to_csv(output, index=False)
print(f"✅ 清洗完成: {len(clean)} 个有效美国区号 → {output}")

print("\n🔍 前10个区号:")
print(clean.head(10).to_string(index=False))
