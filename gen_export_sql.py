# gen_export_sql.py - 适配当前单状态数据的导出脚本
import subprocess, json, os

# ClickHouse 连接配置（按需修改）
CH_CMD = [
    "clickhouse-client", "--host=localhost", "--port=8123",
    "--user=default", "--password=", "--format=JSONCompact"
]

def run_ch(sql: str) -> list:
    r = subprocess.run(CH_CMD + ["--query=" + sql], capture_output=True, text=True)
    if r.returncode != 0: raise RuntimeError(r.stderr)
    return json.loads(r.stdout).get("data", [])

# 动态获取实际存在的州和状态
states = [r[0] for r in run_ch("SELECT DISTINCT state FROM phone_filter_engine.phone_records WHERE state != '' ORDER BY state")]
statuses = [r[0] for r in run_ch("SELECT DISTINCT reach_status FROM phone_filter_engine.phone_records WHERE reach_status != 'new'")]

# 核心映射：库内值 -> 中文文件名
STATUS_MAP = {
    "触达有效": "有效",   # 当前唯一存在的已触达状态
    "开客": "开客",       # 预留，待后续数据补充
    "无效": "无效",       # 已被工具剔除，此处仅占位
    "无回应": "无回应",   # 同上
}

GENDER_MAP = {"M": "男", "F": "女"}
OUT_BASE = "/data/phones_by_state"

with open("export_all_states.sql", "w", encoding="utf-8") as f:
    f.write(f"-- 自动生成 | {len(states)}个州 | 已触达状态: {statuses}\n\n")
    
    for st in states:
        f.write(f"-- === {st} ===\n")
        # 已触达组：只生成实际存在的状态文件
        for g, gn in GENDER_MAP.items():
            for raw, cn in STATUS_MAP.items():
                if raw in statuses:  # 关键过滤：不存在则跳过
                    path = f"{OUT_BASE}/{st}/已触达/{gn}-{cn}.txt"
                    f.write(f"SELECT phone INTO OUTFILE '{path}'\nFROM phone_filter_engine.phone_records\nWHERE state='{st}' AND gender='{g}' AND reach_status='{raw}';\n\n")
        
        # 未触达组：固定生成
        for g, gn in GENDER_MAP.items():
            path = f"{OUT_BASE}/{st}/未触达/{gn}-新名单.txt"
            f.write(f"SELECT phone INTO OUTFILE '{path}'\nFROM phone_filter_engine.phone_records\nWHERE state='{st}' AND gender='{g}' AND reach_status='new';\n\n")

print(f"✅ export_all_states.sql 已生成")
print(f"   实际导出状态: {[STATUS_MAP[s] for s in statuses if s in STATUS_MAP]}")
print(f"   请检查路径权限后执行！")