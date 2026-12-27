"""
The agents' model on Amazon Bedrock, through its Converse API. It takes and gives the same messages as HostedModel.

No AWS key is stored anywhere. The usual chain of boto3 finds the identity (on EKS, the pod's). With a role_arn the app runs on Google Cloud,
and its Google identity is exchanged for that role. boto3 is imported only when this class is used.
"""
import asyncio
import json
import logging
from typing import Any, Dict, List, Optional, Tuple

import httpx

from features.agents.model import HIGH_PRICE, Call, ModelError, Reply

logger = logging.getLogger(__name__)

# Dollars for a million tokens (in, out). AWS price list, 2026-12-26
PRICES = {
    "global.anthropic.claude-haiku-5-5": (0.10, 0.50),
    "us.anthropic.claude-haiku-5-5": (0.11, 0.55),
    "global.amazon.nova-2-lite-v1:0": (0.30, 2.50),
    "us.amazon.nova-2-lite-v1:0": (0.33, 2.75),
    "amazon.nova-lite-v1:0": (0.06, 0.24),
    "amazon.nova-micro-v1:0": (0.035, 0.14),
}
MAX_TOKENS = 800
AUDIENCE = "carepath-bedrock"  # What the Google identity token is made for. The AWS role accepts only this
IDENTITY_URL = "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/identity"
DECLINED = ("refusal", "guardrail_intervened", "content_filtered")
TRANSIENT = {"ThrottlingException", "Throttling", "ServiceUnavailableException", "ServiceUnavailable", "ModelTimeoutException",
             "InternalServerException", "InternalFailure", "ModelNotReadyException"}
NOT_ALLOWED = {"AccessDeniedException", "AccessDenied", "UnrecognizedClientException", "ExpiredTokenException", "ExpiredToken",
               "InvalidSignatureException", "InvalidIdentityToken", "IDPRejectedClaim"}
NO_ACCESS = "The app isn't allowed to use the model on Amazon Bedrock"


class BedrockModel:
    def __init__(self, name: str, region: str, role_arn: str = "", timeout: float = 40, patient: bool = True, client: Any = None):
        self.name = name
        # As HostedModel: someone is waiting for an impatient one, so all its tries share one limit
        self._total = timeout * 2 if patient else timeout
        self._client = client or _client(region, role_arn, timeout, 3 if patient else 1)

    async def close(self) -> None:
        await asyncio.to_thread(self._client.close)

    async def reply(self, messages: List[Dict[str, Any]], tools: List[Dict[str, Any]]) -> Reply:
        request = self._request(messages, tools)
        try:
            answer = await asyncio.wait_for(asyncio.to_thread(self._client.converse, **request), self._total)
        except asyncio.TimeoutError:
            raise ModelError("The model did not answer", transient=True) from None
        except Exception as error:
            raise _problem(error) from None  # Without the cause: AWS's text may hold account ids
        return self._read(answer)

    def _request(self, messages: List[Dict[str, Any]], tools: List[Dict[str, Any]]) -> Dict[str, Any]:
        claude = "anthropic.claude" in self.name
        system, turns = converse_messages(messages, bool(tools))
        request: Dict[str, Any] = {"modelId": self.name, "messages": turns, "inferenceConfig": {"maxTokens": MAX_TOKENS}}
        if system:
            request["system"] = system
        if claude:  # Haiku 5.5 refuses a temperature, and thinks unless told not to
            request["additionalModelRequestFields"] = {"thinking": {"type": "disabled"}}
        else:
            request["inferenceConfig"]["temperature"] = 0.2
        if tools:  # Without tools, it writes
            request["toolConfig"] = {"tools": [_tool(tool["function"], claude) for tool in tools], "toolChoice": {"any": {}}}
        return request

    def _read(self, answer: Dict[str, Any]) -> Reply:
        try:
            content = answer["output"]["message"]["content"]
            text = "".join(block["text"] for block in content if "text" in block).replace("\x00", "")  # A database can't keep that character
            calls = [Call(use["toolUseId"], use["name"], json.dumps(use.get("input") or {}).replace("\\u0000", ""))
                     for use in (block["toolUse"] for block in content if "toolUse" in block)]
            usage = answer.get("usage") or {}
            tokens = usage.get("inputTokens", 0), usage.get("outputTokens", 0)
        except (KeyError, TypeError, AttributeError) as error:
            raise ModelError("The model's answer could not be read") from error
        if not calls and answer.get("stopReason") in DECLINED:
            raise ModelError("The model declined to answer")
        return Reply(text, calls, *tokens, cost(self.name, *tokens))


def cost(name: str, tokens_in: int, tokens_out: int) -> float:
    """What a call cost. A model without a price here counts as dear, so the limit for a case holds."""
    if name not in PRICES:
        return (tokens_in + tokens_out) * HIGH_PRICE
    price_in, price_out = PRICES[name]
    return (tokens_in * price_in + tokens_out * price_out) / 1_000_000


def converse_messages(messages: List[Dict[str, Any]], with_tools: bool) -> Tuple[list, list]:
    """
    (system, turns) for Converse, from messages as OpenAI has them. Turns of the same side are merged, because they have to alternate,
    and empty texts are left out. Without tools on offer, earlier calls are told in words: Converse refuses their blocks then.
    """
    system: List[Dict[str, Any]] = []
    turns: List[Dict[str, Any]] = []
    for message in messages:
        role, text = message["role"], message.get("content") or ""
        words = [{"text": text}] if text.strip() else []
        if role == "system":
            system += words
            continue
        if role == "tool":
            role = "user"
            blocks = [{"toolResult": {"toolUseId": message["tool_call_id"], "content": [_result(text)]}} if with_tools
                      else {"text": f"The tool answered: {text}"}]
        else:
            blocks = words + [_use(call) if with_tools else {"text": f"Called {call['function']['name']} with {call['function']['arguments']}"}
                              for call in message.get("tool_calls") or []]
        if not blocks:
            continue
        if turns and turns[-1]["role"] == role:
            turns[-1]["content"] += blocks
        else:
            turns.append({"role": role, "content": blocks})
    return system, turns


def _use(call: Dict[str, Any]) -> Dict[str, Any]:
    text = call["function"]["arguments"]
    try:
        arguments = json.loads(text)
    except (ValueError, TypeError):
        arguments = None
    if not isinstance(arguments, dict):  # Converse takes only an object
        arguments = {"unreadable": str(text)[:1000]}
    return {"toolUse": {"toolUseId": call["id"], "name": call["function"]["name"], "input": arguments}}


def _result(text: str) -> Dict[str, Any]:
    try:
        found = json.loads(text)
    except ValueError:
        found = None
    return {"json": found} if isinstance(found, dict) else {"text": text if text.strip() else "(nothing)"}


def _tool(function: Dict[str, Any], claude: bool) -> Dict[str, Any]:
    schema = function["parameters"]
    if not claude:  # Nova takes only these at the top of a schema
        schema = {key: value for key, value in schema.items() if key in ("type", "properties", "required")}
    return {"toolSpec": {"name": function["name"], "description": function["description"], "inputSchema": {"json": schema}}}


def _problem(error: Exception) -> ModelError:
    """What went wrong, in our own words. Only AWS's error code is logged."""
    from botocore import exceptions as aws

    code, status = type(error).__name__, 0
    if isinstance(error, aws.ClientError):
        code = str(error.response.get("Error", {}).get("Code") or "unknown")
        status = error.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
    logger.warning("Amazon Bedrock could not be asked: %s", code)
    if code in NOT_ALLOWED or isinstance(error, (aws.NoCredentialsError, aws.PartialCredentialsError, aws.CredentialRetrievalError,
                                                 aws.TokenRetrievalError, httpx.HTTPError)):  # httpx: no Google identity token
        return ModelError(NO_ACCESS)
    if code in TRANSIENT or status == 429 or status >= 500 or isinstance(error, (aws.ConnectionError, aws.HTTPClientError)):
        return ModelError("The model did not answer", transient=True)
    return ModelError("The model answered with an error")


def _client(region: str, role_arn: str, timeout: float, attempts: int):
    import boto3
    from botocore.config import Config

    config = Config(connect_timeout=min(timeout, 5), read_timeout=timeout, retries={"mode": "standard", "max_attempts": attempts})
    session = _role_session(region, role_arn) if role_arn else boto3.Session()
    return session.client("bedrock-runtime", region_name=region, config=config)


def _identity_token(transport: Optional[httpx.BaseTransport] = None) -> str:
    """Google's word for who this service is, from the metadata server of Cloud Run."""
    with httpx.Client(transport=transport, timeout=5, trust_env=False) as client:
        response = client.get(IDENTITY_URL, params={"audience": AUDIENCE, "format": "full"}, headers={"Metadata-Flavor": "Google"})
    response.raise_for_status()
    return response.text.strip()


def _role_keys(sts: Any, role_arn: str, transport: Optional[httpx.BaseTransport] = None) -> Dict[str, str]:
    """Keys for an hour, for the role, in the form that botocore renews them in."""
    keys = sts.assume_role_with_web_identity(
        RoleArn=role_arn, RoleSessionName="carepath", WebIdentityToken=_identity_token(transport), DurationSeconds=3600)["Credentials"]
    return {"access_key": keys["AccessKeyId"], "secret_key": keys["SecretAccessKey"], "token": keys["SessionToken"],
            "expiry_time": keys["Expiration"].isoformat()}


def _role_session(region: str, role_arn: str, sts: Any = None, transport: Optional[httpx.BaseTransport] = None):
    """A boto3 session as the role. Nothing is asked until the first call, and again shortly before the keys run out."""
    import boto3
    import botocore.session
    from botocore import UNSIGNED
    from botocore.config import Config
    from botocore.credentials import CredentialProvider, CredentialResolver, DeferredRefreshableCredentials

    sts = sts or boto3.client("sts", region_name=region,  # Unsigned: the identity token is the proof
                              config=Config(signature_version=UNSIGNED, connect_timeout=5, read_timeout=10))
    keys = DeferredRefreshableCredentials(refresh_using=lambda: _role_keys(sts, role_arn, transport), method="sts-assume-role-with-web-identity")

    class Role(CredentialProvider):
        METHOD = "carepath-role"

        def load(self):
            return keys

    session = botocore.session.get_session()
    session.register_component("credential_provider", CredentialResolver([Role()]))
    return boto3.Session(botocore_session=session)
