@echo off
chcp 65001 >nul
echo ============================================
echo PhoneFilter-Engine 数据导入三步走
echo ============================================
echo.

REM ============== 配置区 ==============
set CH_HOST=localhost
set CH_PORT=8123
set CH_USER=default
set CH_PASS=
set CH_DB=phone_filter_engine

set BASE_DIR=D:\开发项目\PhoneFilter-Engine
set BASE_FILE=%BASE_DIR%\data_base\master_database.csv
set TOUCH_FILE=%BASE_DIR%\data_pool\touch_history.csv
set DEL_DIR=%BASE_DIR%\data_delete
set INVALID_FILE=%DEL_DIR%\invalid_customers.txt
set VALID_FILE=%DEL_DIR%\valid_customers.txt
set OPENED_FILE=%DEL_DIR%\opened_customers.txt

REM ============== 检查文件存在 ==============
if not exist "%BASE_FILE%" (
    echo [ERROR] 底料文件不存在: %BASE_FILE%
    pause
    exit /b 1
)
if not exist "%TOUCH_FILE%" (
    echo [ERROR] 触达文件不存在: %TOUCH_FILE%
    pause
    exit /b 1
)
if not exist "%INVALID_FILE%" (
    echo [ERROR] 剔除文件不存在: %INVALID_FILE%
    pause
    exit /b 1
)
if not exist "%VALID_FILE%" (
    echo [ERROR] 剔除文件不存在: %VALID_FILE%
    pause
    exit /b 1
)
if not exist "%OPENED_FILE%" (
    echo [ERROR] 剔除文件不存在: %OPENED_FILE%
    pause
    exit /b 1
)

REM ============== 通用 ClickHouse 命令前缀 ==============
set CH_CMD=clickhouse-client --host=%CH_HOST% --port=%CH_PORT% --user=%CH_USER% --password=%CH_PASS%

REM ============== 步骤1: 导入底料库 ==============
echo [1/4] 导入底料库...
%CH_CMD% --query="INSERT INTO %CH_DB%.phone_records FORMAT CSVWithNames" < "%BASE_FILE%"
if errorlevel 1 (
    echo [FAIL] 底料导入失败
    pause
    exit /b 1
)
echo [OK] 底料导入完成
echo.

REM ============== 步骤2: 补全州信息 ==============
echo [2/4] 补全州信息 (NPA字典)...
%CH_CMD% --query="ALTER TABLE %CH_DB%.phone_records UPDATE state = dictGet('jubao.npa_us_dict', 'state', toUInt64(substr(phone, 1, 3))) WHERE state = '' OR state IS NULL"
if errorlevel 1 (
    echo [FAIL] 州信息补全失败
    pause
    exit /b 1
)
echo [OK] 州信息补全完成
echo.

REM ============== 步骤3: 导入触达记录 ==============
echo [3/4] 导入触达记录...
%CH_CMD% --query="INSERT INTO %CH_DB%.touch_results FORMAT CSVWithNames" < "%TOUCH_FILE%"
if errorlevel 1 (
    echo [FAIL] 触达记录导入失败
    pause
    exit /b 1
)
echo [OK] 触达记录导入完成
echo.

REM ============== 步骤4: 剔除文件更新状态 ==============
echo [4/4] 处理剔除文件更新状态...

REM 创建临时剔除表
%CH_CMD% --query="CREATE TABLE IF NOT EXISTS %CH_DB%.delete_list (phone String, type String) ENGINE = MergeTree() ORDER BY phone"
if errorlevel 1 (
    echo [FAIL] 创建临时表失败
    pause
    exit /b 1
)

REM 导入三类剔除文件
echo     导入 invalid_customers...
%CH_CMD% --query="INSERT INTO %CH_DB%.delete_list SELECT phone, 'invalid_customers' FROM file('%INVALID_FILE:\=\/%', 'TabSeparated', 'phone String')"
if errorlevel 1 (
    echo [FAIL] invalid_customers 导入失败
    pause
    exit /b 1
)

echo     导入 valid_customers...
%CH_CMD% --query="INSERT INTO %CH_DB%.delete_list SELECT phone, 'valid_customers' FROM file('%VALID_FILE:\=\/%', 'TabSeparated', 'phone String')"
if errorlevel 1 (
    echo [FAIL] valid_customers 导入失败
    pause
    exit /b 1
)

echo     导入 opened_customers...
%CH_CMD% --query="INSERT INTO %CH_DB%.delete_list SELECT phone, 'opened_customers' FROM file('%OPENED_FILE:\=\/%', 'TabSeparated', 'phone String')"
if errorlevel 1 (
    echo [FAIL] opened_customers 导入失败
    pause
    exit /b 1
)

REM 核心：用剔除文件覆盖触达状态（优先级最高）
echo     更新 reach_status...
%CH_CMD% --query="
    ALTER TABLE %CH_DB%.phone_records r
    INNER JOIN %CH_DB%.delete_list d ON r.phone = d.phone
    SET r.reach_status = 
      CASE d.type 
        WHEN 'invalid_customers' THEN '无效'
        WHEN 'valid_customers' THEN '有效'
        WHEN 'opened_customers' THEN '开客'
      END
"
if errorlevel 1 (
    echo [FAIL] 状态更新失败
    pause
    exit /b 1
)

REM 清理临时表
%CH_CMD% --query="DROP TABLE IF EXISTS %CH_DB%.delete_list"

echo [OK] 剔除文件处理完成
echo.

REM ============== 验证 ==============
echo.
echo ============================================
echo 状态分布验证
echo ============================================
%CH_CMD% --query="SELECT reach_status, count() FROM %CH_DB%.phone_records GROUP BY reach_status ORDER BY count() DESC"

echo.
echo ============================================
echo 所有步骤执行完毕！
echo ============================================
pause