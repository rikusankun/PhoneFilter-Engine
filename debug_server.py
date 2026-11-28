import sys
sys.path.insert(0, r'D:\开发项目\PhoneFilter-Engine')
from server import app
from starlette.middleware.base import BaseHTTPMiddleware

class DebugMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        print(f'DEBUG: scope[path] = {request.scope.get("path")}')
        print(f'DEBUG: scope[root_path] = {request.scope.get("root_path")}')
        try:
            response = await call_next(request)
            print(f'DEBUG: response status = {response.status_code}')
            print(f'DEBUG: response headers = {dict(response.headers)}')
            print(f'DEBUG: response type = {type(response)}')
            print(f'DEBUG: response class = {response.__class__}')
            print(f'DEBUG: response.body_iterator = {getattr(response, "body_iterator", "no body_iterator")}')
            return response
        except Exception as e:
            print(f'DEBUG: Exception = {e}')
            import traceback
            traceback.print_exc()
            raise

app.add_middleware(DebugMiddleware)

from starlette.testclient import TestClient
client = TestClient(app)

import requests

print('=== TestClient ===')
r = client.get('/admin/dedup/status')
print(f'TestClient: {r.status_code}')

import requests
r = requests.get('http://127.0.0.1:8000/admin/dedup/status', timeout=5)
print(f'Requests: {r.status_code}')
print(f'Response: {r.text[:200]}')