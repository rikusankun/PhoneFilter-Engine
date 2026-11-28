@echo off
chcp 65001 >nul
echo ============================================
echo PhoneFilter-Engine 直接导入 CSV 文件到 ClickHouse
echo ============================================
echo.

set CH_HOST=localhost
set CH_PORT=8123
set CH_USER=default
set CH_PASS=
set CH_DB=phone_filter_engine
set BASE_DIR=D:\开发项目\PhoneFilter-Engine
set DATA_BASE=%BASE_DIR%\data_base
set DATA_POOL=%BASE_DIR%\data_pool

set CH_CMD=clickhouse-client --host=%CH_HOST% --port=%CH_PORT% --user=%CH_USER% --password=%CH_PASS%

REM ============== 1. 导入底料库 (所有CSV文件) ==============
echo [1/3] 导入底料库...
cd /d "%DATA_BASE%"
for %%f in (*.csv) do (
    echo 正在导入 %%f...
    %CH_CMD% --query="INSERT INTO %CH_DB%.phone_records FORMAT CSVWithNames" < "%%f"
    if errorlevel 1 (
        echo [FAIL] 导入 %%f 失败
    ) else (
        echo [OK] %%f 导入完成
    )
)

REM ============== 2. 补全州信息 ==============
echo.
echo [2/3] 补全州信息 (NPA字典)...
%CH_CMD% --query="ALTER TABLE %CH_DB%.phone_records UPDATE state = dictGet('jubao.npa_us_dict', 'state', toUInt64(substr(phone, 1, 3))) WHERE state = '' OR state IS NULL"
if errorlevel 1 (
    echo [FAIL] 州信息补全失败
) else (
    echo [OK] 州信息补全完成
)

REM ============== 3. 导入触达记录 (所有TXT文件) ==============
echo.
echo [3/3] 导入触达记录...
cd /d "%DATA_POOL%"
for %%f in (*.txt) do (
    echo 正在导入 %%f...
    REM 创建临时表插入，每行一个号码，状态默认为"触达有效"
    %CH_CMD% --query="INSERT INTO %CH_DB%.touch_results FORMAT CSV" < "%%f"
    if errorlevel 1 (
        echo [FAIL] 导入 %%f 失败
    ) else (
        echo [OK] %%f 导入完成
    )
)

REM ============== 4. 更新触达状态 ==============
echo.
echo [4/4] 更新触达状态 (从 touch_results 同步到 phone_records)...
%CH_CMD% --query="
    ALTER TABLE %CH_DB%.phone_records r
    INNER JOIN (
        SELECT phone, argMax(category, updated_at) AS category
        FROM %CH_DB%.touch_results
        GROUP BY phone
    ) t ON r.phone = t.phone
    SET r.reach_status = t.category
    WHERE r.reach_status = 'new' OR r.reach_status = ''
"
if errorlevel 1 (
    echo [FAIL] 状态更新失败
) else (
    echo [OK] 状态更新完成"
)

echo.
echo ============================================
echo 所有导入完成！
echo ============================================
pause