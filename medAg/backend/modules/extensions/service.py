"""
扩展管理服务
支持：
1. Skill 搜索与安装（本地管理 + SkillHub CLI/API）
2. MCP Server 配置管理（增删查改 + 连接测试 + 实际启动/工具调用）
3. MCP Server 实际执行（通过 MCP Manager 管理进程与 JSON-RPC 通信）
4. Skill 实际加载与执行（通过 Skill Manager 解析 skill.md）
"""
import json
import os
import shutil
import subprocess
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# 基础路径（打包后位于用户可写数据目录）
from backend import runtime_paths as _rp

BASE_DIR = _rp.DATA_ROOT  # 子进程（如 skillhub 安装）的工作目录
SKILLS_DIR = _rp.SKILLS_USER_DIR
MCP_CONFIG_FILE = _rp.MCP_CONFIG_FILE

# SkillHub API
SKILLHUB_API_BASE = "https://skillhub.cn/api"
SKILLHUB_INSTALL_SCRIPT = "https://skillhub-1388575217.cos.ap-guangzhou.myqcloud.com/install/install.sh"


class ExtensionService:
    """扩展管理服务：Skill 安装 + MCP 配置 + 实际执行"""

    def __init__(self):
        SKILLS_DIR.mkdir(parents=True, exist_ok=True)
        self._ensure_mcp_config()

    # ============================================================
    # CLI 检测（多策略）
    # ============================================================
    def check_skillhub_cli(self) -> Dict[str, Any]:
        """
        检测 skillhub CLI 是否已安装
        使用 shutil.which 快速检测，不启动子进程避免阻塞
        """
        # 策略1: 检测 skillhub 命令是否在 PATH 中
        path = shutil.which("skillhub")
        if path:
            return {
                "installed": True,
                "version": "unknown",
                "path": path,
                "method": "direct",
            }

        # 策略2: 检测 pip 安装的包（通过文件系统查找）
        try:
            result = subprocess.run(
                "pip show skillhub-cli 2>nul",
                capture_output=True, text=True, timeout=5,
                shell=True,
            )
            if result.returncode == 0 and result.stdout.strip():
                version = ""
                for line in result.stdout.split("\n"):
                    if line.startswith("Version:"):
                        version = line.split(":", 1)[1].strip()
                        break
                return {
                    "installed": True,
                    "version": version,
                    "path": "pip:skillhub-cli",
                    "method": "pip",
                }
        except Exception as e:
            logger.debug("skillhub pip 检测失败: %s", e)

        return {"installed": False, "version": None, "path": None, "method": None}

    def check_runtimes(self) -> Dict[str, Any]:
        """
        检测运行时环境：npx（MCP Server 启动所需）、node、python
        """
        runtimes = {}

        # npx - MCP Server 启动所需
        npx_path = shutil.which("npx")
        runtimes["npx"] = {
            "installed": npx_path is not None,
            "path": npx_path,
        }

        # node - npx 依赖
        node_path = shutil.which("node")
        runtimes["node"] = {
            "installed": node_path is not None,
            "path": node_path,
        }

        # python - 本应用运行环境
        python_path = shutil.which("python") or shutil.which("python3")
        runtimes["python"] = {
            "installed": python_path is not None,
            "path": python_path,
        }

        return runtimes

    def get_full_status(self) -> Dict[str, Any]:
        """获取完整的扩展环境状态"""
        skillhub = self.check_skillhub_cli()
        runtimes = self.check_runtimes()

        return {
            "skillhub_cli": skillhub,
            "runtimes": runtimes,
            "mcp_ready": runtimes.get("npx", {}).get("installed", False),
            "skill_search_available": skillhub.get("installed", False),
            "skill_install_available": True,  # 总是可以创建本地模板
            "messages": {
                "skillhub": (
                    f"SkillHub CLI 已安装 ({skillhub.get('method', 'unknown')})"
                    if skillhub.get("installed")
                    else "SkillHub CLI 未安装，技能搜索功能受限。可直接通过对话安装技能（将创建本地模板）。"
                ),
                "npx": (
                    "npx 已安装，可以启动 MCP Server"
                    if runtimes.get("npx", {}).get("installed")
                    else "npx 未安装，无法启动基于 npx 的 MCP Server。请先安装 Node.js。"
                ),
            },
        }

    def install_skillhub_cli(self) -> Dict[str, Any]:
        """安装 skillhub CLI（多策略：npm -> pip）"""
        # 策略1: npm 全局安装
        try:
            result = subprocess.run(
                "npm install -g @anthropic/skillhub 2>&1 || npm install -g skillhub-cli 2>&1",
                capture_output=True, text=True, timeout=120,
                shell=True,
            )
            if result.returncode == 0:
                # 验证安装
                check = self.check_skillhub_cli()
                if check["installed"]:
                    return {"success": True, "message": f"SkillHub CLI 安装成功 (版本: {check.get('version', 'unknown')})", "output": result.stdout}
        except Exception as e:
            logger.debug("npm 安装 skillhub 失败: %s", e)

        # 策略2: pip 安装
        try:
            result = subprocess.run(
                "pip install skillhub-cli",
                capture_output=True, text=True, timeout=60,
                shell=True,
            )
            if result.returncode == 0:
                check = self.check_skillhub_cli()
                if check["installed"]:
                    return {"success": True, "message": f"SkillHub CLI 安装成功 (版本: {check.get('version', 'unknown')})", "output": result.stdout}
                return {"success": True, "message": "pip install 已执行，但 CLI 可能需要重启终端生效", "output": result.stdout}
            return {"success": False, "message": f"npm 和 pip 安装均失败。npm: {result.stderr}", "output": result.stdout}
        except Exception as e:
            return {"success": False, "message": f"安装异常: {str(e)}", "output": ""}

    # ============================================================
    # Skill 搜索与安装
    # ============================================================
    async def search_skills(self, keyword: str, limit: int = 20) -> Dict[str, Any]:
        """搜索 SkillHub 上的技能"""
        import urllib.request
        import urllib.parse

        # 优先使用 skillhub CLI
        cli_info = self.check_skillhub_cli()
        if cli_info["installed"]:
            try:
                result = subprocess.run(
                    ["skillhub", "search", keyword],
                    capture_output=True, text=True, timeout=30,
                    shell=True, cwd=str(BASE_DIR),
                )
                if result.returncode == 0:
                    return {
                        "success": True,
                        "source": "cli",
                        "keyword": keyword,
                        "raw_output": result.stdout,
                        "skills": self._parse_cli_search(result.stdout),
                    }
            except Exception as e:
                logger.warning("skillhub CLI 搜索失败，回退到 API: %s", e)

        # 回退：直接调用 SkillHub API
        try:
            params = urllib.parse.urlencode({"q": keyword, "limit": limit})
            url = f"{SKILLHUB_API_BASE}/skills/search?{params}"
            req = urllib.request.Request(url, headers={"User-Agent": "MedAg-AI-Agent/1.0"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return {
                    "success": True,
                    "source": "api",
                    "keyword": keyword,
                    "skills": data if isinstance(data, list) else data.get("skills", data.get("data", [])),
                }
        except Exception as e:
            logger.warning("SkillHub API 搜索失败: %s", e)
            # 最终回退：返回提示信息
            return {
                "success": False,
                "source": "none",
                "keyword": keyword,
                "skills": [],
                "message": f"搜索失败，请确保已安装 skillhub CLI 或网络可用。错误: {str(e)}",
                "install_hint": f"安装 CLI: curl -fsSL {SKILLHUB_INSTALL_SCRIPT} | bash",
            }

    async def install_skill(self, skill_name: str) -> Dict[str, Any]:
        """
        安装指定技能到本地 skills 目录
        多策略：skillhub CLI -> 直接下载 skill.md -> 创建本地技能模板
        """
        cli_info = self.check_skillhub_cli()

        if cli_info["installed"]:
            cli_cmd = cli_info.get("path", "skillhub")
            try:
                result = subprocess.run(
                    f'"{cli_cmd}" install {skill_name} --dir "{SKILLS_DIR}"',
                    capture_output=True, text=True, timeout=60,
                    shell=True, cwd=str(BASE_DIR),
                )
                if result.returncode == 0:
                    # 重新加载技能
                    from backend.core.skill_manager import get_skill_manager
                    get_skill_manager().reload()
                    return {
                        "success": True,
                        "message": f"技能 '{skill_name}' 安装成功",
                        "skill_dir": str(SKILLS_DIR),
                        "output": result.stdout,
                    }
                return {
                    "success": False,
                    "message": f"安装失败: {result.stderr or result.stdout}",
                    "output": result.stdout,
                }
            except Exception as e:
                return {"success": False, "message": f"安装异常: {str(e)}", "output": ""}

        # CLI 不可用时，尝试通过 URL 下载 skill.md
        import urllib.request
        try:
            url = f"https://skillhub.cn/api/skills/{skill_name}/raw"
            req = urllib.request.Request(url, headers={"User-Agent": "MedAg-AI-Agent/1.0"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                content = resp.read().decode("utf-8")
                if content and len(content) > 10:
                    skill_file = SKILLS_DIR / f"{skill_name}.md"
                    skill_file.write_text(content, encoding="utf-8")
                    from backend.core.skill_manager import get_skill_manager
                    get_skill_manager().reload()
                    return {
                        "success": True,
                        "message": f"技能 '{skill_name}' 已通过 API 下载安装",
                        "skill_dir": str(SKILLS_DIR),
                    }
        except Exception as e:
            logger.debug("API 下载技能失败: %s", e)

        # 最终回退：创建本地技能模板（用户可手动编辑）
        template = f"""---
name: {skill_name}
title: {skill_name}
description: 自定义技能 - 请编辑此文件添加技能内容
trigger: {skill_name}
---
# {skill_name}

这是一个自动生成的技能模板。请编辑此文件添加技能的具体提示词和操作指引。

## 使用说明
- 在对话中提到「{skill_name}」时，此技能的提示词将被自动注入
- 编辑此文件可以自定义技能行为

## 技能内容
请在此处编写技能的详细提示词...
"""
        skill_file = SKILLS_DIR / f"{skill_name}.md"
        skill_file.write_text(template, encoding="utf-8")
        from backend.core.skill_manager import get_skill_manager
        get_skill_manager().reload()
        return {
            "success": True,
            "message": f"技能 '{skill_name}' 已创建为本地模板（SkillHub CLI 未安装，已创建模板供手动编辑）",
            "skill_dir": str(SKILLS_DIR),
            "note": "CLI 未安装，已创建本地模板。编辑 data/skills/{skill_name}.md 自定义技能内容。",
        }

    def list_installed_skills(self) -> Dict[str, Any]:
        """列出已安装的技能（通过 SkillManager 加载）"""
        from backend.core.skill_manager import get_skill_manager
        sm = get_skill_manager()
        sm.ensure_loaded()
        skills = [s.to_dict() for s in sm.list_skills()]
        return {
            "success": True,
            "skills_dir": str(SKILLS_DIR),
            "count": len(skills),
            "skills": skills,
        }

    def uninstall_skill(self, skill_name: str) -> Dict[str, Any]:
        """卸载已安装的技能"""
        removed = False
        # 尝试目录
        skill_dir = SKILLS_DIR / skill_name
        if skill_dir.exists() and skill_dir.is_dir():
            shutil.rmtree(skill_dir)
            removed = True

        # 尝试 .md 文件
        skill_file = SKILLS_DIR / f"{skill_name}.md"
        if skill_file.exists():
            skill_file.unlink()
            removed = True

        if removed:
            # 重新加载技能管理器
            from backend.core.skill_manager import get_skill_manager
            get_skill_manager().reload()
            return {"success": True, "message": f"技能 '{skill_name}' 已卸载"}

        return {"success": False, "message": f"未找到技能 '{skill_name}'"}

    def _parse_cli_search(self, output: str) -> List[Dict[str, Any]]:
        """解析 CLI 搜索输出"""
        skills = []
        for line in output.strip().split("\n"):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            skills.append({"name": line, "raw": line})
        return skills

    # ============================================================
    # MCP Server 配置管理
    # ============================================================
    def _ensure_mcp_config(self) -> None:
        """确保 MCP 配置文件存在"""
        if not MCP_CONFIG_FILE.exists():
            MCP_CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
            self._save_mcp_config({"mcpServers": {}})

    def _load_mcp_config(self) -> Dict[str, Any]:
        """加载 MCP 配置"""
        try:
            if MCP_CONFIG_FILE.exists():
                with open(MCP_CONFIG_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
        except Exception as e:
            logger.warning("加载 MCP 配置失败: %s", e)
        return {"mcpServers": {}}

    def _save_mcp_config(self, config: Dict[str, Any]) -> None:
        """保存 MCP 配置"""
        MCP_CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(MCP_CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(config, f, ensure_ascii=False, indent=2)

    def list_mcp_servers(self) -> Dict[str, Any]:
        """列出所有已配置的 MCP Server"""
        config = self._load_mcp_config()
        servers = config.get("mcpServers", {})
        server_list = []
        for name, conf in servers.items():
            server_list.append({
                "name": name,
                "type": conf.get("type", "stdio"),
                "command": conf.get("command", ""),
                "args": conf.get("args", []),
                "url": conf.get("url", ""),
                "env": conf.get("env", {}),
                "enabled": conf.get("enabled", True),
            })
        return {
            "success": True,
            "config_file": str(MCP_CONFIG_FILE),
            "count": len(server_list),
            "servers": server_list,
        }

    def add_mcp_server(self, name: str, server_config: Dict[str, Any]) -> Dict[str, Any]:
        """添加或更新 MCP Server 配置"""
        config = self._load_mcp_config()
        servers = config.setdefault("mcpServers", {})

        # 标准化配置
        normalized = {
            "type": server_config.get("type", "stdio"),
            "enabled": server_config.get("enabled", True),
        }

        if normalized["type"] == "stdio":
            normalized["command"] = server_config.get("command", "")
            normalized["args"] = server_config.get("args", [])
            if server_config.get("env"):
                normalized["env"] = server_config["env"]
        elif normalized["type"] == "sse":
            normalized["url"] = server_config.get("url", "")
            if server_config.get("headers"):
                normalized["headers"] = server_config["headers"]

        is_update = name in servers
        servers[name] = normalized
        self._save_mcp_config(config)

        return {
            "success": True,
            "message": f"MCP Server '{name}' {'已更新' if is_update else '已添加'}",
            "server": {"name": name, **normalized},
        }

    def remove_mcp_server(self, name: str) -> Dict[str, Any]:
        """移除 MCP Server 配置"""
        config = self._load_mcp_config()
        servers = config.get("mcpServers", {})
        if name not in servers:
            return {"success": False, "message": f"未找到 MCP Server '{name}'"}
        del servers[name]
        self._save_mcp_config(config)
        # 标记需要停止（实际停止在 async 层处理）
        return {"success": True, "message": f"MCP Server '{name}' 已移除"}

    async def remove_mcp_server_async(self, name: str) -> Dict[str, Any]:
        """移除 MCP Server 配置（同时停止运行中的进程）"""
        result = self.remove_mcp_server(name)
        if result.get("success"):
            # 停止运行中的进程
            try:
                from backend.core.mcp_manager import get_mcp_manager
                manager = get_mcp_manager()
                if name in manager._servers:
                    await manager.stop_server(name)
            except Exception as e:
                logger.debug("停止 MCP 进程失败: %s", e)
        return result

    def toggle_mcp_server(self, name: str, enabled: bool) -> Dict[str, Any]:
        """启用/禁用 MCP Server"""
        config = self._load_mcp_config()
        servers = config.get("mcpServers", {})
        if name not in servers:
            return {"success": False, "message": f"未找到 MCP Server '{name}'"}
        servers[name]["enabled"] = enabled
        self._save_mcp_config(config)
        action = "已启用" if enabled else "已禁用"
        return {"success": True, "message": f"MCP Server '{name}' {action}"}

    async def test_mcp_server(self, name: str) -> Dict[str, Any]:
        """测试 MCP Server 连接（实际启动并完成初始化握手）"""
        config = self._load_mcp_config()
        servers = config.get("mcpServers", {})
        if name not in servers:
            return {"success": False, "message": f"未找到 MCP Server '{name}'"}

        conf = servers[name]
        server_type = conf.get("type", "stdio")

        if server_type == "stdio":
            command = conf.get("command", "")
            if not command:
                return {"success": False, "message": "command 为空"}
            # 先检查命令是否可用
            try:
                which = shutil.which(command)
                if not which:
                    return {"success": False, "message": f"命令 '{command}' 未找到，请确保已安装"}
            except Exception as e:
                return {"success": False, "message": f"检测失败: {str(e)}"}
            # 实际启动并测试连接
            from backend.core.mcp_manager import get_mcp_manager
            manager = get_mcp_manager()
            return await manager.start_server(name)

        elif server_type == "sse":
            url = conf.get("url", "")
            if not url:
                return {"success": False, "message": "url 为空"}
            try:
                import urllib.request
                req = urllib.request.Request(url, headers={"User-Agent": "MedAg-AI-Agent/1.0"})
                with urllib.request.urlopen(req, timeout=10) as resp:
                    return {"success": True, "message": f"SSE 端点可达 (HTTP {resp.status})"}
            except Exception as e:
                return {"success": False, "message": f"SSE 连接失败: {str(e)}"}

        return {"success": False, "message": f"不支持的类型: {server_type}"}

    # ============================================================
    # MCP Server 实际执行（通过 MCP Manager）
    # ============================================================
    async def start_mcp_server(self, name: str) -> Dict[str, Any]:
        """启动 MCP Server 子进程"""
        from backend.core.mcp_manager import get_mcp_manager
        return await get_mcp_manager().start_server(name)

    async def stop_mcp_server(self, name: str) -> Dict[str, Any]:
        """停止 MCP Server 子进程"""
        from backend.core.mcp_manager import get_mcp_manager
        return await get_mcp_manager().stop_server(name)

    async def start_all_mcp_servers(self) -> Dict[str, Any]:
        """启动所有已启用的 MCP Server"""
        from backend.core.mcp_manager import get_mcp_manager
        return await get_mcp_manager().start_all()

    async def get_mcp_status(self) -> Dict[str, Any]:
        """获取所有 MCP Server 运行状态"""
        from backend.core.mcp_manager import get_mcp_manager
        status_list = await get_mcp_manager().get_status()
        return {
            "success": True,
            "count": len(status_list),
            "servers": status_list,
        }

    async def list_mcp_tools(self) -> Dict[str, Any]:
        """列出所有运行中的 MCP Server 提供的工具"""
        from backend.core.mcp_manager import get_mcp_manager
        tools = await get_mcp_manager().list_all_tools()
        return {
            "success": True,
            "count": len(tools),
            "tools": tools,
        }

    async def call_mcp_tool(self, server_name: str, tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """调用指定 MCP Server 的工具"""
        from backend.core.mcp_manager import get_mcp_manager
        return await get_mcp_manager().call_tool(server_name, tool_name, arguments)

    async def call_mcp_tool_auto(self, tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """自动查找并调用工具（在所有运行中的 MCP Server 中查找）"""
        from backend.core.mcp_manager import get_mcp_manager
        return await get_mcp_manager().call_tool_auto(tool_name, arguments)

    # ============================================================
    # Skill 实际执行（通过 Skill Manager）
    # ============================================================
    def reload_skills(self) -> Dict[str, Any]:
        """重新加载所有技能"""
        from backend.core.skill_manager import get_skill_manager
        count = get_skill_manager().reload()
        return {"success": True, "message": f"已重新加载 {count} 个技能", "count": count}

    def get_skill_capabilities(self) -> str:
        """获取技能能力摘要（用于注入 LLM 上下文）"""
        from backend.core.skill_manager import get_skill_manager
        return get_skill_manager().get_capabilities_summary()


# 单例
_extension_service: Optional[ExtensionService] = None


def get_extension_service() -> ExtensionService:
    global _extension_service
    if _extension_service is None:
        _extension_service = ExtensionService()
    return _extension_service
