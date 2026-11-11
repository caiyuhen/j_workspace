"""
Skill 管理器
职责：
1. 扫描 skills 目录，加载已安装的技能
2. 解析 skill.md 文件，提取技能元数据与提示词模板
3. 将技能能力注入 Agent 上下文
4. 支持通过对话调用技能

Skill 文件格式（skill.md）：
---
name: skill-name
title: 技能标题
description: 技能描述
trigger: 触发关键词（逗号分隔）
---
技能提示词内容...
"""
import logging
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# 基础路径
BASE_DIR = Path(__file__).resolve().parent.parent.parent
SKILLS_DIR = BASE_DIR / "data" / "skills"

# 打包运行时技能目录取用户可写数据目录（内置技能首次启动时已补缺复制到该处）；
# 源码运行保持上面的仓库相对路径不变。
if getattr(__import__("sys"), "frozen", False):
    from backend import runtime_paths as _rp

    BASE_DIR = _rp.DATA_ROOT
    SKILLS_DIR = _rp.SKILLS_USER_DIR


class SkillInfo:
    """单个技能信息"""

    def __init__(self, name: str, path: str, content: str, metadata: Dict[str, Any]):
        self.name = name
        self.path = path
        self.content = content
        self.metadata = metadata
        self.title = metadata.get("title", name)
        self.description = metadata.get("description", "")
        self.trigger = metadata.get("trigger", "")
        self.trigger_keywords = [kw.strip().lower() for kw in self.trigger.split(",") if kw.strip()]

    def matches(self, message: str) -> bool:
        """检查消息是否匹配技能触发关键词"""
        if not self.trigger_keywords:
            return False
        text = message.lower()
        return any(kw in text for kw in self.trigger_keywords)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "path": self.path,
            "title": self.title,
            "description": self.description,
            "trigger": self.trigger,
            "has_content": bool(self.content),
            "content_length": len(self.content),
        }


class SkillManager:
    """技能管理器：加载、查询、执行技能"""

    def __init__(self):
        self._skills: Dict[str, SkillInfo] = {}
        self._loaded = False

    def _parse_frontmatter(self, content: str) -> tuple:
        """解析 markdown frontmatter（--- ... ---）和正文"""
        lines = content.split("\n")
        if not lines or lines[0].strip() != "---":
            return {}, content

        # 查找结束 ---
        end_idx = -1
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                end_idx = i
                break

        if end_idx == -1:
            return {}, content

        # 解析 frontmatter
        metadata = {}
        for line in lines[1:end_idx]:
            if ":" in line:
                key, _, value = line.partition(":")
                metadata[key.strip()] = value.strip()

        body = "\n".join(lines[end_idx + 1:]).strip()
        return metadata, body

    def load_skills(self) -> int:
        """扫描 skills 目录并加载所有技能，返回加载数量"""
        self._skills.clear()
        self._loaded = True

        if not SKILLS_DIR.exists():
            SKILLS_DIR.mkdir(parents=True, exist_ok=True)
            return 0

        count = 0
        for item in SKILLS_DIR.iterdir():
            skill = None
            if item.is_dir():
                skill_md = item / "skill.md"
                if skill_md.exists():
                    try:
                        content = skill_md.read_text(encoding="utf-8")
                        metadata, body = self._parse_frontmatter(content)
                        name = metadata.get("name", item.name)
                        skill = SkillInfo(name, str(item), body, metadata)
                    except Exception as e:
                        logger.warning("加载技能 %s 失败: %s", item.name, e)
            elif item.suffix == ".md":
                try:
                    content = item.read_text(encoding="utf-8")
                    metadata, body = self._parse_frontmatter(content)
                    name = metadata.get("name", item.stem)
                    skill = SkillInfo(name, str(item), body, metadata)
                except Exception as e:
                    logger.warning("加载技能 %s 失败: %s", item.name, e)

            if skill:
                self._skills[skill.name] = skill
                count += 1

        logger.info("已加载 %d 个技能", count)
        return count

    def ensure_loaded(self) -> None:
        """确保技能已加载"""
        if not self._loaded:
            self.load_skills()

    def list_skills(self) -> List[SkillInfo]:
        """列出所有已加载的技能"""
        self.ensure_loaded()
        return list(self._skills.values())

    def get_skill(self, name: str) -> Optional[SkillInfo]:
        """获取指定技能"""
        self.ensure_loaded()
        return self._skills.get(name)

    def find_matching_skills(self, message: str) -> List[SkillInfo]:
        """查找与消息匹配的技能"""
        self.ensure_loaded()
        matched = []
        for skill in self._skills.values():
            if skill.matches(message):
                matched.append(skill)
        return matched

    def get_skill_prompt(self, name: str) -> Optional[str]:
        """获取技能的提示词内容"""
        skill = self.get_skill(name)
        if skill is None:
            return None
        return skill.content

    def get_all_prompts(self) -> str:
        """获取所有技能的提示词（用于注入 LLM 上下文）"""
        self.ensure_loaded()
        if not self._skills:
            return ""
        parts = []
        for skill in self._skills.values():
            parts.append(f"## 技能: {skill.title}\n{skill.content}")
        return "\n\n---\n\n".join(parts)

    def get_capabilities_summary(self) -> str:
        """获取技能能力摘要（用于注入 LLM 上下文）"""
        self.ensure_loaded()
        if not self._skills:
            return ""
        lines = ["以下是已安装的技能及其能力："]
        for skill in self._skills.values():
            desc = skill.description or skill.title
            lines.append(f"- {skill.name}: {desc}")
        return "\n".join(lines)

    def reload(self) -> int:
        """重新加载所有技能"""
        return self.load_skills()


# 单例
_skill_manager: Optional[SkillManager] = None


def get_skill_manager() -> SkillManager:
    global _skill_manager
    if _skill_manager is None:
        _skill_manager = SkillManager()
    return _skill_manager
