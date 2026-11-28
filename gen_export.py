# gen_export.py
import subprocess, json

def run_ch(sql):
    cmd = ["docker", "exec", "-i", "PhoneFilter_Engine", "clickhouse-client", "--host=localhost", "--port=9000", 
           "--user=default", "--password=", "--format=JSONCompact", f"--query={sql}"]
    r = subprocess.run(cmd, capture_output=True, timeout=30)
    if r.returncode != 0: raise Exception(r.stderr.decode('utf-8', errors='ignore').strip())
    stdout = r.stdout.decode('utf-8', errors='ignore').strip()
    return [row[0] for row in json.loads(stdout).get("data", [])]

states = run_ch("SELECT DISTINCT state FROM phone_filter_engine.phone_records WHERE state != '' ORDER BY state")
statuses = run_ch("SELECT DISTINCT reach_status FROM phone_filter_engine.phone_records WHERE reach_status != 'new'")

MAP = {"触达有效": "有效", "开客": "开客", "无效": "无效", "无回应": "无回应"}
GENDER = {"M": "男", "F": "女"}
BASE = "/data/phones_by_state"

with open("export.sql", "w", encoding="utf-8") as f:
    for st in states:
        f.write(f"-- {st}\n")
        for g, gn in GENDER.items():
            # 只导出实际存在的已触达状态
            for raw, cn in MAP.items():
                if raw in statuses:
                    f.write(f"SELECT phone INTO OUTFILE '{BASE}/{st}/已触达/{gn}-{cn}.txt' FROM phone_filter_engine.phone_records WHERE state='{st}' AND state != '' AND gender='{g}' AND reach_status='{raw}';\n")
            # 新名单固定导出
            f.write(f"SELECT phone INTO OUTFILE '{BASE}/{st}/未触达/{gn}-新名单.txt' FROM phone_filter_engine.phone_records WHERE state='{st}' AND state != '' AND gender='{g}' AND reach_status='new';\n")
        f.write("\n")

print(f"export.sql generated | {len(states)} states | statuses: {statuses}")