"""
MCP Server 管理器
职责：
1. 启动/停止 MCP Server 子进程（stdio 类型）
2. 通过 JSON-RPC 2.0 协议与 MCP Server 通信
3. 列出可用工具、调用工具
4. 管理 MCP Server 生命周期（连接池、超时、自动重连）

支持两种 MCP Server 类型：
- stdio: 通过子进程 stdin/stdout 通信（如 npx -y @modelcontextprotocol/server-github）
- sse: 通过 HTTP SSE 通信（暂不支持工具调用，仅连接测试）
"""
import asyncio
import json
import logging
import os
import subprocess
import sys
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# JSON-RPC 2.0 消息ID计数器
_id_counter = [0]


def _next_id() -> int:
    _id_counter[0] += 1
    return _id_counter[0]


class McpServerProcess:
    """单个 MCP Server 子进程连接"""

    def __init__(self, name: str, config: Dict[str, Any]):
        self.name = name
        self.config = config
        self.proc: Optional[asyncio.subprocess.Process] = None
        self._initialized = False
        self._tools: List[Dict[str, Any]] = []
        self._lock = asyncio.Lock()
        self._start_lock = asyncio.Lock()

    @property
    def is_running(self) -> bool:
        return self.proc is not None and self.proc.returncode is None

    async def start(self, timeout: float = 60.0) -> Dict[str, Any]:
        """启动 MCP Server 并完成 JSON-RPC 初始化握手"""
        async with self._start_lock:
            if self.is_running and self._initialized:
                return {"success": True, "message": f"MCP Server '{self.name}' 已在运行", "tools": len(self._tools)}

            server_type = self.config.get("type", "stdio")
            if server_type != "stdio":
                return {"success": False, "message": f"暂不支持 {server_type} 类型的 MCP Server 启动"}

            command = self.config.get("command", "")
            args = self.config.get("args", [])
            env = self.config.get("env", {})

            if not command:
                return {"success": False, "message": "command 为空"}

            # 合并环境变量
            full_env = dict(os.environ)
            full_env.update(env)

            cmd_list = [command] + list(args)

            try:
                if sys.platform == "win32":
                    # Windows 下 npx 实际是 npx.cmd，create_subprocess_exec 无法直接找到
                    # 使用 create_subprocess_shell 通过 cmd.exe 解析命令
                    cmd_str = subprocess.list2cmdline(cmd_list)
                    self.proc = await asyncio.create_subprocess_shell(
                        cmd_str,
                        stdin=asyncio.subprocess.PIPE,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE,
                        env=full_env,
                    )
                else:
                    self.proc = await asyncio.create_subprocess_exec(
                        *cmd_list,
                        stdin=asyncio.subprocess.PIPE,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE,
                        env=full_env,
                    )
            except FileNotFoundError:
                return {"success": False, "message": f"命令 '{command}' 未找到，请确保已安装"}
            except Exception as e:
                return {"success": False, "message": f"启动失败: {str(e)}"}

            # JSON-RPC 初始化握手
            try:
                init_result = await self._send_request("initialize", {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {
                        "name": "MedAg-AI-Agent",
                        "version": "1.0.0",
                    },
                }, timeout=timeout)

                if init_result is None:
                    await self.stop()
                    return {"success": False, "message": f"MCP Server '{self.name}' 初始化超时"}

                # 发送 initialized 通知
                await self._send_notification("notifications/initialized", {})

                # 获取工具列表
                tools_result = await self._send_request("tools/list", {}, timeout=15.0)
                if tools_result and isinstance(tools_result, dict):
                    self._tools = tools_result.get("tools", [])
                elif tools_result and isinstance(tools_result, list):
                    self._tools = tools_result
                else:
                    self._tools = []

                self._initialized = True
                logger.info("MCP Server '%s' 启动成功，提供 %d 个工具", self.name, len(self._tools))
                return {
                    "success": True,
                    "message": f"MCP Server '{self.name}' 启动成功，提供 {len(self._tools)} 个工具",
                    "tools": len(self._tools),
                    "tool_names": [t.get("name", "") for t in self._tools],
                }

            except asyncio.TimeoutError:
                await self.stop()
                return {"success": False, "message": f"MCP Server '{self.name}' 初始化超时（{timeout}s）"}
            except Exception as e:
                await self.stop()
                return {"success": False, "message": f"MCP Server '{self.name}' 初始化失败: {str(e)}"}

    async def stop(self) -> None:
        """停止 MCP Server"""
        self._initialized = False
        self._tools = []
        if self.proc and self.proc.returncode is None:
            try:
                self.proc.terminate()
                await asyncio.wait_for(self.proc.wait(), timeout=5.0)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
        self.proc = None

    async def list_tools(self) -> List[Dict[str, Any]]:
        """返回当前可用工具列表"""
        if not self._initialized:
            return []
        return self._tools

    async def call_tool(self, tool_name: str, arguments: Dict[str, Any], timeout: float = 60.0) -> Dict[str, Any]:
        """调用 MCP Server 上的工具"""
        if not self._initialized or not self.is_running:
            return {"success": False, "error": f"MCP Server '{self.name}' 未运行"}

        try:
            result = await self._send_request("tools/call", {
                "name": tool_name,
                "arguments": arguments,
            }, timeout=timeout)

            if result is None:
                return {"success": False, "error": "工具调用超时"}

            # MCP 工具返回格式: {content: [{type, text}], isError}
            if isinstance(result, dict):
                is_error = result.get("isError", False)
                content = result.get("content", [])
                text_parts = []
                for item in content:
                    if isinstance(item, dict) and item.get("type") == "text":
                        text_parts.append(item.get("text", ""))
                    elif isinstance(item, str):
                        text_parts.append(item)

                return {
                    "success": not is_error,
                    "result": "\n".join(text_parts) if text_parts else json.dumps(result, ensure_ascii=False),
                    "raw": result,
                }
            elif isinstance(result, str):
                return {"success": True, "result": result}
            else:
                return {"success": True, "result": json.dumps(result, ensure_ascii=False)}

        except asyncio.TimeoutError:
            return {"success": False, "error": f"工具 '{tool_name}' 调用超时（{timeout}s）"}
        except Exception as e:
            return {"success": False, "error": f"工具调用失败: {str(e)}"}

    async def _send_request(self, method: str, params: Dict[str, Any], timeout: float = 30.0) -> Optional[Any]:
        """发送 JSON-RPC 请求并等待响应"""
        async with self._lock:
            if not self.proc or not self.proc.stdin or not self.proc.stdout:
                return None

            msg_id = _next_id()
            request = {
                "jsonrpc": "2.0",
                "id": msg_id,
                "method": method,
                "params": params,
            }

            data = json.dumps(request) + "\n"
            self.proc.stdin.write(data.encode("utf-8"))
            await self.proc.stdin.drain()

            # 读取响应（跳过非 JSON 行，如 stderr 日志输出到 stdout）
            try:
                while True:
                    line = await asyncio.wait_for(
                        self.proc.stdout.readline(), timeout=timeout
                    )
                    if not line:
                        return None
                    line_str = line.decode("utf-8", errors="replace").strip()
                    if not line_str:
                        continue
                    # 尝试解析 JSON
                    try:
                        resp = json.loads(line_str)
                    except json.JSONDecodeError:
                        # 跳过非 JSON 行（可能是日志输出）
                        logger.debug("MCP '%s' 非 JSON 行: %s", self.name, line_str[:200])
                        continue

                    # 检查是否是对我们请求的响应
                    if resp.get("id") == msg_id:
                        if "error" in resp:
                            error = resp["error"]
                            raise Exception(f"JSON-RPC 错误: {error.get('message', str(error))}")
                        return resp.get("result")

                    # 如果是通知或其他消息，继续等待
                    logger.debug("MCP '%s' 跳过消息: %s", self.name, str(resp)[:200])
            except asyncio.TimeoutError:
                return None

    async def _send_notification(self, method: str, params: Dict[str, Any]) -> None:
        """发送 JSON-RPC 通知（无需响应）"""
        if not self.proc or not self.proc.stdin:
            return

        notification = {
            "jsonrpc": "2.0",
            "method": method,
            "params": params,
        }
        data = json.dumps(notification) + "\n"
        self.proc.stdin.write(data.encode("utf-8"))
        await self.proc.stdin.drain()


class McpManager:
    """MCP Server 管理器：管理所有 MCP Server 的生命周期与工具调用"""

    def __init__(self):
        self._servers: Dict[str, McpServerProcess] = {}

    def _load_config(self) -> Dict[str, Any]:
        """加载 MCP 配置文件"""
        from backend.modules.extensions.service import MCP_CONFIG_FILE
        try:
            if MCP_CONFIG_FILE.exists():
                with open(MCP_CONFIG_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
        except Exception as e:
            logger.warning("加载 MCP 配置失败: %s", e)
        return {"mcpServers": {}}

    def _save_config(self, config: Dict[str, Any]) -> None:
        """保存 MCP 配置文件"""
        from backend.modules.extensions.service import MCP_CONFIG_FILE
        MCP_CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(MCP_CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(config, f, ensure_ascii=False, indent=2)

    def get_enabled_servers(self) -> Dict[str, Dict[str, Any]]:
        """获取所有已启用的 MCP Server 配置"""
        config = self._load_config()
        servers = config.get("mcpServers", {})
        return {
            name: conf for name, conf in servers.items()
            if conf.get("enabled", True)
        }

    async def start_server(self, name: str) -> Dict[str, Any]:
        """启动指定 MCP Server"""
        config = self._load_config()
        servers = config.get("mcpServers", {})
        if name not in servers:
            return {"success": False, "message": f"未找到 MCP Server '{name}'"}

        server_config = servers[name]
        if not server_config.get("enabled", True):
            return {"success": False, "message": f"MCP Server '{name}' 已禁用，请先启用"}

        # 如果已有运行实例，先停止
        if name in self._servers:
            old = self._servers[name]
            if old.is_running:
                await old.stop()

        proc = McpServerProcess(name, server_config)
        self._servers[name] = proc
        return await proc.start()

    async def stop_server(self, name: str) -> Dict[str, Any]:
        """停止指定 MCP Server"""
        if name not in self._servers:
            return {"success": True, "message": f"MCP Server '{name}' 未在运行"}
        await self._servers[name].stop()
        del self._servers[name]
        return {"success": True, "message": f"MCP Server '{name}' 已停止"}

    async def start_all(self) -> Dict[str, Any]:
        """启动所有已启用的 MCP Server"""
        enabled = self.get_enabled_servers()
        results = {}
        for name in enabled:
            results[name] = await self.start_server(name)
        return {
            "success": True,
            "total": len(enabled),
            "results": results,
        }

    async def stop_all(self) -> None:
        """停止所有 MCP Server"""
        for name in list(self._servers.keys()):
            await self._servers[name].stop()
        self._servers.clear()

    async def list_all_tools(self) -> List[Dict[str, Any]]:
        """列出所有运行中的 MCP Server 提供的工具"""
        all_tools = []
        for name, proc in self._servers.items():
            if proc.is_running and proc._initialized:
                tools = await proc.list_tools()
                for tool in tools:
                    all_tools.append({
                        "server": name,
                        "name": tool.get("name", ""),
                        "description": tool.get("description", ""),
                        "inputSchema": tool.get("inputSchema", {}),
                    })
        return all_tools

    async def call_tool(self, server_name: str, tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """调用指定 MCP Server 的工具"""
        if server_name not in self._servers:
            # 尝试自动启动
            start_result = await self.start_server(server_name)
            if not start_result.get("success"):
                return {"success": False, "error": f"MCP Server '{server_name}' 不可用: {start_result.get('message', '')}"}

        proc = self._servers.get(server_name)
        if not proc or not proc._initialized:
            return {"success": False, "error": f"MCP Server '{server_name}' 未初始化"}

        return await proc.call_tool(tool_name, arguments)

    async def get_status(self) -> List[Dict[str, Any]]:
        """获取所有 MCP Server 运行状态"""
        config = self._load_config()
        servers = config.get("mcpServers", {})
        status_list = []
        for name, conf in servers.items():
            proc = self._servers.get(name)
            is_running = proc is not None and proc.is_running and proc._initialized
            tool_count = len(proc._tools) if proc and proc._initialized else 0
            status_list.append({
                "name": name,
                "type": conf.get("type", "stdio"),
                "enabled": conf.get("enabled", True),
                "running": is_running,
                "tools": tool_count,
                "tool_names": [t.get("name", "") for t in (proc._tools if proc and proc._initialized else [])],
            })
        return status_list

    async def find_tool(self, tool_name: str) -> Optional[Tuple[str, Dict[str, Any]]]:
        """在所有运行中的 MCP Server 中查找指定工具"""
        for name, proc in self._servers.items():
            if not proc.is_running or not proc._initialized:
                continue
            for tool in proc._tools:
                if tool.get("name") == tool_name:
                    return (name, tool)
        return None

    async def call_tool_auto(self, tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """自动查找并调用工具（在所有运行中的 MCP Server 中查找）"""
        found = await self.find_tool(tool_name)
        if found is None:
            # 尝试在未启动的服务器中查找
            return {"success": False, "error": f"工具 '{tool_name}' 未找到，请确保相关 MCP Server 已启动"}
        server_name, _ = found
        return await self.call_tool(server_name, tool_name, arguments)


# 单例
_mcp_manager: Optional[McpManager] = None


def get_mcp_manager() -> McpManager:
    global _mcp_manager
    if _mcp_manager is None:
        _mcp_manager = McpManager()
    return _mcp_manager
