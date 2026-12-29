"""Resurrection AI on OpenAI (country_data/app/openai_chat.py): the tool loop with a stand-in for the network."""
from __future__ import annotations

import json
import unittest
from unittest import mock

from country_data.app import chat, openai_chat as oc

CALL = {"type": "function_call", "id": "fc", "call_id": "c1", "name": "search_series", "arguments": "{\"q\": \"cpi\"}"}
THINK = {"type": "reasoning", "id": "r1", "encrypted_content": "opaque", "summary": []}
SAID = {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "Done."}]}


class Tools:
    def definitions(self):
        return [{"name": "search_series", "description": "d", "input_schema": {"type": "object"}, "eager_input_streaming": True}]

    def run(self, name, args):
        self.ran = (name, args)
        return True, '{"rows": 1}'


def reply(*items, end="response.completed"):
    for it in items:
        yield {"type": "response.output_item.added", "item": it}
        if it["type"] == "message":
            yield {"type": "response.output_text.delta", "delta": it["content"][0].get("text", "")}
        yield {"type": "response.output_item.done", "item": it}
    yield {"type": end, "response": {}}


class OpenAIChatTest(unittest.TestCase):
    def ask(self, *replies):
        sent, left, tools = [], list(replies), Tools()

        def post(body, key):
            sent.append(json.loads(json.dumps(body)))
            yield from left.pop(0)
        msgs = [{"role": "user", "content": "inflation?"}]
        return list(chat.run_turn(msgs, tools, oc.openai_step("k", tools, "sys", post))), sent, tools

    def test_a_lookup_goes_back_with_the_reasoning_before_it(self):
        events, sent, tools = self.ask(reply(THINK, CALL), reply(SAID))
        self.assertEqual([e["type"] for e in events], ["status", "tool_start", "tool_result", "text", "done"])
        self.assertEqual(tools.ran, ("search_series", {"q": "cpi"}))
        self.assertEqual(sent[1]["input"], [{"role": "user", "content": "inflation?"}, THINK, CALL,
                                            {"type": "function_call_output", "call_id": "c1", "output": '{"rows": 1}'}])
        self.assertIs(sent[0]["store"], False)
        self.assertEqual(sent[0]["tools"][0]["type"], "function")

    def test_bad_arguments_are_not_run(self):
        events, _, tools = self.ask(reply({**CALL, "arguments": "{\"q\":"}), reply(SAID))
        self.assertFalse(hasattr(tools, "ran"))
        self.assertIs(events[1]["ok"], False)

    def test_cut_short_refused_and_failed_answers_say_so(self):
        self.assertIn("length limit", self.ask(reply(CALL, end="response.incomplete"))[0][-1]["message"])
        no = {"type": "message", "content": [{"type": "refusal", "refusal": "no"}]}
        self.assertIn("declined", self.ask(reply(no))[0][-1]["message"])
        with self.assertRaises(oc.OpenAIError):
            self.ask(iter([{"type": "response.failed", "response": {"error": {"message": "x"}}}]))
        with self.assertRaises(oc.OpenAIError):
            self.ask(iter([]))

    def test_claude_answers_first_then_openai(self):
        for keys, want in (({"anthropic_api_key": "a", "openai_api_key": "b"}, "claude"), ({"openai_api_key": "b"}, "openai"), ({}, None)):
            with mock.patch.object(chat, "api_key", side_effect=lambda n="anthropic_api_key", k=keys: k.get(n)):
                self.assertEqual(chat.provider(), want)


if __name__ == "__main__":
    unittest.main()
