-- CA
SELECT phone INTO OUTFILE '/data/phones_by_state/CA/已触达/男-有效.txt' FROM phone_filter_engine.phone_records WHERE state='CA' AND state != '' AND gender='M' AND reach_status='触达有效';
SELECT phone INTO OUTFILE '/data/phones_by_state/CA/已触达/男-开客.txt' FROM phone_filter_engine.phone_records WHERE state='CA' AND state != '' AND gender='M' AND reach_status='开客';
SELECT phone INTO OUTFILE '/data/phones_by_state/CA/已触达/男-无效.txt' FROM phone_filter_engine.phone_records WHERE state='CA' AND state != '' AND gender='M' AND reach_status='无效';
SELECT phone INTO OUTFILE '/data/phones_by_state/CA/未触达/男-新名单.txt' FROM phone_filter_engine.phone_records WHERE state='CA' AND state != '' AND gender='M' AND reach_status='new';
SELECT phone INTO OUTFILE '/data/phones_by_state/CA/已触达/女-有效.txt' FROM phone_filter_engine.phone_records WHERE state='CA' AND state != '' AND gender='F' AND reach_status='触达有效';
SELECT phone INTO OUTFILE '/data/phones_by_state/CA/已触达/女-开客.txt' FROM phone_filter_engine.phone_records WHERE state='CA' AND state != '' AND gender='F' AND reach_status='开客';
SELECT phone INTO OUTFILE '/data/phones_by_state/CA/已触达/女-无效.txt' FROM phone_filter_engine.phone_records WHERE state='CA' AND state != '' AND gender='F' AND reach_status='无效';
SELECT phone INTO OUTFILE '/data/phones_by_state/CA/未触达/女-新名单.txt' FROM phone_filter_engine.phone_records WHERE state='CA' AND state != '' AND gender='F' AND reach_status='new';

-- NY
SELECT phone INTO OUTFILE '/data/phones_by_state/NY/已触达/男-有效.txt' FROM phone_filter_engine.phone_records WHERE state='NY' AND state != '' AND gender='M' AND reach_status='触达有效';
SELECT phone INTO OUTFILE '/data/phones_by_state/NY/已触达/男-开客.txt' FROM phone_filter_engine.phone_records WHERE state='NY' AND state != '' AND gender='M' AND reach_status='开客';
SELECT phone INTO OUTFILE '/data/phones_by_state/NY/已触达/男-无效.txt' FROM phone_filter_engine.phone_records WHERE state='NY' AND state != '' AND gender='M' AND reach_status='无效';
SELECT phone INTO OUTFILE '/data/phones_by_state/NY/未触达/男-新名单.txt' FROM phone_filter_engine.phone_records WHERE state='NY' AND state != '' AND gender='M' AND reach_status='new';
SELECT phone INTO OUTFILE '/data/phones_by_state/NY/已触达/女-有效.txt' FROM phone_filter_engine.phone_records WHERE state='NY' AND state != '' AND gender='F' AND reach_status='触达有效';
SELECT phone INTO OUTFILE '/data/phones_by_state/NY/已触达/女-开客.txt' FROM phone_filter_engine.phone_records WHERE state='NY' AND state != '' AND gender='F' AND reach_status='开客';
SELECT phone INTO OUTFILE '/data/phones_by_state/NY/已触达/女-无效.txt' FROM phone_filter_engine.phone_records WHERE state='NY' AND state != '' AND gender='F' AND reach_status='无效';
SELECT phone INTO OUTFILE '/data/phones_by_state/NY/未触达/女-新名单.txt' FROM phone_filter_engine.phone_records WHERE state='NY' AND state != '' AND gender='F' AND reach_status='new';

