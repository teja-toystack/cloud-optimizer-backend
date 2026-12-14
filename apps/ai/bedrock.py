import json
import re

from django.conf import settings

from cloud.aws.session import platform_session

SYSTEM = (
    "You are a cloud cost optimization assistant. You receive findings that were already "
    "calculated by a deterministic engine. Never change, recompute, or invent any number, "
    "price, metric, or resource name. Use only the data provided. If data is missing, say so. "
    "Be concise and practical. Mention risks before recommending changes to production."
)

EXPLAIN_TOOL = {
    "toolSpec": {
        "name": "explanations",
        "description": "Return one explanation per finding.",
        "inputSchema": {
            "json": {
                "type": "object",
                "properties": {
                    "items": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "finding_id": {"type": "string"},
                                "explanation": {"type": "string"},
                                "risks": {"type": "string"},
                                "steps": {"type": "array", "items": {"type": "string"}},
                            },
                            "required": ["finding_id", "explanation", "risks", "steps"],
                        },
                    }
                },
                "required": ["items"],
            }
        },
    }
}


def _client():
    session = platform_session()
    return session.client("bedrock-runtime", region_name=settings.BEDROCK_REGION)


def explain_findings(findings: list[dict]) -> list[dict]:
    if not findings:
        return []
    resp = _client().converse(
        modelId=settings.BEDROCK_MODEL_ID,
        system=[{"text": SYSTEM}],
        messages=[{"role": "user", "content": [{"text": json.dumps({"findings": findings})}]}],
        toolConfig={"tools": [EXPLAIN_TOOL], "toolChoice": {"tool": {"name": "explanations"}}},
        inferenceConfig={"maxTokens": 4000},
    )
    items = []
    for block in resp.get("output", {}).get("message", {}).get("content", []):
        if "toolUse" in block:
            items = block["toolUse"]["input"].get("items", [])
    return [item for item in items if _numbers_are_grounded(item, findings)]


def explain_account_summary(summary: dict) -> str:
    resp = _client().converse(
        modelId=settings.BEDROCK_MODEL_ID,
        system=[{"text": SYSTEM}],
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "text": (
                            "Write a short executive paragraph about this inventory summary. "
                            "Do not invent numbers.\n"
                            + json.dumps(summary)
                        )
                    }
                ],
            }
        ],
        inferenceConfig={"maxTokens": 400},
    )
    parts = []
    for block in resp.get("output", {}).get("message", {}).get("content", []):
        if "text" in block:
            parts.append(block["text"])
    return " ".join(parts).strip()


def explain_service_groups(groups: list[dict]) -> dict[str, str]:
    if not groups:
        return {}
    resp = _client().converse(
        modelId=settings.BEDROCK_MODEL_ID,
        system=[{"text": SYSTEM}],
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "text": (
                            "For each cloud service group, write 2 short sentences: what is in this category "
                            "and whether it looks active, idle, or unknown from the counts and sample metrics. "
                            "Do not invent numbers. Return JSON object {service: summary}.\n"
                            + json.dumps(groups)
                        )
                    }
                ],
            }
        ],
        inferenceConfig={"maxTokens": 1500},
    )
    text = ""
    for block in resp.get("output", {}).get("message", {}).get("content", []):
        if "text" in block:
            text += block["text"]
    try:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            data = json.loads(text[start : end + 1])
            return {str(k): str(v) for k, v in data.items()}
    except json.JSONDecodeError:
        return {}
    return {}


def chat_answer(question: str, context: dict) -> str:
    resp = _client().converse(
        modelId=settings.BEDROCK_MODEL_ID,
        system=[
            {
                "text": (
                    "You are a warm, friendly cloud helper chatting with a teammate. "
                    "Keep it simple and sweet: 1-3 short sentences, no bullet lists, no report tone. "
                    "Answer only what they asked. Use CONTEXT for this account. "
                    "CONTEXT.ownership is calculated spend by person and the DevOps team. Never invent an owner. "
                    "Never invent a cost, CPU, or resource name. "
                    "If CONTEXT does not have it, say so in one friendly sentence. "
                    "If they say stop, mute, or enough — just say okay and wait. Do not list resources."
                )
            }
        ],
        messages=[
            {
                "role": "user",
                "content": [{"text": json.dumps({"question": question, "context": context})}],
            }
        ],
        inferenceConfig={"maxTokens": 220},
    )
    parts = []
    for block in resp.get("output", {}).get("message", {}).get("content", []):
        if "text" in block:
            parts.append(block["text"])
    return " ".join(parts).strip()


def _numbers_are_grounded(item: dict, findings: list[dict]) -> bool:
    allowed = set()
    for finding in findings:
        allowed.update(_extract_numbers(json.dumps(finding)))
    mentioned = _extract_numbers(json.dumps(item))
    return mentioned.issubset(allowed)


def _extract_numbers(text: str) -> set[str]:
    return set(re.findall(r"-?\d+(?:\.\d+)?", text))
