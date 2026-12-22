"""Exercise the actual message handler against in-memory SDK stand-ins."""
import asyncio
import importlib
import os
import sys
import types
import unittest
from unittest.mock import AsyncMock, Mock, patch


class Text(types.SimpleNamespace):
    pass


class Message(types.SimpleNamespace):
    pass


class Ack(types.SimpleNamespace):
    pass


class Stub:
    def __init__(self, **kwargs):
        pass

    def include(self, *args, **kwargs):
        pass

    def on_event(self, *args):
        return lambda f: f

    on_message = on_event


class ChatTests(unittest.TestCase):
    def setUp(self):
        sdk = types.SimpleNamespace(Agent=Stub, Context=Stub, Protocol=Stub)
        chat = types.SimpleNamespace(ChatAcknowledgement=Ack, ChatMessage=Message,
                                     TextContent=Text, chat_protocol_spec=None)
        modules = patch.dict(sys.modules, {"uagents": sdk,
                                         "uagents_core.contrib.protocols.chat": chat})
        modules.start()
        self.addCleanup(modules.stop)
        sys.modules.pop("agent",None)
        with patch.dict(os.environ, {"AGENT_SEED":"synthetic-test-only"}, clear=True):
            self.agent = importlib.import_module("agent")
        self.ctx = types.SimpleNamespace(send=AsyncMock(),logger=Mock())

    def send(self, parts):
        with patch.object(self.agent.TELEMETRY,"write_json") as write:
            asyncio.run(self.agent.handle_chat_message(
                self.ctx,"in-memory",Message(msg_id="test",content=parts)))
        self.assertEqual(self.ctx.send.await_count,2)
        calls=self.ctx.send.await_args_list
        self.assertIsInstance(calls[0].args[1],Ack)
        self.assertEqual(calls[0].args[1].acknowledged_msg_id,"test")
        return calls[1].args[1].content[0].text,write

    def test_full_text_and_ack_first(self):
        payload = "  整理书单 \r\n\n  后续行  "
        seen = []
        original = self.agent.llm_client.complete

        def capture(**kw):
            seen.append((kw["topic"],self.ctx.send.await_count))
            return original(**kw)

        with patch.object(self.agent.llm_client,"complete",side_effect=capture):
            answer, write = self.send([Text(text="  整理书单 \r\n"),Text(text="  后续行  ")])
        self.assertEqual(seen,[(payload,1)]*4)
        self.assertIn("离线演示",answer)
        write.assert_called_once()
        self.assertEqual(self.ctx.logger.info.call_count,4)
        self.assertNotIn("整理书单",str(self.ctx.logger.info.call_args_list))

    def test_non_text_is_not_silently_dropped(self):
        with patch.object(self.agent.llm_client,"complete") as call:
            answer,write=self.send([Text(text="整理图片说明"),object()])
        call.assert_not_called()
        write.assert_not_called()
        self.assertIn("暂停",answer)

    def test_held_material_not_echoed(self):
        answer,write=self.send([Text(text="终审一份测试文件-不可回显")])
        self.assertNotIn("不可回显",answer)
        self.assertIn("暂停",answer)
        write.assert_not_called()

    def test_blank_greeting(self):
        answer,write=self.send([Text(text="  ")])
        self.assertIn("你好",answer)
        write.assert_not_called()

    def test_errors_sanitized(self):
        with patch.object(self.agent,"run_task_pipeline",side_effect=RuntimeError("不可回显")):
            answer,write=self.send([Text(text="生成一份摘要")])
        self.assertNotIn("不可回显",answer)
        self.assertIn("停止",answer)
        write.assert_not_called()
