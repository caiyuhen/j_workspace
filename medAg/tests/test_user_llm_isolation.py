"""用户级大模型配置隔离 + 内置维塔大模型适配测试。

覆盖需求：
1. 用户之间大模型设置隔离：每人只能看到/使用/增删改自己的模型，
   按他人 model_id（config_uid）解析一律落空；故障转移候选也严格限定本人。
2. 默认提供内置「维塔大模型」：全员可见可用、免 Key、不可改删、不落库，
   LLMService 经自定义 HTTP 协议（{prompt, use_rag, retrieval_methods}
   + 采样参数 temperature/top_p/repetition_penalty/seed）
   访问 http://192.168.0.214:8802/clinical_trial，响应按多字段回退解析。

测试自带独立内存 SQLite，不依赖 data/medag.db；维塔 HTTP 用内存假客户端
替身，不发起真实网络请求。异步用例按项目惯例以 asyncio.run 包装
（项目未引入 pytest-asyncio）。
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from backend.core import llm_service
from backend.core.llm_service import LLMService
from backend.core.request_context import bind_user_id, current_user_id, reset_user_id
from backend.core.user_models import (
    VITA_BASE_URL,
    VITA_MODEL_UID,
    VITA_PROVIDER,
    VITA_RETRIEVAL_METHODS,
    UserModelService,
    is_builtin_uid,
    mask_config,
    resolve_active_config,
    resolve_config_by_uid,
    resolve_failover_configs,
    vita_config,
)
from backend.database import connection as db_connection
from backend.database.models import Base
from backend.modules.auth.service import get_auth_service


# ============================================================
# 夹具
# ============================================================
@pytest.fixture()
def db():
    """单连接内存库：服务层直测 + 模块级 resolve_*（共享同一连接）两用。"""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False,
                           expire_on_commit=False)
    s = Session()
    get_auth_service()._purge_user_files = lambda uid: None
    try:
        yield s
    finally:
        s.close()
        engine.dispose()


@pytest.fixture()
def users(db):
    """建两个普通用户，返回其 id。"""
    svc = get_auth_service()
    a = svc._create_user(db, "alice_llm", "secret123", user_kind="personal",
                         role="member", display_name="甲")
    b = svc._create_user(db, "bob_llm", "secret123", user_kind="personal",
                         role="member", display_name="乙")
    return {"a": a.id, "b": b.id}


@pytest.fixture()
def patch_session(db, monkeypatch):
    """让模块级 resolve_* 内部自建的 SessionLocal 指向同一内存库。

    每个测试结束后自动还原；同时复位 ContextVar，避免串号。
    """
    monkeypatch.setattr(db_connection, "SessionLocal", lambda: db)
    token = bind_user_id(None)
    try:
        yield
    finally:
        reset_user_id(token)


# ============================================================
# 维塔 HTTP 假客户端（替身，捕获出参、回放 JSON）
# ============================================================
class _FakeResponse:
    def __init__(self, payload=None, *, text=None, status=200):
        self._payload = payload
        self.text = text if text is not None else ""
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            import httpx
            raise httpx.HTTPStatusError(
                f"HTTP {self.status_code}",
                request=httpx.Request("POST", VITA_BASE_URL),
                response=httpx.Response(self.status_code, request=httpx.Request(
                    "POST", VITA_BASE_URL)),
            )

    def json(self):
        if self._payload is None:
            raise ValueError("not json")
        return self._payload


class _FakeAsyncClient:
    """记录最后一次出参，并按队列回放响应。"""
    last_payload = None
    last_url = None
    queue: list = []

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def post(self, url, json=None):
        type(self).last_url = url
        type(self).last_payload = json
        if type(self).queue:
            return type(self).queue.pop(0)
        return _FakeResponse({"response": "默认回复"})


def _install_fake_http(monkeypatch, responses=None):
    """安装假 httpx.AsyncClient；responses 为 _FakeResponse 队列（按序回放）。"""
    _FakeAsyncClient.last_payload = None
    _FakeAsyncClient.last_url = None
    _FakeAsyncClient.queue = list(responses or [])
    monkeypatch.setattr(llm_service.httpx, "AsyncClient", _FakeAsyncClient)
    # 重试退避 sleep 在测试里归零，避免用例空等
    async def _no_sleep(_):
        return None
    monkeypatch.setattr(llm_service.asyncio, "sleep", _no_sleep)
    return _FakeAsyncClient


def _vita_service():
    """从内置常量直接构造维塔 LLMService（不经网络/数据库）。"""
    return LLMService.from_config(vita_config())


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def _add_personal(svc, name="我的模型", key="sk-secret-1234567890",
                  model="gpt-4o-mini", enabled=True):
    res = svc.create_config({
        "name": name, "provider": "custom", "api_key": key,
        "base_url": "https://api.example.com/v1", "model": model,
        "enabled": enabled,
    })
    assert res["success"], res.get("message")
    return res["model"]


# ============================================================
# 一、内置维塔：常量与默认可见性
# ============================================================
class TestVitaBuiltin:
    def test_vita_constant_fields(self):
        cfg = vita_config()
        assert cfg["id"] == VITA_MODEL_UID == "builtin-vita"
        assert cfg["name"] == "维塔大模型"
        assert cfg["provider"] == VITA_PROVIDER == "vita"
        assert cfg["base_url"] == VITA_BASE_URL
        assert cfg["builtin"] is True
        assert cfg["api_key"] == ""
        assert cfg["use_rag"] is True
        assert cfg["retrieval_methods"] == VITA_RETRIEVAL_METHODS == [
            "clinicaltrials", "pubmed"]
        assert is_builtin_uid(VITA_MODEL_UID) is True
        assert is_builtin_uid("anything-else") is False

    def test_vita_listed_first_for_fresh_user(self, db, users):
        items = UserModelService(db, users["a"]).list_all()
        assert items[0]["id"] == VITA_MODEL_UID
        assert items[0]["builtin"] is True
        # 新用户无个人活跃 → 维塔视为当前活跃
        assert items[0]["is_active"] is True
        # 免 Key 也对前端呈现为「已配置」
        assert items[0]["api_key_set"] is True
        assert items[0]["api_key"] == ""

    def test_vita_masked_never_leaks(self):
        masked = mask_config(vita_config())
        assert masked["api_key"] == ""
        assert masked["api_key_set"] is True

    def test_active_config_defaults_to_vita(self, db, users):
        active = UserModelService(db, users["a"]).get_active_config()
        assert active["id"] == VITA_MODEL_UID
        assert active["provider"] == "vita"

    def test_resolve_without_user_returns_vita(self, patch_session):
        # 后台 / 无请求上下文：恒有维塔兜底
        assert resolve_active_config(None)["id"] == VITA_MODEL_UID
        assert resolve_config_by_uid(None, VITA_MODEL_UID)["id"] == VITA_MODEL_UID
        # 匿名用户不得解析任何个人模型
        assert resolve_config_by_uid(None, "some-uid") is None
        fo = resolve_failover_configs(None, None)
        assert [c["id"] for c in fo] == [VITA_MODEL_UID]

    def test_vita_available_without_key(self):
        svc = _vita_service()
        assert svc._vita is True
        assert svc.is_available() is True  # 仅有 base_url 即可用
        assert svc.api_key == ""
        info = svc.get_provider_info()
        assert info["builtin"] is True
        assert info["available"] is True


# ============================================================
# 二、用户间隔离
# ============================================================
class TestUserIsolation:
    def test_lists_are_isolated(self, db, users):
        sa, sb = UserModelService(db, users["a"]), UserModelService(db, users["b"])
        m = _add_personal(sa, "甲的模型")
        # 甲可见维塔 + 自己的；乙只见维塔
        a_ids = {x["id"] for x in sa.list_all()}
        b_ids = {x["id"] for x in sb.list_all()}
        assert m["id"] in a_ids
        assert m["id"] not in b_ids
        assert VITA_MODEL_UID in a_ids and VITA_MODEL_UID in b_ids

    def test_cross_user_uid_resolves_none(self, db, users):
        sa, sb = UserModelService(db, users["a"]), UserModelService(db, users["b"])
        m = _add_personal(sa, "甲的模型")
        # 属主可拿到原始配置（含真实 key），他人按同 uid 查询落空
        assert sb.get_config_raw(m["id"]) is None
        assert sb.get_config_masked(m["id"]) is None
        assert sa.get_config_raw(m["id"])["api_key"].startswith("sk-")

    def test_module_resolve_enforces_owner(self, db, users, patch_session):
        m = _add_personal(UserModelService(db, users["a"]), "甲的模型")
        assert resolve_config_by_uid(users["a"], m["id"])["id"] == m["id"]
        # 乙拿甲的 uid：越权 → None（与「不存在」不区分，防探测）
        assert resolve_config_by_uid(users["b"], m["id"]) is None
        # 内置维塔：任何人都可用
        assert resolve_config_by_uid(users["b"], VITA_MODEL_UID)["id"] == VITA_MODEL_UID

    def test_failover_scoped_to_owner(self, db, users):
        sa, sb = UserModelService(db, users["a"]), UserModelService(db, users["b"])
        ma = _add_personal(sa, "甲的模型")
        _add_personal(sb, "乙的模型")
        # 甲的候选：本人启用模型 + 维塔兜底；不含乙的模型
        a_fo = sa.list_failover_configs(None)
        assert [c["id"] for c in a_fo] == [ma["id"], VITA_MODEL_UID]
        b_fo = sb.list_failover_configs(None)
        assert ma["id"] not in [c["id"] for c in b_fo]
        assert VITA_MODEL_UID in [c["id"] for c in b_fo]

    def test_failover_excludes_current_and_keyless(self, db, users):
        sa = UserModelService(db, users["a"])
        m1 = _add_personal(sa, "有Key", key="sk-aaaaaaaaaaaaaaaa")
        _add_personal(sa, "没Key", key="")
        # 当前模型在候选中被排除
        ids = [c["id"] for c in sa.list_failover_configs(m1["id"])]
        assert m1["id"] not in ids
        assert VITA_MODEL_UID in ids
        # 无 Key 的个人模型不能作为候选
        assert all(c["provider"] == "vita" or c["api_key"] for c in
                   sa.list_failover_configs(None))
        # 当前用维塔时，候选里不再重复维塔
        assert [c["id"] for c in sa.list_failover_configs(VITA_MODEL_UID)] == [m1["id"]]

    def test_masked_list_has_no_plaintext_key(self, db, users):
        sa = UserModelService(db, users["a"])
        _add_personal(sa, "甲的模型", key="sk-supersecret-987654321")
        for item in sa.list_all():
            assert "supersecret" not in item["api_key"]
        masked = sa.list_configs()[0]
        assert masked["api_key_set"] is True
        assert masked["api_key"] != "" and "sk-supersecret-987654321" not in masked["api_key"]


# ============================================================
# 三、写入规则：防伪装内置、不可改删、激活语义
# ============================================================
class TestWriteRules:
    def test_create_with_vita_provider_normalized_to_custom(self, db, users):
        sa = UserModelService(db, users["a"])
        res = sa.create_config({
            "name": "伪装维塔", "provider": "vita", "api_key": "k",
            "base_url": "http://x", "model": "m",
        })
        assert res["success"] is True
        row = sa.get_config_raw(res["model"]["id"])
        assert row["provider"] == "custom"
        assert row["builtin"] is False

    def test_update_provider_vita_normalized(self, db, users):
        sa = UserModelService(db, users["a"])
        m = _add_personal(sa, "甲的模型")
        res = sa.update_config(m["id"], {"provider": "vita"})
        assert res["success"] is True
        assert sa.get_config_raw(m["id"])["provider"] == "custom"

    def test_builtin_cannot_update_or_delete(self, db, users):
        sa = UserModelService(db, users["a"])
        assert sa.update_config(VITA_MODEL_UID, {"name": "黑客"})["success"] is False
        assert sa.delete_config(VITA_MODEL_UID)["success"] is False

    def test_cross_user_write_rejected(self, db, users):
        sa, sb = UserModelService(db, users["a"]), UserModelService(db, users["b"])
        m = _add_personal(sa, "甲的模型")
        # 乙改/删甲的模型：查不到行 → 拒绝
        assert sb.update_config(m["id"], {"name": "被乙改名"})["success"] is False
        assert sb.delete_config(m["id"])["success"] is False
        assert sa.get_config_raw(m["id"])["name"] == "甲的模型"

    def test_duplicate_name_scoped_per_user(self, db, users):
        sa, sb = UserModelService(db, users["a"]), UserModelService(db, users["b"])
        assert _add_personal(sa, "同名")["id"]
        # 同名在另一用户下允许；同用户内拒绝
        assert _add_personal(sb, "同名")["id"]
        assert sa.create_config({"name": "同名", "api_key": "k"})["success"] is False

    def test_activate_personal_then_back_to_vita(self, db, users):
        sa = UserModelService(db, users["a"])
        m = _add_personal(sa, "甲的模型")
        r1 = sa.activate(m["id"])
        assert r1["success"] and r1["active_model_id"] == m["id"]
        assert sa.get_active_config()["id"] == m["id"]
        assert sa.active_config_uid() == m["id"]
        # 激活维塔 = 清空个人活跃
        r2 = sa.activate(VITA_MODEL_UID)
        assert r2["success"] and r2["active_model_id"] == VITA_MODEL_UID
        assert sa.active_config_uid() is None
        assert sa.get_active_config()["id"] == VITA_MODEL_UID

    def test_activate_other_user_model_rejected(self, db, users):
        sa, sb = UserModelService(db, users["a"]), UserModelService(db, users["b"])
        m = _add_personal(sa, "甲的模型")
        assert sb.activate(m["id"])["success"] is False
        assert sb.active_config_uid() is None  # 乙未被改动

    def test_delete_active_restores_vita(self, db, users):
        sa = UserModelService(db, users["a"])
        m = _add_personal(sa, "甲的模型")
        sa.activate(m["id"])
        res = sa.delete_config(m["id"])
        assert res["success"] is True
        assert "维塔" in res["message"]
        assert sa.get_active_config()["id"] == VITA_MODEL_UID

    def test_disabled_active_falls_back_to_vita(self, db, users):
        sa = UserModelService(db, users["a"])
        m = _add_personal(sa, "甲的模型")
        sa.activate(m["id"])
        sa.update_config(m["id"], {"enabled": False})
        # 活跃行被禁用：解析层回退维塔，避免调用无可用模型
        assert sa.get_active_config()["id"] == VITA_MODEL_UID


# ============================================================
# 四、ContextVar 身份穿透（业务模块无参 LLMService()）
# ============================================================
class TestContextPropagation:
    def test_llmservice_resolves_bound_user(self, db, users, patch_session):
        sa = UserModelService(db, users["a"])
        m = _add_personal(sa, "甲的模型")
        sa.activate(m["id"])

        token = bind_user_id(users["a"])
        try:
            assert current_user_id() == users["a"]
            svc = LLMService()  # 业务模块的典型无参构造
            assert svc._user_id == users["a"]
            assert svc.model_id == m["id"]
            assert svc._vita is False
        finally:
            reset_user_id(token)

        # 解绑后（后台）回退维塔
        assert current_user_id() is None
        assert LLMService()._vita is True

    def test_failover_via_context_is_owner_scoped(self, db, users, patch_session):
        # 甲未显式激活个人模型 → 当前为维塔；候选含甲的个人模型（维塔排除自身）
        ma = _add_personal(UserModelService(db, users["a"]), "甲的模型")
        mb = _add_personal(UserModelService(db, users["b"]), "乙的模型")
        token = bind_user_id(users["a"])
        try:
            svc = LLMService()  # 经 ContextVar 解析到甲
            assert svc.model_id == VITA_MODEL_UID
            ids = {c["id"] for c in svc._failover_candidates()}
            assert ids == {ma["id"]}  # 仅本人模型；绝不含乙的模型/维塔自身
            assert mb["id"] not in ids
        finally:
            reset_user_id(token)


# ============================================================
# 五、维塔 HTTP 适配（出参 / 解析 / 非流式 / 流式 / 故障转移）
# ============================================================
class TestVitaHttpAdapter:
    def test_request_payload_matches_contract(self, monkeypatch):
        fake = _install_fake_http(
            monkeypatch, [_FakeResponse({"response": "好的"})])
        svc = _vita_service()
        out = _run(svc._vita_request([{"role": "user", "content": "你好"}]))
        # 契约：返回 (正文, 推理段)；未开启思考时推理段为空串
        assert out == ("好的", "")
        assert fake.last_url == VITA_BASE_URL
        assert fake.last_payload == {
            "prompt": "你好",
            "use_rag": True,
            "retrieval_methods": ["clinicaltrials", "pubmed"],
            # 采样参数显式下发（否则 vLLM 通道用服务端默认温度，
            # 各调用点的降温/可复现约束会全部落空）
            "temperature": llm_service.MEDICAL_TEMPERATURE_CAP,
            "top_p": llm_service.VITA_DEFAULT_TOP_P,
            "repetition_penalty": llm_service.VITA_DEFAULT_REPETITION_PENALTY,
            "seed": llm_service.VITA_DEFAULT_SEED,
        }

    def test_messages_compressed_to_single_prompt(self, monkeypatch):
        fake = _install_fake_http(monkeypatch)
        svc = _vita_service()
        _run(svc._vita_request([
            {"role": "system", "content": "你是助手"},
            {"role": "user", "content": "问题A"},
        ]))
        prompt = fake.last_payload["prompt"]
        assert "你是助手" in prompt and "问题A" in prompt
        # 单条 user 不带角色前缀
        _run(svc._vita_request([{"role": "user", "content": "就一句"}]))
        assert fake.last_payload["prompt"] == "就一句"

    @pytest.mark.parametrize("field", ["response", "reply", "markdown_report",
                                       "analysis", "recommendation", "text"])
    def test_parse_response_field_fallback(self, monkeypatch, field):
        _install_fake_http(monkeypatch, [_FakeResponse({field: "命中"})])
        svc = _vita_service()
        assert _run(svc.ask("X")) == "命中"

    def test_parse_plain_text_body(self, monkeypatch):
        _install_fake_http(monkeypatch, [_FakeResponse(None, text="纯文本回复")])
        assert _run(_vita_service().ask("X")) == "纯文本回复"

    def test_empty_content_retries_then_fails(self, monkeypatch):
        # 维塔每次都空内容：ask 重试/故障转移耗尽后给出明确错误提示（非模拟数据）
        # 注意：LLM_RETRY_ATTEMPTS=10，队列需要 >10 个空内容才能真的耗尽 —— 取 12
        _install_fake_http(
            monkeypatch,
            [_FakeResponse({"response": "  "})] * 12,
        )
        out = _run(_vita_service().ask("X"))
        assert "模型调用出错" in out

    def test_http_error_retries_then_fails(self, monkeypatch):
        _install_fake_http(
            monkeypatch,
            [_FakeResponse(status=500)] * 12,
        )
        out = _run(_vita_service().ask("X"))
        assert "模型调用出错" in out

    def test_stream_yields_whole_content_once(self, monkeypatch):
        _install_fake_http(monkeypatch, [_FakeResponse({"response": "整段答案"})])

        async def _collect():
            chunks = []
            async for piece in _vita_service().stream_completion(
                    [{"role": "user", "content": "X"}]):
                chunks.append(piece)
            return chunks

        assert _run(_collect()) == ["整段答案"]

    def test_stream_empty_content_raises_in_single_attempt(self, monkeypatch):
        _install_fake_http(monkeypatch, [_FakeResponse({"response": ""})])

        async def _collect():
            chunks = []
            async for piece in _vita_service()._stream_once(
                    [{"role": "user", "content": "X"}], "维塔大模型", 0.7, None):
                chunks.append(piece)
            return chunks

        with pytest.raises(RuntimeError):
            _run(_collect())

    def test_chat_failover_to_vita(self, db, users, patch_session, monkeypatch):
        """主模型（个人 OpenAI 兼容模型）调用失败时，自动故障转移到维塔兜底。"""
        sa = UserModelService(db, users["a"])
        m = _add_personal(sa, "坏模型", key="sk-bad")
        sa.activate(m["id"])
        # 维塔 HTTP 成功（个人模型的失败由替身直接制造，不走真实 SDK）
        _install_fake_http(monkeypatch, [_FakeResponse({"response": "维塔兜底"})])

        token = bind_user_id(users["a"])
        try:
            svc = LLMService()
            assert svc.model_id == m["id"] and svc._vita is False

            async def _boom_once(*a, **k):
                raise RuntimeError("上游 500")

            # 主模型首次尝试直接失败 → 进入跨模型故障转移 → 命中维塔
            svc._chat_once = lambda *a, **k: _boom_once()
            out = _run(svc.chat_completion(
                [{"role": "user", "content": "X"}]))
            assert out == "维塔兜底"
        finally:
            reset_user_id(token)


# ============================================================
# 旧版全局配置（settings.json llm_models）→ 用户级表的一次性迁移
# ============================================================
_LEGACY_MODELS = [
    {"id": "uid-qwen", "name": "Qwen3.5", "provider": "qwen",
     "api_key": "sk-legacy-qwen-123456", "base_url": "https://host/v1/",
     "model": "qwen-3.5", "enabled": True},
    {"id": "uid-active", "name": "bytedance", "provider": "custom",
     "api_key": "sk-legacy-bd-123456", "base_url": "https://host/v1/",
     "model": "seed-oss", "enabled": True},
    {"id": "uid-yuanbao", "name": "元宝", "provider": "openai",
     "api_key": "sk-legacy-yb-123456", "base_url": "https://host/v1/",
     "model": "hunyuan", "enabled": False},
]


def _patch_legacy_settings(monkeypatch, payload):
    """内存替身 settings.json 读写（同一份字典原地变更，模拟真实文件行为）。"""
    import json

    store = json.loads(json.dumps(payload))  # 深拷贝

    def _load():
        return json.loads(json.dumps(store))

    def _save(data):
        store.clear()
        store.update(json.loads(json.dumps(data)))

    monkeypatch.setattr(
        "backend.config._load_settings_file", _load, raising=True)
    monkeypatch.setattr(
        "backend.config._save_settings_file", _save, raising=True)
    return store


class TestLegacyModelsMigration:
    def _create_admin(self, db):
        return get_auth_service()._create_user(
            db, "admin_llm_mig", "secret123", user_kind="system",
            role="admin", display_name="管理员")

    def test_migrates_legacy_models_to_admin(self, db, monkeypatch):
        from backend.database.models import _migrate_legacy_llm_models

        admin = self._create_admin(db)
        store = _patch_legacy_settings(monkeypatch, {
            "llm_models": list(_LEGACY_MODELS),
            "active_model_id": "uid-active",
        })

        _migrate_legacy_llm_models(db.bind)

        svc = UserModelService(db, admin.id)
        rows = svc.list_configs()
        assert len(rows) == 3
        by_uid = {r["id"]: r for r in rows}
        # uid 沿用旧 id（前端/历史引用不断）
        assert set(by_uid) == {"uid-qwen", "uid-active", "uid-yuanbao"}
        assert by_uid["uid-active"]["name"] == "bytedance"
        assert by_uid["uid-active"]["is_active"] is True
        assert by_uid["uid-qwen"]["is_active"] is False
        # enabled 状态保留；密钥已入库且列表脱敏
        assert by_uid["uid-yuanbao"]["enabled"] is False
        assert by_uid["uid-active"]["api_key_set"] is True
        assert "sk-legacy-bd-123456" not in str(rows)
        # 活跃解析直接命中旧活跃模型（不再默认维塔）
        assert svc.get_active_config()["id"] == "uid-active"
        # 迁移标记已落盘，旧配置保留作备份
        assert store.get("llm_models_migrated") is True
        assert len(store.get("llm_models", [])) == 3

    def test_migration_is_idempotent_via_flag(self, db, monkeypatch):
        from backend.database.models import UserLlmModel, _migrate_legacy_llm_models

        admin = self._create_admin(db)
        _patch_legacy_settings(monkeypatch, {
            "llm_models": list(_LEGACY_MODELS),
            "active_model_id": "uid-active",
            "llm_models_migrated": True,
        })

        _migrate_legacy_llm_models(db.bind)
        # 已标记迁移过：不重复导入
        assert db.query(UserLlmModel).filter(
            UserLlmModel.user_id == admin.id).count() == 0

    def test_migration_is_idempotent_when_admin_has_models(self, db, monkeypatch):
        from backend.database.models import UserLlmModel, _migrate_legacy_llm_models

        admin = self._create_admin(db)
        # 管理员手工新建过模型 → 再跑迁移不得导入旧数据
        UserModelService(db, admin.id).create_config({
            "name": "手工模型", "provider": "custom",
            "api_key": "sk-manual-123456", "base_url": "https://x/v1",
            "model": "m", "enabled": True})
        store = _patch_legacy_settings(monkeypatch, {
            "llm_models": list(_LEGACY_MODELS),
            "active_model_id": "uid-active",
        })

        _migrate_legacy_llm_models(db.bind)
        assert db.query(UserLlmModel).filter(
            UserLlmModel.user_id == admin.id).count() == 1
        assert store.get("llm_models_migrated") is True

    def test_migration_skips_without_legacy_models(self, db, monkeypatch):
        from backend.database.models import UserLlmModel, _migrate_legacy_llm_models

        admin = self._create_admin(db)
        store = _patch_legacy_settings(monkeypatch, {})

        _migrate_legacy_llm_models(db.bind)
        assert db.query(UserLlmModel).filter(
            UserLlmModel.user_id == admin.id).count() == 0
        # 无旧配置也落标记，后续启动不再重复检查
        assert store.get("llm_models_migrated") is True

    def test_migration_skips_without_admin_user(self, db, monkeypatch):
        from backend.database.models import UserLlmModel, _migrate_legacy_llm_models

        store = _patch_legacy_settings(monkeypatch, {
            "llm_models": list(_LEGACY_MODELS),
            "active_model_id": "uid-active",
        })

        _migrate_legacy_llm_models(db.bind)  # 库中无任何 admin
        assert db.query(UserLlmModel).count() == 0
        assert store.get("llm_models_migrated") is None  # 未落标记，待有 admin 后再迁

    def test_vita_provider_normalized_during_migration(self, db, monkeypatch):
        from backend.database.models import _migrate_legacy_llm_models

        admin = self._create_admin(db)
        _patch_legacy_settings(monkeypatch, {
            "llm_models": [{
                "id": "uid-v", "name": "伪装内置", "provider": "vita",
                "api_key": "sk-x-123456", "base_url": "https://x/v1",
                "model": "m", "enabled": True,
            }],
        })

        _migrate_legacy_llm_models(db.bind)
        row = UserModelService(db, admin.id).get_config_raw("uid-v")
        assert row is not None
        assert row["provider"] == "custom"
        assert row["builtin"] is False
