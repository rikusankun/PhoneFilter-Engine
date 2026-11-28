import sys
sys.path.insert(0, r'D:\开发项目\PhoneFilter-Engine')
from server import app
import uvicorn
import logging

logging.basicConfig(
    level=logging.DEBUG,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler('server.log')
    ]
)

uvicorn.run(app, host='0.0.0.0', port=9001, log_level='debug')