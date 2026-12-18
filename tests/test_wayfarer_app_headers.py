from types import SimpleNamespace

from wayfarer.app import raw_headers


class Req:
    def __init__(self, h):
        self.headers = h


def test_raw_headers_keeps_the_runtime_user_header_the_sdk_drops():
    ctx = SimpleNamespace(request=Req({"X-Amzn-Bedrock-AgentCore-Runtime-User-Id": "alice", "Content-Type": "application/json"}),
                          request_headers={"Content-Type": "application/json"})
    assert raw_headers(ctx)["x-amzn-bedrock-agentcore-runtime-user-id"] == "alice"


def test_falls_back_to_sdk_headers_without_a_request():
    assert raw_headers(SimpleNamespace(request=None, request_headers={"A": "1"})) == {"a": "1"}
