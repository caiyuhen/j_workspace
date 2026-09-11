import base64
import json

# 用户的token
token = 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ1c2VyX2lkIjozLCJ1c2VybmFtZSI6IjE4OTExNjIyNzExIiwicmVhbF9uYW1lIjoiXHU1ZjIwXHU1OTI3XHU1OTJiIiwicm9sZSI6ImRvY3RvciIsImV4cCI6MTc4MTc2NjY3MX0.jckOcfzO5CNTMGC1N0GDbZGrP9xPnkrEIR3v4LUMIXg'

# 分离JWT的三部分
parts = token.split('.')
payload_part = parts[1]

# 添加padding
padding = 4 - len(payload_part) % 4
if padding != 4:
    payload_part += '=' * padding

# Base64解码
payload_json = base64.urlsafe_b64decode(payload_part)
payload = json.loads(payload_json)

print('=== 当前Token信息 ===')
print(f'user_id: {payload["user_id"]}')
print(f'username: {payload["username"]}')
print(f'real_name: {payload["real_name"]}')
print(f'role: {payload["role"]}')
print(f'exp: {payload["exp"]}')
print()
print('=== 问题说明 ===')
print('您的token是在我修改角色之前生成的，所以role仍然是"doctor"')
print('您需要重新登录以获取包含新角色的token')
